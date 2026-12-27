"""Same-named tracks on different discs keep their own shntool hash (BUG-407)."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from backend import checksum_utils
from backend.checksum_utils import _pair_shntool_names


def _md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


@pytest.fixture
def two_discs(tmp_path: Path, monkeypatch) -> Path:
    """Two discs that both hold Track01.shn; the fake shntool hashes 'pcm' + content."""
    for disc in ("Disc1", "Disc2"):
        (tmp_path / disc).mkdir()
        (tmp_path / disc / "Track01.shn").write_bytes(disc.encode())
    monkeypatch.setattr(checksum_utils, "_get_shntool_cmd", lambda: "shntool")
    monkeypatch.setattr(checksum_utils, "compute_shntool",
                        lambda p: _md5(b"pcm" + Path(p).read_bytes()))
    return tmp_path


def _lbdir(folder: Path, hashes: dict[str, bytes], discs=("Disc1", "Disc2")) -> str:
    """Write an lbdir with one shntool section per entry of *hashes* (header -> content)."""
    text = "=== md5 for: show\n"
    text += "".join(f"{_md5(d.encode())} *{d}\\Track01.shn\n" for d in discs)
    for header, data in hashes.items():
        text += f"=== shntool md5/hash for: {header}\n{_md5(b'pcm' + data)}  [shntool]  Track01.wav\n"
    path = folder / "LBF-01993-lbdir-show.txt"
    path.write_text(text)
    return str(path)


def _rows(folder: Path, lbdir: str) -> tuple[str, dict]:
    res = checksum_utils.verify_folder_lbdir(str(folder), lbdir)
    return res["status"], {f["filename"]: f for f in res["files"]}


def test_good_tracks_on_two_discs_pass(two_discs):
    lbdir = _lbdir(two_discs, {"show\\Disc1": b"Disc1", "show\\Disc2": b"Disc2"})
    status, rows = _rows(two_discs, lbdir)
    assert status == "pass"
    assert {r["shntool_status"] for r in rows.values()} == {"pass"}


def test_a_wrong_hash_still_fails_on_its_own_disc(two_discs):
    lbdir = _lbdir(two_discs, {"show\\Disc1": b"Disc1", "show\\Disc2": b"other"})
    status, rows = _rows(two_discs, lbdir)
    assert status == "fail"
    assert rows["Disc1/Track01.shn"]["overall"] == "pass"
    assert rows["Disc2/Track01.shn"]["shntool_status"] == "fail"


def test_hash_without_a_disc_is_not_guessed(two_discs):
    status, rows = _rows(two_discs, _lbdir(two_discs, {"show": b"Disc2"}))
    assert status == "pass" and len(rows) == 2
    assert all(r["shntool_expected"] is None for r in rows.values())


def test_wrong_folder_and_symbols_still_pair_when_the_name_is_unique():
    listed = ["Disc1/01 Me & You.shn", "Disc1/02.shn"]
    assert _pair_shntool_names(["Disc9/01_Me___You.shn", "02.shn", "03.shn"], listed) == {
        "Disc9/01_Me___You.shn": "Disc1/01 Me & You.shn", "02.shn": "Disc1/02.shn",
        "03.shn": "03.shn"}


def test_hash_of_an_unlisted_disc_does_not_replace_a_listed_one():
    pairs = _pair_shntool_names(["Disc2/t1.shn", "Disc1/t1.shn"], ["Disc1/t1.shn"])
    assert pairs == {"Disc1/t1.shn": "Disc1/t1.shn", "Disc2/t1.shn": None}
