import logging
import os
import re
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from backend.checksum_utils import md5_file
from backend.db import (
    DB_PATH,
    get_file_scan_history,
    get_integrity_scan_history,
    get_meta,
    prune_pipeline_cache,
    set_meta,
)
from backend.importer import run_import
from backend.paths import DATA_DIR

logger = logging.getLogger(__name__)
_observer = None


def _notify(msg: str) -> None:
    """Log a file-watcher import event (no UI consumer is registered)."""
    logger.info("file watcher: %s", msg)


# The site names it checksum_lookup_lb_flat_file.txt. Any other .txt is not an import.
_FLAT_FILE_RE = re.compile(r"[^.].*flat_file.*\.txt", re.IGNORECASE)


class FileEventHandler(FileSystemEventHandler):
    def __init__(self, db_path=None):
        super().__init__()
        self.db_path = db_path or DB_PATH
        self._pending = {}

    def on_created(self, event):
        self._handle(event)

    def on_modified(self, event):
        self._handle(event)

    def _handle(self, event):
        if event.is_directory:
            return
        path = Path(event.src_path)
        if not _FLAT_FILE_RE.fullmatch(path.name):
            return

        key = str(path)
        if key in self._pending:
            return
        self._pending[key] = True

        def delayed():
            try:
                time.sleep(2)
                stored_hash = get_meta("import_hash", self.db_path)
                try:
                    current_hash = md5_file(path)
                except Exception:
                    return
                if current_hash == stored_hash:
                    return
                _notify(f"New data file detected: {path.name}. Starting import...")

                def do_import():
                    try:
                        result = run_import(path, progress_callback=_notify, db_path=self.db_path)
                        if result.get("skipped"):
                            _notify("Import skipped (no changes).")
                        else:
                            _notify(f"Import complete: {result['new_lb_count']} new LB entries.")
                    except Exception as e:
                        _notify(f"Import error: {e}")

                threading.Thread(target=do_import, daemon=True).start()
            finally:
                self._pending.pop(key, None)

        threading.Thread(target=delayed, daemon=True).start()


def start_file_watcher(db_path=None):
    global _observer
    if _observer and _observer.is_alive():
        return
    import sys as _sys
    handler = FileEventHandler(db_path=db_path)
    if _sys.platform == "win32":
        try:
            from watchdog.observers.winapi import WindowsApiObserver
            _observer = WindowsApiObserver()
        except ImportError:
            _observer = Observer()
    else:
        _observer = Observer()
    _observer.schedule(handler, str(DATA_DIR), recursive=False)
    _observer.daemon = True
    _observer.start()


# ── Collection folder integrity poller ────────────────────────────────────────

_collection_poll_stop: threading.Event | None = None
_collection_poll_thread: threading.Thread | None = None

_COLLECTION_POLL_INTERVAL = 60  # seconds between checks of the collection roots
_COLLECTION_SWEEP_EVERY = 15  # every how many checks each folder is looked at too


def _root_online(root: str) -> bool:
    """Return True if *root* holds anything; an unmounted drive leaves none or an empty dir."""
    try:
        with os.scandir(root) as entries:
            return next(entries, None) is not None
    except OSError:
        return False


def _load_reported_missing(db_path=None) -> set[tuple[int | None, str]]:
    """Return (lb_number, path) of events still open, so a restart does not repeat them."""
    from backend.db import get_connection
    with get_connection(db_path) as conn:
        return {(r[0], r[1]) for r in conn.execute(
            "SELECT DISTINCT lb_number, disk_path FROM integrity_events "
            "WHERE acknowledged=0 AND event_type IN ('missing', 'mount_offline')")}


