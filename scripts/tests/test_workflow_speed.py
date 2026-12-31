"""レビュー・MAGI・キャッシュ・ロック制御の高速化と境界条件を検証する。"""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from _helpers import (
    REPO_ROOT as ROOT,
    clean_git_env,
    clone_tree,
    init_git_repo,
    isolated_sys_modules,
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
prompt_text = sys.stdin.read()
stdin_file = os.environ.get("FAKE_CODEX_STDIN_FILE", "")
if stdin_file:
    open(stdin_file, "w", encoding="utf-8").write(prompt_text)
open(out, "w", encoding="utf-8").write("astra ok")
print(json.dumps({"type": "item.started", "item": {"type": "command_execution", "command": "ls"}}))
print(json.dumps({"type": "item.completed", "item": {"type": "command_execution", "command": "ls"}}))
print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 200, "cached_input_tokens": 80, "output_tokens": 40}}))
'''

CLAUDE_STUB = '''#!/usr/bin/env python3
import json, os, sys
model = sys.argv[sys.argv.index("--model") + 1]
prompt_text = sys.stdin.read()
capture_file = os.environ.get("FAKE_CLAUDE_CAPTURE_FILE", "")
if capture_file:
    open(capture_file, "w", encoding="utf-8").write(json.dumps({"argv": sys.argv, "prompt": prompt_text}, ensure_ascii=False))
