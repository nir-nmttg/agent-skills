#!/usr/bin/env bash
# 共有の checkout と配置先製品のリンクを更新し、導入状態を確認する。
set -euo pipefail
if (( $# )); then printf '使い方: bash %q\n' "${BASH_SOURCE[0]}" >&2; exit 2; fi
script_dir=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
source "$script_dir/repo-root.sh" || exit 1
source "$script_dir/dist-common.sh" || exit 1

product_id=$(basename "$(cd -P "$script_dir/../../.." && pwd)")
if [[ -n ${AGENT_SKILLS_PRODUCT:-} && ${AGENT_SKILLS_PRODUCT} != "$product_id" ]]; then
  echo "エラー: 配置先製品（${product_id}）と AGENT_SKILLS_PRODUCT（${AGENT_SKILLS_PRODUCT}）が一致しません。" >&2
  exit 1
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