def _collection_poll_once(reported: set[tuple[int | None, str]], sweep: bool,
                          db_path=None) -> None:
    """Log one event per collection root that is offline and per folder that is gone.

    Folders under an offline root are skipped: one event stands for all of them.

    Args:
        reported: (lb_number, path) already logged; updated in place. The LB number is
            None for a root.
        sweep: Also check every folder, not only the roots.
        db_path: Database path; defaults to the app database.
    """
    from backend.db import get_connection, get_meta, log_integrity_events
    with get_connection(db_path) as conn:
        roots = {r["root_path"].rstrip("/"): r["id"] for r in conn.execute(
            "SELECT id, root_path FROM collection_mounts")}
        rows = conn.execute(
            "SELECT lb_number, disk_path FROM my_collection WHERE disk_path IS NOT NULL"
        ).fetchall()
    if private := (get_meta("private_collection_path", db_path=db_path) or "").rstrip("/"):
        roots.setdefault(private, None)

    by_root: dict[str | None, list[tuple[int, str]]] = {}
    longest_first = sorted(roots, key=len, reverse=True)
    for row in rows:
        path = row["disk_path"]
        root = next((r for r in longest_first if Path(path).is_relative_to(r)), None)
        by_root.setdefault(root, []).append((row["lb_number"], path))

    reported &= {(None, r) for r in roots} | {(r["lb_number"], r["disk_path"]) for r in rows}
    events: list[tuple] = []
    for root, members in by_root.items():
        if root is not None:
            if not _root_online(root):
                if (None, root) not in reported:
                    events.append((None, root, "mount_offline",
                                   f"Drive or folder not available: {root} "
                                   f"({len(members)} collection folders)", roots[root]))
                continue
            reported.discard((None, root))
        if not sweep:
            continue
        for lb, path in members:
            if Path(path).exists():
                reported.discard((lb, path))
            elif (lb, path) not in reported:
                events.append((lb, path, "missing", f"Path no longer accessible: {path}",
                               roots.get(root)))
    if events:
        log_integrity_events(events)
        reported |= {(e[0], e[1]) for e in events}


def _collection_poll_worker(stop_event: threading.Event, db_path=None) -> None:
    reported: set[tuple[int | None, str]] | None = None
    checks = 0
    while not stop_event.wait(_COLLECTION_POLL_INTERVAL):
        try:
            if reported is None:
                reported = _load_reported_missing(db_path)
            _collection_poll_once(reported, checks % _COLLECTION_SWEEP_EVERY == 0, db_path)
            checks += 1
        except Exception:
            logger.exception("collection_poll: check failed")


def start_collection_watcher(db_path=None):
    """Poll every disk_path in my_collection for missing folders."""
    global _collection_poll_stop, _collection_poll_thread
    stop_collection_watcher()
    _collection_poll_stop = threading.Event()
    _collection_poll_thread = threading.Thread(
        target=_collection_poll_worker,
        args=(_collection_poll_stop,),
        kwargs={"db_path": db_path},
        daemon=True,
        name="collection-poll",
    )
    _collection_poll_thread.start()


def stop_collection_watcher():
    global _collection_poll_stop, _collection_poll_thread
    if _collection_poll_stop:
        _collection_poll_stop.set()
    if _collection_poll_thread:
        _collection_poll_thread.join(timeout=5)
    _collection_poll_stop = None
    _collection_poll_thread = None


# ── Scheduled collection integrity scans (TODO-284) ────────────────────────────

_integrity_scan_stop: threading.Event | None = None
_integrity_scan_thread: threading.Thread | None = None

_INTEGRITY_SCAN_CHECK_INTERVAL = 3600  # seconds; re-check the schedule hourly


def _integrity_scan_worker(stop_event: threading.Event, db_path=None) -> None:
    from backend import integrity_monitor
    while not stop_event.wait(_INTEGRITY_SCAN_CHECK_INTERVAL):
        try:
            raw_hours = get_meta("integrity_scan_interval_hours", db_path)
            interval_hours = float(raw_hours) if raw_hours else 0
            if interval_hours <= 0:
                continue
            history = get_integrity_scan_history(mount_id=None, limit=1, db_path=db_path)
            if history:
                started_at = datetime.fromisoformat(history[0]["started_at"])
                if started_at.tzinfo is None:
                    # SQLite CURRENT_TIMESTAMP is UTC wall time with no offset marker.
                    started_at = started_at.replace(tzinfo=UTC)
                if datetime.now(UTC) - started_at < timedelta(hours=interval_hours):
                    continue
            integrity_monitor.start_scan_async()
        except Exception:
            logger.exception("integrity_scan: scheduler check failed")


