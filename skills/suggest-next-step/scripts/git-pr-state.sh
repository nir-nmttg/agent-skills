#!/usr/bin/env bash
# 現在の作業場所の Git と PR の状態を読み取る。
set -uo pipefail
export GIT_OPTIONAL_LOCKS=0

printf -- '- フォルダ: `%s`\n' "$PWD"

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "- git 作業ツリーではない"
  exit 0
fi

branch=$(git branch --show-current 2>/dev/null)
printf -- '- ブランチ: `%s`\n' "${branch:-（detached HEAD）}"

base=$(git symbolic-ref --quiet --short refs/remotes/origin/HEAD 2>/dev/null)
if [[ -z "$base" ]]; then
  for candidate in origin/main origin/master main master; do
    if git rev-parse --verify --quiet "$candidate" >/dev/null; then
      base=$candidate
      break
    fi
  done
fi
if [[ -n "$base" && "$branch" != "${base#origin/}" ]]; then
  ahead=$(git rev-list --count "$base..HEAD" 2>/dev/null || echo "?")
  behind=$(git rev-list --count "HEAD..$base" 2>/dev/null || echo "?")
  printf -- '- `%s` との差: %s コミット先行 / %s コミット遅れ\n' "$base" "$ahead" "$behind"
fi

if upstream=$(git rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null); then
  ahead=$(git rev-list --count "$upstream..HEAD" 2>/dev/null || echo "?")
  printf -- '- 手元の追跡参照 `%s` より %s コミット先行\n' "$upstream" "$ahead"
elif [[ -n "$branch" ]]; then
  echo "- 追跡先: 未設定"
fi

if ! changes=$(git status --porcelain 2>/dev/null); then
  echo "- 未コミットの変更: 未確認"
elif [[ -z "$changes" ]]; then
  echo "- 未コミットの変更: なし"
else
  count=$(printf '%s\n' "$changes" | wc -l | tr -d ' ')
  echo "- 未コミットの変更: $count ファイル"
  echo '```'
  printf '%s\n' "$changes" | head -n 20
  [[ "$count" -le 20 ]] || echo "...（ほか $((count - 20)) ファイル）"
  echo '```'
fi

echo "- 最近のコミット:"
echo '```'
git log -n 5 --format='%h %ad %s' --date=format:'%m/%d %H:%M' 2>/dev/null
echo '```'

if [[ -z "$branch" ]]; then
  echo "- PR: 未確認（ブランチなし）"
elif ! command -v gh >/dev/null 2>&1; then
  echo "- PR: 未確認（gh が未導入または未ログイン）"
elif pr=$(LC_ALL=C gh pr view --json number,title,url,state,isDraft,headRefOid,reviewDecision,mergeable,statusCheckRollup --jq '
  def ci: [.statusCheckRollup[]? | [.conclusion, .state, .status] | map(select(. != null and . != "")) | first] as $s
    | if ($s | length) == 0 then "チェック未登録"
      elif any($s[]; . == "FAILURE" or . == "ERROR" or . == "TIMED_OUT" or . == "CANCELLED" or . == "STARTUP_FAILURE" or . == "ACTION_REQUIRED") then "失敗あり"
      elif any($s[]; . == "IN_PROGRESS" or . == "QUEUED" or . == "PENDING" or . == "EXPECTED" or . == "WAITING" or . == "REQUESTED") then "実行中"
      elif all($s[]; . == "SUCCESS" or . == "NEUTRAL" or . == "SKIPPED") then "成功"
      else "不明" end;
  "- PR: [#\(.number) \(.title)](\(.url))（\(.state)\(if .isDraft then "・draft" else "" end)、SHA: \(.headRefOid)、レビュー: \(if (.reviewDecision // "") == "" then "判定なし" else .reviewDecision end)、CI: \(ci)、マージ可否: \(.mergeable)）"
' 2>&1); then
  printf '%s\n' "${pr:-- PR: 未確認（取得結果が空）}"
elif [[ "$pr" == *"no pull requests found for branch"* ]]; then
  echo "- PR: なし"
elif ! gh auth status >/dev/null 2>&1; then
  echo "- PR: 未確認（gh が未導入または未ログイン）"
else
  echo "- PR: 未確認（GitHub から取得できませんでした）"
fi
