"""Pairing files with the paths their lbdir lists."""
import sqlite3

import pytest

from tools import restore_lbdir_paths as r
from tools.fill_info_files import is_own_lbdir


def test_folder_and_name():
    assert r.match({"d1/t01.shn": "a", "d1/t02.shn": "b"},
                   {"t01.shn": "a", "d1/two.shn": "b"}) == {
        "t01.shn": "d1/t01.shn", "d1/two.shn": "d1/t02.shn"}


def test_swapped_names():
    assert r.match({"1.flac": "a", "2.flac": "b"}, {"1.flac": "b", "2.flac": "a"}) == {
        "1.flac": "2.flac", "2.flac": "1.flac"}


def test_equal_files_keep_their_own_name():
    assert r.match({"d1/x.shn": "a", "d1/y.shn": "a"}, {"y.shn": "a", "x.shn": "a"}) == {
        "x.shn": "d1/x.shn", "y.shn": "d1/y.shn"}


@pytest.mark.parametrize("listed", ["Se?or.flac", "Se\ufffdor.flac", "Se±or.flac"])
def test_garbled_name_keeps_the_present_spelling(listed):
    assert r.match({listed: "a"}, {"Señor.flac": "a"}) == {}
    assert r.match({f"d1/{listed}": "a"}, {"Señor.flac": "a"}) == {
        "Señor.flac": "d1/Señor.flac"}


@pytest.mark.parametrize(("listed", "have", "why"), [
    ({"Se?or.flac": "a"}, {"03.flac": "a"}, "garbled"),
    ({"../x.flac": "a"}, {"x.flac": "a"}, "leaves"),
    ({"x.flac": "a"}, {"y.flac": "b"}, "missing"),
    ({"x.shn": "a"}, {"y.shn": "a", "X.shn": "b"}, "unlisted audio"),
    ({"x.txt": "a", "X.txt": "b"}, {"y.txt": "a", "X.txt": "b"}, "taken"),
    ({"d1/x.txt": "a"}, {"x.txt": "a", "D1": "b"}, "file and a folder"),
])
def test_held(listed, have, why):
    with pytest.raises(r.Hold, match=why):
        r.match(listed, have)


@pytest.mark.parametrize(("entry", "new", "why"), [
    ([("h", "show/a", True)], "d1/a", None),
    ([], "d1/a", None),
    ([("h", "show/a", True), ("i", "show/a", True)], "d1/a", None),
    ([("h", "show/a", False)], "d1/a", "incomplete"),
    ([("h", "a", True)], "d1/a", "leave"),
])
def test_torrents(entry, new, why):
    args = ("/m/show", {"a": new}, {"/m/show/a": entry})
    if why:
        with pytest.raises(r.Hold, match=why):
            r.check_torrents(*args)
    else:
        assert r.check_torrents(*args) == ({"a": [(h, "/m/") for h, _, _ in entry]} if entry else {})


def test_leftovers_follow_a_new_folder_spelling():
    assert r.match({"d1/a.shn": "a"}, {"D1/a.shn": "a", "D1/art.jpg": "x"}) == {
        "D1/a.shn": "d1/a.shn", "D1/art.jpg": "d1/art.jpg"}


class FakeQbt:
    def __init__(self, save, names, fail_on=None):
        self.save, self.names, self.fail_on = save, dict.fromkeys(names, 1), fail_on

    def files(self, infohash):
        return self.names

    def rename(self, infohash, old, new):
        if new == self.fail_on:
            return
        (self.save / old).rename(self.save / new)
        del self.names[old]
        self.names[new] = 1


