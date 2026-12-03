#!/usr/bin/env bash
# 共有の checkout と Claude Code 用リンクを更新し、導入状態を確認する。
set -euo pipefail

repo_root=$(cd -P "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)
exec bash "$repo_root/scripts/update-skills.sh" --claude
