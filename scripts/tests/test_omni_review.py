"""配布した初期設定・接続確認を、実際の認証やユーザー設定に触れず確かめる。"""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[2]
NAME = "omni-review-config"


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
            for kind, expected in zip(("plan-review", "implementation-review"), team):
                self.assertEqual(self.config(product, "team", kind), expected)
        self.config("codex", "save", "--plan", "astra", "fable", "--diff", "sol", "opus")
        self.assertEqual(self.config("codex", "team", "plan-review"), "astra fable")
        self.assertEqual(self.config("codex", "team", "architecture-alignment-review"), "sol opus")
        self.config("codex", "save", "--plan", "astra", "--diff", "unknown", ok=False)
        self.assertEqual(self.config("codex", "team", "implementation-review"), "sol opus")
        self.assertEqual(self.config("claude-code", "team", "plan-review"), "fable")
        path = self.root / "config/agent-skills/reviews/codex.json"
        path.write_text("{")
        self.config("codex", "show", ok=False)
        self.config("codex", "reset")
        self.assertFalse(path.exists())
        self.assertEqual(self.config("codex", "team", "plan-review"), "astra")

    def test_claude_diff_and_fix_include_selected_sources(self):
        project = self.root / "project"
        project.mkdir()
        env = {**os.environ, "XDG_CONFIG_HOME": self.env["XDG_CONFIG_HOME"],
               "IMPLEMENTATION_CROSS_REVIEW_DIR": str(self.root / "runs")}
        scripts = ROOT / "dist/claude-code/skills/implementation-review/scripts"

        def run(*args):
            result = subprocess.run(args, cwd=project, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout

        def start(*options):
            output = run("bash", scripts / "new-run.sh", *options)
            line = next(line for line in output.splitlines() if line.startswith("実行フォルダ: "))
            return Path(line.removeprefix("実行フォルダ: "))

        run("git", "init", "-q")
        run("git", "-c", "user.name=test", "-c", "user.email=test@example.invalid",
            "-c", "commit.gpgSign=false", "commit", "--allow-empty", "-qm", "base")
        source = project / "sample.txt"
        source.write_text("example content\n" * 15000 + "end-of-reviewed-input\n")
        initial = start("initial")
        self.assertEqual(json.loads((initial / "reviewers.json").read_text())["reviewers"], ["opus"])
        (initial / "requirements.md").write_text("R1: 全差分を確認する")
        (initial / "references.md").write_text("比較対象の元の契約")
        run("bash", scripts / "prepare.sh", "--uncommitted", initial)
        prompt = (initial / "prompt.md").read_text()
        self.assertIn("+end-of-reviewed-input", prompt)
        self.assertIn("比較対象の元の契約", prompt)
        self.config("claude-code", "save", "--plan", "astra", "--diff", "neon", "sol")
        followup = start("--followup", initial, "--only", "opus", "fix")
        self.assertEqual(json.loads((followup / "reviewers.json").read_text())["reviewers"], ["opus"])
        source.write_text("修正後の内容\n")
        (followup / "fixes.md").write_text("F1: 指摘箇所を修正")
        run("bash", scripts / "prepare.sh", followup)
        self.assertIn("修正後の内容", (followup / "prompt.md").read_text())
        configured = start("next")
        self.assertEqual(json.loads((configured / "reviewers.json").read_text())["reviewers"], ["neon", "sol"])

    def test_claude_prepared_cleanup_keeps_legacy_gpt_result(self):
        package = ROOT / "dist/claude-code/skills/implementation-review/scripts"
        old = self.root / "prepared"
        old.mkdir()
        (old / "prompt.md").write_text("既存候補を確認")
        (old / "source.txt").write_text(str(self.root))
        (old / "scope.txt").write_text("一括整備の候補")
        cli = self.root / "codex"
        cli.write_text(f"#!{sys.executable}\nimport pathlib, sys\n"
                       "assert sys.argv[sys.argv.index('--model')+1] == 'gpt-6.2-sol'\n"
                       "pathlib.Path(sys.argv[sys.argv.index('--output-last-message')+1]).write_text('legacy answer')\n")
        cli.chmod(0o755)
        env = {**self.env, "PATH": str(self.root) + os.pathsep + os.environ["PATH"]}
        for selector in (("--model", "gpt-6.2-sol"), ("--only", "sol")):
            result = subprocess.run(["bash", package / "review.sh", *selector, "--effort", "high", old],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((old / "review.md").read_text(), "legacy answer")
            self.assertFalse((old / "reviewers.json").exists())

    def test_probe_uses_product_auth_and_fixed_prompt(self):
        command = self.root / "claude"
        command.write_text(
            f"#!{sys.executable}\n"
            "import json, pathlib, sys\n"
            "model = sys.argv[sys.argv.index('--model') + 1]\n"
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
            else:
                self.assertEqual(rows["fable"]["status"], "failed")
                if product == "codex":
                    self.assertEqual(rows["opus"]["status"], "completed")
                else:
                    self.assertEqual(rows["opus"]["provider"], "agy")
                    self.assertEqual(rows["opus"]["status"], "unavailable")
            self.assertEqual(rows["carbon"]["phases"], ["plan"])
            self.assertEqual(rows["neon"]["phases"], ["diff"])
            self.assertEqual(rows["carbon"]["status"], "unavailable")
        self.assertFalse((self.root / "config").exists())
