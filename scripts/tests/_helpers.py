"""scripts/tests/ 配下で共有するテスト用ヘルパー。"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[2]


def clone_tree(src: Path, dst: Path) -> Path:
    """テンプレートディレクトリを独立複製する。"""
    shutil.copytree(src, dst, symlinks=True)
    return dst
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
    for kind in ("review-implementation-approach", "review-code-changes"):
        shutil.copytree(REPO_ROOT / "skills" / kind / "assets", skills_root / "skills" / kind / "assets")
    return scripts_dir
