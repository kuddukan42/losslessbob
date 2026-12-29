#!/bin/bash
# Run the backend suite the way GitHub does: none of the audio tools this machine
# has, a clean environment, few cores. Catches tests that only pass here.
# Usage: tools/ci_local.sh [parts]   (default 6, run side by side; about 2 minutes)
set -u
cd "$(dirname "$0")/.." || exit 1
root=$PWD; parts=${1:-6}
work=$(mktemp -d "$root/.debug/ci_local.XXXXXX") || exit 1
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/bin" "$work/home"
for f in /usr/bin/*; do
  case ${f##*/} in
    ffmpeg|ffprobe|ffplay|flac|metaflac|shntool|shorten|sox*|qbittorrent*|mediainfo|rclone) ;;
    *) ln -s "$f" "$work/bin/" 2>/dev/null ;;
  esac
done
mapfile -t tests < <(ls tests/test_*.py)
pids=()
for ((s = 0; s < parts; s++)); do
  files=()
  for i in "${!tests[@]}"; do ((i % parts == s)) && files+=("${tests[$i]}"); done
  env -i HOME="$work/home" PATH="$work/bin" LANG=C.UTF-8 \
    "$root/.venv/bin/python3" -m pytest -q -p no:cacheprovider --basetemp="$work/t$s" \
    "${files[@]}" > "$work/$s.out" 2>&1 &
  pids+=($!)
done
rc=0
for p in "${pids[@]}"; do wait "$p" || rc=1; done
grep -hE '^(FAILED|ERROR)|(passed|failed).* in ' "$work"/*.out
exit $rc
