"""Which WTRF topics this host's qBittorrent holds the torrent of.

The forum skin asks for this: a topic whose subject names no LB cannot be matched by
torrent name, but the app remembers which topic each torrent was fetched from.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from backend.db import get_connection

SEEDING_STATES = frozenset({"uploading", "stalledUP", "forcedUP", "queuedUP", "checkingUP"})
_TOPIC_RE = re.compile(r"topic=(\d+)")


@lru_cache(maxsize=20_000)
def _infohash(path: str, _mtime_ns: int) -> str:
    """Infohash of a .torrent file; cached, the files never change in place."""
    from backend.torrent_verify import read_infohash
    try:
        return read_infohash(path).lower()
    except (OSError, ValueError, KeyError, IndexError):
        return ""


def topic_torrents(torrents: list[dict], db_path: str | None = None) -> dict[str, dict]:
    """Match WTRF topics to the torrents fetched from them.

    A download is found again by its seed folder, else by the infohash of the saved
    .torrent, or of the repost that replaced it.

    Args:
        torrents: ``/api/v2/torrents/info`` rows.
        db_path: Optional database path override.

    Returns:
        ``{topic_id: {"lb": int, "state": str, "seeding": bool}}``, only topics whose
        torrent qBittorrent holds; a seeding one wins over any other of the same topic.
    """
    by_folder: dict[str, list[dict]] = {}
    by_hash: dict[str, dict] = {}
    for t in torrents:
        by_hash[(t.get("hash") or "").lower()] = t
        for key in {t.get("content_path"), t.get("root_path")} - {None, ""}:
            by_folder.setdefault(key.rstrip("/"), []).append(t)

    conn = get_connection(db_path)
    found: list[tuple[str, int, dict]] = []
    for row in conn.execute(
        "SELECT topic_url, lb_number, seed_folder, torrent_path FROM wtrf_downloads"
        " WHERE status IN ('qbt_added', 'downloaded', 'retired') AND topic_url IS NOT NULL"
    ):
        hits = by_folder.get((row["seed_folder"] or "").rstrip("/"), [])
        # A folder can serve several topics' torrents, and a file name can repeat.
        if len(hits) != 1 and row["torrent_path"]:
            path = Path(row["torrent_path"])
            try:
                own = by_hash.get(_infohash(str(path), path.stat().st_mtime_ns))
            except OSError:
                own = None
            hits = [own] if own else hits
        found += [(row["topic_url"], row["lb_number"], t) for t in hits]
    for row in conn.execute("SELECT topic_url, post_url, lb_number, old_infohash, new_infohash"
                            " FROM wtrf_reposts"):
        for url in {row["topic_url"], row["post_url"]} - {None}:
            found += [(url, row["lb_number"], by_hash[h.lower()])
                      for h in (row["old_infohash"], row["new_infohash"])
                      if h and h.lower() in by_hash]

    out: dict[str, dict] = {}
    for url, lb, torrent in found:
        topic = _TOPIC_RE.search(url)
        if not topic:
            continue
        seeding = torrent["state"] in SEEDING_STATES
        if topic[1] not in out or (seeding and not out[topic[1]]["seeding"]):
            out[topic[1]] = {"lb": lb, "state": torrent["state"], "seeding": seeding}
    return out
