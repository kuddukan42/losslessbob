"""Close and start the programs the LB move needs closed or running (TODO-378).

Only used from tools/lb_migrate_menu.py, after the user said yes: over SSH there
is no window to click them away in.
"""
from __future__ import annotations

import os
import re
import signal
import subprocess
import time
from pathlib import Path

import requests

from tools import lb_migrate as m
from tools.lb_migrate_switch import BACKEND_PORT, running

QBT = "qBittorrent"
APP = "the LosslessBob app"      # both as lb_migrate_switch.running() names them
QBT_START = ["flatpak", "run", "org.qbittorrent.qBittorrent"]
CLOSE_SECONDS = 180              # qBittorrent saves 12,000 torrents on its way out

__all__ = ["APP", "QBT", "close_app", "close_qbt", "running", "start_qbt"]


def _wait(name: str, gone: bool, seconds: float) -> bool:
    """Wait until a program is gone, or there."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if (name in running()) != gone:
            return True
        time.sleep(1)
    return False


def close_qbt() -> str:
    """Ask qBittorrent to save everything and quit, as its own menu does."""
    session, base = m.qbt_session()
    try:
        r = session.post(f"{base}/api/v2/app/shutdown", timeout=30)
        r.raise_for_status()
    except requests.ConnectionError:
        pass                     # it may hang up before it answers
    return ("qBittorrent is closed." if _wait(QBT, True, CLOSE_SECONDS) else
            "qBittorrent was asked to close but is still running. Look again in a minute.")


def start_qbt() -> str:
    """Start qBittorrent on the desktop, not as a child of this terminal."""
    run = subprocess.run(["systemd-run", "--user", "--collect", *QBT_START],
                         capture_output=True, text=True, check=False, timeout=30)
    if run.returncode:
        return f"Failed: {run.stderr.strip()}"
    return ("qBittorrent is running. Give it a few minutes to load its torrents."
            if _wait(QBT, False, 30) else
            "qBittorrent did not appear. Is somebody logged in on the desktop?")


def _proc(pid: int) -> tuple[str, int]:
    """Command line and parent of a process."""
    try:
        cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(
            "utf-8", "replace")
        stat = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return cmd, int(stat[1])
    except OSError:
        return "", 0


def app_processes() -> list[int]:
    """The app's window, if it has one, and its backend; never an unrelated program."""
    run = subprocess.run(["ss", "-Hltnp", f"sport = :{BACKEND_PORT}"], capture_output=True,
                         text=True, check=False)
    out = []
    for pid in sorted({int(p) for p in re.findall(r"pid=(\d+)", run.stdout)}):
        cmd, parent = _proc(pid)
        if "run_backend" not in cmd and "losslessbob" not in cmd.lower():
            continue
        window = 0
        while parent > 1:        # the topmost Electron process is the one to ask
            above, up = _proc(parent)
            if "electron" in above.split(" ")[0].lower():
                window = parent
            parent = up
        out += [window] if window else []
        out.append(pid)
    return out


def close_app() -> str:
    """End the app's window, then its backend if that is still there."""
    pids = app_processes()
    if not pids:
        return (f"Something else answers on port {BACKEND_PORT}; close it yourself."
                if APP in running() else "The app is closed.")
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            continue
        if _wait(APP, True, 15):
            return "The app is closed."
    return "The app is still running; close it at the computer."
