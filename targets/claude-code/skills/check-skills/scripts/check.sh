#!/usr/bin/env bash
# Claude Code 用スキルの導入・リンク・レビュー担当状態を確認する薄いラッパー。
# 実体の診断ロジックは同ディレクトリの check_skills.py に集約している。
# 足りないものがあっても終了コードは 0（スキルの読み込み時に実行するため）。
set -uo pipefail

script_dir=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
target="$script_dir/check_skills.py"
if [[ ! -f $target || -L $target ]]; then
  echo "エラー: \`$target\` が通常ファイルとして見つかりません。"
  exit 0
fi

resolve_python_39_plus() {
  local cand=$1 resolved=$1
  [[ -n $cand ]] || return 1
  if [[ $cand != */* ]]; then
    resolved=$(command -v -- "$cand" 2>/dev/null || true)
  fi
  [[ -n $resolved && -x $resolved ]] || return 1
  "$resolved" -I -S -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1 || return 1
  printf '%s' "$resolved"
}

py_bin=""
candidates=()
[[ -n ${AGENT_SKILLS_PYTHON:-} ]] && candidates+=("$AGENT_SKILLS_PYTHON")
path_py=$(command -v python3 2>/dev/null || true)
[[ -n $path_py ]] && candidates+=("$path_py")
candidates+=(/opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3)

for cand in "${candidates[@]}"; do
  if py_bin=$(resolve_python_39_plus "$cand"); then
    break
  fi
done

if [[ -z $py_bin ]]; then
  echo "**Python 3.9 以降の \`python3\` が見つかりません。**"
  echo
  echo "Python 3.9 以降を導入して \`PATH\` に通すか、\`AGENT_SKILLS_PYTHON\` で指定してから再度確認してください。"
  exit 0
fi

exec "$py_bin" -I -S -B "$target" --product claude-code "$@"
