"""Proton Drive bundles: a pasted list of LB numbers -> one Drive folder + share link.

The LB folders are resolved from ``my_collection.disk_path`` and handed, as they
are, to the sibling ``protondrive_uploader`` project: ``pdupload-gui.sh upload``
puts every folder into one remote folder (``<PROTON_REMOTE_ROOT>/<bundle name>``)
through its single queued upload window, then ``pdupload.sh share --apply``
makes one public link for that remote folder.

Collection safety: nothing here writes, renames or stages anything on disk. The
collection folders are only read, by the uploader. The "bundle" exists only as
the remote Drive folder.

The share link's ``#fragment`` is the decryption key. It is stored in the
``proton_bundles`` row (so it can be copied again later) and never logged.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.db import get_connection
from backend.db_queue import get_write_queue

_log = logging.getLogger(__name__)

PDUPLOAD_DIR = Path(
    os.environ.get(
        "LB_PDUPLOAD_DIR",
        str(Path.home() / "Documents" / "projects" / "protondrive_uploader"),
    )
)
PDUPLOAD_SH = PDUPLOAD_DIR / "pdupload.sh"
PDUPLOAD_GUI_SH = PDUPLOAD_DIR / "nemo" / "pdupload-gui.sh"
PDUPLOAD_LOG_DIR = PDUPLOAD_DIR / "logs"
PROTON_REMOTE_ROOT = os.environ.get("LB_PROTON_REMOTE_ROOT", "/my-files/LosslessBob")
EXPIRY_CHOICES = ("none", "24h", "7d", "30d")
SHARE_TIMEOUT_S = 300
MAX_NAME_LEN = 120

# "LB" marker anywhere in a line: not after a letter (so "dolb12" never counts), optional
# -, _ or space, then 1-5 digits. Matches (LB-07837).torrent, _lb3286-2, -LB-6624_x,
# "LB 2892". In "LB-2909-xref-331" only 2909 is taken — the xref number is not an LB.
_LB_ANY_RE = re.compile(r"(?<![A-Za-z])LB[-_ ]?0*(\d{1,5})(?!\d)", re.IGNORECASE)
_BARE_RE = re.compile(r"^0*(\d{1,5})$")
_SPLIT_RE = re.compile(r"[\s,;]+")
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# The first line worth showing from a failed upload's log: a Node errno error
# ("EIO: i/o error, read"), or pdupload.sh's own "[pdupload] ERROR: ...".
_LOG_ERROR_RE = re.compile(r"^\s*(E[A-Z0-9]{2,}: .+|\[pdupload\] ERROR: .+)$", re.MULTILINE)
_URL_RE = re.compile(r"https://[A-Za-z0-9.-]+/urls/[A-Za-z0-9_-]+(#[A-Za-z0-9_-]+)?")


# ── Parsing & resolution ──────────────────────────────────────────────────────

def parse_lb_list(text: str) -> tuple[list[int], list[str]]:
    """Parse a pasted list of LB numbers, line by line.

    A line that carries an ``LB`` marker anywhere (``LB-01234``, ``lb3286``,
    ``LB 2892``, inside a torrent or folder name) yields those LBs and nothing
    else, so dates, volume numbers and xref numbers on it are never read as LBs.
    A line with no marker counts only if it is nothing but bare numbers
    (``1234, 1235``). Every other line is returned as unmatched.

    Args:
        text: The pasted text.

    Returns:
        ``(lb_numbers, unmatched_lines)`` — LBs de-duplicated in paste order, and
        the non-blank lines no LB was taken from.
    """
    seen: dict[int, None] = {}
    unmatched: list[str] = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        nums = [int(m.group(1)) for m in _LB_ANY_RE.finditer(line)]
        if not nums:
            toks = [t for t in _SPLIT_RE.split(line) if t]
            bare = [_BARE_RE.match(t) for t in toks]
            if toks and all(bare):
                nums = [int(m.group(1)) for m in bare if m]
        nums = [n for n in nums if n > 0]
        if not nums:
            unmatched.append(line)
        for n in nums:
            seen.setdefault(n, None)
    return list(seen), unmatched


def _folder_bytes(path: str) -> int:
    """Total size of the regular files under *path* (symlinks not followed)."""
    total = 0
    stack = [path]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for e in it:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    elif e.is_file(follow_symlinks=False):
                        total += e.stat(follow_symlinks=False).st_size
        except OSError:
            continue
    return total


def resolve(lbs: list[int], include_private: bool = False,
            with_sizes: bool = True) -> list[dict[str, Any]]:
    """Resolve LB numbers to their collection folders.

    Args:
        lbs: LB numbers, in the order they should be uploaded.
        include_private: Allow LBs whose ``lb_status`` is not ``public``.
        with_sizes: Walk each OK folder for its byte size.

    Returns:
        One dict per LB: ``lb_number``, ``folder_name``, ``disk_path``,
        ``lb_status``, ``ok`` (will be uploaded), ``reason`` (why not, or a
        warning code when included anyway) and ``bytes``.
    """
    conn = get_connection()
    out: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    for lb in lbs:
        row = conn.execute(
            "SELECT mc.folder_name, mc.disk_path, lm.lb_status "
            "FROM (SELECT ? AS lb) q "
            "LEFT JOIN my_collection mc ON mc.lb_number = q.lb "
            "LEFT JOIN lb_master lm ON lm.lb_number = q.lb",
            (lb,),
        ).fetchone()
        item: dict[str, Any] = {
            "lb_number": lb, "folder_name": None, "disk_path": None,
            "lb_status": row["lb_status"] if row else None,
            "ok": False, "reason": None, "bytes": 0,
        }
        out.append(item)
        if not row or not row["disk_path"]:
            item["reason"] = "not_in_collection"
            continue
        item["folder_name"] = row["folder_name"]
        item["disk_path"] = row["disk_path"]
        if not Path(row["disk_path"]).is_dir():
            item["reason"] = "folder_missing"
            continue
        real = os.path.realpath(row["disk_path"])
        if real in seen_paths:
            item["reason"] = "duplicate_folder"
            continue
        if item["lb_status"] != "public":
            if not include_private:
                item["reason"] = "not_public"
                continue
            item["reason"] = "not_public_included"
        seen_paths.add(real)
        item["ok"] = True
        if with_sizes:
            item["bytes"] = _folder_bytes(row["disk_path"])
    return out


def default_name(count: int) -> str:
    """A bundle folder name for *count* LBs, e.g. ``LB bundle 2026-12-05 1432 (12)``."""
    return f"LB bundle {datetime.now().strftime('%Y-%m-%d %H%M')} ({count})"


def clean_name(name: str) -> str:
    """Make *name* safe as one remote path component (no slashes, no dot names)."""
    name = re.sub(r"[/\\\x00-\x1f]+", " ", name or "").strip()
    name = re.sub(r"\s+", " ", name)[:MAX_NAME_LEN].strip()
    if name in ("", ".", ".."):
        return ""
    return name


def uploader_status() -> dict[str, Any]:
    """Whether the protondrive_uploader scripts are where we expect them."""
    return {
        "dir": str(PDUPLOAD_DIR),
        "remote_root": PROTON_REMOTE_ROOT,
        "available": PDUPLOAD_SH.is_file() and PDUPLOAD_GUI_SH.is_file()
        and os.access(PDUPLOAD_GUI_SH, os.X_OK),
    }


# ── DB (USER tier) ────────────────────────────────────────────────────────────

def _insert(name: str, remote: str, lbs: list[int], expiry: str, share: bool) -> int:
    lb_csv = ",".join(str(n) for n in lbs)

    def _run(c):
        cur = c.execute(
            "INSERT INTO proton_bundles(name, remote_path, lb_numbers, lb_count, "
            "expiry, share_requested, status) VALUES (?,?,?,?,?,?,'uploading')",
            (name, remote, lb_csv, len(lbs), expiry, 1 if share else 0),
        )
        return cur.lastrowid

    return get_write_queue().execute(_run)


def _finish(bundle_id: int, status: str, error: str | None = None,
            share_url: str | None = None, log_path: str | None = None) -> None:
    def _run(c):
        c.execute(
            "UPDATE proton_bundles SET status=?, error=?, share_url=COALESCE(?, share_url), "
            "log_path=COALESCE(?, log_path), finished_at=datetime('now') WHERE id=?",
            (status, error, share_url, log_path, bundle_id),
        )

    get_write_queue().execute(_run)


def list_bundles(limit: int = 50) -> list[dict[str, Any]]:
    """Most recent bundles first."""
    rows = get_connection().execute(
        "SELECT * FROM proton_bundles ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [dict(r) for r in rows]


def ensure_columns() -> None:
    """Add columns newer than the first proton_bundles schema (idempotent)."""
    def _run(c):
        cols = {r[1] for r in c.execute("PRAGMA table_info(proton_bundles)").fetchall()}
        if "log_path" not in cols:
            c.execute("ALTER TABLE proton_bundles ADD COLUMN log_path TEXT")

    get_write_queue().execute(_run)


def mark_interrupted() -> None:
    """Rows left 'uploading'/'sharing' by a backend that died are not running."""
    ensure_columns()

    def _run(c):
        c.execute(
            "UPDATE proton_bundles SET status='interrupted', finished_at=datetime('now') "
            "WHERE status IN ('uploading','sharing')"
        )

    get_write_queue().execute(_run)


# ── Run ───────────────────────────────────────────────────────────────────────

def start_bundle(items: list[dict[str, Any]], name: str, expiry: str = "none",
                 share: bool = True) -> dict[str, Any]:
    """Start uploading the OK items into one remote folder, in a background thread.

    Args:
        items: Output of :func:`resolve`; only ``ok`` items are uploaded.
        name: Bundle folder name (already cleaned).
        expiry: Share-link expiry, one of :data:`EXPIRY_CHOICES`.
        share: Create a public link for the bundle folder when the upload succeeds.

    Returns:
        ``{id, remote_path, count}``.

    Raises:
        ValueError: nothing to upload, a bad name/expiry, or the uploader is missing.
    """
    ok = [i for i in items if i["ok"]]
    if not ok:
        raise ValueError("none of the LBs resolved to a collection folder")
    if not name:
        raise ValueError("bundle name is empty")
    if expiry not in EXPIRY_CHOICES:
        raise ValueError(f"expiry must be one of {', '.join(EXPIRY_CHOICES)}")
    if not uploader_status()["available"]:
        raise ValueError(f"protondrive_uploader not found at {PDUPLOAD_DIR}")

    remote = f"{PROTON_REMOTE_ROOT.rstrip('/')}/{name}"
    lbs = [i["lb_number"] for i in ok]
    paths = [i["disk_path"] for i in ok]
    bundle_id = _insert(name, remote, lbs, expiry, share)
    threading.Thread(
        target=_run_bundle, args=(bundle_id, remote, paths, expiry, share),
        name=f"proton-bundle-{bundle_id}", daemon=True,
    ).start()
    return {"id": bundle_id, "remote_path": remote, "count": len(paths)}


def _run_bundle(bundle_id: int, remote: str, paths: list[str], expiry: str,
                share: bool) -> None:
    """Upload through the GUI window (blocks until this upload ends), then share."""
    try:
        _log.info("proton bundle %d: uploading %d folder(s) to %s",
                  bundle_id, len(paths), remote)
        logs_before = _gui_logs()
        proc = subprocess.run(
            [str(PDUPLOAD_GUI_SH), "upload", remote, *paths],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE, text=True, check=False,
        )
        if proc.returncode != 0:
            status = "cancelled" if proc.returncode == 130 else "failed"
            log_path = _new_gui_log(logs_before)
            reason = _log_error(log_path) if log_path else None
            if not reason:
                tail = (proc.stderr or "").strip().splitlines()[-3:]
                reason = " | ".join(tail)
            _finish(bundle_id, status, f"upload exit {proc.returncode}: {reason}".rstrip(": "),
                    log_path=log_path)
            _log.warning("proton bundle %d: upload %s (rc %d), log %s",
                         bundle_id, status, proc.returncode, log_path)
            return
        if not share:
            _finish(bundle_id, "done")
            return
        _finish_status_only(bundle_id, "sharing")
        url, err = create_share_link(remote, expiry)
        if url:
            _finish(bundle_id, "done", share_url=url)
            _log.info("proton bundle %d: done, share link created", bundle_id)
        else:
            _finish(bundle_id, "share_failed", err)
    except Exception as exc:  # noqa: BLE001 — a thread must record its own failure
        _log.exception("proton bundle %d failed", bundle_id)
        _finish(bundle_id, "failed", str(exc))


def _gui_logs() -> set[Path]:
    """The uploader's per-upload GUI logs present right now."""
    try:
        return set(PDUPLOAD_LOG_DIR.glob("gui-*.log"))
    except OSError:
        return set()


