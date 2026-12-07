#!/usr/bin/env python3
"""レビュー用の Git 範囲検証・差分収集・生成物除外・パッチ分割・サマリ生成（Python 3.9 互換）。"""
from __future__ import annotations

import fnmatch
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Iterable, NamedTuple

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from git_state import (
    check_attr_for_tree,
    diff as git_diff,
    diff_numstat as git_diff_numstat,
    git as run_git,
    repository,
    rev as git_rev,
    snapshot,
)

DIFF_PATH_CHUNK = 200
_HUNK_HEADER_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
GENERATED_LOCKFILES = frozenset({
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "bun.lock",
    "bun.lockb",
    "Cargo.lock",
    "poetry.lock",
    "uv.lock",
    "Pipfile.lock",
    "Gemfile.lock",
    "composer.lock",
    "go.sum",
    "Podfile.lock",
    "Package.resolved",
    "flake.lock",
})


class CollectedDiff(NamedTuple):
    patch: bytes
    staged_patch: bytes | None
    changed_paths: list[str]
    scope: str
    metadata: dict
    numstat: dict[str, tuple[str, str]]
    split_info: dict[str, dict]


def default_base(repo: Path) -> str:
    for ref in ("refs/remotes/origin/HEAD", "refs/heads/main", "refs/heads/master"):
        try:
            return git_rev(repo, f"{ref}^{{commit}}")
        except subprocess.CalledProcessError:
            continue
    raise ValueError("比較先がわかりません。--base または --uncommitted を指定してください")


def checked_tree(repo: Path, value: str) -> str:
    try:
        return git_rev(repo, f"{value}^{{tree}}")
    except subprocess.CalledProcessError as error:
        raise ValueError(f"candidate tree が見つかりません: {value}") from error


def selected_paths(values: list[str]) -> list[str]:
    paths = []
    for value in values:
        path = Path(value)
        if path.is_absolute() or ".." in path.parts or not path.parts:
            raise ValueError(f"--path は checkout 内の相対ファイルパスにしてください: {value}")
        paths.append(path.as_posix())
    return paths


def verify_source_head(
    repo: Path,
    requested_source_head: str | None,
    *,
    actual_head: str | None = None,
) -> tuple[str, str]:
    head = actual_head if actual_head is not None else git_rev(repo, "HEAD")
    source_head = git_rev(repo, f"{requested_source_head or head}^{{commit}}")
    if source_head != head:
        raise ValueError(f"HEAD が prepare 前に変わりました: 期待 {source_head}, 現在 {head}")
    return head, source_head


def verify_candidate_tree(repo: Path, requested_candidate_tree: str | None, current_tree: str) -> str:
    candidate_tree = checked_tree(repo, requested_candidate_tree) if requested_candidate_tree else current_tree
    if requested_candidate_tree and candidate_tree != current_tree:
        raise ValueError(f"worktree の tree が承認済み candidate_tree と異なります: {current_tree}")
    return candidate_tree


