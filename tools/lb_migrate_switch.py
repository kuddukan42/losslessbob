"""Switch, confirm and rollback steps of the LB collection move (TODO-378).

``switch`` points the app DB and qBittorrent at the verified copy. It only edits
paths: no audio file is moved, changed or deleted on any drive.

* It starts by walking the old drives again. Any file that is new, changed or not
  verified since the copy stops it; run ``copy`` and ``verify`` again.
* qBittorrent must be closed. Its own "set location" would move files off the old
  drives, so the save path is edited in its ``torrents.db`` instead. Upload
  totals, renames, locks and the piece map stay, so nothing is rechecked.
* Both databases are backed up, and every change is written to ``switch.db``
  before it is made. ``rollback`` reverses exactly those changes.

A torrent that is unfinished, or that has an unlocked file which shares its data
with the collection only since the copy, is left stopped (see BUG-386/387):
lock it with tools/overlay_isolate.py before starting it.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import sqlite3
import sys
import time
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import requests

from tools import lb_migrate as m
from tools.lb_migrate_copy import DestError, show, single_run

BACKEND_PORT = 5174
PRIVATE_KEY = "private_collection_path"
# One row per folder (and number): replace a leftover row instead of failing.
KEYED = ("folder_lb_link", "pipeline_file_hash", "pipeline_folder_state")

_SCHEMA = """CREATE TABLE IF NOT EXISTS changes (
    id INTEGER PRIMARY KEY, batch TEXT NOT NULL, what TEXT NOT NULL, col TEXT NOT NULL,
    old TEXT, new TEXT, undone INTEGER NOT NULL DEFAULT 0);"""


@dataclass(frozen=True)
class Change:
    """One reversible edit.

    ``what`` is ``torrent`` (``col`` is the info-hash), ``file_inventory``
    (``col`` is the folder below the mount root), ``file_inventory_name`` (a folder
    that gets another name too: ``mount id/folder``), ``torrent_files`` (``col`` is the
    info-hash, the values are JSON lists of file names), ``collection_routes`` (``col``
    is the year), ``collection_mounts`` (``col`` is the label), ``meta`` (``col``
    is the key) or an app table whose column ``col`` holds the path.
    """

    what: str
    col: str
    old: str
    new: str


@dataclass
class Torrent:
    """One row of qBittorrent's torrents.db."""

    key: object                 # torrent_id as stored
    infohash: str
    name: str
    save_path: str
    download_path: str
    files: list[str]            # relative to the save path
    every: list[str]            # the same with padding files, in the torrent's order
    unlocked: list[str]         # files qBittorrent may still write
    complete: bool

    @property
    def content(self) -> str:
        """The torrent's folder, or its file when it holds only one."""
        roots = {f.split("/", 1)[0] for f in self.files}
        if len(roots) != 1:
            return self.save_path
        return f"{self.save_path}/{roots.pop()}"


def bdecode(data: bytes, pos: int = 0) -> tuple[object, int]:
    """Decode one bencoded value; returns it and the position after it."""
    c = data[pos:pos + 1]
    if c == b"i":
        end = data.index(b"e", pos)
        return int(data[pos + 1:end]), end + 1
    if c in (b"l", b"d"):
        items, pos = [], pos + 1
        while data[pos:pos + 1] != b"e":
            value, pos = bdecode(data, pos)
            items.append(value)
        return (items if c == b"l" else dict(zip(items[::2], items[1::2], strict=True))), pos + 1
    colon = data.index(b":", pos)
    end = colon + 1 + int(data[pos:colon])
    if end > len(data):
        raise ValueError("truncated string")
    return data[colon + 1:end], end


def set_save_path(blob: bytes, old: str, new: str) -> bytes:
    """Replace ``save_path`` in libtorrent resume data, leaving every other byte alone.

    Raises:
        ValueError: When the data is malformed or holds another path than *old*.
    """
    if blob[:1] != b"d":
        raise ValueError("not a dictionary")
    pos = 1
    while blob[pos:pos + 1] != b"e":
        key, start = bdecode(blob, pos)
        value, pos = bdecode(blob, start)
        if key == b"save_path":
            if value.rstrip(b"/") != os.fsencode(old):
                raise ValueError("its two save paths differ")
            raw = os.fsencode(new)
            return blob[:start] + b"%d:" % len(raw) + raw + blob[pos:]
    raise ValueError("no save path")


