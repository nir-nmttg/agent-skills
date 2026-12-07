#!/usr/bin/env bash
# このリポジトリのスキルを使うのに必要なコマンド・ログイン・リンクがそろっているかを確かめ、
# Markdown で結果と、足りないもののインストール方法を出力する。
# Claude が了承を得て実行できるもの（Homebrew でのインストール・リンク）は、&& でつないだ 1 行のコマンドとしても出す。
#
# 使い方: check.sh
#   - 何も変更しない（インストールやログインはしない）
#   - 足りないものがあっても終了コードは 0（スキルの読み込み時に実行するため）
set -uo pipefail

script_dir=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
source "$script_dir/repo-root.sh" || exit 1
source "$script_dir/dist-common.sh" || exit 1
dist_init_git "$repo_root"
check_tracked=$DIST_TRACKED

targets_file="$repo_root/dist/targets.tsv"
if ! dist_find_target_id "$targets_file" claude-code; then
  echo "エラー: dist/targets.tsv に target ID claude-code の導入先設定がありません。" >&2
  exit 1
fi
skills_dir="$repo_root/dist/$DIST_ID/skills"
agents_src="$repo_root/dist/$DIST_ID/agents"
rules_src="$repo_root/dist/$DIST_ID/rules"
if ! dist_package_ready "$repo_root" "$DIST_ID" >/dev/null; then
  echo "エラー: Claude Code 用の配布物を読み込めません。上記の診断を確認してください。"
  exit 0
fi
link_alias=$DIST_ALIAS
link_dir=$(dist_destination "$DIST_SKILLS_ENV" "$DIST_SKILLS_DEFAULT" "$DIST_SKILLS_SUBDIR") || {
  echo "エラー: Claude Code のスキル導入先を解決できません。" >&2; exit 1;
}
agents_dir=$(dist_destination "$DIST_AGENTS_ENV" "$DIST_AGENTS_DEFAULT" "$DIST_AGENTS_SUBDIR") || {
  echo "エラー: Claude Code の agent 導入先を解決できません。" >&2; exit 1;
}
rules_dir=""
if [[ ${DIST_RULES_MODE:-} == link ]]; then
  rules_dir=$(dist_destination "$DIST_RULES_ENV" "$DIST_RULES_DEFAULT" "$DIST_RULES_SUBDIR") || {
    echo "エラー: Claude Code のルール導入先を解決できません。" >&2; exit 1;
  }
fi

has() { command -v "$1" >/dev/null 2>&1; }
ver() { "$@" 2>/dev/null | head -1 | sed 's/|/\\|/g'; }

# メインの checkout か。worktree からリンクすると worktree 削除時にリンク切れになるため、
# メインの checkout での実行を推奨し、自動実行コマンドにもメインの checkout だけを含める
main_checkout=false
wt_rc=0
dist_is_worktree "$repo_root" || wt_rc=$?
(( wt_rc == 1 )) && main_checkout=true
link_note=""
if (( wt_rc == 0 )); then
  link_note="（git worktree からは削除時にリンク切れになるため、メインの checkout で実行する）"
elif (( wt_rc != 1 )); then
  link_note="（メインの checkout か判定できないため、メインの checkout で実行する）"
fi

# git で追跡しているファイルの一覧。link-skills.sh は追跡していないスキル・エージェントを新しくリンクしないので、
# リンクの確認から外す（不足として数えると、直せない不足になる）。git で判定できないときは、すべて追跡しているとみなす
tracked() { dist_is_tracked "${1#"$repo_root"/}"; }

rows=()      # 結果の表の行
missing=()   # 足りないもの（キー）
fixes=()     # 対処方法の行
formulas=()  # brew install で入れられるもの
casks=()     # brew install --cask で入れられるもの

