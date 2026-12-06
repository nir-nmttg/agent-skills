#!/usr/bin/env python3
"""レビュー担当設定の読み書きと検証（標準ライブラリのみ・Python 3.9 互換）。"""
from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

PRODUCTS = ("claude-code", "codex", "antigravity")
KINDS = {"review-plan": "plan", "review-changes": "diff", "review-architecture": "diff"}
DEFAULTS = {"claude-code": ("opus", "opus"), "codex": ("astra", "astra"), "antigravity": ("carbon", "carbon")}
TEAMS = {"plan": ("astra", "opus", "carbon"), "diff": ("astra", "opus", "carbon")}


def resolve_product(explicit: str | None) -> str:
    product = explicit or os.environ.get("AGENT_SKILLS_PRODUCT") or ""
    if product not in PRODUCTS:
        if not product:
            raise ValueError(f"製品を --product で指定してください（候補: {', '.join(PRODUCTS)}）")
        raise ValueError("未対応の製品です")
    return product


def candidates(product: str, kind: str) -> list[str]:
    phase = KINDS[kind]
    native = DEFAULTS[product][0 if phase == "plan" else 1]
    return list(dict.fromkeys((native, *TEAMS[phase])))


def config_path(product: str) -> Path:
    if product not in PRODUCTS:
        raise ValueError("未対応の製品です")
    configured = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    root = configured if configured.is_absolute() else Path.home() / ".config"
    return root / "agent-skills" / "reviews" / (product + ".json")


def validate(product: str, config: object) -> dict:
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


def read_config(product: str) -> dict:
    path = config_path(product)
    try:
        return validate(product, json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        plan, diff = DEFAULTS[product]
        return {"version": 1, "plan": [plan], "diff": [diff]}
    except ValueError as error:
        raise ValueError(f"{path} を読み取れません。configure-reviews で再設定してください: {error}") from error


def reviewers(product: str, kind: str) -> list[str]:
    return read_config(product)[KINDS[kind]]


def save(product: str, plan: list[str], diff: list[str]) -> None:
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


def reset(product: str) -> bool:
    path = config_path(product)
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False
