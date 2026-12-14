"""Tests for the LB move menu and its background jobs; only tmp_path is touched."""
from __future__ import annotations

import fcntl
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tools import lb_migrate_jobs as j
from tools import lb_migrate_menu as menu
from tools import lb_migrate_programs as programs
from tools.lb_migrate_copy import Progress, State


@pytest.fixture(autouse=True)
def restore():
    """run() takes over stdout and the signals, as it is meant to own its process."""
    out, err = sys.stdout, sys.stderr
    old = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    Progress.current = None
    yield
    sys.stdout, sys.stderr = out, err
    for s, handler in old.items():
        signal.signal(s, handler)


def job(tmp: Path, *steps: list[str]) -> Path:
    path = tmp / "20260101_000000_x.json"
    j.save(path, {"title": "T", "steps": list(steps), "dest": str(tmp), "started": time.time()})
    return path


def say(text: str, code: int = 0):
    def step(argv: list[str]) -> int:
        sys.stdout.write(text)
        return code
    return step


def test_job_keeps_log_outcome_and_problems(tmp_path):
    path = job(tmp_path, ["copy", "--apply"])
    assert j.run(path, say("READ ERROR /x: bad sector\n\nCopied 3, linked 1, failed 1\nbye", 1)) == 1
    rec = j.load(path)
    assert rec["state"] == "failed" and rec["n_problems"] == 1
    assert rec["results"] == [["copy", 1, "Copied 3, linked 1, failed 1"]]
    log = path.with_suffix(".log").read_text()
    assert "READ ERROR /x" in log and "bye\n" in log and log[4] == "-"


@pytest.mark.parametrize(("text", "code", "ran"), [
    ("Copied 3, linked 1, failed 0\n", 0, 3),
    ("Copied 3, linked 1, failed 2\n", 1, 3),       # some files failed: check the others
    ("STOPPED: the new drive is nearly full\n", 1, 1),
    ("Copied by an earlier run: 5\nBLOCKED: x\n", 1, 1)])
def test_next_command_runs_only_after_a_finished_one(tmp_path, text, code, ran):
    path = job(tmp_path, ["copy"], ["verify"], ["check"])

    def main(argv: list[str]) -> int:
        return say(text, code)(argv) if argv[0] == "copy" else say("Checked 4 files\n")(argv)

    assert j.run(path, main) == code
    assert len(j.load(path)["results"]) == ran


def test_crash_is_reported(tmp_path):
    path = job(tmp_path, ["plan"])

    def main(argv: list[str]) -> int:
        raise ValueError("boom")

    assert j.run(path, main) == 1
    assert j.load(path)["results"][0][2] == "CRASHED: ValueError: boom"


def test_stop_saves_and_skips_the_rest(tmp_path):
    path = job(tmp_path, ["copy", "--apply"], ["verify"])

    def main(argv: list[str]) -> int:
        try:
            os.kill(os.getpid(), signal.SIGINT)
            time.sleep(5)
        except KeyboardInterrupt:
            os.kill(os.getpid(), signal.SIGINT)     # a second stop must not cut this short
            time.sleep(0.05)
            sys.stdout.write("Stopped. Progress is saved\n")
            return 130
        return 0

    assert j.run(path, main) == 130
    rec = j.load(path)
    assert rec["state"] == "stopped" and len(rec["results"]) == 1


def test_switch_cannot_be_stopped(tmp_path):
    path = job(tmp_path, ["switch", "--apply"])

    def main(argv: list[str]) -> int:
        os.kill(os.getpid(), signal.SIGINT)
        time.sleep(0.05)
        return 0

    assert j.run(path, main) == 0
    assert j.stoppable([["switch"]]) and not j.stoppable([["switch", "--apply"]])
    assert not j.stoppable([["rollback", "--apply"]])


def test_second_job_is_refused(tmp_path):
    path = job(tmp_path, ["plan"])
    with (tmp_path / "job.lock").open("w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        assert j.run(path, say("x\n")) == 1
    assert "REFUSED" in path.with_suffix(".log").read_text()


def test_running_and_died_are_told_apart(tmp_path):
    path = job(tmp_path, ["plan"])
    base = json.loads(path.read_text())
    mine = os.getpid()
    for pid, ticks, state in ((mine, j._ticks(mine), "running"), (mine, 1, "died")):
        j.save(path, {**base, "pid": pid, "ticks": ticks})
        assert j.load(path)["state"] == state
    assert not j.stop(j.load(path))
    j.save(path, {**base, "started": time.time() - 60})
    assert j.load(path)["state"] == "died"
    j.save(path, {**base, "pid": mine, "ticks": j._ticks(mine)})
    with pytest.raises(RuntimeError, match="still running"):
        j.start("U", [["plan"]], str(tmp_path), tmp_path)


def test_start_runs_in_its_own_session(tmp_path):
    path = j.start("V", [["verify", "--dest", str(tmp_path), "--out", str(tmp_path)]],
                   str(tmp_path), tmp_path)
    for _ in range(200):
        if j.load(path)["state"] != "running":
            break
        time.sleep(0.05)
    rec = j.load(path)
    assert rec["results"] == [["verify", 1, "Nothing to verify: no copy has been started."]]
    assert rec["pid"] != os.getpid()


def rig(tmp: Path) -> menu.Config:
    out = tmp / "out"
    out.mkdir()
    db = tmp / "t.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE my_collection (disk_path TEXT)")
        conn.executemany("INSERT INTO my_collection VALUES (?)", [("/old/a",), ("/old/b",)])
    return menu.Config("/new", out, db, tmp / "q.db", tmp / "b", ["/old"], tmp / "jobs")


