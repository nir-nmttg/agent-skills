#!/usr/bin/env python3
"""専用 CLI `agent-skills` の checkout 直接参照と移行動作を確認するテスト。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from _helpers import REPO_ROOT, load_script_module, run_cmd as _run_cmd, write_executable


def run_cmd(*args: str | Path, env: dict[str, str], cwd: Path | None = None, check: bool = False) -> subprocess.CompletedProcess[str]:
    return _run_cmd(*args, cwd=cwd, env=env, check=check, errors="replace")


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
        expected_head = run_cmd("git", "rev-parse", "HEAD", cwd=self.checkout, env=env, check=True).stdout.strip()
        self.assertIn(f"commit: {expected_head}", ver_res.stdout)

        # 親環境の GIT_DIR が別リポジトリを指していても checkout 自身の commit を返す
        other_repo = self.base / "other-repo"
        other_repo.mkdir()
        run_cmd("git", "init", "-q", "-b", "main", cwd=other_repo, env=env, check=True)
        run_cmd("git", "config", "user.name", "Test", cwd=other_repo, env=env, check=True)
        run_cmd("git", "config", "user.email", "test@example.com", cwd=other_repo, env=env, check=True)
        run_cmd("git", "commit", "-qm", "other", "--allow-empty", cwd=other_repo, env=env, check=True)
        polluted_env = {**env, "GIT_DIR": str(other_repo / ".git")}
        ver_polluted = run_cmd(cli, "version", env=polluted_env, check=True)
        self.assertIn(f"commit: {expected_head}", ver_polluted.stdout)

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

    def test_cli_direct_reference_runs_rename_run_and_update_skills(self) -> None:
        env = self._base_env()
        self._link("--antigravity", env=env, check=True)
        cli = self.bin_dir / "agent-skills"

        # dist 側入口を意図的に失敗スタブへ差し替え、checkout 正本が直接実行されることを保証する
        write_executable(
            self.checkout / "dist/antigravity/skills/rename-files/scripts/new-rename-files-run.sh",
            "#!/usr/bin/env bash\necho DIST_SHOULD_NOT_RUN >&2\nexit 99\n",
        )
        write_executable(
            self.checkout / "dist/antigravity/skills/update-skills/scripts/update.sh",
            "#!/usr/bin/env bash\necho DIST_SHOULD_NOT_RUN >&2\nexit 99\n",
        )

        # rename-run: checkout 正本から repo-root.sh を解決し artifacts/rename-files/ に作成できる
        rename_res = run_cmd(cli, "rename-run", env=env, check=True)
        created_dir = Path(rename_res.stdout.strip())
        self.assertTrue(created_dir.is_dir())
        self.assertEqual(created_dir.parent.resolve(), (self.checkout / "artifacts/rename-files").resolve())

        # update-skills: checkout 正本から repo-root.sh / dist-common.sh を解決し update-skills.sh --antigravity へ渡す
        updater = self.checkout / "scripts/update-skills.sh"
        write_executable(updater, '#!/usr/bin/env bash\nprintf "UPDATED:%s:%s\\n" "$1" "${AGENT_SKILLS_PRODUCT:-unset}"\n')
        update_res = run_cmd(cli, "update-skills", env=env, check=True)
        self.assertEqual(update_res.stdout.strip(), "UPDATED:--antigravity:unset")

        # checkout 正本 update.sh を AGENT_SKILLS_PRODUCT 未設定で直接実行すると明示エラーになる
        direct_no_prod = run_cmd(
            "bash",
            self.checkout / "skills/update-skills/scripts/update.sh",
            env=env,
            check=False,
        )
        self.assertEqual(direct_no_prod.returncode, 1)
        self.assertIn("AGENT_SKILLS_PRODUCT", direct_no_prod.stderr)

        # フル checkout 相当（skills/ のみ存在・dist/ 未展開）で scripts/omni_review.py が skills/ 配下の probe.md を読める
        dist_backup = self.base / "dist-backup"
        shutil.move(str(self.checkout / "dist"), str(dist_backup))
        try:
            omni_src = load_script_module("omni_source_probe", self.checkout / "scripts/omni_review.py")
            self.assertIn("OMNI_REVIEW_OK", omni_src._probe_prompt_text("antigravity"))
        finally:
            shutil.move(str(dist_backup), str(self.checkout / "dist"))

        # sparse checkout 相当（skills/ 未展開）でも scripts/omni_review.py が dist/<product> の probe.md を読める
        shutil.rmtree(self.checkout / "skills")
        omni_mod = load_script_module("omni_sparse_probe", self.checkout / "scripts/omni_review.py")
        probe_text = omni_mod._probe_prompt_text("antigravity")
        self.assertIn("OMNI_REVIEW_OK", probe_text)


if __name__ == "__main__":
    unittest.main()
