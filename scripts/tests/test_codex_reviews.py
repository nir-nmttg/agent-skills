"""Codex の共通 review.py における担当設定、固定入力、外部 CLI・自社サブエージェント記録、再レビューを確認する。"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from _helpers import REPO_ROOT as ROOT, copy_review_scripts, run_cmd as _run_cmd

PYTHON = os.environ.get("PYTHON", "python3")


def run(*args, cwd=None, env=None, check=True, input_text=None):
    return _run_cmd(*args, cwd=cwd, env=env, check=check, input_text=input_text, errors="replace")


OMNI_STUB = r'''import json, os
from _real_config import (  # noqa: F401
    DEFAULTS,
    EXCLUSIVE_GROUPS,
    KINDS,
    OPTIONAL_RUN_REVIEWERS,
    PRODUCTS,
    TEAMS,
    apply_fable_override,
    candidates,
    native_reviewer,
    run_candidates,
    supports_fable_override,
    validate_exclusive,
)
def reviewers(product, kind):
    saved = json.loads(os.environ.get("FAKE_REVIEWERS", "{}"))
    if kind in saved:
        return saved[kind]
    return [native_reviewer(product, KINDS[kind])]
'''


PROVIDERS_STUB = r'''from __future__ import annotations
import json, os
from pathlib import Path

from _real_providers import (  # noqa: F401
    EFFORTS,
    FOLLOWUP_NATIVE_REVIEWER,
    normalize_effort,
    plan_reviewer_target,
    planned_row_fields,
    reviewer_model,
)

def active_effort():
    return normalize_effort(os.environ.get("FAKE_EFFORT"))

def resolve_requested_effort(product, raw):
    if raw is not None:
        if product == "claude-code" and raw.strip().lower() in ("", "auto"):
            return "high"
        normalized = normalize_effort(raw)
        if not normalized:
            raise ValueError(f"unsupported effort: {raw}")
        return normalized
    if product == "codex":
        return active_effort()
    return None

def check_prompt_limit(provider, prompt, allow_read=None):
    if provider == "agy" and len(prompt.encode("utf-8")) > 160_000:
        return "agy limit exceeded"
    return None

class AgyCatalog:
    def __init__(self, reviewers, batch=None, *, product="antigravity", timeout=120):
        self._reviewers = list(reviewers)
        self._batch = batch
        self._product = product

    def available_for(self, name, effort=None, *, root_model=None):
        return set(), ""

def invoke(name, prompt, effort, run, available, catalog_error, product="antigravity", materials_dir=None, root_model=None, timeout=None):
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
        self.skills.mkdir()
        (self.skills / ".agent-skills-root").write_text("agent-skills distribution root\n", encoding="utf-8")
        self.script_dir = self.skills / "scripts"
        copy_review_scripts(self.script_dir, exclude=("review_config.py", "review_providers.py"))
        shutil.copy2(ROOT / "scripts/review_config.py", self.script_dir / "_real_config.py")
        shutil.copy2(ROOT / "scripts/review_providers.py", self.script_dir / "_real_providers.py")
        (self.script_dir / "review_config.py").write_text(OMNI_STUB, encoding="utf-8")
        (self.script_dir / "review_providers.py").write_text(PROVIDERS_STUB, encoding="utf-8")
        for kind in ("review-plan", "review-changes", "review-architecture"):
            shutil.copytree(ROOT / "skills" / kind / "assets", self.skills / "skills" / kind / "assets")
        self.runner = self.script_dir / "review.py"

        self.repo = self.base / "project"
        self.repo.mkdir()
        (self.repo / "src").mkdir()
        (self.repo / "src/sample.py").write_text("value = 1\n", encoding="utf-8")
        run("git", "init", "-q", cwd=self.repo)
        run("git", "config", "user.name", "Codex Review Tests", cwd=self.repo)
        run("git", "config", "user.email", "codex-review-tests@example.invalid", cwd=self.repo)
        run("git", "add", "-A", cwd=self.repo)
        run("git", "commit", "-qm", "fixture", cwd=self.repo)
        (self.repo / "src/sample.py").write_text("value = 2\n", encoding="utf-8")

        self.env = os.environ.copy()
        self.env.update({
            "FAKE_EFFORT": "high",
            "FAKE_REVIEWERS": "{}",
            "HOME": str(self.base / "home"),
        })
        Path(self.env["HOME"]).mkdir()

    def new_run(self, kind, slug, *extra):
        result = run(PYTHON, "-I", "-S", "-B", self.runner, "new-run", "--product", "codex", kind, slug, *extra,
                     cwd=self.repo, env=self.env)
        return Path(result.stdout.strip())

    def prepare_diff(self, slug="diff", new_args=(), prep_args=("--uncommitted",)):
        run_dir = self.new_run("review-changes", slug, *new_args)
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

    def test_saved_defaults_are_astra_for_plan_and_sol_for_diff(self):
        plan_dir = self.new_run("review-plan", "default-plan")
        self.assertEqual(plan_dir.parent, self.skills / "artifacts/review-plan/codex")
        self.assertEqual(json.loads((plan_dir / "run.json").read_text(encoding="utf-8"))["reviewers"], ["astra"])

        diff_dir = self.prepare_diff("default-diff")
        self.assertEqual(diff_dir.parent, self.skills / "artifacts/review-changes/codex")
        self.assertEqual(json.loads((diff_dir / "run.json").read_text(encoding="utf-8"))["reviewers"], ["sol"])

    def test_native_reviewers_are_rejected_by_run_and_recorded_via_record(self):
        run_dir = self.prepare_diff("native-only", new_args=("--team", "sol"))
        rejected = self.review(run_dir, check=False)
        self.assertEqual(rejected.returncode, 2)
        self.assertIn("サブエージェント", rejected.stderr)

        rejected_only = self.review(run_dir, "--only", "sol", check=False)
        self.assertEqual(rejected_only.returncode, 2)
        self.assertIn("record", rejected_only.stderr)

        missing_answer = self.record(run_dir, "sol", check=False)
        self.assertEqual(missing_answer.returncode, 2)

        # 失敗記録と answer.md 読み込みをサポートし、廃止オプション（--stdin / --answer / prepare --team）を拒否する
        self.record(run_dir, "sol", "--failed", "--reason", "応答なし", check=False)
        failed = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(failed["status"], "incomplete")

        (run_dir / "sol").mkdir(exist_ok=True)
        (run_dir / "sol/answer.md").write_text("native sol review\n", encoding="utf-8")
        self.record(run_dir, "sol")
        status = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(status["status"], "completed")
        by_name = {row["reviewer"]: row for row in status["results"]}
        self.assertEqual(by_name["sol"]["provider"], "agent")
        self.assertEqual(by_name["sol"]["model"], "gpt-6.2-sol")
        self.assertEqual(by_name["sol"]["root_family"], "codex")
        self.assertEqual(by_name["sol"]["effort_tier"], "T3")
        self.assertEqual(by_name["sol"]["effective_effort"], "high")
        self.assertNotIn("root_model", by_name["sol"])
        self.assertNotIn("effort", by_name["sol"])

        self.record(run_dir, "sol", "--effort", "ultra")
        ultra_sol = {row["reviewer"]: row for row in json.loads((run_dir / "status.json").read_text(encoding="utf-8"))["results"]}["sol"]
        self.assertEqual(ultra_sol["effort_tier"], "T6")
        self.assertEqual(ultra_sol["effective_effort"], "ultra")

        self.assertEqual(self.record(run_dir, "sol", "--stdin", input_text="x\n", check=False).returncode, 2)
        self.assertEqual(self.record(run_dir, "sol", "--answer", str(run_dir / "sol/answer.md"), check=False).returncode, 2)

        # prepare --team は廃止されており拒否される
        fixed_run = self.new_run("review-changes", "fixed-prepare", "--team", "sol")
        (fixed_run / "requirements.md").write_text("R1: 固定担当\n", encoding="utf-8")
        override = run(PYTHON, "-I", "-S", "-B", self.runner, "prepare", fixed_run, "--cd", self.repo,
                       "--uncommitted", "--team", "opus", cwd=self.repo, env=self.env, check=False)
        self.assertEqual(override.returncode, 2)

    def test_mixed_team_merges_external_cli_run_and_native_agent_record(self):
        self.env["FAKE_REVIEWERS"] = json.dumps({"review-changes": ["sol", "opus", "neon"]})
        run_dir = self.prepare_diff("mixed")
        self.assertEqual(json.loads((run_dir / "run.json").read_text(encoding="utf-8"))["reviewers"], ["sol", "opus", "neon"])

        # 保存設定が変わっても準備済みチームは固定される。外部担当のみ run で実行する。
        self.env["FAKE_REVIEWERS"] = json.dumps({"review-changes": ["sol"]})
        failing = dict(self.env, FAKE_FAIL_REVIEWERS="neon")
        result = self.review(run_dir, env=failing, check=False)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        mid = {r["reviewer"]: r["status"] for r in json.loads((run_dir / "status.json").read_text(encoding="utf-8"))["results"]}
        self.assertEqual(mid, {"sol": "pending", "opus": "completed", "neon": "failed"})

        # 自社担当の record と失敗した外部担当の再実行が同じ status.json に統合される
        (run_dir / "sol").mkdir(exist_ok=True)
        (run_dir / "sol/answer.md").write_text("native sol review\n", encoding="utf-8")
        self.record(run_dir, "sol")
        self.review(run_dir, "--only", "neon")
        final = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(final["status"], "completed")
        self.assertEqual({r["reviewer"]: r["status"] for r in final["results"]},
                         {"sol": "completed", "opus": "completed", "neon": "completed"})
        prompt = (run_dir / "prompt.md").read_text(encoding="utf-8")
        self.assertEqual(len(list((run_dir / "opus").glob("invoke-*.json"))), 1)
        self.assertEqual(len(list((run_dir / "neon").glob("invoke-*.json"))), 2)
        self.assertEqual(json.loads((run_dir / "neon/invoke-1.json").read_text(encoding="utf-8"))["prompt"], prompt)

    def test_explicit_workflow_team_is_not_shrunk_by_only_or_record(self):
        run_dir = self.prepare_diff("fixed", new_args=("--team", "sol", "--team", "opus"))
        record = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(record["reviewers"], ["sol", "opus"])

        (run_dir / "sol").mkdir(exist_ok=True)
        (run_dir / "sol/answer.md").write_text("sol workflow review\n", encoding="utf-8")
        self.record(run_dir, "sol")
        mid = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(mid["status"], "incomplete")
        self.assertEqual(mid["reviewers"], ["sol", "opus"])

        rejected_external_record = self.record(run_dir, "opus", check=False)
        self.assertEqual(rejected_external_record.returncode, 2)
        self.assertIn("外部 CLI 担当", rejected_external_record.stderr)

        rejected_cli = self.review(run_dir, "--only", "neon", check=False)
        self.assertEqual(rejected_cli.returncode, 2)
        self.assertIn("固定済み一覧", rejected_cli.stderr)

        after_reject = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(after_reject["reviewers"], ["sol", "opus"])
        self.assertEqual({r["reviewer"]: r["status"] for r in after_reject["results"]},
                         {"sol": "completed", "opus": "pending"})

        self.review(run_dir, "--only", "opus")
        done = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(done["status"], "completed")
        self.assertEqual(done["reviewers"], ["sol", "opus"])

        # 外部担当のみの固定チームに対し、固定一覧外の自社担当 sol を record しても拒否される
        ext_only = self.prepare_diff("fixed-external", new_args=("--team", "opus", "--team", "neon"))
        (ext_only / "sol").mkdir(exist_ok=True)
        (ext_only / "sol/answer.md").write_text("outside\n", encoding="utf-8")
        rejected_native_outside = self.record(ext_only, "sol", check=False)
        self.assertEqual(rejected_native_outside.returncode, 2)
        self.assertIn("固定済み一覧", rejected_native_outside.stderr)
        self.assertFalse((ext_only / "status.json").exists())

    def test_followup_generates_design_diff_and_fix_diff_with_followup_prompt(self):
        # 設計レビューの followup: 担当は root に固定され、design.diff と followup-prompt.md が入る
        plan = self.new_run("review-plan", "plan-1")
        (plan / "requirements.md").write_text("R1: 安全性\n", encoding="utf-8")
        (plan / "design.md").write_text("案A: 初版\n", encoding="utf-8")
        run(PYTHON, "-I", "-S", "-B", self.runner, "prepare", plan, "--cd", self.repo, cwd=self.repo, env=self.env)
        rejected_followup_team = run(
            PYTHON, "-I", "-S", "-B", self.runner, "new-run", "--product", "codex", "review-plan", "plan-r1-bad",
            "--followup", plan, "--team", "astra", cwd=self.repo, env=self.env, check=False,
        )
        self.assertEqual(rejected_followup_team.returncode, 2)
        self.assertIn("root", rejected_followup_team.stderr)
        plan_r2 = self.new_run("review-plan", "plan-r1", "--followup", plan)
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
            PYTHON, "-I", "-S", "-B", self.runner, "new-run", "--product", "codex", "review-plan", "plan-r2-bad",
            "--followup", plan, cwd=self.repo, env=self.env, check=False,
        )
        self.assertEqual(mismatched_prev.returncode, 2)
        self.assertIn("一致しません", mismatched_prev.stderr)

        # 実装レビューの followup: --team 省略時は既定で root（Root 同モデルサブエージェント）になり record で記録できる
        first = self.prepare_diff("impl-1")
        (self.repo / "src/sample.py").write_text("value = 3\n", encoding="utf-8")
        fix_run = self.new_run("review-changes", "impl-r1", "--followup", first)
        self.assertEqual(json.loads((fix_run / "run.json").read_text(encoding="utf-8"))["reviewers"], ["root"])
        (fix_run / "fixes.md").write_text("F1: value を 3 に修正\n", encoding="utf-8")
        run(PYTHON, "-I", "-S", "-B", self.runner, "prepare", fix_run, "--cd", self.repo, cwd=self.repo, env=self.env)
        fix_prompt = (fix_run / "prompt.md").read_text(encoding="utf-8")
        self.assertIn("# 実装の修正確認", fix_prompt)
        self.assertIn("materials/fix-diff.patch", fix_prompt)
        fix_patch = (fix_run / "materials/fix-diff.patch").read_text(encoding="utf-8")
        self.assertIn("-value = 2", fix_patch)
        self.assertIn("+value = 3", fix_patch)
        rejected_run = self.review(fix_run, check=False)
        self.assertEqual(rejected_run.returncode, 2)
        self.assertIn("Root と同じモデル", rejected_run.stderr)
        (fix_run / "root").mkdir(exist_ok=True)
        (fix_run / "root/answer.md").write_text("root followup review\n", encoding="utf-8")
        self.record(fix_run, "root", "--model", "gpt-6.2-astra")
        fix_status = json.loads((fix_run / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(fix_status["status"], "completed")
        self.assertEqual(fix_status["results"][0]["reviewer"], "root")
        self.assertEqual(fix_status["results"][0]["model"], "gpt-6.2-astra")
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
        (first / "sol").mkdir(exist_ok=True)
        (first / "sol/answer.md").write_text("bad\n", encoding="utf-8")
        rejected_model = self.record(first, "sol", "--model", "gpt-6.2-sol", check=False)
        self.assertEqual(rejected_model.returncode, 2)
        self.assertIn("--model", rejected_model.stderr)

    def test_non_codex_reviewers_also_require_root_effort_and_persist_results(self):
        self.env["FAKE_REVIEWERS"] = json.dumps({"review-changes": ["opus", "neon"]})
        run_dir = self.prepare_diff("external-effort")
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
        run_dir = self.prepare_diff("record-tamper", new_args=("--team", "sol"))
        (run_dir / "materials/diff.patch").write_text("tampered\n", encoding="utf-8")
        (run_dir / "sol").mkdir(exist_ok=True)
        (run_dir / "sol/answer.md").write_text("sol review\n", encoding="utf-8")
        tampered = self.record(run_dir, "sol", check=False)
        self.assertEqual(tampered.returncode, 2)
        self.assertIn("準備済みの資材が変更されています", tampered.stderr)

        # 2. 更新前の超過 completed (neon) を含む旧 run に record で完了昇格させない
        legacy = self.new_run("review-changes", "legacy-oversize", "--team", "sol", "--team", "neon")
        big_prompt = "x" * 170_000 + "\n"
        digest = hashlib.sha256(big_prompt.encode("utf-8")).hexdigest()
        (legacy / "prompt.md").write_text(big_prompt, encoding="utf-8")
        info = json.loads((legacy / "run.json").read_text(encoding="utf-8"))
        info["prompt_sha256"] = digest
        (legacy / "run.json").write_text(json.dumps(info), encoding="utf-8")
        (legacy / "status.json").write_text(json.dumps({
            "product": "codex",
            "kind": "review-changes",
            "reviewers": ["sol", "neon"],
            "prompt_sha256": digest,
            "status": "incomplete",
            "results": [
                {"reviewer": "sol", "status": "pending"},
                {"reviewer": "neon", "provider": "agy", "model": "gemini-4-neon-high", "status": "completed", "prompt_sha256": digest},
            ],
        }), encoding="utf-8")
        (legacy / "sol").mkdir(exist_ok=True)
        (legacy / "sol/answer.md").write_text("sol review\n", encoding="utf-8")
        blocked = self.record(legacy, "sol", check=False)
        self.assertEqual(blocked.returncode, 2)
        self.assertIn("現在の上限を超えています", blocked.stderr)
        self.assertEqual(json.loads((legacy / "status.json").read_text(encoding="utf-8"))["status"], "incomplete")

        # 3. 正常サイズの旧版 completed 行（effort_tier / root_family 欠損）を読み込みスキップして完了できる
        legacy_ok = self.new_run("review-changes", "legacy-ok", "--team", "sol", "--team", "neon")
        small_prompt = "x" * 100 + "\n"
        small_digest = hashlib.sha256(small_prompt.encode("utf-8")).hexdigest()
        (legacy_ok / "prompt.md").write_text(small_prompt, encoding="utf-8")
        ok_info = json.loads((legacy_ok / "run.json").read_text(encoding="utf-8"))
        ok_info["prompt_sha256"] = small_digest
        (legacy_ok / "run.json").write_text(json.dumps(ok_info), encoding="utf-8")
        (legacy_ok / "status.json").write_text(json.dumps({
            "product": "codex",
            "kind": "review-changes",
            "reviewers": ["sol", "neon"],
            "prompt_sha256": small_digest,
            "status": "incomplete",
            "results": [
                {"reviewer": "sol", "status": "pending"},
                {"reviewer": "neon", "provider": "agy", "model": "gemini-4-neon-high", "requested_effort": "high", "effective_effort": "high", "status": "completed", "prompt_sha256": small_digest},
            ],
        }), encoding="utf-8")
        (legacy_ok / "sol").mkdir(exist_ok=True)
        (legacy_ok / "sol/answer.md").write_text("sol review\n", encoding="utf-8")
        self.record(legacy_ok, "sol")
        migrated = json.loads((legacy_ok / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(migrated["status"], "completed")
        self.assertNotIn("effort_tier", migrated["results"][1])
        self.assertEqual(migrated["results"][0]["root_family"], "codex")
        self.assertEqual(migrated["results"][0]["effort_tier"], "T3")

    def test_plan_fable_override_and_exclusive_pair_on_codex(self):
        # 1. 保存済み plan に opus がある場合は同位置で fable に置換する
        self.env["FAKE_REVIEWERS"] = json.dumps({"review-plan": ["astra", "opus", "carbon"]})
        replaced = self.new_run("review-plan", "codex-fable-replace", "--fable")
        self.assertEqual(json.loads((replaced / "run.json").read_text(encoding="utf-8"))["reviewers"], ["astra", "fable", "carbon"])

        # 2. 保存済み plan に opus がない場合は末尾に fable を追加する
        self.env["FAKE_REVIEWERS"] = json.dumps({"review-plan": ["astra"]})
        appended = self.new_run("review-plan", "codex-fable-append", "--fable")
        self.assertEqual(json.loads((appended / "run.json").read_text(encoding="utf-8"))["reviewers"], ["astra", "fable"])

        # 3. opus と fable の同時指定は排他エラーになる
        both = run(PYTHON, "-I", "-S", "-B", self.runner, "new-run", "--product", "codex",
                   "review-plan", "codex-both", "--team", "astra", "--team", "opus", "--team", "fable",
                   cwd=self.repo, env=self.env, check=False)
        self.assertEqual(both.returncode, 2)
        self.assertIn("opus と fable は同時に指定できません", both.stderr)


if __name__ == "__main__":
    unittest.main()
