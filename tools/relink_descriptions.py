#!/usr/bin/env python3
"""Put the linked LB numbers back into descriptions stored before BUG-401 (TODO-379).

The old scraper dropped the text of links, so "same recording as LB-1706 but better"
was stored as "same recording as" / "but better". This re-reads the cached pages in
data/site/detail and updates entries.description only, and only where the stored text
is exactly what an old parser made of that page: either the description paragraphs, or
(older still) all paragraphs with the track list included. The rest is left alone.

Dry run by default; --apply backs the database up to data/backups first.
"""
from __future__ import annotations

import argparse
import csv
import logging
import re
import sqlite3
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bs4 import BeautifulSoup  # noqa: E402

from backend import paths  # noqa: E402
from backend.scraper import SITE_DETAIL_DIR, page_texts, split_setlist  # noqa: E402

logger = logging.getLogger("relink_descriptions")

_LB_RE = re.compile(r"LB-?\s*\d+", re.IGNORECASE)


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def relink(html: str, stored: str) -> tuple[str, str | None]:
    """Work out the description with its links for one cached page.

    Args:
        html: The cached detail page.
        stored: ``entries.description`` as it is now.

    Returns:
        ``(outcome, new_description)``; the description only for ``"update"``. Other
        outcomes: ``"current"`` (nothing missing), ``"edited"`` (the stored text is not
        the old parser's) and ``"unsafe"`` (more than LB numbers would change).
    """
    new_texts = page_texts(BeautifulSoup(html, "lxml"))
    old_texts = page_texts(BeautifulSoup(html, "lxml"), keep_links=False)
    for shape in (lambda t: split_setlist(t)[0], lambda t: t):
        new, old = "\n\n".join(shape(new_texts)), "\n\n".join(shape(old_texts))
        if stored == new:
            return "current", None
        if stored == old:
            break
    else:
        return "edited", None
    # Taking the regained LB numbers out again must give the stored text, bar whitespace.
    kept = Counter(_squash(m) for m in _LB_RE.findall(old))
    regained = Counter(_squash(m) for m in _LB_RE.findall(new)) - kept
    if not regained or len(_squash(new)) - len(_squash(old)) != sum(
            len(k) * n for k, n in regained.items()):
        return "unsafe", None
    return "update", new


def _job(item: tuple[int, str, str]) -> tuple[int, str, str, str | None]:
    lb, path, stored = item
    html = Path(path).read_text(encoding="utf-8", errors="replace")
    outcome, new = relink(html, stored)
    return lb, outcome, stored, new


def plan(conn: sqlite3.Connection, detail_dir: Path) -> list[tuple[int, str, str, str | None]]:
    """Check every public entry that has a cached page."""
    items = []
    for lb, desc in conn.execute("SELECT lb_number, COALESCE(description, '') FROM entries"
                                 " WHERE status = 'ok' AND metadata_source IS NULL"):
        page = detail_dir / f"LB-{lb:05d}.html"
        if page.exists():
            items.append((lb, str(page), desc))
    with ProcessPoolExecutor(max_workers=6) as pool:
        return list(pool.map(_job, items, chunksize=100))


def main() -> int:
    """Command line entry point."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    db_path = paths.DATA_DIR / "losslessbob.db"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    rows = plan(conn, SITE_DETAIL_DIR)
    conn.close()
    updates = [(new, lb, old) for lb, outcome, old, new in rows if outcome == "update"]
    logger.info("pages checked: %d  %s", len(rows), dict(Counter(r[1] for r in rows)))
    report = paths.DATA_DIR / "logs" / f"relink_descriptions_{stamp}.csv"
    with report.open("w", newline="", encoding="utf-8") as fh:
        out = csv.writer(fh)
        out.writerow(["lb_number", "outcome", "old", "new"])
        out.writerows((lb, o, old, new or "") for lb, o, old, new in rows if o != "current")
    logger.info("report: %s", report)
    if not args.apply:
        logger.info("dry run: nothing written (use --apply)")
        return 0
    backup = paths.DATA_DIR / "backups" / f"losslessbob_preRelink_{stamp}.db"
    conn = sqlite3.connect(db_path, timeout=60)
    with sqlite3.connect(backup) as dst:
        conn.backup(dst)
        if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            logger.error("backup failed its check; nothing written")
            return 1
    with conn:
        n = sum(conn.execute("UPDATE entries SET description = ? WHERE lb_number = ?"
                             " AND description = ?", u).rowcount for u in updates)
    logger.info("backup: %s\nupdated: %d of %d", backup, n, len(updates))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
