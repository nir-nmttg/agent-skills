"""全製品共通の委任・進捗スクリプトと Antigravity のサブエージェント委任を確認する。"""
import importlib.util
import json
import os
from pathlib import Path
import re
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
    def test_shared_scripts_and_antigravity_agents_are_unified(self):
        expected = {
            "delegate-verification": {"git_state.py", "changes.py"},
            "refactor-codebase": {"git_state.py", "review_config.py", "workflow.py"},
        }
        expected_ag_agents = {
            "delegate-exploration": ["delegate-explorer.md"],
            "delegate-implementation": ["delegate-implementer.md"],
            "delegate-verification": ["delegate-checker.md"],
        }
        for skill, scripts in expected.items():
            meta = tomllib.loads((ROOT / f"skills/{skill}/definition.md").read_text().split("+++\n", 2)[1])
            self.assertEqual(set(meta["shared_scripts"]), scripts)
            for filename in scripts:
                self.assertTrue((ROOT / "scripts" / filename).is_file())
            for target in ("claude-code", "codex", "antigravity"):
                settings_path = ROOT / f"targets/{target}/skills/{skill}/settings.toml"
                settings = tomllib.loads(settings_path.read_text()) if settings_path.is_file() else {}
                self.assertFalse(scripts & set(settings.get("shared_scripts", [])))
                if target == "antigravity":
                    self.assertNotIn("target_scripts", settings)
                    self.assertNotIn("target_references", settings)
        impl_meta = tomllib.loads((ROOT / "skills/delegate-implementation/definition.md").read_text().split("+++\n", 2)[1])
        self.assertNotIn("shared_scripts", impl_meta)
        self.assertNotIn("host_commands", impl_meta)
        for target in ("claude-code", "codex"):
            impl_settings = tomllib.loads((ROOT / f"targets/{target}/skills/delegate-implementation/settings.toml").read_text())
            self.assertTrue({"git_state.py", "worktree.py"}.issubset(set(impl_settings["shared_scripts"])))
            self.assertEqual(impl_settings["host_commands"], ["scripts/worktree.py"])
        for skill, agents in expected_ag_agents.items():
            settings = tomllib.loads((ROOT / f"targets/antigravity/skills/{skill}/settings.toml").read_text())
            self.assertEqual(settings["agents"], agents)
            self.assertNotIn("shared_scripts", settings)
            self.assertNotIn("host_commands", settings)
            for agent in agents:
                self.assertTrue((ROOT / "targets/antigravity/agents" / agent).is_file())
        self.assertFalse((ROOT / "targets/antigravity/scripts/run_hydrogen.py").exists())
        self.assertFalse((ROOT / "targets/antigravity/references/hydrogen.md").exists())

    def test_antigravity_instructions_use_tiered_custom_subagents(self):
        expected_models = {
            "delegate-explorer": "flash",
            "delegate-checker": "flash",
            "delegate-implementer": "pro",
        }
        expected_tools = {
            "delegate-explorer": ["read_file", "run_command", "manage_task", "send_message"],
            "delegate-checker": ["read_file", "run_command", "manage_task", "send_message"],
            "delegate-implementer": ["read_file", "edit_file", "write_file", "run_command", "manage_task", "send_message"],
        }
        for agent_name, tools in expected_tools.items():
            src_path = ROOT / f"targets/antigravity/agents/{agent_name}.md"
            src_text = src_path.read_text(encoding="utf-8")
            src_frontmatter = src_text.split("---\n", 2)[1]
            self.assertIn(f"name: {agent_name}\n", src_frontmatter)
            self.assertIsNone(
                re.search(r'(?m)^["\']?(?:model|effort|model_reasoning_effort)["\']?\s*:', src_frontmatter),
                src_path,
            )
            self.assertIn("subagent: true\n", src_frontmatter)
            self.assertIn("mainAgent: false\n", src_frontmatter)
            self.assertIn("commandExecutionPolicy: sandbox\n", src_frontmatter)
            self.assertIn("--no-optional-locks", src_text)
            listed_tools = re.findall(r"(?m)^  - ([a-z_]+)$", src_frontmatter)
            self.assertEqual(listed_tools, tools)
            if agent_name != "delegate-implementer":
                self.assertNotIn("write_file", listed_tools)
                self.assertNotIn("edit_file", listed_tools)

            dist_path = ROOT / f"dist/antigravity/agents/{agent_name}.md"
            dist_text = dist_path.read_text(encoding="utf-8")
            dist_frontmatter = dist_text.split("---\n", 2)[1]
            self.assertIn(f"name: {agent_name}\n", dist_frontmatter)
            self.assertIn(f"model: {expected_models[agent_name]}\n", dist_frontmatter)
            self.assertIn("subagent: true\n", dist_frontmatter)
            self.assertIn("mainAgent: false\n", dist_frontmatter)

        for skill, agent_name, expected_ws, expected_tier in (
            ("delegate-exploration", "delegate-explorer", "inherit", "flash"),
            ("delegate-implementation", "delegate-implementer", "branch", "pro"),
            ("delegate-verification", "delegate-checker", "inherit", "flash"),
        ):
            src_doc = (ROOT / f"targets/antigravity/skills/{skill}/execution.md").read_text(encoding="utf-8")
            self.assertTrue(src_doc.startswith("## Antigravity での実行\n"))
            self.assertIn("invoke_subagent", src_doc)
            self.assertIn(f'TypeName: "{agent_name}"', src_doc)
            self.assertIn(f'Workspace: "{expected_ws}"', src_doc)
            self.assertIn(f"定義の `{{{{agent_model:{agent_name}}}}}` を使うため `Model` 引数は省略する", src_doc)
            self.assertNotIn('Model: "inherit"', src_doc)
            self.assertIn("ワークスペース外", src_doc)
            self.assertNotIn("agent-skills hydrogen", src_doc)
            self.assertNotIn("references/hydrogen.md", src_doc)

            dist_doc = (ROOT / f"dist/antigravity/skills/{skill}/SKILL.md").read_text(encoding="utf-8")
            self.assertIn("## Antigravity での実行\n", dist_doc)
            self.assertIn("invoke_subagent", dist_doc)
            self.assertIn(f'TypeName: "{agent_name}"', dist_doc)
            self.assertIn(f'Workspace: "{expected_ws}"', dist_doc)
            self.assertIn(f"定義の `{expected_tier}` を使うため `Model` 引数は省略する", dist_doc)
            self.assertNotIn('Model: "inherit"', dist_doc)
            self.assertNotRegex(dist_doc, r"\{\{agent[-_]")

        implementation = (ROOT / "targets/antigravity/skills/delegate-implementation/execution.md").read_text(encoding="utf-8")
        self.assertIn("manage_subagents", implementation)
        self.assertIn("workspaceUris", implementation)
        self.assertIn("send_message", implementation)
        self.assertIn("recovery.md", implementation)
        self.assertIn("--untracked-files=all", implementation)
        self.assertIn("--no-ext-diff --no-textconv --src-prefix=a/ --dst-prefix=b/", implementation)
        self.assertIn("破棄すると決めた場合", implementation)
        self.assertNotIn("agent-skills worktree", implementation)

        verification = (ROOT / "targets/antigravity/skills/delegate-verification/execution.md").read_text(encoding="utf-8")
        self.assertIn("agent-skills changes snap", verification)
        self.assertIn("agent-skills changes check <実行フォルダ>", verification)
        self.assertIn("/tmp", verification)
        self.assertNotIn("$TMPDIR", verification)
        self.assertIn("send_message", verification)
        checker = (ROOT / "targets/antigravity/agents/delegate-checker.md").read_text(encoding="utf-8")
        self.assertNotIn("$TMPDIR", checker)

        refactor = (ROOT / "targets/antigravity/skills/refactor-codebase/execution.md").read_text(encoding="utf-8")
        self.assertTrue(refactor.startswith("## Antigravity での実行\n"))
        self.assertIn("delegate-implementation", refactor)
        self.assertNotIn("agent-skills hydrogen", refactor)
        self.assertNotIn("references/hydrogen.md", refactor)

    def test_delegation_wording_and_apply_cleanup_across_products(self):
        old_phrases = ("短い修正も含めて", "短い編集や短いテストも含めて", "単体テスト1件から")
        for skill in ("delegate-implementation", "delegate-verification", "delegate-exploration", "refactor-codebase"):
            for filename in ("settings.toml", "execution.md"):
                path = ROOT / f"targets/antigravity/skills/{skill}/{filename}"
                if not path.exists():
                    continue
                content = path.read_text(encoding="utf-8")
                for phrase in old_phrases:
                    self.assertNotIn(phrase, content, f"{path} に旧文言が残っています: {phrase}")

        verify_exec = (ROOT / "targets/antigravity/skills/delegate-verification/execution.md").read_text(encoding="utf-8")
        self.assertIn("短い出力で成否が分かる確認は Root", verify_exec)
        refactor_exec = (ROOT / "targets/antigravity/skills/refactor-codebase/execution.md").read_text(encoding="utf-8")
        self.assertIn("[--delegated]", refactor_exec)
        self.assertIn("実装を委任した工程のみ `--delegated` を付ける", refactor_exec)

        expected_apply = {
            "claude-code": '"${CLAUDE_SKILL_DIR}/scripts/worktree.py" apply <実行フォルダ>',
            "codex": "agent-skills worktree apply <実行フォルダ>",
        }
        for product, snippet in expected_apply.items():
            exec_text = (ROOT / f"targets/{product}/skills/delegate-implementation/execution.md").read_text(encoding="utf-8")
            self.assertIn(snippet, exec_text, f"{product} の execution.md に {snippet} がありません")
            self.assertNotIn("--cleanup", exec_text)

    def test_worker_marker_and_denial_contract_match_across_runners_and_rules(self):
        rp_spec = importlib.util.spec_from_file_location("review_providers", ROOT / "scripts/review_providers.py")
        review_providers = importlib.util.module_from_spec(rp_spec)
        rp_spec.loader.exec_module(review_providers)
        ac_spec = importlib.util.spec_from_file_location("agy_client", ROOT / "scripts/agy_client.py")
        agy_client = importlib.util.module_from_spec(ac_spec)
        ac_spec.loader.exec_module(agy_client)

        marker = review_providers.AGY_WORKER_HEADER.splitlines()[0]
        self.assertEqual(marker, "[AGENT_SKILLS_WORKER_MODE]")
        passive_rules = (ROOT / "rules/passive-skills.md").read_text(encoding="utf-8")
        self.assertIn(marker, passive_rules)
        self.assertIn("カスタムサブエージェント", passive_rules)
        self.assertEqual(agy_client.AGY_STDERR_DENIAL_RE.pattern, review_providers.AGY_STDERR_DENIAL_RE.pattern)
        self.assertEqual(agy_client.AGY_STDERR_DENIAL_RE.flags, review_providers.AGY_STDERR_DENIAL_RE.flags)
        sample_denied = [{"action": "write_file", "display_name": "Edit"}, {"action": "read_file"}, "raw"]
        self.assertEqual(
            agy_client.format_denied_actions(sample_denied),
            review_providers._format_denied_actions(sample_denied),
        )
        # agy_client のエッジケース（ANSI 除去・不正 UTF-8・モデル一覧・JSONL 解析・非リスト型 denied_actions 正規化）
        self.assertEqual(agy_client.strip_ansi(b"\x1b[32mgemini-4-carbon-high\x1b[0m"), "gemini-4-carbon-high")
        self.assertEqual(
            agy_client.parse_agy_model_list(b"\xff\xfe\n\x1b[32mgemini-4-carbon-high\x1b[0m\tGemini 4 Carbon\n"),
            {"\ufffd\ufffd", "gemini-4-carbon-high"},
        )
        self.assertEqual(
            agy_client.parse_json_lines(b'\xff\xfe\nnot json\n{"event":"init"}\n[]\n'),
            [{"event": "init"}],
        )
        self.assertEqual(agy_client.normalize_denied_actions({"action": "write_file"}), [{"action": "write_file"}])
        self.assertEqual(agy_client.normalize_denied_actions(None), [])
        self.assertTrue(agy_client.AGY_STDERR_DENIAL_RE.search("tool call auto-denied by policy"))
        self.assertTrue(agy_client.AGY_STEP_PERMISSION_ERROR_RE.search("Matches user-configured deny rule."))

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
                ("codex", ["astra", "opus"]),
                ("antigravity", ["carbon", "opus", "astra"]),
            ):
                with self.subTest(client=client):
                    record_dir = root / f"review-{client}"
                    record_dir.mkdir()
                    review = {
                        "product": client,
                        "kind": "review-changes",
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
            for name in ("git_state.py", "review_config.py", "workflow.py"):
                shutil.copy2(ROOT / "scripts" / name, skills / "scripts" / name)
            xdg_cfg = root / "xdg-config"
            cfg_file = xdg_cfg / "agent-skills/reviews/claude-code.json"
            cfg_file.parent.mkdir(parents=True)
            cfg_file.write_text(json.dumps({"version": 1, "plan": ["opus", "astra"], "diff": ["opus", "astra"]}))
            wf_env = {**os.environ, "XDG_CONFIG_HOME": str(xdg_cfg)}
            workflow_path = skills / "scripts/workflow.py"
            command = [sys.executable, "-I", "-S", "-B", str(workflow_path)]
            started = run(*command, "start", "review-gate", "--product", "claude-code", "--steps", "1", "--cd", repo, cwd=repo, env=wf_env)
            run_dir = Path(started.stdout.strip())
            self.assertEqual(run_dir.parent.name, "claude-code")
            baseline = run_dir / "baseline.json"
            baseline.write_text(json.dumps({"unit": {"status": "passed"}}))
            run(*command, "baseline", run_dir, baseline, cwd=repo, env=wf_env)
            # 廃止された begin --team は終了コード 2 で拒否
            invalid_team = run(*command, "begin", run_dir, "1", "--team", "opus", cwd=repo, env=wf_env, check=False)
            self.assertEqual(invalid_team.returncode, 2)
            run(*command, "begin", run_dir, "1", cwd=repo, env=wf_env)

            changed = repo / "src.py"
            changed.write_text("value = 1\n")
            run("git", "add", "--", changed, cwd=repo)
            # 未追跡ファイルがある状態では --path 省略 candidate を拒否する
            stray = repo / "stray.py"
            stray.write_text("untracked\n")
            untracked_err = run(*command, "candidate", run_dir, cwd=repo, env=wf_env, check=False)
            self.assertEqual(untracked_err.returncode, 2)
            stray.unlink()
            # --path 省略でステージ済みファイル全体を候補として記録できる
            candidate = run(*command, "candidate", run_dir, cwd=repo, env=wf_env)
            tree = candidate.stdout.strip()
            checks = run_dir / "checks.json"
            checks.write_text(json.dumps({"tree": tree, "checks": {"unit": {"status": "passed"}}}))
            review_dir = run_dir / "review-run"
            review_dir.mkdir()
            status = review_dir / "status.json"
            source_head = json.loads((run_dir / "progress.json").read_text())["head"]
            record = {
                "product": "claude-code",
                "kind": "review-changes",
                "status": "completed",
                "reviewers": ["opus", "astra"],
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
                    for reviewer in ("opus", "astra")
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
                for name in ("git_state.py", "review_config.py", "workflow.py"):
                    shutil.copy2(ROOT / "scripts" / name, skills / "scripts" / name)
                wf = skills / "scripts/workflow.py"
                started = run(sys.executable, "-I", "-S", "-B", wf, "start", "--product", client,
                              "--steps", "1,3", "smoke", "--cd", repo, cwd=repo)
                run_dir = Path(started.stdout.strip())
                state = json.loads((run_dir / "progress.json").read_text())
                self.assertEqual(run_dir.parent.name, client)
                self.assertEqual(state["product"], client)
                self.assertEqual(list(state["steps"]), ["1", "3"])
                self.assertTrue(state["branch"].startswith(f"{client}/refactor-codebase/"))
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
            ch_run = Path(run(sys.executable, "-I", "-S", "-B", ch, "snap", "--product", "codex",
                              "--cd", repo, cwd=repo).stdout.strip())
            self.assertEqual(ch_run.parent.name, "codex")
            # 既存実行フォルダへの snap と --cd / --product の併用は拒否される
            self.assertEqual(run(sys.executable, "-I", "-S", "-B", ch, "snap", ch_run, "--cd", repo, cwd=repo, check=False).returncode, 2)
            (repo / "app.py").write_text("x = 3\n")
            # 変化ありは 1、エラー（存在しないフォルダ等）は 2 で区別できる
            self.assertEqual(run(sys.executable, "-I", "-S", "-B", ch, "check", ch_run, cwd=repo, check=False).returncode, 1)
            self.assertEqual(run(sys.executable, "-I", "-S", "-B", ch, "check", root / "missing", cwd=repo, check=False).returncode, 2)
            run(sys.executable, "-I", "-S", "-B", ch, "snap", ch_run, cwd=repo)
            self.assertEqual(run(sys.executable, "-I", "-S", "-B", ch, "check", ch_run, cwd=repo).returncode, 0)

    def test_worktree_applies_plain_mv_and_rm_without_git_write(self):
        with TemporaryDirectory(prefix="worktree-mv-rm-") as temp:
            root = Path(temp)
            repo = self.make_repo(root)
            (repo / "old_name.py").write_text("VALUE = 1\n")
            (repo / "remove_me.py").write_text("DEAD = True\n")
            run("git", "add", "old_name.py", "remove_me.py", cwd=repo)
            run("git", "commit", "-qm", "seed files", cwd=repo)

            skills = root / "agent-skills"
            (skills / "scripts").mkdir(parents=True)
            (skills / ".agent-skills-root").write_text("test\n")
            for name in ("git_state.py", "worktree.py"):
                shutil.copy2(ROOT / "scripts" / name, skills / "scripts" / name)

            wt = skills / "scripts/worktree.py"
            wt_run = Path(run(sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "antigravity",
                              "--cd", repo, cwd=repo).stdout.strip())
            # git mv / git rm を使わず通常の rename / unlink のみ行う
            (wt_run / "worktree/old_name.py").rename(wt_run / "worktree/new_name.py")
            (wt_run / "worktree/remove_me.py").unlink()

            run(sys.executable, "-I", "-S", "-B", wt, "diff", wt_run, cwd=repo)
            # 未反映の通常 cleanup はエラー終了コード 2 で worktree を消さない
            self.assertEqual(run(sys.executable, "-I", "-S", "-B", wt, "cleanup", wt_run, cwd=repo, check=False).returncode, 2)
            self.assertTrue((wt_run / "worktree/new_name.py").is_file())

            run(sys.executable, "-I", "-S", "-B", wt, "apply", "--keep", wt_run, cwd=repo)
            self.assertFalse((repo / "old_name.py").exists())
            self.assertFalse((repo / "remove_me.py").exists())
            self.assertEqual((repo / "new_name.py").read_text(), "VALUE = 1\n")
            self.assertTrue((wt_run / "worktree").is_dir())
            run(sys.executable, "-I", "-S", "-B", wt, "cleanup", wt_run, cwd=repo)
            self.assertFalse((wt_run / "worktree").exists())

    def test_worktree_apply_cleanup_cases(self):
        with TemporaryDirectory(prefix="worktree-apply-cleanup-") as temp:
            root = Path(temp)
            skills = root / "agent-skills"
            (skills / "scripts").mkdir(parents=True)
            (skills / ".agent-skills-root").write_text("test\n")
            for name in ("git_state.py", "worktree.py"):
                shutil.copy2(ROOT / "scripts" / name, skills / "scripts" / name)
            wt = skills / "scripts/worktree.py"

            def setup_repo_and_run(name, initial_text="x = 1\n"):
                sub = root / name
                sub.mkdir()
                repo = self.make_repo(sub)
                (repo / "app.py").write_text(initial_text)
                run("git", "add", "app.py", cwd=repo)
                run("git", "commit", "-qm", "seed", cwd=repo)
                wt_run = Path(run(sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "antigravity",
                                  "--cd", repo, cwd=repo).stdout.strip())
                return repo, wt_run

            # 1. 正常系: 既定 apply で反映・applied.patch 作成・worktree 削除まで完了（旧 --cleanup は拒否）
            repo1, run1 = setup_repo_and_run("ok")
            (run1 / "worktree/app.py").write_text("x = 2\n")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run1, cwd=repo1)
            self.assertEqual(run(sys.executable, "-I", "-S", "-B", wt, "apply", "--cleanup", run1, cwd=repo1, check=False).returncode, 2)
            ok = run(sys.executable, "-I", "-S", "-B", wt, "apply", run1, cwd=repo1)
            self.assertEqual((repo1 / "app.py").read_text(), "x = 2\n")
            self.assertTrue((run1 / "applied.patch").is_file())
            self.assertFalse((run1 / "worktree").exists())
            self.assertIn("worktree を片づけました", ok.stdout)

            # 2. 競合失敗系: 終了コード 2・applied.patch 未作成・worktree 残存
            repo2, run2 = setup_repo_and_run("conflict")
            (run2 / "worktree/app.py").write_text("x = 2\n")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run2, cwd=repo2)
            (repo2 / "app.py").write_text("x = 999\n")
            conflict = run(sys.executable, "-I", "-S", "-B", wt, "apply", run2, cwd=repo2, check=False)
            self.assertEqual(conflict.returncode, 2)
            self.assertFalse((run2 / "applied.patch").exists())
            self.assertTrue((run2 / "worktree").is_dir())

            # 3. 反映済み再試行系: 既に同内容が適用済みなら --reverse --check で検知し cleanup --discard を案内する
            repo3, run3 = setup_repo_and_run("already-applied")
            (run3 / "worktree/app.py").write_text("x = 3\n")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run3, cwd=repo3)
            (repo3 / "app.py").write_text("x = 3\n")
            already = run(sys.executable, "-I", "-S", "-B", wt, "apply", run3, cwd=repo3, check=False)
            self.assertEqual(already.returncode, 2)
            self.assertIn("すでに反映済み", already.stderr)
            self.assertIn("cleanup --discard", already.stderr)
            self.assertTrue((run3 / "worktree").is_dir())
            # applied.patch がないため通常の cleanup は拒否し、確認後の cleanup --discard で片づけられる
            plain_clean = run(sys.executable, "-I", "-S", "-B", wt, "cleanup", run3, cwd=repo3, check=False)
            self.assertEqual(plain_clean.returncode, 2)
            run(sys.executable, "-I", "-S", "-B", wt, "cleanup", "--discard", run3, cwd=repo3)
            self.assertFalse((run3 / "worktree").exists())

            # 3b. 中断マーカー（applying / 旧 pending.json）が残っている場合は重複文脈でも二重適用を拒否する
            repo3b, run3b = setup_repo_and_run("interrupted-double")
            (repo3b / "dup.txt").write_text("block\nblock\n")
            run("git", "add", "dup.txt", cwd=repo3b)
            run("git", "commit", "-qm", "seed dup", cwd=repo3b)
            run3b = Path(run(sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "antigravity",
                             "--cd", repo3b, cwd=repo3b).stdout.strip())
            (run3b / "worktree/dup.txt").write_text("block\n")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run3b, cwd=repo3b)
            # 1回適用された後に applied.patch 確定前で落ちた状態を再現
            (repo3b / "dup.txt").write_text("block\n")
            (run3b / "applying").write_text("in_progress\n")
            blocked = run(sys.executable, "-I", "-S", "-B", wt, "apply", run3b, cwd=repo3b, check=False)
            self.assertEqual(blocked.returncode, 2)
            self.assertIn("二重適用を防ぐため", blocked.stderr)
            self.assertEqual((repo3b / "dup.txt").read_text(), "block\n")
            # 旧 pending.json でも同様に拒否する
            (run3b / "applying").unlink()
            (run3b / "pending.json").write_text("{}\n")
            blocked_legacy = run(sys.executable, "-I", "-S", "-B", wt, "apply", run3b, cwd=repo3b, check=False)
            self.assertEqual(blocked_legacy.returncode, 2)
            self.assertIn("二重適用を防ぐため", blocked_legacy.stderr)

            # 3c. 未解決マージ競合（unmerged index）がある場合は apply を拒否する
            repo3c, run3c = setup_repo_and_run("unmerged-index")
            (run3c / "worktree/app.py").write_text("x = 9\n")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run3c, cwd=repo3c)
            base_blob = run("git", "rev-parse", "HEAD:app.py", cwd=repo3c).stdout.strip()
            subprocess.run(
                ["git", "update-index", "--index-info"],
                cwd=repo3c,
                input=f"100644 {base_blob} 1\tconflict.txt\n100644 {base_blob} 2\tconflict.txt\n",
                text=True,
                check=True,
            )
            unmerged_res = run(sys.executable, "-I", "-S", "-B", wt, "apply", run3c, cwd=repo3c, check=False)
            self.assertEqual(unmerged_res.returncode, 2)
            self.assertIn("未解決のマージ競合", unmerged_res.stderr)

            # 4c. 自動片づけ前に ignore 対象ファイルや依存リンク置換が残っていれば worktree を保護する
            sub_ign = root / "ignored-protect"
            sub_ign.mkdir()
            repo_ign = self.make_repo(sub_ign)
            (repo_ign / ".gitignore").write_text("*.local\nnode_modules/\n")
            (repo_ign / "node_modules").mkdir()
            (repo_ign / "app.py").write_text("x = 1\n")
            run("git", "add", ".gitignore", "app.py", cwd=repo_ign)
            run("git", "commit", "-qm", "seed ignore", cwd=repo_ign)
            run_ign = Path(run(sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "claude-code",
                               "--cd", repo_ign, "--link-deps", cwd=repo_ign).stdout.strip())
            (run_ign / "worktree/app.py").write_text("x = 77\n")
            (run_ign / "worktree/secret.local").write_text("keep me\n")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run_ign, cwd=repo_ign)
            ign_res = run(sys.executable, "-I", "-S", "-B", wt, "apply", run_ign, cwd=repo_ign, check=False)
            self.assertEqual(ign_res.returncode, 2)
            self.assertIn("ignore 対象ファイル", ign_res.stderr)
            self.assertEqual((repo_ign / "app.py").read_text(), "x = 77\n")
            self.assertTrue((run_ign / "applied.patch").is_file())
            self.assertTrue((run_ign / "worktree/secret.local").is_file())
            # 通常の cleanup でも未回収の ignore 対象を保護し、--discard のみ破棄する
            plain_ign_clean = run(sys.executable, "-I", "-S", "-B", wt, "cleanup", run_ign, cwd=repo_ign, check=False)
            self.assertEqual(plain_ign_clean.returncode, 2)
            self.assertIn("ignore 対象ファイル", plain_ign_clean.stderr)
            self.assertTrue((run_ign / "worktree/secret.local").is_file())
            run(sys.executable, "-I", "-S", "-B", wt, "cleanup", "--discard", run_ign, cwd=repo_ign)
            self.assertFalse((run_ign / "worktree").exists())

            # 依存リンクを実ディレクトリへ置き換えた場合も自動片づけ・通常 cleanup を拒否する
            run_rep = Path(run(sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "claude-code",
                               "--cd", repo_ign, "--link-deps", cwd=repo_ign).stdout.strip())
            (run_rep / "worktree/node_modules").unlink()
            (run_rep / "worktree/node_modules").mkdir()
            (run_rep / "worktree/node_modules/real.txt").write_text("replaced\n")
            (run_rep / "worktree/app.py").write_text("x = 88\n")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run_rep, cwd=repo_ign)
            rep_res = run(sys.executable, "-I", "-S", "-B", wt, "apply", run_rep, cwd=repo_ign, check=False)
            self.assertEqual(rep_res.returncode, 2)
            self.assertIn("依存リンクが実体へ置き換わっています", rep_res.stderr)
            self.assertTrue((run_rep / "worktree/node_modules/real.txt").is_file())
            plain_rep_clean = run(sys.executable, "-I", "-S", "-B", wt, "cleanup", run_rep, cwd=repo_ign, check=False)
            self.assertEqual(plain_rep_clean.returncode, 2)
            self.assertTrue((run_rep / "worktree/node_modules/real.txt").is_file())
            run(sys.executable, "-I", "-S", "-B", wt, "cleanup", "--discard", run_rep, cwd=repo_ign)
            self.assertFalse((run_rep / "worktree").exists())

            # 4. 反映後追加編集の保護系: 削除直前の再照合で追加編集を検知し worktree を保護
            repo4, run4 = setup_repo_and_run("post-edit")
            (run4 / "worktree/app.py").write_text("x = 4\n")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run4, cwd=repo4)
            post_edit_script = (
                "import sys\n"
                "from pathlib import Path\n"
                "sys.path.insert(0, str(Path(sys.argv[1]).parent))\n"
                "import worktree\n"
                "orig_apply_patch = worktree.apply_patch\n"
                "target_run = Path(sys.argv[2])\n"
                "def hooked_apply_patch(repo, patch, run=None):\n"
                "    orig_apply_patch(repo, patch, run=run)\n"
                "    (target_run / 'worktree/extra.py').write_text('extra = 1\\n')\n"
                "worktree.apply_patch = hooked_apply_patch\n"
                "sys.argv = ['worktree.py', 'apply', sys.argv[2]]\n"
                "raise SystemExit(worktree.main())\n"
            )
            post_edit = run(sys.executable, "-I", "-S", "-B", "-c", post_edit_script, wt, run4, cwd=repo4, check=False)
            self.assertEqual(post_edit.returncode, 2)
            self.assertIn("反映後に worktree の内容が変わりました", post_edit.stderr)
            self.assertIn("worktree.py diff", post_edit.stderr)
            self.assertNotIn("差分は反映済みですが worktree の片づけに失敗しました", post_edit.stderr)
            self.assertEqual((repo4 / "app.py").read_text(), "x = 4\n")
            self.assertTrue((run4 / "applied.patch").is_file())
            self.assertEqual((run4 / "worktree/extra.py").read_text(), "extra = 1\n")

            # 4b. --link-deps 付き apply の正常系（シンボリックリンク解除→worktree 削除）
            sub_deps = root / "link-deps-cleanup"
            sub_deps.mkdir()
            repo_deps = self.make_repo(sub_deps)
            (repo_deps / ".gitignore").write_text("node_modules/\n")
            (repo_deps / "node_modules").mkdir()
            (repo_deps / "node_modules/pkg.txt").write_text("dep\n")
            (repo_deps / "app.py").write_text("x = 1\n")
            run("git", "add", ".gitignore", "app.py", cwd=repo_deps)
            run("git", "commit", "-qm", "seed deps", cwd=repo_deps)
            run_deps = Path(run(sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "claude-code",
                                "--cd", repo_deps, "--link-deps", cwd=repo_deps).stdout.strip())
            self.assertTrue((run_deps / "worktree/node_modules").is_symlink())
            (run_deps / "worktree/app.py").write_text("x = 42\n")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run_deps, cwd=repo_deps)
            deps_ok = run(sys.executable, "-I", "-S", "-B", wt, "apply", run_deps, cwd=repo_deps)
            self.assertEqual((repo_deps / "app.py").read_text(), "x = 42\n")
            self.assertFalse((run_deps / "worktree").exists())
            self.assertTrue((repo_deps / "node_modules/pkg.txt").is_file())
            self.assertIn("worktree を片づけました", deps_ok.stdout)

            # 5. 片づけ失敗→復旧系: git worktree lock 下での失敗案内・再 apply 拒否・unlock 後の単体 cleanup 成功
            repo5, run5 = setup_repo_and_run("locked-cleanup")
            (run5 / "worktree/app.py").write_text("x = 5\n")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run5, cwd=repo5)
            run("git", "worktree", "lock", run5 / "worktree", cwd=repo5)
            locked_res = run(sys.executable, "-I", "-S", "-B", wt, "apply", run5, cwd=repo5, check=False)
            self.assertEqual(locked_res.returncode, 2)
            self.assertIn("差分は反映済みですが worktree の片づけに失敗しました", locked_res.stderr)
            self.assertIn("worktree.py cleanup", locked_res.stderr)
            self.assertIn("--discard", locked_res.stderr)
            self.assertIn("locked", locked_res.stderr)
            self.assertEqual((repo5 / "app.py").read_text(), "x = 5\n")
            self.assertTrue((run5 / "applied.patch").is_file())
            self.assertTrue((run5 / "worktree").is_dir())

            reapply = run(sys.executable, "-I", "-S", "-B", wt, "apply", run5, cwd=repo5, check=False)
            self.assertEqual(reapply.returncode, 2)
            self.assertIn("反映済みです", reapply.stderr)

            run("git", "worktree", "unlock", run5 / "worktree", cwd=repo5)
            recovered = run(sys.executable, "-I", "-S", "-B", wt, "cleanup", run5, cwd=repo5)
            self.assertIn("worktree を片づけました", recovered.stdout)
            self.assertFalse((run5 / "worktree").exists())


if __name__ == "__main__":
    unittest.main()
