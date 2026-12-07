#!/usr/bin/env python3
"""agent-skills 専用 CLI のディスパッチャ（checkout 正本を直接参照する）。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
CHECKOUT_DIR = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from safe_env import GIT_ENV_VARS, build_safe_path, clean_child_env, cli_config_path, resolve_cli, resolve_python

# 固定許可サブコマンド表: name -> (interpreter_kind, scope, relative_script_path, description)
# scope: "any"（導入済み製品で実行）, "product"（省略可の製品一致確認）, "<製品ID>"（特定製品専用）
SUBCOMMANDS = {
    "review": (
        "python",
        "any",
        "skills/review-changes/scripts/review.py",
        "設計・設計適合・実装レビューの準備・実行・記録を行う",
    ),
    "configure-reviews": (
        "python",
        "any",
        "skills/configure-reviews/scripts/omni_review.py",
        "レビュー担当の設定表示・自動設定・疎通確認・保存・単体復帰を行う",
    ),
    "worktree": (
        "python",
        "codex",
        "skills/delegate-implementation/scripts/worktree.py",
        "実装委任用 worktree の準備・差分確認・反映・片づけを行う",
    ),
    "check-skills": (
        "python",
        "product",
        "skills/check-skills/scripts/check_skills.py",
        "導入済み製品のスキル導入・リンク・CLI 状態を確認する",
    ),
    "list-github-todos": (
        "bash",
        "any",
        "skills/list-github-todos/scripts/github-todo.sh",
        "自分の GitHub Issue・PR・メンション一覧を取得する",
    ),
    "git-pr-state": (
        "bash",
        "any",
        "skills/suggest-next-step/scripts/git-pr-state.sh",
        "現在の Git・PR 状態を読み取り専用で取得する",
    ),
    "update-skills": (
        "bash",
        "product",
        "skills/update-skills/scripts/update.sh",
        "スキル集を更新し導入済み製品のリンクと状態を確認する",
    ),
    "rename-run": (
        "bash",
        "any",
        "skills/rename-files/scripts/new-rename-files-run.sh",
        "rename-files 用の実行フォルダを新規作成する",
    ),
}

PRODUCT_ENV_SUBCOMMANDS = frozenset(
    {
        "review",
        "configure-reviews",
        "worktree",
        "check-skills",
        "update-skills",
    }
)


def load_config() -> dict:
    cfg_path = cli_config_path()
    data: dict = {}
    if cfg_path.is_file():
        loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    cli_products = _load_cli_targets()
    aliases = _load_aliases()
    installed = data.get("installed_product")
    if not isinstance(installed, str) or not installed:
        installed = cli_products[0] if len(cli_products) == 1 else ""
    python_bin = data.get("python_bin") if isinstance(data.get("python_bin"), str) else ""
    if not python_bin or not Path(python_bin).is_absolute() or not Path(python_bin).is_file():
        python_bin = resolve_python((3, 11)) or resolve_python((3, 9)) or sys.executable
    bash_bin = data.get("bash_bin") if isinstance(data.get("bash_bin"), str) else ""
    if not bash_bin or not Path(bash_bin).is_absolute() or not Path(bash_bin).is_file():
        bash_bin = resolve_cli("bash") or "/bin/bash"
    return {
        "checkout_dir": str(CHECKOUT_DIR),
        "installed_product": installed,
        "cli_products": sorted(cli_products),
        "aliases": {p: aliases.get(p, p) for p in cli_products},
        "python_bin": python_bin,
        "bash_bin": bash_bin,
    }


def resolve_script_path(target_product: str, rel_path: str) -> Path | None:
    """checkout 正本スクリプトを直接解決し、見つからなければ dist 側を参照する。"""
    parts = Path(rel_path).parts
    if len(parts) >= 4 and parts[0] == "skills" and parts[2] == "scripts":
        skill_name = parts[1]
        script_name = Path(*parts[3:])
        # 1. ルート共用スクリプト (scripts/<file>)
        root_cand = CHECKOUT_DIR / "scripts" / script_name
        if root_cand.is_file():
            return root_cand
        # 2. スキル固有スクリプト (skills/<skill>/scripts/<file>)
        skill_cand = CHECKOUT_DIR / "skills" / skill_name / "scripts" / script_name
        if skill_cand.is_file():
            return skill_cand
        # 3. 製品固有スクリプト (targets/<product>/skills/<skill>/scripts/<file>)
        target_cand = CHECKOUT_DIR / "targets" / target_product / "skills" / skill_name / "scripts" / script_name
        if target_cand.is_file():
            return target_cand
    dist_cand = CHECKOUT_DIR / "dist" / target_product / rel_path
    if dist_cand.is_file():
        return dist_cand
    return None


def prepare_environment(config: dict, subcommand: str, target_product: str) -> None:
    for key in ("PYTHONPATH", "PYTHONHOME", *GIT_ENV_VARS):
        os.environ.pop(key, None)
    os.environ["PATH"] = build_safe_path(
        os.environ.get("PATH", ""),
        config["python_bin"],
        config["bash_bin"],
    )
    os.environ["PYTHONSAFEPATH"] = "1"
    os.environ["AGENT_SKILLS_PYTHON"] = config["python_bin"]
    os.environ["AGENT_SKILLS_BASH"] = config["bash_bin"]
    if subcommand in PRODUCT_ENV_SUBCOMMANDS:
        os.environ["AGENT_SKILLS_PRODUCT"] = target_product
    else:
        os.environ.pop("AGENT_SKILLS_PRODUCT", None)


def print_help(config: dict) -> None:
    installed = config["installed_product"] or "未設定"
    print("使い方: agent-skills <サブコマンド> [引数...]")
    print(f"導入済み製品: {installed}")
    print(f"checkout: {config['checkout_dir']}")
    print()
    print("サブコマンド:")
    for name in sorted(SUBCOMMANDS):
        _, scope, _, desc = SUBCOMMANDS[name]
        suffix = f"（{scope} 専用）" if scope not in ("any", "product") else ""
        print(f"  {name:18s} {desc}{suffix}")
    print("  version            参照先 checkout と導入済み製品の情報を表示する")
    print("  help               このヘルプを表示する")


def print_version(config: dict) -> None:
    print(f"checkout: {config['checkout_dir']}")
    print(f"commit: {_git_commit()}")
    print(f"installed_product: {config['installed_product'] or '未設定'}")
    print(f"python: {config['python_bin']}")
    print(f"bash: {config['bash_bin']}")


def product_alias(config: dict, product: str) -> str:
    return (config.get("aliases") or {}).get(product, product)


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
    installed = config["installed_product"]
    cli_products = config["cli_products"]

    if scope == "product":
        if any(arg in ("-h", "--help") for arg in sub_args):
            print(f"使い方: agent-skills {subcommand} [product]")
            print(f"説明: {desc}")
            print(f"対象製品: {', '.join(cli_products)}（省略時: {installed}）")
            return 0
        if len(sub_args) > 1:
            print(f"使い方: agent-skills {subcommand} [product]", file=sys.stderr)
            return 2
        target_product = sub_args[0] if sub_args else installed
        if target_product not in cli_products:
            print(
                f"エラー: {subcommand} の対象外の製品です: {target_product}（指定可能: {', '.join(cli_products)}）",
                file=sys.stderr,
            )
            return 2
        if target_product != installed:
            return _report_uninstalled_product(
                config, target_product, f"{target_product} は現在導入されていません。"
            )
        exec_args: list[str] = []
    elif scope == "any":
        target_product = installed
        if target_product not in cli_products:
            print(
                "エラー: CLI 対象の導入済み製品がありません。"
                "`scripts/link-skills.sh --<製品>`（例: `scripts/link-skills.sh --antigravity`）を実行してください。",
                file=sys.stderr,
            )
            return 1
        exec_args = sub_args
    else:
        target_product = scope
        if target_product != installed:
            return _report_uninstalled_product(
                config, target_product, f"{subcommand} は {target_product} 向けのサブコマンドです。"
            )
        exec_args = sub_args

    target_path = resolve_script_path(target_product, rel_path)
    if target_path is None:
        print(f"エラー: 実行先スクリプトが見つかりません: {rel_path}", file=sys.stderr)
        return 1

    prepare_environment(config, subcommand, target_product)
    if interpreter_kind == "python":
        python_bin = config["python_bin"]
        os.execv(python_bin, [python_bin, "-B", "--", str(target_path), *exec_args])
    bash_bin = config["bash_bin"]
    os.execv(bash_bin, [bash_bin, "--", str(target_path), *exec_args])
    return 1


def _load_cli_targets() -> list[str]:
    path = CHECKOUT_DIR / "dist" / "cli-targets.txt"
    if not path.is_file():
        return []
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _load_aliases() -> dict[str, str]:
    path = CHECKOUT_DIR / "dist" / "targets.tsv"
    aliases: dict[str, str] = {}
    if not path.is_file():
        return aliases
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line:
            continue
        cols = line.split("\t")
        if len(cols) >= 2:
            aliases[cols[0]] = cols[1]
    return aliases


def _git_commit() -> str:
    if not (CHECKOUT_DIR / ".git").exists():
        return "archive"
    try:
        out = subprocess.check_output(
            ["git", "-C", str(CHECKOUT_DIR), "rev-parse", "--verify", "HEAD"],
            env=clean_child_env(strip_git=True),
            stderr=subprocess.DEVNULL,
        )
        return out.decode("ascii").strip()
    except (OSError, subprocess.CalledProcessError):
        return "archive"


def _report_uninstalled_product(config: dict, target_product: str, reason: str) -> int:
    alias = product_alias(config, target_product)
    print(f"エラー: {reason}`scripts/link-skills.sh --{alias}` を実行してください。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
