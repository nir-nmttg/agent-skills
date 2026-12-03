#!/usr/bin/env python3
"""テストやビルドの前後で作業ツリーを比較する。"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "implementation-review" / "scripts"))
from git_state import diff, git, repository, rev, snapshot

ARTIFACTS = HERE.parents[3] / "artifacts" / "delegate-verification"
LEGACY_ARTIFACTS = ARTIFACTS.with_name("luna-check")


def prepare(source):
    source = source.resolve(strict=True)
    if not source.is_dir():
        raise ValueError("--cd はディレクトリを指定してください")
    try:
        repo = repository(source)
    except subprocess.CalledProcessError:
        repo = None
    state = {"directory": str(source)}
    if repo:
        staged, working = snapshot(repo)
        state.update(repo=str(repo), staged=staged, working=working, head=rev(repo, "HEAD"))
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    run = Path(mkdtemp(prefix="run-", dir=ARTIFACTS))
    (run / "before.json").write_text(json.dumps(state, ensure_ascii=False) + "\n", encoding="utf-8")
    print(run)


def check(run):
    run = run.resolve(strict=True)
    if run.parent not in (ARTIFACTS.resolve(), LEGACY_ARTIFACTS.resolve()):
        raise ValueError("prepare で作った実行フォルダを指定してください")
    before = json.loads((run / "before.json").read_text(encoding="utf-8"))
    if "repo" not in before:
        print("Git の作業ツリーの変化は未確認です")
        return 0
    if "staged" not in before:
        raise ValueError("現在のスキルで prepare を実行し、確認前の記録を取り直してください")
    repo = Path(before["repo"])
    if rev(repo, "HEAD") != before["head"]:
        raise ValueError("確認開始後に HEAD が変わっています")
    staged, working = snapshot(repo)
    changed = False
    for next_tree, field, name, label in (
        (working, "working", "changes.patch", "作業ツリー"),
        (staged, "staged", "staged.patch", "ステージ"),
    ):
        destination = run / name
        destination.write_bytes(diff(repo, before[field], next_tree))
        if before[field] != next_tree:
            print(f"確認中に{label}が変わりました ({destination})")
            changed = True
    if not changed:
        print("確認中に作業ツリーやステージの変化はありません")
    return int(changed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare").add_argument("--cd", type=Path, default=Path.cwd())
    commands.add_parser("check").add_argument("run_dir", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            prepare(args.cd)
            return 0
        return check(args.run_dir)
    except subprocess.CalledProcessError as error:
        print("Git の確認に失敗しました: " + error.stderr.decode(errors="replace").strip(), file=sys.stderr)
    except (OSError, ValueError) as error:
        print(f"エラー: {error}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
