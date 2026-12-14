"""Canonical folder names for the move to the new drive (TODO-378).

``YYYY-MM-DD Place (LB-NNNNN)[-NFT]``, as the app's rename step builds it. A folder
holding several LB numbers is named after its first one; the app DB links the others.
Names the DB cannot give well come from ``lb_migrate_names.csv``, which can be edited.
Seed overlays are not handled here: their names belong to the torrents.
"""
from __future__ import annotations

import csv
import sqlite3
from pathlib import Path

from backend.folder_naming import canonical_name

OWN_NAMES = Path(__file__).resolve().parent / "lb_migrate_names.csv"


def own_names(path: Path = OWN_NAMES) -> dict[int, str]:
    """Read the hand-written names: ``{LB number: date and place}``."""
    with path.open(newline="", encoding="utf-8") as fh:
        return {int(r["lb"]): r["name"].strip() for r in csv.DictReader(fh)}


def folder_names(conn: sqlite3.Connection, private: dict[str, bool],
                 own: dict[int, str] | None = None) -> dict[str, str]:
    """Give every recorded collection folder its canonical name.

    Args:
        conn: App DB, only read.
        private: Whether a folder is filed as private.
        own: Hand-written names; read from the CSV when None.

    Returns:
        ``{folder: name}``. Of several LB numbers recorded for one folder the mainline
        one counts (what See Also / Duplicate links point to), else the lowest.
    """
    own = own_names() if own is None else own
    tables = {t[0] for t in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    cols = {r[1] for r in conn.execute("PRAGMA table_info(my_collection)")}
    facts = {lb: (d or "", p or "") for lb, d, p in conn.execute(
        "SELECT lb_number, date_str, location FROM entries")} if "entries" in tables else {}
    main = dict(conn.execute("SELECT alias_lb, canonical_lb FROM lb_alias")
                ) if "lb_alias" in tables else {}
    rows: dict[str, dict[int, int]] = {}
    xref = "xref" if "xref" in cols else "0"
    for path, lb, x in conn.execute(
            f"SELECT disk_path, lb_number, {xref} FROM my_collection"  # noqa: S608
            " WHERE disk_path LIKE '/%'"):
        rows.setdefault(path.rstrip("/"), {})[lb] = x or 0
    out = {}
    for path, held in rows.items():
        lb = min((n for n in held if main.get(n) not in held), default=min(held))
        out[path] = canonical_name(path.rsplit("/", 1)[-1], lb, *facts.get(lb, ("", "")),
                                        private.get(path, False), held[lb], own.get(lb, ""))
    return out
