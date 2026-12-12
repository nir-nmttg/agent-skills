#!/usr/bin/env python3
"""配布 target 単位の link-skills.sh の契約を一時 checkout で確認する。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Optional
import unittest

from _helpers import REPO_ROOT, write_executable


class ProductLinkTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="product-links-")
        self.base = Path(self.temp.name).resolve()
        self.root = self.base / "repo"
        self.home = self.base / "home"
        self.claude_config = self.base / "claude-config"
        self.codex_home = self.base / "codex-home"
        self.root.mkdir()
        self.home.mkdir()

        scripts = self.root / "scripts"
        scripts.mkdir()
        for name in (
            "link-skills.sh",
            "dist-common.sh",
            "configure-rules.py",
            "update-skills.sh",
            "agent-skills",
            "agent-skills-dispatch.py",
            "cli_manifest.py",
            "safe_env.py",
        ):
            shutil.copy2(REPO_ROOT / "scripts" / name, scripts / name)
        (self.root / ".agent-skills-root").write_text("root marker\n", encoding="utf-8")
        (self.root / "dist").mkdir()
        self.write(
            "dist/targets.tsv",
            "claude-code\tclaude\tCLAUDE_CONFIG_DIR\t.claude\tskills\tCLAUDE_CONFIG_DIR\t.claude\tagents\n"
            "codex\tcodex\t-\t.agents\tskills\tCODEX_HOME\t.codex\tagents\n"
            "antigravity\tantigravity\t-\t.gemini\tconfig/skills\t-\t.gemini\tconfig/agents\n",
        )
        self.write("dist/cli-targets.txt", "antigravity\ncodex\n")

        self.skill("claude-code", "report-in-japanese")
        self.skill("claude-code", "delegate-exploration")
        self.skill("claude-code", "suggest-next-step")
        self.agent("claude-code", "haiku-explorer.md")
        self.agent("claude-code", "opus-reviewer.md")
        self.file_list(
            "claude-code",
            [
                "skills/report-in-japanese/SKILL.md",
                "skills/delegate-exploration/SKILL.md",
                "skills/suggest-next-step/SKILL.md",
                "agents/haiku-explorer.md",
                "agents/opus-reviewer.md",
            ],
        )
        self.skill("codex", "list-github-todos")
        self.skill("codex", "suggest-next-step")
        self.agent("codex", "luna-explorer.toml")
        self.file_list(
            "codex",
            [
                "skills/list-github-todos/SKILL.md",
                "skills/suggest-next-step/SKILL.md",
                "agents/luna-explorer.toml",
            ],
        )
        self.skill("antigravity", "report-in-japanese")
        self.skill("antigravity", "suggest-next-step")
        self.file_list("antigravity", [
            "skills/report-in-japanese/SKILL.md",
            "skills/suggest-next-step/SKILL.md",
        ])

        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Product link tests")
        self.git("config", "user.email", "product-link-tests@example.test")
        self.git("add", "-A")
        self.git("commit", "-qm", "fixture")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, relative: str, content: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def skill(self, target: str, name: str) -> None:
        self.write(f"dist/{target}/skills/{name}/SKILL.md", f"{name}\n")

    def agent(self, target: str, name: str) -> None:
        self.write(f"dist/{target}/agents/{name}", f"{name}\n")

    def file_list(self, target: str, files: list[str]) -> None:
        self.write(f"dist/{target}/files.txt", "\n".join(files) + "\n")

    def git(self, *args: str) -> None:
        subprocess.run(
            ["git", "-C", str(self.root), *args],
            check=True,
            capture_output=True,
            text=True,
        )

    def env(self, overrides: Optional[dict[str, str]] = None) -> dict[str, str]:
        result = os.environ.copy()
        result.update(
            {
                "HOME": str(self.home),
                "XDG_CONFIG_HOME": str(self.home / ".config"),
                "XDG_CACHE_HOME": str(self.home / ".cache"),
                "XDG_DATA_HOME": str(self.home / ".local" / "share"),
                "XDG_STATE_HOME": str(self.home / ".local" / "state"),
                "AGENT_SKILLS_BIN_DIR": str(self.home / ".local" / "bin"),
                "CLAUDE_CONFIG_DIR": str(self.claude_config),
                "CODEX_HOME": str(self.codex_home),
            }
        )
        if overrides:
            result.update(overrides)
        return result

    def run_linker(
        self,
        *options: str,
        root: Optional[Path] = None,
        overrides: Optional[dict[str, str]] = None,
    ) -> subprocess.CompletedProcess[str]:
        checkout = root or self.root
        return subprocess.run(
            ["bash", str(checkout / "scripts/link-skills.sh"), *options],
            check=False,
            capture_output=True,
            text=True,
            errors="replace",
            env=self.env(overrides),
        )

    def link_is(self, path: Path, target: Path) -> None:
        self.assertTrue(path.is_symlink(), f"expected symlink: {path}")
        self.assertEqual(os.readlink(path), str(target.resolve()))

    def test_missing_product_and_all_option_are_rejected_with_exit_code_2(self) -> None:
        for args in ((), ("--all",)):
            with self.subTest(args=args):
                res = self.run_linker(*args)
                self.assertEqual(res.returncode, 2)
                self.assertIn("使い方:", res.stderr)
                self.assertFalse(self.claude_config.exists())
                self.assertFalse((self.home / ".agents/skills").exists())

        worktree = self.base / "worktree-arg-check"
        self.git("worktree", "add", "-qb", "wt-arg-check", str(worktree))
        for args in ((), ("--all",)):
            with self.subTest(worktree_args=args):
                res = self.run_linker(*args, root=worktree)
                self.assertEqual(res.returncode, 2)
                self.assertIn("使い方:", res.stderr)

    def test_switching_products_unlinks_other_managed_links_and_preserves_unmanaged_entries(self) -> None:
        res_codex = self.run_linker("--codex")
        self.assertEqual(res_codex.returncode, 0, res_codex.stderr)
        self.link_is(self.home / ".agents/skills/list-github-todos", self.root / "dist/codex/skills/list-github-todos")
        self.link_is(self.codex_home / "agents/luna-explorer.toml", self.root / "dist/codex/agents/luna-explorer.toml")
        self.assertFalse(self.claude_config.exists())
        self.assertFalse((self.home / ".gemini/config/skills").exists())

        # 管理外ファイル・別先 symlink・壊れた別先 symlink・別名 symlink は切替時も保護される
        personal_skill = self.write("personal/skills/custom/SKILL.md", "private\n").parent
        (self.home / ".agents/skills/custom-link").symlink_to(personal_skill)
        broken_foreign = self.base / "missing/foreign-skill"
        (self.home / ".agents/skills/broken-foreign").symlink_to(broken_foreign)
        (self.home / ".agents/skills/regular-keep").write_text("keep\n", encoding="utf-8")
        (self.home / ".agents/skills/my-alias").symlink_to(self.root / "dist/codex/skills/list-github-todos")

        res_ag = self.run_linker("--antigravity")
        self.assertEqual(res_ag.returncode, 0, res_ag.stderr)
        self.link_is(self.home / ".gemini/config/skills/report-in-japanese", self.root / "dist/antigravity/skills/report-in-japanese")
        self.assertFalse((self.home / ".agents/skills/list-github-todos").is_symlink())
        self.assertFalse((self.home / ".agents/skills/suggest-next-step").is_symlink())
        self.assertFalse((self.codex_home / "agents/luna-explorer.toml").is_symlink())
        self.link_is(self.home / ".agents/skills/custom-link", personal_skill)
        self.link_is(self.home / ".agents/skills/broken-foreign", broken_foreign)
        self.link_is(self.home / ".agents/skills/my-alias", self.root / "dist/codex/skills/list-github-todos")
        self.assertEqual((self.home / ".agents/skills/regular-keep").read_text(encoding="utf-8"), "keep\n")
        self.assertIn("[codex]", res_ag.stdout)
        self.assertIn("unlinked  list-github-todos", res_ag.stdout)
        self.assertNotIn("[claude-code]", res_ag.stdout)

        res_claude = self.run_linker("--claude")
        self.assertEqual(res_claude.returncode, 0, res_claude.stderr)
        self.link_is(self.claude_config / "skills/report-in-japanese", self.root / "dist/claude-code/skills/report-in-japanese")
        self.link_is(self.claude_config / "agents/haiku-explorer.md", self.root / "dist/claude-code/agents/haiku-explorer.md")
        self.assertFalse((self.home / ".gemini/config/skills/report-in-japanese").exists())
        self.assertIn("[antigravity]", res_claude.stdout)
        self.assertIn("unlinked  report-in-japanese", res_claude.stdout)
        self.assertNotIn("[codex]", res_claude.stdout)

    def test_single_product_links_without_a_lock_command(self) -> None:
        no_lock_bin = self.base / "no-lock-bin"
        no_lock_bin.mkdir()
        for command in ("bash", "git", "grep", "dirname", "mkdir", "readlink", "ln", "mktemp",
                        "find", "sort", "comm", "awk", "rm", "wc", "cat"):
            source = shutil.which(command)
            if not source:
                self.skipTest(f"{command} がないためロックなしのリンクを確認できない")
            (no_lock_bin / command).symlink_to(source)

        result = self.run_linker("--antigravity", overrides={"PATH": str(no_lock_bin)})

        self.assertEqual(result.returncode, 0, result.stderr)
        self.link_is(self.home / ".gemini/config/skills/report-in-japanese", self.root / "dist/antigravity/skills/report-in-japanese")
        self.assertFalse(self.claude_config.exists())
        self.assertFalse((self.home / ".agents/skills").exists())

    def test_antigravity_alias_links_only_the_requested_product(self) -> None:
        result = self.run_linker("--antigravity")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.link_is(self.home / ".gemini/config/skills/report-in-japanese", self.root / "dist/antigravity/skills/report-in-japanese")
        self.assertTrue((self.home / ".gemini/config/agents").is_dir())
        self.assertFalse(self.claude_config.exists())
        self.assertFalse((self.home / ".agents/skills").exists())

    def test_multiple_product_options_are_rejected_before_installing(self) -> None:
        result = self.run_linker("--claude", "--codex", "--rules")
        self.assertEqual(result.returncode, 2)
        self.assertFalse(self.claude_config.exists())
        self.assertFalse(self.codex_home.exists())

    def test_rules_option_rejects_a_conflicting_product_alias(self) -> None:
        targets = self.root / "dist/targets.tsv"
        targets.write_text(targets.read_text().replace("codex\tcodex\t-", "codex\trules\t-"))

        result = self.run_linker("--claude", "--rules")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("導入オプションと重複", result.stderr)
        self.assertFalse(self.claude_config.exists())
        self.assertFalse(self.codex_home.exists())

    def test_removed_context_option_is_rejected_and_normal_install_ignores_invalid_user_config(self) -> None:
        self.codex_home.mkdir()
        broken = self.codex_home / "config.toml"
        broken.write_text("[broken\n")

        rejected = self.run_linker("--context-1m")
        self.assertEqual(rejected.returncode, 2)
        self.assertEqual(broken.read_text(), "[broken\n")
        self.assertFalse((self.claude_config / "skills").exists())
        self.assertFalse((self.home / ".agents/skills").exists())

        normal = self.run_linker("--codex")
        self.assertEqual(normal.returncode, 0, normal.stderr)
        self.assertEqual(broken.read_text(), "[broken\n")
        self.assertFalse((self.claude_config / "settings.json").exists())
        self.link_is(self.home / ".agents/skills/list-github-todos", self.root / "dist/codex/skills/list-github-todos")

    def test_registered_alias_only_links_that_product(self) -> None:
        targets = self.root / "dist/targets.tsv"
        targets.write_text(
            targets.read_text(encoding="utf-8").replace("codex\tcodex\t-", "codex\tcodex-local\t-"),
            encoding="utf-8",
        )
        self.git("add", "dist/targets.tsv")
        self.git("commit", "-qm", "register custom alias")

        result = self.run_linker("--codex-local")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.link_is(self.home / ".agents/skills/list-github-todos", self.root / "dist/codex/skills/list-github-todos")
        self.assertFalse(self.claude_config.exists())

    def test_existing_nonmanaged_links_and_files_are_preserved(self) -> None:
        claude_skills = self.claude_config / "skills"
        claude_agents = self.claude_config / "agents"
        claude_skills.mkdir(parents=True)
        claude_agents.mkdir(parents=True)

        personal_skill = self.write("personal/skills/report-in-japanese/SKILL.md", "private\n").parent
        personal_agent = self.write("personal/agents/haiku-explorer.md", "private\n")
        (claude_skills / "report-in-japanese").symlink_to(personal_skill)
        (claude_agents / "haiku-explorer.md").symlink_to(personal_agent)
        broken_target = self.base / "missing/delegate-exploration"
        (claude_skills / "delegate-exploration").symlink_to(broken_target)
        (claude_skills / "suggest-next-step").write_text("keep regular file", encoding="utf-8")

        result = self.run_linker("--claude")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.link_is(claude_skills / "report-in-japanese", personal_skill)
        self.link_is(claude_skills / "delegate-exploration", broken_target)
        self.link_is(claude_agents / "haiku-explorer.md", personal_agent)
        self.link_is(claude_agents / "opus-reviewer.md", self.root / "dist/claude-code/agents/opus-reviewer.md")
        self.assertEqual((claude_skills / "suggest-next-step").read_text(encoding="utf-8"), "keep regular file")

    def test_cleanup_removes_broken_self_managed_links_and_keeps_foreign_links(self) -> None:
        skills = self.claude_config / "skills"
        agents = self.claude_config / "agents"
        skills.mkdir(parents=True)
        agents.mkdir(parents=True)
        retired_skill = skills / "retired"
        retired_agent = agents / "retired-reviewer.md"
        foreign_path = self.base / "external/personal-skill"
        retired_skill.symlink_to(self.root / "dist/claude-code/skills/retired")
        retired_agent.symlink_to(self.root / "dist/claude-code/agents/retired-reviewer.md")
        (skills / "personal").symlink_to(foreign_path)

        result = self.run_linker("--claude")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(retired_skill.is_symlink())
        self.assertFalse(retired_agent.is_symlink())
        self.link_is(skills / "personal", foreign_path)

    def test_single_product_only_preflights_selected_product(self) -> None:
        (self.root / "dist/codex/agents/luna-explorer.toml").unlink()

        codex_result = self.run_linker("--codex")
        self.assertNotEqual(codex_result.returncode, 0)
        self.assertFalse(self.claude_config.exists())
        self.assertFalse(self.codex_home.exists())

        claude_result = self.run_linker("--claude")
        self.assertEqual(claude_result.returncode, 0, claude_result.stderr)
        self.link_is(self.claude_config / "skills/report-in-japanese", self.root / "dist/claude-code/skills/report-in-japanese")
        self.assertFalse(self.codex_home.exists())

    def test_manifest_must_match_package_files_on_disk(self) -> None:
        self.write("dist/claude-code/files.txt", "")
        empty = self.run_linker("--claude")
        self.assertNotEqual(empty.returncode, 0)
        self.assertFalse(self.claude_config.exists())

        # files.txt に掲載されディスクにも実在するローカル追加ファイルは git add 前でもリンクできる
        self.write("dist/claude-code/skills/suggest-next-step/assets/local.md", "local\n")
        self.file_list("claude-code", [
            "skills/report-in-japanese/SKILL.md",
            "skills/delegate-exploration/SKILL.md",
            "skills/suggest-next-step/SKILL.md",
            "skills/suggest-next-step/assets/local.md",
            "agents/haiku-explorer.md",
            "agents/opus-reviewer.md",
        ])
        ok = self.run_linker("--claude")
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.link_is(self.claude_config / "skills/suggest-next-step", self.root / "dist/claude-code/skills/suggest-next-step")

    def test_missing_manifest_file_stops_before_linking(self) -> None:
        (self.root / "dist/claude-code/skills/suggest-next-step/SKILL.md").unlink()
        result = self.run_linker("--claude")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.claude_config.exists())

    def test_unlisted_local_addition_is_kept_out_of_public_links(self) -> None:
        self.write("dist/claude-code/skills/report-in-japanese/local-note.md", "local addition\n")

        result = self.run_linker("--claude")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.claude_config.exists())
        self.assertTrue((self.root / "dist/claude-code/skills/report-in-japanese/local-note.md").is_file())

    def test_one_skill_sparse_checkout_fails_until_product_directory_is_added(self) -> None:
        self.git("sparse-checkout", "init", "--cone")
        self.git("sparse-checkout", "set", "scripts", "dist/claude-code/skills/report-in-japanese")

        one_skill = self.run_linker("--claude")
        self.assertNotEqual(one_skill.returncode, 0)
        self.assertFalse(self.claude_config.exists())

        self.git("sparse-checkout", "add", "dist/claude-code", "scripts")
        complete = self.run_linker("--claude")
        self.assertEqual(complete.returncode, 0, complete.stderr)
        self.link_is(self.claude_config / "skills/report-in-japanese", self.root / "dist/claude-code/skills/report-in-japanese")
        self.assertFalse((self.root / "dist/codex/skills").exists())

    def test_switching_unlinks_previous_product_even_when_sparse_checkout_omits_it(self) -> None:
        self.write(
            "dist/targets.tsv",
            "claude-code\tclaude\tCLAUDE_CONFIG_DIR\t.claude\tskills\tCLAUDE_CONFIG_DIR\t.claude\tagents\tCLAUDE_CONFIG_DIR\t.claude\trules\tlink\n"
            "codex\tcodex\t-\t.agents\tskills\tCODEX_HOME\t.codex\tagents\tCODEX_HOME\t.codex\tAGENTS.md\tmarker\n"
            "antigravity\tantigravity\t-\t.gemini\tconfig/skills\t-\t.gemini\tconfig/agents\t-\t.gemini\tconfig/rules\tlink\n",
        )
        self.write("dist/claude-code/rules/agent-skills.md", "# Claude ルール\n")
        self.file_list("claude-code", [
            "skills/report-in-japanese/SKILL.md", "skills/delegate-exploration/SKILL.md",
            "skills/suggest-next-step/SKILL.md", "agents/haiku-explorer.md", "agents/opus-reviewer.md",
            "rules/agent-skills.md",
        ])
        self.write("dist/codex/rules/agent-skills.md", "# Codex ルール\n")
        self.file_list("codex", [
            "skills/list-github-todos/SKILL.md", "skills/suggest-next-step/SKILL.md",
            "agents/luna-explorer.toml", "rules/agent-skills.md",
        ])
        self.git("add", "-A")
        self.git("commit", "-qm", "add rules for sparse unlink test")

        self.codex_home.mkdir(parents=True, exist_ok=True)
        codex_agents = self.codex_home / "AGENTS.md"
        codex_agents.write_text("# 個人メモ\n", encoding="utf-8")
        self.assertEqual(self.run_linker("--codex", "--rules").returncode, 0)
        self.assertIn("<!-- agent-skills:start -->", codex_agents.read_text(encoding="utf-8"))

        # dist/codex が sparse checkout で未展開でも、--claude へ切り替えると Codex リンク・マーカー区間を解除する
        self.git("sparse-checkout", "init", "--cone")
        self.git("sparse-checkout", "set", "scripts", "dist/claude-code")
        self.assertFalse((self.root / "dist/codex").exists())

        switched = self.run_linker("--claude")
        self.assertEqual(switched.returncode, 0, switched.stderr)
        self.link_is(self.claude_config / "skills/report-in-japanese", self.root / "dist/claude-code/skills/report-in-japanese")
        self.assertFalse((self.home / ".agents/skills/list-github-todos").is_symlink())
        self.assertFalse((self.codex_home / "agents/luna-explorer.toml").is_symlink())
        self.assertEqual(codex_agents.read_text(encoding="utf-8"), "# 個人メモ\n\n")
        self.assertIn("マーカー区間を除去しました", switched.stdout)

    def test_link_failure_reports_error_and_same_command_can_finish(self) -> None:
        bin_dir = self.base / "fail-bin"
        bin_dir.mkdir()
        write_executable(
            bin_dir / "ln",
            "#!/bin/sh\n[ \"${FAIL_LINK:-}\" != 1 ] || exit 41\nexec /bin/ln \"$@\"\n",
        )
        path = str(bin_dir) + os.pathsep + os.environ["PATH"]

        failed = self.run_linker("--claude", overrides={"PATH": path, "FAIL_LINK": "1"})
        self.assertNotEqual(failed.returncode, 0)
        self.assertNotIn("added   report-in-japanese", failed.stdout)
        self.assertFalse((self.claude_config / "skills/report-in-japanese").is_symlink())

        retried = self.run_linker("--claude")
        self.assertEqual(retried.returncode, 0, retried.stderr)
        self.link_is(self.claude_config / "skills/report-in-japanese", self.root / "dist/claude-code/skills/report-in-japanese")

    def test_noncone_checkout_includes_root_files_and_only_the_selected_product(self):
        self.git("sparse-checkout", "set", "--no-cone", "/scripts/", "/dist/codex/skills/")
        self.assertFalse((self.root / ".agent-skills-root").exists())
        self.assertNotEqual(self.run_linker("--codex").returncode, 0)
        self.git("sparse-checkout", "add", "/.agent-skills-root", "/.gitignore", "/scripts/",
                 "/dist/targets.tsv", "/dist/cli-targets.txt", "/dist/codex/")
        result = self.run_linker("--codex")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.link_is(self.home / ".agents/skills/list-github-todos", self.root / "dist/codex/skills/list-github-todos")
        self.assertFalse((self.root / "dist/claude-code/skills").exists())

    def test_backup_replace_backs_up_existing_file_before_linking(self):
        claude_skills = self.claude_config / "skills"
        claude_skills.mkdir(parents=True)
        existing = claude_skills / "report-in-japanese"
        existing.write_text("custom\n", encoding="utf-8")
        result = self.run_linker("--claude", "--backup-replace")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.link_is(existing, self.root / "dist/claude-code/skills/report-in-japanese")
        backups = list((self.home / ".local/state/agent-skills/backup").rglob("report-in-japanese"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), "custom\n")

    def test_worktree_checkout_warns_and_links(self) -> None:
        worktree = self.base / "worktree"
        self.git("worktree", "add", "-qb", "test-worktree", str(worktree))
        (worktree / "scripts/dirty-marker.txt").write_text("dirty\n", encoding="utf-8")

        result = self.run_linker("--claude", root=worktree)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("worktree", result.stderr)
        self.assertIn("既定ブランチ", result.stderr)
        self.assertIn("未コミットの変更", result.stderr)
        self.link_is(self.claude_config / "skills/report-in-japanese", worktree / "dist/claude-code/skills/report-in-japanese")

    def test_updater_and_linker_share_the_checkout_lock(self) -> None:
        if shutil.which("flock"):
            lock = ["flock", "-n"]
        elif shutil.which("lockf"):
            lock = ["lockf", "-k", "-t", "0"]
        else:
            self.skipTest("OS のロックコマンドを使えない環境")
        marker = str(self.root / ".agent-skills-root")
        hold = "import sys; print('ready', flush=True); sys.stdin.read(1)"
        with subprocess.Popen([*lock, marker, sys.executable, "-c", hold], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True) as holder:
            try:
                self.assertEqual(holder.stdout.readline().strip(), "ready")
                self.assertNotEqual(self.run_linker("--codex").returncode, 0)
                update = subprocess.run(["bash", "scripts/update-skills.sh", "--codex"], cwd=self.root,
                                        env=self.env(), capture_output=True, text=True)
                self.assertNotEqual(update.returncode, 0)
                self.assertFalse((self.home / ".agents/skills").exists())
            finally:
                holder.stdin.close()
        self.assertEqual(self.run_linker("--codex").returncode, 0)

    def test_updater_requires_single_product_shows_unlinked_and_keeps_user_settings(self) -> None:
        self.git("branch", "-M", "main")
        remote = self.base / "origin.git"
        self.git("clone", "--bare", str(self.root), str(remote))
        self.git("remote", "add", "origin", str(remote))
        self.codex_home.mkdir()
        self.claude_config.mkdir()
        codex = self.codex_home / "config.toml"
        claude = self.claude_config / "settings.json"
        codex_text = "model_context_window = 400000\n"
        claude_text = '{"autoCompactWindow": 1000000}\n'
        codex.write_text(codex_text)
        claude.write_text(claude_text)

        for bad_args in ([], ["--all"]):
            rejected = subprocess.run(
                ["bash", "scripts/update-skills.sh", *bad_args], cwd=self.root,
                env=self.env(), capture_output=True, text=True,
            )
            self.assertEqual(rejected.returncode, 2)
            self.assertIn("使い方:", rejected.stderr)

        codex_update = subprocess.run(
            ["bash", "scripts/update-skills.sh", "--codex"], cwd=self.root,
            env=self.env(), capture_output=True, text=True,
        )
        self.assertEqual(codex_update.returncode, 0, codex_update.stdout + codex_update.stderr)
        self.link_is(self.home / ".agents/skills/list-github-todos", self.root / "dist/codex/skills/list-github-todos")
        self.assertFalse((self.home / ".gemini/config/skills").exists())
        self.assertEqual(codex.read_text(), codex_text)
        self.assertEqual(claude.read_text(), claude_text)

        ag_update = subprocess.run(
            ["bash", "scripts/update-skills.sh", "--antigravity"], cwd=self.root,
            env=self.env(), capture_output=True, text=True,
        )
        self.assertEqual(ag_update.returncode, 0, ag_update.stdout + ag_update.stderr)
        self.link_is(self.home / ".gemini/config/skills/report-in-japanese", self.root / "dist/antigravity/skills/report-in-japanese")
        self.assertFalse((self.home / ".agents/skills/list-github-todos").exists())
        self.assertIn("unlinked  list-github-todos", ag_update.stdout)
        self.assertIn("### Antigravity", ag_update.stdout)
        self.assertNotIn("Codex では再起動が必要な場合があります", ag_update.stdout)

    def test_destination_physical_collision_stops_before_modifying_links(self) -> None:
        # 別製品の skills 導入先が symlink で選択製品の skills 導入先と同じ物理パスを指す場合、変更前に停止する
        shared_skills = self.base / "shared-skills"
        shared_skills.mkdir(parents=True)
        self.claude_config.mkdir(parents=True)
        (self.claude_config / "skills").symlink_to(shared_skills)
        (self.home / ".agents").mkdir(parents=True)
        (self.home / ".agents/skills").symlink_to(shared_skills)

        blocked = self.run_linker("--claude")
        self.assertNotEqual(blocked.returncode, 0)
        self.assertIn("同じ物理パス", blocked.stderr)
        self.assertEqual(list(shared_skills.iterdir()), [])
        self.assertFalse(self.claude_config.joinpath("agents").exists())

    def test_rules_linking_and_codex_marker_sync_and_removal_preserve_existing_files(self) -> None:
        self.write(
            "dist/targets.tsv",
            "claude-code\tclaude\tCLAUDE_CONFIG_DIR\t.claude\tskills\tCLAUDE_CONFIG_DIR\t.claude\tagents\tCLAUDE_CONFIG_DIR\t.claude\trules\tlink\n"
            "codex\tcodex\t-\t.agents\tskills\tCODEX_HOME\t.codex\tagents\tCODEX_HOME\t.codex\tAGENTS.md\tmarker\n"
            "antigravity\tantigravity\t-\t.gemini\tconfig/skills\t-\t.gemini\tconfig/agents\t-\t.gemini\tconfig/rules\tlink\n",
        )
        for product, base_files in (
            ("claude-code", ["skills/report-in-japanese/SKILL.md", "skills/delegate-exploration/SKILL.md",
                             "skills/suggest-next-step/SKILL.md", "agents/haiku-explorer.md", "agents/opus-reviewer.md"]),
            ("codex", ["skills/list-github-todos/SKILL.md", "skills/suggest-next-step/SKILL.md", "agents/luna-explorer.toml"]),
            ("antigravity", ["skills/report-in-japanese/SKILL.md", "skills/suggest-next-step/SKILL.md"]),
        ):
            self.write(f"dist/{product}/rules/agent-skills.md", "# ルール v1\n")
            self.file_list(product, [*base_files, "rules/agent-skills.md"])
        self.git("add", "-A")
        self.git("commit", "-qm", "add rules distribution")

        # 既存の ~/.codex/AGENTS.md がある場合、--rules なしでは上書きしない
        self.codex_home.mkdir(parents=True, exist_ok=True)
        codex_agents = self.codex_home / "AGENTS.md"
        codex_agents.write_text("# 個人ルール\n\n独自設定。\n", encoding="utf-8")

        claude_res = self.run_linker("--claude")
        self.assertEqual(claude_res.returncode, 0, claude_res.stderr)
        self.link_is(self.claude_config / "rules/agent-skills.md", self.root / "dist/claude-code/rules/agent-skills.md")

        codex_no_rules = self.run_linker("--codex")
        self.assertEqual(codex_no_rules.returncode, 0, codex_no_rules.stderr)
        self.assertEqual(codex_agents.read_text(encoding="utf-8"), "# 個人ルール\n\n独自設定。\n")
        self.assertIn("--rules", codex_no_rules.stderr)
        self.assertFalse((self.claude_config / "rules/agent-skills.md").exists())

        # --rules を付けると既存部分を保ってマーカー区間だけを追記・冪等更新する
        synced = self.run_linker("--codex", "--rules")
        self.assertEqual(synced.returncode, 0, synced.stderr)
        after_v1 = codex_agents.read_text(encoding="utf-8")
        self.assertIn("# 個人ルール\n\n独自設定。\n", after_v1)
        self.assertIn("<!-- agent-skills:start -->\n# ルール v1\n<!-- agent-skills:end -->\n", after_v1)

        self.write("dist/codex/rules/agent-skills.md", "# ルール v2\n")
        self.git("add", "dist/codex/rules/agent-skills.md")
        self.git("commit", "-qm", "update rule")
        updated = self.run_linker("--codex", "--rules")
        self.assertEqual(updated.returncode, 0, updated.stderr)
        after_v2 = codex_agents.read_text(encoding="utf-8")
        self.assertIn("# 個人ルール\n\n独自設定。\n", after_v2)
        self.assertIn("# ルール v2", after_v2)
        self.assertNotIn("# ルール v1", after_v2)

        # 他製品へ切り替えるとマーカー区間だけが厳格に除去され、区間外の既存記述・空行・コードブロック内サンプルを壊さない
        switched_ag = self.run_linker("--antigravity")
        self.assertEqual(switched_ag.returncode, 0, switched_ag.stderr)
        self.link_is(self.home / ".gemini/config/rules/agent-skills.md", self.root / "dist/antigravity/rules/agent-skills.md")
        self.assertEqual(codex_agents.read_text(encoding="utf-8"), "# 個人ルール\n\n独自設定。\n\n")
        self.assertIn("マーカー区間を除去しました", switched_ag.stdout)

        # コードブロック内のマーカー例・4スペース字下げ閉じフェンス・1行インラインコードを誤認しない
        fenced_orig = (
            "# 個人メモ\n\n```foo``` の説明\n\n```markdown\n    ```\n"
            "<!-- agent-skills:start -->\nサンプル\n<!-- agent-skills:end -->\n```\n\n"
        )
        codex_agents.write_text(fenced_orig, encoding="utf-8")
        fenced = self.run_linker("--codex", "--rules")
        self.assertEqual(fenced.returncode, 0, fenced.stderr)
        fenced_text = codex_agents.read_text(encoding="utf-8")
        self.assertIn("```foo``` の説明", fenced_text)
        self.assertIn("```markdown\n    ```\n<!-- agent-skills:start -->\nサンプル\n<!-- agent-skills:end -->\n```", fenced_text)
        self.assertTrue(fenced_text.endswith("\n<!-- agent-skills:start -->\n# ルール v2\n<!-- agent-skills:end -->\n"))
        fenced_again = self.run_linker("--codex", "--rules")
        self.assertEqual(fenced_again.returncode, 0, fenced_again.stderr)
        self.assertEqual(codex_agents.read_text(encoding="utf-8"), fenced_text)
        self.assertEqual(self.run_linker("--claude").returncode, 0)
        self.assertEqual(codex_agents.read_text(encoding="utf-8"), fenced_orig)

        # E2E では CRLF の 2 往復冪等性と「空になっても AGENTS.md を削除しない」挙動を link-skills.sh 経由で検証する
        for original_bytes, expected_after_remove, verify_second_round in (
            (b"# CRLF\r\n\r\nline\r\n", b"# CRLF\r\n\r\nline\r\n\r\n", True),
            (b"", b"", False),
        ):
            codex_agents.write_bytes(original_bytes)
            self.assertEqual(self.run_linker("--codex", "--rules").returncode, 0)
            merged_bytes = codex_agents.read_bytes()
            if b"\r\n" in original_bytes:
                self.assertTrue(merged_bytes.startswith(b"# CRLF\r\n\r\nline\r\n\r\n<!-- agent-skills:start -->\r\n"))
            self.assertEqual(self.run_linker("--claude").returncode, 0)
            self.assertTrue(codex_agents.is_file(), "空になっても AGENTS.md は削除しない")
            self.assertEqual(codex_agents.read_bytes(), expected_after_remove)
            if verify_second_round:
                self.assertEqual(self.run_linker("--codex", "--rules").returncode, 0)
                self.assertEqual(self.run_linker("--claude").returncode, 0)
                self.assertEqual(codex_agents.read_bytes(), expected_after_remove)

        # マーカー区間の後ろにも個人記述がある場合は、マーカー区間だけ除去し後ろを壊さない
        codex_agents.write_text("# 先頭\n\n<!-- agent-skills:start -->\n# ルール v2\n<!-- agent-skills:end -->\n# 末尾メモ\n", encoding="utf-8")
        self.assertEqual(self.run_linker("--claude").returncode, 0)
        self.assertEqual(codex_agents.read_text(encoding="utf-8"), "# 先頭\n\n# 末尾メモ\n")

        # 読み取り専用でマーカー 0 件なら他製品切替は無害通過、マーカーありまたは破損マーカーなら事前停止する
        codex_agents.write_text("# 読み取り専用メモ\n", encoding="utf-8")
        codex_agents.chmod(0o444)
        self.assertEqual(self.run_linker("--codex").returncode, 0)
        self.assertEqual(self.run_linker("--claude").returncode, 0)
        self.assertEqual(codex_agents.read_text(encoding="utf-8"), "# 読み取り専用メモ\n")

        # 読み取り専用チェック（--codex --rules は変更有無に関わらずエラー）
        self.assertNotEqual(self.run_linker("--codex", "--rules").returncode, 0)
        codex_agents.chmod(0o644)

        # 読み取り専用＋マーカーありで他製品へ切り替えようとすると、リンク変更前に停止する
        self.assertEqual(self.run_linker("--codex", "--rules").returncode, 0)
        codex_agents.chmod(0o444)
        blocked_ro = self.run_linker("--antigravity")
        self.assertNotEqual(blocked_ro.returncode, 0)
        self.assertFalse((self.home / ".gemini/config/skills/report-in-japanese").exists())
        self.link_is(self.home / ".agents/skills/list-github-todos", self.root / "dist/codex/skills/list-github-todos")
        codex_agents.chmod(0o644)

        # 破損マーカーがある状態で他製品へ切り替えようとすると、リンク変更前に停止する
        codex_agents.write_text("# broken\n<!-- agent-skills:start -->\n", encoding="utf-8")
        blocked_broken = self.run_linker("--antigravity")
        self.assertNotEqual(blocked_broken.returncode, 0)
        self.assertFalse((self.home / ".gemini/config/skills/report-in-japanese").exists())
        self.link_is(self.home / ".agents/skills/list-github-todos", self.root / "dist/codex/skills/list-github-todos")

        # 未作成の ~/.codex/AGENTS.md は通常リンクでシンボリックリンクされ、他製品切替で削除される
        codex_agents.unlink()
        fresh = self.run_linker("--codex")
        self.assertEqual(fresh.returncode, 0, fresh.stderr)
        self.link_is(codex_agents, self.root / "dist/codex/rules/agent-skills.md")
        self.assertEqual(self.run_linker("--claude").returncode, 0)
        self.assertFalse(codex_agents.is_symlink())

        # ユーザー管理 symlink（dotfiles 等）がある状態で --rules を付けると symlink を保持したまま実体を更新し、他製品切替でマーカーだけ除去する
        foreign = self.base / "foreign-agents.md"
        foreign.write_text("custom\n", encoding="utf-8")
        codex_agents.symlink_to(foreign)
        synced = self.run_linker("--codex", "--rules")
        self.assertEqual(synced.returncode, 0, synced.stderr)
        self.link_is(codex_agents, foreign)
        self.assertIn("<!-- agent-skills:start -->", foreign.read_text(encoding="utf-8"))
        self.assertEqual(self.run_linker("--claude").returncode, 0)
        self.link_is(codex_agents, foreign)
        self.assertNotIn("<!-- agent-skills:start -->", foreign.read_text(encoding="utf-8"))

        # ~/.codex/AGENTS.md がディレクトリの場合は Codex 自身は事前検査で止まるが、他製品切替は管理外として妨げない
        codex_agents.unlink()
        codex_agents.mkdir()
        shutil.rmtree(self.home / ".agents", ignore_errors=True)
        dir_err = self.run_linker("--codex", "--rules")
        self.assertNotEqual(dir_err.returncode, 0)
        self.assertFalse((self.home / ".agents/skills/list-github-todos").exists())
        claude_with_codex_dir = self.run_linker("--claude")
        self.assertEqual(claude_with_codex_dir.returncode, 0, claude_with_codex_dir.stderr)
        self.assertTrue(codex_agents.is_dir())

    def test_configure_rules_status_modes(self) -> None:
        script = self.root / "scripts/configure-rules.py"
        src = self.write("dist/codex/rules/agent-skills.md", "# ルール v1\n")
        dest = self.codex_home / "AGENTS.md"
        self.codex_home.mkdir(parents=True, exist_ok=True)

        def run_status(s: Path = src, d: Path = dest) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, "-I", "-S", "-B", str(script), "--status", str(s), str(d)],
                check=False, capture_output=True, text=True,
            )

        self.assertEqual(run_status().stdout.strip(), "missing")

        dest.symlink_to(src)
        self.assertEqual(run_status().stdout.strip(), "linked")

        dest.unlink()
        other = self.base / "other.md"
        other.write_text("other\n", encoding="utf-8")
        dest.symlink_to(other)
        self.assertEqual(run_status().stdout.strip(), "outdated")

        dest.unlink()
        dest.symlink_to(self.base / "missing-target.md")
        self.assertEqual(run_status().stdout.strip(), "other-link")

        dest.unlink()
        dest.mkdir()
        self.assertEqual(run_status().stdout.strip(), "not-regular")
        dest.rmdir()

        dest.write_text("# user only\n", encoding="utf-8")
        self.assertEqual(run_status().stdout.strip(), "outdated")

        subprocess.run([sys.executable, "-I", "-S", "-B", str(script), str(src), str(dest)], check=True)
        self.assertEqual(run_status().stdout.strip(), "synced")
        # 読み取り専用でも --status は終了コード 0 で synced を返す
        dest.chmod(0o444)
        res_ro = run_status()
        self.assertEqual(res_ro.returncode, 0)
        self.assertEqual(res_ro.stdout.strip(), "synced")
        dest.chmod(0o644)

        dest.write_text("<!-- agent-skills:start -->\n# stale\n<!-- agent-skills:end -->\n", encoding="utf-8")
        self.assertEqual(run_status().stdout.strip(), "outdated")

        dest.write_text("<!-- agent-skills:end -->\n<!-- agent-skills:start -->\n", encoding="utf-8")
        self.assertEqual(run_status().stdout.strip(), "invalid")

        # 循環 symlink は unreadable で終了コード 0
        dest.unlink()
        loop_b = self.codex_home / "loop_b.md"
        dest.symlink_to(loop_b)
        loop_b.symlink_to(dest)
        res_loop = run_status()
        self.assertEqual(res_loop.returncode, 0)
        self.assertEqual(res_loop.stdout.strip(), "unreadable")

        # source 不在時は非ゼロ
        res_bad_src = run_status(s=self.base / "no-such-source.md")
        self.assertNotEqual(res_bad_src.returncode, 0)

        # 全 4 パターン（CRLF・末尾空行・単一行・空ファイル）のバイト完全保持と 2 往復冪等性を直接検証する
        dest.unlink()
        for original_bytes, expected_after_remove in (
            (b"# CRLF\r\n\r\nline\r\n", b"# CRLF\r\n\r\nline\r\n\r\n"),
            (b"# Keep blank\n\n", b"# Keep blank\n\n"),
            (b"single line\n", b"single line\n\n"),
            (b"", b""),
        ):
            dest.write_bytes(original_bytes)
            subprocess.run([sys.executable, "-I", "-S", "-B", str(script), str(src), str(dest)], check=True)
            merged_bytes = dest.read_bytes()
            if b"\r\n" in original_bytes:
                self.assertTrue(merged_bytes.startswith(b"# CRLF\r\n\r\nline\r\n\r\n<!-- agent-skills:start -->\r\n"))
            subprocess.run([sys.executable, "-I", "-S", "-B", str(script), "--remove", str(dest)], check=True)
            self.assertTrue(dest.is_file(), "空になっても AGENTS.md は削除しない")
            self.assertEqual(dest.read_bytes(), expected_after_remove)
            # 2 往復目でも空行が増えず同一バイト列を保つこと
            subprocess.run([sys.executable, "-I", "-S", "-B", str(script), str(src), str(dest)], check=True)
            subprocess.run([sys.executable, "-I", "-S", "-B", str(script), "--remove", str(dest)], check=True)
            self.assertEqual(dest.read_bytes(), expected_after_remove)

    def test_link_skills_auto_configures_reviews_from_logged_in_clis_and_survives_failures(self) -> None:
        for name in ("review_config.py", "omni_review.py", "review_providers.py", "agy_client.py"):
            shutil.copy2(REPO_ROOT / "scripts" / name, self.root / "scripts" / name)
        (self.root / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
        self.git("add", ".gitignore", "scripts/review_config.py", "scripts/omni_review.py", "scripts/review_providers.py", "scripts/agy_client.py")
        self.git("commit", "-qm", "add review scripts")

        fake_bin = self.base / "fake-cli"
        fake_bin.mkdir()
        write_executable(fake_bin / "claude", "#!/bin/sh\n[ \"$1\" = auth ] && [ \"$2\" = status ]\n")
        write_executable(fake_bin / "codex", "#!/bin/sh\n[ \"$1\" = login ] && [ \"$2\" = status ]\n")
        write_executable(
            fake_bin / "agy",
            "#!/bin/sh\nif [ \"$1\" = models ]; then printf 'gemini-4-carbon-high\\ngemini-4-hydrogen-high\\ngemini-4-neon-high\\n'; exit 0; fi\nexit 1\n",
        )
        path_override = {
            "PATH": str(fake_bin) + os.pathsep + os.environ.get("PATH", ""),
            "AGENT_SKILLS_PYTHON": sys.executable,
        }

        # 1) ログイン済み CLI に応じて設定ファイルを自動作成し、[reviews] を表示する
        res_claude = self.run_linker("--claude", overrides=path_override)
        self.assertEqual(res_claude.returncode, 0, res_claude.stderr)
        self.assertIn("[reviews] claude-code", res_claude.stdout)
        self.assertIn("configured  plan: opus・astra・carbon / changes: opus・astra・neon", res_claude.stdout)
        claude_cfg = self.home / ".config/agent-skills/reviews/claude-code.json"
        self.assertEqual(
            json.loads(claude_cfg.read_text(encoding="utf-8")),
            {
                "version": 1,
                "plan": ["opus", "astra", "carbon"],
                "changes": ["opus", "astra", "neon"],
            },
        )

        # 2) 旧設計担当（fable）や旧キー（diff）入りの設定も再リンク時に現行 2 区分へ上書き復旧される
        codex_cfg = self.home / ".config/agent-skills/reviews/codex.json"
        codex_cfg.parent.mkdir(parents=True, exist_ok=True)
        codex_cfg.write_text(json.dumps({"version": 1, "plan": ["astra", "fable"], "diff": ["astra", "carbon"]}), encoding="utf-8")
        write_executable(
            fake_bin / "agy",
            "#!/bin/sh\nif [ \"$1\" = models ]; then echo other-model; exit 0; fi\nexit 1\n",
        )
        res_codex = self.run_linker("--codex", overrides=path_override)
        self.assertEqual(res_codex.returncode, 0, res_codex.stderr)
        self.assertEqual(
            json.loads(codex_cfg.read_text(encoding="utf-8")),
            {
                "version": 1,
                "plan": ["astra", "opus"],
                "changes": ["astra", "opus"],
            },
        )

        # 2b) 別 checkout に実体が残っている配布終了リンク（review-architecture / sonnet-reviewer.md）も自動除去される
        other_checkout = self.base / "legacy-checkout"
        other_checkout.mkdir(parents=True)
        (other_checkout / ".agent-skills-root").write_text("legacy\n", encoding="utf-8")
        (other_checkout / "dist/claude-code/skills/review-architecture").mkdir(parents=True)
        (other_checkout / "dist/claude-code/agents").mkdir(parents=True)
        (other_checkout / "dist/claude-code/agents/sonnet-reviewer.md").write_text("# legacy\n", encoding="utf-8")
        (self.claude_config / "skills").mkdir(parents=True, exist_ok=True)
        (self.claude_config / "agents").mkdir(parents=True, exist_ok=True)
        stale_skill = self.claude_config / "skills/review-architecture"
        stale_agent = self.claude_config / "agents/sonnet-reviewer.md"
        stale_skill.symlink_to(other_checkout / "dist/claude-code/skills/review-architecture")
        stale_agent.symlink_to(other_checkout / "dist/claude-code/agents/sonnet-reviewer.md")
        # 同じパス末尾でも .agent-skills-root がない別リポジトリの生存リンクは保持される
        foreign_repo = self.base / "foreign-skills-repo"
        (foreign_repo / "dist/claude-code/skills/custom-external").mkdir(parents=True)
        foreign_link = self.claude_config / "skills/custom-external"
        foreign_link.symlink_to(foreign_repo / "dist/claude-code/skills/custom-external")
        res_clean = self.run_linker("--claude", overrides=path_override)
        self.assertEqual(res_clean.returncode, 0, res_clean.stderr)
        self.assertFalse(stale_skill.exists() or stale_skill.is_symlink())
        self.assertFalse(stale_agent.exists() or stale_agent.is_symlink())
        self.assertTrue(foreign_link.is_symlink())
        self.assertIn("removed review-architecture（配布終了）", res_clean.stdout)
        self.assertIn("removed sonnet-reviewer.md（配布終了）", res_clean.stdout)

        # 3) 自動設定が失敗しても警告のみでリンク導入自体は成功する
        providers = self.root / "scripts/review_providers.py"
        providers.unlink()
        res_missing_one = self.run_linker("--claude", overrides=path_override)
        self.assertEqual(res_missing_one.returncode, 0, res_missing_one.stderr)
        self.assertIn("警告: claude-code のレビュー担当を自動設定できませんでした", res_missing_one.stderr)
        self.link_is(self.claude_config / "skills/report-in-japanese",
                     self.root / "dist/claude-code/skills/report-in-japanese")

        shutil.copy2(REPO_ROOT / "scripts/review_providers.py", providers)
        blocked_xdg = self.base / "blocked-xdg-file"
        blocked_xdg.write_text("not a directory\n", encoding="utf-8")
        res_auto_fail = self.run_linker("--claude", overrides={**path_override, "XDG_CONFIG_HOME": str(blocked_xdg)})
        self.assertEqual(res_auto_fail.returncode, 0, res_auto_fail.stderr)
        self.assertIn("警告: claude-code のレビュー担当を自動設定できませんでした", res_auto_fail.stderr)

    def test_missing_cli_manifest_stops_cli_product_linking(self) -> None:
        manifest = self.root / "scripts/cli_manifest.py"
        backup = manifest.read_bytes()
        manifest.unlink()
        try:
            blocked = self.run_linker("--codex")
            self.assertNotEqual(blocked.returncode, 0)
            self.assertIn("scripts/cli_manifest.py", blocked.stderr)
            self.assertFalse((self.home / ".agents/skills").exists())
            self.assertFalse((self.home / ".local/bin/agent-skills").exists())

            # 非 CLI 製品（claude-code）のリンクは影響を受けない
            claude_ok = self.run_linker("--claude")
            self.assertEqual(claude_ok.returncode, 0, claude_ok.stderr)
            self.link_is(
                self.claude_config / "skills/report-in-japanese",
                self.root / "dist/claude-code/skills/report-in-japanese",
            )
        finally:
            manifest.write_bytes(backup)


if __name__ == "__main__":
    unittest.main()
