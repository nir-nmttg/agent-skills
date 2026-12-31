"""Codex の共通 review.py における担当設定、固定入力、外部 CLI・自社サブエージェント記録、再レビューを確認する。"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from _helpers import REPO_ROOT as ROOT, init_git_repo, run_cmd as run, setup_review_checkout

PYTHON = os.environ.get("PYTHON", sys.executable)


PROVIDERS_STUB = r'''from __future__ import annotations
import json, os
from pathlib import Path

import _real_providers
from _real_providers import *  # noqa: F401, F403

def active_effort():
    return normalize_effort(os.environ.get("FAKE_EFFORT"))

_real_providers.active_effort = active_effort

class AgyCatalog:
    def __init__(self, reviewers, batch=None, *, product="antigravity", timeout=120):
        self._reviewers = list(reviewers)
        self._batch = batch
        self._product = product

    def available_for(self, name, effort=None, *, root_model=None):
        return set(), ""

def invoke(name, prompt, effort, run, available, catalog_error, product="antigravity", materials_dir=None, root_model=None, timeout=None, allow_read=None):
    folder = Path(run) / name
    folder.mkdir(exist_ok=True)
    calls = list(folder.glob("invoke-*.json"))
    planned = plan_reviewer_target(name, product, effort, root_model=root_model)
    capture = {"reviewer": name, "prompt": prompt, "effort": effort, "available": sorted(available), "catalog_error": catalog_error, "product": product, "materials_dir": str(materials_dir) if materials_dir else None, "root_model": root_model, "timeout": timeout}
    (folder / ("invoke-%d.json" % len(calls))).write_text(json.dumps(capture), encoding="utf-8")
    failed = name in os.environ.get("FAKE_FAIL_REVIEWERS", "").split(",")
    if not failed:
        (folder / "answer.md").write_text("review for " + name, encoding="utf-8")
    row = {
        **planned_row_fields(name, planned, effort),
        "effective_effort": planned.target.effort,
        "status": "failed" if failed else "completed",
    }
    if failed:
        row["reason"] = "simulated provider failure"
    return row
'''


class CodexReviewRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="codex-review-test-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.skills = self.base / "agent-skills"
        self.script_dir = setup_review_checkout(
            self.skills,
            marker_text="agent-skills distribution root\n",
            exclude=("review_providers.py",),
        )
        shutil.copy2(ROOT / "scripts/review_providers.py", self.script_dir / "_real_providers.py")
        (self.script_dir / "review_providers.py").write_text(PROVIDERS_STUB, encoding="utf-8")
        self.runner = self.script_dir / "review.py"

        self.repo = init_git_repo(self.base / "project", initial_commit=False)
        (self.repo / "src").mkdir()
        (self.repo / "src/sample.py").write_text("value = 1\n", encoding="utf-8")
        run("git", "add", "-A", cwd=self.repo)
        run("git", "commit", "-qm", "fixture", cwd=self.repo)
        (self.repo / "src/sample.py").write_text("value = 2\n", encoding="utf-8")

        self.env = os.environ.copy()
        self.config_home = self.base / "xdg-config"
        self.config_home.mkdir()
        self.env.update({
            "FAKE_EFFORT": "high",
            "HOME": str(self.base / "home"),
            "XDG_CONFIG_HOME": str(self.config_home),
        })
        Path(self.env["HOME"]).mkdir()

    def write_config(self, *, plan=None, changes=None):
        path = self.config_home / "agent-skills/reviews/codex.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        config = {
            "version": 1,
            "plan": ["astra"] if plan is None else list(plan),
            "changes": ["astra"] if changes is None else list(changes),
        }
        path.write_text(json.dumps(config), encoding="utf-8")

    def new_run(self, kind, slug, *extra):
        result = run(PYTHON, "-I", "-S", "-B", self.runner, "new-run", "--product", "codex", kind, slug, *extra,
                     cwd=self.repo, env=self.env)
        return Path(result.stdout.strip())

    def prepare_changes(self, slug="changes", new_args=(), prep_args=("--uncommitted",)):
        run_dir = self.new_run("review-code-changes", slug, *new_args)
        (run_dir / "requirements.md").write_text("R1: value should be handled safely.\n", encoding="utf-8")
        run(PYTHON, "-I", "-S", "-B", self.runner, "prepare", run_dir, "--cd", self.repo, *prep_args,
            cwd=self.repo, env=self.env)
        return run_dir

    def review(self, run_dir, *extra, env=None, check=True):
        return run(PYTHON, "-I", "-S", "-B", self.runner, "run", run_dir, *extra,
                   cwd=self.repo, env=env or self.env, check=check)

    def record(self, run_dir, reviewer, *extra, env=None, check=True, input_text=None):
        return run(PYTHON, "-I", "-S", "-B", self.runner, "record", run_dir, reviewer, *extra,
                   cwd=self.repo, env=env or self.env, check=check, input_text=input_text)

    def test_saved_defaults_are_astra_for_plan_and_changes(self):
        plan_dir = self.new_run("review-implementation-approach", "default-plan")
        self.assertEqual(plan_dir.parent, self.skills / "artifacts/review-implementation-approach/codex")
        self.assertEqual(json.loads((plan_dir / "run.json").read_text(encoding="utf-8"))["reviewers"], ["astra"])

        upper_plan_dir = self.new_run("review-implementation-approach", "upper-plan", "--root-model", "gpt-6.3-astra")
        self.assertEqual(json.loads((upper_plan_dir / "run.json").read_text(encoding="utf-8"))["reviewers"], ["astra"])

        diff_dir = self.prepare_changes("default-diff")
        self.assertEqual(diff_dir.parent, self.skills / "artifacts/review-code-changes/codex")
        self.assertEqual(json.loads((diff_dir / "run.json").read_text(encoding="utf-8"))["reviewers"], ["astra"])

        # 退役した sol の単発指定は設計・実装とも拒否される
        for kind in ("review-implementation-approach", "review-code-changes"):
            retired = run(PYTHON, "-I", "-S", "-B", self.runner, "new-run", "--product", "codex",
                          kind, f"retired-{kind}", "--team", "sol", cwd=self.repo, env=self.env, check=False)
            self.assertEqual(retired.returncode, 2)

    def test_renamed_reviews_accept_old_cli_names_and_follow_up_old_runs(self):
        for phase, old, current in (
            ("plan", "review-plan", "review-implementation-approach"),
            ("changes", "review-changes", "review-code-changes"),
        ):
            with self.subTest(phase=phase):
                initial = self.new_run(old, "compatible")
                parent = self.skills / "artifacts" / current / "codex"
                self.assertEqual(initial.parent, parent)
                info = json.loads((initial / "run.json").read_text())
                self.assertEqual(info["kind"], current)

                # 改名前の保存場所・種別を再現して、入力の固定と再レビューを行う。
                previous = self.skills / "artifacts" / old / "codex" / initial.name
                previous.parent.mkdir(parents=True)
                initial.rename(previous)
                info["kind"] = old
                (previous / "run.json").write_text(json.dumps(info))
                (previous / "requirements.md").write_text("R1: 初版\n", encoding="utf-8")
                if phase == "plan":
                    (previous / "design.md").write_text("設計案\n", encoding="utf-8")
                run(PYTHON, "-I", "-S", "-B", self.runner, "prepare", previous, "--cd", self.repo,
                    cwd=self.repo, env=self.env)
                self.assertEqual(json.loads((previous / "run.json").read_text())["kind"], old)
                followup = self.new_run(phase, "compatible-r1", "--followup", previous)
                self.assertEqual(followup.parent, parent)
                self.assertEqual(json.loads((followup / "run.json").read_text())["followup_of"], str(previous))

    def test_native_reviewers_are_rejected_by_run_and_recorded_via_record(self):
        run_dir = self.prepare_changes("native-only", new_args=("--team", "astra"))
        rejected = self.review(run_dir, check=False)
        self.assertEqual(rejected.returncode, 2)
        self.assertIn("サブエージェント", rejected.stderr)

        rejected_only = self.review(run_dir, "--only", "astra", check=False)
        self.assertEqual(rejected_only.returncode, 2)
        self.assertIn("record", rejected_only.stderr)

        missing_answer = self.record(run_dir, "astra", check=False)
        self.assertEqual(missing_answer.returncode, 2)

        # 失敗記録と answer.md 読み込みをサポートし、廃止オプション（--stdin / --answer / prepare --team）を拒否する
        self.record(run_dir, "astra", "--failed", "--reason", "応答なし", check=False)
        failed = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(failed["status"], "incomplete")

        (run_dir / "astra").mkdir(exist_ok=True)
        (run_dir / "astra/answer.md").write_text("native astra review\n", encoding="utf-8")
        self.record(run_dir, "astra")
        status = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(status["status"], "completed")
        by_name = {row["reviewer"]: row for row in status["results"]}
        self.assertEqual(by_name["astra"]["provider"], "agent")
        self.assertEqual(by_name["astra"]["model"], "gpt-6.3-astra")
        self.assertEqual(by_name["astra"]["root_family"], "codex")
        self.assertEqual(by_name["astra"]["effort_tier"], "T3")
        self.assertEqual(by_name["astra"]["effective_effort"], "high")
        self.assertNotIn("root_model", by_name["astra"])
        self.assertNotIn("effort", by_name["astra"])

        self.record(run_dir, "astra", "--effort", "ultra")
        ultra_astra = {row["reviewer"]: row for row in json.loads((run_dir / "status.json").read_text(encoding="utf-8"))["results"]}["astra"]
        self.assertEqual(ultra_astra["effort_tier"], "T6")
        self.assertEqual(ultra_astra["effective_effort"], "ultra")

        self.assertEqual(self.record(run_dir, "astra", "--stdin", input_text="x\n", check=False).returncode, 2)
        self.assertEqual(self.record(run_dir, "astra", "--answer", str(run_dir / "astra/answer.md"), check=False).returncode, 2)

        # prepare --team は廃止されており拒否される
        fixed_run = self.new_run("review-code-changes", "fixed-prepare", "--team", "astra")
        (fixed_run / "requirements.md").write_text("R1: 固定担当\n", encoding="utf-8")
        override = run(PYTHON, "-I", "-S", "-B", self.runner, "prepare", fixed_run, "--cd", self.repo,
                       "--uncommitted", "--team", "opus", cwd=self.repo, env=self.env, check=False)
        self.assertEqual(override.returncode, 2)

    def test_mixed_team_merges_external_cli_run_and_native_agent_record(self):
        self.write_config(changes=["astra", "opus", "neon"])
        run_dir = self.prepare_changes("mixed")
        self.assertEqual(json.loads((run_dir / "run.json").read_text(encoding="utf-8"))["reviewers"], ["astra", "opus", "neon"])

        # 保存設定が変わっても準備済みチームは固定される。外部担当のみ run で実行する。
        self.write_config(changes=["astra"])
        failing = dict(self.env, FAKE_FAIL_REVIEWERS="neon")
        result = self.review(run_dir, env=failing, check=False)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        mid = {r["reviewer"]: r["status"] for r in json.loads((run_dir / "status.json").read_text(encoding="utf-8"))["results"]}
        self.assertEqual(mid, {"astra": "pending", "opus": "completed", "neon": "failed"})

        # 自社担当の record と失敗した外部担当の再実行が同じ status.json に統合される
        (run_dir / "astra").mkdir(exist_ok=True)
        (run_dir / "astra/answer.md").write_text("native astra review\n", encoding="utf-8")
        self.record(run_dir, "astra")
        self.review(run_dir, "--only", "neon")
        final = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(final["status"], "completed")
        self.assertEqual({r["reviewer"]: r["status"] for r in final["results"]},
                         {"astra": "completed", "opus": "completed", "neon": "completed"})
        prompt = (run_dir / "prompt.md").read_text(encoding="utf-8")
        self.assertEqual(len(list((run_dir / "opus").glob("invoke-*.json"))), 1)
        self.assertEqual(len(list((run_dir / "neon").glob("invoke-*.json"))), 2)
        self.assertEqual(json.loads((run_dir / "neon/invoke-1.json").read_text(encoding="utf-8"))["prompt"], prompt)

    def test_explicit_team_is_not_shrunk_by_only_or_record(self):
        run_dir = self.prepare_changes("fixed", new_args=("--team", "astra", "--team", "opus"))
        record = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(record["reviewers"], ["astra", "opus"])

        (run_dir / "astra").mkdir(exist_ok=True)
        (run_dir / "astra/answer.md").write_text("astra workflow review\n", encoding="utf-8")
        self.record(run_dir, "astra")
        mid = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(mid["status"], "incomplete")
        self.assertEqual(mid["reviewers"], ["astra", "opus"])

        rejected_external_record = self.record(run_dir, "opus", check=False)
        self.assertEqual(rejected_external_record.returncode, 2)
        self.assertIn("外部 CLI 担当", rejected_external_record.stderr)

        rejected_cli = self.review(run_dir, "--only", "neon", check=False)
        self.assertEqual(rejected_cli.returncode, 2)
        self.assertIn("固定済み一覧", rejected_cli.stderr)

        after_reject = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(after_reject["reviewers"], ["astra", "opus"])
        self.assertEqual({r["reviewer"]: r["status"] for r in after_reject["results"]},
                         {"astra": "completed", "opus": "pending"})

        self.review(run_dir, "--only", "opus")
        done = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(done["status"], "completed")
        self.assertEqual(done["reviewers"], ["astra", "opus"])

        # 外部担当のみの固定チームに対し、固定一覧外の自社担当 astra を record しても拒否される
        ext_only = self.prepare_changes("fixed-external", new_args=("--team", "opus", "--team", "neon"))
        (ext_only / "astra").mkdir(exist_ok=True)
        (ext_only / "astra/answer.md").write_text("outside\n", encoding="utf-8")
        rejected_native_outside = self.record(ext_only, "astra", check=False)
        self.assertEqual(rejected_native_outside.returncode, 2)
        self.assertIn("固定済み一覧", rejected_native_outside.stderr)
        self.assertFalse((ext_only / "status.json").exists())

        partial = self.review(ext_only, "--only", "opus", check=False)
        self.assertEqual(partial.returncode, 1, partial.stdout + partial.stderr)
        partial_status = json.loads((ext_only / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(partial_status["status"], "incomplete")
        self.assertEqual({row["reviewer"]: row["status"] for row in partial_status["results"]},
                         {"opus": "completed", "neon": "pending"})

    def test_followup_generates_design_diff_and_fix_diff_with_followup_prompt(self):
        # 設計レビューの followup: 担当は root に固定され、design.diff と followup-prompt.md が入る
        plan = self.new_run("review-implementation-approach", "plan-1")
        (plan / "requirements.md").write_text("R1: 安全性\n", encoding="utf-8")
        (plan / "design.md").write_text("案A: 初版\n", encoding="utf-8")
        run(PYTHON, "-I", "-S", "-B", self.runner, "prepare", plan, "--cd", self.repo, cwd=self.repo, env=self.env)
        rejected_followup_team = run(
            PYTHON, "-I", "-S", "-B", self.runner, "new-run", "--product", "codex", "review-implementation-approach", "plan-r1-bad",
            "--followup", plan, "--team", "astra", cwd=self.repo, env=self.env, check=False,
        )
        self.assertEqual(rejected_followup_team.returncode, 2)
        self.assertIn("root", rejected_followup_team.stderr)
        plan_r2 = self.new_run("review-implementation-approach", "plan-r1", "--followup", plan)
        self.assertEqual(json.loads((plan_r2 / "run.json").read_text(encoding="utf-8"))["reviewers"], ["root"])
        (plan_r2 / "design.md").write_text("案A: 修正版\n", encoding="utf-8")
        (plan_r2 / "fixes.md").write_text("F1: 境界条件を追加\n", encoding="utf-8")
        run(PYTHON, "-I", "-S", "-B", self.runner, "prepare", plan_r2, "--cd", self.repo, cwd=self.repo, env=self.env)
        plan_prompt = (plan_r2 / "prompt.md").read_text(encoding="utf-8")
        self.assertIn("# 設計の修正確認", plan_prompt)
        self.assertIn("materials/design.diff", plan_prompt)
        self.assertIn("案A: 修正版", (plan_r2 / "materials/design.md").read_text(encoding="utf-8"))

        # 前回の run.json と status.json の担当一覧が食い違う場合は followup 作成を拒否する
        (plan / "status.json").write_text(json.dumps({"reviewers": ["opus"], "results": []}), encoding="utf-8")
        mismatched_prev = run(
            PYTHON, "-I", "-S", "-B", self.runner, "new-run", "--product", "codex", "review-implementation-approach", "plan-r2-bad",
            "--followup", plan, cwd=self.repo, env=self.env, check=False,
        )
        self.assertEqual(mismatched_prev.returncode, 2)
        self.assertIn("一致しません", mismatched_prev.stderr)

        # 実装レビューの followup: --team 省略時は既定で root（Root 同モデルサブエージェント）になり record で記録できる
        first = self.prepare_changes("impl-1")
        (self.repo / "src/sample.py").write_text("value = 3\n", encoding="utf-8")
        fix_run = self.new_run("review-code-changes", "impl-r1", "--followup", first)
        self.assertEqual(json.loads((fix_run / "run.json").read_text(encoding="utf-8"))["reviewers"], ["root"])
        (fix_run / "fixes.md").write_text("F1: value を 3 に修正\n", encoding="utf-8")
        run(PYTHON, "-I", "-S", "-B", self.runner, "prepare", fix_run, "--cd", self.repo, cwd=self.repo, env=self.env)
        fix_prompt = (fix_run / "prompt.md").read_text(encoding="utf-8")
        self.assertIn("# 実装・設計適合の修正確認", fix_prompt)
        self.assertIn("materials/fix-diff.patch", fix_prompt)
        fix_patch = (fix_run / "materials/fix-diff.patch").read_text(encoding="utf-8")
        self.assertIn("-value = 2", fix_patch)
        self.assertIn("+value = 3", fix_patch)
        rejected_run = self.review(fix_run, check=False)
        self.assertEqual(rejected_run.returncode, 2)
        self.assertIn("Root と同じモデル", rejected_run.stderr)
        (fix_run / "root").mkdir(exist_ok=True)
        (fix_run / "root/answer.md").write_text("root followup review\n", encoding="utf-8")
        self.record(fix_run, "root", "--model", "gpt-6.3-astra")
        fix_status = json.loads((fix_run / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(fix_status["status"], "completed")
        self.assertEqual(fix_status["results"][0]["reviewer"], "root")
        self.assertEqual(fix_status["results"][0]["model"], "gpt-6.3-astra")
        self.assertEqual(fix_status["results"][0]["root_family"], "codex")
        self.assertEqual(fix_status["results"][0]["effort_tier"], "T3")
        self.assertEqual(fix_status["results"][0]["effective_effort"], "high")
        self.assertNotIn("root_model", fix_status["results"][0])
        self.record(fix_run, "root")
        omitted_root = json.loads((fix_run / "status.json").read_text(encoding="utf-8"))["results"][0]
        self.assertEqual(omitted_root["model"], "root")
        self.assertEqual(omitted_root["root_family"], "codex")
        self.assertEqual(omitted_root["effort_tier"], "T3")
        self.assertEqual(omitted_root["effective_effort"], "high")
        self.assertNotIn("root_model", omitted_root)
        (first / "astra").mkdir(exist_ok=True)
        (first / "astra/answer.md").write_text("bad\n", encoding="utf-8")
        rejected_model = self.record(first, "astra", "--model", "gpt-6.3-astra", check=False)
        self.assertEqual(rejected_model.returncode, 2)
        self.assertIn("--model", rejected_model.stderr)

    def test_non_codex_reviewers_also_require_root_effort_and_persist_results(self):
        self.write_config(changes=["opus", "neon"])
        run_dir = self.prepare_changes("external-effort")
        without_effort = dict(self.env, FAKE_EFFORT="")
        rejected = self.review(run_dir, env=without_effort, check=False)
        self.assertEqual(rejected.returncode, 2)
        self.assertIn("--effort", rejected.stderr)

        completed = self.review(run_dir, "--effort", "max", env=without_effort)
        self.assertIn("effort=max→xhigh", completed.stdout)
        for name in ("opus", "neon"):
            capture = json.loads((run_dir / name / "invoke-0.json").read_text(encoding="utf-8"))
            self.assertEqual(capture["effort"], "max")
        recorded = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
        by_name = {row["reviewer"]: row for row in recorded["results"]}
        self.assertEqual(by_name["neon"]["effective_effort"], "xhigh")
        self.assertEqual(by_name["opus"]["effective_effort"], "max")

    def test_record_rejects_tampered_materials_and_oversized_completed_legacy_run(self):
        # 1. record 開始前にも materials/ 改ざんを検知する
        run_dir = self.prepare_changes("record-tamper", new_args=("--team", "astra"))
        (run_dir / "materials/diff.patch").write_text("tampered\n", encoding="utf-8")
        (run_dir / "astra").mkdir(exist_ok=True)
        (run_dir / "astra/answer.md").write_text("astra review\n", encoding="utf-8")
        tampered = self.record(run_dir, "astra", check=False)
        self.assertEqual(tampered.returncode, 2)
        self.assertIn("準備済みの資材が変更されています", tampered.stderr)

        # 2. 更新前の超過 completed (neon) を含む旧 run に record で完了昇格させない
        legacy = self.new_run("review-code-changes", "legacy-oversize", "--team", "astra", "--team", "neon")
        big_prompt = "x" * 170_000 + "\n"
        digest = hashlib.sha256(big_prompt.encode("utf-8")).hexdigest()
        (legacy / "prompt.md").write_text(big_prompt, encoding="utf-8")
        info = json.loads((legacy / "run.json").read_text(encoding="utf-8"))
        info["prompt_sha256"] = digest
        (legacy / "run.json").write_text(json.dumps(info), encoding="utf-8")
        (legacy / "status.json").write_text(json.dumps({
            "product": "codex",
            "kind": "review-code-changes",
            "reviewers": ["astra", "neon"],
            "prompt_sha256": digest,
            "status": "incomplete",
            "results": [
                {"reviewer": "astra", "status": "pending"},
                {"reviewer": "neon", "provider": "agy", "model": "gemini-4-neon-high", "status": "completed", "prompt_sha256": digest},
            ],
        }), encoding="utf-8")
        (legacy / "astra").mkdir(exist_ok=True)
        (legacy / "astra/answer.md").write_text("astra review\n", encoding="utf-8")
        blocked = self.record(legacy, "astra", check=False)
        self.assertEqual(blocked.returncode, 2)
        self.assertIn("現在の上限を超えています", blocked.stderr)
        self.assertEqual(json.loads((legacy / "status.json").read_text(encoding="utf-8"))["status"], "incomplete")

        # 3. 正常サイズの旧版 completed 行（effort_tier / root_family 欠損）を読み込みスキップして完了できる
        legacy_ok = self.new_run("review-code-changes", "legacy-ok", "--team", "astra", "--team", "neon")
        small_prompt = "x" * 100 + "\n"
        small_digest = hashlib.sha256(small_prompt.encode("utf-8")).hexdigest()
        (legacy_ok / "prompt.md").write_text(small_prompt, encoding="utf-8")
        ok_info = json.loads((legacy_ok / "run.json").read_text(encoding="utf-8"))
        ok_info["prompt_sha256"] = small_digest
        (legacy_ok / "run.json").write_text(json.dumps(ok_info), encoding="utf-8")
        (legacy_ok / "status.json").write_text(json.dumps({
            "product": "codex",
            "kind": "review-code-changes",
            "reviewers": ["astra", "neon"],
            "prompt_sha256": small_digest,
            "status": "incomplete",
            "results": [
                {"reviewer": "astra", "status": "pending"},
                {"reviewer": "neon", "provider": "agy", "model": "gemini-4-neon-high", "requested_effort": "high", "effective_effort": "high", "status": "completed", "prompt_sha256": small_digest},
            ],
        }), encoding="utf-8")
        (legacy_ok / "astra").mkdir(exist_ok=True)
        (legacy_ok / "astra/answer.md").write_text("astra review\n", encoding="utf-8")
        self.record(legacy_ok, "astra")
        migrated = json.loads((legacy_ok / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(migrated["status"], "completed")
        self.assertNotIn("effort_tier", migrated["results"][1])
        self.assertEqual(migrated["results"][0]["root_family"], "codex")
        self.assertEqual(migrated["results"][0]["effort_tier"], "T3")

    def test_plan_keeps_opus_on_upper_root_and_rejects_retired_reviewers(self):
        # 1. 上位モデル Root でも保存済み plan の opus はそのまま維持される
        self.write_config(plan=["astra", "opus", "neon"])
        kept = self.new_run("review-implementation-approach", "codex-upper-all", "--root-model", "gpt-6.3-astra")
        self.assertEqual(json.loads((kept / "run.json").read_text(encoding="utf-8"))["reviewers"], ["astra", "opus", "neon"])

        # 2. 廃止済みの fable / carbon は --team 指定でも拒否される
        for retired in ("fable", "carbon"):
            res = run(PYTHON, "-I", "-S", "-B", self.runner, "new-run", "--product", "codex",
                      "review-implementation-approach", f"codex-retired-{retired}", "--team", "astra", "--team", retired,
                      cwd=self.repo, env=self.env, check=False)
            self.assertEqual(res.returncode, 2)
            self.assertIn("許可された候補と一致しません", res.stderr)

    def test_rejects_symlinked_or_non_dict_run_and_status_files(self):
        run_dir = self.prepare_changes("boundary-files", new_args=("--team", "astra"))
        (run_dir / "astra").mkdir(exist_ok=True)
        (run_dir / "astra/answer.md").write_text("astra review\n", encoding="utf-8")
        run_json = run_dir / "run.json"
        orig_run_json = run_json.read_text(encoding="utf-8")
        external = self.base / "external.json"
        external.write_text(orig_run_json, encoding="utf-8")

        # 1. run.json がシンボリックリンク
        run_json.unlink()
        run_json.symlink_to(external)
        res = self.record(run_dir, "astra", check=False)
        self.assertEqual(res.returncode, 2)
        self.assertIn("実行フォルダではありません", res.stderr)

        # 2. run.json が非 dict JSON（配列）
        run_json.unlink()
        run_json.write_text("[]\n", encoding="utf-8")
        res = self.record(run_dir, "astra", check=False)
        self.assertEqual(res.returncode, 2)
        self.assertIn("run.json の形式が不正です", res.stderr)
        run_json.write_text(orig_run_json, encoding="utf-8")

        # 3. status.json がシンボリックリンク
        status_json = run_dir / "status.json"
        external_status = self.base / "external-status.json"
        external_status.write_text("{}\n", encoding="utf-8")
        status_json.symlink_to(external_status)

        res = self.record(run_dir, "astra", check=False)
        self.assertEqual(res.returncode, 2)
        self.assertIn("シンボリックリンク", res.stderr)

        followup = run(
            PYTHON, "-I", "-S", "-B", self.runner, "new-run", "--product", "codex",
            "review-code-changes", "boundary-followup", "--followup", run_dir,
            cwd=self.repo, env=self.env, check=False,
        )
        self.assertEqual(followup.returncode, 2)
        self.assertIn("シンボリックリンク", followup.stderr)

        # 通常ファイルに戻せば正常に記録できる
        status_json.unlink()
        self.record(run_dir, "astra")


if __name__ == "__main__":
    unittest.main()
