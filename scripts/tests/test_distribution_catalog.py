"""配布物の公開カタログ、リンク経由の実行場所、パッケージ構成を確認する。"""
import json
import os
from pathlib import Path
import re
import sys
import tomllib
import unittest

from _distribution_base import DistributionTestCase
from _helpers import REPO_ROOT as ROOT, init_git_repo, run_cmd as run, write_executable


class DistributionCatalog(DistributionTestCase):
    def test_changes_review_packages_the_runner_for_each_client(self):
        for target in ("claude-code", "codex", "antigravity", "opencode"):
            profile = self.repo / "targets" / target / "target.toml"
            profile.write_text('include_skills = ["review-code-changes"]\n' + profile.read_text())
        self.build("--write")
        project = init_git_repo(self.workspace / "project")
        (project / "example.txt").write_text("単体で準備する\n")
        env = {**os.environ, "XDG_CONFIG_HOME": str(self.workspace / "config")}
        for target in ("claude-code", "codex", "antigravity", "opencode"):
            skills = self.dist / target / "skills"
            self.assertEqual([entry.name for entry in skills.iterdir()], ["review-code-changes"])
            package = skills / "review-code-changes"
            if target == "codex":
                for agent in ("astra-reviewer.toml", "followup-reviewer.toml"):
                    self.assertTrue((self.dist / target / "agents" / agent).is_file())
                for retired_agent in ("terra-reviewer.toml", "sol-reviewer.toml"):
                    self.assertFalse((self.dist / target / "agents" / retired_agent).exists())
                review_skill_md = (package / "SKILL.md").read_text(encoding="utf-8")
                self.assertIn("未設定時の担当は Astra", review_skill_md)
                self.assertNotIn("--root-model", review_skill_md)
                review_settings = tomllib.loads((self.repo / "targets/codex/skills/review-code-changes/settings.toml").read_text(encoding="utf-8"))
                self.assertEqual(review_settings["agents"], ["astra-reviewer.toml", "followup-reviewer.toml"])
            if target == "claude-code":
                for agent in ("opus-reviewer.md", "followup-reviewer.md"):
                    self.assertTrue((self.dist / target / "agents" / agent).is_file())
                self.assertFalse((self.dist / target / "agents/fable-reviewer.md").exists())
                review_skill_md = (package / "SKILL.md").read_text(encoding="utf-8")
                self.assertIn("未設定時の担当は Opus", review_skill_md)
                self.assertNotIn("--root-model", review_skill_md)
                review_settings = tomllib.loads((self.repo / "targets/claude-code/skills/review-code-changes/settings.toml").read_text(encoding="utf-8"))
                self.assertEqual(review_settings["agents"], ["opus-reviewer.md", "followup-reviewer.md"])
            if target == "antigravity":
                self.assertTrue((self.dist / target / "agents/followup-reviewer.md").is_file())
                review_skill_md = (package / "SKILL.md").read_text(encoding="utf-8")
                self.assertIn("未設定時の担当は Neon", review_skill_md)
                self.assertIn("--root-model", review_skill_md)
            if target == "opencode":
                self.assertTrue((self.dist / target / "agents/followup-reviewer.md").is_file())
                review_skill_md = (package / "SKILL.md").read_text(encoding="utf-8")
                self.assertIn("未設定・外部 CLI 未ログイン時の既定担当は `root`（親モデル継承・読み取り専用の `followup-reviewer` 1 体）", review_skill_md)
                review_settings = tomllib.loads((self.repo / "targets/opencode/skills/review-code-changes/settings.toml").read_text(encoding="utf-8"))
                self.assertEqual(review_settings["agents"], ["followup-reviewer.md"])
            self.assertTrue((package / "assets/review-prompt.md").is_file())
            self.assertTrue((package / "assets/followup-prompt.md").is_file())
            self.assertFalse((self.dist / target / "rules/agent-skills.md").exists())
            review_script = (
                package / "scripts/review.py"
                if target == "claude-code"
                else self.repo / "scripts/review.py"
            )
            if target != "claude-code":
                self.assertFalse((package / "scripts/review.py").exists())
            created = run(sys.executable, "-I", "-S", "-B", review_script,
                          "new-run", "--product", target, "review-code-changes", "smoke", cwd=self.workspace, env=env)
            folder = Path(created.stdout.strip())
            self.assertEqual(folder.parent, self.repo / f"artifacts/review-code-changes/{target}")
            expected_default = {
                "claude-code": ["opus"],
                "codex": ["astra"],
                "antigravity": ["neon"],
                "opencode": ["root"],
            }[target]
            self.assertEqual(json.loads((folder / "run.json").read_text(encoding="utf-8"))["reviewers"], expected_default)
            (folder / "requirements.md").write_text("R1: 配布する\n")
            run(sys.executable, "-I", "-S", "-B", review_script,
                "prepare", folder, "--cd", project, "--uncommitted", env=env)
            prompt = (folder / "prompt.md").read_text()
            self.assertIn("# 実装・設計適合レビュー", prompt)
            self.assertIn("materials/diff.patch", prompt)
            self.assertIn("単体で準備する", (folder / "materials/diff.patch").read_text())

    def test_only_magi_suggestion_is_implicit(self):
        for product in ("claude-code", "codex", "antigravity", "opencode"):
            with self.subTest(product=product):
                skills = self.dist / product / "skills"
                self.assertFalse((skills / "review-implementation-approach").exists())
                suggestion = skills / "suggest-magi-planning"
                offer = (suggestion / "SKILL.md").read_text()
                self.assertIn("同じ判断につき一度だけ", offer)
                self.assertIn("明示指定が必要", offer)
                self.assertIn("自然言語だけなら呼び出し方を案内して待つ", offer)
                self.assertIn("辞退", offer)
                self.assertIn("CLI の実行・担当の起動は行わない", offer)
                self.assertIn("Codex は `$magi-planning`", offer)
                self.assertIn("Claude Code・Antigravity・OpenCode は `/magi-planning`", offer)
                self.assertIn("2 ラウンド", offer)
                self.assertIn("評決のみ", offer)
                self.assertNotIn("allowed-tools:", offer)
                self.assertNotIn("agent-skills magi", offer)
                self.assertNotIn("magi.py", offer)
                self.assertFalse((suggestion / "scripts").exists())

                planning = (skills / "magi-planning/SKILL.md").read_text()
                self.assertNotIn("同じ判断につき一度だけ", planning)
                self.assertIn("共有範囲を守る", planning)
                self.assertIn("3 者全員", planning)
                self.assertIn("評決後に一度だけ", planning)
                self.assertIn("candidate_map", planning)
                self.assertIn("相互批評", planning)
                self.assertIn("--from-run", planning)
                self.assertIn("このターンで停止する（コード変更には進まない）", planning)
                self.assertIn("安全・データ損失・復旧", planning)
                self.assertIn("不採用でも", planning)
                self.assertLess(planning.index("安全・データ損失・復旧"), planning.index("- **次の選択**"))
                self.assertNotIn("Bash(", planning.split("---\n", 2)[1])
                self.assertFalse((skills / "magi-vote").exists())
                for prompt in ("planning-prompt.md", "vote-prompt.md"):
                    self.assertTrue((skills / "magi-planning/assets" / prompt).is_file())
                for name, implicit in (("suggest-magi-planning", True), ("magi-planning", False)):
                    if product == "codex":
                        ui = (skills / name / "agents/openai.yaml").read_text()
                        self.assertIn("allow_implicit_invocation: " + str(implicit).lower(), ui)
                    else:
                        header = (skills / name / "SKILL.md").read_text().split("---\n", 2)[1]
                        self.assertEqual("disable-model-invocation: true" in header, not implicit)

    def test_magi_suggestion_requires_planning_but_not_the_reverse(self):
        profile = self.repo / "targets/codex/target.toml"
        original = profile.read_text()
        profile.write_text('include_skills = ["suggest-magi-planning"]\n' + original)
        result = self._assert_build_fails_leaving_dist_untouched("--write")
        self.assertIn("不正な依存先: ['magi-planning']", result.stderr)

        profile.write_text('include_skills = ["magi-planning"]\n' + original)
        self.build("--write")
        skills = self.dist / "codex/skills"
        self.assertEqual({p.name for p in skills.iterdir()}, {"magi-planning"})
        self.assertTrue((skills / "magi-planning/assets/vote-prompt.md").is_file())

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
            if target in ("claude-code", "antigravity", "opencode"):
                self.assertEqual("disable-model-invocation: true" in skill.read_text().split("---\n", 2)[1], manual)
            if target == "codex":
                config = (skill.parent / "agents/openai.yaml").read_text()
                self.assertIn("$" + name, config)
                implicit = "false" if manual else "true"
                self.assertIn(f"policy:\n  allow_implicit_invocation: {implicit}", config)
        self.assertEqual(listed, found)
        cfg_settings = tomllib.loads((self.repo / "targets/claude-code/skills/configure-reviews/settings.toml").read_text(encoding="utf-8"))
        self.assertEqual(cfg_settings["agents"], ["opus-reviewer.md"])
        cfg_skill_md = (self.dist / "claude-code/skills/configure-reviews/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("opus-reviewer", cfg_skill_md)
        self.assertNotIn("sonnet-reviewer", cfg_skill_md)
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
                if agent.stem.endswith(("-reviewer", "-planner")):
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
        self.assertEqual(manual, 15)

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
        auth_log = self.workspace / "gh-auth.log"
        write_executable(
            self.workspace / "gh",
            '#!/bin/sh\n'
            'if [ "$1" = auth ]; then\n'
            '  printf "auth\\n" >> "$AUTH_LOG"\n'
            '  exit "$AUTH_STATUS"\n'
            'fi\n'
            'if [ "${API_FAIL:-0}" != "0" ]; then\n'
            '  echo "graphql server error" >&2\n'
            '  exit "${API_FAIL}"\n'
            'fi\n'
            'if [ "$AUTH_STATUS" != "0" ]; then\n'
            '  echo "not logged in" >&2\n'
            '  exit 1\n'
            'fi\n'
            'printf "%s\\n" "$@"\n',
        )
        env = {**os.environ, "PATH": str(self.workspace) + os.pathsep + os.environ["PATH"], "AUTH_LOG": str(auth_log)}
        for target in ("claude-code", "codex", "antigravity", "opencode"):
            with self.subTest(target=target):
                auth_log.unlink(missing_ok=True)
                entry = self.dist / target / "skills/list-github-todos/scripts/github-todo.sh"
                query = run("bash", entry, "repo:example/test", env={**env, "AUTH_STATUS": "0"})
                self.assertIn("repo:example/test", query.stdout)
                self.assertFalse(auth_log.exists(), "正常系では事前 gh auth status を呼ばない")
                failed = run("bash", entry, env={**env, "AUTH_STATUS": "1"}, check=False)
                self.assertEqual(failed.returncode, 1)
                self.assertEqual(failed.stderr.strip(), "gh が未ログインです。`gh auth login` を実行してください。")
                self.assertTrue(auth_log.exists(), "失敗時は gh auth status で未ログイン判定する")
                auth_log.unlink(missing_ok=True)
                api_err = run("bash", entry, env={**env, "AUTH_STATUS": "0", "API_FAIL": "2"}, check=False)
                self.assertEqual(api_err.returncode, 2)
                self.assertIn("graphql server error", api_err.stderr)
                self.assertNotIn("未ログイン", api_err.stderr)

    def test_git_pr_state_skips_precheck_on_success_and_classifies_failures(self):
        git_dir = init_git_repo(self.workspace / "pr-repo", branch="feat")

        auth_log = self.workspace / "pr-auth.log"
        write_executable(
            self.workspace / "gh",
            '#!/bin/sh\n'
            'if [ "$1" = auth ]; then\n'
            '  printf "auth\\n" >> "$AUTH_LOG"\n'
            '  exit "$AUTH_STATUS"\n'
            'fi\n'
            'case "$PR_MODE" in\n'
            '  ok) echo "- PR: [#1 title](https://example.invalid/pr/1)（OPEN）"; exit 0 ;;\n'
            '  none) echo "no pull requests found for branch \\"feat\\"" >&2; exit 1 ;;\n'
            '  *) echo "network error" >&2; exit 1 ;;\n'
            'esac\n',
        )
        entry = self.dist / "claude-code/skills/suggest-next-step/scripts/git-pr-state.sh"
        base_env = {**os.environ, "PATH": str(self.workspace) + os.pathsep + os.environ["PATH"], "AUTH_LOG": str(auth_log)}

        auth_log.unlink(missing_ok=True)
        ok_res = run("bash", entry, cwd=git_dir, env={**base_env, "PR_MODE": "ok", "AUTH_STATUS": "0"})
        self.assertIn("- PR: [#1 title]", ok_res.stdout)
        self.assertFalse(auth_log.exists(), "正常系では事前 gh auth status を呼ばない")

        auth_log.unlink(missing_ok=True)
        none_res = run("bash", entry, cwd=git_dir, env={**base_env, "PR_MODE": "none", "AUTH_STATUS": "0"})
        self.assertIn("- PR: なし", none_res.stdout)
        self.assertFalse(auth_log.exists(), "PR なしでも gh auth status を呼ばない")

        auth_log.unlink(missing_ok=True)
        unauth_res = run("bash", entry, cwd=git_dir, env={**base_env, "PR_MODE": "err", "AUTH_STATUS": "1"})
        self.assertIn("gh が未導入または未ログイン", unauth_res.stdout)
        self.assertTrue(auth_log.exists())

        auth_log.unlink(missing_ok=True)
        err_res = run("bash", entry, cwd=git_dir, env={**base_env, "PR_MODE": "err", "AUTH_STATUS": "0"})
        self.assertIn("GitHub から取得できませんでした", err_res.stdout)
        self.assertTrue(auth_log.exists())

    def test_refactor_codebase_links_step_skills_without_workflow_script(self):
        link = self.workspace / "refactor-codebase"
        link.symlink_to(self.dist / "codex/skills/refactor-codebase")
        self.assertFalse((link / "scripts/workflow.py").exists())
        step = link.resolve().parent / "reorder-declarations"
        self.assertTrue((step / "SKILL.md").is_file())
        self.assertTrue((step / "references/refactoring.md").is_file())
        self.build("--check")

    def test_dist_excludes_retired_reviewers(self):
        always_retired = re.compile(
            r"(?<![A-Za-z0-9_])(?:terra|gpt-6\.1-terra|terra-reviewer|gpt-6\.2(?:-sol)?|sol-reviewer|sol-planner|run_hydrogen|fable-reviewer)(?![A-Za-z0-9_])",
            re.IGNORECASE,
        )
        magi_allowed_models = re.compile(
            r"(?<![A-Za-z0-9_])(?:claude-fable-5-2|gemini-4-carbon)(?![A-Za-z0-9_])",
            re.IGNORECASE,
        )
        # .py には Root 系統判定（resolve_root_family / INPUT_EFFORT_TIERS）で sol・fable・carbon が残るため、
        # スクリプト以外の配布物（SKILL.md / references / agents / yaml 等）で単体残存を禁止する。
        # MAGI スキル（magi-planning / fable-planner.md）に限り fable・carbon・各モデル ID を許可する。
        magi_allowed_non_py = re.compile(r"(?<![A-Za-z0-9_])(?:fable|carbon)(?![A-Za-z0-9_])", re.IGNORECASE)
        retired_non_py = re.compile(r"(?<![A-Za-z0-9_])sol(?![A-Za-z0-9_])", re.IGNORECASE)

        def is_magi_path(rel: str) -> bool:
            if rel == "dist/claude-code/agents/fable-planner.md":
                return True
            return bool(re.fullmatch(r"dist/[^/]+/skills/magi-planning(?:/.*)?", rel))

        def is_magi_files_txt_line(line: str) -> bool:
            return line == "agents/fable-planner.md" or line.startswith("skills/magi-planning/")

        hits = []
        for path in sorted((ROOT / "dist").rglob("*")):
            rel = path.relative_to(ROOT).as_posix()
            self.assertNotIn("review-implementation-approach", rel)
            path_matches = always_retired.findall(rel)
            if not is_magi_path(rel):
                path_matches.extend(magi_allowed_models.findall(rel))
            if path_matches:
                hits.append(f"{rel} (path): {sorted(set(path_matches))}")
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            if path.suffix != ".py":
                self.assertNotIn("review-implementation-approach", text, rel)
                self.assertNotIn("magi-vote", text, rel)
            if re.fullmatch(r"dist/[^/]+/files\.txt", rel):
                for line_no, line in enumerate(text.splitlines(), start=1):
                    line_matches = always_retired.findall(line)
                    line_matches.extend(retired_non_py.findall(line))
                    if not is_magi_files_txt_line(line):
                        line_matches.extend(magi_allowed_models.findall(line))
                        line_matches.extend(magi_allowed_non_py.findall(line))
                    if line_matches:
                        hits.append(f"{rel}:{line_no}: {sorted(set(line_matches))}")
                continue
            matches = always_retired.findall(text)
            if path.suffix != ".py":
                matches.extend(retired_non_py.findall(text))
            if not is_magi_path(rel):
                matches.extend(magi_allowed_models.findall(text))
                if path.suffix != ".py":
                    matches.extend(magi_allowed_non_py.findall(text))
            if matches:
                hits.append(f"{rel}: {sorted(set(matches))}")
        self.assertEqual(hits, [], "配布物に廃止済みの担当・委任方式が残っています:\n" + "\n".join(hits))


if __name__ == "__main__":
    unittest.main()
