#!/usr/bin/env bash
# Claude Code のスキルから共用の状態確認を呼ぶ。
set -euo pipefail

script_dir=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
exec bash "$script_dir/git-pr-state.sh" "$@"
