"""The quick collection check: what it reports, and what it lets pass."""
import os

import pytest

from backend import collection_check as cc
from tools import collection_check as cli


@pytest.fixture
def rig(tmp_path):
    root = tmp_path / "drive"
    show = root / "LB-Public" / "1974" / "Show (LB-00001)"
    show.mkdir(parents=True)
    (root / "LB-Private").mkdir()
    (root / "LB-Private" / "p.flac").write_bytes(b"private")
    for name in ("t1.flac", "t2.flac", "info.txt"):
        (show / name).write_bytes(name.encode() * 10)
    db = tmp_path / "check.db"

    def run(**kw):
        return cc.check(root, db_path=db, **kw)

    run()
    rels = [f"LB-Public/1974/Show (LB-00001)/{n}" for n in ("t1.flac", "t2.flac", "info.txt")]
    with cc.connect(db) as conn:
        for rel in rels:
            conn.execute("UPDATE files SET md5=? WHERE rel=?", (cc._md5(str(root / rel)), rel))
    return root, show, db, run


def _later(path, data=None):
    st = path.stat()
    if data is not None:
        path.write_bytes(data)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 60 * 10**9))


def test_an_untouched_collection_is_quiet_and_unread(rig):
    result = rig[3]()
    assert result["problems"] == [] and result["bytes_read"] == 0 and result["files"] == 4
    assert cli.summary(result) is None


def test_a_missing_file_is_reported_until_it_is_back(rig):
    _root, show, _db, run = rig
    data = (show / "t1.flac").read_bytes()
    stamp = (show / "t1.flac").stat().st_mtime_ns
    (show / "t1.flac").unlink()
    first, second = run(), run()
    assert first["missing"] == second["missing"] == 1
    assert (first["fresh"], second["fresh"]) == (1, 0)
    assert "1 missing" in cli.summary(second)[0]
    (show / "t1.flac").write_bytes(data)
    os.utime(show / "t1.flac", ns=(stamp, stamp))
    assert run()["problems"] == []


def test_changed_content_is_reported_but_a_new_date_is_not(rig):
    _root, show, _db, run = rig
    _later(show / "t1.flac")
    result = run()
    assert result["redated"] == 1 and result["problems"] == []
    _later(show / "t2.flac", b"x" * 70)
    _later(show / "info.txt", b"")
    result = run()
    assert [(p["kind"], p["audio"]) for p in result["problems"]] == [("changed", 1), ("changed", 0)]
    assert run()["changed"] == 2


def test_a_renamed_file_is_moved_not_missing(rig):
    _root, show, _db, run = rig
    (show / "t1.flac").rename(show / "01 Song.flac")
    result = run()
    assert (result["moved"], result["new"], result["missing"]) == (1, 1, 0)
    assert run()["new"] == 0


def test_a_file_too_big_to_read_is_reported_not_passed(rig):
    _root, show, _db, run = rig
    _later(show / "t1.flac")
    assert run(max_read=1)["changed"] == 1
    assert run()["changed"] == 0


def test_problem_notes_may_change(rig):
    _root, show, _db, run = rig
    notes = show / "Local Problems"
    notes.mkdir()
    (notes / "n.txt").write_text("a")
    run()
    _later(notes / "n.txt", b"longer")
    assert run()["problems"] == []
    (notes / "n.txt").unlink()
    assert run()["problems"] == []


def test_accept_takes_the_present_state(rig):
    root, show, db, run = rig
    (show / "t1.flac").unlink()
    _later(show / "t2.flac", b"better")
    rels = [p["rel"] for p in run()["problems"]]
    assert cc.accept([*rels, "LB-Public/none"], root, db) == 2
    assert run()["problems"] == []


def test_an_offline_drive_is_an_error_and_leaves_the_record(rig):
    root, _show, db, run = rig
    (root / "LB-Private" / "p.flac").unlink()
    with pytest.raises(FileNotFoundError):
        run()
    cc.record_failure("drive offline", db)
    assert cc.latest(db)["run"]["status"] == "drive offline"
    with cc.connect(db) as conn:
        assert conn.execute("SELECT count(*) FROM files").fetchone()[0] == 4


def test_the_app_shows_and_accepts(rig, monkeypatch):
    from flask import Flask

    from backend.routes.mounts import bp
    root, show, db, run = rig
    (show / "t1.flac").unlink()
    run()
    real = cc.accept
    monkeypatch.setattr(cc, "latest", lambda _real=cc.latest: _real(db))
    monkeypatch.setattr(cc, "accept", lambda rels: real(rels, root, db))
    app = Flask(__name__)
    app.register_blueprint(bp)
    client = app.test_client()
    body = client.get("/api/collection-check").get_json()
    assert body["run"]["missing"] == 1
    assert client.post("/api/collection-check/accept", json={}).status_code == 400
    rels = [p["rel"] for p in body["problems"]]
    assert client.post("/api/collection-check/accept",
                       json={"rels": rels}).get_json() == {"accepted": 1}
    assert client.get("/api/collection-check").get_json()["problems"] == []
