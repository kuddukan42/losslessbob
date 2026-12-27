#!/usr/bin/env python3
"""Put back the checksum and info files the LB folders lack. Three parts (--only picks some):

  info     files an LB's lbdir lists but its folder lacks (the rest of this text)
  lbdirs   LB's own lbdirs, as the local site copy has them, into the folder's top
  extras   info files the LB's TUIT or WTRF seed has and nothing else of ours has, into
           ``extras/``; flaw reports, junk and other versions of files we have stay out

A file is only placed when its MD5 is exactly the one the lbdir lists for it. Sources
are the local copy of the LB site (data/site/files, same LB number only) and, for files
missing there, other files on the collection drive by the MD5 stored during the move,
and the exact sources listed in missing_info_files.csv.
A listed file that is present with another MD5 is first moved to ``extras/`` inside the
LB folder; nothing is overwritten or deleted, and audio files are never touched.

When the differing file belongs to one complete torrent, qBittorrent itself moves it to
``extras/`` (renameFile), so the torrent keeps its hash and goes on seeding that file.

Held back and only listed:
  * no exact source, or the lbdir gives two MD5s for one name
  * the path belongs to several torrents, or to one that is not complete
  * the lbdir puts it in an audio subfolder this folder does not have (paths come first)
  * the name is not usable on NTFS, or leaves the LB folder
  * something changed since the audit

Usage:
  .venv/bin/python3 tools/fill_info_files.py                 dry run: shows and lists only
  .venv/bin/python3 tools/fill_info_files.py --lb 392 2410   limit to some LBs
  .venv/bin/python3 tools/fill_info_files.py --apply         write (needs a fresh OK)

Reads lbdir_issues.csv, missing_info_files.csv, seed_extras.csv and md5_now.pkl in
data/exports/media8_audit/; writes info_fill_plan.csv beside it, and
with --apply a journal, info_fill_done.csv, that says how to undo each step.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import os
import pickle
import re
import shutil
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import requests  # noqa: E402

from backend.checksum_utils import AUDIO_EXTS, parse_lbdir_file  # noqa: E402
from tools.lb_migrate import DB, QBT_DB, qbt_session  # noqa: E402
from tools.lb_migrate_names import ntfs_safe_path  # noqa: E402
from tools.lb_migrate_switch import read_torrents  # noqa: E402

DRIVE = Path("/mnt/MEDIA8")
AUDIT = REPO / "data" / "exports" / "media8_audit"
STATE = REPO / "data" / "exports" / "lb_migrate" / "copy_state.db"
SITE = REPO / "data" / "site" / "files"
PARTS = ("lbdirs", "info", "extras")
JUNK = (".pk", ".corrupt-bak", ".torrent", ".onetoc2", ".url", ".lnk")
DIFFERS = "present, MD5 differs"


@dataclass
class Step:
    """One listed file and what would be done about it."""

    lb: int
    action: str          # add | replace | hold
    reason: str          # why it is held, or where the source is
    folder: str
    name: str            # path inside the folder, as the lbdir lists it
    md5: str
    source: str = ""
    aside: str = ""      # where the differing file goes, inside the folder
    old_md5: str = ""
    torrent: str = ""    # hash of the torrent that holds the differing file
    torrent_file: str = ""   # that file's path inside the torrent


def md5_of(path: str | Path) -> str:
    """MD5 of a small file."""
    return hashlib.md5(Path(path).read_bytes(), usedforsecurity=False).hexdigest()


def is_audio(name: str) -> bool:
    """Whether a name is an audio file's."""
    return Path(name).suffix.lower() in AUDIO_EXTS


def is_junk(name: str) -> bool:
    """Whether a listed file is a leftover of an audio tool or the system, not worth finding."""
    base = os.path.basename(name.replace("\\", "/")).lower()
    return (base.endswith((".skt", "skt.zip", ".mkw", ".ovr", ".wrp", ".lnk", ".torrent"))
            or base in ("thumbs.db", ".ds_store", "desktop.ini", ".picasa.ini")
            or base.startswith("~utorrentpartfile"))


def is_own_lbdir(filename: str) -> bool:
    """Whether a site file is an LB's own lbdir.

    Not one for another copy of the show (``xref`` in the name), nor another LB's lbdir
    that is attached to this one (``LBF-09427-LBF-00376-lbdir-...``).
    """
    low = filename.lower()
    numbers = {int(n) for n in re.findall(r"lbf-(\d+)", low)}
    return (low.startswith("lbf-") and "lbdir" in low and low.endswith(".txt")
            and "xref" not in low and len(numbers) == 1)


