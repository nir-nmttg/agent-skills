#!/usr/bin/env python3
"""agy CLI のモデル照会・stream-json 解析・権限拒否判定の共通ヘルパー（Python 3.9 互換）。"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from safe_env import clean_child_env, write_json_atomic, xdg_dir

ANSI_ESCAPE_RE = re.compile(rb"\x1b\[[0-9;]*m")
AGY_STDERR_DENIAL_RE = re.compile(
    r'\bauto[- ]?denied\b|\bsoft[- ]?denied\b|\btool\s+(?:call\s+|execution\s+|use\s+)?(?:was\s+)?denied\b|required\s+the\s+"[^"]+"\s+permission',
    re.I,
)
AGY_STEP_PERMISSION_ERROR_RE = re.compile(
    r"permission check failed|matches user-configured deny rule|user denied permission",
    re.I,
)
AGY_MODELS_CACHE_TTL_SECONDS = 86400
AGY_PROBE_TTL_SECONDS = 300
DIAGNOSTIC_AGY_TIMEOUT = 30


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


def invalidate_agy_models_cache(command: str | None = None) -> None:
    cache_path = _agy_models_cache_path()
    if not cache_path.is_file():
        return
    if command is None:
        cache_path.unlink(missing_ok=True)
        return
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("signature") == _agy_command_signature(command):
            cache_path.unlink(missing_ok=True)
    except (OSError, json.JSONDecodeError):
        cache_path.unlink(missing_ok=True)


def query_agy_models_with_meta(
    command: str,
    *,
    timeout: int = 120,
    cwd: Path | None = None,
    use_cache: bool = True,
    force_refresh: bool = False,
    ttl_seconds: int = AGY_MODELS_CACHE_TTL_SECONDS,
) -> tuple[str, bytes, bytes, str, bool]:
    """agy models を照会し (status, stdout, stderr, error, from_cache) を返す。"""
    sig = _agy_command_signature(command)
    cache_path = _agy_models_cache_path()
    if use_cache and not force_refresh and ttl_seconds > 0 and not os.environ.get("FAKE_AGY_MODELS") and cache_path.is_file():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if (
                isinstance(cached, dict)
                and cached.get("signature") == sig
                and isinstance(cached.get("stdout"), str)
            ):
                raw_ts = cached.get("timestamp")
                if isinstance(raw_ts, (int, float)) and not isinstance(raw_ts, bool):
                    age = time.time() - float(raw_ts)
                    if math.isfinite(age) and 0 <= age <= ttl_seconds:
                        return "ok", cached["stdout"].encode("utf-8"), b"", "", True
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            pass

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
        return "indeterminate", b"", b"", f"agy models を確認できません: {error}", False
    if result.returncode < 0:
        return "indeterminate", result.stdout, result.stderr, f"agy models がシグナル終了しました (exit={result.returncode})", False
    if result.returncode > 0:
        if (use_cache or force_refresh) and not os.environ.get("FAKE_AGY_MODELS"):
            invalidate_agy_models_cache(command)
        return "nonzero", result.stdout, result.stderr, f"agy models が失敗しました (exit={result.returncode})", False
    if (use_cache or force_refresh) and ttl_seconds > 0 and not os.environ.get("FAKE_AGY_MODELS"):
        try:
            write_json_atomic(
                cache_path,
                {
                    "signature": sig,
                    "timestamp": time.time(),
                    "stdout": result.stdout.decode("utf-8", errors="replace"),
                },
                indent=None,
            )
        except OSError:
            pass
    return "ok", result.stdout, result.stderr, "", False


def query_agy_models(
    command: str,
    *,
    timeout: int = 120,
    cwd: Path | None = None,
    use_cache: bool = True,
    force_refresh: bool = False,
    ttl_seconds: int = AGY_MODELS_CACHE_TTL_SECONDS,
) -> tuple[str, bytes, bytes, str]:
    status, stdout, stderr, error, _ = query_agy_models_with_meta(
        command,
        timeout=timeout,
        cwd=cwd,
        use_cache=use_cache,
        force_refresh=force_refresh,
        ttl_seconds=ttl_seconds,
    )
    return status, stdout, stderr, error


def _agy_models_cache_path() -> Path:
    return xdg_dir("XDG_CACHE_HOME", ".cache") / "agent-skills" / "agy-models.json"


def _agy_command_signature(command: str) -> str:
    target = command
    if not Path(target).is_absolute():
        resolved_which = shutil.which(target)
        if resolved_which:
            target = resolved_which
    try:
        resolved = Path(target).resolve(strict=True)
        st = resolved.stat()
        return f"{resolved}:{st.st_mtime_ns}:{st.st_size}"
    except OSError:
        return command
