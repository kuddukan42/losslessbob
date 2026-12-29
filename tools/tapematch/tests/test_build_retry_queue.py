"""build_retry_queue lists dates whose run folder holds no result (TODO-389)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import build_retry_queue as brq  # noqa: E402


def test_skipped_and_new_dates_are_listed_and_analysed_ones_are_not(tmp_path, monkeypatch):
    lbs = {"1990-01-01": [1, 2], "1990-01-02": [3, 4, 5], "1990-01-03": [6, 7],
           "1990-01-04": [8, 9]}
    on_disk = {1, 2, 3, 4, 6, 7, 8}  # 5 and 9 have no folder
    (tmp_path / "20260101_000000_1990-01-02").mkdir()  # skipped run, no result
    s = brq.session
    monkeypatch.setattr(s, "RUNS_DIR", tmp_path)
    monkeypatch.setattr(s, "get_all_dates", lambda n: [(d, len(v), "", v) for d, v in lbs.items()])
    monkeypatch.setattr(s, "query_db", lambda d: ("", lbs[d]))
    monkeypatch.setattr(s, "resolve_from_collection", lambda ns: (
        {n: tmp_path for n in ns if n in on_disk}, [n for n in ns if n not in on_disk]))
    monkeypatch.setattr(s, "find_lb_folders", lambda ns, y: ({n: tmp_path for n in ns}, set()))

    assert brq.runnable({"1990-01-01"}) == [
        ("1990-01-02", 2, 1, True),   # crashed or skipped: listed again
        ("1990-01-03", 2, 0, False),  # never tried
    ]


def test_incomplete_lists_unseen_recordings_best_gain_first(tmp_path, monkeypatch):
    lbs = {"1990-01-01": [1, 2], "1990-01-02": [3, 4, 5, 6], "1990-01-03": [7, 8],
           "1990-01-04": [9, 10]}
    folder = {n: tmp_path / str(n) for n in range(1, 11)}
    folder[10] = folder[9]  # one folder holding two LB numbers
    s = brq.session
    monkeypatch.setattr(s, "get_all_dates", lambda n: [(d, len(v), "", v) for d, v in lbs.items()])
    monkeypatch.setattr(s, "query_db", lambda d: ("", lbs[d]))
    monkeypatch.setattr(s, "resolve_from_collection", lambda ns: ({n: folder[n] for n in ns}, []))
    monkeypatch.setattr(s, "find_lb_folders", lambda ns, y: ({n: folder[n] for n in ns}, set()))

    seen = {"1990-01-01": {1, 2}, "1990-01-02": {3, 4, 5}, "1990-01-03": {7}, "1990-01-04": {9}}
    assert brq.incomplete(seen) == [("1990-01-03", 2, [8]), ("1990-01-02", 4, [6])]


def test_latest_sources_uses_the_newest_run_that_has_sources():
    import sqlite3

    c = sqlite3.connect(":memory:")
    c.executescript("""
        CREATE TABLE runs (run_id TEXT, concert_date TEXT, run_at TEXT);
        CREATE TABLE sources (run_id TEXT, concert_date TEXT, lb_number INTEGER);
        INSERT INTO runs VALUES ('a','d','1'), ('b','d','2'), ('c','d','3');
        INSERT INTO sources VALUES ('a','d',1), ('b','d',1), ('b','d',2);""")
    assert brq.latest_sources(c) == {"d": {1, 2}}
