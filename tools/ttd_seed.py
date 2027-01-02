#!/usr/bin/env python3
"""Seed Traders' Den torrents from data/tdd straight from folders we already have.

Put .torrent files in data/tdd. Each new one is matched by file names and sizes
against the collection and the DYLAN drives. An exact match is added to
qBittorrent stopped, pointed at the existing folder, checked in full, set to
"do not download" and only then started. Nothing is downloaded, copied or
renamed; a torrent that does not match is only listed in the report.
This tool never contacts the Traders' Den website.

  .venv/bin/python3 tools/ttd_seed.py             # show what would happen
  .venv/bin/python3 tools/ttd_seed.py --apply     # seed the exact matches
  .venv/bin/python3 tools/ttd_seed.py --reindex   # re-read the DYLAN file lists (~5 min)
"""
from __future__ import annotations

import argparse
import csv
import fcntl
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import db, qbittorrent, tracker_seed  # noqa: E402
from backend.paths import DATA_DIR  # noqa: E402
from backend.torrent_verify import TorrentInfo, read_infohash, read_torrent  # noqa: E402

INBOX = DATA_DIR / "tdd"
STATE = DATA_DIR / "ttd_seed.json"
INDEX = DATA_DIR / "ttd_index.db"
REPORT = DATA_DIR / "exports" / "ttd" / "report.csv"
COLLECTION_DB = DATA_DIR / "collection_check.db"
COLLECTION_ROOT = "/mnt/MEDIA8"
OTHER_ROOTS = ("/mnt/DYLAN1", "/mnt/DYLAN2", "/mnt/DYLAN3")
# Never offered to a tracker, whatever a torrent says.
SKIP_DIR = re.compile(
    r"^\$RECYCLE|^System Volume|^found\.\d|FOR DELETION|Duplicate Candidate|Private|^NFT"
    r"|No[ -]?Torrent|No[ -]?Trade| Seeds$", re.I)
MAX_FOLDER_FILES = 2000
INDEX_MAX_AGE_S = 7 * 86400
TAG = "ttd"
logger = logging.getLogger("ttd_seed")


def build_index(roots: tuple[str, ...] = OTHER_ROOTS, path: Path = INDEX) -> int:
    """Store size and path of every file on the DYLAN drives; return the count."""
    tmp = path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    conn = sqlite3.connect(tmp)
    conn.execute("CREATE TABLE files (size INTEGER NOT NULL, path TEXT NOT NULL)")
    count = 0
    for root in roots:
        if not os.path.ismount(root) and roots is OTHER_ROOTS:
            conn.close()
            raise SystemExit(f"{root} is not mounted; the old file list is kept")
        for folder, dirs, names in os.walk(root):
            dirs[:] = [d for d in dirs if not SKIP_DIR.search(d)]
            rows = []
            for name in names:
                full = os.path.join(folder, name)
                try:
                    full.encode("utf-8")
                    rows.append((os.lstat(full).st_size, full))
                except (OSError, UnicodeEncodeError):
                    continue
            conn.executemany("INSERT INTO files VALUES (?,?)", rows)
            count += len(rows)
    conn.execute("CREATE INDEX files_size ON files(size)")
    conn.commit()
    conn.close()
    tmp.replace(path)
    return count


def relative_files(info: TorrentInfo) -> list[tuple[str, int]]:
    """Return the torrent's files relative to its root folder."""
    prefix = info.name + "/"
    return [(p[len(prefix):] if p.startswith(prefix) else p, s) for p, s in info.files]


def map_folder(files: list[tuple[str, int]], folder: str) -> tuple[dict[str, str], list[str]]:
    """Match a torrent's files with those in a folder.

    Args:
        files: (path inside the torrent's root, size) pairs.
        folder: Folder on disk.

    Returns:
        ({path in torrent: path in folder}, [paths without an exact match]).
        The same path counts first, then a single file of the same name and size.
    """
    have: dict[str, int] = {}
    by_name: dict[tuple[str, int], list[str]] = defaultdict(list)
    for base, _dirs, names in os.walk(folder):
        for name in names:
            full = os.path.join(base, name)
            size = os.path.getsize(full)
            rel = os.path.relpath(full, folder)
            have[rel] = size
            by_name[(name, size)].append(rel)
            if len(have) > MAX_FOLDER_FILES:
                return {}, [f for f, _s in files]
    found, missing = {}, []
    for rel, size in files:
        same = by_name.get((os.path.basename(rel), size), [])
        if have.get(rel) == size:
            found[rel] = rel
        elif len(same) == 1:
            found[rel] = same[0]
        else:
            missing.append(rel)
    if len(set(found.values())) != len(found):
        return {}, [f for f, _s in files]
    return found, missing


