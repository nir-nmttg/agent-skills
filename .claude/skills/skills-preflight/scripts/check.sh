#!/usr/bin/env bash
# このリポジトリのスキルを使うのに必要なコマンド・ログイン・リンクがそろっているかを確かめ、
# Markdown で結果と、足りないもののインストール方法を出力する。
# Claude が了承を得て実行できるもの（Homebrew でのインストール・リンク）は、&& でつないだ 1 行のコマンドとしても出す。
#
# 使い方: check.sh
#   - 何も変更しない（インストールやログインはしない）
#   - 足りないものがあっても終了コードは 0（スキルの読み込み時に実行するため）
set -uo pipefail

repo_root=$(cd -P "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)
skills_dir="$repo_root/.claude/skills"
link_dir="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills"

has() { command -v "$1" >/dev/null 2>&1; }
ver() { "$@" 2>/dev/null | head -1 | sed 's/|/\\|/g'; }

# メインの checkout か。worktree からは link-skills.sh が断り、判定できないときも worktree かもしれないので、
# どちらもリンクを Claude が実行できるコマンドに入れない
main_checkout=false
if has git && gd=$(cd "$repo_root" && git rev-parse --git-dir 2>/dev/null) && gcd=$(cd "$repo_root" && git rev-parse --git-common-dir 2>/dev/null); then
  [[ $(cd "$repo_root" && cd -P "$gd" && pwd) == "$(cd "$repo_root" && cd -P "$gcd" && pwd)" ]] && main_checkout=true
fi
link_note=""
$main_checkout || link_note="（git worktree からは実行できないので、メインの checkout で実行する）"

# git で追跡しているファイルの一覧。link-skills.sh は追跡していないスキル・エージェントを新しくリンクしないので、
# リンクの確認から外す（不足として数えると、直せない不足になる）。git で判定できないときは、すべて追跡しているとみなす
tracked_files="" check_tracked=false
if [[ -e $repo_root/.git ]] && has git && tracked_files=$(git -C "$repo_root" ls-files -- .claude/skills .claude/agents 2>/dev/null); then
  check_tracked=true
fi
# tracked <絶対パス>
tracked() { $check_tracked || return 0; grep -qxF -- "${1#"$repo_root"/}" <<<"$tracked_files"; }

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

# Claude の担当（Fable か Opus）だけなら Codex なしで動くので、クロスレビューは Codex の担当の分だけ Codex を使う
codex_users="implementation-cross-review（Sol・Astra）・plan-cross-review（Astra）・architecture-alignment-cross-review（Sol）・codebase-cleanup-workflow（Sol・Astra）"

check_cmd git "ほぼすべて" "\`xcode-select --install\`（または \`brew install git\`）" git git --version
check_cmd jq "haiku-implementation, クロスレビューの Codex の担当" "\`brew install jq\`" jq jq --version
check_cmd codex "$codex_users" "\`brew install --cask codex\` のあと \`codex login\`" cask:codex codex --version
check_cmd perl "haiku-implementation, plan-cross-review, architecture-alignment-cross-review, implementation-cross-review, codebase-cleanup-workflow" "\`brew install perl\`（macOS には標準で入っている）" perl perl -e 'print "perl $^V\n"'
check_cmd gh "gh-todo" "\`brew install gh\` のあと \`gh auth login\`" gh gh --version

if has python3 && ! python3 -I -S -c 'import sys; sys.exit(sys.version_info < (3, 9))' >/dev/null 2>&1; then
  add python3 ng '`python3`' "3.9 以降が必要です" "rename-files-by-content" "Python 3.9 以降の python3 を PATH に通してください"
else
  check_cmd python3 "rename-files-by-content" "\`brew install python\`" python python3 --version
fi

# インストール方法は Homebrew 前提なので、足りないコマンドがあって Homebrew も無ければ先に入れてもらう
need_brew=false
if ((${#formulas[@]} + ${#casks[@]} > 0)) && ! has brew; then
  need_brew=true
  rows+=("| ⚠️ | Homebrew | 見つかりません | インストールに使う |")
fi

# --- ログイン -----------------------------------------------------------------

if has codex; then
  if out=$(codex login status 2>&1); then
    add codex-login ok "Codex のログイン" "$(echo "$out" | head -1)" "$codex_users"
  else
    add codex-login ng "Codex のログイン" "未ログイン" "$codex_users" "\`codex login\`"
  fi
fi

if has gh; then
  if gh auth status >/dev/null 2>&1; then
    user=$(gh api user --jq .login 2>/dev/null || true)
    add gh-login ok "GitHub（gh）のログイン" "${user:+@$user}" "gh-todo"
  else
    add gh-login ng "GitHub（gh）のログイン" "未ログイン" "gh-todo" "\`gh auth login\`"
  fi
fi

# --- サブエージェントのリンク（agent_users のスキルに必須） ---------

agents_src="$repo_root/.claude/agents"
agents_dir="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/agents"
agent_users="haiku-explore, haiku-implementation, haiku-check, plan-cross-review, architecture-alignment-cross-review, implementation-cross-review, codebase-cleanup-workflow"
unlinked_agents=()
for f in "$agents_src"/*.md; do
  [[ -f $f ]] || continue
  tracked "$f" || continue
  name=$(basename "$f")
  [[ -L $agents_dir/$name && $(readlink "$agents_dir/$name") == "$f" ]] || unlinked_agents+=("${name%.md}")
done
if ((${#unlinked_agents[@]} == 0)); then
  add agents-link ok "\`~/.claude/agents\` へのリンク" "すべてリンク済み" "$agent_users"
else
  add agents-link ng "\`~/.claude/agents\` へのリンク" "未リンク: ${unlinked_agents[*]}" "$agent_users" \
    "\`$repo_root/scripts/link-skills.sh --claude\`${link_note}（初めて \`~/.claude/agents\` を作ったときは、新しいセッションで使う）"
fi
# haiku-implementer の hook は、ユーザー用のスキルのリンクから guard.sh を呼ぶ
if ! tracked "$skills_dir/haiku-implementation/SKILL.md"; then
  : # 追跡していないので link-skills.sh はリンクしない（下の「git で追跡していないスキル」に出る）
elif [[ -L $link_dir/haiku-implementation && $(readlink "$link_dir/haiku-implementation") == "$skills_dir/haiku-implementation" ]]; then
  add haiku-implementation-link ok "\`~/.claude/skills/haiku-implementation\` のリンク" "リンク済み" "haiku-implementation（hook の guard.sh）"
else
  add haiku-implementation-link ng "\`~/.claude/skills/haiku-implementation\` のリンク" "未リンク" "haiku-implementation（hook の guard.sh）" \
    "\`$repo_root/scripts/link-skills.sh --claude\`$link_note"
fi

# --- 他のフォルダから使うためのリンク（任意） --------------------------------

unlinked=()
for skill in "$skills_dir"/*/; do
  skill=${skill%/}
  name=$(basename "$skill")
  [[ -f $skill/SKILL.md ]] || continue
  tracked "$skill/SKILL.md" || continue
  [[ -L $link_dir/$name && $(readlink "$link_dir/$name") == "$skill" ]] || unlinked+=("$name")
done
if ((${#unlinked[@]} == 0)); then
  add links ok "\`~/.claude/skills\` へのリンク（任意）" "すべてリンク済み" "他のフォルダで使うとき"
else
  add links warn "\`~/.claude/skills\` へのリンク（任意）" "未リンク: ${unlinked[*]}" "他のフォルダで使うとき" \
    "（他のフォルダでも使うなら）\`$repo_root/scripts/link-skills.sh --claude\`"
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
      "新規リンクは追跡済みの定義が対象。\`git status\` で対象を確認し、意図した定義を追跡した後に \`$repo_root/scripts/link-skills.sh --claude\`${link_note} で反映する"
  fi
fi

# --- スキルごとの使える / 使えない ---------------------------------------------

skill_needs() {
  case $1 in
    plan-cross-review) echo "perl agents-link" ;;
    implementation-cross-review) echo "git perl agents-link" ;;
    architecture-alignment-cross-review) echo "git perl agents-link" ;;
    haiku-implementation) echo "git jq perl agents-link haiku-implementation-link" ;;
    haiku-check) echo "git agents-link" ;;
    haiku-explore) echo "agents-link" ;;
    codebase-cleanup-workflow) echo "git perl agents-link" ;;
    gh-todo) echo "gh gh-login" ;;
    rename-files-by-content) echo "python3" ;;
    skills-update) echo "git" ;;
    *) echo "" ;;
  esac
}

