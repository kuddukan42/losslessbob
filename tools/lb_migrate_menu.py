#!/usr/bin/env python3
"""Menu for the LB collection move, sized for a phone (TODO-378).

Every step of tools/lb_migrate.py can be started, watched and stopped from here.
The work runs in the background (tools/lb_migrate_jobs.py): quitting the menu,
closing tmux or losing the connection never stops it, and opening the menu again
shows where it is.

Usage:
  .venv/bin/python3 tools/lb_migrate_menu.py --tmux     # in the tmux session "lbmove"
  .venv/bin/python3 tools/lb_migrate_menu.py            # in this terminal
  .venv/bin/python3 tools/lb_migrate_menu.py --status   # print the status and end

Keys: the letter or number in front of a line, or up/down and Enter; q goes back.
"""
from __future__ import annotations

import argparse
import csv
import curses
import json
import locale
import os
import shutil
import sqlite3
import subprocess
import sys
import textwrap
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from tools import lb_migrate as m  # noqa: E402
from tools import lb_migrate_jobs as jobs  # noqa: E402
from tools import lb_migrate_programs as programs  # noqa: E402
from tools.lb_migrate_copy import show  # noqa: E402

DEFAULT_DEST = "/mnt/MEDIA8"
TMUX_SESSION = "lbmove"
REFRESH_MS = 1000
STALL_SECONDS = 300       # no bytes for this long is worth a warning
QUIET_SECONDS = 30        # a job writes its state every two seconds
LOG_TAIL = 2 << 20        # a log is read from this far before its end
WIDEST = 100              # no use in longer lines on a big screen

Line = tuple[str, str]    # text and style: "", bold, dim, good, warn, bad, title
STEPS = ("plan", "copy", "verify", "check", "switch", "confirm")
NAMES = {"plan": "Plan", "copy": "Copy", "verify": "Verify", "check": "Check audio",
         "switch": "Switch", "confirm": "Confirm", "rollback": "Undo switch"}


@dataclass
class Config:
    """Where everything is, and whether this is a trial on a few LBs."""

    dest: str
    out: Path = m.OUT
    db: Path = m.DB
    qbt_db: Path = m.QBT_DB
    backups: Path = REPO / "data" / "backups"
    sources: list[str] = field(default_factory=list)
    folder: Path = jobs.JOBS
    lbs: list[int] = field(default_factory=list)

    def argv(self, cmd: str, *flags: str) -> list[str]:
        """Arguments of one lb_migrate.py command."""
        out = [cmd, "--dest", self.dest, "--out", str(self.out),
               "--db", str(self.db)]
        if cmd != "verify":
            for s in self.sources:
                out += ["--source", s]
        if cmd in ("switch", "confirm", "rollback"):
            out += ["--qbt-db", str(self.qbt_db), "--backups", str(self.backups)]
        if cmd in ("plan", "copy", "switch"):
            for lb in self.lbs:
                out += ["--lb", str(lb)]
        return out + list(flags)

    @property
    def scope(self) -> str:
        """What the steps work on."""
        return f"trial {', '.join(f'LB-{n}' for n in self.lbs)}" if self.lbs else "everything"


@dataclass
class Overview:
    """How far the move is, read from the files the steps leave behind."""

    plan_at: float = 0.0
    plan_ok: bool = False
    plan_files: int = 0
    files: int = 0
    done: int = 0
    failed: int = 0
    bytes: int = 0
    verified: int = 0
    unchecked: int = 0
    damaged: int = 0
    torrents: int = 0          # switched and not undone
    folders_here: int = 0      # collection folders recorded on the new drive
    folders: int = 0
    free: int = 0
    error: str = ""

    @property
    def copied(self) -> bool:
        """Every file of the plan is on the new drive."""
        return bool(self.files) and self.done == self.files >= self.plan_files


def _read(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=2)


def locked(out: Path) -> bool:
    """Whether a copy, verify, check or switch holds its lock, also one started by hand.

    Read from ``/proc/locks``: trying the lock could turn away a step that is
    just starting.
    """
    try:
        inode = (out / "copy.lock").stat().st_ino
        return any(line.split()[1] == "FLOCK" and line.split()[5].endswith(f":{inode}")
                   for line in Path("/proc/locks").read_text().splitlines()
                   if line.split()[1] != "->")
    except (OSError, IndexError):
        return False


def overview(cfg: Config) -> Overview:
    """Read the state of the move. Only for when no step is running."""
    o = Overview()
    plan = (cfg.out / "trial" if cfg.lbs else cfg.out) / "plan.json"
    try:
        data = json.loads(plan.read_text())
        o.plan_at, o.plan_ok = plan.stat().st_mtime, not data["blocked"]
        o.plan_files = data["files"]
    except (OSError, ValueError, KeyError):
        pass
    try:
        if (cfg.out / "copy_state.db").exists():
            conn = _read(cfg.out / "copy_state.db")
            for status, good, n, size in conn.execute(
                    "SELECT status, verified, COUNT(*), SUM(CASE WHEN status='copied' THEN size"
                    " ELSE 0 END) FROM files WHERE current=1 GROUP BY status, verified"):
                o.files += n
                o.bytes += size or 0
                o.done += n if status in ("copied", "linked") else 0
                o.failed += n if status in ("error", "bad", "foreign") else 0
                o.verified += n if good else 0
            o.unchecked, o.damaged = conn.execute(
                "SELECT COALESCE(SUM(audio IS NULL AND (lower(CAST(rel AS TEXT)) LIKE '%.flac' OR"
                " lower(CAST(rel AS TEXT)) LIKE '%.shn' OR lower(CAST(rel AS TEXT)) LIKE '%.wav')),"
                " 0), COALESCE(SUM(audio LIKE 'damaged%'), 0) FROM files"
                " WHERE current=1 AND status='copied'").fetchone()
            conn.close()
        if (cfg.out / "switch.db").exists():
            conn = _read(cfg.out / "switch.db")
            o.torrents = conn.execute("SELECT COUNT(DISTINCT col) FROM changes WHERE undone=0 AND"
                                      " what='torrent'").fetchone()[0]
            conn.close()
        conn = _read(cfg.db)
        paths = [r[0] or "" for r in conn.execute("SELECT DISTINCT disk_path FROM my_collection")]
        conn.close()
        o.folders, o.folders_here = len(paths), sum(
            p.startswith(cfg.dest + "/") for p in paths)
    except sqlite3.Error as e:
        o.error = str(e)
    if os.path.ismount(cfg.dest):
        o.free = shutil.disk_usage(cfg.dest).free
    return o


