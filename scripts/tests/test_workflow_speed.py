import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from _helpers import (
    REPO_ROOT as ROOT,
    copy_review_scripts,
    init_git_repo,
    load_script_module,
    run_cmd,
    write_executable,
)

agy_client = load_script_module("agy_client", ROOT / "scripts/agy_client.py")
git_state = load_script_module("git_state", ROOT / "scripts/git_state.py")
safe_env = load_script_module("safe_env", ROOT / "scripts/safe_env.py")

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
payload_text = sys.stdin.read()
stdin_file = os.environ.get("FAKE_AGY_STDIN_FILE", "")
if stdin_file:
    open(stdin_file, "w", encoding="utf-8").write(payload_text)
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


class WorkflowSpeedTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="workflow-speed-test-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.skills_root = self.base / "skills-root"
        scripts_dir = self.skills_root / "scripts"
        self.skills_root.mkdir(parents=True)
        (self.skills_root / ".agent-skills-root").write_text("", encoding="utf-8")
        copy_review_scripts(scripts_dir)
        for kind in ("review-plan", "review-changes", "review-architecture"):
            shutil.copytree(ROOT / "skills" / kind / "assets", self.skills_root / "skills" / kind / "assets")
        self.review_script = scripts_dir / "review.py"

        self.project = init_git_repo(self.base / "project", initial_commit=False)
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
        write_executable(self.fakebin / "agy", AGY_STUB)
        write_executable(self.fakebin / "codex", CODEX_STUB)
        write_executable(self.fakebin / "claude", CLAUDE_STUB)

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
        return run_cmd("git", "-C", self.project, *args, check=True)

    def review(self, *args, env_extra=None, input_text=None):
        env = dict(self.env)
        if env_extra:
            env.update(env_extra)
        return run_cmd(
            sys.executable, "-I", "-S", "-B", self.review_script, *args,
            cwd=self.project, env=env, input_text=input_text, check=False,
        )

    def _extract_run_dir(self, res) -> Path:
        lines = [line.split(": ", 1)[1] for line in res.stdout.splitlines() if line.startswith("実行フォルダ: ")]
        self.assertTrue(lines, f"実行フォルダ行が見つかりません:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
        return Path(lines[0])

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
        run_dir = self._extract_run_dir(res)
        info = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(info["candidate_files"], ["src/app.py"])
        self.assertEqual(info["excluded_generated_count"], 2)
        diff_text = (run_dir / "materials/diff.patch").read_text(encoding="utf-8")
        self.assertIn("src/app.py", diff_text)
        self.assertNotIn("dist/out.txt", diff_text)
        self.assertNotIn("package-lock.json", diff_text)
        # materials/repo/ からも生成物・ロックファイルが除外され、repo-files.txt に反映される
        self.assertTrue((run_dir / "materials/repo/src/app.py").is_file())
        self.assertFalse((run_dir / "materials/repo/dist/out.txt").exists())
        self.assertFalse((run_dir / "materials/repo/package-lock.json").exists())
        self.assertFalse((run_dir / "materials/source").exists())
        repo_listing = (run_dir / "materials/repo-files.txt").read_text(encoding="utf-8").splitlines()
        self.assertIn("src/app.py", repo_listing)
        self.assertNotIn("dist/out.txt", repo_listing)
        self.assertNotIn("package-lock.json", repo_listing)

        # --path dist 明示指定時は自動除外されず dist のみが対象（src/app.py は漏れない、repo/dist も含まれる）
        res_path = self.review(
            "exec", "--product", "antigravity", "review-changes", "path-dist",
            "--requirements-file", str(req_file), "--uncommitted", "--path", "dist", "--prepare-only",
        )
        self.assertEqual(res_path.returncode, 0, res_path.stderr)
        rd_path = self._extract_run_dir(res_path)
        info_p = json.loads((rd_path / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(info_p["candidate_files"], ["dist/out.txt"])
        self.assertNotIn("src/app.py", (rd_path / "materials/diff.patch").read_text(encoding="utf-8"))
        self.assertTrue((rd_path / "materials/repo/dist/out.txt").is_file())

        # --include-generated で全件含まれる（repo/ にも生成物・ロックファイルが含まれる）
        res_inc = self.review(
            "exec", "--product", "antigravity", "review-changes", "inc-gen",
            "--requirements-file", str(req_file), "--uncommitted", "--include-generated", "--prepare-only",
        )
        self.assertEqual(res_inc.returncode, 0, res_inc.stderr)
        rd_inc = self._extract_run_dir(res_inc)
        info_inc = json.loads((rd_inc / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(set(info_inc["candidate_files"]), {"src/app.py", "dist/out.txt", "package-lock.json"})
        self.assertTrue((rd_inc / "materials/repo/dist/out.txt").is_file())
        self.assertTrue((rd_inc / "materials/repo/package-lock.json").is_file())

        # サブディレクトリ含む .gitattributes 変更時は属性による自動除外が無効化される（ロックファイルは引き続き除外）
        (self.project / "src/.gitattributes").write_text("*.py linguist-generated=true\n", encoding="utf-8")
        res_attr = self.review(
            "exec", "--product", "antigravity", "review-changes", "attr-mod",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res_attr.returncode, 0, res_attr.stderr)
        rd_attr = self._extract_run_dir(res_attr)
        info_attr = json.loads((rd_attr / "run.json").read_text(encoding="utf-8"))
        self.assertIn("dist/out.txt", info_attr["candidate_files"])
        self.assertIn("src/app.py", info_attr["candidate_files"])
        self.assertTrue((rd_attr / "materials/repo/dist/out.txt").is_file())
        self.assertFalse((rd_attr / "materials/repo/package-lock.json").exists())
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
        rd = self._extract_run_dir(res)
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
        rd2 = self._extract_run_dir(res2)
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
        rd_f2d = self._extract_run_dir(res_f2d)
        self.assertEqual(json.loads((rd_f2d / "run.json").read_text(encoding="utf-8"))["candidate_files"], ["item"])
        self.assertNotIn("item/generated.txt", (rd_f2d / "materials/diff.patch").read_text(encoding="utf-8"))

    def test_inline_hybrid_repo_snapshot_and_commit_source_fallback(self):
        (self.project / "src/app.py").write_text("x = 10\n", encoding="utf-8")
        req_file = self.base / "req.md"
        req_file.write_text("# 要件\nR1: inline 確認\n", encoding="utf-8")

        # 小規模はインライン有効＋nonce タグあり、repo-files.txt はハッシュ登録されるがプロンプト本文にはインライン展開されない
        res = self.review(
            "exec", "--product", "antigravity", "review-changes", "inline-small",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        rd = self._extract_run_dir(res)
        info = json.loads((rd / "run.json").read_text(encoding="utf-8"))
        self.assertTrue(info["inline_mode"])
        self.assertIn("repo-files.txt", info["materials"])
        self.assertIn("src/app.py", info["repo_candidate_materials"])
        prompt_text = (rd / "prompt.md").read_text(encoding="utf-8")
        self.assertIn("<inlined-materials-", prompt_text)
        self.assertIn("x = 10", prompt_text)
        self.assertNotIn('path="materials/repo-files.txt"', prompt_text)

        # materials/repo/ 内の変更後ファイル改ざんが run 時に拒否される
        (rd / "materials/repo/src/app.py").write_text("tampered\n", encoding="utf-8")
        tampered = self.review("run", str(rd), "--effort", "high")
        self.assertEqual(tampered.returncode, 2)
        self.assertIn("資材が変更されています", tampered.stderr)

        # --no-inline かつ 2 ファイル以上でも materials/patches/ は生成されない
        (self.project / "src/extra.py").write_text("y = 20\n", encoding="utf-8")
        res_no = self.review(
            "exec", "--product", "antigravity", "review-changes", "no-inline",
            "--requirements-file", str(req_file), "--uncommitted", "--no-inline", "--prepare-only",
        )
        self.assertEqual(res_no.returncode, 0, res_no.stderr)
        rd_no = self._extract_run_dir(res_no)
        info_no = json.loads((rd_no / "run.json").read_text(encoding="utf-8"))
        self.assertFalse(info_no["inline_mode"])
        self.assertNotIn("patches_count", info_no)
        self.assertFalse((rd_no / "materials/patches").exists())
        self.assertIn("src/extra.py", (rd_no / "materials/repo-files.txt").read_text(encoding="utf-8"))

        # ネイティブ担当（claude-code opus）では 42 KB 未満でも 760 行超の入力が非インラインへフォールバックする
        (self.project / "src/long.py").write_text("".join(f"line_{i} = {i}\n" for i in range(800)), encoding="utf-8")
        res_nat_lines = self.review(
            "exec", "--product", "claude-code", "review-changes", "native-line-cap",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res_nat_lines.returncode, 0, res_nat_lines.stderr)
        rd_nat_lines = self._extract_run_dir(res_nat_lines)
        info_nat_lines = json.loads((rd_nat_lines / "run.json").read_text(encoding="utf-8"))
        self.assertLess(info_nat_lines["diff_bytes"], 42_000)
        self.assertFalse(info_nat_lines["inline_mode"])
        (self.project / "src/long.py").unlink()

        # 70 KB 超〜120 KB 未満の差分は外部 CLI のみ構成でインライン有効、ネイティブ担当あり構成では非インライン
        (self.project / "src/medium.py").write_text("".join(f"line_{i:04d} = 'payload_value_{i:04d}_abcdefghij'\n" for i in range(1800)), encoding="utf-8")
        res_med = self.review(
            "exec", "--product", "antigravity", "review-changes", "inline-70kb",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res_med.returncode, 0, res_med.stderr)
        rd_med = self._extract_run_dir(res_med)
        info_med = json.loads((rd_med / "run.json").read_text(encoding="utf-8"))
        self.assertGreater(info_med["diff_bytes"], 70_000)
        self.assertTrue(info_med["inline_mode"])

        res_nat = self.review(
            "exec", "--product", "claude-code", "review-changes", "native-cap",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res_nat.returncode, 0, res_nat.stderr)
        rd_nat = self._extract_run_dir(res_nat)
        info_nat = json.loads((rd_nat / "run.json").read_text(encoding="utf-8"))
        self.assertFalse(info_nat["inline_mode"])

        # --commit 指定時は repo スナップショットを省き、従来どおり materials/source/ を生成する（prepare --force で残留しない）
        self.git("add", "src/app.py")
        self.git("commit", "-qm", "update-app")
        res_commit = self.review(
            "exec", "--product", "antigravity", "review-changes", "commit-fallback",
            "--requirements-file", str(req_file), "--commit", "HEAD", "--prepare-only",
        )
        self.assertEqual(res_commit.returncode, 0, res_commit.stderr)
        rd_c = self._extract_run_dir(res_commit)
        info_c = json.loads((rd_c / "run.json").read_text(encoding="utf-8"))
        self.assertFalse(info_c["repo_snapshot"])
        self.assertNotIn("repo_candidate_materials", info_c)
        self.assertTrue((rd_c / "materials/source/src/app.py").is_file())
        self.assertFalse((rd_c / "materials/repo").exists())
        self.assertFalse((rd_c / "materials/repo-files.txt").exists())
        self.assertNotIn("materials/repo-files.txt", (rd_c / "prompt.md").read_text(encoding="utf-8"))

        # prepare --force でスナップショット有り→--commit へ切り替えた際に repo_candidate_materials が残留しない
        res_force = self.review(
            "prepare", str(rd_no), "--cd", str(self.project), "--commit", "HEAD", "--force",
        )
        self.assertEqual(res_force.returncode, 0, res_force.stderr)
        info_f = json.loads((rd_no / "run.json").read_text(encoding="utf-8"))
        self.assertFalse(info_f["repo_snapshot"])
        self.assertNotIn("repo_candidate_materials", info_f)
        self.assertTrue((rd_no / "materials/source/src/app.py").is_file())
        self.assertFalse((rd_no / "materials/repo").exists())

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

        run_dir = self._extract_run_dir(res)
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
        # 公開 API 経由で neon-high 欠損キャッシュを作成し、2 回目の通常照会が from_cache=True で欠損を返すことを確認
        (self.project / "src/app.py").write_text("x = 77\n", encoding="utf-8")
        req_file = self.base / "req.md"
        req_file.write_text("# 要件\nR1: cache refresh\n", encoding="utf-8")
        cache_file = self.base / "cache/agent-skills/agy-models.json"
        agy_bin = str(self.fakebin / "agy")
        base_agy_env = {
            "XDG_CACHE_HOME": str(self.base / "cache"),
            "FAKE_AGY_MODELS": "",
            "FAKE_AGY_MODELS_DELAY": "0",
            "FAKE_AGY_MODELS_DONE_FILE": "",
            "FAKE_AGY_MODELS_COUNT_FILE": "",
            "FAKE_AGY_MODELS_EXIT_NONZERO": "",
        }
        stale_env = {**base_agy_env, "FAKE_AGY_MODELS_OUT": "gemini-4-neon-low\ngemini-4-neon-xhigh"}
        with patch.dict(os.environ, stale_env):
            st1, out1, _, _, from_cache1 = agy_client.query_agy_models_with_meta(agy_bin, cwd=self.base)
            self.assertEqual(st1, "ok")
            self.assertFalse(from_cache1)
            self.assertNotIn("gemini-4-neon-high", agy_client.parse_agy_model_list(out1))
            st2, out2, _, _, from_cache2 = agy_client.query_agy_models_with_meta(agy_bin, cwd=self.base)
            self.assertEqual(st2, "ok")
            self.assertTrue(from_cache2)
            self.assertNotIn("gemini-4-neon-high", agy_client.parse_agy_model_list(out2))

        count_file = self.base / "agy-models-count.txt"
        res = self.review(
            "exec", "--product", "antigravity", "review-changes", "cache-refresh",
            "--team", "neon", "--requirements-file", str(req_file), "--uncommitted", "--effort", "high",
            env_extra={**base_agy_env, "FAKE_AGY_MODELS_COUNT_FILE": str(count_file)},
        )
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        # 不在キャッシュに対し追加照会が 1 回だけ行われ、本来の gemini-4-neon-high で完了＋キャッシュも書き戻される
        self.assertEqual(int(count_file.read_text(encoding="utf-8")), 1)
        run_dir = self._extract_run_dir(res)
        status = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(status["results"][0]["model"], "gemini-4-neon-high")
        with patch.dict(os.environ, base_agy_env):
            st3, out3, _, _, from_cache3 = agy_client.query_agy_models_with_meta(agy_bin, cwd=self.base)
            self.assertEqual(st3, "ok")
            self.assertTrue(from_cache3)
            self.assertIn("gemini-4-neon-high", agy_client.parse_agy_model_list(out3))

        # force_refresh 時に nonzero 終了した場合は古い 24h キャッシュを即破棄する
        nz_env = {**base_agy_env, "FAKE_AGY_MODELS_EXIT_NONZERO": "1"}
        with patch.dict(os.environ, nz_env):
            status_nz, _, _, _, _ = agy_client.query_agy_models_with_meta(agy_bin, cwd=self.base, force_refresh=True)
            self.assertEqual(status_nz, "nonzero")
            self.assertFalse(cache_file.exists())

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
        res = run_cmd(sys.executable, "-B", ROOT / "scripts/run-tests.py", "nonexistent_test_module", check=False)
        self.assertNotEqual(res.returncode, 0)
        outside = self.base / "test_rename_files.py"
        outside.write_text("# dummy\n", encoding="utf-8")
        res_out = run_cmd(sys.executable, "-B", ROOT / "scripts/run-tests.py", str(outside), check=False)
        self.assertNotEqual(res_out.returncode, 0)

    def test_check_descriptions_exit_codes_and_strict_mode(self):
        if sys.version_info < (3, 11):
            self.skipTest("check-descriptions.sh requires Python 3.11+")
        mini = self.base / "mini-repo[work]"
        (mini / "scripts").mkdir(parents=True)
        for name in ("check-descriptions.sh", "dist-common.sh"):
            shutil.copy2(ROOT / "scripts" / name, mini / "scripts" / name)
        script = mini / "scripts/check-descriptions.sh"

        # 不正引数は終了コード 2
        bad_arg = run_cmd(script, "--unknown", check=False)
        self.assertEqual(bad_arg.returncode, 2)

        # [] を含むパスでもスキップされず正常な最小 dist は終了コード 0（U+2028 を含む description も破損しない）
        skill_dir = mini / "dist/codex/skills/sample-skill"
        (skill_dir / "agents").mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text('---\nname: sample-skill\ndescription: "短い\u2028説明"\n---\n', encoding="utf-8")
        (skill_dir / "agents/openai.yaml").write_text(
            'interface:\n  short_description: "短い"\n  default_prompt: "$sample-skill 実行"\n',
            encoding="utf-8",
        )
        ok_res = run_cmd(script, check=False)
        self.assertEqual(ok_res.returncode, 0, ok_res.stderr + ok_res.stdout)
        self.assertIn("codex/sample-skill", ok_res.stdout)

        # 文字数超過のみは既定 0、--strict 時 1
        (skill_dir / "SKILL.md").write_text(
            '---\nname: sample-skill\ndescription: "' + ("あ" * 201) + '"\n---\n',
            encoding="utf-8",
        )
        warn_res = run_cmd(script, check=False)
        self.assertEqual(warn_res.returncode, 0, warn_res.stderr + warn_res.stdout)
        self.assertIn("上限超え", warn_res.stdout)
        strict_res = run_cmd(script, "--strict", check=False)
        self.assertEqual(strict_res.returncode, 1)

        # 構造エラー（openai.yaml の必須項目欠落・display_name あり）は --strict なしでも 1
        (skill_dir / "SKILL.md").write_text('---\nname: sample-skill\ndescription: "短い説明"\n---\n', encoding="utf-8")
        (skill_dir / "agents/openai.yaml").write_text('interface:\n  display_name: "bad"\n', encoding="utf-8")
        struct_res = run_cmd(script, check=False)
        self.assertEqual(struct_res.returncode, 1)
        self.assertIn("openai.yaml に short_description がない", struct_res.stdout)
        self.assertIn("openai.yaml に default_prompt がない", struct_res.stdout)
        self.assertIn("openai.yaml に display_name がある", struct_res.stdout)

    def test_partial_inline_preserves_mandatory_and_skips_oversized_optional(self):
        # 巨大な AGENTS.md（ネイティブ上限 42KB 超）があっても、ネイティブ担当ありで必須資料＋小規模変更後ファイルはインライン維持される
        (self.project / "AGENTS.md").write_text("# Rules\n" + ("rule line " * 10 + "\n") * 500, encoding="utf-8")
        self.git("add", "AGENTS.md")
        self.git("commit", "-qm", "add-large-agents")
        (self.project / "src/app.py").write_text("x = 123\n", encoding="utf-8")
        req_file = self.base / "req-partial.md"
        req_file.write_text("# 要件\nR1: 部分インライン確認\n", encoding="utf-8")

        res = self.review(
            "exec", "--product", "claude-code", "review-changes", "partial-inline",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        rd = self._extract_run_dir(res)
        info = json.loads((rd / "run.json").read_text(encoding="utf-8"))
        self.assertTrue(info["inline_mode"])
        prompt_text = (rd / "prompt.md").read_text(encoding="utf-8")
        # 必須資料と変更後ファイル（materials/repo/src/app.py）は同梱され、巨大な AGENTS.md と repo-files.txt は未同梱
        self.assertIn('path="materials/requirements.md"', prompt_text)
        self.assertIn('path="materials/diff.patch"', prompt_text)
        self.assertIn('path="materials/repo/src/app.py"', prompt_text)
        self.assertNotIn('path="materials/project-instructions/AGENTS.md"', prompt_text)
        self.assertNotIn('path="materials/repo-files.txt"', prompt_text)
        self.assertIn("inlined: false", prompt_text)
        # <review-metadata> の materials 各要素に inlined フラグが付与されている
        meta_raw = prompt_text.split("<review-metadata>\n", 1)[1].split("\n</review-metadata>", 1)[0]
        meta = json.loads(meta_raw)
        by_path = {entry["path"]: entry["inlined"] for entry in meta["materials"]}
        self.assertTrue(by_path["materials/requirements.md"])
        self.assertTrue(by_path["materials/diff.patch"])
        self.assertFalse(by_path["materials/project-instructions/AGENTS.md"])
        self.assertFalse(by_path["materials/repo-files.txt"])

        # --commit（スナップショットなし）経路でも未同梱の AGENTS.md がある場合は inlined: false 案内と source/* 同梱が出る
        (self.project / "ref.txt").write_text("ref content\n", encoding="utf-8")
        self.git("add", "src/app.py", "ref.txt")
        self.git("commit", "-qm", "commit-partial-inline")
        res_commit = self.review(
            "exec", "--product", "claude-code", "review-changes", "partial-inline-commit",
            "--requirements-file", str(req_file), "--commit", "HEAD", "--reference", "ref.txt", "--prepare-only",
        )
        self.assertEqual(res_commit.returncode, 0, res_commit.stderr)
        rd_c = self._extract_run_dir(res_commit)
        prompt_c = (rd_c / "prompt.md").read_text(encoding="utf-8")
        self.assertIn('path="materials/reference/ref.txt"', prompt_c)
        self.assertIn('path="materials/source/src/app.py"', prompt_c)
        self.assertNotIn('path="materials/project-instructions/AGENTS.md"', prompt_c)
        self.assertIn("inlined: false", prompt_c)

    def test_agy_worker_receives_resolved_absolute_paths_without_changing_prompt_hash(self):
        (self.project / "src/app.py").write_text("x = 77\n", encoding="utf-8")
        req_file = self.base / "req-agy-path.md"
        req_file.write_text("# 要件\nR1: agy 絶対パス案内確認\n", encoding="utf-8")
        stdin_capture = self.base / "agy-stdin.json"

        # 1. repo スナップショットあり：materials と materials/repo の両絶対パスがヘッダーに入り、prompt.md は不変
        res = self.review(
            "exec", "--product", "antigravity", "review-changes", "agy-abs-repo",
            "--team", "neon", "--requirements-file", str(req_file), "--uncommitted", "--effort", "high",
            env_extra={"FAKE_AGY_STDIN_FILE": str(stdin_capture)},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        rd = self._extract_run_dir(res)
        prompt_text = (rd / "prompt.md").read_text(encoding="utf-8")
        self.assertNotIn("ルート絶対パス", prompt_text)
        payload = json.loads(stdin_capture.read_text(encoding="utf-8"))
        content = payload["message"]["content"]
        self.assertIn("読み取り・検索ツール（read_file 等）には必ず以下の絶対パスを使うこと: /", content)
        self.assertIn("/materials\n", content)
        self.assertIn("変更後ファイル・周辺コードのルート絶対パス: /", content)
        self.assertIn("/materials/repo\n", content)

        # 2. --commit（repo スナップショットなし）：materials のみ記載され materials/repo 行は出ない
        self.git("add", "src/app.py")
        self.git("commit", "-qm", "commit-for-agy-path")
        stdin_commit = self.base / "agy-stdin-commit.json"
        res_commit = self.review(
            "exec", "--product", "antigravity", "review-changes", "agy-abs-commit",
            "--team", "neon", "--requirements-file", str(req_file), "--commit", "HEAD", "--effort", "high",
            env_extra={"FAKE_AGY_STDIN_FILE": str(stdin_commit)},
        )
        self.assertEqual(res_commit.returncode, 0, res_commit.stderr)
        content_commit = json.loads(stdin_commit.read_text(encoding="utf-8"))["message"]["content"]
        self.assertIn("読み取り・検索ツール（read_file 等）には必ず以下の絶対パスを使うこと: /", content_commit)
        self.assertNotIn("変更後ファイル・周辺コードのルート絶対パス:", content_commit)

        # 3. check_prompt_limit は絶対パス長マージンを含めて上限判定し、reserve_path_margin=False で旧基準も維持する
        review_providers = load_script_module("review_providers", ROOT / "scripts/review_providers.py")
        base_overhead = len(review_providers.agy_request_payload("", allow_read=True))
        near_limit_prompt = "a" * (review_providers.AGY_MAX_PROMPT_BYTES - base_overhead - 50)
        self.assertIsNotNone(review_providers.check_prompt_limit("agy", near_limit_prompt, allow_read=True))
        self.assertIsNone(review_providers.check_prompt_limit("agy", near_limit_prompt, allow_read=True, reserve_path_margin=False))

        # 4. 事前チェックを通過して実パス込みで初めて超過する場合も invoke() が skipped_oversized を返す
        with TemporaryDirectory(prefix="agy-final-limit-") as tmp_dir:
            run_dir = Path(tmp_dir) / "run"
            mat_dir = run_dir / "materials"
            (mat_dir / "repo").mkdir(parents=True)
            with patch.object(review_providers, "resolve_cli", return_value=str(self.fakebin / "agy")):
                with patch.object(
                    review_providers,
                    "check_prompt_limit",
                    side_effect=[None, "agy の入力上限を超えています（実パス超過）"],
                ):
                    row = review_providers.invoke(
                        "neon", "short prompt", "high", run_dir,
                        {"gemini-4-neon-high"}, "", product="antigravity", materials_dir=mat_dir,
                    )
            self.assertEqual(row["status"], "skipped_oversized")
            self.assertIn("実パス超過", row["reason"])


if __name__ == "__main__":
    unittest.main()
