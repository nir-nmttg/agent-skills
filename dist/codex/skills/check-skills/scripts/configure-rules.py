#!/usr/bin/env python3
"""既存の単一ルールファイル内のマーカー区間を同期・確認・除去する。"""
from __future__ import annotations

import argparse
import errno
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


def _locate_block(existing: bytes) -> tuple[int, int] | None:
    starts, ends = find_standalone_markers(existing)
    if not starts and not ends:
        return None
    if len(starts) != 1 or len(ends) != 1:
        raise ValueError("agent-skills のマーカーが不正です（開始・終了の数が一致しません）")
    start_pos, _ = starts[0]
    end_pos, end_after = ends[0]
    if end_pos < start_pos:
        raise ValueError("agent-skills のマーカー順序が不正です")
    return start_pos, end_after


def merge_bytes(existing: bytes, body: bytes) -> bytes:
    newline = b"\r\n" if b"\r\n" in existing else b"\n"
    block = render_block(body, newline)
    span = _locate_block(existing)
    if span is None:
        if not existing:
            return block
        if existing.endswith(newline + newline):
            return existing + block
        if existing.endswith(newline):
            return existing + newline + block
        return existing + newline + newline + block
    start_pos, end_after = span
    return existing[:start_pos] + block + existing[end_after:]


def remove_bytes(existing: bytes) -> bytes | None:
    span = _locate_block(existing)
    if span is None:
        return None
    start_pos, end_after = span
    return existing[:start_pos] + existing[end_after:]


def resolve_target_path(dest: Path, *, source: Path | None = None) -> tuple[Path, bool]:
    """通常ファイルまたはユーザー管理 symlink の実体パスを返す。(実体パス, 自管理リンクか)"""
    if not dest.is_symlink():
        return dest, False
    try:
        resolved = dest.resolve(strict=True)
    except OSError as error:
        raise ValueError(f"リンク切れのシンボリックリンクは更新できません: {dest}") from error
    if source is not None and resolved == source.resolve():
        return resolved, True
    if any(part == "dist" for part in resolved.parts) and (resolved.name == "agent-skills.md"):
        # 自管理の dist/*/rules/agent-skills.md へのリンクは配布物を壊さないため編集しない
        return resolved, True
    return resolved, False


def read_regular_target(
    dest: Path, *, require_writable: bool = True
) -> tuple[bytes | None, tuple[int, int, int, int, int] | None]:
    try:
        file_stat = dest.lstat()
    except FileNotFoundError:
        return None, None
    if stat.S_ISLNK(file_stat.st_mode):
        raise ValueError(f"シンボリックリンクが配置されているため更新できません: {dest}")
    if not stat.S_ISREG(file_stat.st_mode):
        raise ValueError(f"通常ファイルではないため更新できません: {dest}")
    if require_writable and ((file_stat.st_mode & 0o222) == 0 or not os.access(dest, os.W_OK)):
        raise ValueError(f"読み取り専用のファイルは更新しません: {dest}")
    access = (stat.S_IMODE(file_stat.st_mode), file_stat.st_uid, file_stat.st_gid, file_stat.st_dev, file_stat.st_ino)
    return dest.read_bytes(), access


def write_atomic_preserving(
    dest: Path,
    original: bytes | None,
    access: tuple[int, int, int, int, int] | None,
    updated: bytes,
) -> None:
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
            current_bytes, current_access = read_regular_target(dest, require_writable=True)
            if current_bytes != original or current_access != access:
                raise ValueError("更新中にファイルが変更されたため中止しました。再実行してください")
            os.replace(temp_path, dest)
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise


