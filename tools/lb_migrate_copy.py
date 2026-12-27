"""Copy and verify steps of the LB collection move (tools/lb_migrate.py, TODO-378).

SAFETY RULES

* The old drives are only ever opened for reading. Nothing here writes, renames
  or deletes outside the new drive.
* A file already on the new drive that this tool did not put there is never
  touched; its presence blocks the copy before anything is written.
* Each file is written to a work folder and only then linked to its final name,
  so an interrupted copy never leaves half a file in place.

Every distinct file is copied once and hashed as it is read, so the old drives
are read a single time; ``verify`` reads the new drive back and compares. All
other names of that file become hardlinks. Overlay duplicates are linked to the
collection only after their own bytes hash the same.

A faithful copy of a damaged file is still damaged, so ``check`` then looks for
bad audio: a file whose MD5 (taken during the copy) is in LB's checksum list is
good; any other FLAC is test-decoded on the new drive; SHN and WAV without a
listed MD5 can only be checked for the right file header.

Progress lives in ``copy_state.db`` in the output folder: a stopped run resumes.
"""
from __future__ import annotations

import csv
import errno
import fcntl
import hashlib
import os
import sqlite3
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

WORK_DIR = ".lb_migrate_tmp"
CHUNK = 8 << 20
COMMIT_BYTES = 4 << 30       # flush the drive and record progress this often
COMMIT_FILES = 2000
REPORT_SECONDS = 60
# What a sound file of each type starts with (a FLAC may carry an ID3 tag first).
MAGIC = {b".flac": (b"fLaC", b"ID3"), b".shn": (b"ajkg",), b".wav": (b"RIFF", b"RF64")}

_SCHEMA = """CREATE TABLE IF NOT EXISTS files (
    rel BLOB PRIMARY KEY, src BLOB NOT NULL, size INTEGER NOT NULL, mtime INTEGER,
    kind TEXT NOT NULL, target BLOB, hash TEXT, status TEXT NOT NULL,
    error TEXT, verified INTEGER NOT NULL DEFAULT 0, current INTEGER NOT NULL DEFAULT 1,
    md5 TEXT, audio TEXT);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);"""


class DestError(Exception):
    """The new drive cannot be written; the run must stop."""


@dataclass
class Entry:
    """One name to create on the new drive.

    ``kind`` is ``copy``, ``link`` (another name of ``target``) or ``relink``
    (own copy of the collection file ``target``; linked when the bytes match).
    """

    rel: str
    src: str
    size: int
    kind: str
    target: str | None = None


def build_entries(tree: dict[str, dict[str, tuple[int, tuple[int, int]]]],
                  relinks: list[tuple[str, str, int]], rel: Callable[[str], str],
                  is_overlay: Callable[[str], bool], first: str = "") -> list[Entry]:
    """Turn the planner's walk into the names to create, one copy per inode.

    Args:
        tree: ``Scan.tree``: moved folder to its files.
        relinks: ``Relink.rows``: overlay file, collection file, size.
        rel: Gives the new path of an old one, relative to the new drive.
        is_overlay: Whether a path lies in a ``* Seeds`` folder.
        first: Source drive whose collection folders are copied before the others.

    Returns:
        Copies first (collection before overlays), then relinks, then links.
    """
    groups: dict[tuple[int, int], list[str]] = {}
    sizes: dict[tuple[int, int], int] = {}
    for folder, files in tree.items():
        for name, (size, key) in files.items():
            groups.setdefault(key, []).append(f"{folder}/{name}")
            sizes[key] = size
    twin = {overlay: coll for overlay, coll, _ in relinks}
    out: list[Entry] = []
    for key, paths in groups.items():
        paths.sort(key=lambda p: (is_overlay(p), p))
        lead, size = paths[0], sizes[key]
        if lead in twin:
            out.append(Entry(rel(lead), lead, size, "relink", rel(twin[lead])))
        else:
            out.append(Entry(rel(lead), lead, size, "copy"))
        out += [Entry(rel(p), p, size, "link", rel(lead)) for p in paths[1:]]
    order = {"copy": 0, "relink": 1, "link": 2}
    out.sort(key=lambda e: (order[e.kind], is_overlay(e.src),
                            not e.src.startswith(f"{first}/"), e.src))
    return out


