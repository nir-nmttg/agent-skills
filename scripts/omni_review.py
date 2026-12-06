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
    PHASE_KINDS,
    PRODUCTS,
    candidates,
    config_path,
    native_reviewer,
    read_config,
    reset,
    resolve_product,
    save,
)
import review_providers


def auto_configure(product: str) -> dict:
    if product not in PRODUCTS:
        raise ValueError("未対応の製品です")
    phase_specs = tuple(
        (phase, kind, native_reviewer(product, phase))
        for phase, kind in PHASE_KINDS
    )
    phase_candidates = {phase: candidates(product, kind) for phase, kind, _ in phase_specs}
    externals = list(dict.fromkeys(
        name
        for phase, _, native in phase_specs
        for name in phase_candidates[phase]
        if name != native
    ))

    outcomes: dict[str, tuple[str, str]] = {}
    if externals:
        try:
            outcomes = review_providers.probe_login_states(externals, product)
        except Exception as error:
            outcomes = {name: ("indeterminate", str(error)) for name in externals}

    existing = _existing_phases(product)

    selected: dict[str, list[str]] = {}
    kept_indeterminate: set[str] = set()
    dropped_indeterminate: set[str] = set()
    for phase, _, native in phase_specs:
        team: list[str] = []
        for name in phase_candidates[phase]:
            if name == native:
                team.append(name)
                continue
            state, _ = outcomes[name]
            if state == "logged_in":
                team.append(name)
            elif state == "indeterminate":
                if name in existing[phase]:
                    team.append(name)
                    kept_indeterminate.add(name)
                else:
                    dropped_indeterminate.add(name)
        selected[phase] = team

    for name in externals:
        state, reason = outcomes[name]
        if state != "indeterminate":
            continue
        if name in kept_indeterminate and name in dropped_indeterminate:
            print(
                f"注: {name} のログイン状態を確認できないため既存フェーズの設定のみ維持しました（{reason}）。再検出は configure-reviews の auto を実行してください。",
                file=sys.stderr,
            )
        elif name in kept_indeterminate:
            print(
                f"注: {name} のログイン状態を確認できないため既存設定を維持しました（{reason}）。再検出は configure-reviews の auto を実行してください。",
                file=sys.stderr,
            )
        else:
            print(
                f"注: {name} のログイン状態を確認できなかったため除外しました（{reason}）。再検出は configure-reviews の auto を実行してください。",
                file=sys.stderr,
            )

    save(product, selected["plan"], selected["diff"])
    return read_config(product)


def probe_reviewers(product: str, raw_effort: str | None, root_model: str | None = None) -> None:
    effort = review_providers.resolve_requested_effort(product, raw_effort)
    if not effort:
        raise ValueError("現在の Root の推論レベルを --effort で指定してください")
    phases = {phase: candidates(product, kind) for phase, kind in PHASE_KINDS}
    names = list(dict.fromkeys(phases["plan"] + phases["diff"]))
    prompt = _probe_prompt_text(product)
    routes = {name: review_providers.reviewer_model(name, product) for name in names}
    providers = {provider for provider, _ in routes.values()}
    login_states = {
        provider: review_providers.cli_login_state(provider)
        for provider in sorted(providers & {"claude", "codex"})
    }
    agy_command = review_providers.resolve_agy() if "agy" in providers else None

    with TemporaryDirectory(prefix="omni-review-probe-") as directory:
        run = Path(directory)
        available, agy_error = review_providers.get_agy_availability(agy_command, names, run, product)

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
                result["phases"] = [phase for phase, group in phases.items() if result["reviewer"] in group]
                print(json.dumps(result, ensure_ascii=False), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("show", "auto", "probe", "save", "reset"):
        command = sub.add_parser(action)
        command.add_argument("--product", choices=PRODUCTS, help="対象製品（CLI 経由時は省略可）")
        if action == "probe":
            command.add_argument("--effort", help="現在の Root の推論レベル")
            command.add_argument("--root-model", help="現在の Root モデル名（Antigravity で Gemini 以外が Root のときに指定）")
        if action == "save":
            command.add_argument("--team", nargs="+", help="設計用・差分用に共通で使える担当を一括指定する（Fable・Opus を含む場合は --plan / --diff を併用）")
            command.add_argument("--plan", nargs="+", help="設計用の担当を指定する（--diff と併用）")
            command.add_argument("--diff", nargs="+", help="差分用の担当を指定する（--plan と併用）")
    args = parser.parse_args()
    product = resolve_product(args.product)

    if args.action == "probe":
        probe_reviewers(product, args.effort, root_model=args.root_model)
        return
    if args.action == "reset":
        reset(product)
    elif args.action == "save":
        if args.team:
            if args.plan or args.diff:
                raise ValueError("--team は --plan / --diff と同時に指定できません")
            plan_allowed = set(candidates(product, "review-plan"))
            diff_allowed = set(candidates(product, "review-changes"))
            phase_only = [
                name for name in args.team
                if (name in plan_allowed) != (name in diff_allowed)
            ]
            if phase_only:
                names = ", ".join(dict.fromkeys(phase_only))
                raise ValueError(
                    f"{names} は設計用と差分用で担当が異なるため --team では一括指定できません。"
                    "--plan <設計担当...> --diff <差分担当...> で分けて指定してください"
                )
            plan, diff = args.team, args.team
        elif args.plan and args.diff:
            plan, diff = args.plan, args.diff
        else:
            raise ValueError("--team または --plan と --diff の両方を指定してください")
        save(product, plan, diff)
    elif args.action == "auto":
        print(json.dumps(auto_configure(product), ensure_ascii=False))
        return
    print(json.dumps(read_config(product), ensure_ascii=False))


def _existing_phases(product: str) -> dict[str, set[str]]:
    path = config_path(product)
    if not path.is_file():
        return {"plan": set(), "diff": set()}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"plan": set(), "diff": set()}
    if not isinstance(raw, dict) or type(raw.get("version")) is not int or raw["version"] != 1:
        return {"plan": set(), "diff": set()}
    result: dict[str, set[str]] = {}
    for phase, kind in PHASE_KINDS:
        allowed = candidates(product, kind)
        team = raw.get(phase)
        if not isinstance(team, list):
            result[phase] = set()
            continue
        kept = {name for name in team if isinstance(name, str) and name in allowed}
        existing_providers = {
            review_providers.reviewer_model(name, product)[0]
            for name in team
            if isinstance(name, str) and name in review_providers.REVIEWER_SPECS
        } - {"agent"}
        for name in allowed:
            if name not in kept and review_providers.reviewer_model(name, product)[0] in existing_providers:
                kept.add(name)
        result[phase] = kept
    return result


def _probe_prompt_text(product: str = "") -> str:
    root = HERE.parent
    candidates_paths = [
        root / "assets" / "probe.md",
        root / "skills" / "configure-reviews" / "assets" / "probe.md",
    ]
    if product:
        candidates_paths.append(root / "dist" / product / "skills" / "configure-reviews" / "assets" / "probe.md")
    for prod in PRODUCTS:
        if prod != product:
            candidates_paths.append(root / "dist" / prod / "skills" / "configure-reviews" / "assets" / "probe.md")
    for candidate in candidates_paths:
        if candidate.is_file() and not candidate.is_symlink():
            return candidate.read_text(encoding="utf-8")
    raise ValueError("probe.md が見つかりません")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        print(f"設定エラー: {error}", file=sys.stderr)
        sys.exit(2)
