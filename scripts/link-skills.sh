#!/usr/bin/env bash
# 生成済みの製品を一括でリンクする。生成・依存解決は保守側で済ませる。
set -euo pipefail

usage='使い方: scripts/link-skills.sh [--all | --claude | --codex | --antigravity | --登録別名] [--rules]'
if (( $# == 1 )) && [[ $1 == -h || $1 == --help ]]; then echo "$usage"; exit 0; fi
usage_error() { echo "$usage" >&2; exit 2; }
selection= sync_rules=false
for option in "$@"; do
  case $option in
    --rules) $sync_rules && usage_error; sync_rules=true ;;
    --help) usage_error ;;
    --?*) [[ -z $selection ]] || usage_error; selection=${option#--} ;;
    *) usage_error ;;
  esac
done

root=$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
lib="$root/scripts/dist-common.sh"
if [[ ! -f $lib || ! -r $lib || -L $lib ]] ||
  { [[ -e $root/.git ]] && ! git -C "$root" ls-files --error-unmatch -- scripts/dist-common.sh >/dev/null 2>&1; }; then
  echo "管理用の実ファイルを確認してください: $lib" >&2
  exit 1
fi
source "$lib"
dist_init_git "$root" true || exit 1
if $DIST_TRACKED; then
  git_dir=$(git -C "$root" rev-parse --path-format=absolute --git-dir)
  common_dir=$(git -C "$root" rev-parse --path-format=absolute --git-common-dir)
  if [[ $git_dir != "$common_dir" ]]; then
    printf 'worktree からはリンクしません。メイン checkout の %q を使ってください。\n' "$(dirname "$common_dir")/scripts/link-skills.sh" >&2
    exit 1
  fi
fi
for file in .agent-skills-root dist/targets.tsv scripts/dist-common.sh scripts/update-skills.sh; do
  if [[ ! -f $root/$file || ! -r $root/$file || -L $root/$file ]] || ! dist_is_tracked "$file"; then
    echo "導入に必要なファイルがありません: $file" >&2
    exit 1
  fi
done
# 以前の update-skills.sh は暗黙の既定値を --all にして、ロックを引き継いで新版へ渡す。
# その呼び出しだけは既存2製品を維持する。新版の明示的な --all は marker で区別する。
if [[ $selection == all ]]; then
  if [[ ${AGENT_SKILLS_LINK_LOCK:-} == "$root" && ${AGENT_SKILLS_LINK_ALL_PRODUCTS:-} != 1 ]]; then
    selection=
  else
    export AGENT_SKILLS_LINK_ALL_PRODUCTS=1
  fi
fi
dist_lock_checkout "$root" "$0" "$@" || exit 1
registry="$root/dist/targets.tsv"
if [[ -n $selection && $selection != all ]] && ! dist_find_target "$registry" "$selection"; then
  echo "登録されていない製品です: $selection" >&2
  exit 2
fi

# 全対象の配布物と導入先を確かめてから、最初のリンクを変更する。
plan=$(mktemp "${TMPDIR:-/tmp}/agent-skills-links.XXXXXX")
trap 'rm -f "$plan"' EXIT
selected_product() {
  local id=$1 alias=$2
  [[ $selection == all || $selection == "$alias" ||
    ( -z $selection && ( $id == claude-code || $id == codex ) ) ]]
}
prepare_product() {
  local id=$1 alias=$2
  if $sync_rules && [[ $alias == rules ]]; then
    echo '製品の別名 rules が導入オプションと重複しています。' >&2
    return 1
  fi
  selected_product "$id" "$alias" || return 0
  dist_destination "$3" "$4" "$5" >/dev/null && dist_destination "$6" "$7" "$8" >/dev/null || {
    echo "$alias の導入先に HOME または設定ディレクトリが必要です。" >&2; return 1
  }
  if [[ ${12:--} != - ]]; then
    dist_destination "$9" "${10}" "${11}" >/dev/null || {
      echo "$alias のルール導入先に HOME または設定ディレクトリが必要です。" >&2; return 1
    }
  fi
  dist_package_ready "$root" "$id" >> "$plan"
}
dist_targets "$registry" prepare_product || exit 1

rules_script="$root/scripts/configure-rules.py"
if $sync_rules; then
  if [[ ! -f $rules_script || ! -r $rules_script || -L $rules_script ]] ||
    ! dist_is_tracked scripts/configure-rules.py; then
    echo "導入に必要なファイルがありません: $rules_script" >&2
    exit 1
  fi
  check_marker_rules() {
    local id=$1 alias=$2 rules_env=${9:--} rules_default=${10:--} rules_subdir=${11:--} rules_mode=${12:--}
    selected_product "$id" "$alias" || return 0
    [[ $rules_mode == marker ]] || return 0
    local dest src="$root/dist/$id/rules/agent-skills.md"
    [[ -f $src ]] || return 0
    dest=$(dist_destination "$rules_env" "$rules_default" "$rules_subdir") || return 1
    if [[ -e $dest && ! -L $dest ]]; then
      python3 -I -S -B "$rules_script" --check "$src" "$dest" || return 1
    fi
  }
  dist_targets "$registry" check_marker_rules || exit 1
