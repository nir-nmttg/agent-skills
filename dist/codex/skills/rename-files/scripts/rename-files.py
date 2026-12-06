#!/usr/bin/env python3
"""ファイルを列挙し、内容確認後の改名計画を安全に適用する。Python 3.9 以上。"""

import argparse
import datetime
import errno
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import sys
import unicodedata


MAX_NAME_BYTES = 240
FINGERPRINT_KEYS = ("device", "inode", "size", "mtime_ns")
HARDLINK_UNSUPPORTED_ERRNOS = frozenset(
    e for e in (
        getattr(errno, "EOPNOTSUPP", None),
        getattr(errno, "ENOTSUP", None),
        getattr(errno, "ENOSYS", None),
        getattr(errno, "EPERM", None),
        getattr(errno, "EXDEV", None),
    )
    if e is not None
)


class PlanError(Exception):
    pass


def emit(value):
    print(json.dumps(value, ensure_ascii=True), flush=True)


def fingerprint(info):
    return {
        "device": info.st_dev,
        "inode": info.st_ino,
        "size": info.st_size,
        "mtime_ns": info.st_mtime_ns,
    }


def directory_root(value):
    path = Path(value)
    if not path.is_absolute():
        raise PlanError("対象フォルダには絶対パスを指定してください。")
    try:
        path = path.resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        raise PlanError("対象フォルダを確認できません: {}".format(exc)) from exc
    if not path.is_dir():
        raise PlanError("対象パスはフォルダではありません。")
    return path


def directory_flags():
    if not hasattr(os, "O_DIRECTORY") or not hasattr(os, "O_NOFOLLOW"):
        raise PlanError("この環境は symlink を避けるディレクトリ操作に対応していません。")
    return os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def _scan_dir(base_fd, rel_prefix, recursive, files, skipped):
    with os.scandir(base_fd) as entries:
        names = sorted(entry.name for entry in entries)
    for name in names:
        rel = f"{rel_prefix}/{name}" if rel_prefix else name
        if name.startswith("."):
            skipped.append({"source": rel, "reason": "隠しファイル・隠しフォルダは対象外です。"})
            continue
        try:
            info = os.stat(name, dir_fd=base_fd, follow_symlinks=False)
            if stat.S_ISLNK(info.st_mode):
                skipped.append({"source": rel, "reason": "symlink は追跡しません。"})
            elif stat.S_ISREG(info.st_mode):
                files.append({"source": rel, "fingerprint": fingerprint(info), "target": None, "reason": ""})
            elif stat.S_ISDIR(info.st_mode):
                if recursive:
                    sub_fd = os.open(name, directory_flags(), dir_fd=base_fd)
                    try:
                        _scan_dir(sub_fd, rel, True, files, skipped)
                    finally:
                        os.close(sub_fd)
                else:
                    skipped.append({"source": rel, "reason": "直下のファイルのみが対象のため、サブフォルダ内は除外しました。"})
            else:
                skipped.append({"source": rel, "reason": "通常ファイルではありません。"})
        except OSError as exc:
            skipped.append({"source": rel, "reason": "確認できません: {}".format(exc)})


def inventory(root, *, recursive=False):
    files = []
    skipped = []
    root_fd = os.open(str(root), directory_flags())
    try:
        _scan_dir(root_fd, "", recursive, files, skipped)
    finally:
        os.close(root_fd)
    return {"root": str(root), "recursive": bool(recursive), "files": files, "skipped": skipped}


def validate_source(value, *, recursive=False):
    if not isinstance(value, str) or not value or "\x00" in value:
        raise PlanError("source は空でない相対パスにしてください。")
    parts = value.split("/")
    if any(part in ("", ".", "..") for part in parts) or Path(value).is_absolute():
        raise PlanError("source に絶対パス、空の要素、.、.. は使えません: {!r}".format(value))
    if not recursive and len(parts) != 1:
        raise PlanError("対象は指定フォルダの直下のファイルだけです: {!r}".format(value))
    if any(part.startswith(".") for part in parts):
        raise PlanError("隠しファイルは対象外です: {!r}".format(value))
    return value


def validate_fingerprint(value, source):
    if not isinstance(value, dict) or any(type(value.get(key)) is not int for key in FINGERPRINT_KEYS):
        raise PlanError("fingerprint が不正です: {!r}".format(source))
    if any(value[key] < 0 for key in ("device", "inode", "size")):
        raise PlanError("fingerprint が不正です: {!r}".format(source))
    return {key: value[key] for key in FINGERPRINT_KEYS}


def extension(name):
    suffix = Path(name).suffix
    if suffix.lower() in (".gz", ".bz2", ".xz", ".zst", ".br"):
        previous = Path(name[:-len(suffix)]).suffix
        if previous:
            return previous + suffix
    return suffix


