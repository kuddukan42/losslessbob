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


def test_weak_merges_give_one_pair_for_each_two_groups(monkeypatch):
    """1-2 is held by LB, 3-4 by correlation; only the best pair between them is open."""
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE pairs (run_id, concert_date, lb_a, lb_b, corr, lb_says_same, "
                 "tapematch_verdict)")
    conn.executemany("INSERT INTO pairs VALUES ('r', '1991-01-01', ?, ?, ?, ?, ?)", [
        (1, 2, 0.1, 1, "same_family"), (4, 3, 0.7, None, "same_family"),
        (1, 3, 0.2, None, "same_family"), (2, 3, 0.3, None, "same_family"),
        (1, 4, 0.1, None, "same_family"), (2, 4, None, None, "same_family"),
        (5, 6, 0.3, None, "same_family"),       # 6 has no folder
        (7, 8, 0.3, None, "same_family"),       # held by its drift score
        (1, 7, 0.1, None, "different_family"),
    ])
    bars = {"min_median": 0.45, "min_crowd_share": 0.8}
    drift_links.store(conn, [
        {"date": "1991-01-01", "a": 7, "b": 8, "median": 0.6, "share": 0.9}])
    folders = {n: Path(f"/x/{n}") for n in (1, 2, 3, 4, 5, 7, 8)}
    assert drift_links.weak_merges(conn, "r", "1991-01-01", folders, bars) == [(2, 3)]

    monkeypatch.setattr(drift_eval, "run_date", lambda date, pairs, paths, gaps=False: [
        {**p, "date": date, "median": 0.6, "share": 0.3} for p in pairs])
    assert drift_links.measure_run(conn, "r", "1991-01-01", folders) == 0
    assert drift_links.measure_run(conn, "r", "1991-01-01", folders, weak_bars=bars) == 1
    # Scored once, it is not measured again, whatever it showed.
    assert drift_links.measure_run(conn, "r", "1991-01-01", folders, weak_bars=bars) == 0
