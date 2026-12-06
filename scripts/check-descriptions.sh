#!/usr/bin/env bash
# スキルとサブエージェントの description の文字数を数え、上限を超えたものがないかを確かめる。
# Claude Code / Codex / Antigravity 別に、自動選択される description の文字数も出す。
#
# 使い方: scripts/check-descriptions.sh [--strict]
#   - 1 行に「種類（auto / manual / agent） 文字数/上限 名前」を出力する
#   - 上限: 自動で使う・確認されるスキルは 200 文字、明示的に呼び出すスキルとサブエージェント（Claude・Codex・Antigravity）は 120 文字
#   - サブエージェント（dist/claude-code/agents/*.md・dist/codex/agents/*.toml・dist/antigravity/agents/*.md）は、name とファイル名の一致と、model（Claude・Codex はフルのモデル ID、再レビュー専用の followup-reviewer のみ親継承を許可。Antigravity はモデルティア）も確かめる
#   - Codex の agents/openai.yaml に short_description・default_prompt がないか、display_name があれば指摘する
#   - 構造エラー（name・model 不正、openai.yaml 必須欠落等）があれば終了コード 1。文字数超過は既定で警告表示（--strict 指定時のみ終了コード 1）
set -euo pipefail

strict=0
if (( $# == 1 )) && [[ $1 == --strict ]]; then
  strict=1
elif (( $# > 0 )); then
  echo "使い方: scripts/check-descriptions.sh [--strict]" >&2
  exit 2
fi

auto_limit=200
manual_limit=120

# 日本語を 1 文字ずつ数えられるロケールを選ぶ
for loc in C.UTF-8 en_US.UTF-8; do
  if [[ $(LC_ALL=$loc bash -c 's=あ; echo ${#s}' 2>/dev/null) == 1 ]]; then
    export LC_ALL=$loc
    break
  fi
done

repo_root=$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
py311=""
for cand in "${AGENT_SKILLS_PYTHON:-}" "$(command -v python3 2>/dev/null || true)" /opt/homebrew/bin/python3 /opt/homebrew/bin/python3.14 /opt/homebrew/bin/python3.13 /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3.11 /usr/local/bin/python3 /usr/local/bin/python3.14 /usr/local/bin/python3.13 /usr/local/bin/python3.12 /usr/local/bin/python3.11; do
  [[ -n $cand && -x $cand ]] || continue
  if "$cand" -B -c 'import tomllib' >/dev/null 2>&1; then
    py311=$cand
    break
  fi
done
[[ -n $py311 ]] || py311=python3

over=0
warn=0
claude_context=0
codex_context=0
antigravity_context=0
for f in "$repo_root"/dist/claude-code/skills/*/SKILL.md "$repo_root"/dist/codex/skills/*/SKILL.md "$repo_root"/dist/antigravity/skills/*/SKILL.md; do
  [[ -f "$f" ]] || continue
  name=$(basename "$(dirname "$f")")
  case "$f" in
    "$repo_root"/dist/codex/*) name="codex/$name"; target=codex ;;
    "$repo_root"/dist/antigravity/*) name="antigravity/$name"; target=antigravity ;;
    *) name="claude/$name"; target=claude ;;
  esac
  frontmatter=$(awk '/^---$/ { n++; next } n == 1' "$f")
  desc=$(sed -n 's/^description:[[:space:]]*//p' <<<"$frontmatter")
  if [[ $desc == \"* ]]; then
    desc=$(python3 -c 'import json,sys; print(json.load(sys.stdin))' <<<"$desc")
  fi
  ui_config="$(dirname "$f")/agents/openai.yaml"
  if grep -q '^disable-model-invocation:[[:space:]]*true' <<<"$frontmatter" || {
    [[ "$name" == codex/* && -f "$ui_config" ]] &&
      grep -Eq '^[[:space:]]*allow_implicit_invocation:[[:space:]]*false([[:space:]]*(#.*)?)$' "$ui_config"
  }; then
    kind=manual limit=$manual_limit
  else
    kind=auto limit=$auto_limit
    case $target in
      codex) codex_context=$((codex_context + ${#desc})) ;;
      antigravity) antigravity_context=$((antigravity_context + ${#desc})) ;;
      claude) claude_context=$((claude_context + ${#desc})) ;;
    esac
  fi
  mark=""
  if (( ${#desc} > limit )); then
    mark="  ← 上限超え（警告）"
    warn=1
  fi
  # Codex の openai.yaml は short_description・default_prompt を必須とし、display_name を禁止する
  if [[ $target == codex ]]; then
    for key in short_description default_prompt; do
      if [[ ! -f "$ui_config" ]] || ! grep -Eq "^[[:space:]]+${key}:[[:space:]]*[^[:space:]]" "$ui_config"; then
        mark+="  ← openai.yaml に ${key} がない"
        over=1
      fi
    done
    if [[ -f "$ui_config" ]] && grep -Eq '^[[:space:]]+display_name:' "$ui_config"; then
      mark+="  ← openai.yaml に display_name がある"
      over=1
    fi
  fi
  printf '%-6s %3d/%d  %s%s\n' "$kind" "${#desc}" "$limit" "$name" "$mark"
done

# サブエージェントの description はツールの一覧として毎回読み込まれる。スキルから呼ぶ専用なので短くする
agent_context=0
for f in "$repo_root"/dist/claude-code/agents/*.md; do
  [[ -f "$f" ]] || continue
  file_name=$(basename "$f" .md)
  frontmatter=$(awk '/^---$/ { n++; next } n == 1' "$f")
  desc=$(sed -n 's/^description:[[:space:]]*//p' <<<"$frontmatter")
  agent_name=$(sed -n 's/^name:[[:space:]]*//p' <<<"$frontmatter")
  model=$(sed -n 's/^model:[[:space:]]*//p' <<<"$frontmatter")
  agent_context=$((agent_context + ${#desc}))
  mark=""
  if (( ${#desc} > manual_limit )); then
    mark+="  ← 上限超え（警告）"
    warn=1
  fi
  if [[ "$agent_name" != "$file_name" ]]; then
    mark+="  ← name（${agent_name:-なし}）がファイル名と違う"
    over=1
  fi
  if [[ "$file_name" == "followup-reviewer" ]]; then
    if [[ "$model" != "inherit" ]]; then
      mark+="  ← followup-reviewer の model は inherit にしてください（${model:-なし}）"
      over=1
    fi
  elif [[ ! "$model" =~ ^claude-[a-z0-9-]+$ ]]; then
    mark+="  ← model がフルのモデル ID ではない（${model:-なし}）"
    over=1
  fi
  printf '%-6s %3d/%d  %s%s\n' agent "${#desc}" "$manual_limit" "claude-agent/$file_name" "$mark"
done
codex_agent_context=0
for f in "$repo_root"/dist/codex/agents/*.toml; do
  [[ -f "$f" ]] || continue
  file_name=$(basename "$f" .toml)
  {
    IFS= read -r agent_name
    IFS= read -r model
    IFS= read -r desc
  } < <("$py311" -c '
import sys, tomllib
with open(sys.argv[1], "rb") as stream:
    data = tomllib.load(stream)
for k in ("name", "model", "description"):
    print(str(data.get(k, "")).replace("\r", " ").replace("\n", " "))
' "$f")
  codex_agent_context=$((codex_agent_context + ${#desc}))
  mark=""
  if (( ${#desc} > manual_limit )); then
    mark+="  ← 上限超え（警告）"
    warn=1
  fi
  if [[ "$agent_name" != "$file_name" ]]; then
    mark+="  ← name（${agent_name:-なし}）がファイル名と違う"
    over=1
  fi
  if [[ "$file_name" == "followup-reviewer" ]]; then
    if [[ -n "$model" ]]; then
      mark+="  ← followup-reviewer の model は未設定（親継承）にしてください（${model}）"
      over=1
    fi
  elif [[ ! "$model" =~ ^gpt-[a-z0-9.-]+$ ]]; then
    mark+="  ← model がフルのモデル ID ではない（${model:-なし}）"
    over=1
  fi
  printf '%-6s %3d/%d  %s%s\n' agent "${#desc}" "$manual_limit" "codex-agent/$file_name" "$mark"
done
antigravity_agent_context=0
for f in "$repo_root"/dist/antigravity/agents/*.md; do
  [[ -f "$f" ]] || continue
  file_name=$(basename "$f" .md)
  frontmatter=$(awk '/^---$/ { n++; next } n == 1' "$f")
  desc=$(sed -n 's/^description:[[:space:]]*//p' <<<"$frontmatter")
  agent_name=$(sed -n 's/^name:[[:space:]]*//p' <<<"$frontmatter")
  model=$(sed -n 's/^model:[[:space:]]*//p' <<<"$frontmatter")
  subagent_flag=$(sed -n 's/^subagent:[[:space:]]*//p' <<<"$frontmatter")
  main_agent_flag=$(sed -n 's/^mainAgent:[[:space:]]*//p' <<<"$frontmatter")
  antigravity_agent_context=$((antigravity_agent_context + ${#desc}))
  mark=""
  if (( ${#desc} > manual_limit )); then
    mark+="  ← 上限超え（警告）"
    warn=1
  fi
  if [[ "$agent_name" != "$file_name" ]]; then
    mark+="  ← name（${agent_name:-なし}）がファイル名と違う"
    over=1
  fi
  if [[ ! "$model" =~ ^(inherit|flash_lite|flash|pro)$ ]]; then
    mark+="  ← model が Antigravity のモデルティアではない（${model:-なし}）"
    over=1
  fi
  if [[ "$subagent_flag" != "true" ]]; then
    mark+="  ← subagent が true ではない（${subagent_flag:-なし}）"
    over=1
  fi
  if [[ "$main_agent_flag" != "false" ]]; then
    mark+="  ← mainAgent が false ではない（${main_agent_flag:-なし}）"
    over=1
  fi
  printf '%-6s %3d/%d  %s%s\n' agent "${#desc}" "$manual_limit" "antigravity-agent/$file_name" "$mark"
done
echo "自動選択用 description の合計: Claude ${claude_context} 文字 / Codex ${codex_context} 文字 / Antigravity ${antigravity_context} 文字 / Claude のサブエージェント ${agent_context} 文字 / Codex のサブエージェント ${codex_agent_context} 文字 / Antigravity のサブエージェント ${antigravity_agent_context} 文字"

if (( strict && warn )); then
  over=1
fi
exit "$over"
