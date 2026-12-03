#!/usr/bin/env bash
# Claude Code / Codex のスキルとサブエージェントの定義を、それぞれのユーザー用ディレクトリへリンクする。
#
# 使い方: scripts/link-skills.sh [--all | --claude | --codex]
#   - 省略時は両方。Claude: ~/.claude/skills と ~/.claude/agents、Codex: ~/.agents/skills と ~/.codex/agents
#   - 未リンクのスキル・エージェントはリンクを作る（このリポジトリを指すリンクは張り直す）
#   - 同名で切れたリンクは、別の場所を指していても張り直す（リポジトリを移したとき）
#   - 同名の別ファイル・ディレクトリや、別の場所への切れていないリンクがあれば、触らずに警告する
#   - 削除したスキル・エージェントを指したまま切れているリンクは取り除く
#   - git で追跡していないスキル・エージェントは新しくリンクしない（すでにあるリンクは残して知らせる）
#   - git worktree の中で実行したときは、何もせずにメインの checkout で実行し直すよう案内する
set -euo pipefail

target=all
if (( $# > 1 )); then
  echo "使い方: scripts/link-skills.sh [--all | --claude | --codex]" >&2
  exit 2
fi
case "${1:---all}" in
  --all) target=all ;;
  --claude) target=claude ;;
  --codex) target=codex ;;
  -h|--help)
    echo "使い方: scripts/link-skills.sh [--all | --claude | --codex]"
    echo "省略時は両方。Claude → ~/.claude/skills・~/.claude/agents、Codex → ~/.agents/skills・~/.codex/agents"
    exit 0 ;;
  *) echo "不明な引数: $1" >&2; exit 2 ;;
esac

repo_root=$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

# worktree の中を指すリンクは、worktree を片付けると切れるので張らない
if git_dir=$(git -C "$repo_root" rev-parse --path-format=absolute --git-dir 2>/dev/null) &&
  common_dir=$(git -C "$repo_root" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) &&
  [[ "$git_dir" != "$common_dir" ]]; then
  echo "git worktree の中なのでリンクしません。メインの checkout で実行し直してください:" >&2
  printf '  bash %q --%s\n' "$(dirname "$common_dir")/scripts/link-skills.sh" "$target" >&2
  exit 1
fi
# git で追跡しているファイルの一覧（リポジトリのルートからの相対パス）。ほかのツールが作った取り込んでいないコピーを、
# ほかのフォルダや Codex のレビュアーに見せないために使う。git の管理下でない（アーカイブで取得した）ときは、
# すべてリンクする。git の管理下なのに判定できないときは、リンクを変えずに止める
check_tracked=false
tracked_files=""
if [[ -e "$repo_root/.git" ]]; then
  if ! command -v git >/dev/null 2>&1 || ! tracked_files=$(git -C "$repo_root" ls-files); then
    echo "エラー: git で追跡しているかを判定できないため、リンクを変えずに終えます（git の状態を確かめてから実行し直してください）" >&2
    exit 1
  fi
  check_tracked=true
fi
# tracked <リポジトリのルートからの相対パス>
tracked() {
  $check_tracked || return 0
  grep -qxF -- "$1" <<<"$tracked_files"
}

sparse_checkout=false
if $check_tracked && [[ "$(git -C "$repo_root" config --bool core.sparseCheckout)" == true ]]; then
  sparse_checkout=true
fi

migrated=false
other_needs_migration=false

# 同じ checkout の旧配置にあった定義が消えたか。フォルダに個人用ファイルだけが残る場合もある。
moved_definition() {
  local current=$1 old_entry=$2 kind=$3
  [[ $current == "$old_entry" ]] || return 1
  [[ ! -e $current ]] ||
    [[ $kind == skills && -d $current && ! -L $current && ! -e $current/SKILL.md && ! -L $current/SKILL.md ]]
}

