#!/usr/bin/env python3
"""レビューの担当を起動元の製品ごとに保存する。"""
import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile


PRODUCTS = ("claude-code", "codex", "antigravity")
KINDS = {"plan-review": "plan", "implementation-review": "diff", "architecture-alignment-review": "diff"}
DEFAULTS = {"claude-code": ("fable", "opus"), "codex": ("astra", "sol"), "antigravity": ("carbon", "neon")}
TEAMS = {"plan": ("astra", "fable", "carbon"), "diff": ("sol", "opus", "neon")}
# 各製品の従来の明示指定や組み合わせも選べる。
EXTRA = {"claude-code": {"plan": ("sol", "opus"), "diff": ("astra", "fable")},
         "codex": {"plan": ("sol", "terra"), "diff": ("terra", "astra")}}


def candidates(product, kind):
    phase = KINDS[kind]
    native = DEFAULTS[product][0 if phase == "plan" else 1]
    return list(dict.fromkeys((native, *TEAMS[phase], *EXTRA.get(product, {}).get(phase, ()))))


def config_path(product):
    if product not in PRODUCTS:
        raise ValueError("未対応の製品です")
    configured = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    root = configured if configured.is_absolute() else Path.home() / ".config"
    return root / "agent-skills" / "reviews" / (product + ".json")


def validate(product, config):
    if not isinstance(config, dict) or type(config.get("version")) is not int or config["version"] != 1:
        raise ValueError("未知の設定形式です")
    for phase, kind in (("plan", "plan-review"), ("diff", "implementation-review")):
        team = config.get(phase)
        if not isinstance(team, list) or not team or not all(
                isinstance(name, str) and name in candidates(product, kind) for name in team):
            raise ValueError(f"{phase} のレビュー担当が不正です")
        if len(team) != len(set(team)):
            raise ValueError(f"{phase} のレビュー担当が重複しています")
    return config


def read_config(product):
    path = config_path(product)
    try:
        return validate(product, json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        plan, diff = DEFAULTS[product]
        return {"version": 1, "plan": [plan], "diff": [diff]}
    except ValueError as error:
        raise ValueError(f"{path} を読み取れません。omni-review-config で再設定してください: {error}") from error


def reviewers(product, kind):
    return read_config(product)[KINDS[kind]]


def save(product, plan, diff):
    config = validate(product, {"version": 1, "plan": plan, "diff": diff})
    path = config_path(product)
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            json.dump(config, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("show", "team", "candidates", "save", "reset"):
        command = sub.add_parser(action)
        command.add_argument("product", choices=PRODUCTS)
        if action in ("team", "candidates"):
            command.add_argument("kind", choices=KINDS)
        if action == "save":
            command.add_argument("--plan", nargs="+", required=True)
            command.add_argument("--diff", nargs="+", required=True)
    args = parser.parse_args()
    if args.action == "reset":
        config_path(args.product).unlink(missing_ok=True)
    if args.action == "save":
        save(args.product, args.plan, args.diff)
    if args.action == "team":
        print(*reviewers(args.product, args.kind))
    elif args.action == "candidates":
        print(*candidates(args.product, args.kind))
    else:
        print(json.dumps(read_config(args.product), ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        print(f"設定エラー: {error}", file=sys.stderr)
        sys.exit(2)