def site_index(lbs: set[int]) -> tuple[dict[tuple[int, str], str], dict[int, set[str]]]:
    """Hash the site files of *lbs*.

    Returns:
        ``({(lb, md5): path}, {lb: subfolders its lbdirs list audio in})``.
    """
    files = [(int(m[1]), e.path) for e in os.scandir(SITE)
             if (m := re.match(r"LBF-(\d+)-", e.name)) and int(m[1]) in lbs]
    with ThreadPoolExecutor(8) as pool:
        sums = list(pool.map(lambda f: md5_of(f[1]), files))
    dirs: dict[int, set[str]] = defaultdict(set)
    for lb, path in files:
        if is_own_lbdir(os.path.basename(path)):
            dirs[lb] |= {os.path.dirname(n).lower() for n, _ in parse_lbdir_file(path)["md5"]
                         if is_audio(n)}
    return {(lb, h): p for (lb, p), h in zip(files, sums, strict=True)}, dirs


def moved_index(wanted: set[str]) -> dict[str, list[str]]:
    """Paths on the drive by MD5, from the move's records (nothing is read)."""
    out: dict[str, list[str]] = defaultdict(list)
    conn = sqlite3.connect(f"file:{STATE}?mode=ro", uri=True)
    for rel, md5 in conn.execute(
            "SELECT rel, md5 FROM files WHERE current=1 AND md5 IS NOT NULL"):
        if md5 in wanted:
            out[md5].append(f"{DRIVE}/{os.fsdecode(rel)}")
    conn.close()
    return out


def torrent_paths(db: Path) -> dict[str, list[tuple[str, str, bool]]]:
    """Files of the torrents saved under the collection folders.

    Returns:
        ``{path in lower case: [(torrent hash, path in the torrent, usable)]}``; usable
        means complete and with a known hash.
    """
    out: dict[str, list[tuple[str, str, bool]]] = defaultdict(list)
    for t in read_torrents(db, [str(DRIVE)]):
        if not f"{t.save_path}/".startswith(f"{DRIVE}/LB-"):
            continue
        for name in t.every:
            out[f"{t.save_path}/{name}".lower()].append(
                (t.infohash, name, t.complete and bool(t.infohash)))
    return out


def free_aside(folder: str, name: str) -> str:
    """A path in ``extras/`` that is not taken yet."""
    stem, ext = os.path.splitext(name)
    n, out = 1, f"extras/{name}"
    while os.path.lexists(f"{folder}/{out}"):
        n += 1
        out = f"extras/{stem} ({n}){ext}"
    return out


def variants(data: bytes) -> set[bytes]:
    """The same text with other line endings, last line or encoding."""
    lf = data.replace(b"\r\n", b"\n")
    out = {data, lf, lf.replace(b"\n", b"\r\n")}
    out |= {x.rstrip(b"\r\n") for x in out}
    out |= {x.rstrip(b"\r\n") + end for x in list(out) for end in (b"\n", b"\r\n")}
    for x in list(out):
        for old, new in (("utf-8", "cp1252"), ("cp1252", "utf-8"), ("utf-8", "utf-8-sig")):
            try:
                out.add(x.decode(old).encode(new))
            except UnicodeError:
                continue
    return out


def known_sources() -> dict[tuple[int, str], str]:
    """Exact sources found by the last search: ``{(lb, md5): path}``.

    A site file that only matches with other line endings is written to ``rebuilt/``.
    """
    out: dict[tuple[int, str], str] = {}
    path = AUDIT / "missing_info_files.csv"
    if not path.exists():
        return out
    with path.open(newline="", errors="surrogateescape") as fh:
        for r in csv.DictReader(fh):
            source, md5 = r["source_path"], r["md5"]
            if r["source"] == "nowhere" or r["source"].startswith("same name"):
                continue
            source = source if source.startswith(("/", "data/")) else f"{DRIVE}/{source}"
            source = str(REPO / source)
            if r["source"].startswith("rebuild"):
                made = AUDIT / "rebuilt" / md5
                for text in variants(Path(source).read_bytes()):
                    if hashlib.md5(text, usedforsecurity=False).hexdigest() == md5:
                        made.parent.mkdir(exist_ok=True)
                        made.write_bytes(text)
                source = str(made)
            if os.path.isfile(source):
                out[int(r["lb"]), md5] = source
    return out


