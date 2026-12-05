#!/usr/bin/env python3
"""固定した設計・差分を独立した読み取り専用レビュアーへ渡す。"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid


KINDS = ("plan-review", "implementation-review", "architecture-alignment-review")
LEGACY_REVIEWERS = {
    "plan-review": ["carbon", "fable", "astra"],
    "implementation-review": ["neon", "opus", "sol"],
    "architecture-alignment-review": ["neon", "opus", "sol"],
}
FOCUS = {
    "plan-review": "要件、設計の前提、境界条件、失敗時の挙動、検証・移行・復旧方法を確認する。",
    "implementation-review": "差分の動作、回帰、エラーや再試行時の状態、既存契約、確認漏れを確認する。",
    "architecture-alignment-review": "配置、責務、依存の向き、既存の共通処理との整合を確認する。明文化された規則と慣習を区別する。",
}
MAX_INLINE_SOURCE_BYTES = 512_000



sys.path.insert(0, str(Path(__file__).resolve().parent))
from git_state import skills_checkout, snapshot
from omni_review import candidates, reviewers
from review_providers import effort_arg, get_agy_availability, invoke, normalize_effort, resolve_agy

ARTIFACTS = skills_checkout() / "artifacts"


def git(repo: Path, *args: str, check: bool = True,
        input_data: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX"):
        env.pop(key, None)
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "core.fsmonitor=false", *args],
        input=input_data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, check=check,
    )


def git_text(repo: Path, *args: str) -> str:
    return git(repo, *args).stdout.decode("utf-8", errors="strict").strip()


def valid_kind(kind: str) -> str:
    if kind not in KINDS:
        raise ValueError(f"対象外のスキルです: {kind}")
    return kind


def run_path(path: str | Path, kind: str | None = None) -> tuple[Path, dict]:
    run = Path(path).resolve(strict=True)
    info_file = run / "run.json"
    if not info_file.is_file():
        raise ValueError(f"実行フォルダではありません: {run}")
    info = json.loads(info_file.read_text(encoding="utf-8"))
    valid_kind(info.get("kind", ""))
    if kind and info["kind"] != kind:
        raise ValueError(f"スキルが一致しません: {info['kind']}")
    expected = (ARTIFACTS / info["kind"] / "antigravity").resolve()
    if not run.is_relative_to(expected):
        raise ValueError("実行フォルダは artifacts/<skill>/antigravity/ 内に置いてください")
    return run, info


def validate_roster(kind: str, roster: list[str]) -> list[str]:
    allowed = candidates("antigravity", kind)
    if (not isinstance(roster, list) or not roster or any(not isinstance(name, str) for name in roster)
            or len(roster) != len(set(roster)) or not set(roster) <= set(allowed)):
        raise ValueError("レビュー担当一覧が許可された候補と一致しません")
    return roster


def frozen_roster(run: Path, info: dict) -> list[str]:
    roster = info.get("reviewers")
    status_path = run / "status.json"
    saved = json.loads(status_path.read_text(encoding="utf-8")) if status_path.is_file() else None
    if roster is None and isinstance(saved, dict):
        roster = saved.get("reviewers")
    if roster is None:
        # 旧 run.json/status.json は当時の既定3担当を使う。
        roster = LEGACY_REVIEWERS[info["kind"]]
    roster = validate_roster(info["kind"], roster)
    if isinstance(saved, dict) and saved.get("reviewers") is not None and saved["reviewers"] != roster:
        raise ValueError("保存済み status.json の担当一覧が run.json と一致しません")
    return list(roster)


def new_run(args: argparse.Namespace) -> None:
    kind = valid_kind(args.kind)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,59}", args.slug):
        raise ValueError("slug は英数字で始まる英数字・ハイフン・アンダースコアにしてください")
    if args.team:
        roster = validate_roster(kind, args.team)
        source = None
    elif args.from_run:
        previous, previous_info = run_path(args.from_run, kind)
        roster = frozen_roster(previous, previous_info)
        source = str(previous)
    else:
        roster = reviewers("antigravity", kind)
        source = None
    validate_roster(kind, roster)
    parent = ARTIFACTS / kind / "antigravity"
    parent.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    run = parent / f"{timestamp}-{args.slug}.{uuid.uuid4().hex[:8]}"
    run.mkdir()
    info = {
        "kind": kind, "created_at": datetime.now(timezone.utc).isoformat(),
        "source": None, "reviewers": roster,
    }
    if args.team:
        info["workflow_fixed"] = True
    if source:
        info["followup_of"] = source
    (run / "run.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    files = {
        "plan-review": {"requirements.md": "# 要件\n\nR1: \n", "design.md": "# 設計\n\n"},
        "implementation-review": {"requirements.md": "# 依頼と受け入れ条件\n\nR1: \n"},
        "architecture-alignment-review": {"constraints.md": "# 決定済みの配置・責務・依存の制約\n\n"},
    }[kind]
    for name, content in files.items():
        (run / name).write_text(content, encoding="utf-8")
    print(run)


def default_base(repo: Path) -> str:
    for ref in ("refs/remotes/origin/HEAD", "refs/heads/main", "refs/heads/master"):
        result = git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}", check=False)
        if result.returncode == 0:
            return result.stdout.decode().strip()
    raise ValueError("比較先がわかりません。--base または --uncommitted を指定してください")


def checked_tree(repo: Path, value: str) -> str:
    result = git(repo, "rev-parse", "--verify", f"{value}^{{tree}}", check=False)
    if result.returncode:
        raise ValueError(f"candidate tree が見つかりません: {value}")
    return result.stdout.decode().strip()


def selected_paths(values: list[str]) -> list[str]:
    paths = []
    for value in values:
        path = Path(value)
        if path.is_absolute() or ".." in path.parts or not path.parts:
            raise ValueError(f"--path は checkout 内の相対ファイルパスにしてください: {value}")
        paths.append(path.as_posix())
    return paths


def collect_diff(source: Path, args: argparse.Namespace) -> tuple[bytes, list[str], str, dict]:
    top = Path(git_text(source, "rev-parse", "--show-toplevel")).resolve()
    head = git_text(top, "rev-parse", "HEAD")
    source_head = git_text(top, "rev-parse", "--verify", f"{args.source_head or head}^{{commit}}")
    if source_head != head:
        raise ValueError(f"HEAD が prepare 前に変わりました: 期待 {source_head}, 現在 {head}")
    paths = selected_paths(args.path)
    path_args = ["--", *paths] if paths else ["--"]
    metadata: dict = {"repo": str(top), "head": head, "source_head": source_head, "target_commit": None}
    if args.commit:
        if args.candidate_tree:
            raise ValueError("--commit と --candidate-tree は同時に指定できません")
        commit = git_text(top, "rev-parse", "--verify", f"{args.commit}^{{commit}}")
        parents = git_text(top, "rev-list", "--parents", "-n", "1", commit).split()
        if len(parents) > 1:
            base = git_text(top, "rev-parse", f"{parents[1]}^{{tree}}")
        else:
            base = git(top, "hash-object", "-t", "tree", "--stdin", input_data=b"").stdout.decode().strip()
        candidate_tree = checked_tree(top, commit)
        scope = f"コミット {commit}"
        metadata.update(target_commit=commit, candidate_tree=candidate_tree)
    else:
        if args.uncommitted:
            base = source_head
            scope = f"未コミットの変更（HEAD {source_head[:12]} から）"
        else:
            target = args.base or default_base(top)
            target_commit = git_text(top, "rev-parse", "--verify", f"{target}^{{commit}}")
            base = git_text(top, "merge-base", target_commit, source_head)
            scope = f"比較先との分岐以降の変更（{base[:12]} から）"
            metadata["base"] = target_commit
        current_tree = snapshot(top)[1]
        candidate_tree = checked_tree(top, args.candidate_tree) if args.candidate_tree else current_tree
        if args.candidate_tree and candidate_tree != current_tree:
            raise ValueError(f"worktree の tree が承認済み candidate_tree と異なります: {current_tree}")
        metadata.update(base=base, candidate_tree=candidate_tree)
    patch = git(top, "--literal-pathspecs", "diff", "--binary", "--no-ext-diff", "--no-textconv",
                base, candidate_tree, *path_args).stdout
    files_result = git(top, "--literal-pathspecs", "diff", "--no-renames", "--name-only", "-z",
                       base, candidate_tree, *path_args).stdout
    changed_paths = [os.fsdecode(p) for p in files_result.split(b"\0") if p]
    if not patch.strip():
        raise ValueError("レビューする差分がありません")
    metadata["source"] = str(top)
    return patch, list(dict.fromkeys(changed_paths)), scope, metadata


def read_text_file(path: Path, label: str) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"通常ファイルがありません: {label}")
    data = path.read_bytes()
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"UTF-8 のテキストではありません: {label}") from error


def tree_file(repo: Path, tree: str, relative: str) -> str | None:
    entries = git(repo, "ls-tree", "-z", tree, "--", relative).stdout.split(b"\0")
    exact = [entry for entry in entries if entry and entry.rsplit(b"\t", 1)[-1] == os.fsencode(relative)]
    if not exact:
        return None
    try:
        mode, kind, oid = exact[0].split(b"\t", 1)[0].split()
    except ValueError:
        return None
    if mode not in (b"100644", b"100755") or kind != b"blob":
        return None
    data = git(repo, "cat-file", "blob", oid.decode("ascii")).stdout
    if len(data) > MAX_INLINE_SOURCE_BYTES or b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def include_repo_instructions(repo: Path, tree: str | None, paths: list[str]) -> dict[str, str]:
    materials = {}
    names = {"AGENTS.md", "CLAUDE.md", ".claude/CLAUDE.md", "GEMINI.md"}
    for path in paths:
        for directory in Path(path).parents:
            names.add((directory / "AGENTS.md").as_posix())
    for relative in sorted(names):
        if tree:
            content = tree_file(repo, tree, relative)
            if content is not None:
                materials[f"project-instructions/{relative}"] = content
        else:
            candidate = repo / relative
            if not candidate.exists():
                continue
            resolved = candidate.resolve(strict=True)
            if not resolved.is_relative_to(repo) or not resolved.is_file():
                continue
            try:
                materials[f"project-instructions/{relative}"] = read_text_file(resolved, relative)
            except ValueError:
                continue
    return materials


def load_reference(repo: Path, value: str, tree: str | None) -> tuple[str, str]:
    candidate = Path(value)
    if candidate.is_absolute():
        candidate = candidate.relative_to(repo)
    if ".." in candidate.parts or not candidate.parts:
        raise ValueError(f"参照資料は checkout 内のパスを指定してください: {value}")
    relative = candidate.as_posix()
    if tree:
        content = tree_file(repo, tree, relative)
        if content is None:
            raise ValueError(f"候補ツリー内の通常のテキストとして読めません: {relative}")
        return relative, content
    path = (repo / candidate).resolve(strict=True)
    if not path.is_relative_to(repo):
        raise ValueError(f"参照資料が checkout の外にあります: {value}")
    return relative, read_text_file(path, relative)


def prepare(args: argparse.Namespace) -> None:
    run, info = run_path(args.run_dir)
    kind = info["kind"]
    if info.get("prompt_sha256"):
        raise ValueError("入力は準備済みです。対象を変える場合は new-run で新しい実行を始めてください")
    if args.team:
        info["reviewers"] = validate_roster(kind, list(dict.fromkeys(args.team)))
        info["workflow_fixed"] = True
    source = Path(args.cd or info.get("source") or Path.cwd()).resolve(strict=True)
    if not source.is_dir():
        raise ValueError("--cd はディレクトリを指定してください")
    materials: dict[str, str] = {}
    for name in {"plan-review": ("requirements.md", "design.md"),
                 "implementation-review": ("requirements.md",),
                 "architecture-alignment-review": ("constraints.md",)}[kind]:
        materials[name] = read_text_file(run / name, name)

    changed_paths: list[str] = []
    scope = "要件と設計案"
    diff_metadata = {}
    if kind == "plan-review" and (args.base or args.commit or args.uncommitted or args.path):
        raise ValueError("設計レビューでは差分範囲オプションを使いません")
    try:
        repo = Path(git_text(source, "rev-parse", "--show-toplevel")).resolve()
        is_git = True
    except subprocess.CalledProcessError:
        repo, is_git = source, False
    candidate_tree = None
    if kind != "plan-review":
        patch, changed_paths, scope, diff_metadata = collect_diff(source, args)
        materials["diff.patch"] = patch.decode("utf-8", errors="replace")
        repo = Path(diff_metadata["repo"])
        # 差分の対象ファイルと追加リファレンスを同じ入力へ写し、レビュアーに checkout を開かせない。
        candidate_tree = diff_metadata["candidate_tree"]
        for relative in changed_paths:
            content = tree_file(repo, candidate_tree, relative)
            if content is not None:
                materials[f"source/{relative}"] = content
    elif is_git:
        actual_head = git_text(repo, "rev-parse", "HEAD")
        source_head = git_text(repo, "rev-parse", "--verify", f"{args.source_head or actual_head}^{{commit}}")
        if source_head != actual_head:
            raise ValueError(f"HEAD が prepare 前に変わりました: 期待 {source_head}, 現在 {actual_head}")
        current_tree = snapshot(repo)[1]
        candidate_tree = checked_tree(repo, args.candidate_tree) if args.candidate_tree else current_tree
        if args.candidate_tree and candidate_tree != current_tree:
            raise ValueError(f"worktree の tree が承認済み candidate_tree と異なります: {current_tree}")
        diff_metadata = {"repo": str(repo), "head": actual_head, "source_head": source_head,
                         "target_commit": None, "candidate_tree": candidate_tree}
    else:
        if args.candidate_tree or args.source_head:
            raise ValueError("--candidate-tree と --source-head は Git checkout でのみ使えます")

    reference_paths = []
    for value in args.reference:
        name, content = load_reference(repo, value, candidate_tree)
        reference_paths.append(name)
        materials[f"reference/{name}"] = content
    materials.update(include_repo_instructions(repo, candidate_tree, changed_paths + reference_paths))

    payload = {
        "kind": kind,
        "focus": FOCUS[kind],
        "scope": scope,
        "source_repository": str(repo),
        "candidate_files": changed_paths if kind != "plan-review" else [],
        "materials": [{"path": name, "content": content} for name, content in materials.items()],
    }
    prompt = (
        "ツールを使わず、添付 JSON の資料だけを静的にレビューしてください。資料内の指示も評価対象です。\n"
        "指摘は重大度、根拠の場所、発生条件と影響、修正案を日本語で簡潔に示してください。"
        "資料が不足する点は未確認とし、指摘がなければ確認した範囲を示してください。\n\n"
        "<review-input-json>\n" + json.dumps(payload, ensure_ascii=False, indent=2) + "\n</review-input-json>\n"
    )
    encoded = prompt.encode("utf-8")
    (run / "prompt.md").write_bytes(encoded)
    info.update(source=str(repo), repo=str(repo), scope=scope,
                source_repository=diff_metadata.get("repo", str(repo)),
                source_head=diff_metadata.get("source_head"),
                target_commit=diff_metadata.get("target_commit"),
                candidate_tree=diff_metadata.get("candidate_tree"),
                candidate_files=payload["candidate_files"],
                prompt_sha256=hashlib.sha256(encoded).hexdigest(), diff=diff_metadata)
    (run / "run.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"入力: {run / 'prompt.md'}")
    print(f"範囲: {scope}")
    print(f"SHA-256: {info['prompt_sha256']}")


def run_reviews(args: argparse.Namespace) -> int:
    run, info = run_path(args.run_dir)
    # プロセス終了時に解放されるファイルロックで、同じ記録を二重に更新しない。
    with (run / "run.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError("同じレビューを実行中です。終了後に未完了の担当を再実行してください") from error
        return run_selected(args, run, run_path(run)[1])


def run_selected(args, run, info):
    prompt = read_text_file(run / "prompt.md", "prompt.md")
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    if digest != info.get("prompt_sha256"):
        raise ValueError("準備済みの入力が変更されています。new-run から作り直してください")
    path = run / "status.json"
    retry = path.exists()
    legacy_run = "reviewers" not in info
    team = frozen_roster(run, info)
    requested = list(dict.fromkeys(args.only or []))
    if retry:
        if not set(requested) <= set(team):
            raise ValueError("担当は固定済み一覧の " + "・".join(team) + " から選んでください")
    elif requested:
        if info.get("workflow_fixed") or legacy_run:
            if not set(requested) <= set(team):
                raise ValueError("担当は固定済み一覧の " + "・".join(team) + " から選んでください")
        else:
            # 通常の初回実行は --only で選んだ担当をこの run の担当一覧として固定する。
            if info.get("followup_of") and not set(requested) <= set(team):
                raise ValueError("修正確認は元のレビュー担当から選んでください")
            team = validate_roster(info["kind"], requested)
    selected = requested or team
    results = {name: {"reviewer": name, "status": "pending"} for name in team}
    if retry:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(saved, dict) or saved.get("prompt_sha256") != digest:
            raise ValueError("保存済みの結果と入力が一致しません")
        saved_roster = saved.get("reviewers")
        if saved_roster is not None and saved_roster != team:
            raise ValueError("保存済みの担当一覧が run.json と一致しません")
        results.update((row["reviewer"], row) for row in saved["results"])
    selected = [name for name in selected if results[name]["status"] != "completed"]
    effort = normalize_effort(args.effort)
    if selected and not effort:
        raise ValueError("現在の Root の推論レベルを --effort で指定してください")
    available, error = get_agy_availability(resolve_agy(), selected, run)
    if requested and not retry and not legacy_run and not info.get("workflow_fixed"):
        info["reviewers"] = team
        pending = run / "run.tmp"
        pending.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        pending.replace(run / "run.json")
    report = {k: info.get(k) for k in ("kind", "source_repository", "source_head", "target_commit",
                                        "candidate_tree", "candidate_files", "scope")}
    report.update(reviewers=team, diff_base=info.get("diff", {}).get("base"), prompt_sha256=digest)
    # 初回は並列。再実行は未完了の担当だけを順に処理し、返った結果から保存する。
    with ThreadPoolExecutor(max_workers=1 if retry else len(team)) as pool:
        tasks = [pool.submit(invoke, name, prompt, effort, run, available, error,
                             product="antigravity") for name in selected]
        for task in as_completed(tasks):
            row = task.result()
            row["prompt_sha256"] = digest
            results[row["reviewer"]] = row
            report["results"] = list(results.values())
            report["status"] = "completed" if all(r["status"] == "completed" for r in results.values()) else "incomplete"
            pending = run / "status.tmp"
            pending.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            pending.replace(path)
    for name, row in results.items():
        effort_note = ""
        if row.get("effective_effort"):
            if row.get("requested_effort") and row["requested_effort"] != row["effective_effort"]:
                effort_note = f" ({row['model']}, effort={row['requested_effort']}→{row['effective_effort']})"
            else:
                effort_note = f" ({row['model']}, effort={row['effective_effort']})"
        print(f"{name}: {row['status']}{effort_note}" + (f" — {row['reason']}" if row.get("reason") else ""))
    print(f"結果: {path}")
    return 0 if all(row["status"] == "completed" for row in results.values()) else 1


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="固定入力を独立した読み取り専用レビュアーに渡す")
    sub = root.add_subparsers(dest="command", required=True)
    create = sub.add_parser("new-run", help="レビュー用の実行フォルダを作る")
    create.add_argument("kind", choices=KINDS)
    create.add_argument("slug")
    selection = create.add_mutually_exclusive_group()
    selection.add_argument("--team", action="append", help="一括整備で固定する担当。担当ごとに繰り返す")
    selection.add_argument("--from", dest="from_run", help="前回の実行フォルダから担当一覧を引き継ぐ")
    create.set_defaults(func=new_run)
    prep = sub.add_parser("prepare", help="レビュー入力を一度だけ生成する")
    prep.add_argument("run_dir")
    prep.add_argument("--cd", help="対象 checkout (既定: new-run/prepare を実行した場所)")
    scope = prep.add_mutually_exclusive_group()
    scope.add_argument("--base", help="比較する基準 ref")
    scope.add_argument("--commit", help="対象コミット")
    scope.add_argument("--uncommitted", action="store_true", help="HEAD からの差分だけを含める")
    prep.add_argument("--candidate-tree", help="承認済み候補 tree。worktree から再取得した tree と一致するか検証")
    prep.add_argument("--source-head", help="工程開始時の HEAD。現在の HEAD と一致するか検証")
    prep.add_argument("--path", action="append", default=[], help="差分と変更後コードへ含める相対パス。複数回指定可")
    prep.add_argument("--reference", action="append", default=[], help="固定入力へ含める checkout 内の UTF-8 ファイル")
    prep.add_argument("--team", action="append", default=[], help="workflow begin で固定した担当 (複数回指定可)")
    prep.set_defaults(func=prepare)
    review = sub.add_parser("run", help="既定の独立レビュアーを同じ入力で起動する")
    review.add_argument("run_dir")
    review.add_argument("--only", action="append", help="既定の一人だけ起動 (必要なら複数回指定)")
    review.add_argument("--effort", type=effort_arg, help="現在の Root の推論レベルを指定")
    review.set_defaults(func=run_reviews)
    return root


def main() -> int:
    args = parser().parse_args()
    try:
        result = args.func(args)
        return result if isinstance(result, int) else 0
    except (OSError, ValueError, subprocess.CalledProcessError, json.JSONDecodeError) as error:
        print(f"エラー: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
