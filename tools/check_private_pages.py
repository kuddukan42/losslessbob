#!/usr/bin/env python3
"""Ask LB's site which private (or page-less) LBs now have a public page (TODO-378).

Read-only: nothing is stored in the app DB. A re-scrape is only needed for the LBs
this finds. Results go to a CSV that a later run continues from.

Usage:
  .venv/bin/python3 tools/check_private_pages.py [--again] [--delay 1.5] [--out FILE]
"""
from __future__ import annotations

import argparse
import csv
import sqlite3
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from backend.scraper import probe_detail_page  # noqa: E402

DB = REPO / "data" / "losslessbob.db"
OUT = REPO / "data" / "exports" / "lb_migrate" / "private_pages.csv"
GIVE_UP = 10        # failed requests in a row: the site is down


def wanted(db: Path) -> list[tuple[int, str]]:
    """LBs in the collection that have no public page as far as the DB knows."""
    conn = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return conn.execute(
            "SELECT DISTINCT lb_number, lb_status FROM lb_master JOIN my_collection"
            " USING (lb_number) WHERE lb_status IN ('private', 'missing')"
            " ORDER BY lb_number").fetchall()
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point; returns 1 when some LBs could not be checked."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, default=DB)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--delay", type=float, default=1.5, help="seconds between requests")
    ap.add_argument("--again", action="store_true", help="forget earlier answers")
    args = ap.parse_args(argv)
    say = sys.stdout.write
    known: dict[int, list[str]] = {}
    if args.out.exists() and not args.again:
        with args.out.open(newline="", encoding="utf-8") as fh:
            known = {int(r[0]): r for r in list(csv.reader(fh))[1:] if r[2] != "unknown"}
    todo = wanted(args.db)
    rows, failed = [known[lb] for lb, _ in todo if lb in known], 0
    left = [(lb, s) for lb, s in todo if lb not in known]
    say(f"{len(todo):,} LBs, {len(rows):,} answered before, {len(left):,} to ask\n")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as fh:
        out = csv.writer(fh)
        out.writerows([("lb", "status_in_db", "page", "url", "checked_at"), *rows])
        for i, (lb, status) in enumerate(left, 1):
            hit = probe_detail_page(lb)
            page = {True: "yes", False: "no", None: "unknown"}[hit["exists"]]
            failed = failed + 1 if page == "unknown" else 0
            row = [str(lb), status, page, hit["url"], time.strftime("%Y-%m-%d %H:%M:%S")]
            out.writerow(row)
            fh.flush()
            rows.append(row)
            if page != "no":
                say(f"LB-{lb} ({status}): {'HAS A PAGE' if page == 'yes' else 'no answer'}\n")
            if i % 50 == 0:
                say(f"{i:,} of {len(left):,}\n")
            sys.stdout.flush()
            if failed >= GIVE_UP:
                say("STOPPED: the site does not answer; run again later\n")
                return 1
            time.sleep(args.delay)
    n = {k: sum(r[2] == k for r in rows) for k in ("yes", "no", "unknown")}
    say(f"DONE: {n['yes']} have a page, {n['no']} do not, {n['unknown']} gave no answer\n"
        f"{args.out}\n")
    return int(bool(n["unknown"]))


if __name__ == "__main__":
    raise SystemExit(main())
