#!/usr/bin/env bash
# 生成済みの製品を 1 製品排他でリンクする。生成・依存解決は保守側で済ませる。
set -euo pipefail

usage='使い方: scripts/link-skills.sh --claude | --codex | --antigravity | --登録別名 [--rules] [--backup-replace]'
if (( $# == 1 )) && [[ $1 == -h || $1 == --help ]]; then echo "$usage"; exit 0; fi
usage_error() { echo "$usage" >&2; exit 2; }
selection= sync_rules=false backup_replace=false
for option in "$@"; do
  case $option in
    --rules) $sync_rules && usage_error; sync_rules=true ;;
    --backup-replace) $backup_replace && usage_error; backup_replace=true ;;
    --allow-dirty|--takeover-runtime) ;; # 後方互換のため受理（既定で許可）
    --help) usage_error ;;
    --?*) [[ -z $selection ]] || usage_error; selection=${option#--} ;;
    *) usage_error ;;
  esac
done
[[ -z $selection || $selection == all ]] && usage_error

root=$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
lib="$root/scripts/dist-common.sh"
if [[ ! -f $lib || ! -r $lib ]]; then
  echo "管理用のファイルを確認してください: $lib" >&2
  exit 1
fi
source "$lib"
dist_init_git "$root" false || exit 1
if $DIST_TRACKED; then
  git_dir=$(git -C "$root" rev-parse --path-format=absolute --git-dir 2>/dev/null || true)
  common_dir=$(git -C "$root" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)
  if [[ -n $git_dir && -n $common_dir && $git_dir != "$common_dir" ]]; then
    echo "警告: git worktree からリンクします（worktree を削除するとリンク切れになります）。" >&2
  fi
fi
for file in .agent-skills-root dist/targets.tsv scripts/dist-common.sh scripts/update-skills.sh; do
  if [[ ! -f $root/$file || ! -r $root/$file ]]; then
    echo "導入に必要なファイルがありません: $file" >&2
    exit 1
  fi
done
dist_lock_checkout "$root" "$0" "$@" || exit 1
registry="$root/dist/targets.tsv"
if ! dist_find_target "$registry" "$selection"; then
  echo "登録されていない製品です: $selection" >&2
  exit 2
fi

cli_targets_available=false
cli_targets_raw=
if cli_targets_raw=$(dist_cli_targets "$root" 2>/dev/null); then
  cli_targets_available=true
fi

CACHED_PYTHON=
find_python() {
  if [[ -n $CACHED_PYTHON ]]; then
    printf '%s' "$CACHED_PYTHON"
    return 0
  fi
  local cand
  # Python 3.11+ を優先し、なければ 3.9+ を探す
  for min_ver in "(3, 11)" "(3, 9)"; do
    for cand in \
      "${AGENT_SKILLS_PYTHON:-}" \
      "$(command -v python3 2>/dev/null || true)" \
      /opt/homebrew/bin/python3 /opt/homebrew/bin/python3.14 /opt/homebrew/bin/python3.13 /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3.11 \
      /usr/local/bin/python3 /usr/local/bin/python3.14 /usr/local/bin/python3.13 /usr/local/bin/python3.12 /usr/local/bin/python3.11 \
      /usr/bin/python3; do
      [[ -n $cand && -x $cand ]] || continue
      if "$cand" -B -c "import sys; sys.exit(0 if sys.version_info >= ${min_ver} else 1)" >/dev/null 2>&1; then
        CACHED_PYTHON=$cand
        printf '%s' "$cand"
        return 0
      fi
    done
  done
  return 1
}

