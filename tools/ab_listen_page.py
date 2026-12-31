#!/usr/bin/env python3
"""Build a local A/B listening page for pairs of LB recordings.

For each pair, three excerpts are cut from both recordings, lined up on the
waveform (also across a speed difference), level-matched, and put on one page
with LB's own words about the pair. Verdicts stay in the browser and can be
copied as text. The collection is only read.

Usage:
  .venv/bin/python3 tools/ab_listen_page.py            # false-merge census + TODO-234
  .venv/bin/python3 tools/ab_listen_page.py 1978-06-20:6548:1234 ...
  .venv/bin/python3 tools/ab_listen_page.py --prefer 20
      # the 20 shows whose copies of one tape sound most different: which is better?
      # Open http://localhost:5174/listen/ so the app stores the choices.
  .venv/bin/python3 tools/ab_listen_page.py --name weak --workers 1 1978-06-20:6548:1234 ...
      # same tape or not, at http://localhost:5174/listen/weak/; verdicts stored in the app
"""
from __future__ import annotations

import argparse
import base64
import collections
import html
import itertools
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

# One core per worker: numpy would otherwise start a thread per core in each.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")

import numpy as np  # noqa: E402
from scipy import fft  # noqa: E402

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
PREFER_DIR = DATA_DIR / "exports" / "ab_prefer"  # served by the app at /listen/
TEMPLATE = Path(__file__).with_suffix(".template.html")
AUDIO_EXTS = {".flac", ".shn", ".wav", ".ape", ".wv", ".m4a", ".mp3"}
# TODO-234: two dates left open for a listen (SERIES_CONFLICT_REVIEW.md).
SERIES_PAIRS = (
    ("1997-04-05", 3344, 8854), ("1997-04-05", 3344, 9240), ("1997-04-05", 3559, 8854),
    ("1995-03-16", 1618, 5768), ("1995-03-16", 556, 5768), ("1995-03-16", 556, 1618),
)
POSITIONS = (0.2, 0.5, 0.8)
SPARE_POSITIONS = (0.35, 0.65, 0.1, 0.9)  # --name: tried until three excerpts line up
CLIP_SEC = 24
ALIGN_SR = 4000
TEMPLATE_SEC = 3.0
# Tried in order: (seconds searched each way, speed ratios). Most pairs need only the first.
SEARCHES = ((400, 1 + np.arange(-0.0009, 0.00091, 0.0003)),
            (120, 1 + np.arange(-0.045, 0.04501, 0.0003)))
# What the ear notices between two copies of one tape: tone (dB) and stereo width.
TONE_KEYS = ("bass_ratio_db", "mud_ratio_db", "presence_ratio_db", "harsh_ratio_db")
BANDS = {"bass": (60, 250), "low mids": (250, 1000), "mids": (1000, 4000),
         "treble": (4000, 10000)}
PREFER_CORR = 0.8  # surely one tape
PREFER_TONE_DB = 3.0  # difference in the finished excerpts that is easy to hear
PREFER_STEREO = 0.3  # difference in left/right correlation, 0-1
LINED_UP_SEC = 0.05
COMPARE_SR = 24000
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


