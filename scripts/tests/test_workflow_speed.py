from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from _helpers import (
    REPO_ROOT as ROOT,
    init_git_repo,
    load_script_module,
    run_cmd,
    setup_review_checkout,
    write_executable,
)

agy_client = load_script_module("agy_client", ROOT / "scripts/agy_client.py")
git_state = load_script_module("git_state", ROOT / "scripts/git_state.py")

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
        scripts_dir = setup_review_checkout(self.skills_root, marker_text="")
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

    def _extract_prompt_metadata(self, target: Path | str) -> dict:
        prompt_text = (target / "prompt.md").read_text(encoding="utf-8") if isinstance(target, Path) else target
        raw = prompt_text.split("<review-metadata>\n", 1)[1].split("\n</review-metadata>", 1)[0]
        return json.loads(raw)

    def _load_isolated_review_module(self, label: str):
        isolated_names = (
            "safe_env", "git_state", "agy_client", "review_config", "review_providers", "review_diff", "review",
        )
        saved_modules = {name: sys.modules.get(name) for name in isolated_names}
        saved_path = list(sys.path)
        for name in isolated_names:
            sys.modules.pop(name, None)
        try:
            return load_script_module(label, self.review_script)
        finally:
            for name, mod in saved_modules.items():
                if mod is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = mod
            sys.path[:] = saved_path

    def test_generated_and_lockfile_auto_exclusion_and_edge_cases(self):
        # 通常変更 + dist/* (linguist-generated) + package-lock.json
        (self.project / "src/app.py").write_text("x = 2\n", encoding="utf-8")
        (self.project / "dist/out.txt").write_text("gen1\n", encoding="utf-8")
        (self.project / "package-lock.json").write_text('{"lockfileVersion": 3, "v": 2}\n', encoding="utf-8")

        req_file = self.base / "req.md"
        req_file.write_text("# 要件\nR1: app を 2 に更新\n", encoding="utf-8")

        res = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "excl-test",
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
        # materials/source/ にも生成物・ロックファイルが含まれず、materials/repo/ は生成されない
        self.assertTrue((run_dir / "materials/source/src/app.py").is_file())
        self.assertFalse((run_dir / "materials/source/dist/out.txt").exists())
        self.assertFalse((run_dir / "materials/source/package-lock.json").exists())
        self.assertFalse((run_dir / "materials/repo").exists())

        # --path dist 明示指定時は自動除外されず dist のみが対象（src/app.py は漏れない、source/dist も含まれる）
        res_path = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "path-dist",
            "--requirements-file", str(req_file), "--uncommitted", "--path", "dist", "--prepare-only",
        )
        self.assertEqual(res_path.returncode, 0, res_path.stderr)
        rd_path = self._extract_run_dir(res_path)
        info_p = json.loads((rd_path / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(info_p["candidate_files"], ["dist/out.txt"])
        self.assertNotIn("src/app.py", (rd_path / "materials/diff.patch").read_text(encoding="utf-8"))
        self.assertTrue((rd_path / "materials/source/dist/out.txt").is_file())

        # --include-generated で全件含まれる（source/ にも生成物・ロックファイルが含まれる）
        res_inc = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "inc-gen",
            "--requirements-file", str(req_file), "--uncommitted", "--include-generated", "--prepare-only",
        )
        self.assertEqual(res_inc.returncode, 0, res_inc.stderr)
        rd_inc = self._extract_run_dir(res_inc)
        info_inc = json.loads((rd_inc / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(set(info_inc["candidate_files"]), {"src/app.py", "dist/out.txt", "package-lock.json"})
        self.assertTrue((rd_inc / "materials/source/dist/out.txt").is_file())
        self.assertTrue((rd_inc / "materials/source/package-lock.json").is_file())

        # サブディレクトリ含む .gitattributes 変更時は属性による自動除外が無効化される（ロックファイルは引き続き除外）
        (self.project / "src/.gitattributes").write_text("*.py linguist-generated=true\n", encoding="utf-8")
        res_attr = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "attr-mod",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res_attr.returncode, 0, res_attr.stderr)
        rd_attr = self._extract_run_dir(res_attr)
        info_attr = json.loads((rd_attr / "run.json").read_text(encoding="utf-8"))
        self.assertIn("dist/out.txt", info_attr["candidate_files"])
        self.assertIn("src/app.py", info_attr["candidate_files"])
        self.assertTrue((rd_attr / "materials/source/dist/out.txt").is_file())
        self.assertFalse((rd_attr / "materials/source/package-lock.json").exists())
        (self.project / "src/.gitattributes").unlink()

    def test_all_generated_fallback_and_staged_one_side_empty(self):
        # 生成物のみ変更時は空エラーにならず含まれる
        (self.project / "dist/out.txt").write_text("gen-only\n", encoding="utf-8")
        req_file = self.base / "req.md"
        req_file.write_text("# 要件\nR1: 生成物のみ更新\n", encoding="utf-8")
        res = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "gen-only",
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
            "exec", "--product", "antigravity", "review-code-changes", "staged-gen",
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
            "exec", "--product", "antigravity", "review-code-changes", "file-to-dir",
            "--requirements-file", str(req_file), "--uncommitted", "--exclude-path", "item/generated.txt", "--prepare-only",
        )
        self.assertEqual(res_f2d.returncode, 0, res_f2d.stderr)
        rd_f2d = self._extract_run_dir(res_f2d)
        self.assertEqual(json.loads((rd_f2d / "run.json").read_text(encoding="utf-8"))["candidate_files"], ["item"])
        self.assertNotIn("item/generated.txt", (rd_f2d / "materials/diff.patch").read_text(encoding="utf-8"))

    def test_inline_hybrid_source_and_all_inlined_flag(self):
        (self.project / "src/app.py").write_text("x = 10\n", encoding="utf-8")
        req_file = self.base / "req.md"
        req_file.write_text("# 要件\nR1: inline 確認\n", encoding="utf-8")

        # 小規模は全資料インライン有効（inline_mode=True, all_inlined=True）、materials/source/ に保存される
        res = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "inline-small",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        rd = self._extract_run_dir(res)
        info = json.loads((rd / "run.json").read_text(encoding="utf-8"))
        self.assertTrue(info["inline_mode"])
        self.assertTrue(info["all_inlined"])
        self.assertIn("source/src/app.py", info["materials"])
        self.assertNotIn("repo-files.txt", info["materials"])
        prompt_text = (rd / "prompt.md").read_text(encoding="utf-8")
        self.assertIn("<inlined-materials-", prompt_text)
        self.assertIn("全資料が末尾の `<inlined-materials-", prompt_text)
        self.assertIn("x = 10", prompt_text)
        self.assertFalse((rd / "materials/repo").exists())

        # materials/source/ 内の変更後ファイル改ざんが run 時に拒否される
        (rd / "materials/source/src/app.py").write_text("tampered\n", encoding="utf-8")
        tampered = self.review("run", str(rd), "--effort", "high")
        self.assertEqual(tampered.returncode, 2)
        self.assertIn("資材が変更されています", tampered.stderr)

        # --no-inline かつ 2 ファイル以上でも materials/patches/ は生成されない
        (self.project / "src/extra.py").write_text("y = 20\n", encoding="utf-8")
        res_no = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "no-inline",
            "--requirements-file", str(req_file), "--uncommitted", "--no-inline", "--prepare-only",
        )
        self.assertEqual(res_no.returncode, 0, res_no.stderr)
        rd_no = self._extract_run_dir(res_no)
        info_no = json.loads((rd_no / "run.json").read_text(encoding="utf-8"))
        self.assertFalse(info_no["inline_mode"])
        self.assertFalse(info_no["all_inlined"])
        self.assertNotIn("patches_count", info_no)
        self.assertFalse((rd_no / "materials/patches").exists())
        self.assertTrue((rd_no / "materials/source/src/extra.py").is_file())

        # ネイティブ担当（claude-code opus）では 42 KB 未満でも 760 行超の差分は非インラインへフォールバックし、
        # 必須テキスト入力（requirements.md）のみ部分インラインを維持する。必須入力自体が 760 行超の場合は非インラインになる。
        (self.project / "src/long.py").write_text("".join(f"line_{i} = {i}\n" for i in range(800)), encoding="utf-8")
        res_nat_lines = self.review(
            "exec", "--product", "claude-code", "review-code-changes", "native-line-cap",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res_nat_lines.returncode, 0, res_nat_lines.stderr)
        rd_nat_lines = self._extract_run_dir(res_nat_lines)
        info_nat_lines = json.loads((rd_nat_lines / "run.json").read_text(encoding="utf-8"))
        self.assertLess(info_nat_lines["diff_bytes"], 42_000)
        self.assertTrue(info_nat_lines["inline_mode"])
        by_path_nat_lines = {
            e["path"]: e["inlined"] for e in self._extract_prompt_metadata(rd_nat_lines)["materials"]
        }
        self.assertTrue(by_path_nat_lines["materials/requirements.md"])
        self.assertFalse(by_path_nat_lines["materials/diff.patch"])

        long_req = self.base / "req-800lines.md"
        long_req.write_text("".join(f"R{i}: check\n" for i in range(800)), encoding="utf-8")
        res_nat_req_lines = self.review(
            "exec", "--product", "claude-code", "review-code-changes", "native-req-line-cap",
            "--requirements-file", str(long_req), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res_nat_req_lines.returncode, 0, res_nat_req_lines.stderr)
        rd_nat_req_lines = self._extract_run_dir(res_nat_req_lines)
        info_nat_req_lines = json.loads((rd_nat_req_lines / "run.json").read_text(encoding="utf-8"))
        self.assertFalse(info_nat_req_lines["inline_mode"])
        (self.project / "src/long.py").unlink()

        # 70 KB 超〜120 KB 未満の差分は外部 CLI のみ構成で差分も含めてインライン有効、ネイティブ担当あり構成では差分は非インライン
        (self.project / "src/medium.py").write_text("".join(f"line_{i:04d} = 'payload_value_{i:04d}_abcdefghij'\n" for i in range(1800)), encoding="utf-8")
        res_med = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "inline-70kb",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res_med.returncode, 0, res_med.stderr)
        rd_med = self._extract_run_dir(res_med)
        info_med = json.loads((rd_med / "run.json").read_text(encoding="utf-8"))
        self.assertGreater(info_med["diff_bytes"], 70_000)
        self.assertTrue(info_med["inline_mode"])
        by_path_med = {e["path"]: e["inlined"] for e in self._extract_prompt_metadata(rd_med)["materials"]}
        self.assertTrue(by_path_med["materials/diff.patch"])

        res_nat = self.review(
            "exec", "--product", "claude-code", "review-code-changes", "native-cap",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res_nat.returncode, 0, res_nat.stderr)
        rd_nat = self._extract_run_dir(res_nat)
        info_nat = json.loads((rd_nat / "run.json").read_text(encoding="utf-8"))
        self.assertTrue(info_nat["inline_mode"])
        by_path_nat = {e["path"]: e["inlined"] for e in self._extract_prompt_metadata(rd_nat)["materials"]}
        self.assertTrue(by_path_nat["materials/requirements.md"])
        self.assertFalse(by_path_nat["materials/diff.patch"])

        # --commit 指定時も materials/source/ を生成する
        self.git("add", "src/app.py")
        self.git("commit", "-qm", "update-app")
        res_commit = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "commit-fallback",
            "--requirements-file", str(req_file), "--commit", "HEAD", "--prepare-only",
        )
        self.assertEqual(res_commit.returncode, 0, res_commit.stderr)
        rd_c = self._extract_run_dir(res_commit)
        info_c = json.loads((rd_c / "run.json").read_text(encoding="utf-8"))
        self.assertNotIn("repo_snapshot", info_c)
        self.assertNotIn("repo_candidate_materials", info_c)
        self.assertTrue((rd_c / "materials/source/src/app.py").is_file())
        self.assertFalse((rd_c / "materials/repo").exists())

        res_force = self.review(
            "prepare", str(rd_no), "--cd", str(self.project), "--commit", "HEAD", "--force",
        )
        self.assertEqual(res_force.returncode, 0, res_force.stderr)
        info_f = json.loads((rd_no / "run.json").read_text(encoding="utf-8"))
        self.assertNotIn("repo_snapshot", info_f)
        self.assertTrue((rd_no / "materials/source/src/app.py").is_file())
        self.assertFalse((rd_no / "materials/repo").exists())

    def test_exec_validation_cleanup_and_metrics_and_nonblocking_agy(self):
        # 必須入力未指定・空・テンプレート一致は run_dir を作らず exit 2
        artifacts_parent = self.skills_root / "artifacts/review-code-changes/antigravity"
        before_dirs = set(artifacts_parent.iterdir()) if artifacts_parent.is_dir() else set()
        bad_missing = self.review("exec", "--product", "antigravity", "review-code-changes", "bad-1", "--uncommitted", "--effort", "high")
        self.assertEqual(bad_missing.returncode, 2)
        self.assertIn("--requirements-file", bad_missing.stderr)
        self.assertNotIn("または --requirements", bad_missing.stderr)
        tpl_req = self.base / "tpl-req.md"
        tpl_req.write_text("# 依頼と受け入れ条件\n\nR1: \n", encoding="utf-8")
        bad_template = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "bad-2",
            "--requirements-file", str(tpl_req), "--uncommitted", "--effort", "high",
        )
        self.assertEqual(bad_template.returncode, 2)
        self.assertIn("実質的な内容を記入してください", bad_template.stderr)
        # 種別外の --design-file は拒否される
        nodiff_req = self.base / "nodiff-req.md"
        nodiff_req.write_text("R1: 確認\n", encoding="utf-8")
        bad_disallowed = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "bad-disallowed",
            "--requirements-file", str(nodiff_req), "--design-file", str(nodiff_req),
            "--uncommitted", "--effort", "high",
        )
        self.assertEqual(bad_disallowed.returncode, 2)
        self.assertIn("--design-file を指定できません", bad_disallowed.stderr)
        # 差分なし（prepare 失敗）でも run_dir が削除される
        bad_nodiff = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "bad-nodiff",
            "--requirements-file", str(nodiff_req), "--uncommitted", "--effort", "high",
        )
        self.assertEqual(bad_nodiff.returncode, 2)
        after_dirs = set(artifacts_parent.iterdir()) if artifacts_parent.is_dir() else set()
        self.assertEqual(before_dirs, after_dirs)

        # 複数 stdin (-) 同時指定は拒否
        bad_stdin = self.review(
            "exec", "--product", "antigravity", "review-implementation-approach", "bad-stdin",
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
            "exec", "--product", "antigravity", "review-code-changes", "full-metrics",
            "--team", "neon", "--team", "astra", "--team", "opus",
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
        # astra: item.started + item.completed で二重計上されず 1 tool
        self.assertEqual(by_rev["astra"]["tool_calls"], 1)
        self.assertEqual(by_rev["astra"]["cache_read_tokens"], 80)
        # opus: turns=2 + snake_case トークン
        self.assertEqual(by_rev["opus"]["turns"], 2)
        self.assertEqual(by_rev["opus"]["thinking_tokens"], 15)
        self.assertEqual(by_rev["opus"]["cache_read_tokens"], 120)

        # allow_abbrev=False 回帰検証: 実在ファイルパスを渡しても旧インライン引数の前方一致短縮を許さない
        valid_req_file = self.base / "valid-req.md"
        valid_req_file.write_text("# 要件\nR1: 短縮拒否テスト\n", encoding="utf-8")
        valid_des_file = self.base / "valid-des.md"
        valid_des_file.write_text("# 設計\n案A\n", encoding="utf-8")
        valid_fixes_file = self.base / "valid-fixes.md"
        valid_fixes_file.write_text("# 修正\nF1: 修正済み\n", encoding="utf-8")
        (self.project / "src/app.py").write_text("x = 43\n", encoding="utf-8")

        plan_artifacts = self.skills_root / "artifacts/review-implementation-approach/antigravity"
        before_changes_dirs = set(artifacts_parent.iterdir()) if artifacts_parent.is_dir() else set()
        before_plan_dirs = set(plan_artifacts.iterdir()) if plan_artifacts.is_dir() else set()

        abbrev_req = self.review(
            "exec", "--product", "antigravity", "changes", "abbrev-req",
            "--requirements", str(valid_req_file), "--commit", "HEAD", "--prepare-only",
        )
        self.assertEqual(abbrev_req.returncode, 2)
        self.assertIn("unrecognized arguments: --requirements ", abbrev_req.stderr)

        abbrev_des = self.review(
            "exec", "--product", "antigravity", "plan", "abbrev-des",
            "--requirements-file", str(valid_req_file), "--design", str(valid_des_file), "--prepare-only",
        )
        self.assertEqual(abbrev_des.returncode, 2)
        self.assertIn("unrecognized arguments: --design ", abbrev_des.stderr)

        abbrev_fixes = self.review(
            "exec", "--product", "antigravity", "changes", "abbrev-fixes",
            "--followup", str(run_dir), "--fixes", str(valid_fixes_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(abbrev_fixes.returncode, 2)
        self.assertIn("unrecognized arguments: --fixes ", abbrev_fixes.stderr)

        after_changes_dirs = set(artifacts_parent.iterdir()) if artifacts_parent.is_dir() else set()
        after_plan_dirs = set(plan_artifacts.iterdir()) if plan_artifacts.is_dir() else set()
        self.assertEqual(before_changes_dirs, after_changes_dirs)
        self.assertEqual(before_plan_dirs, after_plan_dirs)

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
            "exec", "--product", "antigravity", "review-code-changes", "cache-refresh",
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

    def test_tree_texts_batch(self):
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
            "exec", "--product", "claude-code", "review-code-changes", "partial-inline",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        rd = self._extract_run_dir(res)
        info = json.loads((rd / "run.json").read_text(encoding="utf-8"))
        self.assertTrue(info["inline_mode"])
        prompt_text = (rd / "prompt.md").read_text(encoding="utf-8")
        # 必須資料と変更後ファイル（materials/source/src/app.py）は同梱され、巨大な AGENTS.md は未同梱
        self.assertFalse(info["all_inlined"])
        self.assertIn('path="materials/requirements.md"', prompt_text)
        self.assertIn('path="materials/diff.patch"', prompt_text)
        self.assertIn('path="materials/source/src/app.py"', prompt_text)
        self.assertNotIn('path="materials/project-instructions/AGENTS.md"', prompt_text)
        self.assertIn("inlined: false", prompt_text)
        # <review-metadata> の materials 各要素に inlined フラグが付与されている
        meta = self._extract_prompt_metadata(prompt_text)
        by_path = {entry["path"]: entry["inlined"] for entry in meta["materials"]}
        self.assertTrue(by_path["materials/requirements.md"])
        self.assertTrue(by_path["materials/diff.patch"])
        self.assertFalse(by_path["materials/project-instructions/AGENTS.md"])

        # --commit（スナップショットなし）経路でも未同梱の AGENTS.md がある場合は inlined: false 案内と source/* 同梱が出る
        (self.project / "ref.txt").write_text("ref content\n", encoding="utf-8")
        self.git("add", "src/app.py", "ref.txt")
        self.git("commit", "-qm", "commit-partial-inline")
        res_commit = self.review(
            "exec", "--product", "claude-code", "review-code-changes", "partial-inline-commit",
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

        # 1. 全同梱（all_inlined=True）時は静的ヘッダで起動し、materials/ パスは渡さない
        res = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "agy-all-inlined",
            "--team", "neon", "--requirements-file", str(req_file), "--uncommitted", "--effort", "high",
            env_extra={"FAKE_AGY_STDIN_FILE": str(stdin_capture)},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        rd = self._extract_run_dir(res)
        self.assertTrue(json.loads((rd / "run.json").read_text(encoding="utf-8"))["all_inlined"])
        prompt_text = (rd / "prompt.md").read_text(encoding="utf-8")
        self.assertNotIn("ルート絶対パス", prompt_text)
        payload = json.loads(stdin_capture.read_text(encoding="utf-8"))
        content = payload["message"]["content"]
        self.assertIn("一切のツール呼び出し", content)
        self.assertNotIn("読み取り・検索ツール（read_file 等）には必ず以下の絶対パスを使うこと:", content)

        # 2. 非インライン（--no-inline, all_inlined=False）時は materials 絶対パスがヘッダーに入り、materials/repo 行は出ない
        stdin_noinline = self.base / "agy-stdin-noinline.json"
        res_noinline = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "agy-abs-noinline",
            "--team", "neon", "--requirements-file", str(req_file), "--uncommitted", "--no-inline", "--effort", "high",
            env_extra={"FAKE_AGY_STDIN_FILE": str(stdin_noinline)},
        )
        self.assertEqual(res_noinline.returncode, 0, res_noinline.stderr)
        content_noinline = json.loads(stdin_noinline.read_text(encoding="utf-8"))["message"]["content"]
        self.assertIn("読み取り・検索ツール（read_file 等）には必ず以下の絶対パスを使うこと: /", content_noinline)
        self.assertIn("/materials\n", content_noinline)
        self.assertNotIn("変更後ファイル・周辺コードのルート絶対パス:", content_noinline)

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

    def test_record_answer_file_stdin_atomic_idempotent_and_guards(self):
        # claude-code review-code-changes でネイティブ担当 opus を用意
        req_file = self.base / "req-rec.md"
        req_file.write_text("# 要件\nR1: record --answer-file テスト\n", encoding="utf-8")
        (self.project / "src/app.py").write_text("x = 301\n", encoding="utf-8")
        prep_res = self.review(
            "exec", "--product", "claude-code", "review-code-changes", "rec-af",
            "--team", "opus", "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(prep_res.returncode, 0, prep_res.stderr)
        rd = self._extract_run_dir(prep_res)

        # 1. --failed と --answer-file の同時指定、空指定、旧廃止 --answer は exit 2 で拒否
        ans_src = self.base / "ans-v1.md"
        ans_src.write_text("指摘なし\r\nR1: OK（src/app.py）\r\n", encoding="utf-8")
        both_err = self.review("record", str(rd), "opus", "--failed", "--answer-file", str(ans_src))
        self.assertEqual(both_err.returncode, 2)
        self.assertIn("同時に指定できません", both_err.stderr)

        empty_arg = self.review("record", str(rd), "opus", "--answer-file", "")
        self.assertEqual(empty_arg.returncode, 2)

        old_opt = self.review("record", str(rd), "opus", "--answer", str(ans_src))
        self.assertEqual(old_opt.returncode, 2)

        # 2. 空文字（ファイル / stdin）、symlink ファイル、非 UTF-8 入力（ファイル / stdin）は拒否
        empty_file = self.base / "empty.md"
        empty_file.write_text("  \n\t\n", encoding="utf-8")
        self.assertEqual(self.review("record", str(rd), "opus", "--answer-file", str(empty_file)).returncode, 2)
        self.assertEqual(self.review("record", str(rd), "opus", "--answer-file", "-", input_text=" \n ").returncode, 2)

        sym_file = self.base / "sym.md"
        sym_file.symlink_to(ans_src)
        self.assertEqual(self.review("record", str(rd), "opus", "--answer-file", str(sym_file)).returncode, 2)

        bad_bin = self.base / "bad-utf8.md"
        bad_bin.write_bytes(b"\xff\xfe\x80")
        self.assertEqual(self.review("record", str(rd), "opus", "--answer-file", str(bad_bin)).returncode, 2)

        bad_stdin = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(self.review_script), "record", str(rd), "opus", "--answer-file", "-"],
            cwd=self.project, env=self.env, input=b"\xff\xfe\x80", capture_output=True, check=False,
        )
        self.assertEqual(bad_stdin.returncode, 2)
        self.assertIn("UTF-8", bad_stdin.stderr.decode("utf-8", errors="replace"))
        self.assertFalse((rd / "opus/answer.md").exists())
        self.assertFalse((rd / "status.json").exists())

        # 3. まず --failed にした後でも、未完了状態として --answer-file <path> で上書き完了できる（\r\n 含む内容一致）
        fail_rec = self.review("record", str(rd), "opus", "--failed", "--reason", "初回失敗")
        self.assertEqual(fail_rec.returncode, 1)
        ok_file = self.review("record", str(rd), "opus", "--answer-file", str(ans_src))
        self.assertEqual(ok_file.returncode, 0, ok_file.stderr)
        ans_path = rd / "opus/answer.md"
        self.assertEqual(ans_path.read_bytes().decode("utf-8"), "指摘なし\r\nR1: OK（src/app.py）\r\n")
        self.assertEqual(json.loads((rd / "status.json").read_text(encoding="utf-8"))["status"], "completed")

        # 4. 既に completed かつ answer.md 存在時：同一本文は status.json（effort/elapsed_seconds 等）を書き換えず冪等成功、
        #    異なる本文・遅着 --failed・answer.md 欠損時はエラーで拒否する
        status_before = json.loads((rd / "status.json").read_text(encoding="utf-8"))
        idem_file = self.review("record", str(rd), "opus", "--answer-file", str(ans_src), "--effort", "low")
        self.assertEqual(idem_file.returncode, 0, idem_file.stderr)
        self.assertEqual(json.loads((rd / "status.json").read_text(encoding="utf-8")), status_before)
        idem_stdin = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(self.review_script), "record", str(rd), "opus", "--answer-file", "-"],
            cwd=self.project, env=self.env, input="指摘なし\r\nR1: OK（src/app.py）\r\n".encode("utf-8"),
            capture_output=True, check=False,
        )
        self.assertEqual(idem_stdin.returncode, 0, idem_stdin.stderr.decode("utf-8", errors="replace"))
        self.assertEqual(json.loads((rd / "status.json").read_text(encoding="utf-8")), status_before)

        late_fail = self.review("record", str(rd), "opus", "--failed", "--reason", "遅着失敗")
        self.assertEqual(late_fail.returncode, 2)
        self.assertEqual(json.loads((rd / "status.json").read_text(encoding="utf-8")), status_before)

        diff_file = self.base / "ans-v2.md"
        diff_file.write_text("異なる回答内容\n", encoding="utf-8")
        diff_err_file = self.review("record", str(rd), "opus", "--answer-file", str(diff_file))
        self.assertEqual(diff_err_file.returncode, 2)
        diff_err_stdin = self.review("record", str(rd), "opus", "--answer-file", "-", input_text="異なる標準入力\n")
        self.assertEqual(diff_err_stdin.returncode, 2)
        self.assertEqual(ans_path.read_bytes().decode("utf-8"), "指摘なし\r\nR1: OK（src/app.py）\r\n")

        # 5. completed だが answer.md が欠損している場合は照合不能として拒否する
        ans_path.unlink()
        missing_err = self.review("record", str(rd), "opus", "--answer-file", "-", input_text="再作成された回答\n")
        self.assertEqual(missing_err.returncode, 2)
        self.assertFalse(ans_path.exists())

        # 6. --answer-file の読み取り・検証・書き込みが status.lock ロック内で処理されること（および既存引数なし record 互換）
        review_mod = self._load_isolated_review_module("review_rec_lock")
        self.assertEqual(review_mod.ARTIFACTS.resolve(), (self.skills_root / "artifacts").resolve())
        prep_res2 = self.review(
            "exec", "--product", "claude-code", "review-code-changes", "rec-lock",
            "--team", "opus", "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(prep_res2.returncode, 0, prep_res2.stderr)
        rd2 = self._extract_run_dir(prep_res2)

        events = []
        orig_lock = review_mod.lock_file
        orig_read_stdin = review_mod._read_stdin_utf8
        orig_write_atomic = review_mod.write_text_atomic
        orig_write_json = review_mod.write_json_atomic

        class _LockSpy:
            def __init__(self, inner):
                self._inner = inner

            def __enter__(self):
                events.append("lock_enter")
                return self._inner.__enter__()

            def __exit__(self, *exc):
                events.append("lock_exit")
                return self._inner.__exit__(*exc)

        def wrapped_lock(path, *, blocking):
            return _LockSpy(orig_lock(path, blocking=blocking))

        def wrapped_stdin():
            events.append("read_stdin")
            return orig_read_stdin()

        def wrapped_write_atomic(path, content):
            events.append("write_answer_atomic")
            return orig_write_atomic(path, content)

        def wrapped_write_json(path, data, **kwargs):
            events.append("write_status_json")
            return orig_write_json(path, data, **kwargs)

        with (
            patch.dict(os.environ, self.env, clear=False),
            patch.object(sys, "stdin", io.StringIO("ロック内 stdin 回答\n")),
            patch.object(review_mod, "lock_file", side_effect=wrapped_lock),
            patch.object(review_mod, "_read_stdin_utf8", side_effect=wrapped_stdin),
            patch.object(review_mod, "write_text_atomic", side_effect=wrapped_write_atomic),
            patch.object(review_mod, "write_json_atomic", side_effect=wrapped_write_json),
        ):
            parser = review_mod.build_parser()
            ns = parser.parse_args(["record", str(rd2), "opus", "--answer-file", "-"])
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = review_mod.record_native(ns)
        self.assertEqual(rc, 0)
        self.assertEqual(events, ["lock_enter", "read_stdin", "write_answer_atomic", "write_status_json", "lock_exit"])
        self.assertEqual((rd2 / "opus/answer.md").read_text(encoding="utf-8"), "ロック内 stdin 回答\n")

        # 引数なし既存 record 互換も確認
        prep_res3 = self.review(
            "exec", "--product", "claude-code", "review-code-changes", "rec-compat",
            "--team", "opus", "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        rd3 = self._extract_run_dir(prep_res3)
        (rd3 / "opus").mkdir(exist_ok=True)
        (rd3 / "opus/answer.md").write_text("既存パス互換\n", encoding="utf-8")
        compat = self.review("record", str(rd3), "opus")
        self.assertEqual(compat.returncode, 0, compat.stderr)
        self.assertEqual((rd3 / "opus/answer.md").read_text(encoding="utf-8"), "既存パス互換\n")

    def test_print_summary_includes_report_fields_across_run_record_and_exec(self):
        (self.project / "src/app.py").write_text("x = 401\n", encoding="utf-8")
        req_file = self.base / "req-sum.md"
        req_file.write_text("# 要件\nR1: summary 検証\n", encoding="utf-8")

        # 1. exec 完了時の出力（外部 CLI + ネイティブ混在: claude-code で opus + neon + astra）
        # neon で中間欠損（gemini-4-neon-medium 不在）させて fallback_reason を発火させる
        exec_res = self.review(
            "exec", "--product", "claude-code", "review-code-changes", "sum-exec",
            "--team", "opus", "--team", "neon", "--team", "astra",
            "--requirements-file", str(req_file), "--uncommitted", "--effort", "high",
            env_extra={"FAKE_AGY_MODELS_OUT": "gemini-4-neon-low\ngemini-4-neon-xhigh"},
        )
        self.assertEqual(exec_res.returncode, 0, exec_res.stderr + exec_res.stdout)
        rd = self._extract_run_dir(exec_res)
        info = json.loads((rd / "run.json").read_text(encoding="utf-8"))
        status_mid = json.loads((rd / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(status_mid["status"], "incomplete")
        self.assertIn("状態: incomplete", exec_res.stdout)
        self.assertIn(f"prompt_sha256={info['prompt_sha256']}", exec_res.stdout)
        self.assertIn("opus: pending", exec_res.stdout)
        self.assertIn("neon: completed (gemini-4-neon-xhigh, effort=high→xhigh)", exec_res.stdout)
        self.assertIn("root_family=claude", exec_res.stdout)
        self.assertIn("effort_tier=T3", exec_res.stdout)
        self.assertIn("fallback_reason:", exec_res.stdout)
        self.assertIn(f"answer: {(rd / 'neon/answer.md').resolve()}", exec_res.stdout)
        self.assertIn(f"answer: {(rd / 'astra/answer.md').resolve()}", exec_res.stdout)
        self.assertIn(f"結果: {rd / 'status.json'}", exec_res.stdout)

        # 2. record 完了時の出力（全体 completed + 全担当詳細 + answer.md 絶対パス）
        rec_res = self.review(
            "record", str(rd), "opus", "--answer-file", "-", "--effort", "high",
            input_text="opus 完了回答\n",
        )
        self.assertEqual(rec_res.returncode, 0, rec_res.stderr + rec_res.stdout)
        self.assertIn("状態: completed", rec_res.stdout)
        self.assertIn(f"prompt_sha256={info['prompt_sha256']}", rec_res.stdout)
        self.assertIn("opus: completed (claude-opus-5-5, effort=high)", rec_res.stdout)
        self.assertIn(f"answer: {(rd / 'opus/answer.md').resolve()}", rec_res.stdout)
        self.assertIn(f"answer: {(rd / 'neon/answer.md').resolve()}", rec_res.stdout)
        self.assertIn(f"answer: {(rd / 'astra/answer.md').resolve()}", rec_res.stdout)
        self.assertTrue(rec_res.stdout.rstrip().endswith(f"結果: {rd / 'status.json'}"))

        # 3. run 完了時の unavailable（effective_effort 未適用）でも model / root_family / effort_tier / requested_effort が表示され、結果行が末尾
        prep_unavail = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "sum-unavail",
            "--team", "neon", "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        rd_u = self._extract_run_dir(prep_unavail)
        info_u = json.loads((rd_u / "run.json").read_text(encoding="utf-8"))
        run_unavail = self.review(
            "run", str(rd_u), "--effort", "high",
            env_extra={"FAKE_AGY_MODELS_OUT": "gemini-4-carbon-low"},
        )
        self.assertEqual(run_unavail.returncode, 1)
        self.assertIn("状態: incomplete", run_unavail.stdout)
        self.assertIn(f"prompt_sha256={info_u['prompt_sha256']}", run_unavail.stdout)
        self.assertIn("neon: unavailable (gemini-4-neon-high, requested_effort=high)", run_unavail.stdout)
        self.assertIn("root_family=gemini", run_unavail.stdout)
        self.assertIn("effort_tier=T4", run_unavail.stdout)
        self.assertNotIn("answer:", run_unavail.stdout)
        self.assertEqual(Path(run_unavail.stdout.split("結果: ")[-1].strip()), rd_u / "status.json")

        # 4. print_summary が build_report() 辞書と同一ソースを受け取る契約の単体確認
        review_mod = self._load_isolated_review_module("review_summary_unit")
        sample_info = {"product": "antigravity", "kind": "review-code-changes", "diff": {}}
        sample_results = {
            "carbon": {
                "reviewer": "carbon",
                "status": "completed",
                "model": "gemini-4-carbon-xhigh",
                "root_family": "gemini",
                "effort_tier": "T3",
                "requested_effort": "medium",
                "effective_effort": "xhigh",
                "fallback_reason": "要求モデル不在のため代替",
            },
            "astra": {"reviewer": "astra", "status": "pending"},
        }
        report = review_mod.build_report(sample_info, ["carbon", "astra"], "deadbeef", sample_results)
        buf = io.StringIO()
        status_p = self.base / "fake-run/status.json"
        with redirect_stdout(buf):
            review_mod.print_summary(report, status_p)
        out = buf.getvalue()
        self.assertIn("状態: incomplete (prompt_sha256=deadbeef)", out)
        self.assertIn("carbon: completed (gemini-4-carbon-xhigh, effort=medium→xhigh) [root_family=gemini, effort_tier=T3]", out)
        self.assertIn("  fallback_reason: 要求モデル不在のため代替", out)
        self.assertIn(f"  answer: {(status_p.parent / 'carbon/answer.md').resolve()}", out)
        self.assertIn("astra: pending", out)
        self.assertTrue(out.rstrip().endswith(f"結果: {status_p}"))

    def test_partial_inline_and_inlined_candidate_files_metadata(self):
        # 850 行の既存ファイルを先にコミットしておき、差分は小さく保ったまま変更後コード全体だけネイティブ行数上限（760行）を超過させる
        (self.project / "src/oversized.py").write_text("".join(f"v_{i} = {i}\n" for i in range(850)), encoding="utf-8")
        self.git("add", "src/oversized.py")
        self.git("commit", "-qm", "add-oversized-base")
        (self.project / "src/small.py").write_text("s = 1\n", encoding="utf-8")
        (self.project / "src/oversized.py").write_text(
            "v_0 = 999\n" + "".join(f"v_{i} = {i}\n" for i in range(1, 850)),
            encoding="utf-8",
        )
        req_file = self.base / "req-meta.md"
        req_file.write_text("# 要件\nR1: partial inline と inlined_candidate_files 確認\n", encoding="utf-8")

        # 1. 一部変更後ファイルのみインライン採用（claude-code ネイティブありで 760 行超ファイルだけスキップ）
        res_partial = self.review(
            "exec", "--product", "claude-code", "review-code-changes", "meta-partial",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res_partial.returncode, 0, res_partial.stderr)
        rd_p = self._extract_run_dir(res_partial)
        self.assertFalse(json.loads((rd_p / "run.json").read_text(encoding="utf-8"))["all_inlined"])
        prompt_p = (rd_p / "prompt.md").read_text(encoding="utf-8")
        self.assertNotIn("materials/repo-files.txt", prompt_p)
        meta_p = self._extract_prompt_metadata(prompt_p)
        self.assertTrue(meta_p.get("inlined"))
        self.assertEqual(meta_p["inlined_candidate_files"], ["src/small.py"])
        self.assertIn("src/oversized.py", meta_p["candidate_files"])
        self.assertIn('path="materials/source/src/small.py"', prompt_p)
        self.assertNotIn('path="materials/source/src/oversized.py"', prompt_p)

        # 2. --no-inline 時は inlined_candidate_files が空リスト
        res_no = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "meta-noinline",
            "--requirements-file", str(req_file), "--uncommitted", "--no-inline", "--prepare-only",
        )
        self.assertEqual(res_no.returncode, 0, res_no.stderr)
        prompt_no = (self._extract_run_dir(res_no) / "prompt.md").read_text(encoding="utf-8")
        self.assertNotIn("materials/repo-files.txt", prompt_no)
        self.assertEqual(self._extract_prompt_metadata(prompt_no)["inlined_candidate_files"], [])

        # 3. --commit（スナップショットなし）時は repo_note 追加文が含まれず、source/ 同梱の変更後ファイルが inlined_candidate_files に含まれる
        self.git("add", "src/small.py")
        self.git("commit", "-qm", "small-commit")
        res_commit = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "meta-commit",
            "--requirements-file", str(req_file), "--commit", "HEAD", "--prepare-only",
        )
        self.assertEqual(res_commit.returncode, 0, res_commit.stderr)
        prompt_c = (self._extract_run_dir(res_commit) / "prompt.md").read_text(encoding="utf-8")
        self.assertNotIn("materials/repo-files.txt", prompt_c)
        self.assertIn('path="materials/source/src/small.py"', prompt_c)
        self.assertEqual(self._extract_prompt_metadata(prompt_c)["inlined_candidate_files"], ["src/small.py"])

        # 4. review-implementation-approach（変更後ファイルなし）時は inlined_candidate_files が空リスト
        des_file = self.base / "des-meta.md"
        des_file.write_text("# 設計\n案A\n", encoding="utf-8")
        res_plan = self.review(
            "exec", "--product", "antigravity", "review-implementation-approach", "meta-plan",
            "--requirements-file", str(req_file), "--design-file", str(des_file), "--prepare-only",
        )
        self.assertEqual(res_plan.returncode, 0, res_plan.stderr)
        prompt_plan = (self._extract_run_dir(res_plan) / "prompt.md").read_text(encoding="utf-8")
        self.assertEqual(self._extract_prompt_metadata(prompt_plan)["inlined_candidate_files"], [])

    def test_dedup_effort_resolution_reference_batch_and_disable_filters_cache(self):
        # 1. exec_review で resolve_requested_effort が 1 回だけ呼ばれる（--prepare-only では 0 回）
        review_mod = self._load_isolated_review_module("review_dedup_test")
        (self.project / "src/app.py").write_text("x = 505\n", encoding="utf-8")
        (self.project / "ref1.txt").write_text("ref1\n", encoding="utf-8")
        (self.project / "ref2.txt").write_text("ref2\n", encoding="utf-8")
        (self.project / "ref3.txt").write_text("ref3\n", encoding="utf-8")
        self.git("add", "ref1.txt", "ref2.txt", "ref3.txt")
        self.git("commit", "-qm", "add-refs")

        req_file = self.base / "req-dedup.md"
        req_file.write_text("# 要件\nR1: 重複削減検証\n", encoding="utf-8")
        parser = review_mod.build_parser()

        with (
            patch.dict(os.environ, self.env, clear=False),
            patch.object(review_mod, "resolve_requested_effort", wraps=review_mod.resolve_requested_effort) as spy_effort,
        ):
            ns_prep = parser.parse_args([
                "exec", "--product", "antigravity", "review-code-changes", "dedup-prep",
                "--cd", str(self.project), "--requirements-file", str(req_file),
                "--uncommitted", "--prepare-only",
            ])
            with redirect_stdout(io.StringIO()):
                rc_prep = review_mod.exec_review(ns_prep)
            self.assertEqual(rc_prep, 0)
            self.assertEqual(spy_effort.call_count, 0)

            ns_run = parser.parse_args([
                "exec", "--product", "antigravity", "review-code-changes", "dedup-run",
                "--cd", str(self.project), "--requirements-file", str(req_file),
                "--uncommitted", "--team", "neon", "--effort", "high",
            ])
            with redirect_stdout(io.StringIO()):
                rc_run = review_mod.exec_review(ns_run)
            self.assertEqual(rc_run, 0)
            self.assertEqual(spy_effort.call_count, 1)

        # 2. load_references が複数 --reference に対して tree_texts を 1 回だけ一括呼び出しする
        tree = git_state.rev(self.project, "HEAD^{tree}")
        with patch.object(review_mod, "tree_texts", wraps=review_mod.tree_texts) as spy_tt:
            loaded = review_mod.load_references(self.project, ["ref1.txt", "ref2.txt", "ref3.txt", "ref1.txt"], tree)
            self.assertEqual(spy_tt.call_count, 1)
            self.assertEqual(spy_tt.call_args.args[2], ["ref1.txt", "ref2.txt", "ref3.txt", "ref1.txt"])
            self.assertEqual(loaded, [("ref1.txt", "ref1\n"), ("ref2.txt", "ref2\n"), ("ref3.txt", "ref3\n"), ("ref1.txt", "ref1\n")])
            self.assertEqual(review_mod.load_references(self.project, ["ref2.txt"], tree), [("ref2.txt", "ref2\n")])
            self.assertEqual(review_mod.load_references(self.project, [], tree), [])

        with self.assertRaises(ValueError):
            review_mod.load_references(self.project, ["ref1.txt", "missing.txt"], tree)

        # prepare 全体でも --reference 3 件指定時の tree_texts 呼び出し回数は 1 件時と同じ
        with patch.object(review_mod, "tree_texts", wraps=review_mod.tree_texts) as spy_prep1:
            rd_one = self._extract_run_dir(self.review(
                "exec", "--product", "antigravity", "review-code-changes", "ref-1",
                "--requirements-file", str(req_file), "--uncommitted", "--reference", "ref1.txt", "--prepare-only",
            ))
            ns_p1 = parser.parse_args([
                "prepare", str(rd_one), "--cd", str(self.project), "--uncommitted",
                "--reference", "ref1.txt", "--force",
            ])
            with redirect_stdout(io.StringIO()):
                review_mod.prepare(ns_p1)
            count_one = spy_prep1.call_count

        with patch.object(review_mod, "tree_texts", wraps=review_mod.tree_texts) as spy_prep3:
            ns_p3 = parser.parse_args([
                "prepare", str(rd_one), "--cd", str(self.project), "--uncommitted",
                "--reference", "ref1.txt", "--reference", "ref2.txt", "--reference", "ref3.txt", "--force",
            ])
            with redirect_stdout(io.StringIO()):
                review_mod.prepare(ns_p3)
            self.assertEqual(spy_prep3.call_count, count_one)
        for ref_name in ("ref1.txt", "ref2.txt", "ref3.txt"):
            self.assertTrue((rd_one / f"materials/reference/{ref_name}").is_file())

        # 3. git_state.disable_filters(repo) が repo.resolve() 単位でキャッシュされ安全に動作する
        git_state.disable_filters.cache_clear()
        proj_symlink = self.base / "proj-link"
        proj_symlink.symlink_to(self.project)
        other_repo = init_git_repo(self.base / "other-project", initial_commit=True)
        run_cmd("git", "-C", other_repo, "config", "--local", "filter.lfs.clean", "cat", check=True)
        run_cmd("git", "-C", other_repo, "config", "--local", "filter.lfs.required", "true", check=True)

        with patch.dict(
            os.environ,
            {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(self.base / "empty.gitconfig")},
        ), patch.object(git_state, "git", wraps=git_state.git) as spy_git:
            res1 = git_state.disable_filters(self.project)
            self.assertEqual(res1, [])
            res1.append("mutated")
            res2 = git_state.disable_filters(str(self.project) + "/")
            res3 = git_state.disable_filters(proj_symlink)
            self.assertEqual(res2, [])
            self.assertEqual(res3, [])
            self.assertEqual(spy_git.call_count, 1)

            other1 = git_state.disable_filters(other_repo)
            other2 = git_state.disable_filters(str(other_repo))
            expected_other = [
                "-c", "filter.lfs.clean=",
                "-c", "filter.lfs.smudge=",
                "-c", "filter.lfs.process=",
                "-c", "filter.lfs.required=false",
            ]
            self.assertEqual(other1, expected_other)
            self.assertEqual(other2, expected_other)
            self.assertEqual(spy_git.call_count, 2)

            # 失敗時はキャッシュされないこと
            non_repo = self.base / "missing-dir"
            with patch.object(git_state, "git", side_effect=[OSError("boom"), b""]) as err_git:
                with self.assertRaises(OSError):
                    git_state.disable_filters(non_repo)
                self.assertEqual(git_state.disable_filters(non_repo), [])
                self.assertEqual(err_git.call_count, 2)
            git_state.disable_filters.cache_clear()

    def test_large_diff_partial_inline_keeps_core_mandatory_and_summary(self):
        # diff.patch > 120KB でも requirements.md / diff-summary.md / constraints.md / fixes.md はインライン維持され、
        # diff.patch 等の差分ファイルだけが inlined: false になる
        (self.project / "src/huge_diff.py").write_text(
            "".join(f"item_{i:04d} = 'value_{i:04d}_0123456789abcdef0123456789abcdef'\n" for i in range(2500)),
            encoding="utf-8",
        )
        # 自動除外を発生させて materials/diff-summary.md も生成させる
        (self.project / "package-lock.json").write_text('{"lockfileVersion": 3, "v": 9}\n', encoding="utf-8")

        req_file = self.base / "req-large.md"
        req_file.write_text("# 要件\nR1: 大規模差分での部分インライン確認\n", encoding="utf-8")

        res = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "large-diff-partial",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        rd = self._extract_run_dir(res)
        info = json.loads((rd / "run.json").read_text(encoding="utf-8"))
        self.assertGreater(info["diff_bytes"], 120_000)
        self.assertTrue(info["inline_mode"])

        prompt_text = (rd / "prompt.md").read_text(encoding="utf-8")
        meta = self._extract_prompt_metadata(rd)
        by_path = {entry["path"]: entry["inlined"] for entry in meta["materials"]}
        self.assertTrue(meta.get("inlined"))
        self.assertTrue(by_path["materials/requirements.md"])
        self.assertTrue(by_path["materials/diff-summary.md"])
        self.assertFalse(by_path["materials/diff.patch"])
        self.assertIn('path="materials/requirements.md"', prompt_text)
        self.assertIn('path="materials/diff-summary.md"', prompt_text)
        self.assertNotIn('path="materials/diff.patch"', prompt_text)
        self.assertIn("inlined: false", prompt_text)

        # --no-inline 指定時は従来どおり inline_mode=False
        res_no = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "large-diff-no-inline",
            "--requirements-file", str(req_file), "--uncommitted", "--no-inline", "--prepare-only",
        )
        self.assertEqual(res_no.returncode, 0, res_no.stderr)
        rd_no = self._extract_run_dir(res_no)
        info_no = json.loads((rd_no / "run.json").read_text(encoding="utf-8"))
        self.assertFalse(info_no["inline_mode"])
        prompt_no = (rd_no / "prompt.md").read_text(encoding="utf-8")
        self.assertNotIn("<inlined-materials-", prompt_no)
        meta_no = self._extract_prompt_metadata(rd_no)
        self.assertNotIn("inlined", meta_no)
        by_path_no = {entry["path"]: entry["inlined"] for entry in meta_no["materials"]}
        self.assertFalse(by_path_no["materials/requirements.md"])
        self.assertFalse(by_path_no["materials/diff.patch"])

        # 必須テキスト入力（requirements.md）自体が 120KB を超える場合は inline_mode=False に落ちる
        huge_req = self.base / "huge-req.md"
        huge_req.write_text("R1: " + ("x" * 125_000) + "\n", encoding="utf-8")
        res_huge_req = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "huge-core-req",
            "--requirements-file", str(huge_req), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res_huge_req.returncode, 0, res_huge_req.stderr)
        rd_huge_req = self._extract_run_dir(res_huge_req)
        self.assertFalse(json.loads((rd_huge_req / "run.json").read_text(encoding="utf-8"))["inline_mode"])

        # followup の fixes.md + 120KB 超 fix-diff.patch でも requirements.md / fixes.md がインライン維持される
        fixes_file = self.base / "fixes-large.md"
        fixes_file.write_text("F1: fixed\n", encoding="utf-8")
        res_fu = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "large-diff-followup",
            "--followup", str(rd), "--fixes-file", str(fixes_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res_fu.returncode, 0, res_fu.stderr)
        rd_fu = self._extract_run_dir(res_fu)
        info_fu = json.loads((rd_fu / "run.json").read_text(encoding="utf-8"))
        self.assertTrue(info_fu["inline_mode"])
        self.assertFalse(info_fu["all_inlined"])
        prompt_fu = (rd_fu / "prompt.md").read_text(encoding="utf-8")
        fu_meta = self._extract_prompt_metadata(rd_fu)
        by_fu = {entry["path"]: entry["inlined"] for entry in fu_meta["materials"]}
        self.assertTrue(by_fu["materials/requirements.md"])
        self.assertTrue(by_fu["materials/fixes.md"])
        self.assertFalse(by_fu["materials/fix-diff.patch"])
        self.assertIn("差分本体（`materials/fix-diff.patch`）は未同梱のため必ず `materials/` から確認してください。", prompt_fu)

    def test_diff_summary_hunk_ranges_and_truncation(self):
        review_diff_mod = load_script_module("review_diff_unit", self.skills_root / "scripts/review_diff.py")

        # 1. _split_unified_diff と build_diff_summary_text の単体検証（単一・複数・count=0/1/省略・5件超省略・内容中の@@無視・hunkなし）
        synthetic_patch = (
            "diff --git a/a.py b/a.py\n"
            "--- a/a.py\n"
            "+++ b/a.py\n"
            "@@ -1,2 +1,4 @@ def f():\n"
            "+@@ -99,9 +99,9 @@\n"
            "@@ -10 +12 @@\n"
            "+z = 1\n"
            "diff --git a/b.py b/b.py\n"
            "--- a/b.py\n"
            "+++ b/b.py\n"
            "@@ -1 +1 @@\n"
            "@@ -10,3 +10,0 @@\n"
            "@@ -20,2 +17,5 @@\n"
            "@@ -30,1 +33,1 @@\n"
            "@@ -40 +43,2 @@\n"
            "@@ -50,4 +54,4 @@\n"
            "diff --git a/empty.py b/empty.py\n"
            "new file mode 100644\n"
            "index 0000000..e69de29\n"
            "diff --git a/deleted.py b/deleted.py\n"
            "deleted file mode 100644\n"
            "--- a/deleted.py\n"
            "+++ /dev/null\n"
            "@@ -1,5 +0,0 @@\n"
            "-x = 1\n"
            "diff --git a/img.bin b/img.bin\n"
            "GIT binary patch\n"
            "literal 3\n"
            "KcmZQz0000100001\n"
        )
        split = review_diff_mod._split_unified_diff(synthetic_patch, ["a.py", "b.py", "empty.py", "deleted.py", "img.bin"])
        self.assertEqual(split["a.py"]["hunks"], ["L1-4", "L12"])
        self.assertEqual(split["b.py"]["hunks"], ["L1", "L10", "L17-21", "L33", "L43-44", "L54-57"])
        self.assertEqual(split["empty.py"]["hunks"], [])
        self.assertEqual(split["deleted.py"]["hunks"], [])
        self.assertEqual(split["img.bin"]["hunks"], [])

        summary_unit = review_diff_mod.build_diff_summary_text(
            ["a.py", "b.py", "empty.py", "deleted.py", "img.bin", "no_split.py"],
            {
                "a.py": ("3", "0"),
                "b.py": ("6", "6"),
                "empty.py": ("0", "0"),
                "deleted.py": ("0", "5"),
                "img.bin": ("-", "-"),
                "no_split.py": ("1", "0"),
            },
            split,
            [],
            max_entries=None,
            max_excluded=None,
        )
        self.assertIn("| ファイル | 変更行数 | 変更箇所 | パッチ範囲 |", summary_unit)
        self.assertIn("| --- | --- | --- | --- |", summary_unit)
        self.assertIn("| `a.py` | +3/-0 | L1-4, L12 | L", summary_unit)
        self.assertIn("| `b.py` | +6/-6 | L1, L10, L17-21, L33 (+2) | L", summary_unit)
        self.assertIn("| `empty.py` | +0/-0 | - | L", summary_unit)
        self.assertIn("| `deleted.py` | +0/-5 | - | L", summary_unit)
        self.assertIn("| `img.bin` | binary | - | L", summary_unit)
        self.assertIn("| `no_split.py` | +1/-0 | - | - |", summary_unit)

        # 2. 実リポジトリの collect_diff（通常経路・missing_split 経路）と diff-summary.md / prompt.md の出力検証
        (self.project / "src/multi.py").write_text(
            "".join(f"line_{i:03d} = {i}\n" for i in range(1, 121)),
            encoding="utf-8",
        )
        (self.project / "src/two.py").write_text(
            "".join(f"line_{i:03d} = {i}\n" for i in range(1, 31)),
            encoding="utf-8",
        )
        (self.project / "src/single.py").write_text("v = 1\n", encoding="utf-8")
        self.git("add", "src/multi.py", "src/two.py", "src/single.py")
        self.git("commit", "-qm", "add-hunk-targets")

        multi_lines = [f"line_{i:03d} = {i}\n" for i in range(1, 121)]
        for idx in (1, 21, 41, 61, 81, 101):
            multi_lines[idx] = f"line_{idx + 1:03d} = 999\n"
        (self.project / "src/multi.py").write_text("".join(multi_lines), encoding="utf-8")

        two_lines = [f"line_{i:03d} = {i}\n" for i in range(1, 31)]
        two_lines[1] = "line_002 = 200\n"
        two_lines[2] = "line_003 = 300\n"
        two_lines[27] = "line_028 = 280\n"
        (self.project / "src/two.py").write_text("".join(two_lines), encoding="utf-8")
        (self.project / "src/single.py").write_text("v = 2\n", encoding="utf-8")

        (self.project / "src/empty_added.py").write_text("", encoding="utf-8")
        (self.project / "src/blob.bin").write_bytes(b"\x00\x01\x02\x03")
        # 自動除外を起こして materials/diff-summary.md を生成させる
        (self.project / "package-lock.json").write_text('{"lockfileVersion": 3, "v": 10}\n', encoding="utf-8")

        expected_multi_hunks = ["L1-5", "L19-25", "L39-45", "L59-65", "L79-85", "L99-105"]
        expected_two_hunks = ["L1-6", "L25-30"]
        collected = review_diff_mod.collect_diff(self.project, uncommitted=True)
        self.assertEqual(collected.split_info["src/multi.py"]["hunks"], expected_multi_hunks)
        self.assertEqual(collected.split_info["src/two.py"]["hunks"], expected_two_hunks)
        self.assertEqual(collected.split_info["src/single.py"]["hunks"], ["L1"])
        self.assertEqual(collected.split_info["src/empty_added.py"]["hunks"], [])
        self.assertEqual(collected.split_info["src/blob.bin"]["hunks"], [])

        # missing_split 経路でも split_info[rel]["hunks"] が補完される
        with patch.object(review_diff_mod, "_split_unified_diff", return_value={}):
            collected_ms = review_diff_mod.collect_diff(self.project, uncommitted=True)
        self.assertIsNone(collected_ms.split_info["src/multi.py"]["start_line"])
        self.assertEqual(collected_ms.split_info["src/multi.py"]["hunks"], expected_multi_hunks)
        self.assertEqual(collected_ms.split_info["src/two.py"]["hunks"], expected_two_hunks)
        self.assertEqual(collected_ms.split_info["src/single.py"]["hunks"], ["L1"])
        self.assertEqual(collected_ms.split_info["src/empty_added.py"]["hunks"], [])
        self.assertEqual(collected_ms.split_info["src/blob.bin"]["hunks"], [])

        req_file = self.base / "req-hunks.md"
        req_file.write_text("# 要件\nR1: hunk サマリー確認\n", encoding="utf-8")
        res = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "hunk-summary",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        rd = self._extract_run_dir(res)
        diff_summary_file = rd / "materials/diff-summary.md"
        self.assertTrue(diff_summary_file.is_file())
        diff_summary_text = diff_summary_file.read_text(encoding="utf-8")
        prompt_text = (rd / "prompt.md").read_text(encoding="utf-8")

        for doc in (diff_summary_text, prompt_text):
            self.assertIn("| ファイル | 変更行数 | 変更箇所 | パッチ範囲 |", doc)
            self.assertIn("| `src/multi.py` | +6/-6 | L1-5, L19-25, L39-45, L59-65 (+2) | ", doc)
            self.assertIn("| `src/two.py` | +3/-3 | L1-6, L25-30 | ", doc)
            self.assertIn("| `src/single.py` | +1/-1 | L1 | ", doc)
            self.assertIn("| `src/empty_added.py` | +0/-0 | - | ", doc)
            self.assertIn("| `src/blob.bin` | binary | - | ", doc)


if __name__ == "__main__":
    unittest.main()
