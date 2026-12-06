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
READ_CHUNK = 4 << 20
INCOMPLETE_SUFFIX = " - INCOMPLETE - SEE LOG"
INCOMPLETE_NOTE = "INCOMPLETE - SEE LOG.txt"

# "LB" marker anywhere in a line: not after a letter (so "dolb12" never counts), optional
# -, _ or space, then 1-5 digits. Matches (LB-07837).torrent, _lb3286-2, -LB-6624_x,
# "LB 2892". In "LB-2909-xref-331" only 2909 is taken — the xref number is not an LB.
_LB_ANY_RE = re.compile(r"(?<![A-Za-z])LB[-_ ]?0*(\d{1,5})(?!\d)", re.IGNORECASE)
_BARE_RE = re.compile(r"^0*(\d{1,5})$")
_SPLIT_RE = re.compile(r"[\s,;]+")
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# The first line worth showing from a failed upload's log: a Node errno error
# ("EIO: i/o error, read"), or pdupload.sh's own "[pdupload] ERROR: ...".
_LOG_ERROR_RE = re.compile(
    r"^\s*(E[A-Z0-9]{2,}: .+|error: .+|\[pdupload\] ERROR: .+)$", re.MULTILINE
)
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
            "WHERE status IN ('checking','uploading','sharing')"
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


def check_readable(root: str) -> list[tuple[str, str]]:
    """Read every file under *root* once, read-only; return the ones that fail.

    The uploader dies on the first unreadable file (EIO from a bad sector) and
    takes the whole bundle with it, so the bundle is read through first. Disk
    reads are far faster than the uplink, so this costs little next to the upload.

    Args:
        root: A collection folder.

    Returns:
        ``[(path, error)]`` for every file or directory that could not be read.
    """
    bad: list[tuple[str, str]] = []
    buf = bytearray(READ_CHUNK)

    def _walk_err(exc: OSError) -> None:
        bad.append((str(exc.filename or root), exc.strerror or str(exc)))

    for dirpath, dirnames, filenames in os.walk(root, onerror=_walk_err):
        dirnames.sort()
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            if os.path.islink(path):
                continue
            try:
                with open(path, "rb", buffering=0) as fh:
                    while fh.readinto(buf):
                        pass
            except OSError as exc:
                bad.append((path, exc.strerror or str(exc)))
    return bad


def _split_folder(folder: str, target: str, bad: set[str]) -> list[tuple[str, list[str]]]:
    """Upload jobs for *folder* into *target* that leave out the *bad* paths.

    Clean children go up as they are; a subdirectory holding a bad file is split
    the same way into ``target/<subdir>``. The first job is always *target* itself.
    """
    keep: list[str] = []
    jobs: list[tuple[str, list[str]]] = [(target, keep)]
    try:
        children = sorted(os.listdir(folder))
    except OSError:
        return jobs
    for name in children:
        path = os.path.join(folder, name)
        if path in bad:
            continue
        if os.path.isdir(path) and not os.path.islink(path) \
                and any(b.startswith(path + os.sep) for b in bad):
            jobs += _split_folder(path, f"{target}/{name}", bad)
        else:
            keep.append(path)
    return jobs


def _incomplete_note(bundle_id: int, index: int, folder: str,
                     bad: list[tuple[str, str]]) -> str:
    """Write the INCOMPLETE - SEE LOG file for one folder under data/; return its path."""
    from backend import paths as _paths

    out_dir = Path(_paths.DATA_DIR) / "proton_bundles" / str(bundle_id) / str(index)
    out_dir.mkdir(parents=True, exist_ok=True)
    note = out_dir / INCOMPLETE_NOTE
    lines = [
        f"This folder is INCOMPLETE: {len(bad)} file(s) could not be read from the source",
        "disk when it was uploaded, and were left out.",
        "",
        f"Source folder: {os.path.basename(folder)}",
        f"Checked: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "",
        "Missing files:",
    ]
    lines += [f"  {os.path.relpath(p, folder)}  ({err})" for p, err in bad]
    note.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(note)


