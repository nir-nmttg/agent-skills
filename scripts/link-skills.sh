#!/usr/bin/env bash
# 生成済みの製品を一括でリンクする。生成・依存解決は保守側で済ませる。
set -euo pipefail

usage='使い方: scripts/link-skills.sh --claude | --codex | --antigravity | --登録別名 [--rules] [--allow-dirty] [--takeover-runtime]'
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
[[ -z $selection || $selection == all ]] && usage_error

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
if ! dist_find_target "$registry" "$selection"; then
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
installer_stage=
auto_stage=
cleanup_link_state() {
  rm -f "$plan"
  if [[ -n ${stage_dir:-} && -d $stage_dir ]]; then
    rm -rf "$stage_dir"
  fi
  if [[ -n ${installer_stage:-} && -d $installer_stage ]]; then
    rm -rf "$installer_stage"
  fi
  if [[ -n ${auto_stage:-} && -d $auto_stage ]]; then
    rm -rf "$auto_stage"
  fi
}
trap cleanup_link_state EXIT

selected_product() {
  local id=$1 alias=$2
  [[ $selection == "$alias" ]]
}
is_cli_target() {
  [[ -n $cli_targets_raw ]] && grep -qxF -- "$1" <<<"$cli_targets_raw"
}

selected_ids=()
selected_cli_products=()
selected_phys_paths=()
prepare_product() {
  local id=$1 alias=$2 skills_dest agents_dest rules_dest phys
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
py_rules=
ensure_rules_tools() {
  if [[ -n $py_rules ]]; then
    return 0
  fi
  if [[ ! -f $rules_script || ! -r $rules_script || -L $rules_script ]] ||
    ! dist_is_tracked scripts/configure-rules.py; then
    echo "導入に必要なファイルがありません: $rules_script" >&2
    return 1
  fi
  py_rules=$(find_python39) || { echo 'ルール同期・解除には Python 3.9 以降が必要です。' >&2; return 1; }
}

has_other_checkout_links_for_product() {
  local id=$1 skill_dir=$2 agent_dir=$3 dir dest current
  for dir in "$skill_dir" "$agent_dir"; do
    [[ -n $dir && -d $dir ]] || continue
    for dest in "$dir"/*; do
      [[ -L $dest ]] || continue
      current=$(readlink "$dest") || continue
      if [[ $current == */dist/$id/* && $current != "$root/dist/$id/"* ]]; then
        if [[ -e $dest ]] || ! matches_takeover_target "$current" "dist/$id/${dest##*/}"; then
          if [[ -e $dest ]] || ! $takeover_runtime; then
            return 0
          fi
        fi
      fi
    done
  done
  return 1
}

other_checkout_owns_marker_product() {
  local id=$1 skill_dir=$2 agent_dir=$3
  if has_other_checkout_links_for_product "$id" "$skill_dir" "$agent_dir"; then
    return 0
  fi
  if [[ ( ${runtime_status:-} == other_alive || ( ${runtime_status:-} == other_missing && ! $takeover_runtime ) ) && ",${runtime_installed_products:-}," == *",$id,"* ]]; then
    return 0
  fi
  return 1
}

check_marker_rules() {
  local id=$1 alias=$2 rules_env=${9:--} rules_default=${10:--} rules_subdir=${11:--} rules_mode=${12:--}
  [[ $rules_mode == marker ]] || return 0
  local dest skill_dir agent_dir
  if selected_product "$id" "$alias"; then
    $sync_rules || return 0
    local src="$root/dist/$id/rules/agent-skills.md"
    [[ -f $src ]] || return 0
    dest=$(dist_destination "$rules_env" "$rules_default" "$rules_subdir") || return 1
    if [[ -e $dest && ! -L $dest ]]; then
      ensure_rules_tools || return 1
      "$py_rules" -I -S -B "$rules_script" --check "$src" "$dest" || return 1
    fi
  else
    skill_dir=$(dist_destination "$3" "$4" "$5" 2>/dev/null || true)
    agent_dir=$(dist_destination "$6" "$7" "$8" 2>/dev/null || true)
    if other_checkout_owns_marker_product "$id" "$skill_dir" "$agent_dir"; then
      return 0
    fi
    dest=$(dist_destination "$rules_env" "$rules_default" "$rules_subdir" 2>/dev/null || true)
    [[ -n $dest ]] || return 0
    if [[ -f $dest && ! -L $dest ]]; then
      if [[ -r $dest ]] && ! grep -qF '<!-- agent-skills:' "$dest" 2>/dev/null; then
        return 0
      fi
      ensure_rules_tools || return 1
      "$py_rules" -I -S -B "$rules_script" --check-remove "$dest" || return 1
    fi
  fi
}

