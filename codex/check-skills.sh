#!/usr/bin/env bash
# 従来の管理コマンドから Codex 配布物の読み取り専用チェックを起動する。
set -euo pipefail
root=$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
lib="$root/scripts/dist-common.sh"
if [[ ! -f $lib || ! -r $lib || -L $lib ]] ||
  { [[ -e $root/.git ]] && ! git -C "$root" ls-files --error-unmatch -- scripts/dist-common.sh >/dev/null 2>&1; }; then
  echo "管理用の実ファイルを確認してください: $lib" >&2
  exit 1
fi
source "$lib"
dist_init_git "$root" true
checker=$(dist_preflight_script "$root" codex)
exec bash "$checker" "$@"
