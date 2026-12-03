#!/usr/bin/env bash
# Claude Code のスキルから共用の状態確認を呼ぶ。
set -euo pipefail

repo_root=$(cd -P "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)
exec bash "$repo_root/scripts/git-pr-state.sh" "$@"
