"""Restore of the main database from a user-data package, applied at the next start.

The running backend holds open WAL connections on the live file, so overwriting it in
place can corrupt it. A restore is therefore staged next to the database and swapped in
by :func:`apply_pending_restore` before the first connection of the next process opens.
"""
import logging
import os
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

from backend import paths

logger = logging.getLogger(__name__)

_STAGED_SUFFIX = ".restore"
_REQUIRED_TABLES = frozenset({"entries", "checksums", "meta"})


def staged_path(db_path: Path | None = None) -> Path:
    """Return where a checked restore waits for the next start."""
    db_path = Path(db_path or paths.DB_PATH)
    return db_path.with_name(db_path.name + _STAGED_SUFFIX)


def _check(candidate: Path) -> None:
    """Raise ValueError unless *candidate* is an intact LosslessBob database."""
    try:
        conn = sqlite3.connect(f"{candidate.resolve().as_uri()}?immutable=1", uri=True)
        try:
            verdict = conn.execute("PRAGMA quick_check").fetchone()[0]
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            conn.close()
    except sqlite3.Error as exc:
        raise ValueError(f"The database in the package cannot be read: {exc}") from exc
    if verdict != "ok":
        raise ValueError(f"The database in the package is damaged: {verdict}")
    if missing := _REQUIRED_TABLES - tables:
        raise ValueError("The database in the package is not a LosslessBob database "
                         f"(no table {', '.join(sorted(missing))})")


def stage_restore(source: BinaryIO, db_path: Path | None = None) -> Path:
    """Write *source* beside the live database, check it, and queue it for the next start.

    Args:
        source: Readable binary stream holding the database to restore.
        db_path: Live database path; defaults to the app database.

    Returns:
        Path of the staged file.

    Raises:
        ValueError: The stream is not an intact LosslessBob database.
        OSError: The staged file could not be written.
    """
    staged = staged_path(db_path)
    staged.parent.mkdir(parents=True, exist_ok=True)
    part = staged.with_name(staged.name + ".part")
    try:
        with part.open("wb") as out:
            if os.name == "posix":
                os.fchmod(out.fileno(), 0o600)
            shutil.copyfileobj(source, out, 1 << 20)
            out.flush()
            os.fsync(out.fileno())
        _check(part)
        os.replace(part, staged)
    finally:
        part.unlink(missing_ok=True)
    logger.info("restore: %s staged; it replaces the database at the next start", staged)
    return staged


def apply_pending_restore(db_path: Path | None = None) -> Path | None:
    """Swap in a staged restore. Call once per process, before any connection opens.

    The current database moves to ``data/backups``. If the swap fails it is put back.

    Args:
        db_path: Live database path; defaults to the app database.

    Returns:
        Path the previous database was moved to, or None when nothing was replaced.
    """
    db_path = Path(db_path or paths.DB_PATH)
    staged = staged_path(db_path)
    if not staged.exists():
        return None

    if db_path.exists():
        # Folds the WAL into the main file, which also removes it on close. A database
        # too damaged for that keeps its -wal: both move together below.
        try:
            conn = sqlite3.connect(str(db_path), timeout=30)
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                conn.close()
        except sqlite3.Error as exc:
            logger.warning("restore: could not checkpoint the old database: %s", exc)

    stamp = datetime.now(UTC).strftime("%Y-%m-%d_%H%M%S_%f")
    backup = db_path.parent / "backups" / f"losslessbob_{stamp}_pre_restore.db"
    moved: list[tuple[Path, Path]] = []
    try:
        backup.parent.mkdir(parents=True, exist_ok=True)
        for suffix in ("", "-wal", "-shm"):
            old = db_path.with_name(db_path.name + suffix)
            if old.exists():
                kept = backup.with_name(backup.name + suffix)
                shutil.move(str(old), str(kept))
                moved.append((old, kept))
        os.replace(staged, db_path)
    except OSError:
        logger.exception("restore: swap failed; keeping the current database")
        for old, kept in reversed(moved):
            shutil.move(str(kept), str(old))
        return None
    logger.warning("restore: database replaced; the previous one is %s", backup)
    return backup if moved else None
