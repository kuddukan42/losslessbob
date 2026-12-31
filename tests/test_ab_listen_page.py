"""tools/ab_listen_page.py: waveform line-up and LB quote extraction."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import ab_listen_page as page  # noqa: E402

SR = page.ALIGN_SR


def _noise(seconds: float, seed: int) -> np.ndarray:
    return np.random.default_rng(seed).standard_normal(int(seconds * SR)).astype("f4")


def test_find_match_same_speed() -> None:
    target = _noise(30, 1)
    n = int(page.TEMPLATE_SEC * 1.1 * SR)
    start = 12 * SR
    corr, ratio, centre = page.find_match(target[start:start + n], target, np.array([1.0]))
    assert corr > 0.99 and ratio == 1.0
    assert abs(centre - (start + n / 2)) < 2


def test_find_match_reports_speed_and_inverted_audio() -> None:
    """The target runs 2% slower and is phase-inverted; both must still be found."""
    slow = np.interp(np.arange(0, 20 * SR, 1 / 1.02), np.arange(20 * SR),
                     np.convolve(_noise(20, 2), np.ones(8) / 8, "same")).astype("f4")
    original = np.convolve(_noise(20, 2), np.ones(8) / 8, "same")
    n = int(page.TEMPLATE_SEC * 1.1 * SR)
    start = 8 * SR
    ratios = 1 + np.arange(-0.03, 0.0301, 0.0003)
    corr, ratio, centre = page.find_match(original[start:start + n], -slow, ratios)
    assert corr > page.MATCH_MIN
    assert abs(1 / ratio - 1.02) < 0.001
    assert abs(centre - (start + n / 2) * 1.02) < 0.01 * SR


def test_find_match_unrelated_audio_stays_below_threshold() -> None:
    n = int(page.TEMPLATE_SEC * 1.1 * SR)
    corr, _, _ = page.find_match(_noise(4, 3)[:n], _noise(60, 4), np.array([0.999, 1.0]))
    assert corr < page.MATCH_MIN


def test_quote_needs_the_exact_number() -> None:
    text = "same recording as LB-0881 based on clapping; different from LB-08812"
    assert "same recording as LB-0881 based" in page.quote(text, 881)
    assert page.quote(text, 88) == ""
    assert page.quote(None, 881) == ""


def _wav(path: Path, left: np.ndarray, right: np.ndarray) -> Path:
    from scipy.io import wavfile
    wavfile.write(path, 24000, np.stack([left, right], 1).astype("f4"))
    return path


def test_compare_clips_measures_tone_stereo_and_delay(tmp_path) -> None:
    rng = np.random.default_rng(5)
    x, other = rng.standard_normal((2, 24000 * 6)) * 0.1
    dull = np.convolve(x, np.ones(6) / 6, "same")
    a = _wav(tmp_path / "a.wav", x, x)
    same = page.compare_clips(a, a)
    assert same["lag"] == 0 and same["stereo"] == 0 and set(same["tone"].values()) == {0.0}
    diff = page.compare_clips(a, _wav(tmp_path / "b.wav", dull, dull))
    assert diff["tone"]["treble"] > 3 and abs(diff["lag"]) < 0.001
    wide = page.compare_clips(a, _wav(tmp_path / "c.wav", x, other))
    assert wide["stereo"] > 0.9
    late = page.compare_clips(a, _wav(tmp_path / "d.wav", np.roll(x, 12000), np.roll(x, 12000)))
    assert abs(abs(late["lag"]) - 0.5) < 0.01
