#!/usr/bin/env python3
"""全製品共通のレビュー入力固定・外部 CLI 実行・ネイティブ担当記録エンジン。"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import difflib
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
sys.path.insert(0, str(HERE))
from git_state import (
    repo_instruction_paths,
    repository,
    rev as git_rev,
    skills_checkout,
    tree_texts,
)
from review_config import (
    KINDS as REVIEW_CONFIG_KINDS,
    candidates,
    reviewers,
)
from review_diff import (
    build_diff_summary_text,
    collect_diff,
)
from review_engine import (
    INLINE_EXTERNAL_MAX_BYTES,
    INLINE_MAX_BYTES,
    MAX_MATERIAL_FILE_BYTES,
    apply_native_answer_record,
    build_inlined_materials_block,
    can_send_all_inlined,
    cli_label,
    encode_materials,
    exceeds_native_inline_caps,
    execute_cli_workers,
    include_repo_instructions,
    load_exec_file_inputs,
    load_references as _engine_load_references,
    lock_file,
    normalize_reference_path,
    print_summary as _engine_print_summary,
    prompt_template as _engine_prompt_template,
    read_answer_input,
    read_stdin_utf8,
    read_text_file,
    read_verified_inline_prompt,
    render_prompt_notes,
    split_targets,
    valid_product,
    validate_native_record_flags,
    validate_slug,
    verify_materials,
    with_inlined_flags,
    write_materials,
)
from review_providers import (
    AgyCatalog,
    FOLLOWUP_NATIVE_REVIEWER,
    check_prompt_limit,
    invoke,
    plan_reviewer_target,
    planned_row_fields,
    resolve_requested_effort,
    reviewer_model,
)
from safe_env import (
    PRODUCTS,
    resolve_product,
    write_json_atomic,
    write_text_atomic,
)

KINDS = tuple(REVIEW_CONFIG_KINDS)
KIND_ALIASES = {phase: kind for kind, phase in REVIEW_CONFIG_KINDS.items()}
PLAN_KIND = KIND_ALIASES["plan"]
CHANGES_KIND = KIND_ALIASES["changes"]
LEGACY_KINDS = {"review-plan": PLAN_KIND, "review-changes": CHANGES_KIND}
KIND_CHOICES = (*KIND_ALIASES, *KINDS, *LEGACY_KINDS)
MAX_FOLLOWUP_DEPTH = {
    PLAN_KIND: 3,
    CHANGES_KIND: 1,
}
PROMPT_SUMMARY_MAX_ENTRIES = 80
PROMPT_EXCLUDED_MAX_ENTRIES = 20
ARTIFACTS = skills_checkout() / "artifacts"

INITIAL_TEMPLATES = {
    PLAN_KIND: {
        "requirements.md": "# 要件\n\nR1: \n",
        "design.md": "# 設計\n\n",
    },
    CHANGES_KIND: {
        "requirements.md": "# 依頼と受け入れ条件\n\nR1: \n",
    },
}
FIXES_TEMPLATE = "# 対応した指摘と修正内容\n\n- \n"

REQUIRED_INPUTS = {
    PLAN_KIND: ("requirements.md", "design.md"),
    CHANGES_KIND: ("requirements.md",),
}
_EXEC_INPUT_FIELDS = (
    ("requirements", "requirements.md"),
    ("design", "design.md"),
    ("fixes", "fixes.md"),
)

_read_stdin_utf8 = read_stdin_utf8


def valid_kind(kind: str) -> str:
    if not isinstance(kind, str) or (kind not in KINDS and kind not in LEGACY_KINDS):
        raise ValueError(f"対象外のスキルです: {kind}")
    return LEGACY_KINDS.get(kind, kind)


def resolve_kind(kind: str) -> str:
    return valid_kind(KIND_ALIASES.get(kind, kind))


def validate_roster(product: str, roster: list[str], *, allow_root: bool = False) -> list[str]:
    if allow_root and roster == [FOLLOWUP_NATIVE_REVIEWER]:
        return [FOLLOWUP_NATIVE_REVIEWER]
    allowed = candidates(product)
    if (
        not isinstance(roster, list)
        or not roster
        or any(not isinstance(name, str) for name in roster)
        or len(roster) != len(set(roster))
        or not set(roster) <= set(allowed)
    ):
        raise ValueError(f"レビュー担当一覧が許可された候補と一致しません（候補: {', '.join(allowed)}）")
    return list(roster)


def run_path(path: str | Path, product: str | None = None, kind: str | None = None) -> tuple[Path, dict]:
    run = Path(path).resolve(strict=True)
    return run, _load_run_info(run, product=product, kind=kind)


def frozen_roster(run: Path, info: dict) -> list[str]:
    roster = validate_roster(
        info["product"],
        info.get("reviewers"),
        allow_root=bool(info.get("followup_of")),
    )
    status_path = run / "status.json"
    if status_path.is_file():
        saved = json.loads(status_path.read_text(encoding="utf-8"))
        if isinstance(saved, dict) and saved.get("reviewers") is not None and saved["reviewers"] != roster:
            raise ValueError("保存済み status.json の担当一覧が run.json と一致しません")
    return roster


def verify_previous_record_consistency(previous: Path, previous_info: dict) -> None:
    """前回実行の run.json と status.json の担当一覧が矛盾していないことを検証する。"""
    prev_roster = previous_info.get("reviewers")
    if (
        not isinstance(prev_roster, list)
        or not prev_roster
        or any(not isinstance(name, str) for name in prev_roster)
        or len(prev_roster) != len(set(prev_roster))
    ):
        raise ValueError("前回の run.json の担当一覧が不正です")
    status_path = previous / "status.json"
    if status_path.is_file():
        saved = json.loads(status_path.read_text(encoding="utf-8"))
        if isinstance(saved, dict) and saved.get("reviewers") is not None and saved["reviewers"] != prev_roster:
            raise ValueError("前回の status.json の担当一覧が run.json と一致しません")


def select_followup_roster(
    previous: Path,
    previous_info: dict,
    requested: list[str] | None,
) -> list[str]:
    """修正確認の再レビュー担当を root 単独に固定して検証する。"""
    verify_previous_record_consistency(previous, previous_info)
    if not requested:
        return [FOLLOWUP_NATIVE_REVIEWER]
    deduped = list(dict.fromkeys(requested))
    if deduped == [FOLLOWUP_NATIVE_REVIEWER]:
        return [FOLLOWUP_NATIVE_REVIEWER]
    raise ValueError(
        "修正箇所の再レビュー（--followup）の担当は root（Root と同じモデルの読み取り専用サブエージェント）に固定されています。"
        "全体を見直す場合は --followup を付けず新規レビューとして実行してください"
    )


def load_frozen_inline_prompt(run: Path, info: dict) -> tuple[str | None, str | None]:
    """run.json に inline_prompt_sha256 がある場合に prompt.inline.md を読み込んで SHA-256 を検証する。"""
    if "inline_prompt_sha256" not in info or info["inline_prompt_sha256"] is None:
        return None, None
    expected = info["inline_prompt_sha256"]
    return read_verified_inline_prompt(run / "prompt.inline.md", expected), expected


def load_frozen_prompt(run: Path, info: dict) -> tuple[str, str, Path | None]:
    """固定済みの prompt.md と materials/（存在時は prompt.inline.md も）を読み込み、run.json の SHA-256 と照合する。"""
    prompt = read_text_file(run / "prompt.md", "prompt.md")
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    if digest != info.get("prompt_sha256"):
        raise ValueError("準備済みの入力が変更されています。new-run から作り直してください")
    load_frozen_inline_prompt(run, info)
    expected_materials = info.get("materials")
    if expected_materials is None:
        return prompt, digest, None
    if not isinstance(expected_materials, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in expected_materials.items()
    ):
        raise ValueError("run.json の資材ハッシュ一覧が不正です")
    return prompt, digest, verify_materials(run, expected_materials)


def check_existing_completed_limits(product: str, results: dict[str, dict], prompt: str) -> None:
    """更新前の超過入力で completed になっていた旧 run がそのまま完了昇格するのを防ぐ。"""
    for name, row in results.items():
        if row.get("status") != "completed":
            continue
        provider, _ = reviewer_model(name, product)
        limit_error = check_prompt_limit(provider, prompt, reserve_path_margin=False)
        if limit_error:
            raise ValueError(f"既存の完了済み結果（{name}）が現在の上限を超えています: {limit_error}。new-run から作り直してください")


def prompt_template(kind: str, followup: bool, product: str = "") -> str:
    filename = "followup-prompt.md" if followup else "review-prompt.md"
    return _engine_prompt_template(__file__, kind, filename, KINDS, product=product)


def update_status(run: Path, info: dict, team: list[str], digest: str, updates: dict[str, dict]) -> tuple[dict[str, dict], dict]:
    with lock_file(run / "status.lock", blocking=True):
        results = load_status_results(run, team, digest)
        results.update(updates)
        report = build_report(info, team, digest, results)
        write_json_atomic(run / "status.json", report)
        return results, report


def new_run(args: argparse.Namespace) -> None:
    product = resolve_product(args.product)
    kind = resolve_kind(args.kind)
    run, _ = _create_run_dir(
        product, kind, args.slug, args.team, args.followup, root_model=getattr(args, "root_model", None)
    )
    print(run)


def load_references(
    repo: Path,
    values: list[str] | tuple[str, ...],
    tree: str | None,
    *,
    tree_texts_fn=None,
) -> list[tuple[str, str]]:
    reader = tree_texts if tree_texts_fn is None else tree_texts_fn
    return _engine_load_references(repo, values, tree, tree_texts_fn=reader)


def prepare_diff_review(
    source: Path,
    args: argparse.Namespace,
    materials: dict[str, str],
    *,
    is_followup: bool,
    previous_info: dict | None,
) -> tuple[
    Path,
    str,
    list[str],
    str,
    dict,
    dict[str, str],
    list[str],
    dict[str, tuple[str, str]],
    dict[str, dict],
    tuple[dict[str, str], set[str]],
]:
    """差分レビュー用の差分と変更後ソース・関連ツリー資材を一括収集して返す。"""
    prev_diff = previous_info.get("diff") if isinstance(previous_info, dict) else None
    collected = collect_diff(
        source,
        base=args.base,
        commit=args.commit,
        uncommitted=bool(args.uncommitted),
        source_head=args.source_head,
        candidate_tree=args.candidate_tree,
        paths=args.path,
        exclude_patterns=getattr(args, "exclude_path", None),
        include_generated=bool(getattr(args, "include_generated", False)),
        previous_candidate_tree=previous_info.get("candidate_tree") if isinstance(previous_info, dict) else None,
        previous_staged_tree=prev_diff.get("staged_tree") if isinstance(prev_diff, dict) else None,
    )
    diff_key = "fix-diff.patch" if is_followup else "diff.patch"
    patch_text = collected.patch.decode("utf-8", errors="replace") if collected.patch.strip() else ""
    if patch_text:
        materials[diff_key] = patch_text
    if collected.staged_patch:
        materials["staged-diff.patch"] = collected.staged_patch.decode("utf-8", errors="replace")
    repo = Path(collected.metadata["repo"])
    candidate_tree = collected.metadata["candidate_tree"]

    # 同一 candidate_tree に対する変更ファイル・参照資料・指示ファイルを 1 回の tree_texts で一括取得する
    repo_resolved = repo.resolve()
    ref_rels = [normalize_reference_path(repo_resolved, v) for v in (getattr(args, "reference", None) or ())]
    instr_rels = repo_instruction_paths(collected.changed_paths + ref_rels)
    batch_paths = list(dict.fromkeys([*collected.changed_paths, *ref_rels, *instr_rels]))
    texts, existing = tree_texts(repo, candidate_tree, batch_paths, max_bytes=MAX_MATERIAL_FILE_BYTES)
    candidate_texts: dict[str, str] = {}
    omitted: list[str] = []
    for relative in collected.changed_paths:
        content = texts.get(relative)
        if content is not None:
            candidate_texts[relative] = content
        elif relative in existing:
            omitted.append(relative)
    return (
        repo,
        candidate_tree,
        collected.changed_paths,
        collected.scope,
        collected.metadata,
        candidate_texts,
        omitted,
        collected.numstat,
        collected.split_info,
        (texts, existing),
    )


def prepare_plan_review(
    source: Path,
    args: argparse.Namespace,
    materials: dict[str, str],
    *,
    is_followup: bool,
    previous_path: Path | None,
) -> tuple[Path, str | None, list[str], str, dict]:
    """設計レビュー用の設計差分と Git メタデータを収集する。"""
    if (
        args.base is not None
        or args.commit is not None
        or args.uncommitted
        or args.candidate_tree is not None
        or args.source_head is not None
        or args.path
        or getattr(args, "exclude_path", None)
        or getattr(args, "include_generated", False)
    ):
        raise ValueError("設計レビューでは差分範囲オプションを使いません")
    has_git_marker = any(os.path.lexists(parent / ".git") for parent in (source, *source.parents))
    try:
        repo = repository(source)
        is_git = True
    except subprocess.CalledProcessError as error:
        if has_git_marker:
            raise ValueError(f"Git リポジトリの解決に失敗しました: {source}") from error
        repo, is_git = source, False

    scope = "要件と設計案の修正確認" if is_followup else "要件と設計案"
    diff_metadata: dict = {}

    if is_followup and previous_path is not None and (previous_path / "design.md").is_file():
        prev_design = read_text_file(previous_path / "design.md", "previous design.md")
        design_diff = "".join(
            difflib.unified_diff(
                prev_design.splitlines(keepends=True),
                materials["design.md"].splitlines(keepends=True),
                fromfile="a/design.md",
                tofile="b/design.md",
            )
        )
        if not design_diff:
            raise ValueError("前回の design.md からの差分がありません。修正を反映してから prepare してください")
        materials["design.diff"] = design_diff

    if is_git:
        try:
            actual_head = git_rev(repo, "HEAD")
        except subprocess.CalledProcessError:
            actual_head = None
        if actual_head is not None:
            diff_metadata = {
                "repo": str(repo),
                "head": actual_head,
                "source_head": actual_head,
                "target_commit": None,
                "candidate_tree": None,
            }

    return repo, None, [], scope, diff_metadata


def prepare(args: argparse.Namespace) -> None:
    prep_started = time.monotonic()
    run, _ = run_path(args.run_dir)
    with lock_file(run / "run.lock", blocking=False):
        info = _load_run_info(run)
        product = info["product"]
        kind = valid_kind(info["kind"])
        roster = frozen_roster(run, info)
        if info.get("prompt_sha256"):
            _reset_if_forced(run, args)

        previous_path: Path | None = None
        previous_info: dict | None = None
        if info.get("followup_of"):
            previous_path, previous_info = run_path(info["followup_of"], product=product, kind=kind)

        source = Path(args.cd or info.get("source") or Path.cwd()).resolve(strict=True)
        if not source.is_dir():
            raise ValueError("--cd はディレクトリを指定してください")

        materials: dict[str, str] = {}
        for name in REQUIRED_INPUTS[kind]:
            materials[name] = read_text_file(run / name, name)
        is_followup = previous_path is not None
        if is_followup:
            fixes = read_text_file(run / "fixes.md", "fixes.md")
            normalized_fixes = fixes.replace("\r\n", "\n").replace("\r", "\n").strip()
            if not normalized_fixes or normalized_fixes == FIXES_TEMPLATE.strip():
                raise ValueError("fixes.md に対応した指摘と修正内容を書いてください")
            materials["fixes.md"] = fixes

        candidate_texts: dict[str, str] = {}
        omitted_sources: list[str] = []
        numstat: dict[str, tuple[str, str]] = {}
        split_info: dict[str, dict] = {}
        tree_cache: tuple[dict[str, str], set[str]] | None = None
        if kind == PLAN_KIND:
            repo, candidate_tree, changed_paths, scope, diff_metadata = prepare_plan_review(
                source, args, materials, is_followup=is_followup, previous_path=previous_path
            )
        else:
            (
                repo,
                candidate_tree,
                changed_paths,
                scope,
                diff_metadata,
                candidate_texts,
                omitted_sources,
                numstat,
                split_info,
                tree_cache,
            ) = prepare_diff_review(
                source, args, materials, is_followup=is_followup, previous_info=previous_info
            )

        def _cached_tree_texts(r, t, rels, *, max_bytes=MAX_MATERIAL_FILE_BYTES):
            if tree_cache is not None and t == candidate_tree:
                c_texts, c_existing = tree_cache
                filtered_texts = {
                    rel: c_texts[rel]
                    for rel in rels
                    if rel in c_texts and len(c_texts[rel].encode("utf-8")) <= max_bytes
                }
                filtered_existing = {rel for rel in rels if rel in c_existing}
                return filtered_texts, filtered_existing
            return tree_texts(r, t, rels, max_bytes=max_bytes)

        reference_paths = []
        for name, content in load_references(repo, args.reference, candidate_tree, tree_texts_fn=_cached_tree_texts):
            reference_paths.append(name)
            materials[f"reference/{name}"] = content
        materials.update(
            include_repo_instructions(
                repo, candidate_tree, changed_paths + reference_paths, tree_texts_fn=_cached_tree_texts
            )
        )

        excluded_generated: list[dict] = list(diff_metadata.get("excluded_generated") or [])
        diff_summary_for_prompt = ""
        if kind != PLAN_KIND:
            diff_summary_for_prompt = build_diff_summary_text(
                changed_paths,
                numstat,
                split_info,
                excluded_generated,
                max_entries=PROMPT_SUMMARY_MAX_ENTRIES,
                max_excluded=PROMPT_EXCLUDED_MAX_ENTRIES,
            )
            if len(changed_paths) > PROMPT_SUMMARY_MAX_ENTRIES or excluded_generated:
                full_summary = build_diff_summary_text(
                    changed_paths,
                    numstat,
                    split_info,
                    excluded_generated,
                    max_entries=None,
                    max_excluded=None,
                )
                if full_summary:
                    materials["diff-summary.md"] = full_summary + "\n"
            for relative, content in candidate_texts.items():
                materials[f"source/{relative}"] = content

        encoded_materials, material_hashes, material_entries, regular_inline_entries = encode_materials(materials)
        write_materials(run, encoded_materials)

        base_metadata: dict = {
            "kind": info["kind"],
            "followup": is_followup,
            "scope": scope,
            "candidate_files": changed_paths if kind != PLAN_KIND else [],
            "materials": material_entries,
        }
        if omitted_sources:
            base_metadata["omitted_sources"] = omitted_sources
        if excluded_generated:
            base_metadata["excluded_generated_count"] = len(excluded_generated)

        prompt, all_inlined, inline_prompt = _plan_prompt(
            product=product,
            kind=kind,
            roster=roster,
            is_followup=is_followup,
            no_inline=bool(getattr(args, "no_inline", False)),
            diff_summary_for_prompt=diff_summary_for_prompt,
            base_metadata=base_metadata,
            regular_inline_entries=regular_inline_entries,
        )

        _warn_prompt_limits(product, roster, prompt, reserve_path_margin=not all_inlined)

        if kind == PLAN_KIND:
            diff_bytes = len(encoded_materials.get("design.diff", b""))
        else:
            diff_key_for_size = "fix-diff.patch" if is_followup else "diff.patch"
            diff_bytes = len(encoded_materials.get(diff_key_for_size, b"")) + len(encoded_materials.get("staged-diff.patch", b""))
        prepare_seconds = round(time.monotonic() - prep_started, 2)

        encoded = prompt.encode("utf-8")
        write_text_atomic(run / "prompt.md", prompt)
        (run / "prompt.inline.md").unlink(missing_ok=True)
        if inline_prompt is not None:
            inline_encoded = inline_prompt.encode("utf-8")
            write_text_atomic(run / "prompt.inline.md", inline_prompt)
            info["inline_prompt_sha256"] = hashlib.sha256(inline_encoded).hexdigest()
        else:
            info.pop("inline_prompt_sha256", None)

        info.update(
            source=str(repo),
            scope=scope,
            source_repository=diff_metadata.get("repo", str(repo)),
            source_head=diff_metadata.get("source_head"),
            target_commit=diff_metadata.get("target_commit"),
            candidate_tree=diff_metadata.get("candidate_tree"),
            candidate_files=base_metadata["candidate_files"],
            prompt_sha256=hashlib.sha256(encoded).hexdigest(),
            materials=material_hashes,
            diff=diff_metadata,
            prepare_generation=int(info.get("prepare_generation", 0)) + 1,
            prepare_seconds=prepare_seconds,
            diff_bytes=diff_bytes,
            excluded_generated_count=len(excluded_generated),
            inline_mode=all_inlined,
            all_inlined=all_inlined,
        )
        info.pop("repo", None)
        info.pop("repo_snapshot", None)
        info.pop("repo_candidate_materials", None)
        write_json_atomic(run / "run.json", info)
        _print_prepare_summary(
            run=run,
            kind=kind,
            info=info,
            material_count=len(material_entries),
            inline_mode=all_inlined,
            prepare_seconds=prepare_seconds,
            scope=scope,
            changed_paths=changed_paths,
            diff_bytes=diff_bytes,
            excluded_generated_count=len(excluded_generated),
        )


def load_status_results(run: Path, team: list[str], digest: str) -> dict[str, dict]:
    results = {name: {"reviewer": name, "status": "pending"} for name in team}
    status_path = run / "status.json"
    if status_path.is_file():
        saved = json.loads(status_path.read_text(encoding="utf-8"))
        if not isinstance(saved, dict) or saved.get("prompt_sha256") != digest:
            raise ValueError("保存済みの結果と入力が一致しません")
        if saved.get("reviewers") != team:
            raise ValueError("保存済みの担当一覧が run.json と一致しません")
        for row in saved.get("results", []):
            if isinstance(row, dict) and row.get("reviewer") in results:
                results[row["reviewer"]] = row
    return results


def build_report(info: dict, team: list[str], digest: str, results: dict[str, dict]) -> dict:
    report = {
        key: info.get(key)
        for key in (
            "product",
            "kind",
            "source_repository",
            "source_head",
            "target_commit",
            "candidate_tree",
            "candidate_files",
            "scope",
        )
    }
    for metric_key in ("prepare_seconds", "diff_bytes", "excluded_generated_count", "inline_mode", "all_inlined"):
        if metric_key in info:
            report[metric_key] = info[metric_key]
    ordered = [results[name] for name in team]
    report.update(
        reviewers=team,
        diff_base=info.get("diff", {}).get("base"),
        prompt_sha256=digest,
        results=ordered,
        status=(
            "completed"
            if any(row["status"] == "completed" for row in ordered)
            and all(row["status"] in ("completed", "excluded") for row in ordered)
            else "incomplete"
        ),
    )
    return report


def print_summary(report: dict, status_path: Path) -> None:
    _engine_print_summary(report, status_path, hash_key="prompt_sha256")


def run_reviews(args: argparse.Namespace, *, resolved_effort: str | None = None) -> int:
    run, _ = run_path(args.run_dir)
    with lock_file(run / "run.lock", blocking=False):
        return run_selected(args, run, _load_run_info(run), resolved_effort=resolved_effort)


def _split_review_targets(product: str, targets: list[str]) -> tuple[list[str], list[str]]:
    return split_targets(product, targets, reviewer_model_fn=reviewer_model)


def run_selected(
    args: argparse.Namespace,
    run: Path,
    info: dict,
    *,
    resolved_effort: str | None = None,
) -> int:
    product = info["product"]
    prompt, digest, materials_dir = load_frozen_prompt(run, info)
    status_path = run / "status.json"
    team = frozen_roster(run, info)
    requested = list(dict.fromkeys(args.only or []))
    if requested and not set(requested) <= set(team):
        raise ValueError("担当は固定済み一覧の " + "・".join(team) + " から選んでください（担当を変える場合は new-run --team を使ってください）")

    targets = requested or team
    native_selected, cli_selected = _split_review_targets(product, targets)
    if (requested and native_selected) or not cli_selected:
        names = "・".join(native_selected or targets)
        if native_selected == [FOLLOWUP_NATIVE_REVIEWER] or targets == [FOLLOWUP_NATIVE_REVIEWER]:
            raise ValueError("root は Root と同じモデルの読み取り専用サブエージェント（followup-reviewer）で実行し、record で結果を記録してください")
        raise ValueError(f"{names} はネイティブのサブエージェントで実行し、record で結果を記録してください")
    if args.timeout is not None and args.timeout <= 0:
        raise ValueError("--timeout には 1 以上の整数（秒）を指定してください")

    with lock_file(run / "status.lock", blocking=True):
        results = load_status_results(run, team, digest)
        _, cli_all = _split_review_targets(product, team)
        pending_cli = [name for name in cli_selected if results[name]["status"] not in ("completed", "excluded")]
        effort = resolved_effort if resolved_effort is not None else resolve_requested_effort(product, args.effort)
        if pending_cli and not effort:
            raise ValueError("現在の Root の推論レベルを --effort で指定してください")
        for name in pending_cli:
            if results[name]["status"] == "pending":
                results[name] = {"reviewer": name, "status": "in_progress", "prompt_sha256": digest}
        report = build_report(info, team, digest, results)
        write_json_atomic(status_path, report)

    agy_pending = [name for name in pending_cli if reviewer_model(name, product)[0] == "agy"]
    agy_catalog = AgyCatalog(agy_pending, run, product=product)

    effective_root_model = args.root_model or info.get("root_model")
    all_inlined = bool(info.get("all_inlined", False))
    inline_prompt, inline_digest = (None, None) if all_inlined else load_frozen_inline_prompt(run, info)

    def _invoke_worker(name: str) -> dict:
        avail, cat_err = agy_catalog.available_for(name, effort, root_model=effective_root_model)
        provider, _ = reviewer_model(name, product)
        promoted = (
            not all_inlined
            and inline_prompt is not None
            and can_send_all_inlined(provider, inline_prompt, task_mode="review")
        )
        worker_prompt = inline_prompt if promoted else prompt
        worker_materials = None if (all_inlined or promoted) else materials_dir
        worker_allow_read = True if (all_inlined or promoted) else None
        row = invoke(
            name,
            worker_prompt,
            effort,
            run,
            avail,
            cat_err,
            product=product,
            materials_dir=worker_materials,
            root_model=effective_root_model,
            timeout=args.timeout,
            allow_read=worker_allow_read,
        )
        if promoted:
            row["inline_promoted"] = True
            row["inline_prompt_sha256"] = inline_digest
        return row

    def _on_worker_result(reviewer_name: str, row: dict) -> None:
        nonlocal results, report
        row["prompt_sha256"] = digest
        results, report = update_status(run, info, team, digest, {reviewer_name: row})

    execute_cli_workers(
        pending_cli,
        _invoke_worker,
        _on_worker_result,
        fallback_provider_model_fn=lambda name: reviewer_model(name, product),
    )

    print_summary(report, status_path)
    ran_ok = all(results[name]["status"] in ("completed", "excluded") for name in cli_all)
    return 0 if ran_ok else 1


def start_native(args: argparse.Namespace) -> int:
    run, info = run_path(args.run_dir)
    _, digest, _ = load_frozen_prompt(run, info)
    reviewer = args.reviewer
    with lock_file(run / "status.lock", blocking=True):
        team, results = _load_locked_reviewer_status(run, info, reviewer, digest)
        if results[reviewer]["status"] == "pending":
            results[reviewer] = {
                "reviewer": reviewer,
                "status": "in_progress",
                "started_at": datetime.now(timezone.utc).isoformat(),
                "prompt_sha256": digest,
            }
            write_json_atomic(run / "status.json", build_report(info, team, digest, results))
    print(f"{reviewer}: in_progress")
    return 0


def exclude_reviewer(args: argparse.Namespace) -> int:
    run, info = run_path(args.run_dir)
    _, digest, _ = load_frozen_prompt(run, info)
    reviewer = args.reviewer
    reason = args.reason.strip()
    if not reason:
        raise ValueError("--reason に除外理由を指定してください")
    status_path = run / "status.json"
    with lock_file(run / "status.lock", blocking=True):
        team, results = _load_locked_reviewer_status(run, info, reviewer, digest)
        cur_status = results[reviewer].get("status")
        if cur_status not in ("skipped_oversized", "failed", "unavailable"):
            raise ValueError(
                f"{reviewer} は現在の状態（{cur_status}）では除外できません（skipped_oversized / failed / unavailable のみ除外可能）"
            )
        results[reviewer] = {
            **results[reviewer],
            "reviewer": reviewer,
            "status": "excluded",
            "reason": reason,
            "prompt_sha256": digest,
        }
        report = build_report(info, team, digest, results)
        write_json_atomic(status_path, report)
    print_summary(report, status_path)
    return 0


def accept_raw_answer(args: argparse.Namespace) -> int:
    run, info = run_path(args.run_dir)
    _, digest, _ = load_frozen_prompt(run, info)
    reviewer = args.reviewer
    reason = args.reason.strip()
    if not reason:
        raise ValueError("--reason に受容理由を指定してください")
    status_path = run / "status.json"
    with lock_file(run / "status.lock", blocking=True):
        team, results = _load_locked_reviewer_status(run, info, reviewer, digest)
        prev_reason = str(results[reviewer].get("reason", ""))
        if "読み取り専用以外" in prev_reason:
            raise ValueError(f"{reviewer} は読み取り専用違反で失敗したため accept-raw できません")
        folder = run / reviewer
        raw_files = sorted(folder.glob("raw-answer.*.md"), key=_raw_attempt_num)
        if not raw_files:
            raise ValueError(f"{reviewer} に保全された生回答（raw-answer.*.md）が見つかりません")
        latest_raw = raw_files[-1]
        raw_content = latest_raw.read_text(encoding="utf-8")
        (folder / "answer.md").write_text(raw_content, encoding="utf-8")
        results[reviewer] = {
            **results[reviewer],
            "reviewer": reviewer,
            "status": "completed",
            "output_chars": len(raw_content),
            "accepted_raw_from": latest_raw.name,
            "accepted_raw_reason": reason,
            "accepted_from_failure": prev_reason,
            "prompt_sha256": digest,
        }
        results[reviewer].pop("reason", None)
        report = build_report(info, team, digest, results)
        write_json_atomic(status_path, report)
    print_summary(report, status_path)
    return 0


def _read_answer_input(answer_source: str) -> str:
    return read_answer_input(answer_source, read_stdin_fn=_read_stdin_utf8)


def record_native(args: argparse.Namespace) -> int:
    answer_source = getattr(args, "answer_file", None)
    validate_native_record_flags(bool(args.failed), answer_source)

    run, info = run_path(args.run_dir)
    product = info["product"]
    prompt, digest, _ = load_frozen_prompt(run, info)
    reviewer = args.reviewer
    provider, _ = reviewer_model(reviewer, product)
    if provider != "agent":
        raise ValueError(f"{reviewer} は外部 CLI 担当です。run で実行してください")
    if args.model and reviewer != FOLLOWUP_NATIVE_REVIEWER:
        raise ValueError("--model は再レビュー担当 root の記録時だけ指定してください")
    requested_effort = resolve_requested_effort(product, args.effort)
    if not requested_effort:
        raise ValueError("現在の Root の推論レベルを --effort で指定してください")
    planned = plan_reviewer_target(reviewer, product, requested_effort, root_model=args.model)

    status_path = run / "status.json"
    with lock_file(run / "status.lock", blocking=True):
        latest_info = _load_run_info(run)
        team, results = _load_locked_reviewer_status(run, latest_info, reviewer, digest)
        check_existing_completed_limits(product, results, prompt)

        prev_row = results.get(reviewer, {})
        idempotent_skip, status_fields = apply_native_answer_record(
            run,
            reviewer,
            role_label="担当",
            prev_row=prev_row,
            failed=bool(args.failed),
            reason=args.reason,
            default_fail_reason="ネイティブ担当のレビューが完了しませんでした",
            answer_source=answer_source,
            read_answer_fn=_read_answer_input,
            write_text_atomic_fn=write_text_atomic,
        )
        if idempotent_skip:
            report = build_report(latest_info, team, digest, results)
            print_summary(report, status_path)
            return 0

        prev_started_at = prev_row.get("started_at")
        row: dict = {
            **planned_row_fields(reviewer, planned, requested_effort, include_root_model=False),
            "effective_effort": planned.target.effort,
            "prompt_sha256": digest,
            **status_fields,
        }
        if isinstance(prev_started_at, str) and prev_started_at:
            try:
                started_dt = datetime.fromisoformat(prev_started_at)
                elapsed = (datetime.now(timezone.utc) - started_dt).total_seconds()
                if elapsed >= 0:
                    row["elapsed_seconds"] = round(elapsed, 1)
            except ValueError:
                pass

        results[reviewer] = row
        report = build_report(latest_info, team, digest, results)
        write_json_atomic(status_path, report)

    print_summary(report, status_path)
    return 0 if row["status"] == "completed" else 1


def exec_review(args: argparse.Namespace) -> int:
    product = resolve_product(args.product)
    kind = resolve_kind(args.kind)
    root_model = getattr(args, "root_model", None)
    setup = _resolve_run_setup(
        product, kind, args.slug, args.team, args.followup
    )
    roster = setup[3]

    is_followup = bool(args.followup)
    loaded_inputs = _load_exec_inputs(args, kind, is_followup=is_followup)

    # 外部 CLI 実行まで進む場合、run_dir 作成前に run 引数を検証する
    requested_only = list(dict.fromkeys(args.only or []))
    if requested_only and not set(requested_only) <= set(roster):
        raise ValueError("担当は " + "・".join(roster) + " から選んでください")
    targets = requested_only or roster
    native_targets, cli_targets = _split_review_targets(product, targets)
    will_run_cli = not args.prepare_only and bool(cli_targets)
    if not args.prepare_only and requested_only and native_targets:
        names = "・".join(native_targets)
        raise ValueError(f"{names} はネイティブ担当のため --only に指定できません（--prepare-only で準備後にネイティブ起動してください）")
    resolved_effort: str | None = None
    if will_run_cli:
        if args.timeout is not None and args.timeout <= 0:
            raise ValueError("--timeout には 1 以上の整数（秒）を指定してください")
        resolved_effort = resolve_requested_effort(product, args.effort)
        if not resolved_effort:
            raise ValueError("現在の Root の推論レベルを --effort で指定してください")

    run, _ = _create_run_dir(
        product, kind, args.slug, args.team, args.followup, root_model=root_model, loaded_inputs=loaded_inputs, setup=setup
    )
    try:
        args.run_dir = str(run)
        args.force = False
        prepare(args)
    except BaseException:
        committed = False
        try:
            saved = json.loads((run / "run.json").read_text(encoding="utf-8"))
            committed = bool(isinstance(saved, dict) and saved.get("prompt_sha256"))
        except Exception:
            committed = False
        if not committed:
            shutil.rmtree(run, ignore_errors=True)
        raise

    print(f"実行フォルダ: {run}")
    if args.prepare_only or not cli_targets:
        if native_targets:
            print(f"ネイティブ担当（{'・'.join(native_targets)}）は {run / 'prompt.md'} を渡して起動し、完了後に record で記録してください。")
        return 0

    def _retry_hint() -> str:
        cmd_parts = [_cli_label(), "run", shlex.quote(str(run))]
        for name in requested_only:
            cmd_parts.extend(["--only", shlex.quote(name)])
        if args.effort:
            cmd_parts.extend(["--effort", shlex.quote(args.effort)])
        if args.root_model:
            cmd_parts.extend(["--root-model", shlex.quote(args.root_model)])
        if args.timeout is not None:
            cmd_parts.extend(["--timeout", str(args.timeout)])
        return " ".join(cmd_parts)

    args.only = requested_only or None
    try:
        rc = run_reviews(args, resolved_effort=resolved_effort)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError, json.JSONDecodeError) as error:
        print(f"エラー: {error}", file=sys.stderr)
        print(f"再試行（未完了の担当のみ）: {_retry_hint()}")
        return 1
    if native_targets:
        print(f"ネイティブ担当（{'・'.join(native_targets)}）が未記録です。{run / 'prompt.md'} を渡して実行し record で記録してください。")
    if rc != 0:
        print(f"再試行（未完了の担当のみ）: {_retry_hint()}")
    return rc


def _resolve_run_setup(
    product: str,
    kind: str,
    slug: str,
    team: list[str] | None,
    followup: str | None,
) -> tuple[Path | None, dict | None, int, list[str]]:
    """slug・followup・担当一覧を検証して (previous, previous_info, followup_depth, roster) を返す。"""
    validate_slug(slug)
    previous: Path | None = None
    previous_info: dict | None = None
    followup_depth = 0
    if followup:
        previous, previous_info = run_path(followup, product=product, kind=kind)
        followup_depth = int(previous_info.get("followup_depth", 0)) + 1
        roster = select_followup_roster(previous, previous_info, team)
    elif team:
        roster = validate_roster(product, list(dict.fromkeys(team)))
    else:
        roster = validate_roster(product, reviewers(product, kind))
    return previous, previous_info, followup_depth, roster


def _create_run_dir(
    product: str,
    kind: str,
    slug: str,
    team: list[str] | None,
    followup: str | None,
    *,
    root_model: str | None = None,
    loaded_inputs: dict[str, str] | None = None,
    setup: tuple[Path | None, dict | None, int, list[str]] | None = None,
) -> tuple[Path, dict]:
    """実行フォルダ・run.json・初期入力ファイルを作成する（new-run / exec 共通）。"""
    previous, previous_info, followup_depth, roster = (
        setup if setup is not None else _resolve_run_setup(product, kind, slug, team, followup)
    )
    if previous is not None:
        max_depth = MAX_FOLLOWUP_DEPTH[kind]
        if followup_depth > max_depth:
            print(
                f"注: {kind} の再レビューの目安（{max_depth} 回）を超えて継続します（{followup_depth} 回目）。",
                file=sys.stderr,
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
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source": previous_info.get("source") if previous_info else None,
            "reviewers": roster,
            "followup_depth": followup_depth,
        }
        cleaned_root_model = root_model.strip() if isinstance(root_model, str) and root_model.strip() else None
        if cleaned_root_model is not None:
            info["root_model"] = cleaned_root_model
        if previous is not None:
            info["followup_of"] = str(previous)
        write_json_atomic(run / "run.json", info)

        if previous is not None:
            for name in REQUIRED_INPUTS[kind]:
                if loaded_inputs and name in loaded_inputs:
                    (run / name).write_text(loaded_inputs[name], encoding="utf-8")
                else:
                    prev_file = previous / name
                    if prev_file.is_file() and not prev_file.is_symlink():
                        (run / name).write_text(prev_file.read_text(encoding="utf-8"), encoding="utf-8")
                    else:
                        (run / name).write_text(INITIAL_TEMPLATES[kind][name], encoding="utf-8")
            fixes_text = loaded_inputs["fixes.md"] if (loaded_inputs and "fixes.md" in loaded_inputs) else FIXES_TEMPLATE
            (run / "fixes.md").write_text(fixes_text, encoding="utf-8")
        else:
            for name, content in INITIAL_TEMPLATES[kind].items():
                text = loaded_inputs[name] if (loaded_inputs and name in loaded_inputs) else content
                (run / name).write_text(text, encoding="utf-8")
    except BaseException:
        shutil.rmtree(run, ignore_errors=True)
        raise
    return run, info


def _reset_if_forced(run: Path, args: argparse.Namespace) -> None:
    if not getattr(args, "force", False):
        raise ValueError(
            "入力は準備済みです。開始前のやり直しは `prepare --force`、開始後の変更は `new-run` を使ってください"
        )
    with lock_file(run / "status.lock", blocking=True):
        status_path = run / "status.json"
        if status_path.is_file():
            saved = json.loads(status_path.read_text(encoding="utf-8"))
            started = [
                row.get("reviewer")
                for row in saved.get("results", [])
                if isinstance(row, dict) and row.get("status") not in (None, "pending")
            ]
            if started:
                raise ValueError(
                    f"すでに開始済みの担当（{'・'.join(started)}）があるため `prepare --force` できません。new-run からやり直してください"
                )
            status_path.unlink(missing_ok=True)


def _render_prompt(
    guidance: str,
    summary_section: str,
    meta_block: dict,
    *,
    inline_nonce: str | None = None,
    inline_block: str = "",
) -> str:
    inline_note, tool_note = render_prompt_notes(
        prompt_filename_label="prompt.md",
        materials_subject="レビュー資料",
        inline_nonce=inline_nonce,
    )
    body = (
        guidance
        + "\n\n"
        + inline_note
        + tool_note
        + "資料が不足する点は未確認とし、指摘がなければ確認した範囲を簡潔に示してください。"
        + summary_section
        + "\n\n<review-metadata>\n"
        + json.dumps(meta_block, ensure_ascii=False, indent=2)
        + "\n</review-metadata>\n"
    )
    if inline_block:
        body += "\n" + inline_block
    return body


def _plan_prompt(
    *,
    product: str,
    kind: str,
    roster: list[str],
    is_followup: bool,
    no_inline: bool,
    diff_summary_for_prompt: str,
    base_metadata: dict,
    regular_inline_entries: list[tuple[str, str]],
) -> tuple[str, bool, str | None]:
    """全量インライン / 非インライン (+ 外部 CLI 用全量インライン) を決定し (prompt, all_inlined, inline_prompt) を返す。"""
    guidance = prompt_template(kind, followup=is_followup, product=product)
    summary_section = f"\n\n{diff_summary_for_prompt}" if diff_summary_for_prompt else ""

    raw_bytes = sum(len(content.encode("utf-8")) for _, content in regular_inline_entries)
    full_inline_prompt: str | None = None
    if not no_inline and regular_inline_entries and raw_bytes <= INLINE_EXTERNAL_MAX_BYTES:
        nonce, block = build_inlined_materials_block(regular_inline_entries)
        full_inline_prompt = _render_prompt(
            guidance,
            summary_section,
            with_inlined_flags(base_metadata, all_inlined=True),
            inline_nonce=nonce,
            inline_block=block,
        )

    providers = [reviewer_model(name, product)[0] for name in roster]
    has_native = any(provider == "agent" for provider in providers)
    if (
        full_inline_prompt is not None
        and raw_bytes <= INLINE_MAX_BYTES
        and not (has_native and exceeds_native_inline_caps(full_inline_prompt))
        and all(can_send_all_inlined(provider, full_inline_prompt, task_mode="review") for provider in providers)
    ):
        return full_inline_prompt, True, None

    non_inline_prompt = _render_prompt(
        guidance,
        summary_section,
        with_inlined_flags(base_metadata, all_inlined=False),
    )
    inline_prompt: str | None = None
    if full_inline_prompt is not None and any(
        provider != "agent" and can_send_all_inlined(provider, full_inline_prompt, task_mode="review")
        for provider in providers
    ):
        inline_prompt = full_inline_prompt
    return non_inline_prompt, False, inline_prompt


def _warn_prompt_limits(product: str, roster: list[str], prompt: str, *, reserve_path_margin: bool = True) -> None:
    limit_errors = []
    for reviewer in roster:
        provider, _ = reviewer_model(reviewer, product)
        error = check_prompt_limit(provider, prompt, allow_read=True, reserve_path_margin=reserve_path_margin)
        if error:
            limit_errors.append(f"{reviewer}: {error}")
    if limit_errors:
        print(
            "警告: 一部の担当で入力が上限を超えています（実行時に skipped_oversized になります）:\n"
            + "\n".join(f"  - {e}" for e in limit_errors)
            + "\n対処: 対象を絞って `prepare --force` するか、明示判断で `exclude <run_dir> <担当> --reason ...` を使ってください。",
            file=sys.stderr,
        )


def _print_prepare_summary(
    *,
    run: Path,
    kind: str,
    info: dict,
    material_count: int,
    inline_mode: bool,
    prepare_seconds: float,
    scope: str,
    changed_paths: list[str],
    diff_bytes: int,
    excluded_generated_count: int,
) -> None:
    print(f"入力: {run / 'prompt.md'}")
    print(f"資材: {run / 'materials'} ({material_count} 件, inline={'on' if inline_mode else 'off'}, {prepare_seconds:.2f}s)")
    print(f"担当: {'・'.join(info['reviewers'])}")
    print(f"範囲: {scope}")
    if kind != PLAN_KIND:
        preview = ", ".join(changed_paths[:10]) + (f" ... (+{len(changed_paths) - 10}件)" if len(changed_paths) > 10 else "")
        extra = f", 自動除外生成物 {excluded_generated_count} 件" if excluded_generated_count else ""
        print(f"対象: {len(changed_paths)} ファイル ({diff_bytes:,}B{extra}): {preview}")
    print(f"SHA-256: {info['prompt_sha256']}")


def _load_exec_inputs(args: argparse.Namespace, kind: str, *, is_followup: bool) -> dict[str, str]:
    """exec サブコマンドの入力引数を run_dir 作成前に検証・読み込む。"""
    allowed_files = set(REQUIRED_INPUTS[kind])
    if is_followup:
        allowed_files.add("fixes.md")
    templates = {**INITIAL_TEMPLATES[kind], "fixes.md": FIXES_TEMPLATE}
    required = ("fixes.md",) if is_followup else REQUIRED_INPUTS[kind]
    return load_exec_file_inputs(
        args,
        _EXEC_INPUT_FIELDS,
        allowed_files=allowed_files,
        required_files=required,
        templates=templates,
        kind_label=f"{kind}（followup={is_followup}）",
        read_stdin_fn=_read_stdin_utf8,
    )


def _cli_label() -> str:
    return cli_label("review")


def _add_new_run_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--product", choices=PRODUCTS, help="対象製品（CLI 経由時は省略可）")
    parser.add_argument(
        "kind",
        choices=KIND_CHOICES,
        metavar="{plan,changes}",
        help="レビュー種別（plan: 設計レビュー / changes: 実装レビュー。新旧のスキル名も指定可）",
    )
    parser.add_argument("slug")
    parser.add_argument("--team", action="append", help="今回の担当を明示する（複数回指定可）")
    parser.add_argument("--root-model", help="現在の Root モデル名（Antigravity で指定。省略時は 4 段階の Gemini 既定扱い）")
    parser.add_argument("--followup", help="前回の実行フォルダから引き継ぐ")


def _add_prepare_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--cd", help="対象 checkout（既定: 現在の作業ディレクトリ）")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--base", help="比較する基準 ref")
    scope.add_argument("--commit", help="対象コミット")
    scope.add_argument("--uncommitted", action="store_true", help="HEAD からの未コミット差分だけを含める")
    parser.add_argument("--candidate-tree", help="承認済み候補 tree。worktree の tree と一致するか検証する")
    parser.add_argument("--source-head", help="工程開始時の HEAD。現在の HEAD と一致するか検証する")
    parser.add_argument("--path", action="append", default=[], help="差分と変更後コードに含める相対パス（複数回指定可）")
    parser.add_argument("--exclude-path", action="append", default=[], help="差分から除外する相対パス・glob パターン（複数回指定可）")
    parser.add_argument("--include-generated", action="store_true", help="生成物・ロックファイルの自動除外を無効化してすべて含める")
    parser.add_argument("--reference", action="append", default=[], help="固定入力に含める checkout 内の UTF-8 ファイル")
    parser.add_argument("--no-inline", action="store_true", help="小〜中規模資料の prompt.md 同梱を無効化する")


def _load_run_info(run: Path, product: str | None = None, kind: str | None = None) -> dict:
    info_file = run / "run.json"
    if not info_file.is_file():
        raise ValueError(f"実行フォルダではありません: {run}")
    info = json.loads(info_file.read_text(encoding="utf-8"))
    run_product = valid_product(info.get("product", ""))
    # 改名前の記録は元の保存場所で検証し、種別の比較だけ現行名に揃える。
    run_kind = info.get("kind", "")
    current_kind = valid_kind(run_kind)
    if product and run_product != product:
        raise ValueError(f"製品が一致しません: {run_product}")
    if kind and current_kind != kind:
        raise ValueError(f"スキルが一致しません: {run_kind}")
    expected = (ARTIFACTS / run_kind / run_product).resolve()
    if run.parent != expected:
        raise ValueError(f"実行フォルダは artifacts/{run_kind}/{run_product}/ 内に置いてください")
    return info


def _load_locked_reviewer_status(
    run: Path, info: dict, reviewer: str, digest: str
) -> tuple[list[str], dict[str, dict]]:
    team = frozen_roster(run, info)
    if reviewer not in team:
        raise ValueError("担当は固定済み一覧の " + "・".join(team) + " から選んでください")
    return team, load_status_results(run, team, digest)


def _raw_attempt_num(path: Path) -> int:
    match = re.fullmatch(r"raw-answer\.(\d+)\.md", path.name)
    return int(match.group(1)) if match else 0


def build_parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="全製品共通のレビュー入力固定・実行・記録ツール")
    sub = root.add_subparsers(dest="command", required=True)

    create = sub.add_parser("new-run", help="レビュー用の実行フォルダを作る")
    _add_new_run_args(create)
    create.set_defaults(func=new_run)

    prep = sub.add_parser("prepare", help="レビュー入力を一度だけ固定する")
    prep.add_argument("run_dir")
    _add_prepare_args(prep)
    prep.add_argument("--force", action="store_true", help="全担当が未開始（pending）の間だけ入力を上書き再生成する")
    prep.set_defaults(func=prepare)

    one = sub.add_parser("exec", help="実行フォルダ作成・入力固定・外部 CLI 実行を一括で行う", allow_abbrev=False)
    _add_new_run_args(one)
    one.add_argument("--requirements-file", help="requirements.md の読み込み元ファイル（- で標準入力）")
    one.add_argument("--design-file", help="design.md の読み込み元ファイル（- で標準入力）")
    one.add_argument("--fixes-file", help="fixes.md の読み込み元ファイル（- で標準入力、--followup 時）")
    _add_prepare_args(one)
    one.add_argument("--only", action="append", help="固定済み一覧から実行する外部 CLI 担当を絞る（複数回指定可）")
    one.add_argument("--effort", help="現在の Root の推論レベルを指定する")
    one.add_argument("--timeout", type=int, help="実行タイムアウト秒数（未指定時は内部ティア別の既定値）")
    one.add_argument("--prepare-only", action="store_true", help="実行フォルダ作成と入力固定までで終了する")
    one.set_defaults(func=exec_review)

    review = sub.add_parser("run", help="外部 CLI 担当を同じ入力で実行する")
    review.add_argument("run_dir")
    review.add_argument("--only", action="append", help="固定済み一覧から実行する担当を絞る（複数回指定可）")
    review.add_argument("--effort", help="現在の Root の推論レベルを指定する")
    review.add_argument("--root-model", help="現在の Root モデル名（ティア判定に使用。省略時は run.json 記録値または製品既定）")
    review.add_argument("--timeout", type=int, help="実行タイムアウト秒数（未指定時は内部ティア別の既定値）")
    review.set_defaults(func=run_reviews)

    rec = sub.add_parser("record", help="ネイティブサブエージェントのレビュー結果を記録する", allow_abbrev=False)
    rec.add_argument("run_dir")
    rec.add_argument("reviewer")
    rec.add_argument("--answer-file", help="レビュー回答を記述した UTF-8 ファイルパス（- で標準入力）")
    rec.add_argument("--failed", action="store_true", help="未完了・失敗として記録する")
    rec.add_argument("--reason", default="", help="失敗時の理由")
    rec.add_argument("--effort", help="現在の Root の推論レベルを指定する")
    rec.add_argument("--model", help="再レビュー担当 root を記録するときの Root モデル名")
    rec.set_defaults(func=record_native)

    st = sub.add_parser("start", help="ネイティブ担当への引き渡し前に開始状態（in_progress）を記録する")
    st.add_argument("run_dir")
    st.add_argument("reviewer")
    st.set_defaults(func=start_native)

    excl = sub.add_parser("exclude", help="上限超過などの担当を理由付きで明示除外する")
    excl.add_argument("run_dir")
    excl.add_argument("reviewer")
    excl.add_argument("--reason", required=True, help="除外理由")
    excl.set_defaults(func=exclude_reviewer)

    acc = sub.add_parser("accept-raw", help="事後検証で失敗し保全された生回答を理由付きで明示受容する")
    acc.add_argument("run_dir")
    acc.add_argument("reviewer")
    acc.add_argument("--reason", required=True, help="受容理由")
    acc.set_defaults(func=accept_raw_answer)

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
