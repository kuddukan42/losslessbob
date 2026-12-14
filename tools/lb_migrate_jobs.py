#!/usr/bin/env python3
"""Background jobs for the LB move menu (tools/lb_migrate_menu.py, TODO-378).

A job is one or more ``tools/lb_migrate.py`` commands run one after the other in
a process of its own, so closing the menu, tmux or the VPN does not stop it. The
computer is kept awake while a job runs.

Each job has two files in ``data/logs/lb_migrate/``: ``<id>.log``, everything the
commands said with the time in front, and ``<id>.json``, its state, rewritten
every two seconds by the job itself. Nothing else writes them.
"""
from __future__ import annotations

import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
from collections import deque
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from tools import lb_migrate as m  # noqa: E402
from tools.lb_migrate_copy import Progress, show  # noqa: E402

JOBS = REPO / "data" / "logs" / "lb_migrate"
BEAT = 2.0                # seconds between status updates
RATE_WINDOW = 60.0        # the speed shown is that of the last minute
START_SECONDS = 20        # a job without a process after this long never started
KEEP_PROBLEMS = 200
# A line starting like this is one damaged or unreadable file.
FILE_PROBLEMS = ("READ ERROR ", "BAD ", "DAMAGED ")
# The last line starting like this is the outcome of a command.
OUTCOMES = ("READY", "NOT ", "BLOCKED", "REFUSED", "STOPPED", "Stopped", "CRASHED", "Copied ",
            "VERIFIED", "Good ", "SWITCHED", "CONFIRMED", "ROLLED BACK", "Nothing ", "Dry run")
# Commands that edit the databases finish in one go and must not be cut short.
EDITS = ("switch", "rollback")


def stoppable(steps: list[list[str]]) -> bool:
    """Whether a job may be stopped half-way (its progress is then kept)."""
    return not any(s[0] in EDITS and "--apply" in s for s in steps)


def _ticks(pid: int) -> int:
    """Start time of a process, which tells it apart from a later one with its number."""
    try:
        text = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return 0
    fields = text.rsplit(")", 1)[1].split()
    return 0 if fields[0] == "Z" else int(fields[19])


def save(path: Path, rec: dict) -> None:
    """Replace a job's state file in one step."""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec))
    os.replace(tmp, path)


def load(path: Path) -> dict:
    """Read a job's state and work out whether it is still running.

    ``state`` is ``running``, ``ok``, ``failed``, ``stopped`` or ``died`` (the
    process is gone without having said how it ended).
    """
    rec = json.loads(path.read_text())
    rec["id"], rec["log"] = path.stem, str(path.with_suffix(".log"))
    if rec.get("ended"):
        rec["state"] = {0: "ok", 130: "stopped"}.get(rec["rc"], "failed")
    elif rec.get("pid"):
        rec["state"] = "running" if _ticks(rec["pid"]) == rec["ticks"] else "died"
    else:
        rec["state"] = "running" if time.time() - rec["started"] < START_SECONDS else "died"
    if rec["state"] == "died":         # it may have ended between the two looks
        again = json.loads(path.read_text())
        if again.get("ended"):
            return load(path)
    return rec


def history(folder: Path = JOBS) -> list[dict]:
    """All jobs, newest first."""
    out = []
    for path in sorted(folder.glob("*.json"), reverse=True):
        try:
            out.append(load(path))
        except (OSError, ValueError, KeyError):
            continue
    return out


def latest(folder: Path = JOBS) -> dict | None:
    """The newest job."""
    for path in sorted(folder.glob("*.json"), reverse=True):
        try:
            return load(path)
        except (OSError, ValueError, KeyError):
            continue
    return None


