"""Regression tests for the data and stability findings of the 2026-11-15 code review."""
from __future__ import annotations

import errno
import io
import os
import sqlite3
import threading
import time
from pathlib import Path

import pytest

import backend.db as db
from backend import checksum_utils, db_restore, filer, paths, scheduler, sharing, spectro_worker
from backend.db_queue import DatabaseWriteQueue, WriteQueueTimeout

# ── D1: master import maps columns by name ───────────────────────────────────


def test_master_import_maps_columns_by_name():
    conn = sqlite3.connect(":memory:")
    conn.execute("ATTACH ':memory:' AS incoming")
    conn.execute('CREATE TABLE main.t(a, "by", lb, at, local_only)')
    conn.execute('CREATE TABLE incoming.t(a, at, "by", lb, theirs_only)')
    conn.execute("INSERT INTO incoming.t VALUES ('a', 'at', 'by', 7, 'x')")
    cols = db._shared_columns(conn, "t")
    conn.execute(f"INSERT INTO main.t({cols}) SELECT {cols} FROM incoming.t")
    assert conn.execute("SELECT * FROM main.t").fetchone() == ("a", "by", 7, "at", None)


# ── D2: restore is staged, checked and swapped in at start ───────────────────


def _make_db(path: Path, marker: str) -> bytes:
    conn = sqlite3.connect(path)
    conn.executescript("CREATE TABLE entries(x); CREATE TABLE checksums(x); CREATE TABLE meta(x);")
    conn.execute("INSERT INTO meta VALUES (?)", (marker,))
    conn.commit()
    conn.close()
    return path.read_bytes()


def _marker(path: Path) -> str:
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT x FROM meta").fetchone()[0]
    finally:
        conn.close()


def test_restore_waits_for_the_next_start(tmp_path):
    live = tmp_path / "losslessbob.db"
    _make_db(live, "old")
    new = _make_db(tmp_path / "new.db", "new")
    open_conn = sqlite3.connect(live)
    open_conn.execute("PRAGMA journal_mode=WAL")
    open_conn.execute("INSERT INTO entries VALUES (1)")
    open_conn.commit()

    db_restore.stage_restore(io.BytesIO(new), live)
    assert open_conn.execute("SELECT x FROM meta").fetchone()[0] == "old"
    open_conn.close()

    backup = db_restore.apply_pending_restore(live)
    assert _marker(live) == "new"
    assert backup is not None and _marker(backup) == "old"
    assert not Path(f"{live}-wal").exists()
    assert db_restore.apply_pending_restore(live) is None


@pytest.mark.parametrize("content", [b"not a database" * 500, b""])
def test_restore_refuses_a_bad_database(tmp_path, content):
    live = tmp_path / "losslessbob.db"
    _make_db(live, "old")
    with pytest.raises(ValueError):
        db_restore.stage_restore(io.BytesIO(content), live)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["losslessbob.db"]


def test_failed_swap_keeps_the_current_database(tmp_path, monkeypatch):
    live = tmp_path / "losslessbob.db"
    _make_db(live, "old")
    db_restore.stage_restore(io.BytesIO(_make_db(tmp_path / "new.db", "new")), live)

    def _fail(src, dst):
        raise OSError(errno.EIO, "disk")

    monkeypatch.setattr(db_restore.os, "replace", _fail)
    assert db_restore.apply_pending_restore(live) is None
    assert _marker(live) == "old"
    assert db_restore.staged_path(live).exists()


# ── D3: a write reported as timed out never lands afterwards ─────────────────


@pytest.fixture
def wq(tmp_path):
    queue = DatabaseWriteQueue(str(tmp_path / "q.db"))
    queue.execute(lambda c: c.execute("CREATE TABLE t(x)"))
    yield queue
    queue.shutdown()


def test_timed_out_queued_write_is_cancelled(wq):
    gate = threading.Event()
    wq.execute_async(lambda c: gate.wait(10))
    with pytest.raises(WriteQueueTimeout) as exc:
        wq.execute(lambda c: c.execute("INSERT INTO t VALUES (1)"), timeout=0.1)
    assert exc.value.in_flight is False
    gate.set()
    assert wq.execute(lambda c: c.execute("SELECT COUNT(*) FROM t").fetchone()[0]) == 0


def test_running_write_is_waited_for(wq):
    def slow(conn):
        time.sleep(0.4)
        conn.execute("INSERT INTO t VALUES (1)")
        return "done"

    assert wq.execute(slow, timeout=0.05) == "done"