class State:
    """The progress database. Paths are stored as raw bytes, as the drive has them."""

    def __init__(self, path: Path, dest: str) -> None:
        self.conn = sqlite3.connect(path, timeout=60)      # the menu may be reading it
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_SCHEMA)
        known = self.conn.execute("SELECT value FROM meta WHERE key='dest'").fetchone()
        if known and known[0] != dest:
            raise DestError(f"{path} belongs to a copy onto {known[0]}, not {dest}")
        with self.conn:
            self.conn.execute("INSERT OR IGNORE INTO meta VALUES ('dest', ?)", (dest,))

    def register(self, entries: list[Entry], dest: str) -> int:
        """Record every planned name; returns how many are already taken on *dest*.

        A name present before it was ever planned is ``foreign``: not ours.
        """
        old = {r["rel"]: r for r in self.conn.execute("SELECT * FROM files")}
        rows, foreign = [], 0
        for e in entries:
            key = os.fsencode(e.rel)
            target = os.fsencode(e.target) if e.target else None
            was = old.get(key)
            if was is None or was["status"] == "foreign":
                status = "foreign" if os.path.lexists(f"{dest}/{e.rel}") else "planned"
                keep = (None, None, None, 0, None, None)
            else:
                same = (was["src"], was["size"], was["kind"], was["target"]) == (
                    os.fsencode(e.src), e.size, e.kind, target)
                status = was["status"] if same else "planned"
                keep = (was["mtime"], was["hash"], was["error"], was["verified"], was["md5"],
                        was["audio"]) if same else (None, None, None, 0, None, None)
            foreign += status == "foreign"
            rows.append((key, os.fsencode(e.src), e.size, keep[0], e.kind, target, keep[1],
                         status, *keep[2:]))
        with self.conn:
            self.conn.execute("UPDATE files SET current=0")
            self.conn.executemany(
                "INSERT OR REPLACE INTO files (rel, src, size, mtime, kind, target, hash, status,"
                " error, verified, md5, audio, current) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1)", rows)
        return foreign

    def update(self, rel: bytes, **values: object) -> None:
        """Set columns of one row (not committed)."""
        cols = ", ".join(f"{c}=?" for c in values)
        self.conn.execute(f"UPDATE files SET {cols} WHERE rel=?",  # noqa: S608 - fixed names
                          (*values.values(), rel))

    def rows(self, kind: str) -> list[sqlite3.Row]:
        """Rows of the current plan of one kind, in copy order."""
        return self.conn.execute("SELECT * FROM files WHERE kind=? AND current=1 ORDER BY rowid",
                                 (kind,)).fetchall()

    def counts(self) -> Counter:
        """Number of current rows per status."""
        return Counter(dict(self.conn.execute(
            "SELECT status, COUNT(*) FROM files WHERE current=1 GROUP BY status").fetchall()))


def copied_bytes(state_path: Path) -> int:
    """Bytes an earlier run already put on the new drive."""
    if not state_path.exists():
        return 0
    conn = sqlite3.connect(f"{state_path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return conn.execute("SELECT COALESCE(SUM(size), 0) FROM files WHERE status='copied'"
                            ).fetchone()[0]
    except sqlite3.Error:
        return 0
    finally:
        conn.close()


