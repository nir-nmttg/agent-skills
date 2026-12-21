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
from cli_manifest import command_map, requires_product_flag
from dist_catalog import CatalogError, parse_targets_tsv
from safe_env import (
    GIT_ENV_VARS,
    build_safe_path,
    clean_child_env,
    cli_config_path,
    parse_cli_config,
    resolve_cli,
    resolve_python,
)


def load_config() -> dict:
    cfg_path = cli_config_path()
    data: dict = {}
    if cfg_path.is_file():
        loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError("cli.json の形式が不正です")
        data = loaded
    cli_products = sorted(_load_cli_targets())
    aliases = _load_aliases()
    installed_products = parse_cli_config(data, cli_products) if data else []
    installed_single = installed_products[0] if len(installed_products) == 1 else ""
    python_bin = data.get("python_bin") if isinstance(data.get("python_bin"), str) else ""
    if not python_bin or not Path(python_bin).is_absolute() or not Path(python_bin).is_file():
        python_bin = resolve_python((3, 11)) or resolve_python((3, 9)) or sys.executable
    bash_bin = data.get("bash_bin") if isinstance(data.get("bash_bin"), str) else ""
    if not bash_bin or not Path(bash_bin).is_absolute() or not Path(bash_bin).is_file():
        bash_bin = resolve_cli("bash") or "/bin/bash"
    return {
        "checkout_dir": str(CHECKOUT_DIR),
        "installed_products": installed_products,
        "installed_product": installed_single,
        "cli_products": cli_products,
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
    spec = command_map().get(subcommand)
    if spec is not None and spec.pass_product_env:
        os.environ["AGENT_SKILLS_PRODUCT"] = target_product
    else:
        os.environ.pop("AGENT_SKILLS_PRODUCT", None)


def print_help(config: dict) -> None:
    installed_list = config["installed_products"]
    installed = ", ".join(installed_list) if installed_list else "未設定"
    print("使い方: agent-skills <サブコマンド> [--product <製品>] [引数...]")
    print(f"導入済み CLI 製品: {installed}")
    print(f"checkout: {config['checkout_dir']}")
    print()
    print("サブコマンド:")
    commands = command_map()
    for name in sorted(commands):
        spec = commands[name]
        suffix = f"（{spec.scope} 専用）" if spec.scope not in ("any", "product") else ""
        print(f"  {name:18s} {spec.description}{suffix}")
    print("  version            参照先 checkout と導入済み製品の情報を表示する")
    print("  help               このヘルプを表示する")


def print_version(config: dict) -> None:
    installed_list = config["installed_products"]
    installed = ", ".join(installed_list) if installed_list else "未設定"
    print(f"checkout: {config['checkout_dir']}")
    print(f"commit: {_git_commit()}")
    print(f"installed_products: {installed}")
    print(f"python: {config['python_bin']}")
    print(f"bash: {config['bash_bin']}")


def product_alias(config: dict, product: str) -> str:
    return (config.get("aliases") or {}).get(product, product)


def _load_cli_targets() -> list[str]:
    path = CHECKOUT_DIR / "dist" / "cli-targets.txt"
    if not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    return [line.strip() for line in text.splitlines() if line.strip()]


def _load_aliases() -> dict[str, str]:
    path = CHECKOUT_DIR / "dist" / "targets.tsv"
    if not path.is_file():
        return {}
    try:
        rows = parse_targets_tsv(path)
    except (OSError, UnicodeDecodeError, CatalogError):
        return {}
    return {row["id"]: row["alias"] for row in rows}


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


def _report_no_cli_products() -> int:
    print(
        "エラー: CLI 対象の導入済み製品がありません。"
        "`scripts/link-skills.sh --<製品>`（例: `scripts/link-skills.sh --antigravity`）を実行してください。",
        file=sys.stderr,
    )
    return 1


def _report_ambiguous_product(subcommand: str, installed_products: list[str], extra_args: list[str] | None = None) -> int:
    examples = " / ".join(f"`agent-skills {subcommand} --product {p}`" for p in installed_products)
    hint = ""
    if extra_args and any(arg == "--product" or arg.startswith("--product=") for arg in extra_args):
        hint = "（`--product <製品>` はサブコマンド直後に指定してください）"
    print(
        f"エラー: 複数の CLI 製品が導入されているため対象製品を特定できません（導入済み: {', '.join(installed_products)}）。"
        f"--product を明示してください（例: {examples}）{hint}。",
        file=sys.stderr,
    )
    return 2


def _extract_product_flag(sub_args: list[str]) -> tuple[str | None, list[str]]:
    if not sub_args:
        return None, []
    first = sub_args[0]
    if first == "--product":
        if len(sub_args) < 2 or not sub_args[1] or sub_args[1].startswith("-"):
            raise ValueError("--product の後ろに対象製品を指定してください")
        return sub_args[1], sub_args[2:]
    if first.startswith("--product="):
        value = first.split("=", 1)[1]
        if not value:
            raise ValueError("--product= の後ろに対象製品を指定してください")
        return value, sub_args[1:]
    return None, sub_args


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
    spec = command_map().get(subcommand)
    if spec is None:
        print(f"エラー: 未定義のサブコマンドです: {subcommand}", file=sys.stderr)
        print("利用可能なサブコマンドは `agent-skills help` で確認してください。", file=sys.stderr)
        return 2

    try:
        explicit_product, remaining = _extract_product_flag(sub_args)
    except ValueError as error:
        print(f"エラー: {error}", file=sys.stderr)
        return 2

    interpreter_kind = spec.interpreter
    scope = spec.scope
    rel_path = spec.rel_path
    desc = spec.description
    installed_products = config["installed_products"]
    cli_products = config["cli_products"]

    if explicit_product is not None and explicit_product not in cli_products:
        print(
            f"エラー: --product に指定できない製品です: {explicit_product}（指定可能: {', '.join(cli_products)}）",
            file=sys.stderr,
        )
        return 2

    if scope == "product":
        if any(arg in ("-h", "--help") for arg in remaining):
            default_label = installed_products[0] if len(installed_products) == 1 else "複数導入時は --product 必須"
            opt_hint = " [--refresh] [--reviews-only]" if subcommand == "check-skills" else ""
            print(f"使い方: agent-skills {subcommand} --product <製品>{opt_hint}")
            print(f"説明: {desc}")
            print(f"対象製品: {', '.join(cli_products)}（省略時: {default_label}）")
            return 0
        passthrough: list[str] = []
        positional: list[str] = []
        if subcommand == "check-skills":
            for arg in remaining:
                if arg in ("--refresh", "--reviews-only"):
                    passthrough.append(arg)
                else:
                    positional.append(arg)
        else:
            positional = list(remaining)
        if explicit_product is not None and positional:
            print(f"エラー: --product と位置引数は同時に指定できません。使い方: agent-skills {subcommand} --product <製品>", file=sys.stderr)
            return 2
        if explicit_product is None and len(installed_products) > 1:
            return _report_ambiguous_product(subcommand, installed_products, positional)
        if explicit_product is None and any(
            arg == "--product" or arg.startswith("--product=") for arg in positional
        ):
            print(
                f"エラー: `--product <製品>` はサブコマンド直後に指定してください。"
                f"使い方: agent-skills {subcommand} --product <製品>",
                file=sys.stderr,
            )
            return 2
        if explicit_product is None and len(positional) > 1:
            print(f"使い方: agent-skills {subcommand} --product <製品>", file=sys.stderr)
            return 2
        if explicit_product is not None:
            target_product = explicit_product
        elif len(positional) == 1:
            target_product = positional[0]
            if target_product not in cli_products:
                print(
                    f"エラー: {subcommand} の対象外の製品です: {target_product}（指定可能: {', '.join(cli_products)}）",
                    file=sys.stderr,
                )
                return 2
        elif len(installed_products) == 1:
            target_product = installed_products[0]
        else:
            return _report_no_cli_products()
        if target_product not in installed_products:
            return _report_uninstalled_product(
                config, target_product, f"{target_product} は現在導入されていません。"
            )
        exec_args = passthrough
    elif scope == "any":
        if explicit_product is not None:
            if explicit_product not in installed_products:
                return _report_uninstalled_product(
                    config, explicit_product, f"{explicit_product} は現在導入されていません。"
                )
            target_product = explicit_product
        elif not installed_products:
            return _report_no_cli_products()
        elif requires_product_flag(spec) and len(installed_products) > 1:
            return _report_ambiguous_product(subcommand, installed_products, remaining)
        else:
            target_product = installed_products[0]
        exec_args = remaining
    else:
        if explicit_product is not None and explicit_product != scope:
            print(
                f"エラー: {subcommand} は {scope} 専用のサブコマンドのため --product {explicit_product} は指定できません。",
                file=sys.stderr,
            )
            return 2
        target_product = scope
        if target_product not in installed_products:
            return _report_uninstalled_product(
                config, target_product, f"{subcommand} は {target_product} 向けのサブコマンドです。"
            )
        exec_args = remaining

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


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
