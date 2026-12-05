"""Codex の担当設定、固定入力、従来の実行記録との互換性を確認する。"""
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


CODEX_STUB = r'''#!/usr/bin/env python3
import json, os, pathlib, sys
args = sys.argv[1:]
answer = pathlib.Path(args[args.index("--output-last-message") + 1])
capture = {"args":args,"cwd":os.getcwd(),"prompt":sys.stdin.read()}
base = pathlib.Path(os.environ["CAPTURE_DIR"])
target = base / ("codex-%d.json" % len(list(base.glob("codex-*.json"))))
target.write_text(json.dumps(capture), encoding="utf-8")
answer.write_text("native codex review", encoding="utf-8")
print(json.dumps({"type":"turn.completed","model":args[args.index("--model") + 1]}))
'''


def run(*args, cwd=None, env=None, check=True):
    result = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, errors="replace")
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

        self.fake_bin = self.base / "fake-bin"
        self.fake_bin.mkdir()
        codex = self.fake_bin / "codex"
        codex.write_text(CODEX_STUB, encoding="utf-8")
        codex.chmod(0o755)
        self.capture = self.base / "capture"
        self.capture.mkdir()
        self.env = os.environ.copy()
        self.env.update({
            "PATH": str(self.fake_bin) + os.pathsep + os.environ.get("PATH", ""),
            "FAKE_EFFORT": "high",
            "FAKE_REVIEWERS": "{}",
            "CAPTURE_DIR": str(self.capture),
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

    def test_saved_team_and_explicit_single_reviewer_share_input(self):
        self.env["FAKE_REVIEWERS"] = json.dumps({"implementation-review": ["astra", "terra"]})
        run_dir = self.prepare()
        record = json.loads((run_dir / "review.json").read_text(encoding="utf-8"))
        self.assertEqual(record["reviewers"], ["astra", "terra"])

        self.env["FAKE_REVIEWERS"] = json.dumps({"implementation-review": ["sol"]})
        failing = dict(self.env, FAKE_FAIL_REVIEWERS="terra")
        result = self.review(run_dir, env=failing, check=False)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        first_attempt = max(run_dir.glob("review-*/status.json"), key=lambda path: path.stat().st_mtime_ns).parent
        first_status = json.loads((first_attempt / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(first_status, {"astra": True, "terra": False})
        prompt = (run_dir / "prompt.md").read_text(encoding="utf-8")

        self.review(run_dir, "--only", "terra")
        retry_attempt = max(run_dir.glob("review-*/status.json"), key=lambda path: path.stat().st_mtime_ns).parent
        retry_status = json.loads((retry_attempt / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(retry_status, {"terra": True})
        self.assertEqual(len(list(run_dir.glob("review-*/astra/invoke-*.json"))), 1)
        self.assertEqual(len(list(run_dir.glob("review-*/terra/invoke-*.json"))), 2)
        self.assertEqual(
            json.loads((retry_attempt / "terra/invoke-0.json").read_text(encoding="utf-8"))["prompt"], prompt,
        )

        (self.repo / "src/sample.py").write_text("value = 3\n", encoding="utf-8")
        followup_request = self.base / "followup.md"
        followup_request.write_text("修正箇所を確認する。\n", encoding="utf-8")
        followup = run(PYTHON, "-I", "-S", "-B", self.runner, "prepare", "implementation-review",
                       followup_request, "--cd", self.repo, "--followup", run_dir,
                       cwd=self.repo, env=self.env)
        followup_dir = Path(followup.stdout.strip().splitlines()[-1])
        followup_data = json.loads((followup_dir / "review.json").read_text(encoding="utf-8"))
        self.assertEqual(followup_data["reviewers"], ["terra"])

    def test_saved_defaults_are_astra_for_plan_and_sol_for_diff(self):
        self.env["FAKE_REVIEWERS"] = "{}"
        plan = run(PYTHON, "-I", "-S", "-B", self.runner, "prepare", "plan-review", self.request,
                   "--cd", self.repo, cwd=self.repo, env=self.env)
        plan_dir = Path(plan.stdout.strip().splitlines()[-1])
        plan_record = json.loads((plan_dir / "review.json").read_text(encoding="utf-8"))
        self.assertEqual(plan_record["reviewers"], ["astra"])

        diff_dir = self.prepare()
        diff_record = json.loads((diff_dir / "review.json").read_text(encoding="utf-8"))
        self.assertEqual(diff_record["reviewers"], ["sol"])

    def test_only_terra_preserves_native_access(self):
        self.env["FAKE_REVIEWERS"] = json.dumps({"implementation-review": ["sol"]})
        run_dir = self.prepare()
        self.review(run_dir, "--only", "terra")

        attempt = max(run_dir.glob("review-*/status.json"), key=lambda path: path.stat().st_mtime_ns).parent
        status = json.loads((attempt / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(status, {"terra": True})
        self.assertEqual(json.loads((run_dir / "review.json").read_text(encoding="utf-8"))["reviewers"], ["sol"])
        captures = list(self.capture.glob("codex-*.json"))
        self.assertEqual(len(captures), 1)
        capture = json.loads(captures[0].read_text(encoding="utf-8"))
        self.assertEqual(capture["cwd"], str(self.repo))
        self.assertIn("--model", capture["args"])
        self.assertIn("gpt-6.1-terra", capture["args"])
        self.assertIn(str(self.repo), capture["prompt"])
        self.assertIn('"source/src/sample.py": "value = 2\\n"', (run_dir / "prompt.md").read_text(encoding="utf-8"))

    def test_explicit_workflow_team_is_not_shrunk_by_only(self):
        run_dir = self.prepare("--team", "sol", "--team", "astra")
        record = json.loads((run_dir / "review.json").read_text(encoding="utf-8"))
        self.assertEqual(record["reviewers"], ["sol", "astra"])
        self.assertTrue(record["workflow_fixed"])

        self.review(run_dir, "--only", "sol")
        first_attempt = max(run_dir.glob("review-*/status.json"), key=lambda path: path.stat().st_mtime_ns).parent
        self.assertEqual(json.loads((first_attempt / "status.json").read_text(encoding="utf-8")), {"sol": True})
        self.assertEqual(json.loads((run_dir / "review.json").read_text(encoding="utf-8"))["reviewers"], ["sol", "astra"])

        rejected = self.review(run_dir, "--only", "terra", check=False)
        self.assertEqual(rejected.returncode, 1)
        self.assertIn("担当一覧", rejected.stderr)
        self.review(run_dir, "--only", "astra")
        self.assertEqual(len(list(run_dir.glob("review-*/status.json"))), 2)
        self.assertEqual(json.loads((run_dir / "review.json").read_text(encoding="utf-8"))["reviewers"], ["sol", "astra"])
        self.assertEqual(len(list(self.capture.glob("codex-*.json"))), 2)

    def test_followup_includes_previous_request_and_finding_once(self):
        def prepare_plan(text, previous=None):
            self.request.write_text(text, encoding="utf-8")
            args = ["--followup", previous] if previous else []
            result = run(PYTHON, "-I", "-S", "-B", self.runner, "prepare", "plan-review",
                         self.request, "--cd", self.repo, *args, cwd=self.repo, env=self.env)
            return Path(result.stdout.strip())

        initial = prepare_plan("initial design")
        self.review(initial)
        first = prepare_plan("first correction", initial)
        self.review(first)
        second = prepare_plan("second correction", first)
        prompt = (second / "prompt.md").read_text()
        self.assertIn("first correction", prompt)
        self.assertIn("second correction", prompt)
        self.assertIn("native codex review", prompt)
        self.assertNotIn("previous/prompt.md", prompt)
        self.assertEqual(prompt.count("<review-material-json>"), 1)

    def test_diff_followup_keeps_previous_change_and_uses_available_answer(self):
        first = self.prepare()
        self.review(first)
        previous_patch = (first / "diff.patch").read_text()
        saved = next(first.glob("review-*/sol.md"))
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
        self.review(old, "--only", "terra")
        latest = max(old.glob("review-*/status.json"), key=lambda path: path.stat().st_mtime_ns)
        self.assertEqual(json.loads(latest.read_text(encoding="utf-8")), {"terra": True})
        self.assertEqual(len(list(self.capture.glob("codex-*.json"))), 1)
        self.assertNotIn("reviewers", json.loads((old / "review.json").read_text(encoding="utf-8")))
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
        self.assertIn(f"previous/reviews/{latest.parent.name}/terra.md", prompt)
        self.assertNotIn("previous Terra result", prompt)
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
        attempt = max(run_dir.glob("review-*/status.json"), key=lambda path: path.stat().st_mtime_ns).parent
        for name in ("fable", "carbon"):
            capture = json.loads((attempt / name / "invoke-0.json").read_text(encoding="utf-8"))
            self.assertEqual(capture["effort"], "xhigh")
        recorded = json.loads((attempt / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(recorded["requested_effort"], "xhigh")
        by_name = {row["reviewer"]: row for row in recorded["results"]}
        self.assertEqual(by_name["carbon"]["effective_effort"], "high")
        self.assertEqual(by_name["fable"]["effective_effort"], "xhigh")


if __name__ == "__main__":
    unittest.main()
