"""Seeds of fresh WTRF posts that lack a piece or two (TODO-393).

Often every audio file of a posted torrent is in the collection and only a text
file differs or the cover scans are missing, so the overlay hashes a few pieces short. While a post is
fresh its swarm supplies those pieces; an old one never does (1,096 such seeds
were retired in TODO-376). So a short overlay is accepted only for a young
torrent, its ``wtrf_downloads`` row is marked, and the next walk removes the
torrent and its overlay again if it did not complete in the meantime.
"""
from __future__ import annotations

import logging
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path

from backend import db as database
from backend import qbittorrent
from backend import wtrf_repost as repost
from backend.overlay_rehome import load_protected
from backend.tracker_seed import SeedOptions, seed_torrent

logger = logging.getLogger(__name__)

#: Start of ``wtrf_downloads.error`` on a seed still waiting for its last pieces.
SHORT_MARK = "short seed"
#: Oldest torrent the walk seeds short, by the creation date in the .torrent.
MAX_AGE_DAYS = 21.0
#: Most pieces a short seed may lack, unless only scans or text files are missing
#: (backend.tracker_seed.only_extras_missing).
MAX_PIECES = 3
#: A short seed gets at least this long before a walk removes it.
GRACE_HOURS = 20.0

_CREATED_RE = re.compile(rb"13:creation datei(\d+)e")
_PIECES_RE = re.compile(r"overlay still [\d.]+% \((\d+)/(\d+) pieces\)")


def torrent_age_days(torrent_path: str | Path) -> float | None:
    """Days since a ``.torrent`` was made, or None when it does not say."""
    try:
        found = _CREATED_RE.search(Path(torrent_path).read_bytes())
    except OSError:
        return None
    return (time.time() - int(found[1])) / 86400 if found else None


def is_fresh(torrent_path: str | Path, max_age_days: float = MAX_AGE_DAYS) -> bool:
    """Whether a torrent is young enough to be seeded short."""
    age = torrent_age_days(torrent_path)
    return age is not None and age <= max_age_days


def added_fields(short: bool) -> dict:
    """The ``wtrf_downloads`` columns to set once qBittorrent took a seed."""
    return {"status": "qbt_added", "qbt_added_at": datetime.now(UTC).isoformat(),
            "error": f"{SHORT_MARK}: waiting for the swarm" if short else None}


def candidates(max_age_days: float = MAX_AGE_DAYS, db_path=None) -> list[dict]:
    """Topics refused only for a few missing pieces, youngest torrent first.

    Args:
        max_age_days: Leave out torrents made longer ago than this.
        db_path: Optional DB path override.

    Returns:
        ``wtrf_downloads`` rows (id, lb_number, topic_url, torrent_path) with ``age``.
    """
    with database.get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT id, lb_number, topic_url, torrent_path, status, error FROM wtrf_downloads "
            "WHERE topic_url IS NOT NULL ORDER BY id").fetchall()
    newest = {r["topic_url"]: dict(r) for r in rows}
    out = []
    for row in newest.values():
        found = _PIECES_RE.search(row["error"] or "")
        if row["status"] != "not_seeded" or not found or not row["torrent_path"]:
            continue
        if int(found[2]) - int(found[1]) > MAX_PIECES:
            continue
        age = torrent_age_days(row["torrent_path"])
        if age is not None and age <= max_age_days:
            out.append({**row, "age": age})
    return sorted(out, key=lambda r: r["age"])


def seed_short(row: dict, opts: SeedOptions) -> dict:
    """Seed one of :func:`candidates` and mark its row.

    Args:
        row: The candidate.
        opts: Seeding policy; must accept a short overlay.

    Returns:
        The :func:`backend.tracker_seed.seed_torrent` result.
    """
    result = seed_torrent(row["lb_number"], row["torrent_path"], opts)
    if result["ok"]:
        database.update_wtrf_download(
            row["id"], {**added_fields(result["short"]), "seed_folder": result["folder"]})
    return result


def sweep(grace_hours: float = GRACE_HOURS, db_path=None) -> dict:
    """Settle the marked seeds: clear the complete ones, remove the others.

    Args:
        grace_hours: Leave seeds added more recently than this alone.
        db_path: Optional DB path override.

    Returns:
        Counts: ``done``, ``removed``, ``waiting`` and ``failed``.
    """
    counts = {"done": 0, "removed": 0, "waiting": 0, "failed": 0}
    with database.get_connection(db_path) as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT id, lb_number, torrent_path, seed_folder, qbt_added_at FROM wtrf_downloads "
            "WHERE status='qbt_added' AND error LIKE ?", (SHORT_MARK + "%",))]
    if not rows:
        return counts
    by_hash = {t["hash"].lower(): t for t in repost.qbt_torrents()}
    protected = None
    for row in rows:
        infohash = (qbittorrent.torrent_file_infohash(row["torrent_path"]) or "").lower()
        torrent = by_hash.get(infohash)
        added = datetime.fromisoformat(row["qbt_added_at"])
        hours = (datetime.now(UTC) - added).total_seconds() / 3600
        if torrent is None:
            fields = {"status": "not_seeded", "error": "short seed no longer in qBittorrent"}
            counts["removed"] += 1
        elif torrent.get("state", "").startswith(("checking", "moving")):
            counts["waiting"] += 1
            continue
        elif os.path.normpath(torrent.get("save_path") or "") != os.path.dirname(
                os.path.normpath(row["seed_folder"])):
            # The client had it before, from another folder: not ours to remove.
            logger.warning("LB-%05d: already in qBittorrent from %s, left alone",
                           row["lb_number"], torrent.get("save_path"))
            fields = {"error": "already in qBittorrent from another folder"}
            counts["failed"] += 1
        elif torrent.get("progress", 0) >= 1:
            fields = {"error": None}
            counts["done"] += 1
        elif hours < grace_hours:
            counts["waiting"] += 1
            continue
        else:
            protected = protected or load_protected(db_path)
            gone = repost.remove_seed(infohash, Path(row["seed_folder"]), protected)
            for left in gone["leftover"]:
                logger.warning("LB-%05d: %s", row["lb_number"], left)
            if not gone["ok"]:
                logger.error("LB-%05d: %s", row["lb_number"], gone["error"])
                counts["failed"] += 1
                continue
            logger.info("LB-%05d: removed, still incomplete after %.0f h",
                        row["lb_number"], hours)
            fields = {"status": "not_seeded",
                      "error": f"removed: the swarm did not complete it in {hours:.0f} h"}
            counts["removed"] += 1
        database.update_wtrf_download(row["id"], fields)
    return counts
