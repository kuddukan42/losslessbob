#!/usr/bin/env python3
"""List recordings that are certainly NOT any tape LB already has.

Built to be trusted, not complete: a recording is listed only when each LB copy
of its date was proven to be a different tape (see tools/tape_identity.py).
Anything borderline, unaligned, or with an LB copy we cannot hear is left off.
Audio and the app DB are only read.

Usage:
  .venv/bin/python3 tools/find_unique_tapes.py ROOT [--workers N] [--limit N]

Results (resumable) go to data/exports/unique_tapes/<root>/: ``unique.csv`` is the
list, ``all.csv`` says why each other recording was left off.

Cutoff: on 336 labelled LB pairs (2026-12-13) 7 of 227 "same tape" pairs scored
below 0.50, and LB's notes support that label for only one of them. About a
quarter of truly different pairs score that low, so unique tapes will be missed.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import multiprocessing as mp
import os
import re
import sqlite3
import sys
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from concert_ranker.lb import repo  # noqa: E402
from concert_ranker.scan import find_audio_files  # noqa: E402
from tools.compare_folder_quality import identify, load_library  # noqa: E402
from tools.tape_identity import FPS, aligned, compare, decode, features  # noqa: E402

log = logging.getLogger("find_unique_tapes")

OUT_ROOT = repo.default_db_path().parent / "exports" / "unique_tapes"
DIFFERENT_MEDIAN = 0.50    # typical agreement must be below this
DIFFERENT_P90 = 0.62       # and even the best tenth of windows below this
SAME_MEDIAN = 0.70         # two new recordings at or above this are one tape
MIN_ALIGNED = 12           # of 24 windows: proof the same show was compared
QUICK_WINDOWS = 6          # cheap first pass that drops obvious copies
QUICK_SAME = 0.65
MIN_MINUTES = 30
# The owner's own folder notes, e.g. "same as LB-598", "SAME, a touch less crisp".
_SAME_NOTE_RE = re.compile(r"\bsame\b|\bdup(?:e|licate)?\b", re.I)


def verdict(windows: list[dict]) -> tuple[str, float | None, float | None]:
    """Classify a comparison as ``different``, ``unclear`` or ``unaligned``.

    Returns:
        ``(verdict, median, 90th percentile)`` of the aligned windows' agreement.
    """
    good = [w["fine"] for w in aligned(windows)]
    if len(good) < MIN_ALIGNED:
        return "unaligned", None, None
    med, p90 = (float(np.percentile(good, q)) for q in (50, 90))
    different = med < DIFFERENT_MEDIAN and p90 < DIFFERENT_P90
    return ("different" if different else "unclear"), med, p90


def feature_path(key: str, cache: Path) -> Path:
    """Cache file for a recording (about 12 MB each)."""
    return cache / f"{hashlib.sha1(key.encode('utf-8', 'surrogateescape')).hexdigest()}.npy"


def cached_features(key: str, files: list[Path], cache: Path) -> np.ndarray:
    """Return a recording's features, decoding only on the first request."""
    path = feature_path(key, cache)
    if not path.exists():
        tmp = path.with_suffix(f".{os.getpid()}.tmp.npy")
        np.save(tmp, features(decode(files)).astype(np.float16))
        tmp.replace(path)
    return np.load(path).astype(np.float32)


def check(job: tuple[str, list[Path], list[tuple[int, str]], Path]) -> dict:
    """Worker: compare one recording with every LB copy, stopping at the first doubt."""
    key, audio, copies, cache = job
    out = {"key": key, "result": "unique", "worst_lb": None, "worst": -1.0, "p90": None}
    try:
        mine = cached_features(key, audio, cache)
        out["minutes"] = round(len(mine) / FPS / 60, 1)
        if out["minutes"] < MIN_MINUTES:
            return out | {"result": f"shorter than {MIN_MINUTES} min"}
        for lb, folder in copies:
            theirs = cached_features(folder, find_audio_files(folder), cache)
            quick = [w["fine"] for w in aligned(compare(mine, theirs, QUICK_WINDOWS))]
            if len(quick) >= 4 and float(np.median(quick)) >= QUICK_SAME:
                return out | {"result": "matches or may match", "worst_lb": lb,
                              "worst": round(float(np.median(quick)), 3)}
            kind, med, p90 = verdict(compare(mine, theirs))
            if kind != "different":
                why = "matches or may match" if kind == "unclear" else "could not be lined up with"
                return out | {"result": why, "worst_lb": lb,
                              "worst": None if med is None else round(med, 3)}
            if med > out["worst"]:
                out |= {"worst_lb": lb, "worst": round(med, 3), "p90": round(p90, 3)}
        return out
    except Exception as e:  # noqa: BLE001 -- one bad folder must not stop the batch
        return out | {"result": f"error: {e}"}


def check_date(jobs: list[tuple[str, list[Path], list[tuple[int, str]], Path]]) -> list[dict]:
    """Worker: check every recording of one date, then drop the cached features.

    Only unique recordings keep theirs, for the comparison with each other;
    caching the whole library would take about 80 GB.
    """
    results = [check(j) for j in jobs]
    for (key, _, copies, cache), res in zip(jobs, results, strict=True):
        for name in [folder for _, folder in copies] + [key] * (res["result"] != "unique"):
            feature_path(name, cache).unlink(missing_ok=True)
    return results


