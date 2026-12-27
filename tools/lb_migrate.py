#!/usr/bin/env python3
"""Move the LB collection, its seed overlays and torrents to one drive.

``plan`` is read-only: it lists what must move together and what would break.
``copy`` plans again and, with --apply, copies to the new drive; ``verify`` reads
the copy back; ``check`` finds audio that was already damaged on the old drives
(all in tools/lb_migrate_copy.py). ``switch`` points the app DB and qBittorrent at
the verified copy, ``confirm`` asks the running qBittorrent whether it worked, and
``rollback`` undoes the switch (tools/lb_migrate_switch.py). No step writes to or
deletes from the old drives.

Usage:
  .venv/bin/python3 tools/lb_migrate.py plan --dest /mnt/NEWDRIVE
      [--source /mnt/DYLAN1 ...] [--no-qbt]
  .venv/bin/python3 tools/lb_migrate.py copy --dest /mnt/NEWDRIVE [--apply] [--lb 1234 ...]
  .venv/bin/python3 tools/lb_migrate.py verify --dest /mnt/NEWDRIVE [--again]
  .venv/bin/python3 tools/lb_migrate.py check --dest /mnt/NEWDRIVE
  .venv/bin/python3 tools/lb_migrate.py switch --dest /mnt/NEWDRIVE [--apply] [--lb 1234 ...]
  .venv/bin/python3 tools/lb_migrate.py confirm --dest /mnt/NEWDRIVE
  .venv/bin/python3 tools/lb_migrate.py rollback --dest /mnt/NEWDRIVE [--apply]

The new drive gets a tidier layout than the old ones (:func:`new_home`):
what LB lists as public goes to ``LB-Public/<year>/`` and what it lists as private to
``LB-Private/``, whatever the folder's old place or name says. Where LB has no page, the
old place and an NFT or no-torrent mark decide. Seed folders keep their place and name;
collection folders get their canonical name (tools/lb_migrate_names.py). A folder that holds several LB numbers is one folder: copied once,
all its records follow it, and one private number makes it private.

Only these move; everything else on the old drives stays where it is:
  * every folder in ``my_collection``
  * the TUIT/WTRF seed overlays recorded for those LB numbers, and any other
    overlay that shares hardlinked files with a moved folder
  * the qBittorrent torrents whose content is one of those folders

``--lb`` limits a run to those LB numbers and their overlays, as a trial. The
trial shares the copy's state, so the full copy later keeps what it made; its
reports go to a ``trial`` subfolder.

Overlays hardlink collection files, so the copy writes each distinct file once
and recreates its other names as hardlinks.

An overlay whose LB sits on another drive (or whose links were lost) holds its
own copy of the audio. On one drive that copy can become a hardlink again, so
the plan reports the size with and without these duplicates and lists them in
``relink.csv``. They are matched by name and size only: the copy step must
compare the bytes before linking, and copy the file when they differ. Overlays
of unfinished torrents always keep their own copies.

Output: a summary on stdout, and in data/exports/lb_migrate/ ``plan.json``,
``problems.csv``, ``relink.csv`` (overlay file -> collection file) and
``torrents.csv`` (every torrent's old and new save path) and ``folders.csv``
(every folder's old and new place).
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import sqlite3
import stat
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import requests

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from tools.lb_migrate_copy import (  # noqa: E402
    Progress,
    build_entries,
    check_audio,
    copied_bytes,
    copy_all,
    verify_all,
)
from tools.lb_migrate_names import folder_names, ntfs_safe, ntfs_safe_path  # noqa: E402

DB = REPO / "data" / "losslessbob.db"
OUT = REPO / "data" / "exports" / "lb_migrate"
PRIVATE_PAGES = OUT / "private_pages.csv"      # written by check_private_pages.py
SOURCES = ("/mnt/DYLAN1", "/mnt/DYLAN2", "/mnt/DYLAN3")
QBT_DB = (Path.home() / ".var/app/org.qbittorrent.qBittorrent/data/qBittorrent/torrents.db")
SEEDS_SUFFIX = " Seeds"
PUBLIC, PRIVATE = "LB-Public", "LB-Private"      # on the new drive
PRIVATE_TOPS = ("LB-Private", "PRIVATE LB")      # on the old ones
# A folder somebody marked as not to be shared; only asked when LB has no page for it.
MARKED_PRIVATE = re.compile(r"-NFT\b|\bno[ -]?torrent", re.IGNORECASE)
HEADROOM = 0.05          # share of the new drive to leave free
RELINK_MIN = 1 << 20     # smaller files (sidecars) stay separate copies: no space to win

# Columns holding live locations the switch must rewrite. History tables
# (integrity_events, rename_history) keep the paths that were true at the time.
PATH_COLUMNS = (
    ("my_collection", "disk_path"), ("collection_mounts", "root_path"),
    ("torrents", "source_folder"), ("tuit_downloads", "seed_folder"),
    ("wtrf_downloads", "seed_folder"), ("tuit_uploads", "source_folder"),
    ("wtrf_reposts", "old_folder"), ("folder_lb_link", "folder_path"),
    ("pipeline_file_hash", "folder_path"), ("pipeline_folder_state", "folder_path"),
)


@dataclass
class Scan:
    """What a walk of the units found."""

    files: int = 0
    bytes_unique: int = 0             # each inode once: the real space needed
    bytes_linked: int = 0             # space the hardlinks save
    outside_links: list[str] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)
    special: list[str] = field(default_factory=list)
    by_top: Counter = field(default_factory=Counter)
    collisions: list[tuple[str, str, str]] = field(default_factory=list)
    # {moved folder: {relative path: (size, (device, inode))}}
    tree: dict[str, dict[str, tuple[int, tuple[int, int]]]] = field(default_factory=dict)
    homes: dict[str, str] = field(default_factory=dict)      # {moved folder: its new path}


@dataclass
class Relink:
    """Overlay files that can be hardlinked to the collection on the new drive."""

    rows: list[tuple[str, str, int]] = field(default_factory=list)  # overlay, collection, size
    bytes_saved: int = 0              # each duplicate inode once
    bytes_unfinished: int = 0         # matched, but the torrent is still downloading
    bytes_unmatched: int = 0          # overlay-only data with no collection twin


def split_mount(path: str, sources: list[str]) -> tuple[str, str] | None:
    """Return ``(source, relative path)`` when *path* is on a source drive."""
    for s in sources:
        if path.startswith(s + "/"):
            return s, path[len(s) + 1:].rstrip("/")
    return None


def new_home(rel: str, status: str = "", year: int | None = None) -> str | None:
    """Where a folder goes, relative to the new drive.

    Args:
        rel: The folder relative to its old drive.
        status: ``public`` or ``private`` as LB lists it, else anything.
        year: Of the recording, used when the folder is not in a year folder yet.

    Returns:
        The new place, or None when no year can be told for a folder that needs one.
    """
    parts = rel.split("/")
    top, name = parts[0], parts[-1]
    if top.endswith(SEEDS_SUFFIX):
        return rel
    if status not in ("public", "private"):
        hidden = top in PRIVATE_TOPS or MARKED_PRIVATE.search(name)
        status = "private" if hidden else "public"
    if status == "private":
        return f"{PRIVATE}/{name}"
    if top == "Concerts" and len(parts) > 2:
        return "/".join([PUBLIC, *parts[1:]])
    if year is None:
        hit = re.match(r"(19[4-9]\d|20\d\d)(?!\d)", name)
        year = int(hit[1]) if hit else None
    if year:
        return f"{PUBLIC}/{year}/{name}"
    return f"{PUBLIC}/{name}" if top == "Concerts" else None


def lb_facts(conn: sqlite3.Connection) -> dict[str, tuple[str, int | None]]:
    """Status and year of every recorded folder and of the folders around it.

    Returns:
        ``{folder: (status, year)}``. One private recording makes a folder private; the
        year is that of the folder's lowest LB number.
    """
    from backend.filer import year_from_date_str

    tables = {t[0] for t in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    status = dict(conn.execute("SELECT lb_number, lb_status FROM lb_master")
                  ) if "lb_master" in tables else {}
    dates = dict(conn.execute("SELECT lb_number, date_str FROM entries")
                 ) if "entries" in tables else {}
    rank = {"private": 2, "public": 1}
    out: dict[str, tuple[str, int | None]] = {}
    for lb, path in conn.execute("SELECT lb_number, disk_path FROM my_collection"
                                 " WHERE disk_path LIKE '/%' ORDER BY lb_number").fetchall():
        own, year = path.rstrip("/"), year_from_date_str(dates.get(lb) or "")
        for p in (own, *map(str, PurePosixPath(own).parents)):
            was, y = out.get(p, ("", None))
            now = status.get(lb) or ""
            out[p] = (now if rank.get(now, 0) > rank.get(was, 0) else was,
                      y or (year if p == own else None))
    return out


def find_homes(conn: sqlite3.Connection, units: set[str], sources: list[str], dest: str,
               ) -> tuple[dict[str, str], list[tuple[str, str, str]]]:
    """Choose the new place and the canonical name of every moved folder.

    Returns:
        ``({folder: new path}, problems)``. Two collection folders never share a place.
        Collection folders inside a moved one are listed too when their name changes.
    """
    facts = lb_facts(conn)
    where = {u: new_home(split_mount(u, sources)[1], *facts.get(u, ())) for u in units}
    nested = {p: up for (p,) in conn.execute("SELECT disk_path FROM my_collection")
              for p in [(p or "").rstrip("/")] if p not in units
              for up in map(str, PurePosixPath(p).parents) if up in units}
    names = folder_names(conn, {
        u: (where[nested.get(u, u)] or "").startswith(PRIVATE + "/") for u in (*units, *nested)})
    homes: dict[str, str] = {}
    problems: list[tuple[str, str, str]] = []
    owner: dict[str, str] = {}
    for u in sorted(units):
        rel, new = split_mount(u, sources)[1], where[u]
        if new is None:
            problems.append(("refused: no year to file it under", u, ""))
            new = rel
        if u in names and not is_overlay(u, sources):
            new = str(PurePosixPath(new).with_name(names[u]))
        new = ntfs_safe_path(new)
        homes[u] = f"{dest}/{new}"
        if is_overlay(u, sources):
            continue       # the same overlay on two drives merges; its files are compared
        if new in owner and new != rel:
            problems.append(("refused: two folders want the same new place", u, owner[new]))
        owner.setdefault(new, u)
    for p in sorted(nested):        # outer folders first
        if ntfs_safe(names[p]) != PurePosixPath(p).name:
            homes[p] = f"{moved(str(PurePosixPath(p).parent), homes)}/{ntfs_safe(names[p])}"
    return homes, problems


def moved(path: str, homes: dict[str, str]) -> str | None:
    """Translate an old path to the new drive, or None when it does not move.

    Every name below a moved folder is made NTFS-safe (:func:`ntfs_safe`); the folders'
    own new places in *homes* already are.
    """
    path = path.rstrip("/")
    for p in (path, *map(str, PurePosixPath(path).parents)):
        if p in homes:
            return homes[p] + ntfs_safe_path(path[len(p):])
    return None


def moved_save(save: str, content: str, homes: dict[str, str]) -> str | None:
    """New save path of a torrent, from where its content goes.

    A torrent is saved beside its folder, and folders of one old parent may now have
    different ones. The folder itself may get another name (see ``torrent_files``).
    """
    save, content = save.rstrip("/"), content.rstrip("/")
    new = moved(content, homes)
    if new is None or not (content + "/").startswith(save + "/"):
        return None
    depth = len(PurePosixPath(content).parts) - len(PurePosixPath(save).parts)
    return str(PurePosixPath(new).parents[depth - 1]) if depth else new


def renamed(homes: dict[str, str]) -> dict[str, str]:
    """The moved folders that get another name: ``{folder: new path}``."""
    return {u: new for u, new in homes.items()
            if PurePosixPath(u).name != PurePosixPath(new).name}


def moved_root(root: str, sources: list[str], dest: str) -> str | None:
    """New place of a filing root such as ``/mnt/DYLAN1/Concerts``."""
    if not (hit := split_mount(root, sources)):
        return None
    top, *rest = hit[1].split("/")
    return "/".join([dest, {"Concerts": PUBLIC, "PRIVATE LB": PRIVATE}.get(top, top), *rest])


def db_paths(conn: sqlite3.Connection) -> dict[str, list[str]]:
    """Return ``{"table.column": [paths]}`` for every live path column."""
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    return {f"{t}.{c}": [r[0] for r in conn.execute(
        f'SELECT DISTINCT "{c}" FROM "{t}" WHERE "{c}" LIKE \'/%\'')]
        for t, c in PATH_COLUMNS if t in tables}


def qbt_session() -> tuple[requests.Session, str]:
    """Log in to the app's qBittorrent; returns the session and its base URL."""
    from backend import qbittorrent as q
    from backend.tracker_seed import _qbt_connection

    cfg = _qbt_connection()
    base = q._base_url(cfg["host"], cfg["port"])
    session = q._make_session(base, cfg["api_key"])
    if not cfg["api_key"]:
        if err := q._login(session, base, cfg["username"], cfg["password"]):
            raise RuntimeError(err["error"])
    return session, base