def size(n: float) -> str:
    """Bytes in the unit that fits."""
    for unit, power in (("TiB", 40), ("GiB", 30), ("MiB", 20)):
        if n >= 2**power:
            return f"{n / 2**power:.2f} {unit}"
    return f"{n / 1024:.0f} KiB"


def span(seconds: float) -> str:
    """A length of time in two units."""
    s = int(max(0, seconds))
    for big, small, a, b in ((86400, 3600, "d", "h"), (3600, 60, "h", "m"), (60, 1, "m", "s")):
        if s >= big:
            return f"{s // big}{a} {s % big // small}{b}"
    return f"{s}s"


def when(at: float) -> str:
    """Clock time, with the weekday or date when it is not today."""
    t = time.localtime(at)
    if t[:3] == time.localtime()[:3]:
        return time.strftime("%H:%M", t)
    return time.strftime("%a %H:%M" if abs(at - time.time()) < 6 * 86400 else "%b %d %H:%M", t)


def bar(share: float, width: int, plain: bool = False) -> str:
    """A progress bar *width* wide."""
    n = int(max(0.0, min(1.0, share)) * width)
    return ("#" if plain else "█") * n + ("-" if plain else "░") * (width - n)


def short(path: str, width: int) -> str:
    """The end of a path, which says more than its start."""
    return path if len(path) <= width else "..." + path[-(width - 3):]


def progress_lines(rec: dict, width: int, plain: bool = False) -> list[Line]:
    """Bar, amounts, speed and time left of a running job."""
    now = time.time()
    steps = rec["steps"]
    i = rec.get("step", 0)
    name = NAMES[steps[i][0]].upper()
    if "--apply" not in steps[i] and steps[i][0] in ("copy", "switch", "rollback"):
        name += " (dry run)"
    of = f" {i + 1}/{len(steps)}" if len(steps) > 1 else ""
    out: list[Line] = [(f"{name}{of}  {span(now - rec['started'])}", "bold")]
    if rec.get("stopping"):
        out.append(("Stopping, saving progress...", "warn"))
    p = rec.get("progress")
    if not p:
        out.append((rec.get("last") or "Starting...", "dim"))
    elif p["unit"] == "bytes" and p["total"]:
        share = p["done"] / p["total"]
        out.append((f"{bar(share, max(8, min(40, width) - 7), plain)} {share * 100:5.1f}%", "good"))
        out.append((f"{p['verb']} {size(p['done'])} of {size(p['total'])}", ""))
        out.append((f"{p['rate'] / 1e6:.0f} MB/s now, {p['average'] / 1e6:.0f} average", ""))
        if p["left"] is not None and p["done"] < p["total"]:
            out.append((f"{span(p['left'])} left, ready {when(now + p['left'])}", "bold"))
    elif p["total"]:
        share = p["done"] / p["total"]
        out.append((f"{bar(share, max(8, min(40, width) - 7), plain)} {share * 100:5.1f}%", "good"))
        out.append((f"{p['verb']} {p['done']:,} of {p['total']:,} {p['unit']}", ""))
    elif p["done"]:
        out.append((f"{p['verb'].capitalize()} {p['done']:,} {p['unit']}", ""))
    if n := rec.get("n_problems"):
        out.append((f"{n:,} file problem{'s' if n > 1 else ''}", "bad"))
    if now - rec.get("beat", now) > QUIET_SECONDS:
        out.append((f"No sign of life for {span(now - rec['beat'])}: drive or computer very busy?",
                    "bad"))
    elif (p and p["unit"] == "bytes" and p["done"] < p["total"]
          and now - p["moved"] > STALL_SECONDS):
        out.append((f"No progress for {span(now - p['moved'])}", "bad"))
    return out


def ended_line(rec: dict) -> Line:
    """How a finished job ended, in one line."""
    style = {"ok": "good", "failed": "bad", "died": "bad", "stopped": "warn"}[rec["state"]]
    at = when(rec.get("ended") or rec.get("beat") or rec["started"])
    text = {"ok": "done", "failed": "needs a look", "stopped": "stopped",
            "died": "ended without a word (crash or reboot)"}[rec["state"]]
    return f"{rec['title']}: {text}, {at}", style


