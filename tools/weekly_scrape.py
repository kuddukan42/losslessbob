#!/usr/bin/env python3
"""Weekly update of every scraped source, one after another, through the running app.

Started by the lb-weekly systemd user timer (tools/lb_timers_setup.sh --weekly, see
tools/SCHEDULED_JOBS.md). Backs up the database, then runs each step; a failed step does
not stop the others. Exit code 1 and a desktop notification tell that something failed.

    tools/weekly_scrape.py --list           # step names
    tools/weekly_scrape.py --only bobserve  # one step, repeatable
"""
import argparse
import datetime as dt
import fcntl
import json
import logging
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from logging.handlers import RotatingFileHandler
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DB = REPO / "data" / "losslessbob.db"
BACKUPS = REPO / "data" / "backups"
LOG = REPO / "data" / "logs" / "weekly_scrape.log"
API = "http://localhost:5174/api/"
KEEP_BACKUPS = 2
MAX_ROWS_LOST = 500        # an LB release that removes or changes more waits for the user
STALL_S = 1800             # no progress for this long: stop the scraper
FORUM_JOBS = ("lb-tuit.service", "lb-wtrf.service")
COUNTS = {
    "LB entries": "SELECT COUNT(*) FROM entries",
    "public LBs": "SELECT COUNT(*) FROM lb_master WHERE lb_status = 'public'",
    "bootlegs": "SELECT COUNT(*) FROM bootleg_titles",
    "bobdylan.com songs": "SELECT COUNT(*) FROM bobdylan_setlist",
    "setlist.fm shows": "SELECT COUNT(*) FROM setlistfm_shows",
    "Olof and bobserve events": "SELECT COUNT(*) FROM olof_events",
    "TUIT shows": "SELECT COUNT(*) FROM tuit_shows",
    "TUIT song performances": "SELECT COUNT(*) FROM tuit_song_performances",
}

_log = logging.getLogger("weekly_scrape")


class StepError(RuntimeError):
    """A step did not finish properly; the message is shown to the user."""


