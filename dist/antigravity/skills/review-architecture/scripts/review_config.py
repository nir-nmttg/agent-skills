#!/usr/bin/env python3
"""レビュー担当設定の読み書きと検証（標準ライブラリのみ・Python 3.9 互換）。"""
from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

PRODUCTS = ("claude-code", "codex", "antigravity")
KINDS = {"review-plan": "plan", "review-changes": "diff", "review-architecture": "diff"}
PHASE_KINDS = (("plan", "review-plan"), ("diff", "review-changes"))
DEFAULTS = {"claude-code": ("fable", "opus"), "codex": ("astra", "astra"), "antigravity": ("carbon", "carbon")}
TEAMS = {"plan": ("astra", "fable", "carbon"), "diff": ("astra", "opus", "carbon")}


def resolve_product(explicit: str | None) -> str:
    product = explicit or os.environ.get("AGENT_SKILLS_PRODUCT") or ""
    if product not in PRODUCTS:
        if not product:
            raise ValueError(f"製品を --product で指定してください（候補: {', '.join(PRODUCTS)}）")
        raise ValueError("未対応の製品です")
    return product


def native_reviewer(product: str, phase: str) -> str:
    return DEFAULTS[product][0 if phase == "plan" else 1]


def candidates(product: str, kind: str) -> list[str]:
    phase = KINDS[kind]
    return list(dict.fromkeys((native_reviewer(product, phase), *TEAMS[phase])))


def config_path(product: str) -> Path:
    if product not in PRODUCTS:
        raise ValueError("未対応の製品です")
    configured = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    root = configured if configured.is_absolute() else Path.home() / ".config"
    return root / "agent-skills" / "reviews" / (product + ".json")


def validate(product: str, config: object) -> dict:
    checked = _check_format(config)
    for _, kind in PHASE_KINDS:
        _validate_phase(product, kind, checked)
    return checked


def read_config(product: str) -> dict:
    path, raw = _load_raw_config(product)
    if raw is None:
        plan, diff = DEFAULTS[product]
        return {"version": 1, "plan": [plan], "diff": [diff]}
    try:
        for _, kind in PHASE_KINDS:
            _validate_phase(product, kind, raw)
        return raw
    except ValueError as error:
        raise _config_error(path, error) from error


def reviewers(product: str, kind: str) -> list[str]:
    phase = KINDS[kind]
    path, raw = _load_raw_config(product)
    if raw is None:
        return [native_reviewer(product, phase)]
    try:
        return _validate_phase(product, kind, raw)
    except ValueError as error:
        raise _config_error(path, error) from error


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


def _config_error(path: Path, detail: object) -> ValueError:
    return ValueError(
        f"{path} を読み取れません。scripts/link-skills.sh または configure-reviews で再設定してください: {detail}"
    )


def _check_format(config: object) -> dict:
    if not isinstance(config, dict) or type(config.get("version")) is not int or config["version"] != 1:
        raise ValueError("未知の設定形式です")
    return config


def _validate_phase(product: str, kind: str, config: dict) -> list[str]:
    phase = KINDS[kind]
    team = config.get(phase)
    allowed = candidates(product, kind)
    if not isinstance(team, list) or not team or not all(isinstance(name, str) for name in team):
        raise ValueError(f"{phase} のレビュー担当が不正です（候補: {', '.join(allowed)}）")
    invalid = [name for name in team if name not in allowed]
    if invalid:
        raise ValueError(f"{phase} のレビュー担当が不正です（不正: {', '.join(invalid)} / 候補: {', '.join(allowed)}）")
    if len(team) != len(set(team)):
        raise ValueError(f"{phase} のレビュー担当が重複しています")
    return list(team)


def _load_raw_config(product: str) -> tuple[Path, dict | None]:
    path = config_path(product)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return path, _check_format(raw)
    except FileNotFoundError:
        return path, None
    except ValueError as error:
        raise _config_error(path, error) from error
