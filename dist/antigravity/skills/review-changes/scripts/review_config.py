#!/usr/bin/env python3
"""レビュー担当設定の読み書きと検証（標準ライブラリのみ・Python 3.9 互換）。"""
from __future__ import annotations

import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from safe_env import PRODUCTS, write_json_atomic, xdg_dir

KINDS = {"review-plan": "plan", "review-changes": "changes"}
PHASE_KINDS = tuple((phase, kind) for kind, phase in KINDS.items())
_DEFAULT_REVIEWER = {
    "claude-code": "opus",
    "codex": "astra",
    "antigravity": "neon",
}
_COMMON_TEAM = ("astra", "opus", "neon")
DEFAULTS = {
    product: {phase: reviewer for phase, _ in PHASE_KINDS}
    for product, reviewer in _DEFAULT_REVIEWER.items()
}
TEAMS = {phase: _COMMON_TEAM for phase, _ in PHASE_KINDS}
_EXPECTED_CONFIG_KEYS = frozenset({"version", *(phase for phase, _ in PHASE_KINDS)})


def native_reviewer(product: str, phase: str) -> str:
    return DEFAULTS[product][phase]


def candidates(product: str, kind: str) -> list[str]:
    phase = KINDS[kind]
    return list(dict.fromkeys((native_reviewer(product, phase), *TEAMS[phase])))


def config_path(product: str) -> Path:
    if product not in PRODUCTS:
        raise ValueError("未対応の製品です")
    return xdg_dir("XDG_CONFIG_HOME", ".config") / "agent-skills" / "reviews" / (product + ".json")


def validate(product: str, config: object) -> dict:
    checked = _check_format(config)
    for _, kind in PHASE_KINDS:
        _validate_phase(product, kind, checked)
    return checked


def read_config(product: str) -> dict:
    path, raw = _load_raw_config(product)
    if raw is None:
        return {"version": 1, **{phase: [DEFAULTS[product][phase]] for phase, _ in PHASE_KINDS}}
    try:
        return validate(product, raw)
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
        f"{path} を読み取れません。scripts/link-skills.sh または configure-reviews で再設定してください: {detail}"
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


def _validate_phase(product: str, kind: str, config: dict) -> list[str]:
    phase = KINDS[kind]
    team = config.get(phase)
    allowed = candidates(product, kind)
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


def load_saved_config(product: str) -> dict | None:
    """保存済み設定の形式検査のみを行って返す（未作成時は None）。"""
    _, raw = _load_raw_config(product)
    return raw


def _load_raw_config(product: str) -> tuple[Path, dict | None]:
    path = config_path(product)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return path, _check_format(raw)
    except FileNotFoundError:
        return path, None
    except ValueError as error:
        raise _config_error(path, error) from error
