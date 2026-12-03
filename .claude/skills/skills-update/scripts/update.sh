#!/usr/bin/env bash
# Claude Code の入口から、従来どおり両環境を更新する。
set -euo pipefail

repo_root=$(cd -P "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)
exec bash "$repo_root/scripts/update-skills.sh" --all
