#!/usr/bin/env bash
# agent-skills を origin の既定ブランチまで fast-forward し、導入済み全環境のリンクと確認結果を表示する。
#
# 使い方: update-skills.sh --claude | --codex | --antigravity | --opencode | --installed | --all | --登録別名
#   - メインの checkout が既定ブランチにいるときだけ、取り込みとリンクを行う
#   - 取り込みは git fetch origin <既定ブランチ> のあと merge --ff-only --no-autostash。
#     未コミットの変更が衝突する・履歴が分かれているときは、作業ツリーを変えずに取り込みを飛ばす
#   - git worktree の中から呼ばれたら、同じリポジトリのメイン checkout に引き継ぐ
#   - 結果は Markdown で返す。リンク失敗は非ゼロ、不正な引数は 2
set -uo pipefail

if (( $# != 1 )) || [[ ! $1 =~ ^--[a-z0-9]+(-[a-z0-9]+)*$ ]]; then
  echo "使い方: update-skills.sh --claude | --codex | --antigravity | --opencode | --installed | --all | --登録別名" >&2
  exit 2
fi
mode=$1
script_root=$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
lib="$script_root/scripts/dist-common.sh"
if [[ ! -f $lib || ! -r $lib || -L $lib ]] ||
  { [[ -e $script_root/.git ]] && ! git -C "$script_root" ls-files --error-unmatch -- scripts/dist-common.sh >/dev/null 2>&1; }; then
  echo "管理用の実ファイルを確認してください: $lib" >&2
  exit 1
fi
source "$lib" || exit 1
selected_id=""
linked_other_ids=()
if [[ $mode == --all ]]; then
  selected_id="__all__"
elif [[ $mode == --installed ]]; then
  selected_id="__installed__"
else
  dist_find_target "$script_root/dist/targets.tsv" "${mode#--}" || { echo "登録されていない製品です: $mode" >&2; exit 2; }
  selected_id=$DIST_ID
fi

# 取り込みで自分自身が書き換わっても、読み込み済みの main を最後まで実行する
main() {
  local repo_root top git_dir common_dir main_root entry
  repo_root=${1:-$script_root}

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

  dist_lock_checkout "$repo_root" "$repo_root/scripts/update-skills.sh" "$mode" || return 1

  local default_branch remote_head branch can_link=false expected_link_head=""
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
  if [[ -z "$default_branch" ]] || ! git check-ref-format "refs/heads/$default_branch"; then
    echo "origin の既定ブランチを確認できないため、取り込みとリンクを見送ります。"
  elif [[ $branch != "$default_branch" ]]; then
    # 作業中のブランチの内容を全プロジェクトにリンクしないよう、リンクも飛ばす
    echo "メインの checkout（${repo_root}）が ${branch:-detached HEAD} にあり、${default_branch} ではないので、取り込みもリンクもしていません。"
    echo "$default_branch に戻してから実行し直してください。"
  else
    if update "$repo_root" "$default_branch"; then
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
  if $can_link && checkout_ready "$repo_root" "$default_branch" "$expected_link_head"; then
    link "$repo_root" || return 1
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

# 取り込み前には、別の更新で同じ取得先まで進んでいる場合も受け入れる。リンク直前は取得した SHA だけを認める。
checkout_ready() {
  local repo_root=$1 branch=$2 head=$3 alternate_head=${4:-$3} current_head
  current_head=$(git -C "$repo_root" rev-parse --verify HEAD 2>/dev/null) || return 1
  if [[ "$(git -C "$repo_root" symbolic-ref --short -q HEAD 2>/dev/null)" != "$branch" ||
    ( "$current_head" != "$head" && "$current_head" != "$alternate_head" ) ]]; then
    echo "既定ブランチまたは HEAD が変わったため、操作を見送ります。"
    return 1
  fi
  if ! git -C "$repo_root" diff --quiet || ! git -C "$repo_root" diff --cached --quiet; then
    echo "追跡ファイルに未コミットの変更があるため、取り込み・リンクを進めません。"
    return 1
  fi
  # 展開済みファイルの skip-worktree を Git が読み取り時に補正する前の値を調べる。
  if ! dist_index_flags_ready "$repo_root"; then
    echo "追跡ファイルの変更を確認できません。assume-unchanged、skip-worktree、sparse checkout の設定を確認してください。"
    return 1
  fi
}

# 他方の更新と Git のロックが競合した場合だけ、単独更新のチェックから一度やり直す。
update() {
  local git_error=""
  update_once "$@" && return 0
  if [[ "$git_error" == *"cannot lock ref "* || "$git_error" == *".lock"*": File exists"* ]]; then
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
  if ! checkout_ready "$repo_root" "$default_branch" "$before"; then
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
  if ! git -C "$repo_root" merge-base --is-ancestor "$before" "$target"; then
    echo "手元の $default_branch から origin/$default_branch に fast-forward できないため、取り込みとリンクを見送ります。"
    return 1
  fi

  if ! checkout_ready "$repo_root" "$default_branch" "$before" "$target"; then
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
  local repo_root=$1 script out status changes id
  local target_ids=() link_modes=() skipped_sparse=()
  linked_other_ids=()
  _has_tid() {
    local needle=$1 item
    (( ${#target_ids[@]} > 0 )) || return 1
    for item in "${target_ids[@]}"; do
      [[ $item == "$needle" ]] && return 0
    done
    return 1
  }

  if [[ $selected_id == "__all__" ]]; then
    _collect_all() { target_ids+=("$1"); }
    dist_targets "$repo_root/dist/targets.tsv" _collect_all || return 1
  else
    if [[ $selected_id != "__installed__" ]]; then
      dist_find_target_id "$repo_root/dist/targets.tsv" "$selected_id" || { echo "更新後の配布先がありません: $selected_id" >&2; return 1; }
      target_ids+=("$selected_id")
    fi
    while IFS= read -r id; do
      [[ -n $id ]] || continue
      if ! _has_tid "$id"; then
        target_ids+=("$id")
      fi
    done < <(dist_detect_installed_products "$repo_root/dist/targets.tsv")
  fi

  if (( ${#target_ids[@]} == 0 )); then
    echo "導入済みの製品が見つからないため、リンクを飛ばしました。"
    return 0
  fi

  for id in "${target_ids[@]}"; do
    dist_find_target_id "$repo_root/dist/targets.tsv" "$id" || continue
    if [[ $id != "$selected_id" && ! -f "$repo_root/dist/$id/files.txt" ]]; then
      skipped_sparse+=("$id")
      continue
    fi
    link_modes+=("--$DIST_ALIAS")
    if [[ $selected_id != "__all__" && $selected_id != "__installed__" && $id != "$selected_id" ]]; then
      linked_other_ids+=("$id")
    fi
  done

  if (( ${#skipped_sparse[@]} > 0 )); then
    for id in "${skipped_sparse[@]}"; do
      echo "注: ${id} の配布物（dist/${id}/files.txt）が未展開のため再リンクを見送りました。展開するには \`git -C ${repo_root} sparse-checkout add scripts dist/${id}\` を実行してください。"
    done
  fi

  if (( ${#link_modes[@]} == 0 )); then
    echo "展開済みの配布対象がないため、リンクを飛ばしました。"
    return 0
  fi

  script="$repo_root/scripts/link-skills.sh"
  if [[ ! -f $script ]]; then
    echo "\`scripts/link-skills.sh\` が見つからないので、リンクしていません。"
    return 1
  fi
  # オンラインで確定した既定ブランチを refs/remotes/origin/HEAD に反映し、後続の link-skills.sh と判定を一致させる。
  if [[ -n "$default_branch" ]] && git -C "$repo_root" show-ref --verify --quiet "refs/remotes/origin/$default_branch" 2>/dev/null; then
    git -C "$repo_root" symbolic-ref refs/remotes/origin/HEAD "refs/remotes/origin/$default_branch" 2>/dev/null || true
  fi
  out=$( (unset AGENT_SKILLS_PRODUCT; "${AGENT_SKILLS_BASH:-bash}" "$script" "${link_modes[@]}" </dev/null 2>&1) )
  status=$?
  if ((status != 0)); then
    echo "リンクに失敗しました（終了コード ${status}）。"
    code_block "$out"
    return "$status"
  fi
  changes=$(grep -E '^(added|relinked|removed|unlinked|skip) |^注: |^警告: ' <<<"$out")
  if [[ -z $changes ]]; then
    echo "変更なし（導入済みのスキルはリンク済み）。"
    return
  fi
  # どちら向けの変更かわかるよう、[Claude Code] などの見出し行や注意案内も残す
  code_block "$(grep -E '^(\[|(added|relinked|removed|unlinked|skip) |注: |警告: )' <<<"$out")"
  if grep -qE '^added ' <<<"$changes"; then
    echo "追加したスキル・サブエージェントが表示されない場合は、新しいセッションで確認してください。"
    if _has_tid codex; then
      echo "Codex では再起動が必要な場合があります。"
    fi
  fi
}

# run_checks <repo_root>: check-skills の確認スクリプトを実行し、見出しを下げて載せる
run_checks() {
  local repo_root=$1 id
  echo "## 確認結果"
  echo
  if [[ ! -r $repo_root/dist/targets.tsv ]]; then
    echo 'dist/targets.tsv が読めません。配布物を展開してから確認してください。'
    return
  fi
  dist_init_git "$repo_root"
  check_target_ids=()
  if [[ $selected_id == "__all__" ]]; then
    _collect_chk_all() { check_target_ids+=("$1"); }
    dist_targets "$repo_root/dist/targets.tsv" _collect_chk_all
  elif [[ $selected_id == "__installed__" ]]; then
    while IFS= read -r id; do
      [[ -n $id ]] && check_target_ids+=("$id")
    done < <(dist_detect_installed_products "$repo_root/dist/targets.tsv")
  else
    check_target_ids+=("$selected_id")
  fi
  if (( ${#check_target_ids[@]} == 0 )); then
    echo "確認対象の導入済み製品がありません。"
    echo
    return
  fi
  dist_targets "$repo_root/dist/targets.tsv" check_target
  if [[ $selected_id != "__all__" && $selected_id != "__installed__" ]] && (( ${#linked_other_ids[@]} > 0 )); then
    echo "他の導入済み製品（${linked_other_ids[*]}）も一括再リンクしました。詳細確認は各製品で \`check-skills\` を実行してください。"
    echo
  fi
}
check_target() {
  local id=$1 label checker item found=false check_hint
  (( ${#check_target_ids[@]} > 0 )) || return 0
  for item in "${check_target_ids[@]}"; do
    [[ $item == "$id" ]] && { found=true; break; }
  done
  $found || return 0
  case $id in
    claude-code) label="Claude Code"; check_hint='`/check-skills`' ;;
    codex) label="Codex"; check_hint='`agent-skills check-skills --product codex`' ;;
    antigravity) label="Antigravity"; check_hint='`agent-skills check-skills --product antigravity`' ;;
    opencode) label="OpenCode"; check_hint='`agent-skills check-skills --product opencode`' ;;
    *) label=$id; check_hint="\`agent-skills check-skills --product ${id}\`" ;;
  esac
  echo "### $label"
  echo
  if [[ ( $selected_id == "__all__" || $selected_id == "__installed__" ) && ! -f "$repo_root/dist/$id/files.txt" ]]; then
    echo "配布物（dist/${id}/files.txt）が未展開のため確認をスキップしました。展開するには \`git -C ${repo_root} sparse-checkout add scripts dist/${id}\` を実行してください。"
    echo
    return 0
  fi
  if ! checker=$(dist_preflight_script "$repo_root" "$id"); then
    echo "導入確認をスキップしました（チェッカー構成の変更を含みます）。更新後に ${check_hint} を再実行してください。"
    echo
    return 0
  fi
  run_check "$checker"
  echo
}

# run_check <check.sh|check_skills.py>
run_check() {
  local script=$1 out status py
  if [[ ! -f $script ]]; then
    echo "\`$script\` が見つかりません。"
    return
  fi
  if [[ $script == *.py ]]; then
    if ! py=$(dist_find_python "(3, 11)" "(3, 9)" </dev/null); then
      echo "Python 3.9 以上が見つからないため、\`$script\` を実行できません。"
      return
    fi
    out=$( (unset AGENT_SKILLS_PRODUCT; PYTHONSAFEPATH=1 "$py" -B -- "$script" </dev/null 2>&1) )
  else
    out=$( (unset AGENT_SKILLS_PRODUCT; "${AGENT_SKILLS_BASH:-bash}" "$script" </dev/null 2>&1) )
  fi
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

main
