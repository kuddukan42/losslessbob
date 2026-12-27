#!/usr/bin/env python3
"""Give each LB folder the paths and names its lbdir lists.

Files are matched by MD5 only, from the values stored during the move and the info-file
fill, so no audio is read. Every rename stays inside the LB folder; nothing is copied,
overwritten or deleted, except folders the renames leave empty.

Without --apply this only plans. With it, each LB folder is renamed as one step: files of a
torrent through qBittorrent (renameFile), the others directly; then every file is checked to
be the same one (size, date, inode), and the app's stored paths follow. If anything goes
wrong the folder is put back. path_done.jsonl records each folder before it is touched, and
--undo puts folders back from it. The app database is backed up first.

An LB folder is planned whole or held whole. Held:
  * its audio does not match LB's checksums (being reviewed separately)
  * it holds several LB numbers, or its lbdirs describe separate sets
  * listed audio is missing, or a file changed since its MD5 was stored
  * a wanted name is garbled, outside the folder, or taken by another listed file or by
    unlisted audio
  * a file to rename is in an incomplete torrent, or would leave the torrent's own folder

An unlisted info file that has a wanted name moves to ``extras/``. Only an LB's own lbdirs
count, never one with ``xref`` in its name or one of another LB.

Where the lbdir's name differs only in symbols it could not write, the present spelling
stays (``Senor`` with a tilde, a question mark NTFS refuses).

Usage:
  .venv/bin/python3 tools/restore_lbdir_paths.py [--lb 178 2272]     plan only
  .venv/bin/python3 tools/restore_lbdir_paths.py --apply [--lb ...]
  .venv/bin/python3 tools/restore_lbdir_paths.py --undo --lb 178
Reads data/exports/media8_audit/; writes path_plan.csv and path_held.csv there.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import requests

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from backend.checksum_utils import (  # noqa: E402
    _is_unreconcilable_entry,
    _norm_fname,
    is_problem_evidence,
    parse_lbdir_file,
)
from tools.fill_info_files import (  # noqa: E402
    AUDIT,
    DRIVE,
    SITE,
    STATE,
    Qbt,
    free_aside,
    is_audio,
    is_own_lbdir,
    torrent_paths,
)
from tools.lb_migrate import DB, QBT_DB  # noqa: E402
from tools.lb_migrate_names import ntfs_safe_path  # noqa: E402

FIXABLE = ("right file, wrong folder", "right file, other name",
           "ok, name differs in case/symbols")
JOURNAL = "path_done.jsonl"
Owner = dict[str, list[tuple[str, str]]]      # file: [(torrent hash, its save path)]
Torrents = dict[str, list[tuple[str, str, bool]]]


class Hold(Exception):
    """This folder must not be changed; the text says why."""


def loose(name: str) -> str:
    """A name without case and symbols."""
    return re.sub(r"[^a-z0-9/]+", "_", name.lower())


def wanted_name(listed: str, present: str) -> str:
    """The path to give *present*, from the lbdir's *listed* path.

    Raises:
        Hold: When the listed name is garbled and says something else than *present*.
    """
    if {"", ".", ".."} & set(listed.split("/")):      # also a leading or double slash
        raise Hold("lbdir name leaves the folder")
    base, now = os.path.basename(listed), os.path.basename(present)
    odd = "?" in base or not base.isascii() or ntfs_safe_path(base) != base
    if odd and loose(base) == loose(now):
        base = now
    elif "?" in base or "\ufffd" in base:
        raise Hold("lbdir name is garbled")
    folder = os.path.dirname(listed)
    if "?" in folder or "\ufffd" in folder:
        raise Hold("lbdir name is garbled")
    return ntfs_safe_path(f"{folder}/{base}" if folder else base)


def match(listed: dict[str, str], have: dict[str, str],
          aside: Callable[[str], str] = lambda p: f"extras/{p}") -> dict[str, str]:
    """Pair files with listed names.

    Args:
        listed: ``{lbdir path: MD5}``.
        have: ``{present path: MD5}``.
        aside: Gives a free path in ``extras/`` for a file that is in the way.

    Returns:
        ``{present path: new path}`` for the files that must be renamed.

    Raises:
        Hold: See the module text.
    """
    norm = {_norm_fname(p): p for p in have}
    free, todo = set(have), []
    for name, md5 in listed.items():
        now = norm.get(name) or norm.get(_norm_fname(ntfs_safe_path(name)))
        if now in free and have[now] == md5:
            free.discard(now)
        else:
            todo.append((name, md5))
    by_md5: dict[str, list[str]] = defaultdict(list)
    for p in sorted(free):
        by_md5[have[p]].append(p)
    moves: dict[str, str] = {}
    # Same basename first, so equal files (silence, noname.md5) keep their own name.
    for same in (True, False):
        rest = []
        for name, md5 in todo:
            hits = [p for p in by_md5[md5] if not same
                    or loose(os.path.basename(p)) == loose(os.path.basename(name))]
            if not hits:
                rest.append((name, md5))
                continue
            by_md5[md5].remove(hits[0])
            new = wanted_name(name, hits[0])
            if new != hits[0]:
                moves[hits[0]] = new
        todo = rest
    # The lbdir may list equal files twice while the folder has one; that is not a gap.
    if any(is_audio(n) and md5 not in have.values() for n, md5 in todo):
        raise Hold("listed audio is missing or differs")
    # One folder must not end up in two spellings (D1 and d1): the files that would stay
    # in the old spelling move along.
    spelled: dict[str, str] = {}
    for new in [*moves.values(), *(p for p in have if p not in moves and p not in free)]:
        for d in parents(new):
            if spelled.setdefault(d.lower(), d) != d:
                raise Hold("lbdir spells one folder in two ways")
    for p in have:
        folder = os.path.dirname(p)
        if p not in moves and folder:
            for d in reversed(parents(p)):
                if d.lower() in spelled:
                    if spelled[d.lower()] != d:
                        moves[p] = spelled[d.lower()] + p[len(d):]
                    break
    wanted = {n.lower() for n in moves.values()}
    for p in sorted(free - set(moves)):
        if p.lower() in wanted:
            if is_audio(p):
                raise Hold("a wanted name is taken by unlisted audio")
            moves[p] = aside(p)
    stay = {p.lower() for p in have if p not in moves}
    new = [n.lower() for n in moves.values()]
    if len(set(new)) != len(new):
        raise Hold("two files want the same name")
    if stay & set(new):
        raise Hold("a wanted name is taken by another file")
    dirs = {"/".join(p.split("/")[:i]) for p in [*stay, *new] for i in range(1, p.count("/") + 1)}
    if dirs & (stay | set(new)):
        raise Hold("a file and a folder want the same name")
    return moves


def check_torrents(folder: str, moves: dict[str, str],
                   torrents: Torrents) -> Owner:
    """The torrents of every file that belongs to one or more.

    Raises:
        Hold: When a torrent cannot follow.
    """
    out: Owner = {}
    for old, new in moves.items():
        path = f"{folder}/{old}"
        for infohash, inside, usable in torrents.get(path.lower(), []):
            if not usable or not path.endswith(f"/{inside}"):
                raise Hold("its torrent is incomplete or spells the name differently")
            save = path[:-len(inside)]
            root = inside.split("/", 1)[0] + "/" if "/" in inside else ""
            if not root or not f"{folder}/{new}".startswith(save + root):
                raise Hold("a file would leave its torrent's folder")
            out.setdefault(old, []).append((infohash, save))
    return out


def recorded(folders: set[str]) -> dict[str, tuple[int, int | None, str]]:
    """``{path on the drive: (size, date, MD5)}`` for *folders* (relative to the drive)."""
    conn = sqlite3.connect(f"file:{STATE}?mode=ro", uri=True)
    rows = {os.fsdecode(r): (s, m, h, os.fsdecode(t) if t else "") for r, s, m, h, t in
            conn.execute("SELECT rel, size, mtime, md5, target FROM files WHERE current=1")}
    conn.close()
    out = {}
    for rel, (size, mtime, md5, target) in rows.items():
        if not any(p in folders for p in parents(rel)):
            continue
        src = rows.get(target)
        md5, mtime = md5 or (src[2] if src else None), mtime or (src[1] if src else None)
        if md5:
            out[rel] = (size, mtime, md5)
    return out


def parents(rel: str) -> list[str]:
    """Every folder above *rel*."""
    parts = rel.split("/")
    return ["/".join(parts[:i]) for i in range(1, len(parts))]


def filled() -> dict[str, str]:
    """MD5s of the files the info-file fill placed or moved aside, by full path."""
    out = {}
    path = AUDIT / "info_fill_done.csv"
    if path.exists():
        with path.open(newline="", errors="surrogateescape") as fh:
            for r in csv.DictReader(fh):
                if r["result"] == "done":
                    out[f"{r['folder']}/{r['name']}"] = r["md5"]
                    if r["aside"]:
                        out[f"{r['folder']}/{r['aside']}"] = r["old_md5"]
    return out


def follow_renames(rec: dict[str, tuple[int, int | None, str]], fill: dict[str, str]) -> None:
    """Give both lists the paths files have since this script renamed them."""
    path, begun = AUDIT / JOURNAL, {}
    for line in path.read_text().splitlines() if path.exists() else []:
        e = json.loads(line)
        if e["event"] == "start":
            begun[e["lb"]] = e
        elif e["event"] in ("done", "undone"):
            full, moves = begun[e["lb"]]["folder"], begun[e["lb"]]["moves"]
            for known, base in ((rec, full[len(str(DRIVE)) + 1:]), (fill, full)):
                gone = {n: known.pop(f"{base}/{o}", None) for o, n in moves.items()}
                known.update({f"{base}/{n}": v for n, v in gone.items() if v is not None})


def present(folder: str, rec: dict[str, tuple[int, int | None, str]],
            fill: dict[str, str]) -> dict[str, str]:
    """``{path inside the folder: MD5}``; names and dates are read, no contents.

    Raises:
        Hold: When an audio file is not the one whose MD5 was stored.
    """
    out = {}
    for base, _, names in os.walk(folder):
        for n in names:
            path = f"{base}/{n}"
            inside = path[len(folder) + 1:]
            if is_problem_evidence(inside):
                continue
            md5 = fill.get(path)
            if md5 is None:
                st, r = os.stat(path), rec.get(path[len(str(DRIVE)) + 1:])
                if r and r[0] == st.st_size and (
                        r[1] is None or abs(r[1] - st.st_mtime_ns) < 2_000_000_000):
                    md5 = r[2]
                elif is_audio(n):
                    raise Hold("audio changed since its MD5 was stored")
            out[inside] = md5 or f"unknown:{inside}"
    return out


def lbdir_names(paths: list[str]) -> dict[str, str]:
    """``{listed path: MD5}`` over an LB's lbdirs.

    Raises:
        Hold: When they describe separate sets or disagree.
    """
    out: dict[str, str] = {}
    sets = []
    for p in paths:
        rows = [(n, h) for n, h in parse_lbdir_file(p)["md5"]
                if not _is_unreconcilable_entry(n) and not n.startswith("[shntool]")]
        for n, h in rows:
            if out.setdefault(n, h) != h:
                raise Hold("lbdir gives two MD5s for one name")
        audio = {n for n, _ in rows if is_audio(n)}
        if audio:
            sets.append(audio)
    if any(not (a <= b or b <= a) for a in sets for b in sets):
        raise Hold("its lbdirs describe separate sets")
    return out


class Mover:
    """Renames files of one LB folder, through qBittorrent where a torrent holds them."""

    def __init__(self, folder: str, owner: Owner, qbt: Qbt | None) -> None:
        self.folder, self.owner, self.qbt = folder, owner, qbt
        self.done: list[tuple[str, str, str]] = []       # (now at, was at, key in owner)

    def one(self, src: str, dst: str, key: str) -> None:
        """Rename one file; *key* is its name in ``owner``."""
        a, b = f"{self.folder}/{src}", f"{self.folder}/{dst}"
        if not Path(b).resolve().is_relative_to(Path(self.folder).resolve()):
            raise ValueError(f"outside the LB folder: {dst}")
        if os.path.lexists(b):
            raise ValueError(f"already there: {dst}")
        os.makedirs(os.path.dirname(b), exist_ok=True)
        if key not in self.owner:
            os.rename(a, b)
        else:
            if self.qbt is None:
                raise ValueError("qBittorrent is not connected")
            followed = []
            try:
                for infohash, save in self.owner[key]:
                    self.follow(infohash, save, a, b)
                    followed.append((infohash, save))
            except (OSError, ValueError, requests.RequestException):
                for infohash, save in reversed(followed):
                    self.follow(infohash, save, b, a)
                raise
        self.done.append((dst, src, key))

    def follow(self, infohash: str, save: str, a: str, b: str) -> None:
        """Make one torrent use *b* for *a*.

        The first torrent of a file moves it; for the others it is already there, and
        only the path they keep changes.
        """
        old, new = a[len(save):], b[len(save):]
        if self.qbt.files(infohash).get(old) != 1:
            raise ValueError(f"not complete in its torrent: {old}")
        self.qbt.rename(infohash, old, new)
        for _ in range(200):
            if os.path.lexists(b) and not os.path.lexists(a) and (
                    new in self.qbt.files(infohash)):
                return
            time.sleep(0.05)
        raise ValueError(f"qBittorrent did not move {old}; check this torrent")

    def back(self) -> None:
        """Take every rename back, last one first."""
        for now, was, key in reversed(self.done[:]):
            self.one(now, was, key)
        self.done.clear()


def temp_name(path: str, i: int) -> str:
    """Where file number *i* waits while its new name is still in use."""
    return os.path.join(os.path.dirname(path), f".lbpath-{time.time_ns():x}-{i}.tmp")


def listing(folder: str) -> dict[str, tuple[int, int, int]]:
    """``{path: (size, date, inode)}`` of a folder."""
    out = {}
    for base, _, names in os.walk(folder):
        for n in names:
            st = os.lstat(f"{base}/{n}")
            out[f"{base}/{n}"[len(folder) + 1:]] = (st.st_size, st.st_mtime_ns, st.st_ino)
    return out


def drop_empty(folder: str, files: list[str]) -> None:
    """Remove the folders above *files* that are empty now."""
    for d in sorted({d for f in files for d in parents(f)}, key=len, reverse=True):
        path = f"{folder}/{d}"
        if os.path.isdir(path) and not os.listdir(path):
            os.rmdir(path)


def rename_folder(folder: str, moves: dict[str, str], owner: Owner,
                  qbt: Qbt | None) -> None:
    """Carry out one folder's renames, or leave it as it was.

    Raises:
        OSError, ValueError, requests.RequestException: The folder was put back. A
        ``RuntimeError`` means that putting it back failed too.
    """
    before = listing(folder)
    if missing := [o for o in moves if o not in before]:
        raise ValueError(f"no longer there: {missing[0]}")
    m = Mover(folder, owner, qbt)
    try:
        # A file whose present name another one needs steps aside first.
        needed = set(moves.values())
        wait = {o: temp_name(o, i) for i, o in enumerate(moves) if o in needed}
        for old, tmp in wait.items():
            m.one(old, tmp, old)
        for old, new in moves.items():
            m.one(wait.get(old, old), new, old)
        if listing(folder) != {moves.get(p, p): v for p, v in before.items()}:
            raise ValueError("the folder does not hold the same files afterwards")
    except (OSError, ValueError, requests.RequestException) as e:
        try:
            m.back()
            drop_empty(folder, list(moves.values()))
            if listing(folder) != before:
                raise ValueError("files differ")
        except (OSError, ValueError, requests.RequestException) as e2:
            raise RuntimeError(f"{e}; and putting it back failed: {e2}") from e
        raise
    drop_empty(folder, list(moves))


def update_db(conn: sqlite3.Connection, folder: str, moves: dict[str, str]) -> int:
    """Make the app's stored paths follow; one transaction. Returns the rows changed."""
    sets = [("pipeline_file_hash", "folder_path", folder, "")]
    for mount, root in conn.execute("SELECT id, root_path FROM collection_mounts").fetchall():
        if folder.startswith(root.rstrip("/") + "/"):
            sets.append(("file_inventory", "mount_id", mount, folder[len(root.rstrip("/")) + 1:]
                         + "/"))
    n = 0
    with conn:
        for table, col, val, pre in sets:
            there = [(o, w) for o, w in moves.items() if conn.execute(
                f"SELECT 1 FROM {table} WHERE {col}=? AND rel_path=?",  # noqa: S608 - fixed names
                (val, pre + o)).fetchone()]
            for i, (old, _) in enumerate(there):         # names may swap: go through a third
                conn.execute(f"UPDATE {table} SET rel_path=?"  # noqa: S608 - fixed names
                             f" WHERE {col}=? AND rel_path=?",
                             (f"{pre}\x00{i}", val, pre + old))
            for i, (_, new) in enumerate(there):
                n += conn.execute(
                    f"UPDATE OR REPLACE {table} SET rel_path=?"  # noqa: S608 - fixed names
                    f" WHERE {col}=? AND rel_path=?",
                    (pre + new, val, f"{pre}\x00{i}")).rowcount
    return n


