"""Tests for tools/ttd_seed.py: matching, refusals and the order of the safety steps."""
import importlib.util
from pathlib import Path

import pytest

from backend.torrent_verify import TorrentInfo

_spec = importlib.util.spec_from_file_location(
    "ttd_seed", Path(__file__).resolve().parent.parent / "tools" / "ttd_seed.py")
ts = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ts)


def _info(files):
    return TorrentInfo("Root", 16, b"x" * 20, [(f"Root/{p}", s) for p, s in files])


@pytest.fixture
def show(tmp_path):
    folder = tmp_path / "a" / "b" / "1990" / "Show"
    (folder / "CD1").mkdir(parents=True)
    (folder / "CD1" / "t1.flac").write_bytes(b"1" * 50)
    (folder / "CD1" / "t2.flac").write_bytes(b"2" * 40)
    (folder / "info.txt").write_bytes(b"i" * 5)
    return folder


def _lookup(folder):
    return lambda size: [str(p) for p in folder.rglob("*") if p.is_file()
                         and p.stat().st_size == size]


def test_same_layout_matches(show):
    info = _info([("CD1/t1.flac", 50), ("CD1/t2.flac", 40), ("info.txt", 5)])
    folder, mapping, missing = ts.find_folder(info, _lookup(show))
    assert folder == str(show) and not missing
    assert all(k == v for k, v in mapping.items())


def test_other_layout_is_mapped_by_name_and_size(show):
    info = _info([("x/y/t1.flac", 50), ("x/y/t2.flac", 40), ("x/info.txt", 5)])
    folder, mapping, missing = ts.find_folder(info, _lookup(show))
    assert folder == str(show) and not missing
    assert mapping["x/y/t1.flac"] == "CD1/t1.flac"


def test_collection_match_is_the_recordings_own_folder(tmp_path):
    folder = tmp_path / "LB-Public" / "1980" / "x (LB-00001)"
    (folder / "FLAC").mkdir(parents=True)
    (folder / "FLAC" / "t1.flac").write_bytes(b"1" * 50)
    found, mapping, missing = ts.find_folder(_info([("FLAC/t1.flac", 50)]), _lookup(folder))
    assert (found, mapping, missing) == (str(folder), {"FLAC/t1.flac": "FLAC/t1.flac"}, [])


def test_wrong_size_or_missing_file_is_no_match(show):
    info = _info([("CD1/t1.flac", 50), ("CD1/t2.flac", 41), ("info.txt", 5)])
    assert ts.find_folder(info, _lookup(show))[2] == ["CD1/t2.flac"]
    assert ts.find_folder(_info([("z.flac", 999)]), _lookup(show))[0] == ""


def test_one_file_never_serves_two(show):
    info = _info([("a/t1.flac", 50), ("b/t1.flac", 50)])
    assert ts.find_folder(info, _lookup(show))[2]


def test_refusals(monkeypatch):
    monkeypatch.setattr(ts.db, "is_seedable_to_tracker", lambda lb: (lb == 1, "lb_private"))
    assert ts.refusal("/mnt/MEDIA8/LB-Public/1990/x (LB-00001)") == ""
    assert "private" in ts.refusal("/mnt/MEDIA8/LB-Public/1990/x (LB-00002)")
    for bad in ("/mnt/DYLAN3/NFT/x", "/mnt/DYLAN3/a/Show No Torrent", "/mnt/DYLAN2/PRIVATE LB/x",
                "/mnt/DYLAN1/LK FOR DELETION/x", "/mnt/MEDIA8/WTRF Seeds/x"):
        assert ts.refusal(bad), bad


def _client(monkeypatch, pieces=(2, 2), prio=0, guard=True, on_check=None):
    calls = []
    layout = {"ok": True, "present": True, "piece_states": list(pieces), "error": ""}
    monkeypatch.setattr(ts.db, "get_meta", lambda k: "")
    monkeypatch.setattr(ts, "_point_at", lambda *a: calls.append("point") or "")
    q, t = ts.qbittorrent, ts.tracker_seed
    monkeypatch.setattr(t, "_qbt_connection", lambda: {})
    monkeypatch.setattr(q, "add_torrent_for_seeding",
                        lambda *a, **k: calls.append(("add", k["paused"])) or {"ok": True})
    monkeypatch.setattr(t, "wait_registered", lambda h: layout)
    monkeypatch.setattr(q, "recheck_torrent", lambda h: calls.append("check"))
    monkeypatch.setattr(t, "wait_checked", lambda h: (on_check and on_check(), layout)[1])
    monkeypatch.setattr(t, "make_resume_safe",
                        lambda h: calls.append("lock") or {"ok": guard, "error": ""})
    monkeypatch.setattr(q, "get_torrent_layout",
                        lambda h: {**layout, "files": [{"name": "a", "priority": prio}]})
    monkeypatch.setattr(q, "remove_torrent", lambda h: calls.append("remove"))
    monkeypatch.setattr(q, "resume_torrent", lambda h: calls.append("start") or {"ok": True})
    return calls


def _seed(show):
    return ts.seed(Path("x.torrent"), "ab", _info([]), str(show), {})[0]


def test_started_only_after_check_and_lock(monkeypatch, show):
    calls = _client(monkeypatch)
    assert _seed(show) == "seeding"
    assert calls == [("add", True), "point", "check", "lock", "start"]


@pytest.mark.parametrize("kw", [{"pieces": (2, 0)}, {"pieces": ()}, {"prio": 1}, {"guard": False}])
def test_any_doubt_takes_it_out_again(monkeypatch, show, kw):
    calls = _client(monkeypatch, **kw)
    assert _seed(show) == "failed"
    assert calls[-1] == "remove" and "start" not in calls


def test_changed_folder_is_not_started(monkeypatch, show):
    calls = _client(monkeypatch, on_check=lambda: (show / "new").write_text("x"))
    assert _seed(show) == "failed" and "start" not in calls