def validate_target(value, source, *, allow_no_date=False):
    if value is None:
        return
    if not isinstance(value, str) or not value:
        raise PlanError("target はファイル名または null にしてください: {!r}".format(source))
    if any(char in '/\\<>:"|?*' or unicodedata.category(char) in ("Cc", "Cs") for char in value):
        raise PlanError("target に区切り文字、制御文字、使用できない記号があります: {!r}".format(source))
    if any(char.isspace() for char in value):
        raise PlanError("target に空白は使えません。名称の連続する空白を - に置き換えてください: {!r}".format(source))
    if value.startswith(".") or value.endswith("."):
        raise PlanError("target の先頭・末尾の . は使えません: {!r}".format(source))
    if len(value.encode("utf-8")) > MAX_NAME_BYTES:
        raise PlanError("target は UTF-8 で 240 byte 以下にしてください: {!r}".format(source))
    source_name = source.rsplit("/", 1)[-1]
    suffix = extension(source_name)
    target_suffix = extension(value)
    if target_suffix.lower() != suffix.lower():
        raise PlanError("target は元の拡張子種別を維持してください（大文字・小文字の変更は可）: {!r}".format(source))
    stem = value[:-len(target_suffix)] if target_suffix else value
    if not stem:
        raise PlanError("target の名称が空です: {!r}".format(source))
    match = re.fullmatch(r"([0-9]{4}-[0-9]{2}-[0-9]{2})_(.+)", stem)
    if match is not None:
        try:
            datetime.date.fromisoformat(match.group(1))
        except ValueError as exc:
            raise PlanError("target の日付が実在しません: {!r}".format(source)) from exc
    elif not allow_no_date:
        raise PlanError("target は YYYY-MM-DD_名称 と拡張子で指定してください（日付なしを許可する場合は --allow-no-date）: {!r}".format(source))


def _parent_and_name(rel):
    if "/" in rel:
        parent, name = rel.rsplit("/", 1)
        return parent, name
    return "", rel


def _open_parent_fd(root_fd, rel):
    parent, name = _parent_and_name(rel)
    if not parent:
        return root_fd, name, False
    cur_fd = root_fd
    owned = False
    for part in parent.split("/"):
        nxt = os.open(part, directory_flags(), dir_fd=cur_fd)
        if owned:
            os.close(cur_fd)
        cur_fd = nxt
        owned = True
    return cur_fd, name, owned


def verify_source(item, root_fd):
    dir_fd, name, owned = _open_parent_fd(root_fd, item["source"])
    try:
        info = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode):
            raise PlanError("通常ファイルではありません: {!r}".format(item["source"]))
        if fingerprint(info) != item["fingerprint"]:
            raise PlanError("列挙後にファイルが変わりました。再度列挙してください: {!r}".format(item["source"]))
    finally:
        if owned:
            os.close(dir_fd)


def name_key(value):
    return unicodedata.normalize("NFC", value.casefold())


def already_named(source_name, target):
    if source_name == target:
        return True
    if name_key(source_name) == name_key(target):
        # 大文字・小文字だけ変えたいケース（例: .JPG -> .jpg）は変更対象として扱う
        return False
    source_k = name_key(source_name)
    target_k = name_key(target)
    suffix = extension(target_k)
    stem = target_k[:-len(suffix)] if suffix else target_k
    match = re.fullmatch(re.escape(stem) + r"_([0-9]{2,})" + re.escape(suffix), source_k)
    return match is not None and int(match.group(1)) >= 2 and match.group(1) == format(int(match.group(1)), "02d")


