"""配布した初期設定・接続確認を、実際の認証やユーザー設定に触れず確かめる。"""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

from _helpers import REPO_ROOT as ROOT, init_git_repo, isolated_sys_modules, load_script_module, write_executable

NAME = "configure-reviews"


class OmniSetup(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="omni-setup-test-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.work = self.root / "work"
        self.work.mkdir()
        self.env = {
            **os.environ,
            "XDG_CONFIG_HOME": str(self.root / "config"),
            "XDG_CACHE_HOME": str(self.root / "cache"),
            "HOME": str(self.home),
            "PATH": str(self.bin),
            "CODEX_THREAD_ID": "",
        }

    def cli(self, product, *args, ok=True):
        entry = (
            ROOT / "dist" / product / "skills" / NAME / "scripts/omni_review.py"
            if product == "claude-code"
            else ROOT / "scripts/omni_review.py"
        )
        command = subprocess.run([sys.executable, "-I", "-S", "-B", entry, *args],
                                 env=self.env, cwd=self.work, text=True, capture_output=True)
        if ok:
            self.assertEqual(command.returncode, 0, command.stderr)
        else:
            self.assertNotEqual(command.returncode, 0)
        return command

    def config(self, product, action, *args, ok=True):
        return self.cli(product, action, "--product", product, *args, ok=ok).stdout.strip()

    def phase_reviewers(self, phase):
        kind = {"plan": "review-implementation-approach", "changes": "review-code-changes"}[phase]
        script_dir = ROOT / "scripts"
        return subprocess.run(
            [sys.executable, "-I", "-S", "-B", "-c",
             "import json, sys; sys.path.insert(0, sys.argv[1]); import review_config; "
             "print(json.dumps(review_config.reviewers('codex', sys.argv[2])))",
             str(script_dir), kind],
            env=self.env, cwd=self.work, text=True, capture_output=True,
        )

    def _copy_claude_review(self):
        """配布版のスクリプトと assets を一時ルートで実行し、実 checkout に記録を残さない。"""
        checkout = (self.root / "agent-skills").resolve()
        checkout.mkdir()
        shutil.copy2(ROOT / ".agent-skills-root", checkout)
        skill = Path("dist/claude-code/skills/review-code-changes")
        shutil.copytree(ROOT / skill, checkout / skill)
        return checkout / skill / "scripts/review.py", checkout / "artifacts/review-code-changes/claude-code"

    def test_persist_change_cancel_and_reset_for_one_product(self):
        for product, team in (
            ("codex", (["astra"], ["astra"])),
            ("antigravity", (["neon"], ["neon"])),
            ("claude-code", (["opus"], ["opus"])),
        ):
            cfg = json.loads(self.config(product, "show"))
            self.assertEqual((cfg["plan"], cfg["changes"]), team)
            self.assertNotIn("architecture", cfg)
        self.config("codex", "save", "--plan", "astra", "opus", "--changes", "astra", "neon")
        cfg = json.loads(self.config("codex", "show"))
        self.assertEqual(cfg["plan"], ["astra", "opus"])
        self.assertEqual(cfg["changes"], ["astra", "neon"])
        # 廃止した --team 指定は拒否され、保存済み設定も変わらない
        self.config("codex", "save", "--team", "astra", "opus", "neon", ok=False)
        self.assertEqual(json.loads(self.config("codex", "show")), cfg)
        self.config("codex", "save", "--plan", "astra", ok=False)
        self.config("codex", "save", "--plan", "astra", "--changes", "unknown", ok=False)
        # 廃止モデル（carbon・fable・sol 等）は plan・changes 両方で保存不可
        for product, default_reviewer in (
            ("codex", "astra"),
            ("antigravity", "neon"),
            ("claude-code", "opus"),
        ):
            for retired in ("carbon", "fable", "sol", "sonnet", "hydrogen", "terra"):
                self.config(product, "save", "--plan", retired, "--changes", default_reviewer, ok=False)
                self.config(product, "save", "--plan", default_reviewer, "--changes", retired, ok=False)
        self.assertEqual(json.loads(self.config("claude-code", "show"))["plan"], ["opus"])
        path = self.root / "config/agent-skills/reviews/codex.json"
        # show は両工程を検証し、個別参照は対象工程だけを検証する
        for invalid_phase, valid_phase in (("plan", "changes"), ("changes", "plan")):
            with self.subTest(invalid_phase=invalid_phase):
                config = {"version": 1, invalid_phase: ["astra", "carbon"], valid_phase: ["astra", "neon"]}
                path.write_text(json.dumps(config), encoding="utf-8")
                self.config("codex", "show", ok=False)
                valid = self.phase_reviewers(valid_phase)
                self.assertEqual(valid.returncode, 0, valid.stderr)
                self.assertEqual(json.loads(valid.stdout), ["astra", "neon"])
                invalid = self.phase_reviewers(invalid_phase)
                self.assertNotEqual(invalid.returncode, 0)
                self.assertIn(f"{invalid_phase} のレビュー担当が不正", invalid.stderr)
        self.config("codex", "save", "--plan", "astra", "opus", "--changes", "astra", "opus")
        self.assertEqual(json.loads(self.config("codex", "show"))["plan"], ["astra", "opus"])
        self.assertEqual(json.loads(self.config("codex", "show"))["changes"], ["astra", "opus"])
        path.write_text("{")
        self.config("codex", "show", ok=False)
        self.config("codex", "reset")
        self.assertFalse(path.exists())
        self.assertEqual(json.loads(self.config("codex", "show"))["plan"], ["astra"])
        self.assertEqual(json.loads(self.config("codex", "show"))["changes"], ["astra"])
        # AGENT_SKILLS_PRODUCT による --product 省略
        self.env["AGENT_SKILLS_PRODUCT"] = "codex"
        try:
            self.assertEqual(json.loads(self.cli("codex", "show").stdout)["plan"], ["astra"])
        finally:
            self.env.pop("AGENT_SKILLS_PRODUCT", None)

    def test_show_reports_obsolete_and_duplicate_settings(self):
        with isolated_sys_modules(("safe_env", "review_config"), ROOT / "scripts"):
            review_config_mod = load_script_module("review_config_immut", ROOT / "scripts/review_config.py")
            with self.assertRaises(TypeError):
                review_config_mod.DEFAULT_REVIEWER["codex"] = "neon"

        path = self.root / "config/agent-skills/reviews/claude-code.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        reset_hint = "configure-reviews"
        for config, expected in (
            ({"version": 1, "plan": ["opus"], "architecture": ["opus"], "changes": ["opus"]}, reset_hint),
            ({"version": 1, "plan": ["opus", "carbon"], "changes": ["opus", "neon"]}, reset_hint),
            ({"version": 1, "plan": ["opus", "fable"], "changes": ["opus"]}, reset_hint),
            ({"version": 1, "plan": ["opus"], "changes": ["opus", "sol"]}, reset_hint),
            ({"version": 1, "plan": ["opus"], "diff": ["opus", "neon"]}, reset_hint),
            ({"version": 1, "plan": ["opus"], "changes": ["opus", "opus"]}, "重複しています"),
            ({"version": 1, "plan": ["opus", "opus"], "changes": ["opus"]}, "重複しています"),
        ):
            with self.subTest(config=config):
                path.write_text(json.dumps(config), encoding="utf-8")
                result = self.cli("claude-code", "show", "--product", "claude-code", ok=False)
                self.assertIn(expected, result.stderr)
                self.assertNotIn("scripts/link-skills.sh", result.stderr)

        # 破損設定がある状態で auto --if-missing は上書きせずエラー保持し、auto または reset で復旧できる
        path.write_text("{", encoding="utf-8")
        kept = self.cli("claude-code", "auto", "--if-missing", "--product", "claude-code", ok=False)
        self.assertIn("上書きせず保持しました", kept.stderr)
        self.assertIn("configure-reviews", kept.stderr)
        self.assertEqual(path.read_text(encoding="utf-8"), "{")

        recovered = json.loads(self.config("claude-code", "auto"))
        self.assertEqual(recovered, {"version": 1, "plan": ["opus"], "changes": ["opus"]})

        path.write_text("{", encoding="utf-8")
        kept_again = self.cli("claude-code", "auto", "--if-missing", "--product", "claude-code", ok=False)
        self.assertIn("上書きせず保持しました", kept_again.stderr)
        self.assertEqual(path.read_text(encoding="utf-8"), "{")

        self.config("claude-code", "reset")
        self.assertFalse(path.exists())
        self.assertEqual(
            json.loads(self.config("claude-code", "show")),
            {"version": 1, "plan": ["opus"], "changes": ["opus"]},
        )

    def test_claude_diff_and_fix_include_selected_sources(self):
        project = self.root / "project"
        env = {**os.environ, "XDG_CONFIG_HOME": self.env["XDG_CONFIG_HOME"]}
        review, runs = self._copy_claude_review()

        def run(*args):
            result = subprocess.run(args, cwd=project, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout

        def start(slug, *options):
            output = run(sys.executable, "-I", "-S", "-B", str(review),
                         "new-run", "--product", "claude-code", "review-code-changes", slug, *options)
            folder = Path(output.strip())
            self.assertEqual(folder.parent, runs)
            return folder

        init_git_repo(project, env=env)
        (project / "contract.md").write_text("比較対象の元の契約\n")
        run("git", "add", "contract.md")
        run("git", "-c", "user.name=test", "-c", "user.email=test@example.invalid",
            "-c", "commit.gpgSign=false", "commit", "-qm", "add contract")
        source = project / "sample.txt"
        source.write_text("example content\n" * 15000 + "end-of-reviewed-input\n")
        initial = start("initial")
        self.assertEqual(json.loads((initial / "run.json").read_text())["reviewers"], ["opus"])
        (initial / "requirements.md").write_text("R1: 全差分を確認する\n")
        run(sys.executable, "-I", "-S", "-B", str(review), "prepare", str(initial),
            "--cd", str(project), "--uncommitted", "--reference", "contract.md")
        prompt = (initial / "prompt.md").read_text()
        self.assertIn("materials/diff.patch", prompt)
        self.assertIn("materials/reference/contract.md", prompt)
        self.assertIn("# 実装・設計適合レビュー", prompt)
        self.assertIn("+end-of-reviewed-input", (initial / "materials/diff.patch").read_text())
        self.assertIn("比較対象の元の契約", (initial / "materials/reference/contract.md").read_text())

        self.config("claude-code", "save", "--plan", "astra", "--changes", "neon", "astra")
        rejected_team = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(review),
             "new-run", "--product", "claude-code", "review-code-changes", "fix-bad", "--followup", str(initial), "--team", "opus"],
            cwd=project, env=env, capture_output=True, text=True,
        )
        self.assertEqual(rejected_team.returncode, 2)
        self.assertIn("root", rejected_team.stderr)
        followup = start("fix", "--followup", str(initial))
        self.assertEqual(json.loads((followup / "run.json").read_text())["reviewers"], ["root"])
        source.write_text("修正後の内容\n")
        (followup / "fixes.md").write_text("F1: 指摘箇所を修正\n")
        run(sys.executable, "-I", "-S", "-B", str(review), "prepare", str(followup), "--cd", str(project))
        followup_prompt = (followup / "prompt.md").read_text()
        self.assertIn("# 実装・設計適合の修正確認", followup_prompt)
        self.assertIn("修正後の内容", (followup / "materials/source/sample.txt").read_text())
        (followup / "root").mkdir(exist_ok=True)
        (followup / "root/answer.md").write_text("修正確認 OK\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", str(review), "record", str(followup), "root",
            "--effort", "ultra", "--model", "claude-opus-5-6")
        followup_status = json.loads((followup / "status.json").read_text())
        self.assertEqual(followup_status["status"], "completed")
        self.assertEqual(followup_status["results"][0]["model"], "claude-opus-5-6")
        self.assertEqual(followup_status["results"][0]["root_family"], "claude")
        self.assertEqual(followup_status["results"][0]["effort_tier"], "T6")
        self.assertEqual(followup_status["results"][0]["effective_effort"], "ultra")
        self.assertNotIn("root_model", followup_status["results"][0])

        configured = start("next")
        self.assertEqual(json.loads((configured / "run.json").read_text())["reviewers"], ["neon", "astra"])

    def test_claude_mixed_team_combines_external_run_and_native_record(self):
        project = self.root / "project-mixed"
        review, runs = self._copy_claude_review()
        write_executable(
            self.bin / "codex",
            f"#!{sys.executable}\nimport json, pathlib, sys\n"
            "assert sys.argv[sys.argv.index('--model') + 1] == 'gpt-6.3-astra'\n"
            "pathlib.Path(sys.argv[sys.argv.index('--output-last-message') + 1]).write_text('astra answer\\n')\n"
            "print(json.dumps({'type': 'turn.completed', 'model': 'gpt-6.3-astra'}))\n",
        )
        env = {**self.env, "PATH": str(self.bin) + os.pathsep + os.environ["PATH"]}

        def run(*args):
            result = subprocess.run(args, cwd=project, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout

        init_git_repo(project, env=env)
        (project / "a.py").write_text("x = 1\n")
        self.config("claude-code", "save", "--plan", "opus", "--changes", "opus", "astra")
        folder = Path(run(sys.executable, "-I", "-S", "-B", str(review),
                          "new-run", "--product", "claude-code", "review-code-changes", "mixed").strip())
        self.assertEqual(folder.parent, runs)
        (folder / "requirements.md").write_text("R1: 混合チーム確認\n")
        run(sys.executable, "-I", "-S", "-B", str(review), "prepare", str(folder),
            "--cd", str(project), "--uncommitted")
        run(sys.executable, "-I", "-S", "-B", str(review), "run", str(folder), "--effort", "auto")
        mid = json.loads((folder / "status.json").read_text())
        self.assertEqual(mid["status"], "incomplete")
        self.assertEqual({r["reviewer"]: r["status"] for r in mid["results"]}, {"opus": "pending", "astra": "completed"})

        (folder / "opus").mkdir(exist_ok=True)
        (folder / "opus/answer.md").write_text("opus answer\n")
        run(sys.executable, "-I", "-S", "-B", str(review), "record", str(folder), "opus", "--effort", "auto")
        done = json.loads((folder / "status.json").read_text())
        self.assertEqual(done["status"], "completed")
        self.assertEqual({r["reviewer"]: r["effective_effort"] for r in done["results"]}, {"opus": "high", "astra": "high"})

    def test_probe_uses_product_auth_and_fixed_prompt(self):
        write_executable(
            self.bin / "claude",
            f"#!{sys.executable}\n"
            "import json, os, pathlib, sys\n"
            "if sys.argv[1:3] == ['auth', 'status']:\n"
            "    raise SystemExit(0)\n"
            "model = sys.argv[sys.argv.index('--model') + 1]\n"
            "effort = sys.argv[sys.argv.index('--effort') + 1]\n"
            "assert effort in ('high', 'xhigh'), effort\n"
            "assert '--tools' in sys.argv and sys.argv[sys.argv.index('--tools')+1] == ''\n"
            "assert 'OMNI_REVIEW_OK' in sys.stdin.read()\n"
            "assert not list(pathlib.Path.cwd().iterdir())\n"
            "answer = 'invalid' if os.environ.get('FAKE_CLAUDE_INVALID') else 'OMNI_REVIEW_OK'\n"
            "print(json.dumps(dict(subtype='success',result=answer,modelUsage={model:{}})))\n",
        )
        for product in ("claude-code", "codex", "antigravity"):
            rows = {r["reviewer"]: r for r in map(json.loads, self.config(
                product, "probe", "--effort", "high").splitlines())}
            self.assertNotIn("terra", rows)
            self.assertNotIn("sol", rows)
            self.assertNotIn("fable", rows)
            self.assertNotIn("carbon", rows)
            self.assertEqual(set(rows), {"astra", "opus", "neon"})
            if product == "claude-code":
                self.assertEqual(rows["opus"]["status"], "needs_agent")
                self.assertEqual(rows["opus"]["model"], "claude-opus-5-6")
                self.assertEqual(rows["opus"]["root_family"], "claude")
                self.assertEqual(rows["opus"]["effort_tier"], "T3")
                self.assertEqual(rows["opus"]["requested_effort"], "high")
                self.assertEqual(rows["opus"]["effective_effort"], "high")
                self.assertNotIn("root_model", rows["opus"])
                self.assertEqual(rows["astra"]["provider"], "codex")
                self.assertEqual(rows["neon"]["model"], "gemini-4-neon-medium")
                self.assertEqual(rows["neon"]["root_family"], "claude")
                self.assertEqual(rows["neon"]["effort_tier"], "T3")
            elif product == "codex":
                self.assertEqual(rows["astra"]["provider"], "agent")
                self.assertEqual(rows["astra"]["status"], "needs_agent")
                self.assertEqual(rows["astra"]["model"], "gpt-6.3-astra")
                self.assertEqual(rows["astra"]["root_family"], "codex")
                self.assertEqual(rows["astra"]["effort_tier"], "T3")
                self.assertEqual(rows["astra"]["requested_effort"], "high")
                self.assertEqual(rows["astra"]["effective_effort"], "high")
                self.assertEqual(rows["opus"]["provider"], "claude")
                self.assertEqual(rows["opus"]["status"], "completed")
                self.assertEqual(rows["opus"]["model"], "claude-opus-5-6")
                self.assertEqual(rows["opus"]["root_family"], "codex")
                self.assertEqual(rows["opus"]["effort_tier"], "T3")
                self.assertEqual(rows["opus"]["requested_effort"], "high")
                self.assertEqual(rows["opus"]["effective_effort"], "high")
                self.assertEqual(rows["neon"]["model"], "gemini-4-neon-medium")
                self.assertEqual(rows["neon"]["root_family"], "codex")
                self.assertEqual(rows["neon"]["effort_tier"], "T3")
            else:
                self.assertEqual(rows["opus"]["provider"], "claude")
                self.assertEqual(rows["opus"]["status"], "completed")
                self.assertEqual(rows["opus"]["model"], "claude-opus-5-6")
                self.assertEqual(rows["opus"]["root_family"], "gemini")
                self.assertEqual(rows["opus"]["effort_tier"], "T4")
                self.assertEqual(rows["opus"]["requested_effort"], "high")
                self.assertEqual(rows["opus"]["effective_effort"], "xhigh")
                self.assertEqual(rows["astra"]["provider"], "codex")
                self.assertEqual(rows["astra"]["root_family"], "gemini")
                self.assertEqual(rows["astra"]["effort_tier"], "T4")
                self.assertEqual(rows["neon"]["model"], "gemini-4-neon-high")
                self.assertEqual(rows["neon"]["root_family"], "gemini")
                self.assertEqual(rows["neon"]["effort_tier"], "T4")
            self.assertEqual(rows["astra"]["phases"], ["plan", "changes"])
            self.assertEqual(rows["opus"]["phases"], ["plan", "changes"])
            self.assertEqual(rows["neon"]["phases"], ["plan", "changes"])
            self.assertEqual(rows["neon"]["status"], "unavailable")
        self.env["FAKE_CLAUDE_INVALID"] = "1"
        try:
            for product in ("codex", "antigravity"):
                invalid_rows = {r["reviewer"]: r for r in map(json.loads, self.config(
                    product, "probe", "--effort", "high").splitlines())}
                self.assertNotIn("fable", invalid_rows)
                self.assertEqual(invalid_rows["opus"]["status"], "failed")
        finally:
            self.env.pop("FAKE_CLAUDE_INVALID", None)
        self.assertFalse((self.root / "config").exists())

    def test_probe_clamps_agy_and_claude_efforts_to_supported_ceilings(self):
        write_executable(
            self.bin / "agy",
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "if sys.argv[1:] == ['models']:\n"
            "    print('gemini-4-carbon-low\\ngemini-4-carbon-medium\\ngemini-4-carbon-high\\ngemini-4-hydrogen-low\\ngemini-4-hydrogen-medium\\ngemini-4-hydrogen-high\\ngemini-4-hydrogen-xhigh\\ngemini-4-neon-low\\ngemini-4-neon-medium\\ngemini-4-neon-high\\ngemini-4-neon-xhigh')\n"
            "    raise SystemExit(0)\n"
            "model = sys.argv[sys.argv.index('--model') + 1]\n"
            "print(json.dumps({'event': 'init', 'init': {'model': model}}))\n"
            "print(json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': 'OMNI_REVIEW_OK'}}))\n",
        )
        write_executable(
            self.bin / "claude",
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "if sys.argv[1:3] == ['auth', 'status']:\n"
            "    raise SystemExit(0)\n"
            "model = sys.argv[sys.argv.index('--model') + 1]\n"
            "effort = sys.argv[sys.argv.index('--effort') + 1]\n"
            "assert effort in ('low', 'medium', 'high', 'xhigh', 'max'), effort\n"
            "print(json.dumps(dict(subtype='success', result='OMNI_REVIEW_OK', modelUsage={model: {}})))\n",
        )

        rows = {r["reviewer"]: r for r in map(json.loads, self.config(
            "antigravity", "probe", "--effort", "Extra").splitlines())}
        self.assertEqual(rows["neon"]["status"], "completed")
        self.assertEqual(rows["neon"]["model"], "gemini-4-neon-xhigh")
        self.assertEqual(rows["neon"]["requested_effort"], "xhigh")
        self.assertEqual(rows["neon"]["effective_effort"], "xhigh")
        self.assertNotIn("fable", rows)
        self.assertNotIn("carbon", rows)
        self.assertEqual(rows["opus"]["provider"], "claude")
        self.assertEqual(rows["opus"]["status"], "completed")
        self.assertEqual(rows["opus"]["effective_effort"], "max")

        # Antigravity で Gemini(既定=Neon 基準)・Carbon・Claude(Opus) それぞれの入力ティア分岐を確認
        ag_gemini_high = {r["reviewer"]: r for r in map(json.loads, self.config(
            "antigravity", "probe", "--effort", "high").splitlines())}
        self.assertEqual(ag_gemini_high["neon"]["effective_effort"], "high")
        self.assertEqual(ag_gemini_high["opus"]["effective_effort"], "xhigh")
        self.assertEqual(ag_gemini_high["neon"]["root_family"], "gemini")
        self.assertEqual(ag_gemini_high["neon"]["effort_tier"], "T4")
        ag_carbon_high = {r["reviewer"]: r for r in map(json.loads, self.config(
            "antigravity", "probe", "--effort", "high", "--root-model", "gemini-4-carbon-high").splitlines())}
        self.assertEqual(ag_carbon_high["neon"]["effective_effort"], "xhigh")
        self.assertEqual(ag_carbon_high["opus"]["effective_effort"], "max")
        self.assertEqual(ag_carbon_high["neon"]["root_family"], "gemini-carbon")
        self.assertEqual(ag_carbon_high["neon"]["effort_tier"], "T5")
        self.assertEqual(ag_carbon_high["neon"]["root_model"], "gemini-4-carbon-high")
        ag_opus_high = {r["reviewer"]: r for r in map(json.loads, self.config(
            "antigravity", "probe", "--effort", "high", "--root-model", "claude-opus-5-6").splitlines())}
        self.assertEqual(ag_opus_high["neon"]["effective_effort"], "medium")
        self.assertEqual(ag_opus_high["opus"]["effective_effort"], "high")
        self.assertEqual(ag_opus_high["neon"]["root_family"], "claude")
        self.assertEqual(ag_opus_high["neon"]["effort_tier"], "T3")
        self.assertEqual(ag_opus_high["neon"]["root_model"], "claude-opus-5-6")

        ultra_rows = {r["reviewer"]: r for r in map(json.loads, self.config(
            "antigravity", "probe", "--effort", "ultra").splitlines())}
        self.assertEqual(ultra_rows["opus"]["requested_effort"], "ultra")
        self.assertEqual(ultra_rows["opus"]["effective_effort"], "max")
        self.assertEqual(ultra_rows["neon"]["requested_effort"], "ultra")
        self.assertEqual(ultra_rows["neon"]["effective_effort"], "xhigh")

        self.config("antigravity", "probe", ok=False)
        self.config("codex", "probe", ok=False)
        for auto_arg in ((), ("--effort", ""), ("--effort", "auto")):
            claude_rows = {r["reviewer"]: r for r in map(json.loads, self.config(
                "claude-code", "probe", *auto_arg).splitlines())}
            self.assertNotIn("fable", claude_rows)
            self.assertEqual(claude_rows["opus"]["requested_effort"], "high")
            self.assertEqual(claude_rows["neon"]["requested_effort"], "high")
            self.assertEqual(claude_rows["neon"]["effective_effort"], "medium")

    def test_probe_distinguishes_not_installed_needs_login_and_execution_error(self):
        # 1) すべて未導入 → unavailable + error_kind=not_installed
        not_installed = {r["reviewer"]: r for r in map(json.loads, self.config(
            "antigravity", "probe", "--effort", "high").splitlines())}
        self.assertEqual(set(not_installed), {"astra", "opus", "neon"})
        for name, expected_model in (
            ("astra", "gpt-6.3-astra"),
            ("neon", "gemini-4-neon-high"),
            ("opus", "claude-opus-5-6"),
        ):
            self.assertEqual(not_installed[name]["status"], "unavailable")
            self.assertEqual(not_installed[name]["error_kind"], "not_installed")
            self.assertEqual(not_installed[name]["model"], expected_model)
            self.assertEqual(not_installed[name]["root_family"], "gemini")
            self.assertEqual(not_installed[name]["effort_tier"], "T4")
            self.assertNotIn("effective_effort", not_installed[name])
            self.assertNotIn("root_model", not_installed[name])
            self.assertNotIn("login_command", not_installed[name])
        not_installed_opus = {r["reviewer"]: r for r in map(json.loads, self.config(
            "antigravity", "probe", "--effort", "high", "--root-model", "claude-opus-5-6").splitlines())}
        self.assertEqual(not_installed_opus["neon"]["model"], "gemini-4-neon-medium")
        self.assertEqual(not_installed_opus["neon"]["root_family"], "claude")
        self.assertEqual(not_installed_opus["neon"]["effort_tier"], "T3")
        self.assertEqual(not_installed_opus["neon"]["root_model"], "claude-opus-5-6")

        # 2) 各 CLI は導入済みだが未ログイン（claude auth status / codex login status / agy models が失敗）
        claude = write_executable(
            self.bin / "claude",
            f"#!{sys.executable}\n"
            "import sys\n"
            "if sys.argv[1:3] == ['auth', 'status']:\n"
            "    raise SystemExit(1)\n"
            "raise AssertionError('unlogged-in claude should not be invoked')\n",
        )
        write_executable(
            self.bin / "codex",
            f"#!{sys.executable}\n"
            "import sys\n"
            "if sys.argv[1:3] == ['login', 'status']:\n"
            "    raise SystemExit(1)\n"
            "raise AssertionError('unlogged-in codex should not be invoked')\n",
        )
        agy = write_executable(
            self.bin / "agy",
            f"#!{sys.executable}\n"
            "import sys\n"
            "if sys.argv[1:] == ['models']:\n"
            "    raise SystemExit(1)\n"
            "raise AssertionError('unlogged-in agy should not be invoked')\n",
        )

        unlogged = {r["reviewer"]: r for r in map(json.loads, self.config(
            "antigravity", "probe", "--effort", "high").splitlines())}
        for name, cmd, expected_model in (
            ("opus", "claude auth login", "claude-opus-5-6"),
            ("astra", "codex login", "gpt-6.3-astra"),
            ("neon", "agy", "gemini-4-neon-high"),
        ):
            self.assertEqual(unlogged[name]["status"], "needs_login")
            self.assertEqual(unlogged[name]["error_kind"], "needs_login")
            self.assertEqual(unlogged[name]["login_command"], cmd)
            self.assertEqual(unlogged[name]["model"], expected_model)
            self.assertEqual(unlogged[name]["root_family"], "gemini")
            self.assertEqual(unlogged[name]["effort_tier"], "T4")
            self.assertNotIn("effective_effort", unlogged[name])
            self.assertIn(cmd, unlogged[name]["reason"])
        unlogged_opus = {r["reviewer"]: r for r in map(json.loads, self.config(
            "antigravity", "probe", "--effort", "high", "--root-model", "claude-opus-5-6").splitlines())}
        self.assertEqual(unlogged_opus["neon"]["model"], "gemini-4-neon-medium")
        self.assertEqual(unlogged_opus["neon"]["root_family"], "claude")
        self.assertEqual(unlogged_opus["neon"]["effort_tier"], "T3")
        self.assertEqual(unlogged_opus["neon"]["root_model"], "claude-opus-5-6")

        # 3) ログイン済みだが実行エラー（応答不正）→ failed + error_kind=execution_error
        write_executable(
            claude,
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "if sys.argv[1:3] == ['auth', 'status']:\n"
            "    raise SystemExit(0)\n"
            "model = sys.argv[sys.argv.index('--model') + 1]\n"
            "print(json.dumps(dict(subtype='success', result='WRONG', modelUsage={model: {}})))\n",
        )
        errored = {r["reviewer"]: r for r in map(json.loads, self.config(
            "antigravity", "probe", "--effort", "high").splitlines())}
        self.assertNotIn("fable", errored)
        self.assertEqual(errored["opus"]["status"], "failed")
        self.assertEqual(errored["opus"]["error_kind"], "execution_error")
        self.assertNotIn("login_command", errored["opus"])

        # 4) probe 経由の agy 呼び出しで --disable-slash-commands・制約ヘッダ・denied_actions 診断が全製品 dist に反映される
        write_executable(
            agy,
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "if sys.argv[1:] == ['models']:\n"
            "    print('gemini-4-carbon-medium\\ngemini-4-carbon-high\\ngemini-4-hydrogen-high\\ngemini-4-neon-high')\n"
            "    raise SystemExit(0)\n"
            "assert '--disable-slash-commands' in sys.argv, sys.argv\n"
            "assert '--mode' not in sys.argv, sys.argv\n"
            "payload = json.loads(sys.stdin.readline())\n"
            "assert payload['message']['content'].startswith('[AGENT_SKILLS_WORKER_MODE]\\n')\n"
            "model = sys.argv[sys.argv.index('--model') + 1]\n"
            "print(json.dumps({'event': 'init', 'init': {'model': model}}))\n"
            "print(json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': '', 'denied_actions': [{'action': 'read_file', 'display_name': 'ReadFile'}]}}))\n"
            "sys.stderr.write('headless auto-denied\\n')\n",
        )
        for product in ("claude-code", "codex", "antigravity"):
            with self.subTest(product=product):
                probed = {r["reviewer"]: r for r in map(json.loads, self.config(
                    product, "probe", "--effort", "high").splitlines())}
                self.assertEqual(probed["neon"]["status"], "failed")
                self.assertEqual(probed["neon"]["error_kind"], "execution_error")
                self.assertIn("denied_actions: read_file(ReadFile)", probed["neon"]["reason"])
                self.assertIn("headless auto-denied", probed["neon"]["reason"])

        write_executable(
            agy,
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "if sys.argv[1:] == ['models']:\n"
            "    print('gemini-4-carbon-medium\\ngemini-4-carbon-high\\ngemini-4-neon-high')\n"
            "    raise SystemExit(0)\n"
            "model = sys.argv[sys.argv.index('--model') + 1]\n"
            "print(json.dumps({'event': 'init', 'init': {'model': model}}))\n"
            "print(json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': 'OMNI_REVIEW_OK'}}))\n",
        )
        for product in ("claude-code", "codex", "antigravity"):
            with self.subTest(product=product, case="ok"):
                probed = {r["reviewer"]: r for r in map(json.loads, self.config(
                    product, "probe", "--effort", "high").splitlines())}
                self.assertEqual(probed["neon"]["status"], "completed")

    def test_auto_configure_detects_logged_in_clis_handles_indeterminate_and_standalone(self):
        # 1) 全外部 CLI 未導入 → 自製品の既定担当 1 体のみを保存
        for product, expected_plan, expected_changes in (
            ("claude-code", ["opus"], ["opus"]),
            ("codex", ["astra"], ["astra"]),
            ("antigravity", ["neon"], ["neon"]),
        ):
            saved = json.loads(self.config(product, "auto"))
            self.assertEqual(
                saved,
                {"version": 1, "plan": expected_plan, "changes": expected_changes},
            )

        # 2) ~/.local/bin/claude（PATH 外の安全フォールバック）と agy（ログイン済み・neon あり）、codex（未ログイン）
        local_bin = self.home / ".local/bin"
        local_bin.mkdir(parents=True)
        claude = write_executable(
            local_bin / "claude",
            f"#!{sys.executable}\n"
            "import sys\n"
            "assert sys.argv[1:] == ['auth', 'status'], sys.argv\n"
            "raise SystemExit(0)\n",
        )
        codex = write_executable(
            self.bin / "codex",
            f"#!{sys.executable}\n"
            "import sys\n"
            "assert sys.argv[1:] == ['login', 'status'], sys.argv\n"
            "raise SystemExit(1)\n",
        )
        agy = write_executable(
            self.bin / "agy",
            f"#!{sys.executable}\n"
            "import sys\n"
            "assert sys.argv[1:] == ['models'], sys.argv\n"
            "print('gemini-4-neon-high')\n",
        )

        self.assertEqual(
            json.loads(self.config("codex", "auto")),
            {
                "version": 1,
                "plan": ["astra", "opus", "neon"],
                "changes": ["astra", "opus", "neon"],
            },
        )
        self.assertEqual(
            json.loads(self.config("antigravity", "auto")),
            {
                "version": 1,
                "plan": ["neon", "opus"],
                "changes": ["neon", "opus"],
            },
        )
        self.assertEqual(
            json.loads(self.config("claude-code", "auto")),
            {
                "version": 1,
                "plan": ["opus", "neon"],
                "changes": ["opus", "neon"],
            },
        )

        # 到達不能な表外上位モデル (neon max) のみ掲載時は model_unavailable 扱いとなり採用されない
        write_executable(
            agy,
            f"#!{sys.executable}\n"
            "import sys\n"
            "assert sys.argv[1:] == ['models'], sys.argv\n"
            "print('gemini-4-neon-max')\n",
        )
        out_of_table = json.loads(self.config("codex", "auto"))
        self.assertEqual(out_of_table["plan"], ["astra", "opus"])
        self.assertEqual(out_of_table["changes"], ["astra", "opus"])
        write_executable(
            agy,
            f"#!{sys.executable}\n"
            "import sys\n"
            "assert sys.argv[1:] == ['models'], sys.argv\n"
            "print('gemini-4-neon-high')\n",
        )

        # 3) 不正な設定（廃止担当や旧キー diff）も auto で現行 2 区分へ上書き復旧できる
        codex_cfg = self.root / "config/agent-skills/reviews/codex.json"
        codex_cfg.write_text(json.dumps({"version": 1, "plan": ["astra", "carbon"], "diff": ["astra", "fable"]}), encoding="utf-8")
        self.config("codex", "show", ok=False)
        recovered = json.loads(self.config("codex", "auto"))
        self.assertEqual(
            recovered,
            {
                "version": 1,
                "plan": ["astra", "opus", "neon"],
                "changes": ["astra", "opus", "neon"],
            },
        )
        self.assertEqual(json.loads(self.config("codex", "show"))["plan"], ["astra", "opus", "neon"])
        self.assertEqual(json.loads(self.config("codex", "show"))["changes"], ["astra", "opus", "neon"])

        # 4) 通常非ゼロ終了（未ログイン・ログアウト）は claude・agy とも既存設定から確実に除外される
        write_executable(agy, f"#!{sys.executable}\nraise SystemExit(1)\n")
        write_executable(claude, f"#!{sys.executable}\nraise SystemExit(1)\n")
        self.assertEqual(
            json.loads(self.config("codex", "auto")),
            {"version": 1, "plan": ["astra"], "changes": ["astra"]},
        )

        # 5) 判定不能な担当は工程ごとに有効な既存設定を維持し、復旧結果を保存する
        for executable in (claude, agy, codex):
            write_executable(
                executable,
                f"#!{sys.executable}\nimport os, signal\nos.kill(os.getpid(), signal.SIGTERM)\n",
            )
        existing = {"version": 1, "plan": ["astra", "opus"], "changes": ["astra", "opus"]}
        changes_only = {"version": 1, "plan": ["opus"], "changes": ["opus", "astra"]}
        defaults = {"version": 1, "plan": ["astra"], "changes": ["astra"]}
        mixed = {"version": 1, "plan": ["astra", "opus", "carbon", 7], "changes": ["astra", "neon", "sol", None]}
        for product, saved, expected, notice in (
            ("codex", existing, existing, "既存設定を維持"),
            ("claude-code", changes_only, changes_only, "既存設定を維持"),
            ("codex", "{", defaults, "除外しました"),
            ("codex", {"version": 1, "plan": ["astra", "opus"], "diff": ["astra"]}, defaults, "除外しました"),
            ("codex", mixed, {"version": 1, "plan": ["astra", "opus"], "changes": ["astra", "neon"]}, "既存設定を維持"),
            ("codex", None, defaults, "除外しました"),
        ):
            with self.subTest(product=product, saved=saved):
                path = self.root / f"config/agent-skills/reviews/{product}.json"
                if saved is None:
                    self.config(product, "reset")
                else:
                    path.write_text(saved if isinstance(saved, str) else json.dumps(saved), encoding="utf-8")
                # 共通スクリプトの配置先と --product が異なる場合も確認する。
                result = self.cli("codex", "auto", "--product", product)
                self.assertEqual(json.loads(result.stdout), expected)
                self.assertEqual(json.loads(path.read_text(encoding="utf-8")), expected)
                self.assertIn(notice, result.stderr)

        # 6) PATH に含まれるワークスペース配下のローカル CLI ラッパーも解決でき、--if-missing は既存設定を保持する
        self.config("claude-code", "reset")
        write_executable(self.work / "codex", f"#!{sys.executable}\nraise SystemExit(0)\n")
        local_env = {**self.env, "PATH": str(self.work) + os.pathsep + str(self.bin)}
        entry = ROOT / "scripts/omni_review.py"
        local_res = subprocess.run([sys.executable, "-B", entry, "auto", "--product", "claude-code"],
                                   env=local_env, cwd=self.work, text=True, capture_output=True)
        self.assertEqual(local_res.returncode, 0, local_res.stderr)
        self.assertEqual(
            json.loads(local_res.stdout),
            {"version": 1, "plan": ["opus", "astra"], "changes": ["opus", "astra"]},
        )
        # 手動保存した設定は auto --if-missing で上書きされない
        self.config("claude-code", "save", "--plan", "opus", "--changes", "opus")
        kept = subprocess.run([sys.executable, "-B", entry, "auto", "--if-missing", "--product", "claude-code"],
                              env=local_env, cwd=self.work, text=True, capture_output=True)
        self.assertEqual(kept.returncode, 0, kept.stderr)
        self.assertEqual(
            json.loads(kept.stdout),
            {"version": 1, "plan": ["opus"], "changes": ["opus"]},
        )

    def test_probe_reviewers_parallelizes_prechecks_and_preserves_order_and_errors(self):
        mod = load_script_module("omni_review_parallel", ROOT / "scripts/omni_review.py")

        # 1) 前提確認で例外が起きた場合は invoke に進まず、出力も出さずに例外を送出する
        for failing_target in ("cli", "agy"):
            with self.subTest(failing_target=failing_target):
                err_buf = io.StringIO()
                cli_side_effect = (
                    RuntimeError("cli precheck boom")
                    if failing_target == "cli"
                    else lambda provider: ("logged_in", f"/fake/{provider}")
                )
                agy_side_effect = (
                    RuntimeError("agy precheck boom")
                    if failing_target == "agy"
                    else lambda *args, **kwargs: (set(), "", False)
                )
                with (
                    mock.patch.object(mod.review_providers, "cli_login_state", side_effect=cli_side_effect),
                    mock.patch.object(mod.review_providers, "resolve_agy", return_value="/fake/agy"),
                    mock.patch.object(mod.review_providers, "get_agy_availability_with_meta", side_effect=agy_side_effect),
                    mock.patch.object(mod.review_providers, "invoke", side_effect=AssertionError("unexpected invoke")),
                    redirect_stdout(err_buf),
                ):
                    with self.assertRaisesRegex(RuntimeError, f"{failing_target} precheck boom"):
                        mod.probe_reviewers("antigravity", "high")
                self.assertEqual(err_buf.getvalue(), "")

        # 2) scripts/omni_review.py 本体をサブプロセス実行し、対象外部 CLI の事前確認が並列動作し出力順を保つことを確認する
        write_executable(
            self.bin / "claude",
            f"#!{sys.executable}\n"
            "import json, os, pathlib, sys, time\n"
            "sync = pathlib.Path(os.environ['PROBE_SYNC_DIR'])\n"
            "(sync / 'claude.invoked').write_text('1')\n"
            "peers = [p for p in os.environ['PROBE_PEERS'].split(',') if p]\n"
            "if 'claude' not in peers:\n"
            "    raise AssertionError('claude should not be invoked for claude-code')\n"
            "if sys.argv[1:3] == ['auth', 'status']:\n"
            "    (sync / 'claude.started').write_text('1')\n"
            "    deadline = time.monotonic() + 3.0\n"
            "    while not all((sync / f'{p}.started').exists() for p in peers):\n"
            "        if time.monotonic() >= deadline:\n"
            "            (sync / 'claude.timeout').write_text('1')\n"
            "            raise SystemExit(2)\n"
            "        time.sleep(0.01)\n"
            "    raise SystemExit(0)\n"
            "model = sys.argv[sys.argv.index('--model') + 1]\n"
            "print(json.dumps({'subtype': 'success', 'result': 'OMNI_REVIEW_OK', 'modelUsage': {model: {}}}))\n",
        )
        write_executable(
            self.bin / "codex",
            f"#!{sys.executable}\n"
            "import json, os, pathlib, sys, time\n"
            "sync = pathlib.Path(os.environ['PROBE_SYNC_DIR'])\n"
            "peers = [p for p in os.environ['PROBE_PEERS'].split(',') if p]\n"
            "logged_in = os.environ.get('PROBE_CODEX_LOGGED_IN') == '1'\n"
            "if sys.argv[1:3] == ['login', 'status']:\n"
            "    (sync / 'codex.started').write_text('1')\n"
            "    deadline = time.monotonic() + 3.0\n"
            "    while not all((sync / f'{p}.started').exists() for p in peers):\n"
            "        if time.monotonic() >= deadline:\n"
            "            (sync / 'codex.timeout').write_text('1')\n"
            "            raise SystemExit(2)\n"
            "        time.sleep(0.01)\n"
            "    raise SystemExit(0 if logged_in else 1)\n"
            "if not logged_in:\n"
            "    raise AssertionError('unlogged-in codex should not run')\n"
            "pathlib.Path(sys.argv[sys.argv.index('--output-last-message') + 1]).write_text('OMNI_REVIEW_OK\\n')\n"
            "print(json.dumps({'type': 'turn.completed', 'model': sys.argv[sys.argv.index('--model') + 1]}))\n",
        )
        write_executable(
            self.bin / "agy",
            f"#!{sys.executable}\n"
            "import json, os, pathlib, sys, time\n"
            "sync = pathlib.Path(os.environ['PROBE_SYNC_DIR'])\n"
            "peers = [p for p in os.environ['PROBE_PEERS'].split(',') if p]\n"
            "if sys.argv[1:] == ['models']:\n"
            "    (sync / 'agy.started').write_text('1')\n"
            "    deadline = time.monotonic() + 3.0\n"
            "    while not all((sync / f'{p}.started').exists() for p in peers):\n"
            "        if time.monotonic() >= deadline:\n"
            "            (sync / 'agy.timeout').write_text('1')\n"
            "            raise SystemExit(2)\n"
            "        time.sleep(0.01)\n"
            "    print('gemini-4-carbon-medium\\ngemini-4-hydrogen-high\\ngemini-4-neon-high\\ngemini-4-neon-medium')\n"
            "    raise SystemExit(0)\n"
            "model = sys.argv[sys.argv.index('--model') + 1]\n"
            "print(json.dumps({'event': 'init', 'init': {'model': model}}))\n"
            "print(json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': 'OMNI_REVIEW_OK'}}))\n",
        )
        for product, peers, codex_logged_in, expected_order, opus_status, astra_status in (
            ("antigravity", "claude,codex,agy", "0", ["neon", "astra", "opus"], "completed", "needs_login"),
            ("claude-code", "codex,agy", "1", ["opus", "astra", "neon"], "needs_agent", "completed"),
        ):
            with self.subTest(product=product):
                sync_dir = self.root / f"probe-sync-{product}"
                sync_dir.mkdir()
                proc = subprocess.run(
                    [sys.executable, "-I", "-S", "-B", ROOT / "scripts/omni_review.py", "probe", "--product", product, "--effort", "high"],
                    env={
                        **self.env,
                        "PROBE_SYNC_DIR": str(sync_dir),
                        "PROBE_PEERS": peers,
                        "PROBE_CODEX_LOGGED_IN": codex_logged_in,
                    },
                    cwd=self.work,
                    text=True,
                    capture_output=True,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(list(sync_dir.glob("*.timeout")), [])
                cli_rows = [json.loads(line) for line in proc.stdout.splitlines()]
                self.assertEqual([row["reviewer"] for row in cli_rows], expected_order)
                by_name = {row["reviewer"]: row for row in cli_rows}
                self.assertEqual(by_name["neon"]["status"], "completed")
                self.assertEqual(by_name["opus"]["status"], opus_status)
                self.assertEqual(by_name["astra"]["status"], astra_status)
                if product == "claude-code":
                    self.assertFalse((sync_dir / "claude.invoked").exists())


if __name__ == "__main__":
    unittest.main()