# 改名前のリンクを持つ環境にだけ、新しいリンクと sparse checkout の必要なパスを案内する。
check_renamed_skills() {
  local relative=$1 dest_dir=$2 old_src_dir=$3 src_dir="$repo_root/$1"
  local link name current replacement
  for link in "$dest_dir"/*; do
    [[ -L $link ]] || continue
    name=${link##*/}
    case "$relative/$name" in
      claude/skills/haiku-explore | codex/skills/luna-explore) replacement=delegate-exploration ;;
      claude/skills/haiku-implementation | codex/skills/luna-implementation) replacement=delegate-implementation ;;
      claude/skills/haiku-check | codex/skills/luna-check) replacement=delegate-verification ;;
      claude/skills/plan-cross-review) replacement=plan-review ;;
      claude/skills/architecture-alignment-cross-review) replacement=architecture-alignment-review ;;
      claude/skills/implementation-cross-review) replacement=implementation-review ;;
      *) continue ;;
    esac
    current=$(readlink "$link") || continue
    moved_definition "$current" "$src_dir/$name" skills ||
      moved_definition "$current" "$old_src_dir/$name" skills || continue

    if [[ $replacement == delegate-implementation ]] &&
      tracked "$relative/$name/scripts" && tracked "$relative/$name/references"; then
      if [[ -d $src_dir/$name/scripts && -r $src_dir/$name/references/recovery.md && -f $src_dir/$replacement/SKILL.md ]]; then
        if [[ $current == "$old_src_dir/$name" && ( $target == all || $target == "${relative%%/*}" ) ]]; then
          ln -sfn "$src_dir/$name" "$link"
          printf 'relinked %s（改名前の実行用）\n' "$name"
          migrated=true
        fi
      elif $sparse_checkout; then
        printf 'skip [%s の実装委任] 改名前の実行を続けるには、メインの checkout で git sparse-checkout add %s/%s %s/%s を実行してからリンクを更新してください。\n' \
          "${relative%%/*}" "$relative" "$replacement" "$relative" "$name" >&2
      fi
    fi
    if [[ $target != all && $target != "${relative%%/*}" && ! -e $dest_dir/$replacement ]]; then
      other_needs_migration=true
    fi
  done
}

