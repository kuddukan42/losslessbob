#!/usr/bin/env python3
"""Build a standalone review page from a compare_folder_quality.py report.

Reads the report, its cached measurements and the app DB (read-only); no audio
drive is touched. The page suggests what to listen to, compares each recording
with every LB copy of its date, and keeps verdicts and notes in the browser,
with CSV/JSON export. Rebuilding keeps them: they are stored by folder name.

Usage:
  .venv/bin/python3 tools/quality_review_page.py ["/mnt/DYLAN3/No LB"]
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from concert_ranker.lb import repo  # noqa: E402
from tools.compare_folder_quality import OUT_ROOT, load_library  # noqa: E402

TEMPLATE = Path(__file__).with_suffix(".template.html")
VERDICTS = ("BETTER", "MAYBE", "SIMILAR", "WORSE", "PARTIAL", "NO_LB", "UNREADABLE")
# (metric, plain name, unit, +1 when higher is better / -1 lower / 0 neutral)
METRICS = (
    ("hiss_floor_db", "Hiss level", "dB", -1),
    ("presence_ratio_db", "Vocal presence", "dB", 1),
    ("mud_ratio_db", "Muddiness", "dB", -1),
    ("crowd_snr_db", "Music above crowd", "dB", 1),
    ("hf_ceiling_hz", "Highest treble", "Hz", 0),
)
_SOURCE = re.compile(r"\((?:my |DAT|D |Mat's)[^)]*\)")
_DATE = re.compile(r"^x?(?:\d{4}-[\dx]{2}-[\dx]{2}(?:_\d\d)?)\s*-?\s*")
_OTHER_ARTIST = re.compile(
    r"^gd\d|grateful dead|jerry garcia|norah jones|joan baez|joni mitchell|knopfler|"
    r"the band -|glyn johns|aui and his band", re.I)


def split_name(folder: str) -> tuple[str, str, str]:
    """Split a folder path into ``(place or name, source, giver's note)``.

    Only ``G Files`` names follow the "date place (source) note" pattern; any
    other folder only loses its leading date.
    """
    name = folder.rsplit("/", 1)[-1]
    if not folder.startswith("G Files/"):
        return _DATE.sub("", name).lstrip(" .-") or name, "", ""
    place = _DATE.sub("", name)
    hit = _SOURCE.search(place)
    if not hit:
        return place, "", ""
    source, note = hit[0][1:-1], place[hit.end():].strip(" -")
    if re.search(r"same|worse|better", source, re.I) and not note:
        source, _, note = source.partition(" - ")
    if note.startswith("(") and note.endswith(")") and note.count("(") == 1:
        note = note[1:-1]
    return place[:hit.start()].strip(" -") or name, source, note


def suggest(r: dict, note: str, best: dict | None) -> tuple[str, list[str]]:
    """Return ``(suggestion group, reasons)`` for one report row."""
    mins = float(r["minutes"] or 0)
    delta = float(r["delta"]) if r["delta"] else None
    why: list[str] = []
    if best and delta is not None:
        side = "above" if delta >= 0 else "below"
        why.append(f"Scores {abs(delta):.0f} points {side} LB's best copy, LB-{best['lb']}.")
        if best["score"] < 50 and delta > 0:
            why.append("LB's best copy scores low, so even a modest upgrade is useful.")
    best_min = (best or {}).get("dur") or 0
    if mins > 180 or (best_min and mins > 1.6 * best_min / 60):
        why.append(f"It runs {mins:.0f} minutes, so the folder may hold more than one recording.")
    if "different grading curves" in r["caveats"]:
        why.append("One is a soundboard and the other an audience tape, so the scores are not "
                   "directly comparable.")
    if "shorter" in r["caveats"]:
        why.append(f"It is {r['caveats'][r['caveats'].index('shorter'):].split(';')[0]}.")
    if r["verdict"] == "UNREADABLE" or "unreadable tracks" in r["caveats"]:
        why.append("The scan could not read this folder's audio."
                   if r["verdict"] == "UNREADABLE" else f"The scan hit {r['caveats']}.")
        return "broken", why
    if r["verdict"] == "NO_LB":
        why.append("LB has no entry for this date.")
        if "ambiguous" in r["caveats"] or "from notes" in r["caveats"]:
            why.append("The date is a guess, so check it first.")
        if mins < 10:
            why.append(f"It is only {mins:.0f} minutes long.")
        return "gap", why
    if r["verdict"] == "BETTER":
        return "first", why
    if r["verdict"] == "MAYBE":
        return "maybe", why
    if re.match(r"\(?(?:same, maybe )?better\b", note, re.I):
        why.append("His note rates it higher than the score does.")
        return "note", why
    return "other", why


def build(root: Path, out: Path) -> Path:
    """Write ``review.html`` next to the report and return its path."""
    conn = sqlite3.connect(f"{repo.default_db_path().resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    library, scan_id = load_library(conn)
    paths = {r[0]: r[1] for r in conn.execute(
        "SELECT lb_number, disk_path FROM my_collection WHERE disk_path <> ''")}
    measured: dict[str, dict] = {}
    with (out / "scans.jsonl").open(encoding="utf-8") as fh:
        for line in fh:
            rec = json.loads(line)
            measured[rec["key"].rsplit("|", 2)[0]] = rec["result"].get("metrics", {})
    with (out / "report.csv").open(newline="", encoding="utf-8") as fh:
        report = list(csv.DictReader(fh))

    def pick(metrics: dict) -> list[float | None]:
        return [None if metrics.get(m[0]) is None else round(metrics[m[0]], 1) for m in METRICS]

    items, lbs = [], {}
    for r in report:
        if r["verdict"] not in VERDICTS:
            continue
        copies = sorted(library.get(r["date"], []), key=lambda e: -(e["score"] or -1))
        best = next((e for e in copies if str(e["lb"]) == r["best_lb"]), None)
        place, source, note = split_name(r["folder"])
        group, why = suggest(r, note, best)
        for e in copies:
            if e["lb"] in lbs:
                continue
            row = conn.execute("SELECT metric_json FROM quality_recording_metrics "
                               "WHERE lb_number=? AND scan_id=?", (e["lb"], scan_id)).fetchone()
            lbs[e["lb"]] = {
                "score": None if e["score"] is None else round(e["score"], 1),
                "grade": e["grade"], "rating": e["rating"], "cls": e["cls"],
                "min": round((e["dur"] or 0) / 60) or None, "loc": e["location"],
                "path": paths.get(e["lb"]),
                "m": pick(json.loads(row[0])["metrics"]) if row else None}
        items.append({
            "id": r["folder"], "v": r["verdict"], "g": group, "date": r["date"],
            "place": place, "src": source, "note": note, "why": why,
            "score": float(r["score"]) if r["score"] else None, "grade": r["grade"],
            "cls": r["cls"], "min": round(float(r["minutes"])) if r["minutes"] else None,
            "delta": float(r["delta"]) if r["delta"] else None,
            "best": int(r["best_lb"]) if r["best_lb"] else None,
            "lbs": [e["lb"] for e in copies], "cav": r["caveats"],
            "other": bool(_OTHER_ARTIST.search(place)),
            "m": pick(measured.get(str(root / r["folder"]), {}))})
    items.sort(key=lambda i: (i["other"] and i["g"] == "gap", -(i["delta"] or -999), i["date"]))
    skipped = Counter(r["verdict"] for r in report if r["verdict"] not in VERDICTS)
    data = json.dumps({"root": str(root), "items": items, "lbs": lbs, "skipped": skipped,
                       "total": len(report), "metrics": [m[1:] for m in METRICS]},
                      ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    page = out / "review.html"
    page.write_text(TEMPLATE.read_text(encoding="utf-8").replace("/*DATA*/null", data),
                    encoding="utf-8", errors="replace")
    sys.stdout.write(f"{len(items):,} recordings, {dict(Counter(i['g'] for i in items))}\n{page}\n")
    return page


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", nargs="?", type=Path, default=Path("/mnt/DYLAN3/No LB"))
    ap.add_argument("--out", type=Path, help="folder holding report.csv")
    args = ap.parse_args(argv)
    slug = re.sub(r"[^A-Za-z0-9]+", "_", str(args.root)).strip("_")
    build(args.root, args.out or OUT_ROOT / slug)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