def _upload(remote: str, locals_: list[str]) -> tuple[int, str | None, str | None]:
    """One queued upload through the GUI window. Returns ``(rc, log_path, reason)``."""
    logs_before = _gui_logs()
    proc = subprocess.run(
        [str(PDUPLOAD_GUI_SH), "upload", remote, *locals_],
        # Archive folders need no Drive thumbnails, and an image the CLI's
        # thumbnailer cannot read aborts the whole run (ERR_IMAGE_UNKNOWN_FORMAT).
        env={**os.environ, "PD_SKIP_THUMBNAILS": "1"},
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE, text=True, check=False,
    )
    if proc.returncode == 0:
        return 0, None, None
    log_path = _new_gui_log(logs_before)
    reason = _log_error(log_path) if log_path else None
    if not reason:
        reason = " | ".join((proc.stderr or "").strip().splitlines()[-3:])
    return proc.returncode, log_path, reason


def _run_bundle(bundle_id: int, remote: str, paths: list[str], expiry: str,
                share: bool) -> None:
    """Read-check, upload through the GUI window (one job per target), then share."""
    try:
        _finish_status_only(bundle_id, "checking")
        bad_by_folder: dict[str, list[tuple[str, str]]] = {}
        for folder in paths:
            bad = check_readable(folder)
            if bad:
                bad_by_folder[folder] = bad
                _log.warning("proton bundle %d: %d unreadable file(s) in %s",
                             bundle_id, len(bad), folder)

        jobs: list[tuple[str, list[str]]] = []
        clean = [p for p in paths if p not in bad_by_folder]
        if clean:
            jobs.append((remote, clean))
        for index, (folder, bad) in enumerate(bad_by_folder.items(), start=1):
            target = f"{remote}/{os.path.basename(folder)}{INCOMPLETE_SUFFIX}"
            folder_jobs = _split_folder(folder, target, {p for p, _e in bad})
            folder_jobs[0][1].append(_incomplete_note(bundle_id, index, folder, bad))
            jobs += [(t, loc) for t, loc in folder_jobs if loc]

        skipped = [p for bad in bad_by_folder.values() for p, _e in bad]
        note = None
        if skipped:
            names = "; ".join(os.path.basename(p) for p in skipped[:5])
            note = (f"{len(skipped)} unreadable file(s) skipped in {len(bad_by_folder)} "
                    f"folder(s), marked INCOMPLETE - SEE LOG: {names}")

        _finish_status_only(bundle_id, "uploading")
        _log.info("proton bundle %d: %d upload job(s) into %s", bundle_id, len(jobs), remote)
        for target, locals_ in jobs:
            rc, log_path, reason = _upload(target, locals_)
            if rc != 0:
                status = "cancelled" if rc == 130 else "failed"
                msg = f"upload exit {rc}: {reason}".rstrip(": ")
                _finish(bundle_id, status, f"{msg} — {note}" if note else msg,
                        log_path=log_path)
                _log.warning("proton bundle %d: upload %s (rc %d), log %s",
                             bundle_id, status, rc, log_path)
                return

        final = "incomplete" if skipped else "done"
        if not share:
            _finish(bundle_id, final, note)
            return
        _finish_status_only(bundle_id, "sharing")
        url, err = create_share_link(remote, expiry)
        if url:
            _finish(bundle_id, final, note, share_url=url)
            _log.info("proton bundle %d: %s, share link created", bundle_id, final)
        else:
            _finish(bundle_id, "share_failed", f"{err} — {note}" if note else err)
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
    if row["status"] not in ("done", "incomplete", "share_failed", "interrupted"):
        raise ValueError(f"bundle is {row['status']}; share needs a finished upload")
    url, err = create_share_link(row["remote_path"], row["expiry"] or "none")
    if url:
        final = "incomplete" if (row["error"] or "").find("INCOMPLETE") >= 0 else "done"
        _finish(bundle_id, final, row["error"] if final == "incomplete" else None,
                share_url=url)
        return {"ok": True, "share_url": url}
    _finish(bundle_id, "share_failed", err)
    return {"ok": False, "error": err}
