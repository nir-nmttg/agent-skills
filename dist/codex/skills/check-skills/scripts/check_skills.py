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
import shlex
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
if (HERE / "dist_catalog.py").is_symlink():
    print(f"エラー: {HERE / 'dist_catalog.py'} にシンボリックリンクは使用できません。", file=sys.stderr)
    sys.exit(1)
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from agy_client import parse_agy_model_list, query_agy_models, strip_ansi
from dist_catalog import (
    CatalogError,
    load_target_row,
    package_entries,
    resolve_bin_dir,
    resolve_destination,
)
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
    print("実装: " + "・".join(config["changes"]))
    names = list(dict.fromkeys(config["plan"] + config["changes"]))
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


def _claude_git_tracked_set(repo_root: Path) -> set[str] | None:
    if not shutil.which("git"):
        return None
    res = subprocess.run(
        ["git", "-C", str(repo_root), "ls-files", "-z"],
        env=clean_child_env(),
        capture_output=True,
        check=False,
    )
    if res.returncode != 0:
        return None
    return {os.fsdecode(item) for item in res.stdout.split(b"\0") if item}


def _claude_is_worktree(repo_root: Path) -> int:
    """0=worktree, 1=メイン checkout, 2=判定不可"""
    if not shutil.which("git"):
        return 2
    common = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        env=clean_child_env(),
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )
    git_dir = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--path-format=absolute", "--git-dir"],
        env=clean_child_env(),
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )
    if common.returncode != 0 or git_dir.returncode != 0:
        return 2
    common_val = common.stdout.strip()
    git_val = git_dir.stdout.strip()
    if not common_val or not git_val:
        return 2
    return 1 if common_val == git_val else 0


def _first_line(cmd: list[str]) -> str:
    try:
        res = subprocess.run(cmd, env=clean_child_env(), capture_output=True, text=True, errors="replace", timeout=15, check=False)
        line = (res.stdout or "").splitlines()[0] if (res.stdout or "").splitlines() else ""
        return line.replace("|", "\\|")
    except (OSError, subprocess.TimeoutExpired):
        return ""


