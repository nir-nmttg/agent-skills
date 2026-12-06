#!/usr/bin/env python3
"""rename-files.py の再帰・case-only 2段リネーム・ハードリンク非対応フォールバック・日付なし許可を検証する。"""
from __future__ import annotations

import errno
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "skills/rename-files/scripts/rename-files.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("rename_files_mod", SCRIPT_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class RenameFilesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.mod = _load_module()
        self.temp = tempfile.TemporaryDirectory(prefix="rename-files-test-")
        self.root = Path(self.temp.name).resolve()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_recursive_case_only_and_allow_no_date(self) -> None:
        sub = self.root / "sub"
        sub.mkdir()
        (self.root / "IMG_001.JPG").write_text("photo\n", encoding="utf-8")
        (sub / "memo.txt").write_text("note\n", encoding="utf-8")

        inv = self.mod.inventory(self.root, recursive=True)
        self.assertTrue(inv["recursive"])
        by_src = {item["source"]: item for item in inv["files"]}
        self.assertIn("IMG_001.JPG", by_src)
        self.assertIn("sub/memo.txt", by_src)

        by_src["IMG_001.JPG"]["target"] = "IMG_001.jpg"
        by_src["IMG_001.JPG"]["reason"] = "拡張子小文字化"
        by_src["sub/memo.txt"]["target"] = "renamed-memo.txt"
        by_src["sub/memo.txt"]["reason"] = "日付なしリネーム"

        plan_file = self.root / ".plan.json"
        plan_file.write_text(json.dumps(inv, ensure_ascii=False), encoding="utf-8")
        rc = self.mod.apply_plan(str(plan_file), execute=True, allow_no_date=True)
        self.assertEqual(rc, 0)
        names_root = {p.name for p in self.root.iterdir() if not p.name.startswith(".")}
        self.assertIn("IMG_001.jpg", names_root)
        self.assertTrue((sub / "renamed-memo.txt").is_file())
        self.assertFalse((sub / "memo.txt").exists())

    def test_hardlink_unsupported_falls_back_to_exclusive_copy_without_overwriting(self) -> None:
        (self.root / "doc.pdf").write_text("pdf-body\n", encoding="utf-8")
        inv = self.mod.inventory(self.root)
        inv["files"][0]["target"] = "2026-12-01_doc.pdf"
        inv["files"][0]["reason"] = "日付付与"
        plan_file = self.root / ".plan.json"
        plan_file.write_text(json.dumps(inv, ensure_ascii=False), encoding="utf-8")

        with mock.patch.object(os, "link", side_effect=OSError(errno.EOPNOTSUPP, "unsupported")):
            rc = self.mod.apply_plan(str(plan_file), execute=True)
        self.assertEqual(rc, 0)
        self.assertTrue((self.root / "2026-12-01_doc.pdf").is_file())
        self.assertEqual((self.root / "2026-12-01_doc.pdf").read_text(encoding="utf-8"), "pdf-body\n")
        self.assertFalse((self.root / "doc.pdf").exists())


if __name__ == "__main__":
    unittest.main()
