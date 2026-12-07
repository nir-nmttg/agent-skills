"""配布物の公開カタログ、リンク経由の実行場所、パッケージ構成を確認する。"""
import json
import os
from pathlib import Path
import re
import sys
import tomllib
import unittest

from _distribution_base import DistributionTestCase
from _helpers import REPO_ROOT as ROOT, run_cmd as run


class DistributionCatalog(DistributionTestCase):
    def test_plan_review_packages_the_runner_for_each_client(self):
        for target in ("claude-code", "codex", "antigravity"):
            profile = self.repo / "targets" / target / "target.toml"
            profile.write_text('include_skills = ["review-plan"]\n' + profile.read_text())
        self.build("--write")
        env = {**os.environ, "XDG_CONFIG_HOME": str(self.workspace / "config")}
        for target in ("claude-code", "codex", "antigravity"):
            skills = self.dist / target / "skills"
            self.assertEqual([entry.name for entry in skills.iterdir()], ["review-plan"])
            package = skills / "review-plan"
            if target == "codex":
                for agent in ("astra-reviewer.toml", "sol-reviewer.toml", "followup-reviewer.toml"):
                    self.assertTrue((self.dist / target / "agents" / agent).is_file())
                self.assertFalse((self.dist / target / "agents/terra-reviewer.toml").exists())
                plan_skill_md = (package / "SKILL.md").read_text(encoding="utf-8")
                self.assertIn("未設定時の担当は Astra", plan_skill_md)
                self.assertNotIn("sol-reviewer", plan_skill_md)
                plan_settings = tomllib.loads((self.repo / "targets/codex/skills/review-plan/settings.toml").read_text(encoding="utf-8"))
                self.assertEqual(plan_settings["agents"], ["astra-reviewer.toml", "followup-reviewer.toml"])
            if target == "claude-code":
                for agent in ("fable-reviewer.md", "opus-reviewer.md", "followup-reviewer.md"):
                    self.assertTrue((self.dist / target / "agents" / agent).is_file())
                plan_skill_md = (package / "SKILL.md").read_text(encoding="utf-8")
                self.assertIn("未設定時の担当は Opus", plan_skill_md)
                self.assertIn("--fable", plan_skill_md)
                plan_settings = tomllib.loads((self.repo / "targets/claude-code/skills/review-plan/settings.toml").read_text(encoding="utf-8"))
                self.assertEqual(plan_settings["agents"], ["opus-reviewer.md", "fable-reviewer.md", "followup-reviewer.md"])
            if target == "antigravity":
                self.assertTrue((self.dist / target / "agents/followup-reviewer.md").is_file())
            self.assertTrue((package / "assets/review-prompt.md").is_file())
            self.assertTrue((package / "assets/followup-prompt.md").is_file())
            self.assertFalse((self.dist / target / "rules/agent-skills.md").exists())
            created = run(sys.executable, "-I", "-S", "-B", package / "scripts/review.py",
                          "new-run", "--product", target, "review-plan", "smoke", cwd=self.workspace, env=env)
            folder = Path(created.stdout.strip())
            self.assertEqual(folder.parent, self.repo / f"artifacts/review-plan/{target}")
            expected_default = {"claude-code": ["opus"], "codex": ["astra"], "antigravity": ["carbon"]}[target]
            self.assertEqual(json.loads((folder / "run.json").read_text(encoding="utf-8"))["reviewers"], expected_default)
            (folder / "requirements.md").write_text("R1: 配布する\n")
            (folder / "design.md").write_text("単体で準備する\n")
            run(sys.executable, "-I", "-S", "-B", package / "scripts/review.py",
                "prepare", folder, "--cd", self.workspace, env=env)
            prompt = (folder / "prompt.md").read_text()
            self.assertIn("# 設計レビュー", prompt)
            self.assertIn("materials/design.md", prompt)
            self.assertIn("単体で準備する", (folder / "materials/design.md").read_text())

    def test_published_catalog(self):
        readme = (ROOT / "README.md").read_text()
        listed = {}
        section = None
        for line in readme.splitlines():
            if line.startswith("## "):
                section = line.removeprefix("## ")
            if section not in ("パッシブスキル", "アクティブスキル") or not line.startswith("|"):
                continue
            for target, name in re.findall(r"\]\(dist/([a-z0-9-]+)/skills/([a-z0-9-]+)/SKILL\.md\)", line):
                key = (target, name)
                self.assertNotIn(key, listed)
                self.assertIn(f"| {name} |", line)
                listed[key] = section == "パッシブスキル"
        found = {}
        for skill in self.dist.glob("*/skills/*/SKILL.md"):
            name, target = skill.parent.name, skill.parents[2].name
            metadata = tomllib.loads((self.repo / "skills" / name / "definition.md").read_text().split("+++\n", 2)[1])
            manual = metadata["invocation"] == "manual"
            found[target, name] = not manual
            if target == "claude-code":
                self.assertEqual("disable-model-invocation: true" in skill.read_text().split("---\n", 2)[1], manual)
            if target == "codex":
                config = (skill.parent / "agents/openai.yaml").read_text()
                self.assertIn("$" + name, config)
                self.assertEqual("policy:\n  allow_implicit_invocation: false" in config, manual)
        self.assertEqual(listed, found)
        cfg_settings = tomllib.loads((self.repo / "targets/claude-code/skills/configure-reviews/settings.toml").read_text(encoding="utf-8"))
        self.assertEqual(cfg_settings["agents"], ["opus-reviewer.md", "sonnet-reviewer.md"])
        cfg_skill_md = (self.dist / "claude-code/skills/configure-reviews/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("opus-reviewer", cfg_skill_md)
        self.assertIn("sonnet-reviewer", cfg_skill_md)
        self.assertNotIn("fable-reviewer", cfg_skill_md)
        for agent in (self.dist / "claude-code/agents").glob("*.md"):
            frontmatter = agent.read_text().split("---\n", 2)[1]
            self.assertIn(f"name: {agent.stem}\n", frontmatter)
            if agent.stem == "followup-reviewer":
                self.assertIn("model: inherit\n", frontmatter)
            else:
                self.assertRegex(frontmatter, r"(?m)^model: claude-[a-z0-9-]+$")
        for agent in (self.dist / "codex/agents").glob("*.toml"):
            config = tomllib.loads(agent.read_text())
            self.assertEqual(config["name"], agent.stem)
            if agent.stem == "followup-reviewer":
                self.assertNotIn("model", config)
                self.assertEqual(config["sandbox_mode"], "read-only")
            else:
                self.assertRegex(config["model"], r"^gpt-[a-z0-9.-]+$")
                if agent.stem.endswith("-reviewer"):
                    self.assertEqual(config["model_reasoning_effort"], "high")
                    self.assertEqual(config["sandbox_mode"], "read-only")
                else:
                    self.assertEqual(config["model_reasoning_effort"], "max")
        expected_ag_models = {
            "delegate-checker": "flash",
            "delegate-explorer": "flash",
            "delegate-implementer": "pro",
            "followup-reviewer": "inherit",
        }
        ag_agents = sorted((self.dist / "antigravity/agents").glob("*.md"))
        self.assertEqual(
            [agent.name for agent in ag_agents],
            ["delegate-checker.md", "delegate-explorer.md", "delegate-implementer.md", "followup-reviewer.md"],
        )
        for agent in ag_agents:
            frontmatter = agent.read_text().split("---\n", 2)[1]
            self.assertIn(f"name: {agent.stem}\n", frontmatter)
            self.assertIn(f"model: {expected_ag_models[agent.stem]}\n", frontmatter)
            self.assertIn("subagent: true\n", frontmatter)
            self.assertIn("mainAgent: false\n", frontmatter)

    def test_antigravity_packages_all_skills_in_open_skill_format(self):
        packages = sorted((self.dist / "antigravity/skills").glob("*/SKILL.md"))
        self.assertEqual(len(packages), 21)
        manual = 0
        for package in packages:
            meta = tomllib.loads((self.repo / "skills" / package.parent.name / "definition.md").read_text().split("+++\n", 2)[1])
            frontmatter = package.read_text().split("---\n", 2)[1]
            self.assertIn(f"name: {meta['name']}\n", frontmatter)
            self.assertRegex(frontmatter, r"(?m)^description: \".+\"$")
            is_manual = "disable-model-invocation: true" in frontmatter
            self.assertEqual(is_manual, meta["invocation"] == "manual")
            manual += is_manual
            self.assertFalse((package.parent / "agents/openai.yaml").exists())
        self.assertEqual(manual, 13)

    def test_rename_preview_from_public_links(self):
        target = self.workspace / "テスト 資料"
        target.mkdir()
        original = target / "original.txt"
        original.write_text("2025年1月2日 請求書")
        for client in ("codex", "claude-code", "antigravity"):
            with self.subTest(client=client):
                link = self.workspace / client / "rename-files"
                link.parent.mkdir()
                link.symlink_to(self.dist / client / "skills/rename-files")
                scripts = link / "scripts"
                new_run = ["bash", scripts / "new-rename-files-run.sh"]
                rename = [sys.executable, scripts / "rename-files.py"]
                folder = Path(run(*new_run, cwd=target).stdout.strip())
                self.assertEqual(folder.parent, self.repo / "artifacts/rename-files")
                plan = json.loads(run(*rename, "inventory", target, cwd=target).stdout)
                self.assertEqual([entry["source"] for entry in plan["files"]], ["original.txt"])
                plan["files"][0].update(target="2025-01-02_請求書.txt", reason="本文の日付と件名")
                plan_file = folder / "plan.json"
                plan_file.write_text(json.dumps(plan))
                preview = run(*rename, "apply", plan_file, cwd=target)
                (folder / "preview.jsonl").write_text(preview.stdout)
                self.assertIn("2025-01-02_", preview.stdout)
                self.assertEqual(list(target.iterdir()), [original])
        self.build("--check")

    def test_list_github_todos_uses_the_shared_script_and_reports_auth_failure(self):
        program = self.workspace / "gh"
        program.write_text('#!/bin/sh\nif [ "$1" = auth ]; then exit "$AUTH_STATUS"; fi\nprintf "%s\\n" "$@"\n')
        program.chmod(0o755)
        env = {**os.environ, "PATH": str(self.workspace) + os.pathsep + os.environ["PATH"]}
        for target in ("claude-code", "codex", "antigravity"):
            with self.subTest(target=target):
                entry = self.dist / target / "skills/list-github-todos/scripts/github-todo.sh"
                query = run("bash", entry, "repo:example/test", env={**env, "AUTH_STATUS": "0"})
                self.assertIn("repo:example/test", query.stdout)
                failed = run("bash", entry, env={**env, "AUTH_STATUS": "1"}, check=False)
                self.assertNotEqual(failed.returncode, 0)
                self.assertIn("未ログイン", failed.stderr)

    def test_refactor_codebase_links_step_skills_without_workflow_script(self):
        link = self.workspace / "refactor-codebase"
        link.symlink_to(self.dist / "codex/skills/refactor-codebase")
        self.assertFalse((link / "scripts/workflow.py").exists())
        step = link.resolve().parent / "reorder-declarations"
        self.assertTrue((step / "SKILL.md").is_file())
        self.assertTrue((step / "references/refactoring.md").is_file())
        self.build("--check")

    def test_dist_excludes_retired_reviewers(self):
        retired = re.compile(
            r"(?<![A-Za-z0-9_])(?:terra|gpt-6\.1-terra|terra-reviewer|run_hydrogen)(?![A-Za-z0-9_])",
            re.IGNORECASE,
        )
        hits = []
        for path in sorted((ROOT / "dist").rglob("*")):
            rel = path.relative_to(ROOT).as_posix()
            path_matches = retired.findall(rel)
            if path_matches:
                hits.append(f"{rel} (path): {sorted(set(path_matches))}")
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            matches = retired.findall(text)
            if matches:
                hits.append(f"{rel}: {sorted(set(matches))}")
        self.assertEqual(hits, [], "配布物に廃止済みの担当・委任方式が残っています:\n" + "\n".join(hits))


if __name__ == "__main__":
    unittest.main()
