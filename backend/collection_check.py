"""Quick collection check: missing, changed and new files, without reading them.

One pass over names, sizes and modified dates, compared with a stored record.
Only a file whose size or date moved, or that is new, is read, to compare or
store its MD5. Silent damage (same size and date) needs a full read and is the
job of :mod:`backend.file_integrity`.

The record is its own SQLite file. A problem stays listed, and is reported again
on every run, until the file is back as recorded or the change is accepted.
Nothing in the collection is ever written.
"""
from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
import time
from collections import defaultdict
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from backend.checksum_utils import PROBLEM_DIRNAMES
from backend.paths import DATA_DIR

logger = logging.getLogger(__name__)

CHECK_DB_PATH = DATA_DIR / "collection_check.db"
COLLECTION_ROOT = Path("/mnt/MEDIA8")
FOLDERS = ("LB-Public", "LB-Private")
AUDIO_EXTS = {".flac", ".shn", ".wav", ".ape", ".aif", ".aiff", ".mp3", ".m4a", ".ogg"}
WALKERS = 4
MAX_READ_BYTES = 50 * 10**9
DATE_SLACK_NS = 2 * 10**9

_SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    rel TEXT PRIMARY KEY, size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, md5 TEXT);
CREATE TABLE IF NOT EXISTS problems (
    rel TEXT PRIMARY KEY, kind TEXT NOT NULL, audio INTEGER NOT NULL,
    detail TEXT NOT NULL, first_seen TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY, started TEXT NOT NULL, seconds REAL NOT NULL,
    status TEXT NOT NULL, files INTEGER NOT NULL, missing INTEGER NOT NULL,
    changed INTEGER NOT NULL, new INTEGER NOT NULL, moved INTEGER NOT NULL,
    redated INTEGER NOT NULL, bytes_read INTEGER NOT NULL);
"""

Stat = tuple[int, int]


def _text(raw: str) -> str:
    """Return a path as storable text; bytes that are not UTF-8 are escaped."""
    return raw.encode("utf-8", "surrogateescape").decode("utf-8", "backslashreplace")


def connect(path: Path = CHECK_DB_PATH) -> sqlite3.Connection:
    """Open the record, creating it when needed."""
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


def _walk(top: str) -> list[tuple[str, int, int]]:
    out, stack = [], [top]
    while stack:
        with os.scandir(stack.pop()) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    stack.append(entry.path)
                else:
                    st = entry.stat(follow_symlinks=False)
                    out.append((entry.path, st.st_size, st.st_mtime_ns))
    return out


def survey(root: Path = COLLECTION_ROOT, folders: Iterable[str] = FOLDERS) -> dict[str, tuple]:
    """Return ``{rel: (size, mtime_ns, real path)}`` of every collection file.

    Raises:
        FileNotFoundError: If a collection folder is absent or empty (drive offline).
        OSError: If any folder cannot be listed; a partial survey would report
            the unread files as missing.
    """
    tops: list[str] = []
    found: list[tuple[str, int, int]] = []
    for name in folders:
        base = root / name
        entries = list(os.scandir(base)) if base.is_dir() else []
        if not entries:
            raise FileNotFoundError(f"{base} is not there or is empty")
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                tops.append(entry.path)
            else:
                st = entry.stat(follow_symlinks=False)
                found.append((entry.path, st.st_size, st.st_mtime_ns))
    with ThreadPoolExecutor(WALKERS) as pool:
        for part in pool.map(_walk, tops):
            found += part
    cut = len(str(root)) + 1
    return {_text(p[cut:]): (size, mtime, p) for p, size, mtime in found}


def _md5(path: str) -> str:
    digest = hashlib.md5()
    with open(path, "rb") as fh:
        while block := fh.read(1 << 22):
            digest.update(block)
    return digest.hexdigest()


def _is_note(rel: str) -> bool:
    return any(part in PROBLEM_DIRNAMES for part in rel.split("/")[:-1])


def _is_audio(rel: str) -> bool:
    return os.path.splitext(rel)[1].lower() in AUDIO_EXTS


class _Reader:
    """Reads files for their MD5 until the run's budget is used up."""

    def __init__(self, budget: int) -> None:
        self.budget, self.read = budget, 0

    def md5(self, size: int, path: str) -> str | None:
        """Return the MD5, or None when over budget or unreadable."""
        if self.read + size > self.budget:
            return None
        self.read += size
        try:
            return _md5(path)
        except OSError as exc:
            logger.warning("cannot read %s: %s", path, exc)
            return None


