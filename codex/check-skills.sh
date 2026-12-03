#!/usr/bin/env bash
# Codex スキルの基本環境を Markdown で表示する。環境やリンクは変更しない。
# 個別の前提・設定内容は SKILL.md の手順で確認する。不足があっても終了コードは 0。
set -euo pipefail

if (( $# > 0 )); then
  echo '使い方: bash codex/check-skills.sh' >&2
  exit 2
fi

repo_root=$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
skills_dir="$repo_root/codex/skills"
link_dir="$HOME/.agents/skills"

# git で追跡しているファイルの一覧。link-skills.sh は追跡していないスキルを新しくリンクしない。
# git で判定できないときは、すべて追跡しているとみなす（set -e で止まらないよう、if の中で判定する）
check_tracked=false tracked_files="" untracked_found=false
if [[ -e $repo_root/.git ]] && command -v git >/dev/null 2>&1 && tracked_files=$(git -C "$repo_root" ls-files -- codex/skills 2>/dev/null); then
  check_tracked=true
fi

# パスに表の区切りや改行があっても Markdown を崩さない。
cell() {
  local value=$1
  value=${value//|/\&#124;}
  value=${value//$'\n'/ }
  value=${value//$'\r'/ }
  printf '%s' "$value"
}

printf '**Codex スキルの基本確認**\n\n'
printf '対象: %s\n\n' "$(cell "$skills_dir")"
printf '| 状態 | コマンド | 確認結果・用途 |\n'
printf '| --- | --- | --- |\n'
printf '| ✅ | `bash` | 実行中: %s（基本チェック用） |\n' "$BASH_VERSION"
if location=$(command -v git); then
  printf '| ✅ | `git` | %s |\n' "$(cell "$location")"
else
  printf '| ⚠️ | `git` | 見つかりません。履歴・差分の確認に使います |\n'
fi

printf '\n| スキル | 定義 | UI・呼び出し設定 | ユーザー用リンク |\n'
printf '| --- | --- | --- | --- |\n'
count=0
for skill in "$skills_dir"/*/; do
  [[ -d $skill ]] || continue
  skill=${skill%/}
  name=${skill##*/}
  # 改名前の実装委任を再開するための補助リンクは、スキルの一覧に載せない。
  if [[ $name == luna-implementation && ! -e $skill/SKILL.md && ! -L $skill/SKILL.md ]]; then
    continue
  fi
  count=$((count + 1))
  definition='❌ SKILL.md がないか読み取れません'
  [[ ! -f $skill/SKILL.md || ! -r $skill/SKILL.md ]] || definition='✅ SKILL.md を参照可能'
  config='❌ openai.yaml がありません'
  if [[ -e $skill/agents/openai.yaml || -L $skill/agents/openai.yaml ]]; then
    config='❌ openai.yaml を読み取れません'
    [[ ! -f $skill/agents/openai.yaml || ! -r $skill/agents/openai.yaml ]] || config='参照可能（内容は別途確認）'
  fi
  dest="$link_dir/$name"
  if [[ -L $dest && $dest -ef $skill ]]; then
    link='✅ このスキルにリンク済み'
  elif [[ -L $dest && ! -e $dest ]]; then
    link='⚠️ リンク切れ'
  elif [[ -L $dest ]]; then
    link='⚠️ 別の場所へのリンクあり'
  elif [[ -e $dest ]]; then
    link='⚠️ 同名のファイル・ディレクトリあり'
  else
    link='⚠️ 未リンク'
  fi
  if $check_tracked && ! grep -qxF -- "codex/skills/$name/SKILL.md" <<<"$tracked_files"; then
    untracked_found=true
    definition="${definition}（⚠️ git で追跡していません）"
    link="${link}（追跡していないので link-skills.sh は新しくリンクしない）"
  fi
  printf '| %s | %s | %s | %s |\n' "$(cell "$name")" "$definition" "$config" "$link"
done
if (( count == 0 )); then
  printf '| — | ❌ Codex スキルが見つかりません | — | — |\n'
fi
printf '\n定義・設定の内容、スキル固有の依存関係、対象プロジェクトの検証環境は別途確認が必要です。\n'
printf 'リンクを反映する場合: `%s/scripts/link-skills.sh --codex`（worktree ではメインの checkout から実行）\n' "$(cell "$repo_root")"
if $untracked_found; then
  printf '新規リンクは追跡済みの定義が対象です。git status で対象を確認し、意図した定義を追跡した後に scripts/link-skills.sh --codex で反映できます。\n'
fi
exit 0