def allocate(items, root_fd):
    occupied_by_dir = {}
    exact_by_dir = {}
    key_count_by_dir = {}

    def dir_info(parent):
        if parent not in occupied_by_dir:
            dir_fd, _, owned = _open_parent_fd(root_fd, f"{parent}/x" if parent else "x")
            try:
                with os.scandir(dir_fd) as entries:
                    names = [entry.name for entry in entries]
                occupied_by_dir[parent] = {name_key(n) for n in names}
                exact_by_dir[parent] = set(names)
                counts = {}
                for n in names:
                    k = name_key(n)
                    counts[k] = counts.get(k, 0) + 1
                key_count_by_dir[parent] = counts
            finally:
                if owned:
                    os.close(dir_fd)
        return occupied_by_dir[parent], exact_by_dir[parent], key_count_by_dir[parent]

    planned_keys_by_dir = {}
    for item in items:
        target = item["requested_target"]
        if target is None:
            item["status"] = "pending"
            item["target"] = None
            continue
        parent, source_name = _parent_and_name(item["source"])
        if already_named(source_name, target):
            item["status"] = "unchanged"
            item["target"] = item["source"]
            continue
        occupied, exact_names, key_counts = dir_info(parent)
        planned_keys = planned_keys_by_dir.setdefault(parent, set())
        target_key = name_key(target)
        # case-only 変更は、同キーの実ファイルが元ファイル 1 件のみかつ宛先名の別ファイルが存在しない場合のみ許可
        if name_key(source_name) == target_key and source_name != target and key_counts.get(target_key, 0) == 1 and target not in exact_names:
            if target_key in planned_keys:
                raise PlanError("バッチ内で宛先名が衝突しています（大文字・小文字区別なし）: {!r}".format(target))
            planned_keys.add(target_key)
            item["status"] = "planned"
            item["case_only"] = True
            item["target"] = f"{parent}/{target}" if parent else target
            continue
        suffix = extension(target)
        stem = target[:-len(suffix)] if suffix else target
        candidate = target
        number = 2
        while name_key(candidate) in occupied or name_key(candidate) in planned_keys:
            candidate = "{}_{:02d}{}".format(stem, number, suffix)
            number += 1
        if len(candidate.encode("utf-8")) > MAX_NAME_BYTES:
            raise PlanError("衝突回避の連番を付けると 240 byte を超えます。target を短くしてください: {!r}".format(item["source"]))
        occupied.add(name_key(candidate))
        planned_keys.add(name_key(candidate))
        item["status"] = "planned"
        item["case_only"] = False
        item["target"] = f"{parent}/{candidate}" if parent else candidate


def load_plan(path, *, allow_no_date=False):
    try:
        with open(path, "r", encoding="utf-8") as stream:
            plan = json.load(stream)
    except (OSError, ValueError, UnicodeError) as exc:
        raise PlanError("計画ファイルを読めません: {}".format(exc)) from exc
    if not isinstance(plan, dict) or not isinstance(plan.get("root"), str) or not isinstance(plan.get("files"), list):
        raise PlanError("計画には root と files 配列が必要です。")
    recursive = bool(plan.get("recursive", False))
    root = directory_root(plan["root"])
    items = []
    seen = set()
    for row, entry in enumerate(plan["files"], 1):
        if not isinstance(entry, dict) or any(key not in entry for key in ("source", "fingerprint", "target", "reason")):
            raise PlanError("files の {} 行目には source/fingerprint/target/reason が必要です。".format(row))
        source = validate_source(entry["source"], recursive=recursive)
        if source in seen:
            raise PlanError("source が重複しています: {!r}".format(source))
        seen.add(source)
        expected = validate_fingerprint(entry["fingerprint"], source)
        validate_target(entry["target"], source, allow_no_date=allow_no_date)
        if not isinstance(entry["reason"], str):
            raise PlanError("reason は文字列にしてください: {!r}".format(source))
        items.append({"source": source, "fingerprint": expected, "requested_target": entry["target"], "reason": entry["reason"]})
    return root, items


def _exclusive_copy_replace(dir_fd, source_name, target_name, expected_fp):
    """ハードリンク非対応 FS 向けに O_CREAT|O_EXCL で排他作成＋コピーし、元名・宛先を再確認してから元を削除する。"""
    src_fd = os.open(source_name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dir_fd)
    dst_created = False
    try:
        src_stat = os.fstat(src_fd)
        if not stat.S_ISREG(src_stat.st_mode) or fingerprint(src_stat) != expected_fp:
            raise PlanError("コピー開始前に元ファイルが変化しました。")
        dst_fd = os.open(target_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, stat.S_IMODE(src_stat.st_mode), dir_fd=dir_fd)
        dst_created = True
        try:
            with os.fdopen(src_fd, "rb", closefd=False) as fin, os.fdopen(dst_fd, "wb", closefd=False) as fout:
                shutil.copyfileobj(fin, fout)
                fout.flush()
                os.fsync(dst_fd)
            os.utime(dst_fd, ns=(src_stat.st_atime_ns, src_stat.st_mtime_ns))
            dst_stat = os.fstat(dst_fd)
            if dst_stat.st_size != src_stat.st_size:
                raise PlanError("コピー先のサイズが一致しません。")
        except Exception:
            os.close(dst_fd)
            if dst_created:
                try:
                    os.unlink(target_name, dir_fd=dir_fd)
                except OSError:
                    pass
            raise
        os.close(dst_fd)
        # 削除直前に元ファイルの同一性を再検証する
        cur_stat = os.stat(source_name, dir_fd=dir_fd, follow_symlinks=False)
        if not stat.S_ISREG(cur_stat.st_mode) or fingerprint(cur_stat) != expected_fp:
            raise PlanError("コピー完了後に元ファイルが差し替わったため、両方を残して停止しました。")
    finally:
        os.close(src_fd)
    os.unlink(source_name, dir_fd=dir_fd)


