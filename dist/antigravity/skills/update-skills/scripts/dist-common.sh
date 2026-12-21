#!/usr/bin/env bash
# dist/targets.tsv と 製品のファイル一覧 を読む共通関数。

# 更新からリンク完了まで同じ checkout の管理操作を直列化する。入れ子のリンカーはロックを引き継ぐ。
dist_lock_checkout() {
  local root=$1 script=$2
  local lock_env=("AGENT_SKILLS_LINK_LOCK=$root")
  shift 2
  [[ ${AGENT_SKILLS_LINK_LOCK:-} != "$root" ]] || return 0
  [[ -f $root/.agent-skills-root && ! -L $root/.agent-skills-root ]] || {
    echo "管理用マーカーがありません: $root/.agent-skills-root" >&2; return 1
  }
  if command -v flock >/dev/null; then
    if ! flock -n "$root/.agent-skills-root" true 2>/dev/null; then
      echo "エラー: 別の導入・更新処理がこの checkout で実行中のため中断しました。" >&2
      exit 1
    fi
    exec flock -n "$root/.agent-skills-root" env "${lock_env[@]}" "${AGENT_SKILLS_BASH:-bash}" "$script" "$@"
  elif command -v lockf >/dev/null; then
    if ! lockf -k -t 0 "$root/.agent-skills-root" true 2>/dev/null; then
      echo "エラー: 別の導入・更新処理がこの checkout で実行中のため中断しました。" >&2
      exit 1
    fi
    exec lockf -k -t 0 "$root/.agent-skills-root" env "${lock_env[@]}" "${AGENT_SKILLS_BASH:-bash}" "$script" "$@"
  fi
  return 0
}

# dist_safe_id <id>
dist_safe_id() {
  [[ $1 =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]]
}

# dist_safe_path <relative path>
dist_safe_path() {
  local rest=$1 part
  [[ -n $rest && $rest != /* && $rest != *$'\t'* && $rest != *$'\r'* && $rest != *$'\n'* ]] || return 1
  while [[ $rest == */* ]]; do
    part=${rest%%/*}
    [[ -n $part && $part != . && $part != .. ]] || return 1
    rest=${rest#*/}
  done
  [[ -n $rest && $rest != . && $rest != .. ]]
}

# dist_init_git <repo root> [strict]
dist_init_git() {
  local root=$1 strict=${2:-false}
  DIST_TRACKED=false DIST_TRACKED_FILES= DIST_SPARSE=false
  [[ -e $root/.git ]] || return 0
  if ! command -v git >/dev/null 2>&1; then
    $strict && { echo 'エラー: git がないため追跡状態を確認できません。' >&2; return 1; }
    return 0
  fi
  if ! DIST_TRACKED_FILES=$(git -C "$root" ls-files -z | while IFS= read -r -d '' path; do
    [[ $path == *$'\n'* ]] || printf '%s\n' "$path"
  done); then
    $strict && { echo 'エラー: git の追跡状態を確認できません。' >&2; return 1; }
    DIST_TRACKED_FILES=
    return 0
  fi
  DIST_TRACKED=true
  [[ $(git -C "$root" config --bool core.sparseCheckout 2>/dev/null || true) != true ]] || DIST_SPARSE=true
}

dist_is_tracked() {
  $DIST_TRACKED || return 0
  grep -qxF -- "$1" <<<"$DIST_TRACKED_FILES"
}

