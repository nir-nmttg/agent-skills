#!/usr/bin/env bash
# リンク経由でも実体を基準に、改名計画と実行結果の保存先を作る。
set -euo pipefail

if (( $# != 0 )); then
  echo '使い方: bash scripts/new-rename-files-run.sh' >&2
  exit 2
fi

script_dir=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
helper_dir=$script_dir
if [[ ! -f $helper_dir/repo-root.sh && -f $script_dir/../../../scripts/repo-root.sh ]]; then
  helper_dir=$(cd -P "$script_dir/../../../scripts" && pwd)
fi
source "$helper_dir/repo-root.sh" || exit 1
output_root="$repo_root/artifacts/rename-files"

if [[ -L "$repo_root/artifacts" || -L "$output_root" ]]; then
  echo '保存先がシンボリックリンクなので作成しません。artifacts の配置を確認してください。' >&2
  exit 1
fi

umask 077
mkdir -p "$output_root"
mktemp -d "$output_root/$(date -u +%Y%m%dT%H%M%SZ).XXXXXX"