def paths_of_size(size: int) -> list[str]:
    """Return known files of one size, the collection first."""
    out = []
    with sqlite3.connect(f"file:{COLLECTION_DB}?mode=ro", uri=True) as conn:
        out += [f"{COLLECTION_ROOT}/{r[0]}" for r in conn.execute(
            "SELECT rel FROM files WHERE size=? AND rel LIKE 'LB-Public/%'", (size,))]
    if INDEX.exists():
        with sqlite3.connect(f"file:{INDEX}?mode=ro", uri=True) as conn:
            out += [r[0] for r in conn.execute("SELECT path FROM files WHERE size=?", (size,))]
    return out


def find_folder(info: TorrentInfo, lookup=paths_of_size) -> tuple[str, dict[str, str], list[str]]:
    """Find the folder that holds a torrent's files.

    Returns:
        (folder, mapping, missing). The best folder is returned even when files
        are missing from it; folder is "" when nothing matches at all.
    """
    files = relative_files(info)
    best: tuple[str, dict[str, str], list[str]] = ("", {}, [f for f, _s in files])
    seen = set()
    for rel, size in sorted(files, key=lambda f: -f[1])[:3]:
        for path in lookup(size):
            folder = path
            for _ in range(rel.count("/") + 1):
                folder = os.path.dirname(folder)
                # Always the recording's own folder: the app follows its renames.
                folder = re.sub(r"(/LB-Public/\d{4}/[^/]+)/.*", r"\1", folder)
                if folder in seen or folder.count("/") < 4 or re.search(r"/\d{4}$", folder):
                    continue
                seen.add(folder)
                if not os.path.isdir(folder):
                    continue
                found, missing = map_folder(files, folder)
                if found and len(missing) < len(best[2]):
                    best = (folder, found, missing)
                if found and not missing:
                    return best
    return best


def refusal(folder: str) -> str:
    """Return why a folder may not be seeded, or ""."""
    if any(SKIP_DIR.search(part) for part in Path(folder).parts):
        return "folder is private or marked no torrent"
    hit = re.search(r"\(LB-(\d+)\)", folder)
    if hit:
        ok, why = db.is_seedable_to_tracker(int(hit[1]))
        if not ok:
            return f"LB-{int(hit[1])}: {why}"
    return ""


def snapshot(folder: str) -> list[tuple]:
    """Return name, size, date and inode of every file in a folder."""
    out = []
    for base, _dirs, names in os.walk(folder):
        for name in names:
            st = os.stat(os.path.join(base, name))
            out.append((os.path.join(base, name), st.st_size, st.st_mtime_ns, st.st_ino))
    return sorted(out)


def _point_at(infohash: str, info: TorrentInfo, folder: str, mapping: dict[str, str],
              conn: dict) -> str:
    """Make qBittorrent's file paths those of the folder; return an error or ""."""
    base = os.path.basename(folder)
    if all(k == v for k, v in mapping.items()):
        if base != info.name:
            res = qbittorrent.rename_torrent_root(infohash, info.name, base, **conn)
            if not res["ok"]:
                return res.get("error") or "rename failed"
    else:
        for src, dst in mapping.items():
            res = qbittorrent.rename_file(infohash, f"{info.name}/{src}", f"{base}/{dst}", **conn)
            if not res["ok"]:
                return res.get("error") or "rename failed"
    want = {f"{base}/{v}" for v in mapping.values()}
    for _ in range(20):
        layout = qbittorrent.get_torrent_layout(infohash, **conn)
        if layout["ok"] and {f["name"] for f in layout["files"]} == want:
            if os.path.normpath(layout["save_path"]) != os.path.dirname(folder):
                return f"qBittorrent uses another folder: {layout['save_path']}"
            return ""
        time.sleep(1)
    return "paths in qBittorrent do not match the folder"


def seed(torrent: Path, infohash: str, info: TorrentInfo, folder: str,
         mapping: dict[str, str]) -> tuple[str, str]:
    """Add, check, lock and start one exact match.

    Returns:
        (status, note). On any failure the torrent is taken out of qBittorrent
        again (files untouched), so nothing half-done is left that could write.
    """
    conn = tracker_seed._qbt_connection()
    before = snapshot(folder)
    res = qbittorrent.add_torrent_for_seeding(
        torrent, folder, category=db.get_meta("qbt_category") or "", tags=TAG, paused=True, **conn)
    if not res["ok"]:
        return "failed", res.get("error") or "could not add"
    if res.get("already_present"):
        return "present", "already in qBittorrent, left alone"

    layout = tracker_seed.wait_registered(infohash)
    error = "" if layout["present"] else "not listed by qBittorrent"
    error = error or _point_at(infohash, info, folder, mapping, conn)
    if not error:
        qbittorrent.recheck_torrent(infohash, **conn)
        layout = tracker_seed.wait_checked(infohash)
        states = layout["piece_states"] if layout else []
        if not states or set(states) != {2}:
            error = f"check failed: {states.count(2)} of {len(states)} pieces are right"
    if not error:
        guard = tracker_seed.make_resume_safe(infohash)
        layout = qbittorrent.get_torrent_layout(infohash, **conn)
        if not guard["ok"] or not layout["files"] or any(f["priority"] for f in layout["files"]):
            error = guard["error"] or "files could not be set to do not download"
    if not error and snapshot(folder) != before:
        error = "the folder changed during the check"
    if error:
        qbittorrent.remove_torrent(infohash, **conn)
        return "failed", error
    res = qbittorrent.resume_torrent(infohash, **conn)
    return ("seeding", "") if res["ok"] else ("failed", "checked and locked, but not started")


