"""配布テストで共有するテンプレートビルド用ベースクラス。"""
from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from _helpers import REPO_ROOT as ROOT, clone_tree, load_script_module, run_cmd as run


class DistributionTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._template_temp = TemporaryDirectory(prefix="agent-skills-dist-tpl-")
        cls._template_repo = Path(cls._template_temp.name).resolve() / "skill sources"
        ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
        for directory in ("skills", "targets", "scripts", "references"):
            shutil.copytree(ROOT / directory, cls._template_repo / directory, ignore=ignore)
        shutil.copy2(ROOT / ".agent-skills-root", cls._template_repo)
        run(sys.executable, "-B", cls._template_repo / "scripts/build-skills.py", "--write")
        cls._template_scripts_bytes = cls._snapshot_scripts(cls._template_repo / "scripts")
        if cls._template_scripts_bytes is None:
            raise AssertionError("テンプレートの scripts/ 走査に失敗しました")
        cls._build_mod = cls._load_build_module(cls._template_repo / "scripts/build-skills.py")

    @classmethod
    def tearDownClass(cls):
        cls._template_temp.cleanup()

    @staticmethod
    def _load_build_module(script_path: Path):
        helper_names = (
            "build_validators",
            "cli_manifest",
            "dist_catalog",
            "agy_client",
            "review_config",
            "review_providers",
            "safe_env",
        )
        saved_modules = {name: sys.modules.get(name) for name in helper_names}
        saved_path = list(sys.path)
        prev_dont_write = sys.dont_write_bytecode
        for name in helper_names:
            sys.modules.pop(name, None)
        sys.path.insert(0, str(script_path.parent))
        sys.dont_write_bytecode = True
        try:
            return load_script_module("build_skills_inproc", script_path)
        finally:
            sys.dont_write_bytecode = prev_dont_write
            for name, mod in saved_modules.items():
                if mod is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = mod
            sys.path[:] = saved_path

    @staticmethod
    def _snapshot_scripts(scripts_dir: Path) -> dict[str, bytes] | None:
        if scripts_dir.is_symlink() or not scripts_dir.is_dir():
            return None
        snapshot: dict[str, bytes] = {}
        for walk_root, dirs, files in os.walk(scripts_dir, followlinks=False):
            root_path = Path(walk_root)
            if root_path.is_symlink():
                return None
            for dirname in dirs:
                if (root_path / dirname).is_symlink():
                    return None
            for filename in files:
                fpath = root_path / filename
                if fpath.is_symlink() or not fpath.is_file():
                    return None
                snapshot[fpath.relative_to(scripts_dir).as_posix()] = fpath.read_bytes()
        return snapshot

    def setUp(self):
        self.temp = TemporaryDirectory(prefix="agent-skills-test-")
        self.addCleanup(self.temp.cleanup)
        self.workspace = Path(self.temp.name).resolve()
        self.repo = self.workspace / "skill sources"
        clone_tree(self._template_repo, self.repo)
        self.dist = self.repo / "dist"

    def build(self, *args, check=True):
        current_scripts = self._snapshot_scripts(self.repo / "scripts")
        if current_scripts is None or current_scripts != self._template_scripts_bytes:
            return run(sys.executable, "-B", self.repo / "scripts/build-skills.py", *args, check=check)
        str_args = [str(arg) for arg in args]
        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        returncode = 0
        with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
            try:
                result = self._build_mod.main(str_args, root=self.repo)
                returncode = int(result) if result is not None else 0
            except (KeyError, OSError, ValueError) as error:
                stderr_buf.write(f"配布物の検査に失敗しました: {error}\n")
                returncode = 1
            except SystemExit as exc:
                code = exc.code
                if code is None:
                    returncode = 0
                elif isinstance(code, int):
                    returncode = code
                else:
                    stderr_buf.write(f"{code}\n")
                    returncode = 1
        proc = subprocess.CompletedProcess(
            args=[sys.executable, "-B", str(self.repo / "scripts/build-skills.py"), *str_args],
            returncode=returncode,
            stdout=stdout_buf.getvalue(),
            stderr=stderr_buf.getvalue(),
        )
        if check and proc.returncode != 0:
            raise AssertionError(
                f"{tuple(proc.args)} failed ({proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
            )
        return proc

    def _assert_build_fails_leaving_dist_untouched(self, *args):
        snapshot = {
            path.relative_to(self.dist): path.read_bytes()
            for path in sorted(self.dist.rglob("*"))
            if path.is_file()
        }
        result = self.build(*args, check=False)
        self.assertNotEqual(result.returncode, 0, f"expected failure for {args}")
        after = {
            path.relative_to(self.dist): path.read_bytes()
            for path in sorted(self.dist.rglob("*"))
            if path.is_file()
        }
        self.assertEqual(after, snapshot)
        return result
