"""tapematch.drift: following a copy whose speed differs or wanders (TODO-388)."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tapematch import drift  # noqa: E402

SR = drift.SR


def _show(seconds: int, seed: int) -> np.ndarray:
    """Band-limited noise: survives interpolation the way real audio does."""
    x = np.random.default_rng(seed).standard_normal(seconds * SR)
    return np.convolve(x, np.hanning(9), "same").astype("f4")


def _resample(x: np.ndarray, speed: np.ndarray) -> np.ndarray:
    """Play ``x`` at a speed that may change from sample to sample."""
    where = np.cumsum(speed)
    return np.interp(where[where < len(x) - 1], np.arange(len(x)), x).astype("f4")


def _match(a: np.ndarray, b: np.ndarray) -> drift.DriftMatch:
    return drift.drift_match(drift.prepare(a), drift.prepare(b))


def test_follows_a_copy_with_wandering_speed_and_noise() -> None:
    show = _show(300, 1)
    t = np.arange(len(show))
    speed = 1.012 + 0.004 * np.sin(2 * np.pi * t / (150 * SR))
    copy = _resample(show, speed) + 0.5 * show.std() * _show(300, 2)[:len(_resample(show, speed))]
    match = _match(show, copy)
    assert match.median > 0.5 and match.coverage() > 0.85


def test_picks_the_copy_up_again_after_a_cut() -> None:
    show = _show(300, 3)
    copy = np.concatenate([show[:120 * SR], show[150 * SR:]])
    match = _match(show, copy)
    assert match.lags[0] == 0 and abs(match.lags[-1] + 30) < 0.01
    assert match.coverage() > 0.6


def test_unrelated_recordings_do_not_match() -> None:
    match = _match(_show(80, 4), _show(80, 5))
    assert match.median < 0.2 and match.coverage() == 0.0


def test_silence_is_no_match() -> None:
    match = _match(np.zeros(80 * SR, "f4"), _show(80, 6))
    assert match.median == 0.0


def test_crowd_tells_a_copy_from_a_tape_made_beside_it():
    """Same PA, own applause: the music matches in both, the applause only in a copy."""
    rng = np.random.default_rng(3)
    sr, song, gap = drift.SR, 200, 15
    pa = rng.normal(size=4 * (song + gap) * sr).astype("f4")
    quiet = np.arange(len(pa)) // sr % (song + gap) >= song
    pa[quiet] = 0

    def tape(seed):
        own = np.random.default_rng(seed).normal(size=len(pa)).astype("f4")
        return np.cumsum(pa + own * np.where(quiet, 0.8, 0.3)).astype("f4")

    first, beside = tape(1), tape(2)
    copy = first + np.cumsum(rng.normal(size=len(pa)) * 0.2).astype("f4")
    ends = [float((i + 1) * (song + gap)) for i in range(3)]
    ref = drift.prepare(first)
    shares = []
    for other in (copy, beside):
        prepared = drift.prepare(other)
        match = drift.drift_match(ref, prepared)
        assert match.median > 0.5
        shares.append(drift.crowd_match(ref, prepared, match, ends).share)
    assert shares[0] > 0.85 and shares[1] < 0.5


def test_finds_discs_in_another_order():
    show = _show(700, 7)
    swapped = np.concatenate([show[350 * SR:], show[:350 * SR]])
    a, b = drift.prepare(show), drift.prepare(swapped)
    lost = drift.drift_match(a, b)
    assert lost.coverage() < 0.6
    assert drift.fill_gaps(a, b, lost).coverage() > 0.95


def test_filling_gaps_does_not_invent_a_match():
    a, b = drift.prepare(_show(200, 8)), drift.prepare(_show(200, 9))
    assert drift.fill_gaps(a, b, drift.drift_match(a, b)).median < 0.2
