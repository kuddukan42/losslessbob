"""ffmpeg input arguments that start partway into a track, for every format we hold.

Standard library only: also imported by tools running in their own environment.
"""
from __future__ import annotations

from pathlib import Path

# Shorten has no seek table. "-ss" before "-i" gives no error there but silently
# decodes from another place, usually the start of the track (BUG-412).
NO_SEEK_EXTS = frozenset({".shn"})


def excerpt_args(path: str | Path, start: float, dur: float | None = None) -> list[str]:
    """Return the ffmpeg arguments that read one excerpt of ``path``.

    Args:
        path: Audio file.
        start: Offset into the file in seconds.
        dur: Length in seconds, or None for the rest of the file.

    Returns:
        The seek, length and ``-i`` arguments, to be followed by output options.
    """
    seek = ["-ss", f"{max(0.0, start):.3f}"]
    length = [] if dur is None else ["-t", f"{dur:.3f}"]
    source = ["-i", str(path)]
    if Path(path).suffix.lower() in NO_SEEK_EXTS:
        return [*source, *seek, *length]  # decodes up to the start point: slow but right
    return [*seek, *length, *source]
