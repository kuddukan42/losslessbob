"""Preview clip, spectrogram and artwork for a TUIT upload.

The ffmpeg arguments are the ones TUIT's Windows app v0.5.83 uses, so a
recording page looks the same whichever tool uploaded it. The source folder is
only ever read; output goes to the directory the caller names.
"""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

SAMPLE_START_S = 15
SAMPLE_LENGTH_S = 45
SPECTROGRAM_FILTER = "showspectrumpic=s=1024x512:legend=1"
#: Below this an MP3 holds no audible clip: the track ended before the start point.
MIN_SAMPLE_BYTES = 16 * 1024
MIN_IMAGE_BYTES = 1024
FFMPEG_TIMEOUT_S = 300

IMAGE_EXTS = {".jpg": "jpg", ".jpeg": "jpg", ".png": "png", ".webp": "webp"}
#: The upload form's own cover limit.
MAX_COVER_BYTES = 8 * 1024 * 1024
#: Our own limit; the app shows eight thumbnails but documents no maximum.
MAX_IMAGES = 8


def _duration(path: Path) -> float:
    """Return a track's length in seconds, or 0.0 when the header has none.

    That covers shn, and FLACs with no length: libsndfile reports 2**63 - 1
    samples for those, which would make an empty track the longest one.
    """
    try:
        import soundfile as sf

        info = sf.info(str(path))
        return 0.0 if info.frames >= 2**62 else float(info.duration)
    except Exception:  # noqa: BLE001 - libsndfile cannot open shorten
        return 0.0


def longest_track(tracks: list[Path]) -> Path | None:
    """Pick the longest track, by size where the format stores no duration."""
    return max(tracks, key=lambda p: (_duration(p), p.stat().st_size), default=None)


def _ffmpeg(args: list[str], out: Path, min_bytes: int) -> str:
    """Run ffmpeg into ``out``. Returns "" on success, else what went wrong."""
    out.unlink(missing_ok=True)
    try:
        proc = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *args, str(out)],
            capture_output=True, text=True, errors="replace",
            timeout=FFMPEG_TIMEOUT_S, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"ffmpeg did not finish: {exc}"
    if proc.returncode:
        return (proc.stderr.strip().splitlines() or ["ffmpeg failed"])[-1]
    size = out.stat().st_size if out.is_file() else 0
    return "" if size >= min_bytes else f"ffmpeg produced only {size} bytes"


def make_sample(track: Path, out: Path) -> str:
    """Cut a 45-second 128 kbps stereo MP3 from a track.

    Args:
        track: Lossless source track.
        out: MP3 to write.

    Returns:
        "" on success, else the reason no clip was made.
    """
    encode = ["-t", str(SAMPLE_LENGTH_S), "-vn", "-ac", "2", "-b:a", "128k",
              "-id3v2_version", "3", "-write_xing", "1", "-f", "mp3"]
    # Seeking after -i decodes up to the start point; it is the fallback for
    # shorten, which has no seek table.
    start = ["-ss", str(SAMPLE_START_S)]
    error = _ffmpeg([*start, "-i", str(track), *encode], out, MIN_SAMPLE_BYTES)
    if error:
        error = _ffmpeg(["-i", str(track), *start, *encode], out, MIN_SAMPLE_BYTES)
    if error:  # shorter than the start point
        error = _ffmpeg(["-i", str(track), *encode], out, MIN_SAMPLE_BYTES)
    return error


def make_spectrogram(track: Path, out: Path) -> str:
    """Draw a whole track's spectrogram as a PNG.

    Args:
        track: Lossless source track.
        out: PNG to write.

    Returns:
        "" on success, else the reason no picture was made.
    """
    return _ffmpeg(["-i", str(track), "-lavfi", SPECTROGRAM_FILTER], out, MIN_IMAGE_BYTES)


def pick_images(paths: list[Path]) -> tuple[list[Path], list[str]]:
    """Choose the artwork to send, front cover first (TUIT shows the first one).

    Args:
        paths: Files that belong to the recording.

    Returns:
        ``(images, notes)``; notes name anything left out.
    """
    notes, images = [], []
    for path in paths:
        if path.suffix.lower() not in IMAGE_EXTS:
            continue
        if path.stat().st_size > MAX_COVER_BYTES:
            notes.append(f"images: {path.name} is over 8 MB — left out")
        else:
            images.append(path)
    images.sort(key=lambda p: (not any(w in p.stem.lower() for w in ("front", "cover")), str(p)))
    if len(images) > MAX_IMAGES:
        notes.append(f"images: sending {MAX_IMAGES} of {len(images)}")
    return images[:MAX_IMAGES], notes
