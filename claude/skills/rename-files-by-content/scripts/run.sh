#!/usr/bin/env bash
set -euo pipefail

repo_root=$(cd -P "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)
if [[ "${1:-}" == new-run ]]; then
  shift
  exec bash "$repo_root/scripts/new-rename-files-run.sh" "$@"
fi
exec python3 "$repo_root/scripts/rename-files-by-content.py" "$@"
