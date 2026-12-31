"""What LB's own text says about the taper is fact (TODO-339, tj 2026-12-29)."""
from __future__ import annotations

import pytest

from backend import db, taper_attribution
from tests.test_taper_attribution import _get_attr, _make_db, _seed_entry


@pytest.mark.parametrize(("text", "taper"), [
    ("Taper: LTE, Source: DAT master", "lte"),
    ('legendary taper C, cut before Silvio, ? -> cassette master', "ltc"),
    ("Taped By: D & D, Transferred By: JEMS, low gen tape", "d & d"),
    ("SOURCE:, Taper Bt, DPA 4061 microphones", "net taper p"),
    ("Taper: Glen Dundas (=Legendary Taper F), Source: DAT", "ltf"),
    ("cb, Taper: PDub, Sonic Studios", "pdub"),
    # LB's label in front corrects the uploader's description.
    ('LTF; source corrected by torrenter 04/12; original incorrect: "legendary taper D, x"', "ltf"),
    ("ntl, legendary taper L, Sennheiser MKE2002", "net taper l"),
])
def test_the_stated_taper_is_read(text, taper):
    taper_attribution._rebuild_alias_index()
    stated = taper_attribution.stated_taper(text)
    assert stated is not None and stated[:2] == (taper, False)


@pytest.mark.parametrize("text", [
    "Taper: unknown, lineage: cassette > DAT",
    "Taped by a buddy of mine with Schoeps mics",
    "this show was not taped by m&a although present",
    "different recording than net taper A LB-2911",
    'described as "DVD DATA DISC # 1; All recorded by CB" with filenames',
    "BOOTLEG: Medley recorded by Solomon Burke",
    "in a legendary taper's own unmistakable way",
])
def test_texts_that_state_no_taper(text):
    taper_attribution._rebuild_alias_index()
    assert taper_attribution.stated_taper(text) is None


def test_a_doubted_statement_is_not_confirmed():
    taper_attribution._rebuild_alias_index()
    for text in ("net taper K (?), cut in band introduction", "net taper D (or friend), cut",
                 "[This date was taped by Legendary Taper D and there is some possibility]"):
        assert taper_attribution.stated_taper(text)[1] is True, text


def test_lta_is_a_taper_only_when_stated():
    """LTA tapes and also transfers others' tapes: a transfer by LTA is no credit."""
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    for lb, text in ((1, "LTA, legendary taper A, Sennheiser MKE2002"),
                     (2, "lta 48k, taper: unknown, ***Transfer 3-April-2018 by LTA***"),
                     (3, "LTA remaster; LB-513 SHN"), (4, "local taper a, portable DAT")):
        _seed_entry(conn, lb, text, taper_name="lta", taper_normalised="lta")

    taper_attribution.recompute(db_path=db_path)

    assert _get_attr(conn, 1)["taper_normalised"] == "lta"
    assert [_get_attr(conn, lb) for lb in (2, 3, 4)] == [None, None, None]


def _fill(taped, same_as):
    """Run Layer 1 alone over *taped* ({lb: (taper, stated)}) and *same_as* links."""
    attrs = {}
    for lb, (taper, stated) in taped.items():
        attrs[lb] = taper_attribution._row(taper, "confirmed", [])
        attrs[lb]["stated"] = stated
    both: dict[int, list[int]] = {}
    for a, b in same_as:
        both.setdefault(a, []).append(b)
        both.setdefault(b, []).append(a)
    taper_attribution._propagate_strong(attrs, {}, {}, both, {})
    return attrs


def test_a_tape_label_gives_way_to_a_statement():
    attrs = _fill({1: ("cb", False), 2: ("ltd", True)}, [(1, 2)])
    assert attrs[1]["taper"] == "ltd" and attrs[1]["tier"] == "propagated"


def test_cb_label_under_ltds_name_still_yields_to_the_nearest_statement():
    attrs = {lb: taper_attribution._row(t, "confirmed", [])
             for lb, t in ((1, "ltd"), (2, "net taper b"), (9, "ltd"))}
    attrs[1]["label"] = True                           # "cb master"; CB is LTD
    links = {1: [2], 2: [1, 3], 3: [2, 4], 4: [3, 9], 9: [4]}
    taper_attribution._propagate_strong(attrs, {}, {}, links, {})
    assert attrs[1]["taper"] == "net taper b" and attrs[9]["taper"] == "ltd"


def test_two_statements_stand_and_the_nearest_is_copied():
    attrs = _fill({1: ("ltd", True), 5: ("ltj", True)}, [(1, 2), (2, 3), (3, 4), (4, 5)])
    assert attrs[1]["taper"] == "ltd" and attrs[5]["taper"] == "ltj"
    assert attrs[2]["taper"] == "ltd" and attrs[4]["taper"] == "ltj"
    assert attrs[3]["conflict"] == 1                   # equally near to both


def test_more_statements_win_a_tie():
    attrs = _fill({1: ("ltd", True), 2: ("ltd", True), 3: ("ltj", True)},
                  [(1, 9), (2, 9), (3, 9)])
    assert attrs[9]["taper"] == "ltd" and not attrs[9]["conflict"]