def qbt_torrents() -> list[dict]:
    """List qBittorrent's torrents (one read-only API call)."""
    session, base = qbt_session()
    r = session.get(base + "/api/v2/torrents/info", timeout=60)
    r.raise_for_status()
    return r.json()


def in_units(path: str, units: set[str]) -> bool:
    """True when *path* is a moved folder or sits inside one."""
    path = path.rstrip("/")
    return path in units or any(str(p) in units for p in PurePosixPath(path).parents)


def pick_units(conn: sqlite3.Connection, sources: list[str],
               lbs: set[int] | None = None, dest: str = "") -> tuple[set[str], list[tuple[str, str, str]]]:
    """Choose the folders to move: collection folders and their recorded overlays.

    Args:
        conn: Open (read-only) connection to the app DB.
        sources: Source drive roots.
        lbs: Only these LB numbers; None or empty takes them all.
        dest: New drive root; folders an earlier trial switched there are done.

    Returns:
        ``(folders, problems)``; a folder nested in another is folded into it.
    """
    units: set[str] = set()
    problems: list[tuple[str, str, str]] = []
    queries = [("collection folder", "SELECT DISTINCT disk_path, lb_number FROM my_collection")]
    tables = {t[0] for t in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    queries += [(f"{t} overlay", f"SELECT DISTINCT seed_folder, lb_number FROM {t} WHERE "
                 "seed_folder LIKE '/%' AND lb_number IN (SELECT lb_number FROM my_collection)")
                for t in ("tuit_downloads", "wtrf_downloads") if t in tables]
    for kind, sql in queries:
        for path, lb in conn.execute(sql).fetchall():
            if lbs and lb not in lbs:
                continue
            hit = split_mount(path or "", sources)
            if not hit:
                if kind == "collection folder" and not (
                        dest and (path or "").startswith(dest + "/")):
                    problems.append(("collection folder not on a source drive", path, f"LB-{lb}"))
                continue
            path, parts = path.rstrip("/"), hit[1].split("/")
            is_seed = parts[0].endswith(SEEDS_SUFFIX)
            if kind != "collection folder" and not is_seed:
                continue        # seeded straight from a collection folder, or a stale record
            if len(parts) < 2:
                problems.append(("refused: would move a whole top-level folder", path, f"LB-{lb}"))
            elif not os.path.isdir(path):
                problems.append((f"missing {kind}", path, f"LB-{lb}"))
            else:
                units.add(path)
    return {u for u in units if not any(str(p) in units for p in PurePosixPath(u).parents)}, problems


def linked_overlays(sources: list[str], units: set[str],
                    wanted: set[tuple[int, int]]) -> set[str]:
    """Find unrecorded overlays that hardlink files of a moved folder.

    Args:
        sources: Source drive roots.
        units: Folders already chosen.
        wanted: ``(device, inode)`` of moved files with links not yet found.
    """
    found: set[str] = set()
    for s in sources if wanted else []:
        for top in os.scandir(s):
            if not (top.name.endswith(SEEDS_SUFFIX) and top.is_dir(follow_symlinks=False)):
                continue
            for child in os.scandir(top.path):
                if child.path in units or not child.is_dir(follow_symlinks=False):
                    continue
                if any((st.st_dev, st.st_ino) in wanted for d, _, names in os.walk(child.path)
                       for n in names for st in [os.lstat(os.path.join(d, n))]):
                    found.add(child.path)
    return found


def walk_units(sources: list[str], units: set[str], homes: dict[str, str],
               ) -> tuple[Scan, set[tuple[int, int]]]:
    """Walk every moved folder, counting space per inode and finding clashes.

    Two drives merging into one tree collide when files of both want the same new path.

    Returns:
        ``(scan, inodes with hardlinks outside the moved folders)``.
    """
    scan = Scan(homes=homes)
    seen: dict[str, tuple[str, int]] = {}
    loose: set[tuple[int, int]] = set()
    progress = Progress(0, "walked", "files")
    for source in sources:
        inodes: dict[tuple[int, int], list] = {}
        for root in sorted(u for u in units if u.startswith(source + "/")):
            top = "/".join(root.split("/")[:len(source.split("/")) + 1])
            tree = scan.tree[root] = {}
            progress.item = root
            for d, _, names in os.walk(root, onerror=lambda e: scan.unreadable.append(str(e))):
                new_dir = moved(d, homes)
                for n in names:
                    full = os.path.join(d, n)
                    try:
                        st = os.lstat(full)
                    except OSError as e:
                        scan.unreadable.append(str(e))
                        continue
                    if not stat.S_ISREG(st.st_mode):
                        scan.special.append(full)
                        continue
                    scan.files += 1
                    progress.add(1)
                    rel = f"{new_dir}/{ntfs_safe(n)}"     # two names may become one
                    if rel in seen:
                        same = "same size" if seen[rel][1] == st.st_size else "DIFFERENT size"
                        scan.collisions.append((rel, f"{seen[rel][0]} + {source}", same))
                    seen[rel] = (source, st.st_size)
                    key = (st.st_dev, st.st_ino)
                    tree[full[len(root) + 1:]] = (st.st_size, key)
                    if key in inodes:
                        inodes[key][0] += 1
                        scan.bytes_linked += st.st_size
                    else:
                        scan.bytes_unique += st.st_size
                        scan.by_top[top] += st.st_size
                        if st.st_nlink > 1:
                            inodes[key] = [1, st.st_nlink, full]
        for key, (n, links, full) in inodes.items():
            if n < links:
                scan.outside_links.append(full)
                loose.add(key)
    return scan, loose


def is_overlay(path: str, sources: list[str]) -> bool:
    """True when *path* sits below a ``* Seeds`` folder of a source drive."""
    hit = split_mount(path, sources)
    return bool(hit) and hit[1].split("/")[0].endswith(SEEDS_SUFFIX)


def overlay_collections(conn: sqlite3.Connection) -> dict[str, list[str]]:
    """Return ``{overlay folder: collection folders of its recorded LBs}``."""
    tables = {t[0] for t in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    out: dict[str, list[str]] = {}
    for t in ("tuit_downloads", "wtrf_downloads"):
        if t not in tables:
            continue
        for seed, coll in conn.execute(
                f"SELECT DISTINCT d.seed_folder, c.disk_path FROM {t} d "  # noqa: S608
                "JOIN my_collection c ON c.lb_number = d.lb_number "
                "WHERE d.seed_folder LIKE '/%' AND c.disk_path LIKE '/%' ORDER BY 1, 2"):
            folders = out.setdefault(seed.rstrip("/"), [])
            if coll.rstrip("/") not in folders:
                folders.append(coll.rstrip("/"))
    return out


def _files_below(folder: str, tree: dict[str, dict]) -> dict[str, tuple[int, tuple[int, int]]]:
    """Walked files of *folder*, which may be nested in a moved folder."""
    if folder in tree:
        return tree[folder]
    for parent in map(str, PurePosixPath(folder).parents):
        if parent in tree:
            prefix = folder[len(parent) + 1:] + "/"
            return {rel[len(prefix):]: v for rel, v in tree[parent].items()
                    if rel.startswith(prefix)}
    return {}


def find_relinks(scan: Scan, sources: list[str], collections: dict[str, list[str]],
                 unfinished: set[str]) -> Relink:
    """Match overlay-only files to the collection file they duplicate.

    A match is the same relative path and size, else the only file in the LB's
    folder with that name and size. Nothing is read; the bytes stay unproven.

    Args:
        scan: Finished walk of every moved folder.
        sources: Source drive roots.
        collections: Overlay folder to collection folders, from the database.
        unfinished: Overlay folders whose torrent is not complete. qBittorrent
            may still write there, so none of their files may be linked.

    Returns:
        The links to make, and the bytes each outcome accounts for.
    """
    out = Relink()
    overlays = sorted(u for u in scan.tree if is_overlay(u, sources))
    # Inodes a collection folder already shares are one copy already.
    held = {key for u, files in scan.tree.items() if not is_overlay(u, sources)
            for _, key in files.values()}
    names: dict[tuple[int, int], list[str]] = {}
    sizes: dict[tuple[int, int], int] = {}
    target: dict[tuple[int, int], str] = {}
    frozen: set[tuple[int, int]] = set()
    for overlay in overlays:
        own = {rel: v for rel, v in scan.tree[overlay].items()
               if v[0] >= RELINK_MIN and v[1] not in held}
        if not own:
            continue
        folders = []
        for coll in collections.get(overlay, ()):
            if is_overlay(coll, sources):
                continue
            files = _files_below(coll, scan.tree)
            by_name: dict[tuple[str, int], list[str]] = {}
            for rel, (size, _) in files.items():
                by_name.setdefault((os.path.basename(rel), size), []).append(rel)
            folders.append((coll, files, by_name))
        for rel, (size, key) in own.items():
            names.setdefault(key, []).append(f"{overlay}/{rel}")
            sizes[key] = size
            if overlay in unfinished:
                frozen.add(key)
            for coll, files, by_name in folders if key not in target else []:
                hits = [rel] if files.get(rel, (None,))[0] == size else by_name.get(
                    (os.path.basename(rel), size), [])
                if len(hits) == 1:
                    target[key] = f"{coll}/{hits[0]}"
                    break
    for key, paths in names.items():
        if key not in target:
            out.bytes_unmatched += sizes[key]
        elif key in frozen:
            out.bytes_unfinished += sizes[key]
        else:
            out.bytes_saved += sizes[key]
            out.rows += [(p, target[key], sizes[key]) for p in paths]
    return out


def long_names(scan: Scan) -> list[str]:
    """Files or folders whose name is too long for a Linux filesystem (255 bytes)."""
    return sorted({f"{root}/{rel}" for root, files in scan.tree.items() for rel in files
                   if any(len(os.fsencode(part)) > 255
                          for part in f"{root}/{rel}".split("/"))})


def survey(conn: sqlite3.Connection, sources: list[str], dest: str, lbs: set[int],
           ) -> tuple[set[str], list[tuple[str, str, str]], Scan, set[str]]:
    """Choose and walk every folder to move.

    Returns:
        ``(folders, problems, walk, overlays found by hardlink only)``.
    """
    units, problems = pick_units(conn, sources, lbs, dest)
    homes, clashes = find_homes(conn, units, sources, dest)
    scan, loose = walk_units(sources, units, homes)
    if extra := linked_overlays(sources, units, loose):
        units |= extra
        homes, clashes = find_homes(conn, units, sources, dest)
        scan, _ = walk_units(sources, units, homes)
    return units, problems + clashes, scan, extra


def private_checked(conn: sqlite3.Connection, pages: Path = PRIVATE_PAGES) -> str:
    """Day the private LBs were last looked up, or ''.

    ``pages`` is the answer file of check_private_pages.py; it counts when it has an
    answer for every private LB held.
    """
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='lb_master'").fetchone():
        return ""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(lb_master)")}
    if "last_status_at" not in cols:
        return ""
    day = conn.execute("SELECT MIN(last_status_at) FROM lb_master WHERE lb_status='private'"
                       ).fetchone()[0]
    if pages.exists():
        with pages.open(newline="", encoding="utf-8") as fh:
            asked = {int(r["lb"]): r["checked_at"] for r in csv.DictReader(fh)
                     if r["page"] != "unknown"}
        held = {r[0] for r in conn.execute(
            "SELECT lb_number FROM lb_master WHERE lb_status='private' AND lb_number IN"
            " (SELECT lb_number FROM my_collection)")}
        if held and held <= asked.keys():
            day = max(day or "", min(asked[lb] for lb in held))
    return (day or "")[:10]


def tib(n: float) -> str:
    """Format bytes as TiB."""
    return f"{n / 2**40:.2f} TiB"


def plan(args: argparse.Namespace) -> int:
    """Build and print the plan, then copy when asked to.

    ``copy`` always plans afresh, so folders filed since the last run are included
    and torrent progress is current.

    Returns:
        1 when something blocks the move, else the copy's exit code or 0.
    """
    say = sys.stdout.write
    sources = [str(PurePosixPath(s)) for s in (args.source or SOURCES)]
    dest = str(PurePosixPath(args.dest))
    conn = sqlite3.connect(f"{args.db.resolve().as_uri()}?mode=ro", uri=True)
    paths = db_paths(conn)
    if gone := [s for s in sources if not os.path.ismount(s)]:
        say(f"BLOCKED: not mounted: {', '.join(gone)}\n")
        return 1
    torrents: list[dict] = []
    if not args.no_qbt:      # before the walk, which takes far longer than this can fail
        try:
            torrents = qbt_torrents()
        except (requests.RequestException, RuntimeError) as e:
            say(f"BLOCKED: cannot list qBittorrent's torrents: {e}\n"
                "Start qBittorrent and run again, or pass --no-qbt to plan without it.\n")
            return 1
    lbs = set(args.lb or ())
    units, problems, scan, extra = survey(conn, sources, dest, lbs)
    if not units:
        say("BLOCKED: no folder left to move\n")
        return 1
    reports = args.out / "trial" if lbs else args.out
    parents = {str(p) for u in units for p in PurePosixPath(u).parents}

    rows, staying, unseen = [], 0, 0
    unfinished: set[str] = set()
    for t in torrents:
        content = (t.get("content_path") or t.get("save_path") or "").rstrip("/")
        if not split_mount(content, sources):
            continue
        if not in_units(content, units):
            # A torrent of several shows would be torn in two by the move.
            if content in parents and len(split_mount(content, sources)[1].split("/")) > 1:
                problems.append(("torrent stays on the old drive, partly moved",
                                 content, t["hash"]))
            else:
                staying += 1
            continue
        if t["progress"] < 1:
            unfinished |= {str(p) for p in (PurePosixPath(content), *PurePosixPath(content).parents)
                           if str(p) in units}
        there = os.path.lexists(content)
        if not there:
            unseen += 1
            problems.append(("torrent content missing", content, t["hash"]))
        rows.append({"hash": t["hash"], "name": t["name"], "state": t["state"],
                     "progress": t["progress"], "old_save_path": t["save_path"],
                     "new_save_path": moved_save(t["save_path"], content, scan.homes),
                     "content_on_disk": there})

    problems += [("name clash", c[0], f"{c[1]}, {c[2]}") for c in scan.collisions]
    # Nothing is deleted from the old drives, so an overlay also linked to a
    # folder that stays only costs a second copy. A collection file is different:
    # something unknown shares it, so it needs a look first.
    tied = [p for p in scan.outside_links if not is_overlay(p, sources)]
    problems += [("hardlink outside moved folders", p, "") for p in tied]
    problems += [("overlay also linked to a folder that stays (copied anyway)", p, "")
                 for p in scan.outside_links if is_overlay(p, sources)]
    names = long_names(scan)
    problems += [("name too long for the new drive", p, "") for p in names]
    problems += [("unreadable", p, "") for p in scan.unreadable]
    problems += [("not a regular file", p, "") for p in scan.special]

    relink = find_relinks(scan, sources, overlay_collections(conn), unfinished)
    needed = scan.bytes_unique - relink.bytes_saved
    n_seed = sum(is_overlay(u, sources) for u in units)
    say(f"Moving {len(units) - n_seed:,} collection folders and {n_seed:,} seed overlays"
        f" ({len(extra)} unrecorded, found by hardlink)\n")
    for root, n in sorted(scan.by_top.items()):
        say(f"  {tib(n):>10}  from {root}\n")
    say("\nNew layout\n")
    tops = Counter((split_mount(u, sources)[1].split("/")[0],
                    new[len(dest) + 1:].split("/")[0]) for u, new in scan.homes.items())
    for (old, new), n in sorted(tops.items()):
        say(f"  {n:>7,}  {old} -> {new}\n")
    others = renamed(scan.homes)
    say(f"  {len(others):>7,}  folders get their canonical name (names.csv)\n")
    unsafe = sorted((f"{root}/{rel}", moved(f"{root}/{rel}", scan.homes))
                    for root, files in scan.tree.items() for rel in files
                    if ntfs_safe_path(rel) != rel)
    say(f"  {len(unsafe):>7,}  files renamed to suit NTFS (ntfs_names.csv)\n")
    if checked := private_checked(conn):
        say(f"LB's private list last checked {checked}; tools/check_private_pages.py"
            " --again checks it anew\n")
    say(f"\nFiles                {scan.files:,}\nSaved by hardlinks   {tib(scan.bytes_linked)}\n"
        f"Space needed         {tib(scan.bytes_unique)}  with duplicates copied\n"
        f"                     {tib(needed)}  with duplicates linked\n"
        f"\nOverlay duplicates   {tib(relink.bytes_saved)}  in {len(relink.rows):,} files"
        " (same name and size; bytes not compared)\n"
        f"  kept, unfinished   {tib(relink.bytes_unfinished)}\n"
        f"  kept, no match     {tib(relink.bytes_unmatched)}\n")
    if args.no_qbt:
        say("  unfinished torrents unknown without qBittorrent: do not link from this run\n")
    blocked = False
    reserve = 0
    if os.path.ismount(dest):
        usage = shutil.disk_usage(dest)
        reserve = int(usage.total * HEADROOM)
        have = copied_bytes(args.out / "copy_state.db")
        if have:
            say(f"Already copied        {tib(have)}\n")
        room = usage.free - reserve + have
        fits = needed <= room
        verdict = ("fits" if scan.bytes_unique <= room else
                   "fits ONLY with duplicates linked" if fits else "TOO SMALL")
        say(f"Free on {dest}  {tib(usage.free)}  {verdict}\n")
        blocked |= not fits
    else:
        say(f"{dest} is not mounted: space not checked\n")
    if args.no_qbt:
        say("\nqBittorrent not checked\n")
    else:
        say(f"\nTorrents moving          {len(rows)}\n  content missing now    {unseen}\n"
            f"Torrents staying put     {staying}\n")
    say("\nDatabase paths to rewrite\n")
    for col, ps in paths.items():
        say(f"  {sum(in_units(p, units) for p in ps):>7}  {col}\n")
    say("\nProblems\n")
    for kind, n in Counter(p[0] for p in problems).most_common():
        say(f"  {n:>7}  {kind}\n")
    if not problems:
        say("  none\n")
    differ = sum(c[2].startswith("DIFF") for c in scan.collisions)
    blocked |= bool(scan.collisions or scan.unreadable or tied or names)
    blocked |= any(p[0].startswith(
        ("refused", "missing collection", "collection folder not")) for p in problems)
    if differ:
        say(f"  {differ} clashing files differ in size and need your decision\n")

    reports.mkdir(parents=True, exist_ok=True)
    (reports / "plan.json").write_text(json.dumps({
        "dest": dest, "units": sorted(units), "files": scan.files,
        "bytes": scan.bytes_unique, "bytes_relinked": needed,
        "relink_files": len(relink.rows), "by_top": scan.by_top,
        "qbt_checked": not args.no_qbt, "blocked": blocked}, indent=2))
    with (reports / "folders.csv").open("w", newline="", encoding="utf-8",
                                         errors="surrogateescape") as fh:
        csv.writer(fh).writerows([("old_folder", "new_folder"), *sorted(scan.homes.items())])
    with (reports / "names.csv").open("w", newline="", encoding="utf-8",
                                       errors="surrogateescape") as fh:
        csv.writer(fh).writerows([("old_name", "new_name", "old_folder"), *sorted(
            (PurePosixPath(u).name, PurePosixPath(new).name, u) for u, new in others.items())])
    with (reports / "ntfs_names.csv").open("w", newline="", encoding="utf-8",
                                            errors="surrogateescape") as fh:
        csv.writer(fh).writerows([("old_path", "new_path"), *unsafe])
    with (reports / "relink.csv").open("w", newline="", encoding="utf-8",
                                        errors="surrogateescape") as fh:
        csv.writer(fh).writerows([("overlay_file", "collection_file", "bytes"), *relink.rows])
    with (reports / "problems.csv").open("w", newline="", encoding="utf-8",
                                          errors="surrogateescape") as fh:
        csv.writer(fh).writerows([("problem", "path", "detail"), *problems])
    with (reports / "torrents.csv").open("w", newline="", encoding="utf-8",
                                          errors="surrogateescape") as fh:
        w = csv.DictWriter(fh, ["hash", "name", "state", "progress", "old_save_path",
                                "new_save_path", "content_on_disk"])
        w.writeheader()
        w.writerows(rows)
    say(f"\n{'NOT READY: resolve the problems above' if blocked else 'READY'}"
        f"  ({reports})\n")
    if blocked or args.cmd != "copy":
        return int(blocked)
    entries = build_entries(scan.tree, relink.rows,
                            lambda p: moved(p, scan.homes)[len(dest) + 1:],
                            lambda p: is_overlay(p, sources), str(PurePosixPath(args.first)))
    return copy_all(entries, [h[len(dest) + 1:] for _, h in sorted(scan.homes.items())],
                    dest, sources,
                    args.out, reserve, args.apply)


def verify(args: argparse.Namespace) -> int:
    """Compare the new drive with what was copied; LB's checksums vouch for replacements."""
    def listed(name: str, md5: str) -> bool:
        conn = sqlite3.connect(f"{args.db.resolve().as_uri()}?mode=ro", uri=True)
        try:
            return any(PurePosixPath(f.replace("\\", "/")).name == name for f, in conn.execute(
                "SELECT filename FROM checksums WHERE chk_type='m' AND lower(checksum)=?", (md5,)))
        finally:
            conn.close()

    return verify_all(str(PurePosixPath(args.dest)), args.out, args.again, listed)


def check(args: argparse.Namespace) -> int:
    """Look for damaged audio among the copied files."""
    conn = sqlite3.connect(f"{args.db.resolve().as_uri()}?mode=ro", uri=True)
    md5_lbs: dict[str, set[int]] = {}
    for md5, lb in conn.execute(
            "SELECT lower(checksum), lb_number FROM checksums WHERE chk_type='m'"):
        md5_lbs.setdefault(md5, set()).add(lb)
    listed: dict[tuple[int, str], bool] = {}
    if any(r[1] == "xref" for r in conn.execute("PRAGMA table_info(checksums)")):
        for lb, name, xref in conn.execute("SELECT lb_number, filename, xref FROM checksums"):
            key = lb, name.replace("\\", "/").lower()
            listed[key] = listed.get(key, False) or not xref
    folders = {path.rstrip("/"): lb for lb, path in conn.execute(
        "SELECT lb_number, disk_path FROM my_collection WHERE disk_path LIKE '/%'")}
    return check_audio(str(PurePosixPath(args.dest)), args.out, md5_lbs, folders, listed)


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, text in (("plan", "read-only inventory and problem report"),
                       ("copy", "plan, then copy to the new drive (dry run without --apply)"),
                       ("verify", "read the new drive back and compare it with what was copied"),
                       ("check", "find damaged audio among the copied files"),
                       ("switch", "point the app and qBittorrent at the copy (dry run without"
                                  " --apply)"),
                       ("confirm", "after the switch: ask qBittorrent and the app DB"),
                       ("rollback", "point both back at the old drives (dry run without"
                                    " --apply)")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--dest", required=True)
        p.add_argument("--out", type=Path, default=OUT)
        p.add_argument("--db", type=Path, default=DB)
        if name == "verify":
            p.add_argument("--again", action="store_true", help="recheck files that passed before")
            continue
        p.add_argument("--source", action="append")
        if name in ("switch", "confirm", "rollback"):
            p.add_argument("--qbt-db", type=Path, default=QBT_DB, help="qBittorrent's torrents.db")
            p.add_argument("--backups", type=Path, default=REPO / "data" / "backups")
            if name != "confirm":
                p.add_argument("--apply", action="store_true", help="make the changes")
        if name == "switch":
            p.add_argument("--lb", type=int, action="append", help="trial: only this LB (repeatable)")
        if name not in ("plan", "copy"):
            continue
        p.add_argument("--lb", type=int, action="append", help="trial: only this LB (repeatable)")
        if name == "plan":
            p.add_argument("--no-qbt", action="store_true")
        else:
            p.add_argument("--apply", action="store_true", help="write to the new drive")
            p.add_argument("--first", default="/mnt/DYLAN2",
                           help="source drive to copy first (default %(default)s)")
            p.set_defaults(no_qbt=False)
    args = ap.parse_args(argv)
    if args.cmd == "verify":
        return verify(args)
    if args.cmd == "check":
        return check(args)
    if args.cmd in ("switch", "confirm", "rollback"):
        from tools import lb_migrate_switch  # imports this module
        return getattr(lb_migrate_switch, args.cmd)(args)
    return plan(args)


if __name__ == "__main__":
    raise SystemExit(main())
