"""
backend/db_queue.py — Serialised SQLite write queue (DB-09).

A single persistent writer thread holds one sqlite3.Connection and
executes all write callables submitted via execute() / execute_async().
This eliminates concurrent writer races entirely — there is only ever
one open write connection and one active transaction at a time.
"""
import logging
import queue
import sqlite3
import threading
import time
from collections.abc import Callable
from typing import Any

_log = logging.getLogger(__name__)

_PRAGMAS = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA cache_size=-32000;
PRAGMA foreign_keys=ON;
"""


# Waits longer than this are logged, so a long-running writer can be identified.
_SLOW_WAIT_S = 5.0
# A write that has started cannot be cancelled, so its caller waits this much longer.
_IN_FLIGHT_TIMEOUT_S = 600.0


class WriteQueueTimeout(TimeoutError):
    """A queued write did not finish in time.

    Attributes:
        in_flight: False if the write was cancelled before it started and will never
            run; True if it is still executing and may yet commit.
    """

    def __init__(self, message: str, *, in_flight: bool) -> None:
        super().__init__(message)
        self.in_flight = in_flight


class _WriteItem:
    """One queued write and the state its caller and the writer thread share."""

    def __init__(self, fn: Callable[[sqlite3.Connection], Any], wait: bool,
                 own_transactions: bool = False) -> None:
        self.fn = fn
        self.own_transactions = own_transactions
        self.done = threading.Event() if wait else None
        self.value: Any = None
        self.error: Exception | None = None
        self._lock = threading.Lock()
        self._state = "queued"

    @property
    def name(self) -> str:
        """Name of the submitted callable, for log lines."""
        return getattr(self.fn, "__qualname__", None) or repr(self.fn)

    def _claim(self, state: str) -> bool:
        with self._lock:
            if self._state != "queued":
                return False
            self._state = state
            return True

    def start(self) -> bool:
        """Mark the write as running; False if its caller has already given up."""
        return self._claim("running")

    def cancel(self) -> bool:
        """Drop a write that has not started; False if it is running or finished."""
        return self._claim("cancelled")


class DatabaseWriteQueue:
    """Single-writer thread that serialises all SQLite write operations.

    All mutations submitted via :meth:`execute` or :meth:`execute_async` are
    funnelled through a single ``queue.Queue`` and executed by one persistent
    background thread.  This means SQLite never sees two concurrent writers,
    eliminating ``OperationalError: database is locked`` under WAL mode.

    Args:
        db_path: Absolute path to the SQLite database file.
    """

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        self._queue: queue.Queue = queue.Queue()
        self._conn: sqlite3.Connection | None = None
        self._ready = threading.Event()
        self._running: _WriteItem | None = None
        self._thread = threading.Thread(target=self._run, daemon=True, name="db-writer")
        self._thread.start()
        # Block until the writer has finished its PRAGMA setup.  This ensures
        # journal_mode=WAL is set before any other connection tries to do the
        # same — eliminating the race between the writer and init_db()'s
        # get_connection() call on a brand-new database file.
        if not self._ready.wait(timeout=10):
            raise RuntimeError("db-writer thread did not start within 10 s")

    def _run(self) -> None:
        self._conn = sqlite3.connect(
            self._db_path,
            timeout=30,  # some modules still write on their own connection
            check_same_thread=False,
            isolation_level=None,  # autocommit — we manage all transaction boundaries explicitly
        )
        self._conn.row_factory = sqlite3.Row
        for pragma in _PRAGMAS.strip().splitlines():
            pragma = pragma.strip()
            if pragma:
                self._conn.execute(pragma)
        _log.debug("db-writer: connection open → %s", self._db_path)
        self._ready.set()  # unblock __init__; WAL mode established before any reader opens

        while True:
            item = self._queue.get()
            if item is None:  # shutdown sentinel
                self._queue.task_done()
                break
            if not item.start():
                self._queue.task_done()
                continue
            self._running = item
            try:
                if not item.own_transactions:
                    self._conn.execute("BEGIN")
                val = item.fn(self._conn)
                if self._conn.in_transaction:
                    self._conn.execute("COMMIT")
                item.value = val
            except Exception as exc:
                try:
                    self._conn.execute("ROLLBACK")
                except Exception:
                    pass
                item.error = exc
                if item.done is None:
                    # Fire-and-forget submission: no caller will ever see this
                    # exception, so the log line is the only record of the failure.
                    _log.warning("db-writer: async write failed: %s", exc, exc_info=True)
            finally:
                self._running = None
                self._queue.task_done()
                if item.done is not None:
                    item.done.set()

        # Close the connection from the thread that opened it (BUG-264).  The
        # writer owns self._conn; shutdown() only signals + joins and never
        # touches it.  If shutdown() closed self._conn from the caller thread
        # while join() had timed out with a write still in flight here, that
        # write would touch a freed connection — a cross-thread SQLite
        # use-after-free that segfaults the interpreter (flaky under CI's
        # slower/contended disk, where a 2 s conftest join can lapse).
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None

    @property
    def db_path(self) -> str:
        """Absolute path of the database this queue's writer connection is bound to."""
        return self._db_path

    def execute(self, fn: Callable[[sqlite3.Connection], Any], timeout: float = 30.0,
                own_transactions: bool = False) -> Any:
        """Submit fn(conn) to the writer thread; block until done; return result or raise.

        Args:
            fn: Callable that receives the writer connection and performs all
                SQL mutations.  Must NOT call other write-queue functions
                (re-entrancy would deadlock).  May return a value.
            timeout: Seconds to wait for the write. One still queued by then is
                cancelled; one already running is waited for up to
                ``_IN_FLIGHT_TIMEOUT_S`` longer, because it may still commit.
            own_transactions: Do not open a transaction around *fn*. For work that
                needs ATTACH or ``PRAGMA foreign_keys``, which SQLite only allows
                outside one; *fn* then runs its own BEGIN and COMMIT.

        Returns:
            Whatever *fn* returns (may be ``None``).

        Raises:
            WriteQueueTimeout: If the write is not complete in time; its
                ``in_flight`` says whether it can still commit.
            Exception: Any exception raised inside *fn* is re-raised here.
        """
        item = _WriteItem(fn, wait=True, own_transactions=own_transactions)
        started = time.monotonic()
        self._queue.put(item)
        if not item.done.wait(min(timeout, _SLOW_WAIT_S)):
            running = self._running
            _log.warning(
                "db-writer: %s has waited %.1fs (running: %s, %d queued)", item.name,
                time.monotonic() - started, running.name if running else "none",
                self._queue.qsize(),
            )
            remaining = timeout - (time.monotonic() - started)
            if not item.done.wait(max(0.0, remaining)):
                if item.cancel():
                    raise WriteQueueTimeout(
                        f"DB write timed out after {timeout}s and was cancelled",
                        in_flight=False)
                if not item.done.wait(_IN_FLIGHT_TIMEOUT_S):
                    raise WriteQueueTimeout(
                        f"DB write still running after {timeout + _IN_FLIGHT_TIMEOUT_S}s",
                        in_flight=True)
        if item.error is not None:
            raise item.error
        return item.value

    def execute_async(self, fn: Callable[[sqlite3.Connection], None]) -> None:
        """Fire-and-forget: submit fn(conn) without waiting for completion.

        Args:
            fn: Callable that receives the writer connection.  Exceptions are
                not re-raised to any caller; the writer thread logs them at
                WARNING level.
        """
        self._queue.put(_WriteItem(fn, wait=False))

    def shutdown(self, timeout: float = 5.0) -> None:
        """Drain the queue and stop the writer thread cleanly.

        Args:
            timeout: Seconds to wait for the writer thread to finish.
        """
        self._queue.put(None)
        self._thread.join(timeout)
        # Deliberately does NOT close self._conn: the writer thread closes its
        # own connection when it drains the sentinel (BUG-264).  If join() above
        # timed out with a write still in flight, closing from this thread would
        # be a use-after-free → SIGSEGV.  A timed-out writer briefly leaks its
        # connection, then closes it itself once the in-flight write finishes —
        # safe; a segfault is not.


