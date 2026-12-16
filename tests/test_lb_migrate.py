"""Tests for tools/lb_migrate.py: nothing outside tmp_path is touched."""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest
import requests

from tools import lb_migrate as m


@pytest.fixture
def drives(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    d1, d2 = tmp_path / "D1", tmp_path / "D2"
    show = d1 / "Concerts/1997/show (LB-00001)"
    seed = d1 / "TUIT Seeds/show"
    other = d2 / "Concerts/1998/other (LB-00002)"
    for d in (show, seed, other, d1 / "Movies", d1 / "Concerts/1997/not in db"):
        d.mkdir(parents=True)
    (show / "1.flac").write_bytes(b"a" * 1000)
    os.link(show / "1.flac", seed / "1.flac")
    (other / "1.flac").write_bytes(b"b" * 500)
    (d1 / "Movies/x.mkv").write_bytes(b"c" * 9999)
    (d1 / "Concerts/1997/not in db/1.flac").write_bytes(b"d" * 7777)
    db = tmp_path / "t.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE my_collection (disk_path TEXT, lb_number INT)")
    c.execute("CREATE TABLE tuit_downloads (seed_folder TEXT, lb_number INT)")
    c.executemany("INSERT INTO my_collection VALUES (?, ?)", [(str(show), 1), (str(other), 2)])
    c.execute("INSERT INTO tuit_downloads VALUES (?, 1)", (str(seed),))
    c.commit()
    monkeypatch.setattr(m.os.path, "ismount", lambda p: str(p) in (str(d1), str(d2)))
    monkeypatch.setattr(m, "qbt_torrents", lambda: [
        {"hash": "h1", "name": "show", "state": "stalledUP", "progress": 1,
         "save_path": str(d1 / "TUIT Seeds"), "content_path": str(seed)},
        {"hash": "h2", "name": "film", "state": "stalledUP", "progress": 1,
         "save_path": str(d1 / "Movies"), "content_path": str(d1 / "Movies/x.mkv")}])
    return d1, d2, db


def _plan(drives: tuple[Path, Path, Path], out: Path) -> tuple[int, dict, str]:
    d1, d2, db = drives
    rc = m.main(["plan", "--dest", "/mnt/NEW", "--source", str(d1), "--source", str(d2),
                 "--db", str(db), "--out", str(out)])
    return rc, json.loads((out / "plan.json").read_text()), (out / "torrents.csv").read_text()


def test_plan_counts_hardlinks_once_and_maps_torrents(drives, tmp_path: Path) -> None:
    rc, p, torrents = _plan(drives, tmp_path / "out")
    assert rc == 0 and p["bytes"] == 1500 and p["files"] == 3
    assert not any("not in db" in u or "Movies" in u for u in p["units"])
    assert "/mnt/NEW/TUIT Seeds" in torrents and "film" not in torrents


def test_unrecorded_overlay_is_found_by_hardlink(drives, tmp_path: Path) -> None:
    d1 = drives[0]
    extra = d1 / "WTRF Seeds/unrecorded"
    extra.mkdir(parents=True)
    os.link(d1 / "Concerts/1997/show (LB-00001)/1.flac", extra / "1.flac")
    (d1 / "WTRF Seeds/unrelated").mkdir()
    (d1 / "WTRF Seeds/unrelated/1.flac").write_bytes(b"q")
    rc, p, _ = _plan(drives, tmp_path / "out")
    assert rc == 0 and str(extra) in p["units"] and len(p["units"]) == 4


def test_collection_row_naming_a_top_level_folder_is_refused(drives, tmp_path: Path) -> None:
    c = sqlite3.connect(drives[2])
    c.execute("INSERT INTO my_collection VALUES (?, 3)", (str(drives[0] / "Concerts"),))
    c.commit()
    rc, p, _ = _plan(drives, tmp_path / "out")
    assert rc == 1 and str(drives[0] / "Concerts") not in p["units"]


