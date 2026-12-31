#!/usr/bin/env bash
# Nightly TUIT sync: newest two listing pages, seed what the collection holds.
# Partial overlays are the default; pass --no-allow-partial-overlay to refuse.
# Once a week the whole listing is read to date the recordings TUIT has removed.
cd "$(dirname "$0")/.." || exit 1
.venv/bin/python3 tools/tuit_sync.py --pages 2 --fetch-torrents --seed --overlay "$@"
rc=$?
[ $# -gt 0 ] && exit $rc
.venv/bin/python3 tools/tuit_sync.py --check-removed --every-days 6.5 || rc=1
exit $rc