# dist_targets <targets.tsv> <callback>
# callback の引数: id alias skills_env skills_default skills_subdir agents_env agents_default agents_subdir
dist_targets() {
  local file=$1 callback=$2 raw_line id alias se sd ss ae ad ass extra count=0
  local seen_ids=$'\n' seen_aliases=$'\n'
  local env_re='^[A-Z][A-Z0-9_]*_(HOME|CONFIG_DIR)$'
  local path_re='^\.?[a-z][a-z0-9-]*(/\.?[a-z][a-z0-9-]*)*$'
  while IFS= read -r raw_line || [[ -n $raw_line ]]; do
    [[ -n $raw_line ]] || continue
    if [[ $raw_line == *$'\r'* ]]; then
      echo "エラー: $file に不正な改行コード（CR）が含まれています。" >&2
      return 1
    fi
    if [[ $raw_line == $'\t'* || $raw_line == *$'\t' || $raw_line == *$'\t\t'* ]]; then
      echo "エラー: $file に空の列があります。" >&2
      return 1
    fi
    IFS=$'\t' read -r id alias se sd ss ae ad ass extra <<< "$raw_line"
    [[ -z $extra ]] || { echo "エラー: $file の列数が不正です。" >&2; return 1; }
    dist_safe_id "$id" && dist_safe_id "$alias" &&
      [[ $se == - || $se =~ $env_re ]] &&
      [[ $ae == - || $ae =~ $env_re ]] &&
      [[ $sd =~ $path_re ]] &&
      [[ $ss =~ $path_re ]] &&
      [[ $ad =~ $path_re ]] &&
      [[ $ass =~ $path_re ]] || {
        echo "エラー: $file に不正な target 設定があります。" >&2
        return 1
      }
    if [[ $seen_ids == *$'\n'"$id"$'\n'* || $seen_aliases == *$'\n'"$alias"$'\n'* ]]; then
      echo "エラー: $file に重複した target 設定があります。" >&2
      return 1
    fi
    seen_ids+="${id}"$'\n'
    seen_aliases+="${alias}"$'\n'
    count=$((count + 1))
    "$callback" "$id" "$alias" "$se" "$sd" "$ss" "$ae" "$ad" "$ass" || return 1
  done < "$file"
  (( count > 0 )) || { echo "エラー: $file に配布先がありません。" >&2; return 1; }
}

# dist_find_target <targets.tsv> <alias>
# 結果は DIST_ID / DIST_ALIAS / DIST_SKILLS_* / DIST_AGENTS_* に設定する。
dist_find_target() {
  dist_lookup_target "$1" "$2" alias
}
dist_find_target_id() {
  dist_lookup_target "$1" "$2" id
}
dist_lookup_target() {
  local wanted=$2 field=$3
  DIST_FOUND=false
  dist_targets "$1" dist_capture_target || return 1
  $DIST_FOUND
}
dist_capture_target() {
  local candidate=$2
  if [[ $field == id ]]; then candidate=$1; fi
  [[ $candidate == "$wanted" ]] || return 0
  DIST_ID=$1 DIST_ALIAS=$2 DIST_SKILLS_ENV=$3 DIST_SKILLS_DEFAULT=$4 DIST_SKILLS_SUBDIR=$5
  DIST_AGENTS_ENV=$6 DIST_AGENTS_DEFAULT=$7 DIST_AGENTS_SUBDIR=$8
  DIST_FOUND=true
}

# dist_destination <env> <home-relative default> <subdir>
dist_destination() {
  local env_name=$1 default=$2 subdir=$3 base
  if [[ $env_name != - && -n ${!env_name:-} ]]; then
    base=${!env_name}
  else
    [[ -n ${HOME:-} ]] || return 1
    base="$HOME/$default"
  fi
  printf '%s/%s' "${base%/}" "$subdir"
}