# link_entries <製品/定義ディレクトリ> <dest_dir> <label> <skills | md | toml> <旧配置の相対パス>
# skills は SKILL.md のあるフォルダを、md / toml は同じ拡張子のファイルをリンクする
link_entries() {
  local src_dir="$repo_root/$1" dest_dir=$2 label=$3 kind=$4 old_src_dir="$repo_root/$5"
  local entry name dest current link rel what retarget

  if [[ $kind == skills ]]; then
    check_renamed_skills "$1" "$dest_dir" "$old_src_dir"
  fi
  if [[ $target != all && $target != "${1%%/*}" ]]; then
    # 旧版で片方だけ更新しても checkout の定義は両方移る。未指定側は旧リンクの有無だけを確認する。
    $other_needs_migration && return 0
    for link in "$dest_dir"/*; do
      name=${link##*/}
      [[ -L $link ]] || continue
      current=$(readlink "$link") || continue
      moved_definition "$current" "$old_src_dir/$name" "$kind" || continue
      rel="$1/$name"
      [[ $kind != skills ]] || rel=$rel/SKILL.md
      if [[ -e $repo_root/$rel ]] || { $check_tracked && tracked "$rel"; }; then
        other_needs_migration=true
        break
      fi
    done
    return 0
  fi

  echo "[$label] $dest_dir"
  mkdir -p "$dest_dir"

  for entry in "$src_dir"/*; do
    if [[ $kind == skills ]]; then
      [[ -f "$entry/SKILL.md" ]] || continue
    else
      [[ -f "$entry" && "$entry" == *."$kind" ]] || continue
    fi
    name=$(basename "$entry")
    dest="$dest_dir/$name"
    retarget=false

    rel=${entry#"$repo_root"/}
    [[ $kind != skills ]] || rel=$rel/SKILL.md
    if ! tracked "$rel"; then
      if [[ -L "$dest" && "$dest" -ef "$entry" ]]; then
        what=ディレクトリ
        [[ $kind == skills ]] || what=ファイル
        echo "skip $name: git で追跡していないが、リンク済みです（不要なら、git status で中身を確かめてから${what}を消し、再実行すると切れたリンクとして片付きます）" >&2
      else
        echo "skip $name: git で追跡していません（git add するとリンクされます）" >&2
      fi
      continue
    fi

    if [[ -L "$dest" ]]; then
      current=$(readlink "$dest")
      if [[ "$current" == "$entry" ]]; then
        echo "linked  $name"
        continue
      fi
      if moved_definition "$current" "$old_src_dir/$name" "$kind"; then
        ln -sfn "$entry" "$dest"
        echo "relinked ${name}（旧配置: ${current}）"
        migrated=true
        continue
      fi
      if [[ ! -e "$dest" ]]; then
        ln -sfn "$entry" "$dest"
        echo "relinked ${name}（リンク切れ: ${current}）"
        continue
      fi
      if [[ $kind == toml || "$current" != "$src_dir"/* ]]; then
        echo "skip $name: 別の場所へのリンクがあります（${current}）" >&2
        continue
      fi
      # このリポジトリの別のエントリを指すリンクでも、指す先を追跡していなければ張り替えない（ユーザーが選んだリンクかもしれない）
      rel=${current#"$repo_root"/}
      [[ ! -d "$current" ]] || rel=$rel/SKILL.md
      if ! tracked "$rel"; then
        echo "skip $name: git で追跡していない ${rel%/SKILL.md} を指すリンクがあります（張り替えるなら、そのリンクを消してから再実行）" >&2
        continue
      fi
      retarget=true
    elif [[ -e "$dest" ]]; then
      echo "skip $name: 同名のファイルかディレクトリがあります（${dest}）" >&2
      continue
    fi

    if $retarget; then
      ln -sfn "$entry" "$dest"
    elif ! ln -s "$entry" "$dest_dir/"; then
      if [[ -e "$dest" || -L "$dest" ]]; then
        echo "skip $name: 同名のファイルかリンクが作られました（${dest}）" >&2
        continue
      fi
      return 1
    fi
    echo "added   $name"
  done

  # このリポジトリから消えたスキル・エージェントを指す、切れたリンクを片付ける
  for link in "$dest_dir"/*; do
    [[ -L "$link" && ! -e "$link" ]] || continue
    current=$(readlink "$link") || { [[ ! -L $link ]] && continue; return 1; }
    case "$current" in
      "$src_dir"/*) rel=${current#"$repo_root"/} ;;
      "$old_src_dir/${link##*/}") rel="${src_dir#"$repo_root"/}/${link##*/}" ;;
      *) continue ;;
    esac
    # sparse checkout で展開していない定義や、改名前の実行用の scripts リンクは残す。
    [[ $kind != skills ]] || rel=$rel/SKILL.md
    if $sparse_checkout && { tracked "$rel" || { [[ $kind == skills ]] && tracked "${rel%/SKILL.md}/scripts"; }; }; then
      continue
    fi
    rm -f "$link"
    echo "removed $(basename "$link")（リンク切れ）"
  done
}

link_entries claude/skills "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills" "Claude Code" skills .claude/skills
link_entries claude/agents "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/agents" "Claude Code（エージェント）" md .claude/agents
if [[ $target != claude || -n ${HOME:-} ]]; then
  link_entries codex/skills "$HOME/.agents/skills" "Codex" skills .agents/skills
fi
if [[ $target != claude || -n ${CODEX_HOME:-${HOME:-}} ]]; then
  link_entries codex/agents "${CODEX_HOME:-$HOME/.codex}/agents" "Codex（エージェント）" toml .codex/agents
fi
if $other_needs_migration; then
  # 旧版の更新コマンドも skip を表示するので、指定側が変更済みでも復旧方法が届く。
  echo "skip [スキルの移行] 未指定の環境に移動・改名前のリンクがあります。両環境を使う場合は必要なパスを展開し、メインの checkout で scripts/link-skills.sh --all を実行してください。" >&2
fi
if $migrated; then
  echo "[導入確認] 新しいセッションで Claude Code の /skills-preflight または Codex の \$skills-preflight を実行してください。"
fi
