#!/usr/bin/env bash
# haiku-implementer の PreToolUse hook。
# - 対象リポジトリに準備済み worktree が存在する間は、その worktree 内のみ編集を許可し親ツリーを保護する。
# - 準備済み worktree がない場合（単発・非並行の直接編集）は、対象作業ルート内のみ許可する。
# - リモート破壊・作業ツリー破棄系の git 操作は常に遮断する。
set -uo pipefail

deny() { printf '%s\n' "$*" >&2; exit 2; }

script_dir=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
source "$script_dir/repo-root.sh" || deny "delegate-implementation の guard.sh: repo-root.sh を読み込めないため止めました"

resolve_python3() {
  local cand
  if [[ -n ${AGENT_SKILLS_PYTHON:-} && -x $AGENT_SKILLS_PYTHON ]]; then
    printf '%s\n' "$AGENT_SKILLS_PYTHON"
    return 0
  fi
  if cand=$(command -v python3 2>/dev/null) && [[ -x $cand ]]; then
    printf '%s\n' "$cand"
    return 0
  fi
  for cand in /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
    if [[ -x $cand ]]; then
      printf '%s\n' "$cand"
      return 0
    fi
  done
  return 1
}

if [[ ${1:-} == --self-check ]]; then
  config_dir="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
  expected_guard="$script_dir/guard.sh"
  linked_guard="$config_dir/skills/delegate-implementation/scripts/guard.sh"
  expected_agent="$repo_root/dist/claude-code/agents/haiku-implementer.md"
  linked_agent="$config_dir/agents/haiku-implementer.md"
  [[ -f $linked_guard && $linked_guard -ef $expected_guard ]] ||
    deny "guard.sh のリンク先が現在の配布物と一致しません（${linked_guard}）。scripts/link-skills.sh --claude を実行してください"
  [[ -f $linked_agent && $linked_agent -ef $expected_agent ]] ||
    deny "haiku-implementer.md のリンク先が現在の配布物と一致しません（${linked_agent}）。scripts/link-skills.sh --claude を実行してください"
  py_check=$(resolve_python3) || deny "python3 が見つかりません"
  "$py_check" -I -S -B -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1 ||
    deny "python3 3.9 以降を実行できません（${py_check}）"
  echo "OK: guard.sh と haiku-implementer.md のリンクを確認しました"
  exit 0
fi

py_bin=$(resolve_python3) || deny "delegate-implementation の guard.sh: python3 が見つからないため止めました"

"$py_bin" -I -S -B -c '
import json, os, re, sys

def deny(msg):
    sys.stderr.write(msg + "\n")
    sys.exit(2)

def real_path(raw):
    p = os.path.abspath(raw)
    rest = []
    while not os.path.exists(p) and not os.path.islink(p):
        parent = os.path.dirname(p)
        if parent == p:
            break
        rest.insert(0, os.path.basename(p))
        p = parent
    return os.path.join(os.path.realpath(p), *rest)

