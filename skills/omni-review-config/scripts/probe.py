#!/usr/bin/env python3
"""レビュー本番の経路へ、プロジェクト情報を含まない固定の確認文を渡す。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from omni_review import PRODUCTS, candidates
from review_providers import EFFORTS, active_effort, get_agy_availability, invoke, resolve_agy, reviewer_model


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("product", choices=PRODUCTS)
    parser.add_argument("--effort", choices=EFFORTS)
    args = parser.parse_args()
    if args.product == "codex":
        args.effort = active_effort() or args.effort
    phases = {"plan": candidates(args.product, "plan-review"),
              "diff": candidates(args.product, "implementation-review")}
    names = list(dict.fromkeys(phases["plan"] + phases["diff"]))
    prompt = (Path(__file__).resolve().parents[1] / "assets/probe.md").read_text(encoding="utf-8")
    with TemporaryDirectory(prefix="omni-review-probe-") as directory:
        run = Path(directory)
        available, error = get_agy_availability(resolve_agy(), names, run, args.product)

        def check(name):
            provider, model = reviewer_model(name, args.product)
            if provider == "agent":
                return {"reviewer": name, "model": model, "provider": provider, "status": "needs_agent"}
            result = invoke(name, prompt, args.effort, run, available, error, args.product)
            if result["status"] == "completed" and (run / name / "answer.md").read_text(encoding="utf-8").strip() != "OMNI_REVIEW_OK":
                result.update(status="failed", reason="確認文への応答が一致しません")
            return result

        with ThreadPoolExecutor(max_workers=len(names)) as pool:
            for result in pool.map(check, names):
                result["phases"] = [phase for phase, group in phases.items() if result["reviewer"] in group]
                print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
