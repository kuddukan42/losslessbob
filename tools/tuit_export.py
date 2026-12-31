#!/usr/bin/env python3
"""Write the TUIT spreadsheets: what is there, what was removed, what we could add.

Read-only apart from the CSV files in ``data/exports/tuit/``:

    on_tuit.csv   recordings on TUIT now, and whether qBittorrent seeds them
    removed.csv   recordings TUIT has taken down since we first saw them
    gaps.csv      public LBs in the collection with no recording on TUIT; shows
                  with nothing on TUIT at all come first, best LB rating first

It is as fresh as the last ``tools/tuit_sync.py --check-removed``, which also runs it.
"""
import argparse
import csv
import logging
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

_project_root = Path(__file__).resolve().parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from backend import paths  # noqa: E402
from backend.torrent_maker import _parse_date  # noqa: E402

logger = logging.getLogger("tuit_export")

RATINGS = ("A+", "A", "A-", "B+", "B", "B-", "C+", "C", "C-", "D+", "D", "D-", "F")
WORKING = 2  # qBittorrent's tracker status "working"
#: wanted_audio.csv problems starting with this are not a reason to hold an upload back.
NOT_NEEDED = "not needed"

ON_TUIT = ("lb_number", "date", "venue", "location", "source", "format", "quality", "taper",
           "seeders", "seeding", "rec_id", "link")
REMOVED = ("lb_number", "date", "venue", "location", "source", "format", "removed_at",
           "still_on_tuit_as", "seeding", "rec_id")
GAPS = ("lb_number", "date", "location", "rating", "category", "taper", "same_date_on_tuit",
        "linked_lb_on_tuit", "removed_rec", "problem_tracks", "folder")


def seeding_state() -> dict[str, str]:
    """Return ``{info_hash: state}`` from qBittorrent, empty when it is not reachable."""
    try:
        from tools.lb_migrate import qbt_session
        session, base = qbt_session()
        r = session.get(base + "/api/v2/torrents/info",
                        params={"includeTrackers": "true"}, timeout=60)
        r.raise_for_status()
        torrents = r.json()
    except Exception as exc:  # the lists are still worth having
        logger.warning("qBittorrent not reachable, 'seeding' left blank: %s", exc)
        return {}
    out = {}
    for t in torrents:
        ok = any(x.get("status") == WORKING for x in t.get("trackers", []))
        out[t["hash"].lower()] = ("stopped" if t["state"].startswith("stopped")
                                  else "incomplete" if t["progress"] < 1
                                  else "yes" if ok else "tracker error")
    return out


def problem_tracks(path: Path) -> Counter:
    """Count the tracks per LB that our copy lacks or has wrong (wanted_audio.csv)."""
    if not path.is_file():
        return Counter()
    with path.open(encoding="utf-8", newline="") as fh:
        return Counter(int(r["lb"]) for r in csv.DictReader(fh)
                       if not r["problem"].startswith(NOT_NEEDED))


def build(conn: sqlite3.Connection, seeding: dict[str, str],
          problems: Counter) -> dict[str, list[dict]]:
    """Compose the three lists.

    Args:
        conn: Connection to the app database (only read).
        seeding: Result of :func:`seeding_state`.
        problems: Result of :func:`problem_tracks`.

    Returns:
        ``{"on_tuit": rows, "removed": rows, "gaps": rows}``.
    """
    conn.row_factory = sqlite3.Row
    recs = [dict(r) for r in conn.execute(
        "SELECT rec_id, lb_number, date_str AS date, venue, location, source_type AS source,"
        " format, quality, taper, seeders, info_hash, detail_url AS link, removed_at"
        " FROM tuit_recordings ORDER BY date_str, rec_id")]
    for r in recs:
        state = seeding.get((r["info_hash"] or "").lower(), "no")
        r["seeding"] = state if seeding else ""
    live = [r for r in recs if not r["removed_at"]]
    removed = [r for r in recs if r["removed_at"]]
    by_lb = defaultdict(list)
    for r in live:
        by_lb[r["lb_number"]].append(r["rec_id"])
    for r in removed:
        there = by_lb[r["lb_number"]] if r["lb_number"] else []
        r["still_on_tuit_as"] = " ".join(map(str, there))
    dates = Counter(r["date"] for r in live)
    was = defaultdict(list)
    for r in removed:
        was[r["lb_number"]].append(str(r["rec_id"]))
    linked = defaultdict(set)
    for a, b in conn.execute("SELECT alias_lb, canonical_lb FROM lb_alias"):
        linked[a].add(b)
        linked[b].add(a)

    gaps = []
    for e in conn.execute(
            "SELECT m.lb_number, e.date_str, e.location, e.rating, e.lb_category, e.taper_name,"
            " MIN(c.disk_path) AS folder FROM my_collection c"
            " JOIN lb_master m ON m.lb_number = c.lb_number"
            " LEFT JOIN entries e ON e.lb_number = m.lb_number"
            " WHERE m.lb_status = 'public' GROUP BY m.lb_number"):
        lb = e["lb_number"]
        if by_lb.get(lb):
            continue
        date = _parse_date(e["date_str"] or "") or e["date_str"] or ""
        gaps.append({
            "lb_number": lb, "date": date, "location": e["location"],
            "rating": e["rating"], "category": e["lb_category"], "taper": e["taper_name"],
            "same_date_on_tuit": dates.get(date, 0),
            "linked_lb_on_tuit": " ".join(str(x) for x in sorted(linked[lb]) if by_lb.get(x)),
            "removed_rec": " ".join(was.get(lb, [])),
            "problem_tracks": problems.get(lb, 0) or "", "folder": e["folder"],
        })
    rank = {name: i for i, name in enumerate(RATINGS)}
    gaps.sort(key=lambda g: (g["same_date_on_tuit"] > 0, rank.get(g["rating"], len(rank)),
                             g["date"], g["lb_number"]))
    return {"on_tuit": live, "removed": removed, "gaps": gaps}


def export(out_dir: Path | None = None, db_path: Path | None = None) -> dict[str, int]:
    """Write the three CSV files.

    Args:
        out_dir: Target folder; ``data/exports/tuit`` when omitted.
        db_path: Database to read; the app's own when omitted.

    Returns:
        Number of rows per file.
    """
    out_dir = out_dir or paths.DATA_DIR / "exports" / "tuit"
    db_path = db_path or paths.DATA_DIR / "losslessbob.db"
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        lists = build(conn, seeding_state(), problem_tracks(
            paths.DATA_DIR / "exports" / "media8_audit" / "wanted_audio.csv"))
    finally:
        conn.close()
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, columns in (("on_tuit", ON_TUIT), ("removed", REMOVED), ("gaps", GAPS)):
        tmp = out_dir / f"{name}.csv.tmp"
        with tmp.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, columns, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(lists[name])
        tmp.replace(out_dir / f"{name}.csv")
    counts = {name: len(rows) for name, rows in lists.items()}
    logger.info("TUIT lists written to %s: %s", out_dir, counts)
    return counts


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--out-dir", type=Path, help="Target folder (default data/exports/tuit).")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    export(args.out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
