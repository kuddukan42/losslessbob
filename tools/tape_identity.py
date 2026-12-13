"""Decide whether two recordings of one concert come from the same tape.

TapeMatch looks for positive evidence that two copies match; its "different"
only means "no match found" (recall ~44%), so it cannot prove a tape is unique.
This module proves difference instead: it first shows that the two recordings
align on the same performance, then measures how closely their short-term band
envelopes agree. Copies of one tape keep the same claps, shouts and room decay
through EQ, speed and generation changes; another microphone does not.

Audio is only read, never written.
"""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path

import numpy as np
from scipy.ndimage import uniform_filter1d
from scipy.signal import fftconvolve

log = logging.getLogger("tape_identity")

SR = 8000
HOP = 160                 # 20 ms -> 50 frames/s
FPS = SR // HOP
N_FFT = 512
N_BANDS = 20
BAND_HZ = (250.0, 3400.0)
COARSE = 10               # fine frames per coarse frame -> 5 frames/s
COARSE_SEC = 40
FINE_SEC = 12
SCALES = np.arange(0.95, 1.0501, 0.005)
N_WINDOWS = 24


def decode(files: list[Path]) -> np.ndarray:
    """Decode *files* in order to one mono 8 kHz float32 signal."""
    parts = []
    for f in files:
        r = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(f), "-map", "0:a:0", "-ac", "1",
             "-ar", str(SR), "-f", "s16le", "-"], capture_output=True)
        pcm = np.frombuffer(r.stdout[:len(r.stdout) // 2 * 2], dtype="<i2")
        parts.append(pcm.astype(np.float32) / 32768)
    return np.concatenate(parts) if parts else np.zeros(0, np.float32)


def features(x: np.ndarray) -> np.ndarray:
    """Return ``(frames, bands)`` log band energies at 50 frames/s."""
    win = np.hanning(N_FFT).astype(np.float32)
    edges = np.geomspace(*BAND_HZ, N_BANDS + 1) / SR * N_FFT
    bins = np.arange(N_FFT // 2 + 1)
    fb = np.stack([(bins >= np.floor(lo)) & (bins < np.ceil(hi))
                   for lo, hi in zip(edges[:-1], edges[1:], strict=True)], 1).astype(np.float32)
    n = (len(x) - N_FFT) // HOP + 1
    out = []
    for i in range(0, max(n, 0), 4096):
        idx = np.arange(i, min(i + 4096, n))[:, None] * HOP + np.arange(N_FFT)
        power = np.abs(np.fft.rfft(x[idx] * win, axis=1)) ** 2
        out.append(np.log10(power @ fb + 1e-7))
    return np.concatenate(out).astype(np.float32) if out else np.zeros((0, N_BANDS), np.float32)


def _highpass(f: np.ndarray, frames: int) -> np.ndarray:
    return f - uniform_filter1d(f, frames, axis=0, mode="nearest")


def _resample(f: np.ndarray, start: float, n: int, scale: float) -> np.ndarray:
    """Linear-interpolate *n* frames of *f* from *start*, stepping by *scale*."""
    t = np.clip(start + np.arange(n) * scale, 0, len(f) - 1.001)
    i = t.astype(int)
    w = (t - i)[:, None].astype(np.float32)
    return f[i] * (1 - w) + f[i + 1] * w


def _slide(q: np.ndarray, ref: np.ndarray) -> np.ndarray:
    """Per-band normalized correlation of *q* at every lag of *ref*: (lags, bands)."""
    n = len(q)
    q = q - q.mean(0)
    q = q / (np.sqrt((q ** 2).sum(0)) + 1e-9)
    num = fftconvolve(ref, q[::-1], mode="valid", axes=0)
    c1 = np.cumsum(np.vstack([np.zeros(ref.shape[1]), ref.astype(np.float64)]), 0)
    c2 = np.cumsum(np.vstack([np.zeros(ref.shape[1]), ref.astype(np.float64) ** 2]), 0)
    var = (c2[n:] - c2[:-n]) - (c1[n:] - c1[:-n]) ** 2 / n
    return num / np.sqrt(np.maximum(var, 1e-6))


def compare(fa: np.ndarray, fb: np.ndarray, n_windows: int = N_WINDOWS) -> list[dict]:
    """Align windows of *fa* in *fb* and score their fine agreement.

    Args:
        fa: Features of the first recording.
        fb: Features of the second.
        n_windows: Windows spread evenly over *fa*.

    Returns:
        One dict per window: ``ta``/``tb`` (s), ``scale``, ``coarse`` (alignment
        correlation), ``fine`` (mean band correlation), ``top`` (mean of the
        best half of the bands) and ``level`` (window loudness, for gap picking).
    """
    def coarse(f: np.ndarray) -> np.ndarray:
        n = len(f) // COARSE * COARSE
        return _highpass(f[:n].reshape(-1, COARSE, f.shape[1]).mean(1), 5 * FPS // COARSE)

    ca, cb = coarse(fa), coarse(fb)
    ha, hb = _highpass(fa, FPS), _highpass(fb, FPS)
    nq = COARSE_SEC * FPS // COARSE
    if len(ca) < nq * 2 or len(cb) < nq * 2:
        return []
    out = []
    nf = FINE_SEC * FPS
    for s0 in np.linspace(0, len(ca) - nq * 1.06 - 1, n_windows).astype(int):
        best = (-1.0, 0, 1.0)
        for sc in SCALES:
            # A's window replayed at speed `sc` lands on B's clock.
            q = _resample(ca, s0, int(nq / sc), sc)
            if len(q) > len(cb):
                continue
            r = _slide(q, cb).mean(1)
            k = int(r.argmax())
            if r[k] > best[0]:
                best = (float(r[k]), k, float(sc))
        c, k, sc = best
        mid_a = (s0 + nq / 2) * COARSE
        mid_b = (k + nq / sc / 2) * COARSE
        res = (-1.0, -1.0, 0.0, sc)
        for s2 in sc + np.arange(-0.004, 0.0041, 0.001):
            q = _resample(ha, mid_a - nf / 2 * s2, nf, s2)
            lo = int(max(0, mid_b - nf / 2 - 40))
            ref = hb[lo:lo + nf + 80]
            if len(ref) <= nf:
                continue
            bands = _slide(q, ref)
            m = bands.mean(1)
            j = int(m.argmax())
            if m[j] > res[0]:
                top = np.sort(bands[j])[N_BANDS // 2:].mean()
                res = (float(m[j]), float(top), lo + j + nf / 2, float(s2))
        i0 = int(max(0, mid_a - nf / 2))
        out.append({"ta": mid_a / FPS, "tb": res[2] / FPS, "scale": res[3], "coarse": c,
                    "fine": res[0], "top": res[1], "level": float(fa[i0:i0 + nf].mean())})
    return out


def aligned(windows: list[dict]) -> list[dict]:
    """Keep windows whose position in B agrees with a neighbour's.

    A chance match lands anywhere in the show; true ones advance together.
    """
    keep = []
    for i, w in enumerate(windows):
        for o in windows[max(0, i - 2):i] + windows[i + 1:i + 3]:
            dt = o["ta"] - w["ta"]
            if abs((o["tb"] - w["tb"]) - dt / w["scale"]) < 2 + 0.006 * abs(dt):
                keep.append(w)
                break
    return keep