# 結果を記録する: add <キー> <状態 ok|ng|warn> <項目> <詳細> <使うスキル> [対処方法]
add() {
  local key=$1 state=$2 item=$3 detail=$4 used_by=$5 fix=${6:-}
  local mark
  case $state in
    ok) mark='✅' ;;
    ng) mark='❌'; missing+=("$key") ;;
    warn) mark='⚠️' ;;
  esac
  rows+=("| $mark | $item | $detail | $used_by |")
  [[ $state == ok || -z $fix ]] || fixes+=("- **$item**: $fix")
}

# 設定済みの担当から外部 CLI 認証が必要なスキルを判定する（python3 バージョン確認も同時に行う）。
plan_providers=""
implementation_providers=""
architecture_providers=""
py_checked=false
py_ok=""
py_ver=""
if has python3 && [[ -f $script_dir/review_config.py && -f $script_dir/review_providers.py ]]; then
  py_checked=true
  IFS='|' read -r py_ok py_ver plan_providers architecture_providers implementation_providers < <(
    python3 -I -S -B -c '
import sys
v = sys.version_info
ok = "1" if v >= (3, 9) else "0"
ver = f"Python {v.major}.{v.minor}.{v.micro}"
sys.path.insert(0, sys.argv[1])
try:
    import review_config, review_providers
    cfg = review_config.read_config("claude-code")
    def provs(names):
        return " ".join(dict.fromkeys(review_providers.reviewer_model(n, "claude-code")[0] for n in names))
    print("|".join((ok, ver, provs(cfg.get("plan", [])), provs(cfg.get("architecture", [])), provs(cfg.get("changes", [])))))
except Exception:
    print(f"{ok}|{ver}|||")
' "$script_dir" 2>/dev/null
  ) || true
fi
if [[ -z $plan_providers || -z $implementation_providers || -z $architecture_providers ]]; then
  add review-settings ng "クロスレビュー担当の設定" "読み取れません" "review-plan, review-changes, review-architecture, refactor-codebase" \
    "\`/configure-reviews\` で再設定する（初期化する場合のみ \`python3 -I -S -B \"$script_dir/omni_review.py\" reset --product claude-code\` を実行する）"
fi

# --- コマンド -----------------------------------------------------------------

# check_cmd <コマンド> <使うスキル> <インストール方法> <Homebrew のパッケージ（cask は cask:名前）> [バージョンを出すコマンド...]
check_cmd() {
  local cmd=$1 used_by=$2 fix=$3 pkg=$4
  shift 4
  if has "$cmd"; then
    local v=""
    (($# > 0)) && v=$(ver "$@")
    add "$cmd" ok "\`$cmd\`" "${v:-$(command -v "$cmd")}" "$used_by"
  else
    add "$cmd" ng "\`$cmd\`" "見つかりません" "$used_by" "$fix"
    case $pkg in
      cask:*) casks+=("${pkg#cask:}") ;;
      *) formulas+=("$pkg") ;;
    esac
  fi
}

# Claude のクロスレビュー担当は check_skills.py が設定と選択中の経路を診断する。

codex_users="設定で GPT（Astra・Sol）を選んだレビュー"

has_codex_reviewer() {
  case " $1 " in
    *" codex "*) return 0 ;;
    *) return 1 ;;
  esac
}
has_agy_reviewer() {
  case " $1 " in
    *" agy "*) return 0 ;;
    *) return 1 ;;
  esac
}
selected_providers_for() {
  case $1 in
    review-plan) echo "$plan_providers" ;;
    review-changes) echo "$implementation_providers" ;;
    review-architecture) echo "$architecture_providers" ;;
    refactor-codebase) echo "$plan_providers $architecture_providers $implementation_providers" ;;
    *) echo "" ;;
  esac
}

if has git && dist_is_apple_xcrun_git "$(command -v git)"; then
  git_ver=$(ver git --version)
  add git warn '`git`' "${git_ver:-/usr/bin/git}（/usr/bin/git は Apple xcrun シム）" "ほぼすべて" \
    "サンドボックス内で \`xcrun_db\` エラーが出やすいため、\`brew install git\` で Homebrew 版を導入し \`PATH\` で \`/usr/bin\` より前に配置する"
