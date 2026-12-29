#!/usr/bin/env python3
"""Drift-matcher scores for pairs LB calls the same but TapeMatch splits (TODO-388).

With ``drift_links.split_by_crowd`` a run's weakly held merges are scored too (BUG-424).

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


#: A run correlation from here on holds two recordings together by itself.
STRONG_CORR = 0.5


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


def weak_merges(conn: sqlite3.Connection, run_id: str, date: str, folders: Mapping[int, Path],
                bars: Mapping) -> list[tuple[int, int]]:
    """Pairs that decide whether a run's weakly held families are one tape (BUG-424).

    Within a family, recordings held together by a strong link (LB calls them the
    same, a correlation of 0.5 or more, or a drift score that clears the bars) form
    one group. Each two groups give one pair, the best correlated one that is on disk:
    its applause tells whether the groups are one tape or two tapers in one hall.

    Args:
        conn: observations.db connection with ``drift_scores``.
        run_id: The run just logged.
        date: Its concert date.
        folders: LB number -> audio folder.
        bars: The ``drift_links`` block of config.yaml.

    Returns:
        ``(lb_a, lb_b)`` pairs without a score yet, ``lb_a < lb_b``.
    """
    rows = conn.execute(
        "SELECT min(lb_a, lb_b), max(lb_a, lb_b), max(coalesce(corr, 0)), max(lb_says_same) "
        "FROM pairs WHERE run_id = ? AND tapematch_verdict = 'same_family' "
        "GROUP BY 1, 2", (run_id,)).fetchall()
    scores = {(a, b): (m or 0, s or 0) for a, b, m, s in conn.execute(
        "SELECT lb_a, lb_b, median, crowd_share FROM drift_scores WHERE concert_date = ?",
        (date,))}
    parent: dict[int, int] = {}

    def find(lb: int) -> int:
        parent.setdefault(lb, lb)
        while parent[lb] != lb:
            lb = parent[lb]
        return lb

    for a, b, corr, same in rows:
        median, share = scores.get((a, b), (0, 0))
        if same == 1 or corr >= STRONG_CORR or (
                median >= bars["min_median"] and share >= bars["min_crowd_share"]):
            parent[find(a)] = find(b)
    best: dict[frozenset[int], tuple[float, int, int]] = {}
    for a, b, corr, _same in rows:
        groups = frozenset((find(a), find(b)))
        if len(groups) == 2 and a in folders and b in folders:
            best[groups] = max(best.get(groups, (-1.0, 0, 0)), (corr, a, b))
    return sorted((a, b) for _c, a, b in best.values() if (a, b) not in scores)


def measure_run(conn: sqlite3.Connection, run_id: str, date: str, folders: Mapping[int, Path],
                gaps: bool = False, weak_bars: Mapping | None = None) -> int:
    """Score a finished run's open pairs that nobody scored yet.

    Those are the split pairs LB calls the same and, with ``weak_bars``, one pair for
    each weak spot in the run's families.

    Args:
        conn: Writable observations.db connection; the caller commits.
        run_id: The run just logged.
        date: Its concert date.
        folders: LB number -> audio folder.
        gaps: Also search lost stretches in the whole other recording, which finds
            discs or tracks in another order (config ``drift_links.search_gaps``).
        weak_bars: The ``drift_links`` config block when :func:`weak_merges` are to be
            scored too, None to leave them.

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
    paths = {lb: str(p) for lb, p in folders.items()}
    done = store(conn, run_date(date, todo, paths, gaps=gaps)) if todo else 0
    weak = [{"a": a, "b": b} for a, b in (
        weak_merges(conn, run_id, date, folders, weak_bars) if weak_bars else [])]
    # The run found these alike already, so there are no lost stretches to search for.
    return done + (store(conn, run_date(date, weak, paths, gaps=False)) if weak else 0)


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
