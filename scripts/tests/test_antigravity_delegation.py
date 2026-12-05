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
            "refactor-workflow": {"git_state.py", "omni_review.py", "workflow.py"},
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
            ("refactor-workflow", "implement"),
        ):
            document = (ROOT / f"targets/antigravity/skills/{skill}/execution.md").read_text()
            self.assertTrue(document.startswith("## Antigravity での実行\n"))
            self.assertIn("scripts/run_hydrogen.py", document)
            self.assertIn("references/hydrogen.md", document)
            self.assertIn(f"--role {expected_role}", document)
            self.assertIn("denied_actions", document)
            self.assertIn("--root-model <選択中のRootモデル>", document)
            self.assertIn("--root-effort <Rootのeffort>", document)
            self.assertNotIn("--deny-workspace-writes", document)
        implementation = (ROOT / "targets/antigravity/skills/delegate-implementation/execution.md").read_text()
        self.assertIn("scripts/worktree.py prepare --product antigravity", implementation)
        self.assertIn("scripts/worktree.py diff", implementation)
        self.assertIn("scripts/worktree.py apply", implementation)
        self.assertIn("recovery.md", implementation)
        verification = (ROOT / "targets/antigravity/skills/delegate-verification/execution.md").read_text()
        self.assertIn("/tmp", verification)
        self.assertIn("$TMPDIR", verification)

    def write_fake_agy(self, path):
        path.write_text("""#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys
import time

if sys.argv[1:] == ["models"]:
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
            base_env = {
                **os.environ,
                "FAKE_MODELS": "gemini-4-hydrogen-low\ngemini-4-hydrogen-medium\ngemini-4-hydrogen-high\ngemini-4-hydrogen-xhigh",
                "FAKE_INIT_MODEL": "gemini-4-hydrogen-high",
                "FAKE_STATUS": "SUCCESS",
                "FAKE_RESPONSE": "verified",
                "FAKE_CAPTURE": str(capture),
            }
            runner = ROOT / "targets/antigravity/scripts/run_hydrogen.py"

            # --role 未指定・旧引数指定は終了コード 2 で拒否
            for bad_args in (
                ["--root-effort", "high", "--cd", project, "--prompt-file", prompt],
                ["--role", "explore", "--mode", "plan", "--root-effort", "high", "--cd", project, "--prompt-file", prompt],
                ["--role", "verify", "--deny-workspace-writes", "--root-effort", "high", "--cd", project, "--prompt-file", prompt],
            ):
                bad = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy, *bad_args, env=base_env, check=False)
                self.assertEqual(bad.returncode, 2)

            # 役割ごとの設定・ヘッダ注入・prompt.md 非書き換え・GIT_OPTIONAL_LOCKS=0
            expected_denies = {
                "explore": ["write_file(*)", "command(*)", "mcp(*)", "read_url(*)", "execute_url(*)", "download_url(*)"],
                "verify": ["write_file(*)", "mcp(*)", "read_url(*)", "execute_url(*)", "download_url(*)"],
                "implement": ["mcp(*)", "read_url(*)", "execute_url(*)", "download_url(*)"],
            }
            for role, deny_list in expected_denies.items():
                with self.subTest(role=role):
                    result = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                 "--role", role, "--root-model", "gemini-4-neon", "--root-effort", "high",
                                 "--cd", project, "--prompt-file", prompt, env=base_env)
                    self.assertEqual(result.stdout.strip(), "verified")
                    self.assertIn("Root: gemini-4-neon / effort: high / role: " + role, result.stderr)
                    self.assertEqual(prompt.read_text(), original_prompt)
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

            # ANSI カラー付き agy models 出力でもモデル照合が通る
            ansi_ok = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                          "--role", "explore", "--root-effort", "high", "--cd", project,
                          "--prompt-file", prompt,
                          env={**base_env, "FAKE_MODELS": "\x1b[32mgemini-4-hydrogen-high\x1b[0m\n"})
            self.assertEqual(ansi_ok.stdout.strip(), "verified")

            # Phase 0 実イベント形式: exit=0 / status=SUCCESS / response="" / denied_actions + 長いパス切り詰め + 生ログ保存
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
            denied_res = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                             "--role", "implement", "--root-effort", "high", "--cd", project,
                             "--prompt-file", prompt, env=denied_env, check=False)
            self.assertNotEqual(denied_res.returncode, 0)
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

            # 復元テスト: effort 不在（本実行未起動）・agy models 失敗/タイムアウト・SOFT_DENY・非 0 終了・OS tool-cache 非誤分類
            capture.unlink(missing_ok=True)
            missing_effort = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                 "--role", "explore", "--root-effort", "xhigh", "--cd", project,
                                 "--prompt-file", prompt,
                                 env={**base_env, "FAKE_MODELS": "gemini-4-hydrogen-high\n"}, check=False)
            self.assertEqual(missing_effort.returncode, 2)
            self.assertIn("同じeffortが利用できません", missing_effort.stderr)
            self.assertFalse(capture.exists())

            models_fail = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                              "--role", "explore", "--root-effort", "high", "--cd", project,
                              "--prompt-file", prompt, env={**base_env, "FAKE_MODELS_EXIT": "1"}, check=False)
            self.assertEqual(models_fail.returncode, 2)
            self.assertIn("agy modelsを確認できません", models_fail.stderr)

            models_timeout = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                 "--role", "explore", "--root-effort", "high", "--models-timeout", "1",
                                 "--cd", project, "--prompt-file", prompt,
                                 env={**base_env, "FAKE_MODELS_SLEEP": "3"}, check=False)
            self.assertEqual(models_timeout.returncode, 2)
            self.assertIn("タイムアウト", models_timeout.stderr)

            soft_deny = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                            "--role", "verify", "--root-effort", "high", "--cd", project,
                            "--prompt-file", prompt, env={**base_env, "FAKE_STATUS": "SOFT_DENY"}, check=False)
            self.assertEqual(soft_deny.returncode, 1)
            self.assertIn("委任が成功しませんでした", soft_deny.stderr)

            nonzero_exit = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                               "--role", "verify", "--root-effort", "high", "--cd", project,
                               "--prompt-file", prompt,
                               env={**base_env, "FAKE_EXIT": "3", "FAKE_STDERR": "open /tmp/tool-cache: permission denied\n"},
                               check=False)
            self.assertEqual(nonzero_exit.returncode, 3)
            self.assertIn("委任が成功しませんでした", nonzero_exit.stderr)
            self.assertNotIn("ツール権限が拒否されました", nonzero_exit.stderr)

            # モデル不一致と denied_actions が同時発生した場合はモデル不一致を優先
            model_priority = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                 "--role", "implement", "--root-effort", "xhigh", "--cd", project,
                                 "--prompt-file", prompt, env=denied_env, check=False)
            self.assertNotEqual(model_priority.returncode, 0)
            self.assertIn("指定variantで起動できません", model_priority.stderr)

            # 複数 init の先行モデル不一致と malformed_init、および --timeout 負値拒否を検知
            multi_init = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                             "--role", "explore", "--root-effort", "high", "--cd", project,
                             "--prompt-file", prompt,
                             env={
                                 **base_env,
                                 "FAKE_INIT_MODEL": "gemini-4-hydrogen-low",
                                 "FAKE_EXTRA_EVENTS": json.dumps([{"event": "init", "init": {"model": "gemini-4-hydrogen-high"}}]),
                             },
                             check=False)
            self.assertNotEqual(multi_init.returncode, 0)
            self.assertIn("指定variantで起動できません", multi_init.stderr)

            malformed_init = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                 "--role", "explore", "--root-effort", "high", "--cd", project,
                                 "--prompt-file", prompt,
                                 env={**base_env, "FAKE_EXTRA_EVENTS": json.dumps([{"event": "init", "init": None}])},
                                 check=False)
            self.assertNotEqual(malformed_init.returncode, 0)
            self.assertIn("init形式異常", malformed_init.stderr)

            neg_timeout = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                              "--role", "explore", "--root-effort", "high", "--timeout", "-1",
                              "--cd", project, "--prompt-file", prompt, env=base_env, check=False)
            self.assertEqual(neg_timeout.returncode, 2)

            # permissions.deny ヒット（denied_actions なし・応答ありでも step_update の deny ルール一致で失敗扱い）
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
            deny_rule_res = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                "--role", "explore", "--root-effort", "high", "--cd", project,
                                "--prompt-file", prompt, env=deny_rule_env, check=False)
            self.assertNotEqual(deny_rule_res.returncode, 0)
            self.assertIn("ツール権限が拒否されました", deny_rule_res.stderr)

            # stderr の auto-denied 検出 / 拒否なし空応答 / 不正 UTF-8 混入
            stderr_denied = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                                "--role", "verify", "--root-effort", "high", "--cd", project,
                                "--prompt-file", prompt,
                                env={**base_env, "FAKE_STDERR": "tool call auto-denied by policy\n"}, check=False)
            self.assertNotEqual(stderr_denied.returncode, 0)
            self.assertIn("stderr 検出", stderr_denied.stderr)

            empty_resp = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                             "--role", "verify", "--root-effort", "high", "--cd", project,
                             "--prompt-file", prompt, env={**base_env, "FAKE_RESPONSE": "   "}, check=False)
            self.assertNotEqual(empty_resp.returncode, 0)
            self.assertIn("応答が空のため完了とみなしません", empty_resp.stderr)

            bad_utf8 = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                           "--role", "explore", "--root-effort", "high", "--cd", project,
                           "--prompt-file", prompt,
                           env={**base_env, "FAKE_MODELS_BAD_UTF8": "1", "FAKE_STDOUT_BAD_UTF8": "1", "FAKE_STDERR_BAD_UTF8": "1"})
            self.assertEqual(bad_utf8.stdout.strip(), "verified")

            # モデル不一致・init 未取得・タイムアウト
            wrong_model = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                              "--role", "implement", "--root-effort", "xhigh", "--cd", project,
                              "--prompt-file", prompt, env=base_env, check=False)
            self.assertNotEqual(wrong_model.returncode, 0)
            self.assertIn("指定variantで起動できません", wrong_model.stderr)
            self.assertIn("生ログ:", wrong_model.stderr)

            no_init = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                          "--role", "implement", "--root-effort", "high", "--cd", project,
                          "--prompt-file", prompt, env={**base_env, "FAKE_OMIT_INIT": "1"}, check=False)
            self.assertNotEqual(no_init.returncode, 0)
            self.assertIn("actual=取得不能", no_init.stderr)

            timed_out = run(sys.executable, "-I", "-S", "-B", runner, "run", "--agy", fake_agy,
                            "--role", "verify", "--root-effort", "high", "--timeout", "1",
                            "--cd", project, "--prompt-file", prompt,
                            env={**base_env, "FAKE_RUN_SLEEP": "3"}, check=False)
            self.assertNotEqual(timed_out.returncode, 0)
            self.assertIn("タイムアウト", timed_out.stderr)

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
                "kind": "review-changes",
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
                self.assertTrue(state["branch"].startswith(f"{client}/refactor-workflow/"))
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


if __name__ == "__main__":
    unittest.main()