def check_claude(repo_root: Path, row: dict[str, str], entries: list[tuple[str, str]]) -> int:
    skills_dir = repo_root / "dist" / row["id"] / "skills"
    agents_src = repo_root / "dist" / row["id"] / "agents"
    rules_src = repo_root / "dist" / row["id"] / "rules"
    link_alias = row["alias"]
    link_dir = resolve_destination(row["skills_env"], row["skills_default"], row["skills_subdir"])
    agents_dir = resolve_destination(row["agents_env"], row["agents_default"], row["agents_subdir"])
    if link_dir is None or agents_dir is None:
        print("Claude Code の導入先を解決できません。", file=sys.stderr)
        return 1
    rules_dir: Path | None = None
    if row["rules_mode"] == "link":
        rules_dir = resolve_destination(row["rules_env"], row["rules_default"], row["rules_subdir"])
        if rules_dir is None:
            print("Claude Code のルール導入先を解決できません。", file=sys.stderr)
            return 1

    wt_rc = _claude_is_worktree(repo_root)
    main_checkout = wt_rc == 1
    if wt_rc == 0:
        link_note = "（git worktree からは削除時にリンク切れになるため、メインの checkout で実行する）"
    elif wt_rc != 1:
        link_note = "（メインの checkout か判定できないため、メインの checkout で実行する）"
    else:
        link_note = ""

    tracked_set = _claude_git_tracked_set(repo_root)

    def is_tracked(path: Path) -> bool:
        if tracked_set is None:
            return True
        try:
            rel = path.relative_to(repo_root).as_posix()
        except ValueError:
            return True
        return rel in tracked_set

    rows: list[str] = []
    missing: list[str] = []
    fixes: list[str] = []

    def add(key: str, state: str, item: str, detail: str, used_by: str, fix: str = "") -> None:
        mark = {"ok": "✅", "ng": "❌", "warn": "⚠️"}[state]
        if state == "ng":
            missing.append(key)
        rows.append(f"| {mark} | {item} | {detail} | {used_by} |")
        if state != "ok" and fix:
            fixes.append(f"- **{item}**: {fix}")

    plan_providers: list[str] = []
    changes_providers: list[str] = []
    review_cfg_ok = False
    try:
        cfg = read_config("claude-code")
        plan_providers = list(dict.fromkeys(reviewer_model(n, "claude-code")[0] for n in cfg["plan"]))
        changes_providers = list(dict.fromkeys(reviewer_model(n, "claude-code")[0] for n in cfg["changes"]))
        review_cfg_ok = bool(plan_providers and changes_providers)
    except (ValueError, OSError, KeyError):
        review_cfg_ok = False

    if not review_cfg_ok:
        add(
            "review-settings",
            "ng",
            "クロスレビュー担当の設定",
            "読み取れません",
            "review-plan, review-changes, refactor-codebase",
            f"`/configure-reviews` で再設定する（初期化する場合のみ `python3 -I -S -B \"{HERE / 'omni_review.py'}\" reset --product claude-code` を実行する）",
        )

    all_providers = set(plan_providers) | set(changes_providers)
    needs_gpt = "codex" in all_providers
    codex_users = "設定で GPT（Sol・Astra）を選んだレビュー"

    git_path = shutil.which("git") or ""
    if not git_path:
        add("git", "ng", "`git`", "見つかりません", "ほぼすべて", "`brew install git`（または `xcode-select --install`）")
    elif is_apple_xcrun_git(git_path):
        git_ver = _first_line(["git", "--version"]) or "/usr/bin/git"
        add(
            "git",
            "warn",
            "`git`",
            f"{git_ver}（/usr/bin/git は Apple xcrun シム）",
            "ほぼすべて",
            "サンドボックス内で `xcrun_db` エラーが出やすいため、`brew install git` で Homebrew 版を導入し `PATH` で `/usr/bin` より前に配置する",
        )
    else:
        add("git", "ok", "`git`", _first_line(["git", "--version"]) or git_path, "ほぼすべて")

    if needs_gpt:
        codex_path = shutil.which("codex") or ""
        if codex_path:
            add("codex", "ok", "`codex`", _first_line(["codex", "--version"]) or codex_path, codex_users)
        else:
            add("codex", "ng", "`codex`", "見つかりません", codex_users, "`brew install --cask codex` のあと `codex login`")

    perl_path = shutil.which("perl") or ""
    if perl_path:
        add("perl", "ok", "`perl`", _first_line(["perl", "-e", 'print "perl $^V\n"']) or perl_path, "delegate-implementation")
    else:
        add("perl", "ng", "`perl`", "見つかりません", "delegate-implementation", "`brew install perl`（macOS には標準で入っている）")

    gh_path = shutil.which("gh") or ""
    if gh_path:
        add("gh", "ok", "`gh`", _first_line(["gh", "--version"]) or gh_path, "list-github-todos")
    else:
        add("gh", "ng", "`gh`", "見つかりません", "list-github-todos", "`brew install gh` のあと `gh auth login`")

    py_ver = f"Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    if sys.version_info >= (3, 9):
        add("python3", "ok", "`python3`", py_ver, "レビュー、委任、一括整備、rename-files")
    else:
        add("python3", "ng", "`python3`", "3.9 以降が必要です", "レビュー、委任、一括整備、rename-files", "Python 3.9 以降の python3 を PATH に通してください")

    if needs_gpt and shutil.which("codex"):
        res = subprocess.run(["codex", "login", "status"], env=clean_child_env(), capture_output=True, text=True, errors="replace", check=False)
        if res.returncode == 0:
            first = ((res.stdout or res.stderr).splitlines() or ["ログイン済み"])[0]
            add("codex-login", "ok", "Codex のログイン", first.replace("|", "\\|"), codex_users)
        else:
            add("codex-login", "ng", "Codex のログイン", "未ログイン", codex_users, "`codex login`")

    print("\n## クロスレビューの担当と利用経路")
    print_review_diagnostics("claude-code")

    if gh_path:
        res = subprocess.run(["gh", "auth", "status"], env=clean_child_env(), capture_output=True, text=True, errors="replace", check=False)
        if res.returncode == 0:
            user = _first_line(["gh", "api", "user", "--jq", ".login"])
            add("gh-login", "ok", "GitHub（gh）のログイン", f"@{user}" if user else "", "list-github-todos")
        else:
            add("gh-login", "ng", "GitHub（gh）のログイン", "未ログイン", "list-github-todos", "`gh auth login`")

    agent_users = "delegate-exploration, delegate-implementation, delegate-verification, review-plan, review-changes, refactor-codebase"
    occupied_links: list[Path] = []
    can_link = False

    def record_missing_link(link: Path) -> None:
        nonlocal can_link
        if link.is_symlink() or link.exists():
            occupied_links.append(link)
        else:
            can_link = True

    def check_md_links(src_dir: Path, dest_dir: Path, *, strip_ext: bool) -> tuple[bool, list[str]]:
        unlinked_items: list[str] = []
        found = False
        if not src_dir.is_dir():
            return False, []
        for src in sorted(src_dir.glob("*.md")):
            if not src.is_file() or not is_tracked(src):
                continue
            found = True
            name = src.name
            display = src.stem if strip_ext else name
            dest = dest_dir / name
            linked = False
            if dest.is_symlink():
                try:
                    linked = os.path.samefile(dest, src)
                except OSError:
                    linked = False
            if not linked:
                unlinked_items.append(display)
                record_missing_link(dest)
        return found, unlinked_items

    _, unlinked_agents = check_md_links(agents_src, agents_dir, strip_ext=True)
    if not unlinked_agents:
        add("agents-link", "ok", f"`{agents_dir}` へのリンク", "すべてリンク済み", agent_users)
    else:
        add("agents-link", "ng", f"`{agents_dir}` へのリンク", f"未リンク: {' '.join(unlinked_agents)}", agent_users)

    if row["rules_mode"] == "link" and rules_dir is not None and rules_src.is_dir():
        found_rules, unlinked_rules = check_md_links(rules_src, rules_dir, strip_ext=False)
        if found_rules:
            if not unlinked_rules:
                add("rules-link", "ok", f"`{rules_dir}` へのリンク", "すべてリンク済み", "パッシブスキル発動ルール")
            else:
                add("rules-link", "ng", f"`{rules_dir}` へのリンク", f"未リンク: {' '.join(unlinked_rules)}", "パッシブスキル発動ルール")

    if tracked_set is not None:
        untracked: list[str] = []
        for entry in sorted(list(skills_dir.glob("*/SKILL.md")) + list(agents_src.glob("*.md"))):
            if not entry.is_file() or is_tracked(entry):
                continue
            rel = entry.relative_to(repo_root).as_posix()
            if rel.endswith("/SKILL.md"):
                rel = rel[: -len("/SKILL.md")]
            untracked.append(rel)
        if not untracked:
            add("untracked", "ok", "git で追跡していないスキル", "なし", "リンク・クロスレビュー")
        else:
            add(
                "untracked",
                "warn",
                "git で追跡していないスキル",
                " ".join(untracked),
                "リンク・クロスレビュー",
                f"新規リンクは追跡済みの定義が対象。`git status` で対象を確認し、意図した定義を追跡した後に `{repo_root / 'scripts/link-skills.sh'} --{link_alias}`{link_note} で反映する",
            )

    def selected_providers_for(name: str) -> list[str]:
        if name == "review-plan":
            return plan_providers
        if name == "review-changes":
            return changes_providers
        if name == "refactor-codebase":
            return list(dict.fromkeys(plan_providers + changes_providers))
        return []

    def skill_needs(name: str) -> list[str]:
        if name in ("review-plan", "review-changes"):
            selected = selected_providers_for(name)
            needs = ["python3", "agents-link"] if name == "review-plan" else ["python3", "git", "agents-link"]
            if "codex" in selected:
                needs.extend(["codex", "codex-login"])
            if not selected:
                needs.append("review-settings")
            return needs
        if name == "delegate-implementation":
            return ["git", "python3", "perl", "agents-link"]
        if name == "delegate-verification":
            return ["git", "agents-link"]
        if name == "delegate-exploration":
            return ["agents-link"]
        if name == "configure-reviews":
            return ["python3"]
        if name == "refactor-codebase":
            needs = ["git", "python3", "agents-link"]
            if "codex" in selected_providers_for(name):
                needs.extend(["codex", "codex-login"])
            if not (plan_providers and changes_providers):
                needs.append("review-settings")
            return needs
        if name == "list-github-todos":
            return ["gh", "gh-login"]
        if name == "rename-files":
            return ["python3"]
        if name in ("suggest-next-step", "update-skills"):
            return ["git"]
        return []

    ready: list[str] = []
    blocked: list[str] = []
    conditional: list[str] = []
    unlinked_skills: list[str] = []
    missing_set = set(missing)

    for skill in sorted(skills_dir.glob("*")):
        if not skill.is_dir() or not (skill / "SKILL.md").is_file():
            continue
        name = skill.name
        lack: list[str] = []
        dest = link_dir / name
        linked = False
        if dest.is_symlink():
            try:
                linked = os.path.samefile(dest, skill)
            except OSError:
                linked = False
        if not linked:
            lack.append("links")
            if is_tracked(skill / "SKILL.md"):
                unlinked_skills.append(name)
                record_missing_link(dest)
        for need in skill_needs(name):
            if need in missing_set:
                lack.append(need)
        if lack:
            blocked.append(f"{name}（{' '.join(lack)}）")
        elif "agy" in selected_providers_for(name):
            conditional.append(f"{name}（上の担当別モデル診断を参照）")
        else:
            ready.append(name)

    # delegate-implementation 同梱時の guard.sh と haiku-implementer.md 照合
    impl_skill_dir = skills_dir / "delegate-implementation"
    if impl_skill_dir.is_dir():
        guard_script = impl_skill_dir / "scripts" / "guard.sh"
        impl_agent_src = agents_src / "haiku-implementer.md"
        impl_agent_dest = agents_dir / "haiku-implementer.md"
        guard_issues: list[str] = []
        if not guard_script.is_file() or guard_script.is_symlink():
            guard_issues.append("guard.sh が実ファイルとして見つかりません")
        if impl_agent_src.is_file():
            try:
                if not (impl_agent_dest.is_symlink() and os.path.samefile(impl_agent_dest, impl_agent_src)):
                    guard_issues.append("haiku-implementer.md が配布元と一致していません")
            except OSError:
                guard_issues.append("haiku-implementer.md のリンクを確認できません")
        if guard_issues:
            add(
                "delegate-guard",
                "warn",
                "delegate-implementation の境界検査",
                " / ".join(guard_issues),
                "delegate-implementation",
                f"`{repo_root / 'scripts/link-skills.sh'} --{link_alias}` で再リンクしてください",
            )

    skill_link_users = "このスキル集の全スキル（delegate-implementation の hook の guard.sh を含む）"
    if not unlinked_skills:
        add("links", "ok", f"`{link_dir}` へのリンク", "展開した追跡済みのスキルはすべてリンク済み", skill_link_users)
    else:
        add("links", "ng", f"`{link_dir}` へのリンク", f"未リンク: {' '.join(unlinked_skills)}", skill_link_users)

    if can_link:
        fixes.append(f"- 未作成のリンクは `{repo_root / 'scripts/link-skills.sh'} --{link_alias}`{link_note} で作成する。")
    for occupied in occupied_links:
        fixes.append(
            f"- `{occupied}` の内容とリンク先を確認する。このスキル集に切り替える場合は同名の項目を退避してから `{repo_root / 'scripts/link-skills.sh'} --{link_alias}`{link_note} を実行する。"
        )

    print()
    if not missing:
        print("**確認したコマンド・ログイン・必須リンクはそろっています。**")
    else:
        print(f"**足りないものが {len(missing)} 件あります。** 下の「対処方法」を実行してください。")
    print()
    print("| | 項目 | 状態 | 使うスキル |")
    print("| --- | --- | --- | --- |")
    for line in rows:
        print(line)
    print()
    print(f"- 確認した前提を満たす: {' '.join(ready) if ready else 'なし'}")
    if conditional:
        print(f"- 条件付き: {' '.join(conditional)}")
    if blocked:
        print(f"- 不足あり: {' '.join(blocked)}")
    if fixes:
        print("\n## 対処方法\n")
        for line in fixes:
            print(line)

    if can_link and main_checkout:
        link_cmd = f"bash {shlex.quote(str(repo_root / 'scripts/link-skills.sh'))} --{link_alias}"
        print("\n## Claude が実行できるコマンド\n")
        print(
            f"- `link-skills.sh --{link_alias}` は、Claude Code 用のスキル・サブエージェント・ルールをユーザー用ディレクトリにリンクし、他製品の自管理リンクや専用 CLI を解除する。新しいサブエージェントは次のセッションから使える。\n"
        )
        print("```bash")
        print(link_cmd)
        print("```")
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

    try:
        row = load_target_row(repo_root / "dist/targets.tsv", product)
    except CatalogError as error:
        print(f"エラー: {error}", file=sys.stderr)
        return 1
    if row is None:
        print(f"{product} の登録情報がありません。", file=sys.stderr)
        return 1
    try:
        entries = package_entries(repo_root, row["id"])
    except CatalogError as error:
        print(error, file=sys.stderr)
        print("配布物が不足しています。上記の診断を確認してください。")
        return 0
    if entries is None:
        print(f"{row['id']} の配布目録を取得してください: dist/{row['id']}/files.txt", file=sys.stderr)
        print("配布物が不足しています。上記の診断を確認してください。")
        return 0

    if product == "antigravity":
        return check_antigravity(repo_root, row, entries)
    if product == "codex":
        return check_codex(repo_root, row, entries)
    if product == "claude-code":
        return check_claude(repo_root, row, entries)
    print_review_diagnostics(product)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
