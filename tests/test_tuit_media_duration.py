"""BUG-421: an empty FLAC with no stored length must not count as the longest track."""

from pathlib import Path

import numpy as np
import soundfile as sf

from backend import tuit_media


def _empty_flac() -> bytes:
    """A FLAC header with no length and no audio; built here because CI has no ffmpeg."""
    fields = (44100 << 44) | (1 << 41) | (15 << 36)  # rate, stereo, 16 bit, 0 samples
    info = (4096).to_bytes(2, "big") * 2 + bytes(6) + fields.to_bytes(8, "big") + bytes(16)
    return b"fLaC" + b"\x80" + len(info).to_bytes(3, "big") + info


def test_flac_without_a_length_is_not_the_longest_track(tmp_path: Path) -> None:
    real, empty = tmp_path / "t01.flac", tmp_path / "t02.flac"
    sf.write(str(real), np.zeros((88200, 2)), 44100)
    empty.write_bytes(_empty_flac())
    assert sf.info(str(empty)).frames >= 2**62  # the case under test
    assert tuit_media._duration(empty) == 0.0
    assert tuit_media.longest_track([empty, real]) == real