def _new_gui_log(before: set[Path]) -> str | None:
    """The GUI log this upload wrote: kept by the uploader only when it fails.

    Several bundles can queue in one window, so of the logs that appeared during
    this run the newest is taken; on a clash the error text still names the cause.
    """
    new = [p for p in _gui_logs() - before if p.is_file()]
    if not new:
        return None
    return str(max(new, key=lambda p: p.stat().st_mtime))


def _log_error(log_path: str) -> str | None:
    """The first error line in an uploader log, colour codes stripped."""
    try:
        text = Path(log_path).read_text(errors="replace")
    except OSError:
        return None
    m = _LOG_ERROR_RE.search(_ANSI_RE.sub("", text))
    return m.group(1).strip()[:300] if m else None


def _finish_status_only(bundle_id: int, status: str) -> None:
    def _run(c):
        c.execute("UPDATE proton_bundles SET status=? WHERE id=?", (status, bundle_id))

    get_write_queue().execute(_run)


def create_share_link(remote: str, expiry: str) -> tuple[str | None, str | None]:
    """Ask pdupload.sh for one public link to *remote*.

    Returns:
        ``(url, None)`` on success, else ``(None, error)``. The URL is never logged.
    """
    try:
        proc = subprocess.run(
            [str(PDUPLOAD_SH), "share", "--apply", "--expiry", expiry, remote],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            timeout=SHARE_TIMEOUT_S, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"share: {exc}"
    m = _URL_RE.search(proc.stdout or "")
    if proc.returncode == 0 and m:
        return m.group(0), None
    tail = (proc.stderr or "").strip().splitlines()[-2:]
    return None, f"share exit {proc.returncode}: {' | '.join(tail)}"


def retry_share(bundle_id: int) -> dict[str, Any]:
    """Re-run the share step for a bundle whose upload finished.

    Raises:
        ValueError: unknown bundle, or one that is still running.
    """
    row = get_connection().execute(
        "SELECT * FROM proton_bundles WHERE id=?", (bundle_id,)
    ).fetchone()
    if not row:
        raise ValueError("unknown bundle")
    if row["status"] not in ("done", "share_failed", "interrupted"):
        raise ValueError(f"bundle is {row['status']}; share needs a finished upload")
    url, err = create_share_link(row["remote_path"], row["expiry"] or "none")
    if url:
        _finish(bundle_id, "done", share_url=url)
        return {"ok": True, "share_url": url}
    _finish(bundle_id, "share_failed", err)
    return {"ok": False, "error": err}
