"""Rebuild small text files a torrent wants from what the collection folder holds.

A retired torrent often lacks nothing but its ``.md5``, ``.ffp`` or info text.
The checksum lists can be written again from known checksums, and a text file
often differs from ours only in its line endings. Every guess has the exact size
the torrent gives, and counts only when the torrent's own piece hashes accept it,
so a wrong guess is never used.
"""
from __future__ import annotations

import hashlib
import itertools
import logging
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from backend.torrent_verify import TorrentInfo

if TYPE_CHECKING:
    from backend.seed_overlay import OverlayPlan

logger = logging.getLogger(__name__)

AUDIO_EXTS = (".flac", ".shn", ".wav", ".ape")
TEXT_EXTS = (".txt", ".md5", ".ffp", ".st5", ".nfo", ".log")
MAX_TEXT = 256 * 1024
MAX_COMBOS = 4000
#: Files besides the audio a checksum list may name; all their subsets are tried.
MAX_OTHERS = 14
MAX_SUBSETS = 20


class Digests:
    """MD5s and FLAC fingerprints of the files we hold, each worked out when asked for."""

    def __init__(self, sources: Mapping[int, Path]) -> None:
        self._sources = sources
        self._cache: dict[tuple[str, int], str | None] = {}

    def get(self, kind: str, index: int) -> str | None:
        """Return the ``"md5"`` or ``"ffp"`` of one torrent file, None if we cannot."""
        if (kind, index) not in self._cache:
            self._cache[kind, index] = self._read(kind, index)
        return self._cache[kind, index]

    def _read(self, kind: str, index: int) -> str | None:
        path = self._sources.get(index)
        if path is None:
            return None
        try:
            with path.open("rb") as fh:
                if kind == "md5":
                    return hashlib.file_digest(fh, "md5").hexdigest()
                head = fh.read(42)
        except OSError:
            return None
        # "fLaC", a 4-byte block header, then STREAMINFO: its last 16 bytes are the MD5.
        return head[26:42].hex() if head[:4] == b"fLaC" and len(head) == 42 else None


def text_variants(data: bytes) -> set[bytes]:
    """Return ``data`` as it is and with other line endings, BOM and closing newline."""
    lf = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    bare = lf.removeprefix(b"\xef\xbb\xbf")
    out: set[bytes] = {data}
    for body in {lf, bare, bare.rstrip(b"\n"), bare.rstrip(b"\n") + b"\n",
                 b"\n".join(x.rstrip() for x in bare.split(b"\n"))}:
        out |= {body, body.replace(b"\n", b"\r\n"), body.replace(b"\n", b"\r\r\n")}
    return out


def _subsets(lengths: list[int], total: int) -> list[tuple[int, ...]]:
    """Index sets of ``lengths`` that add up to ``total``, the smallest sets first."""
    if total < 0:
        return []
    return [c for k in range(len(lengths) + 1)
            for c in itertools.combinations(range(len(lengths)), k)
            if sum(lengths[i] for i in c) == total][:MAX_SUBSETS]


