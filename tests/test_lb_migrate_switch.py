"""Tests for the switch, confirm and rollback steps of the LB move; only tmp_path is touched."""
from __future__ import annotations

import hashlib
import os
import sqlite3
from pathlib import Path

import pytest

from tests.test_lb_migrate_copy import Rig
from tools import lb_migrate_switch as s


def ben(x) -> bytes:
    if isinstance(x, int):
        return b"i%de" % x
    if isinstance(x, str):
        x = x.encode()
    if isinstance(x, bytes):
        return b"%d:%s" % (len(x), x)
    if isinstance(x, list):
        return b"l" + b"".join(map(ben, x)) + b"e"
    return b"d" + b"".join(ben(k) + ben(v) for k, v in sorted(x.items())) + b"e"


class SwitchRig(Rig):
    """The copy rig plus a qBittorrent database and the app's mount tables."""

    def __init__(self, tmp: Path, mp: pytest.MonkeyPatch) -> None:
        super().__init__(tmp, mp)
        self.qbt = tmp / "torrents.db"
        conn = sqlite3.connect(self.qbt)
        conn.execute("CREATE TABLE torrents (id INTEGER PRIMARY KEY, torrent_id BLOB, name TEXT,"
                     " target_save_path TEXT, download_path TEXT, stopped INT,"
                     " libtorrent_resume_data BLOB, metadata BLOB)")
        conn.commit()
        conn.close()
        for folder in (self.seed, self.orphan, self.show):
            self.torrent(folder)
        movie = self.d1 / "Movies/film"
        movie.mkdir(parents=True)
        (movie / "1.flac").write_bytes(b"m")
        self.torrent(movie)
        conn = sqlite3.connect(self.db)
        conn.executescript(f"""
            CREATE TABLE collection_mounts (id INTEGER PRIMARY KEY, label TEXT, root_path TEXT);
            INSERT INTO collection_mounts VALUES (2,'D1','{self.d1}/Concerts'),
                                                 (3,'D2','{self.d2}/Concerts');
            CREATE TABLE collection_routes (year INTEGER PRIMARY KEY, mount_id INT);
            INSERT INTO collection_routes VALUES (1990,2),(1991,3);
            CREATE TABLE file_inventory (mount_id INT, rel_path TEXT,
                                         PRIMARY KEY (mount_id, rel_path));
            INSERT INTO file_inventory VALUES (2,'show (LB-00001)/1.flac'),
                (2,'show (LB-00001) not/1.flac'),(3,'other (LB-00002)/1.flac');
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
            INSERT INTO meta VALUES ('private_collection_path','{self.d2}/LB-Private');
            CREATE TABLE folder_lb_link (folder_path TEXT, lb_number INT,
                                         PRIMARY KEY (folder_path, lb_number));
            INSERT INTO folder_lb_link VALUES ('{self.show}',1),('/elsewhere/x',9);""")
        conn.close()
        self.busy: list[str] = []
        mp.setattr(s, "running", lambda: self.busy)

    def torrent(self, folder: Path, have: bool = True, locked: bool = True) -> None:
        names = sorted(p.name for p in folder.iterdir())
        ih = hashlib.sha1(str(folder).encode()).digest()
        info = {"name": folder.name, "piece length": 16, "pieces": b"x" * 40,
                "files": [{"path": [n], "length": 1} for n in names]}
        resume = {"info-hash": ih, "save_path": str(folder.parent), "total_uploaded": 12345,
                  "pieces": b"\xc0" if have else b"\x80", "name": "9:save_path3:abc",
                  "file_priority": [0 if locked else 4] * len(names)}
        conn = sqlite3.connect(self.qbt)
        conn.execute("DELETE FROM torrents WHERE torrent_id=?", (ih.hex(),))
        conn.execute("INSERT INTO torrents (torrent_id, name, target_save_path, stopped,"
                     " libtorrent_resume_data, metadata) VALUES (?,?,?,0,?,?)",
                     (ih.hex(), folder.name, str(folder.parent), ben(resume),
                      ben({"info": info})))
        conn.commit()
        conn.close()

    def run(self, cmd: str, *extra: str) -> int:
        if cmd in ("switch", "confirm", "rollback"):
            extra = (*extra, "--qbt-db", str(self.qbt), "--backups", str(self.out / "bak"))
        return super().run(cmd, *extra)

    def copied(self) -> None:
        assert self.run("copy", "--apply") == 0 and self.run("verify") == 0

    def dump(self, db: Path) -> list:
        conn = sqlite3.connect(db)
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        out = [(t, sorted(conn.execute(f"SELECT * FROM {t}").fetchall(), key=repr))
               for t in tables]
        conn.close()
        return out

    def saves(self) -> dict[str, tuple[str, int]]:
        conn = sqlite3.connect(self.qbt)
        out = {}
        for name, path, stopped, blob in conn.execute(
                "SELECT name, target_save_path, stopped, libtorrent_resume_data FROM torrents"):
            resume = s.bdecode(blob)[0]
            assert resume[b"save_path"] == path.encode()
            assert resume[b"total_uploaded"] == 12345 and resume[b"name"] == b"9:save_path3:abc"
            out[f"{path}/{name}"] = (path, stopped)
        conn.close()
        return out


