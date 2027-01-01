#!/usr/bin/env bash
# 生成済みの製品を複数環境へ加算導入・一括再同期・個別解除する。生成・依存解決は保守側で済ませる。
set -euo pipefail

usage='使い方: scripts/link-skills.sh [--claude] [--codex] [--antigravity] [--opencode] | --all | --installed [--backup-replace] / --unlink (--claude | --codex | --antigravity | --opencode | --all)'
if (( $# == 1 )) && [[ $1 == -h || $1 == --help ]]; then echo "$usage"; exit 0; fi
usage_error() { echo "$usage" >&2; exit 2; }

selections=()
select_all=false
select_installed=false
unlinking=false
backup_replace=false

has_selection_alias() {
  local needle=$1 item
  if (( ${#selections[@]} == 0 )); then return 1; fi
  for item in "${selections[@]}"; do
    [[ $item == "$needle" ]] && return 0
  done
  return 1
}

for option in "$@"; do
  case $option in
    --rules)
      echo 'エラー: --rules は廃止されました。グローバル指示ファイルの導入・同期には対応していません。' >&2
      exit 2 ;;
    --switch)
      echo 'エラー: --switch は複数環境同時導入への移行に伴い廃止されました。追加導入は `scripts/link-skills.sh --<製品>`、個別解除は `scripts/link-skills.sh --unlink --<製品>` を使ってください。' >&2
      exit 2 ;;
    --backup-replace) $backup_replace && usage_error; backup_replace=true ;;
    --unlink) $unlinking && usage_error; unlinking=true ;;
    --all) $select_all && usage_error; select_all=true ;;
    --installed) $select_installed && usage_error; select_installed=true ;;
    --allow-dirty|--takeover-runtime) ;; # 後方互換のため受理（既定で許可）
    --help|-h) usage_error ;;
    --?*)
      alias_name=${option#--}
      has_selection_alias "$alias_name" && usage_error
      selections+=("$alias_name") ;;
    *) usage_error ;;
  esac
done

