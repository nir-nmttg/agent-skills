#!/usr/bin/env bash
# 実装レビューの実行フォルダを作り、要件を書き込むパスを出力する。
#
# 使い方: new-run.sh [--only <reviewer> | --team <reviewer> ...] [--followup <前回の実行フォルダ>] <slug>
#   --followup  確認のレビュー（再レビュー）にする。前回の要件を写し、前回のフォルダを previous.txt に、今回のフォルダを前回の followup.txt に残す
#   --only      この実行だけ担当を一人にする（設定ファイルは変えない）
#   --team      この実行の担当を複数指定する。複数人が必要な既存 workflow で使う
#   slug        変更の短い名前（英数字・ハイフン）。フォルダ名に使う
#
# 保存先は ${IMPLEMENTATION_CROSS_REVIEW_DIR}（既定: このリポジトリ直下の artifacts/implementation-review/claude）/<日時>-<slug>.<乱数>/。
set -euo pipefail

usage() { sed -n '4,7p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 1; }

prev="" only="" slug="" team=()
while (($#)); do
  case $1 in
    --followup) prev=${2:-}; [[ -n $prev ]] || usage; shift 2 ;;
    --only) [[ -z $only ]] || usage; only=${2:-}; [[ -n $only ]] || usage; shift 2 ;;
    --team) [[ -n ${2:-} ]] || usage; team+=(--team "$2"); shift 2 ;;
    -*) usage ;;
    *) [[ -z $slug ]] || usage; slug=$1; shift ;;
  esac
done
[[ $slug =~ ^[A-Za-z0-9][A-Za-z0-9_-]{0,59}$ ]] || usage
[[ -z $only || ${#team[@]} -eq 0 ]] || usage

if [[ -n $prev ]]; then
  [[ -d $prev ]] || { echo "エラー: 前回の実行フォルダ $prev がありません" >&2; exit 1; }
  prev=$(cd -P "$prev" && pwd)
  [[ -s $prev/requirements.md ]] || { echo "エラー: 前回の要件 $prev/requirements.md がありません" >&2; exit 1; }
  # 再レビューは 1 回までなので、確認のレビューの続きも、同じ 1 回目からの 2 つ目も作らない
  [[ ! -e $prev/previous.txt ]] || { echo "エラー: 再レビューは 1 回までです（前回は確認のレビューです）。残る指摘はユーザーに伝えてください" >&2; exit 1; }
  [[ ! -s $prev/followup.txt ]] || { echo "エラー: 再レビューは 1 回までです（確認のレビューを作成済み: $(cat "$prev/followup.txt")）。作ったフォルダを使うか、残る指摘をユーザーに伝えてください" >&2; exit 1; }
fi

# ~/.claude/skills のシンボリックリンク経由で呼ばれても、リンク先のリポジトリに保存する
here=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
source "$here/repo-root.sh" || exit 1
root=${IMPLEMENTATION_CROSS_REVIEW_DIR:-$repo_root/artifacts/implementation-review/claude}
mkdir -p "$root"
# 同時に動かしても別のフォルダになるよう、原子的に作る
dir=$(mktemp -d "$root/$(date +%Y%m%d-%H%M%S)-$slug.XXXXXX")
freeze=(python3 -I -S -B "$here/review_team.py" freeze implementation-review "$dir")
[[ -z $only ]] || freeze+=(--only "$only")
((${#team[@]})) && freeze+=("${team[@]}")
[[ -z $prev ]] || freeze+=(--from "$prev/reviewers.json")
"${freeze[@]}"

echo "実行フォルダ: $dir"
if [[ -n $prev ]]; then
  cp "$prev/requirements.md" "$dir/requirements.md"
  echo "$prev" >"$dir/previous.txt"
  echo "$dir" >"$prev/followup.txt"
  echo "要件（前回から写した）: $dir/requirements.md"
  echo "修正の一覧: $dir/fixes.md"
else
  echo "要件: $dir/requirements.md"
fi
