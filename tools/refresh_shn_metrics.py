#!/usr/bin/env python3
"""Re-measure the native-rate (treble) metrics of SHN recordings (TODO-387, BUG-412).

Those metrics were taken from the wrong part of each SHN track. Everything else in a
stored measurement came from a full decode and is kept. ``measure`` only reads the
collection and appends to a results file, so it can be stopped and restarted; files are
read one at a time and decoded in parallel. ``apply`` writes the results to a database.

Usage:
  .venv/bin/python3 tools/refresh_shn_metrics.py measure [--lb N ...] [--ext .flac] [--out F]
  .venv/bin/python3 tools/refresh_shn_metrics.py apply --db PATH [--out F]
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from concurrent.futures import Future, ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.paths import DATA_DIR, DB_PATH  # noqa: E402
from concert_ranker import features  # noqa: E402
from concert_ranker.audio.io import (  # noqa: E402
    UnreadableAudioError,
    _ffmpeg_decode,
    native_probe_from_samples,
)
from concert_ranker.config import NATIVE_SR  # noqa: E402
from concert_ranker.lb import repo  # noqa: E402
from concert_ranker.scan import aggregate_tracks, find_audio_files  # noqa: E402

log = logging.getLogger("refresh_shn")
OUT = DATA_DIR / "exports" / "shn_metrics_refresh.jsonl"
STAGING = Path("/dev/shm")
WORKERS = 14
LENGTH_TOLERANCE_SEC = 0.05  # guards against pairing a file with another stored track


def measure_track(path: str, duration: float) -> dict | str:
    """Return a track's native-rate metrics, or the reason there are none."""
    try:
        samples = _ffmpeg_decode(path, NATIVE_SR, channels=1)[:, 0]
        length = len(samples) / NATIVE_SR
        if abs(length - duration) > LENGTH_TOLERANCE_SEC:
            return f"length {length:.2f} s, stored {duration:.2f} s"
        return features.extract_hf_native(native_probe_from_samples(samples, NATIVE_SR))
    except UnreadableAudioError as exc:
        return str(exc)[:200]
    finally:
        os.unlink(path)


def match_tracks(files: list[Path], tracks: list[dict]) -> list[tuple[Path, int]] | None:
    """Pair a folder's files with its stored tracks, or None when they do not fit.

    The scan stored tracks in file order, without names, skipping unreadable files.
    """
    if len(files) != len(tracks):
        return None
    return list(zip(files, range(len(tracks)), strict=True))


def active_scan(conn: sqlite3.Connection) -> int:
    """Return the scan the app scores from."""
    row = conn.execute("SELECT scan_id FROM quality_recording_scores GROUP BY scan_id "
                       "ORDER BY COUNT(*) DESC LIMIT 1").fetchone()
    return int(row[0])