print(json.dumps({
    "subtype": "success",
    "is_error": False,
    "result": "opus ok",
    "num_turns": 2,
    "modelUsage": {model: {"inputTokens": 300, "outputTokens": 60, "cacheReadInputTokens": 120, "thinkingTokens": 15}},
}))
'''


class WorkflowSpeedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tpl_temp = TemporaryDirectory(prefix="workflow-speed-tpl-")
        cls._tpl_base = Path(cls._tpl_temp.name).resolve()
        cls._tpl_skills = cls._tpl_base / "skills-root"
        setup_review_checkout(cls._tpl_skills, marker_text="")
        tpl_env = clean_git_env(home=cls._tpl_base / "home")
        cls._tpl_project = init_git_repo(cls._tpl_base / "project", env=tpl_env, initial_commit=False)
        (cls._tpl_project / ".gitattributes").write_text("dist/** linguist-generated=true\n", encoding="utf-8")
        (cls._tpl_project / "src").mkdir()
        (cls._tpl_project / "src/app.py").write_text("x = 1\n", encoding="utf-8")
        (cls._tpl_project / "dist").mkdir()
        (cls._tpl_project / "dist/out.txt").write_text("gen0\n", encoding="utf-8")
        (cls._tpl_project / "package-lock.json").write_text('{"lockfileVersion": 3}\n', encoding="utf-8")
        run_cmd("git", "-C", cls._tpl_project, "add", "-A", env=tpl_env, check=True)
        run_cmd("git", "-C", cls._tpl_project, "-c", "commit.gpgSign=false", "commit", "-qm", "base", env=tpl_env, check=True)

    @classmethod
    def tearDownClass(cls):
        cls._tpl_temp.cleanup()

    def setUp(self):
        temp = TemporaryDirectory(prefix="workflow-speed-test-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.skills_root = self.base / "skills-root"
        clone_tree(self._tpl_skills, self.skills_root)
        self.review_script = self.skills_root / "scripts/review.py"

        self.project = self.base / "project"
        clone_tree(self._tpl_project, self.project)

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
            "safe_env", "git_state", "agy_client", "review_config", "review_providers", "review_diff", "review_engine", "review",
        )
        with isolated_sys_modules(isolated_names):
            return load_script_module(label, self.review_script)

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
        note_match = re.search(r"全資料が末尾の `<inlined-materials-([0-9a-f]+)>`", prompt_text)
        self.assertIsNotNone(note_match)
        inline_id = note_match.group(1)
        open_tag = f"<inlined-materials-{inline_id}>"
        close_tag = f"</inlined-materials-{inline_id}>"
        block_match = re.search(
            rf"{re.escape(open_tag)}\n(.*)\n{re.escape(close_tag)}\n\Z",
            prompt_text,
            re.DOTALL,
        )
        self.assertIsNotNone(block_match)
        item_match = re.search(
            rf'<material-{re.escape(inline_id)} path="materials/source/src/app\.py">\n(.*?)\n</material-{re.escape(inline_id)}>',
            block_match.group(1),
            re.DOTALL,
        )
        self.assertIsNotNone(item_match)
        self.assertIn("x = 10", item_match.group(1))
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

        # ネイティブ担当（claude-code opus）では 42 KB 未満でも 760 行超の資料があると 2 値判定により全員非インラインになる
        (self.project / "src/long.py").write_text("".join(f"line_{i} = {i}\n" for i in range(800)), encoding="utf-8")
        res_nat_lines = self.review(
            "exec", "--product", "claude-code", "review-code-changes", "native-line-cap",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res_nat_lines.returncode, 0, res_nat_lines.stderr)
        rd_nat_lines = self._extract_run_dir(res_nat_lines)
        info_nat_lines = json.loads((rd_nat_lines / "run.json").read_text(encoding="utf-8"))
        self.assertLess(info_nat_lines["diff_bytes"], 42_000)
        self.assertFalse(info_nat_lines["inline_mode"])
        self.assertFalse(info_nat_lines["all_inlined"])
        self.assertNotIn("inline_prompt_sha256", info_nat_lines)
        self.assertFalse((rd_nat_lines / "prompt.inline.md").exists())
        by_path_nat_lines = {
            e["path"]: e["inlined"] for e in self._extract_prompt_metadata(rd_nat_lines)["materials"]
        }
        self.assertFalse(by_path_nat_lines["materials/requirements.md"])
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
        self.assertFalse(info_nat_req_lines["all_inlined"])
        (self.project / "src/long.py").unlink()

        # 42 KB 超〜120 KB 未満の総資材は外部 CLI のみ構成で全量インライン有効、ネイティブ担当あり構成ではメインは非インライン
        (self.project / "src/medium.py").write_text("".join(f"line_{i:04d} = 'payload_value_{i:04d}_abcdefghij'\n" for i in range(1150)), encoding="utf-8")
        res_med = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "inline-70kb",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res_med.returncode, 0, res_med.stderr)
        rd_med = self._extract_run_dir(res_med)
        info_med = json.loads((rd_med / "run.json").read_text(encoding="utf-8"))
        self.assertGreater(info_med["diff_bytes"], 42_000)
        self.assertTrue(info_med["inline_mode"])
        self.assertTrue(info_med["all_inlined"])
        self.assertFalse((rd_med / "prompt.inline.md").exists())
        by_path_med = {e["path"]: e["inlined"] for e in self._extract_prompt_metadata(rd_med)["materials"]}
        self.assertTrue(by_path_med["materials/diff.patch"])

        res_nat = self.review(
            "exec", "--product", "claude-code", "review-code-changes", "native-cap",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res_nat.returncode, 0, res_nat.stderr)
        rd_nat = self._extract_run_dir(res_nat)
        info_nat = json.loads((rd_nat / "run.json").read_text(encoding="utf-8"))
        self.assertFalse(info_nat["inline_mode"])
        self.assertFalse(info_nat["all_inlined"])
        by_path_nat = {e["path"]: e["inlined"] for e in self._extract_prompt_metadata(rd_nat)["materials"]}
        self.assertFalse(by_path_nat["materials/requirements.md"])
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

    def test_deprecated_plan_review_kinds_direct_users_to_magi(self):
        for kind in ("plan", "review-plan", "review-implementation-approach"):
            with self.subTest(kind=kind):
                result = self.review(
                    "exec", "--product", "codex", kind, f"deprecated-{kind}",
                    "--requirements-file", "-", "--design-file", "-", "--prepare-only",
                    input_text="unused\n",
                )
                self.assertEqual(result.returncode, 2)
                self.assertIn("設計レビューは廃止されました", result.stderr)
                self.assertIn("magi-planning", result.stderr)

    def test_changes_can_resume_after_output_fails_with_inputs_saved(self):
        review = self._load_isolated_review_module("interrupted_review")
        doc = self.base / "requirements.md"
        doc.write_text("入力\n", encoding="utf-8")
        (self.project / "src/app.py").write_text("x = 2\n", encoding="utf-8")
        args = review.build_parser().parse_args([
            "exec", "--product", "codex", "changes", "interrupted", "--cd", str(self.project),
            "--requirements-file", str(doc), "--team", "astra", "--prepare-only",
        ])
        with patch("sys.stdout.write", side_effect=BrokenPipeError), self.assertRaises(BrokenPipeError):
            review.exec_review(args)

        result = self.review("record", args.run_dir, "astra", "--effort", "high", "--answer-file", "-", input_text="OK")
        self.assertEqual(result.returncode, 0, result.stderr)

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
        self.assertIn("unrecognized arguments: --design-file", bad_disallowed.stderr)
        # 差分なし（prepare 失敗）でも run_dir が削除される
        bad_nodiff = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "bad-nodiff",
            "--requirements-file", str(nodiff_req), "--uncommitted", "--effort", "high",
        )
        self.assertEqual(bad_nodiff.returncode, 2)
        after_dirs = set(artifacts_parent.iterdir()) if artifacts_parent.is_dir() else set()
        self.assertEqual(before_dirs, after_dirs)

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
        valid_fixes_file = self.base / "valid-fixes.md"
        valid_fixes_file.write_text("# 修正\nF1: 修正済み\n", encoding="utf-8")
        (self.project / "src/app.py").write_text("x = 43\n", encoding="utf-8")

        before_changes_dirs = set(artifacts_parent.iterdir()) if artifacts_parent.is_dir() else set()

        # 再レビューで要件と修正内容の両方に標準入力を割り当てることはできない。
        bad_stdin = self.review(
            "exec", "--product", "antigravity", "changes", "bad-stdin", "--followup", str(run_dir),
            "--requirements-file", "-", "--fixes-file", "-", "--prepare-only", input_text="R1: 確認",
        )
        self.assertEqual(bad_stdin.returncode, 2)
        self.assertIn("1 つの入力オプションにのみ", bad_stdin.stderr)

        abbrev_req = self.review(
            "exec", "--product", "antigravity", "changes", "abbrev-req",
            "--requirements", str(valid_req_file), "--commit", "HEAD", "--prepare-only",
        )
        self.assertEqual(abbrev_req.returncode, 2)
        self.assertIn("unrecognized arguments: --requirements ", abbrev_req.stderr)

        abbrev_fixes = self.review(
            "exec", "--product", "antigravity", "changes", "abbrev-fixes",
            "--followup", str(run_dir), "--fixes", str(valid_fixes_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(abbrev_fixes.returncode, 2)
        self.assertIn("unrecognized arguments: --fixes ", abbrev_fixes.stderr)

        after_changes_dirs = set(artifacts_parent.iterdir()) if artifacts_parent.is_dir() else set()
        self.assertEqual(before_changes_dirs, after_changes_dirs)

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

        # Antigravity サブエージェント: followup-reviewer は inherit、それ以外はモデルティア必須
        ag_agents = mini / "dist/antigravity/agents"
        ag_agents.mkdir(parents=True)
        (skill_dir / "agents/openai.yaml").write_text(
            'interface:\n  short_description: "短い"\n  default_prompt: "$sample-skill 実行"\n',
            encoding="utf-8",
        )
        followup_md = ag_agents / "followup-reviewer.md"
        checker_md = ag_agents / "delegate-checker.md"
        followup_md.write_text(
            "---\nname: followup-reviewer\ndescription: 確認\nmodel: inherit\nsubagent: true\nmainAgent: false\n---\n",
            encoding="utf-8",
        )
        checker_md.write_text(
            "---\nname: delegate-checker\ndescription: 確認\nmodel: flash\nsubagent: true\nmainAgent: false\n---\n",
            encoding="utf-8",
        )
        ag_ok = run_cmd(script, check=False)
        self.assertEqual(ag_ok.returncode, 0, ag_ok.stderr + ag_ok.stdout)

        checker_md.write_text(
            "---\nname: delegate-checker\ndescription: 確認\nmodel: inherit\nsubagent: true\nmainAgent: false\n---\n",
            encoding="utf-8",
        )
        ag_bad_checker = run_cmd(script, check=False)
        self.assertEqual(ag_bad_checker.returncode, 1)
        self.assertIn("model が Antigravity のモデルティアではない", ag_bad_checker.stdout)

        checker_md.write_text(
            "---\nname: delegate-checker\ndescription: 確認\nmodel: flash\nsubagent: true\nmainAgent: false\n---\n",
            encoding="utf-8",
        )
        followup_md.write_text(
            "---\nname: followup-reviewer\ndescription: 確認\nmodel: flash\nsubagent: true\nmainAgent: false\n---\n",
            encoding="utf-8",
        )
        ag_bad_followup = run_cmd(script, check=False)
        self.assertEqual(ag_bad_followup.returncode, 1)
        self.assertIn("followup-reviewer の model は inherit にしてください", ag_bad_followup.stdout)

    def test_native_cap_falls_back_to_non_inline_and_promotes_external_cli(self):
        # 巨大な AGENTS.md（ネイティブ上限 42KB 超・全体 120KB 未満）がある構成:
        # 1. ネイティブ単独（claude-code opus のみ）では全員非インラインとなり prompt.inline.md も作らない
        (self.project / "AGENTS.md").write_text("# Rules\n" + ("rule line " * 10 + "\n") * 500, encoding="utf-8")
        self.git("add", "AGENTS.md")
        self.git("commit", "-qm", "add-large-agents")
        (self.project / "src/app.py").write_text("x = 123\n", encoding="utf-8")
        req_file = self.base / "req-partial.md"
        req_file.write_text("# 要件\nR1: 2値インラインと外部昇格確認\n", encoding="utf-8")

        res = self.review(
            "exec", "--product", "claude-code", "review-code-changes", "native-only-noninline",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        rd = self._extract_run_dir(res)
        info = json.loads((rd / "run.json").read_text(encoding="utf-8"))
        self.assertFalse(info["inline_mode"])
        self.assertFalse(info["all_inlined"])
        self.assertNotIn("inline_prompt_sha256", info)
        self.assertFalse((rd / "prompt.inline.md").exists())
        prompt_text = (rd / "prompt.md").read_text(encoding="utf-8")
        self.assertNotIn("<inlined-materials-", prompt_text)
        self.assertIn("細切れの行範囲分割ではなく", prompt_text)
        meta = self._extract_prompt_metadata(prompt_text)
        self.assertNotIn("inlined", meta)
        by_path = {entry["path"]: entry["inlined"] for entry in meta["materials"]}
        self.assertFalse(by_path["materials/requirements.md"])
        self.assertFalse(by_path["materials/diff.patch"])
        self.assertFalse(by_path["materials/project-instructions/AGENTS.md"])

        # 2. claude-code（opus + neon + astra）で 42KB 超〜120KB 未満（または 760 行超）がある場合:
        #    メイン prompt.md は非インラインになるが、prompt.inline.md が固定されて neon/astra は静的昇格実行される
        agy_stdin = self.base / "promoted-agy-stdin.json"
        codex_stdin = self.base / "promoted-codex-stdin.txt"
        res_mix = self.review(
            "exec", "--product", "claude-code", "review-code-changes", "mixed-promote",
            "--team", "opus", "--team", "neon", "--team", "astra",
            "--requirements-file", str(req_file), "--uncommitted", "--effort", "high",
            env_extra={
                "FAKE_AGY_STDIN_FILE": str(agy_stdin),
                "FAKE_CODEX_STDIN_FILE": str(codex_stdin),
            },
        )
        self.assertEqual(res_mix.returncode, 0, res_mix.stderr + res_mix.stdout)
        rd_mix = self._extract_run_dir(res_mix)
        info_mix = json.loads((rd_mix / "run.json").read_text(encoding="utf-8"))
        self.assertFalse(info_mix["inline_mode"])
        self.assertFalse(info_mix["all_inlined"])
        self.assertTrue((rd_mix / "prompt.inline.md").is_file())
        inline_text = (rd_mix / "prompt.inline.md").read_text(encoding="utf-8")
        self.assertIn('path="materials/requirements.md"', inline_text)
        self.assertIn('path="materials/diff.patch"', inline_text)
        self.assertIn('path="materials/project-instructions/AGENTS.md"', inline_text)
        self.assertIn('path="materials/source/src/app.py"', inline_text)

        agy_payload_content = json.loads(agy_stdin.read_text(encoding="utf-8"))["message"]["content"]
        self.assertIn("一切のツール呼び出し", agy_payload_content)
        self.assertNotIn("読み取り・検索ツール（read_file 等）には必ず以下の絶対パスを使うこと:", agy_payload_content)
        self.assertTrue(agy_payload_content.endswith(inline_text))
        self.assertEqual(codex_stdin.read_text(encoding="utf-8"), inline_text)

        status_mix = json.loads((rd_mix / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(status_mix["prompt_sha256"], info_mix["prompt_sha256"])
        by_mix = {row["reviewer"]: row for row in status_mix["results"]}
        for ext_name in ("neon", "astra"):
            self.assertEqual(by_mix[ext_name]["status"], "completed")
            self.assertTrue(by_mix[ext_name]["inline_promoted"])
            self.assertEqual(by_mix[ext_name]["inline_prompt_sha256"], info_mix["inline_prompt_sha256"])
            self.assertEqual(by_mix[ext_name]["prompt_sha256"], info_mix["prompt_sha256"])
        self.assertEqual(by_mix["opus"]["status"], "pending")
        self.assertNotIn("inline_promoted", by_mix["opus"])

        rec_opus = self.review("record", str(rd_mix), "opus", "--answer-file", "-", "--effort", "high", input_text="opus ok\n")
        self.assertEqual(rec_opus.returncode, 0, rec_opus.stderr)
        done_mix = json.loads((rd_mix / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(done_mix["status"], "completed")
        self.assertNotIn("inline_promoted", {r["reviewer"]: r for r in done_mix["results"]}["opus"])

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

    def test_record_accepts_legacy_missing_materials_but_checks_present_mapping(self):
        doc = self.base / "requirements.md"
        doc.write_text("入力\n", encoding="utf-8")
        (self.project / "src/app.py").write_text("x = 2\n", encoding="utf-8")
        result = self.review(
            "exec", "--product", "codex", "changes", "legacy", "--cd", self.project,
            "--requirements-file", doc, "--team", "astra", "--uncommitted", "--prepare-only",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        run = self._extract_run_dir(result)
        manifest = run / "run.json"
        info = json.loads(manifest.read_text(encoding="utf-8"))
        del info["materials"]
        for fields, error in (
            ({"materials": {}}, "準備済みの資材が変更されています"),
            ({"materials": []}, "run.json の資材ハッシュ一覧が不正です"),
            ({}, None),
            ({"materials": None}, None),
        ):
            with self.subTest(fields=fields):
                manifest.write_text(json.dumps({**info, **fields}), encoding="utf-8")
                recorded = self.review("record", run, "astra", "--effort", "high", "--answer-file", "-", input_text="OK")
                if error is None:
                    self.assertEqual(recorded.returncode, 0, recorded.stderr)
                else:
                    self.assertEqual(recorded.returncode, 2)
                    self.assertIn(error, recorded.stderr)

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
        orig_read_stdin = review_mod.read_stdin_utf8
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
            patch.object(review_mod, "read_stdin_utf8", side_effect=wrapped_stdin),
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
        # neon で中間欠損（gemini-4-neon-high 不在）させて fallback_reason を発火させる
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
        self.assertIn("opus: completed (claude-opus-5-6, effort=high)", rec_res.stdout)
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
        self.assertIn("effort_tier=T3", run_unavail.stdout)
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

    def test_two_state_inline_and_no_inlined_candidate_files_metadata(self):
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
        req_file.write_text("# 要件\nR1: 2値インラインとメタデータ確認\n", encoding="utf-8")

        # 1. claude-code ネイティブありで 760 行超ファイルがある場合、メイン prompt.md は全員非インラインとなり inlined_candidate_files は存在しない
        res_native = self.review(
            "exec", "--product", "claude-code", "review-code-changes", "meta-noninline",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res_native.returncode, 0, res_native.stderr)
        rd_p = self._extract_run_dir(res_native)
        self.assertFalse(json.loads((rd_p / "run.json").read_text(encoding="utf-8"))["all_inlined"])
        prompt_p = (rd_p / "prompt.md").read_text(encoding="utf-8")
        self.assertNotIn("materials/repo-files.txt", prompt_p)
        meta_p = self._extract_prompt_metadata(prompt_p)
        self.assertNotIn("inlined", meta_p)
        self.assertNotIn("inlined_candidate_files", meta_p)
        self.assertIn("src/oversized.py", meta_p["candidate_files"])
        self.assertNotIn('path="materials/source/src/small.py"', prompt_p)

        # 2. --no-inline 時も inlined_candidate_files は存在せず、全要素 inlined=False
        res_no = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "meta-noinline",
            "--requirements-file", str(req_file), "--uncommitted", "--no-inline", "--prepare-only",
        )
        self.assertEqual(res_no.returncode, 0, res_no.stderr)
        prompt_no = (self._extract_run_dir(res_no) / "prompt.md").read_text(encoding="utf-8")
        self.assertNotIn("materials/repo-files.txt", prompt_no)
        meta_no = self._extract_prompt_metadata(prompt_no)
        self.assertNotIn("inlined_candidate_files", meta_no)
        self.assertTrue(all(not e["inlined"] for e in meta_no["materials"]))

        # 3. --commit（スナップショットなし）で 120KB 未満（antigravity）時は全量インラインされ、inlined_candidate_files は存在しない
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
        meta_c = self._extract_prompt_metadata(prompt_c)
        self.assertTrue(meta_c.get("inlined"))
        self.assertNotIn("inlined_candidate_files", meta_c)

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

    def test_inline_thresholds_use_total_utf8_bytes(self):
        # 外部 CLI のみの構成で、固定資料合計の境界を直接確認する。
        review_mod = self._load_isolated_review_module("inline_thresholds")
        for total, inlined, has_alternative in (
            (120_000, True, False),
            (120_001, False, True),
            (200_000, False, True),
            (200_001, False, False),
        ):
            with self.subTest(total=total):
                chars, padding = divmod(total, 3)
                payload = "日" * chars + "x" * padding
                metadata = {"materials": [{"path": "requirements.md", "bytes": total}]}
                prompt, all_inlined, inline_prompt = review_mod._plan_prompt(
                    product="antigravity",
                    kind="review-code-changes",
                    roster=["opus"],
                    is_followup=False,
                    no_inline=False,
                    diff_summary_for_prompt="",
                    base_metadata=metadata,
                    regular_inline_entries=[("requirements.md", payload)],
                )
                self.assertEqual(len(payload.encode("utf-8")), total)
                self.assertEqual(all_inlined, inlined, prompt[:300])
                self.assertEqual(inline_prompt is not None, has_alternative)

    def test_large_diff_two_state_inline_and_external_promotion(self):
        # 1. 130KB〜190KB の資材（例: diff + source で ~165KB、agy 160KB 上限超過・200KB 以下）では:
        #    メイン prompt.md は非インライン（inline_mode=False, all_inlined=False）になり、prompt.inline.md が同時固定される
        (self.project / "src/medium_large.py").write_text(
            "".join(f"item_{i:04d} = 'value_{i:04d}_0123456789abcdef0123456789abcdef'\n" for i in range(1500)),
            encoding="utf-8",
        )
        (self.project / "package-lock.json").write_text('{"lockfileVersion": 3, "v": 9}\n', encoding="utf-8")

        req_file = self.base / "req-large.md"
        req_file.write_text("# 要件\nR1: 130-190KB 資材での 2 値インライン・外部昇格確認\n", encoding="utf-8")

        res = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "mid-large-inline",
            "--team", "neon", "--team", "astra", "--team", "opus",
            "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        rd = self._extract_run_dir(res)
        info = json.loads((rd / "run.json").read_text(encoding="utf-8"))
        raw_total = sum(p.stat().st_size for p in (rd / "materials").rglob("*") if p.is_file())
        self.assertGreater(raw_total, 130_000)
        self.assertLessEqual(raw_total, 190_000)
        self.assertFalse(info["inline_mode"])
        self.assertFalse(info["all_inlined"])
        self.assertIn("inline_prompt_sha256", info)
        self.assertTrue((rd / "prompt.inline.md").is_file())

        prompt_text = (rd / "prompt.md").read_text(encoding="utf-8")
        self.assertNotIn("<inlined-materials-", prompt_text)
        self.assertIn("細切れの行範囲分割ではなく", prompt_text)
        meta = self._extract_prompt_metadata(rd)
        self.assertNotIn("inlined", meta)
        self.assertTrue(all(not entry["inlined"] for entry in meta["materials"]))

        # prompt.inline.md の改ざん・欠損は run 時に拒否される
        inline_file = rd / "prompt.inline.md"
        orig_inline = inline_file.read_text(encoding="utf-8")
        inline_file.write_text(orig_inline + "\ntampered\n", encoding="utf-8")
        tampered = self.review("run", str(rd), "--effort", "high")
        self.assertEqual(tampered.returncode, 2)
        self.assertIn("準備済みの入力が変更されています", tampered.stderr)
        inline_file.unlink()
        missing = self.review("run", str(rd), "--effort", "high")
        self.assertEqual(missing.returncode, 2)
        self.assertIn("準備済みの入力が変更されています", missing.stderr)
        inline_file.write_text(orig_inline, encoding="utf-8")

        # 実行時は neon（agy 160KB 超過）だけ通常 materials/ 参照で走り、astra / opus は prompt.inline.md に昇格する
        agy_stdin = self.base / "mid-agy-stdin.json"
        codex_stdin = self.base / "mid-codex-stdin.txt"
        claude_cap = self.base / "mid-claude-cap.json"
        run_res = self.review(
            "run", str(rd), "--effort", "high",
            env_extra={
                "FAKE_AGY_STDIN_FILE": str(agy_stdin),
                "FAKE_CODEX_STDIN_FILE": str(codex_stdin),
                "FAKE_CLAUDE_CAPTURE_FILE": str(claude_cap),
            },
        )
        self.assertEqual(run_res.returncode, 0, run_res.stderr + run_res.stdout)
        agy_content = json.loads(agy_stdin.read_text(encoding="utf-8"))["message"]["content"]
        self.assertIn("読み取り・検索ツール（read_file 等）には必ず以下の絶対パスを使うこと:", agy_content)
        self.assertNotIn("全資料が末尾の `<inlined-materials-", agy_content)
        self.assertNotIn('path="materials/', agy_content)
        self.assertEqual(codex_stdin.read_text(encoding="utf-8"), orig_inline)
        claude_data = json.loads(claude_cap.read_text(encoding="utf-8"))
        self.assertEqual(claude_data["argv"][claude_data["argv"].index("--tools") + 1], "")
        self.assertEqual(claude_data["prompt"], orig_inline)

        status = json.loads((rd / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(status["prompt_sha256"], info["prompt_sha256"])
        by_rev = {row["reviewer"]: row for row in status["results"]}
        self.assertNotIn("inline_promoted", by_rev["neon"])
        for promoted_name in ("astra", "opus"):
            self.assertTrue(by_rev[promoted_name]["inline_promoted"])
            self.assertEqual(by_rev[promoted_name]["inline_prompt_sha256"], info["inline_prompt_sha256"])
            self.assertEqual(by_rev[promoted_name]["prompt_sha256"], info["prompt_sha256"])

        # 2. --no-inline 指定時は prompt.inline.md を生成せず、全担当が非インラインで走り、prepare --force で既存残骸も清掃される
        res_no = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "large-diff-no-inline",
            "--team", "opus", "--team", "astra",
            "--requirements-file", str(req_file), "--uncommitted", "--no-inline", "--effort", "high",
            env_extra={"FAKE_CLAUDE_CAPTURE_FILE": str(claude_cap), "FAKE_CODEX_STDIN_FILE": str(codex_stdin)},
        )
        self.assertEqual(res_no.returncode, 0, res_no.stderr + res_no.stdout)
        rd_no = self._extract_run_dir(res_no)
        info_no = json.loads((rd_no / "run.json").read_text(encoding="utf-8"))
        self.assertFalse(info_no["inline_mode"])
        self.assertFalse(info_no["all_inlined"])
        self.assertNotIn("inline_prompt_sha256", info_no)
        self.assertFalse((rd_no / "prompt.inline.md").exists())
        claude_no = json.loads(claude_cap.read_text(encoding="utf-8"))
        self.assertEqual(claude_no["argv"][claude_no["argv"].index("--tools") + 1], "Read,Grep,Glob")
        self.assertEqual(codex_stdin.read_text(encoding="utf-8"), (rd_no / "prompt.md").read_text(encoding="utf-8"))
        status_no = json.loads((rd_no / "status.json").read_text(encoding="utf-8"))
        self.assertTrue(all("inline_promoted" not in row for row in status_no["results"]))

        # prepare --force で --no-inline へ切り替えると既存の prompt.inline.md が削除される
        prep_force_clean = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "force-clean-inline",
            "--team", "astra", "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        rd_fc = self._extract_run_dir(prep_force_clean)
        self.assertTrue((rd_fc / "prompt.inline.md").is_file())
        self.assertEqual(
            self.review("prepare", str(rd_fc), "--cd", str(self.project), "--uncommitted", "--no-inline", "--force").returncode,
            0,
        )
        self.assertFalse((rd_fc / "prompt.inline.md").exists())
        self.assertNotIn("inline_prompt_sha256", json.loads((rd_fc / "run.json").read_text(encoding="utf-8")))

        # 3. 旧 run.json（inline_prompt_sha256 なし）では仮に孤立した prompt.inline.md があっても昇格しない
        legacy_run = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "legacy-no-inline-key",
            "--team", "opus", "--requirements-file", str(req_file), "--uncommitted", "--prepare-only",
        )
        rd_leg = self._extract_run_dir(legacy_run)
        leg_info = json.loads((rd_leg / "run.json").read_text(encoding="utf-8"))
        leg_info.pop("inline_prompt_sha256", None)
        (rd_leg / "run.json").write_text(json.dumps(leg_info, ensure_ascii=False), encoding="utf-8")
        # 孤立した prompt.inline.md が残っていても読まずに通常プロンプトで実行する
        (rd_leg / "prompt.inline.md").write_text("orphan stale inline prompt\n", encoding="utf-8")
        leg_run_res = self.review(
            "run", str(rd_leg), "--effort", "high",
            env_extra={"FAKE_CLAUDE_CAPTURE_FILE": str(claude_cap)},
        )
        self.assertEqual(leg_run_res.returncode, 0, leg_run_res.stderr + leg_run_res.stdout)
        claude_leg = json.loads(claude_cap.read_text(encoding="utf-8"))
        self.assertEqual(claude_leg["argv"][claude_leg["argv"].index("--tools") + 1], "Read,Grep,Glob")
        self.assertEqual(claude_leg["prompt"], (rd_leg / "prompt.md").read_text(encoding="utf-8"))
        self.assertNotIn("inline_promoted", json.loads((rd_leg / "status.json").read_text(encoding="utf-8"))["results"][0])

        # 4. 200KB 超（INLINE_EXTERNAL_MAX_BYTES 超過）の資材では prompt.inline.md を作成しない
        huge_req = self.base / "huge-req.md"
        huge_req.write_text("R1: " + ("x" * 205_000) + "\n", encoding="utf-8")
        res_huge_req = self.review(
            "exec", "--product", "antigravity", "review-code-changes", "huge-core-req",
            "--team", "astra", "--requirements-file", str(huge_req), "--uncommitted", "--prepare-only",
        )
        self.assertEqual(res_huge_req.returncode, 0, res_huge_req.stderr)
        rd_huge_req = self._extract_run_dir(res_huge_req)
        huge_info = json.loads((rd_huge_req / "run.json").read_text(encoding="utf-8"))
        self.assertFalse(huge_info["inline_mode"])
        self.assertFalse(huge_info["all_inlined"])
        self.assertNotIn("inline_prompt_sha256", huge_info)
        self.assertFalse((rd_huge_req / "prompt.inline.md").exists())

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

    def test_prepare_takes_run_lock_and_worker_failures_are_isolated(self) -> None:
        import argparse
        import fcntl

        review_mod = self._load_isolated_review_module("locked_review")
        # 1. 初回 prepare() が run.lock を取得すること（競合時に ValueError で拒否）
        res_new = self.review(
            "new-run", "--product", "antigravity", "review-code-changes", "lock-test",
            "--team", "neon", "--team", "astra",
        )
        self.assertEqual(res_new.returncode, 0, res_new.stderr)
        rd = Path(res_new.stdout.strip())
        (rd / "requirements.md").write_text("# 要件\nR1: lock check\n", encoding="utf-8")
        lock_path = rd / "run.lock"
        with open(lock_path, "a+", encoding="utf-8") as lock_fh:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                prep_args = argparse.Namespace(
                    run_dir=str(rd), cd=str(self.project), force=False,
                    uncommitted=True, base=None, commit=None, staged=False,
                    path=None, reference=None, include_generated=False, no_inline=False,
                )
                with self.assertRaises(ValueError) as ctx:
                    review_mod.prepare(prep_args)
                self.assertIn("実行中", str(ctx.exception))
            finally:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)

        # ロック解放後は正常に prepare できる
        (self.project / "src/app.py").write_text("x = 2\n", encoding="utf-8")
        res_prep = self.review("prepare", str(rd), "--uncommitted")
        self.assertEqual(res_prep.returncode, 0, res_prep.stderr)

        # 2. ワーカー 1 体が例外を送出しても他担当の完了結果が保存され、例外担当は failed になる
        def fake_invoke(name, *args, **kwargs):
            if name == "neon":
                raise RuntimeError("boom-worker-error")
            return {
                "reviewer": name,
                "provider": "codex",
                "model": "gpt-6.3-astra",
                "status": "completed",
                "effective_effort": "xhigh",
                "requested_effort": "high",
                "root_family": "gemini",
                "effort_tier": "T4",
            }

        run_args = argparse.Namespace(
            run_dir=str(rd), only=None, effort="high", root_model="Gemini Neon (High)", timeout=None,
        )
        with patch.dict(os.environ, self.env, clear=False), \
             patch.object(review_mod, "invoke", side_effect=fake_invoke):
            rc = review_mod.run_reviews(run_args)
        self.assertEqual(rc, 1)
        status = json.loads((rd / "status.json").read_text(encoding="utf-8"))
        by_name = {row["reviewer"]: row for row in status["results"]}
        self.assertEqual(by_name["astra"]["status"], "completed")
        self.assertEqual(by_name["neon"]["status"], "failed")
        self.assertIn("boom-worker-error", by_name["neon"]["reason"])

    def test_claude_reads_only_when_materials_are_available(self) -> None:
        rd = self.base / "run"
        (rd / "materials").mkdir(parents=True)
        with isolated_sys_modules(("safe_env", "agy_client", "review_providers"), ROOT / "scripts"):
            providers_mod = load_script_module("claude_providers", ROOT / "scripts/review_providers.py")
        seen_allow_read: list[bool] = []

        def fake_invoke_claude(*args, **kwargs):
            seen_allow_read.append(bool(kwargs.get("allow_read")))
            return True, ""

        with patch.object(providers_mod, "resolve_cli", return_value="/usr/bin/claude"), \
             patch.object(providers_mod, "invoke_claude", side_effect=fake_invoke_claude):
            providers_mod.invoke(
                "opus", "prompt", "high", rd, set(), "",
                product="antigravity", materials_dir=None, allow_read=True,
                root_model="Gemini Neon (High)",
            )
            providers_mod.invoke(
                "opus", "prompt", "high", rd, set(), "",
                product="antigravity", materials_dir=rd / "materials", allow_read=True,
                root_model="Gemini Neon (High)",
            )
        self.assertEqual(seen_allow_read, [False, True])

    def test_invalid_agy_cache_timestamps_are_misses(self) -> None:
        agy_bin = str(self.fakebin / "agy")
        cache_dir = self.base / "cache-bounds"
        cache_file = cache_dir / "agent-skills" / "agy-models.json"
        probe_env = {**self.env, "XDG_CACHE_HOME": str(cache_dir), "FAKE_AGY_MODELS": ""}
        with patch.dict(os.environ, probe_env, clear=False):
            st, _, _, _, from_cache = agy_client.query_agy_models_with_meta(
                agy_bin, cwd=self.base, ttl_seconds=300
            )
            self.assertEqual(st, "ok")
            self.assertFalse(from_cache)
            st, _, _, _, from_cache = agy_client.query_agy_models_with_meta(
                agy_bin, cwd=self.base, ttl_seconds=300
            )
            self.assertEqual(st, "ok")
            self.assertTrue(from_cache)
        base_payload = json.loads(cache_file.read_text(encoding="utf-8"))
        for bad_ts in (time.time() + 3600, None, True, "bad", float("inf")):
            if isinstance(bad_ts, float) and not bad_ts < 1e308:
                cache_file.write_text(
                    '{"signature": ' + json.dumps(base_payload["signature"]) + ', "timestamp": 1e999, "stdout": "x"}\n',
                    encoding="utf-8",
                )
            else:
                cache_file.write_text(json.dumps({**base_payload, "timestamp": bad_ts}), encoding="utf-8")
            with patch.dict(os.environ, probe_env, clear=False):
                st, _, _, _, from_cache = agy_client.query_agy_models_with_meta(
                    agy_bin, cwd=self.base, ttl_seconds=300
                )
            self.assertEqual(st, "ok")
            self.assertFalse(from_cache, f"bad_ts={bad_ts!r} でキャッシュヒットしてはならない")

    def test_bash_and_python_check_relative_paths_consistently(self) -> None:
        dist_catalog = load_script_module("dist_catalog", ROOT / "scripts/dist_catalog.py")
        cases = [
            ("skills/review/SKILL.md", True),
            ("agents/opus.md", True),
            ("", False),
            (".", False),
            ("..", False),
            ("/abs/path", False),
            ("a/b/", False),
            ("a//b", False),
            ("a/./b", False),
            ("a/../b", False),
            ("a\tb", False),
            ("a\nb", False),
        ]
        bash_script = (
            f'source "{ROOT}/scripts/dist-common.sh"\n'
            'for p in "$@"; do\n'
            '  if dist_safe_path "$p" >/dev/null 2>&1; then echo 1; else echo 0; fi\n'
            'done\n'
        )
        res = run_cmd("bash", "-c", bash_script, "_", *(c[0] for c in cases), check=True)
        bash_results = [line == "1" for line in res.stdout.splitlines()]
        for (raw, expected), bash_ok in zip(cases, bash_results):
            py_ok = dist_catalog.is_safe_rel_path(raw)
            self.assertEqual(py_ok, expected, f"Python mismatch for {raw!r}")
            self.assertEqual(bash_ok, py_ok, f"Bash/Python mismatch for {raw!r}")


if __name__ == "__main__":
    unittest.main()
