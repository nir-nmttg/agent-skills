#!/usr/bin/env python3
"""信頼済みディレクトリ検証・安全な PATH 構築・外部 CLI 解決・子プロセス環境浄化の共通ヘルパー（Python 3.9 互換）。"""
from __future__ import annotations

import os
from pathlib import Path
import stat

TRUSTED_BIN_DIRS = (
    "/opt/homebrew/bin",
    "/usr/local/bin",
    "/usr/bin",
    "/bin",
)


def nearest_git_root(cwd: Path) -> Path | None:
    for candidate in (cwd, *cwd.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def _is_broad_root(candidate: Path) -> bool:
    """システムルート（/）や $HOME 自身・その祖先ディレクトリを除外対象から外す。"""
    if candidate == candidate.parent:
        return True
    try:
        home = Path.home()
        home_resolved = home.resolve()
        if home.is_relative_to(candidate) or home_resolved.is_relative_to(candidate):
            return True
    except (OSError, RuntimeError):
        pass
    return False


def forbidden_workspace_roots(extra_dirs: tuple[Path, ...] = ()) -> list[Path]:
    roots: list[Path] = []
    candidates: list[Path] = []
    try:
        candidates.append(Path.cwd())
    except OSError:
        pass
    candidates.extend(extra_dirs)

    for raw in candidates:
        bases = [raw]
        try:
            bases.append(raw.resolve())
        except OSError:
            pass
        for base in bases:
            if not _is_broad_root(base):
                roots.append(base)
            git_root = nearest_git_root(base)
            if git_root is not None:
                if not _is_broad_root(git_root):
                    roots.append(git_root)
                try:
                    git_resolved = git_root.resolve()
                    if not _is_broad_root(git_resolved):
                        roots.append(git_resolved)
                except OSError:
                    pass
    return roots


def is_safe_owner_and_mode(st: os.stat_result, euid: int, *, allow_owner_group_write: bool = True) -> bool:
    if st.st_uid not in (0, euid):
        return False
    if st.st_mode & 0o002:
        return False
    if (not allow_owner_group_write or st.st_uid != euid) and (st.st_mode & 0o020):
        return False
    return True


def is_safe_exec_dir(
    raw_dir: str | Path,
    *,
    check_workspace: bool = True,
    forbidden_roots: list[Path] | None = None,
    euid: int | None = None,
    extra_dirs: tuple[Path, ...] = (),
) -> bool:
    dir_str = str(raw_dir)
    if not dir_str or not dir_str.startswith("/"):
        return False
    candidate = Path(dir_str)
    try:
        resolved = candidate.resolve(strict=True)
        st = os.stat(resolved)
    except OSError:
        return False
    if not stat.S_ISDIR(st.st_mode):
        return False
    effective_uid = os.geteuid() if euid is None else euid
    if not is_safe_owner_and_mode(st, effective_uid):
        return False
    if check_workspace:
        roots = forbidden_workspace_roots(extra_dirs) if forbidden_roots is None else forbidden_roots
        for root in roots:
            if candidate.is_relative_to(root) or resolved.is_relative_to(root):
                return False
    return True


def is_safe_executable(
    path: Path,
    *,
    check_workspace: bool = False,
    require_trusted_dir: bool = False,
    forbidden_roots: list[Path] | None = None,
    euid: int | None = None,
    extra_dirs: tuple[Path, ...] = (),
) -> bool:
    if not str(path).startswith("/"):
        return False
    if require_trusted_dir and str(path.parent) not in TRUSTED_BIN_DIRS:
        return False
    effective_uid = os.geteuid() if euid is None else euid
    if not is_safe_exec_dir(
        path.parent,
        check_workspace=check_workspace,
        forbidden_roots=forbidden_roots,
        euid=effective_uid,
        extra_dirs=extra_dirs,
    ):
        return False
    try:
        resolved = path.resolve(strict=True)
        st = os.stat(resolved)
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode):
        return False
    if not os.access(path, os.X_OK):
        return False
    if not is_safe_owner_and_mode(st, effective_uid):
        return False
    # symlink 解決先も別ディレクトリにある場合は所有者・権限・ワークスペース外条件を検証する
    if resolved.parent != path.parent:
        if not is_safe_exec_dir(
            resolved.parent,
            check_workspace=check_workspace,
            forbidden_roots=forbidden_roots,
            euid=effective_uid,
            extra_dirs=extra_dirs,
        ):
            return False
    return True


def clean_child_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """外部 CLI・ワーカー起動時に親の AGENT_SKILLS_PRODUCT 等が漏れない環境を返す。"""
    env = os.environ.copy()
    env.pop("AGENT_SKILLS_PRODUCT", None)
    if extra:
        env.update(extra)
    return env


def build_safe_path(caller_path: str, python_bin: str, bash_bin: str) -> str:
    euid = os.geteuid()
    forbidden = forbidden_workspace_roots()
    trusted_dirs = [
        str(Path(python_bin).parent),
        str(Path(bash_bin).parent),
        "/usr/bin",
        "/bin",
    ]
    result: list[str] = []
    seen: set[str] = set()
    # 呼び出し元の安全ディレクトリ順序（例: /opt/homebrew/bin > /usr/bin）を保つ
    for entry in caller_path.split(os.pathsep):
        if entry and entry not in seen and is_safe_exec_dir(
            entry, check_workspace=True, forbidden_roots=forbidden, euid=euid
        ):
            seen.add(entry)
            result.append(entry)
    # 信頼済みシステムディレクトリが不足していればワークスペース除外なしで補完する
    for entry in trusted_dirs:
        if entry and entry not in seen and is_safe_exec_dir(
            entry, check_workspace=False, forbidden_roots=forbidden, euid=euid
        ):
            seen.add(entry)
            result.append(entry)
    return os.pathsep.join(result)


def resolve_cli(name: str, *, extra_dirs: tuple[Path, ...] = ()) -> str | None:
    forbidden = forbidden_workspace_roots(extra_dirs)
    euid = os.geteuid()
    path_env = os.environ.get("PATH", "")
    for raw_dir in path_env.split(os.pathsep):
        if not raw_dir:
            continue
        candidate = Path(raw_dir) / name
        if is_safe_executable(candidate, check_workspace=True, forbidden_roots=forbidden, euid=euid):
            return str(candidate)
    fallback = Path.home() / ".local/bin" / name
    if is_safe_executable(fallback, check_workspace=True, forbidden_roots=forbidden, euid=euid):
        return str(fallback)
    return None
