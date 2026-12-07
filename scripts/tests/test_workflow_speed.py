import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import agy_client
import git_state
import safe_env

AGY_STUB = '''#!/usr/bin/env python3
import json, os, sys, time
if sys.argv[1:2] == ["models"]:
    delay = float(os.environ.get("FAKE_AGY_MODELS_DELAY", "0"))
    if delay > 0:
        time.sleep(delay)
    done_file = os.environ.get("FAKE_AGY_MODELS_DONE_FILE", "")
    if done_file:
        open(done_file, "w").write(str(time.monotonic()))
    count_file = os.environ.get("FAKE_AGY_MODELS_COUNT_FILE", "")
    if count_file:
        p = os.path.abspath(count_file)
        cur = int(open(p).read()) if os.path.isfile(p) else 0
        open(p, "w").write(str(cur + 1))
    if os.environ.get("FAKE_AGY_MODELS_EXIT_NONZERO") == "1":
        sys.stderr.write("not logged in\\n")
        raise SystemExit(1)
    print(os.environ.get(
        "FAKE_AGY_MODELS_OUT",
        "gemini-4-carbon-low\\ngemini-4-carbon-medium\\ngemini-4-carbon-high\\n"
        "gemini-4-neon-low\\ngemini-4-neon-medium\\ngemini-4-neon-high\\ngemini-4-neon-xhigh",
    ))
    raise SystemExit(0)
model = sys.argv[sys.argv.index("--model") + 1]
sys.stdin.read()
print(json.dumps({"event": "init", "init": {"model": model}}))
print(json.dumps({"event": "step_update", "step_update": {"step_index": 2, "step_type": "tool", "tool_name": "read_file"}}))
print(json.dumps({"event": "step_update", "step_update": {"step_index": 2, "step_type": "tool", "tool_name": "read_file"}}))
print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": "carbon ok", "usage": {"input_tokens": 100, "output_tokens": 50, "cache_read_tokens": 20, "thinking_tokens": 10}}}))
'''

CODEX_STUB = '''#!/usr/bin/env python3
import json, os, sys, time
out = sys.argv[sys.argv.index("--output-last-message") + 1]
ts_file = os.environ.get("FAKE_CODEX_START_FILE", "")
if ts_file:
    open(ts_file, "w").write(str(time.monotonic()))
sys.stdin.read()
open(out, "w", encoding="utf-8").write("astra ok")
print(json.dumps({"type": "item.started", "item": {"type": "command_execution", "command": "ls"}}))
print(json.dumps({"type": "item.completed", "item": {"type": "command_execution", "command": "ls"}}))
print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 200, "cached_input_tokens": 80, "output_tokens": 40}}))
'''

CLAUDE_STUB = '''#!/usr/bin/env python3
import json, sys
model = sys.argv[sys.argv.index("--model") + 1]
sys.stdin.read()
print(json.dumps({
    "subtype": "success",
    "is_error": False,
    "result": "opus ok",
    "num_turns": 2,
    "modelUsage": {model: {"inputTokens": 300, "outputTokens": 60, "cacheReadInputTokens": 120, "thinkingTokens": 15}},
}))
'''


def _run(*args, cwd=None, env=None, input_text=None):
    return subprocess.run(
        [str(a) for a in args],
        cwd=cwd,
        env=env,
        input=input_text,
        text=True,
        capture_output=True,
        check=False,
    )


class WorkflowSpeedTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="workflow-speed-test-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.skills_root = self.base / "skills-root"
        scripts_dir = self.skills_root / "scripts"
        scripts_dir.mkdir(parents=True)
        (self.skills_root / ".agent-skills-root").write_text("", encoding="utf-8")
        for name in ("git_state.py", "safe_env.py", "agy_client.py", "review_config.py", "review_providers.py", "review.py"):
            shutil.copyfile(ROOT / "scripts" / name, scripts_dir / name)
        for kind in ("review-plan", "review-changes", "review-architecture"):
            shutil.copytree(ROOT / "skills" / kind / "assets", self.skills_root / "skills" / kind / "assets")
        self.review_script = scripts_dir / "review.py"

        self.project = self.base / "project"
        self.project.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "Tester")
        self.git("config", "user.email", "tester@example.invalid")
        (self.project / ".gitattributes").write_text("dist/** linguist-generated=true\n", encoding="utf-8")
        (self.project / "src").mkdir()
        (self.project / "src/app.py").write_text("x = 1\n", encoding="utf-8")
        (self.project / "dist").mkdir()
        (self.project / "dist/out.txt").write_text("gen0\n", encoding="utf-8")
        (self.project / "package-lock.json").write_text('{"lockfileVersion": 3}\n', encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")

        self.fakebin = self.base / "bin"
        self.fakebin.mkdir()
        self._write_cli("agy", AGY_STUB)
        self._write_cli("codex", CODEX_STUB)
        self._write_cli("claude", CLAUDE_STUB)

        self.home = self.base / "home"
        self.home.mkdir()
        self.env = {
            **os.environ,
            "PATH": str(self.fakebin) + os.pathsep + os.environ.get("PATH", ""),
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.base / "config"),
            "XDG_CACHE_HOME": str(self.base / "cache"),
            "FAKE_AGY_MODELS": "",
        }

    def git(self, *args):
        res = _run("git", "-C", self.project, *args)
        self.assertEqual(res.returncode, 0, res.stderr)
        return res

    def _write_cli(self, name, content):
        p = self.fakebin / name
        p.write_text(content, encoding="utf-8")
        p.chmod(stat.S_IRWXU)

    def review(self, *args, env_extra=None, input_text=None):
        env = dict(self.env)
        if env_extra:
            env.update(env_extra)
        return _run(sys.executable, "-I", "-S", "-B", self.review_script, *args, cwd=self.project, env=env, input_text=input_text)

    def test_generated_and_lockfile_auto_exclusion_and_edge_cases(self):
        # 通常変更 + dist/* (linguist-generated) + package-lock.json
        (self.project / "src/app.py").write_text("x = 2\n", encoding="utf-8")
        (self.project / "dist/out.txt").write_text("gen1\n", encoding="utf-8")
        (self.project / "package-lock.json").write_text('{"lockfileVersion": 3, "v": 2}\n', encoding="utf-8")

        req_file = self.base / "req.md"
        req_file.write_text("# 要件\nR1: app を 2 に更新\n", encoding="utf-8")

        res = self.review(
            "exec", "--product", "antigravity", "review-changes", "excl-test",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        run_dir = Path([l.split(": ", 1)[1] for l in res.stdout.splitlines() if l.startswith("実行フォルダ: ")][0])
        info = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(info["candidate_files"], ["src/app.py"])
        self.assertEqual(info["excluded_generated_count"], 2)
        diff_text = (run_dir / "materials/diff.patch").read_text(encoding="utf-8")
        self.assertIn("src/app.py", diff_text)
        self.assertNotIn("dist/out.txt", diff_text)
        self.assertNotIn("package-lock.json", diff_text)

        # --path dist 明示指定時は自動除外されず dist のみが対象（src/app.py は漏れない）
        res_path = self.review(
            "exec", "--product", "antigravity", "review-changes", "path-dist",
            "--requirements-file", str(req_file), "--uncommitted", "--path", "dist", "--prepare-only",
        )
        self.assertEqual(res_path.returncode, 0, res_path.stderr)
        rd_path = Path([l.split(": ", 1)[1] for l in res_path.stdout.splitlines() if l.startswith("実行フォルダ: ")][0])
        info_p = json.loads((rd_path / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(info_p["candidate_files"], ["dist/out.txt"])
        self.assertNotIn("src/app.py", (rd_path / "materials/diff.patch").read_text(encoding="utf-8"))

        # --include-generated で全件含まれる
        res_inc = self.review(
            "exec", "--product", "antigravity", "review-changes", "inc-gen",
            "--requirements-file", str(req_file), "--uncommitted", "--include-generated", "--prepare-only",
        )
        self.assertEqual(res_inc.returncode, 0, res_inc.stderr)
        rd_inc = Path([l.split(": ", 1)[1] for l in res_inc.stdout.splitlines() if l.startswith("実行フォルダ: ")][0])
        info_inc = json.loads((rd_inc / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(set(info_inc["candidate_files"]), {"src/app.py", "dist/out.txt", "package-lock.json"})

        # サブディレクトリ含む .gitattributes 変更時は属性による自動除外が無効化される
        (self.project / "src/.gitattributes").write_text("*.py linguist-generated=true\n", encoding="utf-8")
        res_attr = self.review(
            "exec", "--product", "antigravity", "review-changes", "attr-mod",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res_attr.returncode, 0, res_attr.stderr)
        rd_attr = Path([l.split(": ", 1)[1] for l in res_attr.stdout.splitlines() if l.startswith("実行フォルダ: ")][0])
        info_attr = json.loads((rd_attr / "run.json").read_text(encoding="utf-8"))
        self.assertIn("dist/out.txt", info_attr["candidate_files"])
        self.assertIn("src/app.py", info_attr["candidate_files"])
        (self.project / "src/.gitattributes").unlink()

    def test_all_generated_fallback_and_staged_one_side_empty(self):
        # 生成物のみ変更時は空エラーにならず含まれる
        (self.project / "dist/out.txt").write_text("gen-only\n", encoding="utf-8")
        req_file = self.base / "req.md"
        req_file.write_text("# 要件\nR1: 生成物のみ更新\n", encoding="utf-8")
        res = self.review(
            "exec", "--product", "antigravity", "review-changes", "gen-only",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        rd = Path([l.split(": ", 1)[1] for l in res.stdout.splitlines() if l.startswith("実行フォルダ: ")][0])
        info = json.loads((rd / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(info["candidate_files"], ["dist/out.txt"])

        # staged 側が生成物のみ・未ステージ側が通常ファイルのとき、staged 側へ全差分が漏洩しない
        self.git("add", "dist/out.txt")
        (self.project / "src/app.py").write_text("x = 99\n", encoding="utf-8")
        res2 = self.review(
            "exec", "--product", "antigravity", "review-changes", "staged-gen",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res2.returncode, 0, res2.stderr)
        rd2 = Path([l.split(": ", 1)[1] for l in res2.stdout.splitlines() if l.startswith("実行フォルダ: ")][0])
        self.assertFalse((rd2 / "materials/staged-diff.patch").exists())
        self.assertEqual(json.loads((rd2 / "run.json").read_text(encoding="utf-8"))["candidate_files"], ["src/app.py"])

        # color.diff=always でも --no-color により除外フィルタが正常動作し、ファイル→ディレクトリ置換で除外パスが混入しない
        self.git("config", "color.diff", "always")
        self.git("add", "-A")
        self.git("commit", "-qm", "checkpoint-before-f2d")
        (self.project / "item").write_text("file-v1\n", encoding="utf-8")
        self.git("add", "item")
        self.git("commit", "-qm", "add-item")
        (self.project / "item").unlink()
        (self.project / "item").mkdir()
        (self.project / "item/generated.txt").write_text("gen\n", encoding="utf-8")
        res_f2d = self.review(
            "exec", "--product", "antigravity", "review-changes", "file-to-dir",
            "--requirements-file", str(req_file), "--uncommitted", "--exclude-path", "item/generated.txt", "--prepare-only",
        )
        self.assertEqual(res_f2d.returncode, 0, res_f2d.stderr)
        rd_f2d = Path([l.split(": ", 1)[1] for l in res_f2d.stdout.splitlines() if l.startswith("実行フォルダ: ")][0])
        self.assertEqual(json.loads((rd_f2d / "run.json").read_text(encoding="utf-8"))["candidate_files"], ["item"])
        self.assertNotIn("item/generated.txt", (rd_f2d / "materials/diff.patch").read_text(encoding="utf-8"))

    def test_inline_hybrid_and_large_per_file_patches(self):
        (self.project / "src/app.py").write_text("x = 10\n", encoding="utf-8")
        req_file = self.base / "req.md"
        req_file.write_text("# 要件\nR1: inline 確認\n", encoding="utf-8")

        # 小規模はインライン有効＋nonce タグあり
        res = self.review(
            "exec", "--product", "antigravity", "review-changes", "inline-small",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        rd = Path([l.split(": ", 1)[1] for l in res.stdout.splitlines() if l.startswith("実行フォルダ: ")][0])
        info = json.loads((rd / "run.json").read_text(encoding="utf-8"))
        self.assertTrue(info["inline_mode"])
        prompt_text = (rd / "prompt.md").read_text(encoding="utf-8")
        self.assertIn("<inlined-materials-", prompt_text)
        self.assertIn("x = 10", prompt_text)

        # --no-inline かつ 2 ファイル以上で materials/patches/*.patch が生成されハッシュ登録される
        (self.project / "src/extra.py").write_text("y = 20\n", encoding="utf-8")
        res_no = self.review(
            "exec", "--product", "antigravity", "review-changes", "no-inline",
            "--requirements-file", str(req_file), "--uncommitted", "--no-inline", "--prepare-only",
        )
        self.assertEqual(res_no.returncode, 0, res_no.stderr)
        rd_no = Path([l.split(": ", 1)[1] for l in res_no.stdout.splitlines() if l.startswith("実行フォルダ: ")][0])
        info_no = json.loads((rd_no / "run.json").read_text(encoding="utf-8"))
        self.assertFalse(info_no["inline_mode"])
        self.assertEqual(info_no["patches_count"], 2)
        self.assertTrue((rd_no / "materials/patches/src/app.py.patch").is_file())
        self.assertTrue((rd_no / "materials/patches/src/extra.py.patch").is_file())
        self.assertIn("patches/src/app.py.patch", info_no["materials"])

        # ネイティブ担当（claude-code opus）では 760 行超の入力が非インラインへフォールバックする
        (self.project / "src/long.py").write_text("".join(f"line_{i} = {i}\n" for i in range(800)), encoding="utf-8")
        res_nat = self.review(
            "exec", "--product", "claude-code", "review-changes", "native-cap",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res_nat.returncode, 0, res_nat.stderr)
        rd_nat = Path([l.split(": ", 1)[1] for l in res_nat.stdout.splitlines() if l.startswith("実行フォルダ: ")][0])
        info_nat = json.loads((rd_nat / "run.json").read_text(encoding="utf-8"))
        self.assertFalse(info_nat["inline_mode"])

    def test_exec_validation_cleanup_and_metrics_and_nonblocking_agy(self):
        # 必須入力未指定・空・テンプレート一致は run_dir を作らず exit 2
        artifacts_parent = self.skills_root / "artifacts/review-changes/antigravity"
        before_dirs = set(artifacts_parent.iterdir()) if artifacts_parent.is_dir() else set()
        bad_missing = self.review("exec", "--product", "antigravity", "review-changes", "bad-1", "--uncommitted", "--effort", "high")
        self.assertEqual(bad_missing.returncode, 2)
        bad_template = self.review(
            "exec", "--product", "antigravity", "review-changes", "bad-2",
            "--requirements", "# 依頼と受け入れ条件\n\nR1: \n", "--uncommitted", "--effort", "high",
        )
        self.assertEqual(bad_template.returncode, 2)
        # 差分なし（prepare 失敗）でも run_dir が削除される
        bad_nodiff = self.review(
            "exec", "--product", "antigravity", "review-changes", "bad-nodiff",
            "--requirements", "R1: 確認", "--uncommitted", "--effort", "high",
        )
        self.assertEqual(bad_nodiff.returncode, 2)
        after_dirs = set(artifacts_parent.iterdir()) if artifacts_parent.is_dir() else set()
        self.assertEqual(before_dirs, after_dirs)

        # 複数 stdin (-) 同時指定は拒否
        bad_stdin = self.review(
            "exec", "--product", "antigravity", "review-plan", "bad-stdin",
            "--requirements-file", "-", "--design-file", "-", "--prepare-only",
            input_text="dummy",
        )
        self.assertEqual(bad_stdin.returncode, 2)

        # 3 社ワンショット実行 + agy models 遅延中に codex がブロックされず先に起動する + メトリクス検証
        (self.project / "src/app.py").write_text("x = 42\n", encoding="utf-8")
        req_file = self.base / "req.md"
        req_file.write_text("# 要件\nR1: 値を 42 に変更\n", encoding="utf-8")
        codex_ts = self.base / "codex-start.txt"
        agy_done_ts = self.base / "agy-models-done.txt"
        res = self.review(
            "exec", "--product", "antigravity", "review-changes", "full-metrics",
            "--team", "neon", "--team", "sol", "--team", "opus",
            "--requirements-file", str(req_file), "--uncommitted", "--effort", "high",
            env_extra={
                "FAKE_AGY_MODELS_DELAY": "0.6",
                "FAKE_AGY_MODELS_DONE_FILE": str(agy_done_ts),
                "FAKE_CODEX_START_FILE": str(codex_ts),
            },
        )
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        # codex の起動時刻が agy models 完了時刻より前であること（イベント順序で決定論的に検証）
        self.assertTrue(codex_ts.is_file())
        self.assertTrue(agy_done_ts.is_file())
        self.assertLess(
            float(codex_ts.read_text(encoding="utf-8")),
            float(agy_done_ts.read_text(encoding="utf-8")),
        )

        run_dir = Path([l.split(": ", 1)[1] for l in res.stdout.splitlines() if l.startswith("実行フォルダ: ")][0])
        status = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(status["status"], "completed")
        self.assertIn("prepare_seconds", status)
        self.assertIn("diff_bytes", status)
        self.assertIn("excluded_generated_count", status)
        self.assertIn("inline_mode", status)
        by_rev = {r["reviewer"]: r for r in status["results"]}
        # neon: step_index 重複を除き 1 tool、トークンは共通 snake_case
        self.assertEqual(by_rev["neon"]["tool_calls"], 1)
        self.assertEqual(by_rev["neon"]["thinking_tokens"], 10)
        self.assertEqual(by_rev["neon"]["output_chars"], len("carbon ok"))
        self.assertIn("elapsed_seconds", by_rev["neon"])
        # sol: item.started + item.completed で二重計上されず 1 tool
        self.assertEqual(by_rev["sol"]["tool_calls"], 1)
        self.assertEqual(by_rev["sol"]["cache_read_tokens"], 80)
        # opus: turns=2 + snake_case トークン
        self.assertEqual(by_rev["opus"]["turns"], 2)
        self.assertEqual(by_rev["opus"]["thinking_tokens"], 15)
        self.assertEqual(by_rev["opus"]["cache_read_tokens"], 120)

    def test_agy_cache_ttl_and_force_refresh_on_missing_intended_model(self):
        self.assertEqual(agy_client.AGY_MODELS_CACHE_TTL_SECONDS, 86400)
        # キャッシュに neon-high が欠けた状態を作り、high 要求（neon intended=high）で 1 回だけ force_refresh されることを確認
        (self.project / "src/app.py").write_text("x = 77\n", encoding="utf-8")
        req_file = self.base / "req.md"
        req_file.write_text("# 要件\nR1: cache refresh\n", encoding="utf-8")
        cache_file = self.base / "cache/agent-skills/agy-models.json"
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        sig = agy_client._agy_command_signature(str(self.fakebin / "agy"))
        cache_file.write_text(json.dumps({
            "signature": sig,
            "timestamp": time.time(),
            "stdout": "gemini-4-neon-low\ngemini-4-neon-xhigh\n",
        }), encoding="utf-8")
        count_file = self.base / "agy-models-count.txt"

        res = self.review(
            "exec", "--product", "antigravity", "review-changes", "cache-refresh",
            "--team", "neon", "--requirements-file", str(req_file), "--uncommitted", "--effort", "high",
            env_extra={"FAKE_AGY_MODELS_COUNT_FILE": str(count_file)},
        )
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        # 不在キャッシュに対し 1 回だけ再照会され、本来の gemini-4-neon-high で完了＋キャッシュも書き戻される
        self.assertEqual(int(count_file.read_text(encoding="utf-8")), 1)
        run_dir = Path([l.split(": ", 1)[1] for l in res.stdout.splitlines() if l.startswith("実行フォルダ: ")][0])
        status = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(status["results"][0]["model"], "gemini-4-neon-high")
        refreshed = json.loads(cache_file.read_text(encoding="utf-8"))
        self.assertIn("gemini-4-neon-high", refreshed["stdout"])

        # force_refresh 時に nonzero 終了した場合は古い 24h キャッシュを即破棄する
        old_xdg = os.environ.get("XDG_CACHE_HOME")
        old_fake = os.environ.get("FAKE_AGY_MODELS")
        old_nz = os.environ.get("FAKE_AGY_MODELS_EXIT_NONZERO")
        try:
            os.environ["XDG_CACHE_HOME"] = str(self.base / "cache")
            os.environ["FAKE_AGY_MODELS"] = ""
            os.environ["FAKE_AGY_MODELS_EXIT_NONZERO"] = "1"
            status_nz, _, _, _, _ = agy_client.query_agy_models_with_meta(
                str(self.fakebin / "agy"), force_refresh=True
            )
            self.assertEqual(status_nz, "nonzero")
            self.assertFalse(cache_file.exists())
        finally:
            for k, v in (("XDG_CACHE_HOME", old_xdg), ("FAKE_AGY_MODELS", old_fake), ("FAKE_AGY_MODELS_EXIT_NONZERO", old_nz)):
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_tree_texts_batch_and_clone_or_copy(self):
        # literal-pathspecs ([id]), binary, deleted の識別
        bracket_dir = self.project / "src/[id]"
        bracket_dir.mkdir(parents=True)
        (bracket_dir / "page.tsx").write_text("export default 1;\n", encoding="utf-8")
        (self.project / "src/bin.dat").write_bytes(b"\x00\x01\x02")
        self.git("add", "-A")
        self.git("commit", "-qm", "batch-check")
        tree = git_state.rev(self.project, "HEAD^{tree}")
        texts, existing = git_state.tree_texts(
            self.project, tree, ["src/[id]/page.tsx", "src/bin.dat", "src/missing.py"], max_bytes=5_000_000
        )
        self.assertEqual(texts, {"src/[id]/page.tsx": "export default 1;\n"})
        self.assertEqual(existing, {"src/[id]/page.tsx", "src/bin.dat"})

        # clone_or_copy 動作確認
        src = self.base / "src.txt"
        dst = self.base / "dst.txt"
        src.write_text("hello cow\n", encoding="utf-8")
        safe_env.clone_or_copy(src, dst, use_cow=True)
        self.assertEqual(dst.read_text(encoding="utf-8"), "hello cow\n")
        self.assertFalse(safe_env.clone_or_copy(src, self.base / "dst2.txt", use_cow=False))
        self.assertEqual((self.base / "dst2.txt").read_text(encoding="utf-8"), "hello cow\n")

    def test_run_tests_runner_nonzero_on_missing_or_outside_module(self):
        res = _run(sys.executable, "-B", ROOT / "scripts/run-tests.py", "nonexistent_test_module")
        self.assertNotEqual(res.returncode, 0)
        outside = self.base / "test_rename_files.py"
        outside.write_text("# dummy\n", encoding="utf-8")
        res_out = _run(sys.executable, "-B", ROOT / "scripts/run-tests.py", str(outside))
        self.assertNotEqual(res_out.returncode, 0)


if __name__ == "__main__":
    unittest.main()
