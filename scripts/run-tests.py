#!/usr/bin/env python3
"""scripts/tests/ 配下の unittest モジュールを隔離環境で並列実行するランナー（標準ライブラリのみ）。"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = ROOT / "scripts" / "tests"
RAN_RE = re.compile(r"^Ran\s+(\d+)\s+tests?\s+in\s+", re.M)
_HEAVY_MODULE_PRIORITY = {
    name: idx
    for idx, name in enumerate((
        "test_distribution_agents.py",
        "test_distribution.py",
        "test_antigravity_reviews.py",
        "test_agent_skills_cli.py",
        "test_link_skills.py",
        "test_workflow_speed.py",
        "test_preflight.py",
        "test_worktree.py",
        "test_omni_review.py",
        "test_magi.py",
    ))
}


def _run_module(test_file: Path, *, verbose: bool, durations: int | None = None) -> dict:
    started = time.monotonic()
    cmd = [
        sys.executable,
        "-B",
        "-m",
        "unittest",
        "discover",
        "-s",
        str(TESTS_DIR),
        "-p",
        test_file.name,
    ]
    if verbose:
        cmd.append("-v")
    if durations is not None and sys.version_info >= (3, 12):
        cmd.append(f"--durations={durations}")
    with TemporaryDirectory(prefix=f"agent-skills-test-{test_file.stem}-") as td:
        base = Path(td)
        env = os.environ.copy()
        for key in ("PYTHONPATH", "PYTHONHOME"):
            env.pop(key, None)
        env.update(
            HOME=str(base / "home"),
            XDG_CACHE_HOME=str(base / "cache"),
            XDG_CONFIG_HOME=str(base / "config"),
            XDG_DATA_HOME=str(base / "data"),
            XDG_STATE_HOME=str(base / "state"),
            AGENT_SKILLS_BIN_DIR=str(base / "bin"),
            TMPDIR=str(base / "tmp"),
        )
        (base / "home").mkdir(parents=True, exist_ok=True)
        (base / "tmp").mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            cmd,
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
    elapsed = round(time.monotonic() - started, 2)
    stderr_matches = RAN_RE.findall(proc.stderr or "")
    test_count = int(stderr_matches[-1]) if stderr_matches else 0
    ok = proc.returncode == 0 and test_count > 0
    return {
        "name": test_file.name,
        "returncode": proc.returncode,
        "tests": test_count,
        "elapsed": elapsed,
        "ok": ok,
        "stdout": proc.stdout or "",
        "stderr": proc.stderr or "",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="scripts/tests/ のテストモジュールを並列実行する")
    parser.add_argument("-v", "--verbose", action="store_true", help="各テストモジュールの詳細出力を表示する")
    parser.add_argument("-j", "--jobs", type=int, default=0, help="並列数（0 は自動）")
    parser.add_argument("--durations", type=int, default=None, help="遅いテスト上位 N 件を表示する（Python 3.12+）")
    parser.add_argument("modules", nargs="*", help="実行するテストファイル名（省略時は test_*.py 全件）")
    args = parser.parse_args(argv)
    if args.durations is not None and args.durations < 0:
        print("エラー: --durations には 0 以上の整数を指定してください", file=sys.stderr)
        return 2

    tests_root = TESTS_DIR.resolve()
    if args.modules:
        files: list[Path] = []
        for raw in args.modules:
            cand = Path(raw)
            if not cand.is_file():
                cand = TESTS_DIR / (raw if raw.endswith(".py") else f"{raw}.py")
            if not cand.is_file():
                print(f"エラー: テストファイルが見つかりません: {raw}", file=sys.stderr)
                return 2
            resolved = cand.resolve()
            if resolved.parent != tests_root:
                print(f"エラー: scripts/tests/ 直下のテストファイルを指定してください: {raw}", file=sys.stderr)
                return 2
            files.append(resolved)
    else:
        files = list(TESTS_DIR.glob("test_*.py"))

    if not files:
        print(f"エラー: 実行対象のテストファイルが見つかりません: {TESTS_DIR}", file=sys.stderr)
        return 1

    files.sort(key=lambda p: (_HEAVY_MODULE_PRIORITY.get(p.name, len(_HEAVY_MODULE_PRIORITY)), -p.stat().st_size, p.name))

    workers = args.jobs if args.jobs > 0 else min(len(files), max(1, os.cpu_count() or 4))
    started = time.monotonic()
    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_run_module, f, verbose=args.verbose, durations=args.durations): f for f in files}
        for future in as_completed(futures):
            results.append(future.result())

    results.sort(key=lambda r: r["name"])
    total_tests = sum(r["tests"] for r in results)
    total_elapsed = round(time.monotonic() - started, 2)
    failed = [r for r in results if not r["ok"]]

    for r in results:
        status = "OK" if r["ok"] else ("FAIL(0 tests)" if r["returncode"] == 0 and r["tests"] == 0 else f"FAIL(exit={r['returncode']})")
        print(f"  {r['name']:34s} {status:14s} {r['tests']:3d} tests  {r['elapsed']:5.2f}s")
        if r["ok"] and r["stderr"].strip():
            if args.verbose:
                for line in r["stderr"].splitlines():
                    if line.strip():
                        print(f"    {line}")
            elif args.durations is not None:
                in_durations = False
                for line in r["stderr"].splitlines():
                    if line.startswith("Slowest test durations"):
                        in_durations = True
                    if in_durations and line.strip():
                        print(f"    {line}")

    if failed:
        print("\n=== 失敗したテストの詳細 ===", file=sys.stderr)
        for r in failed:
            print(f"\n--- {r['name']} (exit={r['returncode']}, tests={r['tests']}) ---", file=sys.stderr)
            if r["stdout"].strip():
                print(r["stdout"], file=sys.stderr)
            if r["stderr"].strip():
                print(r["stderr"], file=sys.stderr)
        print(f"\nFAILED: {len(failed)}/{len(results)} modules failed ({total_tests} tests in {total_elapsed:.2f}s)", file=sys.stderr)
        return 1

    if total_tests == 0:
        print("FAILED: 実行されたテストが 0 件です", file=sys.stderr)
        return 1

    print(f"\nOK: {total_tests} tests across {len(results)} modules in {total_elapsed:.2f}s (jobs={workers})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