def start_integrity_scan_scheduler(db_path=None):
    """Start the background thread that triggers scheduled integrity scans."""
    global _integrity_scan_stop, _integrity_scan_thread
    stop_integrity_scan_scheduler()
    _integrity_scan_stop = threading.Event()
    _integrity_scan_thread = threading.Thread(
        target=_integrity_scan_worker,
        args=(_integrity_scan_stop,),
        kwargs={"db_path": db_path},
        daemon=True,
        name="integrity-scan-scheduler",
    )
    _integrity_scan_thread.start()


def stop_integrity_scan_scheduler():
    global _integrity_scan_stop, _integrity_scan_thread
    if _integrity_scan_stop:
        _integrity_scan_stop.set()
    if _integrity_scan_thread:
        _integrity_scan_thread.join(timeout=5)
    _integrity_scan_stop = None
    _integrity_scan_thread = None


# ── Rolling file-integrity verify (TODO-267) ─────────────────────────────────
# A full deep verify of the collection reads every byte — ~15 h per mount at the
# ~125 MB/s a real walk sustains here. Rather than one blocking run, this fires a
# budgeted slice per mount per night, drawn oldest-last_verified first, so the
# whole collection is covered over roughly a month with bounded nightly cost.

_file_verify_stop: threading.Event | None = None
_file_verify_thread: threading.Thread | None = None

_FILE_VERIFY_CHECK_INTERVAL = 3600  # seconds; re-check the schedule hourly

#: Defaults, overridable via the corresponding meta keys.
_FILE_VERIFY_DEFAULT_INTERVAL_HOURS = 24.0
_FILE_VERIFY_DEFAULT_BUDGET_SECONDS = 7200.0
_FILE_VERIFY_DEFAULT_FILES = 5000


def _meta_float(key: str, default: float, db_path=None) -> float:
    """Read a numeric meta key, falling back to a default on absence or garbage.

    Args:
        key: Meta key name.
        default: Value to use when unset or unparseable.
        db_path: Optional DB override.
    """
    raw = get_meta(key, db_path)
    if raw in (None, ""):
        return default
    try:
        return float(raw)
    except (TypeError, ValueError):
        logger.warning("file_verify: meta key %s is not numeric (%r)", key, raw)
        return default


def _file_verify_worker(stop_event: threading.Event, db_path=None) -> None:
    """Fire a rolling deep verify once per configured interval.

    Opt-in: does nothing until ``file_verify_enabled`` meta is truthy, because a
    deep verify spins every collection disk for hours.

    Args:
        stop_event: Set to end the worker.
        db_path: Optional DB override.
    """
    from backend import file_integrity
    while not stop_event.wait(_FILE_VERIFY_CHECK_INTERVAL):
        try:
            if str(get_meta("file_verify_enabled", db_path) or "").lower() not in (
                "1", "true", "yes", "on"
            ):
                continue
            interval_hours = _meta_float(
                "file_verify_interval_hours",
                _FILE_VERIFY_DEFAULT_INTERVAL_HOURS, db_path,
            )
            if interval_hours <= 0:
                continue

            # Only verify runs reset the clock — a manual index scan must not
            # push the deep verify out by another interval.
            history = get_file_scan_history(limit=1, mode="verify", db_path=db_path)
            if history:
                started_at = datetime.fromisoformat(history[0]["started_at"])
                if started_at.tzinfo is None:
                    # SQLite CURRENT_TIMESTAMP is UTC wall time, no offset marker.
                    started_at = started_at.replace(tzinfo=UTC)
                if datetime.now(UTC) - started_at < timedelta(hours=interval_hours):
                    continue

            budget = _meta_float(
                "file_verify_budget_seconds",
                _FILE_VERIFY_DEFAULT_BUDGET_SECONDS, db_path,
            )
            files = int(_meta_float(
                "file_verify_files_per_mount",
                _FILE_VERIFY_DEFAULT_FILES, db_path,
            ))
            started = file_integrity.rolling_verify(
                budget_seconds=budget, files_per_mount=files
            )
            logger.info("file_verify: rolling verify dispatched — %s", started)
        except Exception:
            logger.exception("file_verify: scheduler check failed")


