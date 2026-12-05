# 配布されたスクリプトから source し、リンク元のスキル集を特定する。
_repo_dir=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd) || return 1
repo_root=
while :; do
  if [[ -f "$_repo_dir/.agent-skills-root" && ! -L "$_repo_dir/.agent-skills-root" ]]; then
    repo_root=$_repo_dir
    break
  fi
  if [[ -f "$_repo_dir/.agent-skills-checkout" && ! -L "$_repo_dir/.agent-skills-checkout" ]]; then
    IFS= read -r _checkout_target < "$_repo_dir/.agent-skills-checkout" || true
    if [[ -z ${_checkout_target:-} || $_checkout_target != /* || ! -d $_checkout_target ]]; then
      echo "スキル集のメイン checkout が見つかりません: ${_checkout_target:-未設定}" >&2
      unset _repo_dir _checkout_target
      return 1
    fi
    _checkout_resolved=$(cd -P "$_checkout_target" 2>/dev/null && pwd) || {
      echo "スキル集のメイン checkout を解決できません: $_checkout_target" >&2
      unset _repo_dir _checkout_target
      return 1
    }
    if [[ ! -f "$_checkout_resolved/.agent-skills-root" || -L "$_checkout_resolved/.agent-skills-root" ]]; then
      echo "スキル集のルートを確認できません: $_checkout_resolved" >&2
      unset _repo_dir _checkout_target _checkout_resolved
      return 1
    fi
    repo_root=$_checkout_resolved
    unset _checkout_target _checkout_resolved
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