def db_followed(conn: sqlite3.Connection, folder: str, moves: dict[str, str]) -> bool:
    """Whether the stored paths are already the new ones (asked after a cut-off)."""
    fresh = [n for n in moves.values() if n not in moves]
    roots = [(m, r.rstrip("/") + "/") for m, r in conn.execute(
        "SELECT id, root_path FROM collection_mounts") if folder.startswith(r.rstrip("/") + "/")]
    return any(conn.execute("SELECT 1 FROM file_inventory WHERE mount_id=? AND rel_path=?",
                            (m, f"{folder[len(root):]}/{n}")).fetchone()
               for m, root in roots for n in fresh)


def note(**event: object) -> None:
    """Add one line to the journal and make sure it is on disk."""
    with (AUDIT / JOURNAL).open("a") as fh:
        fh.write(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), **event}) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def journal() -> dict[int, dict]:
    """The last ``start`` of each LB, with ``end`` set to how it ended.

    A step that was put back changed nothing, so the one before it counts.
    """
    out: dict[int, dict] = {}
    path = AUDIT / JOURNAL
    for line in path.read_text().splitlines() if path.exists() else []:
        e = json.loads(line)
        if e["event"] == "start":
            out[e["lb"]] = {**e, "end": None, "before": out.get(e["lb"])}
        elif e["event"] == "put back":
            if prior := out.pop(e["lb"])["before"]:
                out[e["lb"]] = prior
        else:
            out[e["lb"]]["end"] = e["event"]
    return out