class NamesChanged(ValueError):
    """A torrent's files have other names than expected."""


def set_files(blob: bytes, old: list[str], new: list[str]) -> bytes:
    """Give a torrent's files other names in libtorrent resume data (``mapped_files``).

    That is how qBittorrent itself stores a renamed folder; the torrent is unchanged.

    Raises:
        NamesChanged: When it names other files than *old*.
        ValueError: When the data is malformed.
    """
    if blob[:1] != b"d":
        raise ValueError("not a dictionary")
    names = [os.fsencode(f) for f in new]
    entry = b"12:mapped_filesl" + b"".join(b"%d:" % len(n) + n for n in names) + b"e"
    pos = 1
    while blob[pos:pos + 1] != b"e":
        key, start = bdecode(blob, pos)
        if key > b"mapped_files":
            break                       # keys are sorted: it belongs here
        value, end = bdecode(blob, start)
        if key == b"mapped_files":
            if value and [os.fsdecode(v) for v in value] != old:
                raise NamesChanged("its file names changed")
            return blob[:pos] + entry + blob[end:]
        pos = end
    return blob[:pos] + entry + blob[pos:]


def new_files(t: Torrent, new_save: str, homes: dict[str, str]) -> list[str]:
    """Where a torrent's files go, relative to *new_save*."""
    return [m.moved(f"{t.save_path}/{f}", homes)[len(new_save) + 1:] for f in t.every]


def _text(raw: bytes) -> str:
    return os.fsdecode(raw)


def _torrent(row: sqlite3.Row) -> Torrent:
    resume, _ = bdecode(row["libtorrent_resume_data"])
    info = bdecode(row["metadata"])[0][b"info"] if row["metadata"] else {}
    listed = info.get(b"files")
    root = _text(info.get(b"name.utf-8") or info.get(b"name") or b"")
    files = [_text(f) for f in resume.get(b"mapped_files", [])]
    if not files:
        files = [root] if listed is None else [
            "/".join([root, *map(_text, f.get(b"path.utf-8") or f[b"path"])]) for f in listed]
    prio = resume.get(b"file_priority", [])
    padding = {i for i, f in enumerate(listed or []) if b"p" in f.get(b"attr", b"")}
    files_kept = [(i, f) for i, f in enumerate(files) if i not in padding]
    have = sum(b.bit_count() for b in resume.get(b"pieces", b""))
    return Torrent(
        key=row["torrent_id"], infohash=resume.get(b"info-hash", b"").hex(),
        name=row["name"] or root, save_path=row["target_save_path"].rstrip("/"),
        download_path=row["download_path"] or "", files=[f for _, f in files_kept], every=files,
        unlocked=[f for i, f in files_kept if i >= len(prio) or prio[i]],
        complete=bool(info) and have == len(info.get(b"pieces", b"")) // 20)


def read_torrents(path: Path, sources: list[str]) -> list[Torrent]:
    """Read every torrent saved on an old drive (the file is opened read-only)."""
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        return [_torrent(r) for r in conn.execute(
            "SELECT torrent_id, name, target_save_path, download_path, libtorrent_resume_data,"
            " metadata FROM torrents") if m.split_mount(r["target_save_path"] or "", sources)]
    finally:
        conn.close()


def running() -> list[str]:
    """Which of the programs that must be closed are running."""
    out = []
    for proc in Path("/proc").glob("[0-9]*/comm"):
        try:
            if proc.read_text().strip().startswith("qbittorrent"):
                out.append("qBittorrent")
                break
        except OSError:
            continue
    with socket.socket() as s:
        s.settimeout(2)
        if s.connect_ex(("127.0.0.1", BACKEND_PORT)) == 0:
            out.append("the LosslessBob app")
    return out


def not_ready(scan: m.Scan, dest: str, state_path: Path) -> list[tuple[str, str]]:
    """Files on the old drives that have no verified, up-to-date copy.

    Args:
        scan: Fresh walk of every folder to switch.
        dest: New drive root.
        state_path: Progress database of the copy.

    Returns:
        ``(file, why)``, empty when the copy can be used.
    """
    conn = sqlite3.connect(f"{state_path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = {r["rel"]: r for r in conn.execute(
        "SELECT rel, src, size, mtime, kind, target, status, verified FROM files")}
    conn.close()
    root = os.fsencode(dest)

    def why(path: bytes, rel: bytes) -> str:
        row = rows.get(rel)
        if row is None or row["src"] != path:
            return "not copied yet"
        if row["status"] not in ("copied", "linked"):
            return f"copy is {row['status']}"
        if not row["verified"]:
            return "not verified"
        try:
            src = os.stat(path)
            if row["kind"] == "link":
                if not os.path.samefile(path, rows[row["target"]]["src"]):
                    return "hardlink changed since the copy"
            elif (src.st_size, src.st_mtime_ns) != (row["size"], row["mtime"]):
                return "changed since the copy"
        except OSError as e:
            return f"old drive: {e.strerror}"
        try:
            if os.lstat(os.path.join(root, row["rel"])).st_size != row["size"]:
                return "wrong size on the new drive"
        except OSError:
            return "missing on the new drive"
        return ""

    out = []
    for folder, files in scan.tree.items():
        for name in files:
            full = f"{folder}/{name}"
            new = m.moved(full, scan.homes)[len(dest) + 1:]
            if reason := why(os.fsencode(full), os.fsencode(new)):
                out.append((full, reason))
    return out


