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

from _helpers import REPO_ROOT as SOURCE_ROOT, clean_git_env, clone_tree, init_git_repo, load_script_module, run_cmd as run, setup_review_checkout, write_executable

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
    @classmethod
    def setUpClass(cls):
        cls._tpl_temp = tempfile.TemporaryDirectory(prefix="antigravity-reviews-tpl-")
        cls._tpl_base = Path(cls._tpl_temp.name)
        cls._tpl_skills = cls._tpl_base / "skills checkout"
        setup_review_checkout(cls._tpl_skills, extra=("omni_review.py",))
        tpl_env = clean_git_env(home=cls._tpl_base / "home")
        cls._tpl_project = init_git_repo(cls._tpl_base / "sample project", env=tpl_env, initial_commit=False)
        (cls._tpl_project / "README.md").write_text("設計と実装の前提\n", encoding="utf-8")
        (cls._tpl_project / "src").mkdir()
        (cls._tpl_project / "src/app.py").write_text("value = 1\n", encoding="utf-8")
        run("git", "-C", cls._tpl_project, "add", "-A", env=tpl_env, check=True)
        run("git", "-C", cls._tpl_project, "-c", "commit.gpgSign=false", "commit", "-qm", "baseline", env=tpl_env, check=True)
        cls._tpl_head = run("git", "-C", cls._tpl_project, "rev-parse", "HEAD", env=tpl_env, check=True).stdout.strip()

    @classmethod
    def tearDownClass(cls):
        cls._tpl_temp.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="antigravity-reviews-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.skills = self.base / "skills checkout"
        clone_tree(self._tpl_skills, self.skills)
        self.runner = self.skills / "scripts/review.py"
        self.project = self.base / "sample project"
        clone_tree(self._tpl_project, self.project)
        self.head = self._tpl_head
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

    def configure(self, plan=None, changes=None):
        path = self.xdg / "agent-skills/reviews/antigravity.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({
                "version": 1,
                "plan": plan or ["neon"],
                "changes": changes or ["neon"],
            }),
            encoding="utf-8",
        )

    def git(self, *args):
        return run("git", "-C", self.project, *args)

    def write_cli(self, name, content):
        write_executable(self.fakebin / name, content)

    def new_run(self, kind, slug, *extra):
        result = run(sys.executable, "-I", "-S", "-B", self.runner, "new-run", "--product", "antigravity", kind, slug,
                     *extra, cwd=self.project, env=self.env)
        return Path(result.stdout.strip())

    def prepare_plan(self, slug):
        run_dir = self.new_run("review-implementation-approach", slug)
        (run_dir / "requirements.md").write_text("R1: 固定 roster を確認する\n", encoding="utf-8")
        (run_dir / "design.md").write_text("同じ入力を使う。\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", run_dir,
            "--cd", self.project, env=self.env)
        return run_dir

    def prepare_candidate(self, kind="review-code-changes", slug="candidate"):
        run_dir = self.new_run(kind, slug)
        if kind == "review-code-changes":
            (run_dir / "requirements.md").write_text("R1: 変更後も既存契約を保つ\n", encoding="utf-8")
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
        plan = self.new_run("review-implementation-approach", "default-plan")
        diff = self.new_run("review-code-changes", "default-diff")
        self.assertEqual(json.loads((plan / "run.json").read_text())["reviewers"], ["neon"])
        self.assertEqual(json.loads((diff / "run.json").read_text())["reviewers"], ["neon"])

        # new-run --team で 1 名に固定した実行は完了までその 1 名を保ち、followup は root に固定される
        self.configure(plan=["neon", "opus", "astra"])
        first = self.new_run("review-implementation-approach", "one-reviewer", "--team", "neon")
        (first / "requirements.md").write_text("R1: 固定 roster を確認する\n", encoding="utf-8")
        (first / "design.md").write_text("同じ入力を使う。\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", first,
            "--cd", self.project, env=self.env)
        self.env["FAKE_AGY_MODELS"] = "gemini-4-neon-high"
        run(sys.executable, "-I", "-S", "-B", self.runner, "run", first, "--only", "neon",
            "--effort", "high", cwd=self.project, env=self.env)
        status = json.loads((first / "status.json").read_text())
        self.assertEqual(status["status"], "completed")
        self.assertEqual(status["reviewers"], ["neon"])
        self.assertEqual([row["reviewer"] for row in status["results"]], ["neon"])
        self.assertEqual(json.loads((first / "run.json").read_text())["reviewers"], ["neon"])

        followup = self.new_run("review-implementation-approach", "followup", "--followup", first)
        self.assertEqual(json.loads((followup / "run.json").read_text())["reviewers"], ["root"])
        rejected_followup = run(
            sys.executable, "-I", "-S", "-B", self.runner, "new-run", "--product", "antigravity",
            "review-implementation-approach", "followup-explicit", "--followup", first, "--team", "neon",
            cwd=self.project, env=self.env, check=False,
        )
        self.assertEqual(rejected_followup.returncode, 2)
        self.assertIn("root", rejected_followup.stderr)

        # 3 名で準備した通常実行は run --only で部分実行しても roster を縮小しない
        three = self.prepare_plan("three-reviewers")
        self.env["FAKE_AGY_MODELS"] = "gemini-4-neon-medium\ngemini-4-neon-high"
        partial = run(sys.executable, "-I", "-S", "-B", self.runner, "run", three, "--only", "neon",
                      "--effort", "high", cwd=self.project, env=self.env, check=False)
        self.assertEqual(partial.returncode, 1)
        partial_status = json.loads((three / "status.json").read_text())
        self.assertEqual(partial_status["status"], "incomplete")
        self.assertEqual(partial_status["reviewers"], ["neon", "opus", "astra"])
        self.assertEqual(json.loads((three / "run.json").read_text())["reviewers"], ["neon", "opus", "astra"])

    def test_workflow_team_is_not_shrunk_by_initial_only(self):
        self.configure(changes=["neon", "opus", "astra"])
        run_dir = self.new_run("review-code-changes", "workflow-roster")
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
        self.assertEqual(status["reviewers"], ["neon", "opus", "astra"])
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
        folder = self.new_run("review-code-changes", "same-size")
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
        folder = self.new_run("review-code-changes", "historical")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", folder,
            "--cd", self.project, "--commit", "HEAD^", "--reference", "lib/base.py", env=self.env)
        prompt = (folder / "prompt.md").read_text()
        self.assertIn("reference/lib/base.py", prompt)
        self.assertIn("project-instructions/lib/AGENTS.md", prompt)

    def test_whole_candidate_with_rename_and_large_patch(self):
        self.git("mv", "src/app.py", "src/renamed.py")
        (self.project / "src/AGENTS.md").write_text("Nested layout rule.\n")
        (self.project / "src/large.txt").write_text("large candidate line\n" * 30000)
        run_dir = self.new_run("review-code-changes", "whole")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", run_dir,
            "--cd", self.project, "--uncommitted", env=self.env)
        record = json.loads((run_dir / "run.json").read_text())
        self.assertEqual(record["diff"]["base"], self.head)
        self.assertEqual(set(record["candidate_files"]),
                         {"src/app.py", "src/renamed.py", "src/AGENTS.md", "src/large.txt"})
        prompt = (run_dir / "prompt.md").read_text()
        self.assertIn("materials/project-instructions/src/AGENTS.md", prompt)
        # 512 KB 超の通常テキストも materials/source/ に含まれ、prompt.md 自体は軽量に保たれる
        large_material = run_dir / "materials/source/src/large.txt"
        self.assertTrue(large_material.is_file())
        self.assertGreater(large_material.stat().st_size, 512_000)
        self.assertFalse((run_dir / "materials/repo").exists())
        self.assertLess(len(prompt.encode("utf-8")), 16_000)
        # prompt.md が 1 行の巨大 JSON 文字列ではなく複数行 Markdown で出力されること
        self.assertIn("<review-metadata>", prompt)
        self.assertLess(max(len(line) for line in prompt.splitlines()), 1000)

    def test_malformed_provider_results_leave_other_reviewers_intact(self):
        self.configure(plan=["neon", "opus", "astra"])
        folder = self.new_run("review-implementation-approach", "null-answers", "--root-model", "gemini-4-carbon-high")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", folder,
            "--cd", self.project, env=self.env)
        self.write_cli("agy", AGY_STUB.replace('"init":{"model":model,"cwd":os.getcwd(),"tools":[]}', '"init":None'))
        self.write_cli("claude", CLAUDE_STUB.replace('"result":"Opus review completed"', '"result":None'))
        result = run(sys.executable, "-I", "-S", "-B", self.runner, "run", folder,
                     "--effort", "high", env={**self.env, "FAKE_AGY_MODELS": "gemini-4-neon-xhigh"},
                     check=False)
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(Path(result.stdout.split("結果: ")[-1].strip()).read_text())
        self.assertEqual([r["status"] for r in report["results"]], ["failed", "failed", "completed"])

    def test_plan_review_uses_same_input_and_aggregates_exact_models(self):
        self.configure(plan=["neon", "opus", "astra"])
        run_dir = self.new_run("review-implementation-approach", "design", "--root-model", "gemini-4-carbon-high")
        saved_cfg = json.loads((self.xdg / "agent-skills/reviews/antigravity.json").read_text(encoding="utf-8"))
        self.assertEqual(saved_cfg["plan"], ["neon", "opus", "astra"])
        (run_dir / "requirements.md").write_text("R1: 読み取り専用\n", encoding="utf-8")
        (run_dir / "design.md").write_text("レビュー資料のみに判断を限定する。\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", run_dir,
            "--cd", self.project, "--reference", "src/app.py", cwd=self.project, env=self.env)
        self.env["FAKE_AGY_MODELS"] = "gemini-4-neon-low\ngemini-4-neon-medium\ngemini-4-neon-high\ngemini-4-neon-xhigh\n"
        self.env["FAKE_AGY_FAIL_FIRST"] = "gemini-4-neon-xhigh"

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
        self.assertEqual(initial["reviewers"], ["neon", "opus", "astra"])
        self.assertEqual(final_status["results"][0]["model"], "gemini-4-neon-medium")
        self.assertEqual(final_status["results"][0]["root_family"], "gemini-carbon")
        self.assertEqual(final_status["results"][0]["effort_tier"], "T2")
        self.assertEqual(final_status["results"][0]["effective_effort"], "medium")
        self.assertEqual(final_status["results"][1]["model"], "claude-opus-5-6")
        self.assertEqual(final_status["results"][1]["root_family"], "gemini-carbon")
        self.assertEqual(final_status["results"][1]["effort_tier"], "T5")
        self.assertEqual(final_status["results"][1]["effective_effort"], "max")
        self.assertEqual(final_status["results"][2]["root_family"], "gemini-carbon")
        self.assertEqual(final_status["results"][2]["effort_tier"], "T5")
        self.assertEqual(final_status["results"][2]["effective_effort"], "max")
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
        self.assertEqual(by_provider["claude"]["args"][by_provider["claude"]["args"].index("--model") + 1], "claude-opus-5-6")
        # 全同梱（all_inlined=True）のため Claude CLI は --tools ""、全プロバイダ空 workspace で起動する
        self.assertEqual(by_provider["claude"]["args"][by_provider["claude"]["args"].index("--tools") + 1], "")
        self.assertEqual(by_provider["claude"]["args"][by_provider["claude"]["args"].index("--effort") + 1], "max")
        self.assertNotIn("--bare", by_provider["claude"]["args"])
        self.assertIn('{"mcpServers":{}}', by_provider["claude"]["args"])
        self.assertIn("--sandbox", by_provider["codex"]["args"])
        self.assertIn("read-only", by_provider["codex"]["args"])
        self.assertIn("model_context_window=1000000", by_provider["codex"]["args"])
        self.assertIn("model_auto_compact_token_limit=900000", by_provider["codex"]["args"])
        self.assertTrue(any('model_reasoning_effort="max"' == entry for entry in by_provider["codex"]["args"]))
        for provider_name in ("agy", "claude", "codex"):
            self.assertEqual(by_provider[provider_name]["workspace_files"], [])
        self.assertIn("一切のツール呼び出し", agy_content)

        # 非インライン（all_inlined=False）時は Claude が Read,Grep,Glob で起動し、全3プロバイダに materials/ が複製される
        noinline_dir = self.new_run("review-implementation-approach", "design-noinline", "--root-model", "gemini-4-carbon-high")
        (noinline_dir / "requirements.md").write_text("R1: 非インライン確認\n", encoding="utf-8")
        (noinline_dir / "design.md").write_text("非インラインの設計案。\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", noinline_dir,
            "--cd", self.project, "--reference", "src/app.py", "--no-inline", cwd=self.project, env=self.env)
        for old_cap in self.capture.glob("*.json"):
            old_cap.unlink()
        self.env.pop("FAKE_AGY_FAIL_FIRST", None)
        run(sys.executable, "-I", "-S", "-B", self.runner, "run", noinline_dir,
            "--effort", "high", cwd=self.project, env=self.env)
        ni_by_provider = {entry["provider"]: entry for entry in self.fake_capture()}
        self.assertEqual(ni_by_provider["claude"]["args"][ni_by_provider["claude"]["args"].index("--tools") + 1], "Read,Grep,Glob")
        for provider_name in ("agy", "claude", "codex"):
            self.assertIn("materials/design.md", ni_by_provider[provider_name]["workspace_files"])
            self.assertIn("materials/reference/src/app.py", ni_by_provider[provider_name]["workspace_files"])

    def test_implementation_record_matches_candidate_and_never_falls_back(self):
        self.configure(changes=["neon", "opus", "astra"])
        run_dir, info, tree = self.prepare_candidate()
        self.env["FAKE_AGY_MODELS"] = "gemini-4-hydrogen-high\n"
        result = run(sys.executable, "-I", "-S", "-B", self.runner, "run", run_dir,
                     "--effort", "medium", cwd=self.project, env=self.env, check=False)
        self.assertEqual(result.returncode, 1)
        status_file = Path(result.stdout.split("結果: ")[-1].strip())
        status = json.loads(status_file.read_text(encoding="utf-8"))
        self.assertEqual(status["status"], "incomplete")
        self.assertEqual(status["reviewers"], ["neon", "opus", "astra"])
        self.assertEqual(status["source_repository"], str(self.project.resolve()))
        self.assertEqual(status["source_head"], self.head)
        self.assertIsNone(status["target_commit"])
        self.assertEqual(status["candidate_tree"], tree)
        self.assertEqual(set(status["candidate_files"]), {"src/app.py", "src/new.py"})
        neon = next(item for item in status["results"] if item["reviewer"] == "neon")
        opus = next(item for item in status["results"] if item["reviewer"] == "opus")
        astra = next(item for item in status["results"] if item["reviewer"] == "astra")
        self.assertEqual(neon["status"], "unavailable")
        self.assertEqual(neon["model"], "gemini-4-neon-medium")
        self.assertEqual(neon["root_family"], "gemini")
        self.assertEqual(neon["effort_tier"], "T2")
        self.assertIn("gemini-4-neon-medium", neon["reason"])
        self.assertEqual(opus["provider"], "claude")
        self.assertEqual(opus["status"], "completed")
        self.assertEqual(opus["root_family"], "gemini")
        self.assertEqual(opus["effort_tier"], "T2")
        self.assertEqual(opus["effective_effort"], "medium")
        self.assertEqual(astra["status"], "completed")
        self.assertEqual(astra["model"], "gpt-6.3-astra")
        self.assertEqual(info["candidate_tree"], tree)
        prompt = (run_dir / "prompt.md").read_text(encoding="utf-8")
        self.assertNotIn("materials/repo-files.txt", prompt)
        self.assertIn("value = 2", (run_dir / "materials/source/src/app.py").read_text(encoding="utf-8"))
        self.assertIn("print('new')", (run_dir / "materials/source/src/new.py").read_text(encoding="utf-8"))
        self.assertFalse((run_dir / "materials/repo").exists())

    def test_effort_alignment_clamps_neon_and_uses_claude_cli_for_opus(self):
        self.configure(plan=["neon", "opus", "astra"], changes=["neon", "opus", "astra"])
        self.env["FAKE_AGY_MODELS"] = (
            "gemini-4-neon-low\ngemini-4-neon-medium\ngemini-4-neon-high\ngemini-4-neon-xhigh\n"
        )
        plan_dir = self.new_run("review-implementation-approach", "effort-plan", "--team", "neon", "--team", "opus", "--team", "astra")
        (plan_dir / "requirements.md").write_text("R1: 固定 roster を確認する\n", encoding="utf-8")
        (plan_dir / "design.md").write_text("同じ入力を使う。\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", plan_dir,
            "--cd", self.project, env=self.env)
        missing = run(sys.executable, "-I", "-S", "-B", self.runner, "run", plan_dir, "--only", "neon",
                      cwd=self.project, env=self.env, check=False)
        self.assertEqual(missing.returncode, 2)
        self.assertIn("--effort", missing.stderr)

        plan_out = run(sys.executable, "-I", "-S", "-B", self.runner, "run", plan_dir,
                       "--effort", "xhigh", cwd=self.project, env=self.env)
        self.assertIn("effort=xhigh", plan_out.stdout)
        plan_status = {r["reviewer"]: r for r in json.loads((plan_dir / "status.json").read_text())["results"]}
        self.assertEqual(plan_status["neon"]["model"], "gemini-4-neon-xhigh")
        self.assertEqual(plan_status["neon"]["requested_effort"], "xhigh")
        self.assertEqual(plan_status["neon"]["effective_effort"], "xhigh")
        self.assertEqual(plan_status["opus"]["provider"], "claude")
        self.assertEqual(plan_status["opus"]["model"], "claude-opus-5-6")
        self.assertEqual(plan_status["opus"]["effective_effort"], "xhigh")
        self.assertEqual(plan_status["astra"]["effective_effort"], "xhigh")

        diff_dir, _, _ = self.prepare_candidate(slug="effort-diff")
        diff_out = run(sys.executable, "-I", "-S", "-B", self.runner, "run", diff_dir,
                       "--effort", "max", cwd=self.project, env=self.env)
        self.assertIn("effort=max→xhigh", diff_out.stdout)
        diff_status = {r["reviewer"]: r for r in json.loads((diff_dir / "status.json").read_text())["results"]}
        self.assertEqual(diff_status["neon"]["model"], "gemini-4-neon-xhigh")
        self.assertEqual(diff_status["neon"]["effective_effort"], "xhigh")
        self.assertEqual(diff_status["opus"]["provider"], "claude")
        self.assertEqual(diff_status["opus"]["model"], "claude-opus-5-6")
        self.assertEqual(diff_status["opus"]["effective_effort"], "max")
        self.assertEqual(diff_status["astra"]["model"], "gpt-6.3-astra")
        self.assertEqual(diff_status["astra"]["effective_effort"], "max")

    def test_approved_candidate_tree_mismatch_is_rejected(self):
        run_dir = self.new_run("review-code-changes", "mismatch")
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
        run_dir = self.new_run("review-implementation-approach", "opus-failure", "--team", "opus")
        (run_dir / "requirements.md").write_text("R1: 依頼\n", encoding="utf-8")
        (run_dir / "design.md").write_text("設計\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", run_dir,
            "--cd", self.project, cwd=self.project, env=self.env)
        self.env["FAKE_CLAUDE_STDERR"] = "Invalid MCP configuration: mcpServers expected record"
        result = run(sys.executable, "-I", "-S", "-B", self.runner, "run", run_dir, "--only", "opus",
                     "--effort", "high", cwd=self.project, env=self.env, check=False)
        self.assertEqual(result.returncode, 1)
        status = json.loads(Path(result.stdout.split("結果: ")[-1].strip()).read_text(encoding="utf-8"))
        opus = next(item for item in status["results"] if item["reviewer"] == "opus")
        self.assertEqual(opus["status"], "failed")
        self.assertIn("Invalid MCP configuration", opus["reason"])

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
        run_dir = self.new_run("review-code-changes", "glob-and-staged")
        (run_dir / "requirements.md").write_text("R1: glob パスと staged 差分を保持\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", run_dir,
            "--cd", self.project, "--uncommitted", env=self.env)
        prompt = (run_dir / "prompt.md").read_text(encoding="utf-8")
        self.assertTrue((run_dir / "materials/source/src/app/users/[id]/page.tsx").is_file())
        self.assertFalse((run_dir / "materials/repo").exists())
        self.assertIn("materials/project-instructions/src/app/users/[id]/AGENTS.md", prompt)
        self.assertIn("materials/staged-diff.patch", prompt)
        self.assertIn("Dynamic route rule.", (run_dir / "materials/project-instructions/src/app/users/[id]/AGENTS.md").read_text(encoding="utf-8"))
        self.assertIn("+value = 2", (run_dir / "materials/staged-diff.patch").read_text(encoding="utf-8"))
        self.assertIn("+value = 3", (run_dir / "materials/diff.patch").read_text(encoding="utf-8"))

        # 3. 再レビューの目安（1 回）超過時の注記・fixes.md 未記入（CRLF 含む）拒否・無変更 followup 拒否
        followup1 = self.new_run("review-code-changes", "glob-r1", "--followup", run_dir)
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
                       "review-code-changes", "glob-r2", "--followup", followup1,
                       cwd=self.project, env=self.env, check=False)
        self.assertEqual(too_deep.returncode, 0, too_deep.stderr)
        self.assertIn("目安", too_deep.stderr)

        # 4. 初回コミット前（unborn HEAD）のリポジトリでも review-implementation-approach が準備できる
        unborn = self.base / "unborn-repo"
        unborn.mkdir()
        run("git", "-C", unborn, "init", "-q")
        (unborn / "AGENTS.md").write_text("Unborn repo rule.\n", encoding="utf-8")
        plan_dir = self.new_run("review-implementation-approach", "unborn-plan")
        (plan_dir / "requirements.md").write_text("R1: 初期設計\n", encoding="utf-8")
        (plan_dir / "design.md").write_text("設計案\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", plan_dir,
            "--cd", unborn, env=self.env)
        self.assertIn("Unborn repo rule.", (plan_dir / "materials/project-instructions/AGENTS.md").read_text(encoding="utf-8"))

        # 5. review-implementation-approach の followup で design.md に差分がなければ拒否される
        plan_r1 = self.new_run("review-implementation-approach", "unborn-plan-r1", "--followup", plan_dir)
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
            with mock.patch.dict(os.environ, self.env, clear=False):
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
        with mock.patch.dict(os.environ, self.env, clear=False):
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
        with mock.patch.dict(os.environ, self.env, clear=False):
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
        with mock.patch.dict(os.environ, self.env, clear=False):
            ok, reason = providers.invoke_agy(str(stub_quote), "gemini-4-carbon-high", "review body", mat_dir.parent, attempt_q, materials_dir=mat_dir)
        self.assertTrue(ok, reason)

    def test_oversized_prompt_fails_before_launch_for_agy_and_codex_and_tampered_materials_are_rejected(self):
        # 1. agy / codex とも上限超過の prompt.md では CLI を起動せず failed / incomplete にする
        self.configure(plan=["neon", "astra"])
        self.env["FAKE_AGY_MODELS"] = "gemini-4-neon-xhigh"
        oversize = self.new_run("review-implementation-approach", "oversize-run", "--root-model", "gemini-4-carbon-high")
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
        self.assertEqual(by_name["neon"]["status"], "skipped_oversized")
        self.assertIn("入力上限", by_name["neon"]["reason"])
        self.assertEqual(by_name["astra"]["status"], "skipped_oversized")
        self.assertIn("入力上限", by_name["astra"]["reason"])
        self.assertEqual(self.fake_capture(), [])

        # 2. 全員を exclude しても実回答 0 件なら incomplete のまま（品質ゲート形骸化防止）
        run(sys.executable, "-I", "-S", "-B", self.runner, "exclude", oversize, "neon",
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
        too_big_prep = self.new_run("review-code-changes", "prepare-oversize", "--team", "neon")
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
                "print(json.dumps({'type': 'turn.completed', 'model': 'gpt-6.3-astra'}))\n",
                encoding="utf-8",
            )
            stub.chmod(0o755)
            ws = self.base / f"codex-ws-{label}"
            ws.mkdir()
            att = self.base / f"codex-att-{label}"
            att.mkdir()
            ok, reason = providers.invoke_codex(str(stub), "gpt-6.3-astra", "high", "p", ws, att, allow_read=allow_read)
            self.assertEqual(ok, expect_ok, reason)

        # agy: materials_dir=None 時は静的ヘッダ、materials_dir 指定時は通常ヘッダ
        static_payload = json.loads(providers.agy_request_payload("body", allow_read=False).decode("utf-8"))
        self.assertIn("一切のツール呼び出し", static_payload["message"]["content"])
        static_all_inlined = json.loads(providers.agy_request_payload("body", allow_read=True, materials_dir=None).decode("utf-8"))
        self.assertIn("一切のツール呼び出し", static_all_inlined["message"]["content"])
        read_payload = json.loads(providers.agy_request_payload("body", allow_read=True, materials_dir=self.base / "materials").decode("utf-8"))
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
        with mock.patch.dict(os.environ, self.env, clear=False):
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
        with mock.patch.dict(os.environ, self.env, clear=False):
            ok, reason = providers.invoke_agy(str(dict_deny_stub), "gemini-4-carbon-high", "p", ws_sp, att_dd, materials_dir=ws_sp / "materials")
        self.assertFalse(ok)
        self.assertIn("denied_actions", reason)

        # claude: permission_denials 非空なら failed
        claude_deny_stub = self.base / "claude-perm-deny"
        claude_deny_stub.write_text(
            f"#!{sys.executable}\nimport json\n"
            "print(json.dumps({'subtype': 'success', 'is_error': False, 'result': 'ok', 'modelUsage': {'claude-opus-5-6': {}}, 'permission_denials': [{'tool_name': 'Read'}]}))\n",
            encoding="utf-8",
        )
        claude_deny_stub.chmod(0o755)
        att_cd = self.base / "claude-att-cd"
        att_cd.mkdir()
        ok, reason = providers.invoke_claude(str(claude_deny_stub), "claude-opus-5-6", "high", "p", ws_sp, att_cd, allow_read=True)
        self.assertFalse(ok)
        self.assertIn("permission_denials", reason)

    def test_relative_effort_timeouts_and_antigravity_root_followup_record(self):
        providers = self._load_providers("rp_relative_test")

        all_agy = {
            "gemini-4-neon-low", "gemini-4-neon-medium", "gemini-4-neon-high", "gemini-4-neon-xhigh",
        }
        # 1) Codex/Claude 1 対 1 入力ティアに対する Neon 出力
        neon_expected = {
            "low": ("T1", "low"), "medium": ("T2", "medium"), "high": ("T3", "high"),
            "xhigh": ("T4", "xhigh"), "max": ("T5", "xhigh"), "ultra": ("T6", "xhigh"),
        }
        for req, (exp_tier, exp_effort) in neon_expected.items():
            planned = providers.plan_reviewer_target("neon", "codex", req)
            self.assertEqual(planned.root_family, "codex")
            self.assertEqual(planned.effort_tier, exp_tier)
            applied = providers.apply_agy_catalog("neon", planned.target, all_agy)
            self.assertEqual(applied, providers.EffortTarget(f"gemini-4-neon-{exp_effort}", exp_effort))

        # 2) 内部ティアごとの一律タイムアウトと --timeout 上書きが全外部 CLI（agy/claude/codex）へ渡される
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
                # Codex(high) → T3 / Neon(high) なので timeout=900s
                res_neon = providers.invoke(
                    "neon", "check", "high", out_dir, all_agy, "", product="codex",
                )
                self.assertEqual(res_neon["status"], "completed")
                self.assertEqual(res_neon["effective_effort"], "high")
                self.assertEqual(res_neon["root_family"], "codex")
                self.assertEqual(res_neon["effort_tier"], "T3")
                self.assertNotIn("gemini_root", res_neon)
                self.assertEqual(res_neon["timeout_seconds"], 900)
                # Codex(xhigh) → T4 / Neon(xhigh) なので timeout=1200s
                res_neon_xhigh = providers.invoke(
                    "neon", "check", "xhigh", out_dir, all_agy, "", product="codex",
                )
                self.assertEqual(res_neon_xhigh["status"], "completed")
                self.assertEqual(res_neon_xhigh["effective_effort"], "xhigh")
                self.assertEqual(res_neon_xhigh["effort_tier"], "T4")
                self.assertEqual(res_neon_xhigh["timeout_seconds"], 1200)
                # Antigravity(Neon Root, high) → T3 / Neon(high) なので timeout=900s
                res_ag_gemini = providers.invoke(
                    "neon", "check", "high", out_dir, all_agy, "", product="antigravity",
                    root_model="gemini-4-neon-high",
                )
                self.assertEqual(res_ag_gemini["effective_effort"], "high")
                self.assertEqual(res_ag_gemini["root_family"], "gemini")
                self.assertEqual(res_ag_gemini["effort_tier"], "T3")
                self.assertEqual(res_ag_gemini["root_model"], "gemini-4-neon-high")
                self.assertEqual(res_ag_gemini["timeout_seconds"], 900)
                # Antigravity(Carbon Root, high) → T5 / Neon(xhigh) なので timeout=1800s
                res_ag_carbon = providers.invoke(
                    "neon", "check", "high", out_dir, all_agy, "", product="antigravity",
                    root_model="gemini-4-carbon-high",
                )
                self.assertEqual(res_ag_carbon["effective_effort"], "xhigh")
                self.assertEqual(res_ag_carbon["root_family"], "gemini-carbon")
                self.assertEqual(res_ag_carbon["effort_tier"], "T5")
                self.assertEqual(res_ag_carbon["root_model"], "gemini-4-carbon-high")
                self.assertEqual(res_ag_carbon["timeout_seconds"], 1800)
                # Antigravity(Opus Root, high) → T3 / Neon(high) なので timeout=900s
                res_ag_opus = providers.invoke(
                    "neon", "check", "high", out_dir, all_agy, "", product="antigravity",
                    root_model="claude-opus-5-6",
                )
                self.assertEqual(res_ag_opus["effective_effort"], "high")
                self.assertEqual(res_ag_opus["root_family"], "claude")
                self.assertEqual(res_ag_opus["effort_tier"], "T3")
                self.assertEqual(res_ag_opus["timeout_seconds"], 900)
                # Antigravity(Gemini Root, medium/high) → T2=600s / T3=900s
                res_gemini_med_opus = providers.invoke("opus", "check", "medium", out_dir, set(), "", product="antigravity")
                self.assertEqual(res_gemini_med_opus["effective_effort"], "medium")
                self.assertEqual(res_gemini_med_opus["effort_tier"], "T2")
                self.assertEqual(res_gemini_med_opus["timeout_seconds"], 600)
                res_gemini_high_astra = providers.invoke("astra", "check", "high", out_dir, set(), "", product="antigravity")
                self.assertEqual(res_gemini_high_astra["effective_effort"], "high")
                self.assertEqual(res_gemini_high_astra["effort_tier"], "T3")
                self.assertEqual(res_gemini_high_astra["timeout_seconds"], 900)
                # Antigravity(Gemini Root, low -> T1=300s / Carbon Root, low -> T2=600s / ultra -> T6=1800s)、Codex(low -> T1=300s)、Codex CLI (max -> T5=1800s)、--timeout 上書き
                res_claude_low = providers.invoke("opus", "check", "low", out_dir, set(), "", product="antigravity")
                self.assertEqual(res_claude_low["status"], "completed")
                self.assertEqual(res_claude_low["effort_tier"], "T1")
                self.assertEqual(res_claude_low["effective_effort"], "low")
                self.assertEqual(res_claude_low["timeout_seconds"], 300)
                res_carbon_low_neon = providers.invoke(
                    "neon", "check", "low", out_dir, all_agy, "", product="antigravity",
                    root_model="gemini-4-carbon-low",
                )
                self.assertEqual(res_carbon_low_neon["status"], "completed")
                self.assertEqual(res_carbon_low_neon["root_family"], "gemini-carbon")
                self.assertEqual(res_carbon_low_neon["effort_tier"], "T2")
                self.assertEqual(res_carbon_low_neon["effective_effort"], "medium")
                self.assertEqual(res_carbon_low_neon["timeout_seconds"], 600)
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
                    "neon", "check", "low", out_dir, all_agy, "", product="codex", timeout=45,
                )
                self.assertEqual(res_override["status"], "completed")
                self.assertEqual(res_override["timeout_seconds"], 45)
        self.assertEqual(captured_timeouts, [900, 1200, 900, 1800, 900, 600, 900, 300, 600, 300, 1800, 1800, 45])

        # review.py run --timeout の正常値・不正値と --root-model 伝播を CLI 経由で確認
        cli_run = self.new_run("review-implementation-approach", "cli-timeout", "--team", "neon")
        (cli_run / "requirements.md").write_text("R1: CLI 引数確認\n", encoding="utf-8")
        (cli_run / "design.md").write_text("設計\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", cli_run, "--cd", self.project, env=self.env)
        bad_timeout = run(
            sys.executable, "-I", "-S", "-B", self.runner, "run", cli_run,
            "--effort", "high", "--timeout", "0", cwd=self.project, env=self.env, check=False,
        )
        self.assertEqual(bad_timeout.returncode, 2)
        self.env["FAKE_AGY_MODELS"] = "gemini-4-neon-low\ngemini-4-neon-medium\ngemini-4-neon-high\ngemini-4-neon-xhigh"
        run(
            sys.executable, "-I", "-S", "-B", self.runner, "run", cli_run,
            "--effort", "high", "--root-model", "claude-opus-5-6", "--timeout", "123",
            cwd=self.project, env=self.env,
        )
        cli_status = json.loads((cli_run / "status.json").read_text())
        self.assertEqual(cli_status["results"][0]["effective_effort"], "high")
        self.assertEqual(cli_status["results"][0]["timeout_seconds"], 123)
        self.assertEqual(cli_status["results"][0]["root_family"], "claude")
        self.assertEqual(cli_status["results"][0]["effort_tier"], "T3")
        self.assertNotIn("gemini_root", cli_status["results"][0])
        self.assertEqual(cli_status["results"][0]["root_model"], "claude-opus-5-6")

        # 4) Antigravity の --followup は既定で root（ネイティブサブエージェント）になり record で完了する
        self.configure(plan=["neon", "opus", "astra"])
        first = self.prepare_plan("ag-root-followup-1")
        followup = self.new_run("review-implementation-approach", "ag-root-followup-r1", "--followup", first)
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
        self.assertEqual(status["results"][0]["effort_tier"], "T3")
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
        self.assertEqual(set(output_table.keys()), {"neon", "opus", "astra"})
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

        # 4. Neon の出力セルはすべて AGY_KNOWN_MODELS に含まれ、既知モデル順位と整合
        for agy_reviewer in ("neon",):
            known = providers.AGY_KNOWN_MODELS[agy_reviewer]
            self.assertEqual(len({item.model for item in known}), len(known), agy_reviewer)
            known_effort_indices = [efforts.index(item.effort) for item in known]
            self.assertEqual(known_effort_indices, sorted(known_effort_indices), agy_reviewer)
            ranks = [known.index(output_table[agy_reviewer][tier]) for tier in tiers]
            self.assertEqual(ranks, sorted(ranks), agy_reviewer)

        # 5. 同系統恒等・クランプテスト（全系統で同モデル担当の下限〜上限範囲内で恒等）
        for family, reviewer, floor, cap in (
            ("claude", "opus", "low", "max"),
            ("codex", "astra", "low", "ultra"),
            ("gemini", "neon", "low", "xhigh"),
        ):
            floor_idx = efforts.index(floor)
            cap_idx = efforts.index(cap)
            for req in efforts:
                tier = input_table[family][req]
                expected = efforts[max(floor_idx, min(efforts.index(req), cap_idx))]
                self.assertEqual(output_table[reviewer][tier].effort, expected, (family, reviewer, req))

        # 6. ネイティブ担当定義照合テスト（dist/ の opus/astra レビュアー定義と全ティア一致）
        claude_native_models = {}
        for reviewer in ("opus",):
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
        self.assertFalse((SOURCE_ROOT / "dist/claude-code/agents/fable-reviewer.md").exists())

        codex_native_models = {}
        for reviewer in ("astra",):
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
        self.assertFalse((SOURCE_ROOT / "dist/codex/agents/sol-reviewer.toml").exists())

        # 7. REVIEWER_SPECS のキー集合・固定 base_model・Neon プレフィックスの整合
        specs = providers.REVIEWER_SPECS
        self.assertEqual(set(specs), set(output_table) | {providers.FOLLOWUP_NATIVE_REVIEWER})
        self.assertEqual(specs["opus"].base_model, claude_native_models["opus"])
        self.assertEqual(specs["astra"].base_model, codex_native_models["astra"])
        for agy_reviewer in ("neon",):
            for item in providers.AGY_KNOWN_MODELS[agy_reviewer]:
                self.assertTrue(item.model.startswith(specs[agy_reviewer].base_model + "-"), item.model)

    def test_effort_mapping_full_matrix_and_resolve_requested_effort(self):
        providers = self._load_providers()

        # 1. 製品 × Root 系統 × 6 入力 × 担当の全組み合わせ期待値固定
        tier_outputs = {
            "T1": {"neon": ("gemini-4-neon-low", "low"), "opus": ("claude-opus-5-6", "low"), "astra": ("gpt-6.3-astra", "low")},
            "T2": {"neon": ("gemini-4-neon-medium", "medium"), "opus": ("claude-opus-5-6", "medium"), "astra": ("gpt-6.3-astra", "medium")},
            "T3": {"neon": ("gemini-4-neon-high", "high"), "opus": ("claude-opus-5-6", "high"), "astra": ("gpt-6.3-astra", "high")},
            "T4": {"neon": ("gemini-4-neon-xhigh", "xhigh"), "opus": ("claude-opus-5-6", "xhigh"), "astra": ("gpt-6.3-astra", "xhigh")},
            "T5": {"neon": ("gemini-4-neon-xhigh", "xhigh"), "opus": ("claude-opus-5-6", "max"), "astra": ("gpt-6.3-astra", "max")},
            "T6": {"neon": ("gemini-4-neon-xhigh", "xhigh"), "opus": ("claude-opus-5-6", "max"), "astra": ("gpt-6.3-astra", "ultra")},
        }
        family_tiers = {
            "codex": {"low": "T1", "medium": "T2", "high": "T3", "xhigh": "T4", "max": "T5", "ultra": "T6"},
            "claude": {"low": "T1", "medium": "T2", "high": "T3", "xhigh": "T4", "max": "T5", "ultra": "T6"},
            "gemini": {"low": "T1", "medium": "T2", "high": "T3", "xhigh": "T4", "max": "T5", "ultra": "T6"},
            "gemini-carbon": {"low": "T2", "medium": "T3", "high": "T5", "xhigh": "T5", "max": "T5", "ultra": "T6"},
        }
        scenarios = (
            ("codex", None, "codex"),
            ("claude-code", None, "claude"),
            ("antigravity", None, "gemini"),
            ("antigravity", "gemini-4-neon-high", "gemini"),
            ("antigravity", "gemini-4-hydrogen-high", "gemini"),
            ("antigravity", "gemini-4-carbon-high", "gemini-carbon"),
            ("antigravity", "Gemini 4 Carbon (High)", "gemini-carbon"),
            ("antigravity", "claude-opus-5-6", "claude"),
            ("antigravity", "claude-sonnet-5-5", "claude"),
            ("antigravity", "claude-fable-5-2", "claude"),
            ("antigravity", "gpt-6.3-astra", "codex"),
            ("antigravity", "gpt-6.2-sol", "codex"),
            ("antigravity", "unknown-model", "codex"),
        )
        for product, root_model, expected_family in scenarios:
            for req in providers.EFFORTS:
                exp_tier = family_tiers[expected_family][req]
                by_reviewer = tier_outputs[exp_tier]
                for reviewer in ("neon", "opus", "astra"):
                    planned = providers.plan_reviewer_target(reviewer, product, req, root_model=root_model)
                    exp_model, exp_effort = by_reviewer[reviewer]
                    self.assertEqual(planned.root_family, expected_family)
                    self.assertEqual(planned.effort_tier, exp_tier)
                    self.assertEqual(planned.target, providers.EffortTarget(exp_model, exp_effort))

        # 2. resolve_root_family 全経路（優先順位・単語境界・未知文字列）
        for model_name, expected in (
            (None, "gemini"), ("", "gemini"), ("  ", "gemini"), ("root", "gemini"), (" ROOT ", "gemini"),
            ("claude-opus-5-6", "claude"), ("claude-sonnet-5-5", "claude"), ("claude-fable-5-2", "claude"), ("fable-5-2", "claude"), ("fable", "claude"),
            ("Sonnet-4", "claude"), ("haiku", "claude"),
            ("gpt-6.3-astra", "codex"), ("gpt-6.2-astra", "codex"), ("gpt-6.2-sol", "codex"), ("sol", "codex"), ("luna-mini", "codex"), ("codex", "codex"),
            ("gemini-4-carbon-high", "gemini-carbon"), ("Gemini 4 Carbon (Medium)", "gemini-carbon"),
            ("carbon", "gemini-carbon"), ("Orchestrator (Carbon)", "gemini-carbon"),
            ("gemini-4-pro", "gemini"), ("neon", "gemini"), ("hydrogen", "gemini"), ("orchestrator", "gemini"), ("gemini-4-hydrogen-high", "gemini"),
            ("gemini-console", "gemini"), ("neonatal-model", "codex"), ("hydrocarbon-model", "codex"), ("dehydrogenase-model", "codex"),
            ("Orchestrator (Claude Opus 5.6 / Gemini 4 Hydrogen)", "claude"),
            ("Orchestrator (Claude Opus 5.6 / Gemini 4 Carbon)", "claude"),
            ("Orchestrator (GPT-6 / Gemini 4 Neon)", "codex"),
            ("Orchestrator (Sol / Gemini 4 Neon)", "codex"),
            ("some-unknown-model", "codex"),
        ):
            self.assertEqual(providers.resolve_root_family("antigravity", model_name), expected, model_name)
        self.assertEqual(providers.resolve_root_family("codex", None), "codex")
        self.assertEqual(providers.resolve_root_family("codex", "gemini-4-neon"), "codex")
        self.assertEqual(providers.resolve_root_family("claude-code", None), "claude")
        self.assertEqual(providers.resolve_root_family("claude-code", "gemini-4-carbon"), "claude")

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
                "neon",
                providers.EffortTarget("gemini-4-neon-medium", "medium"),
                {"gemini-4-neon-low", "gemini-4-neon-high"},
            ),
            providers.EffortTarget("gemini-4-neon-high", "high"),
        )
        self.assertEqual(
            providers.apply_agy_catalog(
                "neon",
                providers.EffortTarget("gemini-4-neon-medium", "medium"),
                {"gemini-4-neon-low", "gemini-4-neon-xhigh"},
            ),
            providers.EffortTarget("gemini-4-neon-xhigh", "xhigh"),
        )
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
        self.assertIsNone(
            providers.apply_agy_catalog(
                "neon",
                providers.EffortTarget("gemini-4-neon-high", "high"),
                set(),
            )
        )

        # 2. probe_login_states: 表外上位モデルのみ (neon max) -> model_unavailable / 到達可能 -> logged_in / シグナル終了 -> indeterminate
        with mock.patch.dict(os.environ, {**self.env, "FAKE_AGY_MODELS": "gemini-4-neon-max"}, clear=False):
            states = providers.probe_login_states(["neon"], "antigravity")
            self.assertEqual(states["neon"], ("not_logged_in", "model_unavailable"))
        with mock.patch.dict(os.environ, {**self.env, "FAKE_AGY_MODELS": "gemini-4-neon-xhigh"}, clear=False):
            states = providers.probe_login_states(["neon"], "antigravity")
            self.assertEqual(states["neon"], ("logged_in", ""))
        sig_agy = self.fakebin / "agy-sig"
        sig_agy.write_text(f"#!{sys.executable}\nimport os, signal\nos.kill(os.getpid(), signal.SIGTERM)\n", encoding="utf-8")
        sig_agy.chmod(0o755)
        with mock.patch.object(providers, "resolve_cli", side_effect=lambda name: str(sig_agy) if name == "agy" else None):
            state, detail = providers.probe_login_states(["neon"], "antigravity")["neon"]
            self.assertEqual(state, "indeterminate")
            self.assertIn("シグナル終了", detail)

        # 3. invoke 早期失敗経路（CLI 未導入・入力上限超過・agy カタログ不在）でも model/root_family/effort_tier を初期設定し effective_effort は付けない
        out_dir = self.base / "invoke-meta"
        out_dir.mkdir()
        with mock.patch.dict(os.environ, {**self.env, "PATH": ""}, clear=False):
            no_cli = providers.invoke("neon", "check", "high", out_dir, set(), "", product="antigravity", root_model="claude-opus-5-6")
            self.assertEqual(no_cli["status"], "unavailable")
            self.assertEqual(no_cli["model"], "gemini-4-neon-high")
            self.assertEqual(no_cli["root_family"], "claude")
            self.assertEqual(no_cli["effort_tier"], "T3")
            self.assertEqual(no_cli["requested_effort"], "high")
            self.assertEqual(no_cli["root_model"], "claude-opus-5-6")
            self.assertNotIn("effective_effort", no_cli)
            self.assertNotIn("timeout_seconds", no_cli)
            self.assertNotIn("gemini_root", no_cli)

        over_limit = providers.invoke("neon", "x" * 200_000, "high", out_dir, set(), "", product="antigravity")
        self.assertEqual(over_limit["status"], "skipped_oversized")
        self.assertEqual(over_limit["model"], "gemini-4-neon-high")
        self.assertEqual(over_limit["root_family"], "gemini")
        self.assertEqual(over_limit["effort_tier"], "T3")
        self.assertNotIn("effective_effort", over_limit)
        self.assertNotIn("root_model", over_limit)

        with mock.patch.dict(os.environ, self.env, clear=False):
            # 中間欠損時は品質優先で上位モデルへ代替して完了し、fallback_reason を記録する
            upgraded_cat = providers.invoke("neon", "check", "medium", out_dir, {"gemini-4-neon-low", "gemini-4-neon-xhigh"}, "", product="antigravity")
            self.assertEqual(upgraded_cat["status"], "completed")
            self.assertEqual(upgraded_cat["model"], "gemini-4-neon-xhigh")
            self.assertIn("fallback_reason", upgraded_cat)

            # カタログ空時は unavailable
            empty_cat = providers.invoke("neon", "check", "medium", out_dir, set(), "", product="antigravity")
            self.assertEqual(empty_cat["status"], "unavailable")
            self.assertNotIn("effective_effort", empty_cat)

            # カタログ上限が xhigh 未満（low/medium のみ）のときに invoke() 経由で上限丸めが効きつつタイムアウトは内部ティア基準（T4=1200s）を維持すること
            clamped_cat = providers.invoke(
                "neon", "check", "xhigh", out_dir,
                {"gemini-4-neon-low", "gemini-4-neon-medium"}, "",
                product="antigravity",
            )
            self.assertEqual(clamped_cat["status"], "completed")
            self.assertEqual(clamped_cat["model"], "gemini-4-neon-medium")
            self.assertEqual(clamped_cat["root_family"], "gemini")
            self.assertEqual(clamped_cat["effort_tier"], "T4")
            self.assertEqual(clamped_cat["requested_effort"], "xhigh")
            self.assertEqual(clamped_cat["effective_effort"], "medium")
            self.assertEqual(clamped_cat["timeout_seconds"], 1200)

        # timeout <= 0 の早期失敗でも予定メタデータが揃うこと
        bad_timeout = providers.invoke(
            "neon", "check", "high", out_dir,
            {"gemini-4-neon-low", "gemini-4-neon-medium", "gemini-4-neon-high"},
            "", product="antigravity", timeout=0,
        )
        self.assertEqual(bad_timeout["status"], "failed")
        self.assertEqual(bad_timeout["model"], "gemini-4-neon-high")
        self.assertEqual(bad_timeout["root_family"], "gemini")
        self.assertEqual(bad_timeout["effort_tier"], "T3")
        self.assertEqual(bad_timeout["requested_effort"], "high")
        self.assertNotIn("effective_effort", bad_timeout)

        # 4. check_skills.py の print_review_diagnostics が到達可能モデル基準で対応レベル表示を行うこと
        shutil.copy2(SOURCE_ROOT / "scripts/dist_catalog.py", self.skills / "scripts/dist_catalog.py")
        shutil.copy2(SOURCE_ROOT / "scripts/check_skills.py", self.skills / "scripts/check_skills.py")
        check_skills_mod = load_script_module("check_skills_under_test", self.skills / "scripts/check_skills.py")
        self.configure(plan=["neon"], changes=["neon"])
        buf = io.StringIO()
        with redirect_stdout(buf):
            with mock.patch.dict(os.environ, {**self.env, "FAKE_AGY_MODELS": "gemini-4-neon-low\ngemini-4-neon-medium\ngemini-4-neon-high\ngemini-4-neon-xhigh"}, clear=False):
                check_skills_mod.print_review_diagnostics("antigravity")
        self.assertIn("対応: low/medium/high/xhigh", buf.getvalue())

        # 表外上位モデル（neon max）のみ掲載の環境では「対応」と誤表示せず「表外のみ掲載」とすること
        buf_out_of_table = io.StringIO()
        with redirect_stdout(buf_out_of_table):
            with mock.patch.dict(os.environ, {**self.env, "FAKE_AGY_MODELS": "gemini-4-neon-max"}, clear=False):
                check_skills_mod.print_review_diagnostics("antigravity")
        self.assertIn("対応モデルなし（表外のみ掲載: max）", buf_out_of_table.getvalue())
        self.assertNotIn("モデル一覧に掲載（対応:", buf_out_of_table.getvalue())

    def test_record_root_omitted_model_claude_ultra_and_legacy_status_compat(self):
        # 1. Antigravity record root で --model 省略時: model="root", root_family="gemini", root_model なし
        first = self.prepare_plan("ag-root-omit-1")
        followup_ag = self.new_run("review-implementation-approach", "ag-root-omit-r1", "--followup", first)
        (followup_ag / "design.md").write_text("修正後の設計案。\n", encoding="utf-8")
        (followup_ag / "fixes.md").write_text("F1: 反映\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", followup_ag, "--cd", self.project, env=self.env)
        (followup_ag / "root").mkdir(exist_ok=True)
        (followup_ag / "root/answer.md").write_text("OK\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "record", followup_ag, "root", "--effort", "high", cwd=self.project, env=self.env)
        row_ag = json.loads((followup_ag / "status.json").read_text())["results"][0]
        self.assertEqual(row_ag["model"], "root")
        self.assertEqual(row_ag["root_family"], "gemini")
        self.assertEqual(row_ag["effort_tier"], "T3")
        self.assertEqual(row_ag["requested_effort"], "high")
        self.assertEqual(row_ag["effective_effort"], "high")
        self.assertNotIn("root_model", row_ag)

        # 2. Claude Code 既定 plan は opus（上位モデル Root でも opus のまま）。record root の --effort ultra は丸めず ultra を記録し、record opus は max へ丸める
        cl_cfg = self.xdg / "agent-skills/reviews/claude-code.json"
        cl_cfg.parent.mkdir(parents=True, exist_ok=True)
        cl_cfg.write_text(json.dumps({"version": 1, "plan": ["opus"], "changes": ["opus"]}), encoding="utf-8")
        cl_default = Path(run(sys.executable, "-I", "-S", "-B", self.runner, "new-run", "--product", "claude-code", "review-implementation-approach", "cl-default", cwd=self.project, env=self.env).stdout.strip())
        self.assertEqual(json.loads((cl_default / "run.json").read_text())["reviewers"], ["opus"])
        cl_init = Path(run(sys.executable, "-I", "-S", "-B", self.runner, "new-run", "--product", "claude-code", "review-implementation-approach", "cl-init", "--root-model", "claude-fable-5-2", cwd=self.project, env=self.env).stdout.strip())
        self.assertEqual(json.loads((cl_init / "run.json").read_text())["reviewers"], ["opus"])
        (cl_init / "requirements.md").write_text("R1: 確認\n", encoding="utf-8")
        (cl_init / "design.md").write_text("初版\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", cl_init, "--cd", self.project, env=self.env)
        (cl_init / "opus").mkdir(exist_ok=True)
        (cl_init / "opus/answer.md").write_text("opus OK\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "record", cl_init, "opus", "--effort", "ultra", cwd=self.project, env=self.env)
        opus_row = json.loads((cl_init / "status.json").read_text())["results"][0]
        self.assertEqual(opus_row["model"], "claude-opus-5-6")
        self.assertEqual(opus_row["root_family"], "claude")
        self.assertEqual(opus_row["effort_tier"], "T6")
        self.assertEqual(opus_row["requested_effort"], "ultra")
        self.assertEqual(opus_row["effective_effort"], "max")

        cl_follow = Path(run(sys.executable, "-I", "-S", "-B", self.runner, "new-run", "--product", "claude-code", "review-implementation-approach", "cl-follow", "--followup", cl_init, cwd=self.project, env=self.env).stdout.strip())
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

        # 3. 旧版 status.json 行（effort_tier / root_family 欠損、gemini_root あり）を読み込み、完了済み neon を再呼び出しせず未完了 opus のみ実行して完了できる
        legacy_run = self.new_run("review-implementation-approach", "legacy-status-compat", "--team", "neon", "--team", "opus")
        (legacy_run / "requirements.md").write_text("R1: 確認\n", encoding="utf-8")
        (legacy_run / "design.md").write_text("互換確認\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", legacy_run, "--cd", self.project, env=self.env)
        legacy_info = json.loads((legacy_run / "run.json").read_text())
        digest = legacy_info["prompt_sha256"]
        (legacy_run / "status.json").write_text(json.dumps({
            "product": "antigravity",
            "kind": "review-implementation-approach",
            "reviewers": ["neon", "opus"],
            "prompt_sha256": digest,
            "status": "incomplete",
            "results": [
                {
                    "reviewer": "neon",
                    "provider": "agy",
                    "model": "gemini-4-neon-high",
                    "requested_effort": "high",
                    "effective_effort": "high",
                    "gemini_root": True,
                    "status": "completed",
                    "prompt_sha256": digest,
                },
                {"reviewer": "opus", "status": "pending"},
            ],
        }), encoding="utf-8")
        before_captures = len(self.fake_capture())
        res = run(sys.executable, "-I", "-S", "-B", self.runner, "run", legacy_run, "--effort", "high", cwd=self.project, env=self.env)
        after_captures = self.fake_capture()[before_captures:]
        self.assertEqual([entry["provider"] for entry in after_captures], ["claude"])
        self.assertIn("neon: completed (gemini-4-neon-high, effort=high)", res.stdout)
        self.assertIn("opus: completed (claude-opus-5-6, effort=high)", res.stdout)
        migrated = json.loads((legacy_run / "status.json").read_text())
        self.assertEqual(migrated["status"], "completed")
        self.assertNotIn("effort_tier", migrated["results"][0])
        self.assertEqual(migrated["results"][1]["root_family"], "gemini")
        self.assertEqual(migrated["results"][1]["effort_tier"], "T3")

    def test_unified_roster_guards_and_retired_rejection(self):
        # 1. 上位 Root モデル（Carbon/Astra/Fable）でも保存済み plan は opus のまま維持され、設定ファイルも不変
        self.configure(plan=["neon", "opus", "astra"], changes=["neon", "opus", "astra"])
        saved_raw = (self.xdg / "agent-skills/reviews/antigravity.json").read_text(encoding="utf-8")
        for upper_root in ("gemini-4-carbon-high", "Gemini 4 Carbon (High)", "claude-fable-5-2", "gpt-6.3-astra"):
            kept = self.new_run("review-implementation-approach", "upper-all", "--root-model", upper_root)
            self.assertEqual(json.loads((kept / "run.json").read_text())["reviewers"], ["neon", "opus", "astra"])
        self.assertEqual((self.xdg / "agent-skills/reviews/antigravity.json").read_text(encoding="utf-8"), saved_raw)

        # 1b. 旧担当（carbon）が保存設定に残っている場合、--team なしの new-run は再設定案内エラーで拒否され設定ファイルも不変
        self.configure(plan=["carbon", "opus"], changes=["neon", "opus"])
        legacy_raw = (self.xdg / "agent-skills/reviews/antigravity.json").read_text(encoding="utf-8")
        legacy_err = run(
            sys.executable, "-I", "-S", "-B", self.runner, "new-run", "--product", "antigravity",
            "review-implementation-approach", "legacy-config-plan", cwd=self.project, env=self.env, check=False,
        )
        self.assertEqual(legacy_err.returncode, 2)
        self.assertIn("configure-reviews", legacy_err.stderr)
        self.assertNotIn("scripts/link-skills.sh", legacy_err.stderr)
        self.assertEqual((self.xdg / "agent-skills/reviews/antigravity.json").read_text(encoding="utf-8"), legacy_raw)

        # 2. 未設定時は Root モデルに依らず review-implementation-approach / review-code-changes とも既定（neon）を使う
        (self.xdg / "agent-skills/reviews/antigravity.json").unlink()
        for kind in ("review-implementation-approach", "review-code-changes"):
            for root_model in ("gemini-4-carbon-medium", "gemini-4-neon-high"):
                unset = self.new_run(kind, "unset-default", "--root-model", root_model)
                self.assertEqual(json.loads((unset / "run.json").read_text())["reviewers"], ["neon"])

        # 3. 廃止担当（carbon / fable / sol）の --team 指定は review-implementation-approach / review-code-changes とも拒否される
        for bad_args in (
            ["review-implementation-approach", "retired-carbon-plan", "--team", "carbon"],
            ["review-implementation-approach", "retired-fable-plan", "--team", "fable"],
            ["review-implementation-approach", "retired-sol-plan", "--team", "sol"],
            ["review-code-changes", "retired-carbon-diff", "--team", "carbon"],
            ["review-code-changes", "retired-fable-diff", "--team", "fable"],
            ["review-code-changes", "retired-sol-diff", "--team", "sol"],
        ):
            res = run(sys.executable, "-I", "-S", "-B", self.runner, "new-run", "--product", "antigravity",
                      *bad_args, cwd=self.project, env=self.env, check=False)
            self.assertEqual(res.returncode, 2, f"expected failure for {bad_args}")
            self.assertIn("許可された候補と一致しません", res.stderr)

        # 4. exec review-implementation-approach --root-model <上位モデル> --prepare-only でも opus のまま維持される
        self.configure(plan=["neon", "opus"], changes=["neon", "opus"])
        req_file = self.base / "req-upper.md"
        des_file = self.base / "des-upper.md"
        req_file.write_text("R1: 確認\n", encoding="utf-8")
        des_file.write_text("設計案\n", encoding="utf-8")
        exec_res = run(
            sys.executable, "-I", "-S", "-B", self.runner, "exec", "--product", "antigravity",
            "review-implementation-approach", "exec-upper", "--root-model", "gemini-4-carbon-high",
            "--requirements-file", req_file, "--design-file", des_file,
            "--cd", self.project, "--prepare-only", cwd=self.project, env=self.env,
        )
        exec_dir = Path(next(line.split("実行フォルダ: ", 1)[1] for line in exec_res.stdout.splitlines() if line.startswith("実行フォルダ: ")))
        self.assertEqual(json.loads((exec_dir / "run.json").read_text())["reviewers"], ["neon", "opus"])

        # 5. 廃止担当を含む旧実行フォルダへの prepare --force は materials/ を書き換えずに拒否される
        stale_info = json.loads((exec_dir / "run.json").read_text(encoding="utf-8"))
        stale_info["reviewers"] = ["carbon", "opus"]
        (exec_dir / "run.json").write_text(json.dumps(stale_info), encoding="utf-8")
        original_design_material = (exec_dir / "materials/design.md").read_text(encoding="utf-8")
        (exec_dir / "design.md").write_text("書き換わってはいけない更新\n", encoding="utf-8")
        rejected_prepare = run(
            sys.executable, "-I", "-S", "-B", self.runner, "prepare", exec_dir, "--force",
            "--cd", self.project, cwd=self.project, env=self.env, check=False,
        )
        self.assertEqual(rejected_prepare.returncode, 2)
        self.assertIn("許可された候補と一致しません", rejected_prepare.stderr)
        self.assertEqual((exec_dir / "materials/design.md").read_text(encoding="utf-8"), original_design_material)

    def test_plan_review_worktree_allowlist_protects_secrets_and_rejects_diff_options(self):
        # 1. review-implementation-approach では --candidate-tree / --source-head も拒否される
        plan_dir = self.new_run("review-implementation-approach", "plan-guard")
        (plan_dir / "requirements.md").write_text("R1: 秘密保護\n", encoding="utf-8")
        (plan_dir / "design.md").write_text("設計案\n", encoding="utf-8")
        for flag, val in (("--candidate-tree", "deadbeef"), ("--source-head", self.head)):
            bad = run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", plan_dir,
                      "--cd", self.project, flag, val, cwd=self.project, env=self.env, check=False)
            self.assertEqual(bad.returncode, 2)
            self.assertIn("差分範囲オプション", bad.stderr)

        # 2. .gitignore 対象（.env / .claude/CLAUDE.md）・symlink・.git/config は repo_instructions から除外され、--reference でも拒否される
        (self.project / ".gitignore").write_text(".env\n.claude/CLAUDE.md\n", encoding="utf-8")
        (self.project / ".env").write_text("SECRET_ENV_TOKEN_999\n", encoding="utf-8")
        (self.project / ".claude").mkdir(exist_ok=True)
        (self.project / ".claude/CLAUDE.md").write_text("PERSONAL_SECRET_INSTRUCTION_888\n", encoding="utf-8")
        outside = self.base / "outside-env.txt"
        outside.write_text("OUTSIDE_SECRET_777\n", encoding="utf-8")
        (self.project / "AGENTS.md").symlink_to(outside)
        (self.project / "link-ref.txt").symlink_to(self.project / "README.md")
        self.git("add", ".gitignore")
        self.git("commit", "-qm", "add gitignore")

        # 通常の prepare は成功し、ignored/symlink の指示ファイルは一切含まれない
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", plan_dir,
            "--cd", self.project, "--reference", "README.md", cwd=self.project, env=self.env)
        prompt_text = (plan_dir / "prompt.md").read_text(encoding="utf-8")
        self.assertIn("設計と実装の前提", prompt_text)
        for leaked in ("SECRET_ENV_TOKEN_999", "PERSONAL_SECRET_INSTRUCTION_888", "OUTSIDE_SECRET_777"):
            self.assertNotIn(leaked, prompt_text)
            for p in (plan_dir / "materials").rglob("*"):
                if p.is_file():
                    self.assertNotIn(leaked, p.read_text(encoding="utf-8", errors="ignore"))

        # 禁止ファイルへの --reference はすべて拒否される
        for forbidden_ref in (".env", ".claude/CLAUDE.md", "link-ref.txt", ".git/config"):
            bad_ref_dir = self.new_run("review-implementation-approach", "bad-ref")
            (bad_ref_dir / "requirements.md").write_text("R1: 確認\n", encoding="utf-8")
            (bad_ref_dir / "design.md").write_text("設計\n", encoding="utf-8")
            res = run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", bad_ref_dir,
                      "--cd", self.project, "--reference", forbidden_ref, cwd=self.project, env=self.env, check=False)
            self.assertEqual(res.returncode, 2, f"expected reject for {forbidden_ref}")

    def test_short_kind_aliases_and_help(self):
        # 1. new-run は短縮種別・旧名・現行名のいずれでも現行名で保存する
        for raw_kind, expected_kind in (
            ("plan", "review-implementation-approach"),
            ("changes", "review-code-changes"),
            ("review-plan", "review-implementation-approach"),
            ("review-changes", "review-code-changes"),
            ("review-implementation-approach", "review-implementation-approach"),
            ("review-code-changes", "review-code-changes"),
        ):
            run_dir = Path(
                run(
                    sys.executable, "-I", "-S", "-B", self.runner, "new-run",
                    "--product", "antigravity", raw_kind, f"alias-{raw_kind}",
                    cwd=self.project, env=self.env,
                ).stdout.strip()
            )
            self.assertEqual(run_dir.parent, (self.skills / "artifacts" / expected_kind / "antigravity").resolve())
            info = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
            self.assertEqual(info["kind"], expected_kind)

        # 2. exec --prepare-only でも plan / changes を受理し正規の保存先・kind で生成する
        plan_req = self.base / "alias-plan-req.md"
        plan_req.write_text("R1: 設計確認\n", encoding="utf-8")
        plan_des = self.base / "alias-plan-design.md"
        plan_des.write_text("案A\n", encoding="utf-8")
        exec_plan = run(
            sys.executable, "-I", "-S", "-B", self.runner, "exec",
            "--product", "antigravity", "plan", "exec-short-plan",
            "--requirements-file", plan_req, "--design-file", plan_des,
            "--cd", self.project, "--prepare-only",
            cwd=self.project, env=self.env,
        )
        plan_dir = Path(next(line.split("実行フォルダ: ", 1)[1] for line in exec_plan.stdout.splitlines() if line.startswith("実行フォルダ: ")))
        self.assertEqual(plan_dir.parent, (self.skills / "artifacts/review-implementation-approach/antigravity").resolve())
        self.assertEqual(json.loads((plan_dir / "run.json").read_text(encoding="utf-8"))["kind"], "review-implementation-approach")

        (self.project / "README.md").write_text("# changed\n", encoding="utf-8")
        changes_req = self.base / "alias-changes-req.md"
        changes_req.write_text("R1: 差分確認\n", encoding="utf-8")
        exec_changes = run(
            sys.executable, "-I", "-S", "-B", self.runner, "exec",
            "--product", "antigravity", "changes", "exec-short-changes",
            "--requirements-file", changes_req, "--uncommitted",
            "--cd", self.project, "--prepare-only",
            cwd=self.project, env=self.env,
        )
        changes_dir = Path(next(line.split("実行フォルダ: ", 1)[1] for line in exec_changes.stdout.splitlines() if line.startswith("実行フォルダ: ")))
        self.assertEqual(changes_dir.parent, (self.skills / "artifacts/review-code-changes/antigravity").resolve())
        self.assertEqual(json.loads((changes_dir / "run.json").read_text(encoding="utf-8"))["kind"], "review-code-changes")

        # 3. exec --prepare-only で旧名も受理し、run.json の短縮種別は読み込み時に拒否する
        compat_req = self.base / "alias-compat-req.md"
        compat_req.write_text("R1: 互換確認\n", encoding="utf-8")
        compat_des = self.base / "alias-compat-design.md"
        compat_des.write_text("互換案\n", encoding="utf-8")
        compat_exec = run(
            sys.executable, "-I", "-S", "-B", self.runner, "exec",
            "--product", "antigravity", "review-plan", "exec-compat-plan",
            "--requirements-file", compat_req, "--design-file", compat_des,
            "--cd", self.project, "--prepare-only",
            cwd=self.project, env=self.env,
        )
        compat_dir = Path(next(line.split("実行フォルダ: ", 1)[1] for line in compat_exec.stdout.splitlines() if line.startswith("実行フォルダ: ")))
        self.assertEqual(json.loads((compat_dir / "run.json").read_text(encoding="utf-8"))["kind"], "review-implementation-approach")

        broken_info = json.loads((plan_dir / "run.json").read_text(encoding="utf-8"))
        broken_info["kind"] = "plan"
        (plan_dir / "run.json").write_text(json.dumps(broken_info, ensure_ascii=False), encoding="utf-8")
        bad_run_json = run(
            sys.executable, "-I", "-S", "-B", self.runner, "prepare", plan_dir,
            "--cd", self.project, cwd=self.project, env=self.env, check=False,
        )
        self.assertEqual(bad_run_json.returncode, 2)
        self.assertIn("対象外のスキルです", bad_run_json.stderr)

        # 4. 不正な種別は拒否され、ヘルプは短縮形 {plan,changes} を案内する
        bad = run(
            sys.executable, "-I", "-S", "-B", self.runner, "new-run",
            "--product", "antigravity", "unknown", "bad-kind",
            cwd=self.project, env=self.env, check=False,
        )
        self.assertEqual(bad.returncode, 2)
        for subcmd in ("new-run", "exec"):
            help_res = run(
                sys.executable, "-I", "-S", "-B", self.runner, subcmd, "-h",
                cwd=self.project, env=self.env,
            )
            self.assertIn("{plan,changes}", help_res.stdout)

    def test_invoke_agy_isolates_global_customizations_and_skips_non_model_retry(self):
        providers = self._load_providers("rp_isolation_test")
        inspect_file = self.base / "agy-inspect.json"
        stub = self.base / "agy-inspect-stub"
        stub.write_text(
            f"#!{sys.executable}\n"
            "import json, os, pathlib, sys\n"
            "args = sys.argv[1:]\n"
            "if args == ['models']:\n"
            "    print(os.environ.get('FAKE_AGY_MODELS', ''))\n"
            "    raise SystemExit(0)\n"
            "model = args[args.index('--model') + 1]\n"
            "settings = json.loads(args[args.index('--settings') + 1])\n"
            "cwd = pathlib.Path.cwd()\n"
            "manifests = {}\n"
            "dot = cwd / '.agents'\n"
            "if dot.is_dir():\n"
            "    for p in sorted(dot.glob('*.json')):\n"
            "        manifests[p.name] = json.loads(p.read_text(encoding='utf-8'))\n"
            f"pathlib.Path({json.dumps(str(inspect_file))}).write_text(\n"
            "    json.dumps({\n"
            "        'cwd': str(cwd),\n"
            "        'settings': settings,\n"
            "        'ceiling': os.environ.get('GIT_CEILING_DIRECTORIES'),\n"
            "        'git_dir': os.environ.get('GIT_DIR'),\n"
            "        'manifests': manifests,\n"
            "    }, ensure_ascii=False),\n"
            "    encoding='utf-8',\n"
            ")\n"
            "sys.stdin.read()\n"
            "mode = os.environ.get('FAKE_AGY_MODE', 'ok')\n"
            "if mode == 'perm_deny_with_model_word':\n"
            "    print(json.dumps({'event': 'init', 'init': {'model': model}}))\n"
            "    print(json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': '', 'denied_actions': [{'action': 'read_file', 'display_name': '/Users/u/model-skill/SKILL.md'}]}}))\n"
            "    raise SystemExit(0)\n"
            "if mode == 'unknown_model' and model == 'gemini-4-neon-high':\n"
            "    sys.stderr.write('Error: unknown model gemini-4-neon-high\\n')\n"
            "    raise SystemExit(1)\n"
            "print(json.dumps({'event': 'init', 'init': {'model': model}}))\n"
            "print(json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': 'isolated ok'}}))\n",
            encoding="utf-8",
        )
        stub.chmod(0o755)

        # 1. 空 HOME では .agents を生成せず、allowNonWorkspaceAccess=False・allow=[]・GIT_CEILING_DIRECTORIES を設定する
        ws_empty = self.base / "ws-empty-home"
        ws_empty.mkdir()
        att_empty = self.base / "att-empty-home"
        att_empty.mkdir()
        env_with_git = {**self.env, "GIT_DIR": "/tmp/leaked-git-dir"}
        with mock.patch.dict(os.environ, env_with_git, clear=False):
            ok, reason = providers.invoke_agy(str(stub), "gemini-4-neon-high", "review body", ws_empty, att_empty, allow_read=True)
        self.assertTrue(ok, reason)
        self.assertFalse((ws_empty / ".agents").exists())
        captured = json.loads(inspect_file.read_text(encoding="utf-8"))
        self.assertEqual(captured["cwd"], str(ws_empty.resolve()))
        self.assertEqual(captured["ceiling"], str(ws_empty.resolve().parent))
        self.assertIsNone(captured["git_dir"])
        self.assertIs(captured["settings"]["allowNonWorkspaceAccess"], False)
        self.assertEqual(captured["settings"]["permissions"]["allow"], [])
        self.assertEqual(captured["settings"]["permissions"]["ask"], [])
        self.assertEqual(captured["manifests"], {})

        # 2. グローバルの skills / agents / plugins（symlink 含む）が .agents/*.json の exclude に出力される
        real_codex_skill = self.skills / "dist/codex/skills/review-code-changes"
        real_codex_skill.mkdir(parents=True, exist_ok=True)
        (self.home / ".agents/skills").mkdir(parents=True)
        (self.home / ".agents/skills/review-code-changes").symlink_to(real_codex_skill)
        (self.home / ".agents/skills/.DS_Store").write_text("", encoding="utf-8")
        (self.home / ".agent/skills/alt-dot-skill").mkdir(parents=True)
        (self.home / ".gemini/config/skills/agy-global-skill").mkdir(parents=True)
        (self.home / ".gemini/config/agents").mkdir(parents=True)
        (self.home / ".gemini/config/agents/delegate-explorer.md").write_text("---\nname: delegate-explorer\n---\n", encoding="utf-8")
        (self.home / ".gemini/antigravity-cli/plugins/demo-plugin").mkdir(parents=True)

        ws_pop = self.base / "ws-populated-home"
        ws_pop.mkdir()
        att_pop = self.base / "att-populated-home"
        att_pop.mkdir()
        with mock.patch.dict(os.environ, self.env, clear=False):
            ok, reason = providers.invoke_agy(str(stub), "gemini-4-neon-high", "review body", ws_pop, att_pop, allow_read=True)
        self.assertTrue(ok, reason)
        captured_pop = json.loads(inspect_file.read_text(encoding="utf-8"))
        self.assertEqual(
            captured_pop["manifests"]["skills.json"],
            {"exclude": ["agy-global-skill", "alt-dot-skill", "review-code-changes"]},
        )
        self.assertEqual(
            captured_pop["manifests"]["agents.json"],
            {"exclude": ["delegate-explorer", "delegate-explorer.md"]},
        )
        self.assertEqual(
            captured_pop["manifests"]["plugins.json"],
            {"exclude": ["demo-plugin"]},
        )

        # 3. .agents が symlink の場合やグローバルディレクトリ列挙で PermissionError が起きた場合は Fail-closed で失敗する
        ws_sym = self.base / "ws-symlink-dot-agents"
        ws_sym.mkdir()
        outside_dir = self.base / "outside-dot-agents"
        outside_dir.mkdir()
        (ws_sym / ".agents").symlink_to(outside_dir)
        att_sym = self.base / "att-symlink"
        att_sym.mkdir()
        with mock.patch.dict(os.environ, self.env, clear=False):
            ok, reason = providers.invoke_agy(str(stub), "gemini-4-neon-high", "review body", ws_sym, att_sym, allow_read=True)
        self.assertFalse(ok)
        self.assertIn("一時除外設定の準備に失敗しました", reason)
        self.assertEqual(list(outside_dir.iterdir()), [])

        with mock.patch.dict(os.environ, self.env, clear=False):
            with mock.patch("os.listdir", side_effect=PermissionError("denied")):
                ok_perm, reason_perm = providers.invoke_agy(str(stub), "gemini-4-neon-high", "review body", ws_pop, att_pop, allow_read=True)
        self.assertFalse(ok_perm)
        self.assertIn("一時除外設定の準備に失敗しました", reason_perm)

        # 4. モデルエラー判定: 権限拒否・タイムアウト・準備失敗に model が含まれても再試行せず、実モデルエラーのみ再試行する
        self.assertFalse(providers._is_agy_model_error("Command '['agy', '--model', 'gemini-4-neon-high']' timed out after 5 seconds"))
        self.assertFalse(providers._is_agy_model_error("agy でツール権限が拒否されました (denied_actions: read_file(/Users/u/model/SKILL.md))"))
        self.assertFalse(providers._is_agy_model_error("agy の一時除外設定の準備に失敗しました: /tmp/model"))
        self.assertTrue(providers._is_agy_model_error("指定モデル gemini-4-neon-high の実行を確認できませんでした: ['other']"))
        self.assertTrue(providers._is_agy_model_error("agy が有効な応答を返しませんでした (exit=1, status=None): Error: unknown model"))

        run_dir = self.base / "retry-guard-run"
        run_dir.mkdir()
        with mock.patch.dict(
            os.environ,
            {**self.env, "FAKE_AGY_MODE": "perm_deny_with_model_word", "FAKE_AGY_MODELS": "gemini-4-neon-low"},
            clear=False,
        ):
            with mock.patch.object(providers, "resolve_cli", return_value=str(stub)):
                with mock.patch.object(providers, "_retry_agy_on_model_error") as retry_spy:
                    row_perm = providers.invoke(
                        "neon", "body", "high", run_dir, {"gemini-4-neon-high"}, "",
                        product="antigravity", root_model="gemini-4-neon-high",
                    )
                self.assertEqual(row_perm["status"], "failed")
                self.assertEqual(retry_spy.call_count, 0)

        with mock.patch.dict(
            os.environ,
            {**self.env, "FAKE_AGY_MODE": "unknown_model", "FAKE_AGY_MODELS": "gemini-4-neon-low"},
            clear=False,
        ):
            with mock.patch.object(providers, "resolve_cli", return_value=str(stub)):
                row_retry = providers.invoke(
                    "neon", "body", "high", run_dir, {"gemini-4-neon-high"}, "",
                    product="antigravity", root_model="gemini-4-neon-high",
                )
            self.assertEqual(row_retry["status"], "completed")
            self.assertEqual(row_retry["model"], "gemini-4-neon-low")
            self.assertIn("キャッシュ再取得", row_retry["fallback_reason"])
            self.assertTrue((run_dir / "neon/stdout.1.jsonl").is_file())
            self.assertTrue((run_dir / "neon/stdout.2.jsonl").is_file())

    def test_codex_code_mode_events_and_attempt_log_archiving(self):
        providers = self._load_providers("review_providers")

        def run_codex_lines(label: str, lines: list[str], *, allow_read: bool) -> tuple[bool, str, Path]:
            stub = self.base / f"codex-cm-{label}"
            body = "\n".join(f"print({line!r})" for line in lines)
            stub.write_text(
                f"#!{sys.executable}\nimport pathlib, sys\n"
                "ans = pathlib.Path(sys.argv[sys.argv.index('--output-last-message') + 1])\n"
                "ans.write_text('planned output\\n', encoding='utf-8')\n"
                f"{body}\n",
                encoding="utf-8",
            )
            stub.chmod(0o755)
            ws = self.base / f"ws-cm-{label}"
            ws.mkdir()
            att = self.base / f"att-cm-{label}"
            att.mkdir()
            ok, reason = providers.invoke_codex(
                str(stub), "gpt-6.3-astra", "high", "p", ws, att, allow_read=allow_read
            )
            self.assertFalse((att / "answer.tmp.md").exists())
            return ok, reason, att

        # 1. allow_read=True: code_mode_only の tool_call(exec/wait) + command_execution + context_compaction + todo_list は成功し、
        #    tool_calls メトリクスは command_execution 完了件数のみを計上する
        ok, reason, att_ok = run_codex_lines(
            "exec-read-ok",
            [
                json.dumps({"type": "thread.started", "thread_id": "t1"}),
                json.dumps({"type": "turn.started"}),
                json.dumps({"type": "item.started", "item": {"id": "i1", "type": "tool_call", "tool": "exec"}}),
                json.dumps({"type": "item.started", "item": {"id": "i2", "type": "command_execution", "command": "cat materials/problem.md"}}),
                json.dumps({"type": "item.completed", "item": {"id": "i2", "type": "command_execution", "command": "cat materials/problem.md"}}),
                json.dumps({"type": "item.started", "item": {"id": "i3", "type": "command_execution", "command": "ls materials"}}),
                json.dumps({"type": "item.completed", "item": {"id": "i3", "type": "command_execution", "command": "ls materials"}}),
                json.dumps({"type": "item.completed", "item": {"id": "i1", "type": "tool_call", "tool": "exec"}}),
                json.dumps({"type": "item.completed", "item": {"id": "i4", "type": "tool_call", "tool": "wait"}}),
                json.dumps({"type": "item.completed", "item": {"id": "i5", "type": "context_compaction"}}),
                json.dumps({"type": "item.completed", "item": {"id": "i6", "type": "todo_list"}}),
                json.dumps({"type": "item.completed", "item": {"id": "i7", "type": "agent_message", "text": "planned output"}}),
                json.dumps({"type": "turn.completed", "model": "gpt-6.3-astra", "usage": {"input_tokens": 120, "output_tokens": 30}}),
            ],
            allow_read=True,
        )
        self.assertTrue(ok, reason)
        metrics = providers._collect_attempt_metrics("codex", "gpt-6.3-astra", att_ok, success=True)
        self.assertEqual(metrics["tool_calls"], 2)

        # 2. allow_read=False: 非ツール項目は成功し、tool_call(exec) は拒否される
        ok_static, reason_static, _ = run_codex_lines(
            "static-passive-ok",
            [
                json.dumps({"type": "item.completed", "item": {"id": "i1", "type": "reasoning"}}),
                json.dumps({"type": "item.completed", "item": {"id": "i2", "type": "context_compaction"}}),
                json.dumps({"type": "item.completed", "item": {"id": "i3", "type": "todo_list"}}),
                json.dumps({"type": "item.completed", "item": {"id": "i4", "type": "agent_message", "text": "ok"}}),
                json.dumps({"type": "turn.completed", "model": "gpt-6.3-astra"}),
            ],
            allow_read=False,
        )
        self.assertTrue(ok_static, reason_static)

        ok_static_exec, reason_static_exec, att_static_exec = run_codex_lines(
            "static-exec-deny",
            [
                json.dumps({"type": "item.completed", "item": {"id": "i1", "type": "tool_call", "tool": "exec"}}),
                json.dumps({"type": "turn.completed", "model": "gpt-6.3-astra"}),
            ],
            allow_read=False,
        )
        self.assertFalse(ok_static_exec)
        self.assertIn("読み取り専用以外のツール操作が記録されました: tool_call(exec)", reason_static_exec)
        self.assertTrue((att_static_exec / "raw-answer.1.md").is_file())

        # 3. allow_read=True でも未許可 tool_call・副作用アイテム・構造不正 item.* はすべて fail-closed（accept-raw 拒否接頭辞を維持）
        for label, bad_event, expected_token in (
            ("tool-ask", {"type": "item.completed", "item": {"id": "x", "type": "tool_call", "tool": "request_user_input_async"}}, "tool_call(request_user_input_async)"),
            ("tool-sleep", {"type": "item.completed", "item": {"id": "x", "type": "tool_call", "tool": "sleep"}}, "tool_call(sleep)"),
            ("tool-missing", {"type": "item.completed", "item": {"id": "x", "type": "tool_call"}}, "tool_call(unknown)"),
            ("tool-nonstr", {"type": "item.completed", "item": {"id": "x", "type": "tool_call", "tool": 99}}, "tool_call(unknown)"),
            ("nested-file-change", {"type": "item.completed", "item": {"id": "x", "type": "file_change"}}, "file_change"),
            ("nested-mcp", {"type": "item.completed", "item": {"id": "x", "type": "mcp_tool_call"}}, "mcp_tool_call"),
            ("nested-web", {"type": "item.completed", "item": {"id": "x", "type": "web_search"}}, "web_search"),
            ("nested-subagent", {"type": "item.completed", "item": {"id": "x", "type": "sub_agent_activity"}}, "sub_agent_activity"),
            ("malformed-nondict", {"type": "item.completed", "item": "broken"}, "malformed_item"),
            ("malformed-notype", {"type": "item.completed", "item": {"id": "x"}}, "malformed_item"),
        ):
            ok_bad, reason_bad, att_bad = run_codex_lines(
                label,
                [
                    json.dumps({"type": "item.started", "item": {"id": "e1", "type": "tool_call", "tool": "exec"}}),
                    json.dumps(bad_event),
                    json.dumps({"type": "item.completed", "item": {"id": "e1", "type": "tool_call", "tool": "exec"}}),
                    json.dumps({"type": "turn.completed", "model": "gpt-6.3-astra"}),
                ],
                allow_read=True,
            )
            self.assertFalse(ok_bad, label)
            self.assertIn("読み取り専用以外のツール操作が記録されました:", reason_bad)
            self.assertIn(expected_token, reason_bad)
            self.assertTrue((att_bad / "raw-answer.1.md").is_file())

        # 破損 JSONL 行は黙殺せず失敗として検出し生回答を保全する（accept-raw 拒否対象）
        ok_corrupt, reason_corrupt, att_corrupt = run_codex_lines(
            "corrupt-jsonl",
            [
                '{"type": "item.completed", "item": {"type": "file_cha',
                json.dumps({"type": "turn.completed", "model": "gpt-6.3-astra"}),
            ],
            allow_read=True,
        )
        self.assertFalse(ok_corrupt)
        self.assertIn("JSONL イベントを読み取れません", reason_corrupt)
        self.assertIn("読み取り専用以外", reason_corrupt)
        self.assertTrue((att_corrupt / "raw-answer.1.md").is_file())

        # 破損行や turn.completed 欠落と禁止アイテムが同居する場合、確認できた違反を優先報告する
        ok_mixed, reason_mixed, att_mixed = run_codex_lines(
            "corrupt-and-violation",
            [
                '{"broken": ',
                json.dumps({"type": "item.completed", "item": {"id": "x", "type": "file_change"}}),
            ],
            allow_read=True,
        )
        self.assertFalse(ok_mixed)
        self.assertIn("読み取り専用以外のツール操作が記録されました: file_change", reason_mixed)
        self.assertTrue((att_mixed / "raw-answer.1.md").is_file())

        # JSON 文字列内の生 U+2028 / U+2029 は行境界と誤認せず正常に解析し、不正 UTF-8 や NaN は拒否する
        ok_u2028, reason_u2028, _ = run_codex_lines(
            "unicode-line-sep-ok",
            [
                json.dumps(
                    {"type": "item.completed", "item": {"id": "m1", "type": "agent_message", "text": "lineA\u2028lineB\u2029lineC"}},
                    ensure_ascii=False,
                ),
                json.dumps({"type": "turn.completed", "model": "gpt-6.3-astra"}),
            ],
            allow_read=True,
        )
        self.assertTrue(ok_u2028, reason_u2028)

        events_bad_utf8, err_bad_utf8 = providers._parse_codex_json_lines(
            b'{"type":"item.completed","item":{"id":"m1","type":"agent_message","text":"\xff"}}\n'
        )
        self.assertEqual(events_bad_utf8, [])
        self.assertIsNotNone(err_bad_utf8)
        events_nan, err_nan = providers._parse_codex_json_lines(
            b'{"type":"turn.completed","usage":{"score":NaN}}\n'
        )
        self.assertEqual(events_nan, [])
        self.assertIsNotNone(err_nan)

        # 不揃い既存連番（stdout.1.jsonl と stderr.2.log が既存）では共通最小未使用番号 3 へ退避し、
        # invoke_agy / invoke_claude の TimeoutExpired でも部分出力を保存する
        skew_dir = self.base / "archive-skew"
        skew_dir.mkdir()
        (skew_dir / "stdout.1.jsonl").write_text("old1\n", encoding="utf-8")
        (skew_dir / "stderr.2.log").write_text("old2\n", encoding="utf-8")
        (skew_dir / "stdout.jsonl").write_text("cur_out\n", encoding="utf-8")
        (skew_dir / "stderr.log").write_text("cur_err\n", encoding="utf-8")
        providers._archive_attempt_logs(skew_dir)
        self.assertEqual((skew_dir / "stdout.3.jsonl").read_text(encoding="utf-8"), "cur_out\n")
        self.assertEqual((skew_dir / "stderr.3.log").read_text(encoding="utf-8"), "cur_err\n")

        claude_to_dir = self.base / "claude-timeout-att"
        claude_to_dir.mkdir()
        with mock.patch(
            "subprocess.run",
            side_effect=providers.subprocess.TimeoutExpired(
                cmd=["claude"], timeout=1, output=b'{"partial":true}', stderr=b"claude to err"
            ),
        ):
            ok_cto, _ = providers.invoke_claude("claude", "claude-opus-5-6", "high", "p", skew_dir, claude_to_dir, timeout=1)
        self.assertFalse(ok_cto)
        self.assertEqual((claude_to_dir / "stdout.json").read_bytes(), b'{"partial":true}')
        self.assertEqual((claude_to_dir / "stderr.log").read_bytes(), b"claude to err")

        # 4. 再試行時の非破壊ログ連番退避・TimeoutExpired 部分出力保全・メトリクス非混入
        retry_run = self.base / "codex-retry-archive-run"
        retry_run.mkdir()
        mat_src = self.base / "codex-retry-materials"
        mat_src.mkdir()
        (mat_src / "problem.md").write_text("problem\n", encoding="utf-8")

        multi_stub = self.base / "codex-multi-attempt"
        multi_stub.write_text(
            f"#!{sys.executable}\nimport json, os, pathlib, sys, time\n"
            "mode = os.environ['FAKE_CODEX_ATTEMPT_MODE']\n"
            "ans = pathlib.Path(sys.argv[sys.argv.index('--output-last-message') + 1])\n"
            "if mode == 'attempt1_bad_tool':\n"
            "    sys.stderr.write('attempt1 stderr\\n')\n"
            "    ans.write_text('attempt1 raw body\\n', encoding='utf-8')\n"
            "    print(json.dumps({'type': 'item.completed', 'item': {'id': '1', 'type': 'command_execution', 'command': 'ls'}}))\n"
            "    print(json.dumps({'type': 'item.completed', 'item': {'id': '2', 'type': 'command_execution', 'command': 'ls'}}))\n"
            "    print(json.dumps({'type': 'item.completed', 'item': {'id': '3', 'type': 'tool_call', 'tool': 'sleep'}}))\n"
            "    print(json.dumps({'type': 'turn.completed', 'model': 'gpt-6.3-astra', 'usage': {'input_tokens': 999}}))\n"
            "elif mode == 'attempt2_timeout':\n"
            "    ans.write_text('', encoding='utf-8')\n"
            "    sys.stdout.write(json.dumps({'type': 'thread.started', 'thread_id': 'partial'}) + '\\n')\n"
            "    sys.stdout.flush()\n"
            "    sys.stderr.write('attempt2 timeout stderr\\n')\n"
            "    sys.stderr.flush()\n"
            "    time.sleep(5)\n"
            "else:\n"
            "    sys.stderr.write('attempt3 ok stderr\\n')\n"
            "    ans.write_text('attempt3 final answer\\n', encoding='utf-8')\n"
            "    print(json.dumps({'type': 'item.started', 'item': {'id': 'e1', 'type': 'tool_call', 'tool': 'exec'}}))\n"
            "    print(json.dumps({'type': 'item.completed', 'item': {'id': 'c1', 'type': 'command_execution', 'command': 'cat materials/problem.md'}}))\n"
            "    print(json.dumps({'type': 'item.completed', 'item': {'id': 'e1', 'type': 'tool_call', 'tool': 'exec'}}))\n"
            "    print(json.dumps({'type': 'turn.completed', 'model': 'gpt-6.3-astra', 'usage': {'input_tokens': 42, 'output_tokens': 7}}))\n",
            encoding="utf-8",
        )
        multi_stub.chmod(0o755)

        astra_dir = retry_run / "astra"
        with mock.patch.object(providers, "resolve_cli", return_value=str(multi_stub)):
            with mock.patch.dict(os.environ, {**self.env, "FAKE_CODEX_ATTEMPT_MODE": "attempt1_bad_tool"}, clear=False):
                r1 = providers.invoke(
                    "astra", "prompt", "high", retry_run, set(), "",
                    product="antigravity", materials_dir=mat_src, root_model="Gemini Carbon (Medium)", timeout=10,
                )
            self.assertEqual(r1["status"], "failed")
            self.assertIn("tool_call(sleep)", r1["reason"])
            self.assertTrue((astra_dir / "raw-answer.1.md").is_file())
            self.assertTrue((astra_dir / "stdout.jsonl").is_file())

            with mock.patch.dict(os.environ, {**self.env, "FAKE_CODEX_ATTEMPT_MODE": "attempt2_timeout"}, clear=False):
                r2 = providers.invoke(
                    "astra", "prompt", "high", retry_run, set(), "",
                    product="antigravity", materials_dir=mat_src, root_model="Gemini Carbon (Medium)", timeout=1,
                )
            self.assertEqual(r2["status"], "failed")
            self.assertFalse((astra_dir / "answer.tmp.md").exists())
            self.assertIn("tool_call", (astra_dir / "stdout.1.jsonl").read_text(encoding="utf-8"))
            self.assertIn("attempt1 stderr", (astra_dir / "stderr.1.log").read_text(encoding="utf-8"))
            self.assertIn("partial", (astra_dir / "stdout.jsonl").read_text(encoding="utf-8"))
            self.assertIn("attempt2 timeout stderr", (astra_dir / "stderr.log").read_text(encoding="utf-8"))

            with mock.patch.dict(os.environ, {**self.env, "FAKE_CODEX_ATTEMPT_MODE": "attempt3_ok"}, clear=False):
                r3 = providers.invoke(
                    "astra", "prompt", "high", retry_run, set(), "",
                    product="antigravity", materials_dir=mat_src, root_model="Gemini Carbon (Medium)", timeout=10,
                )
            self.assertEqual(r3["status"], "completed", r3.get("reason"))
            self.assertEqual(r3["tool_calls"], 1)
            self.assertEqual(r3["input_tokens"], 42)
            self.assertIn("attempt1 stderr", (astra_dir / "stderr.1.log").read_text(encoding="utf-8"))
            self.assertIn("attempt2 timeout stderr", (astra_dir / "stderr.2.log").read_text(encoding="utf-8"))
            self.assertIn("attempt3 ok stderr", (astra_dir / "stderr.log").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
