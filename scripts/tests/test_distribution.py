"""配布物の再現性、公開入口、リンク経由の実行場所を確認する。"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[2]


def run(*args, cwd=None, check=True, env=None):
    result = subprocess.run([str(arg) for arg in args], cwd=cwd, capture_output=True, text=True, env=env)
    if check and result.returncode:
        raise AssertionError(f"{args}: {result.stdout}\n{result.stderr}")
    return result


class Distribution(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="agent-skills-test-")
        self.addCleanup(self.temp.cleanup)
        self.workspace = Path(self.temp.name).resolve()
        self.repo = self.workspace / "skill sources"
        for directory in ("skills", "targets", "scripts", "references", "rules"):
            shutil.copytree(ROOT / directory, self.repo / directory)
        shutil.copy2(ROOT / ".agent-skills-root", self.repo)
        self.build("--write")
        self.dist = self.repo / "dist"

    def build(self, *args, check=True):
        return run(sys.executable, "-B", self.repo / "scripts/build-skills.py", *args, check=check)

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
                for agent in ("astra-reviewer.toml", "followup-reviewer.toml"):
                    self.assertTrue((self.dist / target / "agents" / agent).is_file())
                self.assertFalse((self.dist / target / "agents/sol-reviewer.toml").exists())
                self.assertFalse((self.dist / target / "agents/terra-reviewer.toml").exists())
            if target == "claude-code":
                for agent in ("opus-reviewer.md", "followup-reviewer.md"):
                    self.assertTrue((self.dist / target / "agents" / agent).is_file())
                self.assertFalse((self.dist / target / "agents/fable-reviewer.md").exists())
            if target == "antigravity":
                self.assertTrue((self.dist / target / "agents/followup-reviewer.md").is_file())
            self.assertTrue((package / "assets/review-prompt.md").is_file())
            self.assertTrue((package / "assets/followup-prompt.md").is_file())
            self.assertFalse((self.dist / target / "rules/agent-skills.md").exists())
            created = run(sys.executable, "-I", "-S", "-B", package / "scripts/review.py",
                          "new-run", "--product", target, "review-plan", "smoke", cwd=self.workspace, env=env)
            folder = Path(created.stdout.strip())
            self.assertEqual(folder.parent, self.repo / f"artifacts/review-plan/{target}")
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
        self.assertEqual(len(packages), 22)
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

    def test_cleanup_step_five_from_public_link(self):
        project = self.workspace / "project"
        project.mkdir()
        run("git", "init", "-q", cwd=project)
        run("git", "-c", "user.name=test", "-c", "user.email=test@example.invalid",
            "-c", "commit.gpgSign=false", "commit", "-q", "--allow-empty", "-m", "initial", cwd=project)
        link = self.workspace / "refactor-codebase"
        link.symlink_to(self.dist / "codex/skills/refactor-codebase")
        output = run(sys.executable, "-I", "-S", "-B", link / "scripts/workflow.py",
                     "start", "--product", "codex", "--steps", "5", "smoke", cwd=project)
        runs = list((self.repo / "artifacts/refactor-codebase/codex").glob("*/progress.json"))
        self.assertEqual(len(runs), 1, output.stdout)
        self.assertEqual(json.loads(runs[0].read_text())["steps"]["5"]["name"], "reorder-declarations")
        step = link.resolve().parent / "reorder-declarations"
        self.assertTrue((step / "SKILL.md").is_file())
        self.assertTrue((step / "references/refactoring.md").is_file())
        command = [sys.executable, "-I", "-S", "-B", link / "scripts/workflow.py"]
        folder = runs[0].parent
        checks = {"unit": {"status": "passed"}}
        check_file = folder / "checks.json"
        check_file.write_text(json.dumps(checks))
        run(*command, "baseline", folder, check_file, cwd=project)
        run(*command, "begin", folder, "5", cwd=project)
        run(*command, "candidate", folder, cwd=project)
        tree = json.loads(runs[0].read_text())["steps"]["5"]["candidate"]["tree"]
        check_file.write_text(json.dumps({"tree": tree, "checks": checks}))
        run(*command, "ready", folder, check_file, "--note", "変更不要", cwd=project)
        self.assertEqual(json.loads(runs[0].read_text())["steps"]["5"]["status"], "変更不要")
        self.build("--check")

    def test_dist_excludes_retired_reviewers(self):
        retired = re.compile(
            r"(?<![A-Za-z0-9_])(?:fable|sol|neon|terra|hydrogen|claude-fable-5-2|gpt-6\.2-sol|gpt-6\.1-terra|gemini-4-neon|gemini-4-hydrogen|fable-reviewer|sol-reviewer|terra-reviewer|run_hydrogen)(?![A-Za-z0-9_])",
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
