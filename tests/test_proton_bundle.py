"""Tests for backend/proton_bundle.py and /api/proton/* (pasted LBs -> Drive bundle).

No real uploader is run: PDUPLOAD_SH / PDUPLOAD_GUI_SH point at stub scripts in a
temp dir that record their argv. Collection folders are temp dirs, and the test
asserts they are byte-for-byte unchanged afterwards.
"""
import os
import stat
import subprocess
import tempfile
import time
from pathlib import Path

import backend.db as db
import backend.paths as _paths
import backend.proton_bundle as pb
from backend.db_queue import get_write_queue


def _make_db():
    tmp_dir = tempfile.mkdtemp(prefix="lb_proton_test_")
    db_path = os.path.join(tmp_dir, "test.db")
    _paths.DATA_DIR = type(_paths.DATA_DIR)(tmp_dir)
    db.init_db(db_path)
    return db_path, tmp_dir


class _AppClient:
    """create_app() wired to a temp DB (mirrors tests/test_ab_clips.py)."""

    def __init__(self, db_path):
        self.db_path = db_path

    def __enter__(self):
        self._orig = (_paths.DB_PATH, getattr(db, "DB_PATH", None))
        _paths.DB_PATH = self.db_path
        db.DB_PATH = self.db_path
        from backend.app import create_app

        return create_app().test_client()

    def __exit__(self, *exc):
        _paths.DB_PATH = self._orig[0]
        if self._orig[1] is not None:
            db.DB_PATH = self._orig[1]


