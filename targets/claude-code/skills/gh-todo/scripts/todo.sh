#!/usr/bin/env bash
# Claude Code のスキルから共用の一覧取得を呼ぶ。
set -euo pipefail

script_dir=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
exec bash "$script_dir/github-todo.sh" "$@"