def write_report(state: dict, path: Path = REPORT) -> None:
    """Write every torrent's outcome as a CSV."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        out = csv.writer(fh)
        out.writerow(["Status", "Torrent", "Folder", "Note", "Date"])
        for row in sorted(state.values(), key=lambda r: (r["status"], r["name"])):
            out.writerow([row["status"], row["name"], row["folder"], row["note"], row["date"]])


def judge(path: Path, apply: bool, present: set[str]) -> dict:
    """Decide and, with apply, act on one .torrent file."""
    row = {"file": path.name, "name": path.stem, "folder": "", "note": "", "status": "",
           "date": time.strftime("%Y-%m-%d %H:%M"), "hash": ""}
    try:
        infohash, info = read_infohash(path).lower(), read_torrent(path)
    except (ValueError, KeyError, OSError) as exc:
        return {**row, "status": "unreadable", "note": str(exc)[:120]}
    row.update(name=info.name, hash=infohash)
    if infohash in present:
        return {**row, "status": "present", "note": "already in qBittorrent"}
    if info.single_file:
        return {**row, "status": "no match", "note": "single-file torrent"}
    folder, mapping, missing = find_folder(info)
    row["folder"] = folder
    if missing:
        note = f"{len(missing)} of {len(info.files)} files missing" if folder else "no such files"
        return {**row, "status": "almost" if folder else "no match",
                "note": note + (f": {missing[0]}" if folder else "")}
    if why := refusal(folder):
        return {**row, "status": "refused", "note": why}
    if not apply:
        return {**row, "status": "would seed"}
    row["status"], row["note"] = seed(path, infohash, info, folder, mapping)
    return row


def client_hashes() -> set[str]:
    """Return the infohashes qBittorrent lists; stop when it cannot be asked."""
    conn = tracker_seed._qbt_connection()
    base = qbittorrent._base_url(conn["host"], conn["port"])
    session = qbittorrent._make_session(base, conn.get("api_key", ""))
    if not conn.get("api_key") and qbittorrent._login(
            session, base, conn["username"], conn["password"]):
        raise SystemExit("qBittorrent refused the login")
    reply = session.get(base + "/api/v2/torrents/info", timeout=60)
    reply.raise_for_status()
    return {t["hash"].lower() for t in reply.json()}


def main() -> int:
    """Run the tool."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="seed the exact matches")
    ap.add_argument("--retry", action="store_true", help="also look again at unmatched ones")
    ap.add_argument("--reindex", action="store_true", help="re-read the DYLAN file lists")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    with (DATA_DIR / "ttd_seed.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            logger.info("another run is busy")
            return 0
        if args.reindex:
            logger.info("%d files listed", build_index())
        state = json.loads(STATE.read_text()) if STATE.exists() else {}
        final = {"seeding", "present", "refused"}
        if not args.retry:
            final |= {"almost", "no match", "failed"}
        todo = [p for p in sorted(INBOX.glob("*.torrent"))
                if state.get(p.name, {}).get("status") not in final]
        if not todo:
            return 0
        if args.apply and (not INDEX.exists()
                           or time.time() - INDEX.stat().st_mtime > INDEX_MAX_AGE_S):
            logger.info("%d files listed", build_index())
        present, done = client_hashes(), defaultdict(int)
        for path in todo:
            row = judge(path, args.apply, present)
            if row["status"] == "seeding":
                present.add(row["hash"])
            done[row["status"]] += 1
            logger.info("%-10s %s | %s %s", row["status"], row["name"], row["folder"], row["note"])
            if args.apply:
                state[path.name] = row
                STATE.write_text(json.dumps(state, indent=1, ensure_ascii=False))
        text = ", ".join(f"{n} {k}" for k, n in sorted(done.items()))
        logger.info("%s", text)
        if args.apply:
            write_report(state)
            if set(done) - {"unreadable"}:
                try:
                    subprocess.run(["notify-send", "-a", "LosslessBob", "Traders' Den torrents",
                                    text], check=False, timeout=10)
                except (OSError, subprocess.SubprocessError):
                    logger.exception("notification failed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