# CLI ランタイム事前検証・ステージング（スキルリンク変更前に完了させる）
runtime_installer="$root/scripts/runtime-install.py"
py39=
runtime_root=
bin_dir=
entry_link=
generation_id=
deactivate_cli=false
runtime_status=
runtime_owner=
runtime_installed_products=
takeover_roots=()

is_self_managed_entry_link() {
  local link_path=$1 rt_root=$2 current_target expected_target expected_resolved
  [[ -L $link_path && -n $rt_root ]] || return 1
  current_target=$(readlink "$link_path") || return 1
  expected_target="$rt_root/current/bin/agent-skills"
  expected_resolved=$(resolve_physical_path "$rt_root")/current/bin/agent-skills
  [[ $current_target == "$expected_target" || $current_target == "$expected_resolved" ]]
}

isolate_runtime_installer() {
  if [[ -n ${installer_stage:-} && -f $installer_stage/runtime-install.py ]]; then
    return 0
  fi
  installer_stage=$(mktemp -d "${TMPDIR:-/tmp}/agent-skills-installer.XXXXXX") || return 1
  cat -- "$root/scripts/runtime-install.py" > "$installer_stage/runtime-install.py" || return 1
  cat -- "$root/scripts/safe_env.py" > "$installer_stage/safe_env.py" || return 1
  runtime_installer="$installer_stage/runtime-install.py"
}

inspect_runtime_state() {
  local rt_root=$1 inspect_kv key val
  isolate_runtime_installer || return 1
  local inspect_args=(--runtime-root "$rt_root" --checkout "$root" --format kv)
  if $takeover_runtime; then
    inspect_args+=(--takeover-runtime)
  fi
  inspect_kv=$("$py39" -I -S -B -- "$runtime_installer" inspect-runtime "${inspect_args[@]}") || return 1
  runtime_status=
  runtime_owner=
  runtime_installed_products=
  takeover_roots=()
  while IFS=$'\t' read -r key val; do
    case $key in
      status) runtime_status=$val ;;
      owner) runtime_owner=$val ;;
      installed_products) runtime_installed_products=$val ;;
      takeover_root) takeover_roots+=("$val") ;;
    esac
  done <<<"$inspect_kv"
}

