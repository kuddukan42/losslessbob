"""Waveform matching for tapes whose speed differs or drifts (TODO-388).

The residual matrix corrects one constant speed per pair and correlates 45 s
windows, so a copy whose speed is misjudged, or wanders by a fraction of a percent,
reads as unrelated. Here 3 s windows are used, short enough to stay in step. One
window is located by a full search over time and speed (the lock); the rest of the
show is then followed from there in small steps, each searched only near where the
last one says it should be. Following is what separates tapes: a chance lock cannot
be followed, a copy can, from end to end.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy import fft

SR = 4000
WINDOW_SEC = 3.0
STEP_SEC = 10.0
LOCK_POSITIONS = (0.35, 0.6, 0.15, 0.8, 0.48, 0.25)
LOCK_REACH_SEC = 120.0
LOCK_NEAR = np.arange(-0.0009, 0.00091, 0.0003)
LOCK_WIDE = np.arange(-0.06, 0.06001, 0.0005)
LOCK_WIDE_POSITIONS = 4   # the full speed search is the expensive part
LOCK_GOOD = 0.6   # stop looking for a better lock
LOCK_MIN = 0.2    # below this, not worth following
FOLLOW_REACH_SEC = 1.0
FOLLOW_RATIOS = np.arange(-0.0032, 0.00321, 0.0004)
FOLLOW_KEEP = 0.25  # a window this good updates speed and lag
BLOCK = 1 << 16
LOST_AFTER = 4
RELOCK_REACH_SEC = 60.0
GAP_WINDOWS = 6     # a minute in a row that does not match is worth a new search
GAP_TRIES = 8
GAP_MISSES = 4      # give up after this many searches without a hit
GAP_MIN = 0.5       # a chance hit among a whole show's positions stays well below this
CROWD_OFFSETS = (-10.0, -8.0, -6.0, -4.0, -2.0)     # seconds from a track's end
MUSIC_OFFSETS = (-100.0, -85.0, -70.0, 70.0, 85.0, 100.0)
CROWD_REACH_SEC = 0.6
CROWD_NEAR_SEC = 40.0   # a followed window must be this close to place a crowd window


@dataclass
class DriftMatch:
    """Outcome of following one recording through another."""

    lock_corr: float = 0.0
    lock_ratio: float = 1.0
    corrs: list[float] = field(default_factory=list)   # one per window, in show order
    ratios: list[float] = field(default_factory=list)
    times: list[float] = field(default_factory=list)   # window centre in the reference
    lags: list[float] = field(default_factory=list)

    @property
    def median(self) -> float:
        """Median correlation over the whole show; 0 when nothing locked."""
        return float(np.median(self.corrs)) if self.corrs else 0.0

    def coverage(self, level: float = 0.35) -> float:
        """Share of the show's windows that match at ``level`` or better."""
        return float(np.mean(np.asarray(self.corrs) >= level)) if self.corrs else 0.0


def prepare(mono: np.ndarray) -> np.ndarray:
    """High-pass a mono signal at ``SR`` so tonal bass does not dominate."""
    return np.diff(np.asarray(mono, "f4"))