def checksum_lists(audio: list[tuple[int, str]], others: list[tuple[int, str]], size: int,
                   kind: str, digests: Digests) -> list[bytes]:
    """Write a checksum list in the usual layouts, keeping those of ``size`` bytes.

    A list covers every audio file and possibly some of the other files. Its length
    follows from the names alone, so a checksum is only worked out for a layout
    that fits.

    Args:
        audio: ``(torrent file index, path in the list)`` in torrent order.
        others: The same for files that may be listed too.
        size: Exact size wanted.
        kind: ``"md5"`` (``value  name``) or ``"ffp"`` (``name:value``).
        digests: Where the checksums come from.

    Returns:
        Candidate contents, possibly none.
    """
    if not audio:
        return []
    others = others[:MAX_OTHERS] if kind == "md5" else []
    out: list[bytes] = []
    for sep, nl, closed in itertools.product(
            (":",) if kind == "ffp" else ("  ", " *", " ", "\t"), ("\n", "\r\n"), (True, False)):
        # One byte a character in cp1252, so names give the length.
        line = 32 + len(sep) + len(nl)
        rest = size + (0 if closed else len(nl)) - sum(len(n) + line for _i, n in audio)
        for chosen in _subsets([len(n) + line for _i, n in others], rest):
            group = [others[c] for c in chosen]
            every = [*audio, *group]
            values = {i: digests.get(kind, i) for i, _n in every}
            if None in values.values():
                continue
            orders = (every, [*group, *audio], sorted(every, key=lambda e: e[1].lower()),
                      sorted(every, key=lambda e: e[1]), sorted(every))
            for order, slash in itertools.product(orders, ("/", "\\")):
                lines = [f"{n}{sep}{values[i]}" if kind == "ffp" else f"{values[i]}{sep}{n}"
                         for i, n in ((i, n.replace("/", slash)) for i, n in order)]
                body = nl.join(lines) + (nl if closed else "")
                out.append(body.encode("cp1252", "replace"))
    return list(dict.fromkeys(out))


