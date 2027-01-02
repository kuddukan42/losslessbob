"""backend.wtrf_short: short seeds of fresh WTRF posts and their cleanup (TODO-393)."""
import os
import time
from datetime import UTC, datetime, timedelta

import pytest

from backend import qbittorrent, tracker_seed
from backend import wtrf_repost as repost
from backend import wtrf_short as ws

TOPIC = "http://www.watchingtheriverflow.org/index.php?topic=1.0"
SHORT = "overlay still 99.85% (653/654 pieces), 1 file(s) missing — qBittorrent would"


@pytest.fixture
def rig(tmp_path, monkeypatch):
    import backend.db as db
    db_path = str(tmp_path / "t.db")
    db.init_db(db_path)
    monkeypatch.setattr(db, "DB_PATH", db_path)
    coll = tmp_path / "Concerts" / "Show (LB-00077)"
    overlay = tmp_path / "WTRF Seeds" / "Show"
    for d in (coll, overlay):
        d.mkdir(parents=True)
    (coll / "a.flac").write_bytes(b"x" * 100)
    os.link(coll / "a.flac", overlay / "a.flac")
    conn = db.get_connection(db_path)
    conn.execute("INSERT INTO entries(lb_number, status, date_str, location) "
                 "VALUES(77, 'ok', '1/1/90', 'Somewhere')")
    conn.execute("INSERT INTO my_collection(lb_number, folder_name, disk_path) VALUES(77,?,?)",
                 (coll.name, str(coll)))
    conn.commit()
    torrents = []
    removed = []
    monkeypatch.setattr(repost, "qbt_torrents", lambda: torrents)
    monkeypatch.setattr(tracker_seed, "_qbt_connection", lambda: {})
    monkeypatch.setattr(qbittorrent, "torrent_file_infohash", lambda p: "aa" * 20)
    monkeypatch.setattr(qbittorrent, "remove_torrent",
                        lambda h, **k: removed.append(h) or {"ok": True})

    def add(status, error, hours=0.0, path="", topic=TOPIC):
        at = (datetime.now(UTC) - timedelta(hours=hours)).isoformat()
        conn.execute("INSERT INTO wtrf_downloads(lb_number, topic_url, torrent_path, status, "
                     "error, seed_folder, qbt_added_at) VALUES(77,?,?,?,?,?,?)",
                     (topic, str(path), status, error, str(overlay), at))
        conn.commit()

    def row():
        return tuple(conn.execute("SELECT status, error FROM wtrf_downloads").fetchone())

    return {"add": add, "row": row, "torrents": torrents, "removed": removed,
            "coll": coll, "overlay": overlay, "tmp": tmp_path}


def _torrent(folder, days):
    path = folder / f"{days}.torrent"
    path.write_bytes(b"d13:creation datei%de4:infodee" % (time.time() - days * 86400))
    return path


def _in_client(rig, progress, state="stalledDL"):
    rig["torrents"].append({"hash": "AA" * 20, "progress": progress, "state": state,
                            "save_path": str(rig["overlay"].parent),
                            "content_path": str(rig["overlay"])})


def test_age_comes_from_the_torrent(tmp_path):
    assert ws.is_fresh(_torrent(tmp_path, 5))
    assert not ws.is_fresh(_torrent(tmp_path, 40))
    undated = tmp_path / "u.torrent"
    undated.write_bytes(b"d4:infodee")
    assert not ws.is_fresh(undated)
    assert not ws.is_fresh(tmp_path / "gone.torrent")


def test_candidates_young_and_nearly_whole(rig):
    young, old = _torrent(rig["tmp"], 3), _torrent(rig["tmp"], 90)
    rig["add"]("not_seeded", SHORT, path=young)
    rig["add"]("not_seeded", SHORT, path=old, topic=TOPIC + "1")
    rig["add"]("not_seeded", SHORT.replace("653/", "600/"), path=young, topic=TOPIC + "2")
    rig["add"]("not_seeded", SHORT, path=young, topic=TOPIC + "3")
    rig["add"]("qbt_added", None, path=young, topic=TOPIC + "3")    # seeded since
    assert [c["topic_url"] for c in ws.candidates()] == [TOPIC]


def test_sweep_clears_a_completed_seed(rig):
    rig["add"]("qbt_added", ws.added_fields(True)["error"], hours=30)
    _in_client(rig, 1)
    assert ws.sweep()["done"] == 1
    assert rig["row"]() == ("qbt_added", None) and not rig["removed"]


def test_sweep_removes_an_unfinished_seed_but_not_the_collection(rig):
    rig["add"]("qbt_added", ws.added_fields(True)["error"], hours=30)
    _in_client(rig, 0.4)
    assert ws.sweep()["removed"] == 1
    assert rig["removed"] == ["aa" * 20]
    assert not rig["overlay"].exists()
    assert (rig["coll"] / "a.flac").read_bytes() == b"x" * 100
    assert rig["row"]()[0] == "not_seeded"
    assert ws.candidates() == []


@pytest.mark.parametrize("hours, state", [(2, "stalledDL"), (30, "checkingUP")])
def test_sweep_waits(rig, hours, state):
    rig["add"]("qbt_added", ws.added_fields(True)["error"], hours=hours)
    _in_client(rig, 0.4, state)
    assert ws.sweep()["waiting"] == 1
    assert rig["overlay"].exists() and not rig["removed"]


def test_sweep_keeps_a_torrent_seeded_from_elsewhere(rig):
    rig["add"]("qbt_added", ws.added_fields(True)["error"], hours=30)
    _in_client(rig, 0)
    rig["torrents"][0]["save_path"] = "/elsewhere"
    assert ws.sweep()["failed"] == 1
    assert rig["overlay"].exists() and not rig["removed"]


def test_sweep_leaves_unmarked_seeds_alone(rig):
    rig["add"]("qbt_added", None, hours=900)
    _in_client(rig, 0.4)
    assert ws.sweep() == {"done": 0, "removed": 0, "waiting": 0, "failed": 0}
    assert rig["overlay"].exists()


@pytest.mark.parametrize("lost, damaged, expected", [
    (["back.jpg", "a.md5"], None, True),      # scans and texts only
    (["back.jpg", "b.flac"], None, False),    # a track is missing too
    (["back.jpg"], "a.flac", False),          # a track is there but wrong
    ([], "a.flac", False),
])
def test_only_scans_and_texts_missing(tmp_path, lost, damaged, expected):
    import hashlib

    from backend.torrent_verify import TorrentInfo, verify_folder
    sizes = {"a.flac": 70, "a.md5": 5, "b.flac": 70, "back.jpg": 95}
    folder = tmp_path / "Show"
    folder.mkdir()
    for n, (name, size) in enumerate(sizes.items()):
        (folder / name).write_bytes(bytes([n + 1]) * size)
    data = b"".join((folder / name).read_bytes() for name in sizes)
    info = TorrentInfo("Show", 10, b"".join(
        hashlib.sha1(data[i:i + 10]).digest() for i in range(0, len(data), 10)),
        [(f"Show/{name}", size) for name, size in sizes.items()])
    for name in lost:
        (folder / name).unlink()
    if damaged:
        (folder / damaged).write_bytes(b"?" * sizes[damaged])
    result = verify_folder(info, folder)
    assert tracker_seed.only_extras_missing(info, folder, result) is expected
