#!/usr/bin/env python3
"""委任用 worktree を用意し、確認済みの差分を作業ツリーへ反映する。"""
import argparse
import fcntl
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory, mkdtemp

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from git_state import (
    PRODUCTS,
    diff,
    disable_filters,
    git,
    repo_instructions,
    repository,
    rev,
    skills_checkout,
    snapshot,
)

DEFAULT_LINK_DIRS = ("node_modules", ".venv", "venv", "vendor", ".bundle", "Pods")
ARTIFACTS = skills_checkout() / "artifacts" / "delegate-implementation"


def runs_root(product):
    if product not in PRODUCTS:
        raise ValueError(f"未対応の製品です: {product}")
    return ARTIFACTS / product


def link_dependencies(repo, worktree):
    configured = os.environ.get("DELEGATE_IMPL_LINK_DIRS")
    names = {item.strip() for item in configured.split(":") if item.strip()} if configured else set(DEFAULT_LINK_DIRS)
    names = {name for name in names if "/" not in name and name not in (".", "..", ".git")}
    candidates = set()
    for name in sorted(names):
        if (repo / name).is_dir() and not (repo / name).is_symlink():
            candidates.add(name)
    try:
        ignored = git(repo, "status", "--ignored=matching", "--porcelain=v1", "-z")
    except subprocess.CalledProcessError:
        ignored = b""
    for entry in ignored.split(b"\0"):
        if not entry.startswith(b"!! "):
            continue
        rel = os.fsdecode(entry[3:]).rstrip("/")
        path = Path(rel)
        if path.name in names and ".." not in path.parts:
            src = repo / path
            if src.is_dir() and not src.is_symlink():
                candidates.add(path.as_posix())
    linked = []
    for rel in sorted(candidates):
        src = repo / rel
        dst = worktree / rel
        if not dst.exists() and not dst.is_symlink() and dst.parent.is_dir():
            dst.symlink_to(src.resolve())
            linked.append(rel)
    return linked


def write_prompt_template(run, worktree, *, include_instructions=False, lock_command=None):
    sections = [
        "# 実装の依頼",
        "",
        f"- 作業場所（worktree）: `{worktree}`",
    ]
    if lock_command:
        sections.append(f"- ロック（DB・Docker・localhost のテスト用）: `bash \"{lock_command}\" <コマンド>`")
    if include_instructions:
        collected = repo_instructions(worktree)
        if collected:
            blocks = [f"## {rel}\n\n{text.strip()}" for rel, text in collected.items()]
            sections.extend(["", "<project-instructions>", *blocks, "</project-instructions>"])
    sections.extend([
        "",
        "<task>",
        "## 要件・完了条件",
        "",
        "- ",
        "",
        "## 担当ファイル・参考箇所",
        "",
        "- ",
        "",
        "## 確認方法",
        "",
        "- ",
        "</task>",
        "",
    ])
    (run / "prompt.md").write_text("\n".join(sections), encoding="utf-8")


def prepare(directory, product, *, link_deps=False, include_instructions=False, lock_command=None):
    repo = repository(directory)
    head = rev(repo, "HEAD")
    branch = git(repo, "rev-parse", "--symbolic-full-name", "HEAD").decode().strip()
    _, tree = snapshot(repo, literal=True, allow_unmerged=True)
    commit = git(
        repo, "-c", "user.name=delegate-implementation", "-c", "user.email=delegate-implementation@localhost",
        "-c", "commit.gpgSign=false", "commit-tree", tree, "-p", head, "-m", "delegate-implementation base",
    ).decode().strip()
    root = runs_root(product)
    root.mkdir(parents=True, exist_ok=True)
    run = Path(mkdtemp(prefix="run-", dir=root))
    worktree = run / "worktree"
    worktree_created = False
    try:
        git(repo, *disable_filters(repo), "-c", "core.hooksPath=/dev/null", "worktree", "add",
            "--quiet", "--detach", worktree, commit)
        worktree_created = True
        linked = link_dependencies(repo, worktree) if link_deps else []
        state = {
            "product": product,
            "repo": str(repo),
            "head": head,
            "branch": branch,
            "base_commit": commit,
            "base_tree": tree,
            "linked": linked,
        }
        (run / "worktree.json").write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        write_prompt_template(
            run,
            worktree,
            include_instructions=include_instructions,
            lock_command=lock_command,
        )
    except Exception:
        import shutil

        cleanup_failed = False
        if worktree_created:
            try:
                for entry in worktree.iterdir() if worktree.is_dir() else ():
                    if entry.is_symlink():
                        entry.unlink()
                git(repo, *disable_filters(repo), "worktree", "remove", "--force", "--", worktree)
            except (OSError, subprocess.CalledProcessError):
                cleanup_failed = True
        try:
            shutil.rmtree(run)
        except OSError:
            cleanup_failed = True
        if cleanup_failed:
            print(f"準備途中の作業場所が残っています: {run}", file=sys.stderr)
        raise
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
        with TemporaryDirectory(prefix="worktree-apply-index-") as temp:
            index = Path(temp) / "index"
            git(repo, *filters, "read-tree", current, index=index)
            git(repo, *apply_options, "--cached", "-", index=index, input=patch)
            expected = git(repo, *filters, "write-tree", index=index).decode().strip()
        temporary = run / "pending.tmp"
        temporary.write_text(json.dumps({"before": current, "after": expected}) + "\n", encoding="utf-8")
        temporary.replace(pending)
    # 照合済みのバイト列を渡す。適用先のインデックスは更新しない。
    git(repo, *apply_options, "-", input=patch)