if (( ${#selected_cli_products[@]} > 0 )); then
  for cli_file in scripts/agent-skills.in scripts/agent-skills-dispatch.py scripts/runtime-install.py scripts/safe_env.py; do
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
  if [[ -L $entry_link ]]; then
    if ! is_self_managed_entry_link "$entry_link" "$runtime_root"; then
      current_entry_target=$(readlink "$entry_link") || exit 1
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

  inspect_runtime_state "$runtime_root" || exit 1

  case $runtime_status in
    empty|same|takeover) ;;
    other_alive)
      echo "エラー: $runtime_root/current は別のメイン checkout（${runtime_owner}）が所有しており、その checkout は現在も存在します。" >&2
      echo "誤上書きを防ぐため停止しました。元の checkout を移動・削除した後に \`scripts/link-skills.sh --${selection} --takeover-runtime\` を実行してください。" >&2
      exit 1
      ;;
    other_missing)
      echo "エラー: $runtime_root/current は存在しない旧 checkout（${runtime_owner}）を指しています。" >&2
      echo "checkout を移動・再配置した場合は、壊れたスキルリンクの貼り替えを含めて引き継ぐため次を実行してください:" >&2
      echo "  scripts/link-skills.sh --${selection} --takeover-runtime" >&2
      echo "（注: 旧ランタイムを手動削除するだけでは既存のスキル symlink は自動貼り替えされません）" >&2
      exit 1
      ;;
    corrupt)
      echo "エラー: $runtime_root/current の所有者メタデータが壊れています。" >&2
      echo "\`scripts/link-skills.sh --${selection} --takeover-runtime\` で再構築してください。" >&2
      exit 1
      ;;
    *)
      echo "エラー: ランタイム状態の検査に失敗しました（${runtime_status}）。" >&2
      exit 1
      ;;
  esac

  selected_cli_csv=$(IFS=','; echo "${selected_cli_products[*]}")

  stage_args=(
    --checkout "$root"
    --runtime-root "$runtime_root"
    --selected "$selected_cli_csv"
    --cli-targets "$cli_targets_csv"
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
  runtime_root=$(dist_runtime_root 2>/dev/null || true)
  bin_dir=$(dist_bin_dir 2>/dev/null || true)
  if [[ -n $runtime_root && -L $runtime_root ]]; then
    echo "エラー: ランタイム配置先には実ディレクトリを使ってください: $runtime_root" >&2
    exit 1
  fi
  has_runtime_state=false
  if [[ -n $runtime_root ]]; then
    if [[ -L $runtime_root/current ]]; then
      has_runtime_state=true
    elif [[ -d $runtime_root ]]; then
      for rt_child in "$runtime_root"/* "$runtime_root"/.*; do
        [[ -e $rt_child || -L $rt_child ]] || continue
        rt_base=${rt_child##*/}
        [[ $rt_base == . || $rt_base == .. || $rt_base == .runtime.lock ]] && continue
        has_runtime_state=true
        break
      done
    fi
  fi
  is_self_managed_entry=false
  if [[ -n $bin_dir && -n $runtime_root ]] && is_self_managed_entry_link "$bin_dir/agent-skills" "$runtime_root"; then
    is_self_managed_entry=true
  fi
  if $has_runtime_state || $is_self_managed_entry; then
    if [[ ! -f $runtime_installer || ! -r $runtime_installer || -L $runtime_installer ]] ||
      [[ ! -f $root/scripts/safe_env.py || ! -r $root/scripts/safe_env.py || -L $root/scripts/safe_env.py ]] ||
      ! dist_is_tracked scripts/runtime-install.py || ! dist_is_tracked scripts/safe_env.py; then
      echo "エラー: 既存の専用 CLI ランタイムを検査・解除できないため停止しました（scripts/runtime-install.py・scripts/safe_env.py を確認してください）。" >&2
      exit 1
    fi
    py39=$(find_python39) || {
      echo "エラー: 既存の専用 CLI ランタイムを検査・解除できないため停止しました（Python 3.9 以降が必要です）。" >&2
      exit 1
    }
    inspect_runtime_state "$runtime_root" || exit 1
    case $runtime_status in
      empty|same|takeover)
        deactivate_cli=true
        ;;
      other_alive)
        if $takeover_runtime; then
          echo "エラー: $runtime_root/current は別のメイン checkout（${runtime_owner}）が所有しており、その checkout は現在も存在します。" >&2
          echo "誤上書きを防ぐため停止しました。元の checkout を移動・削除した後に \`scripts/link-skills.sh --${selection} --takeover-runtime\` を実行してください。" >&2
          exit 1
        fi
        echo "注: $runtime_root/current は別のメイン checkout（${runtime_owner}）が所有しているため保持しました。" >&2
        ;;
      other_missing)
        echo "注: $runtime_root/current は存在しない旧 checkout（${runtime_owner}）を指しているため保持しました。壊れたスキルリンクの貼り替えと旧ランタイムの一括解除を行う場合は \`scripts/link-skills.sh --${selection} --takeover-runtime\` を実行してください。" >&2
        ;;
      corrupt)
        echo "注: $runtime_root/current の所有者メタデータが壊れているため保持しました。中身を確認のうえ不要であれば手動で退避・削除してください。" >&2
        ;;
      *)
        echo "エラー: ランタイム状態の検査に失敗しました（${runtime_status}）。" >&2
        exit 1
        ;;
    esac
  fi
