#!/usr/bin/env python3
"""レビュー本番の経路へ、プロジェクト情報を含まない固定の確認文を渡す。"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from omni_review import PRODUCTS, candidates
from review_providers import (
    EFFORTS,
    LOGIN_COMMANDS,
    active_effort,
    cli_login_state,
    get_agy_availability,
    invoke,
    normalize_effort,
    resolve_agy,
    reviewer_model,
)


def resolve_probe_effort(product: str, raw: str | None) -> str:
    cleaned = raw.strip().lower() if isinstance(raw, str) else ""
    if product == "codex":
        detected = active_effort()
        if detected:
            return detected
    if not cleaned or cleaned == "auto":
        if product == "claude-code":
            return "high"
        raise ValueError("現在の Root の推論レベルを --effort で指定してください")
    normalized = normalize_effort(cleaned)
    if not normalized:
        raise ValueError(f"推論レベル '{raw}' には対応していません（{' / '.join(EFFORTS)}）")
    return normalized


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("product", choices=PRODUCTS)
    parser.add_argument("--effort")
    args = parser.parse_args()
    try:
        effort = resolve_probe_effort(args.product, args.effort)
    except ValueError as error:
        print(f"設定エラー: {error}", file=sys.stderr)
        sys.exit(2)
    phases = {"plan": candidates(args.product, "plan-review"),
              "diff": candidates(args.product, "implementation-review")}
    names = list(dict.fromkeys(phases["plan"] + phases["diff"]))
    prompt = (Path(__file__).resolve().parents[1] / "assets/probe.md").read_text(encoding="utf-8")
    routes = {name: reviewer_model(name, args.product) for name in names}
    providers = {provider for provider, _ in routes.values()}
    login_states = {
        provider: cli_login_state(provider)
        for provider in sorted(providers & {"claude", "codex"})
    }
    agy_command = resolve_agy() if "agy" in providers else None

    with TemporaryDirectory(prefix="omni-review-probe-") as directory:
        run = Path(directory)
        available, agy_error = get_agy_availability(agy_command, names, run, args.product)

        def check(name):
            provider, model = routes[name]
            if provider == "agent":
                row = {"reviewer": name, "model": model, "provider": provider, "status": "needs_agent"}
                if effort:
                    row["requested_effort"] = effort
                return row
            if provider in ("claude", "codex"):
                state, _ = login_states[provider]
                if state == "not_installed":
                    return {
                        "reviewer": name, "provider": provider, "model": model,
                        "status": "unavailable", "error_kind": "not_installed",
                        "requested_effort": effort,
                        "reason": f"{provider} CLI が見つかりません",
                    }
                if state == "needs_login":
                    login_cmd = LOGIN_COMMANDS[provider]
                    return {
                        "reviewer": name, "provider": provider, "model": model,
                        "status": "needs_login", "error_kind": "needs_login",
                        "login_command": login_cmd,
                        "requested_effort": effort,
                        "reason": f"{provider} CLI が未ログインです。`{login_cmd}` でログインしてください",
                    }
            elif provider == "agy":
                if not agy_command:
                    return {
                        "reviewer": name, "provider": provider, "model": model,
                        "status": "unavailable", "error_kind": "not_installed",
                        "requested_effort": effort,
                        "reason": agy_error or "agy が PATH または ~/.local/bin/agy にありません",
                    }
                if agy_error:
                    return {
                        "reviewer": name, "provider": provider, "model": model,
                        "status": "needs_login", "error_kind": "needs_login",
                        "login_command": LOGIN_COMMANDS["agy"],
                        "requested_effort": effort,
                        "reason": f"{agy_error}。`agy` を起動してログインとネットワーク接続を確認してください",
                    }
            result = invoke(name, prompt, effort, run, available, agy_error, args.product)
            if result["status"] == "completed":
                if (run / name / "answer.md").read_text(encoding="utf-8").strip() != "OMNI_REVIEW_OK":
                    result.update(status="failed", error_kind="execution_error", reason="確認文への応答が一致しません")
            elif result["status"] == "unavailable":
                result.setdefault("error_kind", "model_unavailable")
            else:
                result.setdefault("error_kind", "execution_error")
            return result

        with ThreadPoolExecutor(max_workers=len(names)) as pool:
            for result in pool.map(check, names):
                result["phases"] = [phase for phase, group in phases.items() if result["reviewer"] in group]
                print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