def verify_worktree_state(repo, worktree, state):
    if worktree.resolve() != worktree or repository(worktree) != worktree:
        raise ValueError("委任先 worktree の場所が準備時と一致しません")
    if rev(worktree, "HEAD") != state["base_commit"] or git(worktree, "diff", "--cached", "--name-only"):
        raise ValueError("委任先の HEAD またはステージが変わりました。worktree に残った状態を確認してください")
    if git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir") != git(
        worktree, "rev-parse", "--path-format=absolute", "--git-common-dir",
    ):
        raise ValueError("反映先が委任先と同じ Git リポジトリか確認できません")


class UnappliedWorktreeChangesError(ValueError):
    """反映確定後の再照合で worktree に未反映の差分を検出した場合のエラー。"""


def cleanup_worktree(repo, worktree, state, applied, *, discard=False, require_exact_patch=False):
    verify_worktree_state(repo, worktree, state)
    base_tree = state["base_tree"]
    linked = state.get("linked", [])
    _, current_final_tree = snapshot(worktree, literal=True, exclude=linked)
    current_patch = diff(worktree, base_tree, current_final_tree)
    if require_exact_patch:
        if not discard and (not applied.is_file() or applied.read_bytes() != current_patch):
            raise UnappliedWorktreeChangesError(
                "反映後に worktree の内容が変わりました。"
                "worktree.py diff で差分を確認し、不要と判断した場合のみ worktree.py cleanup --discard で破棄してください"
            )
    elif not discard and current_patch and (not applied.is_file() or applied.read_bytes() != current_patch):
        raise ValueError("未反映の差分が残っています。worktree で確認するか --discard で破棄してください")
    for name in linked:
        target = worktree / name
        if target.is_symlink():
            target.unlink()
    git(repo, *disable_filters(repo), "worktree", "remove", *(("--force",) if (current_patch or discard) else ()), "--", worktree)
    print(f"worktree を片づけました ({worktree})")


def inspect(run, command, *, discard=False, cleanup=False):
    state = json.loads((run / "worktree.json").read_text(encoding="utf-8"))
    worktree = run / "worktree"
    repo = Path(state["repo"])
    saved = run / "diff.patch"
    applied = run / "applied.patch"
    if command == "cleanup":
        cleanup_worktree(repo, worktree, state, applied, discard=discard)
        return
    verify_worktree_state(repo, worktree, state)
    base_tree = state["base_tree"]
    linked = state.get("linked", [])
    _, final_tree = snapshot(worktree, literal=True, exclude=linked)
    patch = diff(worktree, base_tree, final_tree)
    if command == "diff":
        if (run / "pending.json").exists():
            raise ValueError("中断した反映があります。差分を更新する前に apply を再試行してください")
        saved.write_bytes(patch)
        print(saved)
    elif command == "apply":
        if applied.exists():
            raise ValueError("反映済みです。作業ツリーを確認してから cleanup を使ってください")
        if not patch or not saved.is_file() or saved.read_bytes() != patch:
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
        if cleanup:
            quoted_run = shlex.quote(str(run))
            try:
                cleanup_worktree(repo, worktree, state, applied, require_exact_patch=True)
            except UnappliedWorktreeChangesError:
                raise
            except subprocess.CalledProcessError as error:
                detail = error.stderr.decode(errors="replace").strip() if error.stderr else str(error)
                raise ValueError(
                    "差分は反映済みですが worktree の片づけに失敗しました。"
                    f"状態を確認して `worktree.py cleanup {quoted_run}`（途中削除で差分が変わっている場合は `--discard` 付き、`.git` が欠けて通らない場合は状態確認後に `git worktree prune` 等で整理）を実行してください"
                    + (f": {detail}" if detail else "")
                ) from error
            except (OSError, ValueError) as error:
                raise ValueError(
                    "差分は反映済みですが worktree の片づけに失敗しました。"
                    f"状態を確認して `worktree.py cleanup {quoted_run}`（途中削除で差分が変わっている場合は `--discard` 付き、`.git` が欠けて通らない場合は状態確認後に `git worktree prune` 等で整理）を実行してください"
                    f": {error}"
                ) from error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    new = commands.add_parser("prepare")
    new.add_argument("--product", choices=PRODUCTS, required=True)
    new.add_argument("--cd", type=Path, default=Path.cwd())
    new.add_argument("--link-deps", action="store_true", help="依存ディレクトリを worktree にリンクする")
    new.add_argument("--include-instructions", action="store_true", help="ルートの指示文書を prompt.md に同梱する")
    new.add_argument("--lock-command", help="prompt.md に記載するロック用スクリプトのパス")
    for command in ("diff", "apply", "cleanup"):
        sub = commands.add_parser(command)
        sub.add_argument("run_dir", type=Path)
        if command == "apply":
            sub.add_argument("--cleanup", action="store_true", help="反映が成功した直後に worktree も片づける")
        if command == "cleanup":
            sub.add_argument("--discard", action="store_true", help="未反映の差分があっても worktree を破棄する")
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            prepare(
                args.cd,
                args.product,
                link_deps=args.link_deps,
                include_instructions=args.include_instructions,
                lock_command=args.lock_command,
            )
        else:
            run = args.run_dir.resolve(strict=True)
            info_file = run / "worktree.json"
            if not info_file.is_file():
                raise ValueError("prepare で作った実行フォルダを指定してください")
            state = json.loads(info_file.read_text(encoding="utf-8"))
            product = state.get("product")
            if product not in PRODUCTS or run.parent != runs_root(product).resolve():
                raise ValueError("prepare で作った実行フォルダを指定してください")
            with (run / "worktree.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                inspect(
                    run,
                    args.command,
                    discard=getattr(args, "discard", False),
                    cleanup=getattr(args, "cleanup", False),
                )
    except subprocess.CalledProcessError as error:
        print("Git の処理に失敗しました: " + error.stderr.decode(errors="replace").strip(), file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        print(f"エラー: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