fi

# ランタイム所有権の検査結果（other_alive / other_missing）を踏まえてマーカールールの事前検証を行う
dist_targets "$registry" check_marker_rules || exit 1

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
      ensure_rules_tools || return 1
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

is_self_managed_link() {
  local dest=$1 current=$2 rel_path=$3
  [[ $current == "$root/$rel_path" ]] || { [[ ! -e $dest ]] && matches_takeover_target "$current" "$rel_path"; }
}

is_tracked_dist_entry() {
  local id=$1 kind=$2 dest=$3 rel_path=$4 tracked_path=$4 prior manifest
  [[ $kind != skills ]] || tracked_path="$rel_path/SKILL.md"
  if $DIST_TRACKED; then
    if dist_is_tracked "$tracked_path"; then
      return 0
    fi
    [[ ! -e $dest ]] || return 1
    prior=$(git --literal-pathspecs -C "$root" log -1 --format=%H -- "$tracked_path") || return 1
    [[ -n $prior ]]
  else
    manifest="$root/dist/$id/files.txt"
    [[ -f $manifest && -r $manifest && ! -L $manifest ]] || return 1
    grep -Fqx -- "${tracked_path#dist/$id/}" "$manifest"
  fi
}

unlink_managed_symlink() {
  local id=$1 kind=$2 name=$3 dest=$4 display=$5 current rel_path
  [[ -L $dest ]] || return 0
  current=$(readlink "$dest") || return 1
  rel_path="dist/$id/$kind/$name"
  is_self_managed_link "$dest" "$current" "$rel_path" || return 0
  is_tracked_dist_entry "$id" "$kind" "$dest" "$rel_path" || return 0
  [[ -L $dest && $(readlink "$dest") == "$current" ]] || return 0
  if [[ $current != "$root/$rel_path" && -e $dest ]]; then
    return 0
  fi
  rm -f "$dest" || return 1
  unlink_lines+=("unlinked  $display")
}

unlink_dir_links() {
  local id=$1 kind=$2 dir=$3 dest name
  [[ -n $dir && -d $dir ]] || return 0
  for dest in "$dir"/*; do
    [[ -L $dest ]] || continue
    name=${dest##*/}
    unlink_managed_symlink "$id" "$kind" "$name" "$dest" "$name" || return 1
  done
}

