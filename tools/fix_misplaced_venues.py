#!/usr/bin/env python3
"""Move venue pins that sit in a same-named city somewhere else (BUG-404).

Offline: uses only coordinates already in the database. Fixes venue_geocoded rows and
the location_geocoded rows (the Map) that inherited one of those pins. Manual pins are
never touched. Dry run by default; --apply backs the database up to data/backups first.
"""
from __future__ import annotations

import argparse
import csv
import logging
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import paths  # noqa: E402
from backend.venue_gazetteer import misplaced_rows  # noqa: E402

logger = logging.getLogger("fix_misplaced_venues")


def inherited(conn: sqlite3.Connection, fixes: list[dict]) -> list[tuple[str, dict]]:
    """Find the map locations that took over one of the misplaced pins.

    Args:
        conn: Connection with ``row_factory = sqlite3.Row``.
        fixes: Result of :func:`backend.venue_gazetteer.misplaced_rows`.

    Returns:
        ``(location_text, fix)`` pairs.
    """
    by_pin = {(f["row"]["venue_norm"], f["row"]["city_norm"].partition("|")[0],
               f["row"]["lat"], f["row"]["lon"]): f for f in fixes}
    out = []
    for r in conn.execute("SELECT * FROM location_geocoded WHERE manual_override = 0"
                          " AND note LIKE 'venue_geocoded: %'"):
        venue, _, rest = r["note"].removeprefix("venue_geocoded: ").partition(" | ")
        city = rest.rpartition(" (")[0].partition("|")[0]
        fix = by_pin.get((venue, city, r["lat"], r["lon"]))
        if fix:
            out.append((r["location_text"], fix))
    return out


def main() -> int:
    """Command line entry point."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    db_path = paths.DATA_DIR / "losslessbob.db"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    conn = sqlite3.connect(db_path if args.apply else f"file:{db_path}?mode=ro",
                           uri=not args.apply, timeout=60)
    conn.row_factory = sqlite3.Row
    found = misplaced_rows(conn)
    fixes = [f for f in found if f["lat"] is not None]
    locations = inherited(conn, fixes)
    report = paths.DATA_DIR / "logs" / f"fix_misplaced_venues_{stamp}.csv"
    with report.open("w", newline="", encoding="utf-8") as fh:
        out = csv.writer(fh)
        out.writerow(["table", "name", "city", "old_lat", "old_lon", "new_lat", "new_lon", "km"])
        for name, f in [(None, f) for f in found] + locations:
            r = f["row"]
            out.writerow(["location_geocoded" if name else "venue_geocoded", name or r["venue"],
                          ", ".join(filter(None, (r["city"], r["region"], r["country"]))),
                          r["lat"], r["lon"], f["lat"], f["lon"], round(f["km"])])
    logger.info("misplaced venues: %d (%d without a sure place, left alone), map locations: %d",
                len(found), len(found) - len(fixes), len(locations))
    logger.info("report: %s", report)
    if not args.apply:
        logger.info("dry run: nothing written (use --apply)")
        return 0
    backup = paths.DATA_DIR / "backups" / f"losslessbob_preVenueFix_{stamp}.db"
    with sqlite3.connect(backup) as dst:
        conn.backup(dst)
        if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            logger.error("backup failed its check; nothing written")
            return 1
    with conn:
        for f in fixes:
            r = f["row"]
            conn.execute(
                "UPDATE venue_geocoded SET lat=?, lon=?, source=?, confidence=?,"
                " note='BUG-404: moved to the right city', geocoded_at=CURRENT_TIMESTAMP"
                " WHERE venue_norm=? AND city_norm=? AND manual_override=0",
                (f["lat"], f["lon"], f["source"], f["confidence"], r["venue_norm"],
                 r["city_norm"]))
        for name, f in locations:
            city = f["confidence"] == "city"
            conn.execute(
                "UPDATE location_geocoded SET lat=?, lon=?, source=?, confidence=?, note=?,"
                " geocoded_at=CURRENT_TIMESTAMP WHERE location_text=? AND manual_override=0",
                (f["lat"], f["lon"], "gazetteer_city" if city else "gazetteer_venue",
                 "medium" if city else f["confidence"],
                 f"venue_geocoded: {f['row']['venue_norm']} | {f['row']['city_norm']}"
                 f" ({f['source']})", name))
    logger.info("backup: %s\nupdated: %d venues, %d map locations", backup, len(fixes),
                len(locations))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
