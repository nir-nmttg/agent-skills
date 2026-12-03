#!/usr/bin/env bash
# 共有の checkout と Claude Code 用リンクを更新し、導入状態を確認する。
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/repo-root.sh" || exit 1
source "$(dirname "${BASH_SOURCE[0]}")/dist-common.sh" || exit 1
if ! dist_find_target_id "$repo_root/dist/targets.tsv" claude-code; then
  echo 'エラー: dist/targets.tsv に target ID claude-code の導入先設定がありません。' >&2
  exit 1
fi
exec bash "$repo_root/scripts/update-skills.sh" "--$DIST_ALIAS"
