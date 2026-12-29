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