def collect_diff(
    source: Path,
    *,
    base: str | None = None,
    commit: str | None = None,
    uncommitted: bool = False,
    source_head: str | None = None,
    candidate_tree: str | None = None,
    paths: list[str] | None = None,
    exclude_patterns: list[str] | None = None,
    include_generated: bool = False,
    previous_candidate_tree: str | None = None,
    previous_staged_tree: str | None = None,
) -> CollectedDiff:
    top = repository(source)
    head, verified_source_head = verify_source_head(top, source_head)
    selected = selected_paths(list(paths or ()))
    excludes = list(exclude_patterns or ())
    metadata: dict = {"repo": str(top), "head": head, "source_head": verified_source_head, "target_commit": None}
    staged_patch: bytes | None = None
    raw_staged_paths: list[str] = []
    staged_tree: str | None = None
    followup_from_prev = False
    staged_changed_from_prev = False
    if commit:
        if candidate_tree:
            raise ValueError("--commit と --candidate-tree は同時に指定できません")
        target_commit = git_rev(top, f"{commit}^{{commit}}")
        parents = _git_text(top, "rev-list", "--parents", "-n", "1", target_commit).split()
        if len(parents) > 1:
            effective_base = git_rev(top, f"{parents[1]}^{{tree}}")
        else:
            effective_base = run_git(top, "hash-object", "-t", "tree", "--stdin", input=b"").decode().strip()
        resolved_candidate_tree = checked_tree(top, target_commit)
        scope = f"コミット {target_commit}"
        metadata.update(target_commit=target_commit, candidate_tree=resolved_candidate_tree)
    else:
        if uncommitted:
            effective_base = verified_source_head
            scope = f"未コミットの変更（HEAD {verified_source_head[:12]} から）"
        elif base:
            effective_base, scope = _merge_base_scope(top, base, verified_source_head)
        elif previous_candidate_tree:
            prev_tree = checked_tree(top, previous_candidate_tree)
            effective_base = prev_tree
            scope = f"前回レビュー以降の修正差分（{prev_tree[:12]} から）"
            followup_from_prev = True
        else:
            effective_base, scope = _merge_base_scope(top, default_base(top), verified_source_head)
        staged_tree, current_tree = snapshot(top)
        resolved_candidate_tree = verify_candidate_tree(top, candidate_tree, current_tree)
        metadata.update(base=effective_base, candidate_tree=resolved_candidate_tree, staged_tree=staged_tree)
        if not candidate_tree and staged_tree and staged_tree != resolved_candidate_tree:
            staged_changed_from_prev = bool(previous_staged_tree and staged_tree != previous_staged_tree)
            raw_staged_paths = _diff_name_only(top, verified_source_head, staged_tree, selected)

    raw_patch_paths = _diff_name_only(top, effective_base, resolved_candidate_tree, selected)

    # 全階層の .gitattributes 変更検知（--path 指定時はリポジトリ全体を確認）
    if selected:
        all_for_attr = _diff_name_only(top, effective_base, resolved_candidate_tree, [])
    else:
        all_for_attr = list(raw_patch_paths)
    if raw_staged_paths:
        if selected and staged_tree:
            all_for_attr.extend(_diff_name_only(top, verified_source_head, staged_tree, []))
        else:
            all_for_attr.extend(raw_staged_paths)
    has_attr_diff = _contains_gitattributes(all_for_attr)

    included_patch_paths, included_staged_paths, explicit_excluded, auto_excluded = _select_review_paths(
        top,
        resolved_candidate_tree,
        raw_patch_paths,
        raw_staged_paths,
        selected,
        excludes,
        include_generated,
        has_gitattributes_diff=has_attr_diff,
        staged_counts_as_effective=(not followup_from_prev or staged_changed_from_prev),
    )

    any_excluded = bool(explicit_excluded or auto_excluded)
    omit_patch_paths = not selected and not any_excluded
    patch = _git_diff_review(
        top,
        effective_base,
        resolved_candidate_tree,
        included_patch_paths,
        omit_paths=omit_patch_paths,
        filter_exact=any_excluded,
    )

    if staged_tree and raw_staged_paths:
        omit_staged_paths = not selected and not any_excluded
        candidate_staged = _git_diff_review(
            top,
            verified_source_head,
            staged_tree,
            included_staged_paths,
            omit_paths=omit_staged_paths,
            filter_exact=any_excluded,
        )
        if candidate_staged.strip():
            staged_patch = candidate_staged

    changed_paths = list(dict.fromkeys([*included_patch_paths, *(included_staged_paths if staged_patch else [])]))
    has_effective_diff = bool(patch.strip()) or (
        bool(staged_patch) and (not followup_from_prev or staged_changed_from_prev)
    )
    if not has_effective_diff:
        raise ValueError("レビューする差分がありません")

    # numstat 収集（対象パス＋自動除外パスの統計）
    patch_numstat = _git_numstat(top, effective_base, resolved_candidate_tree, raw_patch_paths, omit_paths=not selected)
    staged_numstat = (
        _git_numstat(top, verified_source_head, staged_tree, raw_staged_paths, omit_paths=not selected)
        if (staged_tree and raw_staged_paths)
        else {}
    )
    combined_numstat = {**staged_numstat, **patch_numstat}
    selected_numstat = {p: combined_numstat[p] for p in changed_paths if p in combined_numstat}

    excluded_generated: list[dict] = []
    for rel, reason in auto_excluded.items():
        added, deleted = combined_numstat.get(rel, ("-", "-"))
        excluded_generated.append({"path": rel, "added": added, "deleted": deleted, "reason": reason})

    # パッチをファイル単位に分割し、不一致ファイルだけ literal-pathspecs で補完する
    patch_text = patch.decode("utf-8", errors="replace") if patch.strip() else ""
    split_info = _split_unified_diff(patch_text, included_patch_paths) if patch_text else {}
    if patch_text:
        missing_split = [p for p in included_patch_paths if p not in split_info]
        for rel in missing_split:
            single = _filter_patch_bytes_by_paths(
                git_diff(top, effective_base, resolved_candidate_tree, rel, no_renames=True, no_quotepath=True), [rel]
            )
            if single.strip():
                single_text = single.decode("utf-8", errors="replace")
                split_info[rel] = {
                    "bytes": len(single),
                    "start_line": None,
                    "end_line": None,
                    "hunks": _extract_hunk_ranges(single_text.split("\n")),
                }

    metadata["source"] = str(top)
    metadata["excluded_generated"] = excluded_generated
    metadata["has_gitattributes_diff"] = has_attr_diff
    return CollectedDiff(
        patch=patch,
        staged_patch=staged_patch,
        changed_paths=changed_paths,
        scope=scope,
        metadata=metadata,
        numstat=selected_numstat,
        split_info=split_info,
    )