@pytest.fixture
def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SwitchRig:
    return SwitchRig(tmp_path, monkeypatch)


def test_switch_moves_paths_and_rollback_restores_everything(rig: SwitchRig) -> None:
    rig.copied()
    app, qbt, old = rig.dump(rig.db), rig.dump(rig.qbt), rig.old_drives()
    assert rig.run("switch") == 0                       # dry run
    assert (rig.dump(rig.db), rig.dump(rig.qbt)) == (app, qbt)
    assert rig.run("switch", "--apply") == 0
    n = str(rig.new)
    conn = sqlite3.connect(rig.db)
    assert {r[0] for r in conn.execute("SELECT disk_path FROM my_collection")} == {
        f"{n}/LB-Public/show (LB-00001)", f"{n}/LB-Public/other (LB-00002)"}
    assert conn.execute("SELECT seed_folder FROM wtrf_downloads").fetchone()[0] == (
        f"{n}/WTRF Seeds/other")
    assert conn.execute("SELECT id, label, root_path FROM collection_mounts WHERE id>3"
                        ).fetchall() == [(4, "NEW", f"{n}/LB-Public")]
    assert {r[0] for r in conn.execute("SELECT mount_id FROM collection_routes")} == {4}
    assert set(conn.execute("SELECT * FROM file_inventory")) == {
        (4, "show (LB-00001)/1.flac"), (2, "show (LB-00001) not/1.flac"),
        (4, "other (LB-00002)/1.flac")}
    assert conn.execute("SELECT value FROM meta").fetchone()[0] == f"{n}/LB-Private"
    assert ("/elsewhere/x", 9) in conn.execute("SELECT * FROM folder_lb_link").fetchall()
    conn.close()
    assert rig.saves() == {
        f"{n}/TUIT Seeds/show": (f"{n}/TUIT Seeds", 0),
        f"{n}/TUIT Seeds/other": (f"{n}/TUIT Seeds", 0),
        f"{n}/LB-Public/show (LB-00001)": (f"{n}/LB-Public", 0),
        f"{rig.d1}/Movies/film": (f"{rig.d1}/Movies", 0)}
    assert len(list((rig.out / "bak").iterdir())) == 2
    assert rig.run("rollback") == 0                     # dry run
    assert rig.dump(rig.db) != app
    assert rig.run("rollback", "--apply") == 0
    assert (rig.dump(rig.db), rig.dump(rig.qbt)) == (app, qbt)
    assert rig.old_drives() == old


def test_trial_switch_then_the_rest(rig: SwitchRig) -> None:
    assert rig.run("copy", "--apply", "--lb", "2") == 0 and rig.run("verify") == 0
    assert rig.run("switch") == 1                       # the rest is not copied
    assert rig.run("switch", "--apply", "--lb", "2") == 0
    conn = sqlite3.connect(rig.db)
    assert dict(conn.execute("SELECT lb_number, disk_path FROM my_collection")) == {
        1: str(rig.show), 2: f"{rig.new}/LB-Public/other (LB-00002)"}
    assert dict(conn.execute("SELECT * FROM collection_routes")) == {1990: 2, 1991: 3}
    conn.close()
    rig.copied()
    assert rig.run("switch", "--apply") == 0
    conn = sqlite3.connect(rig.db)
    assert conn.execute("SELECT COUNT(*) FROM my_collection WHERE disk_path LIKE ?",
                        (f"{rig.new}/%",)).fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM collection_mounts").fetchone()[0] == 3


