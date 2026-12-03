#!/usr/bin/env bash
# Codex のスキルから共用の事前確認を呼ぶ。
set -euo pipefail

repo_root=$(cd -P "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)
exec bash "$repo_root/scripts/check-codex-skills.sh" "$@"