def _stub(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _seed(tmp: str) -> dict[int, Path]:
    """LB 101 public, 102 private, 103 folder missing; 104 not in collection."""
    folders = {}
    for lb in (101, 102):
        d = Path(tmp) / "coll" / f"show {lb}"
        d.mkdir(parents=True)
        (d / "01.flac").write_bytes(b"x" * (1000 + lb))
        (d / f"LB-{lb:05d}.lbdir").write_text("md5")
        folders[lb] = d
    rows = [(101, "public", str(folders[101])), (102, "private", str(folders[102])),
            (103, "public", str(Path(tmp) / "coll" / "gone"))]

    def _run(c):
        for lb, status, path in rows:
            c.execute("INSERT OR IGNORE INTO entries(lb_number) VALUES (?)", (lb,))
            c.execute("INSERT INTO lb_master(lb_number, lb_status) VALUES (?,?)", (lb, status))
            c.execute("INSERT INTO my_collection(lb_number, folder_name, disk_path) "
                      "VALUES (?,?,?)", (lb, Path(path).name, path))
        c.execute("INSERT INTO lb_master(lb_number, lb_status) VALUES (104,'public')")

    get_write_queue().execute(_run)
    return folders


def _snapshot(root: Path) -> dict[str, tuple[int, float]]:
    return {str(p): (p.stat().st_size, p.stat().st_mtime) for p in root.rglob("*")}


def test_parse_lb_list():
    lbs, unmatched = pb.parse_lb_list(
        "LB-00101, lb102\n103; 104\n"
        "1958-xx-xx Pre-Columbia Volume 1 to 4 (LB-07837).torrent (downloaded 90%)\n"
        "bd_ten of swords_lb3286-2.torrent\nbd_ten of swords_lb3286.torrent\n"
        "bd1960-xx-xx-LB-6624_CrossingTheGreatDivide-gbs4.flacf.torrent\n"
        "Carnegie Hall LK upgrade LB 2892.torrent\n"
        "Candy Man Live 2019 Web 16bit Eichbaum LB-15037.torrent\n"
        "Hollow Horn Outtakes Vol 5 LB-2909-xref-331.torrent\n"
        "Vol 2 Like Marlon Brando LB-4916-xef-300.torrent\n"
        "Bob Dylan 1962-12-xx (Unidentified Folkclub, New York).torrent\n"
        "dolb12 hello 5\n\n0\n"
    )
    assert lbs == [101, 102, 103, 104, 7837, 3286, 6624, 2892, 15037, 2909, 4916]
    assert unmatched == [
        "Bob Dylan 1962-12-xx (Unidentified Folkclub, New York).torrent",
        "dolb12 hello 5", "0",
    ]


def test_parse_bare_number_lines():
    lbs, unmatched = pb.parse_lb_list("103; 104\n105 106,107")
    assert lbs == [103, 104, 105, 106, 107] and unmatched == []


def test_clean_name():
    assert pb.clean_name("a/b\\c") == "a b c"
    assert pb.clean_name("..") == ""
    assert len(pb.clean_name("x" * 500)) == pb.MAX_NAME_LEN


def test_resolve_and_bundle_end_to_end(monkeypatch):
    db_path, tmp = _make_db()
    with _AppClient(db_path) as client:
        folders = _seed(tmp)
        before = _snapshot(Path(tmp) / "coll")

        argv_log = Path(tmp) / "argv.log"
        gui = Path(tmp) / "pd" / "nemo" / "pdupload-gui.sh"
        sh = Path(tmp) / "pd" / "pdupload.sh"
        _stub(gui, f'printf "%s\\n" "$@" > "{argv_log}"\nexit 0\n')
        _stub(sh, 'echo "https://drive.proton.me/urls/ABC123#key456"\n')
        monkeypatch.setattr(pb, "PDUPLOAD_DIR", Path(tmp) / "pd")
        monkeypatch.setattr(pb, "PDUPLOAD_GUI_SH", gui)
        monkeypatch.setattr(pb, "PDUPLOAD_SH", sh)

        r = client.post("/api/proton/resolve", json={"text": "101 102 103 104"})
        data = r.get_json()
        by_lb = {i["lb_number"]: i for i in data["items"]}
        assert by_lb[101]["ok"] and by_lb[101]["bytes"] > 1000
        assert by_lb[102]["reason"] == "not_public"
        assert by_lb[103]["reason"] == "folder_missing"
        assert by_lb[104]["reason"] == "not_in_collection"
        assert data["ok_count"] == 1

        r = client.post("/api/proton/resolve",
                        json={"text": "101 102", "include_private": True})
        assert r.get_json()["ok_count"] == 2

        r = client.post("/api/proton/bundle", json={
            "text": "101 102 104", "name": "My/Bundle", "include_private": True,
            "expiry": "7d",
        })
        assert r.status_code == 202, r.get_json()
        body = r.get_json()
        assert body["remote_path"] == f"{pb.PROTON_REMOTE_ROOT}/My Bundle"
        assert body["count"] == 2

        for _ in range(100):
            rows = client.get("/api/proton/bundles").get_json()
            if rows and rows[0]["status"] not in ("uploading", "checking", "sharing"):
                break
            time.sleep(0.05)
        row = rows[0]
        assert row["status"] == "done", row
        assert row["share_url"] == "https://drive.proton.me/urls/ABC123#key456"
        assert row["lb_numbers"] == "101,102"

        argv = argv_log.read_text().splitlines()
        assert argv == ["upload", body["remote_path"], str(folders[101]), str(folders[102])]
        assert _snapshot(Path(tmp) / "coll") == before


def test_bundle_refuses_empty_and_bad_expiry(monkeypatch):
    db_path, tmp = _make_db()
    with _AppClient(db_path) as client:
        _seed(tmp)
        r = client.post("/api/proton/bundle", json={"text": "104"})
        assert r.status_code == 400
        r = client.post("/api/proton/bundle", json={"text": "101", "expiry": "1y"})
        assert r.status_code == 400


def test_upload_failure_records_status(monkeypatch):
    db_path, tmp = _make_db()
    with _AppClient(db_path) as client:
        _seed(tmp)
        gui = Path(tmp) / "pd" / "nemo" / "pdupload-gui.sh"
        sh = Path(tmp) / "pd" / "pdupload.sh"
        logs = Path(tmp) / "pd" / "logs"
        logs.mkdir(parents=True)
        (logs / "gui-old.log").write_text("EOLD: not this run\n")
        _stub(gui, f"""printf '\\033[1;90mDEBUG x\\033[0m\\nEIO: i/o error, read\\n' \\
> "{logs}/gui-new.log"
: > "{logs}/gui-new.log.window"
echo "boom" >&2
exit 1
""")
        _stub(sh, "exit 1\n")
        monkeypatch.setattr(pb, "PDUPLOAD_DIR", Path(tmp) / "pd")
        monkeypatch.setattr(pb, "PDUPLOAD_GUI_SH", gui)
        monkeypatch.setattr(pb, "PDUPLOAD_SH", sh)
        monkeypatch.setattr(pb, "PDUPLOAD_LOG_DIR", logs)
        assert client.post("/api/proton/bundle", json={"text": "101"}).status_code == 202
        for _ in range(100):
            rows = client.get("/api/proton/bundles").get_json()
            if rows[0]["status"] not in ("uploading", "checking"):
                break
            time.sleep(0.05)
        assert rows[0]["status"] == "failed"
        assert rows[0]["share_url"] is None
        assert rows[0]["log_path"] == str(logs / "gui-new.log")
        assert rows[0]["error"] == "upload exit 1: EIO: i/o error, read"


def test_log_error_reads_cli_error_line():
    """The CLI's own `error:` line (an unhandled rejection) is what gets recorded."""
    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp) / "gui-x.log"
        log.write_text(
            "2026-12-06T01:10:49Z DEBUG [cli] Disposing events manager\n"
            "error: Image: unrecognised format (expected JPEG, PNG)\n"
            ' code: "ERR_IMAGE_UNKNOWN_FORMAT"\n'
        )
        assert pb._log_error(str(log)) == "error: Image: unrecognised format (expected JPEG, PNG)"


