#!/usr/bin/env python3
"""配布 target 単位の link-skills.sh の契約を一時 checkout で確認する。"""
from __future__ import annotations

import errno
import json
import os
from pathlib import Path
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import tomllib
import unittest
from typing import Optional

REPO_ROOT = Path(__file__).resolve().parents[2]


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
        for name in ("link-skills.sh", "dist-common.sh", "configure-context.py", "configure-rules.py", "update-skills.sh"):
            shutil.copy2(REPO_ROOT / "scripts" / name, scripts / name)
        (self.root / ".agent-skills-root").write_text("root marker\n", encoding="utf-8")
        (self.root / "dist").mkdir()
        self.write(
            "dist/targets.tsv",
            "claude-code\tclaude\tCLAUDE_CONFIG_DIR\t.claude\tskills\tCLAUDE_CONFIG_DIR\t.claude\tagents\n"
            "codex\tcodex\t-\t.agents\tskills\tCODEX_HOME\t.codex\tagents\n"
            "antigravity\tantigravity\t-\t.gemini\tconfig/skills\t-\t.gemini\tconfig/agents\n",
        )

        self.skill("claude-code", "japanese-report")
        self.skill("claude-code", "delegate-exploration")
        self.skill("claude-code", "whats-next")
        self.agent("claude-code", "haiku-explorer.md")
        self.agent("claude-code", "fable-reviewer.md")
        self.file_list(
            "claude-code",
            [
                "skills/japanese-report/SKILL.md",
                "skills/delegate-exploration/SKILL.md",
                "skills/whats-next/SKILL.md",
                "agents/haiku-explorer.md",
                "agents/fable-reviewer.md",
            ],
        )
        self.skill("codex", "gh-todo")
        self.skill("codex", "whats-next")
        self.agent("codex", "luna-explorer.toml")
        self.file_list(
            "codex",
            [
                "skills/gh-todo/SKILL.md",
                "skills/whats-next/SKILL.md",
                "agents/luna-explorer.toml",
            ],
        )
        self.skill("antigravity", "japanese-report")
        self.skill("antigravity", "whats-next")
        self.file_list("antigravity", [
            "skills/japanese-report/SKILL.md",
            "skills/whats-next/SKILL.md",
        ])

        self.git("init", "-q")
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

    def make_fail_commands(self) -> tuple[Path, str]:
        bindir = self.base / "fail-bin"
        bindir.mkdir()
        for command in ("mkdir", "ln", "rm"):
            wrapper = bindir / command
            wrapper.write_text(
                "#!/bin/sh\n"
                f"if [ \"${{FAIL_TOOL:-}}\" = \"{command}\" ]; then exit 37; fi\n"
                f"exec /bin/{command} \"$@\"\n",
                encoding="utf-8",
            )
            wrapper.chmod(0o755)
        return bindir, str(bindir) + os.pathsep + os.environ["PATH"]

    def test_default_install_links_both_products_without_the_context_helper(self) -> None:
        (self.root / "scripts/configure-context.py").unlink()
        result = self.run_linker()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.link_is(self.claude_config / "skills/japanese-report", self.root / "dist/claude-code/skills/japanese-report")
        self.link_is(self.claude_config / "skills/delegate-exploration", self.root / "dist/claude-code/skills/delegate-exploration")
        self.link_is(self.claude_config / "agents/haiku-explorer.md", self.root / "dist/claude-code/agents/haiku-explorer.md")
        self.link_is(self.home / ".agents/skills/gh-todo", self.root / "dist/codex/skills/gh-todo")
        self.link_is(self.codex_home / "agents/luna-explorer.toml", self.root / "dist/codex/agents/luna-explorer.toml")
        self.assertFalse((self.home / ".gemini/config/skills").exists())
        self.assertFalse((self.codex_home / "config.toml").exists())
        self.assertFalse((self.claude_config / "settings.json").exists())

    def test_all_installs_antigravity_in_addition_to_the_legacy_two_products(self) -> None:
        result = self.run_linker("--all")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.link_is(self.claude_config / "skills/japanese-report", self.root / "dist/claude-code/skills/japanese-report")
        self.link_is(self.home / ".agents/skills/gh-todo", self.root / "dist/codex/skills/gh-todo")
        self.link_is(self.home / ".gemini/config/skills/japanese-report", self.root / "dist/antigravity/skills/japanese-report")
        self.assertTrue((self.home / ".gemini/config/agents").is_dir())

    def test_legacy_updater_locked_all_argument_keeps_the_two_product_default(self) -> None:
        result = self.run_linker("--all", overrides={"AGENT_SKILLS_LINK_LOCK": str(self.root)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.link_is(self.claude_config / "skills/japanese-report", self.root / "dist/claude-code/skills/japanese-report")
        self.link_is(self.home / ".agents/skills/gh-todo", self.root / "dist/codex/skills/gh-todo")
        self.assertFalse((self.home / ".gemini/config/skills").exists())

    def test_explicit_all_still_links_every_product_without_a_lock_command(self) -> None:
        no_lock_bin = self.base / "no-lock-bin"
        no_lock_bin.mkdir()
        for command in ("bash", "git", "grep", "dirname", "mkdir", "readlink", "ln", "mktemp",
                        "find", "sort", "comm", "awk", "rm"):
            source = shutil.which(command)
            if not source:
                self.skipTest(f"{command} がないためロックなしのリンクを確認できない")
            (no_lock_bin / command).symlink_to(source)

        result = self.run_linker("--all", overrides={"PATH": str(no_lock_bin)})

        self.assertEqual(result.returncode, 0, result.stderr)
        self.link_is(self.claude_config / "skills/japanese-report", self.root / "dist/claude-code/skills/japanese-report")
        self.link_is(self.home / ".agents/skills/gh-todo", self.root / "dist/codex/skills/gh-todo")
        self.link_is(self.home / ".gemini/config/skills/japanese-report", self.root / "dist/antigravity/skills/japanese-report")

    def test_antigravity_alias_links_only_the_requested_product(self) -> None:
        result = self.run_linker("--antigravity")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.link_is(self.home / ".gemini/config/skills/japanese-report", self.root / "dist/antigravity/skills/japanese-report")
        self.assertTrue((self.home / ".gemini/config/agents").is_dir())
        self.assertFalse(self.claude_config.exists())
        self.assertFalse((self.home / ".agents/skills").exists())

    def test_registered_legacy_alias_does_not_change_the_no_argument_default(self) -> None:
        registry = self.root / "dist/targets.tsv"
        registry.write_text(registry.read_text().replace("antigravity\tantigravity\t", "antigravity\tlegacy\t"))

        default_result = self.run_linker()
        self.assertEqual(default_result.returncode, 0, default_result.stderr)
        self.link_is(self.claude_config / "skills/japanese-report", self.root / "dist/claude-code/skills/japanese-report")
        self.link_is(self.home / ".agents/skills/gh-todo", self.root / "dist/codex/skills/gh-todo")
        self.assertFalse((self.home / ".gemini/config/skills").exists())

        alias_result = self.run_linker("--legacy")
        self.assertEqual(alias_result.returncode, 0, alias_result.stderr)
        self.link_is(self.home / ".gemini/config/skills/japanese-report", self.root / "dist/antigravity/skills/japanese-report")

    def test_multiple_product_options_are_rejected_before_installing(self) -> None:
        result = self.run_linker("--claude", "--codex", "--context-1m")
        self.assertEqual(result.returncode, 2)
        self.assertFalse(self.claude_config.exists())
        self.assertFalse(self.codex_home.exists())

    def test_context_option_rejects_a_conflicting_product_alias(self) -> None:
        targets = self.root / "dist/targets.tsv"
        targets.write_text(targets.read_text().replace("codex\tcodex\t-", "codex\tcontext-1m\t-"))

        result = self.run_linker("--context-1m")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("導入オプションと重複", result.stderr)
        self.assertFalse(self.claude_config.exists())
        self.assertFalse(self.codex_home.exists())

    def test_context_option_configures_both_products_in_the_default_directories(self) -> None:
        result = self.run_linker("--context-1m", overrides={"CODEX_HOME": "", "CLAUDE_CONFIG_DIR": ""})
        self.assertEqual(result.returncode, 0, result.stderr)
        codex = self.home / ".codex/config.toml"
        claude = self.home / ".claude/settings.json"
        self.assertEqual(tomllib.loads(codex.read_text()), {
            "model_context_window": 1000000,
            "model_auto_compact_token_limit": 900000,
        })
        self.assertEqual(json.loads(claude.read_text()), {"autoCompactWindow": 1000000})
        self.assertEqual(stat.S_IMODE(codex.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(claude.stat().st_mode), 0o600)

    def test_existing_settings_survive_install_and_repeat_install_is_a_noop(self) -> None:
        self.codex_home.mkdir()
        self.claude_config.mkdir()
        codex = self.base / "shared-config.toml"
        codex_text = (
            '# Default model\n'
            'model = "gpt-6.2-sol"\n'
            'model_instructions = """\nmodel_context_window = 200_000\n"""\n'
            '"model_context_window" = 200_000 # old limit\n'
            '[profiles.small]\nmodel_context_window = 100000\n'
        )
        codex.write_text(codex_text)
        codex.chmod(0o640)
        config_link = self.codex_home / "config.toml"
        config_link.symlink_to(codex)
        claude = self.claude_config / "settings.json"
        claude_settings = {
            "model": "sonnet",
            "modelSettings": {"claude-sonnet-5": {"autoCompactWindow": 500000}},
            "env": {"MY_SETTING": "日本語"},
            "autoCompactWindow": 200000,
        }
        claude.write_text(json.dumps(claude_settings))

        first = self.run_linker("--all", "--context-1m")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertTrue(config_link.is_symlink())
        self.assertEqual(os.readlink(config_link), str(codex))
        self.assertEqual(stat.S_IMODE(codex.stat().st_mode), 0o640)
        self.assertEqual(codex.read_text(), "model_auto_compact_token_limit = 900000\n" + codex_text.replace(
            '"model_context_window" = 200_000', '"model_context_window" = 1000000'
        ))
        self.assertEqual(json.loads(claude.read_text()), dict(claude_settings, autoCompactWindow=1000000))
        before = (codex.stat().st_ino, claude.stat().st_ino)
        second = self.run_linker("--all", "--context-1m")
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertNotIn("configured", second.stdout)
        self.assertEqual((codex.stat().st_ino, claude.stat().st_ino), before)

    def test_invalid_configuration_blocks_only_install_with_context_option(self) -> None:
        self.codex_home.mkdir()
        broken = self.codex_home / "config.toml"
        broken.write_text("[broken\n")

        result = self.run_linker("--all", "--context-1m")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("config.toml", result.stderr)
        self.assertEqual(broken.read_text(), "[broken\n")
        self.assertFalse((self.claude_config / "settings.json").exists())
        self.assertFalse((self.claude_config / "skills").exists())
        self.assertFalse((self.home / ".agents/skills").exists())

        normal = self.run_linker("--all")
        self.assertEqual(normal.returncode, 0, normal.stderr)
        self.assertEqual(broken.read_text(), "[broken\n")
        self.assertFalse((self.claude_config / "settings.json").exists())
        self.link_is(self.home / ".agents/skills/gh-todo", self.root / "dist/codex/skills/gh-todo")

    def test_read_only_configuration_is_not_replaced(self) -> None:
        self.claude_config.mkdir()
        config = self.claude_config / "settings.json"
        config.write_text("{}\n")
        config.chmod(0o444)

        result = self.run_linker("--claude", "--context-1m")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("書き込めません", result.stderr)
        self.assertEqual(config.read_text(), "{}\n")
        self.assertFalse((self.claude_config / "skills").exists())

        config.chmod(0o600)
        config.write_text('{"autoCompactWindow": 1000000}\n')
        config.chmod(0o444)
        result = self.run_linker("--claude", "--context-1m")
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux の POSIX ACL を確認する")
    def test_install_preserves_existing_config_acl(self) -> None:
        self.claude_config.mkdir()
        config = self.claude_config / "settings.json"
        config.write_text("{}\n")
        # Linux ACL v2: 所有グループへの読み取りを外し、特定ユーザーだけに許可する。
        unspecified = 0xFFFFFFFF
        acl = struct.pack("<I", 2) + b"".join(struct.pack("<HHI", *entry) for entry in (
            (0x01, 6, unspecified),  # USER_OBJ
            (0x02, 4, 65534),        # USER
            (0x04, 0, unspecified),  # GROUP_OBJ
            (0x10, 4, unspecified),  # MASK
            (0x20, 0, unspecified),  # OTHER
        ))
        name = "system.posix_acl_access"
        try:
            os.setxattr(config, name, acl)
        except OSError as error:
            if error.errno != errno.ENOTSUP:
                raise
            self.skipTest("一時ファイルのファイルシステムが POSIX ACL に対応していない")

        result = self.run_linker("--claude", "--context-1m")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(os.getxattr(config, name), acl)
        self.assertEqual(json.loads(config.read_text()), {"autoCompactWindow": 1000000})

    def test_registered_alias_only_links_that_product(self) -> None:
        targets = self.root / "dist/targets.tsv"
        targets.write_text(
            targets.read_text(encoding="utf-8").replace("codex\tcodex\t-", "codex\tcodex-local\t-"),
            encoding="utf-8",
        )
        self.git("add", "dist/targets.tsv")
        self.git("commit", "-qm", "register custom alias")

        result = self.run_linker("--context-1m", "--codex-local")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.link_is(self.home / ".agents/skills/gh-todo", self.root / "dist/codex/skills/gh-todo")
        self.assertEqual(tomllib.loads((self.codex_home / "config.toml").read_text())["model_context_window"], 1000000)
        self.assertFalse(self.claude_config.exists())

    def test_existing_nonmanaged_links_and_files_are_preserved(self) -> None:
        claude_skills = self.claude_config / "skills"
        claude_agents = self.claude_config / "agents"
        claude_skills.mkdir(parents=True)
        claude_agents.mkdir(parents=True)

        personal_skill = self.write("personal/skills/japanese-report/SKILL.md", "private\n").parent
        personal_agent = self.write("personal/agents/haiku-explorer.md", "private\n")
        (claude_skills / "japanese-report").symlink_to(personal_skill)
        (claude_agents / "haiku-explorer.md").symlink_to(personal_agent)
        broken_target = self.base / "missing/delegate-exploration"
        (claude_skills / "delegate-exploration").symlink_to(broken_target)
        (claude_skills / "whats-next").write_text("keep regular file", encoding="utf-8")

        result = self.run_linker("--claude")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.link_is(claude_skills / "japanese-report", personal_skill)
        self.link_is(claude_skills / "delegate-exploration", broken_target)
        self.link_is(claude_agents / "haiku-explorer.md", personal_agent)
        self.link_is(claude_agents / "fable-reviewer.md", self.root / "dist/claude-code/agents/fable-reviewer.md")
        self.assertEqual((claude_skills / "whats-next").read_text(encoding="utf-8"), "keep regular file")

    def test_cleanup_only_removes_links_to_retired_tracked_definitions(self) -> None:
        self.skill("claude-code", "retired")
        self.agent("claude-code", "retired-reviewer.md")
        self.git("add", "-A")
        self.git("commit", "-qm", "track definitions before retirement")
        self.git("rm", "dist/claude-code/skills/retired/SKILL.md", "dist/claude-code/agents/retired-reviewer.md")
        self.git("commit", "-qm", "retire definitions")

        skills = self.claude_config / "skills"
        agents = self.claude_config / "agents"
        skills.mkdir(parents=True)
        agents.mkdir(parents=True)
        retired_skill = skills / "retired"
        retired_agent = agents / "retired-reviewer.md"
        untracked_path = self.root / "dist/claude-code/skills/personal"
        retired_skill.symlink_to(self.root / "dist/claude-code/skills/retired")
        retired_agent.symlink_to(self.root / "dist/claude-code/agents/retired-reviewer.md")
        (skills / "personal").symlink_to(untracked_path)

        result = self.run_linker("--claude")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(retired_skill.is_symlink())
        self.assertFalse(retired_agent.is_symlink())
        self.link_is(skills / "personal", untracked_path)

    def test_all_preflights_every_product_but_single_product_does_not(self) -> None:
        (self.root / "dist/codex/agents/luna-explorer.toml").unlink()

        all_result = self.run_linker("--all")
        self.assertNotEqual(all_result.returncode, 0)
        self.assertFalse(self.claude_config.exists())
        self.assertFalse(self.codex_home.exists())

        claude_result = self.run_linker("--claude")
        self.assertEqual(claude_result.returncode, 0, claude_result.stderr)
        self.link_is(self.claude_config / "skills/japanese-report", self.root / "dist/claude-code/skills/japanese-report")
        self.assertFalse(self.codex_home.exists())

    def test_manifest_must_match_staged_package_files(self) -> None:
        self.write("dist/claude-code/files.txt", "")
        self.git("add", "dist/claude-code/files.txt")
        self.git("commit", "-qm", "empty manifest")
        empty = self.run_linker("--claude")
        self.assertNotEqual(empty.returncode, 0)
        self.assertFalse(self.claude_config.exists())

        untracked = self.write("dist/claude-code/skills/whats-next/assets/untracked.md", "not staged\n")
        self.file_list("claude-code", [
            "skills/japanese-report/SKILL.md",
            "skills/delegate-exploration/SKILL.md",
            "skills/whats-next/SKILL.md",
            "skills/whats-next/assets/untracked.md",
            "agents/haiku-explorer.md",
            "agents/fable-reviewer.md",
        ])
        self.git("add", "dist/claude-code/files.txt")
        self.git("commit", "-qm", "manifest lists unstaged file")
        unstaged = self.run_linker("--claude")
        self.assertNotEqual(unstaged.returncode, 0)
        self.assertIn("untracked.md", unstaged.stderr)
        self.assertFalse(self.claude_config.exists())

    def test_missing_tracked_file_stops_before_linking_even_with_stale_archive_list(self) -> None:
        self.write("dist/claude-code/skills/japanese-report/references/local.md", "tracked but unlisted\n")
        self.git("add", "dist/claude-code/skills/japanese-report/references/local.md")
        self.git("commit", "-qm", "add unlisted tracked file")

        (self.root / "dist/claude-code/skills/japanese-report/references/local.md").unlink()
        result = self.run_linker("--claude")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("local.md", result.stderr)
        self.assertFalse(self.claude_config.exists())

    def test_unlisted_local_addition_is_kept_out_of_public_links(self) -> None:
        self.write("dist/claude-code/skills/japanese-report/local-note.md", "local addition\n")

        result = self.run_linker("--claude")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.claude_config.exists())
        self.assertTrue((self.root / "dist/claude-code/skills/japanese-report/local-note.md").is_file())

    def test_one_skill_sparse_checkout_fails_until_product_directory_is_added(self) -> None:
        self.git("sparse-checkout", "init", "--cone")
        self.git("sparse-checkout", "set", "scripts", "dist/claude-code/skills/japanese-report")

        all_result = self.run_linker("--all")
        self.assertNotEqual(all_result.returncode, 0)
        self.assertFalse(self.claude_config.exists())

        one_skill = self.run_linker("--claude")
        self.assertNotEqual(one_skill.returncode, 0)
        self.assertFalse(self.claude_config.exists())

        self.git("sparse-checkout", "add", "dist/claude-code", "scripts")
        complete = self.run_linker("--claude")
        self.assertEqual(complete.returncode, 0, complete.stderr)
        self.link_is(self.claude_config / "skills/japanese-report", self.root / "dist/claude-code/skills/japanese-report")
        self.assertFalse((self.root / "dist/codex/skills").exists())

    def test_legacy_default_works_with_two_product_sparse_checkout(self) -> None:
        self.git("sparse-checkout", "init", "--cone")
        self.git("sparse-checkout", "set", "scripts", "dist/claude-code", "dist/codex")

        default_result = self.run_linker()
        self.assertEqual(default_result.returncode, 0, default_result.stderr)
        self.link_is(self.claude_config / "skills/japanese-report", self.root / "dist/claude-code/skills/japanese-report")
        self.link_is(self.home / ".agents/skills/gh-todo", self.root / "dist/codex/skills/gh-todo")
        self.assertFalse((self.root / "dist/antigravity/skills").exists())
        self.assertFalse((self.home / ".gemini/config/skills").exists())

        all_result = self.run_linker("--all")
        self.assertNotEqual(all_result.returncode, 0)
        self.assertIn("antigravity", all_result.stderr)

    def test_link_failure_reports_error_and_same_command_can_finish(self) -> None:
        bin_dir = self.base / "fail-bin"
        bin_dir.mkdir()
        ln = bin_dir / "ln"
        ln.write_text("#!/bin/sh\n[ \"${FAIL_LINK:-}\" != 1 ] || exit 41\nexec /bin/ln \"$@\"\n", encoding="utf-8")
        ln.chmod(0o755)
        path = str(bin_dir) + os.pathsep + os.environ["PATH"]

        failed = self.run_linker("--claude", "--context-1m", overrides={"PATH": path, "FAIL_LINK": "1"})
        self.assertNotEqual(failed.returncode, 0)
        self.assertNotIn("added   japanese-report", failed.stdout)
        self.assertFalse((self.claude_config / "skills/japanese-report").is_symlink())
        self.assertFalse((self.claude_config / "settings.json").exists())

        retried = self.run_linker("--claude", "--context-1m")
        self.assertEqual(retried.returncode, 0, retried.stderr)
        self.link_is(self.claude_config / "skills/japanese-report", self.root / "dist/claude-code/skills/japanese-report")

    def test_noncone_checkout_includes_root_files_and_only_the_selected_product(self):
        self.git("sparse-checkout", "set", "--no-cone", "/scripts/", "/dist/codex/skills/")
        self.assertFalse((self.root / ".agent-skills-root").exists())
        self.assertNotEqual(self.run_linker("--codex").returncode, 0)
        self.git("sparse-checkout", "add", "/.agent-skills-root", "/.gitignore", "/scripts/",
                 "/dist/targets.tsv", "/dist/codex/")
        result = self.run_linker("--codex")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.link_is(self.home / ".agents/skills/gh-todo", self.root / "dist/codex/skills/gh-todo")
        self.assertFalse((self.root / "dist/claude-code/skills").exists())

    def test_linker_rejects_symlinked_management_library(self):
        lib = self.root / "scripts/dist-common.sh"
        other = self.base / "other.sh"
        lib.rename(other)
        lib.symlink_to(other)
        result = self.run_linker("--all")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.claude_config / "skills").exists())
        self.assertFalse((self.home / ".agents/skills").exists())

    def test_worktree_checkout_is_refused(self) -> None:
        worktree = self.base / "worktree"
        self.git("worktree", "add", "-qb", "test-worktree", str(worktree))

        result = self.run_linker("--claude", root=worktree)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("worktree", result.stderr)
        self.assertFalse(self.claude_config.exists())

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

    def test_updater_leaves_existing_user_settings_untouched(self) -> None:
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

        updated = subprocess.run(
            ["bash", "scripts/update-skills.sh", "--all"], cwd=self.root,
            env=self.env(), capture_output=True, text=True,
        )
        self.assertEqual(updated.returncode, 0, updated.stdout + updated.stderr)
        self.link_is(self.home / ".agents/skills/gh-todo", self.root / "dist/codex/skills/gh-todo")
        self.link_is(self.home / ".gemini/config/skills/japanese-report", self.root / "dist/antigravity/skills/japanese-report")
        self.assertEqual(codex.read_text(), codex_text)
        self.assertEqual(claude.read_text(), claude_text)

        (self.home / ".gemini/config/skills/japanese-report").unlink()
        default_update = subprocess.run(
            ["bash", "scripts/update-skills.sh"], cwd=self.root,
            env=self.env(), capture_output=True, text=True,
        )
        self.assertEqual(default_update.returncode, 0, default_update.stdout + default_update.stderr)
        self.assertFalse((self.home / ".gemini/config/skills/japanese-report").exists())
        self.link_is(self.home / ".agents/skills/gh-todo", self.root / "dist/codex/skills/gh-todo")

        single_update = subprocess.run(
            ["bash", "scripts/update-skills.sh", "--antigravity"], cwd=self.root,
            env=self.env(), capture_output=True, text=True,
        )
        self.assertEqual(single_update.returncode, 0, single_update.stdout + single_update.stderr)
        self.link_is(self.home / ".gemini/config/skills/japanese-report", self.root / "dist/antigravity/skills/japanese-report")


    def test_rules_linking_and_codex_marker_sync_preserve_existing_files(self) -> None:
        self.write(
            "dist/targets.tsv",
            "claude-code\tclaude\tCLAUDE_CONFIG_DIR\t.claude\tskills\tCLAUDE_CONFIG_DIR\t.claude\tagents\tCLAUDE_CONFIG_DIR\t.claude\trules\tlink\n"
            "codex\tcodex\t-\t.agents\tskills\tCODEX_HOME\t.codex\tagents\tCODEX_HOME\t.codex\tAGENTS.md\tmarker\n"
            "antigravity\tantigravity\t-\t.gemini\tconfig/skills\t-\t.gemini\tconfig/agents\t-\t.gemini\tconfig/rules\tlink\n",
        )
        for product, base_files in (
            ("claude-code", ["skills/japanese-report/SKILL.md", "skills/delegate-exploration/SKILL.md",
                             "skills/whats-next/SKILL.md", "agents/haiku-explorer.md", "agents/fable-reviewer.md"]),
            ("codex", ["skills/gh-todo/SKILL.md", "skills/whats-next/SKILL.md", "agents/luna-explorer.toml"]),
            ("antigravity", ["skills/japanese-report/SKILL.md", "skills/whats-next/SKILL.md"]),
        ):
            self.write(f"dist/{product}/rules/agent-skills.md", "# ルール v1\n")
            self.file_list(product, [*base_files, "rules/agent-skills.md"])
        self.git("add", "-A")
        self.git("commit", "-qm", "add rules distribution")

        # 既存の ~/.codex/AGENTS.md がある場合、--rules なしでは上書きしない
        self.codex_home.mkdir(parents=True, exist_ok=True)
        codex_agents = self.codex_home / "AGENTS.md"
        codex_agents.write_text("# 個人ルール\n\n独自設定。\n", encoding="utf-8")

        first = self.run_linker("--all")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.link_is(self.claude_config / "rules/agent-skills.md", self.root / "dist/claude-code/rules/agent-skills.md")
        self.link_is(self.home / ".gemini/config/rules/agent-skills.md", self.root / "dist/antigravity/rules/agent-skills.md")
        self.assertEqual(codex_agents.read_text(encoding="utf-8"), "# 個人ルール\n\n独自設定。\n")
        self.assertIn("--rules", first.stderr)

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

        # コードブロック内のマーカー例・4スペース字下げ閉じフェンス・1行インラインコードを誤認しない
        codex_agents.write_text(
            "# 個人メモ\n\n```foo``` の説明\n\n```markdown\n    ```\n<!-- agent-skills:start -->\nサンプル\n<!-- agent-skills:end -->\n```\n",
            encoding="utf-8",
        )
        fenced = self.run_linker("--codex", "--rules")
        self.assertEqual(fenced.returncode, 0, fenced.stderr)
        fenced_text = codex_agents.read_text(encoding="utf-8")
        self.assertIn("```foo``` の説明", fenced_text)
        self.assertIn("```markdown\n    ```\n<!-- agent-skills:start -->\nサンプル\n<!-- agent-skills:end -->\n```", fenced_text)
        self.assertTrue(fenced_text.endswith("\n<!-- agent-skills:start -->\n# ルール v2\n<!-- agent-skills:end -->\n"))
        # 再実行しても重複追記されないこと
        fenced_again = self.run_linker("--codex", "--rules")
        self.assertEqual(fenced_again.returncode, 0, fenced_again.stderr)
        self.assertEqual(codex_agents.read_text(encoding="utf-8"), fenced_text)

        # CRLF を保ち、読み取り専用ファイルは書き換えない
        codex_agents.write_bytes(b"# CRLF\r\n\r\nline\r\n")
        crlf_sync = self.run_linker("--codex", "--rules")
        self.assertEqual(crlf_sync.returncode, 0, crlf_sync.stderr)
        crlf_bytes = codex_agents.read_bytes()
        self.assertTrue(crlf_bytes.startswith(b"# CRLF\r\n\r\nline\r\n\r\n<!-- agent-skills:start -->\r\n"))

        codex_agents.chmod(0o444)
        readonly = self.run_linker("--codex", "--rules")
        self.assertNotEqual(readonly.returncode, 0)
        self.assertIn("読み取り専用", readonly.stderr)
        codex_agents.chmod(0o644)

        # 未作成の ~/.codex/AGENTS.md は通常リンクでシンボリックリンクされる
        codex_agents.unlink()
        fresh = self.run_linker("--codex")
        self.assertEqual(fresh.returncode, 0, fresh.stderr)
        self.link_is(codex_agents, self.root / "dist/codex/rules/agent-skills.md")

        # 別先へのシンボリックリンクがある状態で --rules を付けてもスキップして他リンクを続行する
        foreign = self.base / "foreign-agents.md"
        foreign.write_text("custom\n", encoding="utf-8")
        codex_agents.unlink()
        codex_agents.symlink_to(foreign)
        skipped = self.run_linker("--codex", "--rules")
        self.assertEqual(skipped.returncode, 0, skipped.stderr)
        self.assertIn("別の場所へのリンク", skipped.stderr)
        self.assertEqual(foreign.read_text(encoding="utf-8"), "custom\n")

        # ~/.codex/AGENTS.md がディレクトリの場合は事前検査で止まりリンクを作らない
        codex_agents.unlink()
        codex_agents.mkdir()
        shutil.rmtree(self.home / ".agents", ignore_errors=True)
        dir_err = self.run_linker("--codex", "--rules")
        self.assertNotEqual(dir_err.returncode, 0)
        self.assertFalse((self.home / ".agents/skills/gh-todo").exists())


if __name__ == "__main__":
    unittest.main()
