"""Tests for the canonical folder names of the move (TODO-378)."""
from __future__ import annotations

import os
import sqlite3

import pytest

from backend.folder_naming import canonical_name, safe_folder_text
from tools import lb_migrate_names as n


@pytest.mark.parametrize(("old", "date", "place", "private", "new"), [
    # already canonical, also where the DB text cannot be a folder name
    ("1981-07-17 Loreley (LB-00005)", "7/17/81", "Loreley", False, None),
    ("1980-01-14 Seattle - Paramount (LB-00005)", "1/14/80", "Seattle / Paramount", False, None),
    ("2003-04-19 Austin, The Backyard (LB-00005)", "4/19/03", 'Austin, "The Backyard"', False,
     None),
    # loose names
    ("bd80-01-21 Denver master LB-5", "1/21/80", "Music Hall / Denver", False,
     "1980-01-21 Music Hall - Denver (LB-00005)"),
    ("2009-03-28 Malm, Sweden (LB-00005)", "3/28/09", "Malmö, Sweden", False,
     "2009-03-28 Malmö, Sweden (LB-00005)"),
    ("1978-03-14 Brisbane (LB-00005 + LB-00006)", "3/14/78", "Brisbane", False,
     "1978-03-14 Brisbane (LB-00005)"),
    # the private mark follows where it is filed
    ("1991-01-28 Zurich (LB-00005)-NFT", "1/28/91", "Zurich", False,
     "1991-01-28 Zurich (LB-00005)"),
    ("Nashua No Torrent LB 5", "7/6/91", "Nashua", True, "1991-07-06 Nashua (LB-00005)-NFT"),
    # nothing known: the old text stays; a fileset number is kept
    ("1988-12-04 Oakland (LB-00005)", "12/4/88", "", False, None),
    ("1961-xx-xx Site (LB-5 xref-01995)", "xx/xx/61", "Site", False,
     "1961-xx-xx Site (LB-00005-xref01995)"),
    ("1963-04-12 Town Hall, N.Y. (LB-00005)", "4/12/63", "Town Hall, N.Y.", False, None),
])
def test_canonical(old, date, place, private, new):
    assert canonical_name(old, 5, date, place, private) == (new or old)
    assert canonical_name(new or old, 5, date, place, private) == (new or old)


def test_first_or_mainline_number_names_the_folder():
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE my_collection (lb_number, disk_path, xref);
        INSERT INTO my_collection VALUES (7,'/a/x',0),(8,'/a/x',0),(3,'/a/y',12),(4,'/a/y',0);
        CREATE TABLE lb_alias (alias_lb, canonical_lb);
        INSERT INTO lb_alias VALUES (7, 8);
        CREATE TABLE entries (lb_number, date_str, location);
        INSERT INTO entries VALUES (8,'1/2/90','Town'),(3,'1/3/90','City');""")
    assert n.folder_names(conn, {}, {}) == {
        "/a/x": "1990-01-02 Town (LB-00008)", "/a/y": "1990-01-03 City (LB-00003-xref00012)"}
    assert n.folder_names(conn, {"/a/x": True}, {8: "1990-xx-xx Own"})["/a/x"] == (
        "1990-xx-xx Own (LB-00008)-NFT")


def test_hand_written_names_are_usable():
    for lb, name in n.own_names().items():
        assert name and safe_folder_text(name) == name, lb


@pytest.mark.parametrize(("name", "safe"), [
    ("1975-11-21 Boston (LB-00005)", "1975-11-21 Boston (LB-00005)"),
    ("Is Your Love In Vain?.flac", "Is Your Love In Vain_.flac"),
    ('d1t01 "Blowin\' In The Wind": live.flac', "d1t01 _Blowin' In The Wind__ live.flac"),
    ("a<b>c|d*e\\f", "a_b_c_d_e_f"),
    ("tab\there", "tab_here"),
    ("Live... ", "Live"),
    ("...", "_"),
    ("CON", "CON_"),
    ("nul.txt", "nul_.txt"),
    ("COM1.flac", "COM1_.flac"),
    ("CONCERT.txt", "CONCERT.txt"),
    ("10 Crossing The Rubicon.flac", "10 Crossing The Rubicon.flac"),
    ("1994-07-04 Besancon.jpg", "1994-07-04 Besancon.jpg"),
    ("beacon.js", "beacon.js"),
    ("my CON.txt", "my CON.txt"),
    ("Icon\r", "Icon_"),
    (os.fsdecode(b"Caf\xe9 \x92live\x92"), "Café ’live’"),
    (os.fsdecode(b"x\x81y"), "x_y"),
])
def test_ntfs_safe(name: str, safe: str) -> None:
    """Names ntfs-3g's windows_names refuses come out acceptable; safe ones unchanged."""
    assert n.ntfs_safe(name) == safe
    assert n.ntfs_safe(safe) == safe


def test_ntfs_safe_path_keeps_separators() -> None:
    """Each component is cleaned on its own; a leading slash stays."""
    assert n.ntfs_safe_path("/Seeds/What?/CON/a:b.txt") == "/Seeds/What_/CON_/a_b.txt"