def api(path: str, body: dict | None = None, timeout: float = 60) -> dict:
    """Call the app: GET without a body, POST with one.

    Raises:
        StepError: If the app refuses the call or does not answer.
    """
    request = urllib.request.Request(
        API + path, None if body is None else json.dumps(body).encode(),
        {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            text = response.read().decode()
    except urllib.error.HTTPError as exc:
        raise StepError(f"{path}: {exc.code} {exc.read().decode()[:200]}") from exc
    except OSError as exc:
        raise StepError(f"{path}: {exc}") from exc
    if text.startswith("data:"):
        events = [json.loads(line[5:]) for line in text.splitlines() if line.startswith("data:")]
        bad = [e for e in events if e.get("event") == "error"]
        if bad:
            raise StepError(f"{path}: {bad[0]}")
        return {"events": len(events)}
    return json.loads(text)


def is_running(status: dict) -> bool:
    """Whether a scraper's status says that it is at work."""
    return bool(status.get("running")) or status.get("status") == "running"


def problem(status: dict) -> str | None:
    """What went wrong according to a finished scraper's status, None if nothing."""
    if "error" in (status.get("stage"), status.get("status")) or status.get("error"):
        return str(status.get("message") or status.get("error") or "error")
    count = (status.get("errors") or 0) + (status.get("failed") or 0)
    return f"{count} pages failed" if count else None


def wait(name: str, stall_s: float = STALL_S, poll_s: float = 10) -> dict:
    """Wait until a scraper is idle and return its last status.

    Raises:
        StepError: If it makes no progress for ``stall_s`` seconds; it is stopped then.
    """
    last, moved = None, time.monotonic()
    while True:
        status = api(f"{name}/status")
        if not is_running(status):
            return status
        if status != last:
            last, moved = status, time.monotonic()
        elif time.monotonic() - moved > stall_s:
            if name != "bootlegs/scrape":      # the only one without a stop address
                api(f"{name}/stop", {})
            raise StepError(f"no progress for {stall_s / 60:.0f} minutes, stopped")
        time.sleep(poll_s)


def scrape(name: str, start: str, body: dict | None = None) -> str:
    """Start a scraper once it is idle, wait for its end and check the result."""
    if name == "crawler" and is_running(api("crawler/status")):
        raise StepError("the site copy is already being checked, not started again")
    wait(name)
    api(start, body or {})
    time.sleep(3)
    status = wait(name)
    trouble = problem(status)
    if trouble:
        raise StepError(trouble)
    return str(status.get("message") or f"{status.get('done', '')} done")


def lb_release() -> str:
    """Apply a new LB release, unless it would remove or change unusually much."""
    if is_running(api("crawler/status")):
        raise StepError("the site copy is being checked, LB's site takes one job at a time")
    found = api("flat_file/discover")
    if found.get("available") is None:
        raise StepError(str(found.get("error")))
    if not found["available"]:
        return "no new release"
    release = found["current_release"]["id"]
    api(f"flat_file/download/{release}", {}, timeout=1800)
    diff = api(f"flat_file/diff/{release}", timeout=600)
    if diff["rows_removed"] + diff["rows_changed"] > MAX_ROWS_LOST:
        raise StepError(f"the new LB release removes {diff['rows_removed']} and changes "
                        f"{diff['rows_changed']} checksums; look at it in the app")
    api(f"flat_file/apply/{release}", {}, timeout=1800)
    status = wait("scrape")
    if problem(status):
        raise StepError(problem(status))
    return f"{diff['rows_added']} checksums added, up to LB-{diff['new_lb_max']}"


def parse(*routes: str) -> str:
    """Read saved pages into the database."""
    return ", ".join(f"{route}: {api(route, {}, timeout=1800).get('events', 'ok')}"
                     for route in routes)


def tuit(option: str, *more: str) -> str:
    """Run one part of tuit_sync.py after the forum jobs have ended."""
    deadline = time.monotonic() + 3 * 3600
    while any(subprocess.run(["systemctl", "--user", "show", job, "-p", "ActiveState",
                              "--value"], capture_output=True, text=True).stdout.strip()
              in ("active", "activating") for job in FORUM_JOBS):
        if time.monotonic() > deadline:
            raise StepError("the nightly TUIT or WTRF job is still running")
        time.sleep(60)
    done = subprocess.run([sys.executable, "tools/tuit_sync.py", option, *more], cwd=REPO,
                          capture_output=True, text=True, timeout=3 * 3600)
    lines = (done.stdout + done.stderr).strip().splitlines() or [""]
    if done.returncode:
        raise StepError(lines[-1][:200])
    return lines[-1][:200]


STEPS: dict[str, Callable[[], str]] = {
    "lb_release": lb_release,
    "private_lbs": lambda: scrape("scrape", "scrape/private_rescrape"),
    "bootlegs": lambda: scrape("bootlegs/scrape", "bootlegs/scrape"),
    "lb_site": lambda: scrape("crawler", "crawler/start", {"scope": "incremental"}),
    "bobdylan": lambda: scrape("bobdylan", "bobdylan/update"),
    "setlistfm": lambda: scrape("setlistfm", "setlistfm/update", {"force": True}),
    "olof": lambda: scrape("olof/fetch", "olof/fetch", {"refresh": True}),
    "bobserve": lambda: scrape("bobserve/fetch", "bobserve/fetch"),
    "read_pages": lambda: parse("olof/parse", "olof/chronicle_parse", "bobserve/parse"),
    "tuit_shows": lambda: tuit("--sync-tours"),
    "tuit_venues": lambda: tuit("--sync-venues"),
    "tuit_songs": lambda: tuit("--sync-songs", "--rescan"),
    "places": lambda: scrape("geocode", "geocode/run"),
    "recompute": lambda: parse("derived/recompute"),
}


def ensure_backend() -> None:
    """Start the app's backend if it is not running; it stays on afterwards."""
    for attempt in range(40):
        try:
            api("activity/jobs", timeout=30)
            return
        except StepError:
            if attempt == 0:
                _log.info("backend is not running, starting it")
                subprocess.run(["systemd-run", "--user", "--collect", "--quiet",
                                "--unit=lb-backend", f"--working-directory={REPO}",
                                sys.executable, "run_backend.py"], check=True)
        time.sleep(3)
    raise StepError("the backend does not start")


def backup() -> Path:
    """Back up and check the database; keep the newest few weekly backups."""
    BACKUPS.mkdir(parents=True, exist_ok=True)
    target = BACKUPS / f"losslessbob_weekly_{dt.datetime.now():%Y%m%d_%H%M%S}.db"
    source, copy = sqlite3.connect(f"file:{DB}?mode=ro", uri=True), sqlite3.connect(target)
    try:
        source.backup(copy)
        if copy.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise StepError("the backup is damaged, nothing was updated")
    finally:
        copy.close()
        source.close()
    for old in sorted(BACKUPS.glob("losslessbob_weekly_*.db"))[:-KEEP_BACKUPS]:
        old.unlink()
    return target


def counts() -> dict[str, int]:
    """Row counts for the before/after comparison."""
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        return {name: conn.execute(sql).fetchone()[0] for name, sql in COUNTS.items()}
    finally:
        conn.close()


def notify(text: str) -> None:
    """Show a desktop notification; without a desktop the log has to do."""
    try:
        subprocess.run(["notify-send", "-u", "critical", "LosslessBob weekly update", text],
                       check=False, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        _log.warning("could not show a notification")


def run(names: list[str]) -> dict[str, str]:
    """Run the steps in order and return the failed ones with their reason."""
    failed = {}
    for name in names:
        started = time.monotonic()
        try:
            result = STEPS[name]()
        except Exception as exc:  # one broken source must not stop the others
            failed[name] = str(exc)
            _log.error("%s FAILED: %s", name, exc)
        else:
            _log.info("%s ok in %.0f min: %s", name, (time.monotonic() - started) / 60, result)
    return failed


def main(argv: list[str] | None = None) -> int:
    """Run the weekly update; returns 1 if a step failed."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--only", action="append", choices=list(STEPS), help="just this step")
    ap.add_argument("--private", action="store_true",
                    help="also check the private LBs when it is not the month's first week")
    ap.add_argument("--list", action="store_true", help="list the steps and exit")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(sys.stdout)])
    if args.list:
        _log.info("%s", " ".join(STEPS))
        return 0
    LOG.parent.mkdir(parents=True, exist_ok=True)
    _log.addHandler(handler := RotatingFileHandler(LOG, maxBytes=1_000_000, backupCount=1))
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    names = args.only or [name for name in STEPS if name != "private_lbs" or args.private
                          or dt.date.today().day <= 7]
    with open(REPO / "data" / "weekly_scrape.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            _log.error("the weekly update is already running")
            return 1
        try:
            ensure_backend()
            _log.info("backup: %s", backup().name)
            before = counts()
        except Exception as exc:
            _log.exception("not started")
            notify(f"Not started: {exc}")
            return 1
        failed = run(names)
        for name, count in counts().items():
            if count != before[name]:
                _log.info("%s: %d -> %d", name, before[name], count)
    if failed:
        notify("Failed: " + "; ".join(f"{k}: {v}" for k, v in failed.items())[:300])
    _log.info("finished, %d of %d steps ok", len(names) - len(failed), len(names))
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
