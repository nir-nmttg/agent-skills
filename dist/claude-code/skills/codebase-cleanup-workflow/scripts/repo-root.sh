# 配布されたスクリプトから source し、リンク元のスキル集を特定する。
repo_root=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd) || return 1
while [[ ! -f "$repo_root/.agent-skills-root" ]]; do
  if [[ $repo_root == / ]]; then
    echo 'スキル集のルートが見つかりません。メイン checkout からリンクしてください。' >&2
    return 1
  fi
  repo_root=${repo_root%/*}
  repo_root=${repo_root:-/}
done