def read_stereo(wav: Path) -> np.ndarray:
    """Decode an excerpt to a (samples, 2) array at COMPARE_SR."""
    raw = subprocess.run([ab_clips.FFMPEG_BIN, "-v", "error", "-i", str(wav), "-ac", "2",
                          "-ar", str(COMPARE_SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, "f4").reshape(-1, 2)


def compare_clips(clip_a: np.ndarray, clip_b: np.ndarray) -> dict:
    """Measure how far apart two finished excerpts are, in time and in sound.

    Args:
        clip_a: Excerpt A as (samples, 2) at COMPARE_SR, level-matched and speed-corrected.
        clip_b: Excerpt B.

    Returns:
        ``lag`` in seconds, ``tone`` (dB per band, A minus B, level removed) and
        ``stereo`` (left/right correlation of A minus that of B).
    """
    rate, stereo, power, monos = COMPARE_SR, [], [], []
    for clip in (clip_a, clip_b):
        left, right = clip.astype("f8").T.copy()
        stereo.append(float(left @ right / (np.sqrt((left @ left) * (right @ right)) + 1e-12)))
        # Louder side, so that a copy with one channel inverted does not cancel out.
        mono = max((left + right, left - right), key=lambda y: float(y @ y)) / 2
        monos.append(mono)
        n = 4096
        frames = mono[:len(mono) // n * n].reshape(-1, n) * np.hanning(n)
        power.append((np.abs(np.fft.rfft(frames, axis=1)) ** 2).mean(0))
    freq = np.fft.rfftfreq(4096, 1 / rate)
    levels = [[10 * np.log10(p[(freq >= lo) & (freq < hi)].sum() + 1e-12)
               for lo, hi in BANDS.values()] for p in power]
    total = [10 * np.log10(p[(freq >= 60) & (freq < 10000)].sum() + 1e-12) for p in power]
    n = min(map(len, monos))
    a, b = (np.diff(m[:n]) for m in monos)
    corr = np.abs(fft.irfft(fft.rfft(a, 2 * n) * fft.rfft(b, 2 * n).conj(), 2 * n))
    k = int(corr.argmax())
    return {"lag": (k if k < n else k - 2 * n) / rate,
            "tone": {band: round(float(la - total[0] - (lb - total[1])), 1)
                     for band, la, lb in zip(BANDS, *levels, strict=True)},
            "stereo": round(stereo[0] - stereo[1], 2)}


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
    job["clips"], loose = [], []
    try:
        a, b = (Recording(*job[side]) for side in ("rec_a", "rec_b"))
        for pos in (*POSITIONS, *(SPARE_POSITIONS if job.get("spare") else ())):
            if len(job["clips"]) == len(POSITIONS):
                break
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
            sounds, wavs = [], []
            for rec, mid, speed in ((a, at, 1.0), (b, where, factor)):
                raw, wav = tmp / "raw.wav", tmp / f"out{len(wavs)}.wav"
                wavs.append(wav)
                rec.cut(mid - CLIP_SEC * speed / 2, CLIP_SEC * speed, raw)
                gain = ab_clips.compute_gain_db(*ab_clips._measure_rms_dbfs(str(raw)))
                ab_clips._finalize_clip(str(raw), str(wav), speed, gain)
                sound = subprocess.run(
                    [ab_clips.FFMPEG_BIN, "-v", "error", "-i", str(wav), "-c:a", "libopus",
                     "-b:a", "192k", "-f", "ogg", "-"], capture_output=True, check=True).stdout
                sounds.append(base64.b64encode(sound).decode())
            diff = compare_clips(*map(read_stereo, wavs))
            if abs(diff["lag"]) > LINED_UP_SEC:  # e.g. a cut inside the excerpt
                matched = False
            if job.get("prefer") and not matched:
                continue
            # A script, because a page opened from disk may not fetch() audio, and only
            # decoded audio lets A and B run on one clock.
            name = f"{job['date']}_{job['lb_a']}-{job['lb_b']}_{int(pos * 100)}.js"
            (Path(job["out"]) / name).write_text(f"clip({json.dumps(name)},{json.dumps(sounds)})")
            into = loose if job.get("spare") and not matched else job["clips"]
            into.append({"src": name, "at": round(at), "tone": diff["tone"],
                         "stereo": diff["stereo"],
                         "match": round(corr, 2) if matched else None,
                         "speed": round((factor - 1) * 100, 2) if matched else None})
        for clip in loose[max(0, len(POSITIONS) - len(job["clips"])):]:
            (Path(job["out"]) / clip["src"]).unlink()
        job["clips"] += loose[:max(0, len(POSITIONS) - len(job["clips"]))]
        job["clips"].sort(key=lambda c: c["at"])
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


def difference(job: dict) -> tuple[float, float]:
    """Return the median tone (dB, strongest band) and stereo difference of a pair."""
    clips = job.get("clips") or []
    if not clips:
        return 0.0, 0.0
    tone = max(abs(float(np.median([c["tone"][b] for c in clips]))) for b in BANDS)
    return tone, abs(float(np.median([c["stereo"] for c in clips])))


def prefer_pairs(limit: int) -> list[tuple[str, int, int, str]]:
    """Choose shows where two owned copies of one tape differ most in sound.

    Uses the stored quality measurements; no audio is read. One pair per show,
    sides swapped on every other date so that A is no hint.

    Args:
        limit: How many shows to return.
    """
    obs = sqlite3.connect(f"file:{OBS_DB}?mode=ro", uri=True)
    app = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    metrics = {}
    for lb, raw in app.execute("SELECT m.lb_number, m.metric_json FROM quality_recording_metrics"
                               " m JOIN my_collection c USING(lb_number) ORDER BY m.scan_id"):
        metrics[lb] = json.loads(raw).get("metrics") or {}
    corr = {(min(a, b), max(a, b)): c for a, b, c in obs.execute(
        "SELECT lb_a, lb_b, corr FROM latest_pairs WHERE corr >= ?", (PREFER_CORR,))}
    try:
        done = {r[0] for r in app.execute("SELECT concert_date FROM listening_choices")}
    except sqlite3.OperationalError:  # table comes with the next app start
        done = set()
    families = collections.defaultdict(list)
    for lb, fam, date in app.execute("SELECT lb_number, fam_id, concert_date FROM "
                                     "recording_families"):
        if lb in metrics and date not in done:
            families[date, fam].append(lb)
    best: dict[str, tuple] = {}
    for (date, _), lbs in families.items():
        for a, b in itertools.combinations(sorted(lbs), 2):
            x, y = metrics[a], metrics[b]
            if (a, b) not in corr or any(m.get(k) is None for m in (x, y) for k in TONE_KEYS):
                continue
            score = (max(abs(x[k] - y[k]) for k in TONE_KEYS)
                     + 8 * abs((x.get("lr_corr") or 0) - (y.get("lr_corr") or 0)))
            best[date] = max(best.get(date, (0,)), (score, a, b))
    top = sorted(best.items(), key=lambda kv: -kv[1][0])[:limit]
    return [(d, *((b, a) if i % 2 else (a, b)), "Which copy sounds better?")
            for i, (d, (_, a, b)) in enumerate(top)]


def channel_match(lb: int) -> float | None:
    """Return the measured left/right correlation of a recording; below 0 they cancel."""
    app = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    row = app.execute("SELECT metric_json FROM quality_recording_metrics WHERE lb_number=? "
                      "ORDER BY scan_id DESC LIMIT 1", (lb,)).fetchone()
    return json.loads(row[0])["metrics"].get("lr_corr") if row else None


def app_choice(job: dict) -> int | None:
    """Return the LB of the pair that the app ranks higher today, if it ranks both."""
    app = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    ranks = app.execute("SELECT lb_number FROM show_picks WHERE lb_number IN (?,?) AND "
                        "concert_date_iso=? ORDER BY pick_rank",
                        (job["lb_a"], job["lb_b"], job["date"])).fetchall()
    return ranks[0][0] if len({r[0] for r in ranks}) == 2 else None


def main() -> int:
    """Build the clips and the page."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("pairs", nargs="*", metavar="DATE:LB:LB")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--prefer", type=int, metavar="N",
                    help="page for choosing the better-sounding copy, N shows")
    ap.add_argument("--name", help="page for DATE:LB:LB pairs in the app, at /listen/NAME/")
    ap.add_argument("--title", default="Chosen pairs", help="heading above those pairs")
    args = ap.parse_args()
    if args.name and (not args.pairs or args.prefer or not re.fullmatch(r"[a-z0-9-]+", args.name)):
        ap.error("--name needs DATE:LB:LB pairs and a name of a-z, 0-9 and -")
    out = PREFER_DIR / args.name if args.name else PREFER_DIR if args.prefer else OUT_DIR
    if args.prefer:
        pairs = prefer_pairs(args.prefer * 2)  # spare ones: some differ less than measured
    elif args.pairs:
        split = [p.split(":") for p in args.pairs]
        pairs = [(d, int(a), int(b), args.title) for d, a, b in split]
    else:
        queue = json.loads(QUEUE.read_text())["queues"]["lb_error_candidate"]
        pairs = [(r["concert_date"], r["lb_a"], r["lb_b"],
                  "LB says different, the audio matches (TODO-336)") for r in queue]
        pairs += [(*p, "Same tape or not? Two open dates (TODO-234)") for p in SERIES_PAIRS]
    out.mkdir(parents=True, exist_ok=True)
    todo = [{**j, "out": str(out), "prefer": bool(args.prefer),
             "spare": bool(args.name)} for j in load_jobs(pairs)]
    with ProcessPoolExecutor(args.workers, mp_context=get_context("fork")) as pool:
        jobs = []
        for job in pool.map(build_pair, todo):
            log.info("%s LB-%s / LB-%s: %s", job["date"], job["lb_a"], job["lb_b"],
                     job.get("error") or [(c["match"], c["speed"]) for c in job["clips"]])
            tone, stereo = difference(job)
            if args.prefer:
                log.info("   tone %.1f dB, stereo %.2f", tone, stereo)
                if len(job["clips"]) < 2 or (tone < PREFER_TONE_DB and stereo < PREFER_STEREO):
                    continue
                job["app"] = app_choice(job)
                job["lr_a"], job["lr_b"] = (channel_match(job[s]) for s in ("lb_a", "lb_b"))
            jobs.append({k: v for k, v in job.items()
                         if k not in ("out", "prefer", "spare") and not k.startswith("rec_")})
    if args.prefer:
        jobs = jobs[:args.prefer]
        wanted = {c["src"] for j in jobs for c in j["clips"]}
        for old in out.glob("*.js"):
            if old.name not in wanted:
                old.unlink()
    data = html.escape(json.dumps(jobs), quote=False)
    page = out / "index.html"
    page.write_text(TEMPLATE.read_text().replace("__MODE__", "prefer" if args.prefer else "same")
                    .replace("__DATA__", data))
    log.info("%s", page)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
