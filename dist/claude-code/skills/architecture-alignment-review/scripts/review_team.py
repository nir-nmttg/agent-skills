#!/usr/bin/env python3
"""Claude Code の各レビューで選んだ担当を実行フォルダに記録する。"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from omni_review import KINDS, candidates, reviewers


def read_team(path, kind):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("kind") != kind or data.get("product") != "claude-code":
        raise ValueError("指定された実行記録のスキルと製品を確認してください")
    for key in ("reviewers", "initial_reviewers"):
        names = data.get(key)
        if not isinstance(names, list) or not names or any(name not in candidates("claude-code", kind) for name in names):
            raise ValueError("記録された担当一覧が不正です")
    return data


def freeze(args):
    options = candidates("claude-code", args.skill)
    initial = []
    if args.from_manifest:
        if args.from_manifest.is_file():
            initial = read_team(args.from_manifest, args.skill)["initial_reviewers"]
        elif (args.from_manifest.parent / "prompt.md").is_file():
            # 更新前に開始した工程は当時の組み合わせで再開する。
            initial = ["astra", "fable"] if args.skill == "plan-review" else ["sol", "opus"]
        else:
            raise ValueError("前回のレビュー記録が見つかりません")
    selected = [args.only] if args.only else args.team
    if not selected:
        selected = initial or reviewers("claude-code", args.skill)
    if len(selected) != len(set(selected)) or any(name not in (initial or options) for name in selected):
        raise ValueError("担当は候補の中から重複なく選んでください")
    data = {"version": 1, "product": "claude-code", "kind": args.skill,
            "reviewers": selected, "initial_reviewers": initial or selected}
    with (args.run_dir / "reviewers.json").open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    for name in selected:
        (args.run_dir / name).mkdir(exist_ok=True)
    print("今回の担当: " + "・".join(selected))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("freeze")
    create.add_argument("skill", choices=KINDS)
    create.add_argument("run_dir", type=Path)
    select = create.add_mutually_exclusive_group()
    select.add_argument("--only")
    select.add_argument("--team", action="append")
    create.add_argument("--from", dest="from_manifest", type=Path)
    check = commands.add_parser("validate")
    check.add_argument("skill", choices=KINDS)
    check.add_argument("reviewer")
    check.add_argument("run_dir", type=Path)
    args = parser.parse_args()
    if args.command == "freeze":
        freeze(args)
    elif args.reviewer not in read_team(args.run_dir / "reviewers.json", args.skill)["reviewers"]:
        raise ValueError("指定した担当は今回のレビューに含まれていません")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as error:
        print(f"エラー: {error}", file=sys.stderr)
        sys.exit(1)