def build_diff_summary_text(
    paths: list[str],
    numstat: dict[str, tuple[str, str]],
    split_info: dict[str, dict],
    excluded_generated: list[dict],
    *,
    max_entries: int | None,
    max_excluded: int | None,
) -> str:
    lines: list[str] = []
    if paths:
        shown = paths if max_entries is None else paths[:max_entries]
        lines.append(f"## 変更ファイル一覧（対象 {len(paths)} 件）")
        lines.append("")
        lines.append("| ファイル | 変更行数 | 変更箇所 | パッチ範囲 |")
        lines.append("| --- | --- | --- | --- |")
        for rel in shown:
            added, deleted = numstat.get(rel, ("-", "-"))
            stat_label = "binary" if added == "-" and deleted == "-" else f"+{added}/-{deleted}"
            sinfo = split_info.get(rel)
            hunk_label = _format_hunks_label(sinfo.get("hunks") if sinfo else None)
            if sinfo and sinfo.get("start_line") is not None and sinfo.get("end_line") is not None:
                loc = f"L{sinfo['start_line']}-L{sinfo['end_line']} ({sinfo['bytes']:,}B)"
            elif sinfo:
                loc = f"({sinfo['bytes']:,}B)"
            else:
                loc = "-"
            lines.append(f"| `{rel}` | {stat_label} | {hunk_label} | {loc} |")
        if max_entries is not None and len(paths) > max_entries:
            lines.append("")
            lines.append(f"（ほか {len(paths) - max_entries} 件。全件明細は `materials/diff-summary.md` を参照）")
    if excluded_generated:
        if lines:
            lines.append("")
        shown_ex = excluded_generated if max_excluded is None else excluded_generated[:max_excluded]
        lines.append(f"## 自動除外した生成物・ロックファイル（{len(excluded_generated)} 件、本文省略）")
        lines.append("")
        for item in shown_ex:
            added, deleted = item.get("added", "-"), item.get("deleted", "-")
            stat_label = "binary" if added == "-" and deleted == "-" else f"+{added}/-{deleted}"
            lines.append(f"- `{item['path']}` ({stat_label}, {item['reason']})")
        if max_excluded is not None and len(excluded_generated) > max_excluded:
            lines.append(f"- （ほか {len(excluded_generated) - max_excluded} 件。全件は `materials/diff-summary.md` を参照）")
    return "\n".join(lines)


def has_gitattributes_diff(repo: Path, before: str, after: str) -> bool:
    """2 つのツリー・コミット間に全階層の .gitattributes の変更が含まれるか返す。"""
    return _contains_gitattributes(_diff_name_only(repo, before, after, []))


