#!/usr/bin/env bash
set -euo pipefail

script_dir=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
if [[ "${1:-}" == new-run ]]; then
  shift
  exec bash "$script_dir/new-rename-files-run.sh" "$@"
fi
exec python3 "$script_dir/rename-files-by-content.py" "$@"
