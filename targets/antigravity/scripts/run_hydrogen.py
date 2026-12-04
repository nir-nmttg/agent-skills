#!/usr/bin/env python3
"""Rootと同じeffortのGemini 4 Hydrogen CLIを明示して起動する。"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

EFFORTS = {"low": "low", "medium": "medium", "high": "high", "xhigh": "xhigh", "extra": "xhigh"}
HYDROGEN_MODEL = "gemini-4-hydrogen"


def find_agy(explicit=None):
    if explicit:
        path = Path(explicit).expanduser().resolve(strict=True)
        if not path.is_file() or not os.access(path, os.X_OK):
            raise ValueError("指定したagyが実行可能ファイルではありません")
        return str(path)
    found = shutil.which("agy")
    if found:
        return found
    fallback = Path.home() / ".local" / "bin" / "agy"
    if fallback.is_file() and os.access(fallback, os.X_OK):
        return str(fallback)
    raise ValueError("agyがPATHにも~/.local/bin/agyにもありません")


def canonical_effort(value):
    if value not in EFFORTS:
        raise ValueError("Rootのeffortはlow・medium・high・xhigh/Extraのいずれかを指定してください")
    return EFFORTS[value]


def available(agy, cwd, effort):
    result = subprocess.run([agy, "models"], cwd=cwd, capture_output=True, text=True)
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("agy modelsを確認できません。ログイン、ネットワーク、CLIの状態を確認してください"
                         + (f"\n{detail}" if detail else ""))
    model_id = f"{HYDROGEN_MODEL}-{effort}"
    if not re.search(r"(?<![a-z0-9])" + re.escape(model_id) + r"(?![a-z0-9])", result.stdout.lower()):
        raise ValueError(f"Hydrogenの同じeffortが利用できません: {model_id}")


def parse_events(output):
    init = None
    result = None
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("event") == "init" and isinstance(event.get("init"), dict):
            init = event["init"]
        elif event.get("event") == "result" and isinstance(event.get("result"), dict):
            result = event["result"]
    return init, result


def run(args):
    effort = canonical_effort(args.root_effort)
    workdir = args.cd.resolve(strict=True)
    if not workdir.is_dir():
        raise ValueError("--cd は作業ディレクトリを指定してください")
    prompt_path = args.prompt_file.resolve(strict=True)
    if not prompt_path.is_file():
        raise ValueError("--prompt-file は実ファイルを指定してください")
    prompt = prompt_path.read_text(encoding="utf-8")
    if not prompt.strip():
        raise ValueError("委任プロンプトが空です")

    agy = find_agy(args.agy)
    available(agy, workdir, effort)
    expected_model = f"{HYDROGEN_MODEL}-{effort}"
    if args.root_model:
        print(f"Root: {args.root_model} / effort: {effort} → {expected_model}", file=sys.stderr)
    command = [agy, "--model", expected_model, "--sandbox"]
    if args.mode:
        command.extend(("--mode", args.mode))
    if args.deny_workspace_writes:
        settings = json.dumps({"permissions": {"deny": [f"write_file({workdir.as_posix()})"]}})
        command.extend(("--settings", settings))
    command.extend(("--output-format", "stream-json", "-p", prompt))
    process = subprocess.run(command, cwd=workdir, capture_output=True, text=True)
    init, result = parse_events(process.stdout)
    if not isinstance(init, dict) or init.get("model") != expected_model:
        actual = init.get("model") if isinstance(init, dict) else "取得不能"
        print(f"Hydrogenの指定variantで起動できません (expected={expected_model}, actual={actual})", file=sys.stderr)
        if process.stderr:
            print(process.stderr, file=sys.stderr)
        return 1
    denied = re.search(r"soft.?denied|tool.{0,60}(?:was denied|permission denied)", process.stderr, re.I)
    if denied or process.returncode or not isinstance(result, dict) or result.get("status") != "SUCCESS":
        status = result.get("status", "取得不能") if isinstance(result, dict) else "取得不能"
        response = result.get("response", "") if isinstance(result, dict) else ""
        print(f"Hydrogenの委任が成功しませんでした (status={status})", file=sys.stderr)
        if response:
            print(response, file=sys.stderr)
        if process.stderr:
            print(process.stderr, file=sys.stderr)
        return process.returncode or 1
    response = result.get("response")
    if not isinstance(response, str) or not response.strip():
        print("Hydrogenの応答が空のため完了とみなしません", file=sys.stderr)
        return 1
    print(response, end="" if response.endswith("\n") else "\n")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    invoke = sub.add_parser("run", help="Rootと同じeffortのHydrogenでプロンプトを実行する")
    invoke.add_argument("--root-model", help="セッションで選択中の Root モデル名（実行記録用）")
    invoke.add_argument("--root-effort", required=True, choices=sorted(EFFORTS))
    invoke.add_argument("--cd", type=Path, default=Path.cwd())
    invoke.add_argument("--prompt-file", required=True, type=Path)
    invoke.add_argument("--mode", choices=("plan", "accept-edits", "auto"))
    invoke.add_argument("--deny-workspace-writes", action="store_true")
    invoke.add_argument("--agy", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        return run(args)
    except (OSError, ValueError) as error:
        print(f"Hydrogenへの委任を開始できません: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
