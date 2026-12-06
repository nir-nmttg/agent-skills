#!/usr/bin/env python3
"""レビューの担当を起動元の製品ごとに保存・自動設定する。"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
import types


PRODUCTS = ("claude-code", "codex", "antigravity")
KINDS = {"review-plan": "plan", "review-changes": "diff", "review-architecture": "diff"}
DEFAULTS = {"claude-code": ("opus", "opus"), "codex": ("astra", "astra"), "antigravity": ("carbon", "carbon")}
TEAMS = {"plan": ("astra", "opus", "carbon"), "diff": ("astra", "opus", "carbon")}


def candidates(product, kind):
    phase = KINDS[kind]
    native = DEFAULTS[product][0 if phase == "plan" else 1]
    return list(dict.fromkeys((native, *TEAMS[phase])))


def config_path(product):
    if product not in PRODUCTS:
        raise ValueError("未対応の製品です")
    configured = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    root = configured if configured.is_absolute() else Path.home() / ".config"
    return root / "agent-skills" / "reviews" / (product + ".json")


def validate(product, config):
    if not isinstance(config, dict) or type(config.get("version")) is not int or config["version"] != 1:
        raise ValueError("未知の設定形式です")
    for phase, kind in (("plan", "review-plan"), ("diff", "review-changes")):
        team = config.get(phase)
        allowed = candidates(product, kind)
        if not isinstance(team, list) or not team or not all(isinstance(name, str) for name in team):
            raise ValueError(f"{phase} のレビュー担当が不正です（候補: {', '.join(allowed)}）")
        invalid = [name for name in team if name not in allowed]
        if invalid:
            raise ValueError(f"{phase} のレビュー担当が不正です（不正: {', '.join(invalid)} / 候補: {', '.join(allowed)}）")
        if len(team) != len(set(team)):
            raise ValueError(f"{phase} のレビュー担当が重複しています")
    return config


def read_config(product):
    path = config_path(product)
    try:
        return validate(product, json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        plan, diff = DEFAULTS[product]
        return {"version": 1, "plan": [plan], "diff": [diff]}
    except ValueError as error:
        raise ValueError(f"{path} を読み取れません。configure-reviews で再設定してください: {error}") from error


def reviewers(product, kind):
    return read_config(product)[KINDS[kind]]


def save(product, plan, diff):
    config = validate(product, {"version": 1, "plan": plan, "diff": diff})
    path = config_path(product)
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            json.dump(config, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _load_review_providers():
    path = Path(__file__).resolve().parent / "review_providers.py"
    if path.is_symlink() or not path.is_file():
        raise ValueError("review_providers.py が見つからないか通常ファイルではありません")
    try:
        source = path.read_text(encoding="utf-8")
        code = compile(source, str(path), "exec")
        module = types.ModuleType("_omni_review_providers")
        module.__file__ = str(path)
        exec(code, module.__dict__)
    except Exception as error:
        raise ValueError(f"review_providers.py の読み込みに失敗しました: {error}") from error
    return module


def _existing_phases(product):
    path = config_path(product)
    if not path.is_file():
        return {"plan": set(), "diff": set()}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"plan": set(), "diff": set()}
    if not isinstance(raw, dict) or type(raw.get("version")) is not int or raw["version"] != 1:
        return {"plan": set(), "diff": set()}
    result = {}
    for phase, kind in (("plan", "review-plan"), ("diff", "review-changes")):
        allowed = set(candidates(product, kind))
        team = raw.get(phase)
        if isinstance(team, list):
            result[phase] = {name for name in team if isinstance(name, str) and name in allowed}
        else:
            result[phase] = set()
    return result


def auto_configure(product):
    if product not in PRODUCTS:
        raise ValueError("未対応の製品です")
    providers = _load_review_providers()
    phase_specs = (
        ("plan", "review-plan", DEFAULTS[product][0]),
        ("diff", "review-changes", DEFAULTS[product][1]),
    )
    phase_candidates = {phase: candidates(product, kind) for phase, kind, _ in phase_specs}
    externals = list(dict.fromkeys(
        name
        for phase, _, native in phase_specs
        for name in phase_candidates[phase]
        if name != native
    ))

    outcomes = {}
    if externals:
        with ThreadPoolExecutor(max_workers=len(externals)) as pool:
            futures = {name: pool.submit(providers.probe_login_state, name, product) for name in externals}
            for name, future in futures.items():
                try:
                    outcomes[name] = future.result()
                except Exception as error:
                    outcomes[name] = ("indeterminate", str(error))

    existing = _existing_phases(product)

    selected = {}
    kept_indeterminate = set()
    dropped_indeterminate = set()
    for phase, _, native in phase_specs:
        team = []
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("show", "team", "candidates", "save", "reset", "auto"):
        command = sub.add_parser(action)
        command.add_argument("product", choices=PRODUCTS)
        if action in ("team", "candidates"):
            command.add_argument("kind", choices=KINDS)
        if action == "save":
            command.add_argument("--plan", nargs="+", required=True)
            command.add_argument("--diff", nargs="+", required=True)
    args = parser.parse_args()
    if args.action == "reset":
        config_path(args.product).unlink(missing_ok=True)
    if args.action == "save":
        save(args.product, args.plan, args.diff)
    if args.action == "auto":
        print(json.dumps(auto_configure(args.product), ensure_ascii=False))
        return
    if args.action == "team":
        print(*reviewers(args.product, args.kind))
    elif args.action == "candidates":
        print(*candidates(args.product, args.kind))
    else:
        print(json.dumps(read_config(args.product), ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        print(f"設定エラー: {error}", file=sys.stderr)
        sys.exit(2)
