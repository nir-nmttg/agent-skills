#!/usr/bin/env python3
"""agent-skills 専用 CLI の 2 段目ディスパッチャ（Python 3.9 互換）。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import sys

# 固定許可サブコマンド表: name -> (interpreter_kind, scope, relative_script_path, description)
SUBCOMMANDS = {
    "workflow": (
        "python",
        "latest",
        "skills/refactor-codebase/scripts/workflow.py",
        "一括リファクタリングの工程を管理する",
    ),
    "review": (
        "python",
        "latest",
        "skills/review-changes/scripts/review.py",
        "設計・差分・設計適合レビューの準備・実行・記録を行う",
    ),
    "configure-reviews": (
        "python",
        "latest",
        "skills/configure-reviews/scripts/omni_review.py",
        "レビュー担当の設定を表示・保存・初期化する",
    ),
    "probe-reviews": (
        "python",
        "latest",
        "skills/configure-reviews/scripts/probe.py",
        "外部レビュー CLI の接続と認証状態を確認する",
    ),
    "worktree": (
        "python",
        "latest",
        "skills/delegate-implementation/scripts/worktree.py",
        "実装委任用 worktree の準備・差分確認・反映を行う",
    ),
    "changes": (
        "python",
        "latest",
        "skills/delegate-verification/scripts/changes.py",
        "検証委任の前後で作業ツリーの変更有無を比較する",
    ),
    "check-skills": (
        "bash",
        "product",
        "skills/check-skills/scripts/check.sh",
        "指定製品のスキル導入・リンク・CLI 状態を確認する",
    ),
    "list-github-todos": (
        "bash",
        "latest",
        "skills/list-github-todos/scripts/github-todo.sh",
        "自分の GitHub Issue・PR・メンション一覧を取得する",
    ),
    "git-pr-state": (
        "bash",
        "latest",
        "skills/suggest-next-step/scripts/git-pr-state.sh",
        "現在の Git・PR 状態を読み取り専用で取得する",
    ),
    "hydrogen": (
        "python",
        "antigravity",
        "skills/delegate-exploration/scripts/run_hydrogen.py",
        "Antigravity の Hydrogen ワーカーを起動する",
    ),
    "update-skills": (
        "bash",
        "product",
        "skills/update-skills/scripts/update.sh",
        "スキル集を更新し指定製品のリンクと状態を確認する",
    ),
    "rename-run": (
        "bash",
        "latest",
        "skills/rename-files/scripts/new-rename-files-run.sh",
        "rename-files 用の実行フォルダを作成する",
    ),
}

# include_skills 絞り込み配布時に同一スクリプトを他スキルから解決するための代替候補
FALLBACK_PATHS = {
    "review": (
        "skills/review-plan/scripts/review.py",
        "skills/review-architecture/scripts/review.py",
    ),
    "hydrogen": (
        "skills/delegate-implementation/scripts/run_hydrogen.py",
        "skills/delegate-verification/scripts/run_hydrogen.py",
        "skills/refactor-codebase/scripts/run_hydrogen.py",
    ),
}

DANGEROUS_ENV_KEYS = (
    "BASH_ENV",
    "ENV",
    "CDPATH",
    "IFS",
    "SHELLOPTS",
    "BASHOPTS",
    "PS4",
    "GIT_EXEC_PATH",
    "GIT_EXTERNAL_DIFF",
    "GIT_CONFIG",
    "GIT_CONFIG_GLOBAL",
    "GIT_CONFIG_SYSTEM",
    "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG_COUNT",
    "NODE_OPTIONS",
)
DANGEROUS_ENV_PREFIXES = (
    "BASH_FUNC_",
    "PYTHON",
    "GIT_CONFIG_KEY_",
    "GIT_CONFIG_VALUE_",
    "DYLD_",
    "LD_",
)


def is_within(path: Path, ancestor: Path) -> bool:
    try:
        path.relative_to(ancestor)
        return True
    except ValueError:
        return False


def nearest_git_root(cwd: Path) -> Path | None:
    for candidate in (cwd, *cwd.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def _is_broad_root(candidate: Path) -> bool:
    """システムルート（/）や $HOME 自身・その祖先ディレクトリを除外対象から外す。"""
    if candidate == candidate.parent:
        return True
    try:
        home = Path.home()
        home_resolved = home.resolve()
        if is_within(home, candidate) or is_within(home_resolved, candidate):
            return True
    except (OSError, RuntimeError):
        pass
    return False


def forbidden_workspace_roots() -> list[Path]:
    roots: list[Path] = []
    try:
        cwd = Path.cwd()
        cwd_resolved = cwd.resolve()
        for base in (cwd, cwd_resolved):
            if not _is_broad_root(base):
                roots.append(base)
            git_root = nearest_git_root(base)
            if git_root is not None:
                if not _is_broad_root(git_root):
                    roots.append(git_root)
                try:
                    git_resolved = git_root.resolve()
                    if not _is_broad_root(git_resolved):
                        roots.append(git_resolved)
                except OSError:
                    pass
    except OSError:
        pass
    return roots


def is_safe_path_dir(
    raw_dir: str,
    forbidden_roots: list[Path],
    euid: int,
    *,
    check_workspace: bool = True,
) -> bool:
    if not raw_dir or not raw_dir.startswith("/"):
        return False
    candidate = Path(raw_dir)
    try:
        resolved = candidate.resolve(strict=True)
        st = os.stat(resolved)
    except OSError:
        return False
    if not stat.S_ISDIR(st.st_mode):
        return False
    if st.st_uid not in (0, euid):
        return False
    if st.st_mode & 0o002:
        return False
    if st.st_uid != euid and (st.st_mode & 0o020):
        return False
    if check_workspace:
        for root in forbidden_roots:
            if is_within(candidate, root) or is_within(resolved, root):
                return False
    return True


def build_safe_path(caller_path: str, python_bin: str, bash_bin: str) -> str:
    euid = os.geteuid()
    forbidden = forbidden_workspace_roots()
    trusted_dirs = [
        str(Path(python_bin).parent),
        str(Path(bash_bin).parent),
        "/usr/bin",
        "/bin",
    ]
    result: list[str] = []
    seen: set[str] = set()
    # 呼び出し元の安全ディレクトリ順序（例: /opt/homebrew/bin > /usr/bin）を保つ
    for entry in caller_path.split(os.pathsep):
        if entry and entry not in seen and is_safe_path_dir(entry, forbidden, euid, check_workspace=True):
            seen.add(entry)
            result.append(entry)
    # 信頼済みシステムディレクトリが不足していればワークスペース除外なしで補完する
    for entry in trusted_dirs:
        if entry and entry not in seen and is_safe_path_dir(entry, forbidden, euid, check_workspace=False):
            seen.add(entry)
            result.append(entry)
    return os.pathsep.join(result)


def sanitize_environment(config: dict) -> None:
    caller_path = os.environ.get("PATH", "")
    os.environ["AGENT_SKILLS_CALLER_PATH"] = caller_path

    for key in DANGEROUS_ENV_KEYS:
        os.environ.pop(key, None)
    for key in [k for k in os.environ if k.startswith(DANGEROUS_ENV_PREFIXES)]:
        os.environ.pop(key, None)

    python_bin = config["python_bin"]
    bash_bin = config["bash_bin"]
    os.environ["PATH"] = build_safe_path(caller_path, python_bin, bash_bin)
    os.environ["AGENT_SKILLS_PYTHON"] = python_bin
    os.environ["AGENT_SKILLS_BASH"] = bash_bin
    os.environ["AGENT_SKILLS_RUNTIME_DIR"] = config["runtime_dir"]


def load_config() -> dict:
    config_path = Path(__file__).resolve().parent / "config.json"
    if config_path.is_symlink() or not config_path.is_file():
        raise ValueError(f"ランタイム設定が見つかりません: {config_path}")
    data = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("ランタイム設定の形式が不正です")
    for key in (
        "runtime_dir",
        "checkout_dir",
        "python_bin",
        "bash_bin",
        "generation",
        "commit",
        "cli_products",
        "installed_products",
        "aliases",
    ):
        if key not in data:
            raise ValueError(f"ランタイム設定に必須キーがありません: {key}")
    return data


def resolve_snapshot_script(product_root: Path, subcommand: str, rel_path: str) -> Path | None:
    """シンボリックリンクを含まない通常ファイルとしてスナップショット内実行先を検証する。"""
    candidates = (rel_path, *FALLBACK_PATHS.get(subcommand, ()))
    for rel in candidates:
        parts = Path(rel).parts
        if not parts or any(part in ("", ".", "..") for part in parts):
            continue
        cursor = product_root
        has_symlink = False
        for part in parts:
            cursor = cursor / part
            if cursor.is_symlink():
                has_symlink = True
                break
        if has_symlink or not cursor.is_file():
            continue
        resolved = cursor.resolve()
        if is_within(resolved, product_root):
            return resolved
    return None


def print_help(config: dict) -> None:
    cli_products = ", ".join(config["cli_products"])
    print("使い方: agent-skills <サブコマンド> [引数...]")
    print("")
    print("サブコマンド:")
    for name, (_, scope, _, desc) in SUBCOMMANDS.items():
        usage = f"{name} <product>" if scope == "product" else name
        print(f"  {usage:<24} {desc}")
    print(f"  {'help':<24} このヘルプを表示する")
    print(f"  {'version':<24} スナップショット世代と配置情報を表示する")
    print("")
    print(f"対象製品 (<product>): {cli_products}")


def print_version(config: dict) -> None:
    installed = ", ".join(config["installed_products"]) or "(なし)"
    print(f"generation: {config['generation']}")
    print(f"commit: {config['commit']}")
    print(f"installed_products: {installed}")
    print(f"latest_product: {config.get('latest_product') or '(なし)'}")
    print(f"runtime_dir: {config['runtime_dir']}")
    print(f"checkout_dir: {config['checkout_dir']}")


def product_alias(config: dict, product: str) -> str:
    aliases = config.get("aliases") or {}
    return aliases.get(product, product)


def main(argv: list[str]) -> int:
    try:
        config = load_config()
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"エラー: {error}", file=sys.stderr)
        return 1

    if not argv or argv[0] in ("help", "-h", "--help"):
        print_help(config)
        return 0
    if argv[0] == "version":
        if len(argv) > 1:
            print("使い方: agent-skills version", file=sys.stderr)
            return 2
        print_version(config)
        return 0

    subcommand = argv[0]
    sub_args = argv[1:]
    entry = SUBCOMMANDS.get(subcommand)
    if entry is None:
        print(f"エラー: 未定義のサブコマンドです: {subcommand}", file=sys.stderr)
        print("利用可能なサブコマンドは `agent-skills help` で確認してください。", file=sys.stderr)
        return 2

    interpreter_kind, scope, rel_path, desc = entry
    installed_products = config["installed_products"]
    cli_products = config["cli_products"]

    if scope == "product":
        if any(arg in ("-h", "--help") for arg in sub_args):
            print(f"使い方: agent-skills {subcommand} <product>")
            print(f"説明: {desc}")
            print(f"対象製品: {', '.join(cli_products)}")
            return 0
        if len(sub_args) != 1:
            print(f"使い方: agent-skills {subcommand} <product>", file=sys.stderr)
            return 2
        target_product = sub_args[0]
        if target_product not in cli_products:
            print(
                f"エラー: {subcommand} の対象外の製品です: {target_product}（指定可能: {', '.join(cli_products)}）",
                file=sys.stderr,
            )
            return 2
        if target_product not in installed_products:
            alias = product_alias(config, target_product)
            print(
                f"エラー: {target_product} は現在のスナップショットに導入されていません。"
                f"メイン checkout で `scripts/link-skills.sh --{alias}` を実行してください。",
                file=sys.stderr,
            )
            return 1
        exec_args: list[str] = []
    elif scope == "latest":
        target_product = config.get("latest_product") or ""
        if not target_product or target_product not in installed_products:
            print("エラー: CLI 対象の導入済み製品がありません。`scripts/link-skills.sh` を再実行してください。", file=sys.stderr)
            return 1
        exec_args = sub_args
    else:
        target_product = scope
        if target_product not in installed_products:
            alias = product_alias(config, target_product)
            print(
                f"エラー: {subcommand} は {target_product} 向けのサブコマンドです。"
                f"メイン checkout で `scripts/link-skills.sh --{alias}` を実行してください。",
                file=sys.stderr,
            )
            return 1
        exec_args = sub_args

    runtime_dir = Path(config["runtime_dir"]).resolve()
    dist_dir = runtime_dir / "dist"
    raw_product_root = dist_dir / target_product
    if dist_dir.is_symlink() or raw_product_root.is_symlink() or not raw_product_root.is_dir():
        print(f"エラー: スナップショット内の製品ディレクトリが不正です: dist/{target_product}", file=sys.stderr)
        return 1
    product_root = raw_product_root.resolve()
    if not is_within(product_root, runtime_dir):
        print(f"エラー: スナップショット外を参照しています: dist/{target_product}", file=sys.stderr)
        return 1
    target_path = resolve_snapshot_script(product_root, subcommand, rel_path)
    if target_path is None:
        print(f"エラー: スナップショット内の実行先が見つかりません: dist/{target_product}/{rel_path}", file=sys.stderr)
        return 1

    sanitize_environment(config)
    if interpreter_kind == "python":
        python_bin = config["python_bin"]
        os.execv(python_bin, [python_bin, "-I", "-S", "-B", "--", str(target_path), *exec_args])
    bash_bin = config["bash_bin"]
    os.execv(bash_bin, [bash_bin, "-p", "--", str(target_path), *exec_args])
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