def test_overview_leads_through_the_steps(tmp_path):
    cfg = rig(tmp_path)

    def ahead() -> str:
        return menu.next_step(menu.overview(cfg))

    assert ahead() == "plan"
    plan = {"blocked": True, "files": 3}
    (cfg.out / "plan.json").write_text(json.dumps(plan))
    assert ahead() == "plan"
    (cfg.out / "plan.json").write_text(json.dumps({**plan, "blocked": False}))
    assert ahead() == "copy"
    conn = State(cfg.out / "copy_state.db", "/new").conn

    def add(rel: bytes, kind: str, status: str) -> None:
        conn.execute("INSERT INTO files (rel, src, size, kind, status) VALUES (?,?,10,?,?)",
                     (rel, b"/old/" + rel, kind, status))
        conn.commit()

    add(b"a/1.FLAC", "copy", "copied")
    add(b"a/1.txt", "link", "linked")
    assert ahead() == "copy"                  # a trial: the plan has one more
    assert menu.step_state(menu.overview(cfg), "copy") == ("2 of 3", "warn")
    add(b"b/x.txt", "copy", "error")
    assert menu.step_state(menu.overview(cfg), "copy")[0] == "1 failed, 2 good"
    assert menu.failed_files(cfg) == ["/old/b/x.txt: error"]
    conn.execute("UPDATE files SET status='copied' WHERE status='error'")
    conn.commit()
    assert ahead() == "verify"
    conn.execute("UPDATE files SET verified=1")
    conn.commit()
    assert ahead() == "check"
    conn.execute("UPDATE files SET audio='damaged: x' WHERE rel=?", (b"a/1.FLAC",))
    conn.commit()
    assert ahead() == "switch" and menu.overview(cfg).damaged == 1
    with sqlite3.connect(cfg.db) as app:
        app.execute("UPDATE my_collection SET disk_path=replace(disk_path, '/old', '/new')")
    assert ahead() == "confirm"


def test_arguments_fit_every_command(tmp_path, monkeypatch):
    cfg = rig(tmp_path)
    cfg.lbs = [7]
    seen = []
    from tools import lb_migrate_switch
    monkeypatch.setattr(j.m, "plan", lambda a: seen.append(a) or 0)
    monkeypatch.setattr(j.m, "check", lambda a: seen.append(a) or 0)
    monkeypatch.setattr(j.m, "verify_all", lambda *a: seen.append(a) or 0)
    for name in ("switch", "confirm", "rollback"):
        monkeypatch.setattr(lb_migrate_switch, name, lambda a: seen.append(a) or 0)
    for cmd in (*menu.STEPS, "rollback"):
        assert j.m.main(cfg.argv(cmd)) == 0
        assert (str(7) in cfg.argv(cmd)) == (cmd in ("plan", "copy", "switch"))
    assert len(seen) == 7


def test_progress_fits_a_phone_and_warns_when_stuck():
    now = time.time()
    rec = {"title": "T", "steps": [["copy", "--apply"], ["verify"]], "step": 0,
           "started": now - 7200, "beat": now, "n_problems": 2,
           "progress": {"verb": "copied", "unit": "bytes", "done": 2**42, "total": 2**43,
                        "item": "x", "rate": 1.6e8, "average": 1.5e8, "left": 29320,
                        "moved": now}}
    lines = [t for t, _ in menu.progress_lines(rec, 40, True)]
    assert all(len(t) <= 40 for t in lines)
    assert lines[0] == "COPY 1/2  2h 0m" and "50.0%" in lines[1]
    assert lines[2] == "copied 4.00 TiB of 8.00 TiB" and lines[4].startswith("8h 8m left")
    assert "2 file problems" in lines
    rec["progress"]["moved"] = now - 600
    assert "No progress for 10m" in menu.progress_lines(rec, 40)[-1][0]
    rec["beat"] = now - 90
    assert "No sign of life" in menu.progress_lines(rec, 40)[-1][0]


def test_log_view(tmp_path):
    path = tmp_path / "x.log"
    path.write_text("2026-12-14 23:59:00 walked 5 files\n2026-12-15 00:01:00 BAD a: differs\n\n")
    assert menu.log_lines(path) == [("23:59 walked 5 files", "dim"), ("----- 2026-12-15", "bold"),
                                    ("00:01 BAD a: differs", "bad")]
    assert menu.log_lines(path, True) == [("00:01 BAD a: differs", "bad")]


def test_lock_is_seen_without_taking_it(tmp_path):
    assert not menu.locked(tmp_path)
    with (tmp_path / "copy.lock").open("w") as fh:
        assert not menu.locked(tmp_path)
        fcntl.flock(fh, fcntl.LOCK_EX)
        assert menu.locked(tmp_path)


def test_only_the_app_itself_is_closed(monkeypatch):
    procs = {10: ("python run_backend.py", 9), 9: ("/x/electron/dist/electron .", 8),
             8: ("npm run dev", 1), 20: ("python other_server.py", 1)}
    monkeypatch.setattr(programs, "_proc", lambda pid: procs[pid])
    for pid, want in ((10, [9, 10]), (20, [])):
        monkeypatch.setattr(programs.subprocess, "run", lambda *a, _p=pid, **k:
                            subprocess.CompletedProcess(a, 0, f'users:(("x",pid={_p},fd=3))', ""))
        assert programs.app_processes() == want
