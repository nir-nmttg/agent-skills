#!/usr/bin/env python3
"""工程と Git のチェックポイントを記録する。"""
import argparse
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import mkdtemp

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from git_state import skills_checkout, git, repository, rev, snapshot

RUN_ROOT = skills_checkout() / "artifacts" / "codebase-cleanup-workflow"
CLIENTS = {"codex", "antigravity"}


def runs_for(client):
    if client not in CLIENTS:
        raise ValueError(f"未対応の製品です: {client}")
    return RUN_ROOT / client
STEPS = (
    "architecture-alignment-refactor",
    "overengineering-refactor",
    "code-structure-refactor",
    "test-suite-refactor",
    "code-order-refactor",
    "docs-align-with-code",
)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(run, state):
    temporary = run / "progress.tmp"
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(run / "progress.json")


def current_branch(repo):
    return git(repo, "branch", "--show-current").decode().strip()


def common_dir(repo):
    return Path(os.fsdecode(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip(b"\n")))


def paths_from(data):
    return {os.fsdecode(path) for path in data.split(b"\0") if path}


def changed_paths(repo):
    status = git(repo, "status", "--porcelain=v1", "--untracked-files=all", "--no-renames", "-z")
    return {os.fsdecode(entry[3:]) for entry in status.split(b"\0") if entry}


def staged_paths(repo):
    return paths_from(git(repo, "diff", "--cached", "--no-renames", "--name-only", "-z"))


def unstaged_paths(repo):
    return paths_from(git(repo, "diff", "--no-renames", "--name-only", "-z"))


def require_clean(repo):
    if changed_paths(repo):
        raise ValueError("未コミットの変更があります。変更を保存するか別の作業場所を指定してください")


def selected_steps(value):
    parts = value.split(",")
    if any(part not in ("1", "2", "3", "4", "5", "6") for part in parts) or len(parts) != len(set(parts)):
        raise argparse.ArgumentTypeError("--steps は重複しない 1〜6 の番号をカンマで区切って指定してください")
    return sorted(map(int, parts))


def start(args):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,59}", args.slug):
        raise ValueError("名前は英数字から始まる 60 文字以内の英数字・ハイフン・アンダースコアを指定してください")
    repo = repository(args.cd)
    require_clean(repo)
    head = rev(repo, "HEAD")
    runs_for(args.client).mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    run = Path(mkdtemp(prefix=f"{stamp}-{args.slug}.", dir=runs_for(args.client)))
    name = f"{args.client}/codebase-cleanup/{run.name}"
    state = {
        "repo": str(repo), "git_common_dir": str(common_dir(repo)), "client": args.client,
        "source_branch": current_branch(repo), "branch": name, "start_head": head, "head": head,
        "baseline": None, "active": None,
        "steps": {str(number): {"name": STEPS[number - 1], "status": "未着手"} for number in args.steps},
    }
    save(run, state)
    try:
        git(repo, "switch", "--quiet", "-c", name, head)
    except subprocess.CalledProcessError:
        if current_branch(repo) == name:
            print(f"作業ブランチの切り替え途中で失敗しました。記録: {run}", file=sys.stderr)
        else:
            (run / "progress.json").unlink()
            run.rmdir()
        raise
    print(run)


def verified_repo(state):
    repo = Path(state["repo"])
    if repository(repo) != repo or str(common_dir(repo)) != state["git_common_dir"]:
        raise ValueError("開始時と同じリポジトリ・作業場所を確認できません")
    if current_branch(repo) != state["branch"]:
        raise ValueError(f"作業場所を開始時のブランチ {state['branch']} に戻してから再開してください")
    return repo


def active_step(state):
    if state["active"] is None:
        raise ValueError("進行中の工程がありません。先に begin で工程を選んでください")
    return state["steps"][state["active"]]


def record_commit(run, state, step, head):
    step.pop("ready")
    step["status"] = "完了（未レビュー）" if step["review"] == "unavailable" else "完了"
    step["commit"] = head
    state.update(head=head, active=None)
    save(run, state)
    print(f"{step['name']} を記録しました ({head[:12]})")


