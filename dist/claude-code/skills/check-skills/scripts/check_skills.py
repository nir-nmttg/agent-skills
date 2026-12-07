#!/usr/bin/env python3
"""導入済み製品のスキル配布・リンク・レビュー担当・専用 CLI 状態を読み取り専用で診断する（Python 3.9 互換）。"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from agy_client import parse_agy_model_list, query_agy_models, strip_ansi
from review_config import PRODUCTS, read_config
from review_providers import (
    agy_known_targets,
    agy_reachable_models,
    cli_login_state,
    get_agy_availability_with_meta,
    resolve_agy,
    reviewer_model,
)
from safe_env import clean_child_env, cli_config_path, resolve_skills_root

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
TARGET_ENV_RE = re.compile(r"^[A-Z][A-Z0-9_]*_(HOME|CONFIG_DIR)$")
TARGET_PATH_RE = re.compile(r"^\.?[a-z][a-z0-9-]*(/\.?[a-z][a-z0-9-]*)*$")
TARGET_RULES_SUBDIR_RE = re.compile(r"^\.?[A-Za-z0-9][A-Za-z0-9_.-]*(/\.?[A-Za-z0-9][A-Za-z0-9_.-]*)*$")


def detect_product_from_path() -> str | None:
    # dist/<product>/skills/check-skills/scripts/check_skills.py
    if len(HERE.parents) >= 3 and HERE.parent.name == "check-skills" and HERE.parents[1].name == "skills":
        candidate = HERE.parents[2].name
        if candidate in PRODUCTS:
            return candidate
    return None


def resolve_target_product(explicit: str | None) -> str:
    path_product = detect_product_from_path()
    env_product = os.environ.get("AGENT_SKILLS_PRODUCT") or ""
    if explicit:
        if path_product and explicit != path_product:
            raise ValueError(f"配置先製品（{path_product}）と指定製品（{explicit}）が一致しません")
        return explicit
    if path_product:
        if env_product and env_product != path_product:
            raise ValueError(f"配置先製品（{path_product}）と環境変数 AGENT_SKILLS_PRODUCT（{env_product}）が一致しません")
        return path_product
    if env_product in PRODUCTS:
        return env_product
    raise ValueError(f"対象製品を特定できません。--product で指定してください（候補: {', '.join(PRODUCTS)}）")


def _parse_targets_tsv(targets_tsv: Path) -> list[dict[str, str]] | None:
    if not targets_tsv.is_file() or targets_tsv.is_symlink():
        return None
    raw = targets_tsv.read_bytes().decode("utf-8")
    if "\r" in raw:
        print(f"エラー: {targets_tsv} に不正な改行コード（CR）が含まれています。", file=sys.stderr)
        return None
    rows: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    seen_aliases: set[str] = set()
    for line in raw.split("\n"):
        if not line:
            continue
        cols = line.split("\t")
        if any(col == "" for col in cols):
            print(f"エラー: {targets_tsv} に空の列があります。", file=sys.stderr)
            return None
        if len(cols) < 8 or len(cols) > 12:
            print(f"エラー: {targets_tsv} の列数が不正です。", file=sys.stderr)
            return None
        while len(cols) < 12:
            cols.append("-")
        tid, alias, se, sd, ss, ae, ad, ass, re_env, rd, rs, rm = cols
        valid = (
            bool(SAFE_ID_RE.fullmatch(tid))
            and bool(SAFE_ID_RE.fullmatch(alias))
            and (se == "-" or bool(TARGET_ENV_RE.fullmatch(se)))
            and (ae == "-" or bool(TARGET_ENV_RE.fullmatch(ae)))
            and (re_env == "-" or bool(TARGET_ENV_RE.fullmatch(re_env)))
            and bool(TARGET_PATH_RE.fullmatch(sd))
            and bool(TARGET_PATH_RE.fullmatch(ss))
            and bool(TARGET_PATH_RE.fullmatch(ad))
            and bool(TARGET_PATH_RE.fullmatch(ass))
            and (
                rm == "-"
                or (
                    rm in ("link", "marker")
                    and bool(TARGET_PATH_RE.fullmatch(rd))
                    and bool(TARGET_RULES_SUBDIR_RE.fullmatch(rs))
                )
            )
        )
        if not valid:
            print(f"エラー: {targets_tsv} に不正な target 設定があります。", file=sys.stderr)
            return None
        if tid in seen_ids or alias in seen_aliases:
            print(f"エラー: {targets_tsv} に重複した target 設定があります。", file=sys.stderr)
            return None
        seen_ids.add(tid)
        seen_aliases.add(alias)
        rows.append(
            {
                "id": tid,
                "alias": alias,
                "skills_env": se,
                "skills_default": sd,
                "skills_subdir": ss,
                "agents_env": ae,
                "agents_default": ad,
                "agents_subdir": ass,
                "rules_env": re_env,
                "rules_default": rd,
                "rules_subdir": rs,
                "rules_mode": rm,
            }
        )
    if not rows:
        print(f"エラー: {targets_tsv} に配布先がありません。", file=sys.stderr)
        return None
    return rows


def load_target_row(targets_tsv: Path, target_id: str) -> dict[str, str] | None:
    rows = _parse_targets_tsv(targets_tsv)
    if rows is None:
        return None
    for row in rows:
        if row["id"] == target_id:
            return row
    return None


def resolve_destination(env_name: str, default_rel: str, subdir: str) -> Path | None:
    if env_name != "-" and os.environ.get(env_name):
        base = os.environ[env_name].rstrip("/")
    elif os.environ.get("HOME"):
        base = os.environ["HOME"].rstrip("/") + "/" + default_rel
    else:
        return None
    return Path(f"{base}/{subdir}")


def resolve_bin_dir() -> Path | None:
    bin_env = os.environ.get("AGENT_SKILLS_BIN_DIR", "").rstrip("/")
    if bin_env:
        return Path(bin_env)
    home = os.environ.get("HOME", "").rstrip("/")
    if home:
        return Path(f"{home}/.local/bin")
    return None


def is_safe_rel_path(rel: str) -> bool:
    if not rel or rel.startswith("/") or "\t" in rel or "\r" in rel or "\0" in rel:
        return False
    parts = Path(rel).parts
    return bool(parts) and all(part not in ("", ".", "..") for part in parts)


def package_entries(repo_root: Path, target_id: str) -> list[tuple[str, str]] | None:
    dist_dir = repo_root / "dist"
    base = dist_dir / target_id
    manifest = base / "files.txt"
    if dist_dir.is_symlink() or base.is_symlink() or manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size == 0:
        print(f"{target_id} の配布目録を取得してください: dist/{target_id}/files.txt", file=sys.stderr)
        return None

    expected = sorted(
        line for line in manifest.read_text(encoding="utf-8").splitlines() if line
    )

    actual: list[str] = []
    for folder in ("skills", "agents", "rules"):
        root_sub = base / folder
        if root_sub.is_symlink():
            actual.append(folder)
            continue
        if not root_sub.exists():
            continue
        for walk_root, dirs, files in os.walk(root_sub, followlinks=False):
            walk_path = Path(walk_root)
            for dirname in list(dirs):
                if (walk_path / dirname).is_symlink():
                    actual.append((walk_path / dirname).relative_to(base).as_posix())
                    dirs.remove(dirname)
            for filename in files:
                actual.append((walk_path / filename).relative_to(base).as_posix())
    actual.sort()

    if not expected or expected != actual:
        print(f"{target_id} の配布ファイルが不足しているか、配布外のファイルがあります。", file=sys.stderr)
        return None

    entries: list[tuple[str, str]] = []
    has_skill = False
    for rel in expected:
        if not is_safe_rel_path(rel):
            print(f"不正な配布パス: {rel}", file=sys.stderr)
            return None
        full = base / rel
        if full.is_symlink() or not full.is_file() or not os.access(full, os.R_OK):
            print(f"製品の配布物が不足しています: dist/{target_id}/{rel}", file=sys.stderr)
            return None
        parts = Path(rel).parts
        if len(parts) == 3 and parts[0] == "skills" and parts[2] == "SKILL.md":
            if not SAFE_ID_RE.fullmatch(parts[1]):
                return None
            has_skill = True
            entries.append(("skills", parts[1]))
        elif len(parts) == 2 and parts[0] == "agents":
            if not SAFE_ID_RE.fullmatch(parts[1]):
                return None
            entries.append(("agents", parts[1]))
        elif len(parts) == 2 and parts[0] == "rules":
            if not SAFE_ID_RE.fullmatch(parts[1]):
                return None
            entries.append(("rules", parts[1]))
        elif parts[0] != "skills":
            print(f"不正な配布パス: {rel}", file=sys.stderr)
            return None

    if not has_skill:
        print(f"{target_id} の配布物に SKILL.md がありません。", file=sys.stderr)
        return None
    return entries


def is_apple_xcrun_git(git_path: str) -> bool:
    if not git_path:
        return False
    try:
        os_name = subprocess.run(["uname", "-s"], env=clean_child_env(), capture_output=True, text=True, check=False).stdout.strip()
    except OSError:
        os_name = ""
    if os_name != "Darwin":
        return False
    if git_path == "/usr/bin/git":
        return True
    try:
        return os.path.samefile(git_path, "/usr/bin/git")
    except OSError:
        return False


def link_status(dest: Path, source: Path, *, linked_label: str = "✅ リンク済み") -> str:
    if dest.is_symlink():
        try:
            if os.path.samefile(dest, source):
                return linked_label
        except OSError:
            pass
        return "⚠️ 同名の項目を確認"
    if dest.exists():
        return "⚠️ 同名の項目を確認"
    return "未リンク"


def print_review_diagnostics(
    product: str,
    *,
    agy_models_result: tuple[str, bytes, str] | None = None,
) -> None:
    print("\n**現在のレビュー担当**\n")
    try:
        config = read_config(product)
    except (ValueError, OSError) as error:
        print(f"設定を確認できません: {error}")
        return
    print("設計: " + "・".join(config["plan"]))
    print("設計適合: " + "・".join(config["architecture"]))
    print("実装: " + "・".join(config["changes"]))
    names = list(dict.fromkeys(config["plan"] + config["architecture"] + config["changes"]))
    routes = {name: reviewer_model(name, product) for name in names}
    providers = {provider for provider, _ in routes.values()}
    login_map = {
        "not_installed": "CLI が見つかりません",
        "logged_in": "ログイン済み",
        "needs_login": "未ログインまたは確認できません",
        "unknown": "ログイン状態を確認できません",
    }
    cli_providers = sorted(providers & {"codex", "claude"})
    checks: dict[str, str] = {}
    available: set[str] = set()
    agy_error = ""
    if "agy" in providers and agy_models_result is not None:
        state, models_out, models_error = agy_models_result
        if state == "ok":
            available = parse_agy_model_list(models_out)
        else:
            agy_error = models_error
    needs_agy_fetch = "agy" in providers and agy_models_result is None

    if cli_providers or needs_agy_fetch:
        with ExitStack() as stack:
            agy_dir: Path | None = None
            if needs_agy_fetch:
                agy_dir = Path(stack.enter_context(TemporaryDirectory(prefix="preflight-models-")))
            workers = len(cli_providers) + (1 if needs_agy_fetch else 0)
            with ThreadPoolExecutor(max_workers=workers) as pool:
                cli_futures = {
                    provider: pool.submit(cli_login_state, provider)
                    for provider in cli_providers
                }
                agy_future = (
                    pool.submit(
                        get_agy_availability_with_meta,
                        resolve_agy(),
                        names,
                        agy_dir,
                        product,
                        force_refresh=True,
                    )
                    if needs_agy_fetch and agy_dir is not None
                    else None
                )
                for provider in cli_providers:
                    checks[provider] = login_map[cli_futures[provider].result()[0]]
                if agy_future is not None:
                    available, agy_error, _ = agy_future.result()
    for name, (provider, model) in routes.items():
        if provider == "agy":
            reachable = agy_reachable_models(name)
            reachable_levels = list(dict.fromkeys(
                target.effort for target in agy_known_targets(name)
                if target.model in available and target.model in reachable
            ))
            known_levels = list(dict.fromkeys(
                target.effort for target in agy_known_targets(name) if target.model in available
            ))
            if reachable_levels:
                state = f"モデル一覧に掲載（対応: {'/'.join(reachable_levels)}）"
            elif known_levels:
                state = f"対応モデルなし（表外のみ掲載: {'/'.join(known_levels)}）"
            else:
                state = agy_error or "モデル一覧にありません"
        elif provider == "agent":
            if product == "claude-code":
                state = f"Claude Code の Agent 一覧で {name}-reviewer を確認"
            else:
                state = f"Codex のサブエージェント一覧で {name}-reviewer を確認"
        else:
            state = checks[provider]
        print(f"- {name} ({provider}, {model}): {state}")
    print("実際の応答は configure-reviews で確認できます。")


def print_runtime_diagnostics(product: str, repo_root: Path, alias: str) -> None:
    print("\n### 専用 CLI (`agent-skills`)\n")
    bin_dir = resolve_bin_dir()
    if bin_dir is None:
        print("- 状態: ⚠️ 要確認（HOME と AGENT_SKILLS_BIN_DIR がどちらも未設定のため診断できません）")
        return
    entry_link = bin_dir / "agent-skills"
    expected_launcher = (repo_root / "scripts" / "agent-skills").resolve()
    cfg_path = cli_config_path()

    issues: list[str] = []
    if not entry_link.exists() and not entry_link.is_symlink():
        issues.append(f"`{entry_link}` が未配置です（`scripts/link-skills.sh --{alias}` を実行してください）")
    elif entry_link.is_symlink():
        try:
            if entry_link.resolve(strict=True) != expected_launcher:
                issues.append(f"`{entry_link}` が別の場所を指しています（{os.readlink(entry_link)}）")
            else:
                dist_common = expected_launcher.parent / "dist-common.sh"
                if not dist_common.is_file() or not os.access(dist_common, os.R_OK):
                    issues.append(f"`{dist_common}` を読み込めません")
        except OSError:
            issues.append(f"`{entry_link}` がリンク切れです（`scripts/link-skills.sh --{alias}` を実行してください）")
    else:
        issues.append(f"`{entry_link}` に別のファイルがあります")

    installed_product = ""
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            installed_product = str(cfg.get("installed_product", ""))
        except (OSError, json.JSONDecodeError):
            issues.append(f"`{cfg_path}` を読み込めません")
    else:
        issues.append(f"`{cfg_path}` が見つかりません（`scripts/link-skills.sh --{alias}` を実行してください）")

    if installed_product and installed_product != product:
        issues.append(f"導入済み製品が `{installed_product}` になっています（現在確認中: `{product}`）")

    in_path = shutil.which("agent-skills")
    if not in_path:
        issues.append(f"`agent-skills` が PATH に見つかりません（`{bin_dir}` を PATH に追加してください）")
    elif entry_link.exists():
        try:
            if not os.path.samefile(in_path, entry_link):
                issues.append(f"PATH 上で別の `{in_path}` が `{entry_link}` より優先されています")
        except OSError:
            pass

    if not issues:
        print(f"- 状態: ✅ 利用可能（`{entry_link}` → `{expected_launcher}` / 製品: `{product}`）")
    else:
        print("- 状態: ⚠️ 要確認")
        for item in issues:
            print(f"  - {item}")


def real_skill_path(raw_path: str) -> Path:
    path = Path(raw_path).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    if path.name == "SKILL.md":
        path = path.parent
    return path.resolve()


def query_antigravity_skills(agy: str, skills_root: Path, skill_names: list[str]) -> tuple[dict[str, str] | None, str]:
    try:
        ver_res = subprocess.run([agy, "--version"], env=clean_child_env(), capture_output=True, text=True, errors="replace", timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None, "`agy` 1.5.14 以降を確認できないため、Antigravity の採用元と呼び出し区分は未確認です。"
    ver_match = re.search(r"([0-9]+\.[0-9]+\.[0-9]+)", ver_res.stdout or "")
    if not ver_match:
        return None, "`agy` 1.5.14 以降を確認できないため、Antigravity の採用元と呼び出し区分は未確認です。"
    parts = tuple(int(part) for part in ver_match.group(1).split("."))
    if parts < (1, 5, 14):
        return None, "`agy` 1.5.14 以降を確認できないため、Antigravity の採用元と呼び出し区分は未確認です。"

    try:
        res = subprocess.run(
            [agy, "-p", "/skills", "--output-format", "json", "--settings", '{"disableSlashCommands":false}'],
            env=clean_child_env(),
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None, "`/skills` を読み取れなかったため、採用元と呼び出し区分は未確認です。"
    if res.returncode != 0:
        return None, "`/skills` を読み取れなかったため、採用元と呼び出し区分は未確認です。"
    try:
        skills = json.loads(res.stdout.decode("utf-8"))["command"]["data"]["skills"]
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError, KeyError):
        return None, "CLI の応答に command.data.skills がないため、採用元は未確認です。"
    if not isinstance(skills, list):
        return None, "CLI の skills 一覧が不正なため、採用元は未確認です。"

    statuses: dict[str, str] = {}
    for name in sorted(skill_names):
        try:
            expected_path = (skills_root / name).resolve()
            parts = (expected_path / "SKILL.md").read_text(encoding="utf-8").split("---", 2)
            if len(parts) < 3:
                raise ValueError("frontmatter なし")
            frontmatter = parts[1]
            expected_invocable = "disable-model-invocation: true" not in frontmatter
        except (OSError, UnicodeDecodeError, ValueError, RuntimeError):
            statuses[name] = "⚠️ 配布定義を確認できません"
            continue
        matches = [entry for entry in skills if isinstance(entry, dict) and entry.get("name") == name]
        if not matches:
            statuses[name] = "未検出（Antigravity の一覧にありません）"
        elif len(matches) > 1:
            statuses[name] = f"⚠️ 同名競合（一覧に {len(matches)} 件）"
        else:
            entry = matches[0]
            try:
                actual_path = real_skill_path(entry["path"]) if isinstance(entry.get("path"), str) else None
            except (OSError, ValueError, RuntimeError):
                actual_path = None
            invocable = entry.get("model_invocable")
            path_matches = actual_path == expected_path
            mode_matches = isinstance(invocable, bool) and invocable == expected_invocable
            if path_matches and mode_matches:
                statuses[name] = "✅ 採用元・呼び出し区分が一致"
            else:
                problems: list[str] = []
                if not path_matches:
                    problems.append(f"採用元 `{actual_path or '未確認'}`")
                if not mode_matches:
                    problems.append("呼び出し区分が配布定義と不一致または未確認")
                statuses[name] = "⚠️ 同名競合 / " + "; ".join(problems)
    return statuses, ""


def check_antigravity(repo_root: Path, row: dict[str, str], entries: list[tuple[str, str]]) -> int:
    print("**Antigravity スキルの基本確認**\n")
    skills_link = resolve_destination(row["skills_env"], row["skills_default"], row["skills_subdir"])
    if skills_link is None:
        print("Antigravity のスキル導入先を解決できません。", file=sys.stderr)
        return 1
    print(f"対象: `dist/{row['id']}/skills` / global skills: `{skills_link}`\n")

    git_path = shutil.which("git") or ""
    if not git_path:
        print("Git: ❌ 未導入（`brew install git` 等で導入してください）\n")
    elif is_apple_xcrun_git(git_path):
        print(f"Git: ⚠️ `{git_path}`（Apple xcrun シム。サンドボックス内で `xcrun_db` エラーが出やすいため、`brew install git` で Homebrew 版を導入し `PATH` で `/usr/bin` より前に配置することを推奨）\n")
    else:
        print(f"Git: ✅ `{git_path}`\n")

    skill_names = [name for kind, name in entries if kind == "skills"]
    agy = resolve_agy()
    adopted_map: dict[str, str] | None = None
    adopted_note = ""
    model_list: str | None = None
    agy_models_result: tuple[str, bytes, str] | None = None
    if agy:
        skills_dir = repo_root / "dist" / row["id"] / "skills"
        with ThreadPoolExecutor(max_workers=2) as pool:
            models_future = pool.submit(query_agy_models, agy, timeout=120, force_refresh=True)
            skills_future = pool.submit(query_antigravity_skills, agy, skills_dir, skill_names)
            state, models_out, _, models_error = models_future.result()
            adopted_map, adopted_note = skills_future.result()
        agy_models_result = (state, models_out, models_error)
        if state == "ok":
            model_list = strip_ansi(models_out).strip()

    if adopted_map is not None:
        print("| スキル | 既定位置のリンク | Antigravity の採用状態 |")
        print("| --- | --- | --- |")
        for name in skill_names:
            src = repo_root / "dist" / row["id"] / "skills" / name
            lstat = link_status(skills_link / name, src, linked_label="✅ 配布先へリンク済み")
            print(f"| {name} | {lstat} | {adopted_map.get(name, '未確認')} |")
    else:
        print("| スキル | 既定位置のリンク |")
        print("| --- | --- |")
        for name in skill_names:
            src = repo_root / "dist" / row["id"] / "skills" / name
            lstat = link_status(skills_link / name, src, linked_label="✅ 配布先へリンク済み")
            print(f"| {name} | {lstat} |")

    agent_names = [name for kind, name in entries if kind == "agents"]
    if agent_names:
        agents_link = resolve_destination(row["agents_env"], row["agents_default"], row["agents_subdir"])
        if agents_link is None:
            print("Antigravity のエージェント導入先を解決できません。", file=sys.stderr)
            return 1
        print(f"\nglobal agents: `{agents_link}`\n")
        print("| サブエージェント | 既定位置のリンク |")
        print("| --- | --- |")
        for name in agent_names:
            src = repo_root / "dist" / row["id"] / "agents" / name
            print(f"| {name} | {link_status(agents_link / name, src, linked_label='✅ 配布先へリンク済み')} |")

    rule_names = [name for kind, name in entries if kind == "rules"]
    if row["rules_mode"] == "link" and rule_names:
        rules_link = resolve_destination(row["rules_env"], row["rules_default"], row["rules_subdir"])
        if rules_link is None:
            print("Antigravity のルール導入先を解決できません。", file=sys.stderr)
            return 1
        print(f"\nglobal rules: `{rules_link}`\n")
        print("| ルール | 既定位置のリンク |")
        print("| --- | --- |")
        for name in rule_names:
            src = repo_root / "dist" / row["id"] / "rules" / name
            print(f"| {name} | {link_status(rules_link / name, src, linked_label='✅ 配布先へリンク済み')} |")

    if not agy:
        print("\n`agy` CLI は PATH と `~/.local/bin/agy` に見つかりません。モデル一覧と Antigravity の採用状態は未確認です。")
    else:
        print("\n### Antigravity CLI\n")
        print(f"使用する CLI: `{agy}`")
        if model_list is not None:
            print("`agy models` に表示されたモデル:\n")
            print("```text")
            print(model_list)
            print("```")
        else:
            print("`agy models` でモデル一覧を確認できませんでした。")
        if adopted_note:
            print(f"\n{adopted_note}")
        print("\nモデルの実行権限・実行環境・本体 workflow の動作は未確認です。モデル実行やレビューは行っていません。")

    print_review_diagnostics("antigravity", agy_models_result=agy_models_result)
    print_runtime_diagnostics("antigravity", repo_root, row["alias"])
    return 0


def codex_rule_status(source: Path, dest: Path) -> str:
    helper = HERE / "configure-rules.py"
    if helper.is_file() and not helper.is_symlink():
        res = subprocess.run(
            [sys.executable, "-B", "--", str(helper), "--status", str(source), str(dest)],
            env=clean_child_env({"PYTHONSAFEPATH": "1"}),
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
        )
        status = res.stdout.strip() if res.returncode == 0 else "unreadable"
        return {
            "linked": "✅ リンク済み",
            "synced": "✅ マーカー同期済み",
            "outdated": "⚠️ ルール未同期（--rules で更新）",
            "invalid": "⚠️ マーカー不正",
            "other-link": "⚠️ 同名の項目を確認",
            "not-regular": "⚠️ 同名の項目を確認",
            "missing": "未リンク",
        }.get(status, "⚠️ 要確認")
    return link_status(dest, source)


def check_codex(repo_root: Path, row: dict[str, str], entries: list[tuple[str, str]]) -> int:
    print("**Codex 配布スキルの基本確認**\n")
    skills_link = resolve_destination(row["skills_env"], row["skills_default"], row["skills_subdir"])
    agents_link = resolve_destination(row["agents_env"], row["agents_default"], row["agents_subdir"])
    rules_link = (
        resolve_destination(row["rules_env"], row["rules_default"], row["rules_subdir"])
        if row["rules_mode"] != "-"
        else None
    )
    if skills_link is None or agents_link is None:
        print("Codex の導入先を解決できません。", file=sys.stderr)
        return 1

    print(f"対象: `dist/{row['id']}/skills`\n")
    git_path = shutil.which("git") or ""
    if not git_path:
        git_status = "未導入"
    elif is_apple_xcrun_git(git_path):
        git_status = f"⚠️ {git_path}（Apple xcrun シム。サンドボックス内で `xcrun_db` エラーが出やすいため、`brew install git` で Homebrew 版を導入し `PATH` で `/usr/bin` より前に配置することを推奨）"
    else:
        git_status = git_path
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    print("| コマンド | 確認結果 |")
    print("| --- | --- |")
    print(f"| Python | {py_ver} |")
    print(f"| Git | {git_status} |\n")

    print("| 種類 | 名前 | 配布定義 | ユーザー用リンク |")
    print("| --- | --- | --- | --- |")
    for kind, name in entries:
        src = repo_root / "dist" / row["id"] / kind / name
        if kind == "skills":
            definition = "SKILL.md・openai.yaml" if (src / "agents/openai.yaml").is_file() else "SKILL.md"
            status = link_status(skills_link / name, src)
        elif kind == "rules":
            if row["rules_mode"] == "-" or rules_link is None:
                continue
            if row["rules_mode"] == "marker":
                definition = "AGENTS.md"
                status = codex_rule_status(src, rules_link)
            else:
                definition = "rule"
                status = link_status(rules_link / name, src)
        else:
            definition = "agent"
            status = link_status(agents_link / name, src)
        print(f"| {kind} | {name} | {definition} | {status} |")

    print(
        f"\nリンクを反映する場合はメイン checkout で `scripts/link-skills.sh --{row['alias']}` を実行してください"
        "（既存の通常ファイル `~/.codex/AGENTS.md` を同期する場合は `--rules` を併用し、実行すると他製品の自管理リンクは解除されます）。"
    )
    print_review_diagnostics("codex")
    print_runtime_diagnostics("codex", repo_root, row["alias"])
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", choices=PRODUCTS, help="対象製品（省略時は配置先または環境変数から自動解決）")
    parser.add_argument("--reviews-only", action="store_true", help="現在のレビュー担当と経路のみを診断する")
    args = parser.parse_args(argv)

    try:
        product = resolve_target_product(args.product)
    except ValueError as error:
        print(f"エラー: {error}", file=sys.stderr)
        return 2

    if args.reviews_only:
        print_review_diagnostics(product)
        return 0

    try:
        repo_root = resolve_skills_root(HERE)
    except ValueError as error:
        print(f"エラー: {error}", file=sys.stderr)
        return 1

    row = load_target_row(repo_root / "dist/targets.tsv", product)
    if row is None:
        print(f"{product} の登録情報がありません。", file=sys.stderr)
        return 1
    entries = package_entries(repo_root, row["id"])
    if entries is None:
        print("配布物が不足しています。上記の診断を確認してください。")
        return 0

    if product == "antigravity":
        return check_antigravity(repo_root, row, entries)
    if product == "codex":
        return check_codex(repo_root, row, entries)
    print_review_diagnostics(product)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
