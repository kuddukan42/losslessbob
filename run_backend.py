#!/usr/bin/env python3
"""Standalone Flask backend launcher — no GUI required.

Use this for standalone backend runs; the Electron GUI (gui_next) spawns
this itself. It listens on 127.0.0.1 only: no LAN or phone access.
The Restart Server button on the admin page will restart only the
Flask server; this process stays alive between restarts.

Usage:
    python run_backend.py [--port PORT]
    # or
    .venv/bin/python run_backend.py
"""
import argparse
import logging
import multiprocessing
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

# Imported before the heavy backend.app import: its clock starts at import, so
# data/logs/startup.log measures the whole boot.
import backend.startup_log as startup_log
from backend.app import create_app, set_restart_callback
from backend.db_restore import apply_pending_restore
from backend.paths import LOGS_DIR, ensure_data_dirs

_srv = None
_restart_flag = False


def _request_restart() -> None:
    """Callback invoked by admin_restart route — signals the serve loop to recycle."""
    global _restart_flag
    _restart_flag = True
    if _srv is not None:
        _srv.shutdown()


def main() -> None:
    global _srv, _restart_flag

    # Required first statement for a packaged/frozen build (TODO-306 Phase 2
    # decision 4): without it, a frozen ranker scan's multiprocessing Pool
    # re-launches the frozen exe itself instead of a worker, recursing.
    # A no-op on unfrozen (dev/CI) runs.
    multiprocessing.freeze_support()

    parser = argparse.ArgumentParser(prog="run_backend")
    parser.add_argument("--port", type=int, default=5174,
                        help="Port to listen on (default: 5174)")
    args = parser.parse_args()
    port = args.port

    ensure_data_dirs()
    startup_log.init(LOGS_DIR / "startup.log")
    startup_log.t("run_backend: imports done")

    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
    )
    logging.getLogger("backend").setLevel(logging.DEBUG)

    # Only here, not on a soft restart: the write queue outlives those.
    apply_pending_restore()

    # Register before create_app so the route has the callback from the start.
    set_restart_callback(_request_restart)

    from werkzeug.serving import make_server

    while True:
        _restart_flag = False
        app = create_app()
        logging.getLogger("werkzeug").setLevel(logging.WARNING)

        _srv = make_server("127.0.0.1", port, app, threaded=True)
        print(f"LosslessBob backend ready on :{port}", flush=True)
        startup_log.t(f"serving on :{port}")
        _srv.serve_forever()
        _srv.server_close()

        if not _restart_flag:
            break

        print("Restarting backend…", flush=True)
        time.sleep(0.5)


if __name__ == "__main__":
    main()