def test_running_write_past_the_cap_says_so(wq, monkeypatch):
    monkeypatch.setattr("backend.db_queue._IN_FLIGHT_TIMEOUT_S", 0.05)
    gate = threading.Event()
    with pytest.raises(WriteQueueTimeout) as exc:
        wq.execute(lambda c: gate.wait(10), timeout=0.05)
    assert exc.value.in_flight is True
    gate.set()


# ── D4, D5, T3: filing job ───────────────────────────────────────────────────


@pytest.fixture
def filing(tmp_path, monkeypatch):
    src = tmp_path / "src" / "LB-1"
    src.mkdir(parents=True)
    (src / "a.flac").write_bytes(b"a")
    dest = tmp_path / "dest" / "LB-1"
    monkeypatch.setattr(filer, "resolve_destination_for_lb", lambda *a, **k: {
        "ok": True, "dest_parent": str(dest.parent), "dest": str(dest), "mount_label": "M"})
    monkeypatch.setattr(filer.database, "get_folder_state", lambda path: None)

    def _wait() -> dict:
        deadline = time.monotonic() + 10
        while filer.get_file_job_status()["running"]:
            assert time.monotonic() < deadline, "filing job did not finish"
            time.sleep(0.01)
        return filer.get_file_job_status()["result"]

    return src, dest, _wait


def test_filing_never_deletes_a_folder_it_did_not_create(filing):
    src, dest, wait = filing
    dest.mkdir(parents=True)
    (dest / "theirs.flac").write_bytes(b"keep")
    assert filer.start_file_job(1, str(src))["ok"]
    assert wait()["error_code"] == "fs_error"
    assert (dest / "theirs.flac").read_bytes() == b"keep"
    assert (src / "a.flac").exists()


def test_rename_error_other_than_cross_device_does_not_copy(filing, monkeypatch):
    src, dest, wait = filing

    def _denied(a, b):
        raise PermissionError(errno.EACCES, "denied")

    monkeypatch.setattr(filer.os, "rename", _denied)
    monkeypatch.setattr(filer, "_copy_verified", lambda *a: pytest.fail("copied"))
    assert filer.start_file_job(1, str(src))["ok"]
    result = wait()
    assert result["error_code"] == "fs_error" and "denied" in result["error"]
    assert src.exists() and not dest.exists()


def test_filing_error_releases_the_job(filing, monkeypatch):
    src, _dest, wait = filing

    def _boom(folder):
        raise RuntimeError("boom")

    monkeypatch.setattr(filer, "_scan_tree", _boom)
    assert filer.start_file_job(1, str(src))["ok"]
    assert "boom" in wait()["error"]
    assert filer.start_file_job(1, str(src) + "-gone")["error_code"] == "src_missing"
    assert filer.get_file_job_status()["running"] is False


def test_only_one_of_two_simultaneous_filings_starts(filing, monkeypatch):
    src, _dest, wait = filing
    gate = threading.Event()
    resolve = filer.resolve_destination_for_lb
    monkeypatch.setattr(filer, "resolve_destination_for_lb",
                        lambda *a, **k: (gate.wait(10), resolve())[1])
    monkeypatch.setattr(filer, "_scan_tree", lambda folder: 1 / 0)
    first: list[dict] = []
    thread = threading.Thread(target=lambda: first.append(filer.start_file_job(1, str(src))))
    thread.start()
    while not filer.get_file_job_status()["running"]:
        time.sleep(0.01)
    assert filer.start_file_job(1, str(src))["error_code"] == "busy"
    gate.set()
    thread.join()
    assert first[0]["ok"]
    wait()


# ── T1, T6: tunnel process ───────────────────────────────────────────────────


@pytest.fixture
def cloudflared(tmp_path, monkeypatch):
    """Put a fake cloudflared with the given body on PATH."""
    monkeypatch.setattr(paths, "LOGS_DIR", tmp_path / "logs")
    monkeypatch.setattr(sharing, "SHARE_STATE_FILE", tmp_path / "share.json")
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    for name in ("_tunnel_pid", "_tunnel_proc", "_tunnel_started", "_tunnel_url"):
        monkeypatch.setattr(sharing, name, None)

    def _install(body: str) -> None:
        script = tmp_path / "cloudflared"
        script.write_text(f"#!/bin/sh\necho $$ > {tmp_path}/pid\n{body}\n")
        script.chmod(0o755)

    yield _install
    sharing.stop_cloudflare_tunnel()


