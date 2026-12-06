"""Antigravity review runner contracts checked with fake headless CLIs."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SOURCE_ROOT = Path(__file__).resolve().parents[2]


def run(*args, cwd=None, env=None, check=True):
    result = subprocess.run([str(arg) for arg in args], cwd=cwd, env=env,
                            capture_output=True, text=True)
    if check and result.returncode:
        raise AssertionError(f"{args}:\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}")
    return result


class AntigravityReviews(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="antigravity-reviews-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.skills = self.base / "skills checkout"
        self.skills.mkdir()
        (self.skills / ".agent-skills-root").write_text("test\n", encoding="utf-8")
        runner_dir = self.skills / "scripts"
        runner_dir.mkdir(parents=True)
        for name in ("review.py", "git_state.py", "omni_review.py", "review_providers.py"):
            shutil.copy2(SOURCE_ROOT / "scripts" / name, runner_dir / name)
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
            "CAPTURE_DIR": str(self.capture),
            "FAKE_AGY_MODELS": "",
        }

    def configure(self, plan=None, diff=None):
        path = self.xdg / "agent-skills/reviews/antigravity.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"version": 1, "plan": plan or ["carbon"],
                                    "diff": diff or ["carbon"]}), encoding="utf-8")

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

    def test_default_rosters_and_reviewers_are_frozen_per_run(self):
        plan = self.new_run("review-plan", "default-plan")
        diff = self.new_run("review-changes", "default-diff")
        self.assertEqual(json.loads((plan / "run.json").read_text())["reviewers"], ["carbon"])
        self.assertEqual(json.loads((diff / "run.json").read_text())["reviewers"], ["carbon"])

        # new-run --team で 1 名に固定した実行は完了・followup ともその 1 名を引き継ぐ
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
        self.assertEqual(json.loads((followup / "run.json").read_text())["reviewers"], ["carbon"])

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
        self.configure(diff=["carbon", "opus", "astra"])
        run_dir = self.new_run("review-changes", "workflow-roster")
        (run_dir / "requirements.md").write_text("R1: 候補全体を確認する\n", encoding="utf-8")
        (self.project / "src/app.py").write_text("value = 2\n", encoding="utf-8")
        tree = self.candidate_tree()
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", run_dir,
            "--cd", self.project, "--uncommitted", "--candidate-tree", tree,
            "--source-head", self.head, "--team", "carbon", "--team", "opus", "--team", "astra", env=self.env)
        self.env["FAKE_AGY_MODELS"] = "gemini-4-carbon-high\ngemini-4-carbon-xhigh"
        partial = run(sys.executable, "-I", "-S", "-B", self.runner, "run", run_dir, "--only", "carbon",
                      "--effort", "high", cwd=self.project, env=self.env, check=False)
        self.assertEqual(partial.returncode, 1)
        status = json.loads((run_dir / "status.json").read_text())
        self.assertEqual(status["status"], "incomplete")
        self.assertEqual(status["reviewers"], ["carbon", "opus", "astra"])
        self.assertEqual([row["status"] for row in status["results"]], ["completed", "pending", "pending"])
        self.assertEqual(status["results"][0]["model"], "gemini-4-carbon-high")
        self.assertEqual(status["results"][0]["effective_effort"], "high")

    def prepare_candidate(self, kind="review-changes", slug="candidate"):
        run_dir = self.new_run(kind, slug)
        if kind == "review-changes":
            (run_dir / "requirements.md").write_text("R1: 変更後も既存契約を保つ\n", encoding="utf-8")
        elif kind == "review-architecture":
            (run_dir / "constraints.md").write_text("依存は内向きに保つ\n", encoding="utf-8")
        (self.project / "src/app.py").write_text("value = 2\n", encoding="utf-8")
        (self.project / "src/new.py").write_text("print('new')\n", encoding="utf-8")
        tree = self.candidate_tree()
        prepared = run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", run_dir,
                       "--cd", self.project, "--uncommitted", "--source-head", self.head,
                       "--candidate-tree", tree, env=self.env)
        info = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        return run_dir, info, tree, prepared

    def candidate_tree(self):
        index = self.base / "temporary-index"
        env = {**self.env, "GIT_INDEX_FILE": str(index)}
        run("git", "-C", self.project, "read-tree", "HEAD", env=env)
        run("git", "-C", self.project, "add", "-A", "--", ".", env=env)
        result = run("git", "-C", self.project, "write-tree", env=env)
        return result.stdout.strip()

    def fake_capture(self):
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.capture.glob("*.json"))]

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
        self.assertIn("+value = 3", (folder / "prompt.md").read_text())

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
        self.assertIn("project-instructions/src/AGENTS.md", prompt)
        self.assertGreater(len(prompt.encode()), 512_000)
        self.assertNotIn("### source/src/large.txt", prompt)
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
        run_dir = self.new_run("review-plan", "design")
        (run_dir / "requirements.md").write_text("R1: 読み取り専用\n", encoding="utf-8")
        (run_dir / "design.md").write_text("レビュー資料のみに判断を限定する。\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", run_dir,
            "--cd", self.project, "--reference", "src/app.py", cwd=self.project, env=self.env)
        self.env["FAKE_AGY_MODELS"] = "gemini-4-carbon-low\ngemini-4-carbon-high\n"
        self.env["FAKE_AGY_FAIL_FIRST"] = "gemini-4-carbon-high"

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
        self.assertEqual(initial["reviewers"], ["carbon", "opus", "astra"])
        self.assertEqual(final_status["results"][0]["model"], "gemini-4-carbon-low")
        self.assertEqual(final_status["results"][0]["effective_effort"], "low")
        self.assertEqual(final_status["results"][1]["effective_effort"], "high")
        self.assertEqual(final_status["results"][2]["effort"], "high")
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
        self.assertEqual(agy_settings["toolPermission"], "strict")
        self.assertIn("--tools", by_provider["claude"]["args"])
        self.assertEqual(by_provider["claude"]["args"][by_provider["claude"]["args"].index("--effort") + 1], "high")
        self.assertNotIn("--bare", by_provider["claude"]["args"])
        self.assertIn('{"mcpServers":{}}', by_provider["claude"]["args"])
        self.assertIn("--sandbox", by_provider["codex"]["args"])
        self.assertIn("read-only", by_provider["codex"]["args"])
        self.assertIn("model_context_window=1000000", by_provider["codex"]["args"])
        self.assertIn("model_auto_compact_token_limit=900000", by_provider["codex"]["args"])
        self.assertTrue(any('model_reasoning_effort="high"' == entry for entry in by_provider["codex"]["args"]))

    def test_implementation_record_matches_candidate_and_never_falls_back(self):
        self.configure(diff=["carbon", "opus", "astra"])
        run_dir, info, tree, _ = self.prepare_candidate()
        self.env["FAKE_AGY_MODELS"] = "gemini-4-hydrogen-high\n"
        result = run(sys.executable, "-I", "-S", "-B", self.runner, "run", run_dir,
                     "--effort", "medium", cwd=self.project, env=self.env, check=False)
        self.assertEqual(result.returncode, 1)
        status_file = Path(result.stdout.split("結果: ")[-1].strip())
        status = json.loads(status_file.read_text(encoding="utf-8"))
        self.assertEqual(status["status"], "incomplete")
        self.assertEqual(status["reviewers"], ["carbon", "opus", "astra"])
        self.assertEqual(status["source_repository"], str(self.project.resolve()))
        self.assertEqual(status["source_head"], self.head)
        self.assertIsNone(status["target_commit"])
        self.assertEqual(status["candidate_tree"], tree)
        self.assertEqual(set(status["candidate_files"]), {"src/app.py", "src/new.py"})
        carbon = next(item for item in status["results"] if item["reviewer"] == "carbon")
        opus = next(item for item in status["results"] if item["reviewer"] == "opus")
        self.assertEqual(carbon["status"], "unavailable")
        self.assertIn("gemini-4-carbon-medium", carbon["reason"])
        self.assertEqual(opus["provider"], "claude")
        self.assertEqual(opus["status"], "completed")
        self.assertEqual(opus["effective_effort"], "medium")
        self.assertEqual([item["status"] for item in status["results"] if item["reviewer"] == "astra"], ["completed"])
        self.assertEqual(info["candidate_tree"], tree)
        prompt = (run_dir / "prompt.md").read_text(encoding="utf-8")
        self.assertIn("value = 2", prompt)
        self.assertIn("print('new')", prompt)

    def test_effort_alignment_clamps_carbon_and_uses_claude_cli_for_opus(self):
        self.configure(plan=["carbon", "opus", "astra"], diff=["carbon", "opus", "astra"])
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
        self.assertEqual(plan_status["opus"]["effective_effort"], "xhigh")
        self.assertEqual(plan_status["astra"]["effective_effort"], "xhigh")

        self.env["FAKE_AGY_MODELS"] = (
            "gemini-4-carbon-low\ngemini-4-carbon-medium\ngemini-4-carbon-high\ngemini-4-carbon-xhigh\n"
        )
        diff_dir, _, _, _ = self.prepare_candidate(slug="effort-diff")
        run(sys.executable, "-I", "-S", "-B", self.runner, "run", diff_dir,
            "--effort", "xhigh", cwd=self.project, env=self.env)
        diff_status = {r["reviewer"]: r for r in json.loads((diff_dir / "status.json").read_text())["results"]}
        self.assertEqual(diff_status["carbon"]["model"], "gemini-4-carbon-xhigh")
        self.assertEqual(diff_status["carbon"]["effective_effort"], "xhigh")
        self.assertEqual(diff_status["opus"]["provider"], "claude")
        self.assertEqual(diff_status["opus"]["model"], "claude-opus-5-5")
        self.assertEqual(diff_status["opus"]["effective_effort"], "xhigh")
        self.assertEqual(diff_status["astra"]["effective_effort"], "xhigh")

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
        run_dir, info, _, _ = self.prepare_candidate(slug="symlink")
        prompt = (run_dir / "prompt.md").read_text(encoding="utf-8")
        self.assertIn("src/leak.py", info["candidate_files"])
        self.assertNotIn("MUST_NOT_APPEAR_8fb18e", prompt)

    def test_claude_configuration_error_is_not_retried(self):
        run_dir = self.new_run("review-plan", "opus-failure", "--team", "opus")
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
        run_dir = self.new_run("review-changes", "glob-and-staged")
        (run_dir / "requirements.md").write_text("R1: glob パスと staged 差分を保持\n", encoding="utf-8")
        run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", run_dir,
            "--cd", self.project, "--uncommitted", env=self.env)
        prompt = (run_dir / "prompt.md").read_text(encoding="utf-8")
        self.assertIn("### source/src/app/users/[id]/page.tsx", prompt)
        self.assertIn("Dynamic route rule.", prompt)
        self.assertIn("### staged-diff.patch", prompt)
        self.assertIn("+value = 2", prompt)
        self.assertIn("+value = 3", prompt)

        # 3. 差分レビューの再レビュー上限（最大 1 回）・fixes.md 未記入（CRLF 含む）拒否・無変更 followup 拒否
        followup1 = self.new_run("review-changes", "glob-r1", "--followup", run_dir, "--team", "carbon")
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
        self.assertEqual(too_deep.returncode, 2)
        self.assertIn("上限", too_deep.stderr)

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
        self.assertIn("Unborn repo rule.", (plan_dir / "prompt.md").read_text(encoding="utf-8"))

        # 5. review-plan の followup で design.md に差分がなければ拒否される
        plan_r1 = self.new_run("review-plan", "unborn-plan-r1", "--followup", plan_dir)
        (plan_r1 / "fixes.md").write_text("F1: 確認\n", encoding="utf-8")
        no_diff = run(sys.executable, "-I", "-S", "-B", self.runner, "prepare", plan_r1,
                      "--cd", unborn, env=self.env, check=False)
        self.assertEqual(no_diff.returncode, 2)
        self.assertIn("差分がありません", no_diff.stderr)

    def test_invoke_agy_five_stage_failure_classification_and_stderr_detail(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("review_providers", self.runner.parent / "review_providers.py")
        providers = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(providers)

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

        # 2. used_tools（禁止ツール試行・stderr 付与）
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
        self.assertIn("ツール操作が試みられました", reason)
        self.assertIn("tool stderr detail", reason)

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
                {"event": "init", "init": {"model": "gemini-4-hydrogen-high"}},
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


AGY_STUB = r'''#!/usr/bin/env python3
import json, os, pathlib, sys
args = sys.argv[1:]
if args == ["models"]:
    print(os.environ.get("FAKE_AGY_MODELS", ""))
    raise SystemExit(0)
model = args[args.index("--model") + 1]
base = pathlib.Path(os.environ["CAPTURE_DIR"])
capture = {"provider": "agy", "model": model, "args": args, "stdin": sys.stdin.read()}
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
capture = {"provider":"claude", "args":sys.argv[1:], "stdin":sys.stdin.read()}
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
capture = {"provider":"codex", "args":args, "stdin":sys.stdin.read()}
(base / "codex.json").write_text(json.dumps(capture), encoding="utf-8")
answer = pathlib.Path(args[args.index("--output-last-message") + 1])
answer.write_text("Codex review completed", encoding="utf-8")
model = args[args.index("--model") + 1]
print(json.dumps({"type":"thread.started","thread_id":"test"}))
print(json.dumps({"type":"turn.completed","model":model}))
'''


if __name__ == "__main__":
    unittest.main()