# Codex の担当（Astra か Sol）を動かすのに必要なものがそろっているか
codex_ready() {
  local m
  for m in ${missing[@]+"${missing[@]}"}; do
    [[ $m == jq || $m == codex || $m == codex-login ]] && return 1
  done
  return 0
}

ready=()
blocked=()
for skill in "$skills_dir"/*/; do
  name=$(basename "$skill")
  [[ -f $skill/SKILL.md ]] || continue
  lack=()
  for need in $(skill_needs "$name"); do
    for m in ${missing[@]+"${missing[@]}"}; do
      [[ $m == "$need" ]] && lack+=("$need")
    done
  done
  if ((${#lack[@]} > 0)); then
    blocked+=("${name}（${lack[*]}）")
  elif [[ $name == architecture-alignment-cross-review ]] && ! codex_ready; then
    ready+=("${name}（Opus のみ）")
  elif [[ $name == implementation-cross-review || $name == codebase-cleanup-workflow ]] && ! codex_ready; then
    ready+=("${name}（Opus か Fable のみ）")
  elif [[ $name == *-cross-review ]] && ! codex_ready; then
    ready+=("${name}（Fable のみ）")
  else
    ready+=("$name")
  fi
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
for m in ${missing[@]+"${missing[@]}"}; do
  if [[ $m == agents-link || $m == haiku-implementation-link ]] && $main_checkout; then
    printf -v link_cmd 'bash %q --claude' "$repo_root/scripts/link-skills.sh"
    auto+=("$link_cmd")
    notes+=("- \`link-skills.sh --claude\`: Claude Code のすべてのスキルとサブエージェントを \`~/.claude/\` にリンクする（ほかのフォルダでも自動で使われるスキルが動くようになる。サブエージェントは新しいセッションから使える）")
    break
  fi
done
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
