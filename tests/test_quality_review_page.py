"""Tests for tools/quality_review_page.py."""
from __future__ import annotations

import pytest

from tools.quality_review_page import split_name, suggest


@pytest.mark.parametrize("name, want", [
    ("x1978-03-20 Melbourne (my 3rd gen. cassette)WORSE than LB",
     ("Melbourne", "my 3rd gen. cassette", "WORSE than LB")),
    ("x1993-08-25 Englewood, CO (my cassette)(same as LB)",
     ("Englewood, CO", "my cassette", "same as LB")),
    ("x1992-05-07 Berkeley (my cassette - same as LB-5974)",
     ("Berkeley", "my cassette", "same as LB-5974")),
    ("1986-06-17 Berlin", ("Berlin", "", "")),
])
def test_split_name_separates_the_givers_note(name: str, want: tuple) -> None:
    assert split_name(f"G Files/{name}/{name}") == want


def test_a_negative_note_never_drops_a_high_score() -> None:
    row = {"verdict": "BETTER", "minutes": "87", "delta": "43.1", "caveats": ""}
    best = {"lb": 4164, "score": 44.4, "dur": 4800}
    assert suggest(row, "WORSE than LB", best)[0] == "first"
    assert suggest(row | {"verdict": "WORSE", "delta": "-7"}, "better", best)[0] == "note"
    assert suggest(row | {"verdict": "WORSE", "delta": "-7"}, "LB better", best)[0] == "other"
