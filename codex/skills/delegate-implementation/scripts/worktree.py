#!/usr/bin/env python3
"""委任用 worktree を用意し、確認済みの差分を作業ツリーへ反映する。"""
import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory, mkdtemp

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "implementation-review" / "scripts"))
from git_state import diff, disable_filters, git, repository, rev, snapshot

ARTIFACTS = HERE.parents[3] / "artifacts" / "delegate-implementation"
LEGACY_ARTIFACTS = ARTIFACTS.with_name("luna-implementation")


def prepare(directory):
    repo = repository(directory)
    head = rev(repo, "HEAD")
    branch = git(repo, "rev-parse", "--symbolic-full-name", "HEAD").decode().strip()
    _, tree = snapshot(repo, literal=True, allow_unmerged=True)
    commit = git(
        repo, "-c", "user.name=delegate-implementation", "-c", "user.email=delegate-implementation@localhost",
        "-c", "commit.gpgSign=false", "commit-tree", tree, "-p", head, "-m", "delegate-implementation base",
    ).decode().strip()
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    run = Path(mkdtemp(prefix="run-", dir=ARTIFACTS))
    worktree = run / "worktree"
    git(repo, *disable_filters(repo), "-c", "core.hooksPath=/dev/null", "worktree", "add",
        "--quiet", "--detach", worktree, commit)
    state = {"repo": str(repo), "head": head, "branch": branch, "base_commit": commit, "base_tree": tree}
    (run / "worktree.json").write_text(json.dumps(state, ensure_ascii=False) + "\n", encoding="utf-8")
    print(run)


def apply_patch(repo, run, patch, base_tree, final_tree):
    pending = run / "pending.json"
    filters = disable_filters(repo)
    apply_options = (*filters, "-c", "apply.ignoreWhitespace=no",
                     "apply", "--binary", "--whitespace=nowarn", "-p1")
    _, current = snapshot(repo, literal=True)
    if pending.is_file():
        prior = json.loads(pending.read_text(encoding="utf-8"))
        names = git(repo, "diff", "--name-only", "--no-renames", "-z", base_tree, final_tree, "--")
        paths = [os.fsdecode(name) for name in names.split(b"\0") if name]
        if not diff(repo, prior["after"], current, *paths):
            return
        if diff(repo, prior["before"], current, *paths):
            raise ValueError("中断した反映の結果を自動判定できません。元の差分と現在の内容を照合してください")
    else:
        git(repo, *apply_options, "--check", "-", input=patch)
        with TemporaryDirectory(prefix="luna-apply-index-") as temp:
            index = Path(temp) / "index"
            git(repo, *filters, "read-tree", current, index=index)
            git(repo, *apply_options, "--cached", "-", index=index, input=patch)
            expected = git(repo, *filters, "write-tree", index=index).decode().strip()
        temporary = run / "pending.tmp"
        temporary.write_text(json.dumps({"before": current, "after": expected}) + "\n", encoding="utf-8")
        temporary.replace(pending)
    # 照合済みのバイト列を渡す。適用先のインデックスは更新しない。
    git(repo, *apply_options, "-", input=patch)


def inspect(run, command):
    state = json.loads((run / "worktree.json").read_text(encoding="utf-8"))
    worktree = run / "worktree"
    if worktree.resolve() != worktree or repository(worktree) != worktree:
        raise ValueError("委任先 worktree の場所が準備時と一致しません")
    if rev(worktree, "HEAD") != state["base_commit"] or git(worktree, "diff", "--cached", "--name-only"):
        raise ValueError("委任先の HEAD またはステージが変わりました。worktree に残った状態を確認してください")
    repo = Path(state["repo"])
    if git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir") != git(
        worktree, "rev-parse", "--path-format=absolute", "--git-common-dir",
    ):
        raise ValueError("反映先が委任先と同じ Git リポジトリか確認できません")
    base_tree = state["base_tree"]
    _, final_tree = snapshot(worktree, literal=True)
    patch = diff(worktree, base_tree, final_tree)
    saved = run / "diff.patch"
    applied = run / "applied.patch"
    if command == "diff":
        if (run / "pending.json").exists():
            raise ValueError("中断した反映があります。差分を更新する前に apply を再試行してください")
        saved.write_bytes(patch)
        print(saved)
    elif command == "apply":
        if applied.exists():
            raise ValueError("反映済みです。作業ツリーを確認してから cleanup を使ってください")
        if not patch or saved.read_bytes() != patch:
            raise ValueError("確認した差分と一致しません。diff を取り直してレビューしてください")
        branch = git(repo, "rev-parse", "--symbolic-full-name", "HEAD").decode().strip()
        if branch != state["branch"] or rev(repo, "HEAD") != state["head"]:
            raise ValueError("反映先のブランチまたは HEAD が変わりました。差分を確認してください")
        apply_patch(repo, run, patch, base_tree, final_tree)
        temporary = run / "applied.tmp"
        temporary.write_bytes(patch)
        temporary.replace(applied)
        (run / "pending.json").unlink(missing_ok=True)
        print(applied)
    else:
        if patch and (not applied.is_file() or applied.read_bytes() != patch):
            raise ValueError("未反映の差分が残っています。worktree で確認してください")
        git(repo, *disable_filters(repo), "worktree", "remove", *(("--force",) if patch else ()), "--", worktree)
        print(f"worktree を片づけました ({worktree})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    new = commands.add_parser("prepare")
    new.add_argument("--cd", type=Path, default=Path.cwd())
    for command in ("diff", "apply", "cleanup"):
        commands.add_parser(command).add_argument("run_dir", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            prepare(args.cd)
        else:
            run = args.run_dir.resolve(strict=True)
            run_roots = (ARTIFACTS.resolve(), LEGACY_ARTIFACTS.resolve())
            if run.parent not in run_roots or not (run / "worktree.json").is_file():
                raise ValueError("prepare で作った実行フォルダを指定してください")
            with (run / "worktree.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                inspect(run, args.command)
    except subprocess.CalledProcessError as error:
        print("Git の処理に失敗しました: " + error.stderr.decode(errors="replace").strip(), file=sys.stderr)
        return 1
    except (OSError, ValueError) as error:
        print(f"エラー: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