# 指定ディレクトリ内に該当製品の自管理リンク（有効またはリンク切れの dist/<id>/<kind>/<name>）が存在するか判定する。
# strict_valid=true のときは有効かつ .agent-skills-root 確認可能なリンクだけを対象とする。
dist_dir_has_self_managed_links() {
  local dir=$1 id=$2 kind=$3 strict_valid=${4:-true}
  local dest name current suffix root_dir
  [[ -n $dir && -d $dir ]] || return 1
  for dest in "$dir"/*; do
    [[ -L $dest ]] || continue
    name=${dest##*/}
    current=$(readlink "$dest") || continue
    suffix="/dist/${id}/${kind}/${name}"
    [[ $current == /*"$suffix" ]] || continue
    if $strict_valid; then
      [[ -e $dest ]] || continue
      root_dir=${current%"$suffix"}
      [[ -f "$root_dir/.agent-skills-root" ]] || continue
    else
      if [[ -e $dest ]]; then
        root_dir=${current%"$suffix"}
        [[ -f "$root_dir/.agent-skills-root" ]] || continue
      fi
    fi
    return 0
  done
  return 1
}

# 実リンク走査により現在導入済みの製品 ID を 1 行ずつ出力する。
dist_detect_installed_products() {
  local registry=$1
  _dist_detect_installed_cb() {
    local id=$1 skill_dir agent_dir
    skill_dir=$(dist_destination "$3" "$4" "$5" 2>/dev/null || true)
    agent_dir=$(dist_destination "$6" "$7" "$8" 2>/dev/null || true)
    if dist_dir_has_self_managed_links "$skill_dir" "$id" skills true ||
       dist_dir_has_self_managed_links "$agent_dir" "$id" agents true; then
      printf '%s\n' "$id"
    fi
  }
  dist_targets "$registry" _dist_detect_installed_cb
}

# 製品を丸ごと展開しているかを一度確認する。依存関係と内容の照合は build --check の担当。
# 標準出力はリンクする入口（製品、skills/agents、名前の3列）。異常時は呼び出し元が破棄する。
dist_package_ready() {
  local root=$1 id=$2 base="$1/dist/$2" manifest="$1/dist/$2/files.txt"
  local files path name folder found=false
  if [[ -L $root/dist || -L $base || ! -f $manifest || ! -s $manifest || -L $manifest ]]; then
    echo "$id の配布目録を取得してください: dist/$id/files.txt" >&2
    $DIST_SPARSE && printf '  git -C %q sparse-checkout add scripts %q\n' "$root" "dist/$id" >&2
    return 1
  fi
  files=$(LC_ALL=C sort "$manifest") || return 1
  local actual
  actual=$(cd -P "$base" && {
    for folder in skills agents; do
      if [[ -e $folder || -L $folder ]]; then find "$folder" ! -type d -print || exit 1; fi
    done
  } | LC_ALL=C sort) || return 1
  if [[ -z $files || $files != "$actual" ]]; then
    echo "$id の配布ファイルが不足しているか、配布外のファイルがあります。" >&2
    LC_ALL=C comm -3 <(printf '%s\n' "$files") <(printf '%s\n' "$actual") >&2
    $DIST_SPARSE && printf '  git -C %q sparse-checkout add scripts %q\n' "$root" "dist/$id" >&2
    return 1
  fi
  while IFS= read -r path; do
    dist_safe_path "$path" || { echo "不正な配布パス: $path" >&2; return 1; }
    if [[ ! -f $base/$path || ! -r $base/$path || -L $base/$path ]]; then
      echo "製品の配布物が不足しています: dist/$id/$path" >&2
      $DIST_SPARSE && printf '  git -C %q sparse-checkout add scripts %q\n' "$root" "dist/$id" >&2
      return 1
    fi
    case $path in
      skills/*/SKILL.md)
        name=${path#skills/}; name=${name%/SKILL.md}
        [[ $name != */* ]] || continue
        dist_safe_id "$name" || return 1
        found=true
        printf '%s\tskills\t%s\n' "$id" "$name" || return 1 ;;
      agents/*)
        name=${path#agents/}
        dist_safe_id "$name" || return 1
        printf '%s\tagents\t%s\n' "$id" "$name" || return 1 ;;
      skills/*/*) ;;
      *) echo "不正な配布パス: $path" >&2; return 1 ;;
    esac
  done <<< "$files"
  $found || { echo "$id の配布物に SKILL.md がありません。" >&2; return 1; }
}

# 公開ディレクトリの checker と、そこから読み込むファイルを実行前に照合する。
dist_preflight_script() {
  local root=$1 id=$2 unit="dist/$2/skills/check-skills/scripts" file entry manifest line
  local required=()
  if dist_is_cli_target "$root" "$id"; then
    entry="check_skills.py"
  else
    entry="check.sh"
  fi
  manifest="$root/dist/$id/files.txt"
  if [[ ! -f $manifest || ! -r $manifest || -L $manifest ]] || ! dist_is_tracked "dist/$id/files.txt"; then
    echo "導入確認の配布目録を確認してください: dist/$id/files.txt" >&2; return 1
  fi
  if [[ $(cd -P "$root/$unit" 2>/dev/null && pwd) != "$root/$unit" ]]; then
    echo "導入確認に使える実ディレクトリがありません: $unit" >&2; return 1
  fi
  required=("$entry")
  while IFS= read -r line || [[ -n $line ]]; do
    case "$line" in
      skills/check-skills/scripts/*)
        file=${line#skills/check-skills/scripts/}
        [[ -n $file && $file != */* && $file != "$entry" ]] && required+=("$file")
        ;;
    esac
  done < "$manifest"
  for file in "${required[@]}"; do
    if [[ ! -f $root/$unit/$file || ! -r $root/$unit/$file || -L $root/$unit/$file ]] ||
      ! dist_is_tracked "$unit/$file" ||
      ! grep -Fqx -- "skills/check-skills/scripts/$file" "$manifest"; then
      echo "導入確認のファイルを確認してください: $unit/$file" >&2; return 1
    fi
  done
  local actual_entry actual_name
  for actual_entry in "$root/$unit"/* "$root/$unit"/.*; do
    [[ -e $actual_entry || -L $actual_entry ]] || continue
    actual_name=${actual_entry##*/}
    [[ $actual_name == . || $actual_name == .. || $actual_name == __pycache__ ]] && continue
    if [[ -L $actual_entry || ! -f $actual_entry || ! -r $actual_entry ]] ||
      ! dist_is_tracked "$unit/$actual_name" ||
      ! grep -Fqx -- "skills/check-skills/scripts/$actual_name" "$manifest"; then
      echo "導入確認の目録にないファイルが混在しています: $unit/$actual_name" >&2; return 1
    fi
  done
  printf '%s/%s/%s' "$root" "$unit" "$entry"
}

