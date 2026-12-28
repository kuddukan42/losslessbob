#!/usr/bin/env python3
"""Do two recordings share audio at any speed or channel mix? (TODO-318, TODO-388)

Takes 12 short windows of one recording and searches each in the other, over a
fine grid of speeds, in L+R and L-R. Same tapes score about 0.35-0.9 (median) with
a lag that drifts smoothly; different tapes of one show 0.1-0.25. Read-only; about
two minutes a pair on 12 cores.

Usage:
  .venv/bin/python3 tools/tapematch/drift_probe.py 881:9776 1177:11796
"""
from __future__ import annotations

import multiprocessing as mp
import sqlite3
import sys
from pathlib import Path

import numpy as np
from scipy import fft

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tools" / "tapematch")]

from tapematch import ingest  # noqa: E402

from backend.paths import DB_PATH  # noqa: E402

SR = 4000
WINDOW_SEC = 3.0
SEARCH_SEC = 120
WINDOWS = 12
RATIOS = 1 + np.arange(-0.04, 0.04001, 0.0003)
AUDIO_EXTS = {".flac", ".shn", ".wav", ".ape", ".wv", ".m4a", ".mp3"}
_pair: tuple[np.ndarray, np.ndarray] | None = None  # inherited by the forked workers


def load(lb: int) -> np.ndarray:
    """Return a recording as high-passed ``[L+R, L-R]`` at ``SR``."""
    with sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True) as conn:
        row = conn.execute("SELECT disk_path FROM my_collection WHERE lb_number=?",
                           (lb,)).fetchone()
    if row is None:
        raise SystemExit(f"LB-{lb} is not in the collection")
    x, _, _ = ingest.concat_source(Path(row[0]), AUDIO_EXTS, SR)
    x = x.reshape(len(x), -1)
    left, right = x[:, 0], x[:, -1]
    return np.diff(np.stack([left + right, left - right]), axis=1).astype("f4")


def best_match(position: float) -> tuple[float, float, float, str]:
    """Return ``(correlation, speed ratio, lag in seconds, channel mix)`` of one window."""
    a, b = _pair
    n = int(WINDOW_SEC * SR)
    centre = int(position * a.shape[1])
    spare = int(n * 1.1) // 2
    seg = a[:, centre - spare:centre + spare]
    mid, steps = (seg.shape[1] - 1) / 2, np.arange(n) - (n - 1) / 2
    guess = int(position * b.shape[1])
    lo = max(0, guess - SEARCH_SEC * SR)
    target = b[:, lo:guess + SEARCH_SEC * SR]
    size = fft.next_fast_len(target.shape[1] + n, real=True)
    spectrum = fft.rfft(target, size)
    power = np.pad((target.astype("f8") ** 2).cumsum(1), ((0, 0), (1, 0)))
    energy = np.sqrt(np.maximum(power[:, n:] - power[:, :-n], 0))
    energy = np.maximum(energy, 0.05 * np.median(energy, 1, keepdims=True)) + 1e-9
    best = (0.0, 1.0, 0.0, "--")
    for ratio in RATIOS:
        for i, others in ((0, (0, 1)), (1, (0,))):
            x = np.interp(mid + steps * ratio, np.arange(seg.shape[1]), seg[i]).astype("f4")
            x -= x.mean()
            norm = np.linalg.norm(x)
            if norm < 1e-6:
                continue
            template = fft.rfft(x / norm, size).conj()
            for j in others:
                if target[j].std() < 1e-6:
                    continue
                corr = np.abs(fft.irfft(spectrum[j] * template, size))
                corr = corr[:target.shape[1] - n + 1] / energy[j]
                k = int(corr.argmax())
                if corr[k] > best[0]:
                    lag = (lo + k + n / 2 - centre) / SR
                    best = (float(corr[k]), float(ratio), lag, "MS"[i] + "MS"[j])
    return best


def main() -> int:
    """Probe each LB:LB pair given on the command line."""
    global _pair
    if len(sys.argv) < 2 or sys.argv[1].startswith("-"):
        sys.stdout.write(__doc__)
        return 1
    for arg in sys.argv[1:]:
        lb_a, lb_b = (int(x) for x in arg.split(":"))
        _pair = (load(lb_a), load(lb_b))
        with mp.get_context("fork").Pool(min(12, mp.cpu_count())) as pool:
            found = pool.map(best_match, np.linspace(0.08, 0.92, WINDOWS), chunksize=1)
        corr = [f[0] for f in found]
        sys.stdout.write(f"LB-{lb_a}/LB-{lb_b}: median {np.median(corr):.2f}, best {max(corr):.2f}\n")
        for value, ratio, lag, mix in found:
            sys.stdout.write(f"    {value:.2f}  speed {ratio:.4f}  lag {lag:+.1f} s  {mix}\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
