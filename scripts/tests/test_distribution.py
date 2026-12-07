"""配布物の再現性、公開入口、リンク経由の実行場所を確認する。"""
import json
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory
import tomllib
import unittest

from _helpers import REPO_ROOT as ROOT, run_cmd as run


class Distribution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._template_temp = TemporaryDirectory(prefix="agent-skills-dist-tpl-")
        cls._template_repo = Path(cls._template_temp.name).resolve() / "skill sources"
        ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
        for directory in ("skills", "targets", "scripts", "references", "rules"):
            shutil.copytree(ROOT / directory, cls._template_repo / directory, ignore=ignore)
        shutil.copy2(ROOT / ".agent-skills-root", cls._template_repo)
        run(sys.executable, "-B", cls._template_repo / "scripts/build-skills.py", "--write")

    @classmethod
    def tearDownClass(cls):
        cls._template_temp.cleanup()

    def setUp(self):
        self.temp = TemporaryDirectory(prefix="agent-skills-test-")
        self.addCleanup(self.temp.cleanup)
        self.workspace = Path(self.temp.name).resolve()
        self.repo = self.workspace / "skill sources"
        shutil.copytree(self._template_repo, self.repo, symlinks=True)
        self.dist = self.repo / "dist"

    def build(self, *args, check=True):
        return run(sys.executable, "-B", self.repo / "scripts/build-skills.py", *args, check=check)

    def _assert_build_fails_leaving_dist_untouched(self, *args):
        snapshot = {
            path.relative_to(self.dist): path.read_bytes()
            for path in sorted(self.dist.rglob("*"))
            if path.is_file()
        }
        result = self.build(*args, check=False)
        self.assertNotEqual(result.returncode, 0, f"expected failure for {args}")
        after = {
            path.relative_to(self.dist): path.read_bytes()
            for path in sorted(self.dist.rglob("*"))
            if path.is_file()
        }
        self.assertEqual(after, snapshot)
        return result

    def test_common_and_native_edits(self):
        self.build("--check")
        name = "reorder-declarations"
        source = self.repo / "skills" / name / "definition.md"
        source.write_text(source.read_text() + "\n共通の確認項目。\n")
        differences = self.build("--check", check=False)
        self.assertNotEqual(differences.returncode, 0)
        self.assertIn(f"dist/claude-code/skills/{name}/SKILL.md", differences.stdout)
        self.assertIn(f"dist/codex/skills/{name}/SKILL.md", differences.stdout)
        self.build("--write", "--target", "codex")
        self.build("--check", "--target", "codex")
        self.assertNotEqual(self.build("--check", check=False).returncode, 0)
        self.build("--write")
        native = self.repo / "targets/codex/skills" / name / "settings.toml"
        native.write_text(native.read_text().replace("short_description = \"", "short_description = \"確認用 "))
        diff = self.build("--check", check=False)
        self.assertNotEqual(diff.returncode, 0)
        self.assertIn(f"dist/codex/skills/{name}/agents/openai.yaml", diff.stdout)
        self.assertNotIn("dist/claude-code/", diff.stdout)
        self.build("--write")
        asset = self.repo / "skills" / name / "assets/removed.md"
        asset.parent.mkdir(parents=True)
        asset.write_text("旧資材")
        self.build("--write")
        stale = self.dist / "codex/skills" / name / "assets/removed.md"
        self.assertTrue(stale.exists())
        asset.unlink()
        self.assertNotEqual(self.build("--check", check=False).returncode, 0)
        self.build("--write")
        self.assertFalse(stale.exists())
        self.build("--check")
        personal = stale.parent.parent / "personal.md"
        personal.write_text("個人メモ")
        self.assertNotEqual(self.build("--write", check=False).returncode, 0)
        self.assertEqual(personal.read_text(), "個人メモ")

    def test_new_output_does_not_overwrite_a_personal_file(self):
        path = Path("skills/reorder-declarations/assets/example.md")
        personal = self.dist / "codex" / path
        personal.parent.mkdir(parents=True)
        personal.write_text("利用者のファイル")
        source = self.repo / path
        source.parent.mkdir(parents=True)
        source.write_text("新しく配布する資材")
        self.assertNotEqual(self.build("--write", check=False).returncode, 0)
        self.assertEqual(personal.read_text(), "利用者のファイル")
        self.assertFalse((self.dist / "claude-code" / path).exists())

    def test_interrupted_publish_can_be_rerun(self):
        definition = self.repo / "skills/reorder-declarations/definition.md"
        definition.write_text(definition.read_text() + "\n共通の変更。\n")
        interrupt = (
            "import os, runpy, sys\n"
            "os.replace = lambda *args: os._exit(19)\n"
            "sys.argv = ['scripts/build-skills.py', '--write']\n"
            "runpy.run_path(sys.argv[0], run_name='__main__')\n"
        )
        killed = run(sys.executable, "-B", "-c", interrupt, cwd=self.repo, check=False)
        self.assertEqual(killed.returncode, 19)
        self.build("--write")
        self.build("--check")

    def test_unresolved_input_leaves_dist_untouched(self):
        before = (self.dist / "codex/files.txt").read_bytes()
        source = self.repo / "references/refactoring.md"
        source.unlink()
        self.assertNotEqual(self.build("--write", check=False).returncode, 0)
        self.assertEqual((self.dist / "codex/files.txt").read_bytes(), before)

    def test_reserved_option_is_rejected_as_a_product_alias(self):
        target = self.repo / "targets/codex/target.toml"
        target.write_text(target.read_text().replace('alias = "codex"', 'alias = "rules"'))

        result = self.build("--check", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("不正または重複した対象名", result.stderr)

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

    def test_build_enforces_execution_conventions_and_no_duplicates(self):
        # 1. 見出し規約違反
        exec_file = self.repo / "targets/codex/skills/list-github-todos/execution.md"
        original = exec_file.read_text()
        exec_file.write_text("## 誤った見出し\n\n内容\n")
        bad_heading = self.build("--check", check=False)
        self.assertNotEqual(bad_heading.returncode, 0)
        self.assertIn("## Codex での実行", bad_heading.stderr)
        exec_file.write_text(original)

        # 2. 禁止プレースホルダ
        exec_file.write_text("## Codex での実行\n\n`bash <このスキル>/scripts/github-todo.sh`\n")
        bad_placeholder = self.build("--check", check=False)
        self.assertNotEqual(bad_placeholder.returncode, 0)
        self.assertIn("<このスキル>", bad_placeholder.stderr)
        exec_file.write_text(original)

        # 3. 末尾以外の {{execution}}
        defn_file = self.repo / "skills/list-github-todos/definition.md"
        original_defn = defn_file.read_text()
        defn_file.write_text(original_defn + "\n末尾の追加文。\n")
        bad_slot = self.build("--check", check=False)
        self.assertNotEqual(bad_slot.returncode, 0)
        self.assertIn("末尾", bad_slot.stderr)
        defn_file.write_text(original_defn)

        # 4. definition.md と settings.toml の重複宣言
        settings_file = self.repo / "targets/antigravity/skills/update-skills/settings.toml"
        original_settings = settings_file.read_text()
        settings_file.write_text(original_settings + '\nshared_scripts = ["repo-root.sh"]\n')
        dup = self.build("--check", check=False)
        self.assertNotEqual(dup.returncode, 0)
        self.assertIn("重複する shared_scripts", dup.stderr)
        settings_file.write_text(original_settings)

        # 5. バッククォート references/ 参照と ./scripts/ 参照の拒否
        bad_ref_file = self.repo / "skills/list-github-todos/definition.md"
        orig_gh = bad_ref_file.read_text()
        bad_ref_file.write_text(orig_gh.replace("{{execution}}", "`references/foo.md`\n\n{{execution}}"))
        self.assertNotEqual(self.build("--check", check=False).returncode, 0)
        bad_ref_file.write_text(orig_gh)

        exec_file.write_text("## Codex での実行\n\n`bash ./scripts/github-todo.sh`\n")
        self.assertNotEqual(self.build("--check", check=False).returncode, 0)
        exec_file.write_text(original)

        # 6. host_execution_note の自動差し込み（Codex / Antigravity は CLI 変換）と重複・不在・パストラバーサル拒否
        for target in ("codex", "antigravity"):
            review_skill = (self.dist / target / "skills/review-changes/SKILL.md").read_text()
            self.assertIn("サンドボックス外（ホスト）で実行する", review_skill)
            self.assertIn("`agent-skills review`", review_skill)
        claude_review = (self.dist / "claude-code/skills/review-changes/SKILL.md").read_text()
        self.assertNotIn("サンドボックス外（ホスト）で実行する", claude_review)
        ag_delegate = (self.dist / "antigravity/skills/delegate-implementation/SKILL.md").read_text()
        self.assertIn('Workspace: "branch"', ag_delegate)
        self.assertNotIn("`agent-skills worktree`", ag_delegate)
        self.assertNotIn("`agent-skills hydrogen`", ag_delegate)
        codex_delegate = (self.dist / "codex/skills/delegate-implementation/SKILL.md").read_text()
        self.assertIn("`agent-skills worktree`", codex_delegate)

        # host_commands の負の検証（重複・存在しないスクリプト・パストラバーサル・{{execution}} なし）
        impl_settings = self.repo / "targets/antigravity/skills/review-changes/settings.toml"
        orig_impl_settings = impl_settings.read_text()
        for snippet, expected_err in (
            ('\nhost_commands = ["scripts/review.py"]\n', "重複する host_commands"),
            ('\nhost_commands = ["scripts/missing.py"]\n', "host_commands の対象スクリプトが scripts/ 内にありません"),
            ('\nhost_commands = ["scripts/../SKILL.md"]\n', "host_commands の対象スクリプトが scripts/ 内にありません"),
        ):
            impl_settings.write_text(orig_impl_settings + snippet)
            res = self.build("--check", check=False)
            self.assertNotEqual(res.returncode, 0, snippet)
            self.assertIn(expected_err, res.stderr)
            impl_settings.write_text(orig_impl_settings)

        no_exec_def = self.repo / "skills/report-in-japanese/definition.md"
        orig_no_exec = no_exec_def.read_text()
        no_exec_def.write_text(orig_no_exec.replace('invocation = "auto"\n', 'invocation = "auto"\nhost_commands = ["scripts/x.sh"]\n'))
        no_exec_res = self.build("--check", check=False)
        self.assertNotEqual(no_exec_res.returncode, 0)
        self.assertIn("{{execution}}", no_exec_res.stderr)
        no_exec_def.write_text(orig_no_exec)

        # 7. rules/passive-skills.md の自動検証（存在しないスキル・単一語スキル・auto 漏れを拒否）
        for target in ("claude-code", "codex", "antigravity"):
            self.assertTrue((self.dist / target / "rules/agent-skills.md").is_file())
        rules_file = self.repo / "rules/passive-skills.md"
        orig_rules = rules_file.read_text()
        rules_file.write_text(orig_rules + "\n- `list-github-todos`\n")
        self.assertNotEqual(self.build("--check", check=False).returncode, 0)
        rules_file.write_text(orig_rules + "\n- `demo`\n")
        self.assertNotEqual(self.build("--check", check=False).returncode, 0)
        rules_file.write_text(orig_rules.replace("`review-plan`", "設計レビュー"))
        self.assertNotEqual(self.build("--check", check=False).returncode, 0)
        rules_file.write_text(orig_rules)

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

    def test_agent_policy_manifest_propagation_and_isolated_python(self):
        isolated = run(sys.executable, "-I", "-B", self.repo / "scripts/build-skills.py", "--check")
        self.assertEqual(isolated.returncode, 0)

        policy_file = self.repo / "targets/agent-policies.toml"
        orig_policy = policy_file.read_text(encoding="utf-8")
        updated_policy = (
            orig_policy
            .replace(
                'claude-code = { agent = "haiku-explorer", mode = "fixed", model = "claude-haiku-5-5", effort = "max" }',
                'claude-code = { agent = "haiku-explorer", mode = "fixed", model = "claude-haiku-5-6", effort = "high" }',
            )
            .replace(
                'codex       = { agent = "luna-explorer", mode = "fixed", model = "gpt-6-luna", effort = "max" }',
                'codex       = { agent = "luna-explorer", mode = "fixed", model = "gpt-6.1-luna", effort = "high" }',
            )
            .replace(
                'antigravity = { agent = "delegate-explorer", mode = "fixed", model = "flash" }',
                'antigravity = { agent = "delegate-explorer", mode = "fixed", model = "flash_lite" }',
            )
        )
        policy_file.write_text(updated_policy, encoding="utf-8")
        diff = self.build("--check", check=False)
        self.assertNotEqual(diff.returncode, 0)
        for rel in (
            "dist/claude-code/agents/haiku-explorer.md",
            "dist/claude-code/skills/delegate-exploration/SKILL.md",
            "dist/codex/agents/luna-explorer.toml",
            "dist/codex/skills/delegate-exploration/SKILL.md",
            "dist/antigravity/agents/delegate-explorer.md",
            "dist/antigravity/skills/delegate-exploration/SKILL.md",
        ):
            self.assertIn(rel, diff.stdout)
        self.build("--write")
        self.build("--check")

        claude_agent = (self.dist / "claude-code/agents/haiku-explorer.md").read_text(encoding="utf-8")
        self.assertIn("model: claude-haiku-5-6\neffort: high\n", claude_agent)
        claude_skill = (self.dist / "claude-code/skills/delegate-exploration/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Haiku 5.5 / high を使うため", claude_skill)

        codex_agent = tomllib.loads((self.dist / "codex/agents/luna-explorer.toml").read_text(encoding="utf-8"))
        self.assertEqual(codex_agent["model"], "gpt-6.1-luna")
        self.assertEqual(codex_agent["model_reasoning_effort"], "high")
        codex_skill = (self.dist / "codex/skills/delegate-exploration/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("モデル `gpt-6.1-luna` と推論レベル `high`", codex_skill)

        ag_agent = (self.dist / "antigravity/agents/delegate-explorer.md").read_text(encoding="utf-8")
        self.assertIn("model: flash_lite\n", ag_agent)
        ag_skill = (self.dist / "antigravity/skills/delegate-exploration/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("定義の `flash_lite` を使うため `Model` 引数は省略する", ag_skill)
        self.assertIn('`research` サブエージェント（`Model: "flash"`）', ag_skill)

        # review_providers.py 連動変更が root_mapped エージェントへ追従すること
        providers_file = self.repo / "scripts/review_providers.py"
        orig_providers = providers_file.read_text(encoding="utf-8")
        updated_providers = (
            orig_providers
            .replace('_FABLE_MODEL = "claude-fable-5-2"', '_FABLE_MODEL = "claude-fable-5-3"')
            .replace('_OPUS_MODEL = "claude-opus-5-5"', '_OPUS_MODEL = "claude-opus-5-6"')
            .replace('_SONNET_MODEL = "claude-sonnet-5-5"', '_SONNET_MODEL = "claude-sonnet-5-6"')
            .replace('_ASTRA_MODEL = "gpt-6.2-astra"', '_ASTRA_MODEL = "gpt-6.3-astra"')
            .replace('_SOL_MODEL = "gpt-6.2-sol"', '_SOL_MODEL = "gpt-6.3-sol"')
            .replace('"T3": EffortTarget(model, "high"),', '"T3": EffortTarget(model, "xhigh"),')
        )
        providers_file.write_text(updated_providers, encoding="utf-8")
        review_diff = self.build("--check", check=False)
        self.assertNotEqual(review_diff.returncode, 0)
        self.assertIn("dist/claude-code/agents/fable-reviewer.md", review_diff.stdout)
        self.assertIn("dist/claude-code/agents/opus-reviewer.md", review_diff.stdout)
        self.assertIn("dist/claude-code/agents/sonnet-reviewer.md", review_diff.stdout)
        self.assertIn("dist/codex/agents/astra-reviewer.toml", review_diff.stdout)
        self.assertIn("dist/codex/agents/sol-reviewer.toml", review_diff.stdout)
        self.build("--write")
        self.build("--check")
        fable_dist = (self.dist / "claude-code/agents/fable-reviewer.md").read_text(encoding="utf-8")
        self.assertIn("model: claude-fable-5-3\neffort: xhigh\n", fable_dist)
        opus_dist = (self.dist / "claude-code/agents/opus-reviewer.md").read_text(encoding="utf-8")
        self.assertIn("model: claude-opus-5-6\neffort: xhigh\n", opus_dist)
        sonnet_dist = (self.dist / "claude-code/agents/sonnet-reviewer.md").read_text(encoding="utf-8")
        self.assertIn("model: claude-sonnet-5-6\neffort: xhigh\n", sonnet_dist)
        astra_dist = tomllib.loads((self.dist / "codex/agents/astra-reviewer.toml").read_text(encoding="utf-8"))
        self.assertEqual(astra_dist["model"], "gpt-6.3-astra")
        self.assertEqual(astra_dist["model_reasoning_effort"], "xhigh")
        sol_dist = tomllib.loads((self.dist / "codex/agents/sol-reviewer.toml").read_text(encoding="utf-8"))
        self.assertEqual(sol_dist["model"], "gpt-6.3-sol")
        self.assertEqual(sol_dist["model_reasoning_effort"], "xhigh")

    def test_agent_sources_reject_handwritten_policy_keys_and_bad_descriptions(self):
        # Markdown ソースへの手書き 3 キー（引用付き含む）を拒否
        for rel in (
            "targets/claude-code/agents/haiku-explorer.md",
            "targets/antigravity/agents/delegate-explorer.md",
        ):
            agent_file = self.repo / rel
            orig = agent_file.read_text(encoding="utf-8")
            for injected in (
                "model: custom-model\n",
                "effort: low\n",
                "model_reasoning_effort: low\n",
                '"model": "custom-model"\n',
                "'effort': 'low'\n",
            ):
                agent_file.write_text(orig.replace("tools:", injected + "tools:", 1), encoding="utf-8")
                self._assert_build_fails_leaving_dist_untouched("--write")
            agent_file.write_text(orig, encoding="utf-8")

        # TOML ソースへの手書き 3 キーを拒否
        for rel in (
            "targets/codex/agents/luna-explorer.toml",
            "targets/codex/agents/followup-reviewer.toml",
        ):
            agent_file = self.repo / rel
            orig = agent_file.read_text(encoding="utf-8")
            for injected in (
                'model = "gpt-6-luna"\n',
                'effort = "max"\n',
                'model_reasoning_effort = "max"\n',
            ):
                agent_file.write_text(orig.replace('name = "', injected + 'name = "', 1), encoding="utf-8")
                self._assert_build_fails_leaving_dist_untouched("--write")
            agent_file.write_text(orig, encoding="utf-8")

        # Markdown 複数行 description（| / > / インデント継続）の拒否
        md_agent = self.repo / "targets/claude-code/agents/haiku-explorer.md"
        orig_md = md_agent.read_text(encoding="utf-8")
        for bad_desc in (
            "description: |\n  複数行の説明\n",
            "description: >\n  折り返し説明\n",
            "description: 1行目\n  2行目継続\n",
        ):
            replaced = re.sub(r"(?m)^description: .*\n", bad_desc, orig_md, count=1)
            md_agent.write_text(replaced, encoding="utf-8")
            self._assert_build_fails_leaving_dist_untouched("--write")
        md_agent.write_text(orig_md, encoding="utf-8")

        # TOML 複数行 description や [table] 後の description を拒否
        toml_agent = self.repo / "targets/codex/agents/luna-explorer.toml"
        orig_toml = toml_agent.read_text(encoding="utf-8")
        toml_agent.write_text(
            re.sub(r'(?m)^description = ".*"\n', 'description = """\n複数行\n"""\n', orig_toml, count=1),
            encoding="utf-8",
        )
        self._assert_build_fails_leaving_dist_untouched("--write")
        toml_agent.write_text(orig_toml, encoding="utf-8")

    def test_agent_policy_manifest_validation_errors(self):
        policy_file = self.repo / "targets/agent-policies.toml"
        orig_policy = policy_file.read_text(encoding="utf-8")

        invalid_mutations = [
            # inherit に model / effort 指定
            orig_policy.replace(
                'claude-code = { agent = "followup-reviewer", mode = "inherit" }',
                'claude-code = { agent = "followup-reviewer", mode = "inherit", model = "inherit" }',
            ),
            orig_policy.replace(
                'codex       = { agent = "followup-reviewer", mode = "inherit" }',
                'codex       = { agent = "followup-reviewer", mode = "inherit", effort = "high" }',
            ),
            # Antigravity に effort 指定
            orig_policy.replace(
                'antigravity = { agent = "delegate-explorer", mode = "fixed", model = "flash" }',
                'antigravity = { agent = "delegate-explorer", mode = "fixed", model = "flash", effort = "high" }',
            ),
            # followup-reviewer 以外に inherit
            orig_policy.replace(
                'antigravity = { agent = "delegate-explorer", mode = "fixed", model = "flash" }',
                'antigravity = { agent = "delegate-explorer", mode = "inherit" }',
            ),
            # 同一製品内で agent 名重複
            orig_policy.replace(
                'agent = "haiku-checker"',
                'agent = "haiku-explorer"',
            ),
            # root_mapped の不正 reviewer / 製品不一致 / 不正 default_tier
            orig_policy.replace('reviewer = "fable"', 'reviewer = "unknown"'),
            orig_policy.replace('reviewer = "opus"', 'reviewer = "unknown"'),
            orig_policy.replace('reviewer = "opus"', 'reviewer = "carbon"'),
            orig_policy.replace('reviewer = "astra"', 'reviewer = "opus"'),
            orig_policy.replace('default_tier = "T3"', 'default_tier = "T4"'),
            orig_policy.replace('default_tier = "T3"', 'default_tier = "T9"'),
        ]
        for mutated in invalid_mutations:
            policy_file.write_text(mutated, encoding="utf-8")
            self._assert_build_fails_leaving_dist_untouched("--write")
        policy_file.write_text(orig_policy, encoding="utf-8")

        # 未登録ソースエージェントの拒否
        extra_agent = self.repo / "targets/antigravity/agents/extra-agent.md"
        extra_agent.write_text(
            "---\nname: extra-agent\ndescription: テスト用の未登録エージェント\nsubagent: true\nmainAgent: false\n---\n\n本文\n",
            encoding="utf-8",
        )
        self._assert_build_fails_leaving_dist_untouched("--write")
        extra_agent.unlink()

        # 余剰マニフェスト（ソース欠損）の拒否
        missing_agent = self.repo / "targets/claude-code/agents/haiku-explorer.md"
        missing_backup = missing_agent.read_bytes()
        missing_agent.unlink()
        self._assert_build_fails_leaving_dist_untouched("--write")
        missing_agent.write_bytes(missing_backup)

    def test_agent_placeholders_and_isolated_target_build(self):
        codex_exec = self.repo / "targets/codex/skills/delegate-exploration/execution.md"
        orig_codex_exec = codex_exec.read_text(encoding="utf-8")
        # 他製品エージェント・別スキルエージェント・誤記プレースホルダ
        for bad_snippet in (
            "{{agent_model:haiku-explorer}}",
            "{{agent_model:luna-checker}}",
            "{{agent-model:luna-explorer}}",
        ):
            codex_exec.write_text(orig_codex_exec + f"\n{bad_snippet}\n", encoding="utf-8")
            self._assert_build_fails_leaving_dist_untouched("--write")
        codex_exec.write_text(orig_codex_exec, encoding="utf-8")

        # inherit や effort=None へのプレースホルダ拒否
        codex_review_exec = self.repo / "targets/codex/skills/review-plan/execution.md"
        orig_review_exec = codex_review_exec.read_text(encoding="utf-8")
        codex_review_exec.write_text(orig_review_exec + "\n{{agent_model:followup-reviewer}}\n", encoding="utf-8")
        self._assert_build_fails_leaving_dist_untouched("--write")
        codex_review_exec.write_text(orig_review_exec, encoding="utf-8")

        ag_exec = self.repo / "targets/antigravity/skills/delegate-exploration/execution.md"
        orig_ag_exec = ag_exec.read_text(encoding="utf-8")
        ag_exec.write_text(orig_ag_exec + "\n{{agent_effort:delegate-explorer}}\n", encoding="utf-8")
        self._assert_build_fails_leaving_dist_untouched("--write")
        ag_exec.write_text(orig_ag_exec, encoding="utf-8")

        # 他ファイル（definition.md / settings.toml / agents）への未展開・漏出拒否
        defn = self.repo / "skills/delegate-exploration/definition.md"
        orig_defn = defn.read_text(encoding="utf-8")
        defn.write_text(orig_defn.replace("{{execution}}", "{{agent_model:haiku-explorer}}\n\n{{execution}}"), encoding="utf-8")
        self._assert_build_fails_leaving_dist_untouched("--write")
        defn.write_text(orig_defn, encoding="utf-8")

        settings = self.repo / "targets/codex/skills/delegate-exploration/settings.toml"
        orig_settings = settings.read_text(encoding="utf-8")
        settings.write_text(orig_settings.replace('short_description = "', 'short_description = "{{agent_model:luna-explorer}} '), encoding="utf-8")
        self._assert_build_fails_leaving_dist_untouched("--write")
        settings.write_text(orig_settings, encoding="utf-8")

        # --target codex 単独ビルド時は Claude 側ソース欠損で止まらず、--target claude-code は失敗して dist/ を無傷に保つ
        claude_agent = self.repo / "targets/claude-code/agents/haiku-explorer.md"
        claude_backup = claude_agent.read_bytes()
        claude_agent.unlink()
        self.build("--check", "--target", "codex")
        self.build("--write", "--target", "codex")
        self._assert_build_fails_leaving_dist_untouched("--write", "--target", "claude-code")
        claude_agent.write_bytes(claude_backup)
        self.build("--check")

        # 非 Markdown 資材（assets/*.json）への未展開プレースホルダ混入も拒否すること
        asset_file = self.repo / "skills/reorder-declarations/assets/sample.json"
        asset_file.parent.mkdir(parents=True, exist_ok=True)
        asset_file.write_text('{"model": "{{agent_model:haiku-explorer}}"}\n', encoding="utf-8")
        self._assert_build_fails_leaving_dist_untouched("--write")
        asset_file.unlink()

        # Markdown の厳格境界検査（空行挟み継続行・YAML 明示キー '?'・CRLF・未閉鎖引用符・引用込み 121 文字・Antigravity 必須項目欠損）
        ag_agent = self.repo / "targets/antigravity/agents/delegate-checker.md"
        orig_ag_agent = ag_agent.read_bytes()
        bad_md_cases = (
            orig_ag_agent.decode("utf-8").replace("\nsubagent: true\n", "\n\n  続きの説明\nsubagent: true\n").encode("utf-8"),
            orig_ag_agent.decode("utf-8").replace("subagent: true\n", "? model\nsubagent: true\n").encode("utf-8"),
            orig_ag_agent.decode("utf-8").replace("\n", "\r\n").encode("utf-8"),
            orig_ag_agent.decode("utf-8").replace(
                "description: delegate-verification から呼ばれ、指定範囲のテストやログを確認し、失敗箇所と原因の見立てを返す",
                'description: "閉じ忘れの説明',
            ).encode("utf-8"),
            orig_ag_agent.decode("utf-8").replace("subagent: true\n", "").encode("utf-8"),
            orig_ag_agent.decode("utf-8").replace("mainAgent: false\n", "mainAgent: false\nmainAgent: true\n").encode("utf-8"),
            orig_ag_agent.decode("utf-8").replace("subagent: true\n", '"\\u0065ffort": low\nsubagent: true\n').encode("utf-8"),
            orig_ag_agent.decode("utf-8").replace(
                "description: delegate-verification から呼ばれ、指定範囲のテストやログを確認し、失敗箇所と原因の見立てを返す",
                "description: # コメントのみ",
            ).encode("utf-8"),
            orig_ag_agent.decode("utf-8").replace("subagent: true\n", "subagent: true  \n").encode("utf-8"),
        )
        for bad_bytes in bad_md_cases:
            ag_agent.write_bytes(bad_bytes)
            self._assert_build_fails_leaving_dist_untouched("--write", "--target", "antigravity")
        ag_agent.write_bytes(orig_ag_agent)

        # Codex TOML のサブテーブル（[skills] 等）配下へのポリシーキー誤記も拒否すること
        codex_agent = self.repo / "targets/codex/agents/luna-checker.toml"
        orig_codex_agent = codex_agent.read_bytes()
        codex_agent.write_text(orig_codex_agent.decode("utf-8") + 'model = "gpt-6-luna"\n', encoding="utf-8")
        bad_subtable = self._assert_build_fails_leaving_dist_untouched("--write", "--target", "codex")
        self.assertIn("直書きしないでください", bad_subtable.stderr)
        codex_agent.write_bytes(orig_codex_agent)

        # ファイル名経由で files.txt に未展開プレースホルダが入るケースも拒否すること
        bad_named_asset = self.repo / "skills/reorder-declarations/assets/{{agent_model:x}}.json"
        bad_named_asset.parent.mkdir(parents=True, exist_ok=True)
        bad_named_asset.write_text("", encoding="utf-8")
        bad_files_txt = self._assert_build_fails_leaving_dist_untouched("--write")
        self.assertIn("未展開または不正なエージェントプレースホルダ", bad_files_txt.stderr)
        bad_named_asset.unlink()

        # サブエージェントを持たない配布先（agents/ 不在・agent-policies.toml 未登録）でもビルドできること
        no_agent_dir = self.repo / "targets/minimal-tool"
        no_agent_dir.mkdir(parents=True)
        (no_agent_dir / "target.toml").write_text(
            'id = "minimal-tool"\n'
            'alias = "minimal-tool"\n'
            'display_name = "Minimal Tool"\n'
            'format = "agent-skills"\n'
            'include_skills = ["report-in-japanese"]\n'
            '\n'
            '[skills]\n'
            'default = ".minimal"\n'
            'subdir = "skills"\n'
            '\n'
            '[agents]\n'
            'default = ".minimal"\n'
            'subdir = "agents"\n',
            encoding="utf-8",
        )
        self.build("--write", "--target", "minimal-tool")
        self.assertTrue((self.dist / "minimal-tool/skills/report-in-japanese/SKILL.md").is_file())
        self.assertFalse((self.dist / "minimal-tool/agents").exists())
        shutil.rmtree(no_agent_dir)
        shutil.rmtree(self.dist / "minimal-tool")
        self.build("--write")
        self.build("--check")

    def test_build_default_warns_on_style_and_strict_fails(self):
        exec_md = self.repo / "targets/antigravity/skills/review-plan/execution.md"
        exec_md.write_text(
            exec_md.read_text(encoding="utf-8") + "\n```bash\nagent-skills review help && echo ok\n```\n",
            encoding="utf-8",
        )
        env = {**os.environ, "PYTHONSAFEPATH": "1"}
        default_res = run(sys.executable, "-B", self.repo / "scripts/build-skills.py", "--write", cwd=self.repo, env=env, check=False)
        self.assertEqual(default_res.returncode, 0, default_res.stderr)
        self.assertIn("警告:", default_res.stderr)

        strict_res = run(
            sys.executable, "-B", self.repo / "scripts/build-skills.py", "--check", "--strict", cwd=self.repo, env=env, check=False
        )
        self.assertNotEqual(strict_res.returncode, 0)


if __name__ == "__main__":
    unittest.main()
