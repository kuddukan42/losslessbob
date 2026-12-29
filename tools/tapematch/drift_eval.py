#!/usr/bin/env python3
"""Score tapematch.drift on labelled pairs (TODO-388). Read-only on the collection.

Usage:
  .venv/bin/python3 tools/tapematch/drift_eval.py --out F [--dates N] [--seed S]
      [--paths-db DB] [--pairs-from F [--min-median M] [--known N]] [--gaps]
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1])]

from tapematch import drift, ingest  # noqa: E402

from backend.paths import DB_PATH  # noqa: E402

AUDIO_EXTS = {".flac", ".shn", ".wav", ".ape", ".wv", ".m4a", ".mp3", ".aif", ".aiff"}


def decode(folder: str) -> tuple[np.ndarray, list[float]]:
    """Decode a folder's tracks, in ingest order: prepared signal and track ends (s)."""
    parts = []
    for track in ingest.list_tracks(Path(folder), AUDIO_EXTS):
        raw = subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-i", str(track), "-map", "0:a:0", "-ac", "1",
             "-ar", str(drift.SR), "-f", "f32le", "-"], capture_output=True, timeout=600).stdout
        parts.append(np.frombuffer(raw[:len(raw) // 4 * 4], "f4"))
    ends = np.cumsum([len(p) for p in parts])[:-1] / drift.SR
    return drift.prepare(np.concatenate(parts)), ends.tolist()


def run_date(date: str, pairs: list[dict], paths: dict[int, str],
             gaps: bool = False) -> list[dict]:
    """Score every pair of one date; ``gaps`` also searches lost stretches everywhere."""
    started, audio = time.time(), {}
    for pair in pairs:
        for lb in (pair["a"], pair["b"]):
            if lb not in audio:
                try:
                    audio[lb] = decode(paths[lb])
                except (KeyError, ValueError, OSError, subprocess.SubprocessError) as exc:
                    audio[lb] = None
                    pair["error"] = f"LB-{lb}: {exc!r}"[:200]
    loaded = time.time() - started
    for pair in pairs:
        a, b = audio[pair["a"]], audio[pair["b"]]
        if a is None or b is None or min(len(a[0]), len(b[0])) < 60 * drift.SR:
            pair.setdefault("error", "too short")
            continue
        t = time.time()
        m = drift.drift_match(a[0], b[0])
        if gaps:
            pair["median_before"] = round(m.median, 3)
            m = drift.fill_gaps(a[0], b[0], m)
        crowd = drift.crowd_match(a[0], b[0], m, a[1])
        pair.update(lock=round(m.lock_corr, 3), ratio=round(m.lock_ratio, 5),
                    median=round(m.median, 3), corrs=[round(c, 2) for c in m.corrs],
                    lags=[round(x, 2) for x in m.lags], sec=round(time.time() - t, 1),
                    load=round(loaded, 1), date=date, share=round(crowd.share, 3),
                    crowd=[round(c, 2) for c in crowd.crowd],
                    music=[round(c, 2) for c in crowd.music])
    return pairs


def main() -> int:
    """Run the evaluation."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--dates", type=int, default=0, help="random sample of dates (0 = all)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--labels", type=Path, default=HERE / "regression_set_v3.json")
    ap.add_argument("--paths-db", type=Path, default=DB_PATH)
    ap.add_argument("--pairs-from", type=Path, help="only pairs of this earlier output")
    ap.add_argument("--min-median", type=float, default=0.3)
    ap.add_argument("--known", type=int, default=100, help="links already found to include")
    ap.add_argument("--gaps", action="store_true", help="search lost stretches everywhere")
    args = ap.parse_args()
    frozen = json.loads(args.labels.read_text())
    obs = sqlite3.connect(f"file:{HERE / 'observations.db'}?mode=ro", uri=True)
    corr = {(d, min(a, b), max(a, b)): (c, v) for d, a, b, c, v in obs.execute(
        "SELECT concert_date, lb_a, lb_b, corr, tapematch_verdict FROM latest_pairs")}
    by_date: dict[str, list[dict]] = {}
    for label, rows in (("same", frozen["positives"]), ("diff", frozen["negatives"])):
        for a, b, date in rows:
            c, verdict = corr.get((date, min(a, b), max(a, b)), (None, None))
            if a != b:
                by_date.setdefault(date, []).append(
                    {"a": a, "b": b, "label": label, "corr": c, "verdict": verdict})
    if args.pairs_from:
        rows = [r for r in map(json.loads, args.pairs_from.open())
                if r.get("median", 0) >= args.min_median]
        known = [r for r in rows if (r["label"], r["verdict"]) == ("same", "same_family")]
        rows = [r for r in rows if r not in known] + random.Random(args.seed).sample(
            known, min(args.known, len(known)))
        keep = {(r["date"], r["a"], r["b"]) for r in rows}
        by_date = {d: k for d, v in by_date.items()
                   if (k := [p for p in v if (d, p["a"], p["b"]) in keep])}
    dates = sorted(by_date)
    if args.dates:
        dates = random.Random(args.seed).sample(dates, args.dates)
    done = {json.loads(x)["date"] for x in args.out.open()} if args.out.exists() else set()
    paths = dict(sqlite3.connect(f"file:{args.paths_db}?mode=ro", uri=True).execute(
        "SELECT lb_number, disk_path FROM my_collection"))
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    with ProcessPoolExecutor(args.workers) as pool, args.out.open("a") as sink:
        jobs = [pool.submit(run_date, d, by_date[d], paths, args.gaps) for d in dates if d not in done]
        for n, job in enumerate(as_completed(jobs), 1):
            for row in job.result():
                sink.write(json.dumps({"date": "", **row}) + "\n")
            sink.flush()
            if n % 10 == 0:
                sys.stdout.write(f"{n}/{len(jobs)} dates\n")
                sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