def _search(ref: np.ndarray, other: np.ndarray, centre: int, guess: float, reach: float,
            ratios: np.ndarray) -> tuple[float, float, float]:
    """Find ``ref``'s window at ``centre`` near ``guess`` in ``other``.

    Returns:
        ``(correlation, ratio, position)``, position in samples of ``other``.
    """
    n = int(WINDOW_SEC * SR)
    spare = int(n * 0.55)
    lo = max(0, int(guess - reach * SR - n / 2))
    target = other[lo:int(guess + reach * SR + n / 2)]
    seg = ref[max(0, centre - spare):centre + spare]
    if len(target) <= n or len(seg) < 2 * spare:
        return 0.0, 1.0, guess
    lags = len(target) - n + 1
    # Overlap-save: blocks that fit in the cache are several times faster than one big FFT.
    size = min(BLOCK, fft.next_fast_len(len(target) + n, real=True))
    hop = size - n + 1
    blocks = np.zeros((-(-lags // hop), size), "f4")
    for i, row in enumerate(blocks):
        part = target[i * hop:i * hop + size]
        row[:len(part)] = part
    spectra = fft.rfft(blocks, axis=1)
    power = np.concatenate([[0.0], np.cumsum(target.astype("f8") ** 2)])
    energy = np.sqrt(np.maximum(power[n:] - power[:-n], 0))
    energy = (np.maximum(energy, 0.05 * np.median(energy)) + 1e-9).astype("f4")
    steps, axis = np.arange(n) - (n - 1) / 2, np.arange(len(seg))
    best = (0.0, 1.0, guess)
    x = np.stack([np.interp(spare - 0.5 + steps * r, axis, seg) for r in ratios]).astype("f4")
    x -= x.mean(1, keepdims=True)
    norm = np.linalg.norm(x, axis=1, keepdims=True)
    if norm.max() < 1e-6:
        return best
    templates = fft.rfft(x / (norm + 1e-9), size, axis=1).conj()
    for ratio, template in zip(ratios, templates, strict=True):
        corr = fft.irfft(spectra * template, size, axis=1, overwrite_x=True)[:, :hop]
        corr = np.abs(corr.reshape(-1)[:lags]) / energy
        k = int(corr.argmax())
        if corr[k] > best[0]:
            best = (float(corr[k]), float(ratio), lo + k + n / 2)
    return best


def _follow(ref: np.ndarray, other: np.ndarray, start: int, position: float, ratio: float,
            direction: int) -> list[tuple[float, float, float, float]]:
    """Step through the show from a lock; one ``(corr, ratio, time, lag)`` per window."""
    out, lost, step = [], 0, int(STEP_SEC * SR) * direction
    known_at, known_pos = start, position
    centre, half = start + step, int(WINDOW_SEC * SR)
    while half < centre < len(ref) - half:
        guess = known_pos + (centre - known_at) / ratio
        reach = RELOCK_REACH_SEC if lost == LOST_AFTER else FOLLOW_REACH_SEC * (1 + min(lost, 3))
        corr, r, pos = _search(ref, other, centre, guess, reach, ratio + FOLLOW_RATIOS)
        out.append((corr, r, centre / SR, (pos - centre) / SR))
        if corr >= FOLLOW_KEEP:
            known_at, known_pos, lost = centre, pos, 0
            ratio = r
        else:
            lost += 1
        centre += step
    return out


def drift_match(ref: np.ndarray, other: np.ndarray) -> DriftMatch:
    """Follow ``ref`` through ``other``; both from :func:`prepare`."""
    best = (0.0, 1.0, 0.0, 0)
    for wide in (False, True):
        for share in LOCK_POSITIONS[:LOCK_WIDE_POSITIONS if wide else None]:
            centre = int(share * min(len(ref), len(other)))
            ratios = 1 + (LOCK_WIDE if wide else LOCK_NEAR)
            corr, ratio, pos = _search(ref, other, centre, centre, LOCK_REACH_SEC, ratios)
            if corr > best[0]:
                best = (corr, ratio, pos, centre)
            if best[0] >= LOCK_GOOD:
                break
        if best[0] >= LOCK_GOOD:
            break
    corr, ratio, pos, centre = best
    match = DriftMatch(lock_corr=corr, lock_ratio=ratio)
    if corr < LOCK_MIN:
        return match
    windows = _follow(ref, other, centre, pos, ratio, -1)[::-1]
    windows += _follow(ref, other, centre, pos, ratio, 1)
    for c, r, t, lag in windows:
        match.corrs.append(c)
        match.ratios.append(r)
        match.times.append(t)
        match.lags.append(lag)
    return match


def fill_gaps(ref: np.ndarray, other: np.ndarray, match: DriftMatch) -> DriftMatch:
    """Look for the stretches :func:`drift_match` lost anywhere in ``other``.

    Discs in another order, bonus tracks sorted first and long inserts put the same
    music minutes away from where the lock expects it. The middle of each lost
    stretch is searched for in the whole recording at about the known speed, and
    followed both ways from a good hit. Existing windows are only ever improved.

    Args:
        ref: First recording, from :func:`prepare`.
        other: Second recording, from :func:`prepare`.
        match: Result of ``drift_match(ref, other)``; may be empty (no lock).

    Returns:
        A new match with one window per step of the show.
    """
    step, half = int(STEP_SEC * SR), int(WINDOW_SEC * SR)
    good = [r for c, r in zip(match.corrs, match.ratios, strict=True) if c >= GAP_MIN]
    speed = float(np.median(good)) if good else 1.0
    if match.corrs:
        rows = {round(t * SR): (c, r, lag) for c, r, t, lag in zip(
            match.corrs, match.ratios, match.times, match.lags, strict=True)}
    else:
        rows = {c: (0.0, speed, 0.0) for c in range(half + step, len(ref) - half, step)}
    grid = sorted(rows)
    tried, misses = np.zeros(len(grid), bool), 0
    for _ in range(GAP_TRIES):
        lost = np.array([rows[c][0] < FOLLOW_KEEP for c in grid]) & ~tried
        edges = np.flatnonzero(np.diff(np.concatenate([[0], lost.astype("i1"), [0]])))
        runs = sorted(zip(edges[::2], edges[1::2], strict=True), key=lambda e: e[0] - e[1])
        if misses == GAP_MISSES or not runs or runs[0][1] - runs[0][0] < GAP_WINDOWS:
            break
        middle = (runs[0][0] + runs[0][1]) // 2
        tried[max(0, middle - 2):middle + 3] = True
        centre = grid[middle]
        corr, ratio, pos = _search(ref, other, centre, len(other) / 2, len(other) / 2 / SR,
                                   speed + FOLLOW_RATIOS)
        if corr < GAP_MIN:
            misses += 1
            continue
        found = [(corr, ratio, centre / SR, (pos - centre) / SR)]
        for direction in (-1, 1):
            found += _follow(ref, other, centre, pos, ratio, direction)
        for c, r, t, lag in found:
            key = round(t * SR)
            if key in rows and c > rows[key][0]:
                rows[key] = (c, r, lag)
    out = DriftMatch(lock_corr=match.lock_corr, lock_ratio=match.lock_ratio)
    for centre in grid:
        c, r, lag = rows[centre]
        out.corrs.append(c)
        out.ratios.append(r)
        out.times.append(centre / SR)
        out.lags.append(lag)
    return out


@dataclass
class CrowdMatch:
    """How well a match holds between songs, against how well it holds in the music."""

    crowd: list[float] = field(default_factory=list)   # one per track end
    music: list[float] = field(default_factory=list)

    @property
    def share(self) -> float:
        """Crowd correlation as a share of the music's; 0 when either is unmeasured."""
        if not self.crowd or not self.music:
            return 0.0
        return float(np.median(self.crowd) / max(np.median(self.music), 1e-6))


def crowd_match(ref: np.ndarray, other: np.ndarray, match: DriftMatch,
                track_ends: list[float]) -> CrowdMatch:
    """Compare the applause of two recordings that :func:`drift_match` lined up.

    Two tapes made side by side hear the same PA, so their music correlates; the
    clapping around each microphone differs. Copies of one tape agree in both.

    Args:
        ref: First recording, from :func:`prepare`.
        other: Second recording, from :func:`prepare`.
        match: Result of ``drift_match(ref, other)``.
        track_ends: Seconds into ``ref`` at which its tracks end (not the last).
    """
    out = CrowdMatch()
    placed = [(t, lag, ratio) for c, t, lag, ratio in
              zip(match.corrs, match.times, match.lags, match.ratios, strict=True)
              if c >= FOLLOW_KEEP]

    def level(sec: float) -> float | None:
        near = sorted(placed, key=lambda w: abs(w[0] - sec))[:2]
        if not near or abs(near[0][0] - sec) > CROWD_NEAR_SEC:
            return None
        return max(_search(ref, other, int(sec * SR), (sec + lag) * SR, CROWD_REACH_SEC,
                           ratio + FOLLOW_RATIOS)[0] for _, lag, ratio in near)

    for end in track_ends:
        for offsets, levels in ((CROWD_OFFSETS, out.crowd), (MUSIC_OFFSETS, out.music)):
            found = [x for d in offsets if end + d > WINDOW_SEC
                     and (x := level(end + d)) is not None]
            if found:
                levels.append(float(np.median(found)))
    return out
