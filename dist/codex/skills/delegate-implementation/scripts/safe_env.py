#!/usr/bin/env python3
"""PATH 解決・Python/外部 CLI 探索・子プロセス環境の最小浄化・ファイル複製を行う共通ヘルパー。"""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile

PRODUCTS = ("claude-code", "codex", "antigravity")
CLI_PRODUCTS = ("codex", "antigravity")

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

GIT_ENV_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_PREFIX",
)

_CLONEFILE_UNINITIALIZED = object()
_CLONEFILE_FUNC = _CLONEFILE_UNINITIALIZED
_CLONE_NOFOLLOW = 0x0001


def resolve_product(explicit: str | None = None) -> str:
    product = explicit or os.environ.get("AGENT_SKILLS_PRODUCT") or ""
    if product not in PRODUCTS:
        if not product:
            raise ValueError(f"製品を --product で指定してください（候補: {', '.join(PRODUCTS)}）")
        raise ValueError(f"未対応の製品です: {product}")
    return product


def resolve_skills_root(start: Path | str | None = None) -> Path:
    """起点パスから親へ 1 パス探索し、メイン checkout のルートを返す。"""
    origin = Path(start).resolve() if start is not None else Path(__file__).resolve()
    candidates = [origin, *origin.parents] if origin.is_dir() else list(origin.parents)
    for parent in candidates:
        marker = parent / ".agent-skills-root"
        if marker.is_file() and not marker.is_symlink():
            return parent
    raise ValueError("スキル集のルートが見つかりません。メイン checkout からリンクしてください")