def screen(rec: dict, held: dict[int, str], library: dict[str, list[dict]]) -> str:
    """Return why *rec* cannot be a certain find, or ``""`` to compare its audio."""
    if rec["owner"]:
        return f"same files as LB-{rec['owner']}"
    if rec["lossy"]:
        return rec["lossy"]
    if not rec["date"] or rec["ambiguous"] or rec["date_from"] == "notes":
        return "no certain date"
    if _SAME_NOTE_RE.search(rec["folder"]):
        return "folder name says it is a duplicate"
    entries = library.get(rec["date"], [])
    if not entries:
        return "LB has no entry for this date"
    absent = [e["lb"] for e in entries if not os.path.isdir(held.get(e["lb"], ""))]
    if absent:
        return "LB copy not available to compare: " + " ".join(f"LB-{n}" for n in absent)
    return ""


def group_new(rows: list[dict], cache: Path) -> None:
    """Mark unique recordings of one date that are copies of each other."""
    for i, r in enumerate(rows):
        r["also"] = ""
        for o in rows[:i]:
            if o["date"] != r["date"]:
                continue
            a, b = (cached_features(x["key"], x["audio"], cache) for x in (r, o))
            kind, med, _ = verdict(compare(a, b))
            if kind != "different":
                word = "same tape as" if med and med >= SAME_MEDIAN else "possibly same tape as"
                r["also"] = f"{word} {o['folder']}"
                break


def main(argv: list[str] | None = None) -> int:
    """Run the search; see the module docstring."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", type=Path)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0, help="stop after N dates")
    ap.add_argument("--db", type=Path, default=repo.default_db_path())
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    say = sys.stdout.write

    root = args.root.resolve()
    out = OUT_ROOT / re.sub(r"\W+", "_", str(root)).strip("_")
    cache = out / "features"
    cache.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(f"{args.db.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    library, _ = load_library(conn)
    held = {r[0]: r[1] for r in conn.execute("SELECT lb_number, disk_path FROM my_collection")}

    recs = identify(root, conn, library)
    done_path = out / "checked.jsonl"
    done: dict[str, dict] = {}
    if done_path.exists():
        for line in done_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                done[row["key"]] = row
            except ValueError:
                log.warning("skipping damaged line in %s", done_path)
    jobs: dict[str, list] = {}
    for r in recs:
        r["why"] = screen(r, held, library)
        copies = [(e["lb"], held[e["lb"]]) for e in library.get(r["date"], [])
                  ] if not r["why"] else []
        # A new LB entry for the date, or a moved copy, must be checked again.
        r["key"] = f"{r['path']}|{len(r['audio'])}|{sorted(copies)}"
        if not r["why"] and r["key"] not in done:
            jobs.setdefault(r["date"], []).append((r["key"], r["audio"], copies, cache))
    dates = [jobs[d] for d in sorted(jobs)]
    if args.limit:
        dates = dates[:args.limit]
    total, i = sum(map(len, dates)), 0
    say(f"{len(recs)} recordings, {total} to compare on {len(dates)} dates\n")
    sys.stdout.flush()
    if dates:
        with done_path.open("a", encoding="utf-8") as fh, \
                mp.get_context("spawn").Pool(min(args.workers, len(dates))) as pool:
            for res in (x for batch in pool.imap_unordered(check_date, dates) for x in batch):
                i += 1
                done[res["key"]] = res
                if not res["result"].startswith("error"):      # errors are retried
                    fh.write(json.dumps(res) + "\n")
                    fh.flush()
                lb = f" LB-{res['worst_lb']}" if res["worst_lb"] else ""
                say(f"[{i}/{total}] {Path(res['key'].split('|')[0]).name}: "
                    f"{res['result']}{lb}\n")
                sys.stdout.flush()

    rows = []
    for r in recs:
        res = done.get(r["key"], {})
        rows.append({"date": r["date"], "folder": r["folder"], "cls": r["cls"],
                     "result": r["why"] or res.get("result", "not compared yet"),
                     "minutes": res.get("minutes"), "closest_lb": res.get("worst_lb"),
                     "closest_score": res.get("worst"), "closest_p90": res.get("p90"),
                     "n_lb": len(library.get(r["date"], [])),
                     "key": r["key"], "audio": r["audio"]})
    unique = sorted((r for r in rows if r["result"] == "unique"),
                    key=lambda r: (r["date"], r["folder"]))
    group_new(unique, cache)
    cols = ["date", "folder", "cls", "minutes", "n_lb", "closest_lb", "closest_score",
            "closest_p90"]
    for name, data, fields in (("unique.csv", unique, [*cols, "also"]),
                               ("all.csv", rows, ["result", *cols])):
        with (out / name).open("w", newline="", encoding="utf-8",
                               errors="surrogateescape") as fh:
            w = csv.DictWriter(fh, fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(data)
    say(f"\n{sum(not r['also'] for r in unique)} unique tapes ({len(unique)} folders)\n")
    for r in unique:
        say(f"{r['date']}  {r['minutes']:>5} min  closest LB-{r['closest_lb']:05d} "
            f"{r['closest_score']:.2f}  {r['folder']}{'  [' + r['also'] + ']' if r['also'] else ''}\n")
    say(f"Lists: {out}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
