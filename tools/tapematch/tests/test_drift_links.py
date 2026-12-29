"""drift_links: scores are stored per pair, and only the open pairs are measured (TODO-388)."""
import sqlite3
from pathlib import Path

import drift_eval
import drift_links


def test_measure_run_scores_only_open_pairs_lb_calls_the_same(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE pairs (run_id, concert_date, lb_a, lb_b, lb_says_same, "
                 "tapematch_verdict)")
    conn.executemany("INSERT INTO pairs VALUES ('r', '1991-01-01', ?, ?, ?, ?)", [
        (2, 1, 1, "different_family"),      # open
        (1, 3, 1, "different_family"),      # scored before
        (1, 4, 1, "same_family"), (2, 3, 0, "different_family"),
        (1, 9, 1, "different_family"),      # no folder
    ])
    drift_links.store(conn, [{"date": "1991-01-01", "a": 3, "b": 1, "median": 0.2}])
    seen = []

    def fake(date, pairs, paths, gaps=False):
        seen.extend((p["a"], p["b"]) for p in pairs)
        return [{**p, "date": date, "median": 0.6, "share": 0.9, "ratio": 1.0} for p in pairs]

    monkeypatch.setattr(drift_eval, "run_date", fake)
    folders = {n: Path(f"/x/{n}") for n in (1, 2, 3, 4)}
    assert drift_links.measure_run(conn, "r", "1991-01-01", folders) == 1
    assert seen == [(1, 2)]
    assert drift_links.measure_run(conn, "r", "1991-01-01", folders) == 0
    assert conn.execute("SELECT lb_a, lb_b, median, crowd_share FROM drift_scores "
                        "ORDER BY lb_b").fetchall() == [(1, 2, 0.6, 0.9), (1, 3, 0.2, None)]
