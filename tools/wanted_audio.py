#!/usr/bin/env python3
"""Keep the wanted-audio list and the 'Local Problems' notes up to date.

Every track on the list is looked for in its LB's collection folder by LB's own
checksum. A track that has arrived leaves the list, and the folder's note is
updated: fewer tracks needed, or FIXED when it was the last one. Only the list
and the notes are written, never audio.

  .venv/bin/python3 tools/wanted_audio.py            # report only
  .venv/bin/python3 tools/wanted_audio.py --apply    # update list, notes and web page
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.checksum_utils import LOCAL_PROBLEMS_DIRNAME, PROBLEM_DIRNAMES  # noqa: E402

LIST = ROOT / "data/exports/media8_audit/wanted_audio.csv"
CACHE = LIST.with_name("wanted_md5_cache.json")
AUDIO = {".flac", ".shn", ".wav", ".ape", ".aif", ".aiff"}
FFP = "ffp:"
logger = logging.getLogger("wanted_audio")


def audio_files(folder: Path) -> list[Path]:
    """Return the non-empty audio files of a collection folder, problem notes left out."""
    out = []
    for base, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in PROBLEM_DIRNAMES]
        out += [p for n in names if (p := Path(base) / n).suffix.lower() in AUDIO
                and p.stat().st_size]
    return sorted(out)


def md5_of(path: Path, cache: dict) -> str:
    """Return a file's MD5, from the cache while its size and time are unchanged."""
    st = path.stat()
    key, stamp = str(path), [st.st_size, st.st_mtime_ns, st.st_ino]
    if key not in cache or cache[key][0] != stamp:
        digest = hashlib.md5()
        with path.open("rb") as fh:
            while block := fh.read(1 << 22):
                digest.update(block)
        cache[key] = [stamp, digest.hexdigest()]
    return cache[key][1]


def ffp_of(path: Path) -> str | None:
    """Return the audio fingerprint a FLAC file carries, or None."""
    with path.open("rb") as fh:
        head = fh.read(42)
    return head[26:42].hex() if head[:4] == b"fLaC" and len(head) == 42 else None


def decodes(path: Path) -> bool:
    """True when a FLAC file decodes to the audio its fingerprint names."""
    if path.suffix.lower() != ".flac":
        return True
    return subprocess.run(["flac", "-t", "-s", str(path)], capture_output=True,
                          check=False).returncode == 0


def arrived(folder: Path, wanted: set[str], cache: dict) -> set[str]:
    """Return the wanted checksums that a sound file in the folder satisfies."""
    found: set[str] = set()
    for path in audio_files(folder):
        keys = {md5_of(path, cache)} if any(not w.startswith(FFP) for w in wanted) else set()
        if any(w.startswith(FFP) for w in wanted) and (ffp := ffp_of(path)):
            keys.add(FFP + ffp)
        if (hit := keys & wanted - found):
            if decodes(path):
                found |= hit
            else:
                logger.warning("%s has LB's checksum but does not decode", path)
    return found


def updated_note(text: str, found: set[str], left: int, today: str) -> str:
    """Return a note's text after some or all of its tracks arrived."""
    sums = {f.removeprefix(FFP) for f in found}
    if left:
        kept = [ln for ln in text.splitlines()
                if not (ln.startswith("  ") and ln.split()[:1] and ln.split()[0] in sums)]
        text = "\n".join(kept) + "\n"
        text = re.sub(r"(?m)^Status:.*$", f"Status:    OPEN, {today}", text, count=1)
        return re.sub(r"(?m)^Affected:\s+\d+", f"Affected:  {left}", text, count=1)
    text = re.sub(r"(?m)^Status:.*$", f"Status:    FIXED, {today}", text, count=1)
    fixed = (f"Fixed:     The last {len(found)} missing track(s) arrived; "
             "they match LB's checksums and decode.\nWas:      ")
    text = re.sub(r"(?m)^To fix:\s*", lambda _m: fixed + " ", text, count=1)
    text = re.sub(r"(?m)^What we have$", "What we had", text, count=1)
    return re.sub(r"(?m)^Tracks needed", "Tracks that were needed", text, count=1)


def replace_text(path: Path, text: str, encoding: str, newline: str = "") -> None:
    """Write a file through a temporary one, so other hard links keep the old text."""
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding=encoding, newline=newline) as fh:
        fh.write(text)
    os.replace(tmp, path)


def update(folders: dict[int, Path], list_path: Path = LIST, cache_path: Path = CACHE,
           apply: bool = False, today: str | None = None) -> dict[int, tuple[int, int]]:
    """Check the list against the collection and, with ``apply``, bring it up to date.

    Args:
        folders: Collection folder of each LB number.
        list_path: The wanted-audio CSV.
        cache_path: MD5s of files already read.
        apply: Write the list and the notes; otherwise only report.
        today: Date for the notes, ISO format; defaults to today.

    Returns:
        ``{lb: (arrived, still wanted)}`` for the LBs where something arrived.
    """
    today = today or date.today().isoformat()
    encoding = "utf-8-sig" if list_path.read_bytes()[:3] == b"\xef\xbb\xbf" else "utf-8"
    with list_path.open(encoding=encoding, newline="") as fh:
        reader = csv.DictReader(fh)
        rows, fields = list(reader), list(reader.fieldnames or [])
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    by_lb: dict[int, list[dict]] = defaultdict(list)
    for row in rows:
        by_lb[int(row["lb"])].append(row)
    changed: dict[int, tuple[int, int]] = {}
    gone: set[int] = set()
    for lb, wanted in sorted(by_lb.items()):
        folder = folders.get(lb)
        if folder is None or not folder.is_dir():
            logger.warning("LB-%05d: collection folder not found, left as it is", lb)
            continue
        found = arrived(folder, {r["lb_md5"] for r in wanted}, cache)
        cache_path.write_text(json.dumps(cache))
        if not found:
            continue
        left = [r for r in wanted if r["lb_md5"] not in found]
        changed[lb] = (len(wanted) - len(left), len(left))
        logger.info("LB-%05d: %d track(s) arrived, %d still wanted", lb, *changed[lb])
        if not apply:
            continue
        notes = list((folder / LOCAL_PROBLEMS_DIRNAME).glob(f"LB-{lb:05d}*.txt"))
        if len(notes) != 1:
            logger.warning("LB-%05d: %d notes found, none changed", lb, len(notes))
        else:
            raw = notes[0].read_bytes()
            enc = "utf-8-sig" if raw[:3] == b"\xef\xbb\xbf" else "utf-8"
            eol = "\r\n" if b"\r\n" in raw else "\n"
            text = raw.decode(enc).replace("\r\n", "\n")
            replace_text(notes[0], updated_note(text, found, len(left), today), enc, eol)
        gone |= {id(r) for r in wanted if r["lb_md5"] in found}
    if gone:
        keep = [r for r in rows if id(r) not in gone]
        tmp = list_path.with_name(list_path.name + ".tmp")
        with tmp.open("w", encoding=encoding, newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(keep)
        os.replace(tmp, list_path)
        rows = keep
    logger.info("wanted: %d tracks in %d LBs", len(rows), len({r["lb"] for r in rows}))
    return changed


def main() -> int:
    """Run the check on the live collection."""
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="update the list and the notes")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    import sqlite3

    from backend.paths import DB_PATH
    with sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True) as conn:
        folders = {lb: Path(p) for lb, p in
                   conn.execute("SELECT lb_number, disk_path FROM my_collection") if p}
    update(folders, apply=args.apply)
    if args.apply:
        from tools.wanted_audio_page import build
        build()
    return 0


if __name__ == "__main__":
    sys.exit(main())
