"""全製品共通の委任規約・agy_client 契約と Antigravity のサブエージェント委任を確認する。"""
import re
import tomllib
import unittest

from _helpers import REPO_ROOT as ROOT, load_script_module


class AntigravityDelegation(unittest.TestCase):
    def test_workers_keep_their_limits_without_global_instructions(self):
        for path in (ROOT / "dist/claude-code/agents").glob("*.md"):
            header = path.read_text().split("---\n", 2)[1]
            self.assertIn("omitClaudeMd: true", header, path)
            tools = re.search(r"(?m)^tools: (.+)$", header).group(1).split(", ")
            self.assertFalse({"Agent", "Task", "Skill"}.intersection(tools), path)
        for path in (ROOT / "dist/codex/agents").glob("*.toml"):
            agent = tomllib.loads(path.read_text())
            self.assertFalse(agent["skills"]["include_instructions"], path)
            if path.stem.startswith("luna-"):
                self.assertIn("再委任", agent["developer_instructions"], path)
        for path in (ROOT / "dist/antigravity/agents").glob("*.md"):
            text = path.read_text()
            self.assertIn("再委任", text, path)
            self.assertNotIn("invoke_subagent", text.split("---\n", 2)[1], path)

    def test_shared_scripts_and_antigravity_agents_are_unified(self):
        expected_ag_agents = {
            "delegate-codebase-exploration": ["delegate-explorer.md"],
            "delegate-implementation": ["delegate-implementer.md"],
            "delegate-automated-checks": ["delegate-checker.md"],
        }
        impl_meta = tomllib.loads((ROOT / "skills/delegate-implementation/definition.md").read_text().split("+++\n", 2)[1])
        self.assertNotIn("shared_scripts", impl_meta)
        self.assertNotIn("host_commands", impl_meta)
        self.assertIn("review-code-changes", impl_meta["requires"])
        for target in ("claude-code", "codex"):
            impl_settings = tomllib.loads((ROOT / f"targets/{target}/skills/delegate-implementation/settings.toml").read_text())
            self.assertTrue({"git_state.py", "worktree.py"}.issubset(set(impl_settings["shared_scripts"])))
            self.assertEqual(impl_settings["host_commands"], ["scripts/worktree.py"])
        for skill, agents in expected_ag_agents.items():
            settings = tomllib.loads((ROOT / f"targets/antigravity/skills/{skill}/settings.toml").read_text())
            self.assertEqual(settings["agents"], agents)
            self.assertNotIn("shared_scripts", settings)
            self.assertNotIn("host_commands", settings)
            for agent in agents:
                self.assertTrue((ROOT / "targets/antigravity/agents" / agent).is_file())
        self.assertFalse((ROOT / "targets/antigravity/scripts/run_hydrogen.py").exists())
        self.assertFalse((ROOT / "targets/antigravity/references/hydrogen.md").exists())

    def test_antigravity_instructions_use_tiered_custom_subagents(self):
        expected_models = {
            "delegate-explorer": "flash",
            "delegate-checker": "flash",
            "delegate-implementer": "pro",
        }
        expected_tools = {
            "delegate-explorer": ["read_file", "run_command", "manage_task", "send_message"],
            "delegate-checker": ["read_file", "run_command", "manage_task", "send_message"],
            "delegate-implementer": ["read_file", "edit_file", "write_file", "run_command", "manage_task", "send_message"],
        }
        for agent_name, tools in expected_tools.items():
            src_path = ROOT / f"targets/antigravity/agents/{agent_name}.md"
            src_text = src_path.read_text(encoding="utf-8")
            src_frontmatter = src_text.split("---\n", 2)[1]
            self.assertIn(f"name: {agent_name}\n", src_frontmatter)
            self.assertIsNone(
                re.search(r'(?m)^["\']?(?:model|effort|model_reasoning_effort)["\']?\s*:', src_frontmatter),
                src_path,
            )
            self.assertIn("subagent: true\n", src_frontmatter)
            self.assertIn("mainAgent: false\n", src_frontmatter)
            self.assertIn("commandExecutionPolicy: sandbox\n", src_frontmatter)
            self.assertIn("--no-optional-locks", src_text)
            listed_tools = re.findall(r"(?m)^  - ([a-z_]+)$", src_frontmatter)
            self.assertEqual(listed_tools, tools)
            if agent_name != "delegate-implementer":
                self.assertNotIn("write_file", listed_tools)
                self.assertNotIn("edit_file", listed_tools)

            dist_path = ROOT / f"dist/antigravity/agents/{agent_name}.md"
            dist_text = dist_path.read_text(encoding="utf-8")
            dist_frontmatter = dist_text.split("---\n", 2)[1]
            self.assertIn(f"name: {agent_name}\n", dist_frontmatter)
            self.assertIn(f"model: {expected_models[agent_name]}\n", dist_frontmatter)
            self.assertIn("subagent: true\n", dist_frontmatter)
            self.assertIn("mainAgent: false\n", dist_frontmatter)

        for skill, agent_name, expected_ws, expected_tier in (
            ("delegate-codebase-exploration", "delegate-explorer", "inherit", "flash"),
            ("delegate-implementation", "delegate-implementer", "branch", "pro"),
            ("delegate-automated-checks", "delegate-checker", "inherit", "flash"),
        ):
            src_doc = (ROOT / f"targets/antigravity/skills/{skill}/execution.md").read_text(encoding="utf-8")
            self.assertTrue(src_doc.startswith("## Antigravity での実行\n"))
            self.assertIn("invoke_subagent", src_doc)
            self.assertIn(f'TypeName: "{agent_name}"', src_doc)
            self.assertIn(f'Workspace: "{expected_ws}"', src_doc)
            self.assertIn(f"定義の `{{{{agent_model:{agent_name}}}}}` を使うため `Model` 引数は省略する", src_doc)
            self.assertNotIn('Model: "inherit"', src_doc)
            self.assertIn("ワークスペース外", src_doc)
            self.assertNotIn("agent-skills hydrogen", src_doc)
            self.assertNotIn("references/hydrogen.md", src_doc)

            dist_doc = (ROOT / f"dist/antigravity/skills/{skill}/SKILL.md").read_text(encoding="utf-8")
            self.assertIn("## Antigravity での実行\n", dist_doc)
            self.assertIn("invoke_subagent", dist_doc)
            self.assertIn(f'TypeName: "{agent_name}"', dist_doc)
            self.assertIn(f'Workspace: "{expected_ws}"', dist_doc)
            self.assertIn(f"定義の `{expected_tier}` を使うため `Model` 引数は省略する", dist_doc)
            self.assertNotIn('Model: "inherit"', dist_doc)
            self.assertNotRegex(dist_doc, r"\{\{agent[-_]")

        implementation = (ROOT / "targets/antigravity/skills/delegate-implementation/execution.md").read_text(encoding="utf-8")
        self.assertIn("manage_subagents", implementation)
        self.assertIn("workspaceUris", implementation)
        self.assertIn("send_message", implementation)
        self.assertIn("recovery.md", implementation)
        self.assertIn("--untracked-files=all", implementation)
        self.assertIn("--no-ext-diff --no-textconv --src-prefix=a/ --dst-prefix=b/", implementation)
        self.assertIn("破棄すると決めた場合", implementation)
        self.assertNotIn("agent-skills worktree", implementation)

        verification = (ROOT / "targets/antigravity/skills/delegate-automated-checks/execution.md").read_text(encoding="utf-8")
        self.assertNotIn("agent-skills changes", verification)
        self.assertIn("/tmp", verification)
        self.assertNotIn("$TMPDIR", verification)
        checker = (ROOT / "targets/antigravity/agents/delegate-checker.md").read_text(encoding="utf-8")
        self.assertNotIn("$TMPDIR", checker)

    def test_delegation_wording_and_apply_cleanup_across_products(self):
        refactor = (ROOT / "skills/refactor-codebase/definition.md").read_text(encoding="utf-8")
        required = tomllib.loads(refactor.split("+++\n", 2)[1])["requires"]
        delegates = ("delegate-codebase-exploration", "delegate-implementation", "delegate-automated-checks")
        dependencies = (*delegates, "review-code-changes")
        self.assertTrue(set(dependencies).issubset(required))
        self.assertNotIn("review-implementation-approach", required)
        for product in ("antigravity", "claude-code", "codex"):
            skills = ROOT / "dist" / product / "skills"
            checks = (skills / "delegate-automated-checks/SKILL.md").read_text(encoding="utf-8")
            self.assertIn("単発の短い確認は Root", checks)
            self.assertIn("指定コマンドも [種類ごとの条件](references/checks.md) に従い", checks)
            self.assertIn("git status --short", checks)
            browser = (skills / "verify-ui-in-browser/SKILL.md").read_text(encoding="utf-8")
            self.assertIn("停止・再起動する必要があれば事前にユーザーに確認する", browser)
            workflow = (skills / "refactor-codebase/SKILL.md").read_text(encoding="utf-8")
            for name in dependencies:
                self.assertIn(f"`{name}`", workflow)

        ag_skills = ROOT / "dist/antigravity/skills"
        for skill in (*delegates, "refactor-codebase"):
            path = ag_skills / skill / "SKILL.md"
            content = path.read_text(encoding="utf-8")
            for phrase in ("短い修正も含めて", "短い編集や短いテストも含めて", "単体テスト1件から",
                           "agent-skills hydrogen", "references/hydrogen.md", "agent-skills workflow"):
                self.assertNotIn(phrase, content, path)

        expected_apply = {
            "claude-code": '"${CLAUDE_SKILL_DIR}/scripts/worktree.py" apply <実行フォルダ>',
            "codex": "agent-skills worktree apply <実行フォルダ>",
        }
        for product, snippet in expected_apply.items():
            exec_text = (ROOT / f"targets/{product}/skills/delegate-implementation/execution.md").read_text(encoding="utf-8")
            self.assertIn(snippet, exec_text, f"{product} の execution.md に {snippet} がありません")
            self.assertNotIn("--cleanup", exec_text)

    def test_worker_marker_and_denial_contract_match_across_runners(self):
        review_providers = load_script_module("review_providers", ROOT / "scripts/review_providers.py")
        agy_client = load_script_module("agy_client", ROOT / "scripts/agy_client.py")

        for header in (review_providers.AGY_WORKER_HEADER, review_providers.AGY_STATIC_WORKER_HEADER):
            self.assertEqual(header.splitlines()[0], "[AGENT_SKILLS_WORKER_MODE]")
            self.assertIn("スキル発動", header)
        self.assertNotIn("invoke_subagent", review_providers.AGY_ALLOWED_TOOLS)
        self.assertEqual(agy_client.AGY_STDERR_DENIAL_RE.pattern, review_providers.AGY_STDERR_DENIAL_RE.pattern)
        self.assertEqual(agy_client.AGY_STDERR_DENIAL_RE.flags, review_providers.AGY_STDERR_DENIAL_RE.flags)
        sample_denied = [{"action": "write_file", "display_name": "Edit"}, {"action": "read_file"}, "raw"]
        self.assertEqual(agy_client.format_denied_actions(sample_denied), "write_file(Edit), read_file, raw")
        # agy_client のエッジケース（ANSI 除去・不正 UTF-8・モデル一覧・JSONL 解析・非リスト型 denied_actions 正規化）
        self.assertEqual(agy_client.strip_ansi(b"\x1b[32mgemini-4-carbon-high\x1b[0m"), "gemini-4-carbon-high")
        self.assertEqual(
            agy_client.parse_agy_model_list(b"\xff\xfe\n\x1b[32mgemini-4-carbon-high\x1b[0m\tGemini 4 Carbon\n"),
            {"\ufffd\ufffd", "gemini-4-carbon-high"},
        )
        self.assertEqual(
            agy_client.parse_json_lines(b'\xff\xfe\nnot json\n{"event":"init"}\n[]\n'),
            [{"event": "init"}],
        )
        self.assertEqual(agy_client.normalize_denied_actions({"action": "write_file"}), [{"action": "write_file"}])
        self.assertEqual(agy_client.normalize_denied_actions(None), [])
        self.assertTrue(agy_client.AGY_STDERR_DENIAL_RE.search("tool call auto-denied by policy"))
        self.assertTrue(agy_client.AGY_STEP_PERMISSION_ERROR_RE.search("Matches user-configured deny rule."))


if __name__ == "__main__":
    unittest.main()
