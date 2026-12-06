"""レビューと委任で使う Git の作業ツリーの記録と共通ヘルパー。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

PRODUCTS = ("claude-code", "codex", "antigravity")
INSTRUCTION_FILES = ("AGENTS.md", "CLAUDE.md", ".claude/CLAUDE.md", "GEMINI.md")


def resolve_product(explicit=None):
    product = explicit or os.environ.get("AGENT_SKILLS_PRODUCT") or ""
    if product not in PRODUCTS:
        if not product:
            raise ValueError(f"製品を --product で指定してください（候補: {', '.join(PRODUCTS)}）")
        raise ValueError(f"未対応の製品です: {product}")
    return product


def resolve_skills_root(start=None):
    """起点パスから親へ 1 パス探索し、(メイン checkout, 直接 checkout か) を返す。"""
    origin = Path(start).resolve() if start is not None else Path(__file__).resolve()
    candidates = [origin, *origin.parents] if origin.is_dir() else list(origin.parents)
    for parent in candidates:
        marker = parent / ".agent-skills-root"
        if marker.is_file() and not marker.is_symlink():
            return parent, True
        pointer = parent / ".agent-skills-checkout"
        if pointer.is_file() and not pointer.is_symlink():
            lines = pointer.read_text(encoding="utf-8").splitlines()
            if not lines or not lines[0].strip():
                raise ValueError("スキル集の参照先が空です。メイン checkout から再リンクしてください")
            target = Path(lines[0].strip())
            if not target.is_absolute():
                raise ValueError(f"スキル集の参照先が絶対パスではありません: {target}")
            if not target.is_dir():
                raise ValueError(f"スキル集のメイン checkout が見つかりません: {target}")
            resolved = target.resolve()
            target_marker = resolved / ".agent-skills-root"
            if not target_marker.is_file() or target_marker.is_symlink():
                raise ValueError(f"スキル集のルートを確認できません: {resolved}")
            return resolved, False
    raise ValueError("スキル集のルートが見つかりません。メイン checkout からリンクしてください")


def skills_checkout():
    root, _ = resolve_skills_root()
    return root


def write_json_atomic(path, data):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def git(directory, *args, index=None, input=None):
    env = dict(os.environ)
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX", "AGENT_SKILLS_PRODUCT"):
        env.pop(name, None)
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    return subprocess.run(
        ["git", "-C", str(directory), "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *map(str, args)],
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
        if not candidate.is_file():
            continue
        try:
            resolved = candidate.resolve(strict=True)
        except OSError:
            continue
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