def open_steps() -> set[int]:
    """LBs whose last step has no clean end."""
    return {lb for lb, e in journal().items() if e["end"] in (None, "broken")}


def backup() -> Path:
    """Copy the app database and check the copy."""
    path = REPO / "data" / "backups" / f"pre_lbdir_paths_{datetime.now():%Y%m%d_%H%M%S}.db"
    src, dst = sqlite3.connect(f"file:{DB}?mode=ro", uri=True), sqlite3.connect(path)
    try:
        src.backup(dst)
        if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise SystemExit(f"The database backup is not sound: {path}")
    finally:
        src.close()
        dst.close()
    return path


def app_db() -> sqlite3.Connection:
    """The live app database, for writing."""
    return sqlite3.connect(DB, timeout=60)


def step(lb: int, folder: str, moves: dict[str, str], owner: Owner,
         qbt: Qbt | None, conn: sqlite3.Connection, end: str, db: bool = True) -> str:
    """Rename one folder and update the database; returns a problem, or nothing."""
    ids = {p: v[2] for p, v in listing(folder).items() if p in moves}
    note(event="start", lb=lb, folder=folder, moves=moves, owner=owner, ids=ids)
    try:
        rename_folder(folder, moves, owner, qbt)
    except RuntimeError as e:
        note(event="broken", lb=lb, why=str(e))
        raise SystemExit(f"LB-{lb} is half renamed, stopping: {e}") from e
    except (OSError, ValueError, requests.RequestException) as e:
        note(event="put back", lb=lb, why=str(e))
        return str(e)
    rows = update_db(conn, folder, moves) if db else 0
    note(event=end, lb=lb, rows=rows)
    return ""


