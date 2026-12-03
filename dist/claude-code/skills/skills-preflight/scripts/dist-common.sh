#!/usr/bin/env bash
# dist/targets.tsv と 製品のファイル一覧 を読む共通関数。

# 更新からリンク完了まで同じ checkout の管理操作を直列化する。入れ子のリンカーはロックを引き継ぐ。
dist_lock_checkout() {
  local root=$1 script=$2
  shift 2
  [[ ${AGENT_SKILLS_LINK_LOCK:-} != "$root" ]] || return 0
  [[ -f $root/.agent-skills-root && ! -L $root/.agent-skills-root ]] || {
    echo "管理用マーカーがありません: $root/.agent-skills-root" >&2; return 1
  }
  if command -v flock >/dev/null; then
    exec flock -n "$root/.agent-skills-root" env AGENT_SKILLS_LINK_LOCK="$root" bash "$script" "$@"
  elif command -v lockf >/dev/null; then
    exec lockf -k -t 0 "$root/.agent-skills-root" env AGENT_SKILLS_LINK_LOCK="$root" bash "$script" "$@"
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
  [[ -n $rest && $rest != /* && $rest != *$'\t'* && $rest != *$'\r'* ]] || return 1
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
  local file=$1 callback=$2 id alias se sd ss ae ad ass extra count=0
  while IFS=$'\t' read -r id alias se sd ss ae ad ass extra || [[ -n $id ]]; do
    [[ -n $id ]] || continue
    [[ -z $extra ]] || { echo "エラー: $file の列数が不正です。" >&2; return 1; }
    dist_safe_id "$id" && dist_safe_id "$alias" &&
      [[ $se == - || $se =~ ^[A-Z][A-Z0-9_]*_(HOME|CONFIG_DIR)$ ]] &&
      [[ $ae == - || $ae =~ ^[A-Z][A-Z0-9_]*_(HOME|CONFIG_DIR)$ ]] &&
      dist_safe_path "$sd" && dist_safe_path "$ss" &&
      dist_safe_path "$ad" && dist_safe_path "$ass" || {
        echo "エラー: $file に不正な target 設定があります。" >&2
        return 1
      }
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
  DIST_AGENTS_ENV=$6 DIST_AGENTS_DEFAULT=$7 DIST_AGENTS_SUBDIR=$8 DIST_FOUND=true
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

# f2f6873 が両製品に配っていたスキル。新しいスキルを旧リンクの所有判定に加えない。
dist_previous_skill() {
  [[ $1 == claude-code || $1 == codex ]] || return 1
  case "$2" in
    architecture-alignment-refactor|architecture-alignment-review|code-order-refactor|\
    code-structure-refactor|codebase-cleanup-workflow|delegate-exploration|delegate-implementation|\
    delegate-verification|docs-align-with-code|gh-todo|implementation-review|japanese-report|\
    overengineering-refactor|plan-review|rename-files-by-content|session-status-emoji|\
    skills-preflight|skills-update|test-suite-refactor|ui-behavior-check|whats-next) return 0 ;;
    *) return 1 ;;
  esac
}

dist_legacy_replacement() {
  case "$1:$2" in
    claude-code:haiku-explore|codex:luna-explore) printf '%s' delegate-exploration ;;
    claude-code:haiku-implementation|codex:luna-implementation) printf '%s' delegate-implementation ;;
    claude-code:haiku-check|codex:luna-check) printf '%s' delegate-verification ;;
    claude-code:plan-cross-review) printf '%s' plan-review ;;
    claude-code:architecture-alignment-cross-review) printf '%s' architecture-alignment-review ;;
    claude-code:implementation-cross-review) printf '%s' implementation-review ;;
    *) return 1 ;;
  esac
}

dist_previous_agent() {
  case "$1:$2" in
    claude-code:fable-reviewer.md|claude-code:haiku-checker.md|claude-code:haiku-explorer.md|\
    claude-code:haiku-implementer.md|claude-code:opus-reviewer.md|\
    codex:luna-checker.toml|codex:luna-explorer.toml|codex:luna-implementer.toml) return 0 ;;
    *) return 1 ;;
  esac
}

# dist_is_legacy_link <repo root> <target id> <skills|agents> <destination name> <readlink value>
# 既知の旧配置に加えて、実際に配布した ID/name の組だけを所有リンクとして扱う。
dist_is_legacy_link() {
  local root=$1 target_id=$2 kind=$3 dest=$4 current=$5 old_dir source_name mapped
  case "$target_id:$kind" in
    claude-code:skills)
      case "$current" in
        "$root/claude/skills/"*) old_dir="$root/claude/skills" ;;
        "$root/.claude/skills/"*) old_dir="$root/.claude/skills" ;;
        *) return 1 ;;
      esac ;;
    claude-code:agents)
      case "$current" in
        "$root/claude/agents/"*) old_dir="$root/claude/agents" ;;
        "$root/.claude/agents/"*) old_dir="$root/.claude/agents" ;;
        *) return 1 ;;
      esac ;;
    codex:skills)
      case "$current" in
        "$root/codex/skills/"*) old_dir="$root/codex/skills" ;;
        "$root/.agents/skills/"*) old_dir="$root/.agents/skills" ;;
        *) return 1 ;;
      esac ;;
    codex:agents)
      case "$current" in
        "$root/codex/agents/"*) old_dir="$root/codex/agents" ;;
        "$root/.codex/agents/"*) old_dir="$root/.codex/agents" ;;
        *) return 1 ;;
      esac ;;
    *) return 1 ;;
  esac
  source_name=${current#"$old_dir"/}
  [[ -n $source_name && $source_name != */* ]] || return 1
  if [[ $kind == skills ]]; then
    mapped=$(dist_legacy_replacement "$target_id" "$source_name") || mapped=$source_name
    dist_previous_skill "$target_id" "$mapped" || return 1
    [[ $dest == "$mapped" ]] || [[ $(dist_legacy_replacement "$target_id" "$dest") == "$mapped" ]]
  else
    [[ $dest == "$source_name" ]] && dist_previous_agent "$target_id" "$source_name"
  fi
}

