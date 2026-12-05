#!/usr/bin/env python3
"""既存の単一ルールファイル内のマーカー区間だけを冪等に更新する。"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

START_MARKER = b"<!-- agent-skills:start -->"
END_MARKER = b"<!-- agent-skills:end -->"
FENCE_RE = re.compile(rb"^[ \t]{0,3}(`{3,}|~{3,})")


def render_block(body: bytes, newline: bytes) -> bytes:
    normalized = body.replace(b"\r\n", b"\n").strip(b"\n")
    if newline != b"\n":
        normalized = normalized.replace(b"\n", newline)
    return START_MARKER + newline + normalized + newline + END_MARKER + newline


def find_standalone_markers(existing: bytes) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    starts: list[tuple[int, int]] = []
    ends: list[tuple[int, int]] = []
    offset = 0
    fence_char: bytes | None = None
    fence_len = 0
    for line in existing.splitlines(keepends=True):
        stripped = line.rstrip(b"\r\n")
        if fence_char is None:
            match = FENCE_RE.match(stripped)
            if match:
                token = match.group(1)
                if token[:1] != b"`" or b"`" not in stripped[match.end():]:
                    fence_char, fence_len = token[:1], len(token)
            elif stripped == START_MARKER:
                starts.append((offset, offset + len(line)))
            elif stripped == END_MARKER:
                ends.append((offset, offset + len(line)))
        else:
            close_re = rb"^[ \t]{0,3}" + re.escape(fence_char) + rb"{" + str(fence_len).encode() + rb",}[ \t]*$"
            if re.match(close_re, stripped):
                fence_char, fence_len = None, 0
        offset += len(line)
    return starts, ends


def merge_bytes(existing: bytes, body: bytes) -> bytes:
    newline = b"\r\n" if b"\r\n" in existing else b"\n"
    block = render_block(body, newline)
    starts, ends = find_standalone_markers(existing)
    if not starts and not ends:
        if not existing:
            return block
        if existing.endswith(newline + newline):
            return existing + block
        if existing.endswith(newline):
            return existing + newline + block
        return existing + newline + newline + block
    if len(starts) != 1 or len(ends) != 1:
        raise ValueError("agent-skills のマーカーが不正です（開始・終了の数が一致しません）")
    start_pos, _ = starts[0]
    end_pos, end_after = ends[0]
    if end_pos < start_pos:
        raise ValueError("agent-skills のマーカー順序が不正です")
    return existing[:start_pos] + block + existing[end_after:]


def read_regular_target(dest: Path) -> tuple[bytes | None, tuple[int, int, int, int, int] | None]:
    if dest.is_symlink():
        raise ValueError(f"シンボリックリンクが配置されているため更新できません: {dest}")
    try:
        file_stat = dest.lstat()
    except FileNotFoundError:
        return None, None
    if not stat.S_ISREG(file_stat.st_mode):
        raise ValueError(f"通常ファイルではないため更新できません: {dest}")
    if (file_stat.st_mode & 0o222) == 0 or not os.access(dest, os.W_OK):
        raise ValueError(f"読み取り専用のファイルは更新しません: {dest}")
    access = (stat.S_IMODE(file_stat.st_mode), file_stat.st_uid, file_stat.st_gid, file_stat.st_dev, file_stat.st_ino)
    return dest.read_bytes(), access


def sync_file(source: Path, dest: Path, *, check: bool) -> str:
    if not source.is_file() or source.is_symlink():
        raise ValueError(f"ルール配布物が見つかりません: {source}")
    body = source.read_bytes()
    if dest.is_symlink():
        if dest.resolve() == source.resolve():
            return "linked"
        raise ValueError(f"別の場所へのシンボリックリンクがあるため更新できません: {dest}")
    original, access = read_regular_target(dest)
    existing = b"" if original is None else original
    updated = merge_bytes(existing, body)
    if check:
        return "unchanged" if updated == existing else "would-update"
    if updated == existing:
        return "unchanged"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as temporary:
        temp_path = Path(temporary.name)
        try:
            if access is not None:
                copied = subprocess.run(["cp", "-p", "--", str(dest), str(temp_path)], check=False)
                copied_stat = os.fstat(temporary.fileno())
                copied_access = (stat.S_IMODE(copied_stat.st_mode), copied_stat.st_uid, copied_stat.st_gid)
                if copied.returncode or copied_access != access[:3] or not os.path.samestat(copied_stat, temp_path.stat()):
                    raise ValueError("既存ルールのアクセス権を引き継げません")
            temporary.truncate(0)
            temporary.write(updated)
            temporary.flush()
            current_bytes, current_access = read_regular_target(dest)
            if current_bytes != original or current_access != access:
                raise ValueError("更新中にファイルが変更されたため中止しました。再実行してください")
            os.replace(temp_path, dest)
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise
    return "updated"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="書き換えずに更新可否だけ検査する")
    parser.add_argument("source", type=Path, help="配布元のルールファイル")
    parser.add_argument("dest", type=Path, help="更新先の単一ルールファイル")
    args = parser.parse_args()
    try:
        state = sync_file(args.source, args.dest, check=args.check)
    except (OSError, ValueError) as error:
        print(f"ルール設定エラー: {error}", file=sys.stderr)
        return 2
    if not args.check:
        print(f"{state:7s} {args.dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
