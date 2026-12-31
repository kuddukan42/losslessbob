"""The wanted-audio list and the 'Local Problems' notes follow the files that arrive."""
import csv
import hashlib

import pytest

from tools import wanted_audio as wa

NOTE = """LB-00007  Show (LB-00007)
LOCAL PROBLEM: our copy differs from LB.

Status:    OPEN, 2026-12-27
Problem:   2 tracks are absent.
Affected:  2 of 9 tracks LB lists
To fix:    Find a copy with LB's MD5 (list below).

What we have
  The other tracks are good.

Tracks needed (LB's MD5, LB's file name)
"""


@pytest.fixture
def rig(tmp_path):
    folder = tmp_path / "Show (LB-00007)"
    (folder / "Local Problems").mkdir(parents=True)
    sums = {n: hashlib.md5(n.encode()).hexdigest() for n in ("a.shn", "b.shn")}
    note = folder / "Local Problems" / "LB-00007 local problem.txt"
    note.write_text(NOTE + "".join(f"  {s}  {n}\n" for n, s in sums.items()), "utf-8-sig")
    lst = tmp_path / "wanted.csv"
    with lst.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["lb", "problem", "folder", "track", "lb_md5", "tuit_rec"])
        w.writerows(["7", "track absent", folder.name, n, s, ""] for n, s in sums.items())

    def run(apply=True):
        return wa.update({7: folder}, lst, tmp_path / "cache.json", apply, "2027-01-02")

    def wanted():
        with lst.open(encoding="utf-8") as fh:
            return [r["track"] for r in csv.DictReader(fh)]

    return folder, note, run, wanted


def test_nothing_arrived_changes_nothing(rig):
    folder, note, run, wanted = rig
    (folder / "a.shn").write_bytes(b"other audio")
    (folder / "b.shn").write_bytes(b"")
    before = note.read_bytes()
    assert run() == {}
    assert wanted() == ["a.shn", "b.shn"] and note.read_bytes() == before


def test_one_then_the_last_track(rig):
    folder, note, run, wanted = rig
    (folder / "renamed.shn").write_bytes(b"a.shn")
    assert run(apply=False) == {7: (1, 1)}
    assert wanted() == ["a.shn", "b.shn"]
    assert run() == {7: (1, 1)}
    text = note.read_text("utf-8-sig")
    assert wanted() == ["b.shn"]
    assert "OPEN, 2027-01-02" in text and "Affected:  1 of 9" in text
    assert "a.shn" not in text and "b.shn" in text

    (folder / "b.shn").write_bytes(b"b.shn")
    assert run() == {7: (1, 0)}
    text = note.read_text("utf-8-sig")
    assert wanted() == [] and "Status:    FIXED, 2027-01-02" in text
    assert "Was:       Find a copy" in text and "What we had" in text


def test_a_fingerprint_match_must_decode(rig, monkeypatch):
    folder, _note, _run, _wanted = rig
    (folder / "x.flac").write_bytes(b"fLaC" + bytes(22) + bytes(range(16)) + b"rest")
    want = {"ffp:" + bytes(range(16)).hex()}
    monkeypatch.setattr(wa, "decodes", lambda _p: False)
    assert wa.arrived(folder, want, {}) == set()
    monkeypatch.setattr(wa, "decodes", lambda _p: True)
    assert wa.arrived(folder, want, {}) == want


def test_an_offline_folder_is_left_alone(rig, tmp_path):
    folder, _note, _run, wanted = rig
    assert wa.update({7: tmp_path / "gone"}, tmp_path / "wanted.csv",
                     tmp_path / "cache.json", True) == {}
    assert wanted() == ["a.shn", "b.shn"]