def test_plan_blocks_on_clash_between_drives(drives, tmp_path: Path) -> None:
    twin = drives[1] / "Concerts/1997/show (LB-00001)"
    twin.mkdir(parents=True)
    (twin / "1.flac").write_bytes(b"z" * 10)
    c = sqlite3.connect(drives[2])
    c.execute("INSERT INTO my_collection VALUES (?, 1)", (str(twin),))
    c.commit()
    rc, p, _ = _plan(drives, tmp_path / "out")
    assert rc == 1 and p["blocked"]
    assert "DIFFERENT size" in (tmp_path / "out/problems.csv").read_text()


def test_plan_blocks_on_link_left_behind(drives, tmp_path: Path) -> None:
    d1 = drives[0]
    os.link(d1 / "Concerts/1997/show (LB-00001)/1.flac", d1 / "Movies/1.flac")
    assert _plan(drives, tmp_path / "out")[0] == 1


def test_missing_collection_folder_blocks(drives, tmp_path: Path) -> None:
    c = sqlite3.connect(drives[2])
    c.execute("INSERT INTO my_collection VALUES (?, 4)", (str(drives[0] / "Concerts/gone"),))
    c.commit()
    assert _plan(drives, tmp_path / "out")[0] == 1


def _orphan(drives: tuple[Path, Path, Path], monkeypatch: pytest.MonkeyPatch) -> Path:
    """LB-2 lives on D2; its TUIT and WTRF overlays on D1 share their own copy."""
    d1, d2, db = drives
    monkeypatch.setattr(m, "RELINK_MIN", 100)
    tuit, wtrf = d1 / "TUIT Seeds/other", d1 / "WTRF Seeds/other"
    tuit.mkdir(parents=True)
    wtrf.mkdir(parents=True)
    (tuit / "1.flac").write_bytes(b"b" * 500)
    os.link(tuit / "1.flac", wtrf / "1.flac")
    (tuit / "extra.flac").write_bytes(b"e" * 300)       # no twin in the collection
    (tuit / "info.txt").write_bytes(b"i" * 10)          # below RELINK_MIN
    (d2 / "Concerts/1998/other (LB-00002)/info.txt").write_bytes(b"i" * 10)
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE wtrf_downloads (seed_folder TEXT, lb_number INT)")
    c.execute("INSERT INTO tuit_downloads VALUES (?, 2)", (str(tuit),))
    c.execute("INSERT INTO wtrf_downloads VALUES (?, 2)", (str(wtrf),))
    c.commit()
    return tuit


def test_overlay_copy_of_lb_on_other_drive_is_relinked(drives, tmp_path, monkeypatch) -> None:
    tuit = _orphan(drives, monkeypatch)
    rc, p, _ = _plan(drives, tmp_path / "out")
    assert rc == 0
    assert p["bytes"] - p["bytes_relinked"] == 500      # shared inode counted once
    rows = (tmp_path / "out/relink.csv").read_text().splitlines()[1:]
    target = drives[1] / "Concerts/1998/other (LB-00002)/1.flac"
    assert len(rows) == 2 and all(f",{target},500" in r for r in rows)
    assert not any("extra" in r or "info" in r or "/show/" in r for r in rows)
    assert (tuit / "1.flac").stat().st_ino != target.stat().st_ino


def test_unfinished_torrent_keeps_its_own_copy(drives, tmp_path, monkeypatch) -> None:
    tuit = _orphan(drives, monkeypatch)
    monkeypatch.setattr(m, "qbt_torrents", lambda: [
        {"hash": "h3", "name": "other", "state": "stoppedDL", "progress": 0.99,
         "save_path": str(tuit.parent), "content_path": str(tuit)}])
    _, p, _ = _plan(drives, tmp_path / "out")
    # The WTRF overlay shares the inode, so it stays a copy too.
    assert p["bytes"] == p["bytes_relinked"] and p["relink_files"] == 0


