#!/usr/bin/env bash
# Codex の配布物とユーザー用リンクを確認し、結果を Markdown にまとめる。
set -euo pipefail
if (( $# )); then printf '使い方: bash %q\n' "${BASH_SOURCE[0]}" >&2; exit 2; fi
script_dir=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
source "$script_dir/repo-root.sh"
source "$script_dir/dist-common.sh"
dist_init_git "$repo_root"
python_bin=${AGENT_SKILLS_PYTHON:-python3}

printf '**Codex 配布スキルの基本確認**\n\n'
if ! dist_find_target_id "$repo_root/dist/targets.tsv" codex; then
  echo 'Codex の登録情報がありません。'
  exit 0
fi
if ! entries=$(dist_package_ready "$repo_root" "$DIST_ID"); then
  echo '配布物が不足しています。上記の診断を確認してください。'
  exit 0
fi
skills_link=$(dist_destination "$DIST_SKILLS_ENV" "$DIST_SKILLS_DEFAULT" "$DIST_SKILLS_SUBDIR")
agents_link=$(dist_destination "$DIST_AGENTS_ENV" "$DIST_AGENTS_DEFAULT" "$DIST_AGENTS_SUBDIR")
rules_link=
if [[ ${DIST_RULES_MODE:-} != - ]]; then
  rules_link=$(dist_destination "$DIST_RULES_ENV" "$DIST_RULES_DEFAULT" "$DIST_RULES_SUBDIR")
fi
has_python39=false
if command -v "$python_bin" >/dev/null 2>&1 && "$python_bin" -I -S -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
  has_python39=true
fi
printf '対象: `dist/%s/skills`\n\n' "$DIST_ID"
printf '| コマンド | 確認結果 |\n| --- | --- |\n| Bash | %s |\n' "$BASH_VERSION"
git_path=$(command -v git || true)
if [[ -z $git_path ]]; then
  git_status='未導入'
elif dist_is_apple_xcrun_git "$git_path"; then
  git_status="⚠️ ${git_path}（Apple xcrun シム。サンドボックス内で \`xcrun_db\` エラーが出やすいため、\`brew install git\` で Homebrew 版を導入し \`PATH\` で \`/usr/bin\` より前に配置することを推奨）"
else
  git_status=$git_path
fi
printf '| Git | %s |\n\n' "$git_status"
printf '| 種類 | 名前 | 配布定義 | ユーザー用リンク |\n| --- | --- | --- | --- |\n'
while IFS=$'\t' read -r id kind name; do
  source="$repo_root/dist/$id/$kind/$name"
  if [[ $kind == skills ]]; then
    dest="$skills_link/$name"; definition='SKILL.md'
    [[ ! -f $source/agents/openai.yaml ]] || definition+='・openai.yaml'
  elif [[ $kind == rules ]]; then
    [[ ${DIST_RULES_MODE:-} != - && -n $rules_link ]] || continue
    if [[ $DIST_RULES_MODE == marker ]]; then
      dest="$rules_link"; definition='AGENTS.md'
      if $has_python39 && [[ -f $script_dir/configure-rules.py && ! -L $script_dir/configure-rules.py ]]; then
        rule_status=$("$python_bin" -I -S -B -- "$script_dir/configure-rules.py" --status "$source" "$dest" 2>/dev/null || echo unreadable)
        case $rule_status in
          linked) link='✅ リンク済み' ;;
          synced) link='✅ マーカー同期済み' ;;
          outdated) link='⚠️ ルール未同期（--rules で更新）' ;;
          invalid) link='⚠️ マーカー不正' ;;
          other-link | not-regular) link='⚠️ 同名の項目を確認' ;;
          missing) link='未リンク' ;;
          *) link='⚠️ 要確認' ;;
        esac
      else
        if [[ -L $dest && $dest -ef $source ]]; then link='✅ リンク済み'
        elif [[ -L $dest || -e $dest ]]; then link='⚠️ 同名の項目を確認'
        else link='未リンク'; fi
      fi
      printf '| %s | %s | %s | %s |\n' "$kind" "$name" "$definition" "$link"
      continue
    else
      dest="$rules_link/$name"; definition='rule'
    fi
  else
    dest="$agents_link/$name"; definition='agent'
  fi
  if [[ -L $dest && $dest -ef $source ]]; then link='✅ リンク済み'
  elif [[ -L $dest || -e $dest ]]; then link='⚠️ 同名の項目を確認'
  else link='未リンク'; fi
  printf '| %s | %s | %s | %s |\n' "$kind" "$name" "$definition" "$link"
done <<< "$entries"
printf '\nリンクを反映する場合はメイン checkout で `scripts/link-skills.sh --%s` を実行してください（既存の通常ファイル `~/.codex/AGENTS.md` を同期する場合は `--rules` を併用し、実行すると他製品の自管理リンクは解除されます）。\n' "$DIST_ALIAS"

if $has_python39; then
  "$python_bin" -I -S -B -- "$script_dir/check-review.py" codex
  if runtime_root=$(dist_runtime_root 2>/dev/null) && bin_dir=$(dist_bin_dir 2>/dev/null); then
    "$python_bin" -I -S -B -- "$script_dir/runtime-install.py" diagnose \
      --product codex --checkout "$repo_root" --runtime-root "$runtime_root" --bin-dir "$bin_dir" --alias "$DIST_ALIAS"
  else
    echo
    echo '### 専用 CLI (`agent-skills`)'
    echo
    echo '- 状態: ⚠️ 要確認（HOME または XDG_DATA_HOME / AGENT_SKILLS_BIN_DIR が未設定のため診断できません）'
  fi
else
  echo 'レビュー担当および専用 CLI の確認には Python 3.9 以降が必要です。'
fi