def matches_path_selection(relative: str, selected: list[str]) -> bool:
    for raw in selected:
        norm = raw.rstrip("/")
        if relative == norm or relative.startswith(norm + "/"):
            return True
    return False


def find_generated_paths(
    top: Path,
    tree_for_attr: str | None,
    paths: list[str],
    *,
    has_gitattributes_diff: bool = False,
) -> dict[str, str]:
    """ロックファイル名（常時）と linguist-generated 属性（.gitattributes 未変更かつ tree あり時）で生成物を判定する。"""
    if not paths:
        return {}
    reasons: dict[str, str] = {}
    for p in paths:
        if Path(p).name in GENERATED_LOCKFILES:
            reasons[p] = "lockfile"
    attr_targets = [p for p in paths if p not in reasons]
    if attr_targets and tree_for_attr is not None and not has_gitattributes_diff:
        try:
            attrs = check_attr_for_tree(top, tree_for_attr, "linguist-generated", attr_targets)
            for p, val in attrs.items():
                if val in ("set", "true"):
                    reasons[p] = "linguist-generated"
        except subprocess.CalledProcessError:
            pass
    return reasons


def _git_text(repo: Path, *args: str) -> str:
    return run_git(repo, *args).decode("utf-8", errors="strict").strip()


def _merge_base_scope(repo: Path, target_ref: str, source_head: str) -> tuple[str, str]:
    target_commit = git_rev(repo, f"{target_ref}^{{commit}}")
    base = _git_text(repo, "merge-base", target_commit, source_head)
    return base, f"比較先との分岐以降の変更（{base[:12]} から）"


def _diff_name_only(repo: Path, before: str, after: str, paths: list[str]) -> list[str]:
    raw = run_git(
        repo, "--literal-pathspecs", "diff", "--no-renames", "--name-only", "-z",
        before, after, "--", *paths,
    )
    return [os.fsdecode(p) for p in raw.split(b"\0") if p]


def _contains_gitattributes(paths: list[str]) -> bool:
    return any(Path(p).name == ".gitattributes" for p in paths)


def _matches_exclude_pattern(relative: str, patterns: list[str]) -> bool:
    for pattern in patterns:
        norm = pattern.rstrip("/")
        if not norm:
            continue
        if relative == norm or relative.startswith(norm + "/") or fnmatch.fnmatch(relative, pattern):
            return True
    return False


def _unquote_git_c_path(quoted: str) -> str | None:
    """Git の C-escape 引用パス（"..."）を元の文字列へ復元する。"""
    if len(quoted) < 2 or not (quoted.startswith('"') and quoted.endswith('"')):
        return None
    inner = quoted[1:-1]
    buf = bytearray()
    i = 0
    n = len(inner)
    escapes = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}
    while i < n:
        ch = inner[i]
        if ch != "\\":
            buf.extend(ch.encode("utf-8"))
            i += 1
            continue
        if i + 1 >= n:
            return None
        nxt = inner[i + 1]
        if nxt in escapes:
            buf.append(escapes[nxt])
            i += 2
        elif "0" <= nxt <= "7":
            oct_digits = inner[i + 1:i + 4]
            if len(oct_digits) == 3 and all("0" <= d <= "7" for d in oct_digits):
                buf.append(int(oct_digits, 8))
                i += 4
            else:
                return None
        else:
            buf.extend(nxt.encode("utf-8"))
            i += 2
    return buf.decode("utf-8", errors="replace")


def _parse_diff_git_header_path(line: str) -> str | None:
    """`diff --git ...` ヘッダ行から --no-renames 前提の相対パスを抽出する（引用・空白対応）。"""
    if not line.startswith("diff --git "):
        return None
    rest = line[len("diff --git "):].rstrip("\r\n")
    if rest.startswith('"'):
        # 2 つの C-quoted 文字列 "a/..." "b/..." を切り出す
        tokens: list[str] = []
        i = 0
        n = len(rest)
        while i < n and len(tokens) < 2:
            while i < n and rest[i] == " ":
                i += 1
            if i >= n or rest[i] != '"':
                return None
            start = i
            i += 1
            while i < n:
                if rest[i] == "\\" and i + 1 < n:
                    i += 2
                elif rest[i] == '"':
                    i += 1
                    break
                else:
                    i += 1
            tokens.append(rest[start:i])
        if len(tokens) != 2:
            return None
        left = _unquote_git_c_path(tokens[0])
        right = _unquote_git_c_path(tokens[1])
        if left and right and left.startswith("a/") and right.startswith("b/") and left[2:] == right[2:]:
            return left[2:]
        return None
    if rest.startswith("a/"):
        body = rest[2:]
        mid = len(body) - 3
        if mid >= 0 and mid % 2 == 0:
            half = mid // 2
            if body[half:half + 3] == " b/" and body[:half] == body[half + 3:]:
                return body[:half]
    return None


