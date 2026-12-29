"""sidecar_rebuild: missing text files are written again and proved by piece hashes (TODO-376)."""
import hashlib
from pathlib import Path

import pytest

from backend import sidecar_rebuild as sr
from backend.seed_overlay import plan_overlay
from backend.torrent_verify import TorrentInfo

PIECE = 1024


def _torrent(files: list[tuple[str, bytes]]) -> TorrentInfo:
    stream = b"".join(data for _n, data in files)
    pieces = b"".join(hashlib.sha1(stream[i:i + PIECE]).digest()
                      for i in range(0, len(stream), PIECE))
    return TorrentInfo("show", PIECE, pieces, [(f"show/{n}", len(d)) for n, d in files])


@pytest.fixture
def show(tmp_path: Path):
    """A collection folder with two tracks and an lbdir, and a scratch directory."""
    folder, scratch = tmp_path / "LB", tmp_path / "scratch"
    folder.mkdir()
    scratch.mkdir()
    audio = {"t01.flac": b"a" * 3000, "t02.flac": b"b" * 2500}
    for name, data in audio.items():
        (folder / name).write_bytes(data)
    md5 = {n: hashlib.md5(d).hexdigest() for n, d in audio.items()}
    lbdir = "".join(f"{v}  {n}\r\n" for n, v in md5.items())
    (folder / "lbdir.txt").write_bytes(("=== md5 ===\r\n" + lbdir).encode())
    (folder / "info.txt").write_bytes(b"Bob Dylan\r\nToronto\r\n")
    return folder, scratch, audio, md5


def _run(info, folder, scratch, tmp_path):
    plan = plan_overlay(info, folder, tmp_path / "seeds", [])
    rebuilt, _wrong = sr.write_missing(info, plan, folder, [], scratch)
    return len(rebuilt), plan_overlay(info, folder, tmp_path / "seeds", [scratch])


def test_md5_list_and_line_endings_are_rebuilt(show, tmp_path):
    folder, scratch, audio, md5 = show
    wanted = "".join(f"{v} *{n}\n" for n, v in md5.items()).encode()
    info = _torrent([*audio.items(), ("show.md5", wanted), ("notes.txt", b"Bob Dylan\nToronto\n")])
    n, plan = _run(info, folder, scratch, tmp_path)
    assert n == 2 and plan.fetch_bytes == 0
    assert next(scratch.rglob("show.md5")).read_bytes() == wanted


def test_a_guess_the_torrent_rejects_is_not_used(show, tmp_path):
    folder, scratch, audio, md5 = show
    right_size = "".join(f"{v} *{n}\n" for n, v in md5.items()).encode()
    info = _torrent([*audio.items(), ("show.md5", right_size[::-1])])
    n, plan = _run(info, folder, scratch, tmp_path)
    assert n == 0 and plan.fetch_bytes == len(right_size)


def test_neighbours_are_only_accepted_together(show, tmp_path):
    """A picture we lack shares the piece, so the list beside it stays unproved."""
    folder, scratch, audio, md5 = show
    wanted = "".join(f"{v} *{n}\n" for n, v in md5.items()).encode()
    info = _torrent([*audio.items(), ("show.md5", wanted), ("front.jpg", b"j" * 50)])
    assert _run(info, folder, scratch, tmp_path)[0] == 0


def test_list_with_text_files_and_track_names_used_twice(tmp_path):
    """Two discs both have a t01.flac, and the list names the info file as well."""
    folder, scratch = tmp_path / "LB", tmp_path / "scratch"
    scratch.mkdir()
    files = {"d1/t01.flac": b"a" * 3000, "d2/t01.flac": b"b" * 2500, "info.txt": b"Toronto\r\n"}
    for name, data in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
    wanted = "".join(f"{hashlib.md5(d).hexdigest()} *{n}\r\n".replace("/", "\\")
                     for n, d in files.items()).encode()
    info = _torrent([*files.items(), ("all.md5", wanted)])
    n, plan = _run(info, folder, scratch, tmp_path)
    assert n == 1 and plan.fetch_bytes == 0


def test_fingerprint_list_is_read_from_the_flac_headers(tmp_path):
    folder, scratch = tmp_path / "LB", tmp_path / "scratch"
    folder.mkdir()
    scratch.mkdir()
    audio = {f"t0{k}.flac": b"fLaC" + bytes(22) + bytes([k]) * 16 + b"x" * 2000 for k in (1, 2)}
    for name, data in audio.items():
        (folder / name).write_bytes(data)
    wanted = "\n".join(f"{n}:{bytes([int(n[2])]).hex() * 16}" for n in audio).encode()
    n, plan = _run(_torrent([*audio.items(), ("show.ffp", wanted)]), folder, scratch, tmp_path)
    assert n == 1 and plan.fetch_bytes == 0


def test_right_size_but_wrong_content_is_replaced_or_named(show, tmp_path):
    folder, scratch, audio, _md5 = show
    want = b"Bob\nDylan\r\n"                       # mixed line ends, as old files have
    (folder / "notes.txt").write_bytes(b"x" * len(want))
    info = _torrent([*audio.items(), ("notes.txt", want)])
    plan = plan_overlay(info, folder, tmp_path / "seeds", [])
    assert plan.fetch_bytes == 0                  # by size alone it looks complete
    assert sr.write_missing(info, plan, folder, [], scratch) == ({}, [2])
    (folder / "other name.txt").write_bytes(want)
    rebuilt, wrong = sr.write_missing(info, plan, folder, [], scratch)
    assert wrong == [] and rebuilt[2].read_bytes() == want


def test_complete_files_need_nothing(show, tmp_path):
    folder, scratch, audio, _md5 = show
    info = _torrent([*audio.items(), ("info.txt", b"Bob Dylan\r\nToronto\r\n")])
    plan = plan_overlay(info, folder, tmp_path / "seeds", [])
    assert sr.write_missing(info, plan, folder, [], scratch) == ({}, [])
