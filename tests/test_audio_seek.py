"""backend/audio_seek.py: excerpts must start where asked, also in formats without seeking."""
import shutil
import subprocess
from pathlib import Path

import pytest

from backend.audio_seek import excerpt_args

ROOT = Path(__file__).resolve().parent.parent


def test_seekable_format_seeks_before_the_input() -> None:
    assert excerpt_args("/x/a.flac", 12.5, 3) == [
        "-ss", "12.500", "-t", "3.000", "-i", "/x/a.flac"]


@pytest.mark.parametrize("name", ["/x/a.shn", "/x/A.SHN"])
def test_shorten_decodes_up_to_the_start(name: str) -> None:
    """BUG-412: before -i, ffmpeg silently returns the start of the track instead."""
    assert excerpt_args(name, 12.5, 3) == ["-i", name, "-ss", "12.500", "-t", "3.000"]


def test_no_length_and_negative_start() -> None:
    assert excerpt_args("a.flac", -1) == ["-ss", "0.000", "-i", "a.flac"]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_both_argument_orders_give_the_same_length(tmp_path: Path) -> None:
    wav = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=5", str(wav)], check=True)
    args = excerpt_args(wav, 1, 2)
    shn_order = ["-i", str(wav), "-ss", "1.000", "-t", "2.000"]
    outs = [subprocess.run(["ffmpeg", "-v", "error", *a, "-f", "s16le", "-"],
                           capture_output=True, check=True).stdout for a in (args, shn_order)]
    assert outs[0] == outs[1] and outs[0]


def test_no_code_seeks_before_the_input_itself() -> None:
    """Every excerpt goes through excerpt_args; tuit_media cuts samples with its own fallback."""
    allowed = {"backend/audio_seek.py", "backend/tuit_media.py"}
    found = {str(p.relative_to(ROOT)) for d in ("backend", "concert_ranker", "tools")
             for p in (ROOT / d).rglob("*.py")
             if not any(part.startswith((".", "_")) for part in p.relative_to(ROOT).parts)
             and '"-ss"' in p.read_text(errors="replace")}
    assert found <= allowed, found - allowed


def test_bobtalk_clips_of_two_recordings_do_not_share_a_name(tmp_path, monkeypatch) -> None:
    """BUG-413: the same offset in another recording returned the first one's clip."""
    from backend import ab_clips, bobtalk

    monkeypatch.setattr(ab_clips, "AB_CLIPS_DIR", tmp_path / "clips")
    monkeypatch.setattr(bobtalk, "ordered_tracks", lambda folder: [f"{folder}/a.flac"])
    monkeypatch.setattr(ab_clips, "_ffprobe_duration", lambda path: 300.0)
    monkeypatch.setattr(ab_clips, "_extract_clip",
                        lambda files, segments, out: Path(out).write_text(files[0]))
    names = {folder: bobtalk.build_quote_clip(folder, 60.0) for folder in ("/lb1", "/lb2")}
    assert names["/lb1"] != names["/lb2"]
    assert (tmp_path / "clips" / names["/lb2"]).read_text() == "/lb2/a.flac"
    assert bobtalk.build_quote_clip("/lb1", 60.0) == names["/lb1"]
