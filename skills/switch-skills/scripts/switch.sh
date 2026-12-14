#!/usr/bin/env bash
# 呼び出し元のリンクが外れても、物理 checkout で導入確認まで実行する。
set -euo pipefail
if (( $# != 1 )) || [[ $1 != claude && $1 != codex && $1 != antigravity ]]; then
  echo '使い方: switch-skills claude|codex|antigravity' >&2
  exit 2
fi

script_dir=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
if [[ -f $script_dir/repo-root.sh ]]; then
  source "$script_dir/repo-root.sh"
  current=${script_dir#"$repo_root/dist/"}
  current=${current%%/*}
  if [[ -n ${AGENT_SKILLS_PRODUCT:-} && $AGENT_SKILLS_PRODUCT != "$current" ]]; then
    echo 'エラー: 配置先製品と AGENT_SKILLS_PRODUCT が一致しません。' >&2
    exit 1
  fi
else
  source "$script_dir/../../../scripts/repo-root.sh"
  current=${AGENT_SKILLS_PRODUCT:-}
fi
case $current in
  claude-code) current=claude ;;
  codex|antigravity) ;;
  *) echo 'エラー: 切り替え元の製品を特定できません。' >&2; exit 1 ;;
esac
if [[ $current == "$1" ]]; then
  echo "すでに $current を使用しています。変更はありません。"
  exit 0
fi

unset AGENT_SKILLS_PRODUCT
exec "${AGENT_SKILLS_BASH:-bash}" "$repo_root/scripts/link-skills.sh" "--$1" --switch
