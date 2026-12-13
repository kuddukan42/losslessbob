"""Tests for tape identity scoring and the unique-tape screen (synthetic audio)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from tools import find_unique_tapes as u
from tools import tape_identity as t


def _tape(seed: int, music: np.ndarray) -> np.ndarray:
    """A 'recording': the shared performance plus this microphone's own surroundings."""
    rng = np.random.default_rng(seed)
    own = np.repeat(rng.normal(size=(len(music) // 10 + 1, t.N_BANDS)), 10, axis=0)[:len(music)]
    return (music + 1.2 * own + 0.1 * rng.normal(size=music.shape)).astype(np.float32)


@pytest.fixture(scope="module")
def music() -> np.ndarray:
    rng = np.random.default_rng(0)
    n = 600 * t.FPS
    return np.repeat(rng.normal(size=(n // 8 + 1, t.N_BANDS)), 8, axis=0)[:n]


def test_copy_with_eq_offset_and_speed_is_never_called_different(music) -> None:
    a = _tape(1, music)
    copy = t._resample(a, 700, int((len(a) - 800) / 1.01), 1.01) * 0.8 + np.linspace(0, 2, t.N_BANDS)
    kind, med, _ = u.verdict(t.compare(a, copy.astype(np.float32)))
    assert kind == "unclear" and med > 0.8


def test_second_microphone_is_different(music) -> None:
    kind, med, p90 = u.verdict(t.compare(_tape(1, music), _tape(2, music)))
    assert kind == "different" and med < u.DIFFERENT_MEDIAN


def test_unrelated_audio_is_unaligned_not_different(music) -> None:
    other = np.random.default_rng(9).normal(size=music.shape).astype(np.float32)
    assert u.verdict(t.compare(_tape(1, music), other))[0] == "unaligned"


REC = {"owner": None, "lossy": "", "date": "1997-04-11", "ambiguous": False,
       "date_from": "folder", "folder": "1997-04-11 x"}


@pytest.mark.parametrize("change, held, expect", [
    ({}, True, ""),
    ({}, False, "LB copy not available"),
    ({"owner": 5}, True, "same files"),
    ({"ambiguous": True}, True, "no certain date"),
    ({"date_from": "notes"}, True, "no certain date"),
    ({"folder": "x1987-10-05 (my CDR) same as LB-598"}, True, "folder name says"),
    ({"date": "1997-04-12"}, True, "LB has no entry"),
])
def test_screen(change: dict, held: bool, expect: str, tmp_path: Path) -> None:
    got = u.screen(REC | change, {1: str(tmp_path) if held else "/nope"},
                   {"1997-04-11": [{"lb": 1}]})
    assert got.startswith(expect) and bool(got) == bool(expect)