def check(root: Path = COLLECTION_ROOT, folders: Iterable[str] = FOLDERS,
          db_path: Path = CHECK_DB_PATH, max_read: int = MAX_READ_BYTES) -> dict:
    """Compare the collection with the record and bring the record up to date.

    * Missing: recorded, not on disk, and its content is not at a new place.
    * Changed: size or date moved and the MD5 differs (or could not be read).
    * New, moved or merely re-dated files update the record and are only counted.
    * Notes in the problem folders are ours and may change freely.

    Returns:
        Counts of this run plus ``problems``, every open problem.
    """
    began, started = time.monotonic(), time.strftime("%Y-%m-%d %H:%M:%S")
    disk = survey(root, folders)
    reader = _Reader(max_read)
    n = defaultdict(int)
    with closing(connect(db_path)) as conn, conn:
        known = {r["rel"]: r for r in conn.execute("SELECT * FROM files")}
        first_run = not known
        bad: dict[str, tuple[str, str]] = {}
        keep: list[tuple] = []
        by_md5: dict[str, list[str]] = defaultdict(list)
        for rel, (size, mtime, path) in disk.items():
            row = known.get(rel)
            if row is None:
                n["new"] += 1
                md5 = None if first_run else reader.md5(size, path)
                keep.append((rel, size, mtime, md5))
                if md5:
                    by_md5[md5].append(rel)
                continue
            if row["size"] == size and abs(row["mtime_ns"] - mtime) < DATE_SLACK_NS:
                continue
            md5 = reader.md5(size, path)
            if _is_note(rel) or (md5 and md5 == row["md5"]):
                n["redated"] += 1
                keep.append((rel, size, mtime, md5))
            elif row["size"] != size:
                bad[rel] = ("changed", f"size {row['size']} -> {size}")
            elif md5 and row["md5"]:
                bad[rel] = ("changed", "same size, other content")
            else:
                bad[rel] = ("changed", "date moved, content could not be compared")
        gone: list[str] = []
        for rel in known.keys() - disk.keys():
            row = known[rel]
            if _is_note(rel) or (row["md5"] and row["size"] and by_md5.get(row["md5"])):
                n["moved"] += 1
                gone.append(rel)
            else:
                bad[rel] = ("missing", f"was {row['size']} bytes")
        conn.executemany("INSERT OR REPLACE INTO files VALUES (?,?,?,?)", keep)
        conn.executemany("DELETE FROM files WHERE rel=?", [(r,) for r in gone])
        old = {r["rel"] for r in conn.execute("SELECT rel FROM problems")}
        conn.executemany("DELETE FROM problems WHERE rel=?", [(r,) for r in old - bad.keys()])
        conn.executemany(
            "INSERT INTO problems VALUES (?,?,?,?,?) ON CONFLICT(rel) DO UPDATE SET "
            "kind=excluded.kind, detail=excluded.detail",
            [(r, k, int(_is_audio(r)), d, started) for r, (k, d) in bad.items()])
        for kind, _detail in bad.values():
            n[kind] += 1
        seconds = round(time.monotonic() - began, 1)
        conn.execute(
            "INSERT INTO runs(started, seconds, status, files, missing, changed, new, moved, "
            "redated, bytes_read) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (started, seconds, "ok", len(disk), n["missing"], n["changed"], n["new"],
             n["moved"], n["redated"], reader.read))
    return {"started": started, "seconds": seconds, "files": len(disk),
            "bytes_read": reader.read, "fresh": len(bad.keys() - old), "first_run": first_run,
            **{k: n[k] for k in ("missing", "changed", "new", "moved", "redated")},
            "problems": problems(db_path)}


def record_failure(reason: str, db_path: Path = CHECK_DB_PATH) -> None:
    """Record a run that could not be made, so the app shows it too."""
    with closing(connect(db_path)) as conn, conn:
        conn.execute(
            "INSERT INTO runs(started, seconds, status, files, missing, changed, new, moved, "
            "redated, bytes_read) VALUES (?,0,?,0,0,0,0,0,0,0)",
            (time.strftime("%Y-%m-%d %H:%M:%S"), reason))


def problems(db_path: Path = CHECK_DB_PATH) -> list[dict]:
    """Return every open problem, audio first."""
    with closing(connect(db_path)) as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM problems ORDER BY audio DESC, kind DESC, rel")]


def accept(rels: Iterable[str], root: Path = COLLECTION_ROOT,
           db_path: Path = CHECK_DB_PATH) -> int:
    """Take the present state of these files as right; returns how many were open."""
    done = 0
    with closing(connect(db_path)) as conn, conn:
        for rel in rels:
            if not conn.execute("DELETE FROM problems WHERE rel=?", (rel,)).rowcount:
                continue
            done += 1
            path = root / rel
            try:
                st = path.stat()
                conn.execute("INSERT OR REPLACE INTO files VALUES (?,?,?,?)",
                             (rel, st.st_size, st.st_mtime_ns, _md5(str(path))))
            except FileNotFoundError:
                conn.execute("DELETE FROM files WHERE rel=?", (rel,))
    return done


def latest(db_path: Path = CHECK_DB_PATH) -> dict:
    """Return the last run and the open problems, for the app."""
    if not db_path.exists():
        return {"run": None, "problems": []}
    with closing(connect(db_path)) as conn:
        run = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    return {"run": dict(run) if run else None, "problems": problems(db_path)}
