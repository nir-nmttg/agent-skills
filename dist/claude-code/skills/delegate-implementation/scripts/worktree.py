#!/usr/bin/env python3
"""委任用 worktree を用意し、確認済みの差分を作業ツリーへ反映する。"""
import argparse
import fcntl
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
from tempfile import mkdtemp

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from git_state import (
    diff,
    disable_filters,
    git,
    repo_instructions,
    repository,
    rev,
    skills_checkout,
    snapshot,
)
from safe_env import CLI_PRODUCTS, PRODUCTS, resolve_product, write_json_atomic

DEFAULT_LINK_DIRS = ("node_modules", ".venv", "venv", "vendor", ".bundle", "Pods")
IGNORED_CACHE_NAMES = frozenset({
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".coverage",
    ".DS_Store",
    ".tox",
    ".nox",
})
ARTIFACTS = skills_checkout() / "artifacts" / "delegate-implementation"


class UnappliedWorktreeChangesError(ValueError):
    """反映確定後の再照合で worktree に未反映の差分を検出した場合のエラー。"""


def cmd_label():
    product = os.environ.get("AGENT_SKILLS_PRODUCT")
    if product == "opencode":
        return "agent-skills delegate"
    return "agent-skills worktree" if product in CLI_PRODUCTS else "worktree.py"


def runs_root(product):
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
    for rel in _parse_ignored_entries(ignored):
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


def _verify_claude_delegate_guard(repo=None):
    """Claude Code 実配布環境で guard.sh 実在と haiku-implementer.md のリンク同一性を検証する。"""
    checkout = skills_checkout()
    dist_claude = checkout / "dist/claude-code"
    if not dist_claude.is_dir():
        return
    expected_agent = dist_claude / "agents/haiku-implementer.md"
    expected_guard = dist_claude / "skills/delegate-implementation/scripts/guard.sh"
    if not expected_agent.is_file() or expected_agent.is_symlink():
        raise ValueError(
            "配布元の haiku-implementer.md が実ファイルとして見つかりません。配布物を確認してください"
        )
    if not expected_guard.is_file() or expected_guard.is_symlink():
        raise ValueError(
            "delegate-implementation の guard.sh が実ファイルとして見つかりません。配布物を確認してください"
        )
    claude_dir = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude"))
    installed_guard = claude_dir / "skills/delegate-implementation/scripts/guard.sh"
    try:
        guard_same = installed_guard.is_file() and os.path.samefile(installed_guard, expected_guard)
    except OSError:
        guard_same = False
    if not guard_same:
        raise ValueError(
            f"{installed_guard} が配布元の guard.sh と一致していません。"
            "scripts/link-skills.sh --claude を実行してください"
        )
    installed_agent = claude_dir / "agents/haiku-implementer.md"
    try:
        agent_same = installed_agent.is_symlink() and os.path.samefile(installed_agent, expected_agent)
    except OSError:
        agent_same = False
    if not agent_same:
        raise ValueError(
            f"{installed_agent} が配布元の haiku-implementer.md と一致していません（管理外の同名エージェントまたは未リンク）。"
            "scripts/link-skills.sh --claude を実行してください"
        )
    # Claude Code はプロジェクト側の .claude/agents/ をユーザー側より優先するため上書き混入を防ぐ
    project_roots = {Path.cwd()}
    if repo is not None:
        project_roots.add(Path(repo))
    for project_root in sorted(project_roots):
        project_agent = project_root / ".claude/agents/haiku-implementer.md"
        if not os.path.lexists(project_agent):
            continue
        try:
            proj_same = os.path.samefile(project_agent, expected_agent)
        except OSError:
            proj_same = False
        if not proj_same:
            raise ValueError(
                f"プロジェクト側に管理外の {project_agent} が存在するため委任を止めました"
            )


def prepare(directory, product, *, link_deps=False, include_instructions=False, lock_command=None, quiet=False):
    repo = repository(directory)
    if product == "claude-code":
        _verify_claude_delegate_guard(repo)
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
        write_json_atomic(run / "worktree.json", state)
        write_prompt_template(
            run,
            worktree,
            include_instructions=include_instructions,
            lock_command=lock_command,
        )
    except Exception:
        cleanup_failed = False
        if worktree_created:
            try:
                _remove_worktree_dir(repo, worktree)
            except (OSError, subprocess.CalledProcessError):
                cleanup_failed = True
        try:
            shutil.rmtree(run)
        except OSError:
            cleanup_failed = True
        if cleanup_failed:
            print(f"準備途中の作業場所が残っています: {run}", file=sys.stderr)
        raise
    if not quiet:
        print(run)
    return run


def _check_patch_state(repo, apply_options, patch):
    try:
        git(repo, *apply_options, "--check", "-", input=patch)
        return "applicable", None
    except subprocess.CalledProcessError as error:
        try:
            git(repo, *apply_options, "--reverse", "--check", "-", input=patch)
            return "already_applied", error
        except subprocess.CalledProcessError:
            return "conflict", error