_write_queue: DatabaseWriteQueue | None = None
_wq_lock = threading.Lock()


def init_write_queue(db_path: str) -> None:
    """Initialise the module-level singleton.  Called once from ``init_db()``.

    Subsequent calls are no-ops (idempotent).

    Args:
        db_path: Absolute path to the SQLite database file.
    """
    global _write_queue
    with _wq_lock:
        if _write_queue is not None:
            if str(db_path) != str(_write_queue.db_path):
                _log.warning(
                    "init_write_queue(%s) ignored — queue already bound to %s; "
                    "writers using the queue will hit the ORIGINAL database",
                    db_path, _write_queue.db_path,
                )
            return
        _write_queue = DatabaseWriteQueue(db_path)
    _log.info("DatabaseWriteQueue initialised → %s", db_path)


def get_write_queue() -> DatabaseWriteQueue:
    """Return the module-level :class:`DatabaseWriteQueue` singleton.

    Returns:
        The active write queue.

    Raises:
        RuntimeError: If :func:`init_write_queue` has not been called yet.
    """
    if _write_queue is None:
        raise RuntimeError("DatabaseWriteQueue not initialised; call init_write_queue() first.")
    return _write_queue


def shutdown_write_queue(timeout: float = 5.0) -> None:
    """Drain and stop the singleton queue, if there is one, before the process ends.

    Args:
        timeout: Seconds to wait for queued writes.
    """
    if _write_queue is not None:
        _write_queue.shutdown(timeout)
