#!/usr/bin/env bash
set -euo pipefail
if (( $# )); then printf '使い方: bash %q\n' "${BASH_SOURCE[0]}" >&2; exit 2; fi
source "$(dirname "${BASH_SOURCE[0]}")/repo-root.sh" || exit 1
source "$(dirname "${BASH_SOURCE[0]}")/dist-common.sh" || exit 1
if ! dist_find_target_id "$repo_root/dist/targets.tsv" antigravity; then
  echo 'エラー: dist/targets.tsv に target ID antigravity の導入先設定がありません。' >&2
  exit 1
fi
updater="$repo_root/scripts/update-skills.sh"
if [[ ! -f $updater || ! -r $updater || -L $updater ]]; then
  echo "エラー: 更新スクリプトの実ファイルを確認してください: $updater" >&2
  exit 1
fi
exec "${AGENT_SKILLS_BASH:-bash}" "$updater" "--$DIST_ALIAS"
