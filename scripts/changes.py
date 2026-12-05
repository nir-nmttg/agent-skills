#!/usr/bin/env python3
"""テストやビルドの前後で作業ツリーを比較する。"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from git_state import PRODUCTS, diff, repository, rev, skills_checkout, snapshot

ARTIFACTS = skills_checkout() / "artifacts" / "delegate-verification"


def runs_root(product):
    if product not in PRODUCTS:
        raise ValueError(f"未対応の製品です: {product}")
    return ARTIFACTS / product


def capture_state(source, product):
    source = source.resolve(strict=True)
    if not source.is_dir():
        raise ValueError("--cd はディレクトリを指定してください")
    try:
        repo = repository(source)
    except subprocess.CalledProcessError:
        repo = None
    state = {"product": product, "directory": str(source)}
    if repo:
        staged, working = snapshot(repo)
        state.update(repo=str(repo), staged=staged, working=working, head=rev(repo, "HEAD"))
    return state


def load_run(run_dir):
    run = run_dir.resolve(strict=True)
    before_file = run / "before.json"
    if not before_file.is_file():
        raise ValueError("prepare で作った実行フォルダを指定してください")
    before = json.loads(before_file.read_text(encoding="utf-8"))
    product = before.get("product")
    if product not in PRODUCTS or run.parent != runs_root(product).resolve():
        raise ValueError("prepare で作った実行フォルダを指定してください")
    return run, before


def prepare(source, product):
    state = capture_state(source, product)
    root = runs_root(product)
    root.mkdir(parents=True, exist_ok=True)
    run = Path(mkdtemp(prefix="run-", dir=root))
    (run / "before.json").write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(run)


def snap(run_dir):
    run, before = load_run(run_dir)
    state = capture_state(Path(before["directory"]), before["product"])
    tmp = run / "before.json.tmp"
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(run / "before.json")
    print(run)


def check(run_dir):
    run, before = load_run(run_dir)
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
    prep = commands.add_parser("prepare")
    prep.add_argument("--product", choices=PRODUCTS, required=True)
    prep.add_argument("--cd", type=Path, default=Path.cwd())
    commands.add_parser("snap").add_argument("run_dir", type=Path)
    commands.add_parser("check").add_argument("run_dir", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            prepare(args.cd, args.product)
            return 0
        if args.command == "snap":
            snap(args.run_dir)
            return 0
        return check(args.run_dir)
    except subprocess.CalledProcessError as error:
        print("Git の確認に失敗しました: " + error.stderr.decode(errors="replace").strip(), file=sys.stderr)
    except (OSError, ValueError) as error:
        print(f"エラー: {error}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