def step_state(o: Overview, step: str, last: dict | None = None) -> Line:
    """What the home screen says behind a step."""
    if step == "plan":
        if not o.plan_at:
            return "not made", "dim"
        return f"{'ready' if o.plan_ok else 'NOT READY'}, {when(o.plan_at)}", (
            "good" if o.plan_ok else "bad")
    if step == "copy":
        total = max(o.files, o.plan_files)
        if not o.files:
            return "not started", "dim"
        if o.failed:
            return f"{o.failed:,} failed, {o.done:,} good", "bad"
        return (f"all {o.files:,} files", "good") if o.copied else (
            f"{o.done:,} of {total:,}", "warn")
    if step == "verify":
        if not o.verified:
            return "not started", "dim"
        done = o.copied and o.verified == o.files
        return (f"all {o.verified:,} good", "good") if done else (
            f"{o.verified:,} good so far", "warn")
    if step == "check":
        if o.damaged:
            return f"{o.damaged:,} damaged", "bad"
        if not o.files or not o.done:
            return "not started", "dim"
        if o.unchecked:
            return f"{o.unchecked:,} to do", "warn"
        return ("no damage found", "good") if o.copied else ("no damage so far", "warn")
    if step == "switch":
        if not o.folders_here:
            return "not yet", "dim"
        return f"{o.folders_here:,} of {o.folders:,} folders", (
            "good" if o.folders_here == o.folders else "warn")
    if last is None:
        return ("to do", "warn") if o.folders_here else ("-", "dim")
    return ("confirmed", "good") if last["state"] == "ok" else ("NOT confirmed", "bad")


def next_step(o: Overview, trial: bool = False) -> str:
    """The step to do next."""
    if not o.plan_ok:
        return "plan"
    if not o.copied:
        return "copy"
    if o.verified < o.files:
        return "verify"
    if o.unchecked:
        return "check"
    if o.folders_here < (1 if trial else o.folders):
        return "switch"
    return "confirm"


def wrap(text: str, width: int, indent: str = "  ") -> list[str]:
    """Break a line for a narrow screen; long file names are cut anywhere."""
    if len(text) <= width:
        return [text]
    return textwrap.wrap(text, width, subsequent_indent=indent, break_long_words=True,
                         break_on_hyphens=False, drop_whitespace=True) or [""]


def log_lines(path: Path, problems: bool = False) -> list[Line]:
    """The end of a log, with the date cut off and what matters coloured."""
    try:
        with path.open("rb") as fh:
            end = fh.seek(0, os.SEEK_END)
            fh.seek(max(0, end - LOG_TAIL))
            text = fh.read().decode("utf-8", "replace")
    except OSError as e:
        return [(f"{path}: {e.strerror}", "bad")]
    lines = text.split("\n")[1 if end > LOG_TAIL else 0:]
    out: list[Line] = []
    day = ""
    for line in lines:
        stamped = len(line) > 19 and line[4] == line[7] == "-" and line[13] == line[16] == ":"
        body = line[20:] if stamped else line
        if stamped and line[:10] != day and not problems:
            if day:
                out.append((f"----- {line[:10]}", "bold"))
            day = line[:10]
        style = ""
        if body.startswith((*jobs.FILE_PROBLEMS, "NOT ", "BLOCKED", "REFUSED", "STOPPED",
                            "CRASHED")):
            style = "bad"
        elif body.startswith(("===", "copied ", "verified ", "tested ", "walked ", "linked ")):
            style = "dim"
        elif body.startswith(("READY", "VERIFIED", "SWITCHED", "CONFIRMED", "ROLLED BACK")):
            style = "good"
        if not problems or style == "bad":
            out.append((f"{line[11:16]} {body}" if stamped else body, style))
    while out and not out[-1][0].strip():
        out.pop()
    return out or [("Nothing here" if problems else "The log is empty", "dim")]


def plan_problems(cfg: Config) -> dict[str, list[str]]:
    """The problem list of the last plan, by kind."""
    path = (cfg.out / "trial" if cfg.lbs else cfg.out) / "problems.csv"
    out: dict[str, list[str]] = {}
    try:
        with path.open(newline="", encoding="utf-8", errors="replace") as fh:
            for row in list(csv.reader(fh))[1:]:
                out.setdefault(row[0], []).append("  ".join(x for x in row[1:] if x))
    except OSError:
        pass
    return out


def damaged(cfg: Config) -> list[str]:
    """The damaged files of the last check."""
    try:
        with (cfg.out / "damaged.csv").open(newline="", encoding="utf-8",
                                            errors="replace") as fh:
            return [f"{f'LB-{lb}' if lb else 'seed'}: {rel}: {why}"
                    + (f"  (maybe good: {good})" if good else "")
                    for why, lb, rel, good in list(csv.reader(fh))[1:]]
    except OSError:
        return []


def failed_files(cfg: Config) -> list[str]:
    """Files the last copy or verify could not do."""
    if not (cfg.out / "copy_state.db").exists():
        return []
    try:
        conn = _read(cfg.out / "copy_state.db")
        rows = conn.execute("SELECT src, error, status FROM files WHERE current=1 AND status IN"
                            " ('error','bad','foreign') ORDER BY src LIMIT 2000").fetchall()
        conn.close()
    except sqlite3.Error as e:
        return [f"cannot read the copy's state: {e}"]
    return [f"{show(src)}: {error or status}" for src, error, status in rows]