resolve_physical_path() {
  local target=$1 suffix=""
  while [[ ! -d $target ]]; do
    local base=${target##*/}
    suffix="/$base$suffix"
    local parent=${target%/*}
    [[ $parent != "$target" ]] || break
    target=${parent:-/}
  done
  local phys
  phys=$(cd -P "$target" 2>/dev/null && pwd) || return 1
  printf '%s%s' "${phys%/}" "$suffix"
}

backup_path() {
  local target=$1 stamp backup_dir name backup
  stamp=$(date +%Y%m%d%H%M%S)
  backup_dir="${XDG_STATE_HOME:-$HOME/.local/state}/agent-skills/backup/${stamp}"
  mkdir -p "$backup_dir"
  name=$(basename "$target")
  backup="${backup_dir}/${name}"
  while [[ -e $backup || -L $backup ]]; do
    backup="${backup}.1"
  done
  mv -- "$target" "$backup"
  echo "backup  $target -> $backup" >&2
}

plan=$(mktemp "${TMPDIR:-/tmp}/agent-skills-links.XXXXXX")
cleanup_link_state() { rm -f "$plan"; }
trap cleanup_link_state EXIT

selected_product() {
  local id=$1 alias=$2
  [[ $selection == "$alias" ]]
}
is_cli_target() {
  [[ -n $cli_targets_raw ]] && grep -qxF -- "$1" <<<"$cli_targets_raw"
}

# 配布物と導入先の事前検証
selected_ids=()
selected_cli_products=()
selected_phys_paths=()
prepare_product() {
  local id=$1 alias=$2 skills_dest agents_dest rules_dest phys
  if $sync_rules && [[ $alias == rules ]]; then
    echo '製品の別名 rules が導入オプションと重複しています。' >&2
    return 1
  fi
  selected_product "$id" "$alias" || return 0
  selected_ids+=("$id")
  skills_dest=$(dist_destination "$3" "$4" "$5") && agents_dest=$(dist_destination "$6" "$7" "$8") || {
    echo "$alias の導入先に HOME または設定ディレクトリが必要です。" >&2; return 1
  }
  phys=$(resolve_physical_path "$skills_dest") || { echo "$alias のスキル導入先を解決できません: $skills_dest" >&2; return 1; }
  selected_phys_paths+=("$phys")
  phys=$(resolve_physical_path "$agents_dest") || { echo "$alias のエージェント導入先を解決できません: $agents_dest" >&2; return 1; }
  selected_phys_paths+=("$phys")
  if [[ ${12:--} != - ]]; then
    rules_dest=$(dist_destination "$9" "${10}" "${11}") || {
      echo "$alias のルール導入先に HOME または設定ディレクトリが必要です。" >&2; return 1
    }
    phys=$(resolve_physical_path "$rules_dest") || { echo "$alias のルール導入先を解決できません: $rules_dest" >&2; return 1; }
    selected_phys_paths+=("$phys")
  fi
  dist_package_ready "$root" "$id" >> "$plan" || return 1
  if $cli_targets_available && is_cli_target "$id"; then
    selected_cli_products+=("$id")
  fi
}
dist_targets "$registry" prepare_product || exit 1

check_destination_conflict() {
  local id=$1 alias=$2 rules_env=${9:--} rules_default=${10:--} rules_subdir=${11:--} rules_mode=${12:--}
  selected_product "$id" "$alias" && return 0
  local dest phys sel_path
  for dest in \
    "$(dist_destination "$3" "$4" "$5" 2>/dev/null || true)" \
    "$(dist_destination "$6" "$7" "$8" 2>/dev/null || true)" \
    "$([[ $rules_mode != - ]] && dist_destination "$rules_env" "$rules_default" "$rules_subdir" 2>/dev/null || true)"; do
    [[ -n $dest ]] || continue
    phys=$(resolve_physical_path "$dest" 2>/dev/null || true)
    [[ -n $phys ]] || continue
    for sel_path in "${selected_phys_paths[@]}"; do
      if [[ $phys == "$sel_path" ]]; then
        echo "エラー: $selection の導入先と $id の導入先が同じ物理パス（${phys}）を指しているため停止しました。" >&2
        return 1
      fi
    done
  done
}
dist_targets "$registry" check_destination_conflict || exit 1

rules_script="$root/scripts/configure-rules.py"
py_bin=
ensure_python() {
  if [[ -n $py_bin ]]; then return 0; fi
  py_bin=$(find_python) || { echo 'エラー: Python 3.9 以降が必要です。' >&2; return 1; }
}

is_self_managed_entry_link() {
  local link_path=$1 current_target
  [[ -L $link_path ]] || return 1
  current_target=$(readlink "$link_path") || return 1
  # 新形式（checkout/scripts/agent-skills）と旧形式（runtime/current/bin/agent-skills）の双方を自管理とみなす
  [[ $current_target == */scripts/agent-skills || $current_target == */current/bin/agent-skills ]]
}

