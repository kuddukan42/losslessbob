#!/usr/bin/env python3
"""Seed retired WTRF torrents again when our files now complete them.

Goes through the ``queued`` and ``review`` rows of ``wtrf_reposts`` and hands the
old torrent back to qBittorrent when every byte is at hand; the row then becomes
``reseeded`` and needs no repost. Collection folders are only read and hardlinked.
A row that comes up short stays where it was. Safe to stop and start again.

Dry run by default. With --apply the database is backed up first.

Usage:
    .venv/bin/python3 tools/wtrf_reseed.py IDS.txt            # list, change nothing
    .venv/bin/python3 tools/wtrf_reseed.py IDS.txt --apply    # one wtrf_reposts id a line
"""
from __future__ import annotations

import argparse
import logging
import sqlite3
import sys
import time
from pathlib import Path

_project_root = Path(__file__).resolve().parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from backend import wtrf_repost as wr  # noqa: E402
from backend.db_queue import init_write_queue  # noqa: E402
from backend.overlay_rehome import load_protected  # noqa: E402
from backend.paths import DB_PATH  # noqa: E402

LOG = _project_root / "data" / "logs" / "wtrf_reseed.log"


def backup() -> Path:
    """Copy the database into data/backups and check the copy."""
    name = f"losslessbob_preReseed_{time.strftime('%Y%m%d_%H%M%S')}.db"
    dest = _project_root / "data" / "backups" / name
    with sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True) as src, sqlite3.connect(dest) as dst:
        src.backup(dst)
        if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError(f"backup is damaged: {dest}")
    return dest


def main() -> int:
    """Entry point. Returns a process exit code."""
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("ids", type=Path, help="File with one wtrf_reposts id a line.")
    p.add_argument("--apply", action="store_true", help="Seed. Without it nothing changes.")
    p.add_argument("--limit", type=int, default=0, help="Stop after N torrents.")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.FileHandler(LOG), logging.StreamHandler()])
    log = logging.getLogger("wtrf_reseed")

    ids = {int(x) for x in args.ids.read_text().split()}
    rows = [r for st in ("queued", "review") for r in wr.repost_rows(st) if r["id"] in ids]
    rows = rows[:args.limit] if args.limit else rows
    log.info("%d of %d listed torrents are still waiting", len(rows), len(ids))
    if not args.apply:
        for r in rows:
            log.info("would seed LB-%05d %s", r["lb_number"], r["old_name"])
        log.info("Dry run - nothing changed. Add --apply to seed.")
        return 0

    log.info("backup: %s", backup())
    init_write_queue(str(DB_PATH))
    protected, done, failures = load_protected(), 0, 0
    for n, r in enumerate(rows, 1):
        try:
            res = wr.reseed(r, wr.qbt_torrents(), protected)
        except Exception as exc:  # noqa: BLE001 - one bad torrent must not end the run
            log.exception("LB-%05d", r["lb_number"])
            res = {"ok": False, "reason": repr(exc), "broken": True}
        done += res["ok"]
        # Refused for its content is an answer; an exception or a qBittorrent error is not.
        broken = res.get("broken") or (not res["ok"] and res["folder"])
        failures = failures + 1 if broken else 0
        log.info("[%d/%d] LB-%05d %s: %s", n, len(rows), r["lb_number"],
                 "SEEDING" if res["ok"] else "skipped", res["reason"])
        if failures >= 5:
            log.error("5 errors in a row, stopping")
            return 1
    log.info("%d of %d seeding again", done, len(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