@pytest.fixture
def show(tmp_path, monkeypatch):
    folder = tmp_path / "root" / "show"
    (folder / "D2").mkdir(parents=True)
    for n in ("1", "2", "D2/3", "keep"):
        (folder / n).write_text(n)
    db = tmp_path / "app.db"
    conn = sqlite3.connect(db)
    conn.executescript(f"""CREATE TABLE collection_mounts (id, root_path);
        INSERT INTO collection_mounts VALUES (7, '{tmp_path}/root');
        CREATE TABLE file_inventory (mount_id, rel_path, xxh3, PRIMARY KEY (mount_id, rel_path));
        INSERT INTO file_inventory VALUES (7,'show/1','one'),(7,'show/2','two'),(7,'show/D2/3','3');
        CREATE TABLE pipeline_file_hash (folder_path, rel_path, PRIMARY KEY (folder_path, rel_path));
        INSERT INTO pipeline_file_hash VALUES ('{folder}','D2/3');""")
    conn.close()
    monkeypatch.setattr(r, "AUDIT", tmp_path)
    monkeypatch.setattr(r, "DB", db)
    monkeypatch.setattr(r, "backup", lambda: "none")
    monkeypatch.setattr(r.time, "sleep", lambda s: None)
    return folder


MOVES = {"1": "2", "2": "1", "D2/3": "three"}


def texts(folder):
    return {p.relative_to(folder).as_posix(): p.read_text()
            for p in folder.rglob("*") if p.is_file()}


def inventory():
    conn = sqlite3.connect(r.DB)
    out = dict(conn.execute("SELECT rel_path, xxh3 FROM file_inventory"))
    cache = conn.execute("SELECT rel_path FROM pipeline_file_hash").fetchone()[0]
    conn.close()
    return out, cache


@pytest.mark.parametrize("torrent", [False, True])
def test_apply_and_undo(show, monkeypatch, torrent):
    q = FakeQbt(show.parent, ["show/1", "show/2", "show/D2/3"])
    monkeypatch.setattr(r, "Qbt", lambda: q)
    owner = {k: [("h", f"{show.parent}/")] for k in MOVES} if torrent else {}
    assert r.apply([(1, str(show), MOVES, owner)]) == 0
    assert texts(show) == {"1": "2", "2": "1", "three": "D2/3", "keep": "keep"}
    assert not (show / "D2").exists()
    assert inventory() == ({"show/2": "one", "show/1": "two", "show/three": "3"}, "three")
    if torrent:
        assert set(q.names) == {"show/1", "show/2", "show/three"}
    assert r.undo({1}) == 0
    assert texts(show) == {"1": "1", "2": "2", "D2/3": "D2/3", "keep": "keep"}
    assert inventory() == ({"show/1": "one", "show/2": "two", "show/D2/3": "3"}, "D2/3")


def test_a_failure_puts_the_folder_back(show, monkeypatch):
    q = FakeQbt(show.parent, ["show/1", "show/2", "show/D2/3"], fail_on="show/three")
    monkeypatch.setattr(r, "Qbt", lambda: q)
    before, rows = texts(show), inventory()
    assert r.apply([(1, str(show), MOVES, {k: [("h", f"{show.parent}/")] for k in MOVES})]) == 1
    assert texts(show) == before and inventory() == rows and r.open_steps() == set()
    assert set(q.names) == {"show/1", "show/2", "show/D2/3"}


def test_never_overwrites(show):
    before = texts(show)
    assert r.apply([(1, str(show), {"1": "keep"}, {})]) == 1
    assert texts(show) == before


@pytest.mark.parametrize("cut_after", [1, 2, 3, 4, 5])
def test_undo_after_a_cut_off(show, monkeypatch, cut_after):
    real, n = r.Mover.one, [0]

    def one(self, *a):
        if n[0] == cut_after:
            raise KeyboardInterrupt
        n[0] += 1
        real(self, *a)

    before, rows = texts(show), inventory()
    monkeypatch.setattr(r.Mover, "one", one)
    try:
        r.apply([(1, str(show), MOVES, {})])
    except KeyboardInterrupt:
        assert r.open_steps() == {1}
    monkeypatch.setattr(r.Mover, "one", real)
    assert r.undo({1}) == 0
    assert texts(show) == before and inventory() == rows


def test_undo_when_cut_off_after_the_database_followed(show, monkeypatch):
    before, rows = texts(show), inventory()
    real = r.note

    def note(**e):
        if e["event"] == "done":
            raise KeyboardInterrupt
        real(**e)

    monkeypatch.setattr(r, "note", note)
    with pytest.raises(KeyboardInterrupt):
        r.apply([(1, str(show), MOVES, {})])
    assert r.undo({1}) == 0
    assert texts(show) == before and inventory() == rows