def sync_file(source: Path, dest: Path, *, check: bool) -> str:
    if not source.is_file() or source.is_symlink():
        raise ValueError(f"ルール配布物が見つかりません: {source}")
    body = source.read_bytes()
    target_path, is_self_managed = resolve_target_path(dest, source=source)
    if is_self_managed:
        return "linked"
    original, access = read_regular_target(target_path, require_writable=True)
    existing = b"" if original is None else original
    updated = merge_bytes(existing, body)
    if updated == existing:
        return "unchanged"
    if target_path.parent.exists() and not os.access(target_path.parent, os.W_OK | os.X_OK):
        raise ValueError(f"親ディレクトリに書き込み権限がないため更新できません: {target_path.parent}")
    if check:
        return "would-update"
    write_atomic_preserving(target_path, original, access, updated)
    return "updated"


def status_file(source: Path, dest: Path) -> str:
    if not source.is_file() or source.is_symlink():
        raise ValueError(f"ルール配布物が見つかりません: {source}")
    try:
        body = source.read_bytes()
    except OSError:
        return "unreadable"
    try:
        dest_stat = dest.lstat()
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unreadable"

    read_path = dest
    if stat.S_ISLNK(dest_stat.st_mode):
        try:
            resolved_dest = dest.resolve(strict=True)
            resolved_source = source.resolve(strict=True)
        except RuntimeError:
            return "unreadable"
        except OSError as error:
            if error.errno in (errno.ENOENT, errno.ENOTDIR):
                return "other-link"
            return "unreadable"
        if resolved_dest == resolved_source:
            return "linked"
        if not resolved_dest.is_file():
            return "other-link"
        read_path = resolved_dest
    elif not stat.S_ISREG(dest_stat.st_mode):
        return "not-regular"

    try:
        existing = read_path.read_bytes()
    except OSError:
        return "unreadable"

    try:
        span = _locate_block(existing)
    except ValueError:
        return "invalid"
    if span is None:
        return "outdated"
    updated = merge_bytes(existing, body)
    return "synced" if updated == existing else "outdated"


def remove_file(dest: Path, *, check: bool) -> str:
    if dest.is_symlink():
        try:
            target_path, is_self_managed = resolve_target_path(dest)
        except ValueError:
            return "unchanged"
        if is_self_managed:
            return "unchanged"
    else:
        target_path = dest
    original, access = read_regular_target(target_path, require_writable=False)
    if original is None or access is None:
        return "unchanged"
    updated = remove_bytes(original)
    if updated is None:
        return "unchanged"
    if (access[0] & 0o222) == 0 or not os.access(target_path, os.W_OK):
        raise ValueError(f"読み取り専用のファイルは更新しません: {target_path}")
    if not os.access(target_path.parent, os.W_OK | os.X_OK):
        raise ValueError(f"親ディレクトリに書き込み権限がないため更新できません: {target_path.parent}")
    if check:
        return "would-remove"
    write_atomic_preserving(target_path, original, access, updated)
    return "removed"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="書き換えずに更新可否だけ検査する")
    mode.add_argument("--status", action="store_true", help="読み取り専用でリンク・マーカー同期状態を返す")
    mode.add_argument("--remove", action="store_true", help="通常ファイルからマーカー区間だけを除去する")
    mode.add_argument("--check-remove", action="store_true", help="書き換えずにマーカー区間除去の可否だけ検査する")
    parser.add_argument("paths", nargs="+", type=Path, help="<source> <dest> または --remove/--check-remove 時は <dest>")
    args = parser.parse_args()

    if args.remove or args.check_remove:
        if len(args.paths) != 1:
            parser.error("--remove / --check-remove には <dest> だけを指定してください")
    elif len(args.paths) != 2:
        parser.error("<source> と <dest> の 2 引数を指定してください")

    try:
        if args.status:
            print(status_file(args.paths[0], args.paths[1]))
            return 0
        if args.remove or args.check_remove:
            state = remove_file(args.paths[0], check=args.check_remove)
            if not args.check_remove:
                print(f"{state:7s} {args.paths[0]}")
            return 0
        state = sync_file(args.paths[0], args.paths[1], check=args.check)
    except (OSError, ValueError) as error:
        print(f"ルール設定エラー: {error}", file=sys.stderr)
        return 2
    if not args.check:
        print(f"{state:7s} {args.paths[1]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