def guesses(info: TorrentInfo, index: int, texts: Mapping[Path, bytes],
            digests: Digests) -> list[bytes]:
    """Every content we can offer for one missing file, each of the exact size."""
    rel, size = info.files[index]
    if size > MAX_TEXT:
        return []
    ext, here = Path(rel).suffix.lower(), Path(rel).parent
    out: list[bytes] = []
    for data in texts.values():
        if abs(len(data) - size) <= max(400, size // 4):
            out += [v for v in text_variants(data) if len(v) == size]
    if ext not in (".md5", ".ffp", ".txt", ".st5"):
        return list(dict.fromkeys(out))
    for base in dict.fromkeys((here, Path(Path(rel).parts[0]))):
        inside = [(i, Path(p).relative_to(base).as_posix())
                  for i, (p, _s) in enumerate(info.files)
                  if i != index and Path(p).is_relative_to(base)]
        audio = [e for e in inside if e[1].lower().endswith(AUDIO_EXTS)]
        other = [e for e in inside if not e[1].lower().endswith(AUDIO_EXTS)]
        for short in (False, True):
            def named(entries: list[tuple[int, str]], short: bool = short) -> list[tuple[int, str]]:
                return [(i, Path(n).name) for i, n in entries] if short else entries
            for kind in ("md5", "ffp"):
                out += checksum_lists(named(audio), named(other), size, kind, digests)
    return list(dict.fromkeys(out))


def rebuild(info: TorrentInfo, sources: Mapping[int, Path],
            texts: Mapping[Path, bytes]) -> dict[int, bytes]:
    """Find contents for missing files that the torrent's piece hashes accept.

    Files missing side by side share a piece and are only provable together, so
    each run of missing neighbours is tried as a whole.

    Args:
        info: Parsed torrent metadata.
        sources: ``{file index: local path}`` of the files we do hold.
        texts: Contents of the text files at hand.

    Returns:
        ``{file index: content}`` for every file that could be proved.
    """
    from backend.seed_overlay import _file_offsets

    offsets, ranges = _file_offsets(info), info.file_piece_ranges()
    missing = [i for i in range(len(info.files)) if i not in sources and info.files[i][1]]
    if not missing:
        return {}
    digests = Digests(sources)
    runs: list[list[int]] = []
    for i in missing:
        if runs and ranges[i][0] <= ranges[runs[-1][-1]][1]:
            runs[-1].append(i)
        else:
            runs.append([i])

    def piece(k: int, given: Mapping[int, bytes]) -> bytes | None:
        start = k * info.piece_length
        end = min(start + info.piece_length, info.total_size)
        buf = bytearray()
        for i, (_p, size) in enumerate(info.files):
            lo, hi = max(start, offsets[i]) - offsets[i], min(end, offsets[i] + size) - offsets[i]
            if hi <= lo:
                continue
            if i in given:
                buf += given[i][lo:hi]
            elif i in sources:
                with sources[i].open("rb") as fh:
                    fh.seek(lo)
                    buf += fh.read(hi - lo)
            else:
                return None
        return bytes(buf) if len(buf) == end - start else None

    found: dict[int, bytes] = {}
    for run in runs:
        options = [guesses(info, i, texts, digests) for i in run]
        total = 1
        for o in options:
            total *= len(o)
        if not 0 < total <= MAX_COMBOS:
            continue
        span = range(ranges[run[0]][0], ranges[run[-1]][1] + 1)
        for combo in itertools.product(*options):
            given = dict(zip(run, combo, strict=True))
            if all((d := piece(k, given)) is not None
                   and hashlib.sha1(d).digest() == info.piece_hash(k) for k in span):
                found |= given
                break
    return found


def wrong_files(info: TorrentInfo, sources: Mapping[int, Path]) -> list[int]:
    """Small files whose size fits but whose bytes the torrent rejects.

    Only the pieces holding a file up to ``MAX_TEXT`` bytes that is not audio are
    read, so this costs a few MB where a full check costs the whole recording. A
    bad piece names every such file in it: which one is wrong cannot be told.

    Args:
        info: Parsed torrent metadata.
        sources: ``{file index: local path}``.

    Returns:
        File indices, ascending.
    """
    from backend.seed_overlay import _file_offsets, _read_piece

    offsets, ranges = _file_offsets(info), info.file_piece_ranges()
    small = [i for i, (rel, size) in enumerate(info.files)
             if 0 < size <= MAX_TEXT and not rel.lower().endswith(AUDIO_EXTS)]
    in_piece: dict[int, list[int]] = {}
    for i in small:
        for k in range(ranges[i][0], ranges[i][1] + 1):
            in_piece.setdefault(k, []).append(i)
    bad: set[int] = set()
    for k, files in in_piece.items():
        data = _read_piece(info, offsets, dict(sources), k)
        if data is not None and hashlib.sha1(data).digest() != info.piece_hash(k):
            bad.update(files)
    return sorted(bad)


def write_missing(info: TorrentInfo, plan: OverlayPlan, folder: Path,
                  sidecars: Iterable[Path], dest: Path) -> tuple[dict[int, Path], list[int]]:
    """Rebuild the small files ``plan`` lacks or has wrong, and write them under ``dest``.

    Args:
        info: Parsed torrent metadata.
        plan: Overlay plan; not changed.
        folder: The collection folder; only read.
        sidecars: Further text files that belong to the recording.
        dest: Existing scratch directory outside the collection.

    Returns:
        ``{file index: rebuilt file}``, each proved by the torrent's piece hashes,
        and the indices of local files that stay wrong.
    """
    from backend.seed_overlay import COPY, LINK

    sources = {i: Path(e.source) for i, e in enumerate(plan.entries) if e.action in (LINK, COPY)}
    wrong = wrong_files(info, sources)
    if not wrong and len(sources) == len(plan.entries):
        return {}, []
    for i in wrong:
        del sources[i]
    texts: dict[Path, bytes] = {}
    for path in [*sorted(folder.rglob("*")), *sidecars]:
        if path.suffix.lower() in TEXT_EXTS and path.is_file():
            try:
                if path.stat().st_size <= MAX_TEXT:
                    texts[path] = path.read_bytes()
            except OSError:
                logger.warning("sidecar rebuild: cannot read %s", path)
    out: dict[int, Path] = {}
    for i, data in rebuild(info, sources, texts).items():
        # One directory each: two discs may both want a "disc.md5".
        target = dest / str(i) / Path(info.files[i][0]).name
        target.parent.mkdir(parents=True)
        target.write_bytes(data)
        out[i] = target
    return out, [i for i in wrong if i not in out]