def apply_patch(repo, patch, run=None):
    apply_options = _apply_options(repo)
    state, error = _check_patch_state(repo, apply_options, patch)
    if state == "already_applied":
        run_arg = f" {shlex.quote(str(run))}" if run is not None else ""
        raise ValueError(
            f"パッチはすでに反映済みの可能性があります。保存済み差分と本体を照合し、反映済みを確認できたら `{cmd_label()} cleanup --discard{run_arg}` で worktree を片づけてください"
        )
    if state != "applicable":
        raise error
    # 適用開始マーカーを書いてから書き込む（中断時の二重適用を防ぐ）
    if run is not None:
        (run / "applying").write_text("in_progress\n", encoding="utf-8")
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


def cleanup_worktree(repo, worktree, state, applied, *, discard=False, require_exact_patch=False):
    verify_worktree_state(repo, worktree, state)
    disable_filters.cache_clear()
    base_tree = state["base_tree"]
    linked = state.get("linked", [])
    _, current_final_tree = snapshot(worktree, literal=True, exclude=linked)
    current_patch = diff(worktree, base_tree, current_final_tree)
    if require_exact_patch:
        if not discard and (not applied.is_file() or applied.read_bytes() != current_patch):
            label = cmd_label()
            raise UnappliedWorktreeChangesError(
                "反映後に worktree の内容が変わりました。"
                f"`{label} diff` で差分を確認し、不要と判断した場合のみ `{label} cleanup --discard` で破棄してください"
            )
    elif not discard and current_patch and (not applied.is_file() or applied.read_bytes() != current_patch):
        raise ValueError("未反映の差分が残っています。worktree で確認するか --discard で破棄してください")
    if not discard:
        uncollected = _find_uncollected_worktree_entries(worktree, linked)
        if uncollected:
            label = cmd_label()
            message = (
                "worktree に未回収の内容が残っているため片づけを止めました（"
                + " / ".join(uncollected)
                + f"）。確認して不要なら `{label} cleanup --discard` で破棄してください"
            )
            if require_exact_patch:
                raise UnappliedWorktreeChangesError("差分は反映済みですが " + message)
            raise ValueError(message)
    _remove_worktree_dir(repo, worktree, linked=linked)
    print(f"worktree を片づけました ({worktree})")


def inspect(run, command, *, discard=False, cleanup=False, stat=False, state=None):
    if state is None:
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
    applying = run / "applying"
    if command == "diff":
        if applying.exists():
            quoted_run = shlex.quote(str(run))
            raise ValueError(
                "中断した反映が残っています。保存済み差分（diff.patch）と本体を照合し、"
                f"反映済みを確認できた場合のみ `{cmd_label()} cleanup --discard {quoted_run}` で片づけてください"
            )
        saved.write_bytes(patch)
        print(saved)
        if stat and patch:
            stat_text = git(
                worktree, "--literal-pathspecs", "diff", "--stat", "--no-color",
                "--no-ext-diff", "--no-textconv", base_tree, final_tree,
            ).decode("utf-8", errors="replace").rstrip("\r\n")
            if stat_text:
                print(stat_text)
    elif command == "apply":
        if applied.exists():
            raise ValueError("反映済みです。作業ツリーを確認してから cleanup を使ってください")
        if not patch or not saved.is_file() or saved.read_bytes() != patch:
            raise ValueError("確認した差分と一致しません。diff を取り直してレビューしてください")
        if git(repo, "ls-files", "--unmerged"):
            raise ValueError("反映先に未解決のマージ競合があります。解消してから再実行してください")
        branch = git(repo, "rev-parse", "--symbolic-full-name", "HEAD").decode().strip()
        if branch != state["branch"] or rev(repo, "HEAD") != state["head"]:
            raise ValueError("反映先のブランチまたは HEAD が変わりました。差分を確認してください")
        if applying.exists():
            quoted_run = shlex.quote(str(run))
            apply_options = _apply_options(repo)
            # 順方向チェックが通るなら未反映なので安全に再適用。順方向が失敗し逆方向のみ通る場合だけ反映済みと確定する。
            patch_state, _ = _check_patch_state(repo, apply_options, patch)
            if patch_state == "already_applied":
                _write_applied_patch(run, applied, patch)
                applying.unlink(missing_ok=True)
                print(applied)
                if cleanup:
                    cleanup_worktree(repo, worktree, state, applied, require_exact_patch=True)
                return
            if patch_state != "applicable":
                raise ValueError(
                    "前回の反映が途中で中断され、部分的に反映された状態です（両側を保持して停止しました）。"
                    f"保存済み差分（diff.patch）と本体を照合し、解消後に `{cmd_label()} cleanup --discard {quoted_run}` で片づけてください"
                )
            applying.unlink(missing_ok=True)
        apply_patch(repo, patch, run=run)
        _write_applied_patch(run, applied, patch)
        applying.unlink(missing_ok=True)
        print(applied)
        if cleanup:
            quoted_run = shlex.quote(str(run))
            try:
                cleanup_worktree(repo, worktree, state, applied, require_exact_patch=True)
            except UnappliedWorktreeChangesError:
                raise
            except (subprocess.CalledProcessError, OSError, ValueError) as error:
                if isinstance(error, subprocess.CalledProcessError):
                    detail = error.stderr.decode(errors="replace").strip() if error.stderr else str(error)
                else:
                    detail = str(error)
                raise ValueError(
                    "差分は反映済みですが worktree の片づけに失敗しました。"
                    f"状態を確認して `{cmd_label()} cleanup {quoted_run}`（途中削除で差分が変わっている場合は `--discard` 付き、`.git` が欠けて通らない場合は状態確認後に `git worktree prune` 等で整理）を実行してください"
                    + (f": {detail}" if detail else "")
                ) from error