def keep_awake() -> list[str]:
    """Command prefix that stops the computer from going to sleep.

    Blocking every kind of sleep may need a local login; over SSH only the
    automatic one can be blocked, which is the one that matters here.
    """
    for what in ("sleep:idle", "idle"):
        cmd = ["systemd-inhibit", "--no-ask-password", f"--what={what}", "--who=LB move",
               "--why=Copying files"]
        try:
            if subprocess.run([*cmd, "true"], capture_output=True, stdin=subprocess.DEVNULL,
                              check=False, timeout=10).returncode == 0:
                return cmd
        except (OSError, subprocess.TimeoutExpired):
            continue
    return []


def start(title: str, steps: list[list[str]], dest: str, folder: Path = JOBS) -> Path:
    """Start a job in the background.

    Args:
        title: Shown in the menu.
        steps: ``lb_migrate.py`` argument lists, run in order.
        dest: New drive, for the free-space line.
        folder: Where the job's files go.

    Returns:
        The job's state file.

    Raises:
        RuntimeError: When another job is running or this one does not start.
    """
    last = latest(folder)
    if last and last["state"] == "running":
        raise RuntimeError(f"{last['title']} is still running")
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{time.strftime('%Y%m%d_%H%M%S')}_{steps[0][0]}"
    path, n = folder / f"{stem}.json", 1
    while path.exists():
        n += 1
        path = folder / f"{stem}_{n}.json"
    save(path, {"title": title, "steps": steps, "dest": dest, "started": time.time()})
    awake = keep_awake()
    cmd = [*awake, sys.executable, str(Path(__file__).resolve()), str(path)]
    with path.with_suffix(".log").open("ab") as log:
        subprocess.Popen(cmd, cwd=REPO, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                         start_new_session=True)
    for _ in range(START_SECONDS * 10):
        rec = load(path)
        if rec.get("pid") or rec.get("ended"):
            return path
        time.sleep(0.1)
    raise RuntimeError(f"the job did not start, see {path.with_suffix('.log')}")


def stop(rec: dict) -> bool:
    """Ask a running job to save its progress and end."""
    if rec["state"] != "running" or not rec.get("pid") or not stoppable(rec["steps"]):
        return False
    if _ticks(rec["pid"]) != rec["ticks"]:
        return False
    os.kill(rec["pid"], signal.SIGINT)
    return True


class Log:
    """Stands in for stdout: adds the time to each line and picks out what matters."""

    encoding = "utf-8"

    def __init__(self, path: Path) -> None:
        self.fh = path.open("a", encoding="utf-8", errors="replace")
        self.part = ""
        self.problems: deque[str] = deque(maxlen=KEEP_PROBLEMS)
        self.n_problems = 0
        self.outcome = self.last = ""
        self.finished = False      # the command got through all its files

    def write(self, text: str) -> int:
        """Log every complete line of *text*."""
        *lines, self.part = (self.part + text).split("\n")
        for line in lines:
            self._line(line)
        self.fh.flush()
        return len(text)

    def _line(self, line: str) -> None:
        self.fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {line}\n" if line.strip() else "\n")
        if not line.strip():
            return
        self.last = line.strip()
        if line.startswith(FILE_PROBLEMS) or line.endswith("(--apply will refuse)"):
            self.n_problems += 1
            self.problems.append(line)
        if line.startswith(OUTCOMES):
            self.outcome = line.split("  (")[0]
        if line.startswith("Checked ") or (line.startswith("Copied ") and ", failed " in line):
            self.finished = True

    def flush(self) -> None:
        """Write what is buffered."""
        self.fh.flush()

    def isatty(self) -> bool:
        """Never a terminal."""
        return False