def _size_links(path: str) -> tuple[int, int] | None:
    try:
        st = os.lstat(path)
    except OSError:
        return None
    return st.st_size, st.st_nlink


def judge_torrent(t: Torrent, new_save: str, homes: dict[str, str],
                  ) -> tuple[list[str], bool, int]:
    """Compare a torrent's files on both drives, *new_save* being its new save path.

    Returns:
        ``(files the new drive lacks, must stay stopped, files on neither drive)``.
    """
    unlocked, lacking, nowhere = set(t.unlocked), [], 0
    stop = not t.complete
    for f in t.files:
        there = m.moved(f"{t.save_path}/{f}", homes) or f"{new_save}/{f}"
        old, new = _size_links(f"{t.save_path}/{f}"), _size_links(there)
        if old is None and new is None:
            nowhere += 1
        elif new is None or (old and old[0] != new[0]):
            lacking.append(there)
        elif f in unlocked and new[1] > (old[1] if old else 1):
            stop = True     # shares the collection's data only since the copy
    return lacking, stop, nowhere


def app_changes(conn: sqlite3.Connection, homes: dict[str, str], sources: list[str], dest: str,
                full: bool) -> list[Change]:
    """List the app DB edits that make it use the new drive.

    Args:
        conn: Connection to the app DB (only read here).
        homes: Folders being switched, to their new paths.
        sources: Old drive roots.
        dest: New drive root.
        full: False for a trial, which leaves year routes and settings alone.
    """
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    out = []
    for where, paths in m.db_paths(conn).items():
        table, col = where.split(".")
        if table != "collection_mounts":
            out += [Change(table, col, p, new) for p in paths if (new := m.moved(p, homes))]
    if "collection_mounts" in tables:
        mounts = [(i, root.rstrip("/"), m.moved_root(root.rstrip("/"), sources, dest)) for i, root in
                  conn.execute("SELECT id, root_path FROM collection_mounts").fetchall()]
        have = {root: i for i, root, _ in mounts}
        taken = {r[0] for r in conn.execute("SELECT label FROM collection_mounts")}
        next_id = max((i for i, _, _ in mounts), default=0)
        for old_id, root, new_root in mounts:
            if new_root is None:
                continue
            if new_root not in have:
                label = PurePosixPath(dest).name
                if label in taken:
                    label = f"{label} {PurePosixPath(new_root).name}"
                next_id += 1
                taken.add(label)
                have[new_root] = next_id
                out.append(Change("collection_mounts", label, str(next_id), new_root))
            new_id = str(have[new_root])
            if "file_inventory" in tables:
                for u, new in sorted(homes.items()):
                    if not (u.startswith(root + "/") and new.startswith(new_root + "/")):
                        continue                                  # it left this root
                    rel, new_rel = u[len(root) + 1:], new[len(new_root) + 1:]
                    above = m.moved(str(PurePosixPath(u).parent), homes)
                    if above:       # its outer folder has been handled already
                        rel = f"{above[len(new_root) + 1:]}/{PurePosixPath(u).name}"
                    if rel == new_rel:
                        out.append(Change("file_inventory", rel, str(old_id), new_id))
                    else:
                        out.append(Change("file_inventory_name", "",
                                          f"{new_id if above else old_id}/{rel}",
                                          f"{new_id}/{new_rel}"))
            if full and "collection_routes" in tables:
                out += [Change("collection_routes", str(y), str(old_id), new_id) for (y,) in
                        conn.execute("SELECT year FROM collection_routes WHERE mount_id=?",
                                     (old_id,))]
    if full and "meta" in tables:
        hit = conn.execute("SELECT value FROM meta WHERE key=?", (PRIVATE_KEY,)).fetchone()
        if hit and m.split_mount(hit[0] or "", sources):
            out.append(Change("meta", PRIVATE_KEY, hit[0], f"{dest}/{m.PRIVATE}"))
    return out