# マーカールール事前検証
check_marker_rules() {
  local id=$1 alias=$2 rules_env=${9:--} rules_default=${10:--} rules_subdir=${11:--} rules_mode=${12:--}
  [[ $rules_mode == marker ]] || return 0
  local dest
  if selected_product "$id" "$alias"; then
    $sync_rules || return 0
    local src="$root/dist/$id/rules/agent-skills.md"
    [[ -f $src ]] || return 0
    dest=$(dist_destination "$rules_env" "$rules_default" "$rules_subdir") || return 1
    if [[ -e $dest || -L $dest ]]; then
      if [[ -L $dest ]]; then
        local cur
        cur=$(readlink "$dest") || return 1
        [[ $cur != "$root/dist/$id/rules/agent-skills.md" ]] || return 0
      fi
      ensure_python || return 1
      PYTHONSAFEPATH=1 "$py_bin" -B "$rules_script" --check "$src" "$dest" || return 1
    fi
  else
    dest=$(dist_destination "$rules_env" "$rules_default" "$rules_subdir" 2>/dev/null || true)
    [[ -n $dest && -e $dest ]] || return 0
    if [[ -L $dest ]]; then
      local cur
      cur=$(readlink "$dest") || return 1
      [[ $cur != */dist/$id/rules/agent-skills.md ]] || return 0
    fi
    if [[ -r $dest ]] && ! grep -qF '<!-- agent-skills:' "$dest" 2>/dev/null; then
      return 0
    fi
    ensure_python || return 1
    PYTHONSAFEPATH=1 "$py_bin" -B "$rules_script" --check-remove "$dest" || return 1
  fi
}
dist_targets "$registry" check_marker_rules || exit 1

# 専用 CLI 事前検証（配置先衝突の検出を最初の変更前に完了させる）
bin_dir=$(dist_bin_dir 2>/dev/null || true)
cli_cfg=$(dist_cli_config_path 2>/dev/null || true)
runtime_root=$(dist_runtime_root 2>/dev/null || true)
launcher_src="$root/scripts/agent-skills"
entry_link=

