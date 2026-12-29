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
import re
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
_HASH_LINE = re.compile(r"^([0-9a-fA-F]{32})\s+\*?(.+?)\s*$")
_FFP_LINE = re.compile(r"^(.+?):([0-9a-fA-F]{32})\s*$")


def read_checksums(texts: Iterable[bytes]) -> tuple[dict[str, str], dict[str, str]]:
    """Collect ``{file name: md5}`` and ``{file name: ffp}`` from checksum texts.

    Args:
        texts: Contents of ``.md5`` / ``.ffp`` / lbdir files.

    Returns:
        The two mappings, keyed by lower-case base name. A name listed with two
        values is left out: there is no telling which one is meant.
    """
    md5: dict[str, set[str]] = {}
    ffp: dict[str, set[str]] = {}
    for blob in texts:
        for line in blob.decode("cp1252", "replace").splitlines():
            for rx, store, key, val in ((_HASH_LINE, md5, 2, 1), (_FFP_LINE, ffp, 1, 2)):
                if m := rx.match(line):
                    name = re.split(r"[\\/]", m[key])[-1].lower()
                    store.setdefault(name, set()).add(m[val].lower())
                    break
    return ({k: next(iter(v)) for k, v in md5.items() if len(v) == 1},
            {k: next(iter(v)) for k, v in ffp.items() if len(v) == 1})


def text_variants(data: bytes) -> set[bytes]:
    """Return ``data`` as it is and with other line endings, BOM and closing newline."""
    lf = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    bare = lf.removeprefix(b"\xef\xbb\xbf")
    out: set[bytes] = {data}
    for body in {lf, bare, bare.rstrip(b"\n"), bare.rstrip(b"\n") + b"\n",
                 b"\n".join(x.rstrip() for x in bare.split(b"\n"))}:
        out |= {body, body.replace(b"\n", b"\r\n"), body.replace(b"\n", b"\r\r\n")}
    return out


def checksum_lists(names: list[str], values: Mapping[str, str], size: int,
                   fingerprint: bool, extras: list[str] | None = None) -> list[bytes]:
    """Write a checksum list in the usual layouts, keeping those of ``size`` bytes.

    Args:
        names: Audio file paths in torrent order, relative to the list's folder.
        values: ``{lower-case base name: checksum}``.
        size: Exact size wanted.
        fingerprint: ``name:value`` lines instead of ``value  name``.
        extras: Other files that may be listed too (at most two are tried).

    Returns:
        Candidate contents, possibly none.
    """
    def key(name: str) -> str:
        return re.split(r"[\\/]", name)[-1].lower()

    if not names or any(key(n) not in values for n in names):
        return []
    extras = [e for e in (extras or []) if key(e) in values][:12]
    rank = {name: n for n, name in enumerate(values)}
    out: list[bytes] = []
    groups = [()] + [c for k in (1, 2) for c in itertools.combinations(extras, k)]
    for group, sep, nl, closed in itertools.product(
            groups, (":",) if fingerprint else ("  ", " *", " ", "\t"),
            ("\n", "\r\n"), (True, False)):
        every = [*names, *group]
        # One byte a character in cp1252, so the length is known before writing.
        length = sum(len(n) + 32 + len(sep) for n in every)
        if length + len(nl) * (len(every) - (not closed)) != size:
            continue
        orders = (every, [*group, *names], sorted(every, key=str.lower),
                  sorted(every, key=lambda n: rank[key(n)]))
        for order, slash in itertools.product(orders, ("/", "\\")):
            shown = [(n.replace("/", slash), values[key(n)]) for n in order]
            lines = [f"{n}{sep}{v}" if fingerprint else f"{v}{sep}{n}" for n, v in shown]
            body = nl.join(lines) + (nl if closed else "")
            out.append(body.encode("cp1252", "replace"))
    return list(dict.fromkeys(out))


def guesses(info: TorrentInfo, index: int, texts: Mapping[Path, bytes],
            md5: Mapping[str, str], ffp: Mapping[str, str]) -> list[bytes]:
    """Every content we can offer for one missing file, each of the exact size."""
    rel, size = info.files[index]
    if size > MAX_TEXT:
        return []
    ext, here = Path(rel).suffix.lower(), Path(rel).parent
    out: list[bytes] = []
    for data in texts.values():
        if abs(len(data) - size) <= max(400, size // 4):
            out += [v for v in text_variants(data) if len(v) == size]
    if ext in (".md5", ".ffp", ".txt", ".st5"):
        for base in {here, Path(Path(rel).parts[0])}:
            inside = [Path(p).relative_to(base).as_posix() for p, _s in info.files
                      if Path(p).is_relative_to(base)]
            audio = [p for p in inside if p.lower().endswith(AUDIO_EXTS)]
            other = [p for p in inside if not p.lower().endswith(AUDIO_EXTS)]
            for names in (audio, [Path(p).name for p in audio]):
                out += checksum_lists(names, md5, size, False, other)
                out += checksum_lists(names, ffp, size, True)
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
    md5, ffp = read_checksums(texts.values())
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
        options = [guesses(info, i, texts, md5, ffp) for i in run]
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