def edit_app(conn: sqlite3.Connection, changes: Iterable[Change], back: bool = False) -> Counter:
    """Make (or, with *back*, reverse) app DB edits; returns rows changed per table.

    A value that is no longer what the edit expects is left alone.
    """
    done: Counter = Counter()
    for c in changes:
        a, b = (c.new, c.old) if back else (c.old, c.new)
        if c.what == "collection_mounts":
            if not back:
                cur = conn.execute("INSERT INTO collection_mounts (id, label, root_path) "
                                   "VALUES (?,?,?)", (int(c.old), c.col, c.new))
            else:
                used = any(conn.execute(f"SELECT 1 FROM {t} WHERE mount_id=? LIMIT 1",  # noqa: S608
                                        (int(c.old),)).fetchone()
                           for t in ("collection_routes", "file_inventory"))
                if used:
                    continue
                cur = conn.execute("DELETE FROM collection_mounts WHERE id=? AND root_path=?",
                                   (int(c.old), c.new))
        elif c.what == "file_inventory":        # '0' is the character after '/'
            cur = conn.execute(
                "UPDATE OR REPLACE file_inventory SET mount_id=? WHERE mount_id=? "
                "AND rel_path > ? AND rel_path < ?", (int(b), int(a), c.col + "/", c.col + "0"))
        elif c.what == "file_inventory_name":
            (a_id, a_rel), (b_id, b_rel) = a.split("/", 1), b.split("/", 1)
            cur = conn.execute(
                "UPDATE OR REPLACE file_inventory SET mount_id=?, rel_path=? || "
                "substr(rel_path, ?) WHERE mount_id=? AND rel_path > ? AND rel_path < ?",
                (int(b_id), b_rel, len(a_rel) + 1, int(a_id), a_rel + "/", a_rel + "0"))
        elif c.what == "collection_routes":
            cur = conn.execute("UPDATE collection_routes SET mount_id=? WHERE year=? AND "
                               "mount_id=?", (int(b), int(c.col), int(a)))
        elif c.what == "meta":
            cur = conn.execute("UPDATE meta SET value=? WHERE key=? AND value=?", (b, c.col, a))
        else:
            if (c.what, c.col) not in m.PATH_COLUMNS:
                raise DestError(f"unknown change: {c.what}.{c.col}")
            mode = "OR REPLACE " if c.what in KEYED else ""
            cur = conn.execute(f'UPDATE {mode}"{c.what}" SET "{c.col}"=? WHERE "{c.col}"=?',  # noqa: S608
                               (b, a))
            if c.what == "my_collection" and cur.rowcount:
                conn.execute("UPDATE my_collection SET folder_name=? WHERE disk_path=?",
                             (PurePosixPath(b).name, b))
        done[c.what] += cur.rowcount
    return done


Edit = tuple[object, str, str, bool, tuple[list[str], list[str]] | None]


def edit_torrents(conn: sqlite3.Connection, edits: Iterable[Edit]) -> int:
    """Change save paths and file names in torrents.db.

    An edit is ``(torrent_id, old path, new path, leave stopped, (old, new file names)
    or None)``. A torrent that no longer holds the old values is left alone.
    """
    n = 0
    for key, old, new, stop, files in edits:
        row = conn.execute("SELECT target_save_path, libtorrent_resume_data FROM torrents "
                           "WHERE torrent_id=?", (key,)).fetchone()
        if row is None or row[0].rstrip("/") != old:
            continue
        blob = set_save_path(row[1], old, new)
        if files:
            try:
                blob = set_files(blob, *files)
            except NamesChanged:
                continue
        conn.execute("UPDATE torrents SET target_save_path=?, libtorrent_resume_data=?, "
                     "stopped=MAX(stopped, ?) WHERE torrent_id=?", (new, blob, int(stop), key))
        n += 1
    return n


