#!/usr/bin/env bash
# 許可ツールに登録された入口から共用ランナーを呼ぶ。
set -euo pipefail
exec bash "$(dirname "${BASH_SOURCE[0]}")/run-codex-review.sh" "$@"
