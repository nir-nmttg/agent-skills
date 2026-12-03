#!/usr/bin/env bash
# Claude Code のスキルから共用の一覧取得を呼ぶ。
set -euo pipefail

repo_root=$(cd -P "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)
exec bash "$repo_root/scripts/github-todo.sh" "$@"