# 製品を丸ごと展開しているかを一度確認する。依存関係と内容の照合は build --check の担当。
# 標準出力はリンクする入口（製品、skills/agents、名前の3列）。異常時は呼び出し元が破棄する。
dist_package_ready() {
  local root=$1 id=$2 base="$1/dist/$2" manifest="$1/dist/$2/files.txt"
  local files path name folder found=false
  if [[ -L $root/dist || -L $base || ! -f $manifest || ! -s $manifest || -L $manifest ]] || ! dist_is_tracked "dist/$id/files.txt"; then
    echo "$id の配布目録を取得してください: dist/$id/files.txt" >&2
    $DIST_SPARSE && printf '  git -C %q sparse-checkout add scripts %q\n' "$root" "dist/$id" >&2
    return 1
  fi
  # Git の索引（アーカイブでは同梱の files.txt）が、この製品の配布範囲。
  if $DIST_TRACKED; then
    files=$(printf '%s\n' "$DIST_TRACKED_FILES" | awk -v prefix="dist/$id/" '
      index($0, prefix "skills/") == 1 || index($0, prefix "agents/") == 1 { print substr($0, length(prefix)+1) }' | LC_ALL=C sort) || return 1
  else
    files=$(LC_ALL=C sort "$manifest") || return 1
  fi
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
  local root=$1 id=$2 unit="dist/$2/skills/skills-preflight/scripts" file
  if [[ $(cd -P "$root/$unit" 2>/dev/null && pwd) != "$root/$unit" ]]; then
    echo "導入確認に使える実ディレクトリがありません: $unit" >&2; return 1
  fi
  for file in check.sh repo-root.sh dist-common.sh; do
    if [[ ! -f $root/$unit/$file || ! -r $root/$unit/$file || -L $root/$unit/$file ]] ||
      ! dist_is_tracked "$unit/$file" ||
      ! grep -Fqx -- "skills/skills-preflight/scripts/$file" "$root/dist/$id/files.txt"; then
      echo "導入確認のファイルを確認してください: $unit/$file" >&2; return 1
    fi
  done
  printf '%s/%s/check.sh' "$root" "$unit"
}