def our_names(state_path: Path) -> set[bytes]:
    """Names on the new drive that belong to an earlier run of this tool."""
    if not state_path.exists():
        return set()
    conn = sqlite3.connect(f"{state_path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return {r[0] for r in conn.execute("SELECT rel FROM files WHERE status != 'foreign'")}
    finally:
        conn.close()


@contextmanager
def single_run(out: Path) -> Iterator[None]:
    """Refuse to run beside another copy or verify using the same state."""
    with (out / "copy.lock").open("w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise DestError("another copy or verify is already running") from None
        yield


def show(path: bytes | str) -> str:
    """Printable form of a path, whatever bytes its name holds."""
    return os.fsencode(path).decode("utf-8", "replace")


class Progress:
    """Prints one line a minute: done, speed and time left.

    The newest one is ``Progress.current``, which the menu's job runner reads
    from another thread; ``item`` is what is being worked on.
    """

    current: ClassVar[Progress | None] = None

    def __init__(self, total: int, verb: str, unit: str = "bytes") -> None:
        self.total, self.verb, self.unit, self.done = total, verb, unit, 0
        self.item: bytes | str = ""
        self.start = self.last = time.monotonic()
        Progress.current = self

    def add(self, n: int) -> None:
        """Count *n* more bytes (or files)."""
        self.done += n
        now = time.monotonic()
        if now - self.last < REPORT_SECONDS:
            return
        self.last = now
        if self.unit != "bytes":
            of = f" of {self.total:,}" if self.total else ""
            sys.stdout.write(f"{self.verb} {self.done:,}{of} {self.unit}\n")
            sys.stdout.flush()
            return
        rate = self.done / (now - self.start)
        left = (self.total - self.done) / rate / 3600 if rate else 0
        sys.stdout.write(f"{self.verb} {self.done / 2**40:.2f} of {self.total / 2**40:.2f} TiB  "
                         f"{rate / 1e6:.0f} MB/s  about {left:.1f} h left\n")
        sys.stdout.flush()


def hash_file(path: bytes | str, tick: Callable[[int], None], drop_cache: bool = False) -> str:
    """BLAKE2b of a file, opened read-only."""
    h = hashlib.blake2b()
    with open(path, "rb", buffering=0) as fh:
        if drop_cache:       # read the drive, not what the copy left in memory
            os.posix_fadvise(fh.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        while chunk := fh.read(CHUNK):
            h.update(chunk)
            tick(len(chunk))
    return h.hexdigest()


class Copier:
    """Creates the planned names on the new drive."""

    def __init__(self, state: State, dest: str, sources: list[str], reserve: int) -> None:
        self.state, self.reserve = state, reserve
        self.dest = os.fsencode(dest)
        self.real = os.path.realpath(self.dest)
        self.sources = [os.fsencode(s) for s in sources]
        self.work = os.path.join(self.dest, os.fsencode(WORK_DIR))
        self.made: set[bytes] = set()
        self.pending_bytes = self.pending_files = 0

    def parent(self, rel: bytes) -> bytes:
        """Create the parent folder of *rel*, refusing to leave the new drive."""
        path = os.path.join(self.dest, rel)
        folder = os.path.dirname(path)
        if folder not in self.made:
            os.makedirs(folder, exist_ok=True)
            if not (os.path.realpath(folder) + b"/").startswith(self.real + b"/"):
                raise DestError(f"{show(folder)} leads off the new drive")
            self.made.add(folder)
        return path

    def _clear(self, path: bytes) -> None:
        """Drop our own earlier version of a name. Foreign names never get here."""
        if os.path.lexists(path):
            os.unlink(path)

    def commit(self, force: bool = False) -> None:
        """Flush the new drive, then record what is on it."""
        if force or self.pending_bytes >= COMMIT_BYTES or self.pending_files >= COMMIT_FILES:
            os.sync()
            self.state.conn.commit()
            self.pending_bytes = self.pending_files = 0

    def _source_failed(self, row: sqlite3.Row, e: OSError) -> None:
        root = next(s for s in self.sources if row["src"].startswith(s + b"/"))
        if not os.path.ismount(root):
            raise DestError(f"{show(root)} is no longer mounted") from e
        self.state.update(row["rel"], status="error", verified=0,
                          error=f"{errno.errorcode.get(e.errno or 0, '?')}: {e.strerror}")
        sys.stdout.write(f"READ ERROR {show(row['src'])}: {e.strerror}\n")

    def copy(self, row: sqlite3.Row, tick: Callable[[int], None]) -> None:
        """Copy one file, hashing it on the way."""
        stat = os.statvfs(self.dest)
        if stat.f_bavail * stat.f_frsize < row["size"] + self.reserve:
            raise DestError("the new drive is nearly full")
        tmp = os.path.join(self.work, b"part")
        h, md5 = hashlib.blake2b(), hashlib.md5(usedforsecurity=False)
        try:
            src = open(row["src"], "rb", buffering=0)  # noqa: SIM115 - closed below
        except OSError as e:
            self._source_failed(row, e)
            return
        with src:
            before = os.fstat(src.fileno())
            try:
                out = open(tmp, "wb", buffering=0)  # noqa: SIM115 - closed below
            except OSError as e:
                raise DestError(f"cannot write to the new drive: {e}") from e
            with out:
                while True:
                    try:
                        chunk = src.read(CHUNK)
                    except OSError as e:
                        self._source_failed(row, e)
                        return
                    if not chunk:
                        break
                    h.update(chunk)
                    md5.update(chunk)
                    try:
                        view = memoryview(chunk)
                        while view:
                            view = view[out.write(view):]
                    except OSError as e:
                        raise DestError(f"cannot write to the new drive: {e}") from e
                    tick(len(chunk))
                written = out.tell()
            after = os.fstat(src.fileno())
        if written != row["size"] or (before.st_size, before.st_mtime_ns) != (
                after.st_size, after.st_mtime_ns):
            self.state.update(row["rel"], status="error", verified=0,
                              error="file changed while it was copied; run the copy again")
            return
        try:
            os.utime(tmp, ns=(before.st_atime_ns, before.st_mtime_ns))
            path = self.parent(row["rel"])
            self._clear(path)
            os.link(tmp, path)
            os.unlink(tmp)
        except OSError as e:
            raise DestError(f"cannot write to the new drive: {e}") from e
        self.state.update(row["rel"], status="copied", hash=h.hexdigest(), error=None,
                          md5=md5.hexdigest(), audio=None, mtime=before.st_mtime_ns, verified=0)
        self.pending_bytes += written
        self.pending_files += 1
        self.commit()

    def copy_current(self, row: sqlite3.Row) -> bool:
        """True when an earlier run copied this file and the original is unchanged."""
        if row["status"] != "copied":
            return False
        try:
            there = os.lstat(os.path.join(self.dest, row["rel"]))
        except OSError:
            return False
        try:
            src = os.stat(row["src"])
        except OSError:
            return True      # the copy is good; the original is not our problem
        return there.st_size == row["size"] and (src.st_size, src.st_mtime_ns) == (
            row["size"], row["mtime"])

    def same_inode(self, row: sqlite3.Row) -> bool:
        """True when the name is already a hardlink of its target."""
        try:
            return os.path.samefile(os.path.join(self.dest, row["rel"]),
                                    os.path.join(self.dest, row["target"]))
        except OSError:
            return False

    def link(self, row: sqlite3.Row, mtime: int | None = None) -> None:
        """Make a name a hardlink of its target on the new drive.

        Args:
            row: The name to link.
            mtime: Of the original, when it was a separate file compared just now.
        """
        target = os.path.join(self.dest, row["target"])
        if not os.path.exists(target):
            self.state.update(row["rel"], status="error", verified=0,
                              error="the file it links to was not copied")
            return
        if not self.same_inode(row):
            try:
                path = self.parent(row["rel"])
                self._clear(path)
                os.link(target, path)
            except OSError as e:
                raise DestError(f"cannot link on the new drive: {e}") from e
        self.state.update(row["rel"], status="linked", error=None, verified=0, mtime=mtime)
        self.pending_files += 1
        self.commit()

    def relink(self, row: sqlite3.Row, tick: Callable[[int], None]) -> None:
        """Link an overlay duplicate when its bytes equal the collection's, else copy it."""
        hit = self.state.conn.execute("SELECT hash FROM files WHERE rel=? AND status='copied'",
                                      (row["target"],)).fetchone()
        if hit:
            try:
                mtime = os.stat(row["src"]).st_mtime_ns
                if hash_file(row["src"], tick) == hit["hash"]:
                    self.link(row, mtime)
                    return
            except OSError as e:
                self._source_failed(row, e)
                return
        self.copy(row, lambda n: None)

    def _dupe_current(self, row: sqlite3.Row) -> bool:
        """True when a duplicate is linked and its original is still the one compared."""
        if row["status"] != "linked" or not self.same_inode(row):
            return False
        try:
            src = os.stat(row["src"])
        except OSError:
            return True
        return (src.st_size, src.st_mtime_ns) == (row["size"], row["mtime"])

    def _dupes_to_do(self) -> list[sqlite3.Row]:
        """Overlay duplicates that are neither linked to their target nor copied."""
        return [r for r in self.state.rows("relink")
                if not (self.copy_current(r) or self._dupe_current(r))]

    def run(self) -> None:
        """Do everything still to do, in order: copies, duplicates, links."""
        os.makedirs(self.work, exist_ok=True)
        copies = [r for r in self.state.rows("copy") if not self.copy_current(r)]
        dupes = self._dupes_to_do()
        progress = Progress(sum(r["size"] for r in (*copies, *dupes)), "copied")
        try:
            for r in copies:
                progress.item = r["src"]
                self.copy(r, progress.add)
            # Ask again: replacing a collection file just now cut its duplicates loose.
            for r in self._dupes_to_do():
                progress.item = r["src"]
                self.relink(r, progress.add)
            links = self.state.rows("link")
            progress = Progress(len(links), "linked", "files")
            for r in links:
                progress.item = r["rel"]
                if not (r["status"] == "linked" and self.same_inode(r)):
                    self.link(r)
                progress.add(1)
        finally:
            self.commit(force=True)
            part = os.path.join(self.work, b"part")
            if os.path.lexists(part):
                os.unlink(part)
            os.rmdir(self.work)


def _failures(state: State) -> None:
    rows = state.conn.execute("SELECT src, error FROM files WHERE current=1 AND error IS NOT NULL"
                              " ORDER BY src").fetchall()
    for r in rows[:50]:
        sys.stdout.write(f"  {show(r['src'])}: {r['error']}\n")
    if len(rows) > 50:
        sys.stdout.write(f"  and {len(rows) - 50} more\n")


def copy_all(entries: list[Entry], folders: list[str], dest: str, sources: list[str],
             out: Path, reserve: int, apply: bool) -> int:
    """Copy the planned names to *dest*.

    Args:
        entries: From :func:`build_entries`.
        folders: Every moved folder relative to the new drive, so empty ones exist too.
        dest: New drive root.
        sources: Old drive roots, only read.
        out: Folder of the state database.
        reserve: Bytes to leave free.
        apply: False prints what would happen and writes nothing.

    Returns:
        Process exit code.
    """
    say = sys.stdout.write
    n = Counter(e.kind for e in entries)
    say(f"\nCopy {n['copy']:,} files, compare {n['relink']:,} overlay duplicates, "
        f"then make {n['link']:,} hardlinks on {dest}\n")
    if not os.path.ismount(dest):
        say(f"REFUSED: {dest} is not a mounted drive\n")
        return 1
    if any(os.stat(dest).st_dev == os.stat(s).st_dev for s in sources):
        say(f"REFUSED: {dest} is one of the old drives\n")
        return 1
    if not os.access(dest, os.W_OK):
        say(f"REFUSED: no permission to write to {dest}\n")
        return 1
    state_path = out / "copy_state.db"
    if not apply:
        ours = our_names(state_path)
        there = [e.rel for e in entries if os.path.lexists(f"{dest}/{e.rel}")]
        taken = [rel for rel in there if os.fsencode(rel) not in ours]
        if len(there) > len(taken):
            say(f"Copied by an earlier run: {len(there) - len(taken):,}\n")
        say(f"Already on the new drive, not ours: {len(taken):,}"
            f"{'  (--apply will refuse)' if taken else ''}\n")
        for rel in taken[:10]:
            say(f"  {show(rel)}\n")
        say("Dry run: nothing written. Add --apply to copy.\n")
        return 0
    try:
        with single_run(out):
            state = State(state_path, dest)
            if foreign := state.register(entries, dest):
                say(f"REFUSED: {foreign:,} of these files already exist on {dest} and were not "
                    "put there by this tool. Nothing was written. For example:\n")
                for r in state.conn.execute("SELECT rel FROM files WHERE status='foreign' LIMIT 10"):
                    say(f"  {show(r['rel'])}\n")
                return 1
            copier = Copier(state, dest, sources, reserve)
            copier.run()
            for rel in folders:
                copier.parent(os.fsencode(rel) + b"/x")
            counts = state.counts()
            left = state.conn.execute("SELECT COUNT(*) FROM files WHERE current=0 AND status IN "
                                      "('copied','linked')").fetchone()[0]
    except DestError as e:
        say(f"STOPPED: {e}. Progress is saved; run the same command to continue.\n")
        return 1
    except KeyboardInterrupt:
        say("\nStopped. Progress is saved; run the same command to continue.\n")
        return 130
    say(f"\nCopied {counts['copied']:,}, linked {counts['linked']:,}, "
        f"failed {counts['error']:,}\n")
    if counts["error"]:
        _failures(state)
        say("Run the same command to try the failed files again.\n")
    if left:
        say(f"{left:,} files from an earlier plan are no longer part of it; they stay on {dest}\n")
    say("Next: run verify, check, then switch.\n" if not counts["error"] else "")
    return int(bool(counts["error"]))


def adopt_replacements(state: State, dest: str,
                       listed: Callable[[str, str], bool]) -> int:
    """Take over good files put by hand where the original could not be read.

    A file counts only when LB lists its MD5 under its name and it has the size
    of the original. The file itself is only read, never changed.

    Args:
        state: Progress database.
        dest: New drive root.
        listed: Whether LB lists this file name with this MD5.

    Returns:
        How many files were taken over; ``verify`` still has to read them.
    """
    say, taken = sys.stdout.write, 0
    for r in state.conn.execute("SELECT * FROM files WHERE current=1 AND kind='copy'"
                                " AND status='error' ORDER BY rel").fetchall():
        path = os.path.join(os.fsencode(dest), r["rel"])
        if os.path.islink(path) or not os.path.isfile(path):
            continue
        blake, md5, size = hashlib.blake2b(), hashlib.md5(usedforsecurity=False), 0
        try:
            with open(path, "rb", buffering=0) as fh:
                while chunk := fh.read(CHUNK):
                    blake.update(chunk)
                    md5.update(chunk)
                    size += len(chunk)
            mtime = os.stat(r["src"]).st_mtime_ns
        except OSError as e:
            say(f"REPLACEMENT NOT USED {show(r['rel'])}: {e.strerror}\n")
            continue
        if not listed(os.fsdecode(os.path.basename(r["src"])), md5.hexdigest()):
            why = f"its MD5 {md5.hexdigest()} is not the one LB lists for this file"
        elif size != r["size"]:
            why = f"it has {size:,} bytes, the original {r['size']:,}"
        else:
            state.update(r["rel"], status="copied", hash=blake.hexdigest(), md5=md5.hexdigest(),
                         mtime=mtime, error=None, audio=None, verified=0)
            taken += 1
            say(f"REPLACEMENT ACCEPTED {show(r['rel'])}: matches LB's checksum\n")
            continue
        say(f"REPLACEMENT NOT USED {show(r['rel'])}: {why}\n")
    state.conn.commit()
    return taken


def verify_all(dest: str, out: Path, again: bool,
               listed: Callable[[str, str], bool] = lambda name, md5: False) -> int:
    """Read the new drive back and compare every copy with its recorded hash.

    Args:
        dest: New drive root.
        out: Folder of the state database.
        again: Check files an earlier verify already passed as well.
        listed: Whether LB lists a file name with an MD5, see :func:`adopt_replacements`.

    Returns:
        0 only when every planned file is present and correct.
    """
    say = sys.stdout.write
    if not (out / "copy_state.db").exists():
        say("Nothing to verify: no copy has been started.\n")
        return 1
    try:
        with single_run(out):
            state = State(out / "copy_state.db", dest)
            adopt_replacements(state, dest, listed)
            root = os.fsencode(dest)
            todo = state.conn.execute(
                "SELECT * FROM files WHERE current=1 AND status IN ('copied','linked')"
                " AND (verified=0 OR ?) ORDER BY status, rel", (again,)).fetchall()
            progress = Progress(sum(r["size"] for r in todo if r["status"] == "copied"), "verified")
            bad, since = 0, 0
            try:
                for r in todo:
                    progress.item = r["rel"]
                    path = os.path.join(root, r["rel"])
                    try:
                        good = (hash_file(path, progress.add, True) == r["hash"]
                                if r["status"] == "copied" else
                                os.path.samefile(path, os.path.join(root, r["target"])))
                        why = "differs from the original"
                    except OSError as e:
                        good, why = False, e.strerror or "cannot be read"
                    if good:
                        state.update(r["rel"], verified=1)
                    else:
                        bad += 1
                        state.update(r["rel"], status="bad", verified=0, error=f"new copy: {why}")
                        say(f"BAD {show(r['rel'])}: {why}\n")
                    since += r["size"]
                    if since >= COMMIT_BYTES:
                        state.conn.commit()
                        since = 0
            finally:
                state.conn.commit()
            counts = state.counts()
    except DestError as e:
        say(f"STOPPED: {e}\n")
        return 1
    except KeyboardInterrupt:
        say("\nStopped. Progress is saved; run the same command to continue.\n")
        return 130
    open_rows = sum(counts.values()) - counts["copied"] - counts["linked"]
    say(f"\nChecked {len(todo):,} files, {bad:,} bad. "
        f"{counts['copied'] + counts['linked']:,} of {sum(counts.values()):,} files are good.\n")
    if open_rows:
        _failures(state)
        say("NOT COMPLETE: run copy again for the files above, then verify. If an original cannot "
            "be read, put a good file in its place on the new drive and run verify.\n")
        return 1
    say("VERIFIED: every file of the last copy plan is on the new drive and matches.\n")
    return 0


def mac_junk(rel: bytes) -> bool:
    """Tell whether a path is macOS metadata, not audio.

    Args:
        rel: Path relative to the drive root.

    Returns:
        True inside a ``__MACOSX`` folder or for an AppleDouble ``._`` file.
    """
    parts = rel.split(b"/")
    return b"__MACOSX" in parts or parts[-1].startswith(b"._")


def ignore_reason(rel: bytes, lb: int | None, listed: dict[tuple[int, str], bool]) -> str | None:
    """Tell why the audio check leaves a file out, if it does.

    Only an LB's own (mainline) tracks are checked for damage. Files LB does not
    know at all are still checked: they may be listed tracks under another name.

    Args:
        rel: Path relative to the drive root.
        lb: LB number of the folder the file is in.
        listed: ``(lb, lower-case posix filename)`` to True when the LB's own
            list has it, False when only an xref list does.

    Returns:
        ``extras folder``, ``xref only``, or None when the file must be checked.
    """
    parts = os.fsdecode(rel).lower().split("/")
    found = [(i, listed[lb, name]) for i in range(len(parts))
             if lb is not None and (lb, name := "/".join(parts[i:])) in listed]
    if "extras" in parts[:-1]:
        # A set may have its own "extras" folder that LB does list.
        at = parts.index("extras")
        return None if any(own and i <= at for i, own in found) else "extras folder"
    if found and not any(own for _, own in found):
        return "xref only"
    return None


def judge_audio(path: bytes, flac: str = "flac") -> str:
    """Judge one audio file that LB's checksums could not confirm.

    Returns:
        ``good``, ``unconfirmed`` (nothing to compare with) or ``damaged: why``.
    """
    ext = os.path.splitext(path)[1].lower()
    try:
        with open(path, "rb") as fh:
            head = fh.read(4)
    except OSError as e:
        return f"damaged: {e.strerror}"
    if not head.startswith(MAGIC[ext]):
        return f"damaged: not a {show(ext[1:]).upper()} file"
    if ext != b".flac":
        return "unconfirmed"
    run = subprocess.run([os.fsencode(flac), b"-t", b"-s", b"--", path],
                         capture_output=True, check=False)
    if run.returncode == 0:
        return "good"
    text = run.stderr.decode("utf-8", "replace")
    return "damaged: " + ("audio does not match its own checksum" if "MD5" in text
                          else "does not decode")


def check_audio(dest: str, out: Path, md5_lbs: dict[str, set[int]],
                lb_folders: dict[str, int],
                listed_names: dict[tuple[int, str], bool] | None = None) -> int:
    """Find damaged audio among the copied files and write ``damaged.csv``.

    Args:
        dest: New drive root.
        out: Folder of the state database.
        md5_lbs: MD5 to the LB numbers that list it.
        lb_folders: Recorded collection folder to its LB number.
        listed_names: See :func:`ignore_reason`; its files are marked ``ignored``.

    Returns:
        0 when nothing is damaged.
    """
    say = sys.stdout.write
    if not (out / "copy_state.db").exists():
        say("Nothing to check: no copy has been started.\n")
        return 1
    root = os.fsencode(dest)
    folders = {os.fsencode(k): v for k, v in lb_folders.items()}

    def lb_of(r: sqlite3.Row) -> int | None:
        for path in (r["src"], os.path.join(root, r["rel"])):      # before and after a switch
            while len(path) > 1:
                path = os.path.dirname(path)
                if path in folders:
                    return folders[path]
        return None

    try:
        with single_run(out):
            state = State(out / "copy_state.db", dest)
            rows = [r for r in state.conn.execute(
                "SELECT rel, src, size, md5, audio FROM files WHERE current=1 AND status='copied'"
                " ORDER BY rel") if os.path.splitext(r["rel"])[1].lower() in MAGIC
                and not mac_junk(r["rel"])]
            listed = [r for r in rows if r["audio"] is None and r["md5"] in md5_lbs]
            for r in listed:
                state.update(r["rel"], audio="good")
            # The menu counts "damaged" marks, so macOS metadata must not keep an old one.
            for r in state.conn.execute(
                    "SELECT rel, audio FROM files WHERE current=1 AND status='copied'").fetchall():
                if (os.path.splitext(r["rel"])[1].lower() in MAGIC and mac_junk(r["rel"])
                        and r["audio"] != "ignored: mac metadata"):
                    state.update(r["rel"], audio="ignored: mac metadata")
            left_out = 0
            for r in rows:
                if (r["audio"] or "").startswith("good") or r["md5"] in md5_lbs:
                    continue
                why = ignore_reason(r["rel"], lb_of(r), listed_names or {})
                left_out += bool(why)
                if why and r["audio"] != f"ignored: {why}":
                    state.update(r["rel"], audio=f"ignored: {why}")
                elif not why and (r["audio"] or "").startswith("ignored"):
                    state.update(r["rel"], audio=None)
            state.conn.commit()
            rows = [r for r in state.conn.execute(
                "SELECT rel, src, size, md5, audio FROM files WHERE current=1 AND status='copied'"
                " ORDER BY rel") if os.path.splitext(r["rel"])[1].lower() in MAGIC
                and not mac_junk(r["rel"])]
            if left_out:
                say(f"{left_out:,} left out: in an extras folder, or listed by LB only as an xref\n")
            todo = [r for r in rows if r["audio"] is None and r["md5"] not in md5_lbs]
            say(f"{len(rows):,} audio files: {len(listed):,} match LB's checksums, "
                f"{len(todo):,} to test now\n")
            sys.stdout.flush()
            progress = Progress(sum(r["size"] for r in todo), "tested")
            try:
                # A few at a time, so a stopped run ends quickly and is saved often.
                with ThreadPoolExecutor(4) as pool:
                    for i in range(0, len(todo), 64):
                        batch = todo[i:i + 64]
                        for r, res in zip(batch, pool.map(
                                judge_audio, [os.path.join(root, r["rel"]) for r in batch]),
                                strict=True):
                            state.update(r["rel"], audio=res)
                            progress.item = r["rel"]
                            progress.add(r["size"])
                            if res.startswith("damaged"):
                                say(f"DAMAGED {show(r['rel'])}: {res[9:]}\n")
                        state.conn.commit()
            finally:
                state.conn.commit()
            final = state.conn.execute(
                "SELECT rel, src, md5, audio FROM files WHERE current=1 AND status='copied' AND audio"
                " IS NOT NULL ORDER BY rel").fetchall()
            final = [r for r in final if not mac_junk(r["rel"])]
    except DestError as e:
        say(f"STOPPED: {e}\n")
        return 1
    except KeyboardInterrupt:
        say("\nStopped. Progress is saved; run the same command to continue.\n")
        return 130
    count = Counter(r["audio"].split(":")[0] for r in final)
    # A listed track the collection folder lacks may survive in a seed folder.
    held: dict[int, set[str]] = {}
    spare: dict[int, list[bytes]] = {}
    for r in final:
        lb = lb_of(r)
        if lb is not None:
            held.setdefault(lb, set()).add(r["md5"])
    for r in final:
        if lb_of(r) is None:
            for lb in md5_lbs.get(r["md5"], ()):
                if r["md5"] not in held.get(lb, set()):
                    spare.setdefault(lb, []).append(r["rel"])
    bad = [(r["audio"][9:], lb_of(r), show(r["rel"]), "; ".join(
        show(x) for x in spare.get(lb_of(r) or -1, [])))
        for r in final if r["audio"].startswith("damaged")]
    with (out / "damaged.csv").open("w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows([("problem", "lb", "file", "possible_good_copy"), *bad])
    say(f"\nGood {count['good']:,}, damaged {count['damaged']:,}, "
        f"unconfirmed {count['unconfirmed']:,} (SHN or WAV that LB has no checksum for)\n")
    for why, lb, rel, good in bad[:50]:
        say(f"  {f'LB-{lb}' if lb else 'seed'}  {rel}: {why}"
            f"{'  (good copy may be in a seed folder)' if good else ''}\n")
    say(f"List: {out / 'damaged.csv'}\n")
    return int(bool(bad))
