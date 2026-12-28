"""Files in an LB folder's ``LB Problems/`` or ``Local Problems/`` are never part of the LB."""
from __future__ import annotations

import hashlib
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from backend import checksum_utils, seed_overlay, torrent_maker, tuit_upload

TRACK = b"RIFF-listed-track"


def _md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


@pytest.fixture(params=["LB Problems", "Local Problems"])
def problems(request) -> str:
    return request.param


@pytest.fixture
def folder(tmp_path: Path, problems: str) -> Path:
    """An LB folder whose evidence holds same-named and same-content files."""
    root = tmp_path / "1994-10-01 Ithaca (LB-09022)"
    ev = root / problems / "LB-09022 1994-10-01 [p]"
    ev.mkdir(parents=True)
    (root / "t01.wav").write_bytes(TRACK)
    (root / "LBF-09022-lbdir-x.txt").write_text(
        f"=== md5 for: x\n{_md5(TRACK)}  t01.wav\n{_md5(b'two')}  t02.wav\n")
    (ev / "t01.wav").write_bytes(b"RIFF-other")
    (ev / "t02.wav").write_bytes(b"two")
    (ev / "a.flac").write_bytes(b"fLaC")
    (ev / "a.shn").write_bytes(b"ajkg")
    (ev / "a.md5").write_text(f"{_md5(b'zzz')}  t09.wav\n")
    (ev / "a.ffp").write_text("t09.flac:00\n")
    (ev / "big note.txt").write_text("evidence " * 50)
    return root


def test_only_that_folder_counts(problems):
    assert checksum_utils.is_problem_evidence(f"{problems}/note.txt")
    assert checksum_utils.is_problem_evidence(f"1978 (LB-01827)/{problems}/x/a.flac")
    assert not checksum_utils.is_problem_evidence(f"CD1/{problems}.txt")
    assert not checksum_utils.is_problem_evidence(f"{problems}.txt")


def test_not_generated_or_verified(folder, problems):
    checksum_utils.generate_checksums(str(folder))
    assert problems not in next(folder.glob("*_mychecksums*.md5")).read_text()
    assert "t09" not in str(checksum_utils.verify_folder(str(folder)))


def test_lbdir_check_does_not_take_evidence_for_a_track(folder, problems):
    lbdir = str(next(folder.glob("LBF-*")))
    res = checksum_utils.verify_folder_lbdir(str(folder), lbdir)
    rows = {f["filename"]: f for f in res["files"]}
    assert not rows["t02.wav"]["on_disk"]
    assert not any(problems in n for n in rows)
    assert not [x for x in checksum_utils.find_extra_files(str(folder), lbdir)["extra"]
                if problems in x]


def test_mode_ignores_evidence(folder):
    (folder / "t.shn").write_bytes(b"ajkg")
    assert checksum_utils.detect_folder_mode(str(folder)) == "shn"


def test_left_out_of_torrents(folder, tmp_path, monkeypatch, problems):
    from torf import Torrent
    monkeypatch.setattr(torrent_maker, "TORRENTS_DIR", tmp_path / "t")
    monkeypatch.setattr(torrent_maker, "fetch_trackers", lambda *a, **k: ["http://x/a"])
    monkeypatch.setattr(torrent_maker, "db", MagicMock())
    out = torrent_maker.make_torrent(9022, str(folder), name="Other name")
    seen = {"f": [str(x) for x in Torrent.read(out["torrent_path"]).files]}
    assert any(x.endswith("t01.wav") for x in seen["f"])
    assert not any(problems in x for x in seen["f"])


def test_left_out_of_overlays_and_uploads(folder, problems):
    index = seed_overlay._index_sources([folder])
    assert "t01.wav" in index and "t02.wav" not in index
    assert tuit_upload.read_sidecars(folder, (".ffp",)) == ""
    info = tuit_upload.find_info_file(folder)
    assert info is None or problems not in str(info)
    assert not tuit_upload._is_payload(folder, folder / problems / "x.flac")


def test_only_our_own_extras_folder_is_left_out(tmp_path, monkeypatch):
    """``extras/`` is our set-aside folder; ``Extras/`` can hold tracks LB lists."""
    from torf import Torrent
    root = tmp_path / "1965-05-09 London (LB-04992)"
    for rel in ("t01.flac", "extras/old.flac", "extras/d1/old2.flac",
                "Extras/t02.flac", "CD1/extras/t03.flac"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(b"fLaC" + rel.encode())
    monkeypatch.setattr(torrent_maker, "TORRENTS_DIR", tmp_path / "t")
    monkeypatch.setattr(torrent_maker, "db", MagicMock())
    out = torrent_maker.make_torrent(4992, root, trackers=["http://x/a"], name="Other name")
    files = Torrent.read(out["torrent_path"]).files
    kept = sorted("/".join(Path(f).parts[1:]) for f in files)
    assert kept == ["CD1/extras/t03.flac", "Extras/t02.flac", "t01.flac"]
    assert sorted(p.relative_to(root).as_posix()
                  for p in tuit_upload.payload_files(root)) == kept
    assert sorted(out["excluded_files"]) == ["extras/d1/old2.flac", "extras/old.flac"]
