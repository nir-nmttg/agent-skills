"""レビューと委任で使う Git の作業ツリーの記録と共通ヘルパー。"""
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

PRODUCTS = ("claude-code", "codex", "antigravity")
INSTRUCTION_FILES = ("AGENTS.md", "CLAUDE.md", ".claude/CLAUDE.md", "GEMINI.md")


def skills_checkout():
    for parent in Path(__file__).resolve().parents:
        if (parent / ".agent-skills-root").is_file():
            return parent
    raise ValueError("スキル集のルートが見つかりません。メイン checkout からリンクしてください")


def git(directory, *args, index=None, input=None):
    env = dict(os.environ)
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX"):
        env.pop(name, None)
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    return subprocess.run(
        ["git", "-C", str(directory), "-c", "core.fsmonitor=false", *map(str, args)],
        env=env, input=input, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
    ).stdout


def rev(directory, revision):
    return git(directory, "rev-parse", "--verify", "--end-of-options", revision).decode().strip()


def repository(directory):
    return Path(os.fsdecode(git(directory, "rev-parse", "--show-toplevel").rstrip(b"\n"))).resolve()


def disable_filters(repo):
    try:
        keys = git(repo, "config", "--null", "--name-only", "--get-regexp",
                   r"^filter\..*\.(clean|smudge|process|required)$")
    except subprocess.CalledProcessError as error:
        if error.returncode == 1 and not error.stderr:
            return []
        raise
    names = {os.fsdecode(key).rsplit(".", 1)[0] for key in keys.split(b"\0") if key}
    options = []
    for name in sorted(names):
        for key, value in (("clean", ""), ("smudge", ""), ("process", ""), ("required", "false")):
            options.extend(("-c", f"{name}.{key}={value}"))
    return options


def snapshot(repo, *, literal=False, allow_unmerged=False, exclude=()):
    # ステージで追加した ignore 対象も拾い、実際のインデックスは変更しない。
    filters = disable_filters(repo)
    source = Path(os.fsdecode(git(repo, "rev-parse", "--path-format=absolute", "--git-path", "index").rstrip(b"\n")))
    with TemporaryDirectory(prefix="agent-skills-snapshot-") as temp:
        index = Path(temp) / "index"
        index_mtime = None
        if source.is_file():
            index_mtime = source.stat().st_mtime_ns
            shutil.copyfile(source, index)
        else:
            git(repo, *filters, "read-tree", "--empty", index=index)
        unmerged = git(repo, "ls-files", "--unmerged", "-z", index=index)
        if unmerged and not allow_unmerged:
            raise ValueError("ステージに未解決の競合があります。現在の状態を確認してください")
        staged = None if unmerged else git(repo, *filters, "write-tree", index=index).decode().strip()
        entries = git(repo, "ls-files", "-v", "-z", index=index).split(b"\0")
        assumed = b"".join(entry[2:] + b"\0" for entry in entries if entry[:2] == b"h ")
        if assumed:
            git(repo, *filters, "update-index", "--no-assume-unchanged", "-z", "--stdin", index=index, input=assumed)
        # Git uses the index timestamp to detect same-size edits made in the same
        # clock tick. Copying or updating the temporary index must not advance it.
        if index_mtime is not None:
            os.utime(index, ns=(index_mtime, index_mtime))
        git(repo, *filters, "add", "--all", "--", ".", index=index)
        if literal and filters:
            git(repo, *filters, "add", "--renormalize", "--", ".", index=index)
        if exclude:
            git(repo, *filters, "rm", "-r", "--cached", "--ignore-unmatch", "--", *exclude, index=index)
        working = git(repo, *filters, "write-tree", index=index).decode().strip()
        return staged, working


def diff(repo, before, after, *paths):
    return git(repo, "--literal-pathspecs", "diff", "--binary", "--unified=3", "--no-ext-diff", "--no-textconv",
               "--src-prefix=a/", "--dst-prefix=b/", before, after, "--", *paths)


def tree_text(repo, tree, relative, *, max_bytes=512_000):
    entries = git(repo, "--literal-pathspecs", "ls-tree", "-l", "-z", tree, "--", relative).split(b"\0")
    exact = [entry for entry in entries if entry and entry.rsplit(b"\t", 1)[-1] == os.fsencode(relative)]
    if not exact:
        return None
    try:
        mode, kind, oid, size_raw = exact[0].split(b"\t", 1)[0].split()
        size = int(size_raw)
    except ValueError:
        return None
    if mode not in (b"100644", b"100755") or kind != b"blob" or size > max_bytes:
        return None
    data = git(repo, "cat-file", "blob", oid.decode("ascii"))
    if len(data) > max_bytes or b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def repo_instructions(repo, *, tree=None, paths=(), max_bytes=512_000):
    repo = Path(repo).resolve()
    names = set(INSTRUCTION_FILES)
    for path in paths:
        for directory in Path(path).parents:
            names.add((directory / "AGENTS.md").as_posix())
    collected = {}
    for relative in sorted(names):
        if tree:
            content = tree_text(repo, tree, relative, max_bytes=max_bytes)
            if content is not None:
                collected[relative] = content
            continue
        candidate = repo / relative
        if candidate.is_symlink() or not candidate.is_file():
            continue
        resolved = candidate.resolve(strict=True)
        if not resolved.is_relative_to(repo):
            continue
        data = resolved.read_bytes()
        if len(data) > max_bytes or b"\0" in data:
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if text.strip():
            collected[relative] = text
    return collected