def _filter_patch_bytes_by_paths(patch: bytes, allowed_paths: list[str]) -> bytes:
    """pathspec のディレクトリ展開による除外パス再混入を防ぐため、diff --git ブロック単位で完全一致フィルタする。"""
    if not patch:
        return b""
    allowed_set = set(allowed_paths)
    lines = patch.splitlines(keepends=True)
    boundaries: list[tuple[int, str | None]] = []
    for idx, raw_line in enumerate(lines):
        if raw_line.startswith(b"diff --git "):
            parsed = _parse_diff_git_header_path(raw_line.decode("utf-8", errors="replace"))
            boundaries.append((idx, parsed))
    if not boundaries or any(rel is None for _, rel in boundaries):
        raise ValueError("差分ブロックの境界を厳密に特定できないため、除外付き差分の生成を中止しました")
    kept: list[bytes] = []
    for i, (start_idx, rel) in enumerate(boundaries):
        end_idx = boundaries[i + 1][0] if i + 1 < len(boundaries) else len(lines)
        if rel in allowed_set:
            kept.extend(lines[start_idx:end_idx])
    return b"".join(kept)


def _git_diff_review(
    repo: Path,
    before: str,
    after: str,
    paths: list[str],
    *,
    omit_paths: bool,
    filter_exact: bool = False,
) -> bytes:
    """レビュー用の固定フォーマット（--no-renames, quotepath=false）で差分を取得する。"""
    if omit_paths:
        raw = git_diff(repo, before, after, no_renames=True, no_quotepath=True)
        return _filter_patch_bytes_by_paths(raw, paths) if filter_exact else raw
    if not paths:
        return b""
    per_chunk_filter = filter_exact or len(paths) > DIFF_PATH_CHUNK
    chunks = []
    for start in range(0, len(paths), DIFF_PATH_CHUNK):
        chunk = paths[start:start + DIFF_PATH_CHUNK]
        chunk_raw = git_diff(repo, before, after, *chunk, no_renames=True, no_quotepath=True)
        if per_chunk_filter and chunk_raw:
            chunk_raw = _filter_patch_bytes_by_paths(chunk_raw, chunk)
        chunks.append(chunk_raw)
    return b"".join(chunks)


def _git_numstat(repo: Path, before: str, after: str, paths: list[str], *, omit_paths: bool) -> dict[str, tuple[str, str]]:
    """指定範囲の numstat（added, deleted）をファイルパス辞書で返す。"""
    if not omit_paths and not paths:
        return {}
    result: dict[str, tuple[str, str]] = {}
    batches = [[]] if omit_paths else [paths[i:i + DIFF_PATH_CHUNK] for i in range(0, len(paths), DIFF_PATH_CHUNK)]
    for batch in batches:
        result.update(git_diff_numstat(repo, before, after, *batch, no_renames=True, no_quotepath=True))
    return result


def _format_hunks_label(hunks: list[str] | tuple[str, ...] | None) -> str:
    if not hunks:
        return "-"
    if len(hunks) <= 4:
        return ", ".join(hunks)
    return f"{', '.join(hunks[:4])} (+{len(hunks) - 4})"


def _extract_hunk_ranges(lines: Iterable[str]) -> list[str]:
    """unified diff ブロック内の @@ ヘッダから変更後ファイルの行範囲一覧を抽出する。"""
    hunks: list[str] = []
    for line in lines:
        match = _HUNK_HEADER_RE.match(line)
        if not match:
            continue
        start = int(match.group(1))
        count = int(match.group(2)) if match.group(2) is not None else 1
        if start == 0 and count == 0:
            continue
        if count <= 1:
            hunks.append(f"L{start}")
        else:
            hunks.append(f"L{start}-{start + count - 1}")
    return hunks


