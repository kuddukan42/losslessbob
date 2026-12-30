"""The weekly update: one broken source must not stop the others or go unnoticed."""
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import weekly_scrape as ws  # noqa: E402


@pytest.mark.parametrize(("status", "bad"), [
    ({"stage": "done", "errors": 0, "failed": 0}, False),
    ({"status": "error", "message": "no sitemap"}, True),
    ({"stage": "error", "error": "too few rows"}, True),
    ({"stage": "done", "errors": 2}, True),
    ({"stage": "done", "failed": 1}, True),
])
def test_problem_is_seen_in_every_status_format(status, bad):
    assert bool(ws.problem(status)) is bad


def test_failed_step_does_not_stop_the_others(monkeypatch):
    done = []

    def broken():
        raise ws.StepError("site is down")

    monkeypatch.setattr(ws, "STEPS", {"a": broken, "b": lambda: done.append("b") or "ok"})
    assert ws.run(["a", "b"]) == {"a": "site is down"}
    assert done == ["b"]


@pytest.mark.parametrize(("removed", "applied"), [(3, True), (20000, False)])
def test_lb_release_that_loses_many_rows_is_not_applied(monkeypatch, removed, applied):
    calls = []

    def api(path, body=None, timeout=60):
        calls.append(path)
        if path == "flat_file/discover":
            return {"available": True, "current_release": {"id": 7}}
        if path.startswith("flat_file/diff"):
            return {"rows_added": 5, "rows_changed": 0, "rows_removed": removed, "new_lb_max": 9}
        return {"running": False}

    monkeypatch.setattr(ws, "api", api)
    if applied:
        ws.lb_release()
    else:
        with pytest.raises(ws.StepError):
            ws.lb_release()
    assert ("flat_file/apply/7" in calls) is applied


def test_stalled_scraper_is_stopped(monkeypatch):
    calls = []
    monkeypatch.setattr(ws, "api", lambda path, *a, **k: calls.append(path) or {"running": True})
    with pytest.raises(ws.StepError):
        ws.wait("olof/fetch", stall_s=0, poll_s=0)
    assert calls[-1] == "olof/fetch/stop"


def test_backup_removes_only_old_weekly_backups(monkeypatch, tmp_path):
    sqlite3.connect(tmp_path / "app.db").close()
    monkeypatch.setattr(ws, "DB", tmp_path / "app.db")
    monkeypatch.setattr(ws, "BACKUPS", tmp_path)
    for n in range(1, 5):
        (tmp_path / f"losslessbob_weekly_2026010{n}_040000.db").touch()
    (tmp_path / "losslessbob_preSync.db").touch()
    new = ws.backup()
    left = sorted(p.name for p in tmp_path.glob("losslessbob_*"))
    assert left == ["losslessbob_preSync.db", "losslessbob_weekly_20260104_040000.db", new.name]