def reconcile_commit(run, repo, state):
    head = rev(repo, "HEAD")
    if head == state["head"]:
        return
    message = "作業ブランチに記録外のコミットがあります。差分と進捗を確認してください"
    if state["active"] is None:
        raise ValueError(message)
    step = active_step(state)
    approved = step.get("candidate")
    if not approved or not step.get("ready"):
        raise ValueError(message)
    parents = git(repo, "rev-list", "--parents", "-n", "1", "HEAD").decode().split()
    if parents != [head, state["head"]] or rev(repo, "HEAD^{tree}") != approved["tree"]:
        raise ValueError(message)
    require_clean(repo)
    record_commit(run, state, step, head)


def read_checks(path, tree=None):
    checks = read_json(path)
    if tree is not None:
        if not isinstance(checks, dict) or checks.get("tree") != tree:
            raise ValueError("検証結果の tree が記録した候補と一致しません")
        checks = checks.get("checks")
    if not isinstance(checks, dict):
        raise ValueError("検証結果はコマンドと実行条件をキーにした JSON オブジェクトで指定してください")
    for label, result in checks.items():
        if not isinstance(result, dict) or not label.strip() or result.get("status") not in (
            "passed", "failed", "unavailable",
        ):
            raise ValueError(f"検証結果が不正です ({label})")
        if result["status"] == "failed":
            failures = result.get("failures")
            if not isinstance(failures, list) or not failures or any(
                not isinstance(item, str) or not item.strip() for item in failures
            ):
                raise ValueError(f"失敗した検証には失敗を比較できる failures を記録してください ({label})")
        if result["status"] == "unavailable":
            reason = result.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError(f"実行不能の理由を記録してください ({label})")
    return checks


def baseline(args, repo, state):
    require_clean(repo)
    if state["baseline"] is not None or state["active"] is not None or state["head"] != state["start_head"]:
        raise ValueError("変更前の確認結果は開始時に一度だけ記録します")
    state["baseline"] = read_checks(args.checks)
    save(args.run_dir, state)


def begin(args, repo, state):
    require_clean(repo)
    if state["baseline"] is None:
        raise ValueError("先に baseline で変更前の確認結果を記録してください")
    if state["active"] is not None:
        raise ValueError("進行中の工程があります。resume で確認してください")
    next_step = next((number for number, step in state["steps"].items() if step["status"] == "未着手"), None)
    if next_step != str(args.step):
        raise ValueError(f"次に選べる工程は {next_step or 'ありません'}")
    required_checks = list(dict.fromkeys(args.check if args.check is not None else state["baseline"]))
    state["steps"][next_step].update(
        status="作業中", start_head=state["head"], required_checks=required_checks,
    )
    state["active"] = next_step
    save(args.run_dir, state)


def new_failures(baseline_checks, checks):
    failures = []
    for key, result in checks.items():
        if result["status"] == "failed":
            before = baseline_checks.get(key, {})
            known = before.get("failures", ()) if before.get("status") == "failed" else ()
            failures.extend(f"{key}: {item}" for item in sorted(set(result["failures"]) - set(known)))
    return failures


def mark_without_commit(run, state, step, status, note):
    state["active"] = None
    step.update(status=status, note=note)
    step.pop("candidate", None)
    step.pop("ready", None)
    save(run, state)


def staged_candidate(repo, head, paths):
    if changed_paths(repo) != paths or staged_paths(repo) != paths or unstaged_paths(repo):
        raise ValueError("指定パスとステージ内容が一致しないか、未ステージの変更があります。差分を確認してください")
    staged, working = snapshot(repo)
    actual = paths_from(git(repo, "diff", "--name-only", "--no-renames", "-z", head, staged, "--"))
    if actual != paths:
        raise ValueError("記録中にステージ範囲が変わりました。差分を確認してください")
    return {"paths": sorted(paths), "tree": staged, "working": working}


def candidate(args, repo, state):
    step = active_step(state)
    step.update(candidate=staged_candidate(repo, state["head"], set(args.path)), ready=False)
    for key in ("checks", "review", "review_record", "note"):
        step.pop(key, None)
    save(args.run_dir, state)
    print(step["candidate"]["tree"])


