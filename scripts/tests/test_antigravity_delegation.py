"""全製品共通の委任・進捗スクリプトと Antigravity の Hydrogen 委任を確認する。"""
import json
import os
from pathlib import Path
import shutil
import stat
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
            "refactor-codebase": {"git_state.py", "omni_review.py", "workflow.py"},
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
        for skill, expected_role in (
            ("delegate-implementation", "implement"),
            ("delegate-exploration", "explore"),
            ("delegate-verification", "verify"),
            ("refactor-codebase", "implement"),
        ):
            document = (ROOT / f"targets/antigravity/skills/{skill}/execution.md").read_text()
            self.assertTrue(document.startswith("## Antigravity での実行\n"))
            self.assertIn("agent-skills hydrogen", document)
            self.assertIn("references/hydrogen.md", document)
            self.assertIn(f"--role {expected_role}", document)
            self.assertIn("denied_actions", document)
            self.assertIn("--root-model <選択中のRootモデル>", document)
            self.assertIn("--root-effort <Rootのeffort>", document)
            self.assertNotIn("--deny-workspace-writes", document)
        implementation = (ROOT / "targets/antigravity/skills/delegate-implementation/execution.md").read_text()
        self.assertIn("agent-skills worktree prepare --product antigravity", implementation)
        self.assertIn("agent-skills worktree diff", implementation)
        self.assertIn("agent-skills worktree apply --cleanup", implementation)
        self.assertIn("recovery.md", implementation)
        verification = (ROOT / "targets/antigravity/skills/delegate-verification/execution.md").read_text()
        self.assertIn("/tmp", verification)
        self.assertIn("$TMPDIR", verification)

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
        self.assertIn("Hydrogen に委任した工程のみ `--delegated` を付ける", refactor_exec)

        expected_apply_cleanup = {
            "claude-code": '"${CLAUDE_SKILL_DIR}/scripts/worktree.py" apply --cleanup',
            "codex": "agent-skills worktree apply --cleanup",
            "antigravity": "agent-skills worktree apply --cleanup",
        }
        for product, snippet in expected_apply_cleanup.items():
            exec_text = (ROOT / f"targets/{product}/skills/delegate-implementation/execution.md").read_text(encoding="utf-8")
            self.assertIn(snippet, exec_text, f"{product} の execution.md に {snippet} がありません")

    def write_fake_agy(self, path):
        path.write_text("""#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys
import time

if sys.argv[1:] == ["models"]:
    if os.environ.get("FAKE_MODELS_CALLS"):
        with open(os.environ["FAKE_MODELS_CALLS"], "a", encoding="utf-8") as stream:
            stream.write("models\\n")
    if os.environ.get("FAKE_MODELS_SLEEP"):
        time.sleep(float(os.environ["FAKE_MODELS_SLEEP"]))
    if os.environ.get("FAKE_MODELS_BAD_UTF8"):
        sys.stdout.buffer.write(b"\\xff\\xfe\\n" + os.environ["FAKE_MODELS"].encode("utf-8") + b"\\n")
        sys.stdout.buffer.flush()
    else:
        print(os.environ["FAKE_MODELS"])
    raise SystemExit(int(os.environ.get("FAKE_MODELS_EXIT", "0")))

Path(os.environ["FAKE_CAPTURE"]).write_text(json.dumps({
    "args": sys.argv[1:],
    "cwd": os.getcwd(),
    "git_optional_locks": os.environ.get("GIT_OPTIONAL_LOCKS"),
}))
if os.environ.get("FAKE_RUN_SLEEP"):
    time.sleep(float(os.environ["FAKE_RUN_SLEEP"]))
if os.environ.get("FAKE_STDERR"):
    sys.stderr.buffer.write(os.environ["FAKE_STDERR"].encode("utf-8"))
if os.environ.get("FAKE_STDERR_BAD_UTF8"):
    sys.stderr.buffer.write(b"\\xff\\xfebad-utf8\\n")
sys.stderr.buffer.flush()
if os.environ.get("FAKE_STDOUT_BAD_UTF8"):
    sys.stdout.buffer.write(b"\\xff\\xfe\\n")
if not os.environ.get("FAKE_OMIT_INIT"):
    sys.stdout.buffer.write((json.dumps({"event": "init", "init": {"model": os.environ["FAKE_INIT_MODEL"]}}) + "\\n").encode("utf-8"))
    sys.stdout.buffer.flush()
if os.environ.get("FAKE_AFTER_INIT_SLEEP"):
    time.sleep(float(os.environ["FAKE_AFTER_INIT_SLEEP"]))
if os.environ.get("FAKE_EXTRA_EVENTS"):
    for raw in json.loads(os.environ["FAKE_EXTRA_EVENTS"]):
        sys.stdout.buffer.write((json.dumps(raw, ensure_ascii=False) + "\\n").encode("utf-8"))
result_payload = {
    "conversation_id": os.environ.get("FAKE_CONV_ID", "conv-1234"),
    "status": os.environ["FAKE_STATUS"],
    "response": os.environ["FAKE_RESPONSE"],
}
if os.environ.get("FAKE_DENIED_ACTIONS"):
    result_payload["denied_actions"] = json.loads(os.environ["FAKE_DENIED_ACTIONS"])
sys.stdout.buffer.write((json.dumps({"event": "result", "result": result_payload}, ensure_ascii=False) + "\\n").encode("utf-8"))
sys.stdout.buffer.flush()
raise SystemExit(int(os.environ.get("FAKE_EXIT", "0")))
""")
        path.chmod(0o755)

    def test_hydrogen_runner_passes_the_exact_variant_and_checks_stream_results(self):
        with TemporaryDirectory(prefix="antigravity-runner-") as temp:
            root = Path(temp)
            project = root / "project"
            project.mkdir()
            prompt = root / "prompt.md"
            original_prompt = "Implement only the requested change."
            prompt.write_text(original_prompt)
            fake_agy = root / "agy"
            self.write_fake_agy(fake_agy)
            capture = root / "capture.json"
            models_calls = root / "models-calls.log"
            base_env = {
                **os.environ,
                "FAKE_MODELS": "gemini-4-hydrogen-low\ngemini-4-hydrogen-medium\ngemini-4-hydrogen-high\ngemini-4-hydrogen-xhigh",
                "FAKE_MODELS_CALLS": str(models_calls),
                "FAKE_INIT_MODEL": "gemini-4-hydrogen-high",
                "FAKE_STATUS": "SUCCESS",
                "FAKE_RESPONSE": "verified",
                "FAKE_CAPTURE": str(capture),
            }
            runner = ROOT / "targets/antigravity/scripts/run_hydrogen.py"

            def reset_models_calls():
                models_calls.unlink(missing_ok=True)

            def models_call_count():
                if not models_calls.exists():
                    return 0
                return len(models_calls.read_text(encoding="utf-8").splitlines())

            # --role 未指定・旧引数指定は終了コード 2 で拒否
            for bad_args in (
                ["--root-effort", "high", "--cd", project, "--prompt-file", prompt],
                ["--role", "explore", "--mode", "plan", "--root-effort", "high", "--cd", project, "--prompt-file", prompt],
                ["--role", "verify", "--deny-workspace-writes", "--root-effort", "high", "--cd", project, "--prompt-file", prompt],
            ):
                bad = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy, *bad_args, env=base_env, check=False)
                self.assertEqual(bad.returncode, 2)
                self.assertEqual(models_call_count(), 0)

            # 役割ごとの設定・ヘッダ注入・prompt.md 非書き換え・GIT_OPTIONAL_LOCKS=0・事前 agy models 0 回
            expected_denies = {
                "explore": ["write_file(*)", "command(*)", "mcp(*)", "read_url(*)", "execute_url(*)", "download_url(*)"],
                "verify": ["write_file(*)", "mcp(*)", "read_url(*)", "execute_url(*)", "download_url(*)"],
                "implement": ["mcp(*)", "read_url(*)", "execute_url(*)", "download_url(*)"],
            }
            for role, deny_list in expected_denies.items():
                with self.subTest(role=role):
                    reset_models_calls()
                    result = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                 "--role", role, "--root-model", "gemini-4-neon", "--root-effort", "high",
                                 "--cd", project, "--prompt-file", prompt, env=base_env)
                    self.assertEqual(result.stdout.strip(), "verified")
                    self.assertIn("Root: gemini-4-neon / effort: high / role: " + role, result.stderr)
                    self.assertEqual(prompt.read_text(), original_prompt)
                    self.assertEqual(models_call_count(), 0)
                    invocation = json.loads(capture.read_text())
                    self.assertEqual(invocation["cwd"], str(project.resolve()))
                    self.assertEqual(invocation["git_optional_locks"], "0")
                    args = invocation["args"]
                    self.assertEqual(args[:4], ["--model", "gemini-4-hydrogen-high", "--sandbox", "--disable-slash-commands"])
                    self.assertNotIn("--dangerously-skip-permissions", args)
                    self.assertNotIn("--mode", args)
                    self.assertEqual(args[args.index("--output-format") + 1], "stream-json")
                    settings = json.loads(args[args.index("--settings") + 1])
                    self.assertEqual(settings["toolPermission"], "proceed-in-sandbox")
                    self.assertEqual(settings["permissions"]["deny"], deny_list)
                    sent_prompt = args[args.index("-p") + 1]
                    self.assertTrue(sent_prompt.startswith("[AGENT_SKILLS_WORKER_MODE]\n"))
                    if role == "implement":
                        self.assertIn("git mv", sent_prompt)
                    else:
                        self.assertNotIn("git mv", sent_prompt)
                    self.assertTrue(sent_prompt.endswith(original_prompt))

            # Phase 0 実イベント形式: 正常起動後の denied_actions + 長いパス切り詰め + 生ログ保存（agy models は 0 回）
            long_path = "/outside/" + ("dir/" * 60) + "target.txt"
            denied_env = {
                **base_env,
                "FAKE_RESPONSE": "",
                "FAKE_CONV_ID": "conv-denied-1",
                "FAKE_DENIED_ACTIONS": json.dumps([{"action": "write_file", "display_name": "Edit"}]),
                "FAKE_EXTRA_EVENTS": json.dumps([{
                    "event": "step_update",
                    "step_update": {
                        "conversation_id": "conv-denied-1",
                        "state": "ERROR",
                        "step_type": "tool",
                        "tool_name": "write_file",
                        "tool_info": {
                            "name": "write_file",
                            "parameters": {"Path": long_path},
                            "error": {"type": "TOOL_ERROR", "message": "user denied permission for write_file"},
                        },
                    },
                }]),
                "FAKE_STDERR": 'jetski: no output produced — a tool required the "write_file" permission that headless mode cannot prompt for, so it was auto-denied.\n',
            }
            reset_models_calls()
            denied_res = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                             "--role", "implement", "--root-effort", "high", "--cd", project,
                             "--prompt-file", prompt, env=denied_env, check=False)
            self.assertNotEqual(denied_res.returncode, 0)
            self.assertEqual(models_call_count(), 0)
            self.assertIn("ツール権限が拒否されました", denied_res.stderr)
            self.assertIn("conv-denied-1", denied_res.stderr)
            self.assertIn("write_file(Edit)", denied_res.stderr)
            self.assertIn("…", denied_res.stderr)
            self.assertIn("生ログ:", denied_res.stderr)
            log_dirs = list(root.glob("hydrogen-*"))
            self.assertTrue(log_dirs)
            self.assertEqual(stat.S_IMODE(log_dirs[0].stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE((log_dirs[0] / "stdout.jsonl").stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE((log_dirs[0] / "stderr.log").stat().st_mode), 0o600)

            # 正常起動後の失敗（SOFT_DENY / 空応答 / init ありタイムアウト / permissions.deny / stderr 拒否）でも agy models は 0 回
            reset_models_calls()
            soft_deny = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                            "--role", "verify", "--root-effort", "high", "--cd", project,
                            "--prompt-file", prompt, env={**base_env, "FAKE_STATUS": "SOFT_DENY"}, check=False)
            self.assertEqual(soft_deny.returncode, 1)
            self.assertEqual(models_call_count(), 0)
            self.assertIn("委任が成功しませんでした", soft_deny.stderr)
            self.assertNotIn("診断 (agy models):", soft_deny.stderr)

            reset_models_calls()
            init_timed_out = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                 "--role", "verify", "--root-effort", "high", "--timeout", "1",
                                 "--cd", project, "--prompt-file", prompt,
                                 env={**base_env, "FAKE_AFTER_INIT_SLEEP": "3"}, check=False)
            self.assertEqual(init_timed_out.returncode, 1)
            self.assertEqual(models_call_count(), 0)
            self.assertIn("タイムアウト", init_timed_out.stderr)

            # 起動失敗・非 0 終了時のみ agy models が診断用に 1 回実行される
            reset_models_calls()
            nonzero_exit = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                               "--role", "verify", "--root-effort", "high", "--cd", project,
                               "--prompt-file", prompt,
                               env={**base_env, "FAKE_EXIT": "3", "FAKE_STDERR": "open /tmp/tool-cache: permission denied\n"},
                               check=False)
            self.assertEqual(nonzero_exit.returncode, 3)
            self.assertEqual(models_call_count(), 1)
            self.assertIn("委任が成功しませんでした", nonzero_exit.stderr)
            self.assertNotIn("ツール権限が拒否されました", nonzero_exit.stderr)
            self.assertNotIn("診断 (agy models):", nonzero_exit.stderr)

            # 対象モデル不在時の起動失敗: 主エラー + 診断行 + 生ログ + 終了コード 1
            reset_models_calls()
            missing_effort = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                 "--role", "explore", "--root-effort", "xhigh", "--cd", project,
                                 "--prompt-file", prompt,
                                 env={**base_env, "FAKE_MODELS": "gemini-4-hydrogen-high\n"}, check=False)
            self.assertEqual(missing_effort.returncode, 1)
            self.assertEqual(models_call_count(), 1)
            self.assertIn("指定variantで起動できません", missing_effort.stderr)
            self.assertIn("診断 (agy models): Hydrogenの同じeffortが利用できません: gemini-4-hydrogen-xhigh", missing_effort.stderr)
            self.assertIn("生ログ:", missing_effort.stderr)

            # ANSI カラー付き agy models 出力に対象モデルが含まれる場合は 1 回呼ばれても診断行を出さない
            reset_models_calls()
            ansi_diag_ok = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                               "--role", "explore", "--root-effort", "high", "--cd", project,
                               "--prompt-file", prompt,
                               env={
                                   **base_env,
                                   "FAKE_OMIT_INIT": "1",
                                   "FAKE_MODELS": "\x1b[32mgemini-4-hydrogen-high\x1b[0m\n",
                               },
                               check=False)
            self.assertEqual(ansi_diag_ok.returncode, 1)
            self.assertEqual(models_call_count(), 1)
            self.assertIn("actual=取得不能", ansi_diag_ok.stderr)
            self.assertNotIn("診断 (agy models):", ansi_diag_ok.stderr)

            # ANSI カラー付き agy models 出力に対象モデルが含まれない場合は ANSI 除去して診断行を出す
            reset_models_calls()
            ansi_diag_missing = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                    "--role", "explore", "--root-effort", "high", "--cd", project,
                                    "--prompt-file", prompt,
                                    env={
                                        **base_env,
                                        "FAKE_OMIT_INIT": "1",
                                        "FAKE_MODELS": "\x1b[32mgemini-4-hydrogen-low\x1b[0m\n",
                                    },
                                    check=False)
            self.assertEqual(ansi_diag_missing.returncode, 1)
            self.assertEqual(models_call_count(), 1)
            self.assertIn("actual=取得不能", ansi_diag_missing.stderr)
            self.assertIn("診断 (agy models): Hydrogenの同じeffortが利用できません: gemini-4-hydrogen-high", ansi_diag_missing.stderr)

            # 診断 agy models 自体が非 0 終了またはタイムアウトしても主エラー・終了コード・生ログが保たれる
            reset_models_calls()
            models_fail = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                              "--role", "explore", "--root-effort", "high", "--cd", project,
                              "--prompt-file", prompt,
                              env={**base_env, "FAKE_OMIT_INIT": "1", "FAKE_MODELS_EXIT": "1"},
                              check=False)
            self.assertEqual(models_fail.returncode, 1)
            self.assertEqual(models_call_count(), 1)
            self.assertIn("actual=取得不能", models_fail.stderr)
            self.assertIn("診断 (agy models): agy modelsを確認できません", models_fail.stderr)
            self.assertIn("生ログ:", models_fail.stderr)

            reset_models_calls()
            models_timeout = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                 "--role", "explore", "--root-effort", "high", "--models-timeout", "1",
                                 "--cd", project, "--prompt-file", prompt,
                                 env={**base_env, "FAKE_OMIT_INIT": "1", "FAKE_MODELS_SLEEP": "3"},
                                 check=False)
            self.assertEqual(models_timeout.returncode, 1)
            self.assertEqual(models_call_count(), 1)
            self.assertIn("actual=取得不能", models_timeout.stderr)
            self.assertIn("診断 (agy models): agy modelsがタイムアウトしました (1秒)", models_timeout.stderr)
            self.assertIn("生ログ:", models_timeout.stderr)

            # モデル不一致と denied_actions が同時発生した場合はモデル不一致を優先（診断 1 回）
            reset_models_calls()
            model_priority = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                 "--role", "implement", "--root-effort", "xhigh", "--cd", project,
                                 "--prompt-file", prompt, env=denied_env, check=False)
            self.assertEqual(model_priority.returncode, 1)
            self.assertEqual(models_call_count(), 1)
            self.assertIn("指定variantで起動できません", model_priority.stderr)

            # 複数 init の先行モデル不一致と malformed_init、および --timeout 負値拒否を検知
            reset_models_calls()
            multi_init = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                             "--role", "explore", "--root-effort", "high", "--cd", project,
                             "--prompt-file", prompt,
                             env={
                                 **base_env,
                                 "FAKE_INIT_MODEL": "gemini-4-hydrogen-low",
                                 "FAKE_EXTRA_EVENTS": json.dumps([{"event": "init", "init": {"model": "gemini-4-hydrogen-high"}}]),
                             },
                             check=False)
            self.assertEqual(multi_init.returncode, 1)
            self.assertEqual(models_call_count(), 1)
            self.assertIn("指定variantで起動できません", multi_init.stderr)

            reset_models_calls()
            malformed_init = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                 "--role", "explore", "--root-effort", "high", "--cd", project,
                                 "--prompt-file", prompt,
                                 env={**base_env, "FAKE_EXTRA_EVENTS": json.dumps([{"event": "init", "init": None}])},
                                 check=False)
            self.assertEqual(malformed_init.returncode, 1)
            self.assertEqual(models_call_count(), 1)
            self.assertIn("init形式異常", malformed_init.stderr)

            neg_timeout = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                              "--role", "explore", "--root-effort", "high", "--timeout", "-1",
                              "--cd", project, "--prompt-file", prompt, env=base_env, check=False)
            self.assertEqual(neg_timeout.returncode, 2)

            # permissions.deny ヒット（denied_actions なし・応答ありでも step_update の deny ルール一致で失敗扱い・診断 0 回）
            deny_rule_env = {
                **base_env,
                "FAKE_EXTRA_EVENTS": json.dumps([{
                    "event": "step_update",
                    "step_update": {
                        "conversation_id": "conv-deny-rule",
                        "state": "ERROR",
                        "step_type": "tool",
                        "tool_name": "write_file",
                        "tool_info": {
                            "name": "write_file",
                            "parameters": {"Path": str(project / "new.txt")},
                            "error": {"type": "TOOL_ERROR", "message": "Permission denied for write_file(...). Matches user-configured deny rule."},
                        },
                    },
                }]),
            }
            reset_models_calls()
            deny_rule_res = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                "--role", "explore", "--root-effort", "high", "--cd", project,
                                "--prompt-file", prompt, env=deny_rule_env, check=False)
            self.assertNotEqual(deny_rule_res.returncode, 0)
            self.assertEqual(models_call_count(), 0)
            self.assertIn("ツール権限が拒否されました", deny_rule_res.stderr)

            # stderr の auto-denied 検出 / 拒否なし空応答 / 不正 UTF-8 混入
            reset_models_calls()
            stderr_denied = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                "--role", "verify", "--root-effort", "high", "--cd", project,
                                "--prompt-file", prompt,
                                env={**base_env, "FAKE_STDERR": "tool call auto-denied by policy\n"}, check=False)
            self.assertNotEqual(stderr_denied.returncode, 0)
            self.assertEqual(models_call_count(), 0)
            self.assertIn("stderr 検出", stderr_denied.stderr)

            reset_models_calls()
            empty_resp = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                             "--role", "verify", "--root-effort", "high", "--cd", project,
                             "--prompt-file", prompt, env={**base_env, "FAKE_RESPONSE": "   "}, check=False)
            self.assertNotEqual(empty_resp.returncode, 0)
            self.assertEqual(models_call_count(), 0)
            self.assertIn("応答が空のため完了とみなしません", empty_resp.stderr)

            reset_models_calls()
            bad_utf8 = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                           "--role", "explore", "--root-effort", "high", "--cd", project,
                           "--prompt-file", prompt,
                           env={**base_env, "FAKE_STDOUT_BAD_UTF8": "1", "FAKE_STDERR_BAD_UTF8": "1"})
            self.assertEqual(bad_utf8.stdout.strip(), "verified")
            self.assertEqual(models_call_count(), 0)

            reset_models_calls()
            bad_models_utf8 = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                  "--role", "explore", "--root-effort", "high", "--cd", project,
                                  "--prompt-file", prompt,
                                  env={**base_env, "FAKE_OMIT_INIT": "1", "FAKE_MODELS_BAD_UTF8": "1"},
                                  check=False)
            self.assertEqual(bad_models_utf8.returncode, 1)
            self.assertEqual(models_call_count(), 1)
            self.assertNotIn("診断 (agy models):", bad_models_utf8.stderr)

            # --models-timeout 負値拒否 / 非文字列 init.model / 非リスト denied_actions / 空白 stderr フォールバック
            neg_models_timeout = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                     "--role", "explore", "--root-effort", "high", "--models-timeout", "-1",
                                     "--cd", project, "--prompt-file", prompt, env=base_env, check=False)
            self.assertEqual(neg_models_timeout.returncode, 2)

            reset_models_calls()
            non_str_init = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                               "--role", "explore", "--root-effort", "high", "--cd", project,
                               "--prompt-file", prompt,
                               env={
                                   **base_env,
                                   "FAKE_OMIT_INIT": "1",
                                   "FAKE_EXTRA_EVENTS": json.dumps([{"event": "init", "init": {"model": 12345}}]),
                               },
                               check=False)
            self.assertEqual(non_str_init.returncode, 1)
            self.assertEqual(models_call_count(), 1)
            self.assertIn("actual=12345", non_str_init.stderr)

            reset_models_calls()
            non_list_denied = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                  "--role", "implement", "--root-effort", "high", "--cd", project,
                                  "--prompt-file", prompt,
                                  env={**base_env, "FAKE_DENIED_ACTIONS": json.dumps({"action": "write_file"})},
                                  check=False)
            self.assertEqual(non_list_denied.returncode, 1)
            self.assertEqual(models_call_count(), 0)
            self.assertIn("ツール権限が拒否されました", non_list_denied.stderr)

            reset_models_calls()
            long_models_err = "HEAD-" + ("X" * 2000) + "-TAIL"
            models_stdout_fallback = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                         "--role", "explore", "--root-effort", "high", "--cd", project,
                                         "--prompt-file", prompt,
                                         env={
                                             **base_env,
                                             "FAKE_OMIT_INIT": "1",
                                             "FAKE_MODELS_EXIT": "1",
                                             "FAKE_MODELS": long_models_err,
                                         },
                                         check=False)
            self.assertEqual(models_stdout_fallback.returncode, 1)
            self.assertEqual(models_call_count(), 1)
            self.assertIn("-TAIL", models_stdout_fallback.stderr)
            self.assertNotIn("HEAD-", models_stdout_fallback.stderr)

            # モデル不一致・init 未取得・init なしタイムアウト（診断 1 回）
            reset_models_calls()
            wrong_model = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                              "--role", "implement", "--root-effort", "xhigh", "--cd", project,
                              "--prompt-file", prompt, env=base_env, check=False)
            self.assertEqual(wrong_model.returncode, 1)
            self.assertEqual(models_call_count(), 1)
            self.assertIn("指定variantで起動できません", wrong_model.stderr)
            self.assertIn("生ログ:", wrong_model.stderr)

            reset_models_calls()
            no_init = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                          "--role", "implement", "--root-effort", "high", "--cd", project,
                          "--prompt-file", prompt, env={**base_env, "FAKE_OMIT_INIT": "1"}, check=False)
            self.assertEqual(no_init.returncode, 1)
            self.assertEqual(models_call_count(), 1)
            self.assertIn("actual=取得不能", no_init.stderr)

            reset_models_calls()
            timed_out = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                            "--role", "verify", "--root-effort", "high", "--timeout", "1",
                            "--cd", project, "--prompt-file", prompt,
                            env={**base_env, "FAKE_RUN_SLEEP": "3", "FAKE_MODELS": "gemini-4-hydrogen-low\n"},
                            check=False)
            self.assertEqual(timed_out.returncode, 1)
            self.assertEqual(models_call_count(), 1)
            self.assertIn("タイムアウト", timed_out.stderr)
            self.assertIn("診断 (agy models): Hydrogenの同じeffortが利用できません: gemini-4-hydrogen-high", timed_out.stderr)

            # --log-dir 境界: --cd 内は終了コード 2 で拒否、--cd 外は成功時も保存、--cd 内 prompt は未保存
            inside_prompt = project / "inside-prompt.md"
            inside_prompt.write_text(original_prompt)
            bad_logdir = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                             "--role", "explore", "--root-effort", "high", "--cd", project,
                             "--prompt-file", prompt, "--log-dir", project / "logs", env=base_env, check=False)
            self.assertEqual(bad_logdir.returncode, 2)
            inside_fail = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                              "--role", "explore", "--root-effort", "high", "--cd", project,
                              "--prompt-file", inside_prompt, env={**base_env, "FAKE_RESPONSE": ""}, check=False)
            self.assertNotEqual(inside_fail.returncode, 0)
            self.assertFalse(list(project.glob("hydrogen-*")))
            self.assertIn("保存なし", inside_fail.stderr)
            not_a_dir = root / "not-a-dir.txt"
            not_a_dir.write_text("file")
            file_logdir = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                              "--role", "explore", "--root-effort", "high", "--cd", project,
                              "--prompt-file", prompt, "--log-dir", not_a_dir, env=base_env, check=False)
            self.assertEqual(file_logdir.returncode, 2)
            ext_logdir = root / "explicit-logs"
            ok_logged = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                            "--role", "explore", "--root-effort", "high", "--cd", project,
                            "--prompt-file", inside_prompt, "--log-dir", ext_logdir, env=base_env)
            self.assertEqual(ok_logged.stdout.strip(), "verified")
            self.assertTrue(list(ext_logdir.glob("hydrogen-*/stdout.jsonl")))
            # 一般プロジェクトの artifacts/（.agent-skills-root なし）には自動保存せず --log-dir でも拒否
            artifacts_dir = project / "artifacts/delegate-exploration/run-1"
            artifacts_dir.mkdir(parents=True)
            art_prompt = artifacts_dir / "prompt.md"
            art_prompt.write_text(original_prompt)
            non_root_art_fail = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                    "--role", "explore", "--root-effort", "high", "--cd", project,
                                    "--prompt-file", art_prompt, env={**base_env, "FAKE_RESPONSE": ""}, check=False)
            self.assertNotEqual(non_root_art_fail.returncode, 0)
            self.assertFalse(list(artifacts_dir.glob("hydrogen-*")))
            non_root_logdir = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                  "--role", "explore", "--root-effort", "high", "--cd", project,
                                  "--prompt-file", art_prompt, "--log-dir", artifacts_dir, env=base_env, check=False)
            self.assertEqual(non_root_logdir.returncode, 2)

            # .agent-skills-root がある agent-skills リポジトリの artifacts/ 配下は既定・--log-dir とも保存可
            (project / ".agent-skills-root").write_text("root\n")
            art_fail = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                           "--role", "explore", "--root-effort", "high", "--cd", project,
                           "--prompt-file", art_prompt, env={**base_env, "FAKE_RESPONSE": ""}, check=False)
            self.assertNotEqual(art_fail.returncode, 0)
            self.assertTrue(list(artifacts_dir.glob("hydrogen-*/stdout.jsonl")))
            art_ok = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                         "--role", "explore", "--root-effort", "high", "--cd", project,
                         "--prompt-file", art_prompt, "--log-dir", artifacts_dir, env=base_env)
            self.assertEqual(art_ok.stdout.strip(), "verified")

            # リンク worktree（.git がファイル）では作業ツリー内 artifacts/ 例外を無効化
            (project / ".git").write_text("gitdir: /tmp/fake-gitdir\n")
            wt_logdir = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                            "--role", "explore", "--root-effort", "high", "--cd", project,
                            "--prompt-file", art_prompt, "--log-dir", artifacts_dir, env=base_env, check=False)
            self.assertEqual(wt_logdir.returncode, 2)

    def test_worker_marker_and_denial_contract_match_across_runners_and_rules(self):
        import importlib.util
        rh_spec = importlib.util.spec_from_file_location("run_hydrogen", ROOT / "targets/antigravity/scripts/run_hydrogen.py")
        run_hydrogen = importlib.util.module_from_spec(rh_spec)
        rh_spec.loader.exec_module(run_hydrogen)
        rp_spec = importlib.util.spec_from_file_location("review_providers", ROOT / "scripts/review_providers.py")
        review_providers = importlib.util.module_from_spec(rp_spec)
        rp_spec.loader.exec_module(review_providers)

        marker = run_hydrogen.WORKER_MARKER
        self.assertEqual(review_providers.AGY_WORKER_HEADER.splitlines()[0], marker)
        self.assertIn(marker, (ROOT / "rules/passive-skills.md").read_text(encoding="utf-8"))
        self.assertEqual(run_hydrogen.STDERR_DENIAL_RE.pattern, review_providers.AGY_STDERR_DENIAL_RE.pattern)
        self.assertEqual(run_hydrogen.STDERR_DENIAL_RE.flags, review_providers.AGY_STDERR_DENIAL_RE.flags)
        sample_denied = [{"action": "write_file", "display_name": "Edit"}, {"action": "read_file"}, "raw"]
        self.assertEqual(
            run_hydrogen.format_denied_actions(sample_denied),
            review_providers._format_denied_actions(sample_denied),
        )
        for role in ("explore", "verify", "implement"):
            header = run_hydrogen.build_worker_header(role)
            self.assertIn(".git ファイルおよび .git/ 配下はヘッドレス権限で拒否されるため、read_file 等で直接読まないこと。", header)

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
            run(*command, "begin", run_dir, "1", "--team", "opus", "--team", "astra", cwd=repo)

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
            ch_run = Path(run(sys.executable, "-I", "-S", "-B", ch, "prepare", "--product", "codex",
                              "--cd", repo, cwd=repo).stdout.strip())
            self.assertEqual(ch_run.parent.name, "codex")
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

            run(sys.executable, "-I", "-S", "-B", wt, "apply", wt_run, cwd=repo)
            self.assertFalse((repo / "old_name.py").exists())
            self.assertFalse((repo / "remove_me.py").exists())
            self.assertEqual((repo / "new_name.py").read_text(), "VALUE = 1\n")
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

            # 1. 正常系: apply --cleanup で反映・applied.patch 作成・pending.json 不在・worktree 削除まで完了
            repo1, run1 = setup_repo_and_run("ok")
            (run1 / "worktree/app.py").write_text("x = 2\n")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run1, cwd=repo1)
            ok = run(sys.executable, "-I", "-S", "-B", wt, "apply", "--cleanup", run1, cwd=repo1)
            self.assertEqual((repo1 / "app.py").read_text(), "x = 2\n")
            self.assertTrue((run1 / "applied.patch").is_file())
            self.assertFalse((run1 / "pending.json").exists())
            self.assertFalse((run1 / "worktree").exists())
            self.assertIn("worktree を片づけました", ok.stdout)

            # 2. 競合失敗系: 終了コード 2・applied.patch 未作成・worktree 残存
            repo2, run2 = setup_repo_and_run("conflict")
            (run2 / "worktree/app.py").write_text("x = 2\n")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run2, cwd=repo2)
            (repo2 / "app.py").write_text("x = 999\n")
            conflict = run(sys.executable, "-I", "-S", "-B", wt, "apply", "--cleanup", run2, cwd=repo2, check=False)
            self.assertEqual(conflict.returncode, 2)
            self.assertFalse((run2 / "applied.patch").exists())
            self.assertTrue((run2 / "worktree").is_dir())

            # 3. 中断再試行系: pending.json が残った状態から apply --cleanup で確定・片づけまで完了
            repo3, run3 = setup_repo_and_run("resume")
            (run3 / "worktree/app.py").write_text("x = 3\n")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run3, cwd=repo3)
            interrupt_script = (
                "import subprocess, sys\n"
                "from pathlib import Path\n"
                "sys.path.insert(0, str(Path(sys.argv[1]).parent))\n"
                "import worktree\n"
                "orig_git = worktree.git\n"
                "def fake_git(repo, *args, **kwargs):\n"
                "    if 'apply' in args and '--check' not in args and '--cached' not in args:\n"
                "        raise subprocess.CalledProcessError(1, ['git', 'apply'], stderr=b'simulated crash')\n"
                "    return orig_git(repo, *args, **kwargs)\n"
                "worktree.git = fake_git\n"
                "sys.argv = ['worktree.py', 'apply', '--cleanup', sys.argv[2]]\n"
                "raise SystemExit(worktree.main())\n"
            )
            crashed = run(sys.executable, "-I", "-S", "-B", "-c", interrupt_script, wt, run3, cwd=repo3, check=False)
            self.assertEqual(crashed.returncode, 2)
            self.assertTrue((run3 / "pending.json").is_file())
            self.assertFalse((run3 / "applied.patch").exists())
            self.assertTrue((run3 / "worktree").is_dir())
            resumed = run(sys.executable, "-I", "-S", "-B", wt, "apply", "--cleanup", run3, cwd=repo3)
            self.assertEqual((repo3 / "app.py").read_text(), "x = 3\n")
            self.assertTrue((run3 / "applied.patch").is_file())
            self.assertFalse((run3 / "pending.json").exists())
            self.assertFalse((run3 / "worktree").exists())
            self.assertIn("worktree を片づけました", resumed.stdout)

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
                "def hooked_apply_patch(repo, run_dir, patch, base_tree, final_tree):\n"
                "    orig_apply_patch(repo, run_dir, patch, base_tree, final_tree)\n"
                "    (run_dir / 'worktree/extra.py').write_text('extra = 1\\n')\n"
                "worktree.apply_patch = hooked_apply_patch\n"
                "sys.argv = ['worktree.py', 'apply', '--cleanup', sys.argv[2]]\n"
                "raise SystemExit(worktree.main())\n"
            )
            post_edit = run(sys.executable, "-I", "-S", "-B", "-c", post_edit_script, wt, run4, cwd=repo4, check=False)
            self.assertEqual(post_edit.returncode, 2)
            self.assertIn("反映後に worktree の内容が変わりました", post_edit.stderr)
            self.assertIn("worktree.py diff", post_edit.stderr)
            self.assertNotIn("差分は反映済みですが worktree の片づけに失敗しました", post_edit.stderr)
            self.assertEqual((repo4 / "app.py").read_text(), "x = 4\n")
            self.assertTrue((run4 / "applied.patch").is_file())
            self.assertFalse((run4 / "pending.json").exists())
            self.assertEqual((run4 / "worktree/extra.py").read_text(), "extra = 1\n")

            # 4b. --link-deps 付き apply --cleanup の正常系（シンボリックリンク解除→worktree 削除）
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
            deps_ok = run(sys.executable, "-I", "-S", "-B", wt, "apply", "--cleanup", run_deps, cwd=repo_deps)
            self.assertEqual((repo_deps / "app.py").read_text(), "x = 42\n")
            self.assertFalse((run_deps / "worktree").exists())
            self.assertTrue((repo_deps / "node_modules/pkg.txt").is_file())
            self.assertIn("worktree を片づけました", deps_ok.stdout)

            # 5. 片づけ失敗→復旧系: git worktree lock 下での失敗案内・再 apply 拒否・unlock 後の単体 cleanup 成功
            repo5, run5 = setup_repo_and_run("locked-cleanup")
            (run5 / "worktree/app.py").write_text("x = 5\n")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run5, cwd=repo5)
            run("git", "worktree", "lock", run5 / "worktree", cwd=repo5)
            locked_res = run(sys.executable, "-I", "-S", "-B", wt, "apply", "--cleanup", run5, cwd=repo5, check=False)
            self.assertEqual(locked_res.returncode, 2)
            self.assertIn("差分は反映済みですが worktree の片づけに失敗しました", locked_res.stderr)
            self.assertIn("worktree.py cleanup", locked_res.stderr)
            self.assertIn("--discard", locked_res.stderr)
            self.assertIn("locked", locked_res.stderr)
            self.assertEqual((repo5 / "app.py").read_text(), "x = 5\n")
            self.assertTrue((run5 / "applied.patch").is_file())
            self.assertFalse((run5 / "pending.json").exists())
            self.assertTrue((run5 / "worktree").is_dir())

            reapply = run(sys.executable, "-I", "-S", "-B", wt, "apply", "--cleanup", run5, cwd=repo5, check=False)
            self.assertEqual(reapply.returncode, 2)
            self.assertIn("反映済みです", reapply.stderr)

            run("git", "worktree", "unlock", run5 / "worktree", cwd=repo5)
            recovered = run(sys.executable, "-I", "-S", "-B", wt, "cleanup", run5, cwd=repo5)
            self.assertIn("worktree を片づけました", recovered.stdout)
            self.assertFalse((run5 / "worktree").exists())


if __name__ == "__main__":
    unittest.main()