def _split_unified_diff(patch_text: str, expected_paths: list[str]) -> dict[str, dict]:
    """--no-renames / quotepath=false の unified diff を \\n 行単位で分割し、行範囲とバイト数・変更箇所を返す。"""
    if not patch_text:
        return {}
    expected_set = set(expected_paths)
    raw_parts = patch_text.split("\n")
    if raw_parts and raw_parts[-1] == "":
        lines = [part + "\n" for part in raw_parts[:-1]]
    else:
        lines = [part + "\n" for part in raw_parts[:-1]] + ([raw_parts[-1]] if raw_parts else [])
    boundaries: list[tuple[int, str | None]] = []
    for idx, line in enumerate(lines):
        if line.startswith("diff --git "):
            boundaries.append((idx, _parse_diff_git_header_path(line)))
    result: dict[str, dict] = {}
    for i, (start_idx, rel) in enumerate(boundaries):
        end_idx = boundaries[i + 1][0] if i + 1 < len(boundaries) else len(lines)
        if rel is None or rel not in expected_set:
            continue
        block_lines = lines[start_idx:end_idx]
        block_bytes = len("".join(block_lines).encode("utf-8"))
        block_hunks = _extract_hunk_ranges(block_lines)
        if rel in result:
            result[rel]["bytes"] += block_bytes
            result[rel]["end_line"] = end_idx
            result[rel]["hunks"].extend(block_hunks)
        else:
            result[rel] = {
                "bytes": block_bytes,
                "start_line": start_idx + 1,
                "end_line": end_idx,
                "hunks": block_hunks,
            }
    return result


def _select_review_paths(
    top: Path,
    tree_for_attr: str,
    patch_paths: list[str],
    staged_paths: list[str],
    selected_path_args: list[str],
    exclude_patterns: list[str],
    include_generated: bool,
    *,
    has_gitattributes_diff: bool = False,
    staged_counts_as_effective: bool = True,
) -> tuple[list[str], list[str], dict[str, str], dict[str, str]]:
    """明示除外と自動生成物除外を適用し (残patch_paths, 残staged_paths, 明示除外理由, 自動除外理由) を返す。"""
    # 1. 明示 --exclude-path を最優先適用
    explicit_excluded: dict[str, str] = {}
    rem_patch: list[str] = []
    for p in patch_paths:
        if exclude_patterns and _matches_exclude_pattern(p, exclude_patterns):
            explicit_excluded[p] = "exclude-path"
        else:
            rem_patch.append(p)
    rem_staged: list[str] = []
    for p in staged_paths:
        if exclude_patterns and _matches_exclude_pattern(p, exclude_patterns):
            explicit_excluded[p] = "exclude-path"
        else:
            rem_staged.append(p)

    if include_generated:
        return rem_patch, rem_staged, explicit_excluded, {}

    # 2. 自動生成物除外の候補判定（明示 --path 配下は除外しない）
    all_rem = list(dict.fromkeys([*rem_patch, *rem_staged]))
    auto_candidates = [
        p for p in all_rem if not (selected_path_args and matches_path_selection(p, selected_path_args))
    ]
    if not auto_candidates:
        return rem_patch, rem_staged, explicit_excluded, {}

    auto_reasons = find_generated_paths(
        top,
        tree_for_attr,
        auto_candidates,
        has_gitattributes_diff=has_gitattributes_diff,
    )
    if not auto_reasons:
        return rem_patch, rem_staged, explicit_excluded, {}

    final_patch = [p for p in rem_patch if p not in auto_reasons]
    final_staged = [p for p in rem_staged if p not in auto_reasons]
    # 有効な残存変更がすべて自動除外対象だった場合は自動除外を解除し全件を含める
    effective_remaining = bool(final_patch) or (staged_counts_as_effective and bool(final_staged))
    if not effective_remaining:
        return rem_patch, rem_staged, explicit_excluded, {}

    return final_patch, final_staged, explicit_excluded, auto_reasons