def place(s: Step, source: str, where: str, seeding: dict[str, list[tuple[str, str, bool]]],
          taken: set[str]) -> Step:
    """Fill in a step for a file that no lbdir lists; a different file of that name steps aside."""
    target = f"{s.folder}/{s.name}"
    held = seeding.get(target.lower(), [])
    if ntfs_safe_path(s.name) != s.name:
        s.reason = "name not usable on NTFS or outside the folder"
    elif target.lower() in taken:
        s.reason = "another file takes this name"
    elif not os.path.isdir(s.folder):
        s.reason = "changed since the audit"
    elif not os.path.lexists(target):
        s.action, s.reason, s.source = "add", where, source
        if held:
            s.action, s.source = "hold", ""
            s.reason = "belongs to several torrents, or to an incomplete one"
    elif not os.path.isfile(target):
        s.reason = "changed since the audit"
    elif (now := md5_of(target)) == s.md5:
        s.reason = "already filled"
    elif held and not (len(held) == 1 and held[0][2] and target.endswith(f"/{held[0][1]}")):
        s.reason = "belongs to several torrents, or to an incomplete one"
    else:
        s.action, s.reason, s.source, s.old_md5 = "replace", where, source, now
        s.aside = free_aside(s.folder, s.name)
        if held:
            s.torrent, s.torrent_file = held[0][:2]
            s.reason += ", torrent follows"
    if s.action != "hold":
        taken.add(target.lower())
    return s


class Collection:
    """The LB folders and the MD5s of what they hold, as the last audit found them."""

    def __init__(self) -> None:
        conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
        self.folder = {lb: p for lb, p in conn.execute(
            "SELECT lb_number, disk_path FROM my_collection") if p.startswith(f"{DRIVE}/")}
        conn.close()
        self.holds: dict[str, set[str]] = defaultdict(set)
        tops = set(self.folder.values())
        found = pickle.loads((AUDIT / "md5_now.pkl").read_bytes())      # our own file
        for rel, md5 in found.items():
            parts = f"{DRIVE}/{rel}".split("/")
            for i in range(len(parts) - 1, 3, -1):
                if (top := "/".join(parts[:i])) in tops:
                    self.holds[top].add(md5)
                    break


def lbdir_steps(coll: Collection, lbs: set[int], seeding: dict, taken: set[str]) -> list[Step]:
    """One step for each own lbdir that is nowhere in its LB's folder yet."""
    files = [(int(m[1]), e.name, e.path) for e in os.scandir(SITE)
             if (m := re.match(r"LBF-(\d+)-", e.name)) and int(m[1]) in lbs
             and int(m[1]) in coll.folder and is_own_lbdir(e.name)]
    with ThreadPoolExecutor(8) as pool:
        sums = list(pool.map(lambda f: md5_of(f[2]), files))
    out = []
    for (lb, name, path), md5 in sorted(zip(files, sums, strict=True)):
        folder = coll.folder[lb]
        if md5 not in coll.holds[folder]:
            step = Step(lb, "hold", "", folder, name, md5)
            out.append(place(step, path, "lbdir", seeding, taken))
    return out


def extra_steps(coll: Collection, lbs: set[int], seeding: dict, taken: set[str]) -> list[Step]:
    """One step for each info file only the LB's seed has."""
    with (AUDIT / "seed_extras.csv").open(newline="", errors="surrogateescape") as fh:
        rows = [r for r in csv.DictReader(fh) if r["kind"] == "new name"
                and int(r["lb"]) in lbs and int(r["lb"]) in coll.folder]
    with ThreadPoolExecutor(8) as pool:
        known = set(pool.map(md5_of, [e.path for e in os.scandir(SITE)
                                      if e.is_file() and not e.name.endswith(".part")]))
    out = []
    for r in sorted(rows, key=lambda r: (int(r["lb"]), r["path"])):
        lb, base, low = int(r["lb"]), os.path.basename(r["path"]), r["path"].lower()
        folder = coll.folder[lb]
        if (r["md5"] in known or r["md5"] in coll.holds[folder] or low.endswith(JUNK)
                or is_audio(base) or os.path.basename(low).startswith("lbf-")
                or "digiflaw" in low or "lbdir" in os.path.basename(low)):
            continue
        coll.holds[folder].add(r["md5"])
        stem, ext = os.path.splitext(base)
        name, n = f"extras/{base}", 1
        while f"{folder}/{name}".lower() in taken or os.path.lexists(f"{folder}/{name}"):
            n += 1
            name = f"extras/{stem} ({n}){ext}"
        step = Step(lb, "hold", "", folder, name, r["md5"])
        out.append(place(step, r["path"], f"extra from {r['tracker']}", seeding, taken))
    return out


