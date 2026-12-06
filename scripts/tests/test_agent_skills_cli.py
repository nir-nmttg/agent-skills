#!/usr/bin/env python3
"""専用 CLI `agent-skills` の checkout 直接参照・移行・ビルド検査を確認するテスト。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]


def run_cmd(*args: str | Path, env: dict[str, str], cwd: Path | None = None, check: bool = False) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [str(a) for a in args],
        cwd=str(cwd) if cwd is not None else None,
        env=env,
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )
    if check and result.returncode != 0:
        raise AssertionError(
            f"{args} failed ({result.returncode}):\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )
    return result


class AgentSkillsCliIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="agent-skills-cli-")
        self.base = Path(self.temp.name).resolve()
        self.home = self.base / "home"
        self.home.mkdir()
        self.bin_dir = self.base / "bin"
        self.bin_dir.mkdir()
        self.checkout = self.base / "checkout"
        self._clone_checkout(self.checkout)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _clone_checkout(self, dst: Path) -> None:
        dst.mkdir()
        for rel in (".agent-skills-root", "dist", "scripts", "skills", "targets", "references", "rules"):
            src = REPO_ROOT / rel
            if src.is_dir():
                shutil.copytree(src, dst / rel, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            elif src.is_file():
                shutil.copy2(src, dst / rel)
        env = self._base_env()
        run_cmd("git", "init", "-q", "-b", "main", cwd=dst, env=env, check=True)
        run_cmd("git", "config", "user.name", "Test", cwd=dst, env=env, check=True)
        run_cmd("git", "config", "user.email", "test@example.com", cwd=dst, env=env, check=True)
        run_cmd("git", "add", "-A", cwd=dst, env=env, check=True)
        run_cmd("git", "commit", "-qm", "init", cwd=dst, env=env, check=True)

    def _base_env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = {
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_DATA_HOME": str(self.home / ".local/share"),
            "AGENT_SKILLS_BIN_DIR": str(self.bin_dir),
            "AGENT_SKILLS_PYTHON": sys.executable,
            "PATH": str(self.bin_dir) + os.pathsep + os.environ.get("PATH", ""),
        }
        if extra:
            env.update(extra)
        return env

    def _link(self, *args: str, checkout: Path | None = None, env: dict[str, str] | None = None, check: bool = False) -> subprocess.CompletedProcess[str]:
        target_checkout = checkout or self.checkout
        return run_cmd(
            "bash",
            target_checkout / "scripts/link-skills.sh",
            *args,
            cwd=target_checkout,
            env=env or self._base_env(),
            check=check,
        )

    def test_cli_direct_reference_help_version_and_product_guards(self) -> None:
        env = self._base_env()
        self._link("--antigravity", env=env, check=True)

        cli = self.bin_dir / "agent-skills"
        self.assertTrue(cli.is_symlink())
        self.assertEqual(cli.resolve(), (self.checkout / "scripts/agent-skills").resolve())

        cfg_path = self.home / ".config/agent-skills/cli.json"
        self.assertTrue(cfg_path.is_file())
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        self.assertEqual(cfg["installed_product"], "antigravity")

        help_res = run_cmd(cli, "help", env=env, check=True)
        self.assertIn("導入済み製品: antigravity", help_res.stdout)
        self.assertIn("review", help_res.stdout)

        ver_res = run_cmd(cli, "version", env=env, check=True)
        self.assertIn(f"checkout: {self.checkout}", ver_res.stdout)
        self.assertIn("installed_product: antigravity", ver_res.stdout)

        # Antigravity 導入中に codex 専用 worktree を呼ぶと拒否される
        bad_scope = run_cmd(cli, "worktree", "--help", env=env)
        self.assertEqual(bad_scope.returncode, 1)
        self.assertIn("codex 向け", bad_scope.stderr)

        # 未定義サブコマンドは終了コード 2
        unknown = run_cmd(cli, "no-such-cmd", env=env)
        self.assertEqual(unknown.returncode, 2)

        # checkout 正本スクリプトの編集が再リンクなしで即反映される
        todo_script = self.checkout / "skills/list-github-todos/scripts/github-todo.sh"
        todo_script.write_text("#!/usr/bin/env bash\necho DIRECT_EDIT_REFLECTED\n", encoding="utf-8")
        todo_script.chmod(0o755)
        direct_res = run_cmd(cli, "list-github-todos", env=env, check=True)
        self.assertIn("DIRECT_EDIT_REFLECTED", direct_res.stdout)

    def test_claude_switch_deactivates_cli_and_cleans_legacy_runtime(self) -> None:
        env = self._base_env()
        # 旧スナップショット残骸を配置しておく
        legacy_rt = self.home / ".local/share/agent-skills/runtime"
        old_gen = legacy_rt / "g000001-20260101000000-deadbeef"
        (old_gen / "bin").mkdir(parents=True)
        (old_gen / "bin/agent-skills").write_text("#!/bin/sh\necho old\n", encoding="utf-8")
        (legacy_rt / "current").symlink_to(old_gen.name)
        (self.bin_dir / "agent-skills").symlink_to(legacy_rt / "current/bin/agent-skills")

        # --codex 移行で新 CLI に切り替わり、旧ランタイムが掃除される
        self._link("--codex", env=env, check=True)
        self.assertEqual((self.bin_dir / "agent-skills").resolve(), (self.checkout / "scripts/agent-skills").resolve())
        self.assertFalse((legacy_rt / "current").exists())
        self.assertFalse(old_gen.exists())

        # --claude 切替で自管理 CLI と cli.json が解除される
        sw = self._link("--claude", env=env, check=True)
        self.assertIn("unlinked  agent-skills", sw.stdout)
        self.assertFalse((self.bin_dir / "agent-skills").is_symlink())
        self.assertFalse((self.home / ".config/agent-skills/cli.json").exists())

    def test_dirty_branch_warns_and_succeeds_and_foreign_entry_requires_backup_replace(self) -> None:
        env = self._base_env()
        run_cmd("git", "checkout", "-qb", "feature/dev", cwd=self.checkout, env=env, check=True)
        (self.checkout / "scripts/local_note.txt").write_text("dirty\n", encoding="utf-8")

        res = self._link("--antigravity", env=env)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("警告:", res.stderr)

        # 他者バイナリ衝突時は既定で停止し、--backup-replace で退避して置換できる
        cli = self.bin_dir / "agent-skills"
        cli.unlink()
        cli.write_text("#!/bin/sh\necho foreign\n", encoding="utf-8")
        cli.chmod(0o755)
        blocked = self._link("--antigravity", env=env)
        self.assertNotEqual(blocked.returncode, 0)
        self.assertIn("--backup-replace", blocked.stderr)

        replaced = self._link("--antigravity", "--backup-replace", env=env)
        self.assertEqual(replaced.returncode, 0, replaced.stderr)
        self.assertTrue(cli.is_symlink())
        self.assertEqual(len(list((self.home / ".local/state/agent-skills/backup").rglob("agent-skills"))), 1)


class BuildChecksTests(unittest.TestCase):
    def test_build_default_warns_on_style_and_strict_fails(self) -> None:
        with tempfile.TemporaryDirectory(prefix="build-strict-") as tmp:
            work = Path(tmp).resolve() / "repo"
            shutil.copytree(REPO_ROOT, work, ignore=shutil.ignore_patterns(".git", "artifacts", "__pycache__", "*.pyc"))
            exec_md = work / "targets/antigravity/skills/review-plan/execution.md"
            exec_md.write_text(
                exec_md.read_text(encoding="utf-8") + "\n```bash\nagent-skills review help && echo ok\n```\n",
                encoding="utf-8",
            )
            env = {**os.environ, "PYTHONSAFEPATH": "1"}
            default_res = run_cmd(sys.executable, work / "scripts/build-skills.py", "--write", cwd=work, env=env)
            self.assertEqual(default_res.returncode, 0, default_res.stderr)
            self.assertIn("警告:", default_res.stderr)

            strict_res = run_cmd(
                sys.executable, work / "scripts/build-skills.py", "--check", "--strict", cwd=work, env=env
            )
            self.assertNotEqual(strict_res.returncode, 0)


if __name__ == "__main__":
    unittest.main()
