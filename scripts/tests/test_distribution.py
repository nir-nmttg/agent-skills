"""配布物のビルド再現性、上書き保護、実行規約の強制を確認する。"""
from pathlib import Path
import sys
import unittest

from _distribution_base import DistributionTestCase
from _helpers import run_cmd as run


class Distribution(DistributionTestCase):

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


if __name__ == "__main__":
    unittest.main()