def backup(src: Path, folder: Path, stamp: str) -> Path:
    """Copy a live SQLite database and check the copy."""
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"pre_{stamp}_{src.name}"
    a, b = sqlite3.connect(f"{src.resolve().as_uri()}?mode=ro", uri=True), sqlite3.connect(out)
    try:
        a.backup(b)
        if b.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise DestError(f"backup of {src} is not usable")
    finally:
        a.close()
        b.close()
    return out


def _journal(out: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(out / "switch.db")
    conn.executescript(_SCHEMA)
    return conn


def _write(path: Path) -> sqlite3.Connection:
    """Open a database for one all-or-nothing edit and lock it."""
    conn = sqlite3.connect(path, isolation_level=None, timeout=10)
    conn.execute("PRAGMA synchronous=FULL")
    conn.execute("BEGIN EXCLUSIVE")
    return conn


def _edit_both(args: argparse.Namespace, torrents: list[Edit],
               changes: list[Change], back: bool) -> tuple[int, Counter]:
    """Edit both databases; neither is changed when either edit fails."""
    qbt = app = None
    try:
        qbt, app = _write(args.qbt_db), _write(args.db)
        n = edit_torrents(qbt, torrents)
        done = edit_app(app, changes, back)
        if busy := running():
            raise DestError(f"{' and '.join(busy)} was started meanwhile")
        qbt.execute("COMMIT")
        app.execute("COMMIT")
        return n, done
    finally:
        for conn in (qbt, app):
            if conn is not None:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                conn.close()


def _examples(title: str, items: list[str]) -> None:
    sys.stdout.write(f"{title}: {len(items):,}\n")
    for x in items[:10]:
        sys.stdout.write(f"  {show(x)}\n")
    if len(items) > 10:
        sys.stdout.write(f"  and {len(items) - 10:,} more\n")


def _paths(args: argparse.Namespace) -> tuple[list[str], str]:
    return ([str(PurePosixPath(s)) for s in (args.source or m.SOURCES)],
            str(PurePosixPath(args.dest)))


def _closed(apply: bool) -> bool:
    """Say which programs must be closed; True when the run may go on."""
    if not (busy := running()):
        return True
    sys.stdout.write(f"{'REFUSED: close' if apply else 'Close before --apply:'} "
                     f"{' and '.join(busy)}\n")
    return not apply


def off_dest(conn: sqlite3.Connection, dest: str) -> tuple[list[str], list[str]]:
    """Collection folders recorded elsewhere, and those on *dest* that do not exist."""
    paths = [r[0] for r in conn.execute("SELECT DISTINCT disk_path FROM my_collection")]
    here = [p for p in paths if p.startswith(dest + "/")]
    return [p for p in paths if not p.startswith(dest + "/")], [
        p for p in here if not os.path.isdir(p)]


def switch(args: argparse.Namespace) -> int:
    """Point the app and qBittorrent at the copy; a dry run without ``--apply``.

    Returns:
        0 when it can be (or was) done.
    """
    say = sys.stdout.write
    sources, dest = _paths(args)
    lbs = set(args.lb or ())
    state_path = args.out / "copy_state.db"
    if gone := [p for p in (*sources, dest) if not os.path.ismount(p)]:
        say(f"BLOCKED: not mounted: {', '.join(gone)}\n")
        return 1
    if not state_path.exists():
        say("BLOCKED: nothing has been copied yet\n")
        return 1
    if not args.qbt_db.exists():
        say(f"BLOCKED: {args.qbt_db} not found\n")
        return 1
    if not _closed(args.apply):
        return 1
    try:
        with single_run(args.out):
            return _switch(args, sources, dest, lbs, state_path)
    except (DestError, sqlite3.Error, ValueError, OSError) as e:
        say(f"STOPPED: {e}\n")
        if args.apply:
            say("Run switch --apply again, or rollback --apply to undo what was changed.\n")
        return 1


def _switch(args: argparse.Namespace, sources: list[str], dest: str, lbs: set[int],
            state_path: Path) -> int:
    say = sys.stdout.write
    ro = sqlite3.connect(f"{args.db.resolve().as_uri()}?mode=ro", uri=True)
    say("Walking the old drives to see whether the copy is still current\n")
    sys.stdout.flush()
    units, problems, scan, _ = m.survey(ro, sources, dest, lbs)
    bad = [f"{p[0]}: {p[1]}" for p in problems
           if p[0].startswith(("refused", "missing collection", "collection folder not"))]
    bad += [f"unreadable: {e}" for e in scan.unreadable]
    bad += [f"{why}: {path}" for path, why in not_ready(scan, dest, state_path)]
    homes = scan.homes
    bad += [f"missing on the new drive: {new}" for new in homes.values()
            if not os.path.isdir(new)]

    moving, stopped, lacking, nowhere, parts = [], [], [], 0, []
    for t in read_torrents(args.qbt_db, sources):
        if not m.in_units(t.content, units):
            continue
        new_save = m.moved_save(t.save_path, t.content, homes)
        if new_save is None:
            bad.append(f"cannot tell the new folder of torrent: {t.name}")
            continue
        lack, stop, absent = judge_torrent(t, new_save, homes)
        lacking += lack
        nowhere += absent
        if m.split_mount(t.download_path, sources):
            bad.append(f"torrent has its own download folder: {t.name}")
        moving.append((t, new_save, stop))
        if stop:
            stopped.append(t.name)
        # Pieces of unwanted files wait in a hidden file beside the torrent.
        part = f".{t.infohash}.parts"
        if os.path.exists(f"{t.save_path}/{part}") and not os.path.lexists(f"{new_save}/{part}"):
            parts.append((f"{t.save_path}/{part}", f"{new_save}/{part}"))
    bad += [f"torrent file not on the new drive: {p}" for p in lacking]
    changes = app_changes(ro, homes, sources, dest, full=not lbs)
    ro.close()

    say(f"\nSwitching {len(units):,} folders to {dest}\n  {len(moving):>7,}  torrents\n"
        f"  {len(m.renamed(homes)):>7,}  folders with a new name\n")
    for what, n in sorted(Counter(c.what for c in changes).items()):
        say(f"  {n:>7,}  {what}\n")
    if nowhere:
        say(f"{nowhere:,} torrent files are on neither drive; as before, not blocking\n")
    if stopped:
        _examples("Torrents left stopped; lock them before starting", stopped)
    if bad:
        _examples("\nNOT READY, run copy --apply and verify again", sorted(bad))
        return 1
    if not units:
        say("Nothing left to switch\n")
        return 0
    if not args.apply:
        say("READY. Dry run: nothing changed. Add --apply to switch.\n")
        return 0

    stamp = time.strftime("lb_switch_%Y%m%d_%H%M%S")
    for db in (args.db, args.qbt_db):
        say(f"Backup: {backup(db, args.backups, stamp)}\n")
    journal = _journal(args.out)
    edits = []
    for t, new_save, stop in moving:
        names = new_files(t, new_save, homes)
        edits.append((t.key, t.save_path, new_save, stop,
                      (t.every, names) if names != t.every else None))
    with journal:
        journal.executemany(
            "INSERT INTO changes (batch, what, col, old, new) VALUES (?,?,?,?,?)",
            [(stamp, "torrent", t.infohash, old, new)
             for (t, _, _), (_, old, new, _, _) in zip(moving, edits, strict=True)]
            + [(stamp, "torrent_files", t.infohash, json.dumps(e[4][0]), json.dumps(e[4][1]))
               for (t, _, _), e in zip(moving, edits, strict=True) if e[4]]
            + [(stamp, c.what, c.col, c.old, c.new) for c in changes])
    journal.close()
    for old, new in parts:
        shutil.copy2(old, new)
    n, done = _edit_both(args, edits, changes, back=False)
    say(f"Changed {n:,} torrents and {sum(done.values()):,} app rows\n")
    with sqlite3.connect(f"{args.db.resolve().as_uri()}?mode=ro", uri=True) as ro:
        elsewhere, missing = off_dest(ro, dest)
    if missing or (elsewhere and not lbs):
        _examples("Collection folders missing on the new drive", missing)
        _examples("Collection folders still elsewhere", elsewhere)
        return 1
    say("SWITCHED. Start qBittorrent, wait until it has loaded, then run confirm.\n")
    return 0


def confirm(args: argparse.Namespace) -> int:
    """Ask the running qBittorrent, and the app DB, whether the switch worked."""
    say = sys.stdout.write
    _, dest = _paths(args)
    if not (args.out / "switch.db").exists():
        say("Nothing has been switched yet\n")
        return 1
    journal = _journal(args.out)
    want = dict(journal.execute(
        "SELECT col, new FROM changes WHERE what='torrent' AND undone=0 ORDER BY id").fetchall())
    journal.close()
    try:
        live = {t["hash"]: t for t in m.qbt_torrents()}
    except (requests.RequestException, RuntimeError) as e:
        say(f"BLOCKED: cannot ask qBittorrent, is it running? {e}\n")
        return 1
    bad, checking = [], 0
    for h, path in want.items():
        t = live.get(h)
        if t is None:
            bad.append(f"not in qBittorrent: {h}")
        elif t["save_path"].rstrip("/") != path:
            bad.append(f"other folder: {t['name']}")
        elif t["state"] in ("missingFiles", "error", "unknown"):
            bad.append(f"{t['state']}: {t['name']}")
        elif t["state"].startswith("checking") or t["state"] == "moving":
            checking += 1
        elif t["progress"] < 1:
            bad.append(f"incomplete: {t['name']}")
    conn = sqlite3.connect(f"{args.db.resolve().as_uri()}?mode=ro", uri=True)
    elsewhere, missing = off_dest(conn, dest)
    conn.close()
    say(f"Torrents switched         {len(want):,}\n  good                    "
        f"{len(want) - len(bad) - checking:,}\n  still being checked     {checking:,}\n"
        f"Collection folders not on {dest}: {len(elsewhere):,} (a trial leaves the rest)\n")
    if bad:
        _examples("Torrents with a problem", bad)
    if missing:
        _examples("Collection folders missing on the new drive", missing)
    ok = not (bad or missing or checking)
    say("CONFIRMED\n" if ok else "NOT CONFIRMED\n")
    return int(not ok)


def rollback(args: argparse.Namespace) -> int:
    """Point the app and qBittorrent back at the old drives.

    Only values the switch set, and that still hold, are changed back. Anything
    filed on the new drive since then stays recorded there.
    """
    say = sys.stdout.write
    sources, _ = _paths(args)
    if gone := [s for s in sources if not os.path.ismount(s)]:
        say(f"BLOCKED: not mounted: {', '.join(gone)}\n")
        return 1
    if not (args.out / "switch.db").exists():
        say("Nothing has been switched yet\n")
        return 1
    if not _closed(args.apply):
        return 1
    try:
        with single_run(args.out):
            journal = _journal(args.out)
            rows = journal.execute("SELECT id, what, col, old, new FROM changes WHERE undone=0 "
                                   "ORDER BY id DESC").fetchall()
            changes = [Change(*r[1:]) for r in rows
                       if r[1] not in ("torrent", "torrent_files")]
            files = {r[2]: (json.loads(r[4]), json.loads(r[3])) for r in rows
                     if r[1] == "torrent_files"}
            back = {r[2]: (r[4], r[3]) for r in rows if r[1] == "torrent"}
            lost = sorted({c.old for c in changes if c.what == "my_collection"
                           and not os.path.isdir(c.old)})
            if lost:
                _examples("BLOCKED: no longer on the old drives", lost)
                return 1
            # In the switch's own order a mount comes before its users; reversed, last.
            say(f"Undoing {len(back):,} torrents and {len(changes):,} app changes\n")
            if not rows or not args.apply:
                say("Dry run: nothing changed. Add --apply to roll back.\n" if rows else "")
                return 0
            stamp = time.strftime("lb_rollback_%Y%m%d_%H%M%S")
            for db in (args.db, args.qbt_db):
                say(f"Backup: {backup(db, args.backups, stamp)}\n")
            conn = sqlite3.connect(f"{args.qbt_db.resolve().as_uri()}?mode=ro", uri=True)
            edits = []
            for key, blob in conn.execute("SELECT torrent_id, libtorrent_resume_data "
                                          "FROM torrents"):
                resume, _ = bdecode(blob)
                infohash = resume.get(b"info-hash", b"").hex()
                if hit := back.get(infohash):
                    edits.append((key, *hit, False, files.get(infohash)))
            conn.close()
            n, done = _edit_both(args, edits, changes, back=True)
            with journal:
                journal.executemany("UPDATE changes SET undone=1 WHERE id=?",
                                    [(r[0],) for r in rows])
            journal.close()
    except (DestError, sqlite3.Error, ValueError, OSError) as e:
        say(f"STOPPED: {e}\n")
        return 1
    say(f"ROLLED BACK {n:,} torrents and {sum(done.values()):,} app rows. "
        "The copy on the new drive is untouched.\n")
    return 0
