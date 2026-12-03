"""target ID lookup、切れたリンクの保護、更新 wrapper の alias 解決を確認する。"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class PreflightTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="preflight-test-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.repo = self.base / "repository with spaces"
        self.repo.mkdir()
        self.home = self.base / "home"
        self.home.mkdir()
        self.claude_config = self.base / "claude config"
        self.codex_home = self.base / "codex home"
        self.fake_bin = self.base / "fake bin"
        self.fake_bin.mkdir()
        self.update_capture = self.base / "update args"

        self.write(".agent-skills-root", "agent-skills distribution root\n")
        self.copy_file(ROOT / "scripts/repo-root.sh", "scripts/repo-root.sh")
        self.copy_file(ROOT / "scripts/dist-common.sh", "scripts/dist-common.sh")
        self.write("scripts/link-skills.sh", "#!/usr/bin/env bash\nexit 0\n")
        self.write("scripts/update-skills.sh", "#!/usr/bin/env bash\nprintf '%s\\n' \"$@\" > \"$UPDATE_ARGS_FILE\"\n")
        self.write(
            "dist/targets.tsv",
            "claude-code\tclaude-runtime\tCLAUDE_CONFIG_DIR\t.claude\tskills\tCLAUDE_CONFIG_DIR\t.claude\tagents\n"
            "codex\tcodex-runtime\t-\t.agents\tskills\tCODEX_HOME\t.codex\tagents\n",
        )
        self._install_target("claude-code")
        self._install_target("codex")
        self._install_command_stubs()
        self._commit_fixture()

    def write(self, relative: str, content: str) -> Path:
        path = self.repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def copy_file(self, source: Path, relative: str) -> Path:
        path = self.repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, path)
        return path

    def _install_target(self, target: str) -> None:
        file_rows = []
        for name in ("plain", "skills-preflight", "skills-update"):
            self.write(f"dist/{target}/skills/{name}/SKILL.md", f"# {name}\n")
            file_rows.append(f"skills/{name}/SKILL.md")
        self.write(f"dist/{target}/agents/checker.md", "agent definition\n")
        file_rows.append("agents/checker.md")

        preflight_scripts = self.repo / f"dist/{target}/skills/skills-preflight/scripts"
        preflight_scripts.mkdir(parents=True, exist_ok=True)
        native_check = ROOT / "targets" / target / "skills/skills-preflight/scripts/check.sh"
        shutil.copy2(native_check, preflight_scripts / "check.sh")
        for name in ("repo-root.sh", "dist-common.sh"):
            shutil.copy2(ROOT / "scripts" / name, preflight_scripts / name)
            file_rows.append(f"skills/skills-preflight/scripts/{name}")
        file_rows.append("skills/skills-preflight/scripts/check.sh")

        update_scripts = self.repo / f"dist/{target}/skills/skills-update/scripts"
        update_scripts.mkdir(parents=True, exist_ok=True)
        native_update = ROOT / "targets" / target / "skills/skills-update/scripts/update.sh"
        shutil.copy2(native_update, update_scripts / "update.sh")
        for name in ("repo-root.sh", "dist-common.sh"):
            shutil.copy2(ROOT / "scripts" / name, update_scripts / name)
            file_rows.append(f"skills/skills-update/scripts/{name}")
        file_rows.append("skills/skills-update/scripts/update.sh")

        self.write(f"dist/{target}/files.txt", "\n".join(file_rows) + "\n")

        skills_base = self._skills_destination(target)
        skills_base.mkdir(parents=True, exist_ok=True)
        for name in ("plain", "skills-preflight", "skills-update"):
            (skills_base / name).symlink_to(self.repo / f"dist/{target}/skills/{name}")
        agents_base = self._agents_destination(target)
        agents_base.mkdir(parents=True, exist_ok=True)
        (agents_base / "checker.md").symlink_to(self.repo / f"dist/{target}/agents/checker.md")

    def _skills_destination(self, target: str) -> Path:
        if target == "claude-code":
            return self.claude_config / "skills"
        return self.home / ".agents/skills"

    def _agents_destination(self, target: str) -> Path:
        if target == "claude-code":
            return self.claude_config / "agents"
        return self.codex_home / ".codex/agents"

    def _install_command_stubs(self) -> None:
        stubs = {
            "jq": '#!/bin/sh\necho "jq test"\n',
            "codex": '#!/bin/sh\nif [ "$1" = login ]; then exit 1; fi\necho "codex test"\n',
            "perl": '#!/bin/sh\necho "perl test"\n',
            "gh": '#!/bin/sh\nif [ "$1" = auth ]; then exit 1; fi\necho "gh test"\n',
            "brew": '#!/bin/sh\necho "brew test"\n',
        }
        for name, content in stubs.items():
            path = self.fake_bin / name
            path.write_text(content, encoding="utf-8")
            path.chmod(0o755)

    def _commit_fixture(self) -> None:
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "user.name", "Preflight tests"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "user.email", "preflight-tests@example.invalid"], cwd=self.repo, check=True)
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-qm", "fixture"], cwd=self.repo, check=True)

    def env(self) -> dict[str, str]:
        env = os.environ.copy()
        env.update({
            "HOME": str(self.home),
            "CLAUDE_CONFIG_DIR": str(self.claude_config),
            "CODEX_HOME": str(self.codex_home),
            "UPDATE_ARGS_FILE": str(self.update_capture),
            "PATH": str(self.fake_bin) + os.pathsep + os.environ.get("PATH", ""),
        })
        return env

    def check(self, target: str) -> str:
        script = self.repo / f"dist/{target}/skills/skills-preflight/scripts/check.sh"
        result = subprocess.run(
            ["bash", str(script)],
            check=False,
            capture_output=True,
            text=True,
            errors="replace",
            env=self.env(),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_unknown_broken_claude_links_are_conflicts_not_auto_fix_candidates(self) -> None:
        skill_link = self._skills_destination("claude-code") / "plain"
        agent_link = self._agents_destination("claude-code") / "checker.md"
        skill_link.unlink()
        agent_link.unlink()
        skill_link.symlink_to("/unknown/removed/skill")
        agent_link.symlink_to("/unknown/removed/agent")

        output = self.check("claude-code")

        self.assertIn("内容とリンク先を確認する", output)
        self.assertNotIn("Claude が実行できるコマンド", output)
        self.assertEqual(os.readlink(skill_link), "/unknown/removed/skill")
        self.assertEqual(os.readlink(agent_link), "/unknown/removed/agent")

    def test_known_broken_claude_legacy_link_remains_an_auto_fix_candidate(self) -> None:
        skill_link = self._skills_destination("claude-code") / "skills-preflight"
        legacy_target = (self.repo / "claude/skills/skills-preflight").resolve()
        skill_link.unlink()
        skill_link.symlink_to(legacy_target)

        output = self.check("claude-code")

        self.assertIn("Claude が実行できるコマンド", output)
        self.assertIn("link-skills.sh --claude-runtime", output)
        self.assertEqual(os.readlink(skill_link), str(legacy_target))

    def test_native_preflight_lookup_uses_target_ids_not_aliases(self) -> None:
        self.assertIn("plain", self.check("claude-code"))
        codex_output = self.check("codex")
        self.assertNotIn("Codex の導入先設定がありません", codex_output)
        self.assertIn("dist/codex/skills", codex_output)

    def test_update_does_not_execute_a_replaced_preflight(self) -> None:
        self.copy_file(ROOT / "scripts/update-skills.sh", "scripts/update-skills.sh")
        checker = self.repo / "dist/codex/skills/skills-preflight/scripts/check.sh"
        checker.unlink()
        other = self.write("other-check.sh", "echo external-check-executed\n")
        checker.symlink_to(other)
        result = subprocess.run(["bash", "scripts/update-skills.sh", "--codex-runtime"],
                                cwd=self.repo, env=self.env(), capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("external-check-executed", result.stdout)
        self.assertIn("導入確認のファイルを確認", result.stdout + result.stderr)

    def test_stable_codex_command_rejects_a_symlinked_checker(self):
        self.copy_file(ROOT / "codex/check-skills.sh", "codex/check-skills.sh")
        checker = self.repo / "dist/codex/skills/skills-preflight/scripts/check.sh"
        checker.unlink()
        other = self.write("other-check.sh", "echo external-check-executed\\n")
        checker.symlink_to(other)
        result = subprocess.run(["bash", "codex/check-skills.sh"], cwd=self.repo, env=self.env(),
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("external-check-executed", result.stdout)

    def test_update_wrappers_resolve_aliases_from_target_ids(self) -> None:
        for target, alias in (("claude-code", "claude-runtime"), ("codex", "codex-runtime")):
            with self.subTest(target=target):
                script = self.repo / f"dist/{target}/skills/skills-update/scripts/update.sh"
                result = subprocess.run(
                    ["bash", str(script)],
                    check=False,
                    capture_output=True,
                    text=True,
                    env=self.env(),
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.update_capture.read_text(encoding="utf-8").strip(), f"--{alias}")


if __name__ == "__main__":
    unittest.main()