class Watcher(threading.Thread):
    """Reads job and move state in the background, so the keys always answer."""

    def __init__(self, cfg: Config) -> None:
        super().__init__(daemon=True)
        self.cfg = cfg
        self.job: dict | None = None
        self.confirm: dict | None = None
        self.view = Overview()
        self.ready = False
        self.hand = False         # a step started by hand, outside the menu, is running
        self.again = threading.Event()

    @property
    def running(self) -> dict | None:
        """The job that is running."""
        return self.job if self.job and self.job["state"] == "running" else None

    def look(self, full: bool) -> None:
        """Read once; *full* also reads the databases, unless a step is using them."""
        self.job = jobs.latest(self.cfg.folder)
        self.hand = not self.running and locked(self.cfg.out)
        if full and not self.running and not self.hand:
            self.view = overview(self.cfg)
            past = jobs.history(self.cfg.folder)
            self.confirm = None
            for rec in past:
                kind = rec["steps"][0]
                if kind[0] == "confirm" and rec.get("ended"):
                    self.confirm = rec
                if kind[0] == "confirm" or (kind[0] in jobs.EDITS and "--apply" in kind):
                    break
        self.ready = True

    def run(self) -> None:
        """Every second, and everything once a minute or when a job ends."""
        due, was = 0.0, None
        while True:
            now = (self.job or {}).get("id"), (self.job or {}).get("state")
            full = self.again.is_set() or time.monotonic() >= due or now != was
            was = now
            self.again.clear()
            try:
                self.look(full)
            except Exception as e:  # noqa: BLE001 - shown, and tried again
                self.view.error = f"{type(e).__name__}: {e}"
            if full:
                due = time.monotonic() + 60
            self.again.wait(1)


def home_lines(w: Watcher, width: int, plain: bool = False) -> list[Line]:
    """The status part of the home screen."""
    if not w.ready:
        return [("Reading...", "dim")]
    if rec := w.running:
        return progress_lines(rec, width, plain)
    out: list[Line] = []
    if w.hand:
        out.append(("A step started outside this menu is running", "warn"))
    elif w.job:
        out.append(ended_line(w.job))
        if w.job["state"] != "ok" and w.job.get("results"):
            out.append((w.job["results"][-1][2], ""))
    else:
        out.append(("Nothing has been run from this menu yet", "dim"))
    if w.view.error:
        out.append((f"Cannot read the state: {w.view.error}", "bad"))
    return out


def status_text(cfg: Config) -> str:
    """The status as plain text."""
    w = Watcher(cfg)
    w.look(True)
    lines = [f"LB move to {cfg.dest} ({cfg.scope})", *(t for t, _ in home_lines(w, 80, True))]
    if not w.running and not w.hand:
        lines += [f"  {NAMES[s]:<12} {step_state(w.view, s, w.confirm)[0]}" for s in STEPS]
        lines += [f"Free: {size(w.view.free)}", f"Next: {NAMES[next_step(w.view, bool(cfg.lbs))]}"]
    return "\n".join(lines) + "\n"


TEXT = {
    "plan": "Walks the old drives, lists what will move and what is in the way. Changes nothing. "
            "qBittorrent must be running.",
    "copy": "Plans again, then copies to the new drive. The old drives are only read. It can be "
            "stopped and continued at any time. qBittorrent must be running.",
    "verify": "Reads the new drive back and compares every file with what was copied. It can be "
              "stopped and continued. Where an original cannot be read, a file you put in its "
              "place is accepted when it matches LB's checksum.",
    "check": "Looks for audio that was already damaged on the old drives. It can be stopped and "
             "continued.",
    "switch": "Points the app and qBittorrent at the new drive. Both must be closed for the real "
              "switch (menu: Programs). Both databases are backed up first.",
    "confirm": "Asks qBittorrent whether it found every switched torrent. Start qBittorrent "
               "first and give it a few minutes.",
    "rollback": "Points the app and qBittorrent back at the old drives. Both must be closed. "
                "The copy on the new drive stays.",
}