unlink_product() {
  local id=$1 alias=$2 rules_env=${9:--} rules_default=${10:--} rules_subdir=${11:--} rules_mode=${12:--}
  selected_product "$id" "$alias" && return 0
  local skill_dir agent_dir rules_dest header_dir remove_out line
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
      unlink_managed_symlink "$id" rules "agent-skills.md" "$rules_dest" "$rules_dest" || return 1
    elif [[ -f $rules_dest ]]; then
      if other_checkout_owns_marker_product "$id" "$skill_dir" "$agent_dir"; then
        if [[ ! -r $rules_dest ]] || grep -qF '<!-- agent-skills:' "$rules_dest" 2>/dev/null; then
          echo "注: 別 checkout の $id 導入が検出されたため、${rules_dest} のマーカー区間は保持しました。" >&2
        fi
      elif [[ ! -r $rules_dest ]] || grep -qF '<!-- agent-skills:' "$rules_dest" 2>/dev/null; then
        ensure_rules_tools || return 1
        remove_out=$("$py_rules" -I -S -B "$rules_script" --remove "$rules_dest") || return 1
        if [[ $remove_out == removed\ * ]]; then
          unlink_lines+=("unlinked  ${rules_dest}（マーカー区間を除去しました。再導入時は --rules を併用してください）")
        fi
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

if (( ${#selected_cli_products[@]} == 0 )) && $deactivate_cli; then
  deact_args=(--runtime-root "$runtime_root" --checkout "$root" --format kv)
  if [[ -n $bin_dir ]]; then
    deact_args+=(--bin-dir "$bin_dir")
  fi
  if $takeover_runtime; then
    deact_args+=(--takeover-runtime)
  fi
  deact_kv=$("$py39" -I -S -B -- "$runtime_installer" deactivate "${deact_args[@]}") || exit 1
  deact_status=
  deact_entry_removed=0
  deact_runtime_removed=0
  while IFS=$'\t' read -r key val; do
    case $key in
      status) deact_status=$val ;;
      entry_removed) deact_entry_removed=$val ;;
      runtime_removed) deact_runtime_removed=$val ;;
    esac
  done <<<"$deact_kv"
  if [[ $deact_status == skipped:corrupt ]]; then
    echo "注: $runtime_root/current の所有者メタデータが壊れているため保持しました。中身を確認のうえ不要であれば手動で退避・削除してください。" >&2
  elif [[ $deact_entry_removed == 1 ]]; then
    echo "[cli] $bin_dir"
    echo "unlinked  agent-skills"
  elif [[ $deact_runtime_removed == 1 ]]; then
    echo "[cli] $runtime_root"
    echo "unlinked  runtime"
  fi
fi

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

# ログイン済み CLI に合わせたレビュー担当の自動設定（失敗してもリンク導入は維持する）
configure_reviews_auto() {
  local id=$1 omni_script="$root/scripts/omni_review.py"
  local py_reviews auto_json summary helper_file
  case $id in
    claude-code | codex | antigravity) ;;
    *) return 0 ;;
  esac
  if [[ ! -e $omni_script && ! -L $omni_script ]]; then
    return 0
  fi
  for helper_file in scripts/review_config.py scripts/omni_review.py scripts/review_providers.py scripts/safe_env.py scripts/agy_client.py; do
    if [[ ! -f $root/$helper_file || ! -r $root/$helper_file || -L $root/$helper_file ]] ||
      ! dist_is_tracked "$helper_file"; then
      echo "警告: レビュー担当の自動設定用スクリプトを検証できないため自動設定を飛ばしました（${id}）。必要に応じて configure-reviews で設定してください。" >&2
      return 0
    fi
  done
  py_reviews=$(find_python39 2>/dev/null || true)
  if [[ -z $py_reviews ]]; then
    echo "警告: Python 3.9 以降が見つからないためレビュー担当の自動設定を飛ばしました（${id}）。必要に応じて configure-reviews で設定してください。" >&2
    return 0
  fi
  local auto_rc=0 helper_base
  auto_stage=$(mktemp -d "${TMPDIR:-/tmp}/agent-skills-auto.XXXXXX") || {
    echo "警告: 一時ディレクトリを作成できないためレビュー担当の自動設定を飛ばしました（${id}）。" >&2
    return 0
  }
  for helper_file in scripts/review_config.py scripts/omni_review.py scripts/review_providers.py scripts/safe_env.py scripts/agy_client.py; do
    helper_base=${helper_file##*/}
    if ! cat -- "$root/$helper_file" > "$auto_stage/$helper_base"; then
      rm -rf -- "$auto_stage"
      auto_stage=
      echo "警告: 自動設定用スクリプトの隔離コピーに失敗したため自動設定を飛ばしました（${id}）。" >&2
      return 0
    fi
  done
  if auto_json=$("$py_reviews" -I -S -B -- "$auto_stage/omni_review.py" auto --product "$id"); then
    auto_rc=0
  else
    auto_rc=$?
  fi
  rm -rf -- "$auto_stage"
  auto_stage=
  if (( auto_rc == 0 )); then
    summary=$("$py_reviews" -I -S -B -c '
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