def start_file_verify_scheduler(db_path=None):
    """Start the background thread that triggers rolling deep verifies."""
    global _file_verify_stop, _file_verify_thread
    stop_file_verify_scheduler()
    _file_verify_stop = threading.Event()
    _file_verify_thread = threading.Thread(
        target=_file_verify_worker,
        args=(_file_verify_stop,),
        kwargs={"db_path": db_path},
        daemon=True,
        name="file-verify-scheduler",
    )
    _file_verify_thread.start()


def stop_file_verify_scheduler():
    """Stop the rolling deep-verify scheduler thread."""
    global _file_verify_stop, _file_verify_thread
    if _file_verify_stop:
        _file_verify_stop.set()
    if _file_verify_thread:
        _file_verify_thread.join(timeout=5)
    _file_verify_stop = None
    _file_verify_thread = None


# ── Pipeline cache prune (TODO-364) ──────────────────────────────────────────
# pipeline_file_hash / pipeline_folder_state gain a row per hashed file, and a
# folder that is renamed or removed leaves its rows behind. Sweep them daily.

_cache_prune_stop: threading.Event | None = None
_cache_prune_thread: threading.Thread | None = None

_CACHE_PRUNE_CHECK_INTERVAL = 3600  # seconds; re-check the schedule hourly
_CACHE_PRUNE_INTERVAL_HOURS = 24.0


def _cache_prune_worker(stop_event: threading.Event, db_path=None) -> None:
    """Run :func:`prune_pipeline_cache` once per day.

    The last run time lives in the ``pipeline_cache_pruned_at`` meta key, so a
    backend restart does not reset the clock.

    Args:
        stop_event: Set to end the worker.
        db_path: Optional DB override.
    """
    while not stop_event.wait(_CACHE_PRUNE_CHECK_INTERVAL):
        try:
            last = get_meta("pipeline_cache_pruned_at", db_path)
            if last:
                last_at = datetime.fromisoformat(last)
                if datetime.now(UTC) - last_at < timedelta(hours=_CACHE_PRUNE_INTERVAL_HOURS):
                    continue
            result = prune_pipeline_cache(db_path=db_path)
            set_meta("pipeline_cache_pruned_at", datetime.now(UTC).isoformat(), db_path)
            logger.info("pipeline_cache: pruned %s", result)
        except Exception:
            logger.exception("pipeline_cache: prune failed")


def start_pipeline_cache_pruner(db_path=None):
    """Start the background thread that prunes the pipeline cache daily."""
    global _cache_prune_stop, _cache_prune_thread
    stop_pipeline_cache_pruner()
    _cache_prune_stop = threading.Event()
    _cache_prune_thread = threading.Thread(
        target=_cache_prune_worker,
        args=(_cache_prune_stop,),
        kwargs={"db_path": db_path},
        daemon=True,
        name="pipeline-cache-pruner",
    )
    _cache_prune_thread.start()


def stop_pipeline_cache_pruner():
    """Stop the pipeline cache prune thread."""
    global _cache_prune_stop, _cache_prune_thread
    if _cache_prune_stop:
        _cache_prune_stop.set()
    if _cache_prune_thread:
        _cache_prune_thread.join(timeout=5)
    _cache_prune_stop = None
    _cache_prune_thread = None