try:
    repo_root = sys.argv[1]
    raw_in = sys.stdin.read()
    try:
        payload = json.loads(raw_in)
    except Exception:
        deny("delegate-implementation の guard.sh: hook の入力を読めないため止めました")
    if not isinstance(payload, dict):
        deny("delegate-implementation の guard.sh: hook の入力形式が不正なため止めました")
    tool = payload.get("tool_name")
    if tool is None:
        tool = ""
    if not isinstance(tool, str):
        deny("delegate-implementation の guard.sh: tool_name が不正なため止めました")
    if tool not in ("Edit", "Write", "Bash"):
        sys.exit(0)
    cwd_val = payload.get("cwd")
    if cwd_val is not None and not isinstance(cwd_val, str):
        deny("delegate-implementation の guard.sh: cwd が不正なため止めました")
    cwd = cwd_val or os.getcwd()
    work_root = real_path(cwd)
    tool_input = payload.get("tool_input")
    if tool_input is None:
        tool_input = {}
    if not isinstance(tool_input, dict):
        deny("delegate-implementation の guard.sh: tool_input が不正なため止めました")

    wt_root = os.path.join(repo_root, "artifacts", "delegate-implementation", "claude-code")
    wt_root_real = ""
    if os.path.exists(wt_root) or os.path.islink(wt_root):
        if not os.path.isdir(wt_root):
            deny("delegate-implementation の guard.sh: worktree 管理領域を確認できないため止めました")
        wt_root_real = os.path.realpath(wt_root)

    has_active_worktree = False
    if wt_root_real:
        try:
            entries = os.listdir(wt_root_real)
        except OSError:
            deny("delegate-implementation の guard.sh: worktree 管理領域を読み取れないため止めました")
        for entry in sorted(entries):
            run_dir = os.path.join(wt_root_real, entry)
            wj = os.path.join(run_dir, "worktree.json")
            wt_dir = os.path.join(run_dir, "worktree")
            if not os.path.isdir(wt_dir) or not os.path.isfile(wj):
                continue
            try:
                with open(wj, "r", encoding="utf-8") as fh:
                    wt_data = json.load(fh)
            except Exception:
                deny(f"delegate-implementation の guard.sh: {entry}/worktree.json を読み取れないため止めました")
            wt_repo = wt_data.get("repo") if isinstance(wt_data, dict) else ""
            if not isinstance(wt_repo, str) or not wt_repo:
                deny(f"delegate-implementation の guard.sh: {entry}/worktree.json の repo が不正なため止めました")
            wt_repo_real = real_path(wt_repo)
            if not os.path.isdir(wt_repo_real):
                deny(f"delegate-implementation の guard.sh: {entry}/worktree.json の repo が実在しないため止めました")
            wt_repo_prefix = wt_repo_real.rstrip("/") + "/"
            if work_root == wt_repo_real or work_root.startswith(wt_repo_prefix):
                has_active_worktree = True

    def resolve_rel(path_str):
        if os.path.isabs(path_str):
            return real_path(path_str)
        return real_path(os.path.join(cwd, path_str))

    def in_prepared_worktree(p):
        if not wt_root_real:
            return False
        prefix = wt_root_real.rstrip("/") + "/"
        if not p.startswith(prefix):
            return False
        rest = p[len(prefix):]
        run = rest.split("/", 1)[0]
        if not run:
            return False
        wj = os.path.join(wt_root_real, run, "worktree.json")
        wt_prefix = os.path.join(wt_root_real, run, "worktree") + "/"
        return os.path.isfile(wj) and p.startswith(wt_prefix)

    if tool in ("Edit", "Write"):
        path = tool_input.get("file_path")
        if not isinstance(path, str) or not path:
            deny("file_path がありません")
        p = resolve_rel(path)
        if has_active_worktree:
            if not in_prepared_worktree(p):
                deny(f"隔離 worktree 実行中は親リポジトリや worktree 外を編集できません: {path}")
        else:
            wr_prefix = work_root.rstrip("/") + "/"
            if not (in_prepared_worktree(p) or p.startswith(wr_prefix)):
                deny(f"作業ルートの外のファイルは編集できません: {path}")
        if p.endswith("/.git") or "/.git/" in p:
            deny(f".git は編集できません: {path}")
    elif tool == "Bash":
        cmd = tool_input.get("command")
        if cmd is None:
            cmd = ""
        if not isinstance(cmd, str):
            deny("command が不正です")
        cmd = cmd.replace("\\\n", "")
        if has_active_worktree:
            m = re.match(r"^\s*cd\s+(\"[^\"]+\"|\x27[^\x27]+\x27|[^\s;&|]+)\s*&&", cmd)
            if not m:
                deny("隔離 worktree 実行中の Bash は先頭に「cd <worktree> &&」を付けてください")
            d = m.group(1)
            if (d.startswith("\"") and d.endswith("\"")) or (d.startswith("\x27") and d.endswith("\x27")):
                d = d[1:-1]
            dp = resolve_rel(d)
            if not (in_prepared_worktree(dp + "/.") or in_prepared_worktree(dp + "/x")):
                deny(f"cd 先が準備済み worktree の外です: {d}")
        destructive_re = re.compile(
            r"(^|[;&|(`[ \t])git([ \t][^;&|\n]*)?[ \t]+(push|reset[ \t]+--hard|clean[ \t]+-[a-zA-Z]*f|checkout[ \t]+--|restore[ \t]|stash([ \t]|$))"
        )
        for cmd_line in cmd.splitlines():
            if destructive_re.search(cmd_line):
                deny("破壊的または外部影響のある git 操作（push / reset --hard / clean -f / checkout -- / restore / stash）はサブエージェントから実行できません")
    sys.exit(0)
except SystemExit:
    raise
except BaseException as exc:
    sys.stderr.write(f"delegate-implementation の guard.sh: 検査エラーのため止めました: {exc}\n")
    sys.exit(2)
' "$repo_root"
rc=$?
if [[ $rc -eq 0 ]]; then
  exit 0
fi
if [[ $rc -ne 2 ]]; then
  printf 'delegate-implementation の guard.sh: 検査に失敗したため止めました (rc=%s)\n' "$rc" >&2
fi
exit 2