class Beat(threading.Thread):
    """Writes the job's state every two seconds."""

    def __init__(self, path: Path, rec: dict, log: Log) -> None:
        super().__init__(daemon=True)
        self.path, self.rec, self.log = path, rec, log
        self.over, self.lock = threading.Event(), threading.Lock()
        self.seen: deque[tuple[float, int]] = deque()
        self.of: Progress | None = None
        self.moved = time.time()
        self.free_at = 0.0

    def progress(self) -> dict | None:
        """What the running command is doing, with the speed of the last minute."""
        p, now = Progress.current, time.monotonic()
        if p is None:
            self.of = None
            return None
        if p is not self.of:
            self.of, self.moved = p, time.time()
            self.seen.clear()
        done = p.done
        if self.seen and self.seen[-1][1] != done:
            self.moved = time.time()
        self.seen.append((now, done))
        while now - self.seen[0][0] > RATE_WINDOW:
            self.seen.popleft()
        d0, span = self.seen[0][1], now - self.seen[0][0]
        average = p.done / (now - p.start) if now > p.start else 0
        return {"verb": p.verb, "unit": p.unit, "done": done, "total": p.total,
                "item": show(p.item), "rate": (done - d0) / span if span > 4 * BEAT else average,
                "average": average, "left": (p.total - done) / average if average else None,
                "moved": self.moved}

    def update(self, **values: object) -> None:
        """Save the state now, with *values* changed."""
        with self.lock:
            self.rec.update(values)
            self.rec.update(beat=time.time(), progress=self.progress(), last=self.log.last,
                            problems=list(self.log.problems), n_problems=self.log.n_problems)
            save(self.path, self.rec)

    def run(self) -> None:
        """Update until told otherwise."""
        while not self.over.wait(BEAT):
            try:
                if time.time() - self.free_at > 30 and os.path.ismount(self.rec["dest"]):
                    self.rec["free"] = shutil.disk_usage(self.rec["dest"]).free
                    self.free_at = time.time()
                self.update()
            except OSError:      # for instance the system drive is full: try again
                continue


def _command(argv: list[str], main: Callable[[list[str]], int]) -> int:
    try:
        return main(argv)
    except KeyboardInterrupt:
        sys.stdout.write("\nStopped. Run the same step again to continue.\n")
        return 130
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 1
    except BaseException as e:  # noqa: BLE001 - the log is the only place to see it
        sys.stdout.write(traceback.format_exc())
        sys.stdout.write(f"CRASHED: {type(e).__name__}: {e}\n")
        return 1


def run(path: Path, main: Callable[[list[str]], int] = m.main) -> int:
    """Run a job to its end; this is the background process.

    A command that fails ends the job, except that files which could not be
    copied or verified do not keep the next check from running on the others.
    """
    rec = json.loads(path.read_text())
    log = Log(path.with_suffix(".log"))
    sys.stdout = sys.stderr = log
    beat = Beat(path, rec, log)
    may_stop = stoppable(rec["steps"])
    asked = False

    def on_signal(*_: object) -> None:
        nonlocal asked, may_stop
        if may_stop:      # a second one would cut the saving short
            asked, may_stop = True, False
            rec["stopping"] = True
            raise KeyboardInterrupt

    with (path.parent / "job.lock").open("w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            log.write("REFUSED: another job is running\n")
            beat.update(ended=time.time(), rc=1, results=[["start", 1, log.outcome]])
            return 1
        rc, results = 0, []
        try:
            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, on_signal)
            signal.signal(signal.SIGHUP, signal.SIG_IGN)
            beat.update(pid=os.getpid(), ticks=_ticks(os.getpid()), step=0, results=[])
            beat.start()
            for i, argv in enumerate(rec["steps"]):
                Progress.current = None
                log.outcome, log.finished = "", False
                beat.update(step=i, step_started=time.time(), results=list(results))
                log.write(f"=== {' '.join(argv)}\n")
                code = _command(argv, main)
                if log.part:
                    log.write("\n")
                results.append([argv[0], code, log.outcome or log.last])
                log.write(f"=== {argv[0]} ended with code {code}\n")
                rc = rc or code
                if code == 130:
                    rc = 130
                if asked or (code and not log.finished):
                    break
            may_stop = False
        except KeyboardInterrupt:        # between two commands
            rc = 130
        rc = 130 if asked and len(results) < len(rec["steps"]) else rc
        beat.over.set()
        beat.update(ended=time.time(), rc=rc, results=results)
    return rc


if __name__ == "__main__":
    raise SystemExit(run(Path(sys.argv[1])))