def test_ambiguous_or_resized_file_is_not_relinked(drives, tmp_path, monkeypatch) -> None:
    tuit = _orphan(drives, monkeypatch)
    coll = drives[1] / "Concerts/1998/other (LB-00002)"
    (coll / "1.flac").write_bytes(b"b" * 501)
    for disc in ("d1", "d2"):
        (coll / disc).mkdir()
        (coll / disc / "1.flac").write_bytes(b"b" * 500)
    _, p, _ = _plan(drives, tmp_path / "out")
    assert p["relink_files"] == 0 and (tuit / "1.flac").exists()


def test_unreachable_qbittorrent_stops_before_the_walk(
        drives, tmp_path, monkeypatch, capsys) -> None:
    def refuse() -> list[dict]:
        raise requests.ConnectionError("refused")

    def walked(*_args: object) -> None:
        pytest.fail("walked the drives before checking qBittorrent")

    monkeypatch.setattr(m, "qbt_torrents", refuse)
    monkeypatch.setattr(m, "walk_units", walked)
    src = [a for d in drives[:2] for a in ("--source", str(d))]
    code = m.main(["plan", "--dest", str(tmp_path / "new"), *src,
                   "--db", str(drives[2]), "--out", str(tmp_path / "out")])
    assert code == 1
    assert "BLOCKED: cannot list qBittorrent" in capsys.readouterr().out


def test_overlay_linked_to_a_folder_that_stays_is_only_a_warning(drives, tmp_path, monkeypatch) -> None:
    tuit = _orphan(drives, monkeypatch)
    stays = drives[0] / "No LB"
    stays.mkdir()
    os.link(tuit / "extra.flac", stays / "extra.flac")
    rc, p, _ = _plan(drives, tmp_path / "out")
    assert rc == 0 and not p["blocked"]
    assert "folder that stays" in (tmp_path / "out/problems.csv").read_text()


def test_torrent_over_partly_moved_folder_stays_and_does_not_block(drives, tmp_path, monkeypatch) -> None:
    year = drives[0] / "Concerts/1997"
    monkeypatch.setattr(m, "qbt_torrents", lambda: [
        {"hash": "h9", "name": "1997", "state": "stalledUP", "progress": 1,
         "save_path": str(year.parent), "content_path": str(year)}])
    rc, _, torrents = _plan(drives, tmp_path / "out")
    assert rc == 0 and "h9" not in torrents
    assert "h9" in (tmp_path / "out/problems.csv").read_text()


def test_name_too_long_for_linux_blocks() -> None:
    scan = m.Scan(tree={"/mnt/D1/a": {"é" * 130 + ".flac": (1, (1, 1)), "ok.flac": (1, (1, 2))}})
    assert len(m.long_names(scan)) == 1


@pytest.mark.parametrize(("old", "status", "year", "new"), [
    ("Concerts/1997/a (LB-1)", "public", 1998, "LB-Public/1997/a (LB-1)"),
    ("Concerts/1997/a (LB-1)", "private", None, "LB-Private/a (LB-1)"),
    ("Concerts/2026/a (LB-1)-NFT", "public", None, "LB-Public/2026/a (LB-1)-NFT"),
    ("Concerts/2026/a (LB-1)-NFT", "missing", None, "LB-Private/a (LB-1)-NFT"),
    ("LB-Private/a 2-7-1988 LB 5 NO TORRENT", "public", 1988,
     "LB-Public/1988/a 2-7-1988 LB 5 NO TORRENT"),
    ("PRIVATE LB/2018 x/a LB-1", "missing", 2018, "LB-Private/a LB-1"),
    ("LK Collections/1980/Leg 1 DVD 1/bd80-01-21 Denver LB-116", "public", 1980,
     "LB-Public/1980/bd80-01-21 Denver LB-116"),
    ("Double LBs/2003-07-27 x LB-1214-LB-1410-v", "public", None,
     "LB-Public/2003/2003-07-27 x LB-1214-LB-1410-v"),
    ("Double LBs/undated LB-1-LB-2", "public", None, None),
    ("TUIT Seeds/a-NFT", "", None, "TUIT Seeds/a-NFT"),
    ("LB HOPPER/1989-07-20 a", "public", 1989, "LB-Public/1989/1989-07-20 a"),
    ("LB HOPPER/1989-07-20 a", "private", 1989, "LB-Private/1989-07-20 a")])
