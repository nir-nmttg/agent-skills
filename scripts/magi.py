#!/usr/bin/env python3
"""全製品共通の MAGI（standard: Astra・Neon・Opus / deep: Astra・Carbon・Fable）計画立案・相互批評・多数決エンジン。"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from git_state import read_worktree_file, skills_checkout, tracked_scope_files
from review_engine import (
    INLINE_EXTERNAL_MAX_BYTES,
    INLINE_MAX_BYTES,
    MAX_MATERIAL_FILE_BYTES,
    apply_native_answer_record,
    build_inlined_materials_block,
    can_send_all_inlined,
    cleanup_unprepared_run,
    cli_label,
    encode_materials,
    exceeds_native_inline_caps,
    execute_cli_workers,
    include_repo_instructions as _engine_include_repo_instructions,
    load_exec_file_inputs,
    load_references as _engine_load_references,
    lock_file as _engine_lock_file,
    normalize_reference_path,
    print_summary as _engine_print_summary,
    prompt_template as _engine_prompt_template,
    read_answer_input,
    read_stdin_utf8,
    read_text_file,
    read_verified_inline_prompt,
    render_prompt_notes,
    reset_if_forced,
    resolve_source_repo,
    select_worker_input,
    split_targets,
    valid_product,
    validate_native_record_flags,
    validate_slug,
    verify_materials,
    with_inlined_flags,
    write_materials,
)
from review_providers import (
    AGY_KNOWN_MODELS,
    AgyCatalog,
    EffortTarget,
    LOGIN_COMMANDS,
    ProviderPolicy,
    REVIEWER_EFFORT_TABLE,
    REVIEWER_SPECS,
    ReviewerSpec,
    check_prompt_limit,
    claude_effort_targets,
    codex_effort_targets,
    invoke,
    plan_reviewer_target,
    planned_row_fields,
    probe_login_states,
    resolve_requested_effort,
    reviewer_model,
)
from safe_env import (
    PRODUCTS,
    resolve_product,
    write_json_atomic,
    write_text_atomic,
)

PLANNING_KIND = "magi-planning"
VOTE_KIND = "magi-vote"
KINDS = (PLANNING_KIND, VOTE_KIND)
KIND_ALIASES = {"planning": PLANNING_KIND, "vote": VOTE_KIND}
KIND_CHOICES = ("planning", "vote", PLANNING_KIND, VOTE_KIND)

DEFAULT_PROFILE = "standard"
MAGI_PROFILES: dict[str, tuple[str, ...]] = {
    "standard": ("astra", "neon", "opus"),
    "deep": ("astra", "carbon", "fable"),
}
PROFILES = tuple(MAGI_PROFILES)

ABSENT_PROVIDERS = ("codex", "claude", "agy")

MAGI_SPECS: dict[str, ReviewerSpec] = {
    "astra": REVIEWER_SPECS["astra"],
    "neon": REVIEWER_SPECS["neon"],
    "opus": REVIEWER_SPECS["opus"],
    "carbon": ReviewerSpec(base_model="gemini-4-carbon", external_provider="agy"),
    "fable": ReviewerSpec(
        base_model="claude-fable-5-2",
        external_provider="claude",
        native_product="claude-code",
        native_agent="fable-planner",
    ),
    "sol": ReviewerSpec(
        base_model="gpt-6.2-sol",
        external_provider="codex",
        native_product="codex",
        native_agent="sol-planner",
    ),
}
_CARBON_KNOWN_MODELS: tuple[EffortTarget, ...] = tuple(
    EffortTarget(f"gemini-4-carbon-{effort}", effort) for effort in ("low", "medium", "high")
)
MAGI_AGY_KNOWN_MODELS: dict[str, tuple[EffortTarget, ...]] = {
    "neon": AGY_KNOWN_MODELS["neon"],
    "carbon": _CARBON_KNOWN_MODELS,
}
_CARBON_BY_EFFORT: dict[str, EffortTarget] = {
    item.effort: item for item in _CARBON_KNOWN_MODELS
}
MAGI_EFFORT_TABLE: dict[str, dict[str, EffortTarget]] = {
    "astra": REVIEWER_EFFORT_TABLE["astra"],
    "neon": REVIEWER_EFFORT_TABLE["neon"],
    "opus": REVIEWER_EFFORT_TABLE["opus"],
    "fable": claude_effort_targets("claude-fable-5-2"),
    "sol": codex_effort_targets("gpt-6.2-sol"),
    "carbon": {
        "T1": _CARBON_BY_EFFORT["low"],
        "T2": _CARBON_BY_EFFORT["low"],
        "T3": _CARBON_BY_EFFORT["medium"],
        "T4": _CARBON_BY_EFFORT["medium"],
        "T5": _CARBON_BY_EFFORT["high"],
        "T6": _CARBON_BY_EFFORT["high"],
    },
}
MAGI_PROVIDER_POLICY = ProviderPolicy(
    specs=MAGI_SPECS,
    effort_table=MAGI_EFFORT_TABLE,
    agy_known_models=MAGI_AGY_KNOWN_MODELS,
)

_LENS_SCIENTIST: dict[str, str] = {
    "persona": "MELCHIOR-1",
    "aspect": "科学者",
    "focus": "論理・仕様・データ構造・境界条件・段階的検証",
    "header": (
        "# あなたの役割: MELCHIOR-1（科学者）\n\n"
        "重点レンズ: **論理・仕様・データ構造・境界条件・段階的検証**\n"
        "仕様の曖昧さや暗黙の前提を言語化し、データ構造・状態遷移・境界条件・段階的な検証手順まで具体的に設計・検証してください。"
    ),
}
_LENS_MOTHER: dict[str, str] = {
    "persona": "BALTHASAR-2",
    "aspect": "母",
    "focus": "保護・既存設計との全体整合・権限/安全境界・障害復旧・長期保守性",
    "header": (
        "# あなたの役割: BALTHASAR-2（母）\n\n"
        "重点レンズ: **保護・既存設計との全体整合・権限/安全境界・障害復旧・長期保守性**\n"
        "既存設計・契約との整合、権限や安全境界、失敗時の復旧手順、将来の保守負債からシステムと利用者を保護する観点で深く検証してください。"
    ),
}
_LENS_WOMAN: dict[str, str] = {
    "persona": "CASPER-3",
    "aspect": "女",
    "focus": "本質・前提の問い直し・過剰設計を削る単純な別解・UX/運用上の死角",
    "header": (
        "# あなたの役割: CASPER-3（女）\n\n"
        "重点レンズ: **本質・前提の問い直し・過剰設計を削る単純な別解・UX/運用上の死角**\n"
        "依頼の本質と前提そのものを問い直し、過剰設計を削るより単純な別解や、実際の利用者・運用者が直面する死角を突き止めてください。"
    ),
}
_CORE_LENSES: tuple[dict[str, str], ...] = (_LENS_SCIENTIST, _LENS_MOTHER, _LENS_WOMAN)
MAGI_UNIT_LENSES: dict[str, dict[str, str]] = {
    "astra": _LENS_SCIENTIST,
    "neon": _LENS_MOTHER,
    "carbon": _LENS_MOTHER,
    "opus": _LENS_WOMAN,
    "fable": _LENS_WOMAN,
}

ARTIFACTS = skills_checkout() / "artifacts"
INITIAL_TEMPLATES = {
    PLANNING_KIND: {
        "problem.md": "# 課題・計画対象\n\n",
    },
    VOTE_KIND: {
        "problem.md": "# 課題・計画対象\n\n",
        "candidates.md": "# 候補案一覧\n\n## 候補案 A\n\n## 候補案 B\n\n",
    },
}

REQUIRED_INPUTS = {
    PLANNING_KIND: ("problem.md",),
    VOTE_KIND: ("problem.md", "candidates.md"),
}

_EXEC_INPUT_FIELDS = (
    ("problem", "problem.md"),
    ("candidates", "candidates.md"),
)

_ANONYMIZE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?<![A-Za-z0-9_-])(?:claude-(?:opus-5-6|fable-5-2)|gemini-4-(?:neon|carbon)(?:-(?:low|medium|high|xhigh|max|ultra))?|gpt-6(?:\.3-astra|(?:\.[12])?-sol))(?![A-Za-z0-9_-])",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<![A-Za-z0-9_-])(?:(?:astra|sol|neon|opus|carbon|fable)-(?:planner|reviewer)|prompt-(?:inline-)?(?:astra|sol|neon|opus|carbon|fable)\.md|Claude\s+(?:Opus(?:\s+5(?:\.6)?)?|Fable(?:\s+5(?:\.2)?)?)|Gemini(?:\s+4)?\s+(?:Neon|Carbon)|GPT(?:-6(?:\.[123])?)?[\s-]+(?:Astra|Sol))(?![A-Za-z0-9_-])",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<![A-Za-z0-9_-])(?:MELCHIOR(?:[-_ ]?1)?(?:\s*[（(][^（）()\n]{1,20}[）)])?|BALTHASAR(?:[-_ ]?2)?(?:\s*[（(][^（）()\n]{1,20}[）)])?|CASPER(?:[-_ ]?3)?(?:\s*[（(][^（）()\n]{1,20}[）)])?)(?![A-Za-z0-9_-])",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:メルキオール(?:[・\- ]?1)?|バルタザール(?:[・\- ]?2)?|カスパー(?:[・\- ]?3)?)(?:\s*[（(][^（）()\n]{1,20}[）)])?"
    ),
    re.compile(r"重点レンズ\s*[:：][^\n]*"),
    re.compile("|".join(re.escape(entry["focus"]) for entry in _CORE_LENSES)),
)


def valid_kind(kind: str) -> str:
    if not isinstance(kind, str) or kind not in KINDS:
        raise ValueError(f"対象外のスキルです: {kind}")
    return kind


def resolve_kind(kind: str) -> str:
    return valid_kind(KIND_ALIASES.get(kind, kind))


def valid_profile(profile: object) -> str:
    if not isinstance(profile, str) or profile not in MAGI_PROFILES:
        raise ValueError(f"対象外のプロファイルです: {profile}")
    return profile


def resolve_profile(profile: str | None, *, fallback: str = DEFAULT_PROFILE) -> str:
    if profile is None:
        return valid_profile(fallback)
    return valid_profile(profile)


def allowed_substitutes(profile: str, absent: str) -> tuple[str, ...]:
    valid_profile(profile)
    if absent not in ABSENT_PROVIDERS:
        raise ValueError(
            f"対象外の欠席プロバイダです: {absent}（{' / '.join(ABSENT_PROVIDERS)} または解除用の none）"
        )
    base = MAGI_PROFILES[profile]
    return tuple(
        unit
        for unit, spec in MAGI_SPECS.items()
        if unit not in base and spec.external_provider != absent
    )


def _format_substitute_choices(candidates: tuple[str, ...]) -> str:
    return " / ".join(
        f"{unit} ({MAGI_SPECS[unit].base_model}, {MAGI_SPECS[unit].external_provider})"
        for unit in candidates
    )


def resolve_roster(
    profile: str,
    absent: str | None = None,
    substitute: str | None = None,
) -> tuple[str, ...]:
    valid_profile(profile)
    base = MAGI_PROFILES[profile]
    if absent is None and substitute is None:
        return base
    if absent is None and substitute is not None:
        raise ValueError("--substitute は --absent と一緒に指定してください")
    assert absent is not None
    if absent not in ABSENT_PROVIDERS:
        raise ValueError(
            f"対象外の欠席プロバイダです: {absent}（{' / '.join(ABSENT_PROVIDERS)} または解除用の none）"
        )
    candidates = allowed_substitutes(profile, absent)
    choices_label = _format_substitute_choices(candidates)
    if substitute is None:
        raise ValueError(
            f"profile={profile} で {absent} を欠席させる場合は、代理出席モデルを --substitute で選択してください"
            f"（候補: {choices_label}）"
        )
    if substitute not in candidates:
        raise ValueError(
            f"profile={profile}, absent={absent} では --substitute {substitute} を指定できません"
            f"（候補: {choices_label}）"
        )
    return tuple(
        substitute if MAGI_SPECS[unit].external_provider == absent else unit
        for unit in base
    )


def _normalize_single_option(raw: object, flag: str) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, (list, tuple)):
        if not raw:
            return None
        if len(raw) > 1:
            raise ValueError(f"{flag} は 1 回だけ指定してください（指定値: {', '.join(str(v) for v in raw)}）")
        value = raw[0]
    else:
        value = raw
    if not isinstance(value, str):
        raise ValueError(f"{flag} の指定値が不正です: {value!r}")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{flag} に空文字は指定できません")
    return cleaned


def _resolve_absence_and_roster(
    resolved_profile: str,
    raw_absent: object,
    raw_substitute: object,
    *,
    prev_info: dict | None = None,
) -> tuple[str | None, str | None, tuple[str, ...]]:
    absent_arg = _normalize_single_option(raw_absent, "--absent")
    try:
        substitute_arg = _normalize_single_option(raw_substitute, "--substitute")
    except ValueError as error:
        if absent_arg in ABSENT_PROVIDERS:
            choices_label = _format_substitute_choices(allowed_substitutes(resolved_profile, absent_arg))
            raise ValueError(f"{error}（候補: {choices_label}）") from error
        raise

    if absent_arg == "none":
        if substitute_arg is not None:
            raise ValueError("--absent none と --substitute は同時に指定できません")
        return None, None, MAGI_PROFILES[resolved_profile]

    if absent_arg is None and substitute_arg is None:
        if prev_info is not None and ("absent" in prev_info or "substitute" in prev_info):
            prev_absent = prev_info.get("absent")
            prev_substitute = prev_info.get("substitute")
            if not isinstance(prev_absent, str) or not isinstance(prev_substitute, str):
                raise ValueError("引き継ぎ元の run.json の absent / substitute 設定が不正です")
            candidates = allowed_substitutes(resolved_profile, prev_absent)
            if prev_substitute not in candidates:
                choices_label = _format_substitute_choices(candidates)
                raise ValueError(
                    f"引き継ぎ元の代理モデル（absent={prev_absent}, substitute={prev_substitute}）は "
                    f"profile={resolved_profile} では使用できません。"
                    f"--absent {prev_absent} --substitute <候補> で再選択するか、"
                    f"--absent none で通常 3 社構成に戻してください（候補: {choices_label}）"
                )
            roster = resolve_roster(resolved_profile, prev_absent, prev_substitute)
            return prev_absent, prev_substitute, roster
        return None, None, MAGI_PROFILES[resolved_profile]

    roster = resolve_roster(resolved_profile, absent_arg, substitute_arg)
    return absent_arg, substitute_arg, roster


def _resolve_frozen_absence(info: dict) -> tuple[str | None, str | None]:
    has_absent = "absent" in info
    has_substitute = "substitute" in info
    if not has_absent and not has_substitute:
        return None, None
    if "profile" not in info:
        raise ValueError("旧形式の run.json（profile 未記録）には absent / substitute を指定できません")
    if not has_absent or not has_substitute:
        raise ValueError("run.json の absent と substitute は両方揃って記録されている必要があります")
    absent = info["absent"]
    substitute = info["substitute"]
    if not isinstance(absent, str) or not isinstance(substitute, str):
        raise ValueError("run.json の absent / substitute は文字列である必要があります")
    return absent, substitute


def run_path(path: str | Path, product: str | None = None, kind: str | None = None) -> tuple[Path, dict]:
    run = Path(path).resolve(strict=True)
    return run, _load_run_info(run, product=product, kind=kind)


def _load_run_info(run: Path, product: str | None = None, kind: str | None = None) -> dict:
    info_file = run / "run.json"
    if info_file.is_symlink() or not info_file.is_file():
        raise ValueError(f"実行フォルダではありません: {run}")
    info = json.loads(info_file.read_text(encoding="utf-8"))
    if not isinstance(info, dict):
        raise ValueError(f"run.json の形式が不正です: {run}")
    run_product = valid_product(info.get("product", ""))
    run_kind = valid_kind(info.get("kind", ""))
    if product and run_product != product:
        raise ValueError(f"製品が一致しません: {run_product}")
    if kind and run_kind != kind:
        raise ValueError(f"スキルが一致しません: {run_kind}")
    expected = (ARTIFACTS / run_kind / run_product).resolve()
    if run.parent != expected:
        raise ValueError(f"実行フォルダは artifacts/{run_kind}/{run_product}/ 内に置いてください")
    return info


def _validate_saved_status(
    saved: dict,
    profile: str,
    roster: tuple[str, ...],
    *,
    absent: str | None = None,
    substitute: str | None = None,
    label: str = "保存済み status.json",
) -> None:
    if saved.get("units") != list(roster):
        raise ValueError(f"{label} のユニット一覧が run.json と一致しません")
    if "profile" in saved:
        if saved["profile"] != profile:
            raise ValueError(f"{label} の profile が run.json と一致しません")
    elif profile != "deep" or absent is not None or substitute is not None:
        raise ValueError(f"{label} に profile がありません")
    if absent is None and substitute is None:
        if "absent" in saved or "substitute" in saved:
            raise ValueError(f"{label} の absent / substitute が run.json と一致しません")
    elif saved.get("absent") != absent or saved.get("substitute") != substitute:
        raise ValueError(f"{label} の absent / substitute が run.json と一致しません")


def frozen_profile(run: Path, info: dict) -> tuple[str, tuple[str, ...]]:
    units = info.get("units")
    absent, substitute = _resolve_frozen_absence(info)
    if "profile" in info:
        profile = valid_profile(info["profile"])
        expected_roster = resolve_roster(profile, absent, substitute)
        if units != list(expected_roster):
            raise ValueError(f"run.json のユニット一覧が profile={profile} の構成と一致しません")
    else:
        # 旧版（profile 未記録）の run.json は deep 固定だったため deep のみ互換推定する
        if units != list(MAGI_PROFILES["deep"]):
            raise ValueError("run.json のユニット一覧が MAGI 固定 3 体と一致しません")
        profile = "deep"
        expected_roster = MAGI_PROFILES["deep"]
    status_path = run / "status.json"
    if status_path.is_file() and not status_path.is_symlink():
        saved = json.loads(status_path.read_text(encoding="utf-8"))
        if not isinstance(saved, dict):
            raise ValueError("保存済み status.json の形式が不正です")
        _validate_saved_status(saved, profile, expected_roster, absent=absent, substitute=substitute)
    return profile, expected_roster


def load_frozen_inline_unit_prompts(
    run: Path, info: dict, roster: tuple[str, ...]
) -> tuple[dict[str, str], dict[str, str]]:
    """run.json に inline_prompt_sha256_by_unit がある場合に既知ユニット分の prompt-inline-<unit>.md を照合して返す。"""
    if "inline_prompt_sha256_by_unit" not in info or info["inline_prompt_sha256_by_unit"] is None:
        return {}, {}
    raw_map = info["inline_prompt_sha256_by_unit"]
    if not isinstance(raw_map, dict) or not raw_map or not set(raw_map) <= set(roster):
        raise ValueError("準備済みの入力が変更されています。new-run から作り直してください")
    prompts: dict[str, str] = {}
    hashes: dict[str, str] = {}
    for unit, expected in raw_map.items():
        prompts[unit] = read_verified_inline_prompt(run / f"prompt-inline-{unit}.md", expected)
        hashes[unit] = expected
    return prompts, hashes


def load_frozen_context(
    run: Path, info: dict, roster: tuple[str, ...]
) -> tuple[dict[str, str], str, dict[str, str], Path | None]:
    """固定済みの prompt-<unit>.md 3 件と materials/（存在時は prompt-inline-<unit>.md も）を読み込み SHA-256 を検証する。"""
    context_sha256 = info.get("context_sha256")
    prompt_hashes = info.get("prompt_sha256_by_unit")
    if not isinstance(context_sha256, str) or not context_sha256 or not isinstance(prompt_hashes, dict):
        raise ValueError("入力が prepare されていません。先に prepare を実行してください")
    unit_prompts: dict[str, str] = {}
    for unit in roster:
        expected_digest = prompt_hashes.get(unit)
        if not isinstance(expected_digest, str) or not expected_digest:
            raise ValueError(f"run.json の prompt_sha256_by_unit[{unit}] が不正です")
        prompt_text = read_text_file(run / f"prompt-{unit}.md", f"prompt-{unit}.md")
        actual_digest = hashlib.sha256(prompt_text.encode("utf-8")).hexdigest()
        if actual_digest != expected_digest:
            raise ValueError(f"準備済みの入力（prompt-{unit}.md）が変更されています。new-run から作り直してください")
        unit_prompts[unit] = prompt_text

    load_frozen_inline_unit_prompts(run, info, roster)

    expected_materials = info.get("materials")
    if expected_materials is None and "codebase" not in info:
        return unit_prompts, context_sha256, dict(prompt_hashes), None
    return unit_prompts, context_sha256, dict(prompt_hashes), verify_materials(run, expected_materials)


def prompt_template(kind: str, product: str = "") -> str:
    filename = "planning-prompt.md" if kind == PLANNING_KIND else "vote-prompt.md"
    return _engine_prompt_template(__file__, kind, filename, KINDS, product=product)


def lock_file(path: Path, *, blocking: bool) -> object:
    return _engine_lock_file(
        path,
        blocking=blocking,
        busy_message="同じ MAGI 実行を処理中です。終了後に再実行してください",
    )


def load_status_results(
    run: Path,
    context_sha256: str,
    profile: str,
    roster: tuple[str, ...],
    *,
    absent: str | None = None,
    substitute: str | None = None,
) -> dict[str, dict]:
    results = {unit: {"unit": unit, "reviewer": unit, "status": "pending"} for unit in roster}
    status_path = run / "status.json"
    if status_path.is_file():
        if status_path.is_symlink():
            raise ValueError("status.json にシンボリックリンクは使用できません")
        saved = json.loads(status_path.read_text(encoding="utf-8"))
        if not isinstance(saved, dict) or saved.get("context_sha256") != context_sha256:
            raise ValueError("保存済みの結果と入力（context_sha256）が一致しません")
        _validate_saved_status(
            saved,
            profile,
            roster,
            absent=absent,
            substitute=substitute,
            label="保存済みの結果",
        )
        for row in saved.get("results", []):
            if not isinstance(row, dict):
                continue
            unit = row.get("unit") or row.get("reviewer")
            if unit in results:
                results[unit] = {**row, "unit": unit, "reviewer": unit}
    return results


def build_report(
    info: dict, context_sha256: str, results: dict[str, dict], profile: str, roster: tuple[str, ...]
) -> dict:
    ordered = [results[unit] for unit in roster]
    overall = "completed" if all(row.get("status") == "completed" for row in ordered) else "incomplete"
    report = {
        "product": info.get("product"),
        "kind": info.get("kind"),
        "profile": profile,
        "scope": info.get("scope"),
        "units": list(roster),
        "context_sha256": context_sha256,
        "prompt_sha256_by_unit": info.get("prompt_sha256_by_unit", {}),
        "results": ordered,
        "status": overall,
    }
    if "absent" in info and "substitute" in info:
        report["absent"] = info["absent"]
        report["substitute"] = info["substitute"]
    for metric_key in ("prepare_seconds", "inline_mode", "all_inlined"):
        if metric_key in info:
            report[metric_key] = info[metric_key]
    return report


def update_status(
    run: Path,
    info: dict,
    context_sha256: str,
    updates: dict[str, dict],
    profile: str,
    roster: tuple[str, ...],
) -> tuple[dict[str, dict], dict]:
    with lock_file(run / "status.lock", blocking=True):
        results = load_status_results(
            run,
            context_sha256,
            profile,
            roster,
            absent=info.get("absent"),
            substitute=info.get("substitute"),
        )
        results.update(updates)
        report = build_report(info, context_sha256, results, profile, roster)
        write_json_atomic(run / "status.json", report)
        return results, report


def print_summary(report: dict, status_path: Path) -> None:
    _engine_print_summary(report, status_path, hash_key="context_sha256")


def _anonymize_candidate_text(text: str) -> str:
    result = text
    for pattern in _ANONYMIZE_PATTERNS:
        result = pattern.sub("[匿名ユニット]", result)
    return result


def _validate_and_load_from_run(
    from_run: str | Path, product: str
) -> tuple[Path, dict, str, str, dict[str, str], str]:
    prev_run, prev_info = run_path(from_run, product=product, kind=PLANNING_KIND)
    prev_profile, prev_roster = frozen_profile(prev_run, prev_info)
    prev_context_sha256 = prev_info.get("context_sha256")
    if not isinstance(prev_context_sha256, str) or not prev_context_sha256:
        raise ValueError("引き継ぎ元の magi-planning が prepare されていません")
    status_path = prev_run / "status.json"
    if status_path.is_symlink() or not status_path.is_file():
        raise ValueError("引き継ぎ元の magi-planning に status.json がありません（3/3 完了後に引き継いでください）")
    saved = json.loads(status_path.read_text(encoding="utf-8"))
    if not isinstance(saved, dict):
        raise ValueError("引き継ぎ元の status.json が不正です")
    _validate_saved_status(
        saved,
        prev_profile,
        prev_roster,
        absent=prev_info.get("absent"),
        substitute=prev_info.get("substitute"),
        label="引き継ぎ元の status.json",
    )
    if saved.get("context_sha256") != prev_context_sha256:
        raise ValueError("引き継ぎ元の status.json の context_sha256 が run.json と一致しません")
    if saved.get("status") != "completed":
        raise ValueError("引き継ぎ元の magi-planning が未完了（3/3 completed 未達）のため引き継げません")
    by_unit: dict[str, dict] = {}
    for row in saved.get("results", []):
        if isinstance(row, dict):
            unit = row.get("unit") or row.get("reviewer")
            if unit in prev_roster:
                by_unit[unit] = row
    if set(by_unit) != set(prev_roster) or any(by_unit[u].get("status") != "completed" for u in prev_roster):
        raise ValueError("引き継ぎ元の magi-planning は 3 ユニットすべての完了が必要です")

    prev_materials_dir = verify_materials(
        prev_run,
        prev_info.get("materials"),
        invalid_message="引き継ぎ元の資材ハッシュ一覧が不正です",
    )

    answers: dict[str, str] = {}
    for unit in prev_roster:
        ans = read_text_file(prev_run / unit / "answer.md", f"{prev_run}/{unit}/answer.md")
        if not ans.strip():
            raise ValueError(f"引き継ぎ元の回答が空です: {unit}/answer.md")
        answers[unit] = ans
    prev_problem = read_text_file(prev_materials_dir / "problem.md", f"{prev_run}/materials/problem.md")
    if not prev_problem.strip():
        raise ValueError("引き継ぎ元の materials/problem.md が空です")

    ordered_units = sorted(
        prev_roster,
        key=lambda u: hashlib.sha256(f"{prev_context_sha256}:{u}".encode("utf-8")).hexdigest(),
    )
    labels = ("A", "B", "C")
    candidate_map = dict(zip(labels, ordered_units))
    sections = ["# 候補案一覧（匿名）"]
    for label, unit in candidate_map.items():
        anonymized = _anonymize_candidate_text(answers[unit]).strip()
        sections.append(f"## 候補案 {label}\n\n{anonymized}")
    candidates_md = "\n\n".join(sections) + "\n"
    return prev_run, prev_info, prev_profile, prev_problem, candidate_map, candidates_md


def _create_run_dir(
    product: str,
    kind: str,
    slug: str,
    *,
    profile: str | None = None,
    absent: object = None,
    substitute: object = None,
    from_run: str | None = None,
    root_model: str | None = None,
    loaded_inputs: dict[str, str] | None = None,
) -> tuple[Path, dict]:
    validate_slug(slug)
    if from_run is not None and kind != VOTE_KIND:
        raise ValueError("--from-run は magi-vote でのみ指定できます")
    if profile is not None:
        valid_profile(profile)

    prev_run: Path | None = None
    prev_info: dict | None = None
    prev_profile: str | None = None
    prev_problem: str | None = None
    candidate_map: dict[str, str] | None = None
    generated_candidates: str | None = None
    if from_run is not None:
        prev_run, prev_info, prev_profile, prev_problem, candidate_map, generated_candidates = (
            _validate_and_load_from_run(from_run, product)
        )

    resolved_profile = resolve_profile(profile, fallback=prev_profile or DEFAULT_PROFILE)
    resolved_absent, resolved_substitute, roster = _resolve_absence_and_roster(
        resolved_profile,
        absent,
        substitute,
        prev_info=prev_info,
    )

    parent = ARTIFACTS / kind / product
    parent.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    run = parent / f"{timestamp}-{slug}.{uuid.uuid4().hex[:8]}"
    run.mkdir()
    try:
        info: dict = {
            "product": product,
            "kind": kind,
            "profile": resolved_profile,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source": prev_info.get("source") if prev_info else None,
            "units": list(roster),
        }
        if resolved_absent is not None and resolved_substitute is not None:
            info["absent"] = resolved_absent
            info["substitute"] = resolved_substitute
        cleaned_root_model = root_model.strip() if isinstance(root_model, str) and root_model.strip() else None
        if cleaned_root_model is not None:
            info["root_model"] = cleaned_root_model
        if prev_run is not None and prev_info is not None and candidate_map is not None:
            prev_refs = [r for r in (prev_info.get("reference_paths") or []) if isinstance(r, str)]
            info["from_run"] = str(prev_run)
            if prev_info.get("codebase"):
                info["inherit_codebase"] = True
            info["from_profile"] = prev_profile
            info["from_context_sha256"] = prev_info["context_sha256"]
            info["inherited_reference_paths"] = prev_refs
            info["reference_paths"] = list(prev_refs)
            info["candidate_map"] = candidate_map
            info["generated_candidates_sha256"] = hashlib.sha256(
                (generated_candidates or "").encode("utf-8")
            ).hexdigest()
        write_json_atomic(run / "run.json", info)

        if prev_run is not None:
            problem_text = (
                loaded_inputs["problem.md"]
                if (loaded_inputs and "problem.md" in loaded_inputs)
                else prev_problem
            )
            (run / "problem.md").write_text(problem_text or "", encoding="utf-8")
            (run / "candidates.md").write_text(generated_candidates or "", encoding="utf-8")
        else:
            for name, template in INITIAL_TEMPLATES[kind].items():
                text = loaded_inputs[name] if (loaded_inputs and name in loaded_inputs) else template
                (run / name).write_text(text, encoding="utf-8")
            if loaded_inputs and "candidates.md" in loaded_inputs and "candidates.md" not in INITIAL_TEMPLATES[kind]:
                (run / "candidates.md").write_text(loaded_inputs["candidates.md"], encoding="utf-8")
    except BaseException:
        shutil.rmtree(run, ignore_errors=True)
        raise
    return run, info


def new_run(args: argparse.Namespace) -> None:
    product = resolve_product(args.product)
    kind = resolve_kind(args.kind)
    run, _ = _create_run_dir(
        product,
        kind,
        args.slug,
        profile=getattr(args, "profile", None),
        absent=getattr(args, "absent", None),
        substitute=getattr(args, "substitute", None),
        from_run=getattr(args, "from_run", None),
        root_model=getattr(args, "root_model", None),
    )
    print(run)


def load_references(repo: Path, values: list[str] | tuple[str, ...]) -> list[tuple[str, str]]:
    return _engine_load_references(repo, values, None, dedup=True)


def include_repo_instructions(repo: Path, paths: list[str]) -> dict[str, str]:
    return _engine_include_repo_instructions(repo, None, paths)


MAX_SCOPE_FILES = 5_000
MAX_SCOPE_BYTES = 50_000_000
# コピーした設定・指示が検索やモデルの動作を変えないよう、資料として別名で置く。
_PASSIVE_DOCS = {
    ".gitignore", ".ignore", ".rgignore", "claude.md", "claude.local.md", "gemini.md",
    "agents.md", "agents.override.md",
}
_PRIVATE_DIRS = {".ssh", ".aws", ".gnupg", ".kube", ".secrets"}
_PRIVATE_NAMES = {
    ".netrc", ".npmrc", ".pypirc", ".git-credentials", ".htpasswd", ".pgpass",
    "credentials", "secrets", "auth.json", "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa",
}
_PRIVATE_CONFIG = re.compile(r"(credential|secret|service[-_]?account).*\.(json|ya?ml|toml|ini|conf|properties)$")


def _private_path(relative: str) -> bool:
    path = Path(relative.lower())
    return (
        bool(_PRIVATE_DIRS.intersection(path.parts))
        or path.name in _PRIVATE_NAMES
        or any(part.startswith(".env") for part in path.parts)
        or path.parts[-2:] == (".docker", "config.json")
        or _PRIVATE_CONFIG.search(path.name) is not None
        or path.name.endswith((
            ".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".env", ".ppk",
            ".tfvars", ".tfvars.json", ".tfstate", ".tfstate.backup",
        ))
    )


def _scope_material_path(relative: str, *, explicit: bool) -> str:
    path = Path(relative.lower())
    if path.name in _PASSIVE_DOCS or ".claude" in path.parts:
        return f"codebase-docs/{relative}.txt"
    return f"reference/{relative}" if explicit else f"codebase/{relative}"


def _scope_source_path(key: str) -> str:
    prefix, _, name = key.partition("/")
    return name.removesuffix(".txt") if prefix == "codebase-docs" else name


def _scope_budget(count: int, size: int) -> None:
    if count > MAX_SCOPE_FILES or size > MAX_SCOPE_BYTES:
        raise ValueError(
            f"調査資料が上限（{MAX_SCOPE_FILES:,} 件・{MAX_SCOPE_BYTES:,} バイト）を超えました。"
            "--scope のディレクトリまたは --reference を絞ってください"
        )


def _scope_directories(repo: Path, values: list[str]) -> list[str]:
    scopes = []
    for value in values:
        path = Path(value)
        if (not value or path.is_absolute() or ".." in path.parts or ".git" in path.parts
                or not (repo / path).is_dir() or (repo / path).resolve() != repo / path):
            raise ValueError(f"--scope は checkout 内のリンクを含まない相対ディレクトリを指定してください: {value}")
        scopes.append(path.as_posix())
    return sorted(set(scopes))


def _collect_scope(repo: Path, is_git: bool, scopes: list[str]) -> tuple[dict[str, str], dict]:
    files: dict[str, str] = {}
    if not is_git:
        if scopes != ["."]:
            raise ValueError("Git 管理外では --scope . と --reference で参照ファイルを指定してください")
        return files, {"directories": [], "excluded": {}}

    names, excluded = tracked_scope_files(repo, scopes)
    size = 0
    for name in names:
        if _private_path(name):
            excluded["機密名"] += 1
            continue
        data = read_worktree_file(repo, name, MAX_MATERIAL_FILE_BYTES)
        if data is None:
            excluded["削除・未展開・通常ファイル以外"] += 1
            continue
        if len(data) > MAX_MATERIAL_FILE_BYTES:
            excluded["単体上限超過"] += 1
            continue
        if b"\0" in data:
            excluded["バイナリ"] += 1
            continue
        try:
            content = data.decode("utf-8")
        except UnicodeDecodeError:
            excluded["非 UTF-8"] += 1
            continue
        size += len(data)
        _scope_budget(len(files) + 1, size)
        files[_scope_material_path(name, explicit=False)] = content
    return files, {"directories": scopes, "excluded": dict(excluded)}


def _inherit_scope(info: dict) -> tuple[dict[str, str], dict]:
    """分割実行でも計画時の版を使う。元の checkout と計画後の変更には依存しない。"""
    previous, saved = run_path(info["from_run"], product=info["product"], kind=PLANNING_KIND)
    if saved.get("context_sha256") != info["from_context_sha256"] or not saved.get("codebase"):
        raise ValueError("引き継ぎ元の調査範囲または共通入力が変わっています")
    root = verify_materials(previous, saved.get("materials"))
    files = {}
    for key, digest in saved["materials"].items():
        if key.startswith(("codebase/", "reference/", "codebase-docs/")):
            text = read_text_file(root / key, key)
            if hashlib.sha256(text.encode("utf-8")).hexdigest() != digest:
                raise ValueError(f"引き継ぎ元の資料が変更されています: {key}")
            files[key] = text
    return files, saved["codebase"]


def _add_scope_references(
    repo: Path, files: dict[str, str], values: list[str], *, inherited: bool
) -> list[str]:
    known = {_scope_source_path(key) for key in files}
    paths = list(dict.fromkeys(normalize_reference_path(repo, value) for value in values))
    if not paths and files:
        return []
    size = sum(len(text.encode("utf-8")) for text in files.values())
    for path in paths:
        if _private_path(path):
            raise ValueError(f"機密名のファイルは調査資料に追加できません: {path}")
        if path in known:
            if inherited:
                raise ValueError(f"計画時に固定済みの資料は追加指定できません: {path}")
            continue
        _, text = load_references(repo, [path])[0]
        size += len(text.encode("utf-8"))
        _scope_budget(len(files) + 1, size)
        files[_scope_material_path(path, explicit=True)] = text
    return paths


def _scope_index(files: dict[str, str], scope: dict) -> tuple[str, dict]:
    # 一覧自体のハッシュが全パス・内容を共通プロンプトに結びつける。
    lines = []
    size = 0
    # 明示参照も含め、各指定ディレクトリ内に採用された資料があることを確認する。
    missing = set(scope["directories"])
    for key, text in sorted(files.items()):
        if missing:
            missing.difference_update(parent.as_posix() for parent in Path(_scope_source_path(key)).parents)
        data = text.encode("utf-8")
        size += len(data)
        lines.append(json.dumps([key, len(data), hashlib.sha256(data).hexdigest()], ensure_ascii=False))
    if missing:
        raise ValueError(f"--scope に調査可能なテキストがありません: {sorted(missing)}（除外: {scope['excluded']}）")
    if not files:
        raise ValueError("Git 管理外では --reference で調査資料を指定してください")
    return "\n".join(lines) + "\n", {**scope, "files": len(files), "bytes": size}


def _render_common_body(
    guidance: str,
    meta_block: dict,
    *,
    inline_nonce: str | None = None,
    inline_block: str = "",
) -> str:
    inline_note, tool_note = render_prompt_notes(
        prompt_filename_label="prompt-*.md",
        materials_subject="資料",
        batch_reads="codebase" not in meta_block,
        inline_nonce=inline_nonce,
    )
    body = (
        guidance
        + "\n\n"
        + inline_note
        + tool_note
        + "確認した事実と推測・未確認事項を区別してください。"
        + "\n\n<magi-metadata>\n"
        + json.dumps(meta_block, ensure_ascii=False, indent=2)
        + "\n</magi-metadata>\n"
    )
    if inline_block:
        body += "\n" + inline_block
    return body


def _build_unit_prompts(common_body: str, roster: tuple[str, ...]) -> dict[str, str]:
    if len(roster) != len(_CORE_LENSES):
        raise ValueError(f"MAGI は {len(_CORE_LENSES)} ユニット構成が必須です: {roster}")
    return {
        unit: f"{lens['header']}\n\n{common_body}"
        for unit, lens in zip(roster, _CORE_LENSES)
    }


def _plan_prompts(
    *,
    product: str,
    kind: str,
    roster: tuple[str, ...],
    no_inline: bool,
    base_metadata: dict,
    regular_inline_entries: list[tuple[str, str]],
) -> tuple[str, dict[str, str], bool, dict[str, str]]:
    guidance = prompt_template(kind, product=product)
    if "codebase" in base_metadata:
        no_inline = True
        guidance += (
            "\n\n調査範囲は自分のプロンプトと固定資料 `materials/` に限ります。関連する実装や仕様を自分で探し、必要に応じてさらに追ってください。"
            "根拠の相対パスと該当箇所（関数名など）、設計判断への影響を示してください。"
            "\n`codebase-index.txt` は調査対象ファイルの一覧です（各行は相対パス、バイト数、SHA-256）。"
            "`codebase-docs/` では元のファイル名に `.txt` を付けています。"
        )
    raw_bytes = sum(entry["bytes"] for entry in base_metadata["materials"])

    full_inline_common: str | None = None
    full_inline_unit_prompts: dict[str, str] | None = None
    if not no_inline and regular_inline_entries and raw_bytes <= INLINE_EXTERNAL_MAX_BYTES:
        nonce, block = build_inlined_materials_block(regular_inline_entries)
        full_inline_common = _render_common_body(
            guidance,
            with_inlined_flags(base_metadata, all_inlined=True),
            inline_nonce=nonce,
            inline_block=block,
        )
        full_inline_unit_prompts = _build_unit_prompts(full_inline_common, roster)

    providers = {unit: reviewer_model(unit, product, policy=MAGI_PROVIDER_POLICY)[0] for unit in roster}
    has_native = any(provider == "agent" for provider in providers.values())
    if (
        full_inline_common is not None
        and full_inline_unit_prompts is not None
        and raw_bytes <= INLINE_MAX_BYTES
        and all(
            (not has_native or not exceeds_native_inline_caps(full_inline_unit_prompts[unit]))
            and can_send_all_inlined(providers[unit], full_inline_unit_prompts[unit], task_mode="plan")
            for unit in roster
        )
    ):
        return full_inline_common, full_inline_unit_prompts, True, {}

    common_body = _render_common_body(
        guidance,
        with_inlined_flags(base_metadata, all_inlined=False),
    )
    unit_prompts = _build_unit_prompts(common_body, roster)
    limit_errors: list[str] = []
    for unit in roster:
        provider = providers[unit]
        limit_error = check_prompt_limit(provider, unit_prompts[unit], allow_read=True, task_mode="plan")
        if limit_error:
            limit_errors.append(f"{unit} ({provider}): {limit_error}")
    if limit_errors:
        raise ValueError(
            "入力サイズが許容上限を超えているため中止しました（MAGI は 3/3 必須）:\n"
            + "\n".join(f"- {err}" for err in limit_errors)
        )

    inline_unit_prompts: dict[str, str] = {}
    if full_inline_unit_prompts is not None:
        for unit in roster:
            provider = providers[unit]
            if provider != "agent" and can_send_all_inlined(
                provider, full_inline_unit_prompts[unit], task_mode="plan"
            ):
                inline_unit_prompts[unit] = full_inline_unit_prompts[unit]

    return common_body, unit_prompts, False, inline_unit_prompts


def _verify_magi_quorum_preflight(
    product: str,
    profile: str,
    roster: tuple[str, ...],
    *,
    absent: str | None = None,
    substitute: str | None = None,
) -> None:
    outcomes = probe_login_states(
        list(roster),
        product=product,
        policy=MAGI_PROVIDER_POLICY,
        force_refresh=False,
    )
    problems: list[str] = []
    for unit in roster:
        state, detail = outcomes.get(unit, ("indeterminate", "状態を確認できませんでした"))
        if state == "logged_in":
            continue
        provider, base_model = reviewer_model(unit, product, policy=MAGI_PROVIDER_POLICY)
        login_cmd = LOGIN_COMMANDS.get(provider, "")
        if detail == "not_installed":
            problems.append(f"{unit} ({provider}): CLI が未導入です（導入・ログイン: `{login_cmd}`）")
        elif detail == "needs_login":
            problems.append(f"{unit} ({provider}): 未ログインです（ログイン: `{login_cmd}`）")
        elif detail == "model_unavailable":
            problems.append(
                f"{unit} ({provider}): `agy models` に {base_model} 系モデルがありません（確認・認証: `{login_cmd}`）"
            )
        else:
            problems.append(f"{unit} ({provider}): 利用可能状態を確認できません（{detail} / 確認: `{login_cmd}`）")
    if problems:
        roster_label = "・".join(unit.capitalize() for unit in roster)
        absent_label = f", 欠席: {absent}, 代理: {substitute}" if absent and substitute else ""
        raise ValueError(
            f"MAGI（profile={profile}: {roster_label}{absent_label}）は 3/3 全ユニットが必須です。不足ユニットを解消してから再実行してください:\n- "
            + "\n- ".join(problems)
        )


def _resolve_prepare_effort_and_root_model(
    product: str,
    info: dict,
    raw_effort: str | None,
    raw_root_model: str | None,
) -> tuple[str, str | None]:
    cleaned_root = (
        raw_root_model.strip()
        if isinstance(raw_root_model, str) and raw_root_model.strip()
        else (
            info.get("root_model").strip()
            if isinstance(info.get("root_model"), str) and info.get("root_model").strip()
            else None
        )
    )
    requested_effort = resolve_requested_effort(product, raw_effort)
    if product == "antigravity":
        if not requested_effort:
            raise ValueError("Antigravity では --effort を指定してください")
        if not cleaned_root:
            raise ValueError("Antigravity では --root-model（new-run または prepare 引数）を指定してください")
    elif not requested_effort:
        raise ValueError("現在の Root の推論レベルを --effort で指定してください")
    return requested_effort, cleaned_root


def _resolve_planned_targets(
    product: str,
    requested_effort: str,
    root_model: str | None,
    roster: tuple[str, ...],
) -> dict[str, dict]:
    planned_targets: dict[str, dict] = {}
    for unit in roster:
        planned = plan_reviewer_target(
            unit,
            product,
            requested_effort,
            root_model=root_model,
            policy=MAGI_PROVIDER_POLICY,
        )
        row = {
            "provider": planned.provider,
            "model": planned.target.model,
            "root_family": planned.root_family,
            "effort_tier": planned.effort_tier,
            "requested_effort": requested_effort,
            "effective_effort": planned.target.effort,
        }
        if planned.root_model is not None:
            row["root_model"] = planned.root_model
        planned_targets[unit] = row
    return planned_targets


def prepare(args: argparse.Namespace, *, resolved_effort: str | None = None) -> None:
    prep_started = time.monotonic()
    run, _ = run_path(args.run_dir)
    with lock_file(run / "run.lock", blocking=False):
        info = _load_run_info(run)
        product = info["product"]
        kind = valid_kind(info["kind"])
        profile, roster = frozen_profile(run, info)
        if info.get("context_sha256"):
            reset_if_forced(
                run,
                force=bool(getattr(args, "force", False)),
                subject_label="ユニット",
                lock_fn=lock_file,
            )

        raw_effort_arg = resolved_effort if resolved_effort is not None else getattr(args, "effort", None)
        requested_effort, effective_root_model = _resolve_prepare_effort_and_root_model(
            product,
            info,
            raw_effort_arg,
            getattr(args, "root_model", None),
        )
        planned_targets = _resolve_planned_targets(product, requested_effort, effective_root_model, roster)

        scopes = getattr(args, "scope", None) or []
        extra_refs = getattr(args, "reference", None) or []
        inherit = bool(info.get("inherit_codebase"))
        if scopes and kind != PLANNING_KIND:
            raise ValueError("--scope は planning でのみ指定できます")
        source = Path(getattr(args, "cd", None) or info.get("source") or Path.cwd())
        if inherit and not extra_refs:
            repo = Path(info["source"])
        else:
            source = source.resolve(strict=True)
            if not source.is_dir():
                raise ValueError("--cd はディレクトリを指定してください")
            repo, is_git = resolve_source_repo(source)

        materials: dict[str, str] = {}
        for name in REQUIRED_INPUTS[kind]:
            text = read_text_file(run / name, name)
            if not text.strip():
                raise ValueError(f"{name} が空です。内容を記入してから prepare してください")
            materials[name] = text
        if kind == VOTE_KIND and info.get("from_run"):
            expected_cand_sha = info.get("generated_candidates_sha256")
            actual_cand_sha = hashlib.sha256(materials["candidates.md"].encode("utf-8")).hexdigest()
            if not isinstance(expected_cand_sha, str) or actual_cand_sha != expected_cand_sha:
                raise ValueError(
                    "`--from-run` で匿名生成された candidates.md は改変できません（candidate_map との不整合を防ぐため）。"
                    "候補案を編集する場合は `--from-run` を使わず `new-run vote` を実行してください"
                )
        if kind == PLANNING_KIND:
            cand_path = run / "candidates.md"
            if cand_path.is_symlink() or cand_path.exists():
                cand_text = read_text_file(cand_path, "candidates.md")
                if cand_text.strip():
                    materials["candidates.md"] = cand_text

        reference_paths = list(info.get("inherited_reference_paths") or [])
        codebase = None
        if scopes or inherit:
            if inherit:
                files, scope_info = _inherit_scope(info)
            else:
                files, scope_info = _collect_scope(repo, is_git, _scope_directories(repo, scopes))
            reference_paths.extend(_add_scope_references(repo, files, extra_refs, inherited=inherit))
            materials["codebase-index.txt"], codebase = _scope_index(files, scope_info)
            materials.update(files)
        else:
            refs = load_references(repo, [*reference_paths, *extra_refs])
            reference_paths = [rel for rel, _ in refs]
            materials.update({f"reference/{rel}": content for rel, content in refs})
            materials.update(include_repo_instructions(repo, reference_paths))

        _verify_magi_quorum_preflight(
            product,
            profile,
            roster,
            absent=info.get("absent"),
            substitute=info.get("substitute"),
        )

        scope = "独立実装計画の立案" if kind == PLANNING_KIND else "候補案の相互批評・多数決"
        encoded_materials, material_hashes, material_entries, regular_inline_entries = encode_materials(materials)
        base_metadata = {
            "kind": kind,
            "scope": scope,
            "materials": material_entries,
        }
        if codebase:
            # index は全調査ファイルを含むので、プロンプトのサイズは件数に比例しない。
            base_metadata["materials"] = [
                entry for entry in material_entries
                if entry["path"] in {"materials/problem.md", "materials/candidates.md", "materials/codebase-index.txt"}
            ]
            base_metadata["codebase"] = codebase
            info["codebase"] = codebase
        else:
            info.pop("codebase", None)
        common_body, unit_prompts, all_inlined, inline_unit_prompts = _plan_prompts(
            product=product,
            kind=kind,
            roster=roster,
            no_inline=bool(getattr(args, "no_inline", False)),
            base_metadata=base_metadata,
            regular_inline_entries=regular_inline_entries,
        )

        write_materials(run, encoded_materials)
        prompt_hashes: dict[str, str] = {}
        for unit in roster:
            encoded_unit = unit_prompts[unit].encode("utf-8")
            prompt_hashes[unit] = hashlib.sha256(encoded_unit).hexdigest()
            write_text_atomic(run / f"prompt-{unit}.md", unit_prompts[unit])

        for stale in run.glob("prompt-inline-*.md"):
            stale.unlink(missing_ok=True)
        if inline_unit_prompts:
            inline_hashes = {
                unit: hashlib.sha256(text.encode("utf-8")).hexdigest()
                for unit, text in inline_unit_prompts.items()
            }
            for unit, text in inline_unit_prompts.items():
                write_text_atomic(run / f"prompt-inline-{unit}.md", text)
            info["inline_prompt_sha256_by_unit"] = inline_hashes
        else:
            info.pop("inline_prompt_sha256_by_unit", None)

        context_sha256 = hashlib.sha256(common_body.encode("utf-8")).hexdigest()
        prepare_seconds = round(time.monotonic() - prep_started, 2)

        info.update(
            profile=profile,
            source=str(repo),
            scope=scope,
            requested_effort=requested_effort,
            reference_paths=reference_paths,
            planned_targets=planned_targets,
            context_sha256=context_sha256,
            prompt_sha256_by_unit=prompt_hashes,
            materials=material_hashes,
            prepare_generation=int(info.get("prepare_generation", 0)) + 1,
            prepare_seconds=prepare_seconds,
            inline_mode=all_inlined,
            all_inlined=all_inlined,
        )
        if effective_root_model is not None:
            info["root_model"] = effective_root_model
        write_json_atomic(run / "run.json", info)

        print(f"実行フォルダ: {run}")
        profile_line = f"プロファイル: {profile} ({'・'.join(roster)})"
        if "absent" in info and "substitute" in info:
            profile_line += f" [欠席: {info['absent']}, 代理: {info['substitute']}]"
        print(profile_line)
        if codebase:
            print(f"独立調査: {codebase['directories'] or '明示資料のみ'} "
                  f"({codebase['files']} 件、{codebase['bytes']} バイト、除外: {codebase['excluded']})")
            print(f"調査一覧: {run / 'materials/codebase-index.txt'}")
        print(f"資材: {run / 'materials'} ({len(material_entries)} 件, inline={'on' if all_inlined else 'off'}, {prepare_seconds:.2f}s)")
        print(f"共通コンテキスト SHA-256: {context_sha256}")
        print("ユニット計画:")
        for unit in roster:
            plan = planned_targets[unit]
            print(
                f"  {unit}: provider={plan['provider']}, model={plan['model']}, "
                f"effective_effort={plan['effective_effort']}, tier={plan['effort_tier']}, "
                f"prompt={run / f'prompt-{unit}.md'}"
            )


def _split_targets(product: str, targets: list[str]) -> tuple[list[str], list[str]]:
    return split_targets(
        product,
        targets,
        reviewer_model_fn=lambda unit, prod: reviewer_model(unit, prod, policy=MAGI_PROVIDER_POLICY),
    )


def _resolve_runtime_effort(product: str, raw_effort: str | None, info: dict) -> str | None:
    if product == "claude-code":
        if raw_effort is not None and raw_effort.strip().lower() not in ("", "auto"):
            return resolve_requested_effort(product, raw_effort)
        env_effort = os.environ.get("CLAUDE_EFFORT", "").strip().lower()
        if env_effort and env_effort != "auto":
            return resolve_requested_effort(product, env_effort)
        stored = info.get("requested_effort")
        return stored if isinstance(stored, str) and stored else "high"
    if raw_effort is not None:
        return resolve_requested_effort(product, raw_effort)
    resolved = resolve_requested_effort(product, None)
    if resolved:
        return resolved
    stored = info.get("requested_effort")
    return stored if isinstance(stored, str) and stored else None


def run_units(args: argparse.Namespace, *, resolved_effort: str | None = None) -> int:
    run, _ = run_path(args.run_dir)
    with lock_file(run / "run.lock", blocking=False):
        return _run_selected(args, run, _load_run_info(run), resolved_effort=resolved_effort)


def _run_selected(
    args: argparse.Namespace,
    run: Path,
    info: dict,
    *,
    resolved_effort: str | None = None,
) -> int:
    product = info["product"]
    profile, roster = frozen_profile(run, info)
    unit_prompts, context_sha256, prompt_hashes, materials_dir = load_frozen_context(run, info, roster)
    status_path = run / "status.json"

    requested = list(dict.fromkeys(getattr(args, "only", None) or []))
    if requested and not set(requested) <= set(roster):
        raise ValueError("ユニットは " + "・".join(roster) + " から選んでください")
    targets = requested or list(roster)
    native_selected, cli_selected = _split_targets(product, targets)
    if (requested and native_selected) or not cli_selected:
        names = "・".join(native_selected or targets)
        raise ValueError(f"{names} はネイティブのサブエージェントで実行し、record で結果を記録してください")
    if getattr(args, "timeout", None) is not None and args.timeout <= 0:
        raise ValueError("--timeout には 1 以上の整数（秒）を指定してください")

    with lock_file(run / "status.lock", blocking=True):
        results = load_status_results(
            run,
            context_sha256,
            profile,
            roster,
            absent=info.get("absent"),
            substitute=info.get("substitute"),
        )
        _, cli_all = _split_targets(product, list(roster))
        pending_cli = [unit for unit in cli_selected if results[unit]["status"] != "completed"]
        effort = (
            resolved_effort
            if resolved_effort is not None
            else _resolve_runtime_effort(product, getattr(args, "effort", None), info)
        )
        effective_root_model = getattr(args, "root_model", None) or info.get("root_model")
        if pending_cli:
            if product == "antigravity" and (not effort or not effective_root_model):
                raise ValueError("Antigravity では --effort と --root-model を指定してください")
            if not effort:
                raise ValueError("現在の Root の推論レベルを --effort で指定してください")
            for unit in pending_cli:
                if results[unit]["status"] == "pending":
                    results[unit] = {
                        "unit": unit,
                        "reviewer": unit,
                        "status": "in_progress",
                        "context_sha256": context_sha256,
                        "prompt_sha256": prompt_hashes[unit],
                    }
        report = build_report(info, context_sha256, results, profile, roster)
        write_json_atomic(status_path, report)

    if pending_cli:
        agy_pending = [
            unit for unit in pending_cli if reviewer_model(unit, product, policy=MAGI_PROVIDER_POLICY)[0] == "agy"
        ]
        agy_catalog = AgyCatalog(
            agy_pending,
            run,
            product=product,
            policy=MAGI_PROVIDER_POLICY,
        )
        all_inlined = bool(info.get("all_inlined", False))
        inline_unit_prompts, inline_hashes = (
            ({}, {}) if all_inlined else load_frozen_inline_unit_prompts(run, info, roster)
        )

        def _invoke_worker(unit: str) -> dict:
            avail, cat_err = agy_catalog.available_for(unit, effort, root_model=effective_root_model)
            provider, _ = reviewer_model(unit, product, policy=MAGI_PROVIDER_POLICY)
            worker_prompt, worker_materials, worker_allow_read, promotion_fields = select_worker_input(
                provider,
                base_prompt=unit_prompts[unit],
                materials_dir=materials_dir,
                all_inlined=all_inlined,
                inline_prompt=inline_unit_prompts.get(unit),
                inline_digest=inline_hashes.get(unit),
                task_mode="plan",
            )
            row = invoke(
                unit,
                worker_prompt,
                effort,
                run,
                avail,
                cat_err,
                product=product,
                materials_dir=worker_materials,
                root_model=effective_root_model,
                timeout=getattr(args, "timeout", None),
                allow_read=worker_allow_read,
                policy=MAGI_PROVIDER_POLICY,
                task_mode="plan",
            )
            row.update(promotion_fields)
            return row

        def _on_unit_result(unit_name: str, row: dict) -> None:
            nonlocal results, report
            row["unit"] = unit_name
            row["context_sha256"] = context_sha256
            row["prompt_sha256"] = prompt_hashes[unit_name]
            results, report = update_status(run, info, context_sha256, {unit_name: row}, profile, roster)

        execute_cli_workers(
            pending_cli,
            _invoke_worker,
            _on_unit_result,
            fallback_provider_model_fn=lambda unit_name: reviewer_model(
                unit_name, product, policy=MAGI_PROVIDER_POLICY
            ),
        )

    print_summary(report, status_path)
    ran_ok = all(results[unit]["status"] == "completed" for unit in cli_all)
    return 0 if ran_ok else 1


def _read_answer_input(answer_source: str) -> str:
    return read_answer_input(answer_source, read_stdin_fn=read_stdin_utf8)


def record_native(args: argparse.Namespace) -> int:
    answer_source = getattr(args, "answer_file", None)
    validate_native_record_flags(bool(args.failed), answer_source)

    run, info = run_path(args.run_dir)
    product = info["product"]
    profile, roster = frozen_profile(run, info)
    _, context_sha256, prompt_hashes, _ = load_frozen_context(run, info, roster)
    unit = args.unit
    if unit not in roster:
        raise ValueError("ユニットは " + "・".join(roster) + " から選んでください")
    provider, _ = reviewer_model(unit, product, policy=MAGI_PROVIDER_POLICY)
    if provider != "agent":
        raise ValueError(f"{unit} は外部 CLI 担当です。run で実行してください")

    requested_effort = _resolve_runtime_effort(product, getattr(args, "effort", None), info)
    if not requested_effort:
        raise ValueError("現在の Root の推論レベルを --effort で指定してください")

    planned = plan_reviewer_target(
        unit,
        product,
        requested_effort,
        root_model=info.get("root_model"),
        policy=MAGI_PROVIDER_POLICY,
    )

    status_path = run / "status.json"
    with lock_file(run / "status.lock", blocking=True):
        latest_info = _load_run_info(run)
        results = load_status_results(
            run,
            context_sha256,
            profile,
            roster,
            absent=latest_info.get("absent"),
            substitute=latest_info.get("substitute"),
        )
        prev_row = results.get(unit, {})
        idempotent_skip, status_fields = apply_native_answer_record(
            run,
            unit,
            role_label="ユニット",
            prev_row=prev_row,
            failed=bool(args.failed),
            reason=args.reason,
            default_fail_reason="ネイティブ担当の実行が完了しませんでした",
            answer_source=answer_source,
            read_answer_fn=_read_answer_input,
            write_text_atomic_fn=write_text_atomic,
        )
        if idempotent_skip:
            report = build_report(latest_info, context_sha256, results, profile, roster)
            print_summary(report, status_path)
            return 0

        row: dict = {
            **planned_row_fields(unit, planned, requested_effort, include_root_model=False),
            "unit": unit,
            "effective_effort": planned.target.effort,
            "context_sha256": context_sha256,
            "prompt_sha256": prompt_hashes[unit],
            **status_fields,
        }

        results[unit] = row
        report = build_report(latest_info, context_sha256, results, profile, roster)
        write_json_atomic(status_path, report)

    print_summary(report, status_path)
    return 0 if row["status"] == "completed" else 1


def _load_exec_inputs(args: argparse.Namespace, kind: str) -> dict[str, str]:
    from_run = getattr(args, "from_run", None)
    if from_run is not None and kind != VOTE_KIND:
        raise ValueError("--from-run は magi-vote でのみ指定できます")
    if from_run is not None and getattr(args, "candidates_file", None) is not None:
        raise ValueError("--from-run と --candidates-file は同時に指定できません")
    return load_exec_file_inputs(
        args,
        _EXEC_INPUT_FIELDS,
        allowed_files={filename for _, filename in _EXEC_INPUT_FIELDS},
        required_files=() if from_run is not None else REQUIRED_INPUTS[kind],
        templates=INITIAL_TEMPLATES[kind],
        kind_label=kind,
        read_stdin_fn=read_stdin_utf8,
    )


def exec_magi(args: argparse.Namespace) -> int:
    product = resolve_product(args.product)
    kind = resolve_kind(args.kind)
    from_run = getattr(args, "from_run", None)
    root_model = getattr(args, "root_model", None)
    loaded_inputs = _load_exec_inputs(args, kind)

    if args.timeout is not None and args.timeout <= 0:
        raise ValueError("--timeout には 1 以上の整数（秒）を指定してください")
    resolved_effort, _ = _resolve_prepare_effort_and_root_model(
        product, {}, getattr(args, "effort", None), root_model
    )

    run, info = _create_run_dir(
        product,
        kind,
        args.slug,
        profile=getattr(args, "profile", None),
        absent=getattr(args, "absent", None),
        substitute=getattr(args, "substitute", None),
        from_run=from_run,
        root_model=root_model,
        loaded_inputs=loaded_inputs,
    )
    _, roster = frozen_profile(run, info)
    native_targets, cli_targets = _split_targets(product, list(roster))
    try:
        args.run_dir = str(run)
        args.force = False
        prepare(args, resolved_effort=resolved_effort)
    except BaseException:
        cleanup_unprepared_run(run, hash_key="context_sha256")
        raise

    if args.prepare_only or not cli_targets:
        for unit in native_targets:
            agent_name = MAGI_SPECS[unit].native_agent or f"{unit}-reviewer"
            print(
                f"ネイティブ担当（{unit}）はサブエージェント {agent_name} に {run / f'prompt-{unit}.md'} を渡して起動し、完了後に record で記録してください。"
            )
        return 0

    def _retry_hint() -> str:
        cmd_parts = [cli_label("magi"), "run", shlex.quote(str(run))]
        if args.effort:
            cmd_parts.extend(["--effort", shlex.quote(args.effort)])
        if args.root_model:
            cmd_parts.extend(["--root-model", shlex.quote(args.root_model)])
        if args.timeout is not None:
            cmd_parts.extend(["--timeout", str(args.timeout)])
        return " ".join(cmd_parts)

    args.only = None
    try:
        rc = run_units(args, resolved_effort=resolved_effort)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError, json.JSONDecodeError) as error:
        print(f"エラー: {error}", file=sys.stderr)
        print(f"再試行（未完了のユニットのみ）: {_retry_hint()}")
        return 1
    for unit in native_targets:
        agent_name = MAGI_SPECS[unit].native_agent or f"{unit}-reviewer"
        print(
            f"ネイティブ担当（{unit}）が未記録（pending）のため全体状態は incomplete です。"
            f"サブエージェント {agent_name} に {run / f'prompt-{unit}.md'} を渡して実行し record で記録してください。"
        )
    if rc != 0:
        print(f"再試行（未完了のユニットのみ）: {_retry_hint()}")
    return rc


def _add_new_run_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--product", choices=PRODUCTS, help="対象製品（CLI 経由時は省略可）")
    parser.add_argument(
        "kind",
        choices=KIND_CHOICES,
        metavar="{planning,vote,magi-planning,magi-vote}",
        help="種別（planning / magi-planning: 独立計画立案、vote / magi-vote: 相互批評・多数決）",
    )
    parser.add_argument("slug")
    parser.add_argument(
        "--profile",
        choices=PROFILES,
        default=None,
        help="モデル構成（standard: Astra・Opus・Neon［既定］、deep: Astra・Fable・Carbon。--from-run 指定時に省略すると引き継ぎ元を継承）",
    )
    parser.add_argument(
        "--absent",
        action="append",
        default=None,
        help="利用枠不足等で欠席するプロバイダ（codex / claude / agy。--from-run 継承解除は none。1 社のみ可）",
    )
    parser.add_argument(
        "--substitute",
        action="append",
        default=None,
        help="欠席席を埋める代理出席ユニット（sol / neon / carbon / opus / fable のうち残り 2 社の候補。--absent と併用）",
    )
    parser.add_argument("--from-run", help="完了済みの magi-planning 実行フォルダを引き継ぐ（magi-vote 用）")
    parser.add_argument("--root-model", help="現在の Root モデル名（Antigravity で必須）")


def _add_prepare_common_args(parser: argparse.ArgumentParser, *, include_root_model: bool = True) -> None:
    parser.add_argument("--cd", help="対象 checkout（既定: 現在の作業ディレクトリ）")
    parser.add_argument("--scope", action="append", default=[], help="planning 用の独立調査範囲（checkout ルート基準の相対ディレクトリ、. は全体、複数可）")
    parser.add_argument("--reference", action="append", default=[], help="固定入力に含める checkout 内の UTF-8 ファイル")
    parser.add_argument("--effort", help="現在の Root の推論レベルを指定する")
    if include_root_model:
        parser.add_argument("--root-model", help="現在の Root モデル名（Antigravity で必須）")
    parser.add_argument("--no-inline", action="store_true", help="小〜中規模資料の prompt-*.md 同梱を無効化する")


def build_parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        description="MAGI 3 モデル並列計画立案・相互批評ツール（standard: Astra・Opus・Neon［既定］ / deep: Astra・Fable・Carbon）"
    )
    sub = root.add_subparsers(dest="command", required=True)

    create = sub.add_parser("new-run", help="MAGI 用の実行フォルダを作る")
    _add_new_run_args(create)
    create.set_defaults(func=new_run)

    prep = sub.add_parser("prepare", help="3/3 事前確認を行い入力を固定する")
    prep.add_argument("run_dir")
    _add_prepare_common_args(prep)
    prep.add_argument("--force", action="store_true", help="全ユニットが未開始（pending）の間だけ入力を再生成する")
    prep.set_defaults(func=prepare)

    one = sub.add_parser("exec", help="実行フォルダ作成・入力固定・外部 CLI 実行を一括で行う", allow_abbrev=False)
    _add_new_run_args(one)
    one.add_argument("--problem-file", help="problem.md の読み込み元ファイル（- で標準入力）")
    one.add_argument("--candidates-file", help="candidates.md の読み込み元ファイル（- で標準入力）")
    _add_prepare_common_args(one, include_root_model=False)
    one.add_argument("--timeout", type=int, help="実行タイムアウト秒数（未指定時は内部ティア別の既定値）")
    one.add_argument("--prepare-only", action="store_true", help="実行フォルダ作成と入力固定までで終了する")
    one.set_defaults(func=exec_magi)

    runner = sub.add_parser("run", help="未完了の外部 CLI ユニットを実行する")
    runner.add_argument("run_dir")
    runner.add_argument("--only", action="append", help="実行するユニットを絞る（複数回指定可）")
    runner.add_argument("--effort", help="現在の Root の推論レベルを指定する")
    runner.add_argument("--root-model", help="現在の Root モデル名（省略時は run.json 記録値）")
    runner.add_argument("--timeout", type=int, help="実行タイムアウト秒数（未指定時は内部ティア別の既定値）")
    runner.set_defaults(func=run_units)

    rec = sub.add_parser("record", help="ネイティブサブエージェントの結果を記録する", allow_abbrev=False)
    rec.add_argument("run_dir")
    rec.add_argument("unit")
    rec.add_argument("--answer-file", help="回答を記述した UTF-8 ファイルパス（- で標準入力）")
    rec.add_argument("--failed", action="store_true", help="未完了・失敗として記録する")
    rec.add_argument("--reason", default="", help="失敗時の理由")
    rec.add_argument("--effort", help="現在の Root の推論レベルを指定する")
    rec.set_defaults(func=record_native)

    return root


def main() -> int:
    args = build_parser().parse_args()
    try:
        result = args.func(args)
        return result if isinstance(result, int) else 0
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError, json.JSONDecodeError) as error:
        print(f"エラー: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