def check_review(record, client, repo, head, approved):
    report = record.resolve(strict=True)
    if client == "antigravity":
        if not report.is_file() or report.name != "status.json":
            raise ValueError("Antigravityでは3人のレビューstatus.jsonを指定してください")
        review = read_json(report)
        expected = {
            "kind": "implementation-review", "status": "completed",
            "source_repository": str(repo), "source_head": head, "diff_base": head,
            "target_commit": None, "candidate_tree": approved["tree"],
        }
        if not isinstance(review, dict):
            raise ValueError("レビュー結果の対象が工程で記録した候補と一致しません")
        mismatched = [key for key, value in expected.items() if review.get(key) != value]
        if "target_commit" not in review or mismatched:
            raise ValueError("レビュー結果の対象が工程で記録した候補と一致しません: " + ", ".join(mismatched))
        prompt_hash = review.get("prompt_sha256")
        if not isinstance(prompt_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", prompt_hash):
            raise ValueError("3人のレビューで共有した入力のSHA-256がありません")
        candidate_files = review.get("candidate_files")
        if (not isinstance(candidate_files, list) or not all(isinstance(item, str) for item in candidate_files)
                or len(candidate_files) != len(set(candidate_files)) or set(candidate_files) != set(approved["paths"])):
            raise ValueError("3人のレビュー対象ファイルが工程の候補全体と一致しません")
        if not isinstance(review.get("scope"), str) or not review["scope"].strip():
            raise ValueError("レビュー対象範囲が記録されていません")
        results = review.get("results")
        reviewers = {"neon", "opus", "sol"}
        if not isinstance(results, list) or len(results) != len(reviewers):
            raise ValueError("独立した3人のレビュー結果が揃っていません")
        names = [result.get("reviewer") for result in results if isinstance(result, dict)]
        if set(names) != reviewers or len(names) != len(reviewers):
            raise ValueError("レビュー担当がneon・opus・solの3人と一致しません")
        if any(result.get("status") != "completed" for result in results):
            raise ValueError("独立した3人のレビューがすべて完了していません")
        if any(result.get("prompt_sha256") != prompt_hash for result in results):
            raise ValueError("レビュー担当の入力SHA-256が一致しません")
        return

    if client != "codex":
        raise ValueError(f"未対応のレビュー記録形式です: {client}")
    if report.is_file() or not report.is_dir():
        raise ValueError("レビュー結果のstatus.jsonまたはCodexレビュー結果フォルダを指定してください")
    review_file = report / "review.json" if (report / "review.json").is_file() else report.parent / "review.json"
    review = read_json(review_file)
    expected = {
        "kind": "implementation-review", "repo": str(repo), "head": head,
        "staged": approved["tree"], "working": approved["working"], "live": True,
    }
    if not isinstance(review, dict) or any(review.get(key) != value for key, value in expected.items()):
        raise ValueError("レビュー結果の対象が工程で記録した候補と一致しません")
    status = read_json(report / "status.json")
    if not isinstance(status, dict) or not any(completed is True for completed in status.values()):
        raise ValueError("完了したレビュアーの結果がありません")



def ready(args, repo, state):
    step = active_step(state)
    if state.get("client", "codex") == "antigravity" and not args.note.strip():
        raise ValueError("Rootの根拠と採否を --note に記録してください")
    step.update(ready=False, delegated=step.get("delegated", False) or args.delegated)
    save(args.run_dir, state)
    approved = step.get("candidate")
    if not approved or staged_candidate(repo, state["head"], set(approved["paths"])) != approved:
        raise ValueError("確認対象の差分が一致しません。candidate で差分を記録し直して再確認してください")
    checks = read_checks(args.checks, approved["tree"])
    confirmed = dict(state["baseline"])
    for previous in state["steps"].values():
        if previous["status"] in ("完了", "完了（未レビュー）", "変更不要"):
            confirmed.update({name: result for name, result in previous["checks"].items()
                              if result["status"] != "unavailable"})
    failures = new_failures(confirmed, checks)
    step.update(checks=checks, review=args.review, review_record=args.review_record, note=args.note)
    save(args.run_dir, state)
    required_checks = set(step.get("required_checks", state["baseline"]))
    missing = required_checks - checks.keys()
    if missing:
        raise ValueError("必要な確認結果がありません: " + ", ".join(sorted(missing)))
    if failures:
        raise ValueError("新しい失敗があるためコミットを保留します\n" + "\n".join(failures))
    if state.get("client", "codex") == "antigravity":
        unavailable = sorted(name for name in required_checks
                             if confirmed.get(name, {}).get("status") == "passed"
                             and checks.get(name, {}).get("status") == "unavailable")
        if unavailable:
            raise ValueError("変更前に成功している必須確認を変更後に未実施にできません: "
                             + ", ".join(unavailable))

    if not approved["paths"]:
        mark_without_commit(args.run_dir, state, step, "変更不要", args.note)
        return
    if not checks:
        raise ValueError("変更の確認結果を記録してください")
    if args.review is None:
        raise ValueError("--review でレビュー結果を指定してください")
    if state.get("client", "codex") == "antigravity" and args.review != "completed":
        raise ValueError("変更を含むAntigravity工程には3人の実装レビューが必要です")
    if args.review == "completed" and not args.review_record:
        raise ValueError("レビュー結果の場所を --review-record で指定してください")
    if args.review != "completed" and not args.note:
        raise ValueError("レビュー省略・未実施の理由を --note で指定してください")
    if step["delegated"] and args.review != "completed":
        raise ValueError("委任分が未レビューのためコミットを保留します")
    if args.review == "completed":
        check_review(Path(args.review_record), state.get("client", "codex"), repo, state["head"], approved)

    step["ready"] = True
    save(args.run_dir, state)
    print("検証とレビューの結果を記録しました")


def defer(args, repo, state):
    require_clean(repo)
    mark_without_commit(args.run_dir, state, active_step(state), "保留", args.reason)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resume", dest="resume_dir", type=Path, help="進行中の実行フォルダから再開する")
    commands = parser.add_subparsers(dest="command")
    new = commands.add_parser("start")
    new.add_argument("slug")
    new.add_argument("--cd", default=Path.cwd(), type=Path)
    new.add_argument("--steps", default=list(range(1, 7)), type=selected_steps)
    new.add_argument("--client", choices=sorted(CLIENTS), default="codex")
    for name in ("resume", "baseline", "begin", "candidate", "ready", "defer"):
        command = commands.add_parser(name)
        command.add_argument("run_dir", type=Path)
        if name in ("baseline", "ready"):
            command.add_argument("checks", type=Path)
        if name == "begin":
            command.add_argument("step", type=int, choices=range(1, 7))
            command.add_argument("--check", action="append")
        if name == "candidate":
            command.add_argument("--path", action="append", default=[])
        if name == "ready":
            command.add_argument("--review", choices=("completed", "not-needed", "unavailable"))
            command.add_argument("--review-record")
            command.add_argument("--note", default="")
            command.add_argument("--delegated", action="store_true")
        if name == "defer":
            command.add_argument("reason")
    args = parser.parse_args()
    if args.resume_dir is not None:
        if args.command is not None:
            parser.error("--resume と工程コマンドは同時に指定できません")
        args.command = "resume"
        args.run_dir = args.resume_dir
    if args.command is None:
        parser.error("start または resume などの工程コマンドを指定してください")
    try:
        if args.command == "start":
            start(args)
        else:
            args.run_dir = args.run_dir.resolve(strict=True)
            client = args.run_dir.parent.name
            if client not in CLIENTS or args.run_dir.parent != runs_for(client).resolve():
                raise ValueError("このスキルの start が返した実行フォルダを指定してください")
            with (args.run_dir / "workflow.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                state = read_json(args.run_dir / "progress.json")
                repo = verified_repo(state)
                reconcile_commit(args.run_dir, repo, state)
                if args.command == "resume":
                    print(args.run_dir / "progress.json")
                else:
                    actions = {"baseline": baseline, "begin": begin, "candidate": candidate,
                               "ready": ready, "defer": defer}
                    actions[args.command](args, repo, state)
    except subprocess.CalledProcessError as error:
        print("Git の処理に失敗しました: " + os.fsdecode(error.stderr or error.stdout).strip(), file=sys.stderr)
        return 1
    except (OSError, ValueError) as error:
        print(f"エラー: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