def write_json_atomic(
    path: Path | str,
    data: object,
    *,
    fsync: bool = False,
    indent: int | None = 2,
) -> None:
    """JSON を一時ファイルへ書き出してから os.replace で原子的に置換する。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    stream = NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent, delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            json.dump(data, stream, ensure_ascii=False, indent=indent)
            stream.write("\n")
            if fsync:
                stream.flush()
                os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def xdg_dir(env_name: str, default_rel: str) -> Path:
    configured = os.environ.get(env_name, "")
    if configured:
        candidate = Path(configured)
        if candidate.is_absolute():
            return candidate
    return Path.home() / default_rel


def cli_config_path() -> Path:
    return xdg_dir("XDG_CONFIG_HOME", ".config") / "agent-skills" / "cli.json"


def clean_child_env(extra: dict[str, str] | None = None, *, strip_git: bool = False) -> dict[str, str]:
    """外部 CLI・ワーカー起動時に親の AGENT_SKILLS_PRODUCT 等が漏れない環境を返す。"""
    env = os.environ.copy()
    names: tuple[str, ...] = ("AGENT_SKILLS_PRODUCT", "PYTHONPATH", "PYTHONHOME")
    if strip_git:
        names = (*names, *GIT_ENV_VARS)
    for name in names:
        env.pop(name, None)
    if extra:
        env.update(extra)
    return env


def build_safe_path(caller_path: str, python_bin: str = "", bash_bin: str = "") -> str:
    """呼び出し元の PATH を維持しつつ、最小 PATH 環境向けに標準ディレクトリを補完する。"""
    candidates: list[str] = []
    if caller_path:
        candidates.extend(entry for entry in caller_path.split(os.pathsep) if entry)
    for binary in (python_bin, bash_bin):
        if binary:
            candidates.append(str(Path(binary).parent))
    candidates.extend(STANDARD_BIN_DIRS)
    candidates.append(str(Path.home() / ".local" / "bin"))
    return os.pathsep.join(str(d) for d in _dedup_dirs(candidates) if d.is_dir())


def resolve_cli(name: str) -> str | None:
    """PATH および ~/.local/bin から実行ファイルを解決する。"""
    path_env = os.environ.get("PATH", "")
    raw = [entry for entry in path_env.split(os.pathsep) if entry]
    raw.append(str(Path.home() / ".local" / "bin"))
    for directory in _dedup_dirs(raw):
        if not directory.is_absolute():
            continue
        candidate = directory / name
        if _is_executable_file(candidate):
            return str(candidate)
    return None


def resolve_python(min_version: tuple[int, int] = (3, 11)) -> str | None:
    """指定バージョン以上の Python 実行ファイルを探索する（常に絶対パスを返す）。"""
    env_py = os.environ.get("AGENT_SKILLS_PYTHON", "").strip()
    if env_py:
        if "/" in env_py or (os.sep in env_py):
            raw_cand = Path(env_py)
            if raw_cand.is_absolute():
                cand: Path | None = Path(os.path.abspath(env_py))
            else:
                try:
                    cand = raw_cand.parent.resolve(strict=True) / raw_cand.name
                except OSError:
                    cand = None
        else:
            resolved_cli = resolve_cli(env_py)
            cand = Path(resolved_cli) if resolved_cli else None
        if cand is not None and cand.is_absolute() and _python_meets_version(cand, min_version):
            return str(cand)
    for directory in _search_dirs():
        if not directory.is_absolute():
            continue
        for name in PYTHON_CANDIDATES:
            cand = directory / name
            if _python_meets_version(cand, min_version):
                return str(cand)
    return None


def clone_or_copy(src: Path | str, dst: Path | str, *, use_cow: bool = True) -> bool:
    """macOS では clonefile(CLONE_NOFOLLOW) で CoW 複製し、未対応・失敗時は shutil.copyfile へフォールバックする。

    戻り値は今回の呼び出しで CoW が成功したか（連続処理で False を受けたら以後の試行を省略できる）。
    """
    src_path = Path(src)
    dst_path = Path(dst)
    if use_cow:
        clonefile = _get_clonefile()
        if clonefile is not None:
            try:
                if dst_path.exists() or dst_path.is_symlink():
                    dst_path.unlink()
                rc = clonefile(os.fsencode(src_path), os.fsencode(dst_path), _CLONE_NOFOLLOW)
                if rc == 0:
                    return True
            except OSError:
                pass
    shutil.copyfile(src_path, dst_path)
    return False


def _dedup_dirs(raw_entries: list[str]) -> list[Path]:
    dirs: list[Path] = []
    seen: set[str] = set()
    for entry in raw_entries:
        if entry and entry not in seen:
            seen.add(entry)
            dirs.append(Path(entry))
    return dirs


def _is_executable_file(path: Path) -> bool:
    try:
        return path.is_file() and os.access(path, os.X_OK)
    except OSError:
        return False


def _search_dirs() -> list[Path]:
    raw_entries: list[str] = []
    path_env = os.environ.get("PATH", "")
    if path_env:
        raw_entries.extend(entry for entry in path_env.split(os.pathsep) if entry)
    raw_entries.extend(STANDARD_BIN_DIRS)
    raw_entries.append(str(Path.home() / ".local" / "bin"))
    return _dedup_dirs(raw_entries)


def _python_meets_version(candidate: Path, min_version: tuple[int, int]) -> bool:
    if not _is_executable_file(candidate):
        return False
    major, minor = min_version
    try:
        res = subprocess.run(
            [str(candidate), "-B", "-c", f"import sys; print('OK' if sys.version_info >= ({major}, {minor}) else 'NG')"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=10,
            check=False,
        )
        return res.returncode == 0 and res.stdout.strip() == "OK"
    except (OSError, subprocess.TimeoutExpired):
        return False


def _get_clonefile():
    global _CLONEFILE_FUNC
    if _CLONEFILE_FUNC is not _CLONEFILE_UNINITIALIZED:
        return _CLONEFILE_FUNC
    if sys.platform != "darwin":
        _CLONEFILE_FUNC = None
        return None
    try:
        libc = ctypes.CDLL("libc.dylib", use_errno=True)
        func = libc.clonefile
        func.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
        func.restype = ctypes.c_int
        _CLONEFILE_FUNC = func
    except (OSError, AttributeError):
        _CLONEFILE_FUNC = None
    return _CLONEFILE_FUNC
