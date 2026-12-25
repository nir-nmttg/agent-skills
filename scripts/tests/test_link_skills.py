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

from _helpers import REPO_ROOT, clean_git_env, clone_tree, init_git_repo, write_executable


class ProductLinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tpl_temp = tempfile.TemporaryDirectory(prefix="product-links-tpl-")
        cls._tpl_root = Path(cls._tpl_temp.name).resolve() / "repo"
        cls._tpl_root.mkdir()
        scripts = cls._tpl_root / "scripts"
        scripts.mkdir()
        for name in (
            "link-skills.sh",
            "dist-common.sh",
            "update-skills.sh",
            "agent-skills",
            "agent-skills-dispatch.py",
            "cli_manifest.py",
            "dist_catalog.py",
            "safe_env.py",
        ):
            shutil.copy2(REPO_ROOT / "scripts" / name, scripts / name)
        (cls._tpl_root / ".agent-skills-root").write_text("root marker\n", encoding="utf-8")

        def _w(rel: str, content: str) -> None:
            p = cls._tpl_root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")

        _w(
            "dist/targets.tsv",
            "claude-code\tclaude\tCLAUDE_CONFIG_DIR\t.claude\tskills\tCLAUDE_CONFIG_DIR\t.claude\tagents\n"
            "codex\tcodex\tCODEX_HOME\t.codex\tskills\tCODEX_HOME\t.codex\tagents\n"
            "antigravity\tantigravity\t-\t.gemini\tconfig/skills\t-\t.gemini\tconfig/agents\n",
        )
        _w("dist/cli-targets.txt", "antigravity\ncodex\n")
        for s in ("review-code-changes", "delegate-codebase-exploration", "suggest-next-step"):
            _w(f"dist/claude-code/skills/{s}/SKILL.md", f"{s}\n")
        for a in ("haiku-explorer.md", "opus-reviewer.md"):
            _w(f"dist/claude-code/agents/{a}", f"{a}\n")
        _w(
            "dist/claude-code/files.txt",
            "\n".join([
                "skills/review-code-changes/SKILL.md",
                "skills/delegate-codebase-exploration/SKILL.md",
                "skills/suggest-next-step/SKILL.md",
                "agents/haiku-explorer.md",
                "agents/opus-reviewer.md",
            ]) + "\n",
        )
        for s in ("list-github-todos", "suggest-next-step"):
            _w(f"dist/codex/skills/{s}/SKILL.md", f"{s}\n")
        _w("dist/codex/agents/luna-explorer.toml", "luna-explorer.toml\n")
        _w(
            "dist/codex/files.txt",
            "\n".join([
                "skills/list-github-todos/SKILL.md",
                "skills/suggest-next-step/SKILL.md",
                "agents/luna-explorer.toml",
            ]) + "\n",
        )
        for s in ("review-code-changes", "suggest-next-step"):
            _w(f"dist/antigravity/skills/{s}/SKILL.md", f"{s}\n")
        _w(
            "dist/antigravity/files.txt",
            "\n".join([
                "skills/review-code-changes/SKILL.md",
                "skills/suggest-next-step/SKILL.md",
            ]) + "\n",
        )
        tpl_env = clean_git_env(home=Path(cls._tpl_temp.name).resolve() / "home")
        init_git_repo(cls._tpl_root, branch="main", env=tpl_env, initial_commit=False)
        for args in (
            ("add", "-A"),
            ("-c", "commit.gpgSign=false", "commit", "-qm", "fixture"),
        ):
            subprocess.run(
                ["git", "-C", str(cls._tpl_root), *args],
                check=True,
                capture_output=True,
                text=True,
                env=tpl_env,
            )

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tpl_temp.cleanup()

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="product-links-")
        self.base = Path(self.temp.name).resolve()
        self.root = self.base / "repo"
        self.home = self.base / "home"
        self.claude_config = self.base / "claude-config"
        self.codex_home = self.base / "codex-home"
        self.home.mkdir()
        clone_tree(self._tpl_root, self.root)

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
        if args and args[0] == "sparse-checkout":
            subprocess.run(
                ["git", "-C", str(self.root), "update-index", "-q", "--refresh"],
                check=False,
                capture_output=True,
                text=True,
            )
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

    def test_invalid_argument_combinations_and_retired_options_are_rejected(self) -> None:
        for args in (
            (),
            ("--all", "--codex"),
            ("--installed", "--codex"),
            ("--installed", "--unlink"),
            ("--unlink",),
            ("--unlink", "--backup-replace", "--codex"),
            ("--codex", "--codex"),
        ):
            with self.subTest(args=args):
                res = self.run_linker(*args)
                self.assertEqual(res.returncode, 2)
                self.assertIn("使い方:", res.stderr)
                self.assertFalse(self.claude_config.exists())
                self.assertFalse((self.codex_home / "skills").exists())

        sw = self.run_linker("--switch", "--codex")
        self.assertEqual(sw.returncode, 2)
        self.assertIn("--switch", sw.stderr)
        self.assertIn("廃止されました", sw.stderr)

        worktree = self.base / "worktree-arg-check"
        self.git("worktree", "add", "-qb", "wt-arg-check", str(worktree))
        res = self.run_linker(root=worktree)
        self.assertEqual(res.returncode, 2)
        self.assertIn("使い方:", res.stderr)

    def managed_copy_is(self, path: Path, source: Path, name: str) -> None:
        self.assertFalse(path.is_symlink(), f"expected regular file, got symlink: {path}")
        self.assertTrue(path.is_file(), f"expected regular file: {path}")
        raw = path.read_bytes()
        header, sep, body = raw.partition(b"\n")
        self.assertTrue(sep, f"missing header newline in {path}")
        prefix = f"# agent-skills:managed codex/agents/{name} cksum=".encode("utf-8")
        self.assertTrue(header.startswith(prefix), f"unexpected header: {header!r}")
        self.assertEqual(body, source.read_bytes())

    def test_additive_multi_env_install_and_explicit_unlink_preserve_other_products_and_unmanaged(self) -> None:
        # 1. --codex → --antigravity → --claude を逐次加算導入しても他製品のリンクは維持される
        res_codex = self.run_linker("--codex")
        self.assertEqual(res_codex.returncode, 0, res_codex.stderr)
        self.link_is(self.codex_home / "skills/list-github-todos", self.root / "dist/codex/skills/list-github-todos")
        self.managed_copy_is(
            self.codex_home / "agents/luna-explorer.toml",
            self.root / "dist/codex/agents/luna-explorer.toml",
            "luna-explorer.toml",
        )
        self.assertFalse((self.home / ".agents/skills").exists())
        self.assertFalse(self.claude_config.exists())
        self.assertFalse((self.home / ".gemini/config/skills").exists())

        # 管理外ファイル・別先 symlink・壊れた別先 symlink・別名 symlink を Codex 配下に用意
        personal_skill = self.write("personal/skills/custom/SKILL.md", "private\n").parent
        (self.codex_home / "skills/custom-link").symlink_to(personal_skill)
        broken_foreign = self.base / "missing/foreign-skill"
        (self.codex_home / "skills/broken-foreign").symlink_to(broken_foreign)
        (self.codex_home / "skills/regular-keep").write_text("keep\n", encoding="utf-8")
        (self.codex_home / "skills/my-alias").symlink_to(self.root / "dist/codex/skills/list-github-todos")

        res_ag = self.run_linker("--antigravity")
        self.assertEqual(res_ag.returncode, 0, res_ag.stderr)
        self.link_is(self.home / ".gemini/config/skills/review-code-changes", self.root / "dist/antigravity/skills/review-code-changes")
        # Codex リンク・実ファイル配置は維持され、cli.json は 2 製品（installed_product: None）になる
        self.link_is(self.codex_home / "skills/list-github-todos", self.root / "dist/codex/skills/list-github-todos")
        self.managed_copy_is(
            self.codex_home / "agents/luna-explorer.toml",
            self.root / "dist/codex/agents/luna-explorer.toml",
            "luna-explorer.toml",
        )
        cfg = json.loads((self.home / ".config/agent-skills/cli.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["installed_products"], ["antigravity", "codex"])
        self.assertIsNone(cfg["installed_product"])

        res_claude = self.run_linker("--claude")
        self.assertEqual(res_claude.returncode, 0, res_claude.stderr)
        self.link_is(self.claude_config / "skills/review-code-changes", self.root / "dist/claude-code/skills/review-code-changes")
        self.link_is(self.claude_config / "agents/haiku-explorer.md", self.root / "dist/claude-code/agents/haiku-explorer.md")
        self.link_is(self.home / ".gemini/config/skills/review-code-changes", self.root / "dist/antigravity/skills/review-code-changes")
        self.link_is(self.codex_home / "skills/list-github-todos", self.root / "dist/codex/skills/list-github-todos")

        # 2. --unlink --codex は Codex の自管理リンク・コピーだけを解除し、管理外と他製品を維持する
        unlinked_codex = self.run_linker("--unlink", "--codex")
        self.assertEqual(unlinked_codex.returncode, 0, unlinked_codex.stderr)
        self.assertFalse((self.codex_home / "skills/list-github-todos").is_symlink())
        self.assertFalse((self.codex_home / "agents/luna-explorer.toml").exists())
        self.assertFalse((self.codex_home / "agents/luna-explorer.toml").is_symlink())
        self.link_is(self.codex_home / "skills/custom-link", personal_skill)
        self.link_is(self.codex_home / "skills/broken-foreign", broken_foreign)
        self.link_is(self.codex_home / "skills/my-alias", self.root / "dist/codex/skills/list-github-todos")
        self.assertEqual((self.codex_home / "skills/regular-keep").read_text(encoding="utf-8"), "keep\n")
        self.link_is(self.home / ".gemini/config/skills/review-code-changes", self.root / "dist/antigravity/skills/review-code-changes")
        self.link_is(self.claude_config / "skills/review-code-changes", self.root / "dist/claude-code/skills/review-code-changes")
        # Antigravity が残っているため CLI と cli.json は維持（単一製品に更新）
        self.assertTrue((self.home / ".local/bin/agent-skills").is_symlink())
        cfg_after = json.loads((self.home / ".config/agent-skills/cli.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg_after["installed_products"], ["antigravity"])
        self.assertEqual(cfg_after["installed_product"], "antigravity")

        # 3. --unlink --antigravity で CLI 製品が 0 件になり、CLI と cli.json が解除される
        unlinked_ag = self.run_linker("--unlink", "--antigravity")
        self.assertEqual(unlinked_ag.returncode, 0, unlinked_ag.stderr)
        self.assertFalse((self.home / ".gemini/config/skills/review-code-changes").is_symlink())
        self.assertFalse((self.home / ".local/bin/agent-skills").is_symlink())
        self.assertFalse((self.home / ".config/agent-skills/cli.json").exists())
        self.link_is(self.claude_config / "skills/review-code-changes", self.root / "dist/claude-code/skills/review-code-changes")

    def test_dot_agents_skills_entries_are_untouched_when_linking_codex_and_antigravity(self) -> None:
        shared_dir = self.home / ".agents/skills"
        shared_dir.mkdir(parents=True)
        ext_skill = self.write("external-audit/security-audit/SKILL.md", "audit\n").parent
        (shared_dir / "security-audit").symlink_to(ext_skill)
        (shared_dir / "regular-note").write_text("keep\n", encoding="utf-8")

        ag_first = self.run_linker("--antigravity")
        self.assertEqual(ag_first.returncode, 0, ag_first.stderr)
        cfg_mid = json.loads((self.home / ".config/agent-skills/cli.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg_mid["installed_products"], ["antigravity"])
        self.assertEqual(cfg_mid["installed_product"], "antigravity")

        codex_link = self.run_linker("--codex")
        self.assertEqual(codex_link.returncode, 0, codex_link.stderr)
        self.link_is(self.codex_home / "skills/list-github-todos", self.root / "dist/codex/skills/list-github-todos")
        self.link_is(shared_dir / "security-audit", ext_skill)
        self.assertEqual((shared_dir / "regular-note").read_text(encoding="utf-8"), "keep\n")

        unlinked = self.run_linker("--unlink", "--codex")
        self.assertEqual(unlinked.returncode, 0, unlinked.stderr)
        self.link_is(shared_dir / "security-audit", ext_skill)
        self.assertEqual((shared_dir / "regular-note").read_text(encoding="utf-8"), "keep\n")

    def test_claude_only_install_does_not_touch_other_checkout_cli_entry(self) -> None:
        self.assertEqual(self.run_linker("--codex").returncode, 0)
        entry = self.home / ".local/bin/agent-skills"
        original_target = os.readlink(entry)
        worktree = self.base / "wt-claude-only"
        self.git("worktree", "add", "-qb", "wt-claude-only", str(worktree))
        res = self.run_linker("--claude", root=worktree)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(os.readlink(entry), original_target)

    def test_broken_symlink_destination_and_update_installed_zero_are_safe(self) -> None:
        # 1. ~/.agents/skills が未作成の ~/.codex/skills を指すリンク切れ symlink の場合、変更前に停止する
        (self.home / ".agents").mkdir(parents=True, exist_ok=True)
        (self.home / ".agents/skills").symlink_to(self.codex_home / "skills")
        blocked_legacy = self.run_linker("--codex")
        self.assertNotEqual(blocked_legacy.returncode, 0)
        self.assertIn("共有ディレクトリ", blocked_legacy.stderr)
        self.assertFalse(self.codex_home.exists())
        (self.home / ".agents/skills").unlink()

        # 2. codex_home/skills 自体がリンク切れ symlink の場合も変更前に停止する
        self.codex_home.mkdir(parents=True, exist_ok=True)
        (self.codex_home / "skills").symlink_to(self.base / "nonexistent-target")
        blocked = self.run_linker("--codex")
        self.assertNotEqual(blocked.returncode, 0)
        self.assertFalse((self.codex_home / "agents").exists())
        (self.codex_home / "skills").unlink()

        # 導入済み 0 件での update-skills.sh --installed が Bash 3.2 でも異常終了しない
        self.git("branch", "-M", "main")
        remote = self.base / "origin-zero.git"
        self.git("clone", "--bare", str(self.root), str(remote))
        self.git("remote", "add", "origin", str(remote))
        zero_res = subprocess.run(
            ["bash", "scripts/update-skills.sh", "--installed"],
            cwd=self.root,
            env=self.env(),
            capture_output=True,
            text=True,
        )
        self.assertEqual(zero_res.returncode, 0, zero_res.stdout + zero_res.stderr)
        self.assertIn("確認対象の導入済み製品がありません", zero_res.stdout)

    def test_multi_flags_all_and_installed_work_together(self) -> None:
        # 複数並記
        multi = self.run_linker("--claude", "--codex")
        self.assertEqual(multi.returncode, 0, multi.stderr)
        self.link_is(self.claude_config / "skills/review-code-changes", self.root / "dist/claude-code/skills/review-code-changes")
        self.link_is(self.codex_home / "skills/list-github-todos", self.root / "dist/codex/skills/list-github-todos")
        self.assertFalse((self.home / ".gemini/config/skills").exists())

        # --installed は導入済みの claude-code と codex のみを再同期し、未導入の antigravity は追加しない
        synced = self.run_linker("--installed")
        self.assertEqual(synced.returncode, 0, synced.stderr)
        self.assertIn("[claude-code]", synced.stdout)
        self.assertIn("[codex]", synced.stdout)
        self.assertNotIn("[antigravity]", synced.stdout)
        self.assertFalse((self.home / ".gemini/config/skills").exists())

        # --all は全 3 製品を一括導入
        all_res = self.run_linker("--all")
        self.assertEqual(all_res.returncode, 0, all_res.stderr)
        self.link_is(self.home / ".gemini/config/skills/review-code-changes", self.root / "dist/antigravity/skills/review-code-changes")

        # --unlink --all は全 3 製品と CLI を解除
        clear_all = self.run_linker("--unlink", "--all")
        self.assertEqual(clear_all.returncode, 0, clear_all.stderr)
        self.assertFalse((self.claude_config / "skills/review-code-changes").is_symlink())
        self.assertFalse((self.codex_home / "skills/list-github-todos").is_symlink())
        self.assertFalse((self.home / ".gemini/config/skills/review-code-changes").is_symlink())
        self.assertFalse((self.home / ".local/bin/agent-skills").is_symlink())
        # 導入済み 0 件時の --installed はエラー終了
        no_inst = self.run_linker("--installed")
        self.assertEqual(no_inst.returncode, 1)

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
        self.link_is(self.home / ".gemini/config/skills/review-code-changes", self.root / "dist/antigravity/skills/review-code-changes")
        self.assertFalse(self.claude_config.exists())
        self.assertFalse((self.home / ".agents/skills").exists())

    def test_antigravity_alias_links_only_the_requested_product(self) -> None:
        result = self.run_linker("--antigravity")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.link_is(self.home / ".gemini/config/skills/review-code-changes", self.root / "dist/antigravity/skills/review-code-changes")
        self.assertTrue((self.home / ".gemini/config/agents").is_dir())
        self.assertFalse(self.claude_config.exists())
        self.assertFalse((self.codex_home / "skills").exists())

    def test_rules_option_is_retired_before_any_files_change(self) -> None:
        personal_agents = self.codex_home / "AGENTS.md"
        self.codex_home.mkdir(parents=True)
        personal_agents.write_text("# 個人設定\n<!-- agent-skills:start -->\nold block\n<!-- agent-skills:end -->\n", encoding="utf-8")

        result = self.run_linker("--codex", "--rules")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--rules は廃止されました", result.stderr)
        self.assertEqual(personal_agents.read_text(encoding="utf-8"), "# 個人設定\n<!-- agent-skills:start -->\nold block\n<!-- agent-skills:end -->\n")
        self.assertFalse(self.claude_config.exists())
        self.assertFalse((self.home / ".agents/skills").exists())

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
        self.link_is(self.codex_home / "skills/list-github-todos", self.root / "dist/codex/skills/list-github-todos")

    def test_registered_alias_only_links_that_product(self) -> None:
        targets = self.root / "dist/targets.tsv"
        targets.write_text(
            targets.read_text(encoding="utf-8").replace("codex\tcodex\tCODEX_HOME", "codex\tcodex-local\tCODEX_HOME"),
            encoding="utf-8",
        )
        self.git("add", "dist/targets.tsv")
        self.git("commit", "-qm", "register custom alias")

        result = self.run_linker("--codex-local")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.link_is(self.codex_home / "skills/list-github-todos", self.root / "dist/codex/skills/list-github-todos")
        self.assertFalse(self.claude_config.exists())

    def test_existing_nonmanaged_links_and_files_are_preserved(self) -> None:
        claude_skills = self.claude_config / "skills"
        claude_agents = self.claude_config / "agents"
        claude_skills.mkdir(parents=True)
        claude_agents.mkdir(parents=True)

        personal_skill = self.write("personal/skills/review-code-changes/SKILL.md", "private\n").parent
        personal_agent = self.write("personal/agents/haiku-explorer.md", "private\n")
        (claude_skills / "review-code-changes").symlink_to(personal_skill)
        (claude_agents / "haiku-explorer.md").symlink_to(personal_agent)
        broken_target = self.base / "missing/delegate-codebase-exploration"
        (claude_skills / "delegate-codebase-exploration").symlink_to(broken_target)
        (claude_skills / "suggest-next-step").write_text("keep regular file", encoding="utf-8")

        result = self.run_linker("--claude")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.link_is(claude_skills / "review-code-changes", personal_skill)
        self.link_is(claude_skills / "delegate-codebase-exploration", broken_target)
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
        self.link_is(self.claude_config / "skills/review-code-changes", self.root / "dist/claude-code/skills/review-code-changes")
        self.assertFalse(self.codex_home.exists())

    def test_manifest_must_match_package_files_on_disk(self) -> None:
        self.write("dist/claude-code/files.txt", "")
        empty = self.run_linker("--claude")
        self.assertNotEqual(empty.returncode, 0)
        self.assertFalse(self.claude_config.exists())

        # files.txt に掲載されディスクにも実在するローカル追加ファイルは git add 前でもリンクできる
        self.write("dist/claude-code/skills/suggest-next-step/assets/local.md", "local\n")
        self.file_list("claude-code", [
            "skills/review-code-changes/SKILL.md",
            "skills/delegate-codebase-exploration/SKILL.md",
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
        self.write("dist/claude-code/skills/review-code-changes/local-note.md", "local addition\n")

        result = self.run_linker("--claude")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.claude_config.exists())
        self.assertTrue((self.root / "dist/claude-code/skills/review-code-changes/local-note.md").is_file())

    def test_one_skill_sparse_checkout_fails_until_product_directory_is_added(self) -> None:
        self.git("sparse-checkout", "init", "--cone")
        self.git("sparse-checkout", "set", "scripts", "dist/claude-code/skills/review-code-changes")

        one_skill = self.run_linker("--claude")
        self.assertNotEqual(one_skill.returncode, 0)
        self.assertFalse(self.claude_config.exists())

        self.git("sparse-checkout", "add", "dist/claude-code", "scripts")
        complete = self.run_linker("--claude")
        self.assertEqual(complete.returncode, 0, complete.stderr)
        self.link_is(self.claude_config / "skills/review-code-changes", self.root / "dist/claude-code/skills/review-code-changes")
        self.assertFalse((self.root / "dist/codex/skills").exists())

    def test_unlink_works_even_when_sparse_checkout_omits_target_product(self) -> None:
        self.codex_home.mkdir(parents=True, exist_ok=True)
        codex_agents = self.codex_home / "AGENTS.md"
        original_agents = "# 個人設定\n\n<!-- agent-skills:start -->\nold managed block\n<!-- agent-skills:end -->\n"
        codex_agents.write_text(original_agents, encoding="utf-8")
        self.assertEqual(self.run_linker("--codex").returncode, 0)
        self.assertEqual(codex_agents.read_text(encoding="utf-8"), original_agents)

        # dist/codex が sparse checkout で未展開でも --unlink --codex で解除でき、AGENTS.md は変更しない。
        self.git("sparse-checkout", "init", "--cone")
        self.git("sparse-checkout", "set", "scripts", "dist/claude-code")
        self.assertFalse((self.root / "dist/codex").exists())

        unlinked = self.run_linker("--unlink", "--codex")
        self.assertEqual(unlinked.returncode, 0, unlinked.stderr)
        self.assertFalse((self.codex_home / "skills/list-github-todos").is_symlink())
        self.assertFalse((self.codex_home / "agents/luna-explorer.toml").exists())
        self.assertFalse((self.codex_home / "agents/luna-explorer.toml").is_symlink())
        self.assertEqual(codex_agents.read_text(encoding="utf-8"), original_agents)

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
        self.assertNotIn("added   review-code-changes", failed.stdout)
        self.assertFalse((self.claude_config / "skills/review-code-changes").is_symlink())

        retried = self.run_linker("--claude")
        self.assertEqual(retried.returncode, 0, retried.stderr)
        self.link_is(self.claude_config / "skills/review-code-changes", self.root / "dist/claude-code/skills/review-code-changes")

    def test_noncone_checkout_includes_root_files_and_only_the_selected_product(self):
        self.git("sparse-checkout", "set", "--no-cone", "/scripts/", "/dist/codex/skills/")
        self.assertFalse((self.root / ".agent-skills-root").exists())
        self.assertNotEqual(self.run_linker("--codex").returncode, 0)
        self.git("sparse-checkout", "add", "/.agent-skills-root", "/.gitignore", "/scripts/",
                 "/dist/targets.tsv", "/dist/cli-targets.txt", "/dist/codex/")
        result = self.run_linker("--codex")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.link_is(self.codex_home / "skills/list-github-todos", self.root / "dist/codex/skills/list-github-todos")
        self.assertFalse((self.root / "dist/claude-code/skills").exists())

    def test_backup_replace_backs_up_existing_file_before_linking(self):
        claude_skills = self.claude_config / "skills"
        claude_skills.mkdir(parents=True)
        existing = claude_skills / "review-code-changes"
        existing.write_text("custom\n", encoding="utf-8")
        result = self.run_linker("--claude", "--backup-replace")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.link_is(existing, self.root / "dist/claude-code/skills/review-code-changes")
        backups = list((self.home / ".local/state/agent-skills/backup").rglob("review-code-changes"))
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
        self.link_is(self.claude_config / "skills/review-code-changes", worktree / "dist/claude-code/skills/review-code-changes")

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
                self.assertFalse((self.codex_home / "skills").exists())
            finally:
                holder.stdin.close()
        self.assertEqual(self.run_linker("--codex").returncode, 0)

    def test_updater_syncs_all_installed_products_and_keeps_user_settings(self) -> None:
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
        agents = self.codex_home / "AGENTS.md"
        dotfile = self.base / "personal.md"
        personal = b"keep\r\n<!-- agent-skills:start -->\r\nold\r\n<!-- agent-skills:end -->\r\n"
        dotfile.write_bytes(personal)
        agents.symlink_to(dotfile)

        rejected = subprocess.run(
            ["bash", "scripts/update-skills.sh"], cwd=self.root,
            env=self.env(), capture_output=True, text=True,
        )
        self.assertEqual(rejected.returncode, 2)
        self.assertIn("使い方:", rejected.stderr)

        codex_update = subprocess.run(
            ["bash", "scripts/update-skills.sh", "--codex"], cwd=self.root,
            env=self.env(), capture_output=True, text=True,
        )
        self.assertEqual(codex_update.returncode, 0, codex_update.stdout + codex_update.stderr)
        self.assertIn("旧ルールの解除", codex_update.stdout)
        self.link_is(agents, dotfile)
        self.assertEqual(dotfile.read_bytes(), personal)
        self.link_is(self.codex_home / "skills/list-github-todos", self.root / "dist/codex/skills/list-github-todos")
        self.assertFalse((self.home / ".gemini/config/skills").exists())
        self.assertEqual(codex.read_text(), codex_text)
        self.assertEqual(claude.read_text(), claude_text)

        # Antigravity から update-skills.sh を実行すると、既存の Codex も維持・一括再リンクされる
        ag_update = subprocess.run(
            ["bash", "scripts/update-skills.sh", "--antigravity"], cwd=self.root,
            env=self.env(), capture_output=True, text=True,
        )
        self.assertEqual(ag_update.returncode, 0, ag_update.stdout + ag_update.stderr)
        self.assertIn("旧ルールの解除", ag_update.stdout)
        self.link_is(agents, dotfile)
        self.assertEqual(dotfile.read_bytes(), personal)
        self.link_is(self.home / ".gemini/config/skills/review-code-changes", self.root / "dist/antigravity/skills/review-code-changes")
        self.link_is(self.codex_home / "skills/list-github-todos", self.root / "dist/codex/skills/list-github-todos")
        self.assertIn("### Antigravity", ag_update.stdout)
        self.assertIn("他の導入済み製品（codex）も一括再リンクしました", ag_update.stdout)

        # --installed で導入済み全製品を一括更新・確認できる
        inst_update = subprocess.run(
            ["bash", "scripts/update-skills.sh", "--installed"], cwd=self.root,
            env=self.env(), capture_output=True, text=True,
        )
        self.assertEqual(inst_update.returncode, 0, inst_update.stdout + inst_update.stderr)
        self.assertIn("### Codex", inst_update.stdout)
        self.assertIn("### Antigravity", inst_update.stdout)
        self.assertNotIn("### Claude Code", inst_update.stdout)

    def test_destination_physical_collision_stops_before_modifying_links(self) -> None:
        # 1. 別製品の skills 導入先が symlink で選択製品の skills 導入先と同じ物理パスを指す場合、変更前に停止する
        shared_skills = self.base / "shared-skills"
        shared_skills.mkdir(parents=True)
        self.claude_config.mkdir(parents=True)
        (self.claude_config / "skills").symlink_to(shared_skills)
        self.codex_home.mkdir(parents=True)
        (self.codex_home / "skills").symlink_to(shared_skills)

        blocked = self.run_linker("--claude", "--codex")
        self.assertNotEqual(blocked.returncode, 0)
        self.assertIn("同じ物理パス", blocked.stderr)
        self.assertEqual(list(shared_skills.iterdir()), [])
        self.assertFalse(self.claude_config.joinpath("agents").exists())

        # 2. CODEX_HOME が ~/.agents を指して共有ディレクトリへ逆戻りする構成も拒否する
        (self.claude_config / "skills").unlink()
        (self.codex_home / "skills").unlink()
        bad_codex = self.run_linker("--codex", overrides={"CODEX_HOME": str(self.home / ".agents")})
        self.assertNotEqual(bad_codex.returncode, 0)
        self.assertIn("共有ディレクトリ", bad_codex.stderr)

    def test_clean_install_does_not_add_global_instructions(self) -> None:
        for product in ("--codex", "--claude", "--antigravity"):
            result = self.run_linker(product)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("旧ルール", result.stderr)
            self.assertFalse(os.path.lexists(self.codex_home / "AGENTS.md"))
            self.assertFalse(os.path.lexists(self.claude_config / "rules"))
            self.assertFalse(os.path.lexists(self.home / ".gemini/config/rules"))

    def test_personal_codex_agents_and_markers_are_untouched_when_selected_or_switched(self) -> None:
        self.codex_home.mkdir(parents=True, exist_ok=True)
        codex_agents = self.codex_home / "AGENTS.md"
        original = (
            "# 個人ルール\n\n"
            "<!-- agent-skills:start -->\n"
            "古い管理ブロック\n"
            "<!-- agent-skills:end -->\n"
            "末尾の個人メモ\n"
        )
        codex_agents.write_text(original, encoding="utf-8")

        selected = self.run_linker("--codex")
        self.assertEqual(selected.returncode, 0, selected.stderr)
        self.assertIn("旧ルールの解除", selected.stderr)
        self.assertEqual(codex_agents.read_text(encoding="utf-8"), original)
        self.link_is(self.codex_home / "skills/list-github-todos", self.root / "dist/codex/skills/list-github-todos")

        switched = self.run_linker("--antigravity")
        self.assertEqual(switched.returncode, 0, switched.stderr)
        self.assertEqual(codex_agents.read_text(encoding="utf-8"), original)
        self.assertTrue((self.home / ".gemini/config/skills/review-code-changes").is_symlink())
        broken = b"keep\r\n<!-- agent-skills:start -->\r\npartial\r\n"
        codex_agents.write_bytes(broken)
        result = self.run_linker("--codex")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("旧ルールの解除", result.stderr)
        self.assertEqual(codex_agents.read_bytes(), broken)
        codex_agents.write_text("# 個人設定\n", encoding="utf-8")
        again = self.run_linker("--codex")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertNotIn("旧ルール", again.stderr)
        self.assertEqual(codex_agents.read_text(), "# 個人設定\n")

    def test_legacy_rule_links_remain_untouched_when_products_change(self) -> None:
        legacy_codex = self.codex_home / "AGENTS.md"
        legacy_codex.parent.mkdir(parents=True, exist_ok=True)
        legacy_codex_target = self.root / "dist/codex/rules/agent-skills.md"
        legacy_codex.symlink_to(legacy_codex_target)

        legacy_claude = self.claude_config / "rules/agent-skills.md"
        legacy_claude.parent.mkdir(parents=True, exist_ok=True)
        legacy_claude_target = self.root / "dist/claude-code/rules/agent-skills.md"
        legacy_claude.symlink_to(legacy_claude_target)

        legacy_antigravity = self.home / ".gemini/config/rules/agent-skills.md"
        legacy_antigravity.parent.mkdir(parents=True, exist_ok=True)
        legacy_antigravity_target = self.root / "dist/antigravity/rules/agent-skills.md"
        legacy_antigravity.symlink_to(legacy_antigravity_target)

        for product in ("--codex", "--claude", "--antigravity"):
            with self.subTest(product=product):
                result = self.run_linker(product)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr.count("旧ルールの解除"), 3)
                self.link_is(legacy_codex, legacy_codex_target)
                self.link_is(legacy_claude, legacy_claude_target)
                self.link_is(legacy_antigravity, legacy_antigravity_target)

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
        self.assertIn("configured  plan: opus・astra・neon / changes: opus・astra・neon", res_claude.stdout)
        claude_cfg = self.home / ".config/agent-skills/reviews/claude-code.json"
        self.assertEqual(
            json.loads(claude_cfg.read_text(encoding="utf-8")),
            {
                "version": 1,
                "plan": ["opus", "astra", "neon"],
                "changes": ["opus", "astra", "neon"],
            },
        )

        # 2) 旧設計担当（fable）や旧キー（diff）入りの既存設定ファイルは再リンク時に無言上書きせず保持して警告する
        codex_cfg = self.home / ".config/agent-skills/reviews/codex.json"
        codex_cfg.parent.mkdir(parents=True, exist_ok=True)
        legacy_payload = json.dumps({"version": 1, "plan": ["astra", "fable"], "diff": ["astra", "carbon"]})
        codex_cfg.write_text(legacy_payload, encoding="utf-8")
        write_executable(
            fake_bin / "agy",
            "#!/bin/sh\nif [ \"$1\" = models ]; then echo other-model; exit 0; fi\nexit 1\n",
        )
        res_codex = self.run_linker("--codex", overrides=path_override)
        self.assertEqual(res_codex.returncode, 0, res_codex.stderr)
        self.assertEqual(codex_cfg.read_text(encoding="utf-8"), legacy_payload)
        self.assertIn("上書きせず保持しました", res_codex.stderr)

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
        self.link_is(self.claude_config / "skills/review-code-changes",
                     self.root / "dist/claude-code/skills/review-code-changes")

        shutil.copy2(REPO_ROOT / "scripts/review_providers.py", providers)
        # CLI 製品を解除した Claude 単独状態なら XDG_CONFIG_HOME 障害でもリンク導入自体は成功する
        self.assertEqual(self.run_linker("--unlink", "--codex", overrides=path_override).returncode, 0)
        blocked_xdg = self.base / "blocked-xdg-file"
        blocked_xdg.write_text("not a directory\n", encoding="utf-8")
        res_auto_fail = self.run_linker("--claude", overrides={**path_override, "XDG_CONFIG_HOME": str(blocked_xdg)})
        self.assertEqual(res_auto_fail.returncode, 0, res_auto_fail.stderr)
        self.assertIn("警告: claude-code のレビュー担当を自動設定できませんでした", res_auto_fail.stderr)

        # 4) 既存設定ファイルがある場合は上書きせず、未作成の製品のみ自動設定する
        #    （全製品未作成からの --all では各外部 CLI 照会が 1 回ずつになる）
        cli_counts = self.base / "cli-probe-counts.log"
        write_executable(
            fake_bin / "claude",
            f'#!/bin/sh\nif [ "$1" = auth ] && [ "$2" = status ]; then printf "claude\\n" >> "{cli_counts}"; exit 0; fi\nexit 1\n',
        )
        write_executable(
            fake_bin / "codex",
            f'#!/bin/sh\nif [ "$1" = login ] && [ "$2" = status ]; then printf "codex\\n" >> "{cli_counts}"; exit 0; fi\nexit 1\n',
        )
        write_executable(
            fake_bin / "agy",
            f'#!/bin/sh\nif [ "$1" = models ]; then printf "agy\\n" >> "{cli_counts}"; printf "gemini-4-neon-high\\n"; exit 0; fi\nexit 1\n',
        )
        # 既設の claude-code 設定を手動構成へ書き換え、再リンクで上書きされないことを確認
        claude_cfg = self.home / ".config/agent-skills/reviews/claude-code.json"
        claude_cfg.write_text(json.dumps({"version": 1, "plan": ["opus"], "changes": ["opus"]}), encoding="utf-8")
        res_env_polluted = self.run_linker("--claude", overrides={**path_override, "AGENT_SKILLS_PRODUCT": "codex"})
        self.assertEqual(res_env_polluted.returncode, 0, res_env_polluted.stderr)
        self.assertIn("[reviews] claude-code", res_env_polluted.stdout)
        self.assertEqual(json.loads(claude_cfg.read_text(encoding="utf-8"))["plan"], ["opus"])
        self.assertFalse(cli_counts.exists(), "既存設定がある製品の再リンクでは外部 CLI プローブを行わない")

        # 全製品の設定を削除した状態で --all を実行すると、各外部 CLI 照会が 1 回ずつに集約される
        for prod in ("claude-code", "codex", "antigravity"):
            (self.home / f".config/agent-skills/reviews/{prod}.json").unlink(missing_ok=True)
        (self.home / ".cache/agent-skills/agy-models.json").unlink(missing_ok=True)
        res_all = self.run_linker("--all", overrides=path_override)
        self.assertEqual(res_all.returncode, 0, res_all.stderr)
        self.assertIn("[reviews] claude-code", res_all.stdout)
        self.assertIn("[reviews] codex", res_all.stdout)
        self.assertIn("[reviews] antigravity", res_all.stdout)
        self.assertTrue((self.home / ".config/agent-skills/reviews/antigravity.json").is_file())
        logged = cli_counts.read_text(encoding="utf-8").splitlines()
        self.assertEqual(logged.count("claude"), 1)
        self.assertEqual(logged.count("codex"), 1)
        self.assertEqual(logged.count("agy"), 1)

    def test_missing_cli_manifest_stops_cli_product_linking(self) -> None:
        manifest = self.root / "scripts/cli_manifest.py"
        backup = manifest.read_bytes()
        manifest.unlink()
        try:
            blocked = self.run_linker("--codex")
            self.assertNotEqual(blocked.returncode, 0)
            self.assertIn("scripts/cli_manifest.py", blocked.stderr)
            self.assertFalse((self.codex_home / "skills").exists())
            self.assertFalse((self.home / ".local/bin/agent-skills").exists())

            # 非 CLI 製品（claude-code）のリンクは影響を受けない
            claude_ok = self.run_linker("--claude")
            self.assertEqual(claude_ok.returncode, 0, claude_ok.stderr)
            self.link_is(
                self.claude_config / "skills/review-code-changes",
                self.root / "dist/claude-code/skills/review-code-changes",
            )
        finally:
            manifest.write_bytes(backup)

    def test_codex_agents_copy_migration_update_protection_and_cleanup(self) -> None:
        src = self.root / "dist/codex/agents/luna-explorer.toml"
        dest_dir = self.codex_home / "agents"
        dest = dest_dir / "luna-explorer.toml"
        dest_dir.mkdir(parents=True, exist_ok=True)

        # 1. 旧自管理 symlink からの自動移行で dist 側を書き換えず実ファイル化し、注記と relinked を出力する
        original_src_bytes = src.read_bytes()
        dest.symlink_to(src)
        migrated = self.run_linker("--codex")
        self.assertEqual(migrated.returncode, 0, migrated.stderr)
        self.managed_copy_is(dest, src, "luna-explorer.toml")
        self.assertEqual(src.read_bytes(), original_src_bytes)
        self.assertIn("relinked  luna-explorer.toml", migrated.stdout)
        self.assertIn("注: codex のサブエージェント定義を実ファイルへ移行しました", migrated.stderr)

        # 2. 再実行時は冪等（linked）でファイル内容も更新されない
        mtime_before = dest.stat().st_mtime_ns
        second = self.run_linker("--codex")
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("linked  luna-explorer.toml", second.stdout.splitlines())
        self.assertEqual(dest.stat().st_mtime_ns, mtime_before)

        # 3. 配布元更新時に未編集（intact）コピーが relinked で最新化される
        src.write_text('name = "luna-explorer"\nmodel = "gpt-6-luna"\n', encoding="utf-8")
        updated = self.run_linker("--codex")
        self.assertEqual(updated.returncode, 0, updated.stderr)
        self.assertIn("relinked  luna-explorer.toml", updated.stdout)
        self.managed_copy_is(dest, src, "luna-explorer.toml")

        # 4. 管理コピーを別名複製したファイルは配布終了掃除や --unlink で削除されない
        duplicated = dest_dir / "my-explorer.toml"
        duplicated.write_bytes(dest.read_bytes())

        # 5. 手動編集（edited）ファイルは通常同期・--unlink でも保持され、--backup-replace 時のみ退避置換される
        edited_bytes = dest.read_bytes() + b"# user edit\n"
        dest.write_bytes(edited_bytes)
        skipped = self.run_linker("--codex")
        self.assertEqual(skipped.returncode, 0, skipped.stderr)
        self.assertIn("skip luna-explorer.toml: 手動編集されたファイルを保持します", skipped.stderr)
        self.assertEqual(dest.read_bytes(), edited_bytes)

        unlinked_with_edit = self.run_linker("--unlink", "--codex")
        self.assertEqual(unlinked_with_edit.returncode, 0, unlinked_with_edit.stderr)
        self.assertIn("skip luna-explorer.toml: 手動編集されたファイルを保持します", unlinked_with_edit.stderr)
        self.assertEqual(dest.read_bytes(), edited_bytes)
        self.assertTrue(duplicated.is_file())
        # スキルリンク解除済みのため、編集済みエージェントが残っても CLI は解除される
        self.assertFalse((self.home / ".local/bin/agent-skills").exists())
        self.assertFalse((self.home / ".config/agent-skills/cli.json").exists())

        replaced = self.run_linker("--codex", "--backup-replace")
        self.assertEqual(replaced.returncode, 0, replaced.stderr)
        self.managed_copy_is(dest, src, "luna-explorer.toml")
        backups = list((self.home / ".local/state/agent-skills/backup").rglob("luna-explorer.toml"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), edited_bytes)

        # 6. 配布終了時に未編集（intact）の管理コピーだけが削除され、編集済み・別名複製は残る
        retired_src = self.root / "dist/codex/agents/retired-agent.toml"
        retired_edited_src = self.root / "dist/codex/agents/retired-edited.toml"
        retired_src.write_text('name = "retired-agent"\n', encoding="utf-8")
        retired_edited_src.write_text('name = "retired-edited"\n', encoding="utf-8")
        self.file_list("codex", [
            "skills/list-github-todos/SKILL.md",
            "skills/suggest-next-step/SKILL.md",
            "agents/luna-explorer.toml",
            "agents/retired-agent.toml",
            "agents/retired-edited.toml",
        ])
        add_retired = self.run_linker("--codex")
        self.assertEqual(add_retired.returncode, 0, add_retired.stderr)
        retired_dest = dest_dir / "retired-agent.toml"
        retired_edited_dest = dest_dir / "retired-edited.toml"
        self.managed_copy_is(retired_dest, retired_src, "retired-agent.toml")
        self.managed_copy_is(retired_edited_dest, retired_edited_src, "retired-edited.toml")
        retired_edited_bytes = retired_edited_dest.read_bytes() + b"# keep retired edit\n"
        retired_edited_dest.write_bytes(retired_edited_bytes)

        retired_src.unlink()
        retired_edited_src.unlink()
        self.file_list("codex", [
            "skills/list-github-todos/SKILL.md",
            "skills/suggest-next-step/SKILL.md",
            "agents/luna-explorer.toml",
        ])
        cleaned = self.run_linker("--codex")
        self.assertEqual(cleaned.returncode, 0, cleaned.stderr)
        self.assertIn("removed retired-agent.toml（配布終了）", cleaned.stdout)
        self.assertIn("skip retired-edited.toml: 配布終了しましたが手動編集されているため保持します", cleaned.stderr)
        self.assertFalse(retired_dest.exists())
        self.assertEqual(retired_edited_dest.read_bytes(), retired_edited_bytes)
        self.assertTrue(duplicated.is_file())

        # 7. ヘッダーなしの既存実ファイル（本文が dist と完全一致でも）は未管理として skip される
        dest.write_bytes(src.read_bytes())
        unmanaged_res = self.run_linker("--codex")
        self.assertEqual(unmanaged_res.returncode, 0, unmanaged_res.stderr)
        self.assertIn("skip luna-explorer.toml: 同名のファイルまたはディレクトリを保持します", unmanaged_res.stderr)
        self.assertEqual(dest.read_bytes(), src.read_bytes())

        # 8. 管理外 symlink は通常時 skip され、--backup-replace 時のみ退避置換される
        foreign_target = self.write("personal/agents/luna-explorer.toml", "personal\n")
        dest.unlink()
        dest.symlink_to(foreign_target)
        foreign_skip = self.run_linker("--codex")
        self.assertEqual(foreign_skip.returncode, 0, foreign_skip.stderr)
        self.assertIn("skip luna-explorer.toml: 別の場所へのリンクを保持します", foreign_skip.stderr)
        self.link_is(dest, foreign_target)
        foreign_replace = self.run_linker("--codex", "--backup-replace")
        self.assertEqual(foreign_replace.returncode, 0, foreign_replace.stderr)
        self.managed_copy_is(dest, src, "luna-explorer.toml")

    def test_codex_agents_copy_rejects_same_physical_dir_as_dist(self) -> None:
        # CODEX_HOME/agents が dist/codex/agents 自身を指す場合は変更前に停止し、他製品も変更しない
        self.codex_home.mkdir(parents=True, exist_ok=True)
        (self.codex_home / "agents").symlink_to(self.root / "dist/codex/agents")
        original = (self.root / "dist/codex/agents/luna-explorer.toml").read_bytes()
        blocked = self.run_linker("--claude", "--codex", "--backup-replace")
        self.assertNotEqual(blocked.returncode, 0)
        self.assertIn("同じディレクトリ", blocked.stderr)
        self.assertFalse(self.claude_config.exists())
        self.assertEqual((self.root / "dist/codex/agents/luna-explorer.toml").read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