@pytest.mark.parametrize("change", ["new", "edited", "edited duplicate", "unverified", "gone"])
def test_switch_refuses_when_the_copy_is_not_current(rig: SwitchRig, change: str) -> None:
    rig.copied()
    if change == "new":
        (rig.show / "extra.txt").write_text("x")
    elif change == "edited":
        os.utime(rig.other / "2.flac", (5, 5))
    elif change == "edited duplicate":                  # was linked after comparing bytes
        (rig.orphan / "1.flac").write_bytes(b"Z" * 500)
    elif change == "unverified":
        conn = sqlite3.connect(rig.out / "copy_state.db")
        conn.execute("UPDATE files SET verified=0 WHERE kind='link'")
        conn.commit()
        conn.close()
    else:
        (rig.new / "TUIT Seeds/show/1.flac").unlink()
    before = rig.dump(rig.db), rig.dump(rig.qbt)
    assert rig.run("switch", "--apply") == 1
    assert (rig.dump(rig.db), rig.dump(rig.qbt)) == before
    rig.copied()                                        # copying again cures every case
    if change == "edited duplicate":
        assert (rig.new / "TUIT Seeds/other/1.flac").read_bytes() == b"Z" * 500
    assert rig.run("switch", "--apply") == 0


def test_switch_refuses_while_programs_run(rig: SwitchRig, monkeypatch) -> None:
    rig.copied()
    before = rig.dump(rig.db), rig.dump(rig.qbt)
    rig.busy = ["qBittorrent"]
    assert rig.run("switch", "--apply") == 1 and rig.run("rollback", "--apply") == 1
    rig.busy = []
    answers = iter([[], ["qBittorrent"]])               # started while the switch ran
    monkeypatch.setattr(s, "running", lambda: next(answers))
    assert rig.run("switch", "--apply") == 1
    assert (rig.dump(rig.db), rig.dump(rig.qbt)) == before


def test_failed_app_edit_leaves_qbittorrent_alone(rig: SwitchRig, monkeypatch) -> None:
    rig.copied()
    before = rig.dump(rig.db), rig.dump(rig.qbt)

    def fail(*a, **k):
        raise sqlite3.OperationalError("disk full")

    with monkeypatch.context() as mp:
        mp.setattr(s, "edit_app", fail)
        assert rig.run("switch", "--apply") == 1
    assert (rig.dump(rig.db), rig.dump(rig.qbt)) == before
    assert rig.run("switch", "--apply") == 0
    assert rig.run("rollback", "--apply") == 0
    assert (rig.dump(rig.db), rig.dump(rig.qbt)) == before


def test_risky_torrents_are_left_stopped(rig: SwitchRig) -> None:
    rig.copied()
    rig.torrent(rig.orphan, locked=False)               # 1.flac is newly linked to the LB
    rig.torrent(rig.show, have=False)
    assert rig.run("switch", "--apply") == 0
    stopped = {k.rsplit("/", 1)[1]: v[1] for k, v in rig.saves().items()}
    assert stopped == {"other": 1, "show (LB-00001)": 1, "show": 0, "film": 0}


def test_confirm_reports_what_qbittorrent_says(rig: SwitchRig) -> None:
    assert rig.run("confirm") == 1
    rig.copied()
    assert rig.run("switch", "--apply") == 0
    conn = sqlite3.connect(rig.out / "switch.db")
    rig.torrents = [{"hash": h, "name": h, "state": "queuedUP", "progress": 1, "save_path": p}
                    for h, p in conn.execute("SELECT col, new FROM changes WHERE what='torrent'")]
    conn.close()
    assert len(rig.torrents) == 3 and rig.run("confirm") == 0
    rig.torrents[0]["state"] = "missingFiles"
    assert rig.run("confirm") == 1