def test_tunnel_keeps_running_while_it_logs(cloudflared, tmp_path):
    cloudflared("echo see https://developers.cloudflare.com/docs\n"
                "echo '| https://some-words.trycloudflare.com |'\n"
                "head -c 300000 /dev/zero | tr '\\0' x\n"
                f"touch {tmp_path}/logged\nexec sleep 30")
    assert sharing.start_cloudflare_tunnel() == "https://some-words.trycloudflare.com"
    deadline = time.monotonic() + 5
    while not (tmp_path / "logged").exists():
        assert time.monotonic() < deadline, "tunnel blocked on its own output"
        time.sleep(0.02)
    assert sharing.is_tunnel_alive()
    sharing.stop_cloudflare_tunnel()
    assert not sharing.is_tunnel_alive()


def test_silent_tunnel_is_stopped(cloudflared, tmp_path, monkeypatch):
    monkeypatch.setattr(sharing, "_TUNNEL_START_TIMEOUT", 0.5)
    cloudflared("exec sleep 30")
    assert sharing.start_cloudflare_tunnel() is None
    with pytest.raises(ProcessLookupError):
        os.kill(int((tmp_path / "pid").read_text()), 0)


def test_saved_pid_of_another_program_is_left_alone(monkeypatch, tmp_path):
    monkeypatch.setattr(sharing, "SHARE_STATE_FILE", tmp_path / "share.json")
    monkeypatch.setattr(sharing, "_tunnel_proc", None)
    monkeypatch.setattr(sharing, "_tunnel_started", None)
    monkeypatch.setattr(sharing, "_tunnel_pid", os.getpid())
    monkeypatch.setattr(sharing.os, "kill", lambda *a: pytest.fail("signalled"))
    assert not sharing.is_tunnel_alive()
    sharing.stop_cloudflare_tunnel()
    assert sharing._tunnel_pid is None


# ── T2: spectrogram batch ────────────────────────────────────────────────────


def test_bad_spectrogram_request_does_not_block_the_next(monkeypatch):
    from flask import Flask

    from backend.routes import spectrogram

    monkeypatch.setitem(spectro_worker._spectro_state, "status", "idle")
    monkeypatch.setattr(spectrogram, "_do_spectro_batch", lambda *a: None)
    app = Flask(__name__)
    app.register_blueprint(spectrogram.bp)
    client = app.test_client()
    url = "/api/spectrogram/generate"
    assert client.post(url, json={}).status_code == 400
    assert client.post(url, json={"folders": ["/x"], "width": "wide"}).status_code == 400
    assert client.post(url, json={"folders": ["/x"]}).status_code == 200


def test_spectrogram_crash_ends_the_batch(monkeypatch):
    monkeypatch.setitem(spectro_worker._spectro_state, "status", "running")
    monkeypatch.setattr(spectro_worker, "_run_spectro_batch", lambda *a: 1 / 0)
    spectro_worker._do_spectro_batch([], {})
    assert spectro_worker._spectro_state["status"] == "error"


# ── T4, P1: collection poller ────────────────────────────────────────────────


