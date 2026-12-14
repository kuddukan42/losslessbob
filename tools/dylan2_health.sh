#!/usr/bin/env bash
# TODO-264: DYLAN2 disk health + the two BUG-120 corrupt files. Read-only throughout:
# SMART report, a no-write filesystem check, md5 + flac -t of the two files.
# Run as root (smartctl / fsck need it). Output is tee'd to a log; paste it back.
#
#   sudo tools/dylan2_health.sh [--full] [mountpoint]        # default /mnt/DYLAN2
#
# --full also unmounts the drive for the filesystem check, then mounts it again.
# Quit qBittorrent and the LosslessBob app first. Nothing on the drive is changed.
set -u
FULL=0
if [ "${1:-}" = "--full" ]; then FULL=1; shift; fi
cd "$(dirname "$(readlink -f "$0")")/.." || exit 1      # log goes to the repo's data/logs
MNT="${1:-/mnt/DYLAN2}"
BIND="/srv/exports/$(basename "$MNT")"
LOG="data/logs/dylan2_health_$(date +%Y%m%d_%H%M).log"
mkdir -p data/logs
exec > >(tee "$LOG") 2>&1

echo "== dylan2_health $(date -Is) mount=$MNT"
DEV=$(findmnt -no SOURCE "$MNT" 2>/dev/null || true)
[ -z "$DEV" ] && DEV=$(blkid -L DYLAN2 2>/dev/null || true)
if [ -z "$DEV" ]; then echo "DYLAN2 not mounted and no DYLAN2 label found"; exit 1; fi
FSTYPE=$(lsblk -no FSTYPE "$DEV" | head -1)
DISK=/dev/$(lsblk -no PKNAME "$DEV" | head -1)
echo "partition=$DEV fstype=$FSTYPE disk=$DISK"
lsblk -o NAME,SIZE,MODEL,SERIAL "$DISK"

echo; echo "== SMART (smartctl -x)"
if command -v smartctl >/dev/null; then
  SMART_OK=0
  for T in auto sat sat,12 sat,16 usbjmicron scsi; do     # USB bridges differ in what they pass on
    OUT=$(smartctl -x -d "$T" "$DISK" 2>&1)
    if grep -qE "overall-health|SMART Health Status" <<<"$OUT"; then
      echo "(read with -d $T)"; echo "$OUT"; SMART_OK=1; break
    fi
    echo "-d $T: $(grep -iE "fail|unsupported|error|unable|unavailable" <<<"$OUT" | head -1)"
  done
  [ "$SMART_OK" = 1 ] || echo "SMART NOT AVAILABLE through this USB connection"
else echo "smartctl missing: apt install smartmontools"; fi

echo; echo "== kernel messages for this disk, last 30 days"
NAME=$(basename "$DISK")
journalctl -k --since "30 days ago" --no-pager 2>/dev/null \
  | grep -E "\b${NAME}[0-9]?\b" \
  | grep -iE "error|reset|fail|abort|timeout|offline|sector" | tail -40 || true
echo "(end; nothing above means no errors logged)"

echo; echo "== filesystem check (no writes)"
UNMOUNTED=0
remount() {
  [ "$UNMOUNTED" = 1 ] || return 0
  findmnt "$MNT" >/dev/null || mount "$MNT"
  if grep -qE "^[^#]*[[:space:]]$BIND[[:space:]]" /etc/fstab; then
    findmnt "$BIND" >/dev/null || mount "$BIND"
  fi
  findmnt "$MNT" >/dev/null && { echo "$MNT is mounted again"; UNMOUNTED=0; } \
    || echo "COULD NOT MOUNT $MNT AGAIN: run  sudo mount $MNT"
}
trap remount EXIT
trap 'exit 130' INT TERM
if findmnt "$MNT" >/dev/null; then
  if [ "$FULL" = 0 ]; then
    echo "SKIPPED: $MNT is mounted. Run with --full to unmount it for this check."
    FSTYPE=skipped
  elif pgrep -x "qbittorrent|qbittorrent-nox" >/dev/null; then
    echo "SKIPPED: qBittorrent is running. Quit it and run this again."
    FSTYPE=skipped
  else
    UNMOUNTED=1
    exportfs -f 2>/dev/null
    if findmnt "$BIND" >/dev/null; then umount "$BIND"; fi
    if umount "$MNT"; then echo "$MNT unmounted for the check"
    else
      echo "SKIPPED: $MNT is in use by:"; fuser -vm "$MNT" 2>&1 | head -20
      FSTYPE=skipped
    fi
  fi
fi
case "$FSTYPE" in
  skipped) ;;
  ntfs|ntfs3)
    ntfsfix --no-action "$DEV"
    echo; echo "-- cluster map: every file's clusters against the free-space map"
    # --info opens the volume read-only; it reports lost and doubly used clusters.
    ntfsresize --info --no-action --force --no-progress-bar "$DEV" ;;
  ext2|ext3|ext4)
    if findmnt -no SOURCE "$DEV" >/dev/null; then
      echo "mounted: e2fsck -n on a mounted fs gives false positives; umount $MNT and re-run for a clean read"
    fi
    e2fsck -fn "$DEV" ;;
  xfs) xfs_repair -n "$DEV" ;;
  btrfs) btrfs check --readonly "$DEV" ;;
  *) echo "no read-only checker wired for '$FSTYPE'" ;;
esac

remount

check_file() {  # path expected_md5
  local f="$1" want="$2"
  echo; echo "-- $f"
  if [ ! -f "$f" ]; then echo "MISSING"; return; fi
  local got; got=$(md5sum "$f" | cut -d' ' -f1)
  echo "md5 got=$got want=${want:-?} $([ "$got" = "$want" ] && echo MATCH || echo DIFF)"
  head -c 420000 "$f" | md5sum | sed 's/^/first-420KB md5 /'
  command -v flac >/dev/null && flac -t -s "$f" && echo "flac -t OK"
}

echo; echo "== the two BUG-120 files"
check_file "$MNT/Concerts/1978/1978-06-20 London, England (LB-06548)/09 Don't Think Twice.flac" \
  21116b8f97590bb15f8da8dbdcbbca23
CE=$(find "$MNT" -maxdepth 4 -type d -name '*Cutting Edge*12181*' 2>/dev/null | head -1)
if [ -n "$CE" ]; then
  F=$(find "$CE" -name 'd18 2 - *More and More*.flac' | head -1)
  MD5F=$(find "$CE" -name 'bd65-Cutting-Edge.md5' | head -1)
  WANT=""
  [ -n "$MD5F" ] && [ -n "$F" ] && WANT=$(grep -F "$(basename "$F")" "$MD5F" | head -1 | cut -c1-32)
  check_file "${F:-$CE/<d18 2 not found>}" "$WANT"
else
  echo "Cutting Edge LB 12181 folder not found under $MNT (maxdepth 4)"
fi
echo; echo "== done -> $LOG"