def measure(lbs: list[int] | None, ext: str, out: Path) -> int:
    """Measure every matching recording that is not in ``out`` yet."""
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    scan_id = active_scan(conn)
    done = {json.loads(line)["lb"] for line in out.open()} if out.exists() else set()
    todo = conn.execute(
        "SELECT q.lb_number, m.disk_path FROM quality_recording_metrics q "
        "JOIN my_collection m USING(lb_number) WHERE q.scan_id=? ORDER BY m.disk_path",
        (scan_id,)).fetchall()
    todo = [(lb, p) for lb, p in todo if lb not in done and (lbs is None or lb in lbs)]
    staging = Path(tempfile.mkdtemp(prefix="shn_refresh_", dir=STAGING))
    started, count, read = time.time(), 0, 0
    try:
        with ProcessPoolExecutor(WORKERS) as pool, out.open("a") as sink:
            running: list[Future] = []
            pending: list[tuple[int, str, dict[int, Future]]] = []

            def flush(wait: bool) -> None:
                while pending and (wait or all(f.done() for f in pending[0][2].values())):
                    lb, note, futures = pending.pop(0)
                    found = {i: f.result() for i, f in futures.items()}
                    sink.write(json.dumps({"lb": lb, "scan": scan_id, "note": note,
                                           "tracks": found}) + "\n")
                    sink.flush()

            for lb, folder in todo:
                files = find_audio_files(folder)
                if not any(f.suffix.lower() == ext for f in files):
                    continue
                stored = json.loads(conn.execute(
                    "SELECT metric_json FROM quality_recording_metrics WHERE lb_number=? "
                    "AND scan_id=?", (lb, scan_id)).fetchone()[0])["tracks"]
                matched = match_tracks(files, stored)
                note = "" if matched else f"{len(files)} files, {len(stored)} stored tracks"
                futures = {}
                for path, i in matched or []:
                    if path.suffix.lower() != ext:
                        continue
                    copy = staging / f"{lb}_{i}{ext}"
                    shutil.copyfile(path, copy)
                    read += copy.stat().st_size
                    futures[i] = pool.submit(measure_track, str(copy), stored[i]["duration_sec"])
                    running = [f for f in running if not f.done()] + [futures[i]]
                    while len(running) > 2 * WORKERS:  # bounds the memory used by copies
                        time.sleep(0.05)
                        running = [f for f in running if not f.done()]
                pending.append((lb, note, futures))
                flush(wait=False)
                count += 1
                if count % 25 == 0:
                    log.info("%d recordings, %.0f GB, %.0f min", count, read / 1e9,
                             (time.time() - started) / 60)
            flush(wait=True)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    log.info("done: %d recordings, %.0f GB, %.0f min", count, read / 1e9,
             (time.time() - started) / 60)
    return 0


def merge(stored: dict, found: dict[str, dict | str]) -> dict:
    """Return a stored measurement with its native-rate metrics replaced.

    Only metrics the measurement already holds are replaced, so recordings scanned
    before a metric existed stay comparable with the rest of their scan.
    """
    tracks = [dict(t) for t in stored["tracks"]]
    names: set[str] = set()
    for i, values in found.items():
        if isinstance(values, dict):
            track = tracks[int(i)]
            fresh = {k: v for k, v in repo._jsonable(values).items() if k in track}
            track.update(fresh)
            names |= fresh.keys()
    as_floats = [{k: math.nan if v is None else v for k, v in t.items()} for t in tracks]
    aggregate = repo._jsonable(aggregate_tracks(as_floats))
    metrics = {k: aggregate[k] if k in names else v for k, v in stored["metrics"].items()}
    return {**stored, "tracks": tracks, "metrics": metrics}


def apply(db: Path, out: Path) -> int:
    """Write the measured values into ``db``; scores are left to a rerank."""
    conn = sqlite3.connect(db, timeout=60)
    changed = 0
    with conn:
        for line in out.open():
            row = json.loads(line)
            if not row["tracks"]:
                continue
            key = (row["lb"], row["scan"])
            stored = json.loads(conn.execute(
                "SELECT metric_json FROM quality_recording_metrics WHERE lb_number=? "
                "AND scan_id=?", key).fetchone()[0])
            new = merge(stored, row["tracks"])
            if new != stored:
                conn.execute("UPDATE quality_recording_metrics SET metric_json=? WHERE "
                             "lb_number=? AND scan_id=?", (json.dumps(new, sort_keys=True), *key))
                changed += 1
    log.info("updated %d recordings", changed)
    return 0


def main() -> int:
    """Run one step."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("step", choices=("measure", "apply"))
    ap.add_argument("--lb", type=int, nargs="+")
    ap.add_argument("--ext", default=".shn")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--db", type=Path)
    args = ap.parse_args()
    if args.step == "measure":
        return measure(args.lb, args.ext, args.out)
    if args.db is None:
        ap.error("apply needs --db")
    return apply(args.db, args.out)


if __name__ == "__main__":
    raise SystemExit(main())