def plan(rows: list[dict[str, str]], qbt_db: Path) -> list[Step]:
    """Decide each row; on the drive it opens only the differing info files."""
    rows = [r for r in rows if r["kind"] == "sidecar" and r["result"] in ("missing", DIFFERS)]
    site, audio_dirs = site_index({int(r["lb"]) for r in rows})
    known = known_sources()
    moved = moved_index({r["listed_md5"] for r in rows if r["result"] == "missing"})
    seeding = torrent_paths(qbt_db)
    steps, taken = [], set()
    for r in rows:
        lb, name, md5 = int(r["lb"]), r["listed_name"], r["listed_md5"]
        folder = f"{DRIVE}/{r['folder']}"
        differs = r["result"] == DIFFERS
        target, sub = f"{folder}/{name}", os.path.dirname(name)
        s = Step(lb, "hold", "", folder, name, md5, old_md5=r["note"] if differs else "")
        steps.append(s)
        source = site.get((lb, md5), "")
        where = "LB site copy"
        if not source and not differs:
            source = next((p for p in moved.get(md5, ()) if os.path.isfile(p)), "")
            where = "elsewhere on the drive"
        if not source:
            source, where = known.get((lb, md5), ""), "found by the last search"
        if "|" in md5:
            s.reason = "lbdir gives two MD5s for this name"
        elif not source:
            s.reason = "no exact source"
        elif is_audio(name):
            s.reason = "audio"
        elif name.startswith("/") or ".." in name.split("/") or ntfs_safe_path(name) != name:
            s.reason = "name not usable on NTFS or outside the folder"
        elif (held := seeding.get(target.lower(), [])) and not (
                differs and len(held) == 1 and held[0][2]
                and target.endswith(f"/{held[0][1]}")):
            s.reason = "belongs to several torrents, or to an incomplete one"
        elif target.lower() in taken:
            s.reason = "another LB in this folder already fills it"
        elif not os.path.isdir(folder):
            s.reason = "changed since the audit"
        elif sub and sub.lower() in audio_dirs[lb] and not os.path.isdir(f"{folder}/{sub}"):
            s.reason = "its audio subfolder does not exist here"
        elif not differs and os.path.isfile(target) and md5_of(target) == md5:
            s.reason = "already filled"
        elif os.path.isfile(target) != differs or os.path.lexists(target) != differs:
            s.reason = ("present under another spelling" if differs
                        else "changed since the audit")
        elif differs and md5_of(target) != s.old_md5:
            s.reason = "already filled" if md5_of(target) == md5 else "changed since the audit"
        else:
            s.action, s.reason, s.source = "replace" if differs else "add", where, source
            s.aside = free_aside(folder, name) if differs else ""
            taken.add(target.lower())
            if held:
                s.torrent, s.torrent_file = held[0][:2]
                s.reason += ", torrent follows"
    return steps


class Qbt:
    """The running qBittorrent."""

    def __init__(self) -> None:
        self.session, self.base = qbt_session()

    def files(self, infohash: str) -> dict[str, float]:
        """A torrent's files and their progress."""
        r = self.session.get(f"{self.base}/api/v2/torrents/files",
                             params={"hash": infohash}, timeout=30)
        r.raise_for_status()
        return {f["name"]: f["progress"] for f in r.json()}

    def rename(self, infohash: str, old: str, new: str) -> None:
        """Ask qBittorrent to move one file; it answers before the move is done."""
        r = self.session.post(f"{self.base}/api/v2/torrents/renameFile", timeout=30,
                              data={"hash": infohash, "oldPath": old, "newPath": new})
        r.raise_for_status()


def move_aside(s: Step, qbt: Qbt | None, back: bool = False) -> None:
    """Move the differing file to ``extras/`` (or *back*), through its torrent if any.

    Raises:
        ValueError: When qBittorrent did not move it; the file is where it was.
    """
    here, there = Path(s.folder) / s.name, Path(s.folder) / s.aside
    old = s.torrent_file
    new = old[:len(old) - len(s.name)] + s.aside
    if back:
        here, there, old, new = there, here, new, old
    if not s.torrent:
        os.rename(here, there)
        return
    if qbt is None:
        raise ValueError("qBittorrent is not connected")
    if qbt.files(s.torrent).get(old) != 1:
        raise ValueError("the torrent does not hold this file complete any more")
    qbt.rename(s.torrent, old, new)
    for _ in range(100):
        if new in qbt.files(s.torrent) and there.is_file() and not os.path.lexists(here):
            break
        time.sleep(0.1)
    else:
        raise ValueError("qBittorrent did not move the file; check this torrent")
    if md5_of(there) != s.old_md5:
        raise ValueError("the moved file is not the one expected; check this torrent")


