"""scripts/tests/ 配下で共有するテスト用ヘルパー。"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[2]
REVIEW_SCRIPT_FILES = (
    "git_state.py",
    "safe_env.py",
    "agy_client.py",
    "review_config.py",
    "review_providers.py",
    "review_diff.py",
    "review_engine.py",
    "review.py",
)
_GIT_ENV_STRIP = (
    "GIT_CONFIG",
    "GIT_CONFIG_GLOBAL",
    "GIT_CONFIG_SYSTEM",
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
)


def clone_tree(src: Path, dst: Path) -> Path:
    """テンプレートディレクトリを独立複製する。"""
    shutil.copytree(src, dst, symlinks=True)
    return dst


def run_cmd(
    *args: str | Path,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    check: bool = True,
    input_text: str | None = None,
    errors: str | None = "replace",
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [str(arg) for arg in args],
        cwd=str(cwd) if cwd is not None else None,
        env=env,
        input=input_text,
        capture_output=True,
        text=True,
        errors=errors,
        check=False,
    )
    if check and result.returncode != 0:
        raise AssertionError(
            f"{args} failed ({result.returncode}):\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )
    return result


def load_script_module(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise AssertionError(f"Failed to load module spec from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@contextmanager
def isolated_sys_modules(
    module_names: tuple[str, ...],
    extra_sys_path: Path | None = None,
    *,
    dont_write_bytecode: bool | None = None,
) -> Iterator[None]:
    """指定モジュール群と sys.path（任意で dont_write_bytecode）を退避・復元する。"""
    saved_modules = {name: sys.modules.get(name) for name in module_names}
    saved_path = list(sys.path)
    prev_dont_write = sys.dont_write_bytecode
    for name in module_names:
        sys.modules.pop(name, None)
    if extra_sys_path is not None:
        sys.path.insert(0, str(extra_sys_path))
    if dont_write_bytecode is not None:
        sys.dont_write_bytecode = dont_write_bytecode
    try:
        yield
    finally:
        if dont_write_bytecode is not None:
            sys.dont_write_bytecode = prev_dont_write
        for name, mod in saved_modules.items():
            if mod is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = mod
        sys.path[:] = saved_path


def clean_git_env(home: Path | None = None, env: dict[str, str] | None = None) -> dict[str, str]:
    git_env = dict(os.environ if env is None else env)
    for key in _GIT_ENV_STRIP:
        git_env.pop(key, None)
    if home is not None:
        home.mkdir(parents=True, exist_ok=True)
        git_env["HOME"] = str(home)
        git_env["XDG_CONFIG_HOME"] = str(home / ".config")
    return git_env


def init_git_repo(
    repo: Path,
    *,
    branch: str | None = None,
    env: dict[str, str] | None = None,
    initial_commit: bool = True,
) -> Path:
    repo.mkdir(parents=True, exist_ok=True)
    git_env = clean_git_env(env=env)
    init_args: list[str] = ["git", "init", "-q"]
    if branch:
        init_args.extend(["-b", branch])
    run_cmd(*init_args, cwd=repo, env=git_env, check=True)
    # コミット直後の clone_tree と Git の自動保守による maintenance.lock の作成・削除が競合するのを防ぐ。
    run_cmd("git", "config", "--local", "maintenance.auto", "false", cwd=repo, env=git_env, check=True)
    run_cmd("git", "config", "--local", "user.name", "test", cwd=repo, env=git_env, check=True)
    run_cmd("git", "config", "--local", "user.email", "test@example.invalid", cwd=repo, env=git_env, check=True)
    if initial_commit:
        run_cmd(
            "git",
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgSign=false",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "initial",
            cwd=repo,
            env=git_env,
            check=True,
        )
    return repo


def write_executable(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)
    return path


def copy_review_scripts(
    dest_dir: Path,
    *,
    exclude: tuple[str, ...] = (),
    extra: tuple[str, ...] = (),
) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    excluded = set(exclude)
    for name in (*REVIEW_SCRIPT_FILES, *extra):
        if name in excluded:
            continue
        shutil.copy2(REPO_ROOT / "scripts" / name, dest_dir / name)


def setup_review_checkout(
    skills_root: Path,
    *,
    marker_text: str = "test\n",
    exclude: tuple[str, ...] = (),
    extra: tuple[str, ...] = (),
) -> Path:
    """テスト用のスキル集ルート（.agent-skills-root・レビュー用スクリプト・assets）を構築し scripts/ を返す。"""
    skills_root.mkdir(parents=True, exist_ok=True)
    (skills_root / ".agent-skills-root").write_text(marker_text, encoding="utf-8")
    scripts_dir = skills_root / "scripts"
    copy_review_scripts(scripts_dir, exclude=exclude, extra=extra)
    assets = Path("skills/review-code-changes/assets")
    shutil.copytree(REPO_ROOT / assets, skills_root / assets)
    return scripts_dir
