import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[2]
GUARD_SRC = ROOT / "targets/claude-code/skills/delegate-implementation/scripts/guard.sh"
REPO_ROOT_SRC = ROOT / "scripts/repo-root.sh"


class GuardShTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="guard-sh-test-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.skills_root = self.base / "skills-root"
        script_dir = self.skills_root / "scripts"
        script_dir.mkdir(parents=True)
        (self.skills_root / ".agent-skills-root").write_text("", encoding="utf-8")
        self.guard = script_dir / "guard.sh"
        shutil.copyfile(GUARD_SRC, self.guard)
        self.guard.chmod(0o755)
        shutil.copyfile(REPO_ROOT_SRC, script_dir / "repo-root.sh")

        self.work_repo = self.base / "project"
        self.work_repo.mkdir()
        (self.work_repo / "app.py").write_text("print(1)\n", encoding="utf-8")

    def run_guard(self, payload, *, env_overrides=None):
        env = os.environ.copy()
        if env_overrides:
            env.update(env_overrides)
        stdin_text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
        return subprocess.run(
            ["bash", str(self.guard)],
            input=stdin_text,
            text=True,
            capture_output=True,
            env=env,
            cwd=self.work_repo,
            check=False,
        )

    def make_active_worktree(self) -> Path:
        run_dir = self.skills_root / "artifacts/delegate-implementation/claude-code/run-1"
        wt = run_dir / "worktree"
        wt.mkdir(parents=True)
        (run_dir / "worktree.json").write_text(
            json.dumps({"repo": str(self.work_repo)}), encoding="utf-8"
        )
        return wt

    def test_direct_edit_boundaries_and_git_dir_block(self):
        ok = self.run_guard({
            "tool_name": "Edit",
            "cwd": str(self.work_repo),
            "tool_input": {"file_path": str(self.work_repo / "app.py")},
        })
        self.assertEqual(ok.returncode, 0, ok.stderr)

        outside = self.run_guard({
            "tool_name": "Write",
            "cwd": str(self.work_repo),
            "tool_input": {"file_path": str(self.base / "outside.txt")},
        })
        self.assertEqual(outside.returncode, 2)

        dotgit = self.run_guard({
            "tool_name": "Edit",
            "cwd": str(self.work_repo),
            "tool_input": {"file_path": str(self.work_repo / ".git/config")},
        })
        self.assertEqual(dotgit.returncode, 2)

    def test_active_worktree_isolates_edit_and_bash(self):
        wt = self.make_active_worktree()

        parent_edit = self.run_guard({
            "tool_name": "Edit",
            "cwd": str(self.work_repo),
            "tool_input": {"file_path": str(self.work_repo / "app.py")},
        })
        self.assertEqual(parent_edit.returncode, 2)

        wt_edit = self.run_guard({
            "tool_name": "Write",
            "cwd": str(self.work_repo),
            "tool_input": {"file_path": str(wt / "new_file.py")},
        })
        self.assertEqual(wt_edit.returncode, 0, wt_edit.stderr)

        no_cd = self.run_guard({
            "tool_name": "Bash",
            "cwd": str(self.work_repo),
            "tool_input": {"command": "pytest"},
        })
        self.assertEqual(no_cd.returncode, 2)

        wrong_cd = self.run_guard({
            "tool_name": "Bash",
            "cwd": str(self.work_repo),
            "tool_input": {"command": f"cd {self.work_repo} && git status"},
        })
        self.assertEqual(wrong_cd.returncode, 2)

        ok_cd = self.run_guard({
            "tool_name": "Bash",
            "cwd": str(self.work_repo),
            "tool_input": {"command": f'cd "{wt}" && git status'},
        })
        self.assertEqual(ok_cd.returncode, 0, ok_cd.stderr)

        # サブディレクトリを cwd にしていても親リポジトリへの Edit は隔離遮断される
        sub = self.work_repo / "sub"
        sub.mkdir()
        sub_parent_edit = self.run_guard({
            "tool_name": "Edit",
            "cwd": str(sub),
            "tool_input": {"file_path": str(self.work_repo / "app.py")},
        })
        self.assertEqual(sub_parent_edit.returncode, 2)

        # 別プロジェクト cwd からでも準備済み worktree 内への編集は許可される（--cd 委任対応）
        other_repo = self.base / "other-project"
        other_repo.mkdir()
        cd_wt_edit = self.run_guard({
            "tool_name": "Edit",
            "cwd": str(other_repo),
            "tool_input": {"file_path": str(wt / "new_file.py")},
        })
        self.assertEqual(cd_wt_edit.returncode, 0, cd_wt_edit.stderr)

        # 対象外ツール（Read 等）は早期許可される
        read_ok = self.run_guard({
            "tool_name": "Read",
            "cwd": str(self.work_repo),
            "tool_input": {"file_path": str(self.base / "outside.txt")},
        })
        self.assertEqual(read_ok.returncode, 0, read_ok.stderr)

    def test_destructive_git_commands_blocked_and_readonly_allowed(self):
        wt = self.make_active_worktree()
        blocked = [
            f"cd {wt} && git push origin main",
            f"cd {wt} && git -C . reset --hard HEAD",
            f"cd {wt} && git clean -fd",
            f"cd {wt} && git checkout -- app.py",
            f"cd {wt} && git restore app.py",
            f"cd {wt} && echo ok; git stash",
        ]
        for cmd in blocked:
            res = self.run_guard({
                "tool_name": "Bash",
                "cwd": str(self.work_repo),
                "tool_input": {"command": cmd},
            })
            self.assertEqual(res.returncode, 2, f"expected exit 2 for: {cmd}")

        allowed = [
            f"cd {wt} && git status --short",
            f"cd {wt} && git diff HEAD",
            f"cd {wt} && git log -n 3",
            f"cd {wt} && git status\npython3 -c 'print(\"restore ok\")'",
            f"cd {wt} && git diff --stat\npytest tests/test_stash.py",
        ]
        for cmd in allowed:
            res = self.run_guard({
                "tool_name": "Bash",
                "cwd": str(self.work_repo),
                "tool_input": {"command": cmd},
            })
            self.assertEqual(res.returncode, 0, f"expected exit 0 for: {cmd} ({res.stderr})")

    def test_fail_closed_on_invalid_json_and_python_failure(self):
        for bad_input in ("", "{not-json", "[]", json.dumps({"tool_name": 123})):
            res = self.run_guard(bad_input)
            self.assertEqual(res.returncode, 2, f"must fail-closed with exit 2 for: {bad_input!r}")

        # 破損した worktree.json や存在しない repo を指す worktree.json がある場合は fail-closed (exit 2)
        bad_run = self.skills_root / "artifacts/delegate-implementation/claude-code/run-broken"
        (bad_run / "worktree").mkdir(parents=True)
        (bad_run / "worktree.json").write_text("{broken-json", encoding="utf-8")
        res_broken = self.run_guard({
            "tool_name": "Edit",
            "cwd": str(self.work_repo),
            "tool_input": {"file_path": str(self.work_repo / "app.py")},
        })
        self.assertEqual(res_broken.returncode, 2)

        (bad_run / "worktree.json").write_text(json.dumps({"repo": str(self.base / "no-such-repo")}), encoding="utf-8")
        res_missing_repo = self.run_guard({
            "tool_name": "Edit",
            "cwd": str(self.work_repo),
            "tool_input": {"file_path": str(self.work_repo / "app.py")},
        })
        self.assertEqual(res_missing_repo.returncode, 2)
        shutil.rmtree(bad_run)

        # worktree.json がまだ無い準備途中ディレクトリは別リポジトリ編集を止めない
        prep_run = self.skills_root / "artifacts/delegate-implementation/claude-code/run-preparing"
        (prep_run / "worktree").mkdir(parents=True)
        res_prep = self.run_guard({
            "tool_name": "Edit",
            "cwd": str(self.work_repo),
            "tool_input": {"file_path": str(self.work_repo / "app.py")},
        })
        self.assertEqual(res_prep.returncode, 0, res_prep.stderr)
        shutil.rmtree(prep_run)

        # python3 が exit 1 や exit 127 で落ちても guard.sh は必ず exit 2 に変換する
        for exit_code in (1, 127):
            fake_bin = self.base / f"fakebin-{exit_code}"
            fake_bin.mkdir()
            fake_py = fake_bin / "python3"
            fake_py.write_text(f"#!/bin/sh\nexit {exit_code}\n", encoding="utf-8")
            fake_py.chmod(stat.S_IRWXU)
            res = self.run_guard(
                {"tool_name": "Edit", "cwd": str(self.work_repo), "tool_input": {"file_path": str(self.work_repo / "app.py")}},
                env_overrides={"PATH": str(fake_bin) + os.pathsep + os.environ.get("PATH", "")},
            )
            self.assertEqual(res.returncode, 2, f"expected fail-closed exit 2 when python3 exits {exit_code}")


if __name__ == "__main__":
    unittest.main()
