"""レビューと委任で使う Git の作業ツリーの記録と共通ヘルパー。"""
from __future__ import annotations

from collections import Counter
import errno
from functools import lru_cache
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from safe_env import (
    clean_child_env,
    resolve_skills_root,
)

INSTRUCTION_FILES = ("AGENTS.md", "CLAUDE.md", ".claude/CLAUDE.md", "GEMINI.md")
_BATCH_PATH_CHUNK = 200
_CAT_FILE_BATCH_MAX_BYTES = 64 * 1024 * 1024


def skills_checkout() -> Path:
    return resolve_skills_root(HERE)


def git(directory, *args, index=None, input=None):
    extra = {"GIT_INDEX_FILE": str(index)} if index is not None else None
    env = clean_child_env(extra, strip_git=True)
    return subprocess.run(
        ["git", "-C", str(directory), "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *map(str, args)],
        env=env, input=input, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
    ).stdout


def rev(directory, revision):
    return git(directory, "rev-parse", "--verify", "--end-of-options", revision).decode().strip()


def repository(directory):
    return Path(os.fsdecode(git(directory, "rev-parse", "--show-toplevel").rstrip(b"\n"))).resolve()


@lru_cache(maxsize=64)
def _disable_filters_cached(resolved_repo: Path) -> tuple[str, ...]:
    try:
        keys = git(resolved_repo, "config", "--null", "--name-only", "--get-regexp",
                   r"^filter\..*\.(clean|smudge|process|required)$")
    except subprocess.CalledProcessError as error:
        if error.returncode == 1 and not error.stderr:
            return ()
        raise
    names = {os.fsdecode(key).rsplit(".", 1)[0] for key in keys.split(b"\0") if key}
    options = []
    for name in sorted(names):
        for key, value in (("clean", ""), ("smudge", ""), ("process", ""), ("required", "false")):
            options.extend(("-c", f"{name}.{key}={value}"))
    return tuple(options)


def disable_filters(repo):
    return list(_disable_filters_cached(Path(repo).resolve()))


disable_filters.cache_clear = _disable_filters_cached.cache_clear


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


def diff(repo, before, after, *paths, no_renames=False, no_quotepath=False):
    args = []
    if no_quotepath:
        args.extend(("-c", "core.quotepath=false"))
    args.extend(("--literal-pathspecs", "diff", "--no-color", "--binary", "--unified=3", "--no-ext-diff", "--no-textconv"))
    if no_renames:
        args.append("--no-renames")
    args.extend(("--src-prefix=a/", "--dst-prefix=b/", before, after, "--", *paths))
    return git(repo, *args)


def diff_numstat(repo, before, after, *paths, no_renames=False, no_quotepath=False):
    args = []
    if no_quotepath:
        args.extend(("-c", "core.quotepath=false"))
    args.extend(("--literal-pathspecs", "diff", "--no-color", "--no-ext-diff", "--no-textconv"))
    if no_renames:
        args.append("--no-renames")
    args.extend(("--numstat", "-z", before, after, "--", *paths))
    raw = git(repo, *args)
    result = {}
    for record in raw.split(b"\0"):
        if not record:
            continue
        parts = record.split(b"\t", 2)
        if len(parts) != 3:
            continue
        added = parts[0].decode("ascii", errors="replace")
        deleted = parts[1].decode("ascii", errors="replace")
        result[os.fsdecode(parts[2])] = (added, deleted)
    return result


def check_attr_for_tree(repo, tree, attr, paths):
    """固定ツリー上の .gitattributes を使って指定属性を一括評価する。"""
    if not paths:
        return {}
    filters = disable_filters(repo)
    with TemporaryDirectory(prefix="agent-skills-attr-") as temp:
        index = Path(temp) / "index"
        git(repo, *filters, "read-tree", tree, index=index)
        stdin_data = b"".join(os.fsencode(p) + b"\0" for p in paths)
        raw = git(
            repo,
            "check-attr",
            "--cached",
            "--stdin",
            "-z",
            attr,
            "--",
            index=index,
            input=stdin_data,
        )
    parts = raw.split(b"\0")
    result = {}
    i = 0
    while i + 2 < len(parts):
        rel = os.fsdecode(parts[i])
        val = os.fsdecode(parts[i + 2])
        result[rel] = val
        i += 3
    return result


def _cat_file_batch_blobs(repo, oids):
    """OID リストを git cat-file --batch 1 プロセスで一括取得する。"""
    if not oids:
        return {}
    stdin_data = "".join(f"{oid}\n" for oid in oids).encode("ascii")
    raw = git(repo, "cat-file", "--batch", input=stdin_data)
    blobs = {}
    pos = 0
    length = len(raw)
    for oid in oids:
        nl = raw.find(b"\n", pos)
        if nl < 0:
            break
        header = raw[pos:nl].decode("ascii", errors="replace")
        pos = nl + 1
        tokens = header.split()
        if len(tokens) == 2 and tokens[1] == "missing":
            continue
        if len(tokens) < 3:
            break
        try:
            size = int(tokens[2])
        except ValueError:
            break
        data = raw[pos:pos + size]
        pos += size
        if pos < length and raw[pos:pos + 1] == b"\n":
            pos += 1
        blobs[oid] = data
    return blobs


def tree_texts(repo, tree, paths, *, max_bytes=512_000):
    """複数パスを ls-tree と cat-file --batch で一括取得し、(テキスト辞書, 実在パス集合) を返す。"""
    deduped = list(dict.fromkeys(paths))
    if not deduped:
        return {}, set()
    wanted = set(deduped)
    existing = set()
    eligible = []
    for start in range(0, len(deduped), _BATCH_PATH_CHUNK):
        chunk = deduped[start:start + _BATCH_PATH_CHUNK]
        raw = git(repo, "--literal-pathspecs", "ls-tree", "-l", "-z", tree, "--", *chunk)
        for entry in raw.split(b"\0"):
            if not entry or b"\t" not in entry:
                continue
            meta_raw, path_raw = entry.split(b"\t", 1)
            rel = os.fsdecode(path_raw)
            if rel not in wanted:
                continue
            existing.add(rel)
            try:
                mode, kind, oid_raw, size_raw = meta_raw.split()
                size = int(size_raw)
            except ValueError:
                continue
            if mode not in (b"100644", b"100755") or kind != b"blob" or size > max_bytes:
                continue
            eligible.append((rel, oid_raw.decode("ascii"), size))

    if not eligible:
        return {}, existing

    # 重複 OID を排除しつつ、バッチごとにデコード・バイナリ除外して生バイトを即破棄する
    oid_to_rels = {}
    unique_oid_sizes = {}
    for rel, oid, size in eligible:
        oid_to_rels.setdefault(oid, []).append(rel)
        if oid not in unique_oid_sizes:
            unique_oid_sizes[oid] = size
    texts = {}

    def _consume_batch(oids):
        blobs = _cat_file_batch_blobs(repo, oids)
        for oid, data in blobs.items():
            if data is None or len(data) > max_bytes or b"\0" in data:
                continue
            try:
                decoded = data.decode("utf-8")
            except UnicodeDecodeError:
                continue
            for rel in oid_to_rels.get(oid, ()):
                texts[rel] = decoded

    batch_oids = []
    batch_bytes = 0
    for oid, size in unique_oid_sizes.items():
        if batch_oids and batch_bytes + size > _CAT_FILE_BATCH_MAX_BYTES:
            _consume_batch(batch_oids)
            batch_oids = []
            batch_bytes = 0
        batch_oids.append(oid)
        batch_bytes += size
    if batch_oids:
        _consume_batch(batch_oids)

    return texts, existing


def _is_git_worktree(repo_resolved: Path) -> bool:
    if os.path.lexists(repo_resolved / ".git"):
        return True
    try:
        top = repository(repo_resolved)
    except (OSError, subprocess.CalledProcessError):
        return False
    return repo_resolved.is_relative_to(top)


def filter_worktree_readable_paths(repo: Path | str, rels: list[str] | tuple[str, ...], *, strict: bool = False) -> list[str]:
    """作業ツリーから安全に読める相対パスのみを許可リストで選別する。

    - .git 不含・全階層非 symlink・lstat 通常ファイル・resolve() 後相対パス完全一致を確認
    - Git 作業ツリー内では `git --literal-pathspecs ls-files -z --cached --others --exclude-standard` の
      完全一致に含まれるファイルのみ許可する（.gitignore 対象・サブモジュール内・.git 配下を除外）
    """
    if not rels:
        return []
    repo_resolved = Path(repo).resolve()
    structural_ok: list[str] = []
    for raw_rel in rels:
        rel_path = Path(raw_rel)
        if rel_path.is_absolute() or not rel_path.parts or ".." in rel_path.parts or ".git" in rel_path.parts:
            if strict:
                raise ValueError(f"読み取り許可外のパスです: {raw_rel}")
            continue
        current = repo_resolved
        has_symlink = False
        for part in rel_path.parts:
            current = current / part
            if current.is_symlink():
                has_symlink = True
                break
        if has_symlink:
            if strict:
                raise ValueError(f"シンボリックリンク経由のファイルは読めません: {raw_rel}")
            continue
        try:
            st = current.lstat()
            if not stat.S_ISREG(st.st_mode):
                if strict:
                    raise ValueError(f"通常ファイルではありません: {raw_rel}")
                continue
            resolved = current.resolve(strict=True)
        except OSError as error:
            if strict:
                raise ValueError(f"ファイルが見つかりません: {raw_rel}") from error
            continue
        if not resolved.is_relative_to(repo_resolved) or resolved.relative_to(repo_resolved).as_posix() != raw_rel:
            if strict:
                raise ValueError(f"checkout 外または別パスを指すファイルは読めません: {raw_rel}")
            continue
        structural_ok.append(raw_rel)

    if not structural_ok:
        return []

    if _is_git_worktree(repo_resolved):
        try:
            raw = git(
                repo_resolved,
                "--literal-pathspecs",
                "ls-files",
                "-z",
                "--cached",
                "--others",
                "--exclude-standard",
                "--",
                *structural_ok,
            )
        except (OSError, subprocess.CalledProcessError) as error:
            if strict:
                raise ValueError(f"Git 許可リストの確認に失敗しました: {error}") from error
            return []
        allowed_set = {os.fsdecode(item) for item in raw.split(b"\0") if item}
        permitted: list[str] = []
        for rel in structural_ok:
            if rel in allowed_set:
                permitted.append(rel)
            elif strict:
                raise ValueError(f"読み取り許可外のファイルです（.gitignore 対象または管理外/サブモジュール）: {rel}")
        return permitted

    return structural_ok


def repo_instruction_paths(paths=()):
    """対象パスに関連するリポジトリ指示ファイルの候補相対パス一覧を返す。"""
    names = set(INSTRUCTION_FILES)
    for path in paths:
        for directory in Path(path).parents:
            names.add((directory / "AGENTS.md").as_posix())
    return sorted(names)


def repo_instructions(repo, *, tree=None, paths=(), max_bytes=512_000, tree_texts_fn=None):
    repo = Path(repo).resolve()
    sorted_names = repo_instruction_paths(paths)
    if tree:
        reader = tree_texts if tree_texts_fn is None else tree_texts_fn
        texts, _ = reader(repo, tree, sorted_names, max_bytes=max_bytes)
        return {rel: texts[rel] for rel in sorted_names if rel in texts}
    collected = {}
    for relative in filter_worktree_readable_paths(repo, sorted_names, strict=False):
        candidate = repo / relative
        try:
            data = candidate.read_bytes()
        except OSError:
            continue
        if len(data) > max_bytes or b"\0" in data:
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if text.strip():
            collected[relative] = text
    return collected


def tracked_scope_files(repo: Path, scopes: list[str]) -> tuple[list[str], Counter[str]]:
    """Git の通常ファイルだけを列挙する。ディレクトリ指定をパターンとして解釈しない。"""
    raw = git(repo, "--literal-pathspecs", "ls-files", "--stage", "-z", "--", *scopes)
    paths = []
    skipped: Counter[str] = Counter()
    for entry in raw.split(b"\0"):
        if not entry:
            continue
        header, name = entry.split(b"\t", 1)
        mode, _, stage = header.split()
        if stage != b"0":
            raise ValueError(f"調査範囲に未解決の競合があります: {os.fsdecode(name)}")
        if mode not in (b"100644", b"100755"):
            skipped["リンク・サブモジュール"] += 1
            continue
        try:
            paths.append(name.decode("utf-8"))
        except UnicodeDecodeError:
            skipped["非 UTF-8 パス"] += 1
    return paths, skipped


def read_worktree_file(repo: Path, relative: str, max_bytes: int) -> bytes | None:
    """各階層をリンク追跡なしで開き、作業ツリー上の通常ファイルを上限内で読む。"""
    path = Path(relative)
    if path.is_absolute() or not path.parts or ".." in path.parts or ".git" in path.parts:
        raise ValueError(f"読み取り許可外のパスです: {relative}")
    flags = os.O_RDONLY | os.O_NOFOLLOW
    directory = os.open(repo, flags | os.O_DIRECTORY)
    try:
        for part in path.parts[:-1]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = child
        if not stat.S_ISREG(os.stat(path.name, dir_fd=directory, follow_symlinks=False).st_mode):
            return None
        fd = os.open(path.name, flags | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            return stream.read(max_bytes + 1)
    except OSError as error:
        if error.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP):
            return None
        raise
    finally:
        os.close(directory)
