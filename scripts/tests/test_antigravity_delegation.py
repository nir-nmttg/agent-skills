"""Antigravityのモデル指定と既存の委任進捗を確認する。"""
import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import tomllib
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import workflow

ROOT = Path(__file__).resolve().parents[2]


def run(*args, cwd=None, check=True, env=None):
    result = subprocess.run([str(arg) for arg in args], cwd=cwd, capture_output=True, text=True, env=env)
    if check and result.returncode:
        raise AssertionError(f"{args}: {result.stdout}\n{result.stderr}")
    return result


class AntigravityDelegation(unittest.TestCase):
    def test_target_settings_scope_shared_scripts_to_codex_and_antigravity(self):
        expected = {
            "delegate-implementation": {"git_state.py", "worktree.py"},
            "delegate-verification": {"git_state.py", "changes.py"},
            "codebase-cleanup-workflow": {"git_state.py", "workflow.py"},
        }
        for target in ("codex", "antigravity"):
            for skill, scripts in expected.items():
                settings = tomllib.loads((ROOT / f"targets/{target}/skills/{skill}/settings.toml").read_text())
                self.assertEqual(set(settings["shared_scripts"]), scripts)
                if target == "antigravity":
                    self.assertEqual(settings["target_scripts"], ["run_hydrogen.py"])
                else:
                    self.assertNotIn("target_scripts", settings)
        self.assertEqual(tomllib.loads((ROOT / "targets/antigravity/skills/delegate-exploration/settings.toml").read_text())["target_scripts"],
                         ["run_hydrogen.py"])
        self.assertTrue((ROOT / "targets/antigravity/scripts/run_hydrogen.py").is_file())
        for skill in expected:
            common = tomllib.loads((ROOT / f"targets/claude-code/skills/{skill}/settings.toml").read_text())
            self.assertFalse(expected[skill] & set(common.get("shared_scripts", [])))
        for filename in expected["delegate-implementation"] | expected["delegate-verification"] | expected["codebase-cleanup-workflow"]:
            self.assertTrue((ROOT / "scripts" / filename).is_file())

    def test_antigravity_instructions_pin_hydrogen_to_root_effort(self):
        for skill in ("delegate-implementation", "delegate-exploration", "delegate-verification", "codebase-cleanup-workflow"):
            document = (ROOT / f"targets/antigravity/skills/{skill}/execution.md").read_text()
            self.assertIn("run_hydrogen.py", document)
            self.assertIn("--root-model <選択中のRootモデル>", document)
            self.assertIn("--root-effort <Rootのeffort>", document)
            self.assertIn("標準Orchestrator", document)
            self.assertIn("起動しない", document)
        exploration = (ROOT / "targets/antigravity/skills/delegate-exploration/execution.md").read_text()
        self.assertIn("--mode plan", exploration)
        self.assertIn("--deny-workspace-writes", exploration)
        implementation = (ROOT / "targets/antigravity/skills/delegate-implementation/execution.md").read_text()
        self.assertIn("worktree.py prepare", implementation)
        self.assertIn("worktree.py diff", implementation)
        self.assertIn("worktree.py apply", implementation)

    def write_fake_agy(self, path):
        path.write_text("""#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys
if sys.argv[1:] == ["models"]:
    print(os.environ["FAKE_MODELS"])
else:
    Path(os.environ["FAKE_CAPTURE"]).write_text(json.dumps({"args": sys.argv[1:], "cwd": os.getcwd()}))
    print(json.dumps({"event": "init", "init": {"model": os.environ["FAKE_INIT_MODEL"]}}))
    print(json.dumps({"event": "result", "result": {"status": os.environ["FAKE_STATUS"], "response": os.environ["FAKE_RESPONSE"]}}))
""")
        path.chmod(0o755)

    def test_hydrogen_runner_passes_the_exact_variant_and_checks_stream_results(self):
        with TemporaryDirectory(prefix="antigravity-runner-") as temp:
            root = Path(temp)
            project = root / "project"
            project.mkdir()
            prompt = root / "prompt.md"
            prompt.write_text("Implement only the requested change.")
            fake_agy = root / "agy"
            self.write_fake_agy(fake_agy)
            capture = root / "capture.json"
            env = {
                **__import__("os").environ,
                "FAKE_MODELS": "gemini-4-hydrogen-low\ngemini-4-hydrogen-medium\ngemini-4-hydrogen-high\ngemini-4-hydrogen-xhigh",
                "FAKE_INIT_MODEL": "gemini-4-hydrogen-high",
                "FAKE_STATUS": "SUCCESS",
                "FAKE_RESPONSE": "verified",
                "FAKE_CAPTURE": str(capture),
            }
            runner = ROOT / "targets/antigravity/scripts/run_hydrogen.py"
            result = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                         "--root-model", "gemini-4-neon", "--root-effort", "high", "--mode", "plan",
                         "--deny-workspace-writes", "--cd", project, "--prompt-file", prompt, env=env)
            self.assertEqual(result.stdout.strip(), "verified")
            invocation = json.loads(capture.read_text())
            self.assertEqual(invocation["cwd"], str(project.resolve()))
            args = invocation["args"]
            self.assertEqual(args[:4], ["--model", "gemini-4-hydrogen-high", "--sandbox", "--mode"])
            self.assertEqual(args[4], "plan")
            self.assertIn("--output-format", args)
            self.assertEqual(args[args.index("--output-format") + 1], "stream-json")
            self.assertEqual(args[-2:], ["-p", prompt.read_text()])
            settings = json.loads(args[args.index("--settings") + 1])
            self.assertEqual(settings["permissions"]["deny"], [f"write_file({project.resolve()})"])

            for selected_root in ("gemini-4-carbon", "another-session-model"):
                with self.subTest(selected_root=selected_root):
                    result = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                 "--root-model", selected_root, "--root-effort", "high", "--cd", project,
                                 "--prompt-file", prompt, env=env)
                    self.assertIn(selected_root, result.stderr)
                    self.assertEqual(json.loads(capture.read_text())["args"][:2],
                                     ["--model", "gemini-4-hydrogen-high"])

            env["FAKE_MODELS"] = "gemini-4-hydrogen-low\ngemini-4-hydrogen-medium\ngemini-4-hydrogen-high"
            missing = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                          "--root-model", "gemini-4-neon", "--root-effort", "xhigh", "--cd", project,
                          "--prompt-file", prompt, env=env, check=False)
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("同じeffortが利用できません", missing.stderr)

            env["FAKE_MODELS"] += "\ngemini-4-hydrogen-xhigh"
            env["FAKE_INIT_MODEL"] = "gemini-4-hydrogen-high"
            wrong_model = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                              "--root-model", "gemini-4-neon", "--root-effort", "xhigh", "--cd", project,
                              "--prompt-file", prompt, env=env, check=False)
            self.assertNotEqual(wrong_model.returncode, 0)
            self.assertIn("指定variantで起動できません", wrong_model.stderr)

            env["FAKE_INIT_MODEL"] = "gemini-4-hydrogen-xhigh"
            env["FAKE_STATUS"] = "SOFT_DENY"
            soft_denied = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                              "--root-model", "gemini-4-neon", "--root-effort", "xhigh", "--cd", project,
                              "--prompt-file", prompt, env=env, check=False)
            self.assertNotEqual(soft_denied.returncode, 0)
            self.assertIn("委任が成功しませんでした", soft_denied.stderr)


    def make_repo(self, parent):
        repo = parent / "project"
        repo.mkdir()
        run("git", "init", "-q", cwd=repo)
        run("git", "config", "user.name", "test", cwd=repo)
        run("git", "config", "user.email", "test@example.invalid", cwd=repo)
        run("git", "-c", "user.name=test", "-c", "user.email=test@example.invalid",
            "-c", "commit.gpgSign=false", "commit", "-q", "--allow-empty", "-m", "initial", cwd=repo)
        return repo

    def test_antigravity_ready_requires_three_reviewers_for_the_exact_candidate(self):
        with TemporaryDirectory(prefix="antigravity-review-record-") as temp:
            root = Path(temp)
            repo = root / "project"
            repo.mkdir()
            record = root / "review-1" / "status.json"
            record.parent.mkdir()
            review = {
                "kind": "implementation-review",
                "status": "completed",
                "source_repository": str(repo),
                "source_head": "head-before-step", "diff_base": "head-before-step",
                "target_commit": None,
                "candidate_tree": "candidate-tree",
                "candidate_files": ["src/a.py", "tests/a_test.py"],
                "scope": "uncommitted candidate",
                "prompt_sha256": "a" * 64,
                "results": [
                    {"reviewer": reviewer, "status": "completed", "prompt_sha256": "a" * 64}
                    for reviewer in ("neon", "opus", "sol")
                ],
            }
            record.write_text(json.dumps(review))
            approved = {"tree": "candidate-tree", "working": "candidate-tree", "paths": ["src/a.py", "tests/a_test.py"]}
            workflow.check_review(record, "antigravity", repo, "head-before-step", approved)

            for changes, pattern in (
                ({"diff_base": "old-head"}, "diff_base"),
                ({"source_head": "old-head"}, "source_head"),
                ({"candidate_tree": "old-tree"}, "candidate_tree"),
            ):
                record.write_text(json.dumps(dict(review, **changes)))
                with self.assertRaisesRegex(ValueError, pattern):
                    workflow.check_review(record, "antigravity", repo, "head-before-step", approved)

            incomplete_hash = [dict(row) for row in review["results"]]
            del incomplete_hash[0]["prompt_sha256"]
            record.write_text(json.dumps(dict(review, results=incomplete_hash)))
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                workflow.check_review(record, "antigravity", repo, "head-before-step", approved)
            record.write_text(json.dumps(dict(review, results=review["results"][:2])))
            with self.assertRaisesRegex(ValueError, "3人"):
                workflow.check_review(record, "antigravity", repo, "head-before-step", approved)

            narrowed = dict(review, candidate_files=["src/a.py"])
            record.write_text(json.dumps(narrowed))
            with self.assertRaisesRegex(ValueError, "候補全体"):
                workflow.check_review(record, "antigravity", repo, "head-before-step", approved)

            record.write_text(json.dumps(review))
            with self.assertRaisesRegex(ValueError, "Codex"):
                workflow.check_review(record, "codex", repo, "head-before-step", approved)

            # Codex の新形式（run_dir 直下に review.json・status.json）と旧形式（review-1 配下に status.json）の両方を受け付ける
            codex_new = root / "codex-new"
            codex_new.mkdir()
            codex_review = {
                "kind": "implementation-review", "repo": str(repo), "head": "head-before-step",
                "staged": "candidate-tree", "working": "candidate-tree", "live": True,
            }
            (codex_new / "review.json").write_text(json.dumps(codex_review))
            (codex_new / "status.json").write_text(json.dumps({"sol": True}))
            workflow.check_review(codex_new, "codex", repo, "head-before-step", approved)

            codex_legacy_attempt = codex_new / "review-1"
            codex_legacy_attempt.mkdir()
            (codex_legacy_attempt / "status.json").write_text(json.dumps({"terra": True}))
            workflow.check_review(codex_legacy_attempt, "codex", repo, "head-before-step", approved)

    def test_cleanup_requires_full_checks_and_three_person_review_before_commit(self):
        with TemporaryDirectory(prefix="antigravity-cleanup-gate-") as temp:
            root = Path(temp)
            repo = self.make_repo(root)
            skills = root / "agent-skills"
            (skills / "scripts").mkdir(parents=True)
            (skills / ".agent-skills-root").write_text("test\n")
            for name in ("git_state.py", "workflow.py"):
                shutil.copy2(ROOT / "scripts" / name, skills / "scripts" / name)
            workflow_path = skills / "scripts/workflow.py"
            command = [sys.executable, "-I", "-S", "-B", str(workflow_path)]
            started = run(*command, "start", "review-gate", "--client", "antigravity", "--steps", "1", "--cd", repo, cwd=repo)
            run_dir = Path(started.stdout.strip())
            baseline = run_dir / "baseline.json"
            baseline.write_text(json.dumps({"unit": {"status": "passed"}}))
            run(*command, "baseline", run_dir, baseline, cwd=repo)
            run(*command, "begin", run_dir, "1", cwd=repo)

            changed = repo / "src.py"
            changed.write_text("value = 1\n")
            run("git", "add", "--", changed, cwd=repo)
            candidate = run(*command, "candidate", run_dir, "--path", "src.py", cwd=repo)
            tree = candidate.stdout.strip()
            checks = run_dir / "checks.json"
            checks.write_text(json.dumps({"tree": tree, "checks": {"unit": {"status": "passed"}}}))
            status = run_dir / "status.json"
            source_head = json.loads((run_dir / "progress.json").read_text())["head"]
            record = {
                "kind": "implementation-review", "status": "completed",
                "source_repository": str(repo.resolve()), "source_head": source_head,
                "diff_base": source_head, "target_commit": None,
                "candidate_tree": tree, "candidate_files": ["src.py"],
                "scope": "candidate", "prompt_sha256": "b" * 64,
                "results": [
                    {"reviewer": reviewer, "status": "completed", "prompt_sha256": "b" * 64}
                    for reviewer in ("neon", "opus", "sol")
                ],
            }
            status.write_text(json.dumps(dict(record, results=record["results"][:2])))
            note = "採用: src.pyの根拠と挙動を確認"
            unavailable_checks = run_dir / "unavailable-checks.json"
            unavailable_checks.write_text(json.dumps({"tree": tree, "checks": {
                "unit": {"status": "unavailable", "reason": "実行環境がない"}
            }}))
            unavailable = run(*command, "ready", run_dir, unavailable_checks, "--review", "completed",
                              "--review-record", status, "--delegated", "--note", note, cwd=repo, check=False)
            self.assertNotEqual(unavailable.returncode, 0)
            self.assertIn("変更前に成功", unavailable.stderr)

            incomplete = run(*command, "ready", run_dir, checks, "--review", "completed", "--review-record", status,
                             "--delegated", "--note", note, cwd=repo, check=False)
            self.assertNotEqual(incomplete.returncode, 0)
            self.assertIn("3人", incomplete.stderr)

            status.write_text(json.dumps(dict(record, candidate_files=["unreviewed.py"])))
            narrowed = run(*command, "ready", run_dir, checks, "--review", "completed", "--review-record", status,
                           "--delegated", "--note", note, cwd=repo, check=False)
            self.assertNotEqual(narrowed.returncode, 0)
            self.assertIn("候補", narrowed.stderr)

            status.write_text(json.dumps(record))
            ready = run(*command, "ready", run_dir, checks, "--review", "completed", "--review-record", status,
                        "--delegated", "--note", note, cwd=repo)
            self.assertIn("検証とレビュー", ready.stdout)
            state = json.loads((run_dir / "progress.json").read_text())
            self.assertEqual(state["steps"]["1"]["review_record"], str(status))
            run("git", "--literal-pathspecs", "commit", "--only", "-m", "step 1", "--", "src.py", cwd=repo)
            run(*command, "--resume", run_dir, cwd=repo)
            final = json.loads((run_dir / "progress.json").read_text())
            self.assertEqual(final["steps"]["1"]["status"], "完了")
            self.assertEqual(final["head"], run("git", "rev-parse", "HEAD", cwd=repo).stdout.strip())

    def test_cleanup_workflow_is_client_scoped_and_resumes_with_steps(self):
        with TemporaryDirectory(prefix="antigravity-delegation-") as temp:
            root = Path(temp)
            repo = self.make_repo(root)
            skills = root / "agent-skills"
            (skills / "scripts").mkdir(parents=True)
            (skills / ".agent-skills-root").write_text("test\n")
            for name in ("git_state.py", "workflow.py"):
                shutil.copy2(ROOT / "scripts" / name, skills / "scripts" / name)
            workflow = skills / "scripts/workflow.py"
            started = run(sys.executable, "-I", "-S", "-B", workflow, "start", "--client", "antigravity",
                          "--steps", "1,3", "smoke", "--cd", repo, cwd=repo)
            run_dir = Path(started.stdout.strip())
            state = json.loads((run_dir / "progress.json").read_text())
            self.assertEqual(run_dir.parent.name, "antigravity")
            self.assertEqual(state["client"], "antigravity")
            self.assertEqual(list(state["steps"]), ["1", "3"])
            self.assertEqual(state["branch"].split("/", 1)[0], "antigravity")

            resumed = run(sys.executable, "-I", "-S", "-B", workflow, "--resume", run_dir, cwd=repo)
            self.assertIn("progress.json", resumed.stdout)
            self.assertEqual(json.loads((run_dir / "progress.json").read_text()), state)
            self.assertEqual(run("git", "branch", "--show-current", cwd=repo).stdout.strip(), state["branch"])

    def test_cleanup_codex_default_path_and_subcommand_resume_are_unchanged(self):
        with TemporaryDirectory(prefix="codex-delegation-") as temp:
            root = Path(temp)
            repo = self.make_repo(root)
            skills = root / "agent-skills"
            (skills / "scripts").mkdir(parents=True)
            (skills / ".agent-skills-root").write_text("test\n")
            for name in ("git_state.py", "workflow.py"):
                shutil.copy2(ROOT / "scripts" / name, skills / "scripts" / name)
            workflow = skills / "scripts/workflow.py"
            started = run(sys.executable, "-I", "-S", "-B", workflow, "start", "--steps", "5", "smoke",
                          "--cd", repo, cwd=repo)
            run_dir = Path(started.stdout.strip())
            state = json.loads((run_dir / "progress.json").read_text())
            self.assertEqual(run_dir.parent.name, "codex")
            self.assertEqual(state["client"], "codex")
            self.assertTrue(state["branch"].startswith("codex/codebase-cleanup/"))
            resumed = run(sys.executable, "-I", "-S", "-B", workflow, "resume", run_dir, cwd=repo)
            self.assertIn("progress.json", resumed.stdout)


if __name__ == "__main__":
    unittest.main()