def do_step(s: Step, qbt: Qbt | None = None) -> None:
    """Carry out one step; raises before anything is changed when a check fails."""
    target = Path(s.folder) / s.name
    root = Path(s.folder).resolve()
    if (root.parent == DRIVE or not root.is_relative_to(DRIVE)
            or not target.resolve().is_relative_to(root)):
        raise ValueError("outside the LB folder")
    if md5_of(s.source) != s.md5:
        raise ValueError("source no longer has the listed MD5")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".fill-{os.getpid()}.tmp")
    try:
        with tmp.open("xb") as fh:
            fh.write(Path(s.source).read_bytes())
            fh.flush()
            os.fsync(fh.fileno())
        shutil.copystat(s.source, tmp)
        if md5_of(tmp) != s.md5:
            raise ValueError("the copy does not have the listed MD5")
        if s.action == "replace":
            if md5_of(target) != s.old_md5:
                raise ValueError("the present file changed since the audit")
            aside = Path(s.folder) / s.aside
            if os.path.lexists(aside):
                raise ValueError(f"{s.aside} is taken")
            aside.parent.mkdir(parents=True, exist_ok=True)
            move_aside(s, qbt)
        elif os.path.lexists(target):
            raise ValueError("something is there now")
        try:
            os.rename(tmp, target)
        except OSError:
            if s.action == "replace":
                move_aside(s, qbt, back=True)
            raise
    finally:
        tmp.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    """Command line entry point."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write to the drive")
    ap.add_argument("--lb", type=int, nargs="+", help="only these LB numbers")
    ap.add_argument("--only", choices=PARTS, nargs="+", default=PARTS, help="some parts only")
    ap.add_argument("--qbt-db", type=Path, default=QBT_DB)
    a = ap.parse_args(argv)
    if not os.path.ismount(DRIVE):
        raise SystemExit(f"{DRIVE} is not mounted")
    with (AUDIT / "lbdir_issues.csv").open(newline="", errors="surrogateescape") as fh:
        rows = [r for r in csv.DictReader(fh) if not a.lb or int(r["lb"]) in a.lb]
    # The lbdirs come last in the list of names to claim: what an lbdir lists goes first.
    steps = plan(rows, a.qbt_db) if "info" in a.only else []
    if set(a.only) - {"info"}:
        coll, seeding = Collection(), torrent_paths(a.qbt_db)
        lbs = set(a.lb or coll.folder)
        taken = {f"{s.folder}/{s.name}".lower() for s in steps if s.action != "hold"}
        for s in steps:
            if s.action != "hold":
                coll.holds[s.folder].add(s.md5)
        if "lbdirs" in a.only:
            steps += lbdir_steps(coll, lbs, seeding, taken)
        if "extras" in a.only:
            steps += extra_steps(coll, lbs, seeding, taken)
    out = AUDIT / "info_fill_plan.csv"
    with out.open("w", newline="", errors="surrogateescape") as fh:
        w = csv.DictWriter(fh, list(Step.__dataclass_fields__))
        w.writeheader()
        w.writerows(asdict(s) for s in steps)
    say = sys.stdout.write
    for (act, why), n in sorted(Counter((s.action, s.reason) for s in steps).items()):
        say(f"{act:8} {n:6}  {why}\n")
    todo = [s for s in steps if s.action != "hold"]
    size = sum(os.path.getsize(s.source) for s in todo)
    say(f"{len(todo)} files, {size / 1e6:.0f} MB, {len({s.lb for s in todo})} LBs\n")
    say(f"Plan: {out}\n")
    if not a.apply:
        say("Dry run: nothing was written to the drive.\n")
        return 0
    bad = 0
    qbt = Qbt() if any(s.torrent for s in todo) else None
    with (AUDIT / "info_fill_done.csv").open("a", newline="", errors="surrogateescape") as fh:
        w = csv.DictWriter(fh, [*Step.__dataclass_fields__, "result"])
        if fh.tell() == 0:
            w.writeheader()
        for s in todo:
            try:
                do_step(s, qbt)
                result = "done"
            except (OSError, ValueError, requests.RequestException) as e:
                result, bad = f"failed: {e}", bad + 1
            w.writerow({**asdict(s), "result": result})
            fh.flush()
    say(f"Placed {len(todo) - bad}, failed {bad}\n")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
