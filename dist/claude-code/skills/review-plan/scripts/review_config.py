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
DEFAULTS = {
    "claude-code": {"plan": "opus", "changes": "opus"},
    "codex": {"plan": "astra", "changes": "astra"},
    "antigravity": {"plan": "carbon", "changes": "neon"},
}
TEAMS = {
    "plan": ("astra", "opus", "carbon"),
    "changes": ("astra", "opus", "neon"),
}
UPPER_PLAN_MAP = {"opus": "fable"}
_LEGACY_PHASE_MIGRATE = {
    "plan": {"sol": "astra", "neon": "carbon", "fable": "opus"},
    "changes": {"sol": "astra"},
}
OPTIONAL_RUN_REVIEWERS = {"plan": ("fable", "neon"), "changes": ()}
EXCLUSIVE_GROUPS = (("neon", "carbon"), ("opus", "fable"))


def native_reviewer(product: str, phase: str) -> str:
    return DEFAULTS[product][phase]


def candidates(product: str, kind: str) -> list[str]:
    phase = KINDS[kind]
    return list(dict.fromkeys((native_reviewer(product, phase), *TEAMS[phase])))


def run_candidates(product: str, kind: str) -> list[str]:
    phase = KINDS[kind]
    return list(dict.fromkeys((*candidates(product, kind), *OPTIONAL_RUN_REVIEWERS[phase])))


def supports_upper_plan_override(kind: str) -> bool:
    return bool(OPTIONAL_RUN_REVIEWERS[KINDS[kind]])


def validate_exclusive(roster: list[str]) -> None:
    members = set(roster)
    for group in EXCLUSIVE_GROUPS:
        matched = [name for name in group if name in members]
        if len(matched) > 1:
            raise ValueError(
                f"{' と '.join(matched)} は同時に指定できません。"
                f"{matched[1]} を使う場合は {matched[0]} を {matched[1]} に置き換えて指定してください"
            )


def apply_upper_plan_override(roster: list[str]) -> list[str]:
    return list(dict.fromkeys(UPPER_PLAN_MAP.get(name, name) for name in roster))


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
        optional = set(OPTIONAL_RUN_REVIEWERS[phase])
        optional_hit = [name for name in invalid if name in optional]
        extra = ""
        if optional_hit:
            extra = (
                f"。{', '.join(optional_hit)} は恒常設定に保存できません"
                "（fable は Root が上位モデル時の review-plan で自動切替、単発指定は --team を使用）"
            )
        raise ValueError(
            f"{phase} のレビュー担当が不正です（不正: {', '.join(invalid)} / 候補: {', '.join(allowed)}）{extra}"
        )
    if len(team) != len(set(team)):
        raise ValueError(f"{phase} のレビュー担当が重複しています")
    return list(team)


def _normalize_legacy_config(raw: dict) -> dict:
    """旧3区分や旧既定の保存済み設定を読み取り時に現行2区分へ正規化する。"""
    normalized = {key: value for key, value in raw.items() if key != "architecture"}
    for phase, mapping in _LEGACY_PHASE_MIGRATE.items():
        team = normalized.get(phase)
        if (
            isinstance(team, list)
            and all(isinstance(name, str) for name in team)
            and any(name in mapping for name in team)
        ):
            mapped = [mapping.get(name, name) for name in team]
            if len(team) == len(set(team)):
                mapped = list(dict.fromkeys(mapped))
            normalized[phase] = mapped
    return normalized


def load_normalized_config(product: str) -> dict | None:
    """保存済み設定の形式検査と旧設定の正規化のみを行って返す（未作成時は None）。"""
    _, normalized = _load_raw_config(product)
    return normalized


def _load_raw_config(product: str) -> tuple[Path, dict | None]:
    path = config_path(product)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return path, _normalize_legacy_config(_check_format(raw))
    except FileNotFoundError:
        return path, None
    except ValueError as error:
        raise _config_error(path, error) from error
