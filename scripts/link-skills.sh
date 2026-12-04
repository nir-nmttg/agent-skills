#!/usr/bin/env bash
# 生成済みの製品を一括でリンクする。生成・依存解決は保守側で済ませる。
set -euo pipefail

usage='使い方: scripts/link-skills.sh [--all | --claude | --codex | --登録別名] [--context-1m]'
if (( $# == 1 )) && [[ $1 == -h || $1 == --help ]]; then echo "$usage"; exit 0; fi
usage_error() { echo "$usage" >&2; exit 2; }
selection= context_1m=false
for option in "$@"; do
  case $option in
    --context-1m) $context_1m && usage_error; context_1m=true ;;
    --help) usage_error ;;
    --?*) [[ -z $selection ]] || usage_error; selection=${option#--} ;;
    *) usage_error ;;
  esac
done
selection=${selection:-all}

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
dist_lock_checkout "$root" "$0" "$@" || exit 1
registry="$root/dist/targets.tsv"
if [[ $selection != all ]] && ! dist_find_target "$registry" "$selection"; then
  echo "登録されていない製品です: $selection" >&2
  exit 2
fi

# 全対象の配布物と導入先を確かめてから、最初のリンクを変更する。
plan=$(mktemp "${TMPDIR:-/tmp}/agent-skills-links.XXXXXX")
trap 'rm -f "$plan"' EXIT
codex_config= claude_settings=
prepare_product() {
  local id=$1 alias=$2
  if $context_1m && [[ $alias == context-1m ]]; then
    echo '製品の別名 context-1m が導入オプションと重複しています。' >&2
    return 1
  fi
  [[ $selection == all || $selection == "$alias" ]] || return 0
  dist_destination "$3" "$4" "$5" >/dev/null && dist_destination "$6" "$7" "$8" >/dev/null || {
    echo "$alias の導入先に HOME または設定ディレクトリが必要です。" >&2; return 1
  }
  if $context_1m; then
    case $id in
      codex) codex_config=$(dist_destination "$6" "$7" config.toml) || return 1 ;;
      claude-code) claude_settings=$(dist_destination "$6" "$7" settings.json) || return 1 ;;
    esac
  fi
  dist_package_ready "$root" "$id" >> "$plan"
}
dist_targets "$registry" prepare_product || exit 1

context_python=
if $context_1m; then
  if [[ -z $codex_config && -z $claude_settings ]]; then
    echo '--context-1m は Codex と Claude Code の導入で使えます。' >&2
    exit 2
  fi
  context_script="$root/scripts/configure-context.py"
  if [[ ! -f $context_script || ! -r $context_script || -L $context_script ]] ||
    ! dist_is_tracked scripts/configure-context.py; then
    echo "導入に必要なファイルがありません: $context_script" >&2
    exit 1
  fi
  for candidate in python3 python3.14 python3.13 python3.12 python3.11; do
    if "$candidate" -I -S -B -c 'import tomllib' >/dev/null 2>&1; then
      context_python=$candidate
      break
    fi
  done
  if [[ -z $context_python ]]; then
    echo 'コンテキストを設定するには Python 3.11 以降が必要です。' >&2
    exit 1
  fi
  "$context_python" -I -S -B "$context_script" --check -- "$codex_config" "$claude_settings" || exit 1
fi

link_one() {
  local id=$1 kind=$2 name=$3 directory=$4 source="$root/dist/$1/$2/$3" dest="$4/$3" current
  if [[ -L $dest ]]; then
    current=$(readlink "$dest") || return 1
    if [[ $current == "$source" ]]; then echo "linked  $name"; return 0; fi
    if ! dist_is_legacy_link "$root" "$id" "$kind" "$name" "$current"; then
      [[ $kind != agents ]] || agent_conflict=true
      echo "skip $name: 別の場所へのリンクを保持します（${current}）" >&2; return 0
    fi
    [[ -L $dest && $(readlink "$dest") == "$current" ]] || return 1
    rm -f "$dest" || return 1
    ln -s "$source" "$directory/" || return 1
    echo "relinked ${name}（旧配置: ${current}）"
    migrated=true
  elif [[ -e $dest ]]; then
    [[ $kind != agents ]] || agent_conflict=true
    echo "skip $name: 同名のファイルまたはディレクトリを保持します。" >&2
  else
    ln -s "$source" "$directory/" || return 1
    echo "added   $name"
  fi
}

# 古い呼び出し名は置換先が使用可能になってから整理する。
# 削除済みの現行名は、その配布パスをGitが過去に追跡した場合だけ整理する。
clean_links() {
  local id=$1 kind=$2 directory=$3 dest name current replacement path prior
  for dest in "$directory"/*; do
    [[ -L $dest ]] || continue
    name=${dest##*/}; current=$(readlink "$dest") || return 1
    if dist_is_legacy_link "$root" "$id" "$kind" "$name" "$current"; then
      if [[ $kind == skills ]] && replacement=$(dist_legacy_replacement "$id" "$name"); then
        if [[ ! -L $directory/$replacement || ! $directory/$replacement -ef $root/dist/$id/skills/$replacement ]]; then
          echo "skip $name: 新しい名前が利用できないため旧リンクを残しました。" >&2; continue
        fi
      elif [[ -e $dest || -e $root/dist/$id/$kind/$name ]]; then
        continue
      fi
    elif [[ ! -e $dest && $current == "$root/dist/$id/$kind/$name" ]] && $DIST_TRACKED; then
      path="dist/$id/$kind/$name"
      [[ $kind != skills ]] || path="$path/SKILL.md"
      dist_is_tracked "$path" && continue
      prior=$(git --literal-pathspecs -C "$root" log -1 --format=%H -- "$path") || return 1
      [[ -n $prior ]] || continue
    else
      continue
    fi
    rm -f "$dest" || return 1
    echo "removed ${name}（旧リンク）"
    migrated=true
  done
}

install_product() {
  local id=$1 alias=$2 skill_dir agent_dir product kind name agent_conflict=false
  [[ $selection == all || $selection == "$alias" ]] || return 0
  skill_dir=$(dist_destination "$3" "$4" "$5") || return 1
  agent_dir=$(dist_destination "$6" "$7" "$8") || return 1
  mkdir -p "$skill_dir" "$agent_dir" || return 1
  echo "[$id] $skill_dir"
  while IFS=$'\t' read -r product kind name; do
    [[ $product == "$id" ]] || continue
    case $kind in
      skills) link_one "$id" "$kind" "$name" "$skill_dir" || return 1 ;;
      agents) link_one "$id" "$kind" "$name" "$agent_dir" || return 1 ;;
    esac
  done < "$plan"
  if $agent_conflict; then
    echo "skip $id: 同名のサブエージェントを保持したため、旧リンクの整理を見送りました。" >&2
    return 0
  fi
  clean_links "$id" skills "$skill_dir" || return 1
  clean_links "$id" agents "$agent_dir" || return 1
}
migrated=false
dist_targets "$registry" install_product || exit 1
if [[ -n $context_python ]]; then
  "$context_python" -I -S -B "$context_script" -- "$codex_config" "$claude_settings" || exit 1
fi
if $migrated; then
  [[ $selection == all ]] || echo '両製品を使う環境は --all で両方を張り替えてください。' >&2
  echo '新しいセッションで skills-preflight を実行してください。'
fi
