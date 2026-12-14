#!/usr/bin/env bash
# Open the LB move menu in the tmux session "lbmove", or go back to it (TODO-378).
#
#   tools/lbmove.sh            the menu
#   tools/lbmove.sh --status   print the status and end
#   tools/lbmove.sh --lb 12171 start with a trial on one LB (new session only)
#
# Works from any folder and through a symlink.
set -euo pipefail

repo="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
python="$repo/.venv/bin/python3"

if [[ ! -x "$python" ]]; then
    echo "Not found: $python" >&2
    exit 1
fi
cd "$repo"
exec "$python" tools/lb_migrate_menu.py --tmux "$@"
