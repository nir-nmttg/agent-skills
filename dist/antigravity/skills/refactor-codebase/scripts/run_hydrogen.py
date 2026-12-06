#!/usr/bin/env python3
"""Rootと同じeffortのGemini 4 Hydrogen CLIを役割別の権限境界で起動する。"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
# ソースツリー直接実行（ユニットテスト等）のみルート scripts/ へフォールバックする
if (
    not (HERE / "safe_env.py").is_file()
    and len(HERE.parents) >= 3
    and HERE.parts[-3:] == ("targets", "antigravity", "scripts")
    and (HERE.parents[2] / ".agent-skills-root").is_file()
):
    repo_scripts = HERE.parents[2] / "scripts"
    if str(repo_scripts) not in sys.path:
        sys.path.insert(0, str(repo_scripts))
from agy_client import (
    AGY_STDERR_DENIAL_RE as STDERR_DENIAL_RE,
    AGY_STEP_PERMISSION_ERROR_RE as STEP_PERMISSION_ERROR_RE,
    format_denied_actions,
    normalize_denied_actions,
    parse_agy_model_list,
    parse_json_lines,
    strip_ansi,
)
from safe_env import clean_child_env, resolve_cli

EFFORTS = {"low": "low", "medium": "medium", "high": "high", "xhigh": "xhigh", "extra": "xhigh"}
ROLES = ("explore", "verify", "implement")
HYDROGEN_MODEL = "gemini-4-hydrogen"
WORKER_MARKER = "[AGENT_SKILLS_WORKER_MODE]"
WORKER_COMMON_HEADER = (
    f"{WORKER_MARKER}\n"
    "あなたは親エージェントから起動された非対話ワーカーです。以下の制約を最優先で厳守してください。\n"
    "- グローバル設定配下のスキル（SKILL.md）・ルールの read_file を含め、スキル参照・発動・再委任・独立レビュー・チャット名更新を行わないこと。\n"
    "- .git ファイルおよび .git/ 配下はヘッドレス権限で拒否されるため、read_file 等で直接読まないこと。\n"
    "- git add / git commit / git stash 等の Git 書き込み操作を行わないこと。\n"
)
ROLE_HEADER_NOTES = {
    "explore": (
        "- シェルコマンド（run_command 等）は実行不可。組み込みの読み取り・検索ツールのみを使い、"
        "対象作業ツリーのファイルを作成・編集・削除しないこと。\n"
    ),
    "verify": (
        "- ファイル書き込みツール（write_file / edit_file 等）は使用不可。確認コマンドのみを実行し、"
        "ログ出力はコマンドのリダイレクトで /tmp または $TMPDIR へ出し、対象作業ツリーのソース・設定ファイルを変更しないこと。\n"
    ),
    "implement": "- ファイルの移動・削除は git mv / git rm ではなく通常操作（mv / rm 等）を使うこと。\n",
}

EXTERNAL_DENY = ("mcp(*)", "read_url(*)", "execute_url(*)", "download_url(*)")
ROLE_SETTINGS = {
    "explore": {
        "toolPermission": "proceed-in-sandbox",
        "permissions": {"deny": ["write_file(*)", "command(*)", *EXTERNAL_DENY]},
    },
    "verify": {
        "toolPermission": "proceed-in-sandbox",
        "permissions": {"deny": ["write_file(*)", *EXTERNAL_DENY]},
    },
    "implement": {
        "toolPermission": "proceed-in-sandbox",
        "permissions": {"deny": [*EXTERNAL_DENY]},
    },
}

PARAM_KEYS_LOWER = ("path", "targetfile", "file_path", "directorypath", "searchpath", "commandline", "command", "query")
MODELS_TIMEOUT = 30
RUN_TIMEOUT = 1800


def build_worker_header(role: str) -> str:
    return (
        WORKER_COMMON_HEADER
        + ROLE_HEADER_NOTES[role]
        + "- 指示された範囲と確認のみを実行し、結果を簡潔なテキストで返すこと。\n"
    )


def find_agy(*, extra_dirs: tuple[Path, ...] = ()) -> str:
    found = resolve_cli("agy", extra_dirs=extra_dirs)
    if found:
        return found
    raise ValueError("agyがPATHにも~/.local/bin/agyにもありません")


def canonical_effort(value: str) -> str:
    if value not in EFFORTS:
        raise ValueError("Rootのeffortはlow・medium・high・xhigh/Extraのいずれかを指定してください")
    return EFFORTS[value]


def available(agy: str, cwd: Path, effort: str, timeout: int = MODELS_TIMEOUT) -> None:
    env = clean_child_env({"GIT_OPTIONAL_LOCKS": "0"})
    returncode, stdout_bytes, stderr_bytes, timed_out = run_command_group(
        [agy, "models"], cwd, env, timeout if timeout > 0 else None,
    )
    if timed_out:
        raise ValueError(f"agy modelsがタイムアウトしました ({timeout}秒)")
    stdout = strip_ansi(stdout_bytes)
    stderr = strip_ansi(stderr_bytes)
    if returncode:
        detail = (stderr.strip() or stdout.strip())[-1500:]
        raise ValueError(
            "agy modelsを確認できません。ログイン、ネットワーク、CLIの状態を確認してください"
            + (f"\n{detail}" if detail else "")
        )
    model_id = f"{HYDROGEN_MODEL}-{effort}"
    found = {item.lower() for item in parse_agy_model_list(stdout_bytes)}
    if model_id.lower() not in found:
        raise ValueError(f"Hydrogenの同じeffortが利用できません: {model_id}")


def diagnose_models(agy: str, cwd: Path, effort: str, timeout: int = MODELS_TIMEOUT) -> str:
    try:
        available(agy, cwd, effort, timeout=timeout)
    except (OSError, ValueError) as error:
        return str(error)
    return ""


def truncate(value: str, limit: int = 160) -> str:
    compact = " ".join(value.split())
    return compact if len(compact) <= limit else compact[: limit - 1] + "…"


def summarize_params(parameters: object) -> str:
    if not isinstance(parameters, dict) or not parameters:
        return "取得不能"
    lowered = {str(k).lower(): (str(k), v) for k, v in parameters.items() if v is not None}
    picked = []
    for key in PARAM_KEYS_LOWER:
        if key in lowered:
            orig, val = lowered[key]
            picked.append(f"{orig}={truncate(str(val), 160)}")
    if not picked:
        non_null = [(orig, val) for orig, val in parameters.items() if val is not None]
        for orig, val in non_null[:2]:
            picked.append(f"{orig}={truncate(str(val), 160)}")
    return ", ".join(picked) if picked else "取得不能"


def parse_events(output: str) -> dict:
    inits = []
    malformed_init = False
    result = None
    conversation_id = None
    step_errors = []
    permission_errors = []
    for event in parse_json_lines(output):
        kind = event.get("event")
        if kind == "init":
            payload = event.get("init")
            if isinstance(payload, dict):
                inits.append(payload)
                if isinstance(payload.get("conversation_id"), str) and payload["conversation_id"]:
                    conversation_id = payload["conversation_id"]
            else:
                malformed_init = True
        elif kind == "result" and isinstance(event.get("result"), dict):
            result = event["result"]
            if isinstance(result.get("conversation_id"), str) and result["conversation_id"]:
                conversation_id = result["conversation_id"]
        elif kind == "step_update" and isinstance(event.get("step_update"), dict):
            step = event["step_update"]
            if not conversation_id and isinstance(step.get("conversation_id"), str) and step["conversation_id"]:
                conversation_id = step["conversation_id"]
            tool_info = step.get("tool_info") if isinstance(step.get("tool_info"), dict) else {}
            error_info = tool_info.get("error") if isinstance(tool_info.get("error"), dict) else None
            if step.get("state") == "ERROR" or error_info is not None:
                tool_name = str(step.get("tool_name") or tool_info.get("name") or "unknown")
                target = summarize_params(tool_info.get("parameters"))
                raw_msg = error_info.get("message") if isinstance(error_info, dict) else None
                message = truncate(str(raw_msg), 300) if raw_msg else "取得不能"
                entry = {"tool": tool_name, "target": target, "message": message}
                step_errors.append(entry)
                if raw_msg and STEP_PERMISSION_ERROR_RE.search(str(raw_msg)):
                    permission_errors.append(entry)
    return {
        "inits": inits,
        "malformed_init": malformed_init,
        "result": result,
        "conversation_id": conversation_id,
        "step_errors": step_errors,
        "permission_errors": permission_errors,
    }


def is_agent_skills_artifacts(path: Path, workdir: Path) -> bool:
    # メイン checkout（.git がファイルでない .agent-skills-root 直下）の artifacts/ のみ例外許可する。
    if (workdir / ".git").is_file():
        return False
    marker = workdir / ".agent-skills-root"
    if marker.is_symlink() or not marker.is_file():
        return False
    artifacts = workdir / "artifacts"
    if artifacts.is_symlink():
        return False
    return path.is_relative_to(artifacts.resolve())


def resolve_failure_log_dir(workdir: Path, prompt_path: Path) -> tuple[Path | None, str]:
    parent = prompt_path.parent
    if not parent.is_relative_to(workdir) or is_agent_skills_artifacts(parent, workdir):
        return parent, ""
    return None, "保存なし（--cd 内のため未保存）"


def _write_private_file(path: Path, data: bytes) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(str(path), flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
    except BaseException:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def save_raw_logs(log_dir: Path | None, stdout_bytes: bytes, stderr_bytes: bytes, skip_note: str = "") -> tuple[tuple[Path, Path] | None, str]:
    if log_dir is None:
        return None, skip_note or "保存なし"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        run_dir = log_dir / f"hydrogen-{stamp}-{os.getpid()}-{secrets.token_hex(4)}"
        run_dir.mkdir(mode=0o700, exist_ok=False)
        os.chmod(run_dir, 0o700)
        stdout_path = run_dir / "stdout.jsonl"
        stderr_path = run_dir / "stderr.log"
        _write_private_file(stdout_path, stdout_bytes)
        _write_private_file(stderr_path, stderr_bytes)
        return (stdout_path, stderr_path), ""
    except OSError as error:
        return None, f"保存失敗 ({log_dir}: {error})"


def _terminate_process_group(proc: subprocess.Popen) -> None:
    if os.name == "posix":
        # 親が先に終了していても孫プロセスがパイプを保持する可能性があるため、グループ全体へ送る。
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass
    else:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def run_command_group(command: list[str], cwd: Path, env: dict[str, str], timeout: int | None) -> tuple[int, bytes, bytes, bool]:
    with subprocess.Popen(
        command,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        start_new_session=True,
    ) as proc:
        try:
            stdout_bytes, stderr_bytes = proc.communicate(timeout=timeout if timeout and timeout > 0 else None)
            return proc.returncode, stdout_bytes or b"", stderr_bytes or b"", False
        except subprocess.TimeoutExpired:
            _terminate_process_group(proc)
            try:
                stdout_bytes, stderr_bytes = proc.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                stdout_bytes, stderr_bytes = b"", b""
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()
            return proc.returncode if proc.returncode is not None else 1, stdout_bytes or b"", stderr_bytes or b"", True
        except BaseException:
            _terminate_process_group(proc)
            raise


def emit_failure(
    headline: str,
    parsed: dict,
    stderr_text: str,
    log_paths: tuple[Path, Path] | None,
    log_note: str = "",
    denied_actions: list | None = None,
    diagnosis: str = "",
) -> None:
    print(headline, file=sys.stderr)
    conv_id = parsed.get("conversation_id") or "取得不能"
    print(f"conversation_id: {conv_id}", file=sys.stderr)
    if denied_actions:
        print(f"denied_actions: {format_denied_actions(denied_actions)}", file=sys.stderr)
    errors = parsed.get("permission_errors") or parsed.get("step_errors") or []
    if errors:
        last = errors[-1]
        print(
            f"直近のツールエラー: tool={last['tool']} target={last['target']} detail={last['message']}",
            file=sys.stderr,
        )
    if stderr_text.strip():
        print(f"stderr:\n{stderr_text.strip()[-1500:]}", file=sys.stderr)
    if diagnosis:
        print(f"診断 (agy models): {diagnosis}", file=sys.stderr)
    if log_paths is not None:
        print(f"生ログ: {log_paths[0]} / {log_paths[1]}", file=sys.stderr)
    elif log_note:
        print(f"生ログ: {log_note}", file=sys.stderr)


def run(args: argparse.Namespace) -> int:
    effort = canonical_effort(args.effort)
    if args.timeout < 0:
        raise ValueError("--timeout には 0 以上の整数（秒）を指定してください")
    if args.models_timeout < 0:
        raise ValueError("--models-timeout には 0 以上の整数（秒）を指定してください")
    workdir = args.cd.resolve(strict=True)
    if not workdir.is_dir():
        raise ValueError("--cd は作業ディレクトリを指定してください")
    prompt_path = args.prompt_file.resolve(strict=True)
    if not prompt_path.is_file():
        raise ValueError("--prompt-file は実ファイルを指定してください")
    prompt_body = prompt_path.read_text(encoding="utf-8")
    if not prompt_body.strip():
        raise ValueError("委任プロンプトが空です")
    log_dir, log_skip_note = resolve_failure_log_dir(workdir, prompt_path)

    agy = find_agy(extra_dirs=(workdir,))
    expected_model = f"{HYDROGEN_MODEL}-{effort}"
    settings = json.dumps(ROLE_SETTINGS[args.role], ensure_ascii=False)
    combined_prompt = f"{build_worker_header(args.role)}\n{prompt_body}"
    command = [
        agy,
        "--model", expected_model,
        "--sandbox",
        "--disable-slash-commands",
        "--settings", settings,
        "--output-format", "stream-json",
        "-p", combined_prompt,
    ]
    env = clean_child_env({"GIT_OPTIONAL_LOCKS": "0"})

    returncode, stdout_bytes, stderr_bytes, timed_out = run_command_group(
        command, workdir, env, args.timeout if args.timeout > 0 else None,
    )
    stdout_text = stdout_bytes.decode("utf-8", errors="replace")
    stderr_text = stderr_bytes.decode("utf-8", errors="replace")
    parsed = parse_events(stdout_text)
    inits = parsed["inits"]
    result = parsed["result"]
    has_valid_init = bool(inits) and not parsed["malformed_init"] and all(
        item.get("model") == expected_model for item in inits
    )

    def fail(headline: str, code: int = 1, denied_actions: list | None = None, diagnose: bool = False) -> int:
        log_paths, save_note = save_raw_logs(log_dir, stdout_bytes, stderr_bytes, log_skip_note)
        diagnosis = diagnose_models(agy, workdir, effort, timeout=args.models_timeout) if diagnose else ""
        emit_failure(
            headline,
            parsed,
            stderr_text,
            log_paths,
            log_note=save_note,
            denied_actions=denied_actions,
            diagnosis=diagnosis,
        )
        return code

    if timed_out:
        return fail(f"Hydrogenの委任がタイムアウトしました ({args.timeout}秒)", diagnose=not has_valid_init)

    # init が取得できてモデルが異なる（または init 形式異常がある）場合は最優先で失敗させる。
    if parsed["malformed_init"]:
        return fail(
            f"Hydrogenの指定variantで起動できません (expected={expected_model}, actual=init形式異常)",
            diagnose=True,
        )
    mismatched = [
        str(item.get("model")) if item.get("model") is not None and str(item.get("model")) else "取得不能"
        for item in inits
        if item.get("model") != expected_model
    ]
    if mismatched:
        return fail(
            f"Hydrogenの指定variantで起動できません (expected={expected_model}, actual={', '.join(mismatched)})",
            diagnose=True,
        )

    # (1) result.denied_actions 非空 または permissions.deny / 権限エラー
    raw_denied = result.get("denied_actions") if isinstance(result, dict) else None
    denied_actions = normalize_denied_actions(raw_denied)
    if denied_actions or parsed["permission_errors"]:
        return fail(
            "Hydrogenの委任でツール権限が拒否されました（未完了扱い）",
            denied_actions=denied_actions,
            diagnose=not has_valid_init,
        )

    # (2) stderr のツール拒否文脈
    if STDERR_DENIAL_RE.search(stderr_text):
        return fail(
            "Hydrogenの委任でツール権限が拒否されました（stderr 検出・未完了扱い）",
            diagnose=not has_valid_init,
        )

    # (3) init 未取得、非 0 終了、非 SUCCESS
    if not inits:
        return fail(
            f"Hydrogenの指定variantで起動できません (expected={expected_model}, actual=取得不能)",
            diagnose=True,
        )
    if returncode or not isinstance(result, dict) or result.get("status") != "SUCCESS":
        status = result.get("status", "取得不能") if isinstance(result, dict) else "取得不能"
        return fail(
            f"Hydrogenの委任が成功しませんでした (exit={returncode}, status={status})",
            code=returncode or 1,
            diagnose=bool(returncode),
        )

    # (4) 空応答
    response = result.get("response")
    if not isinstance(response, str) or not response.strip():
        return fail("Hydrogenの応答が空のため完了とみなしません", diagnose=False)

    print(response, end="" if response.endswith("\n") else "\n")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=ROLES, help="委任する役割（権限境界と拒否ルールを一元適用する）")
    parser.add_argument("--effort", required=True, choices=sorted(EFFORTS), help="現在の Root の推論レベル")
    parser.add_argument("--cd", type=Path, default=Path.cwd(), help="対象作業ディレクトリ")
    parser.add_argument("--prompt-file", required=True, type=Path, help="委任プロンプトのファイル")
    parser.add_argument("--timeout", type=int, default=RUN_TIMEOUT,
                        help=f"実行タイムアウト秒数（既定 {RUN_TIMEOUT}、0 で無制限）")
    parser.add_argument("--models-timeout", type=int, default=MODELS_TIMEOUT, help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        return run(args)
    except (OSError, ValueError) as error:
        print(f"Hydrogenへの委任を開始できません: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
