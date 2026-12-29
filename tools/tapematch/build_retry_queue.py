#!/usr/bin/env python3
"""List the dates TapeMatch can run now but has no result for.

A date whose run crashed, or was skipped because folders were not on disk, still
leaves a run folder, and ``--year``/``--crawl``/``--next`` treat that folder as
done (otherwise ``--next`` would retry a crashing date for ever). Such dates are
never picked up again. This writes them to a queue file for
``tapematch_session.py --batch``, using the session's own rules for dates,
private folders and folders without audio. Nothing is decoded or run.

``--incomplete`` lists the other half instead: dates with a result whose latest
run did not see every recording we hold, mostly folders that were in a private
folder then and are public now (TODO-334). Dates that gain the most recordings
per recording decoded come first.

Usage:
    .venv/bin/python3 tools/tapematch/build_retry_queue.py [--incomplete]
                      [--out FILE] [--dry-run]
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
INCOMPLETE_PATH = Path(__file__).resolve().parent / "incomplete_queue.txt"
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


def latest_sources(conn: sqlite3.Connection) -> dict[str, set[int]]:
    """Return the LB numbers the latest run of each analysed date saw."""
    out: dict[str, set[int]] = {}
    for date, lb in conn.execute(
            "SELECT s.concert_date, s.lb_number FROM sources s JOIN ("
            "  SELECT concert_date, run_id, MAX(run_at) FROM runs"
            "  WHERE run_id IN (SELECT run_id FROM sources) GROUP BY concert_date"
            ") r ON r.run_id = s.run_id"):
        out.setdefault(date, set()).add(lb)
    return out


def incomplete(seen: dict[str, set[int]]) -> list[tuple[str, int, list[int]]]:
    """Return (date, usable folders, unseen LB numbers), best gain first.

    A folder that holds two LB numbers counts as seen when either was.
    """
    out: list[tuple[str, int, list[int]]] = []
    for date in {r[0] for r in session.get_all_dates(2)} & seen.keys():
        _, lbs = session.query_db(date)
        # The catalogue alone rules out most dates; only the rest touch the drive.
        if set(lbs) <= seen[date]:
            continue
        with contextlib.redirect_stdout(io.StringIO()):
            in_place, _ = session.resolve_from_collection(lbs)
            found = session.find_lb_folders(sorted(in_place), date[:4])[0] if in_place else {}
        done = {p for lb, p in found.items() if lb in seen[date]}
        unseen = sorted(lb for lb, p in found.items() if lb not in seen[date] and p not in done)
        if unseen and len(found) >= 2:
            out.append((date, len(found), unseen))
    return sorted(out, key=lambda r: (-len(r[2]) / r[1], r[0]))


def main() -> int:
    """Write the queue file and log the totals."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--incomplete", action="store_true",
                    help="dates whose latest run missed recordings we hold")
    ap.add_argument("--out", type=Path, help="queue file to write")
    ap.add_argument("--dry-run", action="store_true", help="log the dates, write nothing")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    conn = sqlite3.connect(f"file:{session.OBS_DB_PATH}?mode=ro", uri=True)
    if args.incomplete:
        gaps = incomplete(latest_sources(conn))
        lines = [f"{d}  # {n} recordings, unseen: " + " ".join(f"LB-{x}" for x in new)
                 for d, n, new in gaps]
        total = (f"{len(gaps)} dates, {sum(len(g[2]) for g in gaps)} unseen recordings, "
                 f"{sum(g[1] for g in gaps)} to decode")
    else:
        rows = runnable(analysed_dates(conn))
        lines = [f"{d}  # {n} recordings" + (f", {m} not on disk" if m else "")
                 + ("" if t else ", never tried") for d, n, m, t in rows]
        total = (f"{len(rows)} dates, {sum(r[1] for r in rows)} recordings; "
                 f"{sum(not r[3] for r in rows)} never tried; "
                 f"{sum(r[2] > 0 for r in rows)} with a folder missing")
    conn.close()
    if args.dry_run:
        log.info("\n".join(lines))
    else:
        out = args.out or (INCOMPLETE_PATH if args.incomplete else QUEUE_PATH)
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        log.info("wrote %s", out)
    log.info(total)
    return 0


if __name__ == "__main__":
    sys.exit(main())
