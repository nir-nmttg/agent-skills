"""Antigravity review runner contracts checked with fake headless CLIs."""
from __future__ import annotations

from contextlib import redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from _helpers import REPO_ROOT as SOURCE_ROOT, copy_review_scripts, load_script_module, run_cmd as run

AGY_STUB = r'''#!/usr/bin/env python3
import json, os, pathlib, sys
args = sys.argv[1:]
if args == ["models"]:
    print(os.environ.get("FAKE_AGY_MODELS", ""))
    raise SystemExit(0)
model = args[args.index("--model") + 1]
base = pathlib.Path(os.environ["CAPTURE_DIR"])
capture = {
    "provider": "agy",
    "model": model,
    "args": args,
    "stdin": sys.stdin.read(),
    "workspace_files": sorted(p.relative_to(pathlib.Path.cwd()).as_posix() for p in pathlib.Path.cwd().rglob("*") if p.is_file()),
}
def save():
    number = len(list(base.glob("agy-*.json")))
    (base / f"agy-{number}.json").write_text(json.dumps(capture), encoding="utf-8")
save()
count_file = base / ("count-" + model)
count = int(count_file.read_text()) if count_file.exists() else 0
count_file.write_text(str(count + 1))
print(json.dumps({"event":"init","init":{"model":model,"cwd":os.getcwd(),"tools":[]}}))
failed = model in os.environ.get("FAKE_AGY_FAIL_FIRST", "").split(",") and count == 0
print(json.dumps({"event":"result","result":{"status":"ERROR" if failed else "SUCCESS","response":"" if failed else "Review completed"}}))
raise SystemExit(1 if failed else 0)
'''

CLAUDE_STUB = r'''#!/usr/bin/env python3
import json, os, pathlib, sys
base = pathlib.Path(os.environ["CAPTURE_DIR"])
capture = {
    "provider": "claude",
    "args": sys.argv[1:],
    "stdin": sys.stdin.read(),
    "workspace_files": sorted(p.relative_to(pathlib.Path.cwd()).as_posix() for p in pathlib.Path.cwd().rglob("*") if p.is_file()),
}
(base / "claude.json").write_text(json.dumps(capture), encoding="utf-8")
args = sys.argv[1:]
if os.environ.get("FAKE_CLAUDE_STDERR"):
    print(os.environ["FAKE_CLAUDE_STDERR"], file=sys.stderr)
    raise SystemExit(1)
model = args[args.index("--model") + 1]
print(json.dumps({"type":"result","subtype":"success","is_error":False,"result":"Opus review completed","modelUsage":{model:{}}}))
'''

CODEX_STUB = r'''#!/usr/bin/env python3
import json, os, pathlib, sys
args = sys.argv[1:]
base = pathlib.Path(os.environ["CAPTURE_DIR"])
capture = {
    "provider": "codex",
    "args": args,
    "stdin": sys.stdin.read(),
    "workspace_files": sorted(p.relative_to(pathlib.Path.cwd()).as_posix() for p in pathlib.Path.cwd().rglob("*") if p.is_file()),
}
(base / "codex.json").write_text(json.dumps(capture), encoding="utf-8")
answer = pathlib.Path(args[args.index("--output-last-message") + 1])
answer.write_text("Codex review completed", encoding="utf-8")
model = args[args.index("--model") + 1]
print(json.dumps({"type":"thread.started","thread_id":"test"}))
print(json.dumps({"type":"turn.completed","model":model}))
'''