def test_new_layout(old, status, year, new):
    assert m.new_home(old, status, year) == new


def test_homes_use_lb_status_and_canonical_names():
    conn = sqlite3.connect(":memory:")
    conn.executescript("CREATE TABLE my_collection (lb_number, disk_path);"
                       "CREATE TABLE lb_master (lb_number, lb_status);"
                       "CREATE TABLE entries (lb_number, date_str, location);"
                       "INSERT INTO my_collection VALUES (1, '/o/Concerts/1990/two'),"
                       " (2, '/o/Concerts/1990/two'), (3, '/o/Concerts/1980/s'),"
                       " (4, '/o/LK Collections/1980/x/s'), (5, '/o/LB-Private/now out');"
                       "INSERT INTO entries VALUES (4, '1/2/80', ''), (5, '7/2/88', 'Town');"
                       "INSERT INTO lb_master VALUES (1, 'public'), (2, 'private'),"
                       " (5, 'public');")
    units = {r[0] for r in conn.execute("SELECT disk_path FROM my_collection")}
    homes, problems = m.find_homes(conn, units, ["/o"], "/n")
    assert homes == {
        "/o/Concerts/1990/two": "/n/LB-Private/two (LB-00001)-NFT",
        "/o/Concerts/1980/s": "/n/LB-Public/1980/s (LB-00003)",
        "/o/LK Collections/1980/x/s": "/n/LB-Public/1980/s (LB-00004)",
        "/o/LB-Private/now out": "/n/LB-Public/1988/1988-07-02 Town (LB-00005)"}
    assert problems == []


def test_torrent_save_path_follows_its_folder():
    homes = {"/o/LK Collections/1980/Leg 1/show": "/n/LB-Public/1980/show"}
    save = "/o/LK Collections/1980/Leg 1"
    assert m.moved_save(save + "/", save + "/show", homes) == "/n/LB-Public/1980"
    assert m.moved_save(save, save + "/show/1.flac", homes) == "/n/LB-Public/1980"
    assert m.moved_save(save + "/show", save + "/show", homes) == "/n/LB-Public/1980/show"
    assert m.moved_save(save, save + "/other", homes) is None


def test_private_check_date_counts_only_a_complete_answer_file(tmp_path):
    conn = sqlite3.connect(":memory:")
    conn.executescript("CREATE TABLE lb_master (lb_number, lb_status, last_status_at);"
                       "CREATE TABLE my_collection (lb_number);"
                       "INSERT INTO lb_master VALUES (1, 'private', '2026-10-14 20:00:00'),"
                       " (2, 'private', '2026-10-14 20:00:00');"
                       "INSERT INTO my_collection VALUES (1), (2);")
    pages = tmp_path / "pages.csv"
    rows = "lb,page,checked_at\n1,no,2026-12-14 15:00:00\n"
    assert m.private_checked(conn, pages) == "2026-10-14"
    pages.write_text(rows + "2,unknown,2026-12-14 15:00:01\n")
    assert m.private_checked(conn, pages) == "2026-10-14"
    pages.write_text(rows + "2,no,2026-12-14 15:00:01\n")
    assert m.private_checked(conn, pages) == "2026-12-14"


def test_moved_makes_names_below_a_moved_folder_ntfs_safe() -> None:
    """Files and subfolders below a moved folder get NTFS-safe names on the new drive."""
    homes = {"/mnt/DYLAN1/Concerts/x": "/mnt/NEW/LB-Public/1975/x"}
    assert (m.moved("/mnt/DYLAN1/Concerts/x/CD 1: Live?/t01 <intro>.flac", homes)
            == "/mnt/NEW/LB-Public/1975/x/CD 1_ Live_/t01 _intro_.flac")
    assert m.moved("/mnt/DYLAN1/Concerts/y/a.flac", homes) is None