class App:
    """The screens."""

    def __init__(self, scr: curses.window, cfg: Config) -> None:
        self.scr, self.cfg = scr, cfg
        self.plain = "utf" not in (locale.getpreferredencoding(False) or "").lower()
        self.watch = Watcher(cfg)
        self.watch.start()
        self.rang = ""
        self.style = {"": 0, "bold": curses.A_BOLD, "dim": curses.A_DIM,
                      "title": curses.A_REVERSE | curses.A_BOLD, "pick": curses.A_REVERSE}
        pairs = {"good": curses.COLOR_GREEN, "warn": curses.COLOR_YELLOW, "bad": curses.COLOR_RED}
        colours = curses.has_colors()
        if colours:
            curses.use_default_colors()
        for i, (name, colour) in enumerate(pairs.items(), 1):
            if colours:
                curses.init_pair(i, colour, -1)
            self.style[name] = (curses.color_pair(i) if colours else 0) | (
                curses.A_BOLD if name == "bad" else 0)
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        scr.keypad(True)
        scr.timeout(REFRESH_MS)

    # --- drawing -------------------------------------------------------------

    def put(self, y: int, text: str, style: str = "") -> None:
        """Write one line, cut to the screen."""
        h, w = self.scr.getmaxyx()
        if not 0 <= y < h:
            return
        text = "".join(c if c.isprintable() else "?" for c in text)
        if self.plain:
            text = text.encode("ascii", "replace").decode()
        try:
            self.scr.addnstr(y, 0, text.ljust(w) if style in ("title", "pick") else text, w,
                             self.style[style])
        except curses.error:         # the last corner of the screen
            pass

    @property
    def size(self) -> tuple[int, int]:
        """Height and usable width."""
        h, w = self.scr.getmaxyx()
        return h, min(w, WIDEST)

    def frame(self, title: str, foot: str) -> None:
        """Clear the screen and draw the first and last line."""
        self.scr.erase()
        h, _ = self.scr.getmaxyx()
        w = self.scr.getmaxyx()[1]
        clock = time.strftime("%H:%M")
        self.put(0, f"{title[:max(0, w - 7)]:<{max(0, w - 6)}}{clock}", "title")
        self.put(h - 1, foot, "dim")

    def key(self) -> str:
        """Wait up to a second for a key; '' when there was none."""
        self.ring()
        try:
            k = self.scr.get_wch()
        except curses.error:
            return ""
        if isinstance(k, int):
            return {curses.KEY_UP: "up", curses.KEY_DOWN: "down", curses.KEY_PPAGE: "pgup",
                    curses.KEY_NPAGE: "pgdn", curses.KEY_HOME: "home", curses.KEY_END: "end",
                    curses.KEY_LEFT: "q", curses.KEY_ENTER: "enter", curses.KEY_BACKSPACE: "del",
                    }.get(k, "")
        return {"\n": "enter", "\r": "enter", "\x1b": "q", "\x7f": "del", "\b": "del"}.get(k, k)

    def ring(self) -> None:
        """Ring the bell once when a job that was running has ended."""
        job = self.watch.job
        if not job:
            return
        if job["state"] == "running":
            self.rang = job["id"]
        elif self.rang == job["id"]:
            self.rang = ""
            curses.beep()

    # --- building blocks -----------------------------------------------------

    def menu(self, title: str, head: Callable[[int], list[Line]],
             items: Callable[[], list[tuple[str, str, str]]], foot: str = "", pick: int = 0,
             live: bool = False) -> str:
        """Show lines and a list to pick from; returns the key of the picked item, or 'q'.

        Args:
            title: First line of the screen.
            head: Text above the list, for a given width.
            items: ``(key, text, style)`` of each choice.
            foot: Last line of the screen.
            pick: Row marked at first.
            live: Return '' every second, so the caller can react to a job that ends.
        """
        top = 0
        while True:
            h, w = self.size
            rows = items()
            pick = max(0, min(pick, len(rows) - 1))
            above = [(part, style) for text, style in head(w) for part in wrap(text, w)]
            # The list matters most: on a low screen the text above it is cut.
            above = above[:max(1, h - 2 - min(len(rows), max(4, h // 2)))]
            room = max(1, h - 2 - len(above))
            top = max(min(top, pick), pick - room + 1, 0)
            top = min(top, max(0, len(rows) - room))
            self.frame(title, foot or "number or Enter: choose  q: back")
            for i, (text, style) in enumerate(above):
                self.put(1 + i, text, style)
            for i, (k, text, style) in enumerate(rows[top:top + room]):
                at = top + i == pick
                self.put(1 + len(above) + i, f"{k if k.isascii() else ' '} {text}"[:w],
                         "pick" if at else style)
            self.scr.refresh()
            k = self.key()
            if k == "up":
                pick -= 1
            elif k == "down":
                pick += 1
            elif k == "enter" and rows:
                return rows[pick][0]
            elif k == "q":
                return "q"
            elif k in [r[0] for r in rows]:
                return k
            elif k == "" and live:
                return f"={pick}"

    def viewer(self, title: str, load: Callable[[], list[Line]], follow: bool = False,
               filter_key: Callable[[], None] | None = None) -> None:
        """Scroll through text; *follow* keeps showing the newest lines."""
        top, lines, read, shape = 0, [], 0.0, (0, 0)
        while True:
            h, w = self.size
            if not read or shape != (h, w) or (follow and time.monotonic() - read >= 2):
                lines = [(p, s) for t, s in load() for p in wrap(t, w, "      ")]
                read, shape = time.monotonic(), (h, w)
            page = max(1, h - 2)
            last = max(0, len(lines) - page)
            top = last if follow else max(0, min(top, last))
            self.frame(f"{title} {min(top + page, len(lines))}/{len(lines)}",
                       "spc/b page g/G ends f live" + (
                           " p bad" if filter_key else "") + " q back")
            for i, (text, style) in enumerate(lines[top:top + page]):
                self.put(1 + i, text, style)
            self.scr.refresh()
            k = self.key()
            if not k:
                continue
            move = {"up": -1, "k": -1, "down": 1, "j": 1, "pgup": -page, "b": -page,
                    "pgdn": page, " ": page}.get(k, 0)
            if k == "q":
                return
            if move:
                top += move
                follow = False
            elif k in ("g", "home"):
                top, follow = 0, False
            elif k in ("G", "end"):
                top, follow = last, False
            elif k == "f":
                follow, read = not follow, 0.0
            elif k == "p" and filter_key:
                filter_key()
                top, read = 0, 0.0

    def ask(self, title: str, text: str) -> str:
        """Read a line of text; '' when cancelled."""
        got = ""
        while True:
            _, w = self.size
            self.frame(title, "Enter: done  Esc: cancel")
            lines = wrap(text, w, "")
            for i, line in enumerate(lines):
                self.put(1 + i, line)
            self.put(2 + len(lines), f"> {got}_", "bold")
            self.scr.refresh()
            self.ring()
            try:
                k = self.scr.get_wch()
            except curses.error:
                continue
            if k in ("\n", "\r", curses.KEY_ENTER):
                return got.strip()
            if k == "\x1b":
                return ""
            if k in ("\x7f", "\b", curses.KEY_BACKSPACE):
                got = got[:-1]
            elif isinstance(k, str) and k.isprintable():
                got += k

    def tell(self, title: str, text: str, style: str = "") -> None:
        """Show a message until a key is pressed."""
        self.menu(title, lambda w: [(t, style) for t in text.split("\n")] + [("", "")],
                  lambda: [("o", "OK", "")], "Enter: go on")

    def sure(self, title: str, text: str) -> bool:
        """Ask yes or no; No is marked."""
        return self.menu(title, lambda w: [(t, "") for t in text.split("\n")] + [("", "")],
                         lambda: [("n", "No", ""), ("y", "Yes", "")]) == "y"

    def working(self, title: str, text: str, work: Callable[[], str]) -> str:
        """Run something that takes a moment, then show and return what it says."""
        self.frame(title, "")
        self.put(2, text)
        self.scr.refresh()
        try:
            said = work()
        except Exception as e:  # noqa: BLE001 - shown to the user
            said = f"Failed: {e}"
        self.tell(title, said)
        return said

    # --- screens -------------------------------------------------------------

    def home(self) -> None:
        """The first screen."""
        pick: int | None = None
        w = self.watch

        def items() -> list[tuple[str, str, str]]:
            live = w.running
            out = [("m", "Watch the running job", "bold")] if live else []
            for i, s in enumerate(STEPS, 1):
                said, style = ("", "dim") if live or w.hand else step_state(
                    w.view, s, w.confirm)
                out.append((str(i), f"{NAMES[s]:<12}{said}", style))
            out += [("a", "Copy + verify + check", ""), ("l", "Logs", ""),
                    ("p", "Problem lists", ""), ("o", "Programs to open or close", ""),
                    ("s", f"Scope: {self.cfg.scope}", "warn" if self.cfg.lbs else ""),
                    ("u", "Undo the switch", "")]
            return out

        def head(width: int) -> list[Line]:
            out = home_lines(w, width, self.plain)
            if w.ready and not w.running and not w.hand:
                ahead = next_step(w.view, bool(self.cfg.lbs))
                free = f"  Free {size(w.view.free)}" if w.view.free else "  Drive not mounted"
                out.append((f"Next: {NAMES[ahead]}{free}", "bold"))
            return out

        while True:
            step = next_step(w.view, bool(self.cfg.lbs)) if w.ready else "plan"
            run = w.running
            if pick is None and w.ready:
                pick = 0 if run else STEPS.index(step)
            got = self.menu(f"LB move to {self.cfg.dest}", head, items,
                            "q: quit, a running job goes on", pick or 0, live=True)
            if got.startswith("="):
                pick = int(got[1:]) if pick is not None else None
                continue
            if got == "q":
                return
            pick = [r[0] for r in items()].index(got) if got in [r[0] for r in items()] else 0
            if got == "m":
                self.monitor()
            elif got == "l":
                self.logs()
            elif got == "p":
                self.problems()
            elif got == "o":
                self.programs()
            elif got == "s":
                self.scope()
            elif got == "u":
                self.step("rollback")
            elif got == "a":
                self.all_three()
            elif got.isdigit():
                self.step(STEPS[int(got) - 1])
            pick = None

    def busy(self) -> bool:
        """Say so when a job is running."""
        if not self.watch.running and not self.watch.hand:
            return False
        self.tell("Wait", "Something is still running. Only one step at a time.", "warn")
        return True

    def launch(self, title: str, steps: list[list[str]]) -> None:
        """Start a job and watch it."""
        self.frame(title, "")
        self.put(2, "Starting...")
        self.scr.refresh()
        try:
            jobs.start(title, steps, self.cfg.dest, self.cfg.folder)
        except (RuntimeError, OSError) as e:
            self.tell(title, str(e), "bad")
            return
        self.watch.job = jobs.latest(self.cfg.folder)
        self.monitor()

    def step(self, step: str) -> None:
        """Explain one step and start it."""
        if self.busy():
            return
        name, trial = NAMES[step], " (trial)" if self.cfg.lbs else ""
        choices = {
            "plan": [("1", "Make the plan", "")],
            "copy": [("1", "Dry run: only show", ""), ("2", "Copy for real", "bold")],
            "verify": [("1", "Files not verified yet", ""), ("2", "Everything again", "")],
            "check": [("1", "Check the audio", "")],
            "switch": [("1", "Dry run: only show", ""), ("2", "Switch for real", "bold")],
            "confirm": [("1", "Ask qBittorrent", "")],
            "rollback": [("1", "Dry run: only show", ""), ("2", "Undo for real", "bold")]}[step]
        whole = step in ("verify", "check", "confirm", "rollback")
        about = ("Works on what the last copy covered." if step in ("verify", "check") else
                 "Covers every switch so far." if whole else f"Scope: {self.cfg.scope}")
        got = self.menu(name, lambda w: [(TEXT[step], ""), (about, "warn" if trial else "dim"),
                                         ("", "")], lambda: choices)
        if got == "q":
            return
        flags: list[str] = []
        if got == "2":
            flags = ["--again"] if step == "verify" else ["--apply"]
        if flags == ["--apply"] and step == "copy" and not self.sure(
                "Copy for real", f"Copy {self.cfg.scope} to {self.cfg.dest}?"):
            return
        if flags == ["--apply"] and step in jobs.EDITS:
            if open_now := programs.running():
                self.tell(name, f"Close first: {' and '.join(open_now)}.\nMenu: Programs.", "bad")
                return
            word = "switch" if step == "switch" else "undo"
            if self.ask(name, f"This changes the app and qBittorrent ({self.cfg.scope}) and "
                              f"cannot be stopped half-way. Type {word} to go on.".replace(
                                  f"({self.cfg.scope}) ", "" if whole else f"({self.cfg.scope}) ")
                        ).lower() != word:
                return
        title = name + (" for real" if flags == ["--apply"] else
                        " dry run" if step in ("copy", "switch", "rollback") else "")
        self.launch(title + ("" if whole else trial), [self.cfg.argv(step, *flags)])

    def all_three(self) -> None:
        """Copy, verify and check without waiting for a person in between."""
        if self.busy() or not self.sure(
                "Copy + verify + check",
                f"Copy {self.cfg.scope} to {self.cfg.dest}, then verify, then check the audio?\n"
                "Files that fail are listed and do not stop the rest. A blocked plan or a full "
                "or lost drive does."):
            return
        self.launch("Copy + verify + check" + (" (trial)" if self.cfg.lbs else ""),
                    [self.cfg.argv("copy", "--apply"), self.cfg.argv("verify"),
                     self.cfg.argv("check")])

    def monitor(self) -> None:
        """Live view of the running or last job."""
        while True:
            rec = self.watch.job
            if not rec:
                return
            h, w = self.size
            run = rec["state"] == "running"
            can = run and jobs.stoppable(rec["steps"]) and not rec.get("stopping")
            self.frame(rec["title"], ("s stop  " if can else "") + "l log" + (
                "  p problems" if rec.get("n_problems") else "") + "  q back")
            lines = progress_lines(rec, w, self.plain) if run else [ended_line(rec)]
            for cmd, code, said in rec.get("results") or []:
                lines.append((f"{NAMES.get(cmd, cmd)}: {said}", "good" if not code else (
                    "warn" if code == 130 else "bad")))
            if run:
                p = rec.get("progress")
                if p and p["item"]:
                    lines.append((short(p["item"], w * 2), "dim"))
                if rec.get("free"):
                    lines.append((f"Free on new drive {size(rec['free'])}", ""))
                if not jobs.stoppable(rec["steps"]):
                    lines.append(("This step cannot be stopped half-way.", "dim"))
            y = 1
            for text, style in lines:
                for part in wrap(text, w):
                    self.put(y, part, style)
                    y += 1
            room = h - 2 - y
            if room > 1:          # what is left of the screen shows the log
                tail = [(p, s) for t, s in log_lines(Path(rec["log"]))[-room:]
                        for p in wrap(t, w, "      ")][-room:]
                self.put(y, "-" * w, "dim")
                for i, (text, style) in enumerate(tail):
                    self.put(y + 1 + i, text, style)
            self.scr.refresh()
            k = self.key()
            if k == "q":
                return
            if k == "l":
                self.log(rec)
            elif k == "p" and rec.get("n_problems"):
                self.job_problems(rec)
            elif k == "s" and can and self.sure(
                    "Stop", "Stop this job? What is done stays; run the step again to continue."):
                now = jobs.latest(self.cfg.folder)
                if now and now["id"] == rec["id"]:
                    jobs.stop(now)

    def job_problems(self, rec: dict) -> None:
        """Files one job had trouble with."""
        n, kept = rec["n_problems"], rec["problems"]
        more = [(f"The last {len(kept)} of {n:,}; all are in the log", "dim")] if n > len(
            kept) else []
        self.viewer("Problems", lambda: more + [(p, "bad") for p in kept])

    def log(self, rec: dict) -> None:
        """Log of one job."""
        only = [False]

        def flip() -> None:
            only[0] = not only[0]

        self.viewer("Log", lambda: log_lines(Path(rec["log"]), only[0]),
                    follow=rec["state"] == "running", filter_key=flip)

    def logs(self) -> None:
        """List of all jobs."""
        while True:
            past = jobs.history(self.cfg.folder)
            if not past:
                self.tell("Logs", "Nothing has been run from this menu yet.")
                return
            # Rows past the ninth have no key of their own: arrows and Enter.
            keys = [str(i + 1) if i < 9 else chr(0x100 + i) for i in range(len(past))]
            rows = [(k, f"{when(r['started'])} {r['title']}: {r['state']}",
                     {"ok": "", "running": "good", "stopped": "warn"}.get(r["state"], "bad"))
                    for k, r in zip(keys, past, strict=True)]
            got = self.menu("Logs", lambda w: [(f"{self.cfg.folder}", "dim")], lambda r=rows: r)
            if got == "q":
                return
            self.log(past[keys.index(got)])

    def problems(self) -> None:
        """Lists the steps left: plan problems, failed and damaged files."""
        if self.watch.running and self.watch.running.get("n_problems"):
            self.job_problems(self.watch.running)
            return
        lists = {f"Plan: {k}": v for k, v in plan_problems(self.cfg).items()}
        if not self.watch.running and not self.watch.hand:
            if failed := failed_files(self.cfg):
                lists["Not copied or not good"] = failed
        if bad := damaged(self.cfg):
            lists["Damaged audio"] = bad
        if not lists:
            self.tell("Problem lists", "No problems listed.", "good")
            return
        names = list(lists)
        while True:
            got = self.menu("Problem lists", lambda w: [("From the last plan, copy and check",
                                                         "dim")],
                            lambda: [(str(i), f"{len(lists[n]):,} {n}", "")
                                     for i, n in enumerate(names, 1)])
            if got == "q":
                return
            name = names[int(got) - 1]
            self.viewer(name, lambda n=name: [(x, "") for x in lists[n]])

    def programs(self) -> None:
        """Close or start qBittorrent, close the app."""
        seen: dict[str, object] = {"at": 0.0, "on": []}

        def on() -> list[str]:
            if time.monotonic() - seen["at"] > 3:
                seen.update(at=time.monotonic(), on=programs.running())
            return seen["on"]

        def head(_: int) -> list[Line]:
            return [(f"{n}: {'running' if n in on() else 'closed'}",
                     "good" if n in on() else "dim") for n in (programs.QBT, programs.APP)] + [
                ("Running for plan, copy and confirm: qBittorrent. Closed for the switch: both.",
                 ""), ("", "")]

        while True:
            got = self.menu("Programs", head, lambda: [
                ("1", "Close qBittorrent" if programs.QBT in on() else "Start qBittorrent", ""),
                *([("2", "Close the LosslessBob app", "")] if programs.APP in on() else [])])
            if got == "q":
                return
            if self.watch.running or self.watch.hand:
                self.tell("Wait", "Not while a step is running.", "warn")
                continue
            if got == "2":
                if self.sure("Close the app", "Close the LosslessBob app? What it is doing "
                                              "(downloads, scans) is cut short."):
                    self.working("Close the app", "Closing...", programs.close_app)
            elif programs.QBT not in on():
                self.working("Start qBittorrent", "Starting...", programs.start_qbt)
            elif self.sure("Close qBittorrent", "Close qBittorrent? Seeding stops until it is "
                                                "started again."):
                self.working("Close qBittorrent", "Closing, this can take a minute...",
                             programs.close_qbt)
            seen["at"] = 0.0

    def scope(self) -> None:
        """Everything, or a trial on a few LBs."""
        if self.busy():
            return
        got = self.menu("Scope", lambda w: [
            (f"Now: {self.cfg.scope}", "bold"),
            ("A trial runs the steps on a few LBs and their seed folders. The full copy keeps "
             "what a trial copied.", ""), ("", "")],
            lambda: [("1", "Everything", ""), ("2", "Trial: enter LB numbers", "")])
        if got == "1":
            self.cfg.lbs = []
        elif got == "2":
            text = self.ask("Trial", "LB numbers, with a space between them:")
            try:
                lbs = sorted({int(x.upper().removeprefix("LB-"))
                              for x in text.replace(",", " ").split()})
            except ValueError:
                self.tell("Trial", f"Not a list of numbers: {text}", "bad")
                return
            if not lbs:
                return
            self.cfg.lbs = lbs
        self.watch.ready = False
        self.watch.again.set()


def known_dest(out: Path) -> str:
    """The new drive of a copy that was already started."""
    try:
        conn = _read(out / "copy_state.db")
        hit = conn.execute("SELECT value FROM meta WHERE key='dest'").fetchone()
        conn.close()
        return hit[0] if hit else DEFAULT_DEST
    except sqlite3.Error:
        return DEFAULT_DEST


def desktop_bus() -> None:
    """Let a login over SSH reach the desktop's keyring, which holds the qBittorrent key."""
    home = f"/run/user/{os.getuid()}"
    if os.path.isdir(home):
        os.environ.setdefault("XDG_RUNTIME_DIR", home)
    if os.path.exists(f"{home}/bus"):
        os.environ.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={home}/bus")


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tmux", action="store_true", help=f'use the tmux session "{TMUX_SESSION}"')
    ap.add_argument("--status", action="store_true", help="print the status and end")
    ap.add_argument("--dest", help=f"new drive (default: that of the copy, else {DEFAULT_DEST})")
    ap.add_argument("--lb", type=int, action="append", help="start with a trial on this LB")
    ap.add_argument("--out", type=Path, default=m.OUT)
    ap.add_argument("--db", type=Path, default=m.DB)
    ap.add_argument("--qbt-db", type=Path, default=m.QBT_DB)
    ap.add_argument("--backups", type=Path, default=REPO / "data" / "backups")
    ap.add_argument("--logs", type=Path, default=jobs.JOBS)
    ap.add_argument("--source", action="append")
    args = ap.parse_args(argv)
    cfg = Config((args.dest or known_dest(args.out)).rstrip("/"), args.out, args.db, args.qbt_db,
                 args.backups, args.source or [], args.logs, args.lb or [])
    if args.status:
        sys.stdout.write(status_text(cfg))
        return 0
    if args.tmux and not os.environ.get("TMUX"):
        if not shutil.which("tmux"):
            sys.stderr.write("tmux is not installed\n")
            return 1
        rest = [a for a in (sys.argv[1:] if argv is None else argv) if a != "--tmux"]
        # -A opens the session that is already there, from whichever device.
        return subprocess.run(["tmux", "new-session", "-A", "-s", TMUX_SESSION, sys.executable,
                               str(Path(__file__).resolve()), *rest], check=False).returncode
    desktop_bus()
    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:         # the phone asked for a language this computer lacks
        locale.setlocale(locale.LC_ALL, "C.UTF-8")
    os.environ.setdefault("ESCDELAY", "200")      # arrow keys arrive in pieces over a slow link
    try:
        curses.wrapper(lambda scr: App(scr, cfg).home())
    except KeyboardInterrupt:
        pass
    except Exception:  # noqa: BLE001 - tmux would close the window on it
        traceback.print_exc()
        sys.stdout.write("\nThe menu failed; a running job goes on. Enter: close\n")
        sys.stdin.readline()
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
