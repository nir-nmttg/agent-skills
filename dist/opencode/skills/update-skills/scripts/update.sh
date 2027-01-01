#!/usr/bin/env bash
# 共有の checkout と配置先製品のリンクを更新し、導入状態を確認する。
set -euo pipefail
if (( $# )); then printf '使い方: bash %q\n' "${BASH_SOURCE[0]}" >&2; exit 2; fi
script_dir=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
helper_dir=$script_dir
if [[ ! -f $helper_dir/repo-root.sh && -f $script_dir/../../../scripts/repo-root.sh ]]; then
  helper_dir=$(cd -P "$script_dir/../../../scripts" && pwd)
fi
source "$helper_dir/repo-root.sh" || exit 1
source "$helper_dir/dist-common.sh" || exit 1

if [[ $script_dir == "$repo_root/dist/"*/skills/update-skills/scripts ]]; then
  product_id=${script_dir#"$repo_root/dist/"}
  product_id=${product_id%%/skills/update-skills/scripts}
  if [[ -n ${AGENT_SKILLS_PRODUCT:-} && ${AGENT_SKILLS_PRODUCT} != "$product_id" ]]; then
    echo "エラー: 配置先製品（${product_id}）と AGENT_SKILLS_PRODUCT（${AGENT_SKILLS_PRODUCT}）が一致しません。" >&2
    exit 1
  fi
else
  product_id=${AGENT_SKILLS_PRODUCT:-}
  if [[ -z $product_id ]]; then
    echo "エラー: 対象製品を特定できません。AGENT_SKILLS_PRODUCT を設定するか agent-skills update-skills 経由で実行してください。" >&2
    exit 1
  fi
fi
if ! dist_find_target_id "$repo_root/dist/targets.tsv" "$product_id"; then
  echo "エラー: dist/targets.tsv に target ID ${product_id} の導入先設定がありません。" >&2
  exit 1
fi
updater="$repo_root/scripts/update-skills.sh"
if [[ ! -f $updater || ! -r $updater || -L $updater ]]; then
  echo "エラー: 更新スクリプトの実ファイルを確認してください: $updater" >&2
  exit 1
fi
unset AGENT_SKILLS_PRODUCT
exec "${AGENT_SKILLS_BASH:-bash}" "$updater" "--$DIST_ALIAS"
