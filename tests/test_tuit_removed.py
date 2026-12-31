"""Tests for TUIT removals: removed_at, tuit_sync --check-removed and tuit_export.

HTTP is mocked and the database is a temp file; nothing contacts TUIT.
"""
import argparse
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import tuit_scraper  # noqa: E402
from tools import tuit_export, tuit_sync  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    """backend.db with every default-path call bound to a throwaway database."""
    import backend.db as database
    import backend.db.tuit as tuit
    path = str(tmp_path / "t.db")
    database.init_db(path)
    real = database.get_connection
    for mod in (database, tuit):
        monkeypatch.setattr(mod, "get_connection", lambda p=None: real(p or path))
    return database


def _args(tmp_path, **kw):
    base = {"removed_state": str(tmp_path / "s.json"), "every_days": 0, "max_details": 10,
            "delay": 0.0, "dry_run": False}
    return argparse.Namespace(**{**base, **kw})


def _site(monkeypatch, pages, exists, total=None):
    """pages: rec_ids per page; exists: {rec_id: True/False/None}."""
    asked = []

    def browse(_s, page=1, delay=0.0, **_kw):
        rows = [SimpleNamespace(rec_id=i) for i in pages[page - 1]]
        n = total or sum(map(len, pages))
        return rows, n, f"Page {page} of {len(pages)}"

    monkeypatch.setattr(tuit_scraper, "fetch_browse_page", browse)
    monkeypatch.setattr(tuit_scraper, "recording_exists",
                        lambda _s, i, delay=0: asked.append(i) or exists.get(i))
    monkeypatch.setattr(tuit_sync, "_sync_one", lambda *_a: "stored")
    monkeypatch.setattr(tuit_export, "export", lambda *_a: {})
    return asked


def _removed(db):
    with db.get_connection() as c:
        return {r[0] for r in c.execute(
            "SELECT rec_id FROM tuit_recordings WHERE removed_at IS NOT NULL")}


def test_only_confirmed_recordings_are_marked(db, tmp_path, monkeypatch):
    for i in (1, 2, 3, 4):
        db.upsert_tuit_recording({"rec_id": i, "lb_number": i})
    asked = _site(monkeypatch, [[1], [2]], {1: True, 3: False, 4: True})
    assert tuit_sync._check_removed(None, _args(tmp_path)) == 0
    assert asked == [1, 3, 4]  # 1 is the control
    assert _removed(db) == {3}
    assert db.tuit_has_recording(3) is None and db.tuit_has_recording(4)
    assert "last_complete_at" in tuit_sync.load_crawl_state(tmp_path / "s.json")


def test_unclear_answer_marks_nothing_and_stays_due(db, tmp_path, monkeypatch):
    for i in (1, 2):
        db.upsert_tuit_recording({"rec_id": i, "lb_number": i})
    _site(monkeypatch, [[1]], {1: True, 2: None})
    assert tuit_sync._check_removed(None, _args(tmp_path)) == 1
    assert _removed(db) == set()
    assert tuit_sync._check_is_due(_args(tmp_path, every_days=7))


@pytest.mark.parametrize("control,total", [(False, None), (True, 100)])
def test_site_trouble_abandons_the_check(db, tmp_path, monkeypatch, control, total):
    for i in (1, 2):
        db.upsert_tuit_recording({"rec_id": i, "lb_number": i})
    _site(monkeypatch, [[1]], {1: control, 2: False}, total)
    assert tuit_sync._check_removed(None, _args(tmp_path)) == 1
    assert _removed(db) == set()


def test_returning_recording_is_unmarked_and_date_is_kept(db):
    db.upsert_tuit_recording({"rec_id": 5, "lb_number": 5})
    assert db.mark_tuit_removed([5]) == 1
    assert db.mark_tuit_removed([5]) == 0
    assert db.mark_tuit_seen([5]) == 1
    assert _removed(db) == set()


def test_every_days(tmp_path):
    old = datetime.now(UTC) - timedelta(days=3)
    tuit_sync.save_crawl_state(tmp_path / "s.json", {"last_complete_at": old.isoformat()})
    assert not tuit_sync._check_is_due(_args(tmp_path, every_days=6.5))
    assert tuit_sync._check_is_due(_args(tmp_path, every_days=2))


def test_page_past_the_last_one_is_empty(monkeypatch):
    html = ('<a>Page 70 of 70</a><div class="bx-row">'
            '<a class="bx-link" href="/recordings/9">x</a></div>')
    monkeypatch.setattr(tuit_scraper, "_get", lambda *_a: SimpleNamespace(text=html))
    assert len(tuit_scraper.fetch_browse_page(None, page=70)[0]) == 1
    assert tuit_scraper.fetch_browse_page(None, page=71)[0] == []


@pytest.mark.parametrize("status,url,want", [
    (404, "/recordings/9", False), (200, "/recordings/9", True),
    (200, "/login", None), (503, "/recordings/9", None)])
def test_recording_exists(status, url, want):
    got = SimpleNamespace(status_code=status, url=tuit_scraper.BASE_URL + url)
    session = SimpleNamespace(get=lambda *_a, **_k: got)
    assert tuit_scraper.recording_exists(session, 9, delay=0) is want


def test_export_lists(db):
    with db.get_connection() as c:
        for lb, status, date, rating in ((1, "public", "2/15/98", "A"),
                                         (2, "public", "2/15/98", "A"),
                                         (3, "public", "3/23/92", "C"),
                                         (4, "private", "3/23/92", "A"),
                                         (5, "public", "8/4/96", "B")):
            c.execute("INSERT INTO lb_master (lb_number, lb_status) VALUES (?,?)", (lb, status))
            c.execute("INSERT INTO entries (lb_number, date_str, rating) VALUES (?,?,?)",
                      (lb, date, rating))
            c.execute("INSERT INTO my_collection (lb_number, folder_name, disk_path) VALUES (?,?,?)",
                      (lb, str(lb), f"/x/{lb}"))
        c.commit()
    db.upsert_tuit_recording({"rec_id": 10, "lb_number": 1, "date_str": "1998-02-15",
                              "info_hash": "AB"})
    db.upsert_tuit_recording({"rec_id": 11, "lb_number": 3, "date_str": "1992-03-23"})
    db.mark_tuit_removed([11])
    with db.get_connection() as c:
        got = tuit_export.build(c, {"ab": "yes"}, Counter({5: 2}))
    assert [(r["rec_id"], r["seeding"]) for r in got["on_tuit"]] == [(10, "yes")]
    assert [r["rec_id"] for r in got["removed"]] == [11]
    # shows with nothing on TUIT first (by rating), then other tapes of covered shows
    assert [g["lb_number"] for g in got["gaps"]] == [5, 3, 2]
    assert got["gaps"][0]["problem_tracks"] == 2 and got["gaps"][1]["removed_rec"] == "11"