def apply(work: list[tuple[int, str, dict[str, str], Owner]]) -> int:
    """Rename every planned folder."""
    say = sys.stdout.write
    say(f"Database backup: {backup()}\n")
    qbt = Qbt() if any(w[3] for w in work) else None
    conn, bad, last = app_db(), 0, time.time()
    for i, (lb, folder, moves, owner) in enumerate(work, 1):
        if why := step(lb, folder, moves, owner, qbt, conn, "done"):
            bad += 1
            say(f"LB-{lb} left as it was: {why}\n")
        if time.time() - last > 60:
            last = time.time()
            say(f"{i} of {len(work)} LBs\n")
            sys.stdout.flush()
    conn.close()
    say(f"Renamed {len(work) - bad} LBs, {bad} left as they were\n")
    return 1 if bad else 0


def undo(lbs: set[int]) -> int:
    """Put folders back from the journal, also ones a run was cut off in."""
    log, bad = journal(), 0
    say = sys.stdout.write
    say(f"Database backup: {backup()}\n")
    conn = app_db()
    for lb in sorted(lbs):
        e = log.get(lb)
        if not e or e["end"] == "undone":
            say(f"LB-{lb}: nothing to undo\n")
            continue
        folder, moves, owner = e["folder"], {}, {}
        clean, there = e["end"] in ("done", "undone"), listing(e["folder"])
        at = {v[2]: p for p, v in there.items()}
        for old, new in e["moves"].items():
            # After a cut-off a name says nothing about which file has it; the inode does.
            now = new if clean else at.get(e["ids"].get(old))
            if now is None or now not in there:
                raise SystemExit(f"LB-{lb}: cannot find the file that was {old}")
            if now != old:
                moves[now] = old
                if old in e["owner"]:
                    held = e["owner"][old]        # the first runs wrote one torrent per file
                    owner[now] = [held] if isinstance(held[0], str) else held
        # The database follows last, so after a cut-off it normally has the old paths still.
        db = clean or db_followed(conn, folder, e["moves"])
        qbt = Qbt() if owner else None
        if why := step(lb, folder, moves, owner, qbt, conn, "undone", db):
            bad += 1
            say(f"LB-{lb} not undone: {why}\n")
        else:
            say(f"LB-{lb}: {len(moves)} files put back\n")
    conn.close()
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    """Command line entry point."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lb", type=int, nargs="+", help="only these LB numbers")
    ap.add_argument("--qbt-db", type=Path, default=QBT_DB)
    ap.add_argument("--apply", action="store_true", help="rename the files")
    ap.add_argument("--undo", action="store_true", help="put the folders of --lb back")
    a = ap.parse_args(argv)
    if not os.path.ismount(DRIVE):
        raise SystemExit(f"{DRIVE} is not mounted")
    if a.undo:
        if not a.lb or a.apply:
            raise SystemExit("--undo needs --lb and no --apply")
        return undo(set(a.lb))
    if a.apply and (cut := sorted(open_steps())):
        raise SystemExit(f"An earlier run was cut off in LB {cut}; run --undo --lb for it first")

    def read(name: str) -> list[dict[str, str]]:
        with (AUDIT / name).open(newline="", errors="surrogateescape") as fh:
            return list(csv.DictReader(fh))

    lbs = {int(r["lb"]) for r in read("lbdir_issues.csv") if r["result"] in FIXABLE}
    review = {int(r["lb"]) for r in read("db_audio_verdict.csv")
              if r["ffp_result"] != "all FFPs match"}
    if a.lb:
        lbs &= set(a.lb)
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    where = dict(conn.execute("SELECT lb_number, disk_path FROM my_collection"))
    conn.close()
    sharing = Counter(where.values())
    manifests: dict[int, list[str]] = defaultdict(list)
    for e in os.scandir(SITE):
        if (m := re.match(r"LBF-(\d+)-", e.name)) and int(m[1]) in lbs and is_own_lbdir(e.name):
            manifests[int(m[1])].append(e.path)
    rec = recorded({where[lb][len(str(DRIVE)) + 1:] for lb in lbs})
    fill, torrents = filled(), torrent_paths(a.qbt_db)
    follow_renames(rec, fill)
    plan, held, work, stats = [], [], [], Counter()
    for lb in sorted(lbs):
        folder = where[lb]
        try:
            if lb in review:
                raise Hold("audio is under review")
            if sharing[folder] > 1:
                raise Hold("folder holds several LB numbers")
            moves = match(lbdir_names(manifests[lb]), present(folder, rec, fill),
                          lambda p, f=folder: free_aside(f, p))
            owner = check_torrents(folder, moves, torrents)
        except Hold as e:
            held.append((lb, folder, str(e)))
            continue
        if not moves:
            held.append((lb, folder, "nothing to rename"))
            continue
        work.append((lb, folder, moves, owner))
        stats["LBs"] += 1
        stats["LBs with a torrent"] += bool(owner)
        stats["torrents"] += len({h for held in owner.values() for h, _ in held})
        for old, new in sorted(moves.items()):
            stats["moved to extras/"] += new.startswith("extras/")
            sub = os.path.dirname(old) != os.path.dirname(new)
            base = os.path.basename(old) != os.path.basename(new)
            what = "folder and name" if sub and base else "folder" if sub else "name"
            kind = "audio" if is_audio(old) else "info"
            stats[f"{kind}: {what}"] += 1
            stats["files a torrent follows"] += old in owner
            plan.append((lb, folder, kind, what, old, new,
                         " ".join(h for h, _ in owner.get(old, []))))
    for name, head, rows in (
            ("path_plan.csv", "lb folder kind change old new torrent", plan),
            ("path_held.csv", "lb folder reason", held)):
        with (AUDIT / name).open("w", newline="", errors="surrogateescape") as fh:
            w = csv.writer(fh)
            w.writerow(head.split())
            w.writerows(rows)
    say = sys.stdout.write
    for k, n in sorted(stats.items()):
        say(f"{n:7}  {k}\n")
    say("Held LBs:\n")
    for k, n in Counter(r[2] for r in held).most_common():
        say(f"{n:7}  {k}\n")
    say(f"Lists: {AUDIT}/path_plan.csv, path_held.csv\n")
    if not a.apply:
        say("Nothing was changed.\n")
        return 0
    return apply(work)


if __name__ == "__main__":
    raise SystemExit(main())