fi

link_one() {
  local id=$1 kind=$2 name=$3 directory=$4 source="$root/dist/$1/$2/$3" dest="$4/$3" current
  if [[ -L $dest ]]; then
    current=$(readlink "$dest") || return 1
    if [[ $current == "$source" ]]; then echo "linked  $name"; return 0; fi
    [[ $kind != agents ]] || agent_conflict=true
    echo "skip $name: 別の場所へのリンクを保持します（${current}）" >&2
  elif [[ -e $dest ]]; then
    [[ $kind != agents ]] || agent_conflict=true
    echo "skip $name: 同名のファイルまたはディレクトリを保持します。" >&2
  else
    ln -s "$source" "$directory/" || return 1
    echo "added   $name"
  fi
}

# 削除済みの定義は、その配布パスを Git が過去に追跡した場合だけ整理する。
clean_links() {
  local id=$1 kind=$2 directory=$3 dest name current path prior
  $DIST_TRACKED || return 0
  for dest in "$directory"/*; do
    [[ -L $dest && ! -e $dest ]] || continue
    name=${dest##*/}
    current=$(readlink "$dest") || return 1
    path="dist/$id/$kind/$name"
    [[ $current == "$root/$path" ]] || continue
    [[ $kind != skills ]] || path="$path/SKILL.md"
    dist_is_tracked "$path" && continue
    prior=$(git --literal-pathspecs -C "$root" log -1 --format=%H -- "$path") || return 1
    [[ -n $prior ]] || continue
    [[ -L $dest && ! -e $dest && $(readlink "$dest") == "$current" ]] || continue
    rm -f "$dest" || return 1
    echo "removed ${name}（配布終了）"
  done
}

install_marker_rule() {
  local id=$1 name=$2 dest=$3 source="$root/dist/$1/rules/$2" current
  mkdir -p "$(dirname "$dest")" || return 1
  if [[ -L $dest ]]; then
    current=$(readlink "$dest") || return 1
    if [[ $current == "$source" ]]; then echo "linked  $dest"; return 0; fi
    echo "skip $dest: 別の場所へのリンクを保持します（${current}）" >&2
  elif [[ -e $dest ]]; then
    if $sync_rules; then
      python3 -I -S -B "$rules_script" "$source" "$dest" || return 1
    else
      echo "skip $dest: 既存のルールファイルを保持します（追記するには --rules を付けて実行してください）。" >&2
    fi
  else
    ln -s "$source" "$dest" || return 1
    echo "added   $dest"
  fi
}

install_product() {
  local id=$1 alias=$2 skill_dir agent_dir rules_env=${9:--} rules_default=${10:--} rules_subdir=${11:--} rules_mode=${12:--}
  local rules_dest= product kind name agent_conflict=false
  selected_product "$id" "$alias" || return 0
  skill_dir=$(dist_destination "$3" "$4" "$5") || return 1
  agent_dir=$(dist_destination "$6" "$7" "$8") || return 1
  mkdir -p "$skill_dir" "$agent_dir" || return 1
  if [[ $rules_mode != - ]]; then
    rules_dest=$(dist_destination "$rules_env" "$rules_default" "$rules_subdir") || return 1
    if [[ $rules_mode == link ]]; then
      mkdir -p "$rules_dest" || return 1
    fi
  fi
  echo "[$id] $skill_dir"
  while IFS=$'\t' read -r product kind name; do
    [[ $product == "$id" ]] || continue
    case $kind in
      skills) link_one "$id" "$kind" "$name" "$skill_dir" || return 1 ;;
      agents) link_one "$id" "$kind" "$name" "$agent_dir" || return 1 ;;
      rules)
        if [[ $rules_mode == link ]]; then
          link_one "$id" "$kind" "$name" "$rules_dest" || return 1
        elif [[ $rules_mode == marker ]]; then
          install_marker_rule "$id" "$name" "$rules_dest" || return 1
        fi ;;
    esac
  done < "$plan"
  if $agent_conflict; then
    echo "skip $id: 同名のサブエージェントを保持したため、配布終了したリンクの整理を見送りました。" >&2
    return 0
  fi
  clean_links "$id" skills "$skill_dir" || return 1
  clean_links "$id" agents "$agent_dir" || return 1
  if [[ $rules_mode == link ]]; then
    clean_links "$id" rules "$rules_dest" || return 1
  fi
}
dist_targets "$registry" install_product || exit 1
