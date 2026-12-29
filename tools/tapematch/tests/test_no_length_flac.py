"""BUG-421: a FLAC with no length in its header must not crash the whole date.

libsndfile reports 2**63 - 1 samples for such a file, so concat_source asked
for an impossible array and every recording of that date went unanalysed.
"""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tapematch import audio, ingest  # noqa: E402


def _flac(path: Path, seconds: float, length_known: bool = True) -> None:
    """Write a tone; a piped FLAC cannot store its length in the header."""
    cmd = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
           f"sine=frequency=440:sample_rate=44100:duration={seconds or 1}"]
    if not seconds:
        cmd += ["-af", "atrim=end_sample=0"]
    if length_known:
        subprocess.run([*cmd, str(path)], check=True)
    else:
        out = subprocess.run([*cmd, "-f", "flac", "pipe:1"], check=True, capture_output=True)
        path.write_bytes(out.stdout)


@pytest.mark.parametrize("seconds", [0, 3])
def test_length_is_counted_when_the_header_has_none(tmp_path, seconds):
    import soundfile as sf

    track = tmp_path / "t02.flac"
    _flac(track, seconds, length_known=False)
    assert sf.info(str(track)).frames >= 2**62  # the case under test
    assert audio.duration_sec(track) == pytest.approx(seconds, abs=0.01)
    assert audio.probe(track, 16000)["frames"] == pytest.approx(seconds * 16000, abs=20)


def test_source_with_an_empty_track_still_loads(tmp_path):
    _flac(tmp_path / "t01.flac", 2)
    _flac(tmp_path / "t02.flac", 0, length_known=False)
    _flac(tmp_path / "t03.flac", 2)
    x, sr, bounds = ingest.concat_source(tmp_path, {".flac"}, 16000, mono=True)
    assert len(x) / sr == pytest.approx(4, abs=0.01)
    assert len(bounds) == 3
    assert ingest.source_report(tmp_path, {".flac"})["total_sec"] == pytest.approx(4, abs=0.01)
