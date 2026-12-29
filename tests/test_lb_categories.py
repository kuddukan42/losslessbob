"""LB's text decides what an entry holds; the date only fills gaps (tj, 2026-12-29)."""
from __future__ import annotations

import pytest

from backend import db
from backend.db.lb_categories import _READ, LB_CATEGORIES
from backend.db.library import _KEYWORD_RULES, _PERF_CATEGORY_MAP
from tests.test_performances_uncirculated import _make_db

SHOW = "7/3/78"          # listed on bobdylan.com below
UNREAD = 900001          # no such entry in the reviewed list


def _classify(rows):
    """Seed entries as (lb, date, location, description); return {lb: category} both ways."""
    db_path, _tmp = _make_db()
    conn = db.get_connection(db_path)
    try:
        conn.execute("INSERT INTO bobdylan_shows (date_str, bobdylan_url) VALUES "
                     "('1978-07-03', 'u')")
        conn.executemany(
            "INSERT INTO entries (lb_number, date_str, location, description) VALUES (?,?,?,?)",
            rows)
        conn.commit()
        one = {r[0]: db.classify_one_entry(r[1], r[3], r[2], conn, lb_number=r[0]) for r in rows}
        db.classify_entry_categories(db_path)
        bulk = dict(conn.execute("SELECT lb_number, lb_category FROM entries").fetchall())
    finally:
        db.close_connection(db_path)
    assert one == bulk
    return bulk


@pytest.mark.parametrize(("date", "location", "description", "category"), [
    (SHOW, "Paris", "taper: LTA, very good sound", "concert"),
    (SHOW, "Paris, Soundcheck", "taper: LTA", "soundcheck"),
    (SHOW, "Paris", "Soundcheck, This is my tape of it", "soundcheck"),
    (SHOW, "Paris", "press conference, complete raw tape", "interview"),
    # filler, gear and track lists do not decide
    (SHOW, "Paris", "soundboard (contains outtakes as filler)", "concert"),
    (SHOW, "Paris", "Unwanted Man Records\n\n1 old interview + Drifter's Escape", "concert"),
    (SHOW, "Paris", "excellent sound, complete show, with the soundcheck as filler", "concert"),
    (SHOW, "Paris", "ebr, Sonic Studios DSM-6 > Sony D8", "concert"),
    ("xx/xx/65", "various", "BOOTLEG: odds and ends", "compilation"),
    ("xx/xx/65", "Highway 61 Outtakes", "", "studio"),
    ("10/17/26", "Oslo, Norway", "Taper: Bach", "concert"),    # newer than our show list
    ("10/17/75", "Somewhere", "no information", "unknown"),
    ("", "", "", "unknown"),
])
def test_text_first_then_date(date, location, description, category):
    assert _classify([(UNREAD, date, location, description)]) == {UNREAD: category}


def test_an_entry_read_by_hand_keeps_its_category():
    """LB-8239 is the 1965 press conference on the date of a show."""
    assert _classify([(8239, SHOW, "San Francisco", "JTT")]) == {8239: "interview"}


def test_reviewed_list_is_consistent():
    numbers = [lb for lbs in _READ.values() for lb in lbs.split()]
    assert len(numbers) == len(LB_CATEGORIES)                   # nobody is listed twice
    known = {*_PERF_CATEGORY_MAP.values(), *(c for c, _ in _KEYWORD_RULES), "other"}
    assert set(_READ) <= known