else
  check_cmd git "ほぼすべて" "\`brew install git\`（または \`xcode-select --install\`。macOS のサンドボックス環境では Homebrew 版を推奨）" git git --version
fi
needs_gpt=false
if has_codex_reviewer "$plan_providers $implementation_providers $architecture_providers"; then
  needs_gpt=true
  check_cmd codex "$codex_users" "\`brew install --cask codex\` のあと \`codex login\`" cask:codex codex --version
fi
check_cmd perl "delegate-implementation" "\`brew install perl\`（macOS には標準で入っている）" perl perl -e 'print "perl $^V\n"'
check_cmd gh "list-github-todos" "\`brew install gh\` のあと \`gh auth login\`" gh gh --version

if has python3; then
  if ! $py_checked; then
    IFS='|' read -r py_ok py_ver < <(
      python3 -I -S -c '
import sys
v = sys.version_info
print(f"{1 if v >= (3, 9) else 0}|Python {v.major}.{v.minor}.{v.micro}")
' 2>/dev/null
    ) || true
  fi
  if [[ $py_ok == 1 ]]; then
    add python3 ok '`python3`' "${py_ver:-$(command -v python3)}" "レビュー、委任、一括整備、rename-files"
  else
    add python3 ng '`python3`' "3.9 以降が必要です" "レビュー、委任、一括整備、rename-files" "Python 3.9 以降の python3 を PATH に通してください"
  fi
else
  check_cmd python3 "レビュー、委任、一括整備、rename-files" "\`brew install python\`" python
fi

