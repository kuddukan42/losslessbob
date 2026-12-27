"""BUG-406: a stale ``*_mychecksums*`` line must not compete with original sidecars.

After a damaged track is replaced, the app-generated sidecar still lists the old
hash. Lookup reported "Incomplete match" for it, and verify let whichever sidecar
sorted last win.
"""

import hashlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from backend import checksum_utils as cu
from backend import db
from backend.routes import pipeline

GOOD, OLD = b"RIFF-good", b"RIFF-damaged"


def _md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def _text(folder: Path) -> str:
    return "\n".join(t for _, t in cu.read_folder_checksums(folder))


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    d = tmp_path / "show"
    (d / "cd1").mkdir(parents=True)
    (d / "cd1" / "t01.wav").write_bytes(GOOD)
    return d


@pytest.mark.parametrize("original", ["a.md5", "zz.md5"])
def test_original_wins_whatever_the_sort_order(folder, original):
    (folder / original).write_text(f"{_md5(GOOD)} *cd1\\t01.wav\n")
    (folder / "show_mychecksums.md5").write_text(f"{_md5(OLD)}  cd1/t01.wav\n")

    assert cu.verify_folder(str(folder))["status"] == "pass"
    assert _md5(OLD) not in _text(folder)
    assert _md5(GOOD) in _text(folder)


def test_bare_name_in_subfolder_sidecar_covers_the_track(folder):
    (folder / "cd1" / "cd1.md5").write_text(f"{_md5(GOOD)} *t01.wav\n")
    (folder / "show_mychecksums_2.md5").write_text(f"{_md5(OLD)}  cd1/t01.wav\n")

    assert _md5(OLD) not in _text(folder)
    assert cu.verify_folder(str(folder))["status"] == "pass"


def test_generated_only_folder_still_works(folder):
    cu.generate_checksums(str(folder))

    assert _md5(GOOD) in _text(folder)
    assert cu.verify_folder(str(folder))["status"] == "pass"


def test_uncovered_track_and_type_are_kept(folder):
    (folder / "t02.flac").write_bytes(b"x")
    (folder / "orig.ffp").write_text(f"t02.flac:{'a' * 32}\n")
    (folder / "show_mychecksums.md5").write_text(
        f"{_md5(b'x')}  t02.flac\n{_md5(GOOD)}  cd1/t01.wav\n")
    (folder / "show_mychecksums.ffp").write_text(f"t02.flac:{'b' * 32}\n")

    text = _text(folder)
    assert _md5(b"x") in text and _md5(GOOD) in text and "a" * 32 in text
    assert "b" * 32 not in text


def test_conflicting_original_is_not_hidden(folder):
    (folder / "orig.md5").write_text(f"{_md5(OLD)} *cd1/t01.wav\n")
    (folder / "show_mychecksums.md5").write_text(f"{_md5(GOOD)}  cd1/t01.wav\n")

    assert cu.verify_folder(str(folder))["status"] == "fail"


def test_pipeline_lookup_never_sees_the_stale_hash(folder, monkeypatch):
    (folder / "orig.md5").write_text(f"{_md5(GOOD)} *cd1/t01.wav\n")
    (folder / "show_mychecksums.md5").write_text(f"{_md5(OLD)}  cd1/t01.wav\n")
    seen = []

    def fake_parse(text):
        seen.append(text)
        return []

    monkeypatch.setattr(pipeline.database, "parse_checksum_text", fake_parse)
    for name in ("get_folder_state", "put_folder_state"):
        assert hasattr(pipeline.database, name)
        monkeypatch.setattr(pipeline.database, name, lambda *a, **k: None)
    row = pipeline._pipeline_process_folder(str(folder), {"lookup"}, force=True)

    assert row["lookup"]["label"] == "Not found"
    assert len(seen) == 1 and _md5(GOOD) in seen[0] and _md5(OLD) not in seen[0]


def test_old_mac_line_endings_reach_the_lookup_parser(folder):
    (folder / "orig.ffp").write_bytes(
        f"a.flac:{'a' * 32}\rb.flac:{'b' * 32}\rc.flac:{'c' * 32}\r".encode())

    parsed = {row[0] for row in db.parse_checksum_text(_text(folder))}
    assert parsed == {"a" * 32, "b" * 32, "c" * 32}
