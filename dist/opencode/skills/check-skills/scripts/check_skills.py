#!/usr/bin/env python3
"""スキルの配布物・リンク・レビュー担当・専用 CLI の状態を診断する（Python 3.9 互換）。設定やリンクは変更しない。agy のモデル一覧キャッシュを更新する場合がある。"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
if (HERE / "dist_catalog.py").is_symlink():
    print(f"エラー: {HERE / 'dist_catalog.py'} にシンボリックリンクは使用できません。", file=sys.stderr)
    sys.exit(1)
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from agy_client import (
    AGY_PROBE_TTL_SECONDS,
    DIAGNOSTIC_AGY_TIMEOUT,
    parse_agy_model_list,
    query_agy_models,
    strip_ansi,
)
from dist_catalog import (
    CatalogError,
    load_target_row,
    package_entries,
    resolve_bin_dir,
    resolve_destination,
)
from review_config import DEFAULT_REVIEWER, KINDS, config_path, read_config
from review_providers import (
    agy_known_targets,
    agy_reachable_models,
    cli_login_state,
    get_agy_availability_with_meta,
    resolve_agy,
    reviewer_model,
)
from safe_env import CLI_PRODUCTS, PRODUCTS, clean_child_env, cli_config_path, parse_cli_config, resolve_cli, resolve_skills_root

_MANAGED_COPY_CKSUM_RE = re.compile(rb"^[0-9]+:[0-9]+$")
# タプルの順に不足項目を表示する。スキル自身のリンクは個別に判定する。
_CLAUDE_SKILL_NEEDS = {
    "delegate-codebase-exploration": ("agents-link",),
    "delegate-implementation": ("git", "python3", "perl", "agents-link"),
    "delegate-automated-checks": ("git", "agents-link"),
    "review-code-changes": ("python3", "git", "agents-link", "review-settings"),
    "refactor-codebase": ("git", "python3", "agents-link", "review-settings"),
    "configure-reviews": ("python3",),
    "list-github-todos": ("gh", "gh-login"),
    "rename-files": ("python3",),
    "suggest-next-step": ("git",),
    "update-skills": ("git",),
    "magi-planning": ("python3", "git", "agents-link"),
}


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


def is_apple_xcrun_git(git_path: str, *, os_name: str | None = None) -> bool:
    if not git_path:
        return False
    if os_name is None:
        os_name = platform.system()
    if os_name != "Darwin":
        return False
    if git_path == "/usr/bin/git":
        return True
    try:
        return os.path.samefile(git_path, "/usr/bin/git")
    except OSError:
        return False


def is_linked_to(dest: Path, source: Path) -> bool:
    if not dest.is_symlink():
        return False
    try:
        return os.path.samefile(dest, source)
    except OSError:
        return False


def link_status(dest: Path, source: Path, *, linked_label: str = "✅ リンク済み") -> str:
    if is_linked_to(dest, source):
        return linked_label
    if dest.is_symlink() or dest.exists():
        return "⚠️ 同名の項目を確認"
    return "未リンク"


def _posix_cksum(data: bytes) -> tuple[int, int]:
    """POSIX cksum と同じ CRC-32（多項式 0x04C11DB7・MSB-first・末尾に長さ付与）とバイト長を返す。"""
    crc = 0
    for byte in data:
        crc ^= byte << 24
        for _ in range(8):
            crc = ((crc << 1) ^ 0x04C11DB7) & 0xFFFFFFFF if (crc & 0x80000000) else (crc << 1) & 0xFFFFFFFF
    length = len(data)
    rem = length
    while rem:
        crc ^= (rem & 0xFF) << 24
        for _ in range(8):
            crc = ((crc << 1) ^ 0x04C11DB7) & 0xFFFFFFFF if (crc & 0x80000000) else (crc << 1) & 0xFFFFFFFF
        rem >>= 8
    return (~crc) & 0xFFFFFFFF, length


def codex_agent_status(dest: Path, source: Path, name: str, alias: str = "codex") -> str:
    if dest.is_symlink():
        return f"⚠️ リンク形式（link-skills.sh --{alias} で実ファイルへ移行。skip 時はリンク先を確認）"
    if not dest.exists():
        return "未配置"
    if not dest.is_file():
        return "⚠️ 同名の項目を確認"
    try:
        raw = dest.read_bytes()
        expected_body = source.read_bytes()
    except OSError:
        return "⚠️ 読み取り不可"
    header, sep, body = raw.partition(b"\n")
    prefix = f"# agent-skills:managed codex/agents/{name} cksum=".encode("utf-8")
    if not sep or not header.startswith(prefix):
        return "⚠️ 同名の項目を確認"
    recorded = header[len(prefix) :]
    if not _MANAGED_COPY_CKSUM_RE.fullmatch(recorded):
        return "⚠️ 同名の項目を確認"
    actual_crc, actual_bytes = _posix_cksum(body)
    if recorded == f"{actual_crc}:{actual_bytes}".encode("ascii") and body == expected_body:
        return "✅ 配置済み"
    return f"⚠️ 未更新または手動編集（link-skills.sh --{alias} を実行し、skip 時は内容を確認）"


def _collect_review_diagnostics(
    product: str,
    routes: dict[str, tuple[str, str]],
    *,
    agy_models_result: tuple[str, bytes, str] | None,
    cli_login_states: dict[str, str] | None,
    force_refresh: bool = False,
) -> tuple[dict[str, str], set[str], str]:
    """失敗も照会済みとして扱い、未確認の CLI だけを並列で調べる。"""
    providers = {provider for provider, _ in routes.values()}
    checks = dict(cli_login_states or {})
    pending = sorted((providers & {"codex", "claude"}) - checks.keys())
    available: set[str] = set()
    agy_error = ""
    if "agy" in providers and agy_models_result is not None:
        state, models_out, models_error = agy_models_result
        if state == "ok":
            available = parse_agy_model_list(models_out)
        else:
            agy_error = models_error
    needs_agy_fetch = "agy" in providers and agy_models_result is None

    workers = len(pending) + int(needs_agy_fetch)
    if not workers:
        return checks, available, agy_error

    with ThreadPoolExecutor(max_workers=workers) as pool:
        logins = {provider: pool.submit(cli_login_state, provider) for provider in pending}
        models = None
        if needs_agy_fetch:
            models = pool.submit(
                get_agy_availability_with_meta,
                resolve_agy(),
                list(routes),
                batch=None,
                product=product,
                timeout=DIAGNOSTIC_AGY_TIMEOUT,
                force_refresh=force_refresh,
                ttl_seconds=AGY_PROBE_TTL_SECONDS,
            )
        for provider, future in logins.items():
            checks[provider] = future.result()[0]
        if models is not None:
            available, agy_error, _ = models.result()
    return checks, available, agy_error


def print_review_diagnostics(
    product: str,
    *,
    agy_models_result: tuple[str, bytes, str] | None = None,
    cli_login_states: dict[str, str] | None = None,
    config: dict | None = None,
    force_refresh: bool = False,
) -> None:
    print("\n**現在のレビュー担当**\n")
    if config is None:
        if product in DEFAULT_REVIEWER and DEFAULT_REVIEWER[product] is None:
            cfg_file = config_path(product)
            if not cfg_file.exists() and not cfg_file.is_symlink():
                print(
                    f"未設定（外部 CLI へログイン後に agent-skills configure-reviews --product {product} auto "
                    "または save --changes <担当...> を実行してください）"
                )
                return
        try:
            config = read_config(product)
        except (ValueError, OSError) as error:
            print(f"設定を確認できません: {error}")
            return
    print("実装差分: " + "・".join(config["changes"]))
    names = dict.fromkeys(config["changes"])
    routes = {name: reviewer_model(name, product) for name in names}
    login_map = {
        "not_installed": "CLI が見つかりません",
        "logged_in": "ログイン済み",
        "needs_login": "未ログインまたは確認できません",
        "unknown": "ログイン状態を確認できません",
    }
    checks, available, agy_error = _collect_review_diagnostics(
        product,
        routes,
        agy_models_result=agy_models_result,
        cli_login_states=cli_login_states,
        force_refresh=force_refresh,
    )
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
            state = login_map[checks[provider]]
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

    cli_targets_file = repo_root / "dist" / "cli-targets.txt"
    cli_products: tuple[str, ...] | list[str] = CLI_PRODUCTS
    if cli_targets_file.is_file() and not cli_targets_file.is_symlink():
        try:
            loaded_targets = [line.strip() for line in cli_targets_file.read_text(encoding="utf-8").splitlines() if line.strip()]
            if loaded_targets:
                cli_products = loaded_targets
        except (OSError, UnicodeDecodeError):
            issues.append(f"`{cli_targets_file}` を読み込めません")

    installed_products: list[str] = []
    cfg_had_error = False
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            installed_products = parse_cli_config(cfg, cli_products)
        except (OSError, ValueError, json.JSONDecodeError) as error:
            cfg_had_error = True
            issues.append(f"`{cfg_path}` の設定が不正です（{error}）")
    else:
        cfg_had_error = True
        issues.append(f"`{cfg_path}` が見つかりません（`scripts/link-skills.sh --{alias}` を実行してください）")

    if not cfg_had_error:
        if not installed_products:
            issues.append(f"`{cfg_path}` に導入済み CLI 製品が記録されていません（`scripts/link-skills.sh --{alias}` を実行してください）")
        elif product not in installed_products:
            issues.append(
                f"導入済み CLI 製品（`{', '.join(installed_products)}`）に `{product}` が含まれていません"
                f"（`scripts/link-skills.sh --{alias}` を実行してください）"
            )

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
        products_label = ", ".join(installed_products) if installed_products else product
        print(f"- 状態: ✅ 利用可能（`{entry_link}` → `{expected_launcher}` / 導入済み CLI 製品: `{products_label}`）")
    else:
        print("- 状態: ⚠️ 要確認")
        for item in issues:
            print(f"  - {item}")


def print_shared_skills_conflicts(skill_names: list[str]) -> None:
    home = os.environ.get("HOME", "").rstrip("/")
    if not home:
        return
    shared_dir = Path(home) / ".agents" / "skills"
    if not shared_dir.is_dir():
        return
    skill_name_set = set(skill_names)
    unmanaged: list[str] = []
    try:
        entries = sorted(shared_dir.iterdir(), key=lambda p: p.name)
    except OSError:
        return
    for entry in entries:
        if entry.name.startswith("."):
            continue
        if entry.name in skill_name_set:
            unmanaged.append(entry.name)
    if not unmanaged:
        return
    print("\n### 共有ディレクトリ（`~/.agents/skills/`）の衝突確認\n")
    print(
        f"- ⚠️ 配布スキルと同名の管理外項目があります（{len(unmanaged)} 件: {', '.join(unmanaged)}）。"
        "Codex・Antigravity・OpenCode で同名競合する可能性があるため、内容と配置を確認してください。"
    )


def print_opencode_claude_compat_conflicts(skills_link: Path, skill_names: list[str]) -> None:
    candidate_dirs: list[Path] = []
    home = os.environ.get("HOME", "").rstrip("/")
    if home:
        candidate_dirs.append(Path(f"{home}/.claude") / "skills")
    claude_base = os.environ.get("CLAUDE_CONFIG_DIR", "").rstrip("/")
    if claude_base:
        cfg_skills = Path(claude_base) / "skills"
        if all(cfg_skills != existing for existing in candidate_dirs):
            candidate_dirs.append(cfg_skills)
    skill_name_set = set(skill_names)
    exposed_set: set[str] = set()
    for claude_skills in candidate_dirs:
        if not claude_skills.is_dir():
            continue
        try:
            entries = sorted(claude_skills.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for entry in entries:
            if entry.name.startswith("."):
                continue
            if entry.name in skill_name_set and not (skills_link / entry.name / "SKILL.md").is_file():
                exposed_set.add(entry.name)
    exposed = sorted(exposed_set)
    if not exposed:
        return
    print("\n### 互換ディレクトリ（`~/.claude/skills/`）の露出確認\n")
    print(
        "- ⚠️ OpenCode は Claude Code 用スキルディレクトリも互換走査するため、"
        f"OpenCode 側で未配置のスキル（{len(exposed)} 件: {', '.join(exposed)}）が "
        "Claude Code 用定義のまま読み込まれる可能性があります"
        "（全件シャドーイングするには `scripts/link-skills.sh --opencode` を実行してください）。"
    )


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
            paths = ", ".join(f"`{m.get('path') or '未確認'}`" for m in matches)
            statuses[name] = f"⚠️ 同名競合（一覧に {len(matches)} 件: {paths}）"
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


def check_antigravity(
    repo_root: Path, row: dict[str, str], entries: list[tuple[str, str]], *, refresh: bool = False
) -> int:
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

    skills_dir = repo_root / "dist" / row["id"] / "skills"
    skill_names = [name for kind, name in entries if kind == "skills"]
    agy = resolve_agy()
    adopted_map: dict[str, str] | None = None
    adopted_note = ""
    model_list: str | None = None
    agy_models_result: tuple[str, bytes, str] | None = None
    review_config: dict | None = None
    cli_login_providers: list[str] = []
    try:
        review_config = read_config("antigravity")
        names = dict.fromkeys(review_config["changes"])
        cli_login_providers = sorted(
            {reviewer_model(name, "antigravity")[0] for name in names} & {"codex", "claude"}
        )
    except (ValueError, OSError):
        review_config = None
    cli_login_states: dict[str, str] = {}
    workers = (2 if agy else 0) + len(cli_login_providers)
    if workers:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            models_future = (
                pool.submit(
                    query_agy_models,
                    agy,
                    timeout=DIAGNOSTIC_AGY_TIMEOUT,
                    force_refresh=refresh,
                    ttl_seconds=AGY_PROBE_TTL_SECONDS,
                )
                if agy
                else None
            )
            skills_future = (
                pool.submit(query_antigravity_skills, agy, skills_dir, skill_names)
                if agy
                else None
            )
            login_futures = {
                provider: pool.submit(cli_login_state, provider)
                for provider in cli_login_providers
            }
            if models_future is not None:
                state, models_out, _, models_error = models_future.result()
                agy_models_result = (state, models_out, models_error)
                if state == "ok":
                    model_list = strip_ansi(models_out).strip()
            if skills_future is not None:
                adopted_map, adopted_note = skills_future.result()
            for provider, future in login_futures.items():
                cli_login_states[provider] = future.result()[0]

    if adopted_map is not None:
        print("| スキル | 既定位置のリンク | Antigravity の採用状態 |")
        print("| --- | --- | --- |")
    else:
        print("| スキル | 既定位置のリンク |")
        print("| --- | --- |")
    for name in skill_names:
        src = skills_dir / name
        lstat = link_status(skills_link / name, src, linked_label="✅ 配布先へリンク済み")
        adopted_status = f" | {adopted_map.get(name, '未確認')}" if adopted_map is not None else ""
        print(f"| {name} | {lstat}{adopted_status} |")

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

    print_shared_skills_conflicts(skill_names)
    print_review_diagnostics(
        "antigravity",
        agy_models_result=agy_models_result,
        cli_login_states=cli_login_states or None,
        config=review_config,
        force_refresh=refresh,
    )
    print_runtime_diagnostics("antigravity", repo_root, row["alias"])
    return 0


def _query_cli_version(cmd: str, timeout: int = 10) -> str:
    try:
        res = subprocess.run(
            [cmd, "--version"],
            env=clean_child_env(),
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if res.returncode != 0:
        return ""
    lines = (res.stdout or res.stderr or "").splitlines()
    return lines[0].strip() if lines else ""


def check_opencode(
    repo_root: Path, row: dict[str, str], entries: list[tuple[str, str]], *, refresh: bool = False
) -> int:
    print("**OpenCode スキルの基本確認**\n")
    skills_link = resolve_destination(row["skills_env"], row["skills_default"], row["skills_subdir"])
    if skills_link is None:
        print("OpenCode のスキル導入先を解決できません。", file=sys.stderr)
        return 1
    print(f"対象: `dist/{row['id']}/skills` / global skills: `{skills_link}`\n")

    git_path = shutil.which("git") or ""
    if not git_path:
        print("Git: ❌ 未導入（`brew install git` 等で導入してください）\n")
    elif is_apple_xcrun_git(git_path):
        print(f"Git: ⚠️ `{git_path}`（Apple xcrun シム。サンドボックス内で `xcrun_db` エラーが出やすいため、`brew install git` で Homebrew 版を導入し `PATH` で `/usr/bin` より前に配置することを推奨）\n")
    else:
        print(f"Git: ✅ `{git_path}`\n")

    opencode_bin = resolve_cli("opencode")
    review_cfg: dict | None = None
    needs_agy = False
    try:
        review_cfg = read_config("opencode")
        names = dict.fromkeys(review_cfg["changes"])
        needs_agy = any(reviewer_model(name, "opencode")[0] == "agy" for name in names)
    except (ValueError, OSError):
        review_cfg = None
    agy = resolve_agy() if needs_agy else None

    opencode_version = ""
    agy_models_result: tuple[str, bytes, str] | None = None
    cli_login_states: dict[str, str] = {}
    workers = 2 + int(bool(opencode_bin)) + int(bool(agy))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        opencode_ver_future = (
            pool.submit(_query_cli_version, opencode_bin, 10)
            if opencode_bin
            else None
        )
        claude_login_future = pool.submit(cli_login_state, "claude")
        codex_login_future = pool.submit(cli_login_state, "codex")
        agy_models_future = (
            pool.submit(
                query_agy_models,
                agy,
                timeout=DIAGNOSTIC_AGY_TIMEOUT,
                force_refresh=refresh,
                ttl_seconds=AGY_PROBE_TTL_SECONDS,
            )
            if agy
            else None
        )
        if opencode_ver_future is not None:
            opencode_version = opencode_ver_future.result()
        claude_state, claude_path = claude_login_future.result()
        codex_state, codex_path = codex_login_future.result()
        cli_login_states = {"claude": claude_state, "codex": codex_state}
        if agy_models_future is not None:
            state, models_out, _, models_error = agy_models_future.result()
            agy_models_result = (state, models_out, models_error)

    skills_dir = repo_root / "dist" / row["id"] / "skills"
    skill_names = [name for kind, name in entries if kind == "skills"]
    unlinked_or_conflict: list[str] = []
    print("| スキル | 既定位置のリンク |")
    print("| --- | --- |")
    for name in skill_names:
        src = skills_dir / name
        lstat = link_status(skills_link / name, src, linked_label="✅ 配布先へリンク済み")
        if lstat != "✅ 配布先へリンク済み":
            unlinked_or_conflict.append(name)
        print(f"| {name} | {lstat} |")

    agent_names = [name for kind, name in entries if kind == "agents"]
    if agent_names:
        agents_link = resolve_destination(row["agents_env"], row["agents_default"], row["agents_subdir"])
        if agents_link is None:
            print("OpenCode のエージェント導入先を解決できません。", file=sys.stderr)
            return 1
        print(f"\nglobal agents: `{agents_link}`\n")
        print("| サブエージェント | 既定位置のリンク |")
        print("| --- | --- |")
        for name in agent_names:
            src = repo_root / "dist" / row["id"] / "agents" / name
            lstat = link_status(agents_link / name, src, linked_label="✅ 配布先へリンク済み")
            if lstat != "✅ 配布先へリンク済み":
                unlinked_or_conflict.append(name)
            print(f"| {name} | {lstat} |")

    print("\n### OpenCode・外部委任 CLI\n")
    if not opencode_bin:
        print("- OpenCode CLI: ❌ 未導入（`opencode` が PATH と `~/.local/bin` に見つかりません）")
    elif opencode_version:
        print(f"- OpenCode CLI: ✅ `{opencode_bin}`（{opencode_version}）")
    else:
        print(f"- OpenCode CLI: ⚠️ `{opencode_bin}`（バージョンを取得できませんでした）")

    def _format_delegation_cli(label: str, state: str, path: str | None, login_cmd: str) -> str:
        if state == "not_installed" or not path:
            return f"- {label}: ❌ 未導入（CLI が見つかりません）"
        if state == "logged_in":
            return f"- {label}: ✅ `{path}`（ログイン済み）"
        if state == "needs_login":
            return f"- {label}: ⚠️ `{path}`（未ログイン: `{login_cmd}` を実行してください）"
        return f"- {label}: ⚠️ `{path}`（ログイン状態を確認できません）"

    print(_format_delegation_cli("調査委任（Claude CLI）", claude_state, claude_path, "claude auth login"))
    print(_format_delegation_cli("実装・検査委任（Codex CLI）", codex_state, codex_path, "codex login"))

    print_shared_skills_conflicts(skill_names)
    print_opencode_claude_compat_conflicts(skills_link, skill_names)
    print_runtime_diagnostics("opencode", repo_root, row["alias"])
    print_review_diagnostics(
        "opencode",
        agy_models_result=agy_models_result,
        cli_login_states=cli_login_states,
        config=review_cfg,
        force_refresh=refresh,
    )

    if unlinked_or_conflict:
        print(
            f"\n配置を反映する場合はメイン checkout で `scripts/link-skills.sh --{row['alias']}` を実行してください"
            "（他製品のリンクは維持されます。同名衝突がある場合は内容を確認してください）。"
        )
    return 0


def check_codex(
    repo_root: Path, row: dict[str, str], entries: list[tuple[str, str]], *, refresh: bool = False
) -> int:
    print("**Codex 配布スキルの基本確認**\n")
    skills_link = resolve_destination(row["skills_env"], row["skills_default"], row["skills_subdir"])
    agents_link = resolve_destination(row["agents_env"], row["agents_default"], row["agents_subdir"])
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

    print("| 種類 | 名前 | 配布定義 | ユーザー用配置 |")
    print("| --- | --- | --- | --- |")
    for kind, name in entries:
        src = repo_root / "dist" / row["id"] / kind / name
        if kind == "skills":
            definition = "SKILL.md・openai.yaml" if (src / "agents/openai.yaml").is_file() else "SKILL.md"
            status = link_status(skills_link / name, src)
        else:
            definition = "agent"
            status = codex_agent_status(agents_link / name, src, name, row["alias"])
        print(f"| {kind} | {name} | {definition} | {status} |")

    print(f"\n配置を反映する場合はメイン checkout で `scripts/link-skills.sh --{row['alias']}` を実行してください（他製品のリンクは維持されます）。")
    print_shared_skills_conflicts([name for kind, name in entries if kind == "skills"])
    print_review_diagnostics("codex", force_refresh=refresh)
    print_runtime_diagnostics("codex", repo_root, row["alias"])
    return 0


def _claude_git_tracked_set(repo_root: Path) -> set[str] | None:
    if not shutil.which("git"):
        return None
    res = subprocess.run(
        ["git", "-C", str(repo_root), "ls-files", "-z"],
        env=clean_child_env(strip_git=True),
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
        env=clean_child_env(strip_git=True),
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )
    git_dir = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--path-format=absolute", "--git-dir"],
        env=clean_child_env(strip_git=True),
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


def _claude_codex_login_status(codex_cmd: str) -> tuple[str, str]:
    try:
        res = subprocess.run(
            [codex_cmd, "login", "status"],
            env=clean_child_env(),
            timeout=20,
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown", ""
    if res.returncode < 0:
        return "unknown", ""
    if res.returncode == 0:
        first = ((res.stdout or res.stderr).splitlines() or ["ログイン済み"])[0]
        return "logged_in", first.replace("|", "\\|")
    return "needs_login", ""


def _claude_gh_login_status() -> tuple[bool, str]:
    try:
        res = subprocess.run(
            ["gh", "auth", "status"],
            env=clean_child_env(),
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
        )
    except OSError:
        return False, ""
    if res.returncode == 0:
        return True, _first_line(["gh", "api", "user", "--jq", ".login"])
    return False, ""


def _claude_skill_needs(name: str, providers: set[str]) -> tuple[str, ...]:
    needs = _CLAUDE_SKILL_NEEDS.get(name, ())
    if "codex" in providers:
        return (*needs, "codex", "codex-login")
    return needs


def check_claude(
    repo_root: Path, row: dict[str, str], entries: list[tuple[str, str]], *, refresh: bool = False
) -> int:
    skills_dir = repo_root / "dist" / row["id"] / "skills"
    agents_src = repo_root / "dist" / row["id"] / "agents"
    link_alias = row["alias"]
    link_dir = resolve_destination(row["skills_env"], row["skills_default"], row["skills_subdir"])
    agents_dir = resolve_destination(row["agents_env"], row["agents_default"], row["agents_subdir"])
    if link_dir is None or agents_dir is None:
        print("Claude Code の導入先を解決できません。", file=sys.stderr)
        return 1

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

    try:
        review_cfg = read_config("claude-code")
        providers_by_skill = {
            skill: {reviewer_model(name, "claude-code")[0] for name in review_cfg[phase]}
            for skill, phase in KINDS.items()
        }
    except (ValueError, OSError, KeyError):
        review_cfg = None
        providers_by_skill = {}
        add(
            "review-settings",
            "ng",
            "クロスレビュー担当の設定",
            "読み取れません",
            "review-code-changes, refactor-codebase",
            f"`/configure-reviews` で再設定する（初期化する場合のみ `python3 -I -S -B \"{HERE / 'omni_review.py'}\" reset --product claude-code` を実行する）",
        )

    all_providers = set().union(*providers_by_skill.values())
    providers_by_skill["refactor-codebase"] = all_providers
    needs_gpt = "codex" in all_providers
    codex_users = "設定で GPT（Astra）を選んだレビュー"

    git_path = shutil.which("git") or ""
    codex_path = (resolve_cli("codex") or "") if needs_gpt else ""
    perl_path = shutil.which("perl") or ""
    gh_path = shutil.which("gh") or ""
    agy_path = resolve_agy() if "agy" in all_providers else None

    with ThreadPoolExecutor(max_workers=8) as pool:
        wt_future = pool.submit(_claude_is_worktree, repo_root)
        tracked_future = pool.submit(_claude_git_tracked_set, repo_root)
        git_ver_future = pool.submit(_first_line, ["git", "--version"]) if git_path else None
        codex_ver_future = pool.submit(_first_line, [codex_path, "--version"]) if codex_path else None
        perl_ver_future = pool.submit(_first_line, ["perl", "-e", 'print "perl $^V\n"']) if perl_path else None
        gh_ver_future = pool.submit(_first_line, ["gh", "--version"]) if gh_path else None
        codex_login_future = pool.submit(_claude_codex_login_status, codex_path) if codex_path else None
        gh_login_future = pool.submit(_claude_gh_login_status) if gh_path else None
        agy_models_future = (
            pool.submit(
                query_agy_models,
                agy_path,
                timeout=DIAGNOSTIC_AGY_TIMEOUT,
                force_refresh=refresh,
                ttl_seconds=AGY_PROBE_TTL_SECONDS,
            )
            if agy_path
            else None
        )

        wt_rc = wt_future.result()
        tracked_set = tracked_future.result()
        git_ver = git_ver_future.result() if git_ver_future is not None else ""
        codex_ver = codex_ver_future.result() if codex_ver_future is not None else ""
        perl_ver = perl_ver_future.result() if perl_ver_future is not None else ""
        gh_ver = gh_ver_future.result() if gh_ver_future is not None else ""
        codex_login_res = codex_login_future.result() if codex_login_future is not None else None
        agy_models_result: tuple[str, bytes, str] | None = None
        if agy_models_future is not None:
            agy_state, agy_out, _, agy_err = agy_models_future.result()
            agy_models_result = (agy_state, agy_out, agy_err)

        main_checkout = wt_rc == 1
        if wt_rc == 0:
            link_note = "（git worktree からは削除時にリンク切れになるため、メインの checkout で実行する）"
        elif wt_rc != 1:
            link_note = "（メインの checkout か判定できないため、メインの checkout で実行する）"
        else:
            link_note = ""

        def is_tracked(path: Path) -> bool:
            if tracked_set is None:
                return True
            try:
                rel = path.relative_to(repo_root).as_posix()
            except ValueError:
                return True
            return rel in tracked_set

        if not git_path:
            add("git", "ng", "`git`", "見つかりません", "ほぼすべて", "`brew install git`（または `xcode-select --install`）")
        elif is_apple_xcrun_git(git_path):
            add(
                "git",
                "warn",
                "`git`",
                f"{git_ver or '/usr/bin/git'}（/usr/bin/git は Apple xcrun シム）",
                "ほぼすべて",
                "サンドボックス内で `xcrun_db` エラーが出やすいため、`brew install git` で Homebrew 版を導入し `PATH` で `/usr/bin` より前に配置する",
            )
        else:
            add("git", "ok", "`git`", git_ver or git_path, "ほぼすべて")

        if needs_gpt:
            if codex_path:
                add("codex", "ok", "`codex`", codex_ver or codex_path, codex_users)
            else:
                add("codex", "ng", "`codex`", "見つかりません", codex_users, "`brew install --cask codex` のあと `codex login`")

        if perl_path:
            add("perl", "ok", "`perl`", perl_ver or perl_path, "delegate-implementation")
        else:
            add("perl", "ng", "`perl`", "見つかりません", "delegate-implementation", "`brew install perl`（macOS には標準で入っている）")

        if gh_path:
            add("gh", "ok", "`gh`", gh_ver or gh_path, "list-github-todos, suggest-next-step, delegate-automated-checks")
        else:
            add(
                "gh",
                "ng",
                "`gh`",
                "見つかりません",
                "list-github-todos, suggest-next-step, delegate-automated-checks",
                "`brew install gh` のあと `gh auth login`",
            )

        py_ver = f"Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        if sys.version_info >= (3, 9):
            add("python3", "ok", "`python3`", py_ver, "レビュー、委任、一括整備、magi-planning、rename-files")
        else:
            add("python3", "ng", "`python3`", "3.9 以降が必要です", "レビュー、委任、一括整備、magi-planning、rename-files", "Python 3.9 以降の python3 を PATH に通してください")

        cli_login_states: dict[str, str] = {}
        if codex_login_res is not None:
            codex_state, codex_detail = codex_login_res
            cli_login_states["codex"] = codex_state
            if codex_state == "logged_in":
                add("codex-login", "ok", "Codex のログイン", codex_detail, codex_users)
            elif codex_state == "unknown":
                add("codex-login", "ng", "Codex のログイン", "確認できません", codex_users)
            else:
                codex_login_cmd = "codex login" if shutil.which("codex") else f"{shlex.quote(codex_path)} login"
                add("codex-login", "ng", "Codex のログイン", "未ログイン", codex_users, f"`{codex_login_cmd}`")
        elif needs_gpt:
            cli_login_states["codex"] = "not_installed"

        print("\n## クロスレビューの担当と利用経路")
        print_review_diagnostics(
            "claude-code",
            agy_models_result=agy_models_result,
            cli_login_states=cli_login_states or None,
            config=review_cfg,
            force_refresh=refresh,
        )

        gh_login_res = gh_login_future.result() if gh_login_future is not None else None
        if gh_login_res is not None:
            gh_ok, user = gh_login_res
            if gh_ok:
                add(
                    "gh-login",
                    "ok",
                    "GitHub（gh）のログイン",
                    f"@{user}" if user else "",
                    "list-github-todos, suggest-next-step, delegate-automated-checks",
                )
            else:
                add(
                    "gh-login",
                    "ng",
                    "GitHub（gh）のログイン",
                    "未ログイン",
                    "list-github-todos, suggest-next-step, delegate-automated-checks",
                    "`gh auth login`",
                )

    agent_users = "delegate-codebase-exploration, delegate-implementation, delegate-automated-checks, review-code-changes, refactor-codebase, magi-planning"
    occupied_links: list[Path] = []
    can_link = False

    def record_missing_link(link: Path) -> None:
        nonlocal can_link
        if link.is_symlink() or link.exists():
            occupied_links.append(link)
        else:
            can_link = True

    unlinked_agents = []
    for src in sorted(agents_src.glob("*.md")):
        if not src.is_file() or not is_tracked(src):
            continue
        dest = agents_dir / src.name
        if not is_linked_to(dest, src):
            unlinked_agents.append(src.stem)
            record_missing_link(dest)
    if not unlinked_agents:
        add("agents-link", "ok", f"`{agents_dir}` へのリンク", "すべてリンク済み", agent_users)
    else:
        add("agents-link", "ng", f"`{agents_dir}` へのリンク", f"未リンク: {' '.join(unlinked_agents)}", agent_users)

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
        if not is_linked_to(dest, skill):
            lack.append("links")
            if is_tracked(skill / "SKILL.md"):
                unlinked_skills.append(name)
                record_missing_link(dest)
        providers = providers_by_skill.get(name, set())
        lack.extend(need for need in _claude_skill_needs(name, providers) if need in missing_set)
        if lack:
            blocked.append(f"{name}（{' '.join(lack)}）")
        elif "agy" in providers:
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
        if impl_agent_src.is_file() and not is_linked_to(impl_agent_dest, impl_agent_src):
            guard_issues.append("haiku-implementer.md が配布元と一致していません")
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
            f"- `link-skills.sh --{link_alias}` は、Claude Code 用のスキル・サブエージェントをユーザー用ディレクトリにリンクする（他製品のリンクは維持する）。新しいサブエージェントは次のセッションから使える。\n"
        )
        print("```bash")
        print(link_cmd)
        print("```")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", choices=PRODUCTS, help="対象製品（省略時は配置先または環境変数から自動解決）")
    parser.add_argument("--reviews-only", action="store_true", help="現在のレビュー担当と経路のみを診断する")
    parser.add_argument("--refresh", action="store_true", help="キャッシュを使わず外部 CLI のモデル一覧を再取得する")
    args = parser.parse_args(argv)

    try:
        product = resolve_target_product(args.product)
    except ValueError as error:
        print(f"エラー: {error}", file=sys.stderr)
        return 2

    if args.reviews_only:
        print_review_diagnostics(product, force_refresh=args.refresh)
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
        return check_antigravity(repo_root, row, entries, refresh=args.refresh)
    if product == "codex":
        return check_codex(repo_root, row, entries, refresh=args.refresh)
    if product == "opencode":
        return check_opencode(repo_root, row, entries, refresh=args.refresh)
    return check_claude(repo_root, row, entries, refresh=args.refresh)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
