"""配布テストで共有するテンプレートビルド用ベースクラス。"""
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest

from _helpers import REPO_ROOT as ROOT, run_cmd as run


class DistributionTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._template_temp = TemporaryDirectory(prefix="agent-skills-dist-tpl-")
        cls._template_repo = Path(cls._template_temp.name).resolve() / "skill sources"
        ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
        for directory in ("skills", "targets", "scripts", "references", "rules"):
            shutil.copytree(ROOT / directory, cls._template_repo / directory, ignore=ignore)
        shutil.copy2(ROOT / ".agent-skills-root", cls._template_repo)
        run(sys.executable, "-B", cls._template_repo / "scripts/build-skills.py", "--write")

    @classmethod
    def tearDownClass(cls):
        cls._template_temp.cleanup()

    def setUp(self):
        self.temp = TemporaryDirectory(prefix="agent-skills-test-")
        self.addCleanup(self.temp.cleanup)
        self.workspace = Path(self.temp.name).resolve()
        self.repo = self.workspace / "skill sources"
        shutil.copytree(self._template_repo, self.repo, symlinks=True)
        self.dist = self.repo / "dist"

    def build(self, *args, check=True):
        return run(sys.executable, "-B", self.repo / "scripts/build-skills.py", *args, check=check)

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
