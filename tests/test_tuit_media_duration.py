"""BUG-421: an empty FLAC with no stored length must not count as the longest track."""

import subprocess
from pathlib import Path

from backend import tuit_media


def test_flac_without_a_length_is_not_the_longest_track(tmp_path: Path) -> None:
    tone = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=2"]
    real, empty = tmp_path / "t01.flac", tmp_path / "t02.flac"
    subprocess.run([*tone, str(real)], check=True)
    out = subprocess.run([*tone, "-af", "atrim=end_sample=0", "-f", "flac", "pipe:1"],
                         check=True, capture_output=True)
    empty.write_bytes(out.stdout)
    assert tuit_media._duration(empty) == 0.0
    assert tuit_media.longest_track([empty, real]) == real
