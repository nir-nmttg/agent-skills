#!/usr/bin/env bash
# 外部レビュー担当を起動する互換入口。fable / opus は Claude Code の Agent ツールから起動する。
set -euo pipefail
here=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
exec bash "$here/run-review-provider.sh" architecture-alignment-review "$@"