@pytest.fixture
def collection(tmp_path, monkeypatch):
    """Two roots with three LB folders each; events go to the returned list."""
    path = tmp_path / "c.db"
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE collection_mounts(id INTEGER PRIMARY KEY, root_path TEXT);
        CREATE TABLE my_collection(lb_number INTEGER, disk_path TEXT);
        CREATE TABLE meta(key TEXT, value TEXT);
    """)
    for i, name in enumerate(("A", "B")):
        root = tmp_path / name / "Concerts"
        conn.execute("INSERT INTO collection_mounts VALUES (?,?)", (i + 1, str(root)))
        for n in range(3):
            folder = root / f"LB-{i}{n}"
            folder.mkdir(parents=True)
            conn.execute("INSERT INTO my_collection VALUES (?,?)", (i * 10 + n, str(folder)))
    conn.commit()
    conn.close()
    events: list[tuple] = []
    monkeypatch.setattr(db, "log_integrity_events", events.extend)
    return tmp_path, str(path), events


def test_offline_drive_is_one_event(collection):
    tmp_path, path, events = collection
    (tmp_path / "A" / "Concerts").rename(tmp_path / "A" / "unmounted")
    reported: set = set()
    for _ in range(2):
        scheduler._collection_poll_once(reported, True, path)
    assert [e[2] for e in events] == ["mount_offline"]

    (tmp_path / "A" / "Concerts").mkdir()   # a mount point with nothing mounted
    scheduler._collection_poll_once(reported, True, path)
    assert len(events) == 1

    (tmp_path / "A" / "Concerts").rmdir()
    (tmp_path / "A" / "unmounted").rename(tmp_path / "A" / "Concerts")
    scheduler._collection_poll_once(reported, True, path)
    assert reported == set()


def test_missing_folder_is_logged_once_and_only_on_a_sweep(collection):
    tmp_path, path, events = collection
    (tmp_path / "B" / "Concerts" / "LB-11").rmdir()
    reported: set = set()
    scheduler._collection_poll_once(reported, False, path)
    assert events == []
    for _ in range(2):
        scheduler._collection_poll_once(reported, True, path)
    assert [(e[0], e[2], e[4]) for e in events] == [(11, "missing", 2)]


# ── BUG-409: same-named track on another disc ────────────────────────────────


def _lbdir(folder: Path, listed: dict[str, bytes]) -> str:
    import hashlib
    path = folder / "LBF-01993-lbdir-show.txt"
    path.write_text("=== md5 for: show\n" + "".join(
        f"{hashlib.md5(data).hexdigest()} *{name}\n" for name, data in listed.items()))
    return str(path)


def _verdicts(folder: Path, lbdir: str) -> dict[str, str]:
    res = checksum_utils.verify_folder_lbdir(str(folder), lbdir)
    return {f["filename"]: f["overall"] for f in res["files"]}


def _put(folder: Path, files: dict[str, bytes]) -> None:
    for name, data in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)


def test_absent_track_is_missing_not_failed(tmp_path):
    _put(tmp_path, {"Disc2/Track01.shn": b"two"})
    lbdir = _lbdir(tmp_path, {"Disc1\\Track01.shn": b"one", "Disc2\\Track01.shn": b"two"})
    assert _verdicts(tmp_path, lbdir) == {
        "Disc1/Track01.shn": "missing", "Disc2/Track01.shn": "pass"}


def test_track_in_a_renamed_disc_folder_is_found_by_hash(tmp_path):
    _put(tmp_path, {"CD1/Track01.shn": b"one", "CD2/Track01.shn": b"two"})
    lbdir = _lbdir(tmp_path, {"Disc1\\Track01.shn": b"one", "Disc2\\Track01.shn": b"two"})
    assert _verdicts(tmp_path, lbdir) == {
        "Disc1/Track01.shn": "pass", "Disc2/Track01.shn": "pass"}


@pytest.mark.parametrize("listed", ["Track01.shn", "show\\Disc3\\Track01.shn"])
def test_damaged_track_whose_path_fits_still_fails(tmp_path, listed):
    _put(tmp_path, {"Disc3/Track01.shn": b"damaged"})
    verdicts = _verdicts(tmp_path, _lbdir(tmp_path, {listed: b"good"}))
    assert set(verdicts.values()) == {"fail"}


# ── D2: the package routes end to end ────────────────────────────────────────


def test_user_data_package_round_trip(tmp_path, monkeypatch):
    from flask import Flask

    from backend.routes import export

    live = tmp_path / "losslessbob.db"
    _make_db(live, "packed")
    conn = sqlite3.connect(live)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("UPDATE meta SET x='only in the wal'")
    conn.commit()
    monkeypatch.setattr(export, "DATA_DIR", tmp_path)
    monkeypatch.setattr(export.database, "get_connection", lambda *a: conn)
    app = Flask(__name__)
    app.register_blueprint(export.bp)
    client = app.test_client()

    packed = client.post("/api/package/user_data").get_json()
    assert packed["ok"], packed
    assert list((tmp_path / "exports").iterdir()) == [Path(packed["path"])]
    conn.execute("UPDATE meta SET x='newer'")
    conn.commit()
    body = {"zip_path": packed["path"]}
    dry = client.post("/api/package/restore", json={**body, "dry_run": True}).get_json()
    assert dry["restart_required"] is False
    assert not db_restore.staged_path(live).exists()
    done = client.post("/api/package/restore", json=body).get_json()
    assert done["restart_required"] is True
    assert conn.execute("SELECT x FROM meta").fetchone()[0] == "newer"
    conn.close()
    db_restore.apply_pending_restore(live)
    assert _marker(live) == "only in the wal"


# ── T7: a real restart, not under running jobs ───────────────────────────────


@pytest.mark.parametrize(("busy", "body", "code"), [
    (True, {}, 409), (True, {"force": True}, 202), (False, None, 202)])
def test_restart_waits_for_consent_while_jobs_run(monkeypatch, busy, body, code):
    from flask import Flask

    from backend.routes import admin

    called = threading.Event()
    monkeypatch.setattr(admin, "_restart_callback", called.set)
    monkeypatch.setattr(admin.activity, "snapshot", lambda: {
        "busy": busy, "jobs": [{"kind": "filing", "state": "running"}] if busy else []})
    app = Flask(__name__)
    app.register_blueprint(admin.bp)
    resp = app.test_client().post("/api/admin/restart", json=body)
    assert resp.status_code == code
    if code == 409:
        assert resp.get_json()["jobs"] == ["filing"]
    assert called.wait(2 if code == 202 else 0.5) is (code == 202)
