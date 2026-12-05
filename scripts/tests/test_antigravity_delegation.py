"""全製品共通の委任・進捗スクリプトと Antigravity の Hydrogen 委任を確認する。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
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
    def test_shared_scripts_and_hydrogen_reference_are_unified(self):
        expected = {
            "delegate-implementation": {"git_state.py", "worktree.py"},
            "delegate-verification": {"git_state.py", "changes.py"},
            "codebase-cleanup-workflow": {"git_state.py", "omni_review.py", "workflow.py"},
        }
        for skill, scripts in expected.items():
            meta = tomllib.loads((ROOT / f"skills/{skill}/definition.md").read_text().split("+++\n", 2)[1])
            self.assertEqual(set(meta["shared_scripts"]), scripts)
            for filename in scripts:
                self.assertTrue((ROOT / "scripts" / filename).is_file())
            for target in ("claude-code", "codex", "antigravity"):
                settings = tomllib.loads((ROOT / f"targets/{target}/skills/{skill}/settings.toml").read_text())
                self.assertFalse(scripts & set(settings.get("shared_scripts", [])))
                if target == "antigravity":
                    self.assertEqual(settings["target_scripts"], ["run_hydrogen.py"])
                    self.assertEqual(settings["target_references"], ["hydrogen.md"])
        exploration = tomllib.loads((ROOT / "targets/antigravity/skills/delegate-exploration/settings.toml").read_text())
        self.assertEqual(exploration["target_scripts"], ["run_hydrogen.py"])
        self.assertEqual(exploration["target_references"], ["hydrogen.md"])
        self.assertTrue((ROOT / "targets/antigravity/scripts/run_hydrogen.py").is_file())
        self.assertTrue((ROOT / "targets/antigravity/references/hydrogen.md").is_file())

    def test_antigravity_instructions_pin_hydrogen_to_root_effort(self):
        hydrogen_doc = (ROOT / "targets/antigravity/references/hydrogen.md").read_text()
        self.assertIn("標準 Orchestrator", hydrogen_doc)
        self.assertIn("二重起動しない", hydrogen_doc)
        self.assertIn("gemini-4-hydrogen-<Rootのeffort>", hydrogen_doc)
        for skill in ("delegate-implementation", "delegate-exploration", "delegate-verification", "codebase-cleanup-workflow"):
            document = (ROOT / f"targets/antigravity/skills/{skill}/execution.md").read_text()
            self.assertTrue(document.startswith("## Antigravity での実行\n"))
            self.assertIn("scripts/run_hydrogen.py", document)
            self.assertIn("references/hydrogen.md", document)
            self.assertIn("--root-model <選択中のRootモデル>", document)
            self.assertIn("--root-effort <Rootのeffort>", document)
        exploration = (ROOT / "targets/antigravity/skills/delegate-exploration/execution.md").read_text()
        self.assertIn("--mode plan", exploration)
        self.assertIn("--deny-workspace-writes", exploration)
        implementation = (ROOT / "targets/antigravity/skills/delegate-implementation/execution.md").read_text()
        self.assertIn("scripts/worktree.py prepare --product antigravity", implementation)
        self.assertIn("scripts/worktree.py diff", implementation)
        self.assertIn("scripts/worktree.py apply", implementation)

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
                **os.environ,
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

    def test_unified_workflow_review_gate_for_all_clients(self):
        with TemporaryDirectory(prefix="unified-review-gate-") as temp:
            root = Path(temp)
            repo = root / "project"
            repo.mkdir()
            approved = {"tree": "candidate-tree", "working": "candidate-tree", "paths": ["src/a.py", "tests/a_test.py"]}
            for client, team in (
                ("claude-code", ["opus"]),
                ("codex", ["sol", "opus"]),
                ("antigravity", ["neon", "opus", "sol"]),
            ):
                with self.subTest(client=client):
                    record_dir = root / f"review-{client}"
                    record_dir.mkdir()
                    review = {
                        "product": client,
                        "kind": "implementation-review",
                        "status": "completed",
                        "reviewers": team,
                        "source_repository": str(repo),
                        "source_head": "head-before-step",
                        "diff_base": "head-before-step",
                        "target_commit": None,
                        "candidate_tree": "candidate-tree",
                        "candidate_files": ["src/a.py", "tests/a_test.py"],
                        "scope": "uncommitted candidate",
                        "prompt_sha256": "a" * 64,
                        "results": [
                            {"reviewer": reviewer, "status": "completed", "prompt_sha256": "a" * 64}
                            for reviewer in team
                        ],
                    }
                    (record_dir / "status.json").write_text(json.dumps(review))
                    workflow.check_review(record_dir, client, repo, "head-before-step", approved)

                    # 別製品の結果は拒否される
                    other = "codex" if client != "codex" else "claude-code"
                    with self.assertRaisesRegex(ValueError, "product"):
                        workflow.check_review(record_dir, other, repo, "head-before-step", approved)

                    for changes, pattern in (
                        ({"diff_base": "old-head"}, "diff_base"),
                        ({"source_head": "old-head"}, "source_head"),
                        ({"candidate_tree": "old-tree"}, "candidate_tree"),
                    ):
                        (record_dir / "status.json").write_text(json.dumps(dict(review, **changes)))
                        with self.assertRaisesRegex(ValueError, pattern):
                            workflow.check_review(record_dir, client, repo, "head-before-step", approved)

                    # SHA-256 欠落・担当不足・対象ファイル絞り込みはすべて拒否
                    incomplete_hash = [dict(row) for row in review["results"]]
                    del incomplete_hash[0]["prompt_sha256"]
                    (record_dir / "status.json").write_text(json.dumps(dict(review, results=incomplete_hash)))
                    with self.assertRaisesRegex(ValueError, "SHA-256"):
                        workflow.check_review(record_dir, client, repo, "head-before-step", approved)

                    (record_dir / "status.json").write_text(json.dumps(dict(review, candidate_files=["src/a.py"])))
                    with self.assertRaisesRegex(ValueError, "候補全体"):
                        workflow.check_review(record_dir, client, repo, "head-before-step", approved)

    def test_cleanup_requires_full_checks_and_review_before_commit(self):
        with TemporaryDirectory(prefix="unified-cleanup-gate-") as temp:
            root = Path(temp)
            repo = self.make_repo(root)
            skills = root / "agent-skills"
            (skills / "scripts").mkdir(parents=True)
            (skills / ".agent-skills-root").write_text("test\n")
            for name in ("git_state.py", "omni_review.py", "workflow.py"):
                shutil.copy2(ROOT / "scripts" / name, skills / "scripts" / name)
            workflow_path = skills / "scripts/workflow.py"
            command = [sys.executable, "-I", "-S", "-B", str(workflow_path)]
            started = run(*command, "start", "review-gate", "--product", "claude-code", "--steps", "1", "--cd", repo, cwd=repo)
            run_dir = Path(started.stdout.strip())
            self.assertEqual(run_dir.parent.name, "claude-code")
            baseline = run_dir / "baseline.json"
            baseline.write_text(json.dumps({"unit": {"status": "passed"}}))
            run(*command, "baseline", run_dir, baseline, cwd=repo)
            invalid_team = run(*command, "begin", run_dir, "1", "--team", "unknown-reviewer", cwd=repo, check=False)
            self.assertEqual(invalid_team.returncode, 2)
            run(*command, "begin", run_dir, "1", "--team", "opus", "--team", "sol", cwd=repo)

            changed = repo / "src.py"
            changed.write_text("value = 1\n")
            run("git", "add", "--", changed, cwd=repo)
            candidate = run(*command, "candidate", run_dir, "--path", "src.py", cwd=repo)
            tree = candidate.stdout.strip()
            checks = run_dir / "checks.json"
            checks.write_text(json.dumps({"tree": tree, "checks": {"unit": {"status": "passed"}}}))
            review_dir = run_dir / "review-run"
            review_dir.mkdir()
            status = review_dir / "status.json"
            source_head = json.loads((run_dir / "progress.json").read_text())["head"]
            record = {
                "product": "claude-code",
                "kind": "implementation-review",
                "status": "completed",
                "reviewers": ["opus", "sol"],
                "source_repository": str(repo.resolve()),
                "source_head": source_head,
                "diff_base": source_head,
                "target_commit": None,
                "candidate_tree": tree,
                "candidate_files": ["src.py"],
                "scope": "candidate",
                "prompt_sha256": "b" * 64,
                "results": [
                    {"reviewer": reviewer, "status": "completed", "prompt_sha256": "b" * 64}
                    for reviewer in ("opus", "sol")
                ],
            }
            status.write_text(json.dumps(dict(record, results=record["results"][:1])))
            note = "採用: src.pyの根拠と挙動を確認"
            unavailable_checks = run_dir / "unavailable-checks.json"
            unavailable_checks.write_text(json.dumps({"tree": tree, "checks": {
                "unit": {"status": "unavailable", "reason": "実行環境がない"}
            }}))
            unavailable = run(*command, "ready", run_dir, unavailable_checks, "--review", "completed",
                              "--review-record", review_dir, "--delegated", "--note", note, cwd=repo, check=False)
            self.assertNotEqual(unavailable.returncode, 0)
            self.assertIn("変更前に成功", unavailable.stderr)

            incomplete = run(*command, "ready", run_dir, checks, "--review", "completed", "--review-record", review_dir,
                             "--delegated", "--note", note, cwd=repo, check=False)
            self.assertNotEqual(incomplete.returncode, 0)
            self.assertIn("全員の結果が揃っていません", incomplete.stderr)

            status.write_text(json.dumps(dict(record, candidate_files=["unreviewed.py"])))
            narrowed = run(*command, "ready", run_dir, checks, "--review", "completed", "--review-record", review_dir,
                           "--delegated", "--note", note, cwd=repo, check=False)
            self.assertNotEqual(narrowed.returncode, 0)
            self.assertIn("候補", narrowed.stderr)

            unavailable_review = run(*command, "ready", run_dir, checks, "--review", "unavailable",
                                     "--note", "未応答", cwd=repo, check=False)
            self.assertNotEqual(unavailable_review.returncode, 0)
            self.assertIn("未完了", unavailable_review.stderr)

            status.write_text(json.dumps(dict(record, reviewers=["opus"], results=record["results"][:1])))
            shrunk_team = run(*command, "ready", run_dir, checks, "--review", "completed",
                              "--review-record", review_dir, "--note", note, cwd=repo, check=False)
            self.assertNotEqual(shrunk_team.returncode, 0)
            self.assertIn("予定担当と一致しません", shrunk_team.stderr)

            status.write_text(json.dumps(record))
            ready = run(*command, "ready", run_dir, checks, "--review", "completed", "--review-record", review_dir,
                        "--delegated", "--note", note, cwd=repo)
            self.assertIn("検証とレビュー", ready.stdout)
            run("git", "--literal-pathspecs", "commit", "--only", "-m", "step 1", "--", "src.py", cwd=repo)
            run(*command, "resume", run_dir, cwd=repo)
            final = json.loads((run_dir / "progress.json").read_text())
            self.assertEqual(final["steps"]["1"]["status"], "完了")
            self.assertEqual(final["head"], run("git", "rev-parse", "HEAD", cwd=repo).stdout.strip())

    def test_cleanup_workflow_is_client_scoped_and_resumes_with_steps(self):
        for client in ("claude-code", "codex", "antigravity"):
            with self.subTest(client=client), TemporaryDirectory(prefix=f"{client}-delegation-") as temp:
                root = Path(temp)
                repo = self.make_repo(root)
                skills = root / "agent-skills"
                (skills / "scripts").mkdir(parents=True)
                (skills / ".agent-skills-root").write_text("test\n")
                for name in ("git_state.py", "omni_review.py", "workflow.py"):
                    shutil.copy2(ROOT / "scripts" / name, skills / "scripts" / name)
                wf = skills / "scripts/workflow.py"
                started = run(sys.executable, "-I", "-S", "-B", wf, "start", "--product", client,
                              "--steps", "1,3", "smoke", "--cd", repo, cwd=repo)
                run_dir = Path(started.stdout.strip())
                state = json.loads((run_dir / "progress.json").read_text())
                self.assertEqual(run_dir.parent.name, client)
                self.assertEqual(state["product"], client)
                self.assertEqual(list(state["steps"]), ["1", "3"])
                self.assertTrue(state["branch"].startswith(f"{client}/codebase-cleanup/"))
                resumed = run(sys.executable, "-I", "-S", "-B", wf, "resume", run_dir, cwd=repo)
                self.assertIn("progress.json", resumed.stdout)
                self.assertEqual(json.loads((run_dir / "progress.json").read_text()), state)

    def test_worktree_and_changes_support_product_scoping_link_deps_and_snap(self):
        with TemporaryDirectory(prefix="delegation-scripts-") as temp:
            root = Path(temp)
            repo = self.make_repo(root)
            (repo / ".gitignore").write_text("node_modules/\ntarget/\n")
            (repo / "node_modules").mkdir()
            (repo / "node_modules/pkg.txt").write_text("dep\n")
            (repo / "packages/web/node_modules").mkdir(parents=True)
            (repo / "packages/web/package.json").write_text('{"name":"web"}\n')
            (repo / "packages/web/node_modules/nested.txt").write_text("nested\n")
            (repo / "target").mkdir()
            (repo / "target/build.out").write_text("artifact\n")
            (repo / "AGENTS.md").write_text("project rule\n")
            (repo / "app.py").write_text("x = 1\n")
            run("git", "add", ".gitignore", "AGENTS.md", "app.py", "packages/web/package.json", cwd=repo)
            run("git", "commit", "-qm", "add files", cwd=repo)

            skills = root / "agent-skills"
            (skills / "scripts").mkdir(parents=True)
            (skills / ".agent-skills-root").write_text("test\n")
            for name in ("git_state.py", "worktree.py", "changes.py"):
                shutil.copy2(ROOT / "scripts" / name, skills / "scripts" / name)

            wt = skills / "scripts/worktree.py"
            wt_run = Path(run(sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "claude-code",
                              "--cd", repo, "--link-deps", "--include-instructions",
                              "--lock-command", "/tmp/locked.sh", cwd=repo).stdout.strip())
            self.assertEqual(wt_run.parent.name, "claude-code")
            self.assertTrue((wt_run / "worktree/node_modules").is_symlink())
            self.assertTrue((wt_run / "worktree/packages/web/node_modules").is_symlink())
            self.assertFalse((wt_run / "worktree/target").exists())
            prompt_text = (wt_run / "prompt.md").read_text()
            self.assertIn("project rule", prompt_text)
            self.assertIn("/tmp/locked.sh", prompt_text)
            (wt_run / "worktree/app.py").write_text("x = 2\n")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", wt_run, cwd=repo)
            self.assertNotIn("node_modules", (wt_run / "diff.patch").read_text())
            # 未反映の通常 cleanup はエラー終了コード 2、--discard で破棄可能
            self.assertEqual(run(sys.executable, "-I", "-S", "-B", wt, "cleanup", wt_run, cwd=repo, check=False).returncode, 2)
            run(sys.executable, "-I", "-S", "-B", wt, "cleanup", "--discard", wt_run, cwd=repo)
            self.assertFalse((wt_run / "worktree").exists())

            ch = skills / "scripts/changes.py"
            ch_run = Path(run(sys.executable, "-I", "-S", "-B", ch, "prepare", "--product", "codex",
                              "--cd", repo, cwd=repo).stdout.strip())
            self.assertEqual(ch_run.parent.name, "codex")
            (repo / "app.py").write_text("x = 3\n")
            # 変化ありは 1、エラー（存在しないフォルダ等）は 2 で区別できる
            self.assertEqual(run(sys.executable, "-I", "-S", "-B", ch, "check", ch_run, cwd=repo, check=False).returncode, 1)
            self.assertEqual(run(sys.executable, "-I", "-S", "-B", ch, "check", root / "missing", cwd=repo, check=False).returncode, 2)
            run(sys.executable, "-I", "-S", "-B", ch, "snap", ch_run, cwd=repo)
            self.assertEqual(run(sys.executable, "-I", "-S", "-B", ch, "check", ch_run, cwd=repo).returncode, 0)


if __name__ == "__main__":
    unittest.main()
