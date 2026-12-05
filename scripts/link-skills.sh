#!/usr/bin/env bash
# 生成済みの製品を一括でリンクする。生成・依存解決は保守側で済ませる。
set -euo pipefail

usage='使い方: scripts/link-skills.sh [--all | --claude | --codex | --antigravity | --登録別名] [--rules] [--allow-dirty] [--takeover-runtime]'
if (( $# == 1 )) && [[ $1 == -h || $1 == --help ]]; then echo "$usage"; exit 0; fi
usage_error() { echo "$usage" >&2; exit 2; }
selection= sync_rules=false allow_dirty=false takeover_runtime=false
for option in "$@"; do
  case $option in
    --rules) $sync_rules && usage_error; sync_rules=true ;;
    --allow-dirty) $allow_dirty && usage_error; allow_dirty=true ;;
    --takeover-runtime) $takeover_runtime && usage_error; takeover_runtime=true ;;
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

cli_targets_available=false
cli_targets_raw=
cli_targets_csv=
if cli_targets_raw=$(dist_cli_targets "$root" 2>/dev/null); then
  cli_targets_available=true
  cli_targets_csv=$(printf '%s\n' "$cli_targets_raw" | awk 'NF { if (n++) printf ","; printf "%s", $0 }')
fi

# リンク処理自身（runtime-install.py / configure-rules.py）を実行する Python 3.9+ を探索・キャッシュする。
# ランチャーへ埋め込む安定パスは runtime-install.py が信頼済みディレクトリのみから別途解決する。
CACHED_PYTHON39=
find_python39() {
  if [[ -n $CACHED_PYTHON39 ]]; then
    printf '%s' "$CACHED_PYTHON39"
    return 0
  fi
  local cand
  for cand in \
    "${AGENT_SKILLS_PYTHON:-}" \
    /opt/homebrew/bin/python3 \
    /usr/local/bin/python3 \
    /usr/bin/python3 \
    /opt/homebrew/bin/python3.14 /opt/homebrew/bin/python3.13 /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3.11 /opt/homebrew/bin/python3.10 /opt/homebrew/bin/python3.9 \
    /usr/local/bin/python3.14 /usr/local/bin/python3.13 /usr/local/bin/python3.12 /usr/local/bin/python3.11 /usr/local/bin/python3.10 /usr/local/bin/python3.9 \
    /usr/bin/python3.14 /usr/bin/python3.13 /usr/bin/python3.12 /usr/bin/python3.11 /usr/bin/python3.10 /usr/bin/python3.9 \
    python3; do
    [[ -n $cand ]] || continue
    if [[ $cand == /* ]]; then
      [[ -x $cand ]] || continue
    else
      command -v "$cand" >/dev/null 2>&1 || continue
    fi
    if "$cand" -I -S -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
      CACHED_PYTHON39=$cand
      printf '%s' "$cand"
      return 0
    fi
  done
  return 1
}

# 存在する最寄り親ディレクトリから物理パスを解決する（未作成パスの symlink 親にも対応）。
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

# 全対象の配布物と導入先を確かめてから、最初のリンクを変更する。
plan=$(mktemp "${TMPDIR:-/tmp}/agent-skills-links.XXXXXX")
stage_dir=
cleanup_link_state() {
  rm -f "$plan"
  if [[ -n ${stage_dir:-} && -d $stage_dir ]]; then
    rm -rf "$stage_dir"
  fi
}
trap cleanup_link_state EXIT

selected_product() {
  local id=$1 alias=$2
  [[ $selection == all || $selection == "$alias" ||
    ( -z $selection && ( $id == claude-code || $id == codex ) ) ]]
}
is_cli_target() {
  [[ -n $cli_targets_raw ]] && grep -qxF -- "$1" <<<"$cli_targets_raw"
}

selected_ids=()
selected_cli_products=()
prepare_product() {
  local id=$1 alias=$2
  if [[ $alias == rules || $alias == allow-dirty || $alias == takeover-runtime ]]; then
    if $sync_rules && [[ $alias == rules ]]; then
      echo '製品の別名 rules が導入オプションと重複しています。' >&2
      return 1
    fi
    if [[ $alias == allow-dirty || $alias == takeover-runtime ]]; then
      echo "製品の別名 $alias が導入オプションと重複しています。" >&2
      return 1
    fi
  fi
  selected_product "$id" "$alias" || return 0
  selected_ids+=("$id")
  dist_destination "$3" "$4" "$5" >/dev/null && dist_destination "$6" "$7" "$8" >/dev/null || {
    echo "$alias の導入先に HOME または設定ディレクトリが必要です。" >&2; return 1
  }
  if [[ ${12:--} != - ]]; then
    dist_destination "$9" "${10}" "${11}" >/dev/null || {
      echo "$alias のルール導入先に HOME または設定ディレクトリが必要です。" >&2; return 1
    }
  fi
  dist_package_ready "$root" "$id" >> "$plan" || return 1
  if $cli_targets_available && is_cli_target "$id"; then
    selected_cli_products+=("$id")
  fi
}
dist_targets "$registry" prepare_product || exit 1

# dist/cli-targets.txt 未展開時の扱い: Claude Code 単体以外は展開手順を案内して停止する（R5 既存 non-cone 互換）
if ! $cli_targets_available; then
  only_claude=true
  for sid in "${selected_ids[@]}"; do
    [[ $sid == claude-code ]] || { only_claude=false; break; }
  done
  if ! $only_claude; then
    echo "導入に必要なファイルがありません: dist/cli-targets.txt" >&2
    if $DIST_SPARSE; then
      printf "non-cone sparse checkout を利用中の場合は以下を実行してから再試行してください:\n  git -C %q sparse-checkout add '/dist/cli-targets.txt' '/scripts/'\n" "$root" >&2
    fi
    exit 1
  fi
fi

rules_script="$root/scripts/configure-rules.py"
if $sync_rules; then
  if [[ ! -f $rules_script || ! -r $rules_script || -L $rules_script ]] ||
    ! dist_is_tracked scripts/configure-rules.py; then
    echo "導入に必要なファイルがありません: $rules_script" >&2
    exit 1
  fi
  py_rules=$(find_python39) || { echo 'ルール同期には Python 3.9 以降が必要です。' >&2; exit 1; }
  check_marker_rules() {
    local id=$1 alias=$2 rules_env=${9:--} rules_default=${10:--} rules_subdir=${11:--} rules_mode=${12:--}
    selected_product "$id" "$alias" || return 0
    [[ $rules_mode == marker ]] || return 0
    local dest src="$root/dist/$id/rules/agent-skills.md"
    [[ -f $src ]] || return 0
    dest=$(dist_destination "$rules_env" "$rules_default" "$rules_subdir") || return 1
    if [[ -e $dest && ! -L $dest ]]; then
      "$py_rules" -I -S -B "$rules_script" --check "$src" "$dest" || return 1
    fi
  }
  dist_targets "$registry" check_marker_rules || exit 1
fi

# CLI ランタイム事前検証・ステージング（スキルリンク変更前に完了させる）
runtime_installer="$root/scripts/runtime-install.py"
py39=
runtime_root=
bin_dir=
entry_link=
generation_id=
takeover_roots=()

if (( ${#selected_cli_products[@]} > 0 )); then
  for cli_file in scripts/agent-skills.in scripts/agent-skills-dispatch.py scripts/runtime-install.py; do
    if [[ ! -f $root/$cli_file || ! -r $root/$cli_file || -L $root/$cli_file ]] || ! dist_is_tracked "$cli_file"; then
      echo "専用 CLI の導入に必要なファイルがありません: $cli_file" >&2
      if $DIST_SPARSE; then
        printf "  git -C %q sparse-checkout add '/scripts/'\n" "$root" >&2
      fi
      exit 1
    fi
  done

  # D1: CLI 配置時かつ Git 追跡 checkout のとき、非既定ブランチ・scripts/dist dirty を既定拒否
  if $DIST_TRACKED; then
    default_branch=$(dist_default_branch_offline "$root")
    current_branch=$(git -C "$root" symbolic-ref --short -q HEAD 2>/dev/null || true)
    dirty_reasons=()
    if [[ $current_branch != "$default_branch" ]]; then
      dirty_reasons+=("現在のブランチ（${current_branch:-detached HEAD}）が既定ブランチ（${default_branch}）と異なります")
    fi
    dirty_status=$(GIT_OPTIONAL_LOCKS=0 git -C "$root" status --porcelain --untracked-files=all -- scripts dist)
    if [[ -n $dirty_status ]]; then
      dirty_reasons+=("scripts/ または dist/ に未コミットの変更・未追跡ファイルがあります")
    fi
    if ! dist_index_flags_ready "$root" scripts dist; then
      dirty_reasons+=("scripts/ または dist/ に assume-unchanged または不正な skip-worktree が設定されています")
    fi
    if (( ${#dirty_reasons[@]} > 0 )); then
      if $allow_dirty; then
        for reason in "${dirty_reasons[@]}"; do
          echo "警告（--allow-dirty）: $reason" >&2
        done
      else
        echo "エラー: 専用 CLI スナップショットの配置を中止しました。" >&2
        for reason in "${dirty_reasons[@]}"; do
          echo "  - $reason" >&2
        done
        echo "既定ブランチ（${default_branch}）のクリーンな状態で実行するか、開発確認時は --allow-dirty を明示指定してください。" >&2
        exit 1
      fi
    fi
  fi

  runtime_root=$(dist_runtime_root) || {
    echo 'エラー: 専用 CLI の配置先（HOME または XDG_DATA_HOME）を解決できません。' >&2
    exit 1
  }
  if [[ -L $runtime_root ]]; then
    echo "エラー: ランタイム配置先には実ディレクトリを使ってください: $runtime_root" >&2
    exit 1
  fi
  bin_dir=$(dist_bin_dir) || {
    echo 'エラー: 専用 CLI 入口リンクの配置先（HOME または AGENT_SKILLS_BIN_DIR）を解決できません。' >&2
    exit 1
  }
  entry_link="$bin_dir/agent-skills"
  expected_entry_target="$runtime_root/current/bin/agent-skills"
  expected_entry_target_resolved=$(resolve_physical_path "$runtime_root")/current/bin/agent-skills
  if [[ -L $entry_link ]]; then
    current_entry_target=$(readlink "$entry_link") || exit 1
    if [[ $current_entry_target != "$expected_entry_target" && $current_entry_target != "$expected_entry_target_resolved" ]]; then
      echo "エラー: $entry_link は別の場所へのリンクです（${current_entry_target}）。衝突を避けるため導入全体を停止しました。" >&2
      echo "既存の $entry_link を確認・退避するか、AGENT_SKILLS_BIN_DIR で別の配置先を指定してください。" >&2
      exit 1
    fi
  elif [[ -e $entry_link ]]; then
    echo "エラー: $entry_link に既存のファイルまたはディレクトリがあります。他者バイナリの誤承認を避けるため導入全体を停止しました。" >&2
    echo "既存の $entry_link を確認・退避するか、AGENT_SKILLS_BIN_DIR で別の配置先を指定してください。" >&2
    exit 1
  fi

  py39=$(find_python39) || {
    echo 'エラー: 専用 CLI の配置には Python 3.9 以降が必要です。' >&2
    exit 1
  }

  inspect_args=(--runtime-root "$runtime_root" --checkout "$root" --format kv)
  if $takeover_runtime; then
    inspect_args+=(--takeover-runtime)
  fi
  inspect_kv=$("$py39" -I -S -B -- "$runtime_installer" inspect-runtime "${inspect_args[@]}") || exit 1
  runtime_status=
  runtime_owner=
  prev_installed_csv=
  while IFS=$'\t' read -r key val; do
    case $key in
      status) runtime_status=$val ;;
      owner) runtime_owner=$val ;;
      installed_products) prev_installed_csv=$val ;;
      takeover_root) takeover_roots+=("$val") ;;
    esac
  done <<<"$inspect_kv"

  case $runtime_status in
    empty|same|takeover) ;;
    other_alive)
      echo "エラー: $runtime_root/current は別のメイン checkout（${runtime_owner}）が所有しており、その checkout は現在も存在します。" >&2
      echo "誤上書きを防ぐため停止しました。元の checkout を移動・削除した後に \`scripts/link-skills.sh --all --takeover-runtime\` を実行してください。" >&2
      exit 1
      ;;
    other_missing)
      echo "エラー: $runtime_root/current は存在しない旧 checkout（${runtime_owner}）を指しています。" >&2
      echo "checkout を移動・再配置した場合は、壊れたスキルリンクの貼り替えを含めて引き継ぐため次を実行してください:" >&2
      echo "  scripts/link-skills.sh --all --takeover-runtime" >&2
      echo "（注: 旧ランタイムを手動削除するだけでは既存のスキル symlink は自動貼り替えされません）" >&2
      exit 1
      ;;
    corrupt)
      echo "エラー: $runtime_root/current の所有者メタデータが壊れています。" >&2
      echo "\`scripts/link-skills.sh --all --takeover-runtime\` で再構築してください。" >&2
      exit 1
      ;;
    *)
      echo "エラー: ランタイム状態の検査に失敗しました（${runtime_status}）。" >&2
      exit 1
      ;;
  esac

  ready_others=()
  if [[ $runtime_status != takeover && -n $prev_installed_csv ]]; then
    IFS=',' read -r -a prev_installed_arr <<<"$prev_installed_csv"
    for other in "${prev_installed_arr[@]}"; do
      [[ -n $other ]] || continue
      is_cli_target "$other" || continue
      already_selected=false
      for sel in "${selected_cli_products[@]}"; do
        [[ $sel != "$other" ]] || { already_selected=true; break; }
      done
      $already_selected && continue
      if dist_package_ready "$root" "$other" >/dev/null 2>&1; then
        ready_others+=("$other")
      fi
    done
  fi

  selected_cli_csv=$(IFS=','; echo "${selected_cli_products[*]}")
  ready_others_csv=
  if (( ${#ready_others[@]} > 0 )); then
    ready_others_csv=$(IFS=','; echo "${ready_others[*]}")
  fi

  stage_args=(
    --checkout "$root"
    --runtime-root "$runtime_root"
    --selected "$selected_cli_csv"
    --cli-targets "$cli_targets_csv"
    --ready-others "$ready_others_csv"
    --owner-pid "$$"
    --format kv
  )
  if $takeover_runtime; then
    stage_args+=(--takeover-runtime)
  fi
  stage_kv=$("$py39" -I -S -B -- "$runtime_installer" stage "${stage_args[@]}") || exit 1
  stage_dir=
  generation_id=
  while IFS=$'\t' read -r key val; do
    case $key in
      stage_dir) stage_dir=$val ;;
      generation_id) generation_id=$val ;;
    esac
  done <<<"$stage_kv"
else
  # CLI 非対象のみ（例: --claude 単体）でも、直前の --takeover-runtime 記録が自 checkout にあれば救済対象を読み取る
  if [[ -f $runtime_installer && ! -L $runtime_installer ]] &&
    runtime_root_opt=$(dist_runtime_root 2>/dev/null) && [[ -d $runtime_root_opt/current ]]; then
    if py_opt=$(find_python39 2>/dev/null); then
      opt_kv=$("$py_opt" -I -S -B -- "$runtime_installer" inspect-runtime --runtime-root "$runtime_root_opt" --checkout "$root" --format kv 2>/dev/null || true)
      if [[ -n $opt_kv ]]; then
        opt_status=
        while IFS=$'\t' read -r key val; do
          case $key in
            status) opt_status=$val ;;
            takeover_root) [[ $opt_status == same ]] && takeover_roots+=("$val") ;;
          esac
        done <<<"$opt_kv"
      fi
    fi
  fi
fi

# ここから実反映フェーズ: ランタイム原子切替と入口 symlink 確定を同一ロック内で完了させてからスキルリンクを更新する
if [[ -n $stage_dir ]]; then
  activate_args=(
    --runtime-root "$runtime_root"
    --stage-dir "$stage_dir"
    --generation-id "$generation_id"
    --checkout "$root"
    --bin-dir "$bin_dir"
  )
  if $takeover_runtime; then
    activate_args+=(--takeover-runtime)
  fi
  entry_action=$("$py39" -I -S -B -- "$runtime_installer" activate "${activate_args[@]}") || exit 1
  stage_dir=
  echo "[cli] $bin_dir"
  case $entry_action in
    added) echo "added   agent-skills" ;;
    relinked) echo "relinked  agent-skills" ;;
    *) echo "linked  agent-skills" ;;
  esac
fi

matches_takeover_target() {
  local current=$1 rel_path=$2 old
  if (( ${#takeover_roots[@]} == 0 )); then
    return 1
  fi
  for old in "${takeover_roots[@]}"; do
    [[ $current == "$old/$rel_path" ]] && return 0
  done
  return 1
}

link_one() {
  local id=$1 kind=$2 name=$3 directory=$4 rel="dist/$1/$2/$3" source="$root/dist/$1/$2/$3" dest="$4/$3" current
  if [[ -L $dest ]]; then
    current=$(readlink "$dest") || return 1
    if [[ $current == "$source" ]]; then echo "linked  $name"; return 0; fi
    if [[ ! -e $dest ]] && matches_takeover_target "$current" "$rel"; then
      ln -sfn "$source" "$dest" || return 1
      echo "relinked  $name"
      return 0
    fi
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
    if [[ $current != "$root/$path" ]] && ! matches_takeover_target "$current" "$path"; then
      continue
    fi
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
  local id=$1 name=$2 dest=$3 rel="dist/$1/rules/$2" source="$root/dist/$1/rules/$2" current
  mkdir -p "$(dirname "$dest")" || return 1
  if [[ -L $dest ]]; then
    current=$(readlink "$dest") || return 1
    if [[ $current == "$source" ]]; then echo "linked  $dest"; return 0; fi
    if [[ ! -e $dest ]] && matches_takeover_target "$current" "$rel"; then
      ln -sfn "$source" "$dest" || return 1
      echo "relinked  $dest"
      return 0
    fi
    echo "skip $dest: 別の場所へのリンクを保持します（${current}）" >&2
  elif [[ -e $dest ]]; then
    if $sync_rules; then
      "$py_rules" -I -S -B "$rules_script" "$source" "$dest" || return 1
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

# CLI 配置後の呼び出し元 PATH 診断
if (( ${#selected_cli_products[@]} > 0 )); then
  shadow_info=$("$py39" -I -S -B -- "$runtime_installer" check-path-shadow --entry "$entry_link") || true
  case $shadow_info in
    NOT_IN_PATH)
      path_export="\$HOME/.local/bin"
      if [[ -n ${AGENT_SKILLS_BIN_DIR:-} ]]; then
        path_export=$bin_dir
      fi
      echo
      echo "注意: $bin_dir が PATH に含まれていません。" >&2
      echo "非対話シェル（Antigravity / Codex）からも \`agent-skills\` を使えるよう、\`~/.zshenv\`（bash は \`~/.bashrc\` 等）に以下を追加してください:" >&2
      echo "  export PATH=\"${path_export}:\$PATH\"" >&2
      ;;
    SHADOWED$'\t'*)
      other_bin=${shadow_info#SHADOWED$'\t'}
      echo
      echo "警告: PATH 上で別の \`agent-skills\`（${other_bin}）が自管理リンク（${entry_link}）より優先されています。" >&2
      echo "PATH の順序または既存の $other_bin を確認してください。" >&2
      ;;
  esac
fi
