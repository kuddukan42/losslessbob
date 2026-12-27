"""Tests for the copy and verify steps of the LB move; only tmp_path is touched."""
from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

from tools import lb_migrate as m
from tools import lb_migrate_copy as c


class Rig:
    """Two old drives and a new one in tmp_path."""

    def __init__(self, tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.d1, self.d2, self.new, self.out = (tmp / n for n in ("D1", "D2", "NEW", "out"))
        self.db = tmp / "t.db"
        self.show = self.d1 / "Concerts/show (LB-00001)"
        self.seed = self.d1 / "TUIT Seeds/show"
        self.other = self.d2 / "Concerts/other (LB-00002)"
        self.orphan = self.d1 / "TUIT Seeds/other"
        self.twin = self.d1 / "WTRF Seeds/other"
        for d in (self.show, self.seed, self.other, self.orphan, self.twin, self.new):
            d.mkdir(parents=True)
        (self.show / "1.flac").write_bytes(b"a" * 1000)
        os.utime(self.show / "1.flac", (1_000_000, 1_000_000))
        os.link(self.show / "1.flac", self.seed / "1.flac")
        (self.other / "1.flac").write_bytes(b"b" * 500)
        (self.other / "2.flac").write_bytes(b"c" * 600)
        (self.orphan / "1.flac").write_bytes(b"b" * 500)      # same bytes
        (self.orphan / "2.flac").write_bytes(b"X" * 600)      # same size, other bytes
        for n in ("1.flac", "2.flac"):
            os.link(self.orphan / n, self.twin / n)
        conn = sqlite3.connect(self.db)
        conn.execute("CREATE TABLE my_collection (disk_path TEXT, lb_number INT,"
                     " folder_name TEXT)")
        for t in ("tuit", "wtrf"):
            conn.execute(f"CREATE TABLE {t}_downloads (seed_folder TEXT, lb_number INT)")
        conn.executemany("INSERT INTO my_collection VALUES (?,?,?)",
                         [(str(self.show), 1, self.show.name),
                          (str(self.other), 2, self.other.name)])
        conn.executemany("INSERT INTO tuit_downloads VALUES (?,?)",
                         [(str(self.seed), 1), (str(self.orphan), 2)])
        conn.execute("INSERT INTO wtrf_downloads VALUES (?,2)", (str(self.twin),))
        conn.commit()
        monkeypatch.setattr(m, "RELINK_MIN", 100)
        monkeypatch.setattr(m, "HEADROOM", 0)
        monkeypatch.setattr(m, "qbt_torrents", lambda: self.torrents)
        self.torrents: list[dict] = []
        mounts = {os.fsencode(p) for p in (self.d1, self.d2, self.new)}
        monkeypatch.setattr(c.os.path, "ismount", lambda p: os.fsencode(p) in mounts)
        # tmp_path is one filesystem, so give the new drive a device of its own.
        real = os.stat

        def fake(p, *a, **k):
            st = real(p, *a, **k)
            if not isinstance(p, int) and os.fsencode(p) == os.fsencode(self.new):
                return os.stat_result((*st[:2], st.st_dev + 1, *st[3:10]))
            return st

        monkeypatch.setattr(c.os, "stat", fake)

    def run(self, cmd: str, *extra: str) -> int:
        args = [cmd, "--dest", str(self.new), "--out", str(self.out), "--db", str(self.db),
                *extra]
        if cmd != "verify":
            args += ["--source", str(self.d1), "--source", str(self.d2)]
        return m.main(args)

    def old_drives(self) -> dict[str, tuple]:
        return {str(p): (p.lstat().st_ino, p.lstat().st_mtime_ns, p.lstat().st_nlink,
                         p.read_bytes() if p.is_file() else b"")
                for d in (self.d1, self.d2) for p in d.rglob("*")}


@pytest.fixture
def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Rig:
    return Rig(tmp_path, monkeypatch)


def test_dry_run_writes_nothing(rig: Rig) -> None:
    assert rig.run("copy") == 0
    assert not list(rig.new.iterdir()) and not (rig.out / "copy_state.db").exists()


def test_copy_keeps_links_links_true_duplicates_and_copies_the_rest(rig: Rig) -> None:
    before = rig.old_drives()
    assert rig.run("copy", "--apply") == 0
    assert rig.old_drives() == before
    n = rig.new
    show, seed = n / "LB-Public/show (LB-00001)/1.flac", n / "TUIT Seeds/show/1.flac"
    assert show.samefile(seed) and show.read_bytes() == b"a" * 1000
    assert show.stat().st_mtime == 1_000_000
    other = n / "LB-Public/other (LB-00002)"
    for overlay in (n / "TUIT Seeds/other", n / "WTRF Seeds/other"):
        assert (overlay / "1.flac").samefile(other / "1.flac")
        assert (overlay / "2.flac").read_bytes() == b"X" * 600
    assert (n / "TUIT Seeds/other/2.flac").samefile(n / "WTRF Seeds/other/2.flac")
    assert (other / "2.flac").read_bytes() == b"c" * 600
    assert not (n / c.WORK_DIR).exists()
    assert rig.run("verify") == 0


def test_unfinished_torrent_never_shares_the_collection_file(rig: Rig) -> None:
    rig.torrents = [{"hash": "h", "name": "other", "state": "stoppedDL", "progress": 0.5,
                     "save_path": str(rig.orphan.parent), "content_path": str(rig.orphan)}]
    assert rig.run("copy", "--apply") == 0
    assert not (rig.new / "TUIT Seeds/other/1.flac").samefile(
        rig.new / "LB-Public/other (LB-00002)/1.flac")


def test_file_already_on_new_drive_is_never_touched(rig: Rig) -> None:
    mine = rig.new / "LB-Public/other (LB-00002)/1.flac"
    mine.parent.mkdir(parents=True)
    mine.write_bytes(b"not yours")
    for _ in range(2):          # a second try must not adopt it
        assert rig.run("copy", "--apply") == 1
        assert mine.read_bytes() == b"not yours"
        assert [p for p in rig.new.rglob("*") if p.is_file()] == [mine]


def test_interrupted_copy_resumes_without_recopying(rig: Rig, monkeypatch) -> None:
    real, calls = c.Copier.copy, []

    def once(self, row, tick):
        if calls:
            raise KeyboardInterrupt
        calls.append(row["rel"])
        real(self, row, tick)

    monkeypatch.setattr(c.Copier, "copy", once)
    assert rig.run("copy", "--apply") == 130
    assert rig.run("verify") == 1
    redo = []
    monkeypatch.setattr(c.Copier, "copy",
                        lambda self, row, tick: (redo.append(row["rel"]), real(self, row, tick)))
    assert rig.run("copy", "--apply") == 0
    assert calls[0] not in redo and rig.run("verify") == 0
    redo.clear()
    assert rig.run("copy", "--apply") == 0 and not redo


def test_damaged_copy_is_found_and_replaced(rig: Rig) -> None:
    assert rig.run("copy", "--apply") == 0
    bad = rig.new / "LB-Public/other (LB-00002)/1.flac"
    bad.write_bytes(b"z" * 500)
    assert rig.run("verify") == 1
    assert rig.run("copy", "--apply") == 0 and rig.run("verify") == 0
    assert bad.read_bytes() == b"b" * 500
    assert bad.samefile(rig.new / "WTRF Seeds/other/1.flac")


def test_unreadable_source_is_reported_and_the_rest_copied(rig: Rig, monkeypatch) -> None:
    import builtins
    real = open
    victim = os.fsencode(rig.other / "1.flac")

    def flaky(p, *a, **k):
        if p == victim:
            raise OSError(5, "Input/output error")
        return real(p, *a, **k)

    monkeypatch.setattr(builtins, "open", flaky)
    assert rig.run("copy", "--apply") == 1
    assert not (rig.new / "LB-Public/other (LB-00002)/1.flac").exists()
    # The overlay's own copy still gets through.
    assert (rig.new / "TUIT Seeds/other/1.flac").read_bytes() == b"b" * 500
    monkeypatch.undo()


@pytest.mark.parametrize(("placed", "good"), [(b"b" * 500, True), (b"z" * 500, False)])
def test_replacement_for_an_unreadable_file_needs_lbs_checksum(
        rig: Rig, monkeypatch, placed: bytes, good: bool) -> None:
    import builtins
    real, victim = open, os.fsencode(rig.other / "1.flac")

    def flaky(p, *a, **k):
        if p == victim:
            raise OSError(5, "Input/output error")
        return real(p, *a, **k)

    conn = sqlite3.connect(rig.db)
    conn.execute("CREATE TABLE checksums (checksum TEXT, filename TEXT, chk_type TEXT)")
    conn.execute("INSERT INTO checksums VALUES (?,'1.flac','m')",
                 (hashlib.md5(b"b" * 500).hexdigest(),))
    conn.commit()
    monkeypatch.setattr(builtins, "open", flaky)
    assert rig.run("copy", "--apply") == 1
    mine = rig.new / "LB-Public/other (LB-00002)/1.flac"
    mine.write_bytes(placed)
    assert rig.run("verify") == (0 if good else 1)
    # A later copy neither replaces it nor trips over it.
    assert rig.run("copy", "--apply") == (0 if good else 1)
    assert mine.read_bytes() == placed
    assert rig.run("verify") == (0 if good else 1)


def test_verify_reports_incomplete_when_a_file_is_missing(rig: Rig) -> None:
    assert rig.run("copy", "--apply") == 0
    (rig.new / "LB-Public/show (LB-00001)/1.flac").unlink()
    assert rig.run("verify") == 1


def test_changed_original_is_copied_again(rig: Rig) -> None:
    assert rig.run("copy", "--apply") == 0
    (rig.show / "1.flac").write_bytes(b"n" * 1000)
    assert rig.run("copy", "--apply") == 0
    assert (rig.new / "TUIT Seeds/show/1.flac").read_bytes() == b"n" * 1000
    assert rig.run("verify") == 0


def test_chosen_drive_is_copied_first(rig: Rig, monkeypatch) -> None:
    real, seen = c.Copier.copy, []
    monkeypatch.setattr(c.Copier, "copy",
                        lambda self, row, tick: (seen.append(row["src"]), real(self, row, tick)))
    assert rig.run("copy", "--apply", "--first", str(rig.d2)) == 0
    assert os.fsencode(rig.d2) in seen[0] and os.fsencode(rig.d1) in seen[2]


@pytest.mark.skipif(not shutil.which("flac"), reason="needs flac")
def test_check_finds_damage_and_the_good_seed_copy(rig: Rig) -> None:
    raw = os.urandom(40_000)
    wav = rig.out.parent / "t.raw"
    wav.write_bytes(raw)
    good = rig.out.parent / "good.flac"
    subprocess.run(["flac", "-s", "--force-raw-format", "--endian=little", "--sign=signed",
                    "--channels=2", "--bps=16", "--sample-rate=44100", "-o", good, wav],
                   check=True)
    audio = good.read_bytes()
    cut = audio[:-9000] + bytes(9000)
    shutil.copy(good, rig.show / "fine.flac")             # unlisted, decodes
    (rig.other / "1.flac").write_bytes(b"junk" * 100)     # the DYLAN2 kind of damage
    (rig.other / "2.flac").write_bytes(cut)               # right header, broken inside
    (rig.other / "3.shn").write_bytes(b"ajkg" + b"x" * 50)
    (rig.show / "1.flac").write_bytes(b"listed by LB")    # known MD5: never decoded
    for f in (*rig.orphan.iterdir(), *rig.twin.iterdir()):
        f.unlink()
    (rig.orphan / "2.flac").write_bytes(audio)
    conn = sqlite3.connect(rig.db)
    conn.execute("CREATE TABLE checksums (checksum TEXT, lb_number INT, chk_type TEXT)")
    conn.executemany("INSERT INTO checksums VALUES (?,?,'m')", [
        (hashlib.md5(b"listed by LB").hexdigest().upper(), 1),
        (hashlib.md5(audio).hexdigest(), 2)])
    conn.commit()
    assert rig.run("copy", "--apply") == 0 and rig.run("verify") == 0
    assert rig.run("check") == 1
    state = sqlite3.connect(rig.out / "copy_state.db")
    got = {os.path.basename(os.fsdecode(r)): a for r, a in state.execute(
        "SELECT rel, audio FROM files") if r.startswith(b"LB-Public/")}
    report = (rig.out / "damaged.csv").read_text().splitlines()[1:]
    assert len(report) == 2 and got["3.shn"] == "unconfirmed" and got["fine.flac"] == "good"
    assert all(",2,LB-Public/other (LB-00002)/" in r and "TUIT Seeds/other/2.flac" in r
               for r in report)
    assert rig.run("check") == 1                          # resumes, same answer


def test_trial_moves_one_lb_and_the_full_copy_keeps_it(rig: Rig, monkeypatch, capsys) -> None:
    assert rig.run("copy", "--apply", "--lb", "2") == 0
    assert not (rig.new / "LB-Public/show (LB-00001)").exists()
    other = rig.new / "LB-Public/other (LB-00002)"
    assert (rig.new / "TUIT Seeds/other/1.flac").samefile(other / "1.flac")
    assert (rig.out / "trial/plan.json").exists() and not (rig.out / "plan.json").exists()
    assert rig.run("verify") == 0
    capsys.readouterr()
    assert rig.run("copy") == 0
    assert "not ours: 0\n" in capsys.readouterr().out
    real, done = c.Copier.copy, []
    monkeypatch.setattr(c.Copier, "copy",
                        lambda self, row, tick: (done.append(row["rel"]), real(self, row, tick)))
    assert rig.run("copy", "--apply") == 0
    assert done == [b"LB-Public/show (LB-00001)/1.flac"]
    assert rig.run("verify") == 0


def test_trial_of_an_unknown_lb_stops(rig: Rig) -> None:
    assert rig.run("copy", "--apply", "--lb", "99") == 1
    assert not list(rig.new.iterdir())


@pytest.mark.parametrize(("rel", "junk"), [
    (b"LB-Public/1987/x (LB-05608)/__MACOSX/y/._d1t01.flac", True),
    (b"LB-Public/1987/x (LB-05608)/._d1t01.flac", True),
    (b"LB-Public/1987/x (LB-05608)/d1t01.flac", False),
    (b"LB-Public/1987/x (LB-05608)/a._d1t01.flac", False),
])
def test_mac_junk(rel: bytes, junk: bool) -> None:
    """macOS metadata is skipped by the audio check; real tracks are not."""
    assert c.mac_junk(rel) is junk


@pytest.mark.parametrize(("path", "want"), [
    ("d5/t01.flac", None),                          # LB's own track
    ("d4/t01.flac", "xref only"),                   # listed, but only as an xref
    ("renamed.flac", None),                         # unknown: may be a listed track renamed
    ("extras/d5/t01.flac", "extras folder"),        # set aside, even with a listed name
    ("extras/bonus.flac", None),                    # the set's own extras folder
])
def test_ignore_reason(path: str, want: str | None) -> None:
    """Only the LB's own tracks, and files LB does not know, are checked for damage."""
    listed = {(1, "d5/t01.flac"): True, (1, "d4/t01.flac"): False, (1, "extras/bonus.flac"): True}
    rel = f"LB-Public/1975/show (LB-00001)/{path}".encode()
    assert c.ignore_reason(rel, 1, listed) == want


def test_check_leaves_out_extras_and_xref_tracks(rig: Rig) -> None:
    """Broken files outside the LB's own list are marked ignored, not damaged."""
    (rig.show / "extras").mkdir()
    (rig.show / "extras" / "old.flac").write_bytes(b"junk")
    (rig.show / "x.flac").write_bytes(b"junk")
    (rig.show / "._1.flac").write_bytes(b"junk")
    (rig.show / "1.flac").write_bytes(b"listed")
    for f in (*rig.other.iterdir(), *rig.orphan.iterdir(), *rig.twin.iterdir()):
        f.unlink()
    conn = sqlite3.connect(rig.db)
    conn.execute("CREATE TABLE checksums (checksum TEXT, lb_number INT, chk_type TEXT,"
                 " filename TEXT, xref INT)")
    conn.executemany("INSERT INTO checksums VALUES (?,1,'m',?,?)", [
        (hashlib.md5(b"listed").hexdigest(), "1.flac", 0), ("0" * 32, "x.flac", 7)])
    conn.commit()
    assert rig.run("copy", "--apply") == 0
    state = sqlite3.connect(rig.out / "copy_state.db")
    state.execute("UPDATE files SET audio='damaged: old verdict'"
                  " WHERE CAST(rel AS TEXT) LIKE '%x.flac' OR CAST(rel AS TEXT) LIKE '%/._1.flac'")
    state.commit()
    rig.run("check")
    got = {os.path.basename(os.fsdecode(r)): a for r, a in state.execute(
        "SELECT rel, audio FROM files WHERE CAST(rel AS TEXT) LIKE 'LB-Public/show%'")}
    assert got["old.flac"] == "ignored: extras folder" and got["x.flac"] == "ignored: xref only"
    assert got["._1.flac"] == "ignored: mac metadata"
    assert "show (LB-00001)" not in (rig.out / "damaged.csv").read_text()
