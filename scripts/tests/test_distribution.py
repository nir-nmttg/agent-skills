"""配布物のビルド再現性、上書き保護、実行規約の強制を確認する。"""
import ast
import json
from pathlib import Path
import sys
import tomllib
import unittest

from _distribution_base import DistributionTestCase
from _helpers import REPO_ROOT, run_cmd as run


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
        strict_ref = self._assert_build_fails_leaving_dist_untouched("--write", "--strict")
        self.assertIn("リファレンス参照は Markdown リンクに統一してください", strict_ref.stderr)
        warn_build = self.build("--write", check=False)
        self.assertEqual(warn_build.returncode, 0, warn_build.stderr)
        self.assertIn("リファレンス参照は Markdown リンクに統一してください", warn_build.stderr)
        bad_ref_file.write_text(orig_gh)
        self.build("--write")

        exec_file.write_text("## Codex での実行\n\n`bash ./scripts/github-todo.sh`\n")
        bad_rel = self._assert_build_fails_leaving_dist_untouched("--write")
        self.assertIn("スクリプト参照はスキル相対の scripts/<ファイル名> に統一してください", bad_rel.stderr)
        exec_file.write_text(original)

        # 6. host_execution_note の自動差し込み（Codex / Antigravity は CLI 変換）と重複・不在・パストラバーサル拒否
        for target in ("codex", "antigravity"):
            review_skill = (self.dist / target / "skills/review-code-changes/SKILL.md").read_text()
            self.assertIn("サンドボックス外（ホスト）で実行する", review_skill)
            self.assertIn("`agent-skills review`", review_skill)
        claude_review = (self.dist / "claude-code/skills/review-code-changes/SKILL.md").read_text()
        self.assertNotIn("サンドボックス外（ホスト）で実行する", claude_review)
        ag_delegate = (self.dist / "antigravity/skills/delegate-implementation/SKILL.md").read_text()
        self.assertIn('Workspace: "branch"', ag_delegate)
        self.assertNotIn("`agent-skills worktree`", ag_delegate)
        self.assertNotIn("`agent-skills hydrogen`", ag_delegate)
        codex_delegate = (self.dist / "codex/skills/delegate-implementation/SKILL.md").read_text()
        self.assertIn("`agent-skills worktree`", codex_delegate)

        # host_commands の負の検証（重複・存在しないスクリプト・パストラバーサル・{{execution}} なし）
        impl_settings = self.repo / "targets/antigravity/skills/review-code-changes/settings.toml"
        orig_impl_settings = impl_settings.read_text()
        for snippet, expected_err in (
            ('\nhost_commands = ["scripts/review.py"]\n', "重複する host_commands"),
            ('\nhost_commands = ["scripts/missing.py"]\n', "host_commands の対象スクリプトが正本に見つかりません"),
            ('\nhost_commands = ["scripts/../review.py"]\n', "host_commands の対象スクリプトが scripts/ 内にありません"),
            ('\nhost_commands = ["scripts/../SKILL.md"]\n', "host_commands の対象スクリプトが scripts/ 内にありません"),
        ):
            impl_settings.write_text(orig_impl_settings + snippet)
            res = self.build("--check", check=False)
            self.assertNotEqual(res.returncode, 0, snippet)
            self.assertIn(expected_err, res.stderr)
            impl_settings.write_text(orig_impl_settings)

        # CLI 製品のホスト専用スキルにはルート共用スクリプトが重複複製されないこと（check-skills・スキル固有スクリプトは維持）
        self.assertFalse((self.dist / "antigravity/skills/review-code-changes/scripts").exists())
        self.assertFalse((self.dist / "codex/skills/magi-planning/scripts").exists())
        self.assertTrue((self.dist / "antigravity/skills/check-skills/scripts/check_skills.py").is_file())
        self.assertTrue((self.dist / "codex/skills/list-github-todos/scripts/github-todo.sh").is_file())
        self.assertTrue((self.dist / "claude-code/skills/review-code-changes/scripts/review.py").is_file())

        no_exec_def = self.repo / "skills/simplify-code/definition.md"
        orig_no_exec = no_exec_def.read_text()
        no_exec_def.write_text(orig_no_exec.replace('invocation = "manual"\n', 'invocation = "manual"\nhost_commands = ["scripts/x.sh"]\n'))
        no_exec_res = self.build("--check", check=False)
        self.assertNotEqual(no_exec_res.returncode, 0)
        self.assertIn("{{execution}}", no_exec_res.stderr)
        no_exec_def.write_text(orig_no_exec)

    def test_passive_descriptions_are_shared_without_global_rules(self):
        targets = ("claude-code", "codex", "antigravity", "opencode")
        for target in targets:
            self.assertFalse((self.dist / target / "rules").exists())
        for source in (self.repo / "skills").glob("*/definition.md"):
            meta = tomllib.loads(source.read_text().split("+++\n", 2)[1])
            if meta["invocation"] != "auto":
                continue
            self.assertLessEqual(len(meta["description"]), 200)
            for target in targets:
                skill = self.dist / target / "skills" / meta["name"] / "SKILL.md"
                header = skill.read_text().split("---\n", 2)[1]
                self.assertIn(f"name: {meta['name']}\n", header)
                self.assertIn("description: " + json.dumps(meta["description"], ensure_ascii=False) + "\n", header)

        settings = self.repo / "targets/codex/skills/review-code-changes/settings.toml"
        settings.write_text('description = "別の説明"\n' + settings.read_text())
        result = self._assert_build_fails_leaving_dist_untouched("--write")
        self.assertIn("description", result.stderr)

    def test_cli_manifest_and_runtime_import_validation(self):
        manifest_file = self.repo / "scripts/cli_manifest.py"
        orig_manifest = manifest_file.read_text(encoding="utf-8")

        # 1. cli_manifest.py の不整合（name重複・script_ref重複・rel_path形式不正・未対応拡張子・未定義scope・host_commands未登録・実体不在）を拒否
        bad_manifest_cases = (
            (
                orig_manifest.replace('name="configure-reviews",', 'name="review",', 1),
                "CLI コマンド名が重複しています: review",
            ),
            (
                orig_manifest.replace(
                    'rel_path="skills/configure-reviews/scripts/omni_review.py",',
                    'rel_path="skills/configure-reviews/scripts/review.py",',
                    1,
                ),
                "CLI スクリプト参照が重複しています: scripts/review.py",
            ),
            (
                orig_manifest.replace(
                    'rel_path="skills/review-code-changes/scripts/review.py",',
                    'rel_path="scripts/review.py",',
                    1,
                ),
                "rel_path は skills/<skill>/scripts/<file> 形式にしてください",
            ),
            (
                orig_manifest.replace(
                    'rel_path="skills/review-code-changes/scripts/review.py",',
                    'rel_path="skills/review-code-changes/scripts/../scripts/review.py",',
                    1,
                ),
                "rel_path は skills/<skill>/scripts/<file> 形式にしてください",
            ),
            (
                orig_manifest.replace(
                    'rel_path="skills/review-code-changes/scripts/review.py",',
                    'rel_path="skills/review-code-changes/scripts/review.rb",',
                    1,
                ),
                "未対応のスクリプト拡張子です: skills/review-code-changes/scripts/review.rb",
            ),
            (
                orig_manifest.replace('scope="codex",', 'scope="unknown-product",', 1),
                "未定義の scope が指定されています: unknown-product",
            ),
            (
                orig_manifest.replace(
                    'rel_path="skills/review-code-changes/scripts/review.py",',
                    'rel_path="skills/review-code-changes/scripts/missing.py",',
                    1,
                ),
                "cli_manifest に未登録の host_commands です: scripts/review.py",
            ),
            (
                orig_manifest.replace(
                    ")\n\n\ndef requires_product_flag",
                    '    CommandSpec(\n'
                    '        name="missing-cmd",\n'
                    '        scope="any",\n'
                    '        rel_path="skills/review-code-changes/scripts/missing.py",\n'
                    '        pass_product_env=False,\n'
                    '        description="missing",\n'
                    '    ),\n'
                    ")\n\n\ndef requires_product_flag",
                    1,
                ),
                "cli_manifest[missing-cmd] の実行先が配布物にありません: skills/review-code-changes/scripts/missing.py",
            ),
        )
        for idx, (mutated, expected_err) in enumerate(bad_manifest_cases):
            with self.subTest(case=idx, expected_err=expected_err):
                self.assertNotEqual(mutated, orig_manifest)
                manifest_file.write_text(mutated, encoding="utf-8")
                failed = self._assert_build_fails_leaving_dist_untouched("--write")
                self.assertIn(expected_err, failed.stderr)
        manifest_file.write_text(orig_manifest, encoding="utf-8")

        # 2. CLI_FALLBACK_ALLOWED に cli_manifest 未登録のスクリプトを指定すると拒否
        validators_script = self.repo / "scripts/build_validators.py"
        orig_validators = validators_script.read_text(encoding="utf-8")
        mutated_validators = orig_validators.replace(
            '"check-skills": {"scripts/check_skills.py"},',
            '"check-skills": {"scripts/check_skills.py", "scripts/unregistered.py"},',
            1,
        )
        self.assertNotEqual(mutated_validators, orig_validators)
        validators_script.write_text(mutated_validators, encoding="utf-8")
        self._assert_build_fails_leaving_dist_untouched("--write")
        validators_script.write_text(orig_validators, encoding="utf-8")

        # 3. safe_env.CLI_PRODUCTS と cli_host_commands=true の不一致を拒否
        safe_env_file = self.repo / "scripts/safe_env.py"
        orig_safe_env = safe_env_file.read_text(encoding="utf-8")
        mutated_safe_env = orig_safe_env.replace(
            'CLI_PRODUCTS = ("codex", "antigravity", "opencode")',
            'CLI_PRODUCTS = ("codex",)',
            1,
        )
        self.assertNotEqual(mutated_safe_env, orig_safe_env)
        safe_env_file.write_text(mutated_safe_env, encoding="utf-8")
        self._assert_build_fails_leaving_dist_untouched("--write")
        safe_env_file.write_text(orig_safe_env, encoding="utf-8")

        # 4. cli_manifest.py / dist_catalog.py / agent-skills-dispatch.py の許可外ローカル import を --strict で拒否
        manifest_file.write_text(orig_manifest + "\nimport safe_env\n", encoding="utf-8")
        self.assertEqual(self.build("--check", check=False).returncode, 0)
        self.assertNotEqual(self.build("--check", "--strict", check=False).returncode, 0)
        manifest_file.write_text(orig_manifest, encoding="utf-8")

        catalog_file = self.repo / "scripts/dist_catalog.py"
        orig_catalog = catalog_file.read_text(encoding="utf-8")
        catalog_file.write_text(orig_catalog + "\nimport safe_env\n", encoding="utf-8")
        strict_catalog = self._assert_build_fails_leaving_dist_untouched("--write", "--strict")
        self.assertIn("許可・同梱されていません", strict_catalog.stderr)
        catalog_file.write_text(orig_catalog, encoding="utf-8")

        dispatch_file = self.repo / "scripts/agent-skills-dispatch.py"
        orig_dispatch = dispatch_file.read_text(encoding="utf-8")
        dispatch_file.write_text(orig_dispatch.replace("from safe_env import", "import review_config\nfrom safe_env import", 1), encoding="utf-8")
        self.assertEqual(self.build("--check", check=False).returncode, 0)
        self.assertNotEqual(self.build("--check", "--strict", check=False).returncode, 0)
        dispatch_file.write_text(orig_dispatch, encoding="utf-8")

        extra_runtime = self.repo / "scripts/extra_runtime_helper.py"
        extra_runtime.write_text("import build_validators\n", encoding="utf-8")
        try:
            self.assertEqual(self.build("--check", check=False).returncode, 0)
            strict_extra = self.build("--check", "--strict", check=False)
            self.assertNotEqual(strict_extra.returncode, 0)
            self.assertIn("scripts/extra_runtime_helper.py", strict_extra.stderr)
        finally:
            extra_runtime.unlink(missing_ok=True)
        self.build("--check", "--strict")

    def test_build_validators_unidirectional_dependency_and_isolated_import(self):
        validators_path = REPO_ROOT / "scripts/build_validators.py"
        tree = ast.parse(validators_path.read_text(encoding="utf-8"), filename=str(validators_path))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".", 1)[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".", 1)[0])
        self.assertNotIn("build-skills", imported)
        self.assertNotIn("build_skills", imported)

        # -I（隔離モード）かつルート外 cwd でも build_validators を単独 import できること
        isolated = run(
            sys.executable,
            "-I",
            "-B",
            "-c",
            f"import sys; sys.path.insert(0, {str((self.repo / 'scripts').resolve())!r}); import build_validators; print('OK')",
            cwd=self.workspace,
        )
        self.assertEqual(isolated.stdout.strip(), "OK")

    def test_host_commands_rejects_out_of_scope_cli_command(self):
        ag_settings = self.repo / "targets/antigravity/skills/delegate-implementation/settings.toml"
        orig = ag_settings.read_text(encoding="utf-8")
        ag_settings.write_text(
            orig + '\nshared_scripts = ["worktree.py", "git_state.py", "safe_env.py"]\nhost_commands = ["scripts/worktree.py"]\n',
            encoding="utf-8",
        )
        try:
            failed = self.build("--check", check=False)
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("scope（codex）", failed.stderr)
        finally:
            ag_settings.write_text(orig, encoding="utf-8")
        self.build("--check", "--strict")


if __name__ == "__main__":
    unittest.main()