def _remove_worktree_dir(repo, worktree, *, linked=None):
    targets = (worktree / name for name in linked) if linked is not None else (worktree.iterdir() if worktree.is_dir() else ())
    for target in targets:
        if target.is_symlink():
            target.unlink()
    git(repo, *disable_filters(repo), "worktree", "remove", "--force", "--", worktree)


def _apply_options(repo):
    return (*disable_filters(repo), "-c", "apply.ignoreWhitespace=no", "apply", "--binary", "--whitespace=nowarn", "-p1")


def _parse_ignored_entries(raw):
    return [os.fsdecode(entry[3:]).rstrip("/") for entry in raw.split(b"\0") if entry.startswith(b"!! ")]


def _write_applied_patch(run, applied, patch):
    temporary = run / "applied.tmp"
    temporary.write_bytes(patch)
    temporary.replace(applied)


def _is_regeneratable_ignored(rel: str) -> bool:
    parts = Path(rel).parts
    for part in parts:
        if part in IGNORED_CACHE_NAMES or part.endswith(".egg-info") or part.endswith(".pyc"):
            return True
    return False


def _find_uncollected_worktree_entries(worktree, linked):
    linked_set = set(linked)
    problems = []
    for name in linked:
        target = worktree / name
        if (target.exists() or target.is_symlink()) and not target.is_symlink():
            problems.append(f"依存リンクが実体へ置き換わっています: {name}")
    status_raw = git(worktree, *disable_filters(worktree), "status", "--ignored=matching", "--porcelain=v1", "-z")
    ignored = []
    for rel in _parse_ignored_entries(status_raw):
        if rel in linked_set or any(rel.startswith(name + "/") for name in linked_set):
            continue
        if _is_regeneratable_ignored(rel):
            continue
        ignored.append(rel)
    if ignored:
        sample = ", ".join(ignored[:5]) + (" ..." if len(ignored) > 5 else "")
        problems.append(f"パッチに含まれない ignore 対象ファイルが残っています: {sample}")
    return problems


def locked_inspect(
    run_dir,
    command,
    *,
    expected_product=None,
    discard=False,
    cleanup=True,
    stat=False,
):
    run = Path(run_dir).resolve(strict=True)
    info_file = run / "worktree.json"
    if not info_file.is_file():
        raise ValueError("prepare で作った実行フォルダを指定してください")
    state = json.loads(info_file.read_text(encoding="utf-8"))
    product = state.get("product")
    if product not in PRODUCTS or run.parent != runs_root(product).resolve():
        raise ValueError("prepare で作った実行フォルダを指定してください")
    if expected_product is not None and product != expected_product:
        raise ValueError(f"対象製品（{expected_product}）と異なる実行フォルダです: {product}")
    with (run / "worktree.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        inspect(
            run,
            command,
            discard=discard,
            cleanup=cleanup,
            stat=stat,
            state=state,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    new = commands.add_parser("prepare")
    new.add_argument("--product", choices=PRODUCTS, help="対象製品（CLI 経由時は省略可）")
    new.add_argument("--cd", type=Path, default=Path.cwd())
    new.add_argument("--link-deps", action="store_true", help="依存ディレクトリを worktree にリンクする")
    new.add_argument("--include-instructions", action="store_true", help="ルートの指示文書を prompt.md に同梱する")
    new.add_argument("--lock-command", help="prompt.md に記載するロック用スクリプトのパス")
    for command in ("diff", "apply", "cleanup"):
        sub = commands.add_parser(command)
        sub.add_argument("run_dir", type=Path)
        if command == "diff":
            sub.add_argument("--stat", action="store_true", help="変更ファイル・行数のサマリーも表示する")
        if command == "apply":
            sub.add_argument("--keep", action="store_true", help="反映後も worktree を片づけずに残す")
        if command == "cleanup":
            sub.add_argument("--discard", action="store_true", help="未反映の差分があっても worktree を破棄する")
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            prepare(
                args.cd,
                resolve_product(args.product),
                link_deps=args.link_deps,
                include_instructions=args.include_instructions,
                lock_command=args.lock_command,
            )
        else:
            locked_inspect(
                args.run_dir,
                args.command,
                expected_product=os.environ.get("AGENT_SKILLS_PRODUCT") or None,
                discard=getattr(args, "discard", False),
                cleanup=not getattr(args, "keep", False),
                stat=getattr(args, "stat", False),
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
