#!/usr/bin/env python3
"""List the dates TapeMatch can run now but has no result for.

A date whose run crashed, or was skipped because folders were not on disk, still
leaves a run folder, and ``--year``/``--crawl``/``--next`` treat that folder as
done (otherwise ``--next`` would retry a crashing date for ever). Such dates are
never picked up again. This writes them to a queue file for
``tapematch_session.py --batch``, using the session's own rules for dates,
private folders and folders without audio. Nothing is decoded or run.

Usage:
    .venv/bin/python3 tools/tapematch/build_retry_queue.py [--out FILE] [--dry-run]
"""
from __future__ import annotations

import argparse
import contextlib
import io
import logging
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tapematch_session as session  # noqa: E402  (needs the sys.path line above)

QUEUE_PATH = Path(__file__).resolve().parent / "retry_queue.txt"
log = logging.getLogger("retry_queue")


def analysed_dates(conn: sqlite3.Connection) -> set[str]:
    """Return the dates with at least one stored recording."""
    return {r[0] for r in conn.execute("SELECT DISTINCT concert_date FROM sources")}


def runnable(done: set[str]) -> list[tuple[str, int, int, bool]]:
    """Return (date, folders found, folders missing, has a run folder), by date.

    Only dates with two or more usable folders are returned. The collection
    table decides where a folder is; the drives are not searched.
    """
    tried = {d.name.split("_", 2)[2] for d in session.RUNS_DIR.iterdir()
             if d.is_dir() and d.name.count("_") >= 2}
    out: list[tuple[str, int, int, bool]] = []
    for date in sorted({r[0] for r in session.get_all_dates(2)} - done):
        _, lbs = session.query_db(date)
        with contextlib.redirect_stdout(io.StringIO()):
            in_place, missing = session.resolve_from_collection(lbs)
            found = session.find_lb_folders(sorted(in_place), date[:4])[0] if in_place else {}
        if len(found) >= 2:
            out.append((date, len(found), len(missing), date in tried))
    return out


def main() -> int:
    """Write the queue file and log the totals."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=QUEUE_PATH)
    ap.add_argument("--dry-run", action="store_true", help="log the dates, write nothing")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    conn = sqlite3.connect(f"file:{session.OBS_DB_PATH}?mode=ro", uri=True)
    rows = runnable(analysed_dates(conn))
    conn.close()
    lines = [f"{d}  # {n} recordings" + (f", {m} not on disk" if m else "")
             + ("" if t else ", never tried") for d, n, m, t in rows]
    if args.dry_run:
        log.info("\n".join(lines))
    else:
        args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        log.info("wrote %s", args.out)
    log.info("%d dates, %d recordings; %d never tried; %d with a folder missing",
             len(rows), sum(r[1] for r in rows), sum(not r[3] for r in rows),
             sum(r[2] > 0 for r in rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
