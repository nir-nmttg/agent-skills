"""エージェントポリシー、description、プレースホルダー、strict ビルド検証を確認する。"""
import os
import re
import shutil
import sys
import tomllib
import unittest

from _distribution_base import DistributionTestCase
from _helpers import run_cmd as run


class DistributionAgents(DistributionTestCase):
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
            "dist/claude-code/skills/delegate-codebase-exploration/SKILL.md",
            "dist/codex/agents/luna-explorer.toml",
            "dist/codex/skills/delegate-codebase-exploration/SKILL.md",
            "dist/antigravity/agents/delegate-explorer.md",
            "dist/antigravity/skills/delegate-codebase-exploration/SKILL.md",
        ):
            self.assertIn(rel, diff.stdout)
        self.build("--write")
        self.build("--check")

        claude_agent = (self.dist / "claude-code/agents/haiku-explorer.md").read_text(encoding="utf-8")
        self.assertIn("model: claude-haiku-5-6\neffort: high\n", claude_agent)
        claude_skill = (self.dist / "claude-code/skills/delegate-codebase-exploration/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("`claude-haiku-5-6` / `high`", claude_skill)

        codex_agent = tomllib.loads((self.dist / "codex/agents/luna-explorer.toml").read_text(encoding="utf-8"))
        self.assertEqual(codex_agent["model"], "gpt-6.1-luna")
        self.assertEqual(codex_agent["model_reasoning_effort"], "high")
        codex_skill = (self.dist / "codex/skills/delegate-codebase-exploration/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("モデル `gpt-6.1-luna` と推論レベル `high`", codex_skill)

        ag_agent = (self.dist / "antigravity/agents/delegate-explorer.md").read_text(encoding="utf-8")
        self.assertIn("model: flash_lite\n", ag_agent)
        ag_skill = (self.dist / "antigravity/skills/delegate-codebase-exploration/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("定義の `flash_lite` を使うため `Model` 引数は省略する", ag_skill)
        self.assertIn('`research` サブエージェント（`Model: "flash"`）', ag_skill)

        # review_providers.py 連動変更が root_mapped エージェントへ追従すること
        providers_file = self.repo / "scripts/review_providers.py"
        orig_providers = providers_file.read_text(encoding="utf-8")
        updated_providers = (
            orig_providers
            .replace('_OPUS_MODEL = "claude-opus-5-6"', '_OPUS_MODEL = "claude-opus-5-7"')
            .replace('_ASTRA_MODEL = "gpt-6.3-astra"', '_ASTRA_MODEL = "gpt-6.4-astra"')
            .replace('"T3": EffortTarget(model, "high"),', '"T3": EffortTarget(model, "xhigh"),')
        )
        providers_file.write_text(updated_providers, encoding="utf-8")
        review_diff = self.build("--check", check=False)
        self.assertNotEqual(review_diff.returncode, 0)
        self.assertIn("dist/claude-code/agents/opus-reviewer.md", review_diff.stdout)
        self.assertIn("dist/codex/agents/astra-reviewer.toml", review_diff.stdout)
        self.build("--write")
        self.build("--check")
        opus_dist = (self.dist / "claude-code/agents/opus-reviewer.md").read_text(encoding="utf-8")
        self.assertIn("model: claude-opus-5-7\neffort: xhigh\n", opus_dist)
        astra_dist = tomllib.loads((self.dist / "codex/agents/astra-reviewer.toml").read_text(encoding="utf-8"))
        self.assertEqual(astra_dist["model"], "gpt-6.4-astra")
        self.assertEqual(astra_dist["model_reasoning_effort"], "xhigh")

    def test_agent_sources_reject_handwritten_policy_keys_and_bad_descriptions(self):
        # Markdown ソースへの手書き 3 キー（引用付き含む）を拒否
        for rel in (
            "targets/claude-code/agents/haiku-explorer.md",
            "targets/antigravity/agents/delegate-explorer.md",
            "targets/opencode/agents/delegate-explorer.md",
            "targets/opencode/agents/delegate-implementer.md",
            "targets/opencode/agents/delegate-checker.md",
            "targets/opencode/agents/followup-reviewer.md",
        ):
            agent_file = self.repo / rel
            orig = agent_file.read_text(encoding="utf-8")
            anchor = "name:" if rel.startswith("targets/opencode/") else "tools:"
            for injected in (
                "model: custom-model\n",
                "effort: low\n",
                "model_reasoning_effort: low\n",
                '"model": "custom-model"\n',
                "'effort': 'low'\n",
            ):
                agent_file.write_text(orig.replace(anchor, injected + anchor, 1), encoding="utf-8")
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
            # followup-reviewer 以外に inherit（非 OpenCode）
            orig_policy.replace(
                'antigravity = { agent = "delegate-explorer", mode = "fixed", model = "flash" }',
                'antigravity = { agent = "delegate-explorer", mode = "inherit" }',
            ),
            # OpenCode の委任ロールに fixed 指定や followup-reviewer 誤指定
            orig_policy.replace(
                'opencode    = { agent = "delegate-explorer", mode = "inherit" }',
                'opencode    = { agent = "delegate-explorer", mode = "fixed", model = "flash" }',
            ),
            orig_policy.replace(
                'opencode    = { agent = "delegate-explorer", mode = "inherit" }',
                'opencode    = { agent = "followup-reviewer", mode = "inherit" }',
            ),
            # OpenCode で followup-reviewer が欠損（他の inherit 委任エージェントがあっても拒否されること）
            orig_policy.replace(
                'opencode    = { agent = "followup-reviewer", mode = "inherit" }\n',
                '',
            ),
            # 同一製品内で agent 名重複
            orig_policy.replace(
                'agent = "haiku-checker"',
                'agent = "haiku-explorer"',
            ),
            # root_mapped の不正 reviewer / 製品不一致 / 不正 default_tier
            orig_policy.replace('reviewer = "opus"', 'reviewer = "unknown"'),
            orig_policy.replace('reviewer = "opus"', 'reviewer = "neon"'),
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
        inproc_fail = self._assert_build_fails_leaving_dist_untouched("--write")
        subproc_fail = run(sys.executable, "-B", self.repo / "scripts/build-skills.py", "--write", check=False)
        self.assertEqual(inproc_fail.returncode, subproc_fail.returncode)
        self.assertEqual(inproc_fail.stderr, subproc_fail.stderr)
        self.assertEqual(inproc_fail.stdout, subproc_fail.stdout)
        missing_agent.write_bytes(missing_backup)

        inproc_arg_err = self.build("--check", "--target", "unknown-target", check=False)
        subproc_arg_err = run(
            sys.executable, "-B", self.repo / "scripts/build-skills.py", "--check", "--target", "unknown-target", check=False
        )
        self.assertEqual(inproc_arg_err.returncode, 2)
        self.assertEqual(inproc_arg_err.returncode, subproc_arg_err.returncode)
        self.assertIn("対象製品", inproc_arg_err.stderr)
        self.assertIn("対象製品", subproc_arg_err.stderr)

    def test_agent_placeholders_and_isolated_target_build(self):
        codex_exec = self.repo / "targets/codex/skills/delegate-codebase-exploration/execution.md"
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
        codex_review_exec = self.repo / "targets/codex/skills/review-code-changes/execution.md"
        orig_review_exec = codex_review_exec.read_text(encoding="utf-8")
        codex_review_exec.write_text(orig_review_exec + "\n{{agent_model:followup-reviewer}}\n", encoding="utf-8")
        self._assert_build_fails_leaving_dist_untouched("--write")
        codex_review_exec.write_text(orig_review_exec, encoding="utf-8")

        ag_exec = self.repo / "targets/antigravity/skills/delegate-codebase-exploration/execution.md"
        orig_ag_exec = ag_exec.read_text(encoding="utf-8")
        ag_exec.write_text(orig_ag_exec + "\n{{agent_effort:delegate-explorer}}\n", encoding="utf-8")
        self._assert_build_fails_leaving_dist_untouched("--write")
        ag_exec.write_text(orig_ag_exec, encoding="utf-8")

        # 他ファイル（definition.md / settings.toml / agents）への未展開・漏出拒否
        defn = self.repo / "skills/delegate-codebase-exploration/definition.md"
        orig_defn = defn.read_text(encoding="utf-8")
        defn.write_text(orig_defn.replace("{{execution}}", "{{agent_model:haiku-explorer}}\n\n{{execution}}"), encoding="utf-8")
        self._assert_build_fails_leaving_dist_untouched("--write")
        defn.write_text(orig_defn, encoding="utf-8")

        settings = self.repo / "targets/codex/skills/delegate-codebase-exploration/settings.toml"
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
                "description: delegate-automated-checks から呼ばれ、指定範囲のテストやログを確認し、失敗箇所と原因の見立てを返す",
                'description: "閉じ忘れの説明',
            ).encode("utf-8"),
            orig_ag_agent.decode("utf-8").replace("subagent: true\n", "").encode("utf-8"),
            orig_ag_agent.decode("utf-8").replace("mainAgent: false\n", "mainAgent: false\nmainAgent: true\n").encode("utf-8"),
            orig_ag_agent.decode("utf-8").replace("subagent: true\n", '"\\u0065ffort": low\nsubagent: true\n').encode("utf-8"),
            orig_ag_agent.decode("utf-8").replace(
                "description: delegate-automated-checks から呼ばれ、指定範囲のテストやログを確認し、失敗箇所と原因の見立てを返す",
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
            'include_skills = ["verify-ui-in-browser"]\n'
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
        minimal_exec = no_agent_dir / "skills/verify-ui-in-browser/execution.md"
        minimal_exec.parent.mkdir(parents=True)
        minimal_exec.write_text("## Minimal Tool での実行\n\n開発環境のブラウザで確認する。\n", encoding="utf-8")
        self.build("--write", "--target", "minimal-tool")
        self.assertTrue((self.dist / "minimal-tool/skills/verify-ui-in-browser/SKILL.md").is_file())
        self.assertFalse((self.dist / "minimal-tool/agents").exists())
        shutil.rmtree(no_agent_dir)
        shutil.rmtree(self.dist / "minimal-tool")
        self.build("--write")
        self.build("--check")

    def test_build_default_warns_on_style_and_strict_fails(self):
        exec_md = self.repo / "targets/antigravity/skills/review-code-changes/execution.md"
        exec_md.write_text(
            exec_md.read_text(encoding="utf-8") + "\n```bash\nagent-skills review --product antigravity help && echo ok\n```\n",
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

    def test_build_validator_rejects_missing_or_wrong_product_flag(self):
        exec_md = self.repo / "targets/codex/skills/review-code-changes/execution.md"
        original = exec_md.read_text(encoding="utf-8")
        env = {**os.environ, "PYTHONSAFEPATH": "1"}

        # --product 欠落を strict 検査が拒否する
        exec_md.write_text(original.replace("agent-skills review --product codex ", "agent-skills review ", 1), encoding="utf-8")
        missing_res = run(
            sys.executable, "-B", self.repo / "scripts/build-skills.py", "--check", "--strict", cwd=self.repo, env=env, check=False
        )
        self.assertNotEqual(missing_res.returncode, 0)
        self.assertIn("--product codex", missing_res.stderr)

        # 別製品 ID の誤記を strict 検査が拒否する
        exec_md.write_text(original.replace("agent-skills review --product codex ", "agent-skills review --product antigravity ", 1), encoding="utf-8")
        wrong_res = run(
            sys.executable, "-B", self.repo / "scripts/build-skills.py", "--check", "--strict", cwd=self.repo, env=env, check=False
        )
        self.assertNotEqual(wrong_res.returncode, 0)
        self.assertIn("--product codex", wrong_res.stderr)

        exec_md.write_text(original, encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
