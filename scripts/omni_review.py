#!/usr/bin/env python3
"""レビューの担当を起動元の製品ごとに保存・自動設定・疎通確認する。"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from review_config import (
    DEFAULT_REVIEWER,
    PHASES,
    candidates,
    config_path,
    read_config,
    reset,
    save,
    saved_reviewers,
)
import review_providers
from safe_env import PRODUCTS, resolve_product, resolve_skills_root


def _default_and_externals(product: str) -> tuple[str | None, list[str]]:
    default = DEFAULT_REVIEWER[product]
    if default is None:
        return None, candidates(product)
    _, *externals = candidates(product)
    return default, externals


def _apply_auto_outcomes(product: str, outcomes: dict[str, tuple[str, str]]) -> dict:
    default, externals = _default_and_externals(product)
    existing = saved_reviewers(product)
    selected = [default] if default is not None else []
    for name in externals:
        state, reason = outcomes[name]
        if state == "logged_in":
            selected.append(name)
        elif state == "indeterminate":
            keep = name in existing
            action = "確認できないため既存設定を維持しました" if keep else "確認できなかったため除外しました"
            print(
                f"注: {name} のログイン状態を{action}（{reason}）。再検出は configure-reviews の auto を実行してください。",
                file=sys.stderr,
            )
            if keep:
                selected.append(name)

    if not selected:
        raise ValueError(
            "ログイン確認済みの外部レビュー担当が見つかりませんでした。"
            "外部 CLI（codex / claude / agy）にログインしてから configure-reviews の auto を実行してください"
        )
    save(product, selected)
    return read_config(product)


def _existing_config_state(product: str) -> tuple[bool, dict | None, str]:
    """既存設定ファイルの有無と読み込み結果を (exists, config, error) で返す。"""
    path = config_path(product)
    if not path.exists() and not path.is_symlink():
        return False, None, ""
    try:
        return True, read_config(product), ""
    except (OSError, ValueError) as error:
        return True, None, str(error)


def _unreadable_existing_config_message(err: str) -> str:
    return (
        f"既存の設定ファイルを読み込めないため上書きせず保持しました（{err}）。"
        "再生成する場合は configure-reviews の auto または reset を実行してください"
    )


def auto_configure(product: str, *, force_refresh: bool = False, if_missing: bool = False) -> dict:
    if product not in PRODUCTS:
        raise ValueError("未対応の製品です")
    if if_missing:
        exists, existing, err = _existing_config_state(product)
        if exists:
            if existing is not None:
                return existing
            raise ValueError(_unreadable_existing_config_message(err))
    _, externals = _default_and_externals(product)
    try:
        outcomes = review_providers.probe_login_states(externals, product, force_refresh=force_refresh)
    except Exception as error:
        outcomes = {name: ("indeterminate", str(error)) for name in externals}
    return _apply_auto_outcomes(product, outcomes)


def auto_configure_many(
    products: list[str], *, force_refresh: bool = False, if_missing: bool = False
) -> tuple[dict[str, dict], dict[str, str]]:
    ordered = list(dict.fromkeys(products))
    for product in ordered:
        if product not in PRODUCTS:
            raise ValueError(f"未対応の製品です: {product}")
    results: dict[str, dict] = {}
    errors: dict[str, str] = {}
    targets_to_configure: list[str] = []
    for product in ordered:
        if if_missing:
            exists, existing, err = _existing_config_state(product)
            if exists:
                if existing is not None:
                    results[product] = existing
                else:
                    msg = _unreadable_existing_config_message(err)
                    errors[product] = msg
                    print(f"警告: {product} の{msg}", file=sys.stderr)
                continue
        targets_to_configure.append(product)
    if not targets_to_configure:
        return results, errors
    all_externals: list[str] = []
    for product in targets_to_configure:
        _, externals = _default_and_externals(product)
        for name in externals:
            if name not in all_externals:
                all_externals.append(name)
    # 外部 CLI のログイン状態は製品横断で共通のため 1 回だけ並列照会する
    # （probe_login_states は provider 判定に product を使うため、各担当が外部扱いになる製品を割り当てる）
    outcomes: dict[str, tuple[str, str]] = {}
    if all_externals:
        probe_product = targets_to_configure[0]
        # すべての候補が外部プロバイダになるわけではないため、プロバイダ単位で照会する
        by_product: dict[str, list[str]] = {}
        for name in all_externals:
            ext_product = next(
                (p for p in PRODUCTS if review_providers.reviewer_model(name, p)[0] != "agent"),
                probe_product,
            )
            by_product.setdefault(ext_product, []).append(name)
        with ThreadPoolExecutor(max_workers=max(1, len(by_product))) as pool:
            futures = {
                ext_prod: pool.submit(
                    review_providers.probe_login_states, names, ext_prod, force_refresh=force_refresh
                )
                for ext_prod, names in by_product.items()
            }
            for ext_prod, future in futures.items():
                try:
                    outcomes.update(future.result())
                except Exception as error:
                    for name in by_product[ext_prod]:
                        outcomes[name] = ("indeterminate", str(error))
    for product in targets_to_configure:
        try:
            results[product] = _apply_auto_outcomes(product, outcomes)
        except (OSError, ValueError) as error:
            errors[product] = str(error)
            print(f"警告: {product} のレビュー担当を自動設定できませんでした（{error}）。", file=sys.stderr)
    return results, errors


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
        if action == "auto":
            command.add_argument("--products", nargs="+", choices=PRODUCTS, help="複数製品を一括自動設定する")
            command.add_argument("--refresh", action="store_true", help="キャッシュを使わず外部 CLI のモデル一覧を再取得する")
            command.add_argument("--if-missing", action="store_true", help="設定ファイルが未作成の製品のみ自動設定する")
        if action == "probe":
            command.add_argument("--effort", help="現在の Root の推論レベル")
            command.add_argument("--root-model", help="現在の Root モデル名（Antigravity で指定。省略時は 4 段階の Gemini 既定扱い）")
        if action == "save":
            command.add_argument(
                "--plan",
                nargs="+",
                help=argparse.SUPPRESS,
            )
            command.add_argument("--changes", nargs="+", required=True, help="実装レビューの担当を指定する")
    args = parser.parse_args()
    if args.action == "auto" and getattr(args, "products", None):
        if os.environ.get("AGENT_SKILLS_PRODUCT"):
            raise ValueError("--products は専用 CLI 経由では指定できません")
        if args.product:
            raise ValueError("--product と --products は同時に指定できません")
        results, errors = auto_configure_many(
            args.products,
            force_refresh=bool(getattr(args, "refresh", False)),
            if_missing=bool(getattr(args, "if_missing", False)),
        )
        print(json.dumps(results, ensure_ascii=False))
        if errors:
            sys.exit(1)
        return
    product = resolve_product(args.product)

    if args.action == "probe":
        probe_reviewers(product, args.effort, root_model=args.root_model)
        return
    if args.action == "reset":
        reset(product)
        if DEFAULT_REVIEWER[product] is None:
            print(
                f"注: {product} には単体既定のレビュー担当がありません。外部 CLI にログイン後に configure-reviews の auto または save を実行してください。",
                file=sys.stderr,
            )
        print(json.dumps(read_config(product, allow_unconfigured=True), ensure_ascii=False))
        return
    if args.action == "save":
        if args.plan:
            print("警告: --plan は廃止済みのため無視しました。", file=sys.stderr)
        save(product, args.changes)
        print(json.dumps(read_config(product), ensure_ascii=False))
        return
    if args.action == "auto":
        print(
            json.dumps(
                auto_configure(
                    product,
                    force_refresh=bool(getattr(args, "refresh", False)),
                    if_missing=bool(getattr(args, "if_missing", False)),
                ),
                ensure_ascii=False,
            )
        )
        return
    print(json.dumps(read_config(product, allow_unconfigured=True), ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        print(f"設定エラー: {error}", file=sys.stderr)
        sys.exit(2)
