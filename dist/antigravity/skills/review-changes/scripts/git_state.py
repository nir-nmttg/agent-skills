"""レビューと委任で使う Git の作業ツリーの記録と共通ヘルパー。"""
from __future__ import annotations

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


def resolve_skills_root(start=None) -> Path:
    """起点パスから親へ 1 パス探索し、メイン checkout のルートを返す。"""
    origin = Path(start).resolve() if start is not None else Path(__file__).resolve()
    candidates = [origin, *origin.parents] if origin.is_dir() else list(origin.parents)
    for parent in candidates:
        marker = parent / ".agent-skills-root"
        if marker.is_file() and not marker.is_symlink():
            return parent
    raise ValueError("スキル集のルートが見つかりません。メイン checkout からリンクしてください")


def skills_checkout() -> Path:
    return resolve_skills_root()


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


_BATCH_PATH_CHUNK = 200
_CAT_FILE_BATCH_MAX_BYTES = 64 * 1024 * 1024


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


def tree_text(repo, tree, relative, *, max_bytes=512_000):
    texts, _ = tree_texts(repo, tree, [relative], max_bytes=max_bytes)
    return texts.get(relative)


def repo_instructions(repo, *, tree=None, paths=(), max_bytes=512_000):
    repo = Path(repo).resolve()
    names = set(INSTRUCTION_FILES)
    for path in paths:
        for directory in Path(path).parents:
            names.add((directory / "AGENTS.md").as_posix())
    sorted_names = sorted(names)
    if tree:
        texts, _ = tree_texts(repo, tree, sorted_names, max_bytes=max_bytes)
        return {rel: texts[rel] for rel in sorted_names if rel in texts}
    collected = {}
    for relative in sorted_names:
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