if $select_all && { $select_installed || (( ${#selections[@]} > 0 )); }; then usage_error; fi
if $select_installed && { $unlinking || (( ${#selections[@]} > 0 )); }; then usage_error; fi
if $unlinking && $backup_replace; then usage_error; fi
if ! $select_all && ! $select_installed && (( ${#selections[@]} == 0 )); then usage_error; fi

root=$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
lib="$root/scripts/dist-common.sh"
if [[ ! -f $lib || ! -r $lib ]]; then
  echo "管理用のファイルを確認してください: $lib" >&2
  exit 1
fi
source "$lib"
dist_init_git "$root"
if $DIST_TRACKED && dist_is_worktree "$root"; then
  echo "警告: git worktree からリンクします（worktree を削除するとリンク切れになります）。" >&2
fi
for file in .agent-skills-root dist/targets.tsv scripts/update-skills.sh; do
  if [[ ! -f $root/$file || ! -r $root/$file ]]; then
    echo "導入に必要なファイルがありません: $file" >&2
    exit 1
  fi
done
dist_lock_checkout "$root" "$0" "$@" || exit 1
registry="$root/dist/targets.tsv"

# CLI 対象製品一覧を変更前に 1 回読み込み・検証し、読取失敗と対象外を区別する
cli_targets_list=""
if [[ -e "$root/dist/cli-targets.txt" || -L "$root/dist/cli-targets.txt" ]]; then
  if ! cli_targets_list=$(dist_cli_targets "$root"); then
    echo "エラー: dist/cli-targets.txt を読み込めません。" >&2
    exit 1
  fi
fi

is_cli_target_cached() {
  [[ -n $cli_targets_list ]] && grep -qxF -- "$1" <<<"$cli_targets_list"
}

# 対象製品 ID 集合を解決
selected_ids=()
has_selected_id() {
  local needle=$1 item
  if (( ${#selected_ids[@]} == 0 )); then return 1; fi
  for item in "${selected_ids[@]}"; do
    [[ $item == "$needle" ]] && return 0
  done
  return 1
}

if $select_all; then
  collect_all_ids() { selected_ids+=("$1"); }
  dist_targets "$registry" collect_all_ids || exit 1
elif $select_installed; then
  while IFS= read -r id; do
    [[ -n $id ]] || continue
    has_selected_id "$id" || selected_ids+=("$id")
  done < <(dist_detect_installed_products "$registry")
  if (( ${#selected_ids[@]} == 0 )); then
    echo "導入済みの製品が見つかりません。例: \`scripts/link-skills.sh --claude --codex --antigravity --opencode\` または \`scripts/link-skills.sh --all\` を実行してください。" >&2
    exit 1
  fi
else
  for alias_name in "${selections[@]}"; do
    if ! dist_find_target "$registry" "$alias_name"; then
      echo "登録されていない製品です: $alias_name" >&2
      exit 2
    fi
    has_selected_id "$DIST_ID" || selected_ids+=("$DIST_ID")
  done
fi

selected_has_cli=false
for id in "${selected_ids[@]}"; do
  if is_cli_target_cached "$id"; then
    selected_has_cli=true
    break
  fi
done
if ! $selected_has_cli && [[ -z $cli_targets_list ]]; then
  for id in "${selected_ids[@]}"; do
    if [[ $id == codex || $id == antigravity || $id == opencode ]]; then
      echo "エラー: dist/cli-targets.txt が見つかりません。" >&2
      exit 1
    fi
  done
fi

# 未作成ディレクトリを遡る際もリンク切れ symlink・通常ファイル・書込不可を拒否する
resolve_physical_path() {
  local target=$1 require_writable=${2:-false} suffix=""
  while [[ ! -d $target ]]; do
    if [[ -L $target || -e $target ]]; then
      return 1
    fi
    local base=${target##*/}
    suffix="/$base$suffix"
    local parent=${target%/*}
    [[ $parent != "$target" ]] || break
    target=${parent:-/}
  done
  local phys
  phys=$(cd -P "$target" 2>/dev/null && pwd) || return 1
  if $require_writable && [[ ! -w $phys ]]; then
    return 1
  fi
  printf '%s%s' "${phys%/}" "$suffix"
}

backup_path() {
  local target=$1 stamp backup_dir name backup
  stamp=$(date +%Y%m%d%H%M%S)
  backup_dir="${XDG_STATE_HOME:-$HOME/.local/state}/agent-skills/backup/${stamp}"
  mkdir -p "$backup_dir" || return 1
  name=$(basename "$target")
  backup="${backup_dir}/${name}"
  while [[ -e $backup || -L $backup ]]; do
    backup="${backup}.1"
  done
  mv -- "$target" "$backup" || return 1
  echo "backup  $target -> $backup" >&2
}

py_bin=
ensure_python() {
  if [[ -n $py_bin ]]; then return 0; fi
  py_bin=$(dist_find_python "(3, 11)" "(3, 9)") || { echo 'エラー: Python 3.9 以降が必要です。' >&2; return 1; }
}

bin_dir=$(dist_bin_dir 2>/dev/null || true)
cli_cfg=$(dist_cli_config_path 2>/dev/null || true)
launcher_src="$root/scripts/agent-skills"
entry_link=
[[ -z $bin_dir ]] || entry_link="$bin_dir/agent-skills"

# 生存リンクは管理マーカーを検証し、管理元不明リンクを保護する
is_self_managed_entry_link() {
  local link_path=$1 current_target
  [[ -L $link_path ]] || return 1
  current_target=$(readlink "$link_path") || return 1
  if [[ $current_target == /*/scripts/agent-skills ]]; then
    if [[ ! -e $link_path ]]; then
      return 0
    fi
    [[ -f "${current_target%/scripts/agent-skills}/.agent-skills-root" ]]
    return
  fi
  return 1
}

is_self_managed_dist_link() {
  local dest=$1 current=$2 suffix="/dist/$3/$4/$5" root_dir
  [[ $current == /*"$suffix" ]] || return 1
  if [[ -e $dest ]]; then
    root_dir=${current%"$suffix"}
    [[ -f "$root_dir/.agent-skills-root" ]] || return 1
  fi
  return 0
}

# Codex 0.179.0 以降でエージェントロール TOML のシンボリックリンクが ELOOP で拒否されるため実ファイル配置にする。
needs_real_file() {
  [[ $1 == codex && $2 == agents ]]
}

# 管理付きコピーファイルの先頭 1 行ヘッダーと本文チェックサムから状態（intact / edited / foreign）を判定する。
classify_managed_copy() {
  local id=$1 kind=$2 name=$3 dest=$4
  local first_line="" prefix expected cksum_out actual_crc actual_bytes
  if [[ -L $dest || ! -f $dest || ! -r $dest ]]; then
    printf 'foreign'
    return 0
  fi
  IFS= read -r first_line < "$dest" || true
  prefix="# agent-skills:managed ${id}/${kind}/${name} cksum="
  if [[ $first_line != "$prefix"* ]]; then
    printf 'foreign'
    return 0
  fi
  expected=${first_line#"$prefix"}
  if [[ ! $expected =~ ^[0-9]+:[0-9]+$ ]]; then
    printf 'foreign'
    return 0
  fi
  if ! cksum_out=$(tail -n +2 "$dest" | LC_ALL=C cksum); then
    printf 'foreign'
    return 0
  fi
  read -r actual_crc actual_bytes _ <<<"$cksum_out"
  if [[ ! $actual_crc =~ ^[0-9]+$ || ! $actual_bytes =~ ^[0-9]+$ ]]; then
    printf 'foreign'
    return 0
  fi
  if [[ "${actual_crc}:${actual_bytes}" == "$expected" ]]; then
    printf 'intact'
  else
    printf 'edited'
  fi
}

copy_tmp_files=()

write_managed_copy() {
  local id=$1 kind=$2 name=$3 source=$4 dest=$5
  local dir tmp cksum_out src_crc src_bytes
  dir=$(dirname "$dest")
  cksum_out=$(LC_ALL=C cksum < "$source") || return 1
  read -r src_crc src_bytes _ <<<"$cksum_out"
  if [[ ! $src_crc =~ ^[0-9]+$ || ! $src_bytes =~ ^[0-9]+$ ]]; then
    echo "エラー: チェックサムを取得できませんでした: $source" >&2
    return 1
  fi
  tmp=$(mktemp "${dir}/.${name}.agent-skills.XXXXXX") || return 1
  copy_tmp_files+=("$tmp")
  if ! {
    printf '# agent-skills:managed %s/%s/%s cksum=%s:%s\n' "$id" "$kind" "$name" "$src_crc" "$src_bytes"
    cat "$source"
  } > "$tmp"; then
    rm -f "$tmp"
    return 1
  fi
  chmod 0644 "$tmp" 2>/dev/null || true
  if ! mv -f "$tmp" "$dest"; then
    rm -f "$tmp"
    return 1
  fi
}

# 全登録製品の配置先物理パス衝突検査（導入・解除の両方で変更前に実施）
validate_destination_paths() {
  local mode=${1:-install}
  local all_dest_labels=() all_dest_phys=()
  local legacy_agents_dir="" legacy_agents_phys="" legacy_target=""
  if [[ -n ${HOME:-} ]]; then
    legacy_agents_dir="${HOME%/}/.agents/skills"
    if [[ -L $legacy_agents_dir && ! -d $legacy_agents_dir ]]; then
      legacy_target=$(readlink "$legacy_agents_dir" 2>/dev/null || true)
      if [[ -n $legacy_target ]]; then
        [[ $legacy_target == /* ]] || legacy_target="${HOME%/}/.agents/${legacy_target}"
        legacy_agents_phys=$(resolve_physical_path "$legacy_target" false 2>/dev/null || true)
      fi
    else
      legacy_agents_phys=$(resolve_physical_path "$legacy_agents_dir" false 2>/dev/null || true)
    fi
  fi
  _check_dest_cb() {
    local id=$1 alias=$2 skills_dest agents_dest phys_s phys_a
    local is_sel=false
    has_selected_id "$id" && is_sel=true
    skills_dest=$(dist_destination "$3" "$4" "$5" 2>/dev/null || true)
    agents_dest=$(dist_destination "$6" "$7" "$8" 2>/dev/null || true)
    if $is_sel && { [[ -z $skills_dest ]] || [[ -z $agents_dest ]]; }; then
      echo "$alias の導入先に HOME または設定ディレクトリが必要です。" >&2
      return 1
    fi
    if [[ -n $skills_dest ]]; then
      if [[ $mode == install ]] && $is_sel; then
        phys_s=$(resolve_physical_path "$skills_dest" true) || {
          echo "$alias のスキル導入先を確認してください（ディレクトリでない・リンク切れ・書込不可）: $skills_dest" >&2
          return 1
        }
      else
        phys_s=$(resolve_physical_path "$skills_dest" false 2>/dev/null || true)
      fi
      if [[ -n $phys_s ]]; then
        if [[ $id == codex && -n $legacy_agents_phys && $phys_s == "$legacy_agents_phys" ]]; then
          echo "エラー: codex のスキル導入先が共有ディレクトリ（${legacy_agents_phys}）を指しているため停止しました。CODEX_HOME を確認してください。" >&2
          return 1
        fi
        all_dest_labels+=("${id}:skills")
        all_dest_phys+=("$phys_s")
      fi
    fi
    if [[ -n $agents_dest ]]; then
      if [[ $mode == install ]] && $is_sel; then
        phys_a=$(resolve_physical_path "$agents_dest" true) || {
          echo "$alias のエージェント導入先を確認してください（ディレクトリでない・リンク切れ・書込不可）: $agents_dest" >&2
          return 1
        }
      else
        phys_a=$(resolve_physical_path "$agents_dest" false 2>/dev/null || true)
      fi
      if [[ -n $phys_a ]]; then
        if $is_sel && needs_real_file "$id" agents; then
          local dist_agents_dir="$root/dist/$id/agents" dist_agents_phys=""
          dist_agents_phys=$(resolve_physical_path "$dist_agents_dir" false 2>/dev/null || true)
          if [[ -n $dist_agents_phys && $phys_a == "$dist_agents_phys" ]] ||
             { [[ -d $agents_dest && -d $dist_agents_dir ]] && [[ $agents_dest -ef $dist_agents_dir ]]; }; then
            echo "エラー: ${alias} のエージェント配置先（${phys_a}）が配布元と同じディレクトリを指しているため停止しました。" >&2
            return 1
          fi
        fi
        all_dest_labels+=("${id}:agents")
        all_dest_phys+=("$phys_a")
      fi
    fi
  }
  dist_targets "$registry" _check_dest_cb || return 1

  local dest_count=${#all_dest_phys[@]} i j
  for (( i = 0; i < dest_count; i++ )); do
    for (( j = i + 1; j < dest_count; j++ )); do
      if [[ ${all_dest_phys[i]} == "${all_dest_phys[j]}" ]]; then
        echo "エラー: ${all_dest_labels[i]} と ${all_dest_labels[j]} の導入先が同じ物理パス（${all_dest_phys[i]}）を指しているため停止しました。" >&2
        return 1
      fi
    done
  done
}

# 実リンクから現在有効な CLI 対象製品一覧（ソート済み）を取得し、cli.json と入口リンクを同期する
sync_cli_runtime() {
  local mode=${1:-install}
  local active_cli=() id bash_bin entry_action tmp_link found_cli path_export
  while IFS= read -r id; do
    [[ -n $id ]] || continue
    if is_cli_target_cached "$id"; then
      active_cli+=("$id")
    fi
  done < <(dist_detect_installed_products "$registry" | LC_ALL=C sort -u)

  if (( ${#active_cli[@]} == 0 )); then
    local entry_removed_or_absent=false
    if [[ -n $entry_link ]]; then
      if is_self_managed_entry_link "$entry_link"; then
        rm -f "$entry_link" || return 1
        echo "[cli] $bin_dir"
        echo "unlinked  agent-skills"
        entry_removed_or_absent=true
      elif [[ ! -e $entry_link && ! -L $entry_link ]]; then
        entry_removed_or_absent=true
      fi
    else
      entry_removed_or_absent=true
    fi
    if $entry_removed_or_absent && [[ -n $cli_cfg && -f $cli_cfg ]]; then
      rm -f "$cli_cfg" || return 1
    fi
    return 0
  fi

  [[ -n $bin_dir ]] || { echo 'エラー: 専用 CLI 入口リンクの配置先を解決できません。' >&2; return 1; }
  [[ -n $cli_cfg ]] || { echo 'エラー: 専用 CLI 設定ファイルの配置先を解決できません。' >&2; return 1; }
  ensure_python || return 1
  bash_bin=$(command -v bash || echo /bin/bash)
  mkdir -p "$(dirname "$cli_cfg")" "$bin_dir" || return 1
  "$py_bin" -I -B -c '
import sys
sys.path.insert(0, sys.argv[1])
from safe_env import write_json_atomic
cfg_path, py_bin, sh_bin = sys.argv[2:5]
products = sorted(dict.fromkeys(sys.argv[5:]))
single = products[0] if len(products) == 1 else None
write_json_atomic(
    cfg_path,
    {
        "schema_version": 2,
        "installed_products": products,
        "installed_product": single,
        "python_bin": py_bin,
        "bash_bin": sh_bin,
    },
)
' "$root/scripts" "$cli_cfg" "$py_bin" "$bash_bin" "${active_cli[@]}" || return 1

  if [[ $mode == unlink ]]; then
    if [[ -L $entry_link ]] && is_self_managed_entry_link "$entry_link"; then
      echo "[cli] ${bin_dir}（維持: ${active_cli[*]}）"
    fi
    return 0
  fi

  entry_action="linked"
  if [[ -L $entry_link ]]; then
    if ! is_self_managed_entry_link "$entry_link"; then
      backup_path "$entry_link" || return 1
      ln -s "$launcher_src" "$entry_link" || return 1
      entry_action="added"
    elif [[ $(readlink "$entry_link") != "$launcher_src" ]]; then
      tmp_link="$bin_dir/.agent-skills.$$"
      ln -s "$launcher_src" "$tmp_link" || return 1
      mv -f "$tmp_link" "$entry_link" || { rm -f "$tmp_link"; return 1; }
      entry_action="relinked"
    fi
  elif [[ -e $entry_link ]]; then
    backup_path "$entry_link" || return 1
    ln -s "$launcher_src" "$entry_link" || return 1
    entry_action="added"
  else
    ln -s "$launcher_src" "$entry_link" || return 1
    entry_action="added"
  fi
  if [[ ! -L $entry_link || $(readlink "$entry_link") != "$launcher_src" ]]; then
    echo "エラー: $entry_link が想定するランチャー（$launcher_src）を指していません。" >&2
    return 1
  fi
  if ! (unset AGENT_SKILLS_PRODUCT; "$entry_link" version >/dev/null 2>&1); then
    echo "エラー: 配置した $entry_link の疎通確認（version）に失敗しました。" >&2
    return 1
  fi
  echo "[cli] $bin_dir"
  printf '%-8s %s\n' "$entry_action" "agent-skills"

  # CLI 配置後の PATH 診断
  found_cli=$(command -v agent-skills 2>/dev/null || true)
  if [[ -z $found_cli ]]; then
    path_export="\$HOME/.local/bin"
    [[ -z ${AGENT_SKILLS_BIN_DIR:-} ]] || path_export=$bin_dir
    echo
    echo "注意: $bin_dir が PATH に含まれていません。" >&2
    echo "非対話シェル（Antigravity / Codex / OpenCode）からも \`agent-skills\` を使えるよう、\`~/.zshenv\` 等に以下を追加してください:" >&2
    echo "  export PATH=\"${path_export}:\$PATH\"" >&2
  elif [[ ! $found_cli -ef $entry_link ]]; then
    echo
    echo "警告: PATH 上で別の \`agent-skills\`（${found_cli}）が自管理リンク（${entry_link}）より優先されています。" >&2
  fi
}

unlink_dir_links() {
  local id=$1 kind=$2 dir=$3 dest name current state
  [[ -n $dir && -d $dir ]] || return 0
  for dest in "$dir"/*; do
    [[ -L $dest || -e $dest ]] || continue
    name=${dest##*/}
    if [[ -L $dest ]]; then
      current=$(readlink "$dest") || continue
      if is_self_managed_dist_link "$dest" "$current" "$id" "$kind" "$name"; then
        rm -f "$dest" || return 1
        unlink_lines+=("unlinked  $name")
      fi
    elif needs_real_file "$id" "$kind" && [[ -f $dest ]]; then
      state=$(classify_managed_copy "$id" "$kind" "$name" "$dest")
      if [[ $state == intact ]]; then
        rm -f "$dest" || return 1
        unlink_lines+=("unlinked  $name")
      elif [[ $state == edited ]]; then
        echo "skip $name: 手動編集されたファイルを保持します。" >&2
      fi
    fi
  done
}

# === 解除モード（--unlink） ===
if $unlinking; then
  validate_destination_paths unlink || exit 1
  unlink_selected_product() {
    local id=$1
    has_selected_id "$id" || return 0
    local skill_dir agent_dir header_dir line
    local unlink_lines=()
    skill_dir=$(dist_destination "$3" "$4" "$5" 2>/dev/null || true)
    agent_dir=$(dist_destination "$6" "$7" "$8" 2>/dev/null || true)
    header_dir=${skill_dir:-$agent_dir}
    unlink_dir_links "$id" skills "$skill_dir" || return 1
    unlink_dir_links "$id" agents "$agent_dir" || return 1
    if (( ${#unlink_lines[@]} > 0 )); then
      echo "[$id] $header_dir"
      for line in "${unlink_lines[@]}"; do
        echo "$line"
      done
      if [[ $id == opencode ]]; then
        local has_compat=false
        if [[ -n ${HOME:-} && ( -d "${HOME%/}/.claude/skills" || -d "${HOME%/}/.agents/skills" ) ]]; then
          has_compat=true
        fi
        if ! $has_compat && [[ -n ${CLAUDE_CONFIG_DIR:-} && -d "${CLAUDE_CONFIG_DIR%/}/skills" ]]; then
          has_compat=true
        fi
        if $has_compat; then
          echo "注: OpenCode は互換ディレクトリ（~/.claude/skills・~/.agents/skills）も走査するため、そちらのスキルが引き続き表示される場合があります。" >&2
        fi
      fi
    else
      echo "[$id] 解除対象の自管理リンクはありません。"
    fi
  }
  dist_targets "$registry" unlink_selected_product || exit 1
  # CLI 対象製品の解除時のみ専用 CLI と cli.json を同期する（非 CLI 単独解除では触れない）
  if $selected_has_cli; then
    sync_cli_runtime unlink || exit 1
  fi
  exit 0
fi

# === 導入モード（加算型） ===
plan=$(mktemp "${TMPDIR:-/tmp}/agent-skills-links.XXXXXX")
cleanup_link_state() {
  rm -f "$plan"
  if (( ${#copy_tmp_files[@]} > 0 )); then
    rm -f "${copy_tmp_files[@]}"
  fi
}
trap cleanup_link_state EXIT

# 1. 全登録製品の物理パス衝突検査 + 選択製品の配布物検証
validate_destination_paths install || exit 1

prepare_selected_packages() {
  local id=$1
  has_selected_id "$id" || return 0
  dist_package_ready "$root" "$id" >> "$plan" || return 1
}
dist_targets "$registry" prepare_selected_packages || exit 1

# 移行案内だけを行う。旧リンクは配布物の削除後も readlink で判別できる。
warn_legacy_rules() {
  local id=$1 dest
  dest=$(dist_destination "$2" "$3" "$4") || return 0
  if [[ -L $dest && $(readlink "$dest") == */dist/"$id"/rules/agent-skills.md ]] ||
     { [[ $id == codex && -f $dest && -r $dest ]] && grep -qF '<!-- agent-skills:' "$dest" 2>/dev/null; }; then
    echo "注: $dest に旧版の配布リンクまたは agent-skills マーカーを検出しました。ファイルは変更していません。旧ルールの解除が必要か確認してください。" >&2
  fi
}
warn_legacy_rules claude-code CLAUDE_CONFIG_DIR .claude rules/agent-skills.md
warn_legacy_rules codex CODEX_HOME .codex AGENTS.md
warn_legacy_rules antigravity - .gemini config/rules/agent-skills.md

if $DIST_TRACKED; then
  default_branch=$(dist_default_branch_offline "$root")
  current_branch=$(git -C "$root" symbolic-ref --short -q HEAD 2>/dev/null || true)
  if [[ $current_branch != "$default_branch" ]]; then
    echo "警告: 現在のブランチ（${current_branch:-detached HEAD}）は既定ブランチ（${default_branch}）と異なります。" >&2
  fi
  if [[ -n $(GIT_OPTIONAL_LOCKS=0 git -C "$root" status --porcelain -- scripts dist 2>/dev/null || true) ]]; then
    echo "警告: scripts/ または dist/ に未コミットの変更があります。" >&2
  fi
fi

# 専用 CLI 事前検証（CLI 対象製品を選択した場合のみ実施）
if $selected_has_cli; then
  for cli_file in scripts/agent-skills scripts/agent-skills-dispatch.py scripts/cli_manifest.py scripts/dist_catalog.py scripts/safe_env.py; do
    if [[ ! -f $root/$cli_file || ! -r $root/$cli_file ]]; then
      echo "専用 CLI の導入に必要なファイルがありません: $cli_file" >&2
      exit 1
    fi
  done
  [[ -n $bin_dir ]] || { echo 'エラー: 専用 CLI 入口リンクの配置先を解決できません。' >&2; exit 1; }
  [[ -n $cli_cfg ]] || { echo 'エラー: 専用 CLI 設定ファイルの配置先を解決できません。' >&2; exit 1; }
  if ! $backup_replace && [[ -e $entry_link || -L $entry_link ]] && ! is_self_managed_entry_link "$entry_link"; then
    if [[ -L $entry_link ]]; then
      echo "エラー: $entry_link は別の場所へのリンクです（$(readlink "$entry_link")）。衝突を避けるため停止しました（退避して上書きする場合は --backup-replace を指定してください）。" >&2
    else
      echo "エラー: $entry_link に既存のファイルまたはディレクトリがあります。衝突を避けるため停止しました（退避して上書きする場合は --backup-replace を指定してください）。" >&2
    fi
    exit 1
  fi
  ensure_python || exit 1
fi

link_one() {
  local id=$1 kind=$2 name=$3 directory=$4 source="$root/dist/$1/$2/$3" dest="$4/$3" current
  if [[ -L $dest || -e $dest ]]; then
    if [[ -L $dest ]]; then
      current=$(readlink "$dest") || return 1
      if [[ $current == "$source" ]]; then echo "linked  $name"; return 0; fi
      if is_self_managed_dist_link "$dest" "$current" "$id" "$kind" "$name"; then
        if [[ $current != "$root/dist/$id/$kind/$name" ]]; then
          echo "注: 別 checkout からのリンクを切り替えました: $name（${current}）" >&2
        fi
        ln -sfn "$source" "$dest" || return 1
        echo "relinked  $name"
        return 0
      fi
    fi
    if $backup_replace; then
      backup_path "$dest" || return 1
      ln -s "$source" "$directory/" || return 1
      echo "added   $name"
      return 0
    fi
    if [[ -L $dest ]]; then
      echo "skip $name: 別の場所へのリンクを保持します（${current}）" >&2
    else
      echo "skip $name: 同名のファイルまたはディレクトリを保持します。" >&2
    fi
  else
    ln -s "$source" "$directory/" || return 1
    echo "added   $name"
  fi
}

copy_one() {
  local id=$1 kind=$2 name=$3 directory=$4 source="$root/dist/$1/$2/$3" dest="$4/$3"
  local current state src_dir_phys dest_dir_phys
  src_dir_phys=$(cd -P "$(dirname "$source")" 2>/dev/null && pwd) || return 1
  dest_dir_phys=$(cd -P "$directory" 2>/dev/null && pwd) || return 1
  if [[ $src_dir_phys == "$dest_dir_phys" || $directory -ef $(dirname "$source") ]]; then
    echo "エラー: 配置先（${dest_dir_phys}）が配布元と同じディレクトリを指しているため停止しました。" >&2
    return 1
  fi
  if [[ -L $dest ]]; then
    current=$(readlink "$dest") || return 1
    if is_self_managed_dist_link "$dest" "$current" "$id" "$kind" "$name"; then
      write_managed_copy "$id" "$kind" "$name" "$source" "$dest" || return 1
      migrated_real_files=true
      echo "relinked  $name"
      return 0
    fi
    if $backup_replace; then
      backup_path "$dest" || return 1
      write_managed_copy "$id" "$kind" "$name" "$source" "$dest" || return 1
      echo "added   $name"
      return 0
    fi
    echo "skip $name: 別の場所へのリンクを保持します（${current}）" >&2
  elif [[ -e $dest ]]; then
    state=$(classify_managed_copy "$id" "$kind" "$name" "$dest")
    if [[ $state == intact ]]; then
      if tail -n +2 "$dest" | cmp -s - "$source"; then
        echo "linked  $name"
      else
        write_managed_copy "$id" "$kind" "$name" "$source" "$dest" || return 1
        echo "relinked  $name"
      fi
      return 0
    fi
    if $backup_replace; then
      backup_path "$dest" || return 1
      write_managed_copy "$id" "$kind" "$name" "$source" "$dest" || return 1
      echo "added   $name"
      return 0
    fi
    if [[ $state == edited ]]; then
      echo "skip $name: 手動編集されたファイルを保持します（退避して置換する場合は --backup-replace を指定してください）。" >&2
    else
      echo "skip $name: 同名のファイルまたはディレクトリを保持します。" >&2
    fi
  else
    write_managed_copy "$id" "$kind" "$name" "$source" "$dest" || return 1
    echo "added   $name"
  fi
}

clean_links() {
  local id=$1 kind=$2 directory=$3 dest name current state
  for dest in "$directory"/*; do
    [[ -L $dest || -e $dest ]] || continue
    name=${dest##*/}
    if [[ -L $dest ]]; then
      if [[ -e $dest && -e "$root/dist/$id/$kind/$name" ]]; then
        continue
      fi
      current=$(readlink "$dest") || continue
      if ! is_self_managed_dist_link "$dest" "$current" "$id" "$kind" "$name"; then
        continue
      fi
      rm -f "$dest" || return 1
      echo "removed ${name}（配布終了）"
    elif needs_real_file "$id" "$kind" && [[ -f $dest ]]; then
      if [[ -e "$root/dist/$id/$kind/$name" ]]; then
        continue
      fi
      state=$(classify_managed_copy "$id" "$kind" "$name" "$dest")
      if [[ $state == intact ]]; then
        rm -f "$dest" || return 1
        echo "removed ${name}（配布終了）"
      elif [[ $state == edited ]]; then
        echo "skip $name: 配布終了しましたが手動編集されているため保持します。" >&2
      fi
    fi
  done
}

install_product() {
  local id=$1
  local skill_dir agent_dir product kind name
  local migrated_real_files=false
  has_selected_id "$id" || return 0
  skill_dir=$(dist_destination "$3" "$4" "$5") || return 1
  agent_dir=$(dist_destination "$6" "$7" "$8") || return 1
  mkdir -p "$skill_dir" "$agent_dir" || return 1
  echo "[$id] $skill_dir"
  while IFS=$'\t' read -r product kind name; do
    [[ $product == "$id" ]] || continue
    case $kind in
      skills) link_one "$id" "$kind" "$name" "$skill_dir" || return 1 ;;
      agents)
        if needs_real_file "$id" "$kind"; then
          copy_one "$id" "$kind" "$name" "$agent_dir" || return 1
        else
          link_one "$id" "$kind" "$name" "$agent_dir" || return 1
        fi ;;
    esac
  done < "$plan"
  if $migrated_real_files; then
    echo "注: ${id} のサブエージェント定義を実ファイルへ移行しました。新しいセッションで確認してください。" >&2
  fi
  clean_links "$id" skills "$skill_dir" || return 1
  clean_links "$id" agents "$agent_dir" || return 1
}
dist_targets "$registry" install_product || exit 1

# CLI 対象製品を選択した場合のみ専用 CLI 入口と cli.json v2 を同期する
if $selected_has_cli; then
  sync_cli_runtime install || exit 1
fi

# ログイン済み CLI に合わせたレビュー担当の自動設定（設定ファイル未作成の製品のみ一括設定）
configure_reviews_auto_selected() {
  local omni_script="$root/scripts/omni_review.py"
  local review_targets=() id auto_json summary status=0
  for id in "${selected_ids[@]}"; do
    case $id in
      claude-code | codex | antigravity | opencode) review_targets+=("$id") ;;
    esac
  done
  (( ${#review_targets[@]} > 0 )) || return 0
  [[ -f $omni_script ]] || return 0
  ensure_python 2>/dev/null || true
  if [[ -z $py_bin ]]; then
    echo "警告: Python 3.9 以降が見つからないためレビュー担当の自動設定を飛ばしました（${review_targets[*]}）。" >&2
    return 0
  fi
  if (( ${#review_targets[@]} == 1 )); then
    id=${review_targets[0]}
    if auto_json=$(unset AGENT_SKILLS_PRODUCT; PYTHONSAFEPATH=1 "$py_bin" -B -- "$omni_script" auto --if-missing --product "$id"); then
      summary=$(PYTHONSAFEPATH=1 "$py_bin" -B -c '
import json, sys
cfg = json.loads(sys.argv[1])
c = "・".join(cfg.get("changes", []))
print(f"changes: {c}" if c else "設定済み")
' "$auto_json" 2>/dev/null || echo "設定済み")
      echo "[reviews] $id"
      echo "configured  $summary"
    else
      if [[ $id == opencode ]]; then
        echo "警告: ${id} のレビュー担当を自動設定できませんでした。外部 CLI（codex / claude / agy）にログイン後に configure-reviews の auto または save を実行してください。" >&2
      else
        echo "警告: ${id} のレビュー担当を自動設定できませんでした。configure-reviews の auto で再設定するか、reset で単体に戻してください。" >&2
      fi
    fi
    return 0
  fi
  auto_json=$(unset AGENT_SKILLS_PRODUCT; PYTHONSAFEPATH=1 "$py_bin" -B -- "$omni_script" auto --if-missing --products "${review_targets[@]}") || status=$?
  if [[ -n $auto_json ]]; then
    PYTHONSAFEPATH=1 "$py_bin" -B -c '
import json, sys
data = json.loads(sys.argv[1])
for prod in sys.argv[2:]:
    if prod not in data:
        continue
    cfg = data[prod]
    c = "・".join(cfg.get("changes", []))
    print(f"[reviews] {prod}")
    print("configured  " + (f"changes: {c}" if c else "設定済み"))
' "$auto_json" "${review_targets[@]}" 2>/dev/null || true
  fi
  if (( status != 0 )) && [[ -z $auto_json ]]; then
    local has_opencode=false target_item
    for target_item in "${review_targets[@]}"; do
      [[ $target_item == opencode ]] && { has_opencode=true; break; }
    done
    if $has_opencode; then
      echo "警告: ${review_targets[*]} のレビュー担当を自動設定できませんでした。外部 CLI（codex / claude / agy）にログイン後に configure-reviews の auto または save を実行してください（claude-code / codex / antigravity は reset で単体に戻せます）。" >&2
    else
      echo "警告: ${review_targets[*]} のレビュー担当を自動設定できませんでした。configure-reviews の auto で再設定するか、reset で単体に戻してください。" >&2
    fi
  fi
}

configure_reviews_auto_selected