def test_set_save_path_refuses_what_it_does_not_understand() -> None:
    good = ben({"a": ["save_path", {"save_path": "/x"}], "save_path": "/old", "z": 1})
    out = s.set_save_path(good, "/old", "/new/é")
    assert s.bdecode(out)[0] == {b"a": [b"save_path", {b"save_path": b"/x"}],
                                 b"save_path": "/new/é".encode(), b"z": 1}
    for blob in (ben({"a": 1}), ben({"save_path": "/other"}), b"junk", good[:-12]):
        with pytest.raises(ValueError):
            s.set_save_path(blob, "/old", "/new")


def test_renamed_folders_take_their_torrents_along(rig: SwitchRig) -> None:
    inner = rig.show / "Set 2-LB-3"                     # a recorded folder inside another
    inner.mkdir()
    (inner / "x.flac").write_bytes(b"inner")
    conn = sqlite3.connect(rig.db)
    conn.execute("INSERT INTO my_collection VALUES (?, 3, 'Set 2-LB-3')", (str(inner),))
    conn.execute("INSERT INTO file_inventory VALUES (2, 'show (LB-00001)/Set 2-LB-3/x.flac')")
    conn.execute("CREATE TABLE entries (lb_number, date_str, location)")
    conn.execute("INSERT INTO entries VALUES (1,'1/2/90','Town'),(3,'1/3/90','City')")
    conn.commit()
    conn.close()
    conn = sqlite3.connect(rig.qbt)
    ih = hashlib.sha1(str(rig.show).encode()).hexdigest()
    blob = conn.execute("SELECT libtorrent_resume_data FROM torrents WHERE torrent_id=?",
                        (ih,)).fetchone()[0]
    files = ["show (LB-00001)/1.flac", "show (LB-00001)/Set 2-LB-3/x.flac"]
    info = {"name": "show (LB-00001)", "piece length": 16, "pieces": b"x" * 40, "files": [
        {"path": f.split("/")[1:], "length": 1} for f in files]}
    conn.execute("UPDATE torrents SET metadata=? WHERE torrent_id=?", (ben({"info": info}), ih))
    conn.commit()
    conn.close()
    rig.copied()
    app = rig.dump(rig.db)
    assert rig.run("switch", "--apply") == 0
    new = f"{rig.new}/LB-Public/1990/1990-01-02 Town (LB-00001)"
    conn = sqlite3.connect(rig.db)
    assert set(conn.execute("SELECT lb_number, disk_path, folder_name FROM my_collection"
                            " WHERE lb_number<>2")) == {
        (1, new, "1990-01-02 Town (LB-00001)"),
        (3, f"{new}/1990-01-03 City (LB-00003)", "1990-01-03 City (LB-00003)")}
    assert {r[0] for r in conn.execute("SELECT rel_path FROM file_inventory WHERE mount_id=4"
                                       " AND rel_path LIKE '1990%'")} == {
        "1990/1990-01-02 Town (LB-00001)/1.flac",
        "1990/1990-01-02 Town (LB-00001)/1990-01-03 City (LB-00003)/x.flac"}
    conn.close()

    def torrent() -> s.Torrent:
        with sqlite3.connect(rig.qbt) as c:
            c.row_factory = sqlite3.Row
            return s._torrent(c.execute("SELECT * FROM torrents WHERE torrent_id=?",
                                        (ih,)).fetchone())

    assert torrent().save_path == f"{rig.new}/LB-Public/1990"
    assert torrent().files == [
        "1990-01-02 Town (LB-00001)/1.flac",
        "1990-01-02 Town (LB-00001)/1990-01-03 City (LB-00003)/x.flac"]
    assert all((rig.new / "LB-Public/1990" / f).exists() for f in torrent().files)
    assert rig.run("rollback", "--apply") == 0
    assert rig.dump(rig.db) == app
    assert torrent().files == files and torrent().save_path == str(rig.show.parent)
    assert s.bdecode(blob)[0] == {k: v for k, v in s.bdecode(
        sqlite3.connect(rig.qbt).execute("SELECT libtorrent_resume_data FROM torrents WHERE"
                                         " torrent_id=?", (ih,)).fetchone()[0])[0].items()
        if k != b"mapped_files"}
