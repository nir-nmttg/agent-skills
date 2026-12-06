#!/usr/bin/env bash
# haiku-implementer の PreToolUse hook。
# - 対象リポジトリに準備済み worktree が存在する間は、その worktree 内のみ編集を許可し親ツリーを保護する。
# - 準備済み worktree がない場合（単発・非並行の直接編集）は、対象作業ルート内のみ許可する。
# - リモート破壊・作業ツリー破棄系の git 操作は常に遮断する。
set -uo pipefail

deny() { printf '%s\n' "$*" >&2; exit 2; }

script_dir=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
source "$script_dir/repo-root.sh" || deny "delegate-implementation の guard.sh: repo-root.sh を読み込めないため止めました"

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
  command -v jq >/dev/null || deny "jq が見つかりません（brew install jq）"
  echo "OK: guard.sh と haiku-implementer.md のリンクを確認しました"
  exit 0
fi

command -v jq >/dev/null || deny "delegate-implementation の guard.sh: jq がないため止めました（brew install jq）"

real_path() {
  python3 -B -c '
import os, sys
p = os.path.abspath(sys.argv[1])
rest = []
while not os.path.exists(p) and not os.path.islink(p):
    parent = os.path.dirname(p)
    if parent == p:
        break
    rest.insert(0, os.path.basename(p))
    p = parent
print(os.path.join(os.path.realpath(p), *rest))
' "$1" 2>/dev/null
}

field() { jq -r "$1 // \"\"" <<<"$input" 2>/dev/null || deny "delegate-implementation の guard.sh: hook の入力を読めないため止めました"; }
real() { [[ $1 == /* ]] && real_path "$1" || real_path "${cwd:-$PWD}/$1"; }

in_prepared_worktree() {
  local p=$1
  [[ -n $wt_root_real && $p == "$wt_root_real"/* ]] || return 1
  local run=${p#"$wt_root_real"/}
  run=${run%%/*}
  [[ -n $run && -f $wt_root_real/$run/worktree.json && $p == "$wt_root_real/$run/worktree"/* ]]
}

input=$(cat)
tool=$(field .tool_name) || exit 2
case $tool in
  Edit | Write | Bash) ;;
  *) exit 0 ;;
esac
cwd=$(field .cwd) || exit 2
work_root=$(real_path "${cwd:-$PWD}") || deny "作業ルートを解決できないため止めました"

wt_root="$repo_root/artifacts/delegate-implementation/claude-code"
wt_root_real=$(cd -P "$wt_root" 2>/dev/null && pwd || true)

# 現在の作業ルートに紐づく未片づけ worktree が存在するかを判定する
has_active_worktree=false
if [[ -n $wt_root_real ]]; then
  for wj in "$wt_root_real"/*/worktree.json; do
    [[ -f $wj && -d "${wj%/*}/worktree" ]] || continue
    wt_repo=$(jq -r '.repo // ""' "$wj" 2>/dev/null || true)
    if [[ -n $wt_repo ]]; then
      wt_repo_real=$(real_path "$wt_repo" 2>/dev/null || true)
      if [[ -n $wt_repo_real && ( $work_root == "$wt_repo_real" || $work_root == "$wt_repo_real"/* ) ]]; then
        has_active_worktree=true
        break
      fi
    fi
  done
fi

case $tool in
  Edit | Write)
    path=$(field .tool_input.file_path) || exit 2
    [[ -n $path ]] || deny "file_path がありません"
    p=$(real "$path") || deny "パスを解決できないため止めました: $path"
    if $has_active_worktree; then
      in_prepared_worktree "$p" || deny "隔離 worktree 実行中は親リポジトリや worktree 外を編集できません: ${path}"
    else
      in_prepared_worktree "$p" || [[ $p == "$work_root"/* ]] || deny "作業ルートの外のファイルは編集できません: ${path}"
    fi
    [[ $p != */.git && $p != */.git/* ]] || deny ".git は編集できません: $path"
    ;;
  Bash)
    cmd=$(field .tool_input.command) || exit 2
    cmd=${cmd//$'\\\n'/}
    if $has_active_worktree; then
      cd_re='^[[:space:]]*cd[[:space:]]+("[^"]+"|'"'"'[^'"'"']+'"'"'|[^[:space:];&|]+)[[:space:]]*&&'
      [[ $cmd =~ $cd_re ]] || deny "隔離 worktree 実行中の Bash は先頭に「cd <worktree> &&」を付けてください"
      dir=${BASH_REMATCH[1]}
      dir=${dir#[\"\']}
      dir=${dir%[\"\']}
      dp=$(real "$dir") || deny "cd 先を解決できないため止めました: $dir"
      in_prepared_worktree "$dp/." || in_prepared_worktree "$dp/x" || deny "cd 先が準備済み worktree の外です: ${dir}"
    fi
    if grep -Eq '(^|[;&|(`[:space:]])git([[:space:]][^;&|]*)?[[:space:]]+(push|reset[[:space:]]+--hard|clean[[:space:]]+-[a-zA-Z]*f|checkout[[:space:]]+--|restore[[:space:]]|stash([[:space:]]|$))' <<<"$cmd"; then
      deny "破壊的または外部影響のある git 操作（push / reset --hard / clean -f / checkout -- / restore / stash）はサブエージェントから実行できません"
    fi
    ;;
esac
exit 0
