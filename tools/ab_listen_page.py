#!/usr/bin/env python3
"""Build a local A/B listening page for pairs of LB recordings.

For each pair, three excerpts are cut from both recordings, lined up on the
waveform (also across a speed difference), level-matched, and put on one page
with LB's own words about the pair. Verdicts stay in the browser and can be
copied as text. The collection is only read.

Usage:
  .venv/bin/python3 tools/ab_listen_page.py            # false-merge census + TODO-234
  .venv/bin/python3 tools/ab_listen_page.py 1978-06-20:6548:1234 ...
"""
from __future__ import annotations

import argparse
import base64
import html
import json
import logging
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

import numpy as np
from scipy import fft

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools" / "tapematch")]

from tapematch import ingest  # noqa: E402

from backend import ab_clips  # noqa: E402
from backend.paths import DATA_DIR, DB_PATH  # noqa: E402
from backend.tmp_utils import audio_tmp_dir  # noqa: E402

log = logging.getLogger("ab_listen")
OBS_DB = ROOT / "tools" / "tapematch" / "observations.db"
QUEUE = DATA_DIR / "tapematch" / "false_merge_queue.json"
OUT_DIR = DATA_DIR / "exports" / "ab_listen"
TEMPLATE = Path(__file__).with_suffix(".template.html")
AUDIO_EXTS = {".flac", ".shn", ".wav", ".ape", ".wv", ".m4a", ".mp3"}
# TODO-234: two dates left open for a listen (SERIES_CONFLICT_REVIEW.md).
SERIES_PAIRS = (
    ("1997-04-05", 3344, 8854), ("1997-04-05", 3344, 9240), ("1997-04-05", 3559, 8854),
    ("1995-03-16", 1618, 5768), ("1995-03-16", 556, 5768), ("1995-03-16", 556, 1618),
)
POSITIONS = (0.2, 0.5, 0.8)
CLIP_SEC = 24
ALIGN_SR = 4000
TEMPLATE_SEC = 3.0
# Tried in order: (seconds searched each way, speed ratios). Most pairs need only the first.
SEARCHES = ((400, 1 + np.arange(-0.0009, 0.00091, 0.0003)),
            (120, 1 + np.arange(-0.045, 0.04501, 0.0003)))
MATCH_MIN = 0.4  # different tapes of one show reach 0.33 by chance; same tapes 0.6-1.0


def find_match(template: np.ndarray, target: np.ndarray, ratios: np.ndarray
               ) -> tuple[float, float, float]:
    """Find a short excerpt inside a longer one, allowing for a speed difference.

    Args:
        template: Excerpt with 10% spare samples, centred on the wanted moment.
        target: Longer signal to search, at the same sample rate.
        ratios: Speed ratios to try.

    Returns:
        ``(correlation, ratio, centre)``: centre is the matching sample in target.
    """
    n = round(len(template) / 1.1)
    n -= (len(template) - n) % 2  # same centre sample, so speed 1.0 needs no interpolation
    size = fft.next_fast_len(len(target) + n, real=True)
    spectrum = fft.rfft(target, size)
    power = np.concatenate([[0.0], np.cumsum(target.astype("f8") ** 2)])
    energy = np.sqrt(np.maximum(power[n:] - power[:-n], 0))
    energy = np.maximum(energy, 0.05 * np.median(energy)) + 1e-9
    steps, mid = np.arange(n) - (n - 1) / 2, (len(template) - 1) / 2
    best = (0.0, 1.0, len(target) / 2)
    for ratio in ratios:
        x = np.interp(mid + steps * ratio, np.arange(len(template)), template)
        x -= x.mean()
        norm = np.linalg.norm(x)
        if norm < 1e-6:
            continue
        corr = np.abs(fft.irfft(spectrum * fft.rfft(x / norm, size).conj(), size))
        corr = corr[:len(target) - n + 1] / energy
        k = int(corr.argmax())
        if corr[k] > best[0]:
            best = (float(corr[k]), float(ratio), k + n / 2)
    return best


class Recording:
    """One LB folder as a continuous stream of its tracks."""

    def __init__(self, folder: str, trim_head: float, perf_sec: float) -> None:
        self.files = [str(p) for p in ingest.list_tracks(Path(folder), AUDIO_EXTS)]
        self.durations = [ab_clips._ffprobe_duration(f) for f in self.files]
        self.total = sum(self.durations)
        self.head = trim_head or 0.0
        self.perf = perf_sec or self.total - self.head

    def cut(self, start: float, dur: float, out: Path) -> float:
        """Write ``dur`` seconds from ``start`` to a WAV; return the start used."""
        start = max(0.0, min(start, self.total - dur))
        segments = ab_clips.plan_extraction(self.durations, start, dur)
        ab_clips._extract_clip(self.files, segments, str(out))
        return start

    def mono(self, start: float, dur: float, tmp: Path) -> tuple[np.ndarray, float]:
        """Return a high-passed low-rate mono excerpt and the start used."""
        wav = tmp / "m.wav"
        start = self.cut(start, dur, wav)
        raw = subprocess.run(
            [ab_clips.FFMPEG_BIN, "-v", "error", "-i", str(wav), "-ac", "1", "-ar",
             str(ALIGN_SR), "-f", "f32le", "-"], capture_output=True, check=True).stdout
        return np.diff(np.frombuffer(raw, "f4")), start


