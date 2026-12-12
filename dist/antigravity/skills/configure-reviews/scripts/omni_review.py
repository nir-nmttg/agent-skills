#!/usr/bin/env python3
"""レビューの担当を起動元の製品ごとに保存・自動設定・疎通確認する。"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from review_config import (
    PHASES,
    candidates,
    read_config,
    reset,
    save,
    saved_reviewers,
)
import review_providers
from safe_env import PRODUCTS, resolve_product, resolve_skills_root


def auto_configure(product: str) -> dict:
    if product not in PRODUCTS:
        raise ValueError("未対応の製品です")
    default, *externals = candidates(product)

    try:
        outcomes = review_providers.probe_login_states(externals, product)
    except Exception as error:
        outcomes = {name: ("indeterminate", str(error)) for name in externals}

    existing = saved_reviewers(product)
    selected = {phase: [default] for phase in PHASES}
    for name in externals:
        state, reason = outcomes[name]
        if state == "logged_in":
            phases = PHASES
        elif state == "indeterminate":
            phases = tuple(phase for phase in PHASES if name in existing[phase])
            action = "確認できないため既存設定を維持しました" if phases else "確認できなかったため除外しました"
            print(
                f"注: {name} のログイン状態を{action}（{reason}）。再検出は configure-reviews の auto を実行してください。",
                file=sys.stderr,
            )
        else:
            continue
        for phase in phases:
            selected[phase].append(name)

    save(product, selected["plan"], selected["changes"])
    return read_config(product)


def _probe_prompt_text(product: str = "") -> str:
    candidates_paths = [HERE.parent / "assets" / "probe.md"]
    try:
        root = resolve_skills_root(HERE)
    except ValueError:
        root = HERE.parent
    candidates_paths.append(root / "skills" / "configure-reviews" / "assets" / "probe.md")
    if product:
        candidates_paths.append(root / "dist" / product / "skills" / "configure-reviews" / "assets" / "probe.md")
    for prod in PRODUCTS:
        if prod != product:
            candidates_paths.append(root / "dist" / prod / "skills" / "configure-reviews" / "assets" / "probe.md")
    for candidate in candidates_paths:
        if candidate.is_file() and not candidate.is_symlink():
            return candidate.read_text(encoding="utf-8")
    raise ValueError("probe.md が見つかりません")


def probe_reviewers(product: str, raw_effort: str | None, root_model: str | None = None) -> None:
    effort = review_providers.resolve_requested_effort(product, raw_effort)
    if not effort:
        raise ValueError("現在の Root の推論レベルを --effort で指定してください")
    names = candidates(product)
    prompt = _probe_prompt_text(product)
    providers = {review_providers.reviewer_model(name, product)[0] for name in names}
    cli_providers = sorted(providers & {"claude", "codex"})
    agy_command = review_providers.resolve_agy() if "agy" in providers else None

    with TemporaryDirectory(prefix="omni-review-probe-") as directory:
        run = Path(directory)
        with ThreadPoolExecutor(max_workers=len(cli_providers) + 1) as setup_pool:
            login_futures = {
                provider: setup_pool.submit(review_providers.cli_login_state, provider)
                for provider in cli_providers
            }
            agy_future = setup_pool.submit(
                review_providers.get_agy_availability_with_meta,
                agy_command,
                names,
                run,
                product,
                force_refresh=True,
            )
            login_states = {
                provider: login_futures[provider].result()
                for provider in cli_providers
            }
            available, agy_error, _ = agy_future.result()

        def check(name: str) -> dict:
            planned = review_providers.plan_reviewer_target(name, product, effort, root_model=root_model)
            provider = planned.provider
            base = review_providers.planned_row_fields(name, planned, effort)
            if provider == "agent":
                return {
                    **base,
                    "status": "needs_agent",
                    "effective_effort": planned.target.effort,
                }
            if provider in ("claude", "codex"):
                state, _ = login_states[provider]
                if state == "not_installed":
                    return {
                        **base,
                        "status": "unavailable",
                        "error_kind": "not_installed",
                        "reason": f"{provider} CLI が見つかりません",
                    }
                if state == "needs_login":
                    login_cmd = review_providers.LOGIN_COMMANDS[provider]
                    return {
                        **base,
                        "status": "needs_login",
                        "error_kind": "needs_login",
                        "login_command": login_cmd,
                        "reason": f"{provider} CLI が未ログインです。`{login_cmd}` でログインしてください",
                    }
            elif provider == "agy":
                if not agy_command:
                    return {
                        **base,
                        "status": "unavailable",
                        "error_kind": "not_installed",
                        "reason": agy_error or "agy が PATH または ~/.local/bin/agy にありません",
                    }
                if agy_error:
                    return {
                        **base,
                        "status": "needs_login",
                        "error_kind": "needs_login",
                        "login_command": review_providers.LOGIN_COMMANDS["agy"],
                        "reason": f"{agy_error}。`agy` を起動してログインとネットワーク接続を確認してください",
                    }
            result = review_providers.invoke(
                name, prompt, effort, run, available, agy_error, product,
                root_model=root_model,
            )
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
                result["phases"] = list(PHASES)
                print(json.dumps(result, ensure_ascii=False), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("show", "auto", "probe", "save", "reset"):
        command = sub.add_parser(action)
        command.add_argument("--product", choices=PRODUCTS, help="対象製品（CLI 経由時は省略可）")
        if action == "probe":
            command.add_argument("--effort", help="現在の Root の推論レベル")
            command.add_argument("--root-model", help="現在の Root モデル名（Antigravity で指定。省略時は 4 段階の Gemini 既定扱い）")
        if action == "save":
            command.add_argument("--plan", nargs="+", required=True, help="設計用の担当を指定する")
            command.add_argument("--changes", nargs="+", required=True, help="実装用の担当を指定する")
    args = parser.parse_args()
    product = resolve_product(args.product)

    if args.action == "probe":
        probe_reviewers(product, args.effort, root_model=args.root_model)
        return
    if args.action == "reset":
        reset(product)
    elif args.action == "save":
        save(product, args.plan, args.changes)
    elif args.action == "auto":
        print(json.dumps(auto_configure(product), ensure_ascii=False))
        return
    print(json.dumps(read_config(product), ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        print(f"設定エラー: {error}", file=sys.stderr)
        sys.exit(2)
