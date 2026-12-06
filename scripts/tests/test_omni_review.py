"""配布した初期設定・接続確認を、実際の認証やユーザー設定に触れず確かめる。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[2]
NAME = "configure-reviews"


class OmniSetup(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="omni-setup-test-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = {**os.environ, "XDG_CONFIG_HOME": str(self.root / "config"),
                    "HOME": str(self.root), "PATH": str(self.root), "CODEX_THREAD_ID": ""}

    def cli(self, product, script, *args, ok=True):
        entry = ROOT / "dist" / product / "skills" / NAME / "scripts" / script
        command = subprocess.run([sys.executable, "-I", "-S", "-B", entry, *args],
                                 env=self.env, cwd=self.root, text=True, capture_output=True)
        if ok:
            self.assertEqual(command.returncode, 0, command.stderr)
        else:
            self.assertNotEqual(command.returncode, 0)
        return command.stdout.strip()

    def config(self, product, action, *args, **kwargs):
        return self.cli(product, "omni_review.py", action, product, *args, **kwargs)

    def test_persist_change_cancel_and_reset_for_one_product(self):
        for product, team in (("codex", ("astra", "sol")), ("antigravity", ("carbon", "neon")),
                              ("claude-code", ("fable", "opus"))):
            for kind, expected in zip(("review-plan", "review-changes"), team):
                self.assertEqual(self.config(product, "team", kind), expected)
        self.config("codex", "save", "--plan", "astra", "fable", "--diff", "sol", "opus")
        self.assertEqual(self.config("codex", "team", "review-plan"), "astra fable")
        self.assertEqual(self.config("codex", "team", "review-architecture"), "sol opus")
        self.config("codex", "save", "--plan", "astra", "--diff", "unknown", ok=False)
        self.assertEqual(self.config("codex", "team", "review-changes"), "sol opus")
        self.assertEqual(self.config("claude-code", "team", "review-plan"), "fable")
        path = self.root / "config/agent-skills/reviews/codex.json"
        path.write_text("{")
        self.config("codex", "show", ok=False)
        self.config("codex", "reset")
        self.assertFalse(path.exists())
        self.assertEqual(self.config("codex", "team", "review-plan"), "astra")

    def test_claude_diff_and_fix_include_selected_sources(self):
        project = self.root / "project"
        project.mkdir()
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

        run("git", "init", "-q")
        run("git", "-c", "user.name=test", "-c", "user.email=test@example.invalid",
            "-c", "commit.gpgSign=false", "commit", "--allow-empty", "-qm", "base")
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

        self.config("claude-code", "save", "--plan", "astra", "--diff", "neon", "sol")
        followup = start("fix", "--followup", str(initial), "--team", "opus")
        self.assertEqual(json.loads((followup / "run.json").read_text())["reviewers"], ["opus"])
        source.write_text("修正後の内容\n")
        (followup / "fixes.md").write_text("F1: 指摘箇所を修正\n")
        run(sys.executable, "-I", "-S", "-B", str(review), "prepare", str(followup), "--cd", str(project))
        followup_prompt = (followup / "prompt.md").read_text()
        self.assertIn("# 実装の修正確認", followup_prompt)
        self.assertIn("修正後の内容", (followup / "materials/source/sample.txt").read_text())

        configured = start("next")
        self.assertEqual(json.loads((configured / "run.json").read_text())["reviewers"], ["neon", "sol"])

    def test_claude_mixed_team_combines_external_run_and_native_record(self):
        project = self.root / "project-mixed"
        project.mkdir()
        review = ROOT / "dist/claude-code/skills/review-changes/scripts/review.py"
        cli = self.root / "codex"
        cli.write_text(
            f"#!{sys.executable}\nimport json, pathlib, sys\n"
            "assert sys.argv[sys.argv.index('--model') + 1] == 'gpt-6.2-sol'\n"
            "pathlib.Path(sys.argv[sys.argv.index('--output-last-message') + 1]).write_text('sol answer\\n')\n"
            "print(json.dumps({'type': 'turn.completed', 'model': 'gpt-6.2-sol'}))\n"
        )
        cli.chmod(0o755)
        env = {**self.env, "PATH": str(self.root) + os.pathsep + os.environ["PATH"]}

        def run(*args):
            result = subprocess.run(args, cwd=project, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout

        run("git", "init", "-q")
        run("git", "-c", "user.name=test", "-c", "user.email=test@example.invalid",
            "-c", "commit.gpgSign=false", "commit", "--allow-empty", "-qm", "base")
        (project / "a.py").write_text("x = 1\n")
        self.config("claude-code", "save", "--plan", "fable", "--diff", "opus", "sol")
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
        command = self.root / "claude"
        command.write_text(
            f"#!{sys.executable}\n"
            "import json, pathlib, sys\n"
            "if sys.argv[1:3] == ['auth', 'status']:\n"
            "    raise SystemExit(0)\n"
            "model = sys.argv[sys.argv.index('--model') + 1]\n"
            "effort = sys.argv[sys.argv.index('--effort') + 1]\n"
            "assert effort == 'high', effort\n"
            "assert '--tools' in sys.argv and sys.argv[sys.argv.index('--tools')+1] == ''\n"
            "assert 'OMNI_REVIEW_OK' in sys.stdin.read()\n"
            "assert not list(pathlib.Path.cwd().iterdir())\n"
            "answer = 'OMNI_REVIEW_OK' if 'opus' in model else 'invalid'\n"
            "print(json.dumps(dict(subtype='success',result=answer,modelUsage={model:{}})))\n")
        command.chmod(0o755)
        for product in ("claude-code", "codex", "antigravity"):
            rows = {r["reviewer"]: r for r in map(json.loads, self.cli(
                product, "probe.py", product, "--effort", "high").splitlines())}
            if product == "claude-code":
                self.assertEqual(rows["fable"]["status"], "needs_agent")
                self.assertEqual(rows["opus"]["status"], "needs_agent")
                self.assertEqual(rows["fable"]["requested_effort"], "high")
                self.assertEqual(rows["astra"]["provider"], "codex")
            elif product == "codex":
                self.assertEqual(rows["astra"]["provider"], "agent")
                self.assertEqual(rows["astra"]["status"], "needs_agent")
                self.assertEqual(rows["sol"]["status"], "needs_agent")
                self.assertEqual(rows["terra"]["status"], "needs_agent")
                self.assertEqual(rows["astra"]["requested_effort"], "high")
                self.assertEqual(rows["fable"]["status"], "failed")
                self.assertEqual(rows["opus"]["provider"], "claude")
                self.assertEqual(rows["opus"]["status"], "completed")
                self.assertEqual(rows["opus"]["requested_effort"], "high")
                self.assertEqual(rows["opus"]["effective_effort"], "high")
            else:
                self.assertEqual(rows["fable"]["status"], "failed")
                self.assertEqual(rows["opus"]["provider"], "claude")
                self.assertEqual(rows["opus"]["status"], "completed")
                self.assertEqual(rows["opus"]["requested_effort"], "high")
                self.assertEqual(rows["opus"]["effective_effort"], "high")
                self.assertEqual(rows["astra"]["provider"], "codex")
            self.assertEqual(rows["carbon"]["phases"], ["plan"])
            self.assertEqual(rows["neon"]["phases"], ["diff"])
            self.assertEqual(rows["carbon"]["status"], "unavailable")
        self.assertFalse((self.root / "config").exists())

    def test_probe_clamps_agy_and_claude_efforts_to_supported_ceilings(self):
        agy = self.root / "agy"
        agy.write_text(
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "if sys.argv[1:] == ['models']:\n"
            "    print('gemini-4-carbon-low\\ngemini-4-carbon-medium\\ngemini-4-carbon-high\\ngemini-4-neon-xhigh')\n"
            "    raise SystemExit(0)\n"
            "model = sys.argv[sys.argv.index('--model') + 1]\n"
            "print(json.dumps({'event': 'init', 'init': {'model': model}}))\n"
            "print(json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': 'OMNI_REVIEW_OK'}}))\n")
        agy.chmod(0o755)
        claude = self.root / "claude"
        claude.write_text(
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "if sys.argv[1:3] == ['auth', 'status']:\n"
            "    raise SystemExit(0)\n"
            "model = sys.argv[sys.argv.index('--model') + 1]\n"
            "effort = sys.argv[sys.argv.index('--effort') + 1]\n"
            "assert effort in ('low', 'medium', 'high', 'xhigh', 'max'), effort\n"
            "print(json.dumps(dict(subtype='success', result='OMNI_REVIEW_OK', modelUsage={model: {}})))\n")
        claude.chmod(0o755)

        rows = {r["reviewer"]: r for r in map(json.loads, self.cli(
            "antigravity", "probe.py", "antigravity", "--effort", "Extra").splitlines())}
        self.assertEqual(rows["carbon"]["status"], "completed")
        self.assertEqual(rows["carbon"]["model"], "gemini-4-carbon-high")
        self.assertEqual(rows["carbon"]["requested_effort"], "xhigh")
        self.assertEqual(rows["carbon"]["effective_effort"], "high")
        self.assertEqual(rows["neon"]["status"], "completed")
        self.assertEqual(rows["neon"]["model"], "gemini-4-neon-xhigh")
        self.assertEqual(rows["neon"]["effective_effort"], "xhigh")
        self.assertEqual(rows["opus"]["provider"], "claude")
        self.assertEqual(rows["opus"]["status"], "completed")
        self.assertEqual(rows["opus"]["effective_effort"], "xhigh")

        ultra_rows = {r["reviewer"]: r for r in map(json.loads, self.cli(
            "antigravity", "probe.py", "antigravity", "--effort", "ultra").splitlines())}
        self.assertEqual(ultra_rows["fable"]["requested_effort"], "ultra")
        self.assertEqual(ultra_rows["fable"]["effective_effort"], "max")
        self.assertEqual(ultra_rows["neon"]["requested_effort"], "ultra")
        self.assertEqual(ultra_rows["neon"]["effective_effort"], "xhigh")

        self.cli("antigravity", "probe.py", "antigravity", ok=False)
        self.cli("codex", "probe.py", "codex", ok=False)
        for auto_arg in ((), ("--effort", ""), ("--effort", "auto")):
            claude_rows = {r["reviewer"]: r for r in map(json.loads, self.cli(
                "claude-code", "probe.py", "claude-code", *auto_arg).splitlines())}
            self.assertEqual(claude_rows["fable"]["requested_effort"], "high")
            self.assertEqual(claude_rows["carbon"]["requested_effort"], "high")
            self.assertEqual(claude_rows["carbon"]["effective_effort"], "high")

    def test_probe_distinguishes_not_installed_needs_login_and_execution_error(self):
        # 1) すべて未導入 → unavailable + error_kind=not_installed
        not_installed = {r["reviewer"]: r for r in map(json.loads, self.cli(
            "antigravity", "probe.py", "antigravity", "--effort", "high").splitlines())}
        for name in ("carbon", "neon", "fable", "opus", "astra", "sol"):
            self.assertEqual(not_installed[name]["status"], "unavailable")
            self.assertEqual(not_installed[name]["error_kind"], "not_installed")
            self.assertNotIn("login_command", not_installed[name])

        # 2) 各 CLI は導入済みだが未ログイン（claude auth status / codex login status / agy models が失敗）
        claude = self.root / "claude"
        claude.write_text(
            f"#!{sys.executable}\n"
            "import sys\n"
            "if sys.argv[1:3] == ['auth', 'status']:\n"
            "    raise SystemExit(1)\n"
            "raise AssertionError('unlogged-in claude should not be invoked')\n")
        claude.chmod(0o755)
        codex = self.root / "codex"
        codex.write_text(
            f"#!{sys.executable}\n"
            "import sys\n"
            "if sys.argv[1:3] == ['login', 'status']:\n"
            "    raise SystemExit(1)\n"
            "raise AssertionError('unlogged-in codex should not be invoked')\n")
        codex.chmod(0o755)
        agy = self.root / "agy"
        agy.write_text(
            f"#!{sys.executable}\n"
            "import sys\n"
            "if sys.argv[1:] == ['models']:\n"
            "    raise SystemExit(1)\n"
            "raise AssertionError('unlogged-in agy should not be invoked')\n")
        agy.chmod(0o755)

        unlogged = {r["reviewer"]: r for r in map(json.loads, self.cli(
            "antigravity", "probe.py", "antigravity", "--effort", "high").splitlines())}
        for name, cmd in (("fable", "claude auth login"), ("opus", "claude auth login"),
                          ("astra", "codex login"), ("sol", "codex login"),
                          ("carbon", "agy"), ("neon", "agy")):
            self.assertEqual(unlogged[name]["status"], "needs_login")
            self.assertEqual(unlogged[name]["error_kind"], "needs_login")
            self.assertEqual(unlogged[name]["login_command"], cmd)
            self.assertIn(cmd, unlogged[name]["reason"])

        # 3) ログイン済みだが実行エラー（応答不正）→ failed + error_kind=execution_error
        claude.write_text(
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "if sys.argv[1:3] == ['auth', 'status']:\n"
            "    raise SystemExit(0)\n"
            "model = sys.argv[sys.argv.index('--model') + 1]\n"
            "print(json.dumps(dict(subtype='success', result='WRONG', modelUsage={model: {}})))\n")
        claude.chmod(0o755)
        errored = {r["reviewer"]: r for r in map(json.loads, self.cli(
            "antigravity", "probe.py", "antigravity", "--effort", "high").splitlines())}
        self.assertEqual(errored["opus"]["status"], "failed")
        self.assertEqual(errored["opus"]["error_kind"], "execution_error")
        self.assertNotIn("login_command", errored["opus"])

        # 4) probe.py 経由の agy 呼び出しで --disable-slash-commands・制約ヘッダ・denied_actions 診断が全製品 dist に反映される
        agy.write_text(
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "if sys.argv[1:] == ['models']:\n"
            "    print('gemini-4-carbon-high\\ngemini-4-neon-high')\n"
            "    raise SystemExit(0)\n"
            "assert '--disable-slash-commands' in sys.argv, sys.argv\n"
            "assert '--mode' not in sys.argv, sys.argv\n"
            "payload = json.loads(sys.stdin.readline())\n"
            "assert payload['message']['content'].startswith('[AGENT_SKILLS_WORKER_MODE]\\n')\n"
            "model = sys.argv[sys.argv.index('--model') + 1]\n"
            "print(json.dumps({'event': 'init', 'init': {'model': model}}))\n"
            "if 'carbon' in model:\n"
            "    print(json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': '', 'denied_actions': [{'action': 'read_file', 'display_name': 'ReadFile'}]}}))\n"
            "    sys.stderr.write('headless auto-denied\\n')\n"
            "else:\n"
            "    print(json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': 'OMNI_REVIEW_OK'}}))\n")
        agy.chmod(0o755)
        for product in ("claude-code", "codex", "antigravity"):
            with self.subTest(product=product):
                probed = {r["reviewer"]: r for r in map(json.loads, self.cli(
                    product, "probe.py", product, "--effort", "high").splitlines())}
                self.assertEqual(probed["carbon"]["status"], "failed")
                self.assertEqual(probed["carbon"]["error_kind"], "execution_error")
                self.assertIn("denied_actions: read_file(ReadFile)", probed["carbon"]["reason"])
                self.assertIn("headless auto-denied", probed["carbon"]["reason"])
                self.assertEqual(probed["neon"]["status"], "completed")