def build_pair(job: dict) -> dict:
    """Cut the excerpts of one pair and return the job with its clips added."""
    tmp = Path(tempfile.mkdtemp(prefix="ab_listen_", dir=audio_tmp_dir()))
    job["clips"] = []
    try:
        a, b = (Recording(*job[side]) for side in ("rec_a", "rec_b"))
        for pos in POSITIONS:
            # By elapsed time: one recording may simply hold more songs.
            into_show = pos * min(a.perf, b.perf)
            at, guess = a.head + into_show, b.head + into_show
            template, t0 = a.mono(at - TEMPLATE_SEC * 0.55, TEMPLATE_SEC * 1.1, tmp)
            for reach, ratios in SEARCHES:
                target, b0 = b.mono(guess - reach, min(2 * reach, b.total), tmp)
                corr, ratio, centre = find_match(template, target, ratios)
                if corr >= MATCH_MIN:
                    break
            matched = corr >= MATCH_MIN
            at = t0 + len(template) / 2 / ALIGN_SR
            # A ratio r reads A r times faster, so B plays 1/r as many seconds.
            factor = 1 / ratio if matched else 1.0
            where = b0 + centre / ALIGN_SR if matched else guess
            sounds = []
            for rec, mid, speed in ((a, at, 1.0), (b, where, factor)):
                raw, wav = tmp / "raw.wav", tmp / "out.wav"
                rec.cut(mid - CLIP_SEC * speed / 2, CLIP_SEC * speed, raw)
                gain = ab_clips.compute_gain_db(*ab_clips._measure_rms_dbfs(str(raw)))
                ab_clips._finalize_clip(str(raw), str(wav), speed, gain)
                sound = subprocess.run(
                    [ab_clips.FFMPEG_BIN, "-v", "error", "-i", str(wav), "-c:a", "libopus",
                     "-b:a", "192k", "-f", "ogg", "-"], capture_output=True, check=True).stdout
                sounds.append(base64.b64encode(sound).decode())
            # A script, because a page opened from disk may not fetch() audio, and only
            # decoded audio lets A and B run on one clock.
            name = f"{job['date']}_{job['lb_a']}-{job['lb_b']}_{int(pos * 100)}.js"
            (OUT_DIR / name).write_text(f"clip({json.dumps(name)},{json.dumps(sounds)})")
            job["clips"].append({"src": name, "at": round(at),
                                 "match": round(corr, 2) if matched else None,
                                 "speed": round((factor - 1) * 100, 2) if matched else None})
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError,
            ab_clips.AbClipError) as exc:
        job["error"] = f"{type(exc).__name__}: {exc}"[:300]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return job


def quote(text: str | None, other: int) -> str:
    """Return the words around each mention of the other LB number."""
    hits = re.finditer(rf"LB-?0*{other}\b", text or "", re.I)
    parts = [" ".join(text[max(0, m.start() - 160):m.end() + 160].split()) for m in hits]
    return " … ".join(parts[:2])


def load_jobs(pairs: list[tuple[str, int, int, str]]) -> list[dict]:
    """Look up folders, measurements and LB's text for each pair."""
    obs = sqlite3.connect(f"file:{OBS_DB}?mode=ro", uri=True)
    app = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    jobs = []
    for date, lb_a, lb_b, group in pairs:
        row = obs.execute("SELECT corr, run_id FROM latest_pairs WHERE concert_date=? AND "
                          "((lb_a=? AND lb_b=?) OR (lb_a=? AND lb_b=?))",
                          (date, lb_a, lb_b, lb_b, lb_a)).fetchone() or (None, None)
        job = {"date": date, "lb_a": lb_a, "lb_b": lb_b, "group": group, "corr": row[0]}
        for side, lb, other in (("a", lb_a, lb_b), ("b", lb_b, lb_a)):
            src = obs.execute("SELECT trim_head_sec, perf_dur_sec FROM sources WHERE "
                              "run_id=? AND lb_number=?", (row[1], lb)).fetchone() or (0, 0)
            folder = app.execute("SELECT disk_path FROM my_collection WHERE lb_number=?",
                                 (lb,)).fetchone()
            entry = app.execute("SELECT description, location, rating, source_type FROM "
                                "entries WHERE lb_number=?", (lb,)).fetchone()
            job["rec_" + side] = (folder[0] if folder else "", *src)
            job["quote_" + side] = quote(entry[0] if entry else "", other)
            job["info_" + side] = " · ".join(str(x) for x in (entry or ())[2:] if x)
            job["place"] = entry[1] if entry else ""
        jobs.append(job)
    return jobs


def main() -> int:
    """Build the clips and the page."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("pairs", nargs="*", metavar="DATE:LB:LB")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    if args.pairs:
        split = [p.split(":") for p in args.pairs]
        pairs = [(d, int(a), int(b), "Chosen pairs") for d, a, b in split]
    else:
        queue = json.loads(QUEUE.read_text())["queues"]["lb_error_candidate"]
        pairs = [(r["concert_date"], r["lb_a"], r["lb_b"],
                  "LB says different, the audio matches (TODO-336)") for r in queue]
        pairs += [(*p, "Same tape or not? Two open dates (TODO-234)") for p in SERIES_PAIRS]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(args.workers, mp_context=get_context("fork")) as pool:
        jobs = []
        for job in pool.map(build_pair, load_jobs(pairs)):
            log.info("%s LB-%s / LB-%s: %s", job["date"], job["lb_a"], job["lb_b"],
                     job.get("error") or [(c["match"], c["speed"]) for c in job["clips"]])
            jobs.append({k: v for k, v in job.items() if not k.startswith("rec_")})
    data = html.escape(json.dumps(jobs), quote=False)
    page = OUT_DIR / "index.html"
    page.write_text(TEMPLATE.read_text().replace("__DATA__", data))
    log.info("%s", page)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
