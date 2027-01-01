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

KINDS = {"review-code-changes": "changes"}
PHASES = tuple(KINDS.values())
DEFAULT_REVIEWER = MappingProxyType({
    "claude-code": "opus",
    "codex": "astra",
    "antigravity": "neon",
    "opencode": None,
})
REVIEWERS = ("astra", "opus", "neon")
_ACCEPTED_KEYS = frozenset({"version", "changes", "plan"})


def candidates(product: str) -> list[str]:
    """製品の既定担当（存在する場合）を先頭にして、利用可能なレビュー担当を返す。"""
    default = DEFAULT_REVIEWER[product]
    if default is None:
        return list(REVIEWERS)
    return list(dict.fromkeys((default, *REVIEWERS)))


def config_path(product: str) -> Path:
    if product not in PRODUCTS:
        raise ValueError("未対応の製品です")
    return xdg_dir("XDG_CONFIG_HOME", ".config") / "agent-skills" / "reviews" / (product + ".json")


def validate(product: str, config: object) -> dict:
    checked = _check_format(config)
    _validate_changes(product, checked)
    return checked


def read_config(product: str, *, allow_unconfigured: bool = False) -> dict:
    path, raw = _load_raw_config(product)
    if raw is None:
        default = DEFAULT_REVIEWER[product]
        if default is None:
            if allow_unconfigured:
                return {"version": 1, "changes": []}
            raise ValueError(
                f"{product} のレビュー担当が未設定です。"
                f"外部 CLI（codex / claude / agy）へログイン後に `agent-skills configure-reviews --product {product} auto` "
                "（または `save --changes <担当...>`）を実行するか、単発実行では `--team <担当>` を指定してください"
            )
        return {"version": 1, "changes": [default]}
    try:
        _validate_changes(product, raw)
        return raw
    except ValueError as error:
        raise _config_error(path, error) from error


def reviewers(product: str, kind: str) -> list[str]:
    return read_config(product)[KINDS[kind]]


def saved_reviewers(product: str) -> set[str]:
    """ログインを判定できない場合に維持する、有効な担当名だけを返す。"""
    try:
        _, config = _load_raw_config(product)
    except (OSError, ValueError):
        return set()
    team = config and config["changes"]
    if not isinstance(team, list):
        return set()
    return {name for name in team if isinstance(name, str) and name in REVIEWERS}


def save(product: str, changes: list[str]) -> None:
    config = validate(product, {"version": 1, "changes": changes})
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
        or not config.keys() <= _ACCEPTED_KEYS
    ):
        raise ValueError("未知の設定形式です")
    # 旧設定の plan は読み飛ばし、次回の保存では changes だけを残す。
    return {"version": 1, "changes": config.get("changes")}


def _validate_changes(product: str, config: dict) -> None:
    team = config["changes"]
    allowed = candidates(product)
    if not isinstance(team, list) or not team or not all(isinstance(name, str) for name in team):
        raise ValueError(f"changes のレビュー担当が不正です（候補: {', '.join(allowed)}）")
    invalid = [name for name in team if name not in allowed]
    if invalid:
        raise ValueError(
            f"changes のレビュー担当が不正です（不正: {', '.join(invalid)} / 候補: {', '.join(allowed)}）"
        )
    if len(team) != len(set(team)):
        raise ValueError("changes のレビュー担当が重複しています")


def _load_raw_config(product: str) -> tuple[Path, dict | None]:
    path = config_path(product)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return path, _check_format(raw)
    except FileNotFoundError:
        return path, None
    except ValueError as error:
        raise _config_error(path, error) from error
