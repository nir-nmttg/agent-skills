#!/usr/bin/env bash
# 設計レビューの実行フォルダを作り、要件と設計書を書き込むパスを出力する。
#
# 使い方: new-run.sh [--only <reviewer>] [--followup <前回の実行フォルダ>] <slug>
#   --followup  確認のレビュー（再レビュー）にする。前回の要件と設計書を写し、前回のフォルダを previous.txt に、今回のフォルダを前回の followup.txt に残す
#   --only      この実行だけ担当を一人にする（設定ファイルは変えない）
#   slug        設計の短い名前（英数字・ハイフン）。フォルダ名に使う
#
# 保存先は ${PLAN_CROSS_REVIEW_DIR}（既定: このリポジトリ直下の artifacts/plan-review/claude）/<日時>-<slug>.<乱数>/。
set -euo pipefail

usage() { sed -n '4,6p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 1; }

prev="" only="" slug="" team=()
while (($#)); do
  case $1 in
    --followup) prev=${2:-}; [[ -n $prev ]] || usage; shift 2 ;;
    --team) [[ -n ${2:-} ]] || usage; team+=(--team "$2"); shift 2 ;;
    --only) [[ -z $only ]] || usage; only=${2:-}; [[ -n $only ]] || usage; shift 2 ;;
    -*) usage ;;
    *) [[ -z $slug ]] || usage; slug=$1; shift ;;
  esac
done
[[ $slug =~ ^[A-Za-z0-9][A-Za-z0-9_-]{0,59}$ ]] || usage

if [[ -n $prev ]]; then
  [[ -d $prev ]] || { echo "エラー: 前回の実行フォルダ $prev がありません" >&2; exit 1; }
  prev=$(cd -P "$prev" && pwd)
  for f in requirements.md design.md; do
    [[ -s $prev/$f ]] || { echo "エラー: 前回の $prev/$f がありません" >&2; exit 1; }
  done
  # 同じ回からの 2 つ目の確認のレビューは作らない
  [[ ! -s $prev/followup.txt ]] || { echo "エラー: この回の確認のレビューは作成済みです: $(cat "$prev/followup.txt")。まだレビューしていなければそのフォルダで続け、レビュー済みなら、そのフォルダを --followup に指定してください" >&2; exit 1; }
  # 再レビューは 3 回まで。previous.txt をたどって、前回までの確認のレビューの数を数える
  done_count=0 p=$prev
  while [[ -e $p/previous.txt ]]; do
    done_count=$((done_count + 1))
    ((done_count < 3)) || { echo "エラー: 再レビューは 3 回までです（前回が 3 回目の確認のレビューです）。残る指摘はユーザーに伝えてください" >&2; exit 1; }
    p=$(cat "$p/previous.txt")
  done
fi

# ~/.claude/skills のシンボリックリンク経由で呼ばれても、リンク先のリポジトリに保存する
here=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
source "$here/repo-root.sh" || exit 1
root=${PLAN_CROSS_REVIEW_DIR:-$repo_root/artifacts/plan-review/claude}
mkdir -p "$root"
# 同時に動かしても別のフォルダになるよう、原子的に作る
dir=$(mktemp -d "$root/$(date +%Y%m%d-%H%M%S)-$slug.XXXXXX")
freeze=(python3 -I -S -B "$here/review_team.py" freeze plan-review "$dir")
[[ -z $only ]] || freeze+=(--only "$only")
((${#team[@]})) && freeze+=("${team[@]}")
[[ -z $prev ]] || freeze+=(--from "$prev/reviewers.json")
"${freeze[@]}"

echo "実行フォルダ: $dir"
if [[ -n $prev ]]; then
  cp "$prev/requirements.md" "$prev/design.md" "$dir/"
  echo "$prev" >"$dir/previous.txt"
  echo "$dir" >"$prev/followup.txt"
  echo "再レビュー: --followup でつないだ $((done_count + 1)) 回目（ゼロからの回は含まない。合わせて 3 回まで）"
  echo "要件（前回から写した）: $dir/requirements.md"
  echo "設計書（前回から写した。Read してから、直した節を Edit する）: $dir/design.md"
  echo "修正の一覧: $dir/fixes.md"
else
  echo "要件: $dir/requirements.md"
  echo "設計書: $dir/design.md"
fi