def test_upload_skips_thumbnails(monkeypatch):
    """Bundle uploads always ask the launcher to skip Drive thumbnails."""
    seen = {}

    def _run(cmd, **kw):
        seen["env"] = kw.get("env") or {}
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(pb.subprocess, "run", _run)
    assert pb._upload("/my-files/x", ["/a"])[0] == 0
    assert seen["env"].get("PD_SKIP_THUMBNAILS") == "1"


def test_ensure_columns_adds_log_path_to_old_table():
    db_path, _tmp = _make_db()
    with _AppClient(db_path):
        def _drop(c):
            c.execute("DROP TABLE proton_bundles")
            c.execute("CREATE TABLE proton_bundles (id INTEGER PRIMARY KEY, name TEXT)")

        get_write_queue().execute(_drop)
        pb.ensure_columns()
        pb.ensure_columns()
        cols = {r[1] for r in db.get_connection().execute(
            "PRAGMA table_info(proton_bundles)").fetchall()}
        assert "log_path" in cols


def test_unreadable_file_is_skipped_and_folder_marked_incomplete(monkeypatch):
    db_path, tmp = _make_db()
    with _AppClient(db_path) as client:
        folders = _seed(tmp)
        f101 = folders[101]
        (f101 / "cd2").mkdir()
        (f101 / "cd2" / "01.flac").write_bytes(b"ok")
        bad_top = f101 / "02.flac"
        bad_sub = f101 / "cd2" / "02.flac"
        for b in (bad_top, bad_sub):
            b.write_bytes(b"x")
            b.chmod(0)
        before = _snapshot(Path(tmp) / "coll")
        try:
            argv_log = Path(tmp) / "argv.log"
            gui = Path(tmp) / "pd" / "nemo" / "pdupload-gui.sh"
            sh = Path(tmp) / "pd" / "pdupload.sh"
            _stub(gui, f'echo "$*" >> "{argv_log}"\nexit 0\n')
            _stub(sh, 'echo "https://drive.proton.me/urls/ABC123#key456"\n')
            monkeypatch.setattr(pb, "PDUPLOAD_DIR", Path(tmp) / "pd")
            monkeypatch.setattr(pb, "PDUPLOAD_GUI_SH", gui)
            monkeypatch.setattr(pb, "PDUPLOAD_SH", sh)
            r = client.post("/api/proton/bundle", json={
                "text": "101 102", "name": "B", "include_private": True})
            assert r.status_code == 202
            for _ in range(100):
                row = client.get("/api/proton/bundles").get_json()[0]
                if row["status"] not in ("uploading", "checking", "sharing"):
                    break
                time.sleep(0.05)
            assert row["status"] == "incomplete", row
            assert row["share_url"]
            assert "2 unreadable file(s) skipped in 1 folder(s)" in row["error"]

            remote = f"{pb.PROTON_REMOTE_ROOT}/B"
            inc = f"{remote}/show 101{pb.INCOMPLETE_SUFFIX}"
            calls = argv_log.read_text().splitlines()
            assert calls[0] == f"upload {remote} {folders[102]}"
            note = Path(tmp) / "proton_bundles" / str(row["id"]) / "1" / pb.INCOMPLETE_NOTE
            assert calls[1] == (f"upload {inc} {f101 / '01.flac'} {f101 / 'LB-00101.lbdir'} "
                                f"{note}")
            assert calls[2] == f"upload {inc}/cd2 {f101 / 'cd2' / '01.flac'}"
            text = note.read_text()
            assert "02.flac" in text and "cd2/02.flac" in text
        finally:
            for b in (bad_top, bad_sub):
                b.chmod(0o644)
        assert _snapshot(Path(tmp) / "coll") == before