def _link_or_copy_non_overwriting(dir_fd, src_name, dst_name, expected_fp):
    """既存宛先を上書きしない操作（os.link 優先、非対応 FS は排他コピー）で移動する。"""
    try:
        os.link(src_name, dst_name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd, follow_symlinks=False)
    except OSError as exc:
        if exc.errno in HARDLINK_UNSUPPORTED_ERRNOS:
            _exclusive_copy_replace(dir_fd, src_name, dst_name, expected_fp)
            return
        raise
    try:
        linked = os.stat(dst_name, dir_fd=dir_fd, follow_symlinks=False)
        if not stat.S_ISREG(linked.st_mode) or fingerprint(linked) != expected_fp:
            raise PlanError("作成先の同一性を確認できません。作成先を残しました。")
        cur_src = os.stat(src_name, dir_fd=dir_fd, follow_symlinks=False)
        if not stat.S_ISREG(cur_src.st_mode) or fingerprint(cur_src) != expected_fp:
            raise PlanError("元ファイルが変化しました。作成先を残しました。")
        os.unlink(src_name, dir_fd=dir_fd)
    except (OSError, PlanError) as exc:
        raise PlanError("改名を完了できません。作成先を残しました: {}".format(exc)) from exc


def apply_one(item, root_fd):
    """上書きしない改名を実行する。case-only は一時名経由＋非上書き確定で安全に行う。"""
    verify_source(item, root_fd)
    dir_fd, source_name, owned = _open_parent_fd(root_fd, item["source"])
    _, target_name = _parent_and_name(item["target"])
    try:
        if item.get("case_only"):
            tmp_name = f".rename-tmp-{secrets.token_hex(6)}"
            _link_or_copy_non_overwriting(dir_fd, source_name, tmp_name, item["fingerprint"])
            tmp_fp = fingerprint(os.stat(tmp_name, dir_fd=dir_fd, follow_symlinks=False))
            try:
                _link_or_copy_non_overwriting(dir_fd, tmp_name, target_name, tmp_fp)
            except (OSError, PlanError):
                try:
                    _link_or_copy_non_overwriting(dir_fd, tmp_name, source_name, tmp_fp)
                except (OSError, PlanError):
                    pass
                raise
            return

        _link_or_copy_non_overwriting(dir_fd, source_name, target_name, item["fingerprint"])
    finally:
        if owned:
            os.close(dir_fd)


def apply_plan(path, execute, *, allow_no_date=False):
    mode = "apply" if execute else "dry-run"
    counts = {"planned": 0, "renamed": 0, "unchanged": 0, "pending": 0, "error": 0}
    root = None
    root_fd = None
    try:
        root, items = load_plan(path, allow_no_date=allow_no_date)
        root_fd = os.open(str(root), directory_flags())
        for item in items:
            verify_source(item, root_fd)
        allocate(items, root_fd)
    except (OSError, PlanError, RecursionError) as exc:
        if root_fd is not None:
            os.close(root_fd)
        counts["error"] = 1
        emit({"type": "error", "status": "error", "reason": "事前検証に失敗しました。変更はありません: {}".format(exc)})
        emit({"type": "summary", "root": str(root) if root else None, "mode": mode, "counts": counts})
        return 1
    try:
        for item in items:
            result = {"type": "file", "source": item["source"], "target": item["target"], "status": item["status"], "reason": item["reason"]}
            if execute and item["status"] == "planned":
                try:
                    apply_one(item, root_fd)
                    result["status"] = "renamed"
                except (OSError, PlanError, NotImplementedError) as exc:
                    result["status"] = "error"
                    result["reason"] = "適用に失敗しました: {}".format(exc)
            counts[result["status"]] += 1
            emit(result)
    finally:
        os.close(root_fd)
    emit({"type": "summary", "root": str(root), "mode": mode, "counts": counts})
    return 1 if counts["error"] else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("inventory", help="対象ファイルを列挙する。")
    listing.add_argument("directory", metavar="ABS_DIR", help="対象フォルダの絶対パス。")
    listing.add_argument("--recursive", action="store_true", help="サブフォルダ内も再帰的に列挙する。")
    applying = commands.add_parser("apply", help="計画を検証し、既定では改名予定のみ表示する。")
    applying.add_argument("plan", metavar="PLAN", help="inventory を基に編集した JSON 計画。")
    applying.add_argument("--apply", action="store_true", help="実際に改名する。")
    applying.add_argument("--allow-no-date", action="store_true", help="YYYY-MM-DD_ なしのリネームを許可する。")
    args = parser.parse_args()
    if args.command == "apply":
        return apply_plan(args.plan, args.apply, allow_no_date=args.allow_no_date)
    try:
        emit(inventory(directory_root(args.directory), recursive=args.recursive))
    except (OSError, PlanError) as exc:
        print("エラー: {}".format(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