# インストール方法は Homebrew 前提なので、足りないコマンドがあって Homebrew も無ければ先に入れてもらう
need_brew=false
if ((${#formulas[@]} + ${#casks[@]} > 0)) && ! has brew; then
  need_brew=true
  rows+=("| ⚠️ | Homebrew | 見つかりません | インストールに使う |")
fi

# --- ログイン -----------------------------------------------------------------

if $needs_gpt && has codex; then
  if out=$(codex login status 2>&1); then
    add codex-login ok "Codex のログイン" "$(echo "$out" | head -1)" "$codex_users"
  else
    add codex-login ng "Codex のログイン" "未ログイン" "$codex_users" "\`codex login\`"
  fi
fi

echo
echo "## クロスレビューの担当と利用経路"
echo
review_diagnostics="$script_dir/check_skills.py"
if [[ -f $review_diagnostics && ! -L $review_diagnostics ]]; then
  python3 -I -S -B "$review_diagnostics" --reviews-only --product claude-code 2>&1 || echo "レビュー担当の診断を完了できませんでした。表示されたエラーを確認してください。"
else
  echo "\`check_skills.py\` が見つからないため、設定済み担当の経路は未確認です。"
fi

if has gh; then
  if gh auth status >/dev/null 2>&1; then
    user=$(gh api user --jq .login 2>/dev/null || true)
    add gh-login ok "GitHub（gh）のログイン" "${user:+@$user}" "list-github-todos"
  else
    add gh-login ng "GitHub（gh）のログイン" "未ログイン" "list-github-todos" "\`gh auth login\`"
  fi
fi

# --- サブエージェントのリンク（agent_users のスキルに必須） ---------

agent_users="delegate-exploration, delegate-implementation, delegate-verification, review-plan, review-architecture, review-changes, refactor-codebase"
occupied_links=()
can_link=false
# 同名の項目は、リンクが切れていても link-skills.sh が保護する。
record_missing_link() {
  local link=$1
  if [[ -L $link || -e $link ]]; then
    occupied_links+=("$link")
  else
    can_link=true
  fi
}
# 指定ディレクトリ配下の .md ファイルがリンク済みか確認し、未リンク名を unlinked_items に格納する。
check_markdown_links() {
  local src_dir=$1 dest_dir=$2 strip_ext=${3:-false} f name display
  unlinked_items=()
  found_items=false
  for f in "$src_dir"/*.md; do
    [[ -f $f ]] || continue
    tracked "$f" || continue
    found_items=true
    name=$(basename "$f")
    display=$name
    $strip_ext && display=${name%.md}
    if [[ ! -L $dest_dir/$name || ! $dest_dir/$name -ef $f ]]; then
      unlinked_items+=("$display")
      record_missing_link "$dest_dir/$name"
    fi
  done
}
check_markdown_links "$agents_src" "$agents_dir" true
if ((${#unlinked_items[@]} == 0)); then
  add agents-link ok "\`$agents_dir\` へのリンク" "すべてリンク済み" "$agent_users"
else
  add agents-link ng "\`$agents_dir\` へのリンク" "未リンク: ${unlinked_items[*]}" "$agent_users"
fi

if [[ ${DIST_RULES_MODE:-} == link && -d $rules_src ]]; then
  check_markdown_links "$rules_src" "$rules_dir" false
  if $found_items; then
    if ((${#unlinked_items[@]} == 0)); then
      add rules-link ok "\`$rules_dir\` へのリンク" "すべてリンク済み" "パッシブスキル発動ルール"
    else
      add rules-link ng "\`$rules_dir\` へのリンク" "未リンク: ${unlinked_items[*]}" "パッシブスキル発動ルール"
    fi
  fi
fi

# --- git で追跡していないスキル（新しくリンクされず、すでにあるリンクは残る） --------

if $check_tracked; then
  untracked=()
  for entry in "$skills_dir"/*/SKILL.md "$agents_src"/*.md; do
    [[ -f $entry ]] || continue
    tracked "$entry" && continue
    rel=${entry#"$repo_root"/}
    untracked+=("${rel%/SKILL.md}")
  done
  if ((${#untracked[@]} == 0)); then
    add untracked ok "git で追跡していないスキル" "なし" "リンク・クロスレビュー"
  else
    add untracked warn "git で追跡していないスキル" "${untracked[*]}" "リンク・クロスレビュー" \
      "新規リンクは追跡済みの定義が対象。\`git status\` で対象を確認し、意図した定義を追跡した後に \`$repo_root/scripts/link-skills.sh --$link_alias\`${link_note} で反映する"
  fi
fi

# --- スキルごとの使える / 使えない ---------------------------------------------

skill_needs() {
  case $1 in
    review-plan | review-changes | review-architecture)
      selected=$(selected_providers_for "$1")
      case $1 in
        review-plan) needs="python3 agents-link" ;;
        *) needs="python3 git agents-link" ;;
      esac
      has_codex_reviewer "$selected" && needs+=" codex codex-login"
      [[ -n $selected ]] || needs+=" review-settings"
      echo "$needs" ;;
    delegate-implementation) echo "git python3 perl agents-link" ;;
    delegate-verification) echo "git agents-link" ;;
    delegate-exploration) echo "agents-link" ;;
    configure-reviews) echo "python3" ;;
    refactor-codebase)
      needs="git python3 agents-link"
      has_codex_reviewer "$(selected_providers_for refactor-codebase)" && needs+=" codex codex-login"
      [[ -n $plan_providers && -n $architecture_providers && -n $implementation_providers ]] || needs+=" review-settings"
      echo "$needs" ;;
    list-github-todos) echo "gh gh-login" ;;
    rename-files) echo "python3" ;;
    suggest-next-step) echo "git" ;;
    update-skills) echo "git" ;;
    *) echo "" ;;
  esac
}

ready=()
blocked=()
conditional=()
unlinked=()
for skill in "$skills_dir"/*/; do
  skill=${skill%/}
  name=$(basename "$skill")
  [[ -f $skill/SKILL.md ]] || continue
  lack=()
  if [[ ! -L $link_dir/$name || ! $link_dir/$name -ef $skill ]]; then
    lack+=(links)
    if tracked "$skill/SKILL.md"; then
      unlinked+=("$name")
      record_missing_link "$link_dir/$name"
    fi
  fi
  for need in $(skill_needs "$name"); do
    for m in ${missing[@]+"${missing[@]}"}; do
      [[ $m == "$need" ]] && lack+=("$need")
    done
  done
  if ((${#lack[@]} > 0)); then
    blocked+=("${name}（${lack[*]}）")
  elif has_agy_reviewer "$(selected_providers_for "$name")"; then
    conditional+=("${name}（上の担当別モデル診断を参照）")
  else
    ready+=("$name")
  fi
done

skill_link_users="このスキル集の全スキル（delegate-implementation の hook の guard.sh を含む）"
if ((${#unlinked[@]} == 0)); then
  add links ok "\`$link_dir\` へのリンク" "展開した追跡済みのスキルはすべてリンク済み" "$skill_link_users"
else
  add links ng "\`$link_dir\` へのリンク" "未リンク: ${unlinked[*]}" "$skill_link_users"
fi
if $can_link; then
  fixes+=("- 未作成のリンクは \`$repo_root/scripts/link-skills.sh --$link_alias\`$link_note で作成する。")
fi
for occupied in ${occupied_links[@]+"${occupied_links[@]}"}; do
  fixes+=("- \`$occupied\` の内容とリンク先を確認する。このスキル集に切り替える場合は同名の項目を退避してから \`$repo_root/scripts/link-skills.sh --$link_alias\`$link_note を実行する。")
done

# --- 出力 ---------------------------------------------------------------------

if ((${#missing[@]} == 0)); then
  echo "**確認したコマンド・ログイン・必須リンクはそろっています。**"
else
  echo "**足りないものが ${#missing[@]} 件あります。** 下の「対処方法」を実行してください。"
fi
echo
echo "| | 項目 | 状態 | 使うスキル |"
echo "| --- | --- | --- | --- |"
printf '%s\n' "${rows[@]}"
echo
echo "- 確認した前提を満たす: ${ready[*]:-なし}"
((${#conditional[@]} == 0)) || echo "- 条件付き: ${conditional[*]}"
((${#blocked[@]} == 0)) || echo "- 不足あり: ${blocked[*]}"
if ((${#fixes[@]} > 0)); then
  echo
  echo "## 対処方法"
  echo
  ! $need_brew || echo '- **Homebrew**: 先に `/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"` で入れる（https://brew.sh の手順。パスワードの入力が要る）'
  printf '%s\n' "${fixes[@]}"
fi

# Claude が了承を得て実行できるもの。&& でつないだ 1 行にし、途中で失敗したら止める。
# Homebrew がなければインストールは出さない（先に入れてもらう）
auto=() notes=()
if ! $need_brew; then
  if ((${#formulas[@]} > 0)); then
    auto+=("brew install ${formulas[*]}")
    notes+=("- \`brew install ${formulas[*]}\`: Homebrew で ${formulas[*]} を入れる")
  fi
  if ((${#casks[@]} > 0)); then
    auto+=("brew install --cask ${casks[*]}")
    notes+=("- \`brew install --cask ${casks[*]}\`: Homebrew で ${casks[*]} を入れる")
  fi
fi
if $can_link && $main_checkout; then
  printf -v link_cmd 'bash %q --%s' "$repo_root/scripts/link-skills.sh" "$link_alias"
  auto+=("$link_cmd")
  notes+=("- \`link-skills.sh --$link_alias\` は、Claude Code 用のスキル・サブエージェント・ルールをユーザー用ディレクトリにリンクし、他製品の自管理リンクや専用 CLI を解除する。新しいサブエージェントは次のセッションから使える。")
fi
if ((${#auto[@]} > 0)); then
  echo
  echo "## Claude が実行できるコマンド"
  echo
  printf '%s\n' "${notes[@]}"
  echo
  echo '```bash'
  joined=${auto[0]}
  for c in "${auto[@]:1}"; do joined+=" && $c"; done
  echo "$joined"
  echo '```'
fi
exit 0
