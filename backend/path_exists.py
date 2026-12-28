"""Short-lived cache of "does this path exist" for the torrent lists.

The Collection screen asks about every torrent's folder and file on each load, and one
slow or offline drive would hold up the whole answer each time.
"""
import threading
import time
from pathlib import Path

_TTL_S = 60.0
_lock = threading.Lock()
_seen: dict[str, tuple[float, bool, bool]] = {}  # path -> (checked at, exists, is a folder)


def forget_paths() -> None:
    """Drop everything cached, after files were created, moved or deleted."""
    with _lock:
        _seen.clear()


def _check(path: str, max_age: float) -> tuple[bool, bool]:
    now = time.monotonic()
    with _lock:
        hit = _seen.get(path)
    if hit is not None and now - hit[0] < max_age:
        return hit[1], hit[2]
    exists, is_dir = Path(path).exists(), Path(path).is_dir()
    with _lock:
        _seen[path] = (now, exists, is_dir)
    return exists, is_dir


def annotate_torrent_rows(rows: list[dict], max_age: float = _TTL_S) -> None:
    """Set ``source_folder_exists`` and ``torrent_file_exists`` on each row, in place.

    Args:
        rows: Rows of the ``torrents`` table.
        max_age: Oldest cached answer to accept, in seconds; 0 always looks at the disk.
    """
    for row in rows:
        folder, torrent = row.get("source_folder"), row.get("torrent_path")
        row["source_folder_exists"] = bool(folder) and _check(folder, max_age)[1]
        row["torrent_file_exists"] = bool(torrent) and _check(torrent, max_age)[0]
