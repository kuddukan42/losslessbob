"""The info-file fill's write step: checks first, nothing lost."""
import hashlib

import pytest

from tools import fill_info_files as f
from tools.lb_migrate_switch import Torrent


def md5(b: bytes) -> str:
    return hashlib.md5(b).hexdigest()


@pytest.fixture
def lb(tmp_path, monkeypatch):
    drive = tmp_path.resolve() / "drive"
    folder = drive / "LB-Public" / "1999" / "show"
    folder.mkdir(parents=True)
    monkeypatch.setattr(f, "DRIVE", drive)
    src = tmp_path / "src.txt"
    src.write_bytes(b"listed")
    return folder, src


def step(folder, src, action="add", name="d1/info.txt", **kw):
    return f.Step(1, action, "", str(folder), name, md5(b"listed"), str(src), **kw)


def files(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in folder.rglob("*") if p.is_file()}


def test_add(lb):
    f.do_step(step(*lb))
    assert files(lb[0]) == {"d1/info.txt": b"listed"}


def test_add_never_overwrites(lb):
    (lb[0] / "info.txt").write_bytes(b"mine")
    with pytest.raises(ValueError):
        f.do_step(step(*lb, name="info.txt"))
    assert files(lb[0]) == {"info.txt": b"mine"}


def test_replace_keeps_old_and_its_hardlink(lb):
    folder, src = lb
    (folder / "info.txt").write_bytes(b"mine")
    seed = folder.parent / "seed.txt"
    seed.hardlink_to(folder / "info.txt")
    f.do_step(step(folder, src, "replace", "info.txt", aside="extras/info.txt",
                   old_md5=md5(b"mine")))
    assert files(folder) == {"info.txt": b"listed", "extras/info.txt": b"mine"}
    assert seed.read_bytes() == b"mine"


@pytest.mark.parametrize("change", ["source", "present", "aside"])
def test_replace_refuses_when_something_changed(lb, change):
    folder, src = lb
    (folder / "info.txt").write_bytes(b"mine")
    if change == "source":
        src.write_bytes(b"other")
    if change == "aside":
        (folder / "extras").mkdir()
        (folder / "extras/info.txt").write_bytes(b"older")
    before = files(folder)
    with pytest.raises(ValueError):
        f.do_step(step(folder, src, "replace", "info.txt", aside="extras/info.txt",
                       old_md5=md5(b"mine" if change != "present" else b"x")))
    assert files(folder) == before


def test_refuses_to_leave_the_folder(lb):
    with pytest.raises(ValueError):
        f.do_step(step(*lb, name="../info.txt"))
    assert not (lb[0].parent / "info.txt").exists()


class FakeQbt:
    """Moves files as qBittorrent does."""

    def __init__(self, root, name, works=True):
        self.root, self.names, self.works = root, {name: 1}, works

    def files(self, infohash):
        return self.names

    def rename(self, infohash, old, new):
        if self.works:
            (self.root / old).rename(self.root / new)
            self.names = {new: 1}


@pytest.mark.parametrize("works", [True, False])
def test_torrent_follows(lb, monkeypatch, works):
    folder, src = lb
    monkeypatch.setattr(f.time, "sleep", lambda s: None)
    (folder / "info.txt").write_bytes(b"mine")
    q = FakeQbt(folder.parent, "show/info.txt", works)
    s = step(folder, src, "replace", "info.txt", aside="extras/info.txt",
             old_md5=md5(b"mine"), torrent="ab", torrent_file="show/info.txt")
    if works:
        f.do_step(s, q)
        assert files(folder) == {"info.txt": b"listed", "extras/info.txt": b"mine"}
        assert q.names == {"show/extras/info.txt": 1}
    else:
        with pytest.raises(ValueError):
            f.do_step(s, q)
        assert files(folder) == {"info.txt": b"mine"}


def test_torrent_paths(monkeypatch, tmp_path):
    drive = str(f.DRIVE)
    t = Torrent(1, "ab", "show", f"{drive}/LB-Public/1999", "", ["show/A.txt"], ["show/A.txt"],
                [], True)
    seed = Torrent(2, "cd", "x", f"{drive}/TUIT Seeds", "", ["x/a"], ["x/a"], [], True)
    monkeypatch.setattr(f, "read_torrents", lambda db, sources: [t, seed])
    assert dict(f.torrent_paths(tmp_path)) == {
        f"{drive}/lb-public/1999/show/a.txt".replace(drive, drive.lower()):
            [("ab", "show/A.txt", True)]}


def test_variants_cover_line_endings_and_encoding():
    text = "Señor\r\nb"
    assert {"Señor\nb\n".encode("cp1252"), "Señor\nb".encode(), text.encode("utf-8-sig")} <= (
        f.variants(text.encode()))


def test_place(lb):
    folder, src = lb
    m = md5(b"listed")

    def go(name, seeding=None, taken=None):
        s = f.Step(1, "hold", "", str(folder), name, m)
        return f.place(s, str(src), "lbdir", seeding or {}, set() if taken is None else taken)

    assert go("LBF-1-lbdir.txt").action == "add"
    (folder / "x.txt").write_bytes(b"listed")
    assert go("x.txt").reason == "already filled"
    (folder / "y.txt").write_bytes(b"mine")
    s = go("y.txt")
    assert (s.action, s.aside, s.old_md5) == ("replace", "extras/y.txt", md5(b"mine"))
    f.do_step(s)
    assert files(folder)["y.txt"] == b"listed" and files(folder)["extras/y.txt"] == b"mine"
    (folder / "z.txt").write_bytes(b"mine")
    key = f"{folder}/z.txt".lower()
    assert go("z.txt", {key: [("a", "show/z.txt", True), ("b", "show/z.txt", True)]}).action == "hold"
    assert go("z.txt", {key: [("a", "show/z.txt", True)]}).torrent == "a"
    assert go("new.txt", taken={f"{folder}/new.txt".lower()}).action == "hold"


def test_is_junk() -> None:
    from tools.fill_info_files import is_junk

    for name in ("d1/TRACK01.SKT", "bd2001-03-23d1skt.zip", "art\\Thumbs.db", ".DS_Store",
                 "x - Shortcut.lnk", "~uTorrentPartFile_2D3B01CA.dat", "cd1/Track 01.mkw"):
        assert is_junk(name), name
    for name in ("d1.log", "front.jpg", "info.txt", "disc.m3u", "verify.bat", "art.zip", "a.md5"):
        assert not is_junk(name), name