if (( ${#selected_cli_products[@]} > 0 )); then
  for cli_file in scripts/agent-skills scripts/agent-skills-dispatch.py scripts/safe_env.py; do
    if [[ ! -f $root/$cli_file || ! -r $root/$cli_file ]]; then
      echo "専用 CLI の導入に必要なファイルがありません: $cli_file" >&2
      exit 1
    fi
  done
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
  [[ -n $bin_dir ]] || { echo 'エラー: 専用 CLI 入口リンクの配置先を解決できません。' >&2; exit 1; }
  [[ -n $cli_cfg ]] || { echo 'エラー: 専用 CLI 設定ファイルの配置先を解決できません。' >&2; exit 1; }
  entry_link="$bin_dir/agent-skills"
  if [[ -L $entry_link ]]; then
    if ! is_self_managed_entry_link "$entry_link"; then
      if ! $backup_replace; then
        echo "エラー: $entry_link は別の場所へのリンクです（$(readlink "$entry_link")）。衝突を避けるため停止しました（退避して上書きする場合は --backup-replace を指定してください）。" >&2
        exit 1
      fi
    fi
  elif [[ -e $entry_link ]]; then
    if ! $backup_replace; then
      echo "エラー: $entry_link に既存のファイルまたはディレクトリがあります。衝突を避けるため停止しました（退避して上書きする場合は --backup-replace を指定してください）。" >&2
      exit 1
    fi
  fi
  ensure_python || exit 1
fi

# ここから実反映フェーズ: 1) 新 CLI 設定 → 2) 入口 symlink 原子切替＆確認 → 3) スキル/ルール更新 → 4) 非選択製品解除 → 5) 旧ランタイム掃除
if (( ${#selected_cli_products[@]} > 0 )); then
  selected_cli_id=${selected_cli_products[0]}
  bash_bin=$(command -v bash || echo /bin/bash)
  mkdir -p "$(dirname "$cli_cfg")" "$bin_dir"
  PYTHONSAFEPATH=1 "$py_bin" -B -c '
import json, os, sys
from pathlib import Path
cfg_path, prod, py_bin, sh_bin = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
tmp = cfg_path.with_name(cfg_path.name + ".tmp")
tmp.write_text(json.dumps({"installed_product": prod, "python_bin": py_bin, "bash_bin": sh_bin}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
os.replace(tmp, cfg_path)
' "$cli_cfg" "$selected_cli_id" "$py_bin" "$bash_bin"

  entry_action="linked"
  if [[ -L $entry_link ]]; then
    if ! is_self_managed_entry_link "$entry_link"; then
      backup_path "$entry_link"
      ln -s "$launcher_src" "$entry_link"
      entry_action="added"
    elif [[ $(readlink "$entry_link") != "$launcher_src" ]]; then
      tmp_link="$bin_dir/.agent-skills.$$"
      ln -s "$launcher_src" "$tmp_link"
      mv -f "$tmp_link" "$entry_link"
      entry_action="relinked"
    fi
  elif [[ -e $entry_link ]]; then
    backup_path "$entry_link"
    ln -s "$launcher_src" "$entry_link"
    entry_action="added"
  else
    ln -s "$launcher_src" "$entry_link"
    entry_action="added"
  fi
  if ! "$entry_link" version >/dev/null 2>&1; then
    echo "エラー: 配置した $entry_link の疎通確認（version）に失敗しました。" >&2
    exit 1
  fi
  echo "[cli] $bin_dir"
  printf '%-8s %s\n' "$entry_action" "agent-skills"
fi

is_self_managed_dist_link() {
  local current=$1 id=$2 kind=$3 name=$4
  [[ $current == "$root/dist/$id/$kind/$name" || $current == */dist/$id/$kind/$name ]]
}

link_one() {
  local id=$1 kind=$2 name=$3 directory=$4 source="$root/dist/$1/$2/$3" dest="$4/$3" current
  if [[ -L $dest ]]; then
    current=$(readlink "$dest") || return 1
    if [[ $current == "$source" ]]; then echo "linked  $name"; return 0; fi
    if is_self_managed_dist_link "$current" "$id" "$kind" "$name"; then
      if [[ $current != "$root/dist/$id/$kind/$name" ]]; then
        echo "注: 別 checkout からのリンクを切り替えました: $name（${current}）" >&2
      fi
      ln -sfn "$source" "$dest" || return 1
      echo "relinked  $name"
      return 0
    fi
    if $backup_replace; then
      backup_path "$dest"
      ln -s "$source" "$directory/" || return 1
      echo "added   $name"
      return 0
    fi
    echo "skip $name: 別の場所へのリンクを保持します（${current}）" >&2
  elif [[ -e $dest ]]; then
    if $backup_replace; then
      backup_path "$dest"
      ln -s "$source" "$directory/" || return 1
      echo "added   $name"
      return 0
    fi
    echo "skip $name: 同名のファイルまたはディレクトリを保持します。" >&2
  else
    ln -s "$source" "$directory/" || return 1
    echo "added   $name"
  fi
}

clean_links() {
  local id=$1 kind=$2 directory=$3 dest name current
  for dest in "$directory"/*; do
    [[ -L $dest && ! -e $dest ]] || continue
    name=${dest##*/}
    current=$(readlink "$dest") || continue
    if is_self_managed_dist_link "$current" "$id" "$kind" "$name"; then
      rm -f "$dest" || return 1
      echo "removed ${name}（配布終了）"
    fi
  done
}

install_marker_rule() {
  local id=$1 name=$2 dest=$3 source="$root/dist/$1/rules/$2" current
  mkdir -p "$(dirname "$dest")" || return 1
  if [[ -L $dest ]]; then
    current=$(readlink "$dest") || return 1
    if [[ $current == "$source" ]]; then echo "linked  $dest"; return 0; fi
    if [[ $current == */dist/$id/rules/$name ]]; then
      ln -sfn "$source" "$dest" || return 1
      echo "relinked  $dest"
      return 0
    fi
    if $sync_rules; then
      ensure_python || return 1
      PYTHONSAFEPATH=1 "$py_bin" -B "$rules_script" "$source" "$dest" || return 1
    else
      echo "skip $dest: 別の場所へのリンクを保持します（追記するには --rules を付けて実行してください）。" >&2
    fi
  elif [[ -e $dest ]]; then
    if $sync_rules; then
      ensure_python || return 1
      PYTHONSAFEPATH=1 "$py_bin" -B "$rules_script" "$source" "$dest" || return 1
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
  local rules_dest= product kind name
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
  clean_links "$id" skills "$skill_dir" || return 1
  clean_links "$id" agents "$agent_dir" || return 1
  if [[ $rules_mode == link ]]; then
    clean_links "$id" rules "$rules_dest" || return 1
  fi
}
dist_targets "$registry" install_product || exit 1

unlink_dir_links() {
  local id=$1 kind=$2 dir=$3 dest name current
  [[ -n $dir && -d $dir ]] || return 0
  for dest in "$dir"/*; do
    [[ -L $dest ]] || continue
    name=${dest##*/}
    current=$(readlink "$dest") || continue
    if is_self_managed_dist_link "$current" "$id" "$kind" "$name"; then
      rm -f "$dest" || return 1
      unlink_lines+=("unlinked  $name")
    fi
  done
}

unlink_product() {
  local id=$1 alias=$2 rules_env=${9:--} rules_default=${10:--} rules_subdir=${11:--} rules_mode=${12:--}
  selected_product "$id" "$alias" && return 0
  local skill_dir agent_dir rules_dest header_dir remove_out line current
  local unlink_lines=()
  skill_dir=$(dist_destination "$3" "$4" "$5" 2>/dev/null || true)
  agent_dir=$(dist_destination "$6" "$7" "$8" 2>/dev/null || true)
  if [[ $rules_mode != - ]]; then
    rules_dest=$(dist_destination "$rules_env" "$rules_default" "$rules_subdir" 2>/dev/null || true)
  else
    rules_dest=
  fi
  header_dir=${skill_dir:-${agent_dir:-$rules_dest}}
  unlink_dir_links "$id" skills "$skill_dir" || return 1
  unlink_dir_links "$id" agents "$agent_dir" || return 1
  if [[ $rules_mode == link ]]; then
    unlink_dir_links "$id" rules "$rules_dest" || return 1
  elif [[ $rules_mode == marker && -n $rules_dest ]]; then
    if [[ -L $rules_dest ]]; then
      current=$(readlink "$rules_dest" 2>/dev/null || true)
      if [[ $current == */dist/$id/rules/agent-skills.md ]]; then
        rm -f "$rules_dest" || return 1
        unlink_lines+=("unlinked  $rules_dest")
      elif [[ -e $rules_dest ]] && grep -qF '<!-- agent-skills:' "$rules_dest" 2>/dev/null; then
        ensure_python || return 1
        remove_out=$(PYTHONSAFEPATH=1 "$py_bin" -B "$rules_script" --remove "$rules_dest") || return 1
        if [[ $remove_out == removed\ * ]]; then
          unlink_lines+=("unlinked  ${rules_dest}（マーカー区間を除去しました）")
        fi
      fi
    elif [[ -f $rules_dest ]] && grep -qF '<!-- agent-skills:' "$rules_dest" 2>/dev/null; then
      ensure_python || return 1
      remove_out=$(PYTHONSAFEPATH=1 "$py_bin" -B "$rules_script" --remove "$rules_dest") || return 1
      if [[ $remove_out == removed\ * ]]; then
        unlink_lines+=("unlinked  ${rules_dest}（マーカー区間を除去しました）")
      fi
    fi
  fi
  if (( ${#unlink_lines[@]} > 0 )); then
    echo "[$id] $header_dir"
    for line in "${unlink_lines[@]}"; do
      echo "$line"
    done
  fi
}
dist_targets "$registry" unlink_product || exit 1

# 非 CLI 製品選択時は自管理 CLI と cli.json を解除
if (( ${#selected_cli_products[@]} == 0 )); then
  if [[ -n $bin_dir ]] && is_self_managed_entry_link "$bin_dir/agent-skills"; then
    rm -f "$bin_dir/agent-skills"
    echo "[cli] $bin_dir"
    echo "unlinked  agent-skills"
  fi
  if [[ -n $cli_cfg && -f $cli_cfg ]]; then
    rm -f "$cli_cfg"
  fi
fi

# 旧ランタイムスナップショット（g* と current のみ）を安全に掃除
if [[ -n $runtime_root && -d $runtime_root && ! -L $runtime_root ]]; then
  if [[ -L $runtime_root/current ]]; then
    rm -f "$runtime_root/current"
  fi
  for old_gen in "$runtime_root"/g[0-9][0-9][0-9][0-9][0-9][0-9]-*; do
    [[ -d $old_gen && ! -L $old_gen ]] || continue
    rm -rf "$old_gen"
  done
fi

# CLI 配置後の PATH 診断
if (( ${#selected_cli_products[@]} > 0 )); then
  found_cli=$(command -v agent-skills 2>/dev/null || true)
  if [[ -z $found_cli ]]; then
    path_export="\$HOME/.local/bin"
    [[ -z ${AGENT_SKILLS_BIN_DIR:-} ]] || path_export=$bin_dir
    echo
    echo "注意: $bin_dir が PATH に含まれていません。" >&2
    echo "非対話シェル（Antigravity / Codex）からも \`agent-skills\` を使えるよう、\`~/.zshenv\` 等に以下を追加してください:" >&2
    echo "  export PATH=\"${path_export}:\$PATH\"" >&2
  elif [[ ! $found_cli -ef $entry_link ]]; then
    echo
    echo "警告: PATH 上で別の \`agent-skills\`（${found_cli}）が自管理リンク（${entry_link}）より優先されています。" >&2
  fi
fi

# ログイン済み CLI に合わせたレビュー担当の自動設定（失敗してもリンク導入は維持する）
configure_reviews_auto() {
  local id=$1 omni_script="$root/scripts/omni_review.py"
  local py_reviews auto_json summary
  case $id in
    claude-code | codex | antigravity) ;;
    *) return 0 ;;
  esac
  [[ -f $omni_script ]] || return 0
  py_reviews=$(find_python 2>/dev/null || true)
  if [[ -z $py_reviews ]]; then
    echo "警告: Python 3.9 以降が見つからないためレビュー担当の自動設定を飛ばしました（${id}）。" >&2
    return 0
  fi
  if auto_json=$(PYTHONSAFEPATH=1 "$py_reviews" -B -- "$omni_script" auto --product "$id"); then
    summary=$(PYTHONSAFEPATH=1 "$py_reviews" -B -c '
import json, sys
cfg = json.loads(sys.argv[1])
p, d = "・".join(cfg.get("plan", [])), "・".join(cfg.get("diff", []))
print(p if p and p == d else (f"plan: {p} / diff: {d}" if (p or d) else "設定済み"))
' "$auto_json" 2>/dev/null || echo "設定済み")
    echo "[reviews] $id"
    echo "configured  $summary"
  else
    echo "警告: ${id} のレビュー担当を自動設定できませんでした。configure-reviews の auto で再設定するか、reset で単体に戻してください。" >&2
  fi
}

for selected_id in "${selected_ids[@]}"; do
  configure_reviews_auto "$selected_id"
done