class AntigravityReviews(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="antigravity-reviews-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.skills = self.base / "skills checkout"
        self.skills.mkdir()
        (self.skills / ".agent-skills-root").write_text("test\n", encoding="utf-8")
        runner_dir = self.skills / "scripts"
        copy_review_scripts(runner_dir, extra=("omni_review.py",))
        for kind in ("review-plan", "review-changes", "review-architecture"):
            shutil.copytree(SOURCE_ROOT / "skills" / kind / "assets", self.skills / "skills" / kind / "assets")
        self.runner = runner_dir / "review.py"
        self.project = self.base / "sample project"
        self.project.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "Review Test")
        self.git("config", "user.email", "review-test@example.invalid")
        (self.project / "README.md").write_text("設計と実装の前提\n", encoding="utf-8")
        (self.project / "src").mkdir()
        (self.project / "src/app.py").write_text("value = 1\n", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-qm", "baseline")
        self.head = self.git("rev-parse", "HEAD").stdout.strip()
        self.fakebin = self.base / "bin"
        self.fakebin.mkdir()
        self.capture = self.base / "captures"
        self.capture.mkdir()
        self.home = self.base / "home"
        self.home.mkdir()
        self.xdg = self.base / "xdg"
        self.write_cli("agy", AGY_STUB)
        self.write_cli("claude", CLAUDE_STUB)
        self.write_cli("codex", CODEX_STUB)
        self.env = {
            **os.environ,
            "PATH": str(self.fakebin) + os.pathsep + os.environ.get("PATH", ""),
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.xdg),
            "XDG_CACHE_HOME": str(self.base / "cache"),
            "CAPTURE_DIR": str(self.capture),
            "FAKE_AGY_MODELS": "",
        }

    def configure(self, plan=None, architecture=None, changes=None):
        path = self.xdg / "agent-skills/reviews/antigravity.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({
                "version": 1,
                "plan": plan or ["carbon"],
                "architecture": architecture or ["hydrogen"],
                "changes": changes or ["neon"],
            }),
            encoding="utf-8",
        )

    def git(self, *args):
        return run("git", "-C", self.project, *args)

    def write_cli(self, name, content):
        path = self.fakebin / name
        path.write_text(content, encoding="utf-8")
        path.chmod(0o755)

    def new_run(self, kind, slug, *extra):
        result = run(sys.executable, "-I", "-S", "-B", self.runner, "new-run", "--product", "antigravity", kind, slug,
                     *extra, cwd=self.project, env=self.env)
        return Path(result.stdout.strip())

    def prepare_plan(self, slug):
        run_dir = self.new_run("review-plan", slug)
        (run_dir / "requirements.md").write_text("R1: 固定 roster を確認する\n", encoding="utf-8")
        (run_dir / "design.md").write_text("同じ入力を使う。\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", run_dir,
            "--cd", self.project, env=self.env)
        return run_dir

    def prepare_candidate(self, kind="review-changes", slug="candidate"):
        run_dir = self.new_run(kind, slug)
        if kind == "review-changes":
            (run_dir / "requirements.md").write_text("R1: 変更後も既存契約を保つ\n", encoding="utf-8")
        elif kind == "review-architecture":
            (run_dir / "constraints.md").write_text("依存は内向きに保つ\n", encoding="utf-8")
        (self.project / "src/app.py").write_text("value = 2\n", encoding="utf-8")
        (self.project / "src/new.py").write_text("print('new')\n", encoding="utf-8")
        tree = self.candidate_tree()
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", run_dir,
            "--cd", self.project, "--uncommitted", "--source-head", self.head,
            "--candidate-tree", tree, env=self.env)
        info = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        return run_dir, info, tree

    def candidate_tree(self):
        index = self.base / "temporary-index"
        env = {**self.env, "GIT_INDEX_FILE": str(index)}
        run("git", "-C", self.project, "read-tree", "HEAD", env=env)
        run("git", "-C", self.project, "add", "-A", "--", ".", env=env)
        result = run("git", "-C", self.project, "write-tree", env=env)
        return result.stdout.strip()

    def fake_capture(self):
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.capture.glob("*.json"))]

    def _load_providers(self, name="rp_under_test"):
        return load_script_module(name, self.skills / "scripts/review_providers.py")

    def test_default_rosters_and_reviewers_are_frozen_per_run(self):
        plan = self.new_run("review-plan", "default-plan")
        diff = self.new_run("review-changes", "default-diff")
        self.assertEqual(json.loads((plan / "run.json").read_text())["reviewers"], ["carbon"])
        self.assertEqual(json.loads((diff / "run.json").read_text())["reviewers"], ["neon"])

        # new-run --team で 1 名に固定した実行は完了までその 1 名を保ち、followup は root に固定される
        self.configure(plan=["carbon", "opus", "astra"])
        first = self.new_run("review-plan", "one-reviewer", "--team", "carbon")
        (first / "requirements.md").write_text("R1: 固定 roster を確認する\n", encoding="utf-8")
        (first / "design.md").write_text("同じ入力を使う。\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", first,
            "--cd", self.project, env=self.env)
        self.env["FAKE_AGY_MODELS"] = "gemini-4-carbon-high"
        run(sys.executable, "-I", "-S", "-B", self.runner, "run", first, "--only", "carbon",
            "--effort", "high", cwd=self.project, env=self.env)
        status = json.loads((first / "status.json").read_text())
        self.assertEqual(status["status"], "completed")
        self.assertEqual(status["reviewers"], ["carbon"])
        self.assertEqual([row["reviewer"] for row in status["results"]], ["carbon"])
        self.assertEqual(json.loads((first / "run.json").read_text())["reviewers"], ["carbon"])

        followup = self.new_run("review-plan", "followup", "--followup", first)
        self.assertEqual(json.loads((followup / "run.json").read_text())["reviewers"], ["root"])
        rejected_followup = run(
            sys.executable, "-I", "-S", "-B", self.runner, "new-run", "--product", "antigravity",
            "review-plan", "followup-explicit", "--followup", first, "--team", "carbon",
            cwd=self.project, env=self.env, check=False,
        )
        self.assertEqual(rejected_followup.returncode, 2)
        self.assertIn("root", rejected_followup.stderr)

        # 3 名で準備した通常実行は run --only で部分実行しても roster を縮小しない
        three = self.prepare_plan("three-reviewers")
        partial = run(sys.executable, "-I", "-S", "-B", self.runner, "run", three, "--only", "carbon",
                      "--effort", "high", cwd=self.project, env=self.env, check=False)
        self.assertEqual(partial.returncode, 1)
        partial_status = json.loads((three / "status.json").read_text())
        self.assertEqual(partial_status["status"], "incomplete")
        self.assertEqual(partial_status["reviewers"], ["carbon", "opus", "astra"])
        self.assertEqual(json.loads((three / "run.json").read_text())["reviewers"], ["carbon", "opus", "astra"])

    def test_workflow_team_is_not_shrunk_by_initial_only(self):
        self.configure(changes=["neon", "opus", "sol"])
        run_dir = self.new_run("review-changes", "workflow-roster")
        (run_dir / "requirements.md").write_text("R1: 候補全体を確認する\n", encoding="utf-8")
        (self.project / "src/app.py").write_text("value = 2\n", encoding="utf-8")
        tree = self.candidate_tree()
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", run_dir,
            "--cd", self.project, "--uncommitted", "--candidate-tree", tree,
            "--source-head", self.head, env=self.env)
        self.env["FAKE_AGY_MODELS"] = "gemini-4-neon-high\ngemini-4-neon-xhigh"
        partial = run(sys.executable, "-I", "-S", "-B", self.runner, "run", run_dir, "--only", "neon",
                      "--effort", "high", cwd=self.project, env=self.env, check=False)
        self.assertEqual(partial.returncode, 1)
        status = json.loads((run_dir / "status.json").read_text())
        self.assertEqual(status["status"], "incomplete")
        self.assertEqual(status["reviewers"], ["neon", "opus", "sol"])
        self.assertEqual([row["status"] for row in status["results"]], ["completed", "pending", "pending"])
        self.assertEqual(status["results"][0]["model"], "gemini-4-neon-high")
        self.assertEqual(status["results"][0]["effective_effort"], "high")

    def test_review_detects_racy_same_size_edit(self):
        self.git("config", "core.trustctime", "false")
        source = self.project / "src/app.py"
        index = self.project / ".git/index"
        stamp = 1600000000
        source.write_text("value = 2\n")
        os.utime(source, (stamp, stamp))
        self.git("add", "src/app.py")
        self.git("write-tree")
        os.utime(index, (stamp, stamp))
        source.write_text("value = 3\n")
        os.utime(source, (stamp, stamp))
        folder = self.new_run("review-changes", "same-size")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", folder,
            "--cd", self.project, "--uncommitted", env=self.env)
        self.assertIn("+value = 3", (folder / "materials/diff.patch").read_text(encoding="utf-8"))
        self.assertIn("materials/diff.patch", (folder / "prompt.md").read_text(encoding="utf-8"))

    def test_reference_uses_files_and_scoped_instructions_from_reviewed_commit(self):
        (self.project / "lib").mkdir()
        (self.project / "lib/base.py").write_text("original_policy = True\n")
        (self.project / "lib/AGENTS.md").write_text("Use original_policy.\n")
        self.git("add", "lib")
        self.git("commit", "-qm", "reference")
        self.git("rm", "-rq", "lib")
        self.git("commit", "-qm", "remove")
        folder = self.new_run("review-architecture", "historical")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", folder,
            "--cd", self.project, "--commit", "HEAD^", "--reference", "lib/base.py", env=self.env)
        prompt = (folder / "prompt.md").read_text()
        self.assertIn("reference/lib/base.py", prompt)
        self.assertIn("project-instructions/lib/AGENTS.md", prompt)

    def test_whole_candidate_with_rename_and_large_patch(self):
        self.git("mv", "src/app.py", "src/renamed.py")
        (self.project / "src/AGENTS.md").write_text("Nested layout rule.\n")
        (self.project / "src/large.txt").write_text("large candidate line\n" * 30000)
        run_dir = self.new_run("review-changes", "whole")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", run_dir,
            "--cd", self.project, "--uncommitted", env=self.env)
        record = json.loads((run_dir / "run.json").read_text())
        self.assertEqual(record["diff"]["base"], self.head)
        self.assertEqual(set(record["candidate_files"]),
                         {"src/app.py", "src/renamed.py", "src/AGENTS.md", "src/large.txt"})
        prompt = (run_dir / "prompt.md").read_text()
        self.assertIn("materials/project-instructions/src/AGENTS.md", prompt)
        # 512 KB 超の通常テキストも materials/repo/ に含まれ、prompt.md 自体は軽量に保たれる
        large_material = run_dir / "materials/repo/src/large.txt"
        self.assertTrue(large_material.is_file())
        self.assertGreater(large_material.stat().st_size, 512_000)
        self.assertFalse((run_dir / "materials/source/src/large.txt").exists())
        self.assertLess(len(prompt.encode("utf-8")), 16_000)
        # prompt.md が 1 行の巨大 JSON 文字列ではなく複数行 Markdown で出力されること
        self.assertIn("<review-metadata>", prompt)
        self.assertLess(max(len(line) for line in prompt.splitlines()), 1000)

    def test_malformed_provider_results_leave_other_reviewers_intact(self):
        self.configure(plan=["carbon", "opus", "astra"])
        folder = self.new_run("review-plan", "null-answers")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", folder,
            "--cd", self.project, env=self.env)
        self.write_cli("agy", AGY_STUB.replace('"init":{"model":model,"cwd":os.getcwd(),"tools":[]}', '"init":None'))
        self.write_cli("claude", CLAUDE_STUB.replace('"result":"Opus review completed"', '"result":None'))
        result = run(sys.executable, "-I", "-S", "-B", self.runner, "run", folder,
                     "--effort", "high", env={**self.env, "FAKE_AGY_MODELS": "gemini-4-carbon-high"},
                     check=False)
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(Path(result.stdout.split("結果: ")[-1].strip()).read_text())
        self.assertEqual([r["status"] for r in report["results"]], ["failed", "failed", "completed"])

    def test_plan_review_uses_same_input_and_aggregates_exact_models(self):
        self.configure(plan=["carbon", "opus", "astra"])
        run_dir = self.new_run("review-plan", "design", "--fable")
        # --fable 指定でも保存済み設定ファイル自体は opus のまま不変
        saved_cfg = json.loads((self.xdg / "agent-skills/reviews/antigravity.json").read_text(encoding="utf-8"))
        self.assertEqual(saved_cfg["plan"], ["carbon", "opus", "astra"])
        (run_dir / "requirements.md").write_text("R1: 読み取り専用\n", encoding="utf-8")
        (run_dir / "design.md").write_text("レビュー資料のみに判断を限定する。\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", run_dir,
            "--cd", self.project, "--reference", "src/app.py", cwd=self.project, env=self.env)
        self.env["FAKE_AGY_MODELS"] = "gemini-4-carbon-low\ngemini-4-carbon-medium\ngemini-4-carbon-high\n"
        self.env["FAKE_AGY_FAIL_FIRST"] = "gemini-4-carbon-medium"

        first = run(sys.executable, "-I", "-S", "-B", self.runner, "run", run_dir,
                    "--effort", "high", cwd=self.project, env=self.env, check=False)
        self.assertEqual(first.returncode, 1)
        status_path = run_dir / "status.json"
        initial = json.loads(status_path.read_text())
        self.assertEqual([r["status"] for r in initial["results"]], ["failed", "completed", "completed"])
        second = run(sys.executable, "-I", "-S", "-B", self.runner, "run", run_dir,
                     "--effort", "low", cwd=self.project, env=self.env)
        self.assertIn(str(status_path), second.stdout)
        final_status = json.loads(status_path.read_text())
        self.assertEqual(final_status["status"], "completed")
        self.assertEqual(initial["results"][1:], final_status["results"][1:])
        self.assertEqual(initial["reviewers"], ["carbon", "fable", "astra"])
        self.assertEqual(final_status["results"][0]["model"], "gemini-4-carbon-low")
        self.assertEqual(final_status["results"][0]["root_family"], "gemini")
        self.assertEqual(final_status["results"][0]["effort_tier"], "T1")
        self.assertEqual(final_status["results"][0]["effective_effort"], "low")
        self.assertEqual(final_status["results"][1]["model"], "claude-fable-5-2")
        self.assertEqual(final_status["results"][1]["root_family"], "gemini")
        self.assertEqual(final_status["results"][1]["effort_tier"], "T4")
        self.assertEqual(final_status["results"][1]["effective_effort"], "xhigh")
        self.assertEqual(final_status["results"][2]["root_family"], "gemini")
        self.assertEqual(final_status["results"][2]["effort_tier"], "T4")
        self.assertEqual(final_status["results"][2]["effective_effort"], "xhigh")
        self.assertTrue(all(r["prompt_sha256"] == initial["prompt_sha256"] for r in final_status["results"]))

        prompt = (run_dir / "prompt.md").read_text(encoding="utf-8")
        captures = self.fake_capture()
        by_provider = {entry["provider"]: entry for entry in captures}
        agy_content = json.loads(by_provider["agy"]["stdin"])["message"]["content"]
        self.assertTrue(agy_content.startswith("[AGENT_SKILLS_WORKER_MODE]\n"))
        self.assertTrue(agy_content.endswith(prompt))
        self.assertEqual(by_provider["claude"]["stdin"], prompt)
        self.assertEqual(by_provider["codex"]["stdin"], prompt)
        self.assertNotIn("--mode", by_provider["agy"]["args"])
        self.assertIn("--sandbox", by_provider["agy"]["args"])
        self.assertIn("--disable-slash-commands", by_provider["agy"]["args"])
        agy_settings = json.loads(by_provider["agy"]["args"][by_provider["agy"]["args"].index("--settings") + 1])
        self.assertEqual(agy_settings["agentMode"], "plan")
        self.assertEqual(agy_settings["toolPermission"], "proceed-in-sandbox")
        self.assertIn("write_file(*)", agy_settings["permissions"]["deny"])
        self.assertIn("command(*)", agy_settings["permissions"]["deny"])
        self.assertNotIn("read_file(*)", agy_settings["permissions"]["deny"])
        self.assertIn("--tools", by_provider["claude"]["args"])
        self.assertEqual(by_provider["claude"]["args"][by_provider["claude"]["args"].index("--model") + 1], "claude-fable-5-2")
        self.assertEqual(by_provider["claude"]["args"][by_provider["claude"]["args"].index("--tools") + 1], "Read,Grep,Glob")
        self.assertEqual(by_provider["claude"]["args"][by_provider["claude"]["args"].index("--effort") + 1], "xhigh")
        self.assertNotIn("--bare", by_provider["claude"]["args"])
        self.assertIn('{"mcpServers":{}}', by_provider["claude"]["args"])
        self.assertIn("--sandbox", by_provider["codex"]["args"])
        self.assertIn("read-only", by_provider["codex"]["args"])
        self.assertIn("model_context_window=1000000", by_provider["codex"]["args"])
        self.assertIn("model_auto_compact_token_limit=900000", by_provider["codex"]["args"])
        self.assertTrue(any('model_reasoning_effort="xhigh"' == entry for entry in by_provider["codex"]["args"]))
        for provider_name in ("agy", "claude", "codex"):
            self.assertIn("materials/design.md", by_provider[provider_name]["workspace_files"])
            self.assertIn("materials/reference/src/app.py", by_provider[provider_name]["workspace_files"])

    def test_implementation_record_matches_candidate_and_never_falls_back(self):
        self.configure(changes=["neon", "opus", "sol"])
        run_dir, info, tree = self.prepare_candidate()
        self.env["FAKE_AGY_MODELS"] = "gemini-4-hydrogen-high\n"
        result = run(sys.executable, "-I", "-S", "-B", self.runner, "run", run_dir,
                     "--effort", "medium", cwd=self.project, env=self.env, check=False)
        self.assertEqual(result.returncode, 1)
        status_file = Path(result.stdout.split("結果: ")[-1].strip())
        status = json.loads(status_file.read_text(encoding="utf-8"))
        self.assertEqual(status["status"], "incomplete")
        self.assertEqual(status["reviewers"], ["neon", "opus", "sol"])
        self.assertEqual(status["source_repository"], str(self.project.resolve()))
        self.assertEqual(status["source_head"], self.head)
        self.assertIsNone(status["target_commit"])
        self.assertEqual(status["candidate_tree"], tree)
        self.assertEqual(set(status["candidate_files"]), {"src/app.py", "src/new.py"})
        neon = next(item for item in status["results"] if item["reviewer"] == "neon")
        opus = next(item for item in status["results"] if item["reviewer"] == "opus")
        sol = next(item for item in status["results"] if item["reviewer"] == "sol")
        self.assertEqual(neon["status"], "unavailable")
        self.assertEqual(neon["model"], "gemini-4-neon-medium")
        self.assertEqual(neon["root_family"], "gemini")
        self.assertEqual(neon["effort_tier"], "T3")
        self.assertIn("gemini-4-neon-medium", neon["reason"])
        self.assertEqual(opus["provider"], "claude")
        self.assertEqual(opus["status"], "completed")
        self.assertEqual(opus["root_family"], "gemini")
        self.assertEqual(opus["effort_tier"], "T3")
        self.assertEqual(opus["effective_effort"], "high")
        self.assertEqual(sol["status"], "completed")
        self.assertEqual(sol["model"], "gpt-6.2-sol")
        self.assertEqual(info["candidate_tree"], tree)
        prompt = (run_dir / "prompt.md").read_text(encoding="utf-8")
        self.assertIn("materials/repo-files.txt", prompt)
        self.assertIn("value = 2", (run_dir / "materials/repo/src/app.py").read_text(encoding="utf-8"))
        self.assertIn("print('new')", (run_dir / "materials/repo/src/new.py").read_text(encoding="utf-8"))
        self.assertFalse((run_dir / "materials/source").exists())

    def test_effort_alignment_clamps_carbon_and_uses_claude_cli_for_opus(self):
        self.configure(plan=["carbon", "opus", "astra"], changes=["neon", "opus", "sol"])
        self.env["FAKE_AGY_MODELS"] = (
            "gemini-4-carbon-low\ngemini-4-carbon-medium\ngemini-4-carbon-high\n"
        )
        plan_dir = self.prepare_plan("effort-plan")
        missing = run(sys.executable, "-I", "-S", "-B", self.runner, "run", plan_dir, "--only", "carbon",
                      cwd=self.project, env=self.env, check=False)
        self.assertEqual(missing.returncode, 2)
        self.assertIn("--effort", missing.stderr)

        plan_out = run(sys.executable, "-I", "-S", "-B", self.runner, "run", plan_dir,
                       "--effort", "xhigh", cwd=self.project, env=self.env)
        self.assertIn("effort=xhigh→high", plan_out.stdout)
        plan_status = {r["reviewer"]: r for r in json.loads((plan_dir / "status.json").read_text())["results"]}
        self.assertEqual(plan_status["carbon"]["model"], "gemini-4-carbon-high")
        self.assertEqual(plan_status["carbon"]["requested_effort"], "xhigh")
        self.assertEqual(plan_status["carbon"]["effective_effort"], "high")
        self.assertEqual(plan_status["opus"]["provider"], "claude")
        self.assertEqual(plan_status["opus"]["model"], "claude-opus-5-5")
        self.assertEqual(plan_status["opus"]["effective_effort"], "max")
        self.assertEqual(plan_status["astra"]["effective_effort"], "max")

        self.env["FAKE_AGY_MODELS"] = (
            "gemini-4-neon-low\ngemini-4-neon-medium\ngemini-4-neon-high\ngemini-4-neon-xhigh\n"
        )
        diff_dir, _, _ = self.prepare_candidate(slug="effort-diff")
        diff_out = run(sys.executable, "-I", "-S", "-B", self.runner, "run", diff_dir,
                       "--effort", "max", cwd=self.project, env=self.env)
        self.assertIn("effort=max→xhigh", diff_out.stdout)
        diff_status = {r["reviewer"]: r for r in json.loads((diff_dir / "status.json").read_text())["results"]}
        self.assertEqual(diff_status["neon"]["model"], "gemini-4-neon-xhigh")
        self.assertEqual(diff_status["neon"]["effective_effort"], "xhigh")
        self.assertEqual(diff_status["opus"]["provider"], "claude")
        self.assertEqual(diff_status["opus"]["model"], "claude-opus-5-5")
        self.assertEqual(diff_status["opus"]["effective_effort"], "max")
        self.assertEqual(diff_status["sol"]["model"], "gpt-6.2-sol")
        self.assertEqual(diff_status["sol"]["effective_effort"], "max")

    def test_approved_candidate_tree_mismatch_is_rejected(self):
        run_dir = self.new_run("review-changes", "mismatch")
        (run_dir / "requirements.md").write_text("R1: check\n", encoding="utf-8")
        (self.project / "src/app.py").write_text("value = 9\n", encoding="utf-8")
        stale_tree = self.candidate_tree()
        (self.project / "src/app.py").write_text("value = 10\n", encoding="utf-8")
        result = run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", run_dir,
                     "--cd", self.project, "--uncommitted", "--source-head", self.head,
                     "--candidate-tree", stale_tree, cwd=self.project, env=self.env, check=False)
        self.assertEqual(result.returncode, 2)
        self.assertIn("承認済み candidate_tree と異なります", result.stderr)

    def test_symlink_target_is_not_read_into_fixed_input(self):
        secret = self.base / "outside-secret.txt"
        secret.write_text("MUST_NOT_APPEAR_8fb18e", encoding="utf-8")
        (self.project / "src/leak.py").symlink_to(secret)
        run_dir, info, _ = self.prepare_candidate(slug="symlink")
        prompt = (run_dir / "prompt.md").read_text(encoding="utf-8")
        self.assertIn("src/leak.py", info["candidate_files"])
        self.assertNotIn("MUST_NOT_APPEAR_8fb18e", prompt)
        self.assertFalse((run_dir / "materials/source/src/leak.py").exists())
        self.assertFalse((run_dir / "materials/repo/src/leak.py").exists())
        self.assertIn('"omitted_sources": [\n    "src/leak.py"\n  ]', prompt)
        for path in (run_dir / "materials").rglob("*"):
            if path.is_file():
                self.assertNotIn("MUST_NOT_APPEAR_8fb18e", path.read_text(encoding="utf-8", errors="ignore"))

    def test_claude_configuration_error_is_not_retried(self):
        run_dir = self.new_run("review-plan", "fable-failure", "--team", "fable")
        (run_dir / "requirements.md").write_text("R1: 依頼\n", encoding="utf-8")
        (run_dir / "design.md").write_text("設計\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", run_dir,
            "--cd", self.project, cwd=self.project, env=self.env)
        self.env["FAKE_CLAUDE_STDERR"] = "Invalid MCP configuration: mcpServers expected record"
        result = run(sys.executable, "-I", "-S", "-B", self.runner, "run", run_dir, "--only", "fable",
                     "--effort", "high", cwd=self.project, env=self.env, check=False)
        self.assertEqual(result.returncode, 1)
        status = json.loads(Path(result.stdout.split("結果: ")[-1].strip()).read_text(encoding="utf-8"))
        fable = next(item for item in status["results"] if item["reviewer"] == "fable")
        self.assertEqual(fable["status"], "failed")
        self.assertIn("Invalid MCP configuration", fable["reason"])

    def test_glob_path_staged_diff_unborn_head_and_followup_guards(self):
        # 1. glob 文字（[id]）を含むファイルと親ディレクトリの AGENTS.md が欠落せず取得される
        route_dir = self.project / "src/app/users/[id]"
        route_dir.mkdir(parents=True)
        (route_dir / "page.tsx").write_text("export default function Page() { return 'id'; }\n", encoding="utf-8")
        (route_dir / "AGENTS.md").write_text("Dynamic route rule.\n", encoding="utf-8")
        # 2. staged と working tree が異なるとき staged-diff.patch も添付される
        (self.project / "src/app.py").write_text("value = 2\n", encoding="utf-8")
        self.git("add", "src/app.py")
        (self.project / "src/app.py").write_text("value = 3\n", encoding="utf-8")
        run_dir = self.new_run("review-changes", "glob-and-staged")
        (run_dir / "requirements.md").write_text("R1: glob パスと staged 差分を保持\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", run_dir,
            "--cd", self.project, "--uncommitted", env=self.env)
        prompt = (run_dir / "prompt.md").read_text(encoding="utf-8")
        self.assertTrue((run_dir / "materials/repo/src/app/users/[id]/page.tsx").is_file())
        self.assertIn("src/app/users/[id]/page.tsx", (run_dir / "materials/repo-files.txt").read_text(encoding="utf-8"))
        self.assertIn("materials/project-instructions/src/app/users/[id]/AGENTS.md", prompt)
        self.assertIn("materials/staged-diff.patch", prompt)
        self.assertIn("Dynamic route rule.", (run_dir / "materials/project-instructions/src/app/users/[id]/AGENTS.md").read_text(encoding="utf-8"))
        self.assertIn("+value = 2", (run_dir / "materials/staged-diff.patch").read_text(encoding="utf-8"))
        self.assertIn("+value = 3", (run_dir / "materials/diff.patch").read_text(encoding="utf-8"))

        # 3. 差分レビューの再レビュー上限（最大 1 回）・fixes.md 未記入（CRLF 含む）拒否・無変更 followup 拒否
        followup1 = self.new_run("review-changes", "glob-r1", "--followup", run_dir)
        (followup1 / "fixes.md").write_bytes((followup1 / "fixes.md").read_bytes().replace(b"\n", b"\r\n"))
        unmodified = run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", followup1,
                         "--cd", self.project, env=self.env, check=False)
        self.assertEqual(unmodified.returncode, 2)
        self.assertIn("fixes.md", unmodified.stderr)
        # staged と working tree が異なったまま実修正がない followup は空差分として拒否される
        (followup1 / "fixes.md").write_text("F1: 変更なしテスト\n", encoding="utf-8")
        no_fix_diff = run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", followup1,
                          "--cd", self.project, env=self.env, check=False)
        self.assertEqual(no_fix_diff.returncode, 2)
        self.assertIn("差分がありません", no_fix_diff.stderr)
        too_deep = run(sys.executable, "-I", "-S", "-B", self.runner, "new-run", "--product", "antigravity",
                       "review-changes", "glob-r2", "--followup", followup1,
                       cwd=self.project, env=self.env, check=False)
        self.assertEqual(too_deep.returncode, 0, too_deep.stderr)
        self.assertIn("目安", too_deep.stderr)

        # 4. 初回コミット前（unborn HEAD）のリポジトリでも review-plan が準備できる
        unborn = self.base / "unborn-repo"
        unborn.mkdir()
        run("git", "-C", unborn, "init", "-q")
        (unborn / "AGENTS.md").write_text("Unborn repo rule.\n", encoding="utf-8")
        plan_dir = self.new_run("review-plan", "unborn-plan")
        (plan_dir / "requirements.md").write_text("R1: 初期設計\n", encoding="utf-8")
        (plan_dir / "design.md").write_text("設計案\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", plan_dir,
            "--cd", unborn, env=self.env)
        self.assertIn("Unborn repo rule.", (plan_dir / "materials/project-instructions/AGENTS.md").read_text(encoding="utf-8"))

        # 5. review-plan の followup で design.md に差分がなければ拒否される
        plan_r1 = self.new_run("review-plan", "unborn-plan-r1", "--followup", plan_dir)
        (plan_r1 / "fixes.md").write_text("F1: 確認\n", encoding="utf-8")
        no_diff = run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", plan_r1,
                      "--cd", unborn, env=self.env, check=False)
        self.assertEqual(no_diff.returncode, 2)
        self.assertIn("差分がありません", no_diff.stderr)

    def test_invoke_agy_five_stage_failure_classification_and_stderr_detail(self):
        providers = self._load_providers("review_providers")

        def run_case(label, events, stderr_text="", rc=0):
            stub = self.base / f"agy-{label}"
            stub.write_text(
                f"#!{sys.executable}\n"
                "import json, sys\n"
                f"events = {json.dumps(events)}\n"
                "for ev in events:\n"
                "    print(json.dumps(ev, ensure_ascii=False))\n"
                f"sys.stderr.write({json.dumps(stderr_text)})\n"
                f"raise SystemExit({rc})\n",
                encoding="utf-8",
            )
            stub.chmod(0o755)
            attempt = self.base / f"attempt-{label}"
            attempt.mkdir(exist_ok=True)
            ws = self.base / f"ws-{label}"
            ws.mkdir(exist_ok=True)
            return providers.invoke_agy(str(stub), "gemini-4-carbon-high", "review body", ws, attempt)

        # 1. denied_actions 非空（最優先・stderr 付与）
        ok, reason = run_case(
            "denied-actions",
            [
                {"event": "init", "init": {"model": "gemini-4-carbon-high"}},
                {"event": "step_update", "step_update": {"step_type": "tool", "tool_name": "read_file"}},
                {"event": "result", "result": {"status": "SUCCESS", "response": "", "denied_actions": [{"action": "read_file", "display_name": "ReadFile"}]}},
            ],
            stderr_text="auto-denied detail",
        )
        self.assertFalse(ok)
        self.assertIn("denied_actions: read_file(ReadFile)", reason)
        self.assertIn("auto-denied detail", reason)

        # 2. ツール許可境界（materials なし時は全ツール禁止、materials あり時は読み取りツールのみ許可）
        ok, reason = run_case(
            "used-tools",
            [
                {"event": "init", "init": {"model": "gemini-4-carbon-high"}},
                {"event": "step_update", "step_update": {"step_type": "tool", "tool_name": "read_file"}},
                {"event": "result", "result": {"status": "SUCCESS", "response": "answer"}},
            ],
            stderr_text="tool stderr detail",
        )
        self.assertFalse(ok)
        self.assertIn("読み取り専用以外のツール操作が試みられました", reason)
        self.assertIn("tool stderr detail", reason)

        # materials_dir ありでは read_file は許可され、write_file は拒否される
        mat_dir = self.base / "mat-dir"
        mat_dir.mkdir(exist_ok=True)
        (mat_dir / "diff.patch").write_text("+ok\n", encoding="utf-8")
        stub_ok = self.base / "agy-read-ok"
        stub_ok.write_text(
            f"#!{sys.executable}\nimport json\n"
            + "\n".join(
                f"print(json.dumps({json.dumps(ev)}))"
                for ev in (
                    {"event": "init", "init": {"model": "gemini-4-carbon-high"}},
                    {"event": "step_update", "step_update": {"step_type": "tool", "tool_name": "read_file"}},
                    {"event": "result", "result": {"status": "SUCCESS", "response": "checked"}},
                )
            ) + "\n",
            encoding="utf-8",
        )
        stub_ok.chmod(0o755)
        attempt_ok = self.base / "attempt-read-ok"
        attempt_ok.mkdir(exist_ok=True)
        ok, reason = providers.invoke_agy(str(stub_ok), "gemini-4-carbon-high", "review body", mat_dir.parent, attempt_ok, materials_dir=mat_dir)
        self.assertTrue(ok, reason)

        stub_write = self.base / "agy-write-deny"
        stub_write.write_text(
            f"#!{sys.executable}\nimport json\n"
            + "\n".join(
                f"print(json.dumps({json.dumps(ev)}))"
                for ev in (
                    {"event": "init", "init": {"model": "gemini-4-carbon-high"}},
                    {"event": "step_update", "step_update": {"step_type": "tool", "tool_name": "write_file"}},
                    {"event": "result", "result": {"status": "SUCCESS", "response": "mutated"}},
                )
            ) + "\n",
            encoding="utf-8",
        )
        stub_write.chmod(0o755)
        attempt_w = self.base / "attempt-write-deny"
        attempt_w.mkdir(exist_ok=True)
        ok, reason = providers.invoke_agy(str(stub_write), "gemini-4-carbon-high", "review body", mat_dir.parent, attempt_w, materials_dir=mat_dir)
        self.assertFalse(ok)
        self.assertIn("write_file", reason)

        # 3. stderr ツール拒否（tool call denied / tool was denied）
        for idx, msg in enumerate(("tool was denied by sandbox", "tool call denied by sandbox")):
            ok, reason = run_case(
                f"stderr-denied-{idx}",
                [
                    {"event": "init", "init": {"model": "gemini-4-carbon-high"}},
                    {"event": "result", "result": {"status": "SUCCESS", "response": "answer"}},
                ],
                stderr_text=msg,
            )
            self.assertFalse(ok)
            self.assertIn("ツール権限拒否", reason)
            self.assertIn(msg, reason)

        # 4a. 裸の OS Permission denied（パスに tool を含むケース含む）はツール拒否へ誤分類せず異常終了として報告
        for idx, msg in enumerate(("open /tmp/x: permission denied", "open /tmp/tool-cache: permission denied")):
            ok, reason = run_case(
                f"os-perm-denied-{idx}",
                [],
                stderr_text=msg,
                rc=1,
            )
            self.assertFalse(ok)
            self.assertIn("有効な応答を返しませんでした", reason)
            self.assertNotIn("ツール権限拒否", reason)
            self.assertIn("permission denied", reason)

        # 4b. 空応答
        ok, reason = run_case(
            "empty-response",
            [
                {"event": "init", "init": {"model": "gemini-4-carbon-high"}},
                {"event": "result", "result": {"status": "SUCCESS", "response": "   "}},
            ],
            stderr_text="empty stderr",
        )
        self.assertFalse(ok)
        self.assertIn("有効な応答を返しませんでした", reason)
        self.assertIn("empty stderr", reason)

        # 5. モデル不一致・step_update 形式異常（stderr 付与）
        ok, reason = run_case(
            "wrong-model",
            [
                {"event": "init", "init": {"model": "gemini-4-unknown-high"}},
                {"event": "result", "result": {"status": "SUCCESS", "response": "ok"}},
            ],
            stderr_text="model stderr",
        )
        self.assertFalse(ok)
        self.assertIn("指定モデル gemini-4-carbon-high", reason)
        self.assertIn("model stderr", reason)

        ok, reason = run_case(
            "malformed-step",
            [
                {"event": "init", "init": {"model": "gemini-4-carbon-high"}},
                {"event": "step_update", "step_update": "not-a-dict"},
                {"event": "result", "result": {"status": "SUCCESS", "response": "ok"}},
            ],
            stderr_text="step stderr",
        )
        self.assertFalse(ok)
        self.assertIn("step_update イベントを読み取れません", reason)
        self.assertIn("step stderr", reason)

        # 6. 切り詰めタグ検知（元入力にない <truncated N bytes> は failed、資料由来の引用は許容）
        ok, reason = run_case(
            "truncated-response",
            [
                {"event": "init", "init": {"model": "gemini-4-carbon-high"}},
                {"event": "result", "result": {"status": "SUCCESS", "response": "末尾が <truncated 882453 bytes> でした"}},
            ],
        )
        self.assertFalse(ok)
        self.assertIn("切り詰め", reason)
        self.assertIn("<truncated 882453 bytes>", reason)

        (mat_dir / "quote.txt").write_text("example <truncated 1234 bytes> literal\n", encoding="utf-8")
        stub_quote = self.base / "agy-quote-ok"
        stub_quote.write_text(
            f"#!{sys.executable}\nimport json\n"
            + "\n".join(
                f"print(json.dumps({json.dumps(ev, ensure_ascii=False)}))"
                for ev in (
                    {"event": "init", "init": {"model": "gemini-4-carbon-high"}},
                    {"event": "result", "result": {"status": "SUCCESS", "response": "引用: <truncated 1234 bytes>"}},
                )
            ) + "\n",
            encoding="utf-8",
        )
        stub_quote.chmod(0o755)
        attempt_q = self.base / "attempt-quote-ok"
        attempt_q.mkdir(exist_ok=True)
        ok, reason = providers.invoke_agy(str(stub_quote), "gemini-4-carbon-high", "review body", mat_dir.parent, attempt_q, materials_dir=mat_dir)
        self.assertTrue(ok, reason)

    def test_oversized_prompt_fails_before_launch_for_agy_and_codex_and_tampered_materials_are_rejected(self):
        # 1. agy / codex とも上限超過の prompt.md では CLI を起動せず failed / incomplete にする
        self.configure(plan=["carbon", "astra"])
        self.env["FAKE_AGY_MODELS"] = "gemini-4-carbon-high"
        oversize = self.new_run("review-plan", "oversize-run")
        big_prompt = "a" * 1_050_000 + "\n"
        (oversize / "prompt.md").write_text(big_prompt, encoding="utf-8")
        info = json.loads((oversize / "run.json").read_text(encoding="utf-8"))
        info["prompt_sha256"] = hashlib.sha256(big_prompt.encode("utf-8")).hexdigest()
        (oversize / "run.json").write_text(json.dumps(info), encoding="utf-8")

        res = run(sys.executable, "-I", "-S", "-B", self.runner, "run", oversize,
                  "--effort", "high", cwd=self.project, env=self.env, check=False)
        self.assertEqual(res.returncode, 1)
        status = json.loads((oversize / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(status["status"], "incomplete")
        by_name = {r["reviewer"]: r for r in status["results"]}
        self.assertEqual(by_name["carbon"]["status"], "skipped_oversized")
        self.assertIn("入力上限", by_name["carbon"]["reason"])
        self.assertEqual(by_name["astra"]["status"], "skipped_oversized")
        self.assertIn("入力上限", by_name["astra"]["reason"])
        self.assertEqual(self.fake_capture(), [])

        # 2. 全員を exclude しても実回答 0 件なら incomplete のまま（品質ゲート形骸化防止）
        run(sys.executable, "-I", "-S", "-B", self.runner, "exclude", oversize, "carbon",
            "--reason", "160KB 超過のため除外", cwd=self.project, env=self.env)
        run(sys.executable, "-I", "-S", "-B", self.runner, "exclude", oversize, "astra",
            "--reason", "テスト除外", cwd=self.project, env=self.env)
        excluded_status = json.loads((oversize / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(excluded_status["status"], "incomplete")

        # 3. materials/ の改ざん・欠落・余剰・シンボリックリンク混入は run 開始前に拒否される
        plan_dir = self.prepare_plan("tamper-check")
        original_design = (plan_dir / "materials/design.md").read_text(encoding="utf-8")
        (plan_dir / "materials/design.md").write_text("改ざん\n", encoding="utf-8")
        tampered = run(sys.executable, "-I", "-S", "-B", self.runner, "run", plan_dir,
                       "--effort", "high", cwd=self.project, env=self.env, check=False)
        self.assertEqual(tampered.returncode, 2)
        self.assertIn("準備済みの資材が変更されています", tampered.stderr)
        (plan_dir / "materials/design.md").write_text(original_design, encoding="utf-8")

        extra = plan_dir / "materials/extra.txt"
        extra.write_text("extra\n", encoding="utf-8")
        extra_res = run(sys.executable, "-I", "-S", "-B", self.runner, "run", plan_dir,
                        "--effort", "high", cwd=self.project, env=self.env, check=False)
        self.assertEqual(extra_res.returncode, 2)
        extra.unlink()

        (plan_dir / "materials/design.md").unlink()
        missing_res = run(sys.executable, "-I", "-S", "-B", self.runner, "run", plan_dir,
                          "--effort", "high", cwd=self.project, env=self.env, check=False)
        self.assertEqual(missing_res.returncode, 2)
        (plan_dir / "materials/design.md").symlink_to(self.project / "README.md")
        symlink_res = run(sys.executable, "-I", "-S", "-B", self.runner, "run", plan_dir,
                          "--effort", "high", cwd=self.project, env=self.env, check=False)
        self.assertEqual(symlink_res.returncode, 2)
        self.assertIn("通常ファイル以外", symlink_res.stderr)

        # 4. prepare で prompt.md が一部担当の上限を超えても警告を出して準備を完了する
        many_dir = self.project / "many"
        many_dir.mkdir()
        for idx in range(950):
            (many_dir / f"file_{idx:04d}_{'p' * 160}.txt").write_text("x\n", encoding="utf-8")
        too_big_prep = self.new_run("review-changes", "prepare-oversize", "--team", "neon")
        (too_big_prep / "requirements.md").write_text("R1: 上限超過 prepare\n", encoding="utf-8")
        prep_res = run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", too_big_prep,
                       "--cd", self.project, "--uncommitted", env=self.env, check=False)
        self.assertEqual(prep_res.returncode, 0, prep_res.stderr)
        self.assertIn("一部の担当で入力が上限を超えています", prep_res.stderr)
        self.assertTrue((too_big_prep / "prompt.md").is_file())
        shutil.rmtree(many_dir)

        # 5. codex の allow_read 境界・agy の step_update 権限エラー・claude の permission_denials・agy 静的ヘッダ切替
        providers = self._load_providers("review_providers")
        for label, item_type, allow_read, expect_ok in (
            ("cmd-ok", "command_execution", True, True),
            ("cmd-deny-static", "command_execution", False, False),
            ("file-deny", "file_change", True, False),
        ):
            stub = self.base / f"codex-{label}"
            stub.write_text(
                f"#!{sys.executable}\nimport json, pathlib, sys\n"
                "ans = pathlib.Path(sys.argv[sys.argv.index('--output-last-message') + 1])\n"
                "ans.write_text('reviewed\\n', encoding='utf-8')\n"
                f"print(json.dumps({{'type': 'item.completed', 'item': {{'type': {item_type!r}}}}}))\n"
                "print(json.dumps({'type': 'turn.completed', 'model': 'gpt-6.2-astra'}))\n",
                encoding="utf-8",
            )
            stub.chmod(0o755)
            ws = self.base / f"codex-ws-{label}"
            ws.mkdir()
            att = self.base / f"codex-att-{label}"
            att.mkdir()
            ok, reason = providers.invoke_codex(str(stub), "gpt-6.2-astra", "high", "p", ws, att, allow_read=allow_read)
            self.assertEqual(ok, expect_ok, reason)

        # agy: materials_dir=None 時は静的ヘッダ、step_update の permission check failed は failed
        static_payload = json.loads(providers.agy_request_payload("body", allow_read=False).decode("utf-8"))
        self.assertIn("一切のツール呼び出し", static_payload["message"]["content"])
        read_payload = json.loads(providers.agy_request_payload("body", allow_read=True).decode("utf-8"))
        self.assertIn("materials/", read_payload["message"]["content"])

        step_err_stub = self.base / "agy-step-perm-err"
        step_err_stub.write_text(
            f"#!{sys.executable}\nimport json\n"
            "print(json.dumps({'event': 'init', 'init': {'model': 'gemini-4-carbon-high'}}))\n"
            "print(json.dumps({'event': 'step_update', 'step_update': {'step_type': 'tool', 'tool_name': 'read_file', 'tool_info': {'error': {'message': 'permission check failed'}}}}))\n"
            "print(json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': 'ok'}}))\n",
            encoding="utf-8",
        )
        step_err_stub.chmod(0o755)
        ws_sp = self.base / "agy-ws-sp"
        ws_sp.mkdir()
        (ws_sp / "materials").mkdir()
        att_sp = self.base / "agy-att-sp"
        att_sp.mkdir()
        ok, reason = providers.invoke_agy(str(step_err_stub), "gemini-4-carbon-high", "p", ws_sp, att_sp, materials_dir=ws_sp / "materials")
        self.assertFalse(ok)
        self.assertIn("ツール権限エラー", reason)

        # agy: dict 形式の denied_actions も拒否として検出する
        dict_deny_stub = self.base / "agy-dict-deny"
        dict_deny_stub.write_text(
            f"#!{sys.executable}\nimport json\n"
            "print(json.dumps({'event': 'init', 'init': {'model': 'gemini-4-carbon-high'}}))\n"
            "print(json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': 'ok', 'denied_actions': {'action': 'write_file'}}}))\n",
            encoding="utf-8",
        )
        dict_deny_stub.chmod(0o755)
        att_dd = self.base / "agy-att-dd"
        att_dd.mkdir()
        ok, reason = providers.invoke_agy(str(dict_deny_stub), "gemini-4-carbon-high", "p", ws_sp, att_dd, materials_dir=ws_sp / "materials")
        self.assertFalse(ok)
        self.assertIn("denied_actions", reason)

        # claude: permission_denials 非空なら failed
        claude_deny_stub = self.base / "claude-perm-deny"
        claude_deny_stub.write_text(
            f"#!{sys.executable}\nimport json\n"
            "print(json.dumps({'subtype': 'success', 'is_error': False, 'result': 'ok', 'modelUsage': {'claude-opus-5-5': {}}, 'permission_denials': [{'tool_name': 'Read'}]}))\n",
            encoding="utf-8",
        )
        claude_deny_stub.chmod(0o755)
        att_cd = self.base / "claude-att-cd"
        att_cd.mkdir()
        ok, reason = providers.invoke_claude(str(claude_deny_stub), "claude-opus-5-5", "high", "p", ws_sp, att_cd, allow_read=True)
        self.assertFalse(ok)
        self.assertIn("permission_denials", reason)

    def test_relative_effort_timeouts_and_antigravity_root_followup_record(self):
        providers = self._load_providers("rp_relative_test")

        all_agy = {
            "gemini-4-carbon-low", "gemini-4-carbon-medium", "gemini-4-carbon-high",
            "gemini-4-neon-low", "gemini-4-neon-medium", "gemini-4-neon-high", "gemini-4-neon-xhigh",
        }
        # 1) Codex/Claude 1 対 1 入力ティアに対する Carbon / Neon 出力
        carbon_expected = {
            "low": ("T1", "low"), "medium": ("T2", "medium"), "high": ("T3", "medium"),
            "xhigh": ("T4", "medium"), "max": ("T5", "high"), "ultra": ("T6", "high"),
        }
        for req, (exp_tier, exp_effort) in carbon_expected.items():
            planned = providers.plan_reviewer_target("carbon", "codex", req)
            self.assertEqual(planned.root_family, "codex")
            self.assertEqual(planned.effort_tier, exp_tier)
            applied = providers.apply_agy_catalog("carbon", planned.target, all_agy)
            self.assertEqual(applied, providers.EffortTarget(f"gemini-4-carbon-{exp_effort}", exp_effort))

        neon_expected = {
            "low": ("T1", "low"), "medium": ("T2", "medium"), "high": ("T3", "medium"),
            "xhigh": ("T4", "high"), "max": ("T5", "xhigh"), "ultra": ("T6", "xhigh"),
        }
        for req, (exp_tier, exp_effort) in neon_expected.items():
            planned = providers.plan_reviewer_target("neon", "codex", req)
            self.assertEqual(planned.root_family, "codex")
            self.assertEqual(planned.effort_tier, exp_tier)
            applied = providers.apply_agy_catalog("neon", planned.target, all_agy)
            self.assertEqual(applied, providers.EffortTarget(f"gemini-4-neon-{exp_effort}", exp_effort))

        # 2) Gemini Root 時の high（Neon: T4→Carbon medium / Carbon: T5→Carbon high）と xhigh（T5→Carbon high）およびカタログ中間欠損の挙動
        planned_high = providers.plan_reviewer_target("carbon", "antigravity", "high")
        self.assertEqual(planned_high.effort_tier, "T4")
        self.assertEqual(
            providers.apply_agy_catalog("carbon", planned_high.target, all_agy),
            providers.EffortTarget("gemini-4-carbon-medium", "medium"),
        )
        planned_carbon_high = providers.plan_reviewer_target(
            "carbon", "antigravity", "high", root_model="Gemini 4 Carbon (High)",
        )
        self.assertEqual(planned_carbon_high.root_family, "gemini-carbon")
        self.assertEqual(planned_carbon_high.effort_tier, "T5")
        self.assertEqual(
            providers.apply_agy_catalog("carbon", planned_carbon_high.target, all_agy),
            providers.EffortTarget("gemini-4-carbon-high", "high"),
        )
        planned_xhigh = providers.plan_reviewer_target("carbon", "antigravity", "xhigh")
        self.assertEqual(planned_xhigh.effort_tier, "T5")
        self.assertEqual(
            providers.apply_agy_catalog("carbon", planned_xhigh.target, all_agy),
            providers.EffortTarget("gemini-4-carbon-high", "high"),
        )
        # 中間欠損時は品質優先で上位モデルへ丸める
        self.assertEqual(
            providers.apply_agy_catalog(
                "carbon",
                providers.EffortTarget("gemini-4-carbon-medium", "medium"),
                {"gemini-4-carbon-low", "gemini-4-carbon-high"},
            ),
            providers.EffortTarget("gemini-4-carbon-high", "high"),
        )
        self.assertEqual(providers.resolve_root_family("antigravity", None), "gemini")
        self.assertEqual(providers.resolve_root_family("antigravity", ""), "gemini")
        self.assertEqual(providers.resolve_root_family("antigravity", "root"), "gemini")
        self.assertEqual(providers.resolve_root_family("antigravity", "Gemini 4 Neon (High)"), "gemini")
        self.assertEqual(providers.resolve_root_family("antigravity", "Gemini 4 Carbon (High)"), "gemini-carbon")
        self.assertEqual(providers.resolve_root_family("antigravity", "claude-opus-5-5"), "claude")
        self.assertEqual(
            providers.resolve_root_family("antigravity", "Orchestrator (Claude Opus 5.5 / Gemini 4 Hydrogen)"),
            "claude",
        )
        self.assertEqual(providers.resolve_root_family("antigravity", "unknown-model-z"), "codex")
        self.assertEqual(providers.resolve_root_family("codex", None), "codex")
        self.assertEqual(providers.resolve_root_family("codex", "gemini-4-neon"), "codex")
        self.assertEqual(providers.resolve_root_family("claude-code", None), "claude")
        self.assertEqual(providers.resolve_root_family("claude-code", "gemini-4-carbon"), "claude")

        # 3) 内部ティアごとの一律タイムアウトと --timeout 上書きが全外部 CLI（agy/claude/codex）へ渡される
        self.assertEqual(
            {tier: providers.review_timeout(tier) for tier in ("T1", "T2", "T3", "T4", "T5", "T6")},
            {"T1": 300, "T2": 600, "T3": 900, "T4": 1200, "T5": 1800, "T6": 1800},
        )
        with self.assertRaises(ValueError):
            providers.review_timeout("high")
        captured_timeouts = []
        original_run = providers.subprocess.run

        def spy_run(*args, **kwargs):
            captured_timeouts.append(kwargs.get("timeout"))
            return original_run(*args, **kwargs)

        with mock.patch.object(providers.subprocess, "run", side_effect=spy_run):
            out_dir = self.base / "timeout-run"
            out_dir.mkdir()
            with mock.patch.dict(os.environ, self.env, clear=False):
                # Codex(high) → T3 / Carbon(medium) なので timeout=900s
                res_carbon = providers.invoke(
                    "carbon", "check", "high", out_dir, all_agy, "", product="codex",
                )
                self.assertEqual(res_carbon["status"], "completed")
                self.assertEqual(res_carbon["effective_effort"], "medium")
                self.assertEqual(res_carbon["root_family"], "codex")
                self.assertEqual(res_carbon["effort_tier"], "T3")
                self.assertNotIn("gemini_root", res_carbon)
                self.assertEqual(res_carbon["timeout_seconds"], 900)
                # Codex(xhigh) → T4 / Carbon(medium) なので timeout=1200s
                res_carbon_xhigh = providers.invoke(
                    "carbon", "check", "xhigh", out_dir, all_agy, "", product="codex",
                )
                self.assertEqual(res_carbon_xhigh["status"], "completed")
                self.assertEqual(res_carbon_xhigh["effective_effort"], "medium")
                self.assertEqual(res_carbon_xhigh["effort_tier"], "T4")
                self.assertEqual(res_carbon_xhigh["timeout_seconds"], 1200)
                # Antigravity(Neon Root, high) → T4 / Carbon(medium) なので timeout=1200s
                res_ag_gemini = providers.invoke(
                    "carbon", "check", "high", out_dir, all_agy, "", product="antigravity",
                    root_model="gemini-4-neon-high",
                )
                self.assertEqual(res_ag_gemini["effective_effort"], "medium")
                self.assertEqual(res_ag_gemini["root_family"], "gemini")
                self.assertEqual(res_ag_gemini["effort_tier"], "T4")
                self.assertEqual(res_ag_gemini["root_model"], "gemini-4-neon-high")
                self.assertEqual(res_ag_gemini["timeout_seconds"], 1200)
                # Antigravity(Carbon Root, high) → T5 / Carbon(high) なので timeout=1800s
                res_ag_carbon = providers.invoke(
                    "carbon", "check", "high", out_dir, all_agy, "", product="antigravity",
                    root_model="gemini-4-carbon-high",
                )
                self.assertEqual(res_ag_carbon["effective_effort"], "high")
                self.assertEqual(res_ag_carbon["root_family"], "gemini-carbon")
                self.assertEqual(res_ag_carbon["effort_tier"], "T5")
                self.assertEqual(res_ag_carbon["root_model"], "gemini-4-carbon-high")
                self.assertEqual(res_ag_carbon["timeout_seconds"], 1800)
                # Antigravity(Opus Root, high) → T3 / Carbon(medium) なので timeout=900s
                res_ag_opus = providers.invoke(
                    "carbon", "check", "high", out_dir, all_agy, "", product="antigravity",
                    root_model="claude-opus-5-5",
                )
                self.assertEqual(res_ag_opus["effective_effort"], "medium")
                self.assertEqual(res_ag_opus["root_family"], "claude")
                self.assertEqual(res_ag_opus["effort_tier"], "T3")
                self.assertEqual(res_ag_opus["timeout_seconds"], 900)
                # Antigravity(Gemini Root, medium/high) → T3=900s / T4=1200s
                res_gemini_med_opus = providers.invoke("opus", "check", "medium", out_dir, set(), "", product="antigravity")
                self.assertEqual(res_gemini_med_opus["effective_effort"], "high")
                self.assertEqual(res_gemini_med_opus["effort_tier"], "T3")
                self.assertEqual(res_gemini_med_opus["timeout_seconds"], 900)
                res_gemini_high_astra = providers.invoke("astra", "check", "high", out_dir, set(), "", product="antigravity")
                self.assertEqual(res_gemini_high_astra["effective_effort"], "xhigh")
                self.assertEqual(res_gemini_high_astra["effort_tier"], "T4")
                self.assertEqual(res_gemini_high_astra["timeout_seconds"], 1200)
                # Antigravity(Gemini Root, low -> T1=300s / ultra -> T6=1800s)、Codex(low -> T1=300s)、Codex CLI (max -> T5=1800s)、--timeout 上書き
                res_claude_low = providers.invoke("opus", "check", "low", out_dir, set(), "", product="antigravity")
                self.assertEqual(res_claude_low["status"], "completed")
                self.assertEqual(res_claude_low["effort_tier"], "T1")
                self.assertEqual(res_claude_low["effective_effort"], "low")
                self.assertEqual(res_claude_low["timeout_seconds"], 300)
                res_codex_low_opus = providers.invoke("opus", "check", "low", out_dir, set(), "", product="codex")
                self.assertEqual(res_codex_low_opus["status"], "completed")
                self.assertEqual(res_codex_low_opus["effort_tier"], "T1")
                self.assertEqual(res_codex_low_opus["effective_effort"], "low")
                self.assertEqual(res_codex_low_opus["timeout_seconds"], 300)
                res_claude_ultra = providers.invoke("opus", "check", "ultra", out_dir, set(), "", product="antigravity")
                self.assertEqual(res_claude_ultra["effective_effort"], "max")
                self.assertEqual(res_claude_ultra["timeout_seconds"], 1800)
                res_codex_max = providers.invoke("astra", "check", "max", out_dir, set(), "", product="antigravity")
                self.assertEqual(res_codex_max["status"], "completed")
                self.assertEqual(res_codex_max["timeout_seconds"], 1800)
                res_override = providers.invoke(
                    "carbon", "check", "low", out_dir, all_agy, "", product="codex", timeout=45,
                )
                self.assertEqual(res_override["status"], "completed")
                self.assertEqual(res_override["timeout_seconds"], 45)
        self.assertEqual(captured_timeouts, [900, 1200, 1200, 1800, 900, 900, 1200, 300, 300, 1800, 1800, 45])

        # review.py run --timeout の正常値・不正値と --root-model 伝播を CLI 経由で確認
        cli_run = self.new_run("review-plan", "cli-timeout", "--team", "carbon")
        (cli_run / "requirements.md").write_text("R1: CLI 引数確認\n", encoding="utf-8")
        (cli_run / "design.md").write_text("設計\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", cli_run, "--cd", self.project, env=self.env)
        bad_timeout = run(
            sys.executable, "-I", "-S", "-B", self.runner, "run", cli_run,
            "--effort", "high", "--timeout", "0", cwd=self.project, env=self.env, check=False,
        )
        self.assertEqual(bad_timeout.returncode, 2)
        self.env["FAKE_AGY_MODELS"] = "gemini-4-carbon-low\ngemini-4-carbon-medium\ngemini-4-carbon-high"
        run(
            sys.executable, "-I", "-S", "-B", self.runner, "run", cli_run,
            "--effort", "high", "--root-model", "claude-opus-5-5", "--timeout", "123",
            cwd=self.project, env=self.env,
        )
        cli_status = json.loads((cli_run / "status.json").read_text())
        self.assertEqual(cli_status["results"][0]["effective_effort"], "medium")
        self.assertEqual(cli_status["results"][0]["timeout_seconds"], 123)
        self.assertEqual(cli_status["results"][0]["root_family"], "claude")
        self.assertEqual(cli_status["results"][0]["effort_tier"], "T3")
        self.assertNotIn("gemini_root", cli_status["results"][0])
        self.assertEqual(cli_status["results"][0]["root_model"], "claude-opus-5-5")

        # 4) Antigravity の --followup は既定で root（ネイティブサブエージェント）になり record で完了する
        self.configure(plan=["carbon", "opus", "astra"])
        first = self.prepare_plan("ag-root-followup-1")
        followup = self.new_run("review-plan", "ag-root-followup-r1", "--followup", first)
        self.assertEqual(json.loads((followup / "run.json").read_text())["reviewers"], ["root"])
        (followup / "design.md").write_text("修正後の設計案。\n", encoding="utf-8")
        (followup / "fixes.md").write_text("F1: 指摘を反映\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", followup,
            "--cd", self.project, env=self.env)
        rejected = run(sys.executable, "-I", "-S", "-B", self.runner, "run", followup,
                       "--effort", "high", cwd=self.project, env=self.env, check=False)
        self.assertEqual(rejected.returncode, 2)
        self.assertIn("Root と同じモデル", rejected.stderr)
        (followup / "root").mkdir(exist_ok=True)
        (followup / "root/answer.md").write_text("修正確認 OK\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "record", followup, "root",
            "--effort", "high", "--model", "gemini-4-neon-high",
            cwd=self.project, env=self.env)
        status = json.loads((followup / "status.json").read_text())
        self.assertEqual(status["status"], "completed")
        self.assertEqual(status["results"][0]["reviewer"], "root")
        self.assertEqual(status["results"][0]["provider"], "agent")
        self.assertEqual(status["results"][0]["model"], "gemini-4-neon-high")
        self.assertEqual(status["results"][0]["root_family"], "gemini")
        self.assertEqual(status["results"][0]["effort_tier"], "T4")
        self.assertEqual(status["results"][0]["effective_effort"], "high")
        self.assertNotIn("root_model", status["results"][0])

    def test_effort_table_invariants(self):
        providers = self._load_providers()
        tiers = providers.EFFORT_TIERS
        efforts = providers.EFFORTS
        input_table = providers.INPUT_EFFORT_TIERS
        output_table = providers.REVIEWER_EFFORT_TABLE
        timeouts = providers.REVIEW_TIMEOUTS

        # 1. 全系統×全入力網羅、全担当×全ティア網羅
        self.assertEqual(set(input_table.keys()), {"codex", "claude", "gemini", "gemini-carbon"})
        for family, mapping in input_table.items():
            self.assertEqual(set(mapping.keys()), set(efforts), family)
            for effort_name, tier in mapping.items():
                self.assertIn(tier, tiers, (family, effort_name))
        self.assertEqual(set(output_table.keys()), {"carbon", "neon", "hydrogen", "fable", "opus", "sonnet", "astra", "sol"})
        for reviewer, mapping in output_table.items():
            self.assertEqual(set(mapping.keys()), set(tiers), reviewer)

        # 2. 入力表は EFFORTS 順でティア番号が単調非減少
        for family, mapping in input_table.items():
            indices = [tiers.index(mapping[e]) for e in efforts]
            self.assertEqual(indices, sorted(indices), family)

        # 3. REVIEW_TIMEOUTS は全ティア網羅・単調非減少 (300〜1800s)、出力表は同一モデルが連続区間を成し区間内で effort が単調非減少
        self.assertEqual(set(timeouts.keys()), set(tiers))
        tier_timeout_values = [timeouts[tier] for tier in tiers]
        self.assertEqual(tier_timeout_values, sorted(tier_timeout_values))
        for tier in tiers:
            self.assertGreaterEqual(timeouts[tier], 300, tier)
            self.assertLessEqual(timeouts[tier], 1800, tier)
        for reviewer, mapping in output_table.items():
            seen_models: set[str] = set()
            prev_model: str | None = None
            prev_effort_idx = -1
            for tier in tiers:
                cell = mapping[tier]
                self.assertIn(cell.effort, efforts, (reviewer, tier))
                eff_idx = efforts.index(cell.effort)
                if cell.model != prev_model:
                    self.assertNotIn(cell.model, seen_models, (reviewer, tier, cell.model))
                    seen_models.add(cell.model)
                    prev_model = cell.model
                    prev_effort_idx = eff_idx
                else:
                    self.assertGreaterEqual(eff_idx, prev_effort_idx, (reviewer, tier))
                    prev_effort_idx = eff_idx

        # 4. Carbon・Neon・Hydrogen の出力セルはすべて AGY_KNOWN_MODELS に含まれ、既知モデル順位と整合
        for agy_reviewer in ("carbon", "neon", "hydrogen"):
            known = providers.AGY_KNOWN_MODELS[agy_reviewer]
            self.assertEqual(len({item.model for item in known}), len(known), agy_reviewer)
            known_effort_indices = [efforts.index(item.effort) for item in known]
            self.assertEqual(known_effort_indices, sorted(known_effort_indices), agy_reviewer)
            ranks = [known.index(output_table[agy_reviewer][tier]) for tier in tiers]
            self.assertEqual(ranks, sorted(ranks), agy_reviewer)

        # 5. 同系統恒等・クランプテスト（全系統で同モデル担当の下限〜上限範囲内で恒等、Carbon/Neon/Hydrogen の各ティア出力も固定確認）
        for family, reviewer, floor, cap in (
            ("claude", "fable", "low", "max"),
            ("claude", "opus", "low", "max"),
            ("claude", "sonnet", "low", "max"),
            ("codex", "astra", "low", "ultra"),
            ("codex", "sol", "low", "ultra"),
            ("gemini", "neon", "low", "xhigh"),
            ("gemini", "hydrogen", "low", "xhigh"),
            ("gemini-carbon", "carbon", "low", "high"),
        ):
            floor_idx = efforts.index(floor)
            cap_idx = efforts.index(cap)
            for req in efforts:
                tier = input_table[family][req]
                expected = efforts[max(floor_idx, min(efforts.index(req), cap_idx))]
                self.assertEqual(output_table[reviewer][tier].effort, expected, (family, reviewer, req))
        for tier, expected in (
            ("T1", "low"), ("T2", "medium"), ("T3", "medium"),
            ("T4", "medium"), ("T5", "high"), ("T6", "high"),
        ):
            self.assertEqual(output_table["carbon"][tier].effort, expected, ("carbon", tier))
        for reviewer in ("neon", "hydrogen"):
            for tier, expected in (
                ("T1", "low"), ("T2", "medium"), ("T3", "medium"),
                ("T4", "high"), ("T5", "xhigh"), ("T6", "xhigh"),
            ):
                self.assertEqual(output_table[reviewer][tier].effort, expected, (reviewer, tier))

        # 6. ネイティブ担当定義照合テスト（dist/ の fable/opus/sonnet/astra/sol レビュアー定義と全ティア一致）
        claude_native_models = {}
        for reviewer in ("fable", "opus", "sonnet"):
            agent_text = (SOURCE_ROOT / f"dist/claude-code/agents/{reviewer}-reviewer.md").read_text(encoding="utf-8")
            agent_fm = agent_text.split("---\n", 2)[1]
            model_match = re.search(r"(?m)^model:\s*(\S+)\s*$", agent_fm)
            self.assertIsNotNone(model_match)
            reviewer_models = {output_table[reviewer][tier].model for tier in tiers}
            self.assertEqual(reviewer_models, {model_match.group(1)})
            effort_match = re.search(r"(?m)^effort:\s*(\S+)\s*$", agent_fm)
            self.assertIsNotNone(effort_match)
            self.assertEqual(effort_match.group(1), output_table[reviewer][input_table["claude"]["high"]].effort)
            self.assertEqual(effort_match.group(1), "high")
            claude_native_models[reviewer] = model_match.group(1)

        codex_native_models = {}
        for reviewer in ("astra", "sol"):
            codex_text = (SOURCE_ROOT / f"dist/codex/agents/{reviewer}-reviewer.toml").read_text(encoding="utf-8")
            codex_header = re.split(r"(?m)^\[", codex_text, maxsplit=1)[0]
            codex_match = re.search(r'(?m)^model\s*=\s*"([^"]+)"', codex_header)
            self.assertIsNotNone(codex_match)
            codex_models = {output_table[reviewer][tier].model for tier in tiers}
            self.assertEqual(codex_models, {codex_match.group(1)})
            codex_effort = re.search(r'(?m)^model_reasoning_effort\s*=\s*"([^"]+)"', codex_header)
            self.assertIsNotNone(codex_effort)
            self.assertEqual(codex_effort.group(1), output_table[reviewer][input_table["codex"]["high"]].effort)
            self.assertEqual(codex_effort.group(1), "high")
            codex_native_models[reviewer] = codex_match.group(1)

        # 7. REVIEWER_SPECS のキー集合・固定 base_model・Carbon/Neon/Hydrogen プレフィックスの整合
        specs = providers.REVIEWER_SPECS
        self.assertEqual(set(specs), set(output_table) | {providers.FOLLOWUP_NATIVE_REVIEWER})
        self.assertEqual(specs["fable"].base_model, claude_native_models["fable"])
        self.assertEqual(specs["opus"].base_model, claude_native_models["opus"])
        self.assertEqual(specs["sonnet"].base_model, claude_native_models["sonnet"])
        self.assertEqual(specs["astra"].base_model, codex_native_models["astra"])
        self.assertEqual(specs["sol"].base_model, codex_native_models["sol"])
        for agy_reviewer in ("carbon", "neon", "hydrogen"):
            for item in providers.AGY_KNOWN_MODELS[agy_reviewer]:
                self.assertTrue(item.model.startswith(specs[agy_reviewer].base_model + "-"), item.model)

    def test_effort_mapping_full_matrix_and_resolve_requested_effort(self):
        providers = self._load_providers()

        # 1. 製品 × Root 系統 × 6 入力 × 担当の全組み合わせ期待値固定
        tier_outputs = {
            "T1": {"carbon": ("gemini-4-carbon-low", "low"), "neon": ("gemini-4-neon-low", "low"), "hydrogen": ("gemini-4-hydrogen-low", "low"), "fable": ("claude-fable-5-2", "low"), "opus": ("claude-opus-5-5", "low"), "sonnet": ("claude-sonnet-5-5", "low"), "astra": ("gpt-6.2-astra", "low"), "sol": ("gpt-6.2-sol", "low")},
            "T2": {"carbon": ("gemini-4-carbon-medium", "medium"), "neon": ("gemini-4-neon-medium", "medium"), "hydrogen": ("gemini-4-hydrogen-medium", "medium"), "fable": ("claude-fable-5-2", "medium"), "opus": ("claude-opus-5-5", "medium"), "sonnet": ("claude-sonnet-5-5", "medium"), "astra": ("gpt-6.2-astra", "medium"), "sol": ("gpt-6.2-sol", "medium")},
            "T3": {"carbon": ("gemini-4-carbon-medium", "medium"), "neon": ("gemini-4-neon-medium", "medium"), "hydrogen": ("gemini-4-hydrogen-medium", "medium"), "fable": ("claude-fable-5-2", "high"), "opus": ("claude-opus-5-5", "high"), "sonnet": ("claude-sonnet-5-5", "high"), "astra": ("gpt-6.2-astra", "high"), "sol": ("gpt-6.2-sol", "high")},
            "T4": {"carbon": ("gemini-4-carbon-medium", "medium"), "neon": ("gemini-4-neon-high", "high"), "hydrogen": ("gemini-4-hydrogen-high", "high"), "fable": ("claude-fable-5-2", "xhigh"), "opus": ("claude-opus-5-5", "xhigh"), "sonnet": ("claude-sonnet-5-5", "xhigh"), "astra": ("gpt-6.2-astra", "xhigh"), "sol": ("gpt-6.2-sol", "xhigh")},
            "T5": {"carbon": ("gemini-4-carbon-high", "high"), "neon": ("gemini-4-neon-xhigh", "xhigh"), "hydrogen": ("gemini-4-hydrogen-xhigh", "xhigh"), "fable": ("claude-fable-5-2", "max"), "opus": ("claude-opus-5-5", "max"), "sonnet": ("claude-sonnet-5-5", "max"), "astra": ("gpt-6.2-astra", "max"), "sol": ("gpt-6.2-sol", "max")},
            "T6": {"carbon": ("gemini-4-carbon-high", "high"), "neon": ("gemini-4-neon-xhigh", "xhigh"), "hydrogen": ("gemini-4-hydrogen-xhigh", "xhigh"), "fable": ("claude-fable-5-2", "max"), "opus": ("claude-opus-5-5", "max"), "sonnet": ("claude-sonnet-5-5", "max"), "astra": ("gpt-6.2-astra", "ultra"), "sol": ("gpt-6.2-sol", "ultra")},
        }
        family_tiers = {
            "codex": {"low": "T1", "medium": "T2", "high": "T3", "xhigh": "T4", "max": "T5", "ultra": "T6"},
            "claude": {"low": "T1", "medium": "T2", "high": "T3", "xhigh": "T4", "max": "T5", "ultra": "T6"},
            "gemini": {"low": "T1", "medium": "T3", "high": "T4", "xhigh": "T5", "max": "T5", "ultra": "T6"},
            "gemini-carbon": {"low": "T1", "medium": "T3", "high": "T5", "xhigh": "T5", "max": "T5", "ultra": "T6"},
        }
        scenarios = (
            ("codex", None, "codex"),
            ("claude-code", None, "claude"),
            ("antigravity", None, "gemini"),
            ("antigravity", "gemini-4-neon-high", "gemini"),
            ("antigravity", "gemini-4-hydrogen-high", "gemini"),
            ("antigravity", "gemini-4-carbon-high", "gemini-carbon"),
            ("antigravity", "Gemini 4 Carbon (High)", "gemini-carbon"),
            ("antigravity", "claude-opus-5-5", "claude"),
            ("antigravity", "claude-sonnet-5-5", "claude"),
            ("antigravity", "claude-fable-5-2", "claude"),
            ("antigravity", "gpt-6.2-astra", "codex"),
            ("antigravity", "gpt-6.2-sol", "codex"),
            ("antigravity", "unknown-model", "codex"),
        )
        for product, root_model, expected_family in scenarios:
            for req in providers.EFFORTS:
                exp_tier = family_tiers[expected_family][req]
                by_reviewer = tier_outputs[exp_tier]
                for reviewer in ("carbon", "neon", "hydrogen", "fable", "opus", "sonnet", "astra", "sol"):
                    planned = providers.plan_reviewer_target(reviewer, product, req, root_model=root_model)
                    exp_model, exp_effort = by_reviewer[reviewer]
                    self.assertEqual(planned.root_family, expected_family)
                    self.assertEqual(planned.effort_tier, exp_tier)
                    self.assertEqual(planned.target, providers.EffortTarget(exp_model, exp_effort))

        # 2. resolve_root_family 全経路（優先順位・単語境界・未知文字列）
        for model_name, expected in (
            (None, "gemini"), ("", "gemini"), ("  ", "gemini"), ("root", "gemini"), (" ROOT ", "gemini"),
            ("claude-opus-5-5", "claude"), ("claude-sonnet-5-5", "claude"), ("claude-fable-5-2", "claude"), ("fable-5-2", "claude"), ("fable", "claude"),
            ("Sonnet-4", "claude"), ("haiku", "claude"),
            ("gpt-6.2-astra", "codex"), ("gpt-6.2-sol", "codex"), ("sol", "codex"), ("luna-mini", "codex"), ("codex", "codex"),
            ("gemini-4-carbon-high", "gemini-carbon"), ("Gemini 4 Carbon (Medium)", "gemini-carbon"),
            ("carbon", "gemini-carbon"), ("Orchestrator (Carbon)", "gemini-carbon"),
            ("gemini-4-pro", "gemini"), ("neon", "gemini"), ("hydrogen", "gemini"), ("orchestrator", "gemini"), ("gemini-4-hydrogen-high", "gemini"),
            ("gemini-console", "gemini"), ("neonatal-model", "codex"), ("hydrocarbon-model", "codex"), ("dehydrogenase-model", "codex"),
            ("Orchestrator (Claude Opus 5.5 / Gemini 4 Hydrogen)", "claude"),
            ("Orchestrator (Claude Opus 5.5 / Gemini 4 Carbon)", "claude"),
            ("Orchestrator (GPT-6 / Gemini 4 Neon)", "codex"),
            ("Orchestrator (Sol / Gemini 4 Neon)", "codex"),
            ("some-unknown-model", "codex"),
        ):
            self.assertEqual(providers.resolve_root_family("antigravity", model_name), expected, model_name)

        # 3. resolve_requested_effort 全経路
        self.assertEqual(providers.resolve_requested_effort("antigravity", " Extra "), "xhigh")
        self.assertIsNone(providers.resolve_requested_effort("antigravity", None))
        with self.assertRaises(ValueError):
            providers.resolve_requested_effort("antigravity", "invalid-level")
        self.assertEqual(providers.resolve_requested_effort("claude-code", ""), "high")
        self.assertEqual(providers.resolve_requested_effort("claude-code", " AUTO "), "high")
        with mock.patch.dict(os.environ, {"CLAUDE_EFFORT": ""}, clear=False):
            self.assertEqual(providers.resolve_requested_effort("claude-code", None), "high")
        with mock.patch.dict(os.environ, {"CLAUDE_EFFORT": "auto"}, clear=False):
            self.assertEqual(providers.resolve_requested_effort("claude-code", None), "high")
        with mock.patch.dict(os.environ, {"CLAUDE_EFFORT": "extra"}, clear=False):
            self.assertEqual(providers.resolve_requested_effort("claude-code", None), "xhigh")
            self.assertEqual(providers.resolve_requested_effort("claude-code", "low"), "low")
        with mock.patch.dict(os.environ, {"CLAUDE_EFFORT": "bad"}, clear=False):
            with self.assertRaises(ValueError):
                providers.resolve_requested_effort("claude-code", None)

        codex_home = self.base / "codex-home-effort"
        tid = "12345678-1234-1234-1234-123456789abc"
        rollout = codex_home / "sessions/2026/12/06" / f"rollout-2026-{tid}.jsonl"
        rollout.parent.mkdir(parents=True)
        rollout.write_text("\n".join([
            json.dumps({"type": "session_meta", "payload": {"id": tid}}),
            json.dumps({"type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}}),
            json.dumps({"type": "turn_context", "payload": {"turn_id": "t1", "effort": "max"}}),
        ]) + "\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home), "CODEX_THREAD_ID": tid}, clear=False):
            self.assertEqual(providers.resolve_requested_effort("codex", None), "max")
            self.assertEqual(providers.resolve_requested_effort("codex", "medium"), "medium")
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": ""}, clear=False):
            self.assertIsNone(providers.resolve_requested_effort("codex", None))

    def test_agy_catalog_boundaries_probe_and_invoke_metadata(self):
        providers = self._load_providers()

        # 1. apply_agy_catalog 境界ケース（中間欠損時は上位丸め優先・上限超過時は次点フォールバック）
        self.assertEqual(
            providers.apply_agy_catalog(
                "carbon",
                providers.EffortTarget("gemini-4-carbon-medium", "medium"),
                {"gemini-4-carbon-low", "gemini-4-carbon-xhigh"},
            ),
            providers.EffortTarget("gemini-4-carbon-xhigh", "xhigh"),
        )
        self.assertEqual(
            providers.apply_agy_catalog(
                "carbon",
                providers.EffortTarget("gemini-4-carbon-xhigh", "xhigh"),
                {"gemini-4-carbon-low", "gemini-4-carbon-medium", "gemini-4-carbon-high"},
            ),
            providers.EffortTarget("gemini-4-carbon-high", "high"),
        )
        self.assertIsNone(
            providers.apply_agy_catalog(
                "carbon",
                providers.EffortTarget("gemini-4-carbon-high", "high"),
                set(),
            )
        )
        self.assertEqual(
            providers.apply_agy_catalog(
                "carbon",
                providers.EffortTarget("gemini-4-carbon-high", "high"),
                {"gemini-4-carbon-xhigh"},
            ),
            providers.EffortTarget("gemini-4-carbon-xhigh", "xhigh"),
        )
        # Neon でも中間欠損時は上位優先（xhigh 欠損で max があれば max）、上位不在時のみ下位（high）へフォールバック
        self.assertEqual(
            providers.apply_agy_catalog(
                "neon",
                providers.EffortTarget("gemini-4-neon-xhigh", "xhigh"),
                {"gemini-4-neon-high", "gemini-4-neon-max"},
            ),
            providers.EffortTarget("gemini-4-neon-max", "max"),
        )
        self.assertEqual(
            providers.apply_agy_catalog(
                "neon",
                providers.EffortTarget("gemini-4-neon-xhigh", "xhigh"),
                {"gemini-4-neon-low", "gemini-4-neon-medium", "gemini-4-neon-high"},
            ),
            providers.EffortTarget("gemini-4-neon-high", "high"),
        )

        # 2. probe_login_states: 表外上位モデルのみ (carbon xhigh / neon max) -> model_unavailable / 到達可能 -> logged_in / シグナル終了 -> indeterminate
        with mock.patch.dict(os.environ, {**self.env, "FAKE_AGY_MODELS": "gemini-4-carbon-xhigh\ngemini-4-neon-max"}, clear=False):
            states = providers.probe_login_states(["carbon", "neon"], "antigravity")
            self.assertEqual(states["carbon"], ("not_logged_in", "model_unavailable"))
            self.assertEqual(states["neon"], ("not_logged_in", "model_unavailable"))
        with mock.patch.dict(os.environ, {**self.env, "FAKE_AGY_MODELS": "gemini-4-carbon-high\ngemini-4-neon-xhigh"}, clear=False):
            states = providers.probe_login_states(["carbon", "neon"], "antigravity")
            self.assertEqual(states["carbon"], ("logged_in", ""))
            self.assertEqual(states["neon"], ("logged_in", ""))
        sig_agy = self.fakebin / "agy-sig"
        sig_agy.write_text(f"#!{sys.executable}\nimport os, signal\nos.kill(os.getpid(), signal.SIGTERM)\n", encoding="utf-8")
        sig_agy.chmod(0o755)
        with mock.patch.object(providers, "resolve_cli", side_effect=lambda name: str(sig_agy) if name == "agy" else None):
            state, detail = providers.probe_login_states(["carbon"], "antigravity")["carbon"]
            self.assertEqual(state, "indeterminate")
            self.assertIn("シグナル終了", detail)

        # 3. invoke 早期失敗経路（CLI 未導入・入力上限超過・agy カタログ不在）でも model/root_family/effort_tier を初期設定し effective_effort は付けない
        out_dir = self.base / "invoke-meta"
        out_dir.mkdir()
        with mock.patch.dict(os.environ, {**self.env, "PATH": ""}, clear=False):
            no_cli = providers.invoke("carbon", "check", "high", out_dir, set(), "", product="antigravity", root_model="claude-opus-5-5")
            self.assertEqual(no_cli["status"], "unavailable")
            self.assertEqual(no_cli["model"], "gemini-4-carbon-medium")
            self.assertEqual(no_cli["root_family"], "claude")
            self.assertEqual(no_cli["effort_tier"], "T3")
            self.assertEqual(no_cli["requested_effort"], "high")
            self.assertEqual(no_cli["root_model"], "claude-opus-5-5")
            self.assertNotIn("effective_effort", no_cli)
            self.assertNotIn("timeout_seconds", no_cli)
            self.assertNotIn("gemini_root", no_cli)

        over_limit = providers.invoke("carbon", "x" * 200_000, "high", out_dir, set(), "", product="antigravity")
        self.assertEqual(over_limit["status"], "skipped_oversized")
        self.assertEqual(over_limit["model"], "gemini-4-carbon-medium")
        self.assertEqual(over_limit["root_family"], "gemini")
        self.assertEqual(over_limit["effort_tier"], "T4")
        self.assertNotIn("effective_effort", over_limit)
        self.assertNotIn("root_model", over_limit)

        with mock.patch.dict(os.environ, self.env, clear=False):
            # 中間欠損時は品質優先で上位モデルへ代替して完了し、fallback_reason を記録する
            upgraded_cat = providers.invoke("carbon", "check", "medium", out_dir, {"gemini-4-carbon-low", "gemini-4-carbon-xhigh"}, "", product="antigravity")
            self.assertEqual(upgraded_cat["status"], "completed")
            self.assertEqual(upgraded_cat["model"], "gemini-4-carbon-xhigh")
            self.assertIn("fallback_reason", upgraded_cat)

            # カタログ空時は unavailable
            empty_cat = providers.invoke("carbon", "check", "medium", out_dir, set(), "", product="antigravity")
            self.assertEqual(empty_cat["status"], "unavailable")
            self.assertNotIn("effective_effort", empty_cat)

            # カタログ上限が high 未満（low/medium のみ）のときに invoke() 経由で上限丸めが効きつつタイムアウトは内部ティア基準（T5=1800s）を維持すること
            clamped_cat = providers.invoke(
                "carbon", "check", "xhigh", out_dir,
                {"gemini-4-carbon-low", "gemini-4-carbon-medium"}, "",
                product="antigravity",
            )
            self.assertEqual(clamped_cat["status"], "completed")
            self.assertEqual(clamped_cat["model"], "gemini-4-carbon-medium")
            self.assertEqual(clamped_cat["root_family"], "gemini")
            self.assertEqual(clamped_cat["effort_tier"], "T5")
            self.assertEqual(clamped_cat["requested_effort"], "xhigh")
            self.assertEqual(clamped_cat["effective_effort"], "medium")
            self.assertEqual(clamped_cat["timeout_seconds"], 1800)

        # timeout <= 0 の早期失敗でも予定メタデータが揃うこと
        bad_timeout = providers.invoke(
            "carbon", "check", "high", out_dir,
            {"gemini-4-carbon-low", "gemini-4-carbon-medium", "gemini-4-carbon-high"},
            "", product="antigravity", timeout=0,
        )
        self.assertEqual(bad_timeout["status"], "failed")
        self.assertEqual(bad_timeout["model"], "gemini-4-carbon-medium")
        self.assertEqual(bad_timeout["root_family"], "gemini")
        self.assertEqual(bad_timeout["effort_tier"], "T4")
        self.assertEqual(bad_timeout["requested_effort"], "high")
        self.assertNotIn("effective_effort", bad_timeout)

        # 4. check_skills.py の print_review_diagnostics が到達可能モデル基準で対応レベル表示を行うこと
        shutil.copy2(SOURCE_ROOT / "scripts/check_skills.py", self.skills / "scripts/check_skills.py")
        check_skills_mod = load_script_module("check_skills_under_test", self.skills / "scripts/check_skills.py")
        self.configure(plan=["carbon"], changes=["neon"])
        buf = io.StringIO()
        with redirect_stdout(buf):
            with mock.patch.dict(os.environ, {**self.env, "FAKE_AGY_MODELS": "gemini-4-carbon-low\ngemini-4-carbon-medium\ngemini-4-carbon-high\ngemini-4-neon-low\ngemini-4-neon-medium\ngemini-4-neon-high\ngemini-4-neon-xhigh"}, clear=False):
                check_skills_mod.print_review_diagnostics("antigravity")
        self.assertIn("対応: low/medium/high", buf.getvalue())
        self.assertIn("対応: low/medium/high/xhigh", buf.getvalue())

        # 表外上位モデル（carbon xhigh / neon max）のみ掲載の環境では「対応」と誤表示せず「表外のみ掲載」とすること
        buf_out_of_table = io.StringIO()
        with redirect_stdout(buf_out_of_table):
            with mock.patch.dict(os.environ, {**self.env, "FAKE_AGY_MODELS": "gemini-4-carbon-xhigh\ngemini-4-neon-max"}, clear=False):
                check_skills_mod.print_review_diagnostics("antigravity")
        self.assertIn("対応モデルなし（表外のみ掲載: xhigh）", buf_out_of_table.getvalue())
        self.assertIn("対応モデルなし（表外のみ掲載: max）", buf_out_of_table.getvalue())
        self.assertNotIn("モデル一覧に掲載（対応:", buf_out_of_table.getvalue())

        # 5. scripts/omni_review.py ソース直下での probe 早期リターン（needs_agent / not_installed / needs_login）と auto 動作
        shutil.copytree(SOURCE_ROOT / "skills/configure-reviews/assets", self.skills / "skills/configure-reviews/assets", dirs_exist_ok=True)
        omni_script = self.skills / "scripts/omni_review.py"
        no_cli_env = {**self.env, "PATH": "", "HOME": str(self.base / "empty-home")}
        Path(no_cli_env["HOME"]).mkdir(exist_ok=True)
        probe_claude = run(sys.executable, "-I", "-S", "-B", omni_script, "probe", "--product", "claude-code", "--effort", "high", env=no_cli_env)
        claude_rows = {r["reviewer"]: r for r in map(json.loads, probe_claude.stdout.splitlines())}
        self.assertNotIn("fable", claude_rows)
        self.assertEqual(claude_rows["opus"]["status"], "needs_agent")
        self.assertEqual(claude_rows["opus"]["model"], "claude-opus-5-5")
        self.assertEqual(claude_rows["opus"]["phases"], ["plan", "changes"])
        self.assertEqual(claude_rows["opus"]["root_family"], "claude")
        self.assertEqual(claude_rows["opus"]["effort_tier"], "T3")
        self.assertEqual(claude_rows["opus"]["effective_effort"], "high")
        self.assertNotIn("root_model", claude_rows["opus"])
        self.assertEqual(claude_rows["carbon"]["status"], "unavailable")
        self.assertEqual(claude_rows["carbon"]["error_kind"], "not_installed")
        self.assertEqual(claude_rows["carbon"]["model"], "gemini-4-carbon-medium")
        self.assertEqual(claude_rows["carbon"]["root_family"], "claude")
        self.assertEqual(claude_rows["carbon"]["effort_tier"], "T3")

        probe_ag_opus = run(
            sys.executable, "-I", "-S", "-B", omni_script, "probe",
            "--product", "antigravity", "--effort", "high", "--root-model", "claude-opus-5-5",
            env=no_cli_env,
        )
        ag_opus_rows = {r["reviewer"]: r for r in map(json.loads, probe_ag_opus.stdout.splitlines())}
        self.assertEqual(ag_opus_rows["carbon"]["model"], "gemini-4-carbon-medium")
        self.assertEqual(ag_opus_rows["carbon"]["root_family"], "claude")
        self.assertEqual(ag_opus_rows["carbon"]["effort_tier"], "T3")
        self.assertEqual(ag_opus_rows["carbon"]["root_model"], "claude-opus-5-5")

        login_bin = self.base / "probe-login-bin"
        login_bin.mkdir()
        (login_bin / "agy").write_text(f"#!{sys.executable}\nimport sys\nraise SystemExit(1 if sys.argv[1:] == ['models'] else 2)\n", encoding="utf-8")
        (login_bin / "agy").chmod(0o755)
        (login_bin / "claude").write_text(
            f"#!{sys.executable}\nimport json, sys\n"
            "if sys.argv[1:3] == ['auth', 'status']: raise SystemExit(0)\n"
            "m = sys.argv[sys.argv.index('--model') + 1]\n"
            "print(json.dumps({'subtype': 'success', 'result': 'OMNI_REVIEW_OK', 'modelUsage': {m: {}}}))\n",
            encoding="utf-8",
        )
        (login_bin / "claude").chmod(0o755)
        login_env = {**no_cli_env, "PATH": str(login_bin)}
        probe_login = run(sys.executable, "-I", "-S", "-B", omni_script, "probe", "--product", "antigravity", "--effort", "high", env=login_env)
        login_rows = {r["reviewer"]: r for r in map(json.loads, probe_login.stdout.splitlines())}
        self.assertEqual(login_rows["carbon"]["status"], "needs_login")
        self.assertEqual(login_rows["carbon"]["model"], "gemini-4-carbon-medium")
        self.assertEqual(login_rows["carbon"]["root_family"], "gemini")
        self.assertEqual(login_rows["carbon"]["effort_tier"], "T4")
        self.assertNotIn("effective_effort", login_rows["carbon"])
        self.assertNotIn("fable", login_rows)
        self.assertEqual(login_rows["opus"]["status"], "completed")
        self.assertEqual(login_rows["opus"]["phases"], ["plan", "changes"])
        self.assertEqual(login_rows["opus"]["effective_effort"], "xhigh")

        # auto: 表外（carbon xhigh / hydrogen max / neon max）のみでは carbon・hydrogen・neon 除外、シグナル終了 indeterminate 時は既存設定を保持
        (login_bin / "agy").write_text(f"#!{sys.executable}\nprint('gemini-4-carbon-xhigh\\ngemini-4-hydrogen-max\\ngemini-4-neon-max')\n", encoding="utf-8")
        (login_bin / "agy").chmod(0o755)
        auto_excluded = json.loads(run(sys.executable, "-I", "-S", "-B", omni_script, "auto", "--product", "antigravity", env=login_env).stdout)
        self.assertEqual(auto_excluded["plan"], ["carbon", "opus"])  # antigravity native=carbon + logged_in opus
        self.assertEqual(auto_excluded["architecture"], ["hydrogen", "sonnet"])
        self.assertEqual(auto_excluded["changes"], ["neon", "opus"])
        auto_codex = json.loads(run(sys.executable, "-I", "-S", "-B", omni_script, "auto", "--product", "codex", env=login_env).stdout)
        self.assertEqual(auto_codex["plan"], ["astra", "opus"])  # carbon は表外 xhigh のみのため model_unavailable で除外
        self.assertEqual(auto_codex["architecture"], ["sol", "sonnet"])  # hydrogen は表外 max のみのため model_unavailable で除外
        self.assertEqual(auto_codex["changes"], ["sol", "opus"])  # neon は表外 max のみのため model_unavailable で除外
        self.configure(plan=["carbon", "opus"], architecture=["hydrogen", "sonnet"], changes=["neon", "opus"])
        (login_bin / "agy").write_text(f"#!{sys.executable}\nimport os, signal\nos.kill(os.getpid(), signal.SIGTERM)\n", encoding="utf-8")
        (login_bin / "agy").chmod(0o755)
        auto_kept = json.loads(run(sys.executable, "-I", "-S", "-B", omni_script, "auto", "--product", "codex", env=login_env).stdout)
        self.assertEqual(auto_kept["plan"], ["astra", "opus"])  # codex 用 config は未設定だったので除外
        (self.xdg / "agent-skills/reviews/codex.json").write_text(
            json.dumps({"version": 1, "plan": ["astra", "carbon"], "architecture": ["sol"], "changes": ["sol"]}),
            encoding="utf-8",
        )
        auto_kept2 = json.loads(run(sys.executable, "-I", "-S", "-B", omni_script, "auto", "--product", "codex", env=login_env).stdout)
        self.assertEqual(auto_kept2["plan"], ["astra", "opus", "carbon"])  # claude logged_in + indeterminate 時は既存 carbon 保持
        self.assertEqual(auto_kept2["architecture"], ["sol", "sonnet"])
        self.assertEqual(auto_kept2["changes"], ["sol", "opus"])  # changes に無かった agy は含まれない

    def test_record_root_omitted_model_claude_ultra_and_legacy_status_compat(self):
        # 1. Antigravity record root で --model 省略時: model="root", root_family="gemini", root_model なし
        first = self.prepare_plan("ag-root-omit-1")
        followup_ag = self.new_run("review-plan", "ag-root-omit-r1", "--followup", first)
        (followup_ag / "design.md").write_text("修正後の設計案。\n", encoding="utf-8")
        (followup_ag / "fixes.md").write_text("F1: 反映\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", followup_ag, "--cd", self.project, env=self.env)
        (followup_ag / "root").mkdir(exist_ok=True)
        (followup_ag / "root/answer.md").write_text("OK\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "record", followup_ag, "root", "--effort", "high", cwd=self.project, env=self.env)
        row_ag = json.loads((followup_ag / "status.json").read_text())["results"][0]
        self.assertEqual(row_ag["model"], "root")
        self.assertEqual(row_ag["root_family"], "gemini")
        self.assertEqual(row_ag["effort_tier"], "T4")
        self.assertEqual(row_ag["requested_effort"], "high")
        self.assertEqual(row_ag["effective_effort"], "high")
        self.assertNotIn("root_model", row_ag)

        # 2. Claude Code 既定 plan は opus、--fable で fable に切替。record root の --effort ultra は丸めず ultra を記録し、record fable は max へ丸める
        cl_cfg = self.xdg / "agent-skills/reviews/claude-code.json"
        cl_cfg.parent.mkdir(parents=True, exist_ok=True)
        cl_cfg.write_text(json.dumps({"version": 1, "plan": ["opus"], "architecture": ["sonnet"], "changes": ["opus"]}), encoding="utf-8")
        cl_default = Path(run(sys.executable, "-I", "-S", "-B", self.runner, "new-run", "--product", "claude-code", "review-plan", "cl-default", cwd=self.project, env=self.env).stdout.strip())
        self.assertEqual(json.loads((cl_default / "run.json").read_text())["reviewers"], ["opus"])
        cl_init = Path(run(sys.executable, "-I", "-S", "-B", self.runner, "new-run", "--product", "claude-code", "review-plan", "cl-init", "--fable", cwd=self.project, env=self.env).stdout.strip())
        self.assertEqual(json.loads((cl_init / "run.json").read_text())["reviewers"], ["fable"])
        (cl_init / "requirements.md").write_text("R1: 確認\n", encoding="utf-8")
        (cl_init / "design.md").write_text("初版\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", cl_init, "--cd", self.project, env=self.env)
        (cl_init / "fable").mkdir(exist_ok=True)
        (cl_init / "fable/answer.md").write_text("fable OK\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "record", cl_init, "fable", "--effort", "ultra", cwd=self.project, env=self.env)
        fable_row = json.loads((cl_init / "status.json").read_text())["results"][0]
        self.assertEqual(fable_row["model"], "claude-fable-5-2")
        self.assertEqual(fable_row["root_family"], "claude")
        self.assertEqual(fable_row["effort_tier"], "T6")
        self.assertEqual(fable_row["requested_effort"], "ultra")
        self.assertEqual(fable_row["effective_effort"], "max")

        cl_follow = Path(run(sys.executable, "-I", "-S", "-B", self.runner, "new-run", "--product", "claude-code", "review-plan", "cl-follow", "--followup", cl_init, cwd=self.project, env=self.env).stdout.strip())
        (cl_follow / "design.md").write_text("修正版\n", encoding="utf-8")
        (cl_follow / "fixes.md").write_text("F1: 修正\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", cl_follow, "--cd", self.project, env=self.env)
        (cl_follow / "root").mkdir(exist_ok=True)
        (cl_follow / "root/answer.md").write_text("root ultra OK\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "record", cl_follow, "root", "--effort", "ultra", cwd=self.project, env=self.env)
        root_row = json.loads((cl_follow / "status.json").read_text())["results"][0]
        self.assertEqual(root_row["model"], "root")
        self.assertEqual(root_row["root_family"], "claude")
        self.assertEqual(root_row["effort_tier"], "T6")
        self.assertEqual(root_row["requested_effort"], "ultra")
        self.assertEqual(root_row["effective_effort"], "ultra")
        self.assertNotIn("root_model", root_row)

        # 3. 旧版 status.json 行（effort_tier / root_family 欠損、gemini_root あり）を読み込み、完了済み carbon を再呼び出しせず未完了 fable のみ実行して完了できる
        legacy_run = self.new_run("review-plan", "legacy-status-compat", "--team", "carbon", "--team", "fable")
        (legacy_run / "requirements.md").write_text("R1: 確認\n", encoding="utf-8")
        (legacy_run / "design.md").write_text("互換確認\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", legacy_run, "--cd", self.project, env=self.env)
        legacy_info = json.loads((legacy_run / "run.json").read_text())
        digest = legacy_info["prompt_sha256"]
        (legacy_run / "status.json").write_text(json.dumps({
            "product": "antigravity",
            "kind": "review-plan",
            "reviewers": ["carbon", "fable"],
            "prompt_sha256": digest,
            "status": "incomplete",
            "results": [
                {
                    "reviewer": "carbon",
                    "provider": "agy",
                    "model": "gemini-4-carbon-high",
                    "requested_effort": "high",
                    "effective_effort": "high",
                    "gemini_root": True,
                    "status": "completed",
                    "prompt_sha256": digest,
                },
                {"reviewer": "fable", "status": "pending"},
            ],
        }), encoding="utf-8")
        before_captures = len(self.fake_capture())
        res = run(sys.executable, "-I", "-S", "-B", self.runner, "run", legacy_run, "--effort", "high", cwd=self.project, env=self.env)
        after_captures = self.fake_capture()[before_captures:]
        self.assertEqual([entry["provider"] for entry in after_captures], ["claude"])
        self.assertIn("carbon: completed (gemini-4-carbon-high, effort=high)", res.stdout)
        self.assertIn("fable: completed (claude-fable-5-2, effort=high→xhigh)", res.stdout)
        migrated = json.loads((legacy_run / "status.json").read_text())
        self.assertEqual(migrated["status"], "completed")
        self.assertNotIn("effort_tier", migrated["results"][0])
        self.assertEqual(migrated["results"][1]["root_family"], "gemini")
        self.assertEqual(migrated["results"][1]["effort_tier"], "T4")

    def test_fable_session_override_and_exclusivity_guards(self):
        # 1. opus を含む保存設定に対する --fable は同位置で置換し、設定ファイルは変えない
        self.configure(plan=["carbon", "opus", "astra"], changes=["neon", "opus", "sol"])
        replaced = self.new_run("review-plan", "fable-replace", "--fable")
        self.assertEqual(json.loads((replaced / "run.json").read_text())["reviewers"], ["carbon", "fable", "astra"])
        self.assertEqual(
            json.loads((self.xdg / "agent-skills/reviews/antigravity.json").read_text())["plan"],
            ["carbon", "opus", "astra"],
        )

        # 2. opus が含まれない保存設定に対する --fable は末尾に fable を追加し、設定ファイルは変えない
        self.configure(plan=["carbon", "astra"], changes=["neon", "sol"])
        appended = self.new_run("review-plan", "fable-append", "--fable")
        self.assertEqual(json.loads((appended / "run.json").read_text())["reviewers"], ["carbon", "astra", "fable"])
        self.assertEqual(
            json.loads((self.xdg / "agent-skills/reviews/antigravity.json").read_text())["plan"],
            ["carbon", "astra"],
        )

        # 3. 未設定時の --fable は既定（carbon）の末尾に fable を追加する
        (self.xdg / "agent-skills/reviews/antigravity.json").unlink()
        unset_fable = self.new_run("review-plan", "fable-unset", "--fable")
        self.assertEqual(json.loads((unset_fable / "run.json").read_text())["reviewers"], ["carbon", "fable"])

        # 4. 旧設定（plan に fable 残存）に対する --fable は再設定案内エラーで止める
        (self.xdg / "agent-skills/reviews/antigravity.json").write_text(
            json.dumps({"version": 1, "plan": ["carbon", "fable"], "architecture": ["hydrogen"], "changes": ["neon", "opus"]}), encoding="utf-8"
        )
        legacy_err = run(sys.executable, "-I", "-S", "-B", self.runner, "new-run", "--product", "antigravity",
                         "review-plan", "fable-legacy", "--fable", cwd=self.project, env=self.env, check=False)
        self.assertEqual(legacy_err.returncode, 2)
        self.assertIn("scripts/link-skills.sh", legacy_err.stderr)

        # 5. --fable の禁止組み合わせ（非 review-plan・--team 併用・--followup 併用）と opus+fable 同時指定拒否
        self.configure(plan=["carbon", "opus"], changes=["neon", "opus"])
        for bad_args, expected_msg in (
            (["review-changes", "diff-fable", "--fable"], "--fable は review-plan でのみ指定できます"),
            (["review-architecture", "arch-fable", "--fable"], "--fable は review-plan でのみ指定できます"),
            (["review-plan", "both-flags", "--fable", "--team", "carbon"], "--fable と --team は同時に指定できません"),
            (["review-plan", "fable-follow", "--fable", "--followup", str(replaced)], "--fable と --followup は同時に指定できません"),
            (["review-plan", "fable-empty-follow", "--fable", "--followup", ""], "--fable と --followup は同時に指定できません"),
            (["review-plan", "exclusive-pair", "--team", "carbon", "--team", "opus", "--team", "fable"], "opus と fable は同時に指定できません"),
            (["review-changes", "diff-team-fable", "--team", "neon", "--team", "fable"], "許可された候補と一致しません"),
            (["review-architecture", "arch-team-fable", "--team", "hydrogen", "--team", "fable"], "許可された候補と一致しません"),
            (["review-architecture", "arch-team-neon", "--team", "neon"], "許可された候補と一致しません"),
            (["review-architecture", "arch-team-opus", "--team", "opus"], "許可された候補と一致しません"),
        ):
            res = run(sys.executable, "-I", "-S", "-B", self.runner, "new-run", "--product", "antigravity",
                      *bad_args, cwd=self.project, env=self.env, check=False)
            self.assertEqual(res.returncode, 2, f"expected failure for {bad_args}")
            self.assertIn(expected_msg, res.stderr)

        # 6. exec review-plan --fable --prepare-only も同様に opus→fable 置換される
        req_file = self.base / "req-fable.md"
        des_file = self.base / "des-fable.md"
        req_file.write_text("R1: 確認\n", encoding="utf-8")
        des_file.write_text("設計案\n", encoding="utf-8")
        exec_res = run(
            sys.executable, "-I", "-S", "-B", self.runner, "exec", "--product", "antigravity",
            "review-plan", "exec-fable", "--fable",
            "--requirements-file", req_file, "--design-file", des_file,
            "--cd", self.project, "--prepare-only", cwd=self.project, env=self.env,
        )
        exec_dir = Path(next(line.split("実行フォルダ: ", 1)[1] for line in exec_res.stdout.splitlines() if line.startswith("実行フォルダ: ")))
        self.assertEqual(json.loads((exec_dir / "run.json").read_text())["reviewers"], ["carbon", "fable"])


if __name__ == "__main__":
    unittest.main()
