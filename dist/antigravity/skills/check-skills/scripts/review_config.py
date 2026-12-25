#!/usr/bin/env python3
"""レビュー担当設定の読み書きと検証（標準ライブラリのみ・Python 3.9 互換）。"""
from __future__ import annotations

import json
from pathlib import Path
import sys
from types import MappingProxyType

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from safe_env import PRODUCTS, write_json_atomic, xdg_dir

KINDS = {"review-implementation-approach": "plan", "review-code-changes": "changes"}
PHASES = tuple(KINDS.values())
DEFAULT_REVIEWER = MappingProxyType({
    "claude-code": "opus",
    "codex": "astra",
    "antigravity": "neon",
})
REVIEWERS = ("astra", "opus", "neon")
_EXPECTED_CONFIG_KEYS = frozenset({"version", *PHASES})


def candidates(product: str) -> list[str]:
    """設計・実装共通の候補を、製品の既定担当を先頭にして返す。"""
    return list(dict.fromkeys((DEFAULT_REVIEWER[product], *REVIEWERS)))


def config_path(product: str) -> Path:
    if product not in PRODUCTS:
        raise ValueError("未対応の製品です")
    return xdg_dir("XDG_CONFIG_HOME", ".config") / "agent-skills" / "reviews" / (product + ".json")


def validate(product: str, config: object) -> dict:
    checked = _check_format(config)
    for phase in PHASES:
        _validate_phase(product, phase, checked)
    return checked


def read_config(product: str) -> dict:
    path, raw = _load_raw_config(product)
    if raw is None:
        return {"version": 1, **{phase: [DEFAULT_REVIEWER[product]] for phase in PHASES}}
    try:
        return validate(product, raw)
    except ValueError as error:
        raise _config_error(path, error) from error


def reviewers(product: str, kind: str) -> list[str]:
    phase = KINDS[kind]
    path, raw = _load_raw_config(product)
    if raw is None:
        return [DEFAULT_REVIEWER[product]]
    try:
        return _validate_phase(product, phase, raw)
    except ValueError as error:
        raise _config_error(path, error) from error


def saved_reviewers(product: str) -> dict[str, set[str]]:
    """判定不能時の維持対象として、保存内容から有効な担当名だけを返す。"""
    saved = {phase: set() for phase in PHASES}
    try:
        _, config = _load_raw_config(product)
    except (OSError, ValueError):
        return saved
    if config is None:
        return saved

    for phase in PHASES:
        team = config.get(phase)
        if isinstance(team, list):
            saved[phase] = {name for name in team if isinstance(name, str) and name in REVIEWERS}
    return saved


def save(product: str, plan: list[str], changes: list[str]) -> None:
    config = validate(product, {"version": 1, "plan": plan, "changes": changes})
    write_json_atomic(config_path(product), config, fsync=True)


def reset(product: str) -> bool:
    path = config_path(product)
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False


def _config_error(path: Path, detail: object) -> ValueError:
    return ValueError(
        f"{path} を読み取れません。configure-reviews の auto・save・reset で再設定してください: {detail}"
    )


def _check_format(config: object) -> dict:
    if (
        not isinstance(config, dict)
        or type(config.get("version")) is not int
        or config["version"] != 1
        or not set(config.keys()) <= _EXPECTED_CONFIG_KEYS
    ):
        raise ValueError("未知の設定形式です")
    return config


def _validate_phase(product: str, phase: str, config: dict) -> list[str]:
    team = config.get(phase)
    allowed = candidates(product)
    if not isinstance(team, list) or not team or not all(isinstance(name, str) for name in team):
        raise ValueError(f"{phase} のレビュー担当が不正です（候補: {', '.join(allowed)}）")
    invalid = [name for name in team if name not in allowed]
    if invalid:
        raise ValueError(
            f"{phase} のレビュー担当が不正です（不正: {', '.join(invalid)} / 候補: {', '.join(allowed)}）"
        )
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
