#!/usr/bin/env bash
# agent-skills を origin の既定ブランチまで fast-forward し、指定した環境のリンクと確認結果を表示する。
#
# 使い方: update-skills.sh [--all | --claude | --codex]（省略時は両方）
#   - メインの checkout が既定ブランチにいるときだけ、取り込みとリンクを行う
#   - 取り込みは git fetch origin <既定ブランチ> のあと merge --ff-only --no-autostash。
#     未コミットの変更が衝突する・履歴が分かれているときは、作業ツリーを変えずに取り込みを飛ばす
#   - git worktree の中から呼ばれたら、同じリポジトリのメイン checkout に引き継ぐ
#   - 不正な引数を除き、結果は Markdown で返して終了コードは 0
set -uo pipefail

mode=${1:---all}
if (( $# > 1 )) || [[ "$mode" != --all && "$mode" != --claude && "$mode" != --codex ]]; then
  echo "使い方: update-skills.sh [--all | --claude | --codex]" >&2
  exit 2
fi

# 取り込みで自分自身が書き換わっても、読み込み済みの main を最後まで実行する
main() {
  local repo_root top git_dir common_dir main_root entry
  repo_root=${1:-$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}

  if ! command -v git >/dev/null 2>&1; then
    printf '## 更新\n\n`git` が見つからないので、取り込みもリンクもしていません。\n\n'
    run_checks "$repo_root"
    return
  fi
  if ! top=$(git -C "$repo_root" rev-parse --show-toplevel 2>/dev/null) ||
    [[ "$top" != "$repo_root" ]] ||
    ! git_dir=$(git -C "$repo_root" rev-parse --path-format=absolute --git-dir 2>/dev/null) ||
    ! common_dir=$(git -C "$repo_root" rev-parse --path-format=absolute --git-common-dir 2>/dev/null); then
    printf '## 更新\n\n%s を git リポジトリと判定できないので、取り込みもリンクもしていません。\n\n' "$repo_root"
    run_checks "$repo_root"
    return
  fi

  # worktree の中を更新・リンクすると、片付けたときにリンクが切れるので、メインの checkout に任せる
  if [[ $git_dir != "$common_dir" ]]; then
    main_root=""
    if IFS= read -r -d '' entry < <(git -C "$repo_root" worktree list --porcelain -z 2>/dev/null) &&
      [[ "$entry" == "worktree "* ]]; then
      main_root=${entry#worktree }
    fi
    if [[ -n "$main_root" && $# == 0 ]] &&
      [[ "$(git -C "$main_root" rev-parse --path-format=absolute --git-dir 2>/dev/null)" == "$common_dir" ]]; then
      main "$main_root"
      return
    fi
    printf '## 更新\n\nこの worktree からメインの checkout（%s）に引き継げないため、取り込みとリンクを見送りました。\n\n' "${main_root:-未確認}"
    run_checks "$repo_root"
    return
  fi

  local default_branch remote_head branch can_link=false offline_links=false expected_link_head=""
  configure_git_connection "$repo_root"
  branch=$(git -C "$repo_root" symbolic-ref --short -q HEAD 2>/dev/null)

  echo "## 更新"
  echo
  (( $# == 0 )) || echo "git worktree から呼ばれたので、メインの checkout（${repo_root}）で実行しました。"
  if remote_head=$(git -C "$repo_root" ls-remote --symref origin HEAD </dev/null 2>&1); then
    default_branch=$(awk -F '\t' '$2=="HEAD" && $1 ~ /^ref: refs\/heads\// {sub(/^ref: refs\/heads\//, "", $1); print $1}' <<<"$remote_head")
  else
    default_branch=""
    code_block "$remote_head"
  fi
  if [[ -z "$default_branch" && "$mode" == --all ]]; then
    # 従来の一括保守では、取得できない場合も手元の既定ブランチからリンクだけを行う。
    default_branch=$(git -C "$repo_root" symbolic-ref --short -q refs/remotes/origin/HEAD 2>/dev/null)
    default_branch=${default_branch#origin/}
    default_branch=${default_branch:-main}
    offline_links=true
    echo "origin の既定ブランチを確認できないため、取り込みを見送り、手元の $default_branch にいる場合だけ両環境のリンクを更新します。"
  fi
  if [[ -z "$default_branch" ]] || ! git check-ref-format "refs/heads/$default_branch"; then
    echo "origin の既定ブランチを確認できないため、取り込みとリンクを見送ります。"
  elif [[ $branch != "$default_branch" ]]; then
    # 作業中のブランチの内容を全プロジェクトにリンクしないよう、リンクも飛ばす
    echo "メインの checkout（${repo_root}）が ${branch:-detached HEAD} にあり、${default_branch} ではないので、取り込みもリンクもしていません。"
    echo "$default_branch に戻してから実行し直してください。"
  else
    if $offline_links || update "$repo_root" "$default_branch" || [[ "$mode" == --all ]]; then
      if [[ "$(git -C "$repo_root" symbolic-ref --short -q HEAD 2>/dev/null)" == "$default_branch" ]]; then
        can_link=true
      else
        echo "作業ブランチが切り替わったため、リンクを見送ります。"
      fi
    fi
  fi
  echo

  echo "## リンク"
  echo
  if $can_link && { [[ "$mode" == --all ]] || checkout_ready "$repo_root" "$default_branch" "$expected_link_head"; }; then
    link "$repo_root"
  else
    echo "飛ばしました（上の「更新」を参照）。"
  fi
  echo

  run_checks "$repo_root"
}

configure_git_connection() {
  local repo_root=$1 ssh_command
  # 鍵のパスフレーズ・ホスト鍵の確認などで入力待ちにならないようにする。
  # ssh の設定がすでにあれば、その後ろにオプションを足す（ssh は同じオプションの最初の値を使うので、利用者の指定が優先される。
  # -o を受け付けないラッパーを設定している場合は取得に失敗し、その旨を表示する）
  export GIT_TERMINAL_PROMPT=0
  ssh_command=${GIT_SSH_COMMAND:-$(git -C "$repo_root" config core.sshCommand 2>/dev/null)}
  export GIT_SSH_COMMAND="${ssh_command:-ssh} -o BatchMode=yes -o ConnectTimeout=10"
}

# 手動で変更検出を外したパスと、sparse checkout が展開していないパスを区別する。
index_flags_ready() {
  local repo_root=$1 entry path included_bytes
  local skipped=()
  while IFS= read -r -d '' entry; do
    case "$entry" in
      [a-z]' '*) return 1 ;;
      'S '*)
        path=${entry:2}
        [[ ! -e "$repo_root/$path" && ! -L "$repo_root/$path" ]] || return 1
        skipped+=("$path") ;;
    esac
  done
  (( ${#skipped[@]} )) || return 0
  [[ "$(git -C "$repo_root" config --bool core.sparseCheckout)" == true ]] || return 1
  included_bytes=$(printf '%s\0' "${skipped[@]}" | git -C "$repo_root" sparse-checkout check-rules -z | wc -c) || return 1
  (( included_bytes == 0 ))
}

# 取り込み前には、別の更新で同じ取得先まで進んでいる場合も受け入れる。リンク直前は取得した SHA だけを認める。
checkout_ready() {
  local repo_root=$1 branch=$2 head=$3 alternate_head=${4:-$3} current_head changes
  current_head=$(git -C "$repo_root" rev-parse --verify HEAD 2>/dev/null) || return 1
  if [[ "$(git -C "$repo_root" symbolic-ref --short -q HEAD 2>/dev/null)" != "$branch" ||
    ( "$current_head" != "$head" && "$current_head" != "$alternate_head" ) ]]; then
    echo "既定ブランチまたは HEAD が変わったため、操作を見送ります。"
    return 1
  fi
  if ! changes=$(GIT_OPTIONAL_LOCKS=0 git -C "$repo_root" status --porcelain --untracked-files=all); then
    echo "作業ツリーを確認できないため、操作を見送ります。"
    return 1
  fi
  if [[ -n "$changes" ]]; then
    echo "未コミットの変更があるため、取り込み・リンクを進めません。"
    return 1
  fi
  # 展開済みファイルの skip-worktree を Git が読み取り時に補正する前の値を調べる。
  if ! git -C "$repo_root" -c sparse.expectFilesOutsideOfPatterns=true ls-files -v -z | index_flags_ready "$repo_root"; then
    echo "追跡ファイルの変更を確認できません。assume-unchanged、skip-worktree、sparse checkout の設定を確認してください。"
    return 1
  fi
}

# 他方の更新と Git のロックが競合した場合だけ、単独更新のチェックから一度やり直す。
update() {
  local git_error=""
  update_once "$@" && return 0
  if [[ "$mode" != --all && ( "$git_error" == *"cannot lock ref "* || "$git_error" == *".lock"*": File exists"* ) ]]; then
    echo "別の Git 操作と競合したため、状態を確認し直して一度だけ再試行します。"
    sleep 1
    git_error=""
    update_once "$@" && return 0
  fi
  code_block "$git_error"
  return 1
}

# update_once <repo_root> <既定ブランチ>
update_once() {
  local repo_root=$1 default_branch=$2 out before after count target
  before=$(git -C "$repo_root" rev-parse --verify HEAD) || return 1
  if [[ "$mode" != --all ]] && ! checkout_ready "$repo_root" "$default_branch" "$before"; then
    return 1
  fi
  if ! out=$(LC_ALL=C git -C "$repo_root" fetch --quiet origin "+refs/heads/$default_branch:refs/remotes/origin/$default_branch" </dev/null 2>&1); then
    echo "origin から取得できませんでした。"
    git_error=$out
    return 1
  fi

  if [[ "$(git -C "$repo_root" symbolic-ref --short -q HEAD 2>/dev/null)" != "$default_branch" ]]; then
    echo "取得中に作業ブランチが切り替わったため、取り込みを見送ります。"
    return 1
  fi
  target=$(git -C "$repo_root" rev-parse --verify "refs/remotes/origin/$default_branch") || return 1
  if [[ "$mode" != --all ]] && ! git -C "$repo_root" merge-base --is-ancestor "$before" "$target"; then
    echo "手元の $default_branch から origin/$default_branch に fast-forward できないため、取り込みとリンクを見送ります。"
    return 1
  fi

  if [[ "$mode" != --all ]] && ! checkout_ready "$repo_root" "$default_branch" "$before" "$target"; then
    return 1
  fi
  if ! out=$(LC_ALL=C git -C "$repo_root" merge --ff-only --no-autostash "$target" </dev/null 2>&1); then
    echo "origin/$default_branch を取り込めませんでした。"
    git_error=$out
    return 1
  fi
  after=$(git -C "$repo_root" rev-parse --verify HEAD) || return 1
  expected_link_head=$target

  if [[ $before == "$after" ]]; then
    echo "更新なし（${after:0:12}）。"
    return
  fi
  count=$(git -C "$repo_root" rev-list --count "$before..$after")
  echo "${before:0:12} → ${after:0:12} に更新しました（$count 件のコミット）。"
  code_block "$(git -C "$repo_root" log --oneline --no-decorate -20 "$before..$after")"
  ((count <= 20)) || echo "（新しい 20 件だけ表示）"
}

# link <repo_root>
link() {
  local repo_root=$1 script out status changes
  script="$repo_root/scripts/link-skills.sh"
  if [[ ! -f $script ]]; then
    echo "\`scripts/link-skills.sh\` が見つからないので、リンクしていません。"
    return
  fi
  out=$(bash "$script" "$mode" </dev/null 2>&1)
  status=$?
  if ((status != 0)); then
    echo "リンクに失敗しました（終了コード ${status}）。"
    code_block "$out"
    return
  fi
  changes=$(grep -E '^(added|relinked|removed|skip) ' <<<"$out")
  if [[ -z $changes ]]; then
    echo "変更なし（対象のスキルはリンク済み）。"
    return
  fi
  # どちら向けの変更かわかるよう、[Claude Code] などの見出し行も残す
  code_block "$(grep -E '^(\[|(added|relinked|removed|skip) )' <<<"$out")"
  if grep -q '^added ' <<<"$changes"; then
    echo "追加したスキル・サブエージェントが表示されない場合は、新しいセッションで確認してください。"
    [[ "$mode" == --claude ]] || echo "Codex では再起動が必要な場合があります。"
  fi
}

# run_checks <repo_root>: skills-preflight の確認スクリプトを実行し、見出しを下げて載せる
run_checks() {
  local repo_root=$1
  echo "## 確認結果"
  echo
  if [[ "$mode" != --codex ]]; then
    echo "### Claude Code"
    echo
    run_check "$repo_root/.claude/skills/skills-preflight/scripts/check.sh"
    echo
  fi
  if [[ "$mode" != --claude ]]; then
    echo "### Codex（定義とリンクの状態）"
    echo
    echo "スキルごとの利用可否は、Codex から \`\$skills-preflight\` で確かめてください。"
    echo
    run_check "$repo_root/scripts/check-codex-skills.sh"
  fi
}

# run_check <check.sh>
run_check() {
  local script=$1 out status
  if [[ ! -f $script ]]; then
    echo "\`$script\` が見つかりません。"
    return
  fi
  out=$(bash "$script" </dev/null 2>&1)
  status=$?
  LC_ALL=C sed 's/^## /#### /' <<<"$out"
  ((status == 0)) || echo "（確認スクリプトが終了コード $status で終わりました）"
}

# code_block <text>
code_block() {
  [[ -n $1 ]] || return 0
  echo '```text'
  echo "$1"
  echo '```'
}

main; exit 0
