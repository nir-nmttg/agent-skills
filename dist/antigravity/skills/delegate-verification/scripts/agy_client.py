#!/usr/bin/env python3
"""agy CLI のモデル照会・stream-json 解析・権限拒否判定の共通ヘルパー（Python 3.9 互換）。"""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from safe_env import clean_child_env

ANSI_ESCAPE_RE = re.compile(rb"\x1b\[[0-9;]*m")
AGY_STDERR_DENIAL_RE = re.compile(
    r'\bauto[- ]?denied\b|\bsoft[- ]?denied\b|\btool\s+(?:call\s+|execution\s+|use\s+)?(?:was\s+)?denied\b|required\s+the\s+"[^"]+"\s+permission',
    re.I,
)
AGY_STEP_PERMISSION_ERROR_RE = re.compile(
    r"permission check failed|matches user-configured deny rule|user denied permission",
    re.I,
)


def parse_json_lines(data: bytes | str) -> list[dict]:
    text = data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data
    events: list[dict] = []
    for line in text.splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            events.append(item)
    return events


def normalize_denied_actions(raw_denied: object) -> list:
    if isinstance(raw_denied, list):
        return raw_denied
    if raw_denied:
        return [raw_denied]
    return []


def format_denied_actions(denied_actions: list) -> str:
    formatted: list[str] = []
    for item in denied_actions:
        if isinstance(item, dict):
            action = item.get("action") or item.get("display_name") or str(item)
            display = item.get("display_name")
            formatted.append(f"{action}({display})" if display and display != action else str(action))
        else:
            formatted.append(str(item))
    return ", ".join(formatted)


def strip_ansi(data: bytes) -> str:
    return ANSI_ESCAPE_RE.sub(b"", data).decode("utf-8", errors="replace")


def parse_agy_model_list(stdout: bytes) -> set[str]:
    text = strip_ansi(stdout)
    return {line.strip().split()[0] for line in text.splitlines() if line.strip()}


def query_agy_models(
    command: str,
    *,
    timeout: int = 120,
    cwd: Path | None = None,
) -> tuple[str, bytes, bytes, str]:
    env = clean_child_env({"GIT_OPTIONAL_LOCKS": "0"})
    try:
        result = subprocess.run(
            [command, "models"],
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout if timeout > 0 else None,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return "indeterminate", b"", b"", f"agy models を確認できません: {error}"
    if result.returncode < 0:
        return "indeterminate", result.stdout, result.stderr, f"agy models がシグナル終了しました (exit={result.returncode})"
    if result.returncode > 0:
        return "nonzero", result.stdout, result.stderr, f"agy models が失敗しました (exit={result.returncode})"
    return "ok", result.stdout, result.stderr, ""
