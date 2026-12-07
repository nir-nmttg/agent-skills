"""配布した初期設定・接続確認を、実際の認証やユーザー設定に触れず確かめる。"""
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from contextlib import redirect_stdout
from unittest import mock

from _helpers import REPO_ROOT as ROOT, init_git_repo, load_script_module, write_executable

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

    def cli(self, product, script, *args, ok=True):
        entry = ROOT / "dist" / product / "skills" / NAME / "scripts" / script
        command = subprocess.run([sys.executable, "-I", "-S", "-B", entry, *args],
                                 env=self.env, cwd=self.work, text=True, capture_output=True)
        if ok:
            self.assertEqual(command.returncode, 0, command.stderr)
        else:
            self.assertNotEqual(command.returncode, 0)
        return command.stdout.strip()

    def config(self, product, action, *args, **kwargs):
        return self.cli(product, "omni_review.py", action, "--product", product, *args, **kwargs)

    def test_persist_change_cancel_and_reset_for_one_product(self):
        for product, team in (
            ("codex", (["astra"], ["sol"], ["sol"])),
            ("antigravity", (["carbon"], ["hydrogen"], ["neon"])),
            ("claude-code", (["opus"], ["sonnet"], ["opus"])),
        ):
            cfg = json.loads(self.config(product, "show"))
            self.assertEqual((cfg["plan"], cfg["architecture"], cfg["changes"]), team)
        self.config("codex", "save", "--plan", "astra", "opus", "--architecture", "sol", "sonnet", "--changes", "sol", "neon")
        cfg = json.loads(self.config("codex", "show"))
        self.assertEqual(cfg["plan"], ["astra", "opus"])
        self.assertEqual(cfg["architecture"], ["sol", "sonnet"])
        self.assertEqual(cfg["changes"], ["sol", "neon"])
        # 用途ごとに担当が異なるため --team は全製品・全引数で一律拒否され、既存設定を変えない
        for product, team_args in (
            ("codex", ("astra", "carbon")),
            ("codex", ("sol", "opus")),
            ("codex", ("unknown-model",)),
            ("claude-code", ("fable",)),
            ("claude-code", ("opus",)),
            ("antigravity", ("carbon", "neon")),
        ):
            entry = ROOT / "dist" / product / "skills" / NAME / "scripts/omni_review.py"
            bad_team = subprocess.run(
                [sys.executable, "-I", "-S", "-B", entry, "save", "--product", product, "--team", *team_args],
                env=self.env, cwd=self.work, text=True, capture_output=True,
            )
            self.assertNotEqual(bad_team.returncode, 0)
            self.assertIn("--plan", bad_team.stderr)
            self.assertIn("--architecture", bad_team.stderr)
            self.assertIn("--changes", bad_team.stderr)
        self.assertEqual(
            json.loads(self.config("codex", "show")),
            {"version": 1, "plan": ["astra", "opus"], "architecture": ["sol", "sonnet"], "changes": ["sol", "neon"]},
        )
        self.config("codex", "save", "--team", "astra", "--plan", "astra", ok=False)
        missing_arch = subprocess.run(
            [sys.executable, "-I", "-S", "-B", ROOT / "dist/codex/skills" / NAME / "scripts/omni_review.py",
             "save", "--product", "codex", "--plan", "astra", "--changes", "sol"],
            env=self.env, cwd=self.work, text=True, capture_output=True,
        )
        self.assertNotEqual(missing_arch.returncode, 0)
        self.assertNotIn("--team", missing_arch.stderr)
        self.assertIn("--architecture", missing_arch.stderr)
        self.config("codex", "save", "--plan", "astra", "--architecture", "sol", "--changes", "unknown", ok=False)
        # フェーズ違い（plan / architecture / changes それぞれ候補外）は全製品で拒否される
        for product, default_plan, default_arch, default_changes in (
            ("codex", "astra", "sol", "sol"),
            ("antigravity", "carbon", "hydrogen", "neon"),
            ("claude-code", "opus", "sonnet", "opus"),
        ):
            for wrong_plan in ("fable", "sol", "neon", "sonnet", "hydrogen"):
                entry = ROOT / "dist" / product / "skills" / NAME / "scripts/omni_review.py"
                bad_plan = subprocess.run(
                    [sys.executable, "-I", "-S", "-B", entry, "save", "--product", product,
                     "--plan", wrong_plan, "--architecture", default_arch, "--changes", default_changes],
                    env=self.env, cwd=self.work, text=True, capture_output=True,
                )
                self.assertNotEqual(bad_plan.returncode, 0)
                if wrong_plan == "fable":
                    self.assertIn("恒常設定に保存できません", bad_plan.stderr)
            for wrong_arch in ("fable", "astra", "carbon", "opus", "neon"):
                self.config(product, "save", "--plan", default_plan, "--architecture", wrong_arch, "--changes", default_changes, ok=False)
            for wrong_changes in ("fable", "astra", "carbon", "sonnet", "hydrogen"):
                self.config(product, "save", "--plan", default_plan, "--architecture", default_arch, "--changes", wrong_changes, ok=False)
        for retired in ("terra",):
            self.config("codex", "save", "--plan", retired, "--architecture", "sol", "--changes", "sol", ok=False)
            self.config("antigravity", "save", "--plan", "carbon", "--architecture", retired, "--changes", "neon", ok=False)
            self.config("claude-code", "save", "--plan", retired, "--architecture", "sonnet", "--changes", "opus", ok=False)
        self.assertEqual(json.loads(self.config("codex", "show"))["changes"], ["sol", "neon"])
        self.assertEqual(json.loads(self.config("claude-code", "show"))["plan"], ["opus"])
        self.assertEqual(json.loads(self.config("claude-code", "show"))["architecture"], ["sonnet"])
        path = self.root / "config/agent-skills/reviews/codex.json"
        # 旧設定（plan に fable が残存）は show と review-plan ではエラーになるが、設計適合・実装レビューは止めない
        claude_cfg_path = self.root / "config/agent-skills/reviews/claude-code.json"
        claude_cfg_path.parent.mkdir(parents=True, exist_ok=True)
        claude_cfg_path.write_text(
            json.dumps({"version": 1, "plan": ["fable"], "architecture": ["sonnet", "hydrogen"], "changes": ["opus", "neon"]}),
            encoding="utf-8",
        )
        show_err = subprocess.run(
            [sys.executable, "-I", "-S", "-B", ROOT / "dist/claude-code/skills" / NAME / "scripts/omni_review.py",
             "show", "--product", "claude-code"],
            env=self.env, cwd=self.work, text=True, capture_output=True,
        )
        self.assertNotEqual(show_err.returncode, 0)
        self.assertIn("scripts/link-skills.sh", show_err.stderr)
        self.assertIn("恒常設定に保存できません", show_err.stderr)
        diff_check = subprocess.run(
            [sys.executable, "-I", "-S", "-B", "-c",
             "import json, sys; sys.path.insert(0, sys.argv[1]); import review_config; "
             "print(json.dumps([review_config.reviewers('claude-code', 'review-changes'), "
             "review_config.reviewers('claude-code', 'review-architecture')]))",
             str(ROOT / "dist/claude-code/skills/review-changes/scripts")],
            env=self.env, cwd=self.work, text=True, capture_output=True,
        )
        self.assertEqual(diff_check.returncode, 0, diff_check.stderr)
        self.assertEqual(json.loads(diff_check.stdout), [["opus", "neon"], ["sonnet", "hydrogen"]])
        plan_check = subprocess.run(
            [sys.executable, "-I", "-S", "-B", "-c",
             "import sys; sys.path.insert(0, sys.argv[1]); import review_config; "
             "review_config.reviewers('claude-code', 'review-plan')",
             str(ROOT / "dist/claude-code/skills/review-plan/scripts")],
            env=self.env, cwd=self.work, text=True, capture_output=True,
        )
        self.assertNotEqual(plan_check.returncode, 0)
        self.assertIn("scripts/link-skills.sh", plan_check.stderr)
        # 旧キー（diff）のままの設定は changes 不足として再設定案内エラーを返す
        claude_cfg_path.write_text(
            json.dumps({"version": 1, "plan": ["opus"], "architecture": ["sonnet"], "diff": ["opus", "neon"]}),
            encoding="utf-8",
        )
        legacy_err = subprocess.run(
            [sys.executable, "-I", "-S", "-B", ROOT / "dist/claude-code/skills" / NAME / "scripts/omni_review.py",
             "show", "--product", "claude-code"],
            env=self.env, cwd=self.work, text=True, capture_output=True,
        )
        self.assertNotEqual(legacy_err.returncode, 0)
        self.assertIn("changes", legacy_err.stderr)
        self.assertIn("scripts/link-skills.sh", legacy_err.stderr)
        self.config("claude-code", "reset")
        # 候補外の担当（astra / carbon）が残った設定は show・review-changes でエラーになりつつ review-plan は止めず、save で復旧できる
        path.write_text(
            json.dumps({"version": 1, "plan": ["astra", "carbon"], "architecture": ["sol"], "changes": ["astra", "carbon"]}),
            encoding="utf-8",
        )
        self.config("codex", "show", ok=False)
        codex_plan_ok = subprocess.run(
            [sys.executable, "-I", "-S", "-B", "-c",
             "import json, sys; sys.path.insert(0, sys.argv[1]); import review_config; "
             "print(json.dumps(review_config.reviewers('codex', 'review-plan')))",
             str(ROOT / "dist/codex/skills/review-plan/scripts")],
            env=self.env, cwd=self.work, text=True, capture_output=True,
        )
        self.assertEqual(codex_plan_ok.returncode, 0, codex_plan_ok.stderr)
        self.assertEqual(json.loads(codex_plan_ok.stdout), ["astra", "carbon"])
        self.config("codex", "save", "--plan", "astra", "opus", "--architecture", "sol", "sonnet", "--changes", "sol", "opus")
        self.assertEqual(json.loads(self.config("codex", "show"))["plan"], ["astra", "opus"])
        self.assertEqual(json.loads(self.config("codex", "show"))["architecture"], ["sol", "sonnet"])
        self.assertEqual(json.loads(self.config("codex", "show"))["changes"], ["sol", "opus"])
        path.write_text("{")
        self.config("codex", "show", ok=False)
        self.config("codex", "reset")
        self.assertFalse(path.exists())
        self.assertEqual(json.loads(self.config("codex", "show"))["plan"], ["astra"])
        self.assertEqual(json.loads(self.config("codex", "show"))["architecture"], ["sol"])
        self.assertEqual(json.loads(self.config("codex", "show"))["changes"], ["sol"])
        # AGENT_SKILLS_PRODUCT による --product 省略
        self.env["AGENT_SKILLS_PRODUCT"] = "codex"
        try:
            self.assertEqual(json.loads(self.cli("codex", "omni_review.py", "show"))["plan"], ["astra"])
        finally:
            self.env.pop("AGENT_SKILLS_PRODUCT", None)

    def test_claude_diff_and_fix_include_selected_sources(self):
        project = self.root / "project"
        env = {**os.environ, "XDG_CONFIG_HOME": self.env["XDG_CONFIG_HOME"]}
        review = ROOT / "dist/claude-code/skills/review-changes/scripts/review.py"

        def run(*args):
            result = subprocess.run(args, cwd=project, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout

        def start(slug, *options):
            output = run(sys.executable, "-I", "-S", "-B", str(review),
                         "new-run", "--product", "claude-code", "review-changes", slug, *options)
            folder = Path(output.strip())
            self.addCleanup(lambda p=folder: shutil.rmtree(p, ignore_errors=True))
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
        self.assertIn("# 実装レビュー", prompt)
        self.assertIn("+end-of-reviewed-input", (initial / "materials/diff.patch").read_text())
        self.assertIn("比較対象の元の契約", (initial / "materials/reference/contract.md").read_text())

        self.config("claude-code", "save", "--plan", "astra", "--architecture", "hydrogen", "sol", "--changes", "neon", "sol")
        rejected_team = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(review),
             "new-run", "--product", "claude-code", "review-changes", "fix-bad", "--followup", str(initial), "--team", "opus"],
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
        self.assertIn("# 実装の修正確認", followup_prompt)
        self.assertIn("修正後の内容", (followup / "materials/repo/sample.txt").read_text())
        (followup / "root").mkdir(exist_ok=True)
        (followup / "root/answer.md").write_text("修正確認 OK\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", str(review), "record", str(followup), "root",
            "--effort", "ultra", "--model", "claude-opus-5-5")
        followup_status = json.loads((followup / "status.json").read_text())
        self.assertEqual(followup_status["status"], "completed")
        self.assertEqual(followup_status["results"][0]["model"], "claude-opus-5-5")
        self.assertEqual(followup_status["results"][0]["root_family"], "claude")
        self.assertEqual(followup_status["results"][0]["effort_tier"], "T6")
        self.assertEqual(followup_status["results"][0]["effective_effort"], "ultra")
        self.assertNotIn("root_model", followup_status["results"][0])

        configured = start("next")
        self.assertEqual(json.loads((configured / "run.json").read_text())["reviewers"], ["neon", "sol"])

    def test_claude_mixed_team_combines_external_run_and_native_record(self):
        project = self.root / "project-mixed"
        review = ROOT / "dist/claude-code/skills/review-changes/scripts/review.py"
        write_executable(
            self.bin / "codex",
            f"#!{sys.executable}\nimport json, pathlib, sys\n"
            "assert sys.argv[sys.argv.index('--model') + 1] == 'gpt-6.2-sol'\n"
            "pathlib.Path(sys.argv[sys.argv.index('--output-last-message') + 1]).write_text('sol answer\\n')\n"
            "print(json.dumps({'type': 'turn.completed', 'model': 'gpt-6.2-sol'}))\n",
        )
        env = {**self.env, "PATH": str(self.bin) + os.pathsep + os.environ["PATH"]}

        def run(*args):
            result = subprocess.run(args, cwd=project, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout

        init_git_repo(project, env=env)
        (project / "a.py").write_text("x = 1\n")
        self.config("claude-code", "save", "--plan", "opus", "--architecture", "sonnet", "sol", "--changes", "opus", "sol")
        folder = Path(run(sys.executable, "-I", "-S", "-B", str(review),
                          "new-run", "--product", "claude-code", "review-changes", "mixed").strip())
        self.addCleanup(lambda p=folder: shutil.rmtree(p, ignore_errors=True))
        (folder / "requirements.md").write_text("R1: 混合チーム確認\n")
        run(sys.executable, "-I", "-S", "-B", str(review), "prepare", str(folder),
            "--cd", str(project), "--uncommitted")
        run(sys.executable, "-I", "-S", "-B", str(review), "run", str(folder), "--effort", "auto")
        mid = json.loads((folder / "status.json").read_text())
        self.assertEqual(mid["status"], "incomplete")
        self.assertEqual({r["reviewer"]: r["status"] for r in mid["results"]}, {"opus": "pending", "sol": "completed"})

        (folder / "opus").mkdir(exist_ok=True)
        (folder / "opus/answer.md").write_text("opus answer\n")
        run(sys.executable, "-I", "-S", "-B", str(review), "record", str(folder), "opus", "--effort", "auto")
        done = json.loads((folder / "status.json").read_text())
        self.assertEqual(done["status"], "completed")
        self.assertEqual({r["reviewer"]: r["effective_effort"] for r in done["results"]}, {"opus": "high", "sol": "high"})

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
            self.assertNotIn("fable", rows)
            self.assertEqual(set(rows), {"opus", "sonnet", "astra", "sol", "carbon", "hydrogen", "neon"})
            if product == "claude-code":
                for native_name, expected_model in (("opus", "claude-opus-5-5"), ("sonnet", "claude-sonnet-5-5")):
                    self.assertEqual(rows[native_name]["status"], "needs_agent")
                    self.assertEqual(rows[native_name]["model"], expected_model)
                    self.assertEqual(rows[native_name]["root_family"], "claude")
                    self.assertEqual(rows[native_name]["effort_tier"], "T3")
                    self.assertEqual(rows[native_name]["requested_effort"], "high")
                    self.assertEqual(rows[native_name]["effective_effort"], "high")
                    self.assertNotIn("root_model", rows[native_name])
                self.assertEqual(rows["astra"]["provider"], "codex")
                self.assertEqual(rows["sol"]["provider"], "codex")
                self.assertEqual(rows["carbon"]["model"], "gemini-4-carbon-medium")
                self.assertEqual(rows["hydrogen"]["model"], "gemini-4-hydrogen-medium")
                self.assertEqual(rows["neon"]["model"], "gemini-4-neon-medium")
                self.assertEqual(rows["carbon"]["root_family"], "claude")
                self.assertEqual(rows["hydrogen"]["root_family"], "claude")
                self.assertEqual(rows["neon"]["root_family"], "claude")
                self.assertEqual(rows["carbon"]["effort_tier"], "T3")
                self.assertEqual(rows["hydrogen"]["effort_tier"], "T3")
                self.assertEqual(rows["neon"]["effort_tier"], "T3")
            elif product == "codex":
                for native_name, expected_model in (("astra", "gpt-6.2-astra"), ("sol", "gpt-6.2-sol")):
                    self.assertEqual(rows[native_name]["provider"], "agent")
                    self.assertEqual(rows[native_name]["status"], "needs_agent")
                    self.assertEqual(rows[native_name]["model"], expected_model)
                    self.assertEqual(rows[native_name]["root_family"], "codex")
                    self.assertEqual(rows[native_name]["effort_tier"], "T3")
                    self.assertEqual(rows[native_name]["requested_effort"], "high")
                    self.assertEqual(rows[native_name]["effective_effort"], "high")
                for claude_name, expected_model in (("opus", "claude-opus-5-5"), ("sonnet", "claude-sonnet-5-5")):
                    self.assertEqual(rows[claude_name]["provider"], "claude")
                    self.assertEqual(rows[claude_name]["status"], "completed")
                    self.assertEqual(rows[claude_name]["model"], expected_model)
                    self.assertEqual(rows[claude_name]["root_family"], "codex")
                    self.assertEqual(rows[claude_name]["effort_tier"], "T3")
                    self.assertEqual(rows[claude_name]["requested_effort"], "high")
                    self.assertEqual(rows[claude_name]["effective_effort"], "high")
                self.assertEqual(rows["carbon"]["model"], "gemini-4-carbon-medium")
                self.assertEqual(rows["hydrogen"]["model"], "gemini-4-hydrogen-medium")
                self.assertEqual(rows["neon"]["model"], "gemini-4-neon-medium")
                self.assertEqual(rows["carbon"]["root_family"], "codex")
                self.assertEqual(rows["hydrogen"]["root_family"], "codex")
                self.assertEqual(rows["neon"]["root_family"], "codex")
                self.assertEqual(rows["carbon"]["effort_tier"], "T3")
                self.assertEqual(rows["hydrogen"]["effort_tier"], "T3")
                self.assertEqual(rows["neon"]["effort_tier"], "T3")
            else:
                for claude_name, expected_model in (("opus", "claude-opus-5-5"), ("sonnet", "claude-sonnet-5-5")):
                    self.assertEqual(rows[claude_name]["provider"], "claude")
                    self.assertEqual(rows[claude_name]["status"], "completed")
                    self.assertEqual(rows[claude_name]["model"], expected_model)
                    self.assertEqual(rows[claude_name]["root_family"], "gemini")
                    self.assertEqual(rows[claude_name]["effort_tier"], "T4")
                    self.assertEqual(rows[claude_name]["requested_effort"], "high")
                    self.assertEqual(rows[claude_name]["effective_effort"], "xhigh")
                self.assertEqual(rows["astra"]["provider"], "codex")
                self.assertEqual(rows["sol"]["provider"], "codex")
                self.assertEqual(rows["astra"]["root_family"], "gemini")
                self.assertEqual(rows["sol"]["root_family"], "gemini")
                self.assertEqual(rows["astra"]["effort_tier"], "T4")
                self.assertEqual(rows["sol"]["effort_tier"], "T4")
                self.assertEqual(rows["carbon"]["model"], "gemini-4-carbon-medium")
                self.assertEqual(rows["hydrogen"]["model"], "gemini-4-hydrogen-high")
                self.assertEqual(rows["neon"]["model"], "gemini-4-neon-high")
                self.assertEqual(rows["carbon"]["root_family"], "gemini")
                self.assertEqual(rows["hydrogen"]["root_family"], "gemini")
                self.assertEqual(rows["neon"]["root_family"], "gemini")
                self.assertEqual(rows["carbon"]["effort_tier"], "T4")
                self.assertEqual(rows["hydrogen"]["effort_tier"], "T4")
                self.assertEqual(rows["neon"]["effort_tier"], "T4")
            self.assertEqual(rows["carbon"]["phases"], ["plan"])
            self.assertEqual(rows["hydrogen"]["phases"], ["architecture"])
            self.assertEqual(rows["neon"]["phases"], ["changes"])
            self.assertEqual(rows["opus"]["phases"], ["plan", "changes"])
            self.assertEqual(rows["sonnet"]["phases"], ["architecture"])
            self.assertEqual(rows["astra"]["phases"], ["plan"])
            self.assertEqual(rows["sol"]["phases"], ["architecture", "changes"])
            self.assertEqual(rows["carbon"]["status"], "unavailable")
            self.assertEqual(rows["hydrogen"]["status"], "unavailable")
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
        self.assertEqual(rows["carbon"]["status"], "completed")
        self.assertEqual(rows["carbon"]["model"], "gemini-4-carbon-high")
        self.assertEqual(rows["carbon"]["requested_effort"], "xhigh")
        self.assertEqual(rows["carbon"]["effective_effort"], "high")
        self.assertEqual(rows["neon"]["status"], "completed")
        self.assertEqual(rows["neon"]["model"], "gemini-4-neon-xhigh")
        self.assertEqual(rows["neon"]["requested_effort"], "xhigh")
        self.assertEqual(rows["neon"]["effective_effort"], "xhigh")
        self.assertNotIn("fable", rows)
        self.assertEqual(rows["opus"]["provider"], "claude")
        self.assertEqual(rows["opus"]["status"], "completed")
        self.assertEqual(rows["opus"]["effective_effort"], "max")

        # Antigravity で Gemini(既定=Neon 基準)・Carbon・Claude(Opus) それぞれの入力ティア分岐を確認
        ag_gemini_high = {r["reviewer"]: r for r in map(json.loads, self.config(
            "antigravity", "probe", "--effort", "high").splitlines())}
        self.assertEqual(ag_gemini_high["carbon"]["effective_effort"], "medium")
        self.assertEqual(ag_gemini_high["neon"]["effective_effort"], "high")
        self.assertEqual(ag_gemini_high["opus"]["effective_effort"], "xhigh")
        self.assertEqual(ag_gemini_high["carbon"]["root_family"], "gemini")
        self.assertEqual(ag_gemini_high["carbon"]["effort_tier"], "T4")
        ag_carbon_high = {r["reviewer"]: r for r in map(json.loads, self.config(
            "antigravity", "probe", "--effort", "high", "--root-model", "gemini-4-carbon-high").splitlines())}
        self.assertEqual(ag_carbon_high["carbon"]["effective_effort"], "high")
        self.assertEqual(ag_carbon_high["neon"]["effective_effort"], "xhigh")
        self.assertEqual(ag_carbon_high["opus"]["effective_effort"], "max")
        self.assertEqual(ag_carbon_high["carbon"]["root_family"], "gemini-carbon")
        self.assertEqual(ag_carbon_high["carbon"]["effort_tier"], "T5")
        self.assertEqual(ag_carbon_high["carbon"]["root_model"], "gemini-4-carbon-high")
        ag_opus_high = {r["reviewer"]: r for r in map(json.loads, self.config(
            "antigravity", "probe", "--effort", "high", "--root-model", "claude-opus-5-5").splitlines())}
        self.assertEqual(ag_opus_high["carbon"]["effective_effort"], "medium")
        self.assertEqual(ag_opus_high["neon"]["effective_effort"], "medium")
        self.assertEqual(ag_opus_high["opus"]["effective_effort"], "high")
        self.assertEqual(ag_opus_high["carbon"]["root_family"], "claude")
        self.assertEqual(ag_opus_high["carbon"]["effort_tier"], "T3")
        self.assertEqual(ag_opus_high["carbon"]["root_model"], "claude-opus-5-5")

        ultra_rows = {r["reviewer"]: r for r in map(json.loads, self.config(
            "antigravity", "probe", "--effort", "ultra").splitlines())}
        self.assertEqual(ultra_rows["opus"]["requested_effort"], "ultra")
        self.assertEqual(ultra_rows["opus"]["effective_effort"], "max")
        self.assertEqual(ultra_rows["carbon"]["requested_effort"], "ultra")
        self.assertEqual(ultra_rows["carbon"]["effective_effort"], "high")
        self.assertEqual(ultra_rows["neon"]["requested_effort"], "ultra")
        self.assertEqual(ultra_rows["neon"]["effective_effort"], "xhigh")

        self.config("antigravity", "probe", ok=False)
        self.config("codex", "probe", ok=False)
        for auto_arg in ((), ("--effort", ""), ("--effort", "auto")):
            claude_rows = {r["reviewer"]: r for r in map(json.loads, self.config(
                "claude-code", "probe", *auto_arg).splitlines())}
            self.assertNotIn("fable", claude_rows)
            self.assertEqual(claude_rows["opus"]["requested_effort"], "high")
            self.assertEqual(claude_rows["carbon"]["requested_effort"], "high")
            self.assertEqual(claude_rows["carbon"]["effective_effort"], "medium")
            self.assertEqual(claude_rows["neon"]["requested_effort"], "high")
            self.assertEqual(claude_rows["neon"]["effective_effort"], "medium")

    def test_probe_distinguishes_not_installed_needs_login_and_execution_error(self):
        # 1) すべて未導入 → unavailable + error_kind=not_installed
        not_installed = {r["reviewer"]: r for r in map(json.loads, self.config(
            "antigravity", "probe", "--effort", "high").splitlines())}
        self.assertEqual(set(not_installed), {"carbon", "hydrogen", "neon", "opus", "sonnet", "astra", "sol"})
        for name, expected_model in (
            ("carbon", "gemini-4-carbon-medium"),
            ("hydrogen", "gemini-4-hydrogen-high"),
            ("neon", "gemini-4-neon-high"),
            ("opus", "claude-opus-5-5"),
            ("sonnet", "claude-sonnet-5-5"),
            ("astra", "gpt-6.2-astra"),
            ("sol", "gpt-6.2-sol"),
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
            "antigravity", "probe", "--effort", "high", "--root-model", "claude-opus-5-5").splitlines())}
        self.assertEqual(not_installed_opus["carbon"]["model"], "gemini-4-carbon-medium")
        self.assertEqual(not_installed_opus["neon"]["model"], "gemini-4-neon-medium")
        self.assertEqual(not_installed_opus["carbon"]["root_family"], "claude")
        self.assertEqual(not_installed_opus["carbon"]["effort_tier"], "T3")
        self.assertEqual(not_installed_opus["carbon"]["root_model"], "claude-opus-5-5")

        # 2) 各 CLI は導入済みだが未ログイン（claude auth status / codex login status / agy models が失敗）
        claude = write_executable(
            self.bin / "claude",
            f"#!{sys.executable}\n"
            "import sys\n"
            "if sys.argv[1:3] == ['auth', 'status']:\n"
            "    raise SystemExit(1)\n"
            "raise AssertionError('unlogged-in claude should not be invoked')\n",
        )
        codex = write_executable(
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
            ("opus", "claude auth login", "claude-opus-5-5"),
            ("sonnet", "claude auth login", "claude-sonnet-5-5"),
            ("astra", "codex login", "gpt-6.2-astra"),
            ("sol", "codex login", "gpt-6.2-sol"),
            ("carbon", "agy", "gemini-4-carbon-medium"),
            ("hydrogen", "agy", "gemini-4-hydrogen-high"),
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
            "antigravity", "probe", "--effort", "high", "--root-model", "claude-opus-5-5").splitlines())}
        self.assertEqual(unlogged_opus["carbon"]["model"], "gemini-4-carbon-medium")
        self.assertEqual(unlogged_opus["carbon"]["root_family"], "claude")
        self.assertEqual(unlogged_opus["carbon"]["effort_tier"], "T3")
        self.assertEqual(unlogged_opus["carbon"]["root_model"], "claude-opus-5-5")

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
                for agy_name in ("carbon", "hydrogen", "neon"):
                    self.assertEqual(probed[agy_name]["status"], "failed")
                    self.assertEqual(probed[agy_name]["error_kind"], "execution_error")
                    self.assertIn("denied_actions: read_file(ReadFile)", probed[agy_name]["reason"])
                    self.assertIn("headless auto-denied", probed[agy_name]["reason"])

        write_executable(
            agy,
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "if sys.argv[1:] == ['models']:\n"
            "    print('gemini-4-carbon-medium\\ngemini-4-carbon-high\\ngemini-4-hydrogen-high\\ngemini-4-neon-high')\n"
            "    raise SystemExit(0)\n"
            "model = sys.argv[sys.argv.index('--model') + 1]\n"
            "print(json.dumps({'event': 'init', 'init': {'model': model}}))\n"
            "print(json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': 'OMNI_REVIEW_OK'}}))\n",
        )
        for product in ("claude-code", "codex", "antigravity"):
            with self.subTest(product=product, case="ok"):
                probed = {r["reviewer"]: r for r in map(json.loads, self.config(
                    product, "probe", "--effort", "high").splitlines())}
                self.assertEqual(probed["carbon"]["status"], "completed")
                self.assertEqual(probed["hydrogen"]["status"], "completed")
                self.assertEqual(probed["neon"]["status"], "completed")

    def test_auto_configure_detects_logged_in_clis_handles_indeterminate_and_standalone(self):
        # 1) 全外部 CLI 未導入 → 自製品の既定担当 1 体のみを保存
        for product, expected_plan, expected_arch, expected_changes in (
            ("claude-code", ["opus"], ["sonnet"], ["opus"]),
            ("codex", ["astra"], ["sol"], ["sol"]),
            ("antigravity", ["carbon"], ["hydrogen"], ["neon"]),
        ):
            saved = json.loads(self.config(product, "auto"))
            self.assertEqual(
                saved,
                {"version": 1, "plan": expected_plan, "architecture": expected_arch, "changes": expected_changes},
            )

        # 2) ~/.local/bin/claude（PATH 外の安全フォールバック）と agy（ログイン済み・carbon/hydrogen/neon あり）、codex（未ログイン）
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
            "print('gemini-4-carbon-high\\ngemini-4-hydrogen-high\\ngemini-4-neon-high')\n",
        )

        self.assertEqual(
            json.loads(self.config("codex", "auto")),
            {
                "version": 1,
                "plan": ["astra", "opus", "carbon"],
                "architecture": ["sol", "sonnet", "hydrogen"],
                "changes": ["sol", "opus", "neon"],
            },
        )
        self.assertEqual(
            json.loads(self.config("antigravity", "auto")),
            {
                "version": 1,
                "plan": ["carbon", "opus"],
                "architecture": ["hydrogen", "sonnet"],
                "changes": ["neon", "opus"],
            },
        )
        self.assertEqual(
            json.loads(self.config("claude-code", "auto")),
            {
                "version": 1,
                "plan": ["opus", "carbon"],
                "architecture": ["sonnet", "hydrogen"],
                "changes": ["opus", "neon"],
            },
        )

        # 到達不能な表外上位モデル (carbon xhigh / hydrogen max / neon max) のみ掲載時は model_unavailable 扱いとなり採用されない
        write_executable(
            agy,
            f"#!{sys.executable}\n"
            "import sys\n"
            "assert sys.argv[1:] == ['models'], sys.argv\n"
            "print('gemini-4-carbon-xhigh\\ngemini-4-hydrogen-max\\ngemini-4-neon-max')\n",
        )
        out_of_table = json.loads(self.config("codex", "auto"))
        self.assertEqual(out_of_table["plan"], ["astra", "opus"])
        self.assertEqual(out_of_table["architecture"], ["sol", "sonnet"])
        self.assertEqual(out_of_table["changes"], ["sol", "opus"])
        write_executable(
            agy,
            f"#!{sys.executable}\n"
            "import sys\n"
            "assert sys.argv[1:] == ['models'], sys.argv\n"
            "print('gemini-4-carbon-high\\ngemini-4-hydrogen-high\\ngemini-4-neon-high')\n",
        )

        # 3) 不正な設定（plan に fable / 旧キー diff）も auto で現行 3 区分へ上書き復旧できる
        codex_cfg = self.root / "config/agent-skills/reviews/codex.json"
        codex_cfg.write_text(json.dumps({"version": 1, "plan": ["astra", "fable"], "diff": ["astra", "carbon", "terra"]}), encoding="utf-8")
        self.config("codex", "show", ok=False)
        recovered = json.loads(self.config("codex", "auto"))
        self.assertEqual(
            recovered,
            {
                "version": 1,
                "plan": ["astra", "opus", "carbon"],
                "architecture": ["sol", "sonnet", "hydrogen"],
                "changes": ["sol", "opus", "neon"],
            },
        )
        self.assertEqual(json.loads(self.config("codex", "show"))["plan"], ["astra", "opus", "carbon"])
        self.assertEqual(json.loads(self.config("codex", "show"))["architecture"], ["sol", "sonnet", "hydrogen"])
        self.assertEqual(json.loads(self.config("codex", "show"))["changes"], ["sol", "opus", "neon"])

        # 4) 通常非ゼロ終了（未ログイン・ログアウト）は claude・agy とも既存設定から確実に除外される
        write_executable(agy, f"#!{sys.executable}\nraise SystemExit(1)\n")
        write_executable(claude, f"#!{sys.executable}\nraise SystemExit(1)\n")
        self.assertEqual(
            json.loads(self.config("codex", "auto")),
            {"version": 1, "plan": ["astra"], "architecture": ["sol"], "changes": ["sol"]},
        )

        # 5) シグナル終了などの判定不能は、既存 3 区分 JSON からフェーズ別に現行候補を引き継ぎ stderr に注記する
        write_executable(
            claude,
            f"#!{sys.executable}\nimport os, signal\nos.kill(os.getpid(), signal.SIGTERM)\n",
        )
        write_executable(
            agy,
            f"#!{sys.executable}\nimport os, signal\nos.kill(os.getpid(), signal.SIGTERM)\n",
        )
        write_executable(
            codex,
            f"#!{sys.executable}\nimport os, signal\nos.kill(os.getpid(), signal.SIGTERM)\n",
        )
        codex_cfg.write_text(
            json.dumps({"version": 1, "plan": ["astra", "fable"], "architecture": ["sol"], "changes": ["sol", "opus"]}),
            encoding="utf-8",
        )
        entry = ROOT / "dist/codex/skills/configure-reviews/scripts/omni_review.py"
        kept_plan_migrated = subprocess.run([sys.executable, "-I", "-S", "-B", entry, "auto", "--product", "codex"],
                                            env=self.env, cwd=self.work, text=True, capture_output=True)
        self.assertEqual(kept_plan_migrated.returncode, 0, kept_plan_migrated.stderr)
        self.assertEqual(
            json.loads(kept_plan_migrated.stdout),
            {"version": 1, "plan": ["astra", "opus"], "architecture": ["sol"], "changes": ["sol", "opus"]},
        )
        self.assertIn("既存設定を維持", kept_plan_migrated.stderr)

        self.config("codex", "reset")
        excluded = subprocess.run([sys.executable, "-I", "-S", "-B", entry, "auto", "--product", "codex"],
                                  env=self.env, cwd=self.work, text=True, capture_output=True)
        self.assertEqual(excluded.returncode, 0, excluded.stderr)
        self.assertEqual(json.loads(excluded.stdout)["plan"], ["astra"])
        self.assertEqual(json.loads(excluded.stdout)["architecture"], ["sol"])
        self.assertEqual(json.loads(excluded.stdout)["changes"], ["sol"])
        self.assertIn("除外しました", excluded.stderr)

        # 6) PATH に含まれるワークスペース配下のローカル CLI ラッパーも解決できる
        self.config("claude-code", "reset")
        write_executable(self.work / "codex", f"#!{sys.executable}\nraise SystemExit(0)\n")
        local_env = {**self.env, "PATH": str(self.work) + os.pathsep + str(self.bin)}
        local_res = subprocess.run([sys.executable, "-B", entry, "auto", "--product", "claude-code"],
                                   env=local_env, cwd=self.work, text=True, capture_output=True)
        self.assertEqual(local_res.returncode, 0, local_res.stderr)
        self.assertEqual(
            json.loads(local_res.stdout),
            {"version": 1, "plan": ["opus", "astra"], "architecture": ["sonnet", "sol"], "changes": ["opus", "sol"]},
        )

    def test_probe_reviewers_parallelizes_prechecks_and_preserves_order_and_errors(self):
        mod = load_script_module("omni_review_parallel", ROOT / "scripts/omni_review.py")

        # 1) claude / codex の cli_login_state と agy の get_agy_availability_with_meta が並列起動され、出力順を維持する
        for product, expected_order, barrier_count in (
            ("antigravity", ["carbon", "astra", "opus", "hydrogen", "sol", "sonnet", "neon"], 3),
            ("claude-code", ["opus", "astra", "carbon", "sonnet", "sol", "hydrogen", "neon"], 2),
        ):
            with self.subTest(product=product):
                barrier = threading.Barrier(barrier_count, timeout=3.0)
                precheck_calls = []
                lock = threading.Lock()

                def fake_cli_login(provider):
                    with lock:
                        precheck_calls.append(provider)
                    barrier.wait()
                    return ("logged_in", f"/fake/{provider}")

                def fake_agy_avail(command, reviewers, run_dir, prod, force_refresh=False):
                    with lock:
                        precheck_calls.append("agy")
                    barrier.wait()
                    return {"gemini-4-carbon-medium", "gemini-4-hydrogen-medium", "gemini-4-neon-medium"}, "", False

                def fake_invoke(name, prompt, effort, run_dir, available, agy_error, prod, root_model=None):
                    (run_dir / name).mkdir(exist_ok=True)
                    (run_dir / name / "answer.md").write_text("OMNI_REVIEW_OK\n", encoding="utf-8")
                    return {
                        "reviewer": name,
                        "provider": mod.review_providers.reviewer_model(name, prod)[0],
                        "model": "mock-model",
                        "root_family": "claude" if prod == "claude-code" else "gemini",
                        "effort_tier": "T3" if prod == "claude-code" else "T4",
                        "requested_effort": effort,
                        "effective_effort": "high",
                        "status": "completed",
                    }

                buf = io.StringIO()
                with (
                    mock.patch.object(mod.review_providers, "cli_login_state", side_effect=fake_cli_login),
                    mock.patch.object(mod.review_providers, "resolve_agy", return_value="/fake/agy"),
                    mock.patch.object(mod.review_providers, "get_agy_availability_with_meta", side_effect=fake_agy_avail),
                    mock.patch.object(mod.review_providers, "invoke", side_effect=fake_invoke),
                    redirect_stdout(buf),
                ):
                    mod.probe_reviewers(product, "high")

                expected_prechecks = {"claude", "codex", "agy"} if product == "antigravity" else {"codex", "agy"}
                self.assertEqual(set(precheck_calls), expected_prechecks)
                rows = [json.loads(line) for line in buf.getvalue().splitlines()]
                self.assertEqual([row["reviewer"] for row in rows], expected_order)
                by_name = {row["reviewer"]: row for row in rows}
                self.assertEqual(by_name["carbon"]["status"], "completed")
                self.assertEqual(by_name["astra"]["status"], "completed")
                if product == "claude-code":
                    self.assertEqual(by_name["opus"]["status"], "needs_agent")
                else:
                    self.assertEqual(by_name["opus"]["status"], "completed")

        # 2) 前提確認で例外が起きた場合は invoke に進まず、出力も出さずに例外を送出する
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

        # 3) scripts/omni_review.py 本体をサブプロセス実行し、claude / codex / agy の事前確認が並列に動作することを確認する
        sync_dir = self.root / "probe-sync"
        sync_dir.mkdir()
        write_executable(
            self.bin / "claude",
            f"#!{sys.executable}\n"
            "import json, os, pathlib, sys, time\n"
            "sync = pathlib.Path(os.environ['PROBE_SYNC_DIR'])\n"
            "if sys.argv[1:3] == ['auth', 'status']:\n"
            "    (sync / 'claude.started').write_text('1')\n"
            "    deadline = time.monotonic() + 3.0\n"
            "    while not ((sync / 'codex.started').exists() and (sync / 'agy.started').exists()):\n"
            "        if time.monotonic() >= deadline:\n"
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
            "if sys.argv[1:3] == ['login', 'status']:\n"
            "    (sync / 'codex.started').write_text('1')\n"
            "    deadline = time.monotonic() + 3.0\n"
            "    while not ((sync / 'claude.started').exists() and (sync / 'agy.started').exists()):\n"
            "        if time.monotonic() >= deadline:\n"
            "            raise SystemExit(2)\n"
            "        time.sleep(0.01)\n"
            "    raise SystemExit(1)\n"
            "raise AssertionError('unlogged-in codex should not run')\n",
        )
        write_executable(
            self.bin / "agy",
            f"#!{sys.executable}\n"
            "import json, os, pathlib, sys, time\n"
            "sync = pathlib.Path(os.environ['PROBE_SYNC_DIR'])\n"
            "if sys.argv[1:] == ['models']:\n"
            "    (sync / 'agy.started').write_text('1')\n"
            "    deadline = time.monotonic() + 3.0\n"
            "    while not ((sync / 'claude.started').exists() and (sync / 'codex.started').exists()):\n"
            "        if time.monotonic() >= deadline:\n"
            "            raise SystemExit(2)\n"
            "        time.sleep(0.01)\n"
            "    print('gemini-4-carbon-medium\\ngemini-4-hydrogen-high\\ngemini-4-neon-high')\n"
            "    raise SystemExit(0)\n"
            "model = sys.argv[sys.argv.index('--model') + 1]\n"
            "print(json.dumps({'event': 'init', 'init': {'model': model}}))\n"
            "print(json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': 'OMNI_REVIEW_OK'}}))\n",
        )
        proc = subprocess.run(
            [sys.executable, "-I", "-S", "-B", ROOT / "scripts/omni_review.py", "probe", "--product", "antigravity", "--effort", "high"],
            env={**self.env, "PROBE_SYNC_DIR": str(sync_dir)},
            cwd=self.work,
            text=True,
            capture_output=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        cli_rows = [json.loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual(
            [row["reviewer"] for row in cli_rows],
            ["carbon", "astra", "opus", "hydrogen", "sol", "sonnet", "neon"],
        )
        by_name = {row["reviewer"]: row for row in cli_rows}
        self.assertEqual(by_name["carbon"]["status"], "completed")
        self.assertEqual(by_name["opus"]["status"], "completed")
        self.assertEqual(by_name["astra"]["status"], "needs_login")
        self.assertEqual(by_name["sol"]["status"], "needs_login")


if __name__ == "__main__":
    unittest.main()
