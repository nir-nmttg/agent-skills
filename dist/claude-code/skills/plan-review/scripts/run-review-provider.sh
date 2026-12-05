#!/usr/bin/env bash
# Claude Code の外部レビュアーを起動し、共有プロバイダーの結果を保存する。
set -euo pipefail

usage() {
  echo "使い方: run-review-provider.sh <skill> --only <reviewer> [--effort <low|medium|high|xhigh|max|ultra>] <実行フォルダ>" >&2
  exit 2
}

(($# >= 1)) || usage
skill=$1
shift
reviewer="" model="" effort="${CLAUDE_EFFORT:-}" run_dir=""
while (($#)); do
  case $1 in
    --only)
      [[ -z $reviewer && -z $model ]] || usage
      reviewer=${2:-}; [[ -n $reviewer ]] || usage; shift 2 ;;
    --model)
      [[ -z $reviewer && -z $model ]] || usage
      model=${2:-}; [[ -n $model ]] || usage; shift 2 ;;
    --effort) effort=${2-}; shift 2 || usage ;;
    -*) usage ;;
    *) [[ -z $run_dir ]] || usage; run_dir=$1; shift ;;
  esac
done
[[ -n $run_dir ]] || usage
effort=$(printf '%s' "$effort" | tr '[:upper:]' '[:lower:]')
case $effort in
  low | medium | high | xhigh | max | ultra) ;;
  extra) effort=xhigh ;;
  "" | auto) effort=high ;;
  *) echo "エラー: 推論レベル '$effort' には対応していません（low / medium / high / xhigh / max / ultra）" >&2; exit 2 ;;
esac
if [[ -n $model ]]; then
  case $model in
    gpt-6.2-astra) reviewer=astra ;;
    gpt-6.2-sol) reviewer=sol ;;
    *) echo "エラー: 対応する Claude Code の GPT reviewer がありません: $model" >&2; exit 2 ;;
  esac
fi
# 更新前に準備済みのフォルダは当時の実行経路と出力形式で再開する。
if [[ ! -e $run_dir/reviewers.json && -s $run_dir/prompt.md && -s $run_dir/source.txt && -s $run_dir/scope.txt ]]; then
  case ${reviewer:-$skill} in
    astra | plan-review) legacy_model=gpt-6.2-astra ;;
    sol | implementation-review | architecture-alignment-review) legacy_model=gpt-6.2-sol ;;
    *) echo '旧実行の外部担当には当時の GPT 担当を指定してください' >&2; exit 2 ;;
  esac
  here=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
  exec bash "$here/run-codex-review.sh" --model "$legacy_model" --effort "$effort" "$run_dir"
fi
[[ -n $reviewer ]] || { echo "エラー: --only <reviewer> を指定してください" >&2; exit 2; }
case $reviewer in
  fable | opus)
    echo "エラー: $reviewer は Claude Code の Agent ツールから起動してください" >&2
    exit 2 ;;
esac

here=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
team="$here/review_team.py"
provider="$here/review_providers.py"
[[ -f $team && ! -L $team ]] || { echo "エラー: 同梱の review_team.py が見つかりません: $team" >&2; exit 1; }
[[ -f $provider && ! -L $provider ]] || { echo "エラー: 同梱の review_providers.py が見つかりません: $provider" >&2; exit 1; }
run_dir=$(cd -P "$run_dir" && pwd)
python3 -I -S -B "$team" validate "$skill" "$reviewer" "$run_dir"
mkdir -p "$run_dir/$reviewer"
python3 -I -S -B "$provider" run claude-code "$reviewer" "$run_dir/prompt.md" "$run_dir" --effort "$effort" \
  | tee "$run_dir/$reviewer/provider-result.json"
