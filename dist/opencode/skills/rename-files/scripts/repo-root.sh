# 配布されたスクリプトから source し、リンク元のスキル集を特定する。
_repo_dir=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd) || return 1
repo_root=
while :; do
  if [[ -f "$_repo_dir/.agent-skills-root" && ! -L "$_repo_dir/.agent-skills-root" ]]; then
    repo_root=$_repo_dir
    break
  fi
  if [[ $_repo_dir == / ]]; then
    echo 'スキル集のルートが見つかりません。メイン checkout からリンクしてください。' >&2
    unset _repo_dir
    return 1
  fi
  _repo_dir=${_repo_dir%/*}
  _repo_dir=${_repo_dir:-/}
done
unset _repo_dir
