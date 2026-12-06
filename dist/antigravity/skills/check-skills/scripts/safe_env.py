#!/usr/bin/env python3
"""PATH 解決・Python/外部 CLI 探索・子プロセス環境の最小浄化を行う共通ヘルパー。"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess

STANDARD_BIN_DIRS = (
    "/opt/homebrew/bin",
    "/usr/local/bin",
    "/usr/bin",
    "/bin",
)

PYTHON_CANDIDATES = (
    "python3",
    "python3.14",
    "python3.13",
    "python3.12",
    "python3.11",
    "python3.10",
    "python3.9",
)


def cli_config_path() -> Path:
    xdg_config = os.environ.get("XDG_CONFIG_HOME", "").strip()
    if xdg_config:
        return Path(xdg_config) / "agent-skills" / "cli.json"
    return Path.home() / ".config" / "agent-skills" / "cli.json"


def legacy_runtime_root() -> Path:
    xdg_data = os.environ.get("XDG_DATA_HOME", "").strip()
    if xdg_data:
        return Path(xdg_data) / "agent-skills" / "runtime"
    return Path.home() / ".local" / "share" / "agent-skills" / "runtime"


def _is_executable_file(path: Path) -> bool:
    try:
        return path.is_file() and os.access(path, os.X_OK)
    except OSError:
        return False


def _search_dirs(extra_dirs: tuple[Path, ...] = ()) -> list[Path]:
    dirs: list[Path] = []
    seen: set[str] = set()
    raw_entries: list[str] = []
    path_env = os.environ.get("PATH", "")
    if path_env:
        raw_entries.extend(entry for entry in path_env.split(os.pathsep) if entry)
    raw_entries.extend(str(d) for d in extra_dirs)
    raw_entries.extend(STANDARD_BIN_DIRS)
    raw_entries.append(str(Path.home() / ".local" / "bin"))
    for entry in raw_entries:
        if entry and entry not in seen:
            seen.add(entry)
            dirs.append(Path(entry))
    return dirs


def clean_child_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """外部 CLI・ワーカー起動時に親の AGENT_SKILLS_PRODUCT 等が漏れない環境を返す。"""
    env = os.environ.copy()
    for name in ("AGENT_SKILLS_PRODUCT", "PYTHONPATH", "PYTHONHOME"):
        env.pop(name, None)
    if extra:
        env.update(extra)
    return env


def build_safe_path(caller_path: str, python_bin: str = "", bash_bin: str = "") -> str:
    """呼び出し元の PATH を維持しつつ、最小 PATH 環境向けに標準ディレクトリを補完する。"""
    result: list[str] = []
    seen: set[str] = set()
    candidates: list[str] = []
    if caller_path:
        candidates.extend(entry for entry in caller_path.split(os.pathsep) if entry)
    for binary in (python_bin, bash_bin):
        if binary:
            candidates.append(str(Path(binary).parent))
    candidates.extend(STANDARD_BIN_DIRS)
    candidates.append(str(Path.home() / ".local" / "bin"))
    for entry in candidates:
        if entry and entry not in seen and Path(entry).is_dir():
            seen.add(entry)
            result.append(entry)
    return os.pathsep.join(result)


def resolve_cli(name: str, *, extra_dirs: tuple[Path, ...] = ()) -> str | None:
    """PATH および ~/.local/bin から実行ファイルを解決する。"""
    dirs: list[Path] = []
    seen: set[str] = set()
    path_env = os.environ.get("PATH", "")
    for entry in path_env.split(os.pathsep):
        if entry and entry not in seen:
            seen.add(entry)
            dirs.append(Path(entry))
    for extra in (*extra_dirs, Path.home() / ".local" / "bin"):
        entry = str(extra)
        if entry and entry not in seen:
            seen.add(entry)
            dirs.append(Path(entry))
    for directory in dirs:
        candidate = directory / name
        if _is_executable_file(candidate):
            return str(candidate)
    return None


def _python_meets_version(candidate: Path, min_version: tuple[int, int]) -> bool:
    if not _is_executable_file(candidate):
        return False
    major, minor = min_version
    try:
        res = subprocess.run(
            [str(candidate), "-B", "-c", f"import sys; sys.exit(0 if sys.version_info >= ({major}, {minor}) else 1)"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
        return res.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def resolve_python(min_version: tuple[int, int] = (3, 11), *, preferred: str = "") -> str | None:
    """指定バージョン以上の Python 実行ファイルを探索する。"""
    direct_candidates: list[str] = []
    if preferred:
        direct_candidates.append(preferred)
    env_py = os.environ.get("AGENT_SKILLS_PYTHON", "").strip()
    if env_py:
        direct_candidates.append(env_py)
    for raw in direct_candidates:
        cand = Path(raw)
        if _python_meets_version(cand, min_version):
            return str(cand)
    for directory in _search_dirs():
        for name in PYTHON_CANDIDATES:
            cand = directory / name
            if _python_meets_version(cand, min_version):
                return str(cand)
    return None
