"""Codex の担当設定、固定入力、外部 CLI・自社サブエージェント記録、旧実行記録との互換性を確認する。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
PYTHON = os.environ.get("PYTHON", "python3")


OMNI_STUB = r'''import json, os
def reviewers(product, kind):
    saved = json.loads(os.environ.get("FAKE_REVIEWERS", "{}"))
    if kind in saved:
        return saved[kind]
    return ["astra"] if kind == "plan-review" else ["sol"]
def candidates(product, kind):
    return ["astra", "sol", "terra", "opus", "carbon", "neon", "fable"]
'''


PROVIDERS_STUB = r'''import argparse, json, os
from pathlib import Path
CODEX_MODELS = {"sol":"gpt-6.2-sol", "terra":"gpt-6.1-terra", "astra":"gpt-6.2-astra"}
EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultra")
def normalize_effort(value):
    if not isinstance(value, str):
        return None
    mapped = "xhigh" if value.strip().lower() == "extra" else value.strip().lower()
    return mapped if mapped in EFFORTS else None
def effort_arg(value):
    normalized = normalize_effort(value)
    if not normalized:
        raise argparse.ArgumentTypeError(value)
    return normalized
def active_effort():
    return normalize_effort(os.environ.get("FAKE_EFFORT"))
def resolve_agy():
    return None
def get_agy_availability(command, reviewers, run, product="antigravity"):
    (Path(run) / "availability.json").write_text(json.dumps({"command":command,"reviewers":reviewers,"product":product}), encoding="utf-8")
    return set(), ""
def invoke(name, prompt, effort, run, available, catalog_error, product="antigravity"):
    folder = Path(run) / name
    folder.mkdir(exist_ok=True)
    calls = list(folder.glob("invoke-*.json"))
    effective = "high" if name == "carbon" and effort in ("xhigh", "max", "ultra") else effort
    capture = {"reviewer":name,"prompt":prompt,"effort":effort,"available":sorted(available),"catalog_error":catalog_error,"product":product}
    (folder / ("invoke-%d.json" % len(calls))).write_text(json.dumps(capture), encoding="utf-8")
    failed = name in os.environ.get("FAKE_FAIL_REVIEWERS", "").split(",")
    if not failed:
        (folder / "answer.md").write_text("review for " + name, encoding="utf-8")
    return {"reviewer":name,"provider":"test","model":name,"requested_effort":effort,"effort":effective,"effective_effort":effective,"status":"failed" if failed else "completed", **({"reason":"simulated provider failure"} if failed else {})}
'''


def run(*args, cwd=None, env=None, check=True, input_text=None):
    result = subprocess.run(args, cwd=cwd, env=env, input=input_text, capture_output=True, text=True, errors="replace")
    if check and result.returncode:
        raise AssertionError(f"command failed ({result.returncode}): {args}\n{result.stdout}\n{result.stderr}")
    return result


class CodexReviewRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="codex-review-test-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.skills = self.base / "agent-skills"
        self.skills.mkdir()
        (self.skills / ".agent-skills-root").write_text("agent-skills distribution root\n", encoding="utf-8")
        self.script_dir = self.skills / "targets/codex/scripts"
        self.script_dir.mkdir(parents=True)
        shutil.copy2(ROOT / "targets/codex/scripts/review.py", self.script_dir / "review.py")
        shutil.copy2(ROOT / "scripts/git_state.py", self.script_dir / "git_state.py")
        (self.script_dir / "omni_review.py").write_text(OMNI_STUB, encoding="utf-8")
        (self.script_dir / "review_providers.py").write_text(PROVIDERS_STUB, encoding="utf-8")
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
        self.request = self.base / "request.md"
        self.request.write_text("R1: value should be handled safely.\n", encoding="utf-8")

        self.env = os.environ.copy()
        self.env.update({
            "FAKE_EFFORT": "high",
            "FAKE_REVIEWERS": "{}",
            "HOME": str(self.base / "home"),
        })
        Path(self.env["HOME"]).mkdir()

    def prepare(self, *extra):
        result = run(PYTHON, "-I", "-S", "-B", self.runner, "prepare", "implementation-review",
                     self.request, "--cd", self.repo, "--uncommitted", *extra, cwd=self.repo, env=self.env)
        return Path(result.stdout.strip().splitlines()[-1])

    def review(self, run_dir, *extra, env=None, check=True):
        return run(PYTHON, "-I", "-S", "-B", self.runner, "run", run_dir, *extra,
                   cwd=self.repo, env=env or self.env, check=check)

    def record(self, run_dir, reviewer, *extra, env=None, check=True, input_text=None):
        return run(PYTHON, "-I", "-S", "-B", self.runner, "record", run_dir, reviewer, *extra,
                   cwd=self.repo, env=env or self.env, check=check, input_text=input_text)

    def test_saved_defaults_are_astra_for_plan_and_sol_for_diff(self):
        self.env["FAKE_REVIEWERS"] = "{}"
        plan = run(PYTHON, "-I", "-S", "-B", self.runner, "prepare", "plan-review", self.request,
                   "--cd", self.repo, cwd=self.repo, env=self.env)
        plan_dir = Path(plan.stdout.strip().splitlines()[-1])
        plan_record = json.loads((plan_dir / "review.json").read_text(encoding="utf-8"))
        self.assertEqual(plan_record["reviewers"], ["astra"])
        self.assertTrue((plan_dir / "astra").is_dir())

        diff_dir = self.prepare()
        diff_record = json.loads((diff_dir / "review.json").read_text(encoding="utf-8"))
        self.assertEqual(diff_record["reviewers"], ["sol"])
        self.assertTrue((diff_dir / "sol").is_dir())

    def test_native_reviewers_are_rejected_by_run_and_recorded_via_record(self):
        run_dir = self.prepare()
        rejected = self.review(run_dir, check=False)
        self.assertEqual(rejected.returncode, 1)
        self.assertIn("サブエージェント", rejected.stderr)

        rejected_only = self.review(run_dir, "--only", "sol", check=False)
        self.assertEqual(rejected_only.returncode, 1)
        self.assertIn("sol-reviewer", rejected_only.stderr)

        missing_answer = self.record(run_dir, "sol", check=False)
        self.assertEqual(missing_answer.returncode, 1)
        self.assertIn("保存されていません", missing_answer.stderr)

        (run_dir / "sol/answer.md").write_text("native sol review\n", encoding="utf-8")
        self.record(run_dir, "sol")
        self.assertEqual(json.loads((run_dir / "status.json").read_text(encoding="utf-8")), {"sol": True})
        results = json.loads((run_dir / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(results["requested_effort"], "high")
        self.assertEqual(results["results"][0]["provider"], "agent")
        self.assertEqual(results["results"][0]["model"], "gpt-6.2-sol")

        # 失敗記録と stdin 記録もサポートする
        self.record(run_dir, "terra", "--failed", "--reason", "応答なし")
        self.assertEqual(json.loads((run_dir / "status.json").read_text(encoding="utf-8")), {"sol": True, "terra": False})
        self.record(run_dir, "terra", "--stdin", input_text="terra review via stdin\n")
        self.assertEqual(json.loads((run_dir / "status.json").read_text(encoding="utf-8")), {"sol": True, "terra": True})
        self.assertEqual((run_dir / "terra/answer.md").read_text(encoding="utf-8"), "terra review via stdin\n")

        # 作業ツリー変更後は記録を拒否する
        (self.repo / "src/sample.py").write_text("value = 99\n", encoding="utf-8")
        stale = self.record(run_dir, "sol", check=False)
        self.assertEqual(stale.returncode, 1)
        self.assertIn("作業ツリーが変わりました", stale.stderr)

    def test_mixed_team_merges_external_cli_run_and_native_agent_record(self):
        self.env["FAKE_REVIEWERS"] = json.dumps({"implementation-review": ["sol", "opus", "carbon"]})
        run_dir = self.prepare()
        record = json.loads((run_dir / "review.json").read_text(encoding="utf-8"))
        self.assertEqual(record["reviewers"], ["sol", "opus", "carbon"])

        # 保存設定が変わっても準備済みチームは固定される。外部担当のみ run で実行する。
        self.env["FAKE_REVIEWERS"] = json.dumps({"implementation-review": ["sol"]})
        failing = dict(self.env, FAKE_FAIL_REVIEWERS="carbon")
        result = self.review(run_dir, env=failing, check=False)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(json.loads((run_dir / "status.json").read_text(encoding="utf-8")), {"opus": True, "carbon": False})

        # 自社担当の record と失敗した外部担当の再実行が同じ status.json に統合される
        self.record(run_dir, "sol", "--stdin", input_text="native sol review\n")
        self.review(run_dir, "--only", "carbon")
        self.assertEqual(
            json.loads((run_dir / "status.json").read_text(encoding="utf-8")),
            {"opus": True, "carbon": True, "sol": True},
        )
        prompt = (run_dir / "prompt.md").read_text(encoding="utf-8")
        self.assertEqual(len(list((run_dir / "opus").glob("invoke-*.json"))), 1)
        self.assertEqual(len(list((run_dir / "carbon").glob("invoke-*.json"))), 2)
        self.assertEqual(
            json.loads((run_dir / "carbon/invoke-1.json").read_text(encoding="utf-8"))["prompt"], prompt,
        )

        # followup は完了済み担当から選べる
        (self.repo / "src/sample.py").write_text("value = 3\n", encoding="utf-8")
        followup_request = self.base / "followup.md"
        followup_request.write_text("修正箇所を確認する。\n", encoding="utf-8")
        followup = run(PYTHON, "-I", "-S", "-B", self.runner, "prepare", "implementation-review",
                       followup_request, "--cd", self.repo, "--followup", run_dir, "--team", "sol",
                       cwd=self.repo, env=self.env)
        followup_dir = Path(followup.stdout.strip().splitlines()[-1])
        followup_data = json.loads((followup_dir / "review.json").read_text(encoding="utf-8"))
        self.assertEqual(followup_data["reviewers"], ["sol"])
        self.assertIn("native sol review", (followup_dir / "prompt.md").read_text(encoding="utf-8"))

    def test_explicit_workflow_team_is_not_shrunk_by_only_or_record(self):
        run_dir = self.prepare("--team", "sol", "--team", "terra")
        record = json.loads((run_dir / "review.json").read_text(encoding="utf-8"))
        self.assertEqual(record["reviewers"], ["sol", "terra"])
        self.assertTrue(record["workflow_fixed"])

        self.record(run_dir, "sol", "--stdin", input_text="sol workflow review\n")
        rejected_agent = self.record(run_dir, "astra", "--stdin", input_text="wrong", check=False)
        self.assertEqual(rejected_agent.returncode, 1)
        self.assertIn("担当一覧", rejected_agent.stderr)

        rejected_cli = self.review(run_dir, "--only", "opus", check=False)
        self.assertEqual(rejected_cli.returncode, 1)
        self.assertIn("担当一覧", rejected_cli.stderr)

        self.record(run_dir, "terra", "--stdin", input_text="terra workflow review\n")
        self.assertEqual(json.loads((run_dir / "status.json").read_text(encoding="utf-8")), {"sol": True, "terra": True})
        self.assertEqual(json.loads((run_dir / "review.json").read_text(encoding="utf-8"))["reviewers"], ["sol", "terra"])

    def test_followup_includes_previous_request_and_finding_once(self):
        def prepare_plan(text, previous=None):
            self.request.write_text(text, encoding="utf-8")
            args = ["--followup", previous] if previous else []
            result = run(PYTHON, "-I", "-S", "-B", self.runner, "prepare", "plan-review",
                         self.request, "--cd", self.repo, *args, cwd=self.repo, env=self.env)
            return Path(result.stdout.strip())

        initial = prepare_plan("initial design")
        self.record(initial, "astra", "--stdin", input_text="native astra review 1\n")
        first = prepare_plan("first correction", initial)
        self.record(first, "astra", "--stdin", input_text="native astra review 2\n")
        second = prepare_plan("second correction", first)
        prompt = (second / "prompt.md").read_text()
        self.assertIn("first correction", prompt)
        self.assertIn("second correction", prompt)
        self.assertIn("native astra review 2", prompt)
        self.assertNotIn("previous/prompt.md", prompt)
        self.assertEqual(prompt.count("<review-material-json>"), 1)

    def test_diff_followup_keeps_previous_change_and_uses_available_answer(self):
        first = self.prepare()
        self.record(first, "sol", "--stdin", input_text="native sol answer\n")
        previous_patch = (first / "diff.patch").read_text()
        saved = first / "sol/answer.md"
        orphan = first / "review-orphan"
        orphan.mkdir()
        (orphan / "status.json").write_text('{"sol": true}')
        (self.repo / "src/sample.py").write_text("value = 3\n")
        (self.base / "fix.md").write_text("修正の影響を確認")
        result = run(PYTHON, "-I", "-S", "-B", self.runner, "prepare", "implementation-review",
                     self.base / "fix.md", "--followup", first, cwd=self.repo, env=self.env)
        prompt = (Path(result.stdout.strip()) / "prompt.md").read_text()
        raw = prompt.split("\n<review-material-json>\n", 1)[1].split("\n</review-material-json>")[0]
        materials = json.loads(raw)
        self.assertEqual(materials["previous/diff.patch"], previous_patch)
        self.assertEqual(materials[f"previous/reviews/{saved.relative_to(first)}"], saved.read_text())
        self.assertNotIn("previous/prompt.md", materials)

    def test_followup_restores_actual_team_from_legacy_review_attempts(self):
        old = self.skills / "artifacts/implementation-review/run-legacy"
        old.mkdir(parents=True)
        head = run("git", "rev-parse", "HEAD", cwd=self.repo).stdout.strip()
        status = run("git", "status", "--porcelain", cwd=self.repo).stdout
        self.assertTrue(status)
        index_tree = run("git", "write-tree", cwd=self.repo).stdout.strip()
        run("git", "add", "-A", cwd=self.repo)
        previous_tree = run("git", "write-tree", cwd=self.repo).stdout.strip()
        run("git", "reset", "-q", cwd=self.repo)
        old_data = {
            "kind": "implementation-review", "directory": str(self.repo), "repo": str(self.repo),
            "head": head, "staged": index_tree, "working": previous_tree, "live": True,
            "source": str(self.repo), "followup_depth": 0,
        }
        (old / "review.json").write_text(json.dumps(old_data), encoding="utf-8")
        (old / "prompt.md").write_text("old fixed input\n", encoding="utf-8")
        attempt = old / "review-legacy"
        attempt.mkdir()
        (attempt / "status.json").write_text(json.dumps({"terra": True}), encoding="utf-8")
        (attempt / "terra.md").write_text("previous Terra result\n", encoding="utf-8")

        (self.repo / "src/sample.py").write_text("value = 3\n", encoding="utf-8")
        next_request = self.base / "followup.md"
        next_request.write_text("修正内容を確認する。\n", encoding="utf-8")

        result = run(PYTHON, "-I", "-S", "-B", self.runner, "prepare", "implementation-review",
                     next_request, "--cd", self.repo, "--followup", old, cwd=self.repo, env=self.env)
        followup = Path(result.stdout.strip().splitlines()[-1])
        data = json.loads((followup / "review.json").read_text(encoding="utf-8"))
        self.assertEqual(data["reviewers"], ["terra"])
        prompt = (followup / "prompt.md").read_text(encoding="utf-8")
        self.assertIn("previous/prompt.md", prompt)
        self.assertIn("previous/reviews/review-legacy/terra.md", prompt)
        self.assertIn("previous Terra result", prompt)
        self.assertIn("value = 3", prompt)

    def test_non_codex_reviewers_also_require_root_effort_and_persist_results(self):
        self.env["FAKE_REVIEWERS"] = json.dumps({"implementation-review": ["fable", "carbon"]})
        run_dir = self.prepare()
        without_effort = dict(self.env, FAKE_EFFORT="")
        rejected = self.review(run_dir, env=without_effort, check=False)
        self.assertEqual(rejected.returncode, 1)
        self.assertIn("--effort", rejected.stderr)

        completed = self.review(run_dir, "--effort", "Extra", env=without_effort)
        self.assertIn("[effort=xhigh→high]", completed.stdout)
        for name in ("fable", "carbon"):
            capture = json.loads((run_dir / name / "invoke-0.json").read_text(encoding="utf-8"))
            self.assertEqual(capture["effort"], "xhigh")
        recorded = json.loads((run_dir / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(recorded["requested_effort"], "xhigh")
        by_name = {row["reviewer"]: row for row in recorded["results"]}
        self.assertEqual(by_name["carbon"]["effective_effort"], "high")
        self.assertEqual(by_name["fable"]["effective_effort"], "xhigh")


if __name__ == "__main__":
    unittest.main()
