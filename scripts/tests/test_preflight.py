"""target ID lookup、切れたリンクの保護、更新 wrapper の alias 解決を確認する。"""
from __future__ import annotations

import ast
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

from _helpers import REPO_ROOT as ROOT, init_git_repo, load_script_module, write_executable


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
        self.agy_args_capture = self.base / "agy args"

        self.write(".agent-skills-root", "agent-skills distribution root\n")
        self.copy_file(ROOT / "scripts/repo-root.sh", "scripts/repo-root.sh")
        self.copy_file(ROOT / "scripts/dist-common.sh", "scripts/dist-common.sh")
        self.write("scripts/link-skills.sh", "#!/usr/bin/env bash\nexit 0\n")
        self.write("scripts/update-skills.sh", "#!/usr/bin/env bash\nprintf '%s\\n' \"$@\" > \"$UPDATE_ARGS_FILE\"\n")
        self.write(
            "dist/targets.tsv",
            "claude-code\tclaude-runtime\tCLAUDE_CONFIG_DIR\t.claude\tskills\tCLAUDE_CONFIG_DIR\t.claude\tagents\tCLAUDE_CONFIG_DIR\t.claude\trules\tlink\n"
            "codex\tcodex-runtime\t-\t.agents\tskills\tCODEX_HOME\t.codex\tagents\tCODEX_HOME\t.codex\tAGENTS.md\tmarker\n"
            "antigravity\tantigravity\t-\t.gemini\tconfig/skills\t-\t.gemini\tconfig/agents\t-\t.gemini\tconfig/rules\tlink\n",
        )
        self.write("dist/cli-targets.txt", "antigravity\ncodex\n")
        self._install_target("claude-code")
        self._install_target("codex")
        self._install_target("antigravity")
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
        for name in ("plain", "check-skills", "update-skills"):
            if target == "antigravity":
                invocation = "auto" if name == "plain" else "manual"
                manual = "disable-model-invocation: true\n" if invocation == "manual" else ""
                body = f"---\nname: {name}\ndescription: test skill\n{manual}---\n# {name}\n"
            else:
                body = f"# {name}\n"
            self.write(f"dist/{target}/skills/{name}/SKILL.md", body)
            file_rows.append(f"skills/{name}/SKILL.md")
        self.write(f"dist/{target}/agents/checker.md", "agent definition\n")
        file_rows.append("agents/checker.md")
        self.write(f"dist/{target}/rules/agent-skills.md", "# test rules v1\n")
        file_rows.append("rules/agent-skills.md")

        preflight_scripts = self.repo / f"dist/{target}/skills/check-skills/scripts"
        preflight_scripts.mkdir(parents=True, exist_ok=True)
        published = ROOT / "dist" / target / "skills/check-skills/scripts"
        for script in published.iterdir():
            if script.is_file():
                shutil.copy2(script, preflight_scripts / script.name)
                file_rows.append(f"skills/check-skills/scripts/{script.name}")

        update_scripts = self.repo / f"dist/{target}/skills/update-skills/scripts"
        update_scripts.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / "skills/update-skills/scripts/update.sh", update_scripts / "update.sh")
        for name in ("repo-root.sh", "dist-common.sh"):
            shutil.copy2(ROOT / "scripts" / name, update_scripts / name)
            file_rows.append(f"skills/update-skills/scripts/{name}")
        file_rows.append("skills/update-skills/scripts/update.sh")

        self.write(f"dist/{target}/files.txt", "\n".join(file_rows) + "\n")

        skills_base = self._skills_destination(target)
        skills_base.mkdir(parents=True, exist_ok=True)
        for name in ("plain", "check-skills", "update-skills"):
            (skills_base / name).symlink_to(self.repo / f"dist/{target}/skills/{name}")
        agents_base = self._agents_destination(target)
        agents_base.mkdir(parents=True, exist_ok=True)
        (agents_base / "checker.md").symlink_to(self.repo / f"dist/{target}/agents/checker.md")
        rules_dest = self._rules_destination(target)
        rules_dest.parent.mkdir(parents=True, exist_ok=True)
        rules_dest.symlink_to(self.repo / f"dist/{target}/rules/agent-skills.md")

    def _skills_destination(self, target: str) -> Path:
        if target == "claude-code":
            return self.claude_config / "skills"
        if target == "antigravity":
            return self.home / ".gemini/config/skills"
        return self.home / ".agents/skills"

    def _agents_destination(self, target: str) -> Path:
        if target == "claude-code":
            return self.claude_config / "agents"
        if target == "antigravity":
            return self.home / ".gemini/config/agents"
        return self.codex_home / ".codex/agents"

    def _rules_destination(self, target: str) -> Path:
        if target == "claude-code":
            return self.claude_config / "rules/agent-skills.md"
        if target == "antigravity":
            return self.home / ".gemini/config/rules/agent-skills.md"
        return self.codex_home / "AGENTS.md"

    def _install_command_stubs(self) -> None:
        stubs = {
            "claude": '#!/bin/sh\n[ "$1" = auth ] && [ "$2" = status ]\n',
            "jq": '#!/bin/sh\necho "jq test"\n',
            "codex": '#!/bin/sh\nif [ "$1" = login ]; then exit 1; fi\necho "codex test"\n',
            "perl": '#!/bin/sh\necho "perl test"\n',
            "gh": '#!/bin/sh\nif [ "$1" = auth ]; then exit 1; fi\necho "gh test"\n',
            "brew": '#!/bin/sh\necho "brew test"\n',
            "agy": '#!/bin/sh\nif [ "$1" = --version ]; then printf "%s\\n" "agy ${AGY_VERSION:-1.5.24}"; elif [ "$1" = models ]; then if [ -n "$AGY_MODELS_COUNT_FILE" ]; then printf "1\\n" >> "$AGY_MODELS_COUNT_FILE"; fi; if [ "$AGY_MODELS_FAIL" = 1 ]; then echo "agy not logged in" >&2; exit 1; fi; printf "Hydrogen 1\\nHydrogen 2\\ngemini-4-carbon-low\\ngemini-4-carbon-medium\\ngemini-4-carbon-high\\ngemini-4-hydrogen-low\\ngemini-4-hydrogen-medium\\ngemini-4-hydrogen-high\\ngemini-4-hydrogen-xhigh\\ngemini-4-neon-low\\ngemini-4-neon-medium\\ngemini-4-neon-high\\ngemini-4-neon-xhigh\\n"; elif [ "$1" = -p ]; then printf "%s\\n" "$@" > "$AGY_ARGS_FILE"; echo "diagnostic on stderr" >&2; printf "%s\\n" "$AGY_SKILLS_JSON"; else exit 2; fi\n',
        }
        for name, content in stubs.items():
            write_executable(self.fake_bin / name, content)

    def _commit_fixture(self) -> None:
        init_git_repo(self.repo, initial_commit=False)
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-qm", "fixture"], cwd=self.repo, check=True)

    def env(self) -> dict[str, str]:
        env = os.environ.copy()
        env.update({
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "XDG_DATA_HOME": str(self.home / ".local" / "share"),
            "XDG_STATE_HOME": str(self.home / ".local" / "state"),
            "AGENT_SKILLS_BIN_DIR": str(self.home / ".local" / "bin"),
            "CLAUDE_CONFIG_DIR": str(self.claude_config),
            "CODEX_HOME": str(self.codex_home),
            "AGY_SKILLS_JSON": json.dumps({
                "command": {"data": {"skills": [
                    {
                        "name": name,
                        "path": str(self._skills_destination("antigravity") / name / "SKILL.md"),
                        "model_invocable": name == "plain",
                    }
                    for name in ("plain", "check-skills", "update-skills")
                ]}},
            }),
            "AGY_ARGS_FILE": str(self.agy_args_capture),
            "UPDATE_ARGS_FILE": str(self.update_capture),
            "PATH": str(self.fake_bin) + os.pathsep + os.environ.get("PATH", ""),
        })
        return env

    def check(self, target: str, overrides=None) -> str:
        env = self.env()
        env.update(overrides or {})
        if target == "claude-code":
            cmd = ["bash", str(self.repo / f"dist/{target}/skills/check-skills/scripts/check.sh")]
        else:
            cmd = [sys.executable, "-I", "-S", "-B", str(self.repo / f"dist/{target}/skills/check-skills/scripts/check_skills.py")]
        result = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            errors="replace",
            env=env,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def _sync_source_preflight_scripts(self, target: str) -> None:
        dest = self.repo / f"dist/{target}/skills/check-skills/scripts"
        shutil.copy2(ROOT / "scripts/check_skills.py", dest / "check_skills.py")
        shutil.copy2(ROOT / "scripts/dist_catalog.py", dest / "dist_catalog.py")
        if target == "claude-code":
            shutil.copy2(ROOT / "scripts/omni_review.py", dest / "omni_review.py")
            shutil.copy2(
                ROOT / "targets/claude-code/skills/check-skills/scripts/check.sh",
                dest / "check.sh",
            )
        subprocess.run(["git", "add", f"dist/{target}/skills/check-skills/scripts"], cwd=self.repo, check=True)
        if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=self.repo).returncode != 0:
            subprocess.run(["git", "commit", "-qm", f"sync source scripts for {target}"], cwd=self.repo, check=True)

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

    def test_only_missing_claude_link_is_an_auto_fix_candidate(self) -> None:
        skill_link = self._skills_destination("claude-code") / "check-skills"
        skill_link.unlink()
        agent_link = self._agents_destination("claude-code") / "checker.md"
        agent_link.unlink()
        agent_link.symlink_to("/unknown/removed/agent")

        output = self.check("claude-code")

        self.assertIn("Claude が実行できるコマンド", output)
        self.assertIn("未作成のリンクは", output)
        self.assertIn("内容とリンク先を確認する", output)
        self.assertIn("link-skills.sh --claude-runtime", output)
        self.assertFalse(skill_link.is_symlink())
        self.assertEqual(os.readlink(agent_link), "/unknown/removed/agent")

    def test_native_preflight_lookup_uses_target_ids_not_aliases(self) -> None:
        self.assertIn("plain", self.check("claude-code"))
        codex_output = self.check("codex")
        self.assertNotIn("Codex の導入先設定がありません", codex_output)
        self.assertIn("dist/codex/skills", codex_output)

    def test_antigravity_preflight_checks_models_adopted_paths_and_invocation_mode(self) -> None:
        models_count_file = self.agy_args_capture.parent / "agy-models-count.txt"
        output = self.check("antigravity", {"AGY_MODELS_COUNT_FILE": str(models_count_file)})
        self.assertIn("Hydrogen 1", output)
        self.assertIn("| plain | ✅ 配布先へリンク済み | ✅ 採用元・呼び出し区分が一致 |", output)
        self.assertIn("| checker.md | ✅ 配布先へリンク済み |", output)
        self.assertIn("採用元・呼び出し区分が一致", output)
        self.assertIn("実行権限・実行環境・本体 workflow の動作は未確認", output)
        self.assertIn("neon (agy, gemini-4-neon): モデル一覧に掲載（対応: low/medium/high/xhigh）", output)
        self.assertNotIn("diagnostic on stderr", output)
        self.assertIn('{"disableSlashCommands":false}', self.agy_args_capture.read_text(encoding="utf-8"))
        # check_skills.py の 1 回実行で agy models の呼び出しは 1 回のみ
        self.assertEqual(len(models_count_file.read_text(encoding="utf-8").splitlines()), 1)

        # agy models 失敗時も再実行せずエラーを診断結果へ引き継ぐ
        fail_count_file = self.agy_args_capture.parent / "agy-models-fail-count.txt"
        fail_output = self.check("antigravity", {"AGY_MODELS_COUNT_FILE": str(fail_count_file), "AGY_MODELS_FAIL": "1"})
        self.assertEqual(len(fail_count_file.read_text(encoding="utf-8").splitlines()), 1)
        self.assertIn("モデル一覧を確認できませんでした", fail_output)
        self.assertIn("agy models が失敗しました (exit=1)", fail_output)

    def test_preflight_reads_saved_reviewers_for_each_product(self) -> None:
        config_dir = self.home / ".config/agent-skills/reviews"
        config_dir.mkdir(parents=True)
        for product in ("claude-code", "codex", "antigravity"):
            with self.subTest(product=product):
                (config_dir / f"{product}.json").write_text(json.dumps({
                    "version": 1,
                    "plan": ["neon", "opus", "sol"],
                    "changes": ["neon", "opus", "sol"],
                }))
                output = self.check(product)
                lowered = output.lower()
                for name in ("neon", "opus", "sol"):
                    self.assertIn(name, lowered)
                self.assertNotIn("fable", lowered)
                self.assertIn("対応: low/medium/high/xhigh", output)
                if product == "claude-code":
                    self.assertIn("opus (agent, claude-opus-5-5): Claude Code の Agent 一覧で opus-reviewer を確認", output)
                elif product == "antigravity":
                    self.assertIn("opus (claude, claude-opus-5-5): ログイン済み", output)
                elif product == "codex":
                    self.assertIn("sol (agent, gpt-6.2-sol): Codex のサブエージェント一覧で sol-reviewer を確認", output)
                    self.assertIn("opus (claude, claude-opus-5-5): ログイン済み", output)

    def test_antigravity_skills_query_is_skipped_before_cli_1514(self) -> None:
        output = self.check("antigravity", {"AGY_VERSION": "1.5.13"})
        self.assertIn("1.5.14 以降", output)
        self.assertFalse(self.agy_args_capture.exists())

    def test_antigravity_preflight_reports_a_same_name_source_conflict(self) -> None:
        skill_link = self._skills_destination("antigravity") / "plain"
        skill_link.unlink()
        conflict = self.write("personal/skills/plain/SKILL.md", "personal skill\n").parent
        skill_link.symlink_to(conflict)

        output = self.check("antigravity")

        self.assertIn("⚠️ 同名競合", output)
        self.assertIn(str(conflict.resolve()), output)

    def test_update_does_not_execute_a_replaced_preflight(self) -> None:
        self.copy_file(ROOT / "scripts/update-skills.sh", "scripts/update-skills.sh")
        checker = self.repo / "dist/codex/skills/check-skills/scripts/check_skills.py"
        checker.unlink()
        other = self.write("other-check.py", "print('external-check-executed')\n")
        checker.symlink_to(other)
        result = subprocess.run(["bash", "scripts/update-skills.sh", "--codex-runtime"],
                                cwd=self.repo, env=self.env(), capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("external-check-executed", result.stdout)
        self.assertIn("導入確認のファイルを確認", result.stdout + result.stderr)

    def test_update_wrappers_resolve_aliases_from_target_ids(self) -> None:
        for target, alias in (("claude-code", "claude-runtime"), ("codex", "codex-runtime"),
                              ("antigravity", "antigravity")):
            with self.subTest(target=target):
                script = self.repo / f"dist/{target}/skills/update-skills/scripts/update.sh"
                result = subprocess.run(
                    ["bash", str(script)],
                    check=False,
                    capture_output=True,
                    text=True,
                    env=self.env(),
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.update_capture.read_text(encoding="utf-8").strip(), f"--{alias}")

    def test_claude_preflight_classifies_review_skills_without_matching_review_config(self) -> None:
        extra = ("review-plan", "review-changes", "refactor-codebase", "configure-reviews")
        skills_base = self._skills_destination("claude-code")
        manifest = self.repo / "dist/claude-code/files.txt"
        rows = manifest.read_text(encoding="utf-8").splitlines()
        for name in extra:
            self.write(f"dist/claude-code/skills/{name}/SKILL.md", f"# {name}\n")
            rows.append(f"skills/{name}/SKILL.md")
            (skills_base / name).symlink_to(self.repo / f"dist/claude-code/skills/{name}")
        manifest.write_text("\n".join(rows) + "\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-qm", "add review skills"], cwd=self.repo, check=True)

        config_path = self.home / ".config/agent-skills/reviews/claude-code.json"
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(
            json.dumps({"version": 1, "plan": ["neon"], "changes": ["neon"]}),
            encoding="utf-8",
        )

        output = self.check("claude-code")
        ready_line = next(line for line in output.splitlines() if line.startswith("- 確認した前提を満たす:"))
        cond_line = next(line for line in output.splitlines() if line.startswith("- 条件付き:"))
        self.assertIn("configure-reviews", ready_line)
        self.assertNotIn("configure-reviews", cond_line)
        for name in ("review-plan", "review-changes", "refactor-codebase"):
            self.assertIn(name, cond_line)

        # plan のみに sol（Codex CLI 未ログイン）を選んだ場合は review-plan / refactor-codebase のみ codex-login 不足になる
        config_path.write_text(
            json.dumps({"version": 1, "plan": ["opus", "sol"], "changes": ["opus"]}),
            encoding="utf-8",
        )
        plan_sol_output = self.check("claude-code")
        plan_sol_ready = next(line for line in plan_sol_output.splitlines() if line.startswith("- 確認した前提を満たす:"))
        plan_sol_blocked = next(line for line in plan_sol_output.splitlines() if line.startswith("- 不足あり:"))
        self.assertIn("review-changes", plan_sol_ready)
        for name in ("review-plan", "refactor-codebase"):
            self.assertIn(f"{name}（codex-login）", plan_sol_blocked)

        # changes のみに sol（Codex CLI 未ログイン）を選んだ場合は review-changes / refactor-codebase が codex-login 不足になる
        config_path.write_text(
            json.dumps({"version": 1, "plan": ["opus"], "changes": ["opus", "sol"]}),
            encoding="utf-8",
        )
        sol_output = self.check("claude-code")
        sol_ready = next(line for line in sol_output.splitlines() if line.startswith("- 確認した前提を満たす:"))
        sol_blocked = next(line for line in sol_output.splitlines() if line.startswith("- 不足あり:"))
        self.assertIn("review-plan", sol_ready)
        for name in ("review-changes", "refactor-codebase"):
            self.assertIn(f"{name}（codex-login）", sol_blocked)

        config_path.write_text("{broken json", encoding="utf-8")
        broken_output = self.check("claude-code")
        broken_ready = next(line for line in broken_output.splitlines() if line.startswith("- 確認した前提を満たす:"))
        broken_blocked = next(line for line in broken_output.splitlines() if line.startswith("- 不足あり:"))
        self.assertIn("configure-reviews", broken_ready)
        self.assertNotIn("configure-reviews", broken_blocked)
        for name in ("review-plan", "review-changes", "refactor-codebase"):
            self.assertIn(f"{name}（review-settings）", broken_blocked)

    def test_macos_apple_xcrun_git_shim_emits_warning_across_all_products(self) -> None:
        mod = load_script_module("check_skills_xcrun_unit", ROOT / "scripts/check_skills.py")
        helper_cases = (
            ("/usr/bin/git", "Darwin", True),
            ("/opt/homebrew/bin/git", "Darwin", False),
            ("/usr/bin/git", "Linux", False),
            ("", "Darwin", False),
        )
        for git_path, os_name, expected in helper_cases:
            with self.subTest(git_path=git_path, os_name=os_name):
                self.assertEqual(mod.is_apple_xcrun_git(git_path, os_name=os_name), expected)

        if platform.system() != "Darwin" or not os.access("/usr/bin/git", os.X_OK):
            self.skipTest("macOS の /usr/bin/git が存在しない環境のためエンドツーエンド検証をスキップ")

        darwin_bin = self.base / "darwin-bin"
        darwin_bin.mkdir()
        write_executable(darwin_bin / "python3", f"#!/bin/sh\nexec {shlex.quote(sys.executable)} \"$@\"\n")
        shim_path = os.pathsep.join([str(darwin_bin), str(self.fake_bin), "/usr/bin", "/bin", os.environ.get("PATH", "")])

        for product in ("antigravity", "codex", "claude-code"):
            with self.subTest(product=product):
                output = self.check(product, {"PATH": shim_path})
                self.assertIn("Apple xcrun シム", output)
                self.assertIn("brew install git", output)
                self.assertIn("`/usr/bin` より前に配置", output)
                if product == "claude-code":
                    self.assertIn("| ⚠️ | `git` |", output)
                    self.assertNotIn("不足あり:", output)

        # 非 /usr/bin/git（brew_bin/git）が優先される場合は警告を出さない
        real_git = shutil.which("git") or "/usr/bin/git"
        brew_bin = self.base / "brew-bin"
        brew_bin.mkdir()
        write_executable(
            brew_bin / "git",
            f"#!/bin/sh\nif [ \"$1\" = --version ]; then echo 'git version 2.56.1'; else exec {shlex.quote(real_git)} \"$@\"; fi\n",
        )
        brew_path = os.pathsep.join([str(darwin_bin), str(brew_bin), str(self.fake_bin), os.environ.get("PATH", "")])
        for product in ("antigravity", "codex", "claude-code"):
            with self.subTest(non_shim_product=product):
                output = self.check(product, {"PATH": brew_path})
                self.assertNotIn("Apple xcrun シム", output)

    def test_rules_diagnostics_across_codex_antigravity_and_claude_code(self) -> None:
        # 1. Codex: symlink / 未リンク / マーカー同期済み / 読み取り専用同期済み / 未同期 / 破損 / 別リンク
        codex_rules = self._rules_destination("codex")
        codex_src = self.repo / "dist/codex/rules/agent-skills.md"
        out_linked = self.check("codex")
        self.assertIn("| rules | agent-skills.md | AGENTS.md | ✅ リンク済み |", out_linked)
        self.assertNotIn("| agents | agent-skills.md |", out_linked)

        codex_rules.unlink()
        self.assertIn("| rules | agent-skills.md | AGENTS.md | 未リンク |", self.check("codex"))

        configure_rules = ROOT / "scripts/configure-rules.py"
        codex_rules.write_text("# user rules\n", encoding="utf-8")
        subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(configure_rules), str(codex_src), str(codex_rules)],
            check=True,
        )
        self.assertIn("| rules | agent-skills.md | AGENTS.md | ✅ マーカー同期済み |", self.check("codex"))

        codex_rules.chmod(0o444)
        self.assertIn("| rules | agent-skills.md | AGENTS.md | ✅ マーカー同期済み |", self.check("codex"))
        codex_rules.chmod(0o644)

        codex_rules.write_text("<!-- agent-skills:start -->\n# stale\n<!-- agent-skills:end -->\n", encoding="utf-8")
        self.assertIn("| rules | agent-skills.md | AGENTS.md | ⚠️ ルール未同期（--rules で更新） |", self.check("codex"))

        codex_rules.write_text("<!-- agent-skills:start -->\nbroken\n", encoding="utf-8")
        self.assertIn("| rules | agent-skills.md | AGENTS.md | ⚠️ マーカー不正 |", self.check("codex"))

        other_rule = self.base / "other-codex-rule.md"
        other_rule.write_text("other\n", encoding="utf-8")
        codex_rules.unlink()
        codex_rules.symlink_to(other_rule)
        self.assertIn("| rules | agent-skills.md | AGENTS.md | ⚠️ ルール未同期（--rules で更新） |", self.check("codex"))

        # 2. Antigravity: リンク済み / 未リンク / 別項目衝突
        ag_rules = self._rules_destination("antigravity")
        ag_agent = self._agents_destination("antigravity") / "checker.md"
        out_ag_linked = self.check("antigravity")
        self.assertIn("| agent-skills.md | ✅ 配布先へリンク済み |", out_ag_linked)
        self.assertIn("| checker.md | ✅ 配布先へリンク済み |", out_ag_linked)
        ag_rules.unlink()
        ag_agent.unlink()
        out_ag_missing = self.check("antigravity")
        self.assertIn("| agent-skills.md | 未リンク |", out_ag_missing)
        self.assertIn("| checker.md | 未リンク |", out_ag_missing)
        ag_rules.write_text("conflict\n", encoding="utf-8")
        ag_agent.write_text("conflict\n", encoding="utf-8")
        out_ag_conflict = self.check("antigravity")
        self.assertIn("| agent-skills.md | ⚠️ 同名の項目を確認 |", out_ag_conflict)
        self.assertIn("| checker.md | ⚠️ 同名の項目を確認 |", out_ag_conflict)

        # 3. Claude Code: リンク済み / 未リンク / 別項目衝突
        claude_rules = self._rules_destination("claude-code")
        self.assertIn("すべてリンク済み", self.check("claude-code"))
        claude_rules.unlink()
        out_claude_missing = self.check("claude-code")
        self.assertIn("未リンク: agent-skills.md", out_claude_missing)
        self.assertIn("Claude が実行できるコマンド", out_claude_missing)
        claude_rules.write_text("conflict\n", encoding="utf-8")
        out_claude_conflict = self.check("claude-code")
        self.assertIn("未リンク: agent-skills.md", out_claude_conflict)
        self.assertIn("内容とリンク先を確認する", out_claude_conflict)
        self.assertNotIn("Claude が実行できるコマンド", out_claude_conflict)

    def test_check_skills_targets_tsv_validation_matches_dist_common(self):
        catalog = load_script_module("dist_catalog_mod", ROOT / "scripts/dist_catalog.py")
        check_mod = load_script_module("check_skills_mod", ROOT / "scripts/check_skills.py")
        self.assertEqual(check_mod.load_target_row.__module__, "dist_catalog")
        self.assertEqual(check_mod.resolve_bin_dir.__module__, "dist_catalog")
        self.assertEqual(check_mod.CatalogError.__module__, "dist_catalog")

        valid_line = "codex\tcodex\t-\t.agents\tskills\tCODEX_HOME\t.codex\tagents\tCODEX_HOME\t.codex\tAGENTS.md\tmarker\n"
        cases = [
            ("valid", valid_line, True),
            ("extra_column", valid_line.rstrip("\n") + "\textra\n", False),
            ("bad_env", valid_line.replace("CODEX_HOME", "BAD_VAR", 1), False),
            ("bad_path", valid_line.replace(".agents", "../escape", 1), False),
            ("bad_rules_mode", valid_line.replace("\tmarker", "\tinvalid"), False),
            ("consecutive_tabs", valid_line.replace("\t.agents\t", "\t\t.agents\t"), False),
            ("trailing_tab", valid_line.rstrip("\n") + "\t\n", False),
            ("duplicate_id", valid_line + valid_line.replace("\tcodex\t", "\tcodex2\t", 1), False),
            ("duplicate_alias", valid_line + valid_line.replace("codex\t", "codex2\t", 1), False),
            ("crlf", valid_line.replace("\n", "\r\n"), False),
            ("embedded_cr", "codex\tcodex\t-\t.agents\tskills\tCODEX_HOME\t.codex\tagents\t-\t.cod\rex\tAGENTS.md\t-\n", False),
            ("empty", "", False),
        ]
        for label, content, expect_ok in cases:
            with self.subTest(case=label):
                tsv = self.base / f"targets-{label}.tsv"
                tsv.write_text(content, encoding="utf-8")
                err_buf = io.StringIO()
                with redirect_stderr(err_buf):
                    try:
                        py_ok = catalog.load_target_row(tsv, "codex") is not None
                    except catalog.CatalogError:
                        py_ok = False
                self.assertEqual(err_buf.getvalue(), "")
                sh_res = subprocess.run(
                    [
                        "bash",
                        "-c",
                        f'source "{ROOT}/scripts/dist-common.sh" && dist_find_target_id "$1" codex',
                        "_",
                        str(tsv),
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                sh_ok = sh_res.returncode == 0
                self.assertEqual(py_ok, expect_ok, f"Python mismatch for {label}")
                self.assertEqual(sh_ok, expect_ok, f"Bash mismatch for {label}")
                self.assertEqual(py_ok, sh_ok, f"Parity mismatch for {label}")

        # ファイル不在（None）と symlink・破損等の不正（CatalogError）が明確に分離されていること
        missing_tsv = self.base / "missing-targets.tsv"
        self.assertIsNone(catalog.parse_targets_tsv(missing_tsv))
        self.assertIsNone(catalog.load_target_row(missing_tsv, "codex"))
        symlink_tsv = self.base / "symlink-targets.tsv"
        symlink_tsv.symlink_to(self.base / "targets-valid.tsv")
        with self.assertRaises(catalog.CatalogError):
            catalog.parse_targets_tsv(symlink_tsv)

        missing_root = self.base / "missing-dist-root"
        missing_root.mkdir()
        self.assertIsNone(catalog.package_entries(missing_root, "codex"))

        # check_skills.py は CatalogError を捕捉し、targets.tsv 不正は exit 1、package_entries 不正は exit 0 を維持すること
        bad_tsv_repo = self.repo / "dist/targets.tsv"
        orig_tsv = bad_tsv_repo.read_bytes()
        bad_tsv_repo.write_bytes(orig_tsv.replace(b"\n", b"\r\n"))
        bad_tsv_res = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(self.repo / "dist/codex/skills/check-skills/scripts/check_skills.py")],
            capture_output=True,
            text=True,
            env=self.env(),
            check=False,
        )
        self.assertEqual(bad_tsv_res.returncode, 1)
        self.assertIn("エラー:", bad_tsv_res.stderr)
        bad_tsv_repo.write_bytes(orig_tsv)

        codex_manifest = self.repo / "dist/codex/files.txt"
        orig_manifest = codex_manifest.read_bytes()
        codex_manifest.unlink()
        missing_pkg_res = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(self.repo / "dist/codex/skills/check-skills/scripts/check_skills.py")],
            capture_output=True,
            text=True,
            env=self.env(),
            check=False,
        )
        self.assertEqual(missing_pkg_res.returncode, 0)
        self.assertIn("配布目録を取得", missing_pkg_res.stderr)
        self.assertIn("配布物が不足しています", missing_pkg_res.stdout)

        codex_manifest.symlink_to(self.base / "targets-valid.tsv")
        symlink_pkg_res = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(self.repo / "dist/codex/skills/check-skills/scripts/check_skills.py")],
            capture_output=True,
            text=True,
            env=self.env(),
            check=False,
        )
        self.assertEqual(symlink_pkg_res.returncode, 0)
        self.assertIn("配布目録を取得してください", symlink_pkg_res.stderr)
        self.assertIn("配布物が不足しています", symlink_pkg_res.stdout)
        codex_manifest.unlink()
        codex_manifest.write_bytes(orig_manifest)

        # check_skills.py 直接起動時にも、隣接 dist_catalog.py が symlink なら import 前に拒否すること
        direct_catalog = self.repo / "dist/codex/skills/check-skills/scripts/dist_catalog.py"
        orig_direct_catalog = direct_catalog.read_bytes()
        external_payload = self.write("direct-symlink-payload.py", "raise RuntimeError('should-not-import')\n")
        direct_catalog.unlink()
        direct_catalog.symlink_to(external_payload)
        try:
            direct_res = subprocess.run(
                [sys.executable, "-I", "-S", "-B", str(self.repo / "dist/codex/skills/check-skills/scripts/check_skills.py")],
                capture_output=True,
                text=True,
                env=self.env(),
                check=False,
            )
            self.assertEqual(direct_res.returncode, 1)
            self.assertIn("シンボリックリンク", direct_res.stderr)
            self.assertNotIn("should-not-import", direct_res.stderr)
        finally:
            direct_catalog.unlink()
            direct_catalog.write_bytes(orig_direct_catalog)

    def test_preflight_rejects_symlinked_dist_catalog_and_covers_python_dependencies(self) -> None:
        self.copy_file(ROOT / "scripts/update-skills.sh", "scripts/update-skills.sh")
        other = self.write("other-catalog.py", "print('external-catalog-executed')\n")
        repo_phys = self.repo.resolve()

        # 1. dist_catalog.py のみを外部 symlink に差し替えた場合に CLI / 非 CLI 製品の双方で dist_preflight_script が拒否すること
        for product in ("codex", "claude-code"):
            with self.subTest(symlink_catalog_product=product):
                target_catalog = self.repo / f"dist/{product}/skills/check-skills/scripts/dist_catalog.py"
                backup = target_catalog.read_bytes()
                target_catalog.unlink()
                target_catalog.symlink_to(other)
                res = subprocess.run(
                    [
                        "bash",
                        "-c",
                        f'source "{repo_phys}/scripts/dist-common.sh" && dist_init_git "{repo_phys}" false && dist_preflight_script "{repo_phys}" "{product}"',
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(res.returncode, 0)
                self.assertIn("dist_catalog.py", res.stderr)
                target_catalog.unlink()
                target_catalog.write_bytes(backup)

        # update-skills.sh 経由でも差し替え済み dist_catalog.py が拒否されること
        codex_catalog = self.repo / "dist/codex/skills/check-skills/scripts/dist_catalog.py"
        codex_backup = codex_catalog.read_bytes()
        codex_catalog.unlink()
        codex_catalog.symlink_to(other)
        upd_res = subprocess.run(
            ["bash", "scripts/update-skills.sh", "--codex-runtime"],
            cwd=self.repo,
            env=self.env(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(upd_res.returncode, 0, upd_res.stderr)
        self.assertNotIn("external-catalog-executed", upd_res.stdout)
        self.assertIn("導入確認のファイルを確認", upd_res.stdout + upd_res.stderr)
        codex_catalog.unlink()
        codex_catalog.write_bytes(codex_backup)

        # 2. 配布物の check-skills Python 依存グラフの全ファイルが dist_preflight_script の検査対象に含まれていること
        stdlib = set(sys.stdlib_module_names)
        for product, entry_names in (
            ("antigravity", ("check_skills.py",)),
            ("codex", ("check_skills.py",)),
            ("claude-code", ("check_skills.py", "omni_review.py")),
        ):
            scripts_dir = ROOT / f"dist/{product}/skills/check-skills/scripts"
            local_stems = {p.stem for p in scripts_dir.glob("*.py")}
            visited: set[str] = set()
            queue = list(entry_names)
            while queue:
                filename = queue.pop(0)
                if filename in visited:
                    continue
                visited.add(filename)
                tree = ast.parse((scripts_dir / filename).read_text(encoding="utf-8"), filename=filename)
                for node in ast.walk(tree):
                    modules: list[str] = []
                    if isinstance(node, ast.Import):
                        modules = [alias.name.split(".", 1)[0] for alias in node.names]
                    elif isinstance(node, ast.ImportFrom) and node.module:
                        modules = [node.module.split(".", 1)[0]]
                    for top in modules:
                        if top in local_stems and top not in stdlib:
                            queue.append(f"{top}.py")

            self.assertIn("dist_catalog.py", visited)
            for dep_file in sorted(visited):
                with self.subTest(product=product, dep=dep_file):
                    dep_path = self.repo / f"dist/{product}/skills/check-skills/scripts/{dep_file}"
                    backup = dep_path.read_bytes()
                    dep_path.unlink()
                    dep_path.symlink_to(other)
                    res = subprocess.run(
                        [
                            "bash",
                            "-c",
                            f'source "{repo_phys}/scripts/dist-common.sh" && dist_init_git "{repo_phys}" false && dist_preflight_script "{repo_phys}" "{product}"',
                        ],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertNotEqual(res.returncode, 0, f"{product}: {dep_file} が dist_preflight_script で検査されていません")
                    self.assertIn(dep_file, res.stderr)
                    dep_path.unlink()
                    dep_path.write_bytes(backup)

    def test_resolve_bin_dir_works_without_home_when_bin_dir_env_is_set(self):
        mod = load_script_module("check_skills_bin_dir", ROOT / "scripts/check_skills.py")
        custom_bin = str(self.base / "custom-bin")
        with mock.patch.dict(os.environ, {"AGENT_SKILLS_BIN_DIR": custom_bin}, clear=True):
            self.assertEqual(mod.resolve_bin_dir(), Path(custom_bin))
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(mod.resolve_bin_dir())

    def test_print_review_diagnostics_parallelizes_cli_login_and_preserves_output_order(self) -> None:
        mod = load_script_module("check_skills_parallel_diag", ROOT / "scripts/check_skills.py")
        config_dir = self.home / ".config/agent-skills/reviews"
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / "antigravity.json").write_text(
            json.dumps({
                "version": 1,
                "plan": ["sol", "opus", "neon"],
                "changes": ["sol", "opus", "neon"],
            }),
            encoding="utf-8",
        )

        # 1) agy_models_result 省略時は claude / codex / agy が同時並列で起動される（直列なら Barrier で失敗する）
        barrier_all = threading.Barrier(3, timeout=3.0)
        cli_calls: list[str] = []
        cli_lock = threading.Lock()

        def fake_cli_login(provider: str) -> tuple[str, str]:
            with cli_lock:
                cli_calls.append(provider)
            barrier_all.wait()
            return ("logged_in" if provider == "claude" else "needs_login"), f"/fake/{provider}"

        def fake_agy_avail(command, reviewers, batch, product, force_refresh=False):
            barrier_all.wait()
            return {"gemini-4-neon-high"}, "", False

        buf = io.StringIO()
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.home / ".config")}, clear=False):
            with (
                mock.patch.object(mod, "cli_login_state", side_effect=fake_cli_login),
                mock.patch.object(mod, "get_agy_availability_with_meta", side_effect=fake_agy_avail),
                mock.patch.object(mod, "resolve_agy", return_value="/fake/agy"),
                redirect_stdout(buf),
            ):
                mod.print_review_diagnostics("antigravity")

        self.assertEqual(set(cli_calls), {"claude", "codex"})
        lines = [line for line in buf.getvalue().splitlines() if line]
        self.assertEqual(
            lines,
            [
                "**現在のレビュー担当**",
                "設計: sol・opus・neon",
                "実装: sol・opus・neon",
                "- sol (codex, gpt-6.2-sol): 未ログインまたは確認できません",
                "- opus (claude, claude-opus-5-5): ログイン済み",
                "- neon (agy, gemini-4-neon): モデル一覧に掲載（対応: high）",
                "実際の応答は configure-reviews で確認できます。",
            ],
        )

        # 2) agy_models_result 指定時は claude / codex のみが並列起動され、出力順は維持される
        barrier_cli = threading.Barrier(2, timeout=3.0)

        def fake_cli_only(provider: str) -> tuple[str, str]:
            barrier_cli.wait()
            return "logged_in", f"/fake/{provider}"

        buf_with_models = io.StringIO()
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.home / ".config")}, clear=False):
            with (
                mock.patch.object(mod, "cli_login_state", side_effect=fake_cli_only),
                mock.patch.object(mod, "get_agy_availability_with_meta", side_effect=AssertionError("unexpected agy call")),
                redirect_stdout(buf_with_models),
            ):
                mod.print_review_diagnostics(
                    "antigravity",
                    agy_models_result=("ok", b"gemini-4-neon-xhigh\n", ""),
                )
        reviewer_lines = [line for line in buf_with_models.getvalue().splitlines() if line.startswith("- ")]
        self.assertEqual(
            [line.split(" ", 2)[1] for line in reviewer_lines],
            ["sol", "opus", "neon"],
        )

    def test_check_antigravity_parallelizes_models_and_skills_preserving_order_and_version_guard(self) -> None:
        self._sync_source_preflight_scripts("antigravity")
        sync_dir = self.base / "agy-sync"
        sync_dir.mkdir()
        write_executable(
            self.fake_bin / "agy",
            f"#!{sys.executable}\n"
            "import json, os, pathlib, sys, time\n"
            "sync = pathlib.Path(os.environ['AGY_SYNC_DIR'])\n"
            "if sys.argv[1:] == ['models']:\n"
            "    (sync / 'models.started').write_text('1', encoding='utf-8')\n"
            "    deadline = time.monotonic() + 3.0\n"
            "    while not (sync / 'version.started').exists():\n"
            "        if time.monotonic() >= deadline:\n"
            "            sys.stderr.write('models did not run concurrently with version\\n')\n"
            "            raise SystemExit(1)\n"
            "        time.sleep(0.01)\n"
            "    count_file = os.environ.get('AGY_MODELS_COUNT_FILE', '')\n"
            "    if count_file:\n"
            "        with open(count_file, 'a', encoding='utf-8') as fh:\n"
            "            fh.write('1\\n')\n"
            "    print('gemini-4-carbon-low\\ngemini-4-carbon-medium\\ngemini-4-carbon-high\\n'\n"
            "          'gemini-4-hydrogen-low\\ngemini-4-hydrogen-medium\\ngemini-4-hydrogen-high\\ngemini-4-hydrogen-xhigh\\n'\n"
            "          'gemini-4-neon-low\\ngemini-4-neon-medium\\ngemini-4-neon-high\\ngemini-4-neon-xhigh')\n"
            "elif sys.argv[1:] == ['--version']:\n"
            "    (sync / 'version.started').write_text('1', encoding='utf-8')\n"
            "    deadline = time.monotonic() + 3.0\n"
            "    while not (sync / 'models.started').exists():\n"
            "        if time.monotonic() >= deadline:\n"
            "            sys.stderr.write('version did not run concurrently with models\\n')\n"
            "            raise SystemExit(1)\n"
            "        time.sleep(0.01)\n"
            "    print(f\"agy {os.environ.get('AGY_VERSION', '1.5.24')}\")\n"
            "elif sys.argv[1:2] == ['-p']:\n"
            "    pathlib.Path(os.environ['AGY_ARGS_FILE']).write_text('\\n'.join(sys.argv[1:]) + '\\n', encoding='utf-8')\n"
            "    print(os.environ['AGY_SKILLS_JSON'])\n"
            "else:\n"
            "    raise SystemExit(2)\n",
        )
        models_count = self.base / "agy-parallel-count.txt"
        output = self.check(
            "antigravity",
            {"AGY_SYNC_DIR": str(sync_dir), "AGY_MODELS_COUNT_FILE": str(models_count)},
        )
        self.assertEqual(len(models_count.read_text(encoding="utf-8").splitlines()), 1)
        self.assertIn("| plain | ✅ 配布先へリンク済み | ✅ 採用元・呼び出し区分が一致 |", output)
        self.assertLess(output.index("**Antigravity スキルの基本確認**"), output.index("### Antigravity CLI"))
        self.assertLess(output.index("### Antigravity CLI"), output.index("**現在のレビュー担当**"))
        self.assertLess(output.index("**現在のレビュー担当**"), output.index("### 専用 CLI (`agent-skills`)"))

        # 旧版 agy (< 1.5.14) では並列化後も -p /skills が抑止されること
        sync_old = self.base / "agy-sync-old"
        sync_old.mkdir()
        self.agy_args_capture.unlink(missing_ok=True)
        old_output = self.check(
            "antigravity",
            {"AGY_SYNC_DIR": str(sync_old), "AGY_VERSION": "1.5.13"},
        )
        self.assertIn("1.5.14 以降", old_output)
        self.assertIn("gemini-4-carbon-low", old_output)
        self.assertFalse(self.agy_args_capture.exists())

    def test_claude_check_sh_reduces_python_launches_and_preserves_contracts(self) -> None:
        self._sync_source_preflight_scripts("claude-code")
        extra = ("review-plan", "review-changes", "refactor-codebase", "configure-reviews")
        skills_base = self._skills_destination("claude-code")
        manifest = self.repo / "dist/claude-code/files.txt"
        rows = manifest.read_text(encoding="utf-8").splitlines()
        for name in extra:
            self.write(f"dist/claude-code/skills/{name}/SKILL.md", f"# {name}\n")
            rows.append(f"skills/{name}/SKILL.md")
            (skills_base / name).symlink_to(self.repo / f"dist/claude-code/skills/{name}")
        manifest.write_text("\n".join(rows) + "\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-qm", "add review skills for check.sh test"], cwd=self.repo, check=True)

        config_path = self.home / ".config/agent-skills/reviews/claude-code.json"
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(
            json.dumps({"version": 1, "plan": ["opus", "sol"], "changes": ["opus"]}),
            encoding="utf-8",
        )

        py_wrap_bin = self.base / "py-count-bin"
        py_wrap_bin.mkdir()
        py_count_file = self.base / "py-launch-count.txt"
        write_executable(
            py_wrap_bin / "python3",
            f"#!/bin/sh\nprintf '1\\n' >> {shlex.quote(str(py_count_file))}\nexec {shlex.quote(sys.executable)} \"$@\"\n",
        )
        counted_path = os.pathsep.join([str(py_wrap_bin), str(self.fake_bin), os.environ.get("PATH", "")])

        output = self.check("claude-code", {"PATH": counted_path})
        self.assertEqual(len(py_count_file.read_text(encoding="utf-8").splitlines()), 2)
        self.assertIn("| ✅ | `python3` | Python 3.", output)
        plan_sol_ready = next(line for line in output.splitlines() if line.startswith("- 確認した前提を満たす:"))
        plan_sol_blocked = next(line for line in output.splitlines() if line.startswith("- 不足あり:"))
        self.assertIn("review-changes", plan_sol_ready)
        self.assertIn("review-plan（codex-login）", plan_sol_blocked)
        self.assertIn("refactor-codebase（codex-login）", plan_sol_blocked)

        # 設定ファイル破損時も python3 は 2 回起動のままで review-settings 不足を検出する
        py_count_file.unlink()
        config_path.write_text("{broken", encoding="utf-8")
        broken_output = self.check("claude-code", {"PATH": counted_path})
        self.assertEqual(len(py_count_file.read_text(encoding="utf-8").splitlines()), 2)
        self.assertIn("| ✅ | `python3` | Python 3.", broken_output)
        broken_blocked = next(line for line in broken_output.splitlines() if line.startswith("- 不足あり:"))
        self.assertIn("review-plan（review-settings）", broken_blocked)
        self.assertIn("review-changes（review-settings）", broken_blocked)

        # AGENT_SKILLS_PYTHON のコマンド名指定が PATH の python3 より優先される
        alt_py_bin = self.base / "alt-py-bin"
        alt_py_bin.mkdir()
        alt_marker = self.base / "alt-py-used.txt"
        write_executable(
            alt_py_bin / "custom-py3",
            f"#!/bin/sh\nprintf 'used\\n' >> {shlex.quote(str(alt_marker))}\nexec {shlex.quote(sys.executable)} \"$@\"\n",
        )
        alt_path = os.pathsep.join([str(alt_py_bin), str(py_wrap_bin), str(self.fake_bin), os.environ.get("PATH", "")])
        py_count_file.unlink(missing_ok=True)
        alt_out = self.check("claude-code", {"PATH": alt_path, "AGENT_SKILLS_PYTHON": "custom-py3"})
        self.assertIn("| ✅ | `python3` | Python 3.", alt_out)
        self.assertTrue(alt_marker.is_file())
        self.assertFalse(py_count_file.exists())

        # check_skills.py が symlink の場合は実行せずエラーメッセージを出して exit 0 する
        check_py = self.repo / "dist/claude-code/skills/check-skills/scripts/check_skills.py"
        orig_py = check_py.read_text(encoding="utf-8")
        external_py = self.base / "external-check.py"
        external_py.write_text("print('SHOULD_NOT_RUN')\n", encoding="utf-8")
        check_py.unlink()
        check_py.symlink_to(external_py)
        try:
            sym_output = self.check("claude-code", {"PATH": counted_path})
            self.assertNotIn("SHOULD_NOT_RUN", sym_output)
            self.assertIn("通常ファイルとして見つかりません", sym_output)
        finally:
            check_py.unlink()
            check_py.write_text(orig_py, encoding="utf-8")

    def test_check_claude_avoids_duplicate_codex_login_status(self) -> None:
        self._sync_source_preflight_scripts("claude-code")
        config_path = self.home / ".config/agent-skills/reviews/claude-code.json"
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(
            json.dumps({"version": 1, "plan": ["opus", "sol"], "changes": ["opus", "sol"]}),
            encoding="utf-8",
        )
        codex_login_count = self.base / "codex-login-count.txt"
        write_executable(
            self.fake_bin / "codex",
            f"#!/bin/sh\n"
            f"if [ \"$1\" = \"--version\" ]; then echo 'codex 0.1.0'; exit 0; fi\n"
            f"if [ \"$1\" = \"login\" ] && [ \"$2\" = \"status\" ]; then\n"
            f"  printf '1\\n' >> {shlex.quote(str(codex_login_count))}\n"
            f"  echo 'Logged in using ChatGPT'\n"
            f"  exit 0\n"
            f"fi\n"
            f"exit 1\n",
        )
        output = self.check("claude-code")
        self.assertIn("| ✅ | Codex のログイン | Logged in using ChatGPT |", output)
        self.assertIn("- sol (codex, ", output)
        self.assertIn(": ログイン済み", output)
        self.assertEqual(len(codex_login_count.read_text(encoding="utf-8").splitlines()), 1)

    def test_check_claude_resolves_codex_from_local_bin(self) -> None:
        self._sync_source_preflight_scripts("claude-code")
        config_path = self.home / ".config/agent-skills/reviews/claude-code.json"
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(
            json.dumps({"version": 1, "plan": ["opus", "sol"], "changes": ["opus", "sol"]}),
            encoding="utf-8",
        )
        local_bin = self.home / ".local/bin"
        local_bin.mkdir(parents=True, exist_ok=True)
        codex_login_count = self.base / "codex-local-login-count.txt"
        write_executable(
            local_bin / "codex",
            f"#!/bin/sh\n"
            f"if [ \"$1\" = \"--version\" ]; then echo 'codex 0.2.0'; exit 0; fi\n"
            f"if [ \"$1\" = \"login\" ] && [ \"$2\" = \"status\" ]; then\n"
            f"  printf '1\\n' >> {shlex.quote(str(codex_login_count))}\n"
            f"  echo 'Logged in from local bin'\n"
            f"  exit 0\n"
            f"fi\n"
            f"exit 1\n",
        )
        # PATH 上の fake_bin から codex を除き、~/.local/bin のみを resolve_cli 経由で解決できることを確認する
        (self.fake_bin / "codex").unlink()
        output = self.check(
            "claude-code",
            {"PATH": f"{self.fake_bin}:/usr/bin:/bin", "AGENT_SKILLS_PYTHON": sys.executable},
        )
        self.assertIn("| ✅ | `codex` | codex 0.2.0 |", output)
        self.assertIn("| ✅ | Codex のログイン | Logged in from local bin |", output)
        self.assertIn("- sol (codex, ", output)
        self.assertIn(": ログイン済み", output)
        self.assertEqual(len(codex_login_count.read_text(encoding="utf-8").splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