@pytest.mark.parametrize("moves", [
    {"1": "new/1", "2": "1"}, {"2": "1", "1": "new/1"},
    {"1": "2", "2": "D2/3", "D2/3": "1"}, {"D2/3": "1", "2": "D2/3", "1": "2"}])
def test_chains_in_any_order(show, moves):
    before = texts(show)
    want = {moves.get(k, k): v for k, v in before.items()}
    assert r.apply([(1, str(show), moves, {})]) == 0
    assert texts(show) == want
    assert r.undo({1}) == 0
    assert texts(show) == before


def test_undo_still_works_after_a_failed_undo(show, monkeypatch):
    before, rows, real = texts(show), inventory(), r.Mover.one
    assert r.apply([(1, str(show), MOVES, {})]) == 0

    def fail(self, src, dst, key):
        if dst.endswith("D2/3"):
            raise OSError("no")
        real(self, src, dst, key)

    monkeypatch.setattr(r.Mover, "one", fail)
    assert r.undo({1}) == 1
    monkeypatch.setattr(r.Mover, "one", real)
    assert r.undo({1}) == 0
    assert texts(show) == before and inventory() == rows


@pytest.mark.parametrize(("name", "own"), [
    ("LBF-00100-lbdir-bd91-05-02-master.txt", True), ("LBF-00100-xref-00090-lbdir.txt", False),
    ("LBF-00100-XREF-00090-lbdir.txt", False), ("LBF-09427-LBF-00376-lbdir-bd86.txt", False),
    ("LBF-00100-bd91-05-02.txt", False), ("LBF-00462-lbdir-bd88-d2fix-LB-462.shnf.txt", True)])
def test_only_own_lbdirs_count(name, own):
    assert is_own_lbdir(name) is own


def test_unlisted_info_file_steps_aside():
    assert r.match({"x.txt": "a"}, {"LBF-1-x.txt": "a", "x.txt": "mine"}) == {
        "LBF-1-x.txt": "x.txt", "x.txt": "extras/x.txt"}


def test_equal_files_listed_twice_but_present_once():
    assert r.match({"1.shn": "a", "2.shn": "a"}, {"d/1.shn": "a"}) == {"d/1.shn": "1.shn"}


class TwoTorrents(FakeQbt):
    """Both know the same files; the second rename finds the file moved already."""

    def __init__(self, save, names, fail_on=None):
        super().__init__(save, names)
        self.lists, self.fail_two = {h: dict.fromkeys(names, 1) for h in "ab"}, fail_on

    def files(self, infohash):
        return self.lists[infohash]

    def rename(self, infohash, old, new):
        if infohash == "b" and new == self.fail_two:
            return
        if (self.save / old).exists():
            (self.save / old).rename(self.save / new)
        del self.lists[infohash][old]
        self.lists[infohash][new] = 1


@pytest.mark.parametrize("fail_on", [None, "show/three"])
def test_two_torrents_follow(show, monkeypatch, fail_on):
    names = ["show/1", "show/2", "show/D2/3"]
    q = TwoTorrents(show.parent, names, fail_on)
    monkeypatch.setattr(r, "Qbt", lambda: q)
    before, save = texts(show), f"{show.parent}/"
    owner = {k: [("a", save), ("b", save)] for k in MOVES}
    assert r.apply([(1, str(show), MOVES, owner)]) == bool(fail_on)
    if not fail_on:
        assert set(q.lists["a"]) == set(q.lists["b"]) == {"show/1", "show/2", "show/three"}
        assert r.undo({1}) == 0
    assert texts(show) == before
    assert set(q.lists["a"]) == set(q.lists["b"]) == set(names)


def test_stored_md5s_follow_renames(show, monkeypatch):
    monkeypatch.setattr(r, "DRIVE", show.parent)
    assert r.apply([(1, str(show), MOVES, {})]) == 0
    rec, fill = {"show/1": (1, 1, "m1"), "show/2": (1, 1, "m2")}, {f"{show}/D2/3": "m3"}
    r.follow_renames(rec, fill)
    assert rec == {"show/2": (1, 1, "m1"), "show/1": (1, 1, "m2")}
    assert fill == {f"{show}/three": "m3"}
