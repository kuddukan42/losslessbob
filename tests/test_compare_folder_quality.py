"""Tests for tools/compare_folder_quality.py (no audio decoding)."""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import compare_folder_quality as cfq


@pytest.mark.parametrize("text, expected", [
    ("1997-04-11 Lisle, IL", ["1997-04-11"]),
    ("bd19970411.sbd", ["1997-04-11"]),
    ("Dylan 4-25-97 Boston", ["1997-04-25"]),
    ("bd97-04-25.flac16", ["1997-04-25"]),
    ("dylan970425", ["1997-04-25"]),
    ("Dallas 25-07-06", ["2006-07-25", "2025-07-06"]),
    ("4-5-97", ["1997-04-05", "1997-05-04"]),
    ("Melbourne April 1, 1992", ["1992-04-01"]),
    ("1st Apr 92 Melbourne", ["1992-04-01"]),
    ("1992 april 01", ["1992-04-01"]),
    ("2001-xx-xx comp", []),
    ("Boston 1997 (LB-12915)", []),
    ("1997-13-45", []),
])
def test_parse_dates(text: str, expected: list[str]) -> None:
    assert cfq.parse_dates(text) == expected


def _touch(root: Path, *names: str) -> None:
    for n in names:
        p = root / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.touch()


def test_find_recordings_folds_discs(tmp_path: Path) -> None:
    _touch(tmp_path, "1997-04-11 Lisle/CD1/01.flac", "1997-04-11 Lisle/CD2/01.flac",
           "1997/1997-04-12 Lisle/01.shn", "1997-04-13/bonus/01.flac",
           "1997-04-13/01.flac", "Mystery/disc 1/01.flac", "art/cover.jpg",
           "2009/2009-03-23 A/2009-03-23 A Disc 1/1.flac",
           "2009/2009-03-23 A/2009-03-23 A Disc 2/1.flac",
           "2009/2009-03-25 B CD1/1.flac", "2009/2009-03-25 B CD2/1.flac",
           "2009/loose.flac", "1997-04-13/info/notes.txt")
    got = {str(p.relative_to(tmp_path)): len(f)
           for p, f in cfq.find_recordings(tmp_path).items()}
    assert got == {"1997/1997-04-12 Lisle": 1, "1997-04-11 Lisle": 2, "1997-04-13": 3,
                   "Mystery": 1, "2009": 1, "2009/2009-03-23 A": 2, "2009/2009-03-25 B": 2}


def test_year_folder_completes_and_narrows(tmp_path: Path) -> None:
    f = tmp_path / "Bob 1990s" / "1992"
    assert cfq.detect_dates(f / "Melbourne 4-13", tmp_path, "")[0] == ["1992-04-13"]
    assert cfq.detect_dates(f / "92-04-01 x", tmp_path, "")[0] == ["1992-04-01"]


def test_notes_dates_reject_compilations_and_rip_dates(tmp_path: Path) -> None:
    comp = "1997-04-11\n1998-05-01\n1999-06-02"
    assert cfq.detect_dates(tmp_path / "Comp", tmp_path, comp) == ([], "")
    assert cfq.detect_dates(tmp_path / "2009 Songs", tmp_path, "2021-10-23") == ([], "")


@pytest.mark.parametrize("name, lossy", [
    ("Roma Lossy", True), ("x (LOSSY)", True), ("Lossless", False), ("not lossy", False)])
def test_lossy_name(name: str, lossy: bool) -> None:
    assert bool(cfq._LOSSY_NAME_RE.search(name)) is lossy


def test_resolve_date_uses_location() -> None:
    lib = {"1997-04-05": [{"location": "Moncton, Canada"}],
           "1997-05-04": [{"location": "Memphis, TN"}]}
    dates = ["1997-04-05", "1997-05-04"]
    assert cfq.resolve_date(dates, "4-5-97 Memphis", lib) == ("1997-05-04", False)
    assert cfq.resolve_date(dates, "4-5-97", lib) == ("1997-04-05", True)


def test_detect_dates_falls_back_to_notes(tmp_path: Path) -> None:
    f = tmp_path / "Mystery"
    assert cfq.detect_dates(f, tmp_path, "Bob Dylan\nApril\n1997-04-11") == (
        ["1997-04-11"], "notes")


REC = {"score": 80.0, "cls": "AUD", "dur": 6000, "lossy": "", "ambiguous": False,
       "date_from": "folder"}
BEST = {"lb": 1, "score": 70.0, "cls": "AUD", "dur": 6000, "vetoed": False}


@pytest.mark.parametrize("rec, best, n_lb, verdict", [
    ({}, {}, 1, "BETTER"),
    ({"score": 75.0}, {}, 1, "MAYBE"),
    ({"score": 71.0}, {}, 1, "SIMILAR"),
    ({"score": 60.0}, {}, 1, "WORSE"),
    ({"dur": 4000}, {}, 1, "MAYBE"),
    ({"dur": 2000}, {}, 1, "PARTIAL"),
    ({"date_from": "notes"}, {}, 1, "MAYBE"),
    ({"cls": "SBD"}, {}, 1, "MAYBE"),
    ({"ambiguous": True}, {}, 1, "MAYBE"),
    ({"lossy": "lossy files"}, {}, 1, "LOSSY"),
    ({}, None, 2, "UNSCORED"),
    ({}, None, 0, "NO_LB"),
])
def test_judge(rec: dict, best: dict | None, n_lb: int, verdict: str) -> None:
    b = None if best is None else BEST | best
    assert cfq.judge(REC | rec, b, n_lb, cfq.DEFAULT_MARGIN)[0] == verdict


def test_best_lb_prefers_unvetoed() -> None:
    vetoed = BEST | {"lb": 2, "score": 95.0, "vetoed": True}
    unscored = BEST | {"lb": 3, "score": None}
    assert cfq.best_lb([vetoed, BEST, unscored])["lb"] == 1
    assert cfq.best_lb([unscored]) is None