# CLI 移行対象製品一覧（dist/cli-targets.txt）を読み取る。
dist_cli_targets() {
  local root=$1 file="$1/dist/cli-targets.txt" line
  [[ -f $file && -r $file && ! -L $file ]] || return 1
  while IFS= read -r line || [[ -n $line ]]; do
    [[ -n $line ]] || continue
    dist_safe_id "$line" || { echo "エラー: dist/cli-targets.txt に不正な製品 ID があります: $line" >&2; return 1; }
    printf '%s\n' "$line"
  done < "$file"
}

dist_is_cli_target() {
  local root=$1 id=$2 targets
  targets=$(dist_cli_targets "$root" 2>/dev/null) || return 1
  grep -qxF -- "$id" <<<"$targets"
}

dist_cli_config_path() {
  if [[ ${XDG_CONFIG_HOME:-} == /* ]]; then
    printf '%s/agent-skills/cli.json' "${XDG_CONFIG_HOME%/}"
  elif [[ -n ${HOME:-} ]]; then
    printf '%s/.config/agent-skills/cli.json' "${HOME%/}"
  else
    return 1
  fi
}

# 入口バイナリの配置先を解決する（HOME 未設定時は失敗を返す）。
dist_bin_dir() {
  if [[ -n ${AGENT_SKILLS_BIN_DIR:-} ]]; then
    printf '%s' "${AGENT_SKILLS_BIN_DIR%/}"
  elif [[ -n ${HOME:-} ]]; then
    printf '%s/.local/bin' "${HOME%/}"
  else
    return 1
  fi
}

# オフラインで既定ブランチを解決する（グローバル init.defaultBranch には依存しない）。
dist_default_branch_offline() {
  local root=$1 branch=""
  if branch=$(git -C "$root" symbolic-ref --short -q refs/remotes/origin/HEAD 2>/dev/null) && [[ -n $branch ]]; then
    branch=${branch#origin/}
  elif branch=$(git -C "$root" config --local --get init.defaultBranch 2>/dev/null) && [[ -n $branch ]]; then
    :
  else
    branch=main
  fi
  printf '%s' "$branch"
}

# 手動で変更検出を外したパスと、sparse checkout が展開していないパスを区別する。
dist_index_flags_ready() {
  local root=$1 entry path included_bytes tmp_list
  shift
  local skipped=()
  local ls_cmd=(git -C "$root" -c sparse.expectFilesOutsideOfPatterns=true ls-files -v -z)
  if (( $# > 0 )); then
    ls_cmd+=(-- "$@")
  fi
  tmp_list=$(mktemp "${TMPDIR:-/tmp}/agent-skills-lsfiles.XXXXXX") || return 1
  if ! "${ls_cmd[@]}" >"$tmp_list"; then
    rm -f "$tmp_list"
    return 1
  fi
  while IFS= read -r -d '' entry; do
    case "$entry" in
      [abcdefghijklmnopqrstuvwxyz]' '*) rm -f "$tmp_list"; return 1 ;;
      'S '*)
        path=${entry:2}
        if [[ -e "$root/$path" || -L "$root/$path" ]]; then
          rm -f "$tmp_list"
          return 1
        fi
        skipped+=("$path") ;;
    esac
  done < "$tmp_list"
  rm -f "$tmp_list"
  (( ${#skipped[@]} )) || return 0
  [[ "$(git -C "$root" config --bool core.sparseCheckout 2>/dev/null || true)" == true ]] || return 1
  included_bytes=$(printf '%s\0' "${skipped[@]}" | git -C "$root" sparse-checkout check-rules -z | wc -c) || return 1
  (( included_bytes == 0 ))
}

# 指定ディレクトリが git worktree かを判定する（0: worktree / 1: メイン checkout / 2: 判定不能）。
dist_is_worktree() {
  local root=$1 git_dir common_dir
  command -v git >/dev/null 2>&1 || return 2
  git_dir=$(git -C "$root" rev-parse --path-format=absolute --git-dir 2>/dev/null) || return 2
  common_dir=$(git -C "$root" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || return 2
  [[ -n $git_dir && -n $common_dir ]] || return 2
  [[ $git_dir != "$common_dir" ]]
}

# 指定バージョン以上の Python を探索する（例: dist_find_python "(3, 11)" "(3, 9)"）。
dist_find_python() {
  (( $# > 0 )) || return 1
  local min_ver cand env_py="" env_dir=""
  if [[ -n ${AGENT_SKILLS_PYTHON:-} ]]; then
    if [[ $AGENT_SKILLS_PYTHON == /* ]]; then
      env_py=$AGENT_SKILLS_PYTHON
    elif [[ $AGENT_SKILLS_PYTHON == */* ]]; then
      if env_dir=$(cd -P "$(dirname "$AGENT_SKILLS_PYTHON")" 2>/dev/null && pwd); then
        env_py="${env_dir%/}/$(basename "$AGENT_SKILLS_PYTHON")"
      fi
    else
      env_py=$(command -v -- "$AGENT_SKILLS_PYTHON" 2>/dev/null || true)
      [[ $env_py == /* ]] || env_py=""
    fi
  fi
  for min_ver in "$@"; do
    for cand in \
      "$env_py" \
      "$(command -v python3 2>/dev/null || true)" \
      /opt/homebrew/bin/python3 /opt/homebrew/bin/python3.14 /opt/homebrew/bin/python3.13 /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3.11 \
      /usr/local/bin/python3 /usr/local/bin/python3.14 /usr/local/bin/python3.13 /usr/local/bin/python3.12 /usr/local/bin/python3.11 \
      /usr/bin/python3; do
      [[ -n $cand && $cand == /* && -x $cand ]] || continue
      if [[ $("$cand" -B -c "import sys; print('OK' if sys.version_info >= ${min_ver} else 'NG')" </dev/null 2>/dev/null || true) == OK ]]; then
        printf '%s' "$cand"
        return 0
      fi
    done
  done
  return 1
}
