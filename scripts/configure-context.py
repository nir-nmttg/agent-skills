#!/usr/bin/env python3
"""Codex と Claude Code のユーザー設定に 1M 用の値を設定する。"""

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import tomllib


CODEX_SETTINGS = {
    "model_context_window": 1_000_000,
    "model_auto_compact_token_limit": 900_000,
}
CLAUDE_WINDOW = 1_000_000
TOML_INTEGER_ASSIGNMENT = re.compile(
    r"""^[ \t]*(?:[\w-]+|"(?:[^"\\\r\n]|\\[^\r\n])*"|'[^'\r\n]*')[ \t]*=[ \t]*"""
    r"(?P<value>[+-]?\d[0-9a-fA-F_xob]*)(?=[ \t]*(?:#|\r?$))",
    re.MULTILINE,
)


def replace_toml_integer(text, key, value):
    for assignment in TOML_INTEGER_ASSIGNMENT.finditer(text):
        try:
            before = tomllib.loads(text[:assignment.start()])
            through = tomllib.loads(text[:assignment.end()])
        except tomllib.TOMLDecodeError:
            continue
        # 複数行文字列やテーブルにある同名キーを避ける。
        if key not in before and key in through:
            start, end = assignment.span("value")
            return text[:start] + str(value) + text[end:]
    raise ValueError(f"トップレベルの整数設定 {key} を更新できません。")


def configure_codex(text):
    current = tomllib.loads(text)
    missing = []
    for key, value in CODEX_SETTINGS.items():
        if key not in current:
            missing.append(f"{key} = {value}\n")
        elif type(current[key]) is not int:
            raise ValueError(f"{key} には整数を指定してください。")
        elif current[key] != value:
            text = replace_toml_integer(text, key, value)
    updated = "".join(missing) + text
    parsed = tomllib.loads(updated)
    if any(parsed.get(key) != value for key, value in CODEX_SETTINGS.items()):
        raise ValueError("Codex の設定値を確認できません。")
    return updated


def unique_json_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("JSON に重複したキーがあります。")
    return result


def reject_json_constant(_):
    raise ValueError("JSON に無効な数値があります。")


def configure_claude(text):
    current = json.loads(text, object_pairs_hook=unique_json_object, parse_constant=reject_json_constant)
    if not isinstance(current, dict):
        raise ValueError("Claude Code の設定には JSON オブジェクトが必要です。")
    value = current.get("autoCompactWindow")
    if type(value) is int and value == CLAUDE_WINDOW:
        return text
    current["autoCompactWindow"] = CLAUDE_WINDOW
    return json.dumps(current, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def read_existing(path):
    try:
        file_stat = path.stat()
    except FileNotFoundError:
        return None, None
    if not stat.S_ISREG(file_stat.st_mode):
        raise ValueError("設定ファイルには通常のファイルを指定してください。")
    access = (stat.S_IMODE(file_stat.st_mode), file_stat.st_uid, file_stat.st_gid)
    return path.read_bytes(), access


@dataclass
class Change:
    path: Path
    destination: Path
    original: bytes | None
    access: tuple[int, int, int] | None
    updated: bytes

    def save(self):
        if self.original == self.updated:
            return
        self.destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.destination.parent, delete=False) as temporary:
            temp_path = Path(temporary.name)
            try:
                if self.access is not None:
                    # POSIX モードに加え、元ファイルの ACL を引き継ぐ。
                    copied = subprocess.run(["cp", "-p", self.destination, temp_path], check=False)
                    copied_stat = os.fstat(temporary.fileno())
                    copied_access = (stat.S_IMODE(copied_stat.st_mode), copied_stat.st_uid, copied_stat.st_gid)
                    if (copied.returncode or copied_access != self.access
                            or not os.path.samestat(copied_stat, temp_path.stat())):
                        raise ValueError("既存設定のアクセス権を引き継げません。")
                temporary.truncate(0)
                temporary.write(self.updated)
                temporary.flush()
                if (self.path.resolve(strict=self.path.is_symlink()) != self.destination
                        or read_existing(self.destination) != (self.original, self.access)):
                    raise ValueError("別の処理が設定ファイルを変更しました。導入を再実行してください。")
                temp_path.replace(self.destination)
            finally:
                temp_path.unlink(missing_ok=True)
        print(f"configured  {self.path}")


def prepare(path, configure, initial):
    destination = path.resolve(strict=path.is_symlink())
    original, access = read_existing(destination)
    text = original.decode("utf-8") if original is not None else initial
    updated = configure(text).encode("utf-8")
    if original != updated and access is not None:
        mode, _, _ = access
        write_bits = stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
        if not mode & write_bits or not os.access(destination, os.W_OK):
            raise ValueError("設定ファイルに書き込めません。")
    return Change(path, destination, original, access, updated)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("codex_config")
    parser.add_argument("claude_settings")
    args = parser.parse_args()
    changes = []
    try:
        for filename, configure, initial in (
            (args.codex_config, configure_codex, ""),
            (args.claude_settings, configure_claude, "{}"),
        ):
            if not filename:
                continue
            path = Path(filename)
            change = prepare(path, configure, initial)
            if any(previous.destination == change.destination for previous in changes):
                raise ValueError("Codex と Claude Code に同じ設定ファイルが指定されています。")
            changes.append(change)
        if not args.check:
            for change in changes:
                path = change.path
                change.save()
    except (OSError, ValueError, RuntimeError) as error:
        print(f"{path}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
