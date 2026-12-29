#!/usr/bin/env python3
"""Drift-matcher scores for pairs LB calls the same but TapeMatch splits (TODO-388).

Scores live in ``drift_scores`` in observations.db, per LB pair and not per run, so
they survive a re-run. ``backend.tapematch_sync`` joins the families of a pair that
clears the ``drift_links`` bars in config.yaml; run verdicts are never rewritten.

Usage:
  .venv/bin/python3 tools/tapematch/drift_links.py --import F [F ...]   # drift_eval.py output
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections.abc import Iterable, Mapping
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1])]

DDL = """CREATE TABLE IF NOT EXISTS drift_scores (
    concert_date TEXT NOT NULL,
    lb_a         INTEGER NOT NULL,   -- always lb_a < lb_b
    lb_b         INTEGER NOT NULL,
    median       REAL,               -- median correlation of the music over the show
    crowd_share  REAL,               -- applause correlation / music correlation; NULL = not measured
    lock_ratio   REAL,
    measured_at  TEXT NOT NULL,
    PRIMARY KEY (concert_date, lb_a, lb_b)
)"""


def store(conn: sqlite3.Connection, rows: Iterable[Mapping]) -> int:
    """Insert or replace drift_eval rows; rows without a score are skipped.

    Args:
        conn: Writable observations.db connection; the caller commits.
        rows: Dicts with date, a, b, median, ratio and optionally share.

    Returns:
        Number of rows stored.
    """
    conn.execute(DDL)
    now = datetime.now().isoformat(timespec="seconds")
    data = [(r["date"], min(r["a"], r["b"]), max(r["a"], r["b"]), r["median"], r.get("share"),
             r.get("ratio"), now) for r in rows if r.get("median") is not None]
    conn.executemany(
        "INSERT OR REPLACE INTO drift_scores VALUES (?, ?, ?, ?, ?, ?, ?)", data)
    return len(data)


def measure_run(conn: sqlite3.Connection, run_id: str, date: str,
                folders: Mapping[int, Path], gaps: bool = False) -> int:
    """Score a finished run's split pairs that LB calls the same and nobody scored yet.

    Args:
        conn: Writable observations.db connection; the caller commits.
        run_id: The run just logged.
        date: Its concert date.
        folders: LB number -> audio folder.
        gaps: Also search lost stretches in the whole other recording, which finds
            discs or tracks in another order (config ``drift_links.search_gaps``).

    Returns:
        Number of pairs scored.
    """
    from drift_eval import run_date

    conn.execute(DDL)
    todo = [{"a": a, "b": b} for a, b in conn.execute(
        "SELECT DISTINCT min(p.lb_a, p.lb_b), max(p.lb_a, p.lb_b) FROM pairs p "
        "WHERE p.run_id = ? AND p.lb_says_same = 1 AND p.tapematch_verdict = 'different_family' "
        "AND NOT EXISTS (SELECT 1 FROM drift_scores s WHERE s.concert_date = p.concert_date "
        "AND s.lb_a = min(p.lb_a, p.lb_b) AND s.lb_b = max(p.lb_a, p.lb_b))", (run_id,))
        if a in folders and b in folders]
    if not todo:
        return 0
    return store(conn, run_date(date, todo, {lb: str(p) for lb, p in folders.items()},
                                gaps=gaps))


def main() -> int:
    """Import scores already measured by drift_eval.py; later files win."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--import", dest="files", type=Path, nargs="+", required=True)
    ap.add_argument("--db", type=Path, default=HERE / "observations.db")
    args = ap.parse_args()
    conn = sqlite3.connect(args.db, timeout=30)
    with conn:
        for path in args.files:
            n = store(conn, (json.loads(line) for line in path.open()))
            sys.stdout.write(f"{path.name}: {n} pairs\n")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
