"""The wanted-audio web page."""
from __future__ import annotations

from tools.wanted_audio_page import note_facts, render


def _row(lb, problem, track="t01.flac", md5="a" * 32, folder=None):
    return {"lb": str(lb), "problem": problem, "track": track, "lb_md5": md5,
            "folder": folder or f"1995-03-13 Prague <live> (LB-{lb:05d})"}


def test_every_track_is_on_the_page_in_its_group():
    page = render([_row(7, "track absent", "x&y.flac", "1" * 32),
                   _row(8, "right audio, different file", md5="2" * 32),
                   _row(9, "no audio at all (LB gives only FFPs)", md5="ffp:" + "3" * 32)],
                  {7: {"of": 12}, 8: {"private": True}}, "2027-01-02")
    assert "1 of 12" in page and "x&amp;y.flac" in page and "Prague &lt;live&gt;" in page
    assert all(c * 32 in page for c in "123") and "ffp:" not in page
    assert page.index("Music is missing") < page.index("Only the file differs")
    assert page.count("<details data-find") == 3
    assert page.count(" data-ask>") == 2    # the private one is not in the request list


def test_note_facts(tmp_path):
    notes = tmp_path / "Local Problems"
    notes.mkdir()
    (notes / "LB-00007 local problem.txt").write_text(
        "Affected:  1 of 22 tracks LB lists\n\nWhat we have\n  A.\n  B.\n\nWhat was tried\n  C.\n",
        encoding="utf-8-sig")
    assert note_facts(tmp_path, 7) == {"of": 22, "have": "A. B.", "tried": "C."}
    assert note_facts(None, 7) == {"of": None, "have": "", "tried": ""}


def test_empty_list():
    assert "Nothing is missing" in render([], {}, "2027-01-02")
