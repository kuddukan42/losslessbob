"""Compose and post a recording to TUIT through its uploader API.

TUIT's Windows app posts to ``/api/v1/upload``; this module sends the same
fields and files (read from app v0.5.83, 2026-12-27), so a recording page looks
the same whichever tool made it. Values come from ``entries``, a scan of the
folder and the tracker's own ``show-lookup``.

Nothing here posts on its own. :func:`prepare_upload` composes the payload and
is the dry run; :func:`post_upload` is the single function that writes to the
tracker. Anything that must stop an upload is listed in
``UploadPayload.blockers``, which ``post_upload`` refuses on.

After an upload the tracker's own ``.torrent`` is fetched and seeded through
:func:`backend.tracker_seed.seed_torrent`. The one built here announces to a
placeholder and is only ever sent to the tracker.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from backend import db as database
from backend import (
    paths,
    taper_curation,
    torrent_maker,
    tracker_seed,
    tuit_media,
    tuit_scraper,
)
from backend.checksum_utils import compute_ffp, compute_md5
from backend.tuit_api import TuitApi, TuitApiError

logger = logging.getLogger(__name__)

#: Where the tracker's own ``.torrent`` for an upload is saved.
TORRENT_DIR = paths.DATA_DIR / "downloads" / "tuit"

#: Preview clips and spectrograms, one folder per LB, kept for review.
MEDIA_DIR = paths.DATA_DIR / "tuit" / "uploads"

#: The app builds its torrent against this literal; the server swaps in the
#: real announce URL. No passkey ever goes into a file we build.
PLACEHOLDER_ANNOUNCE = f"{tuit_scraper.BASE_URL}/announce/PASSKEY"

#: Server cap on the ``.torrent``, from the upload form.
MAX_TORRENT_BYTES = 512 * 1024

#: Server caps on free text, in characters, from the app.
TEXT_CAPS = {"notes": 15000, "lineage": 15000, "description": 10000,
             "ffp": 50000, "md5": 50000}

#: Server cap on the info file, from the form's help text.
MAX_INFO_BYTES = 256 * 1024

AUDIO_EXTS = {".flac", ".shn", ".wav", ".aiff", ".aif", ".ape"}

#: Formats that cannot be the source of a lossless upload.
LOSSY_EXTS = {".mp3", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".wma"}

#: Audio the tracker refuses a whole torrent over: the app's own list.
REFUSED_EXTS = LOSSY_EXTS | {".ape", ".wv", ".aif", ".aiff", ".aifc", ".dsf", ".dff",
                             ".ac3", ".dts", ".mka", ".mp4"}

#: ``entries.lb_category`` values the upload page says do not belong on TUIT.
BLOCKED_CATEGORIES = frozenset({"compilation", "studio", "rehearsal", "interview", "radio"})

#: Blockers a curator may overrule with ``allow``. The others are refused by the
#: server, or would publish something wrong.
WAIVABLE = frozenset({"category", "duplicate_lb", "lb_mismatch"})

#: ffmpeg sample formats → PCM bit depth. The trailing 'p' is planar layout,
#: not a different width. This is the *last* resort of :func:`_depth_from_probe`
#: because ffmpeg decodes 24-bit FLAC into an s32 buffer — sample_fmt describes
#: the decoded buffer, while bits_per_raw_sample describes the file.
SAMPLE_FMT_DEPTH = {
    "u8": 8, "u8p": 8,
    "s16": 16, "s16p": 16,
    "s32": 32, "s32p": 32,
    "flt": 32, "fltp": 32,
    "dbl": 64, "dblp": 64,
}
INFO_EXTS = (".txt", ".nfo", ".log")

# ── The form's fixed vocabularies ────────────────────────────────────────────
# Every select on /upload is closed. A value outside these sets is silently
# dropped by Laravel's validator, so mapping happens here and anything that
# will not map is reported as a warning rather than guessed at.

SOURCE_TYPES = ("audience", "soundboard", "matrix", "radio", "tv", "ald")
FORMATS = ("flac", "shn")
QUALITIES = ("excellent", "very-good", "good", "fair", "poor")
BIT_DEPTHS = (16, 24, 32)
SAMPLE_RATES = (44100, 48000, 88200, 96000)

#: ``entries.source_type`` → the form's ``source_type``. The left-hand side is
#: the full observed vocabulary of the column (6 values over 16,703 entries).
SOURCE_TYPE_MAP = {
    "audience": "audience",
    "aud": "audience",
    "soundboard": "soundboard",
    "sbd": "soundboard",
    "ald": "ald",
    "fm": "radio",
    "fm/pre-fm": "radio",
    "pre-fm": "radio",
    "mixed": "matrix",
    "matrix": "matrix",
    "mtx": "matrix",
    "tv": "tv",
    # Phrase forms, taken from the official desktop uploader's own
    # normalisation table. entries.source_type does not hold these today, but
    # a --set override or a hand-edited row can, and they cost nothing here.
    "audience recording": "audience",
    "audience master": "audience",
    "soundboard recording": "soundboard",
    "soundboard master": "soundboard",
    "matrix recording": "matrix",
}

#: Free-text quality tokens → the form's ``audio_quality``, used only when
#: ``entries.rating`` is blank (2,838 entries) and a grade has to come out of
#: prose instead. The vocabulary is the desktop uploader's, which is the best
#: evidence available of what the tracker's own curators write. 'off master'
#: and 'low gen' are deliberately absent: they describe a tape's generation,
#: not how it sounds, and mapping them to a grade would be inventing one.
QUALITY_TOKENS = {
    "excellent": "excellent", "exc": "excellent", "ex+": "excellent",
    "ex": "excellent",
    "very good": "very-good", "very-good": "very-good", "vg+": "very-good",
    "vg": "very-good",
    "good": "good",
    "fair": "fair",
    "poor": "poor",
}

#: Extra "nobody knows who taped this" values, lifted from the official
#: desktop uploader's own normalisation table. ``taper_curation`` already owns
#: the repo's placeholder vocabulary and is consulted first; these are the ones
#: it does not carry yet. They stay local to the outbound path on purpose —
#: folding 'anonymous', 'various', 'me' and friends into
#: ``taper_curation._PLACEHOLDER_TAPERS`` is very likely right, but it would
#: move badge trust and the TODO-213 curation counts, which is a decision for
#: that subsystem rather than a side effect of building an uploader.
EXTRA_PLACEHOLDER_TAPERS = frozenset({
    "not certain", "not known", "unknow", "identity withheld",
    "identity unknown", "anonymous", "anon", "no info", "no information",
    "no idea", "various", "me", "myself", "self",
})

#: Longest an unrecognised taper value may be, in words, before it is read as
#: info-file prose rather than a handle. Three-part human names ('Clay C.
#: Brennecke') are the longest real handles in entries, so three is the cut.
MAX_TAPER_WORDS = 3

#: ``entries.rating`` → the form's ``audio_quality``. LB grades on A+…D-, TUIT
#: on five slugs. Checked 2026-12-27 against the recordings TUIT already holds:
#: B- is 'fair' 259 times and never 'good'; C and C- are always 'poor'.
QUALITY_MAP = {
    "a+": "excellent", "a": "excellent",
    "a-": "very-good", "b+": "very-good",
    "b": "good", "b-": "fair",
    "c+": "fair", "c": "poor", "c-": "poor",
    "d+": "poor", "d": "poor", "d-": "poor", "f": "poor",
}


@dataclass
class UploadPayload:
    """A composed but unsent upload.

    Attributes:
        lb_number: LB number being posted.
        fields: Text fields, named as the API names them.
        source_folder: Folder the torrent covers.
        info_path: File the ``notes`` field was read from, if any.
        torrent_path: Generated ``.torrent``; empty on a payload-only run.
        info_hash: Infohash of that torrent.
        sample_path: Preview MP3, if one was made.
        spectrogram_path: Spectrogram PNG, if one was made.
        images: Artwork to send, cover first.
        show: The tracker's show row this attaches to, if matched.
        lb_check: Result of :func:`check_catalogue`, or {}.
        blockers: ``{code: reason}`` for everything that must stop a POST.
        warnings: Notes about anything left blank or guessed.
        upload_id: ``tuit_uploads`` row this payload was recorded as, so a
            later POST advances the same attempt instead of filing a new one.
    """

    lb_number: int
    fields: dict
    source_folder: str = ""
    info_path: Path | None = None
    torrent_path: str = ""
    info_hash: str = ""
    sample_path: Path | None = None
    spectrogram_path: Path | None = None
    images: list[Path] = field(default_factory=list)
    show: dict | None = None
    lb_check: dict = field(default_factory=dict)
    blockers: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    upload_id: int | None = None

    def as_dict(self) -> dict:
        """Return a JSON-serialisable view, for logging and the CLI."""
        return {
            "lb_number": self.lb_number,
            "fields": dict(self.fields),
            "info_file": str(self.info_path or ""),
            "torrent_path": self.torrent_path,
            "info_hash": self.info_hash,
            "sample": str(self.sample_path or ""),
            "spectrogram": str(self.spectrogram_path or ""),
            "images": [str(p) for p in self.images],
            "source_folder": self.source_folder,
            "show": self.show,
            "lb_check": self.lb_check,
            "blockers": dict(self.blockers),
            "warnings": list(self.warnings),
        }


# ── Folder inspection ────────────────────────────────────────────────────────


def _depth_from_probe(stream: dict) -> int | None:
    """Read a PCM bit depth out of one ffprobe audio stream.

    Three fields can carry it and they disagree by design, so they are tried
    in order of how closely each describes the file rather than the decoder's
    output buffer:

    1. ``bits_per_raw_sample`` — what the encoder was given. A 24-bit FLAC says
       24 here while decoding into a 32-bit buffer.
    2. ``bits_per_sample`` — set for uncompressed PCM, and 0 for every codec
       that has to be decoded, which is why the zero must be rejected rather
       than treated as a reading.
    3. ``sample_fmt`` — always present. It is how a shorten stream's 16 bits
       are recovered, since shn populates neither of the first two.

    Args:
        stream: One entry from ffprobe's ``streams`` array.

    Returns:
        The bit depth, or None when the stream describes none.
    """
    for key in ("bits_per_raw_sample", "bits_per_sample"):
        raw = stream.get(key)
        try:
            value = int(raw)
        except (TypeError, ValueError):
            continue
        if value > 0:
            return value
    return SAMPLE_FMT_DEPTH.get(str(stream.get("sample_fmt") or "").lower())


def _is_payload(root: Path, path: Path) -> bool:
    """Return False for files the torrent leaves out, which are never uploaded."""
    return not torrent_maker.is_left_out(root, path)


def payload_files(folder: str | Path) -> list[Path]:
    """Return every file of a folder that the torrent will carry, sorted."""
    root = Path(folder)
    return sorted(p for p in root.rglob("*") if p.is_file() and _is_payload(root, p))


def probe_audio(folder: str | Path, sample_size: int = 5) -> dict:
    """Probe a folder's audio files for format, bit depth and sample rate.

    Samples the first few audio files rather than the whole folder — a
    recording is one transfer and does not change format mid-set. ``mixed``
    flags the case where it does anyway, which is a curator's problem, not
    something to average away.

    Args:
        folder: Recording folder to probe.
        sample_size: How many audio files to read.

    Returns:
        Dict with ``format`` ('flac'/'shn'/…), ``bit_depth``, ``sample_rate``
        (Hz), ``mixed`` (bool) and ``files_probed``. Values are None when
        nothing could be read.
    """
    empty = {"format": None, "bit_depth": None, "sample_rate": None,
             "mixed": False, "files_probed": 0}
    root = Path(folder)
    if not root.is_dir():
        return empty

    audio = [
        Path(dirpath) / name
        for dirpath, _, names in os.walk(root)
        for name in names
        if Path(name).suffix.lower() in AUDIO_EXTS and _is_payload(root, Path(dirpath) / name)
    ]
    if not audio:
        return empty

    results = []
    for path in sorted(audio)[:sample_size]:
        fmt = bits = rate = None
        try:
            import soundfile as sf

            info = sf.info(str(path))
            fmt = info.format.lower()
            rate = info.samplerate
            subtype = (info.subtype or "").upper()
            for depth in BIT_DEPTHS:
                if f"PCM_{depth}" in subtype:
                    bits = depth
                    break
            if bits is None and ("FLOAT" in subtype or "DOUBLE" in subtype):
                bits = 32
        except Exception:  # noqa: BLE001 - shn and friends need ffprobe
            try:
                out = subprocess.run(
                    ["ffprobe", "-v", "quiet", "-print_format", "json",
                     "-show_streams", "-select_streams", "a:0", str(path)],
                    capture_output=True, text=True, timeout=15, check=False,
                )
                streams = json.loads(out.stdout or "{}").get("streams", [])
                if streams:
                    stream = streams[0]
                    fmt = path.suffix.lstrip(".").lower()
                    rate = int(stream.get("sample_rate") or 0) or None
                    bits = _depth_from_probe(stream)
            except Exception:  # noqa: BLE001
                pass
        if fmt:
            results.append({"format": fmt, "bit_depth": bits, "sample_rate": rate})

    if not results:
        # Nothing decoded, but the extensions still say what the format is.
        exts = {p.suffix.lstrip(".").lower() for p in audio}
        return {**empty, "format": sorted(exts)[0] if len(exts) == 1 else None,
                "files_probed": min(len(audio), sample_size)}

    fmts = {r["format"] for r in results if r["format"]}
    depths = {r["bit_depth"] for r in results if r["bit_depth"]}
    rates = {r["sample_rate"] for r in results if r["sample_rate"]}
    return {
        "format": sorted(fmts)[0] if fmts else None,
        "bit_depth": sorted(depths)[0] if depths else None,
        "sample_rate": sorted(rates)[0] if rates else None,
        "mixed": len(fmts) > 1 or len(depths) > 1 or len(rates) > 1,
        "files_probed": len(results),
    }


def _read_text(path: Path) -> str:
    """Read an info or checksum file: UTF-8, or Windows-1252 for the older ones."""
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def read_sidecars(folder: str | Path, exts: tuple[str, ...]) -> str:
    """Join the text of every checksum sidecar with one of these extensions.

    Multi-disc sets often keep one sidecar per disc, so all are read.

    Args:
        folder: Recording folder to search.
        exts: Lower-case suffixes, e.g. ``(".ffp",)``.

    Returns:
        The joined text, each distinct file once, or "".
    """
    texts: list[str] = []
    for path in payload_files(folder):
        if path.suffix.lower() in exts:
            text = _read_text(path).strip()
            if text and text not in texts:
                texts.append(text)
    return "\n".join(texts)


def _is_checksum_list(path: Path) -> bool:
    """Tell whether at least half of a text file's filled lines hold an MD5.

    Names don't give these away: ``…_mychecksums.txt`` is one of many.
    """
    lines = [line for line in _read_text(path).splitlines() if line.strip()]
    hashed = sum(1 for line in lines if re.search(r"\b[0-9a-fA-F]{32}\b", line))
    return bool(lines) and hashed * 2 >= len(lines)


def find_info_file(folder: str | Path) -> Path | None:
    """Pick the info/README file whose text becomes the ``notes`` field.

    The best candidate is the largest plain-text file under the cap that is not
    a checksum listing. LB's own ``LBF-…`` files are never the taper's notes,
    nor are the ``._…`` files macOS leaves beside the real ones.

    Args:
        folder: Recording folder to search.

    Returns:
        Path to the chosen file, or None when the folder has no usable one.
    """
    root = Path(folder)
    if not root.is_dir():
        return None
    candidates = []
    for path in sorted(root.rglob("*")):
        if (not path.is_file() or path.suffix.lower() not in INFO_EXTS
                or not _is_payload(root, path)):
            continue
        low = path.name.lower()
        if low.startswith("._"):  # macOS resource fork: binary, whatever its suffix
            continue
        if low.endswith((".md5.txt", ".ffp.txt", ".st5.txt", ".spec.txt")):
            continue
        if low.startswith("lbf-") or re.search(r"lbdir|\b(md5|ffp|st5|shntool)\b", low):
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if 0 < size <= MAX_INFO_BYTES and not _is_checksum_list(path):
            candidates.append((size, path))
    if not candidates:
        return None
    return max(candidates)[1]


# ── Show resolution ──────────────────────────────────────────────────────────


def pick_show(shows: list[dict], venue: str = "") -> dict | None:
    """Choose the show to attach to from the tracker's shows on one date.

    Args:
        shows: Rows with ``show_id``, ``venue`` and ``set_label``.
        venue: Venue name, used to settle a two-show date.

    Returns:
        The matching row, or None when there is none or the venue does not
        settle it. Two shows at the SAME venue are an early/late pair: nothing
        in entries says which half a recording is, so that goes to the curator.
    """
    if len(shows) == 1:
        return shows[0]
    norm = _norm(venue)
    if not norm:
        return None
    names = [_norm(s.get("venue") or "") for s in shows]
    exact = [s for s, n in zip(shows, names, strict=True) if n == norm]
    near = exact or [s for s, n in zip(shows, names, strict=True)
                     if n and (n in norm or norm in n)]
    return near[0] if len(near) == 1 else None


def _norm(text: str) -> str:
    """Lowercase and strip punctuation, for venue comparison."""
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


# ── Payload composition ──────────────────────────────────────────────────────


def _local_show_facts(lb_number: int, db_path=None) -> dict:
    """Gather date, venue and tour for an LB number from the local DB.

    ``entries.location`` is noisy free text, so the venue comes from
    ``olof_events`` where the date resolves one — the same rule the dossier
    uses for show identity.

    Args:
        lb_number: LB number to look up.
        db_path: Optional DB path override.

    Returns:
        Dict with ``date_iso``, ``venue``, ``city``, ``region``, ``country``,
        ``tour`` and ``location`` (the raw entries string).
    """
    facts = {"date_iso": "", "venue": "", "city": "", "region": "",
             "country": "", "tour": "", "location": ""}
    with database.get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT date_str, location FROM entries WHERE lb_number=?",
            (lb_number,),
        ).fetchone()
        if not row:
            return facts
        facts["location"] = row["location"] or ""
        facts["date_iso"] = database._entry_date_to_iso_local(row["date_str"]) or ""
        if not facts["date_iso"]:
            return facts
        event = conn.execute(
            "SELECT venue, city, region, country, tour_name FROM olof_events "
            " WHERE date_str=? AND event_type='concert' ORDER BY event_id LIMIT 1",
            (facts["date_iso"],),
        ).fetchone()
        if event:
            facts.update({
                "venue": event["venue"] or "",
                "city": event["city"] or "",
                "region": event["region"] or "",
                "country": event["country"] or "",
                "tour": event["tour_name"] or "",
            })
    return facts


def normalise_taper(name: str) -> tuple[str, str]:
    """Decide what to put in the ``taper`` field, and how sure we are.

    ``entries.taper_name`` is transcribed from info files and is not clean: it
    holds real handles, every spelling of "nobody knows", and — often enough to
    matter — text that was never a taper at all ('ripped with EAC', 'excellent
    to outstanding sound'). Posting any of the latter two gives the tracker a
    taper called 'anonymous' with 300 recordings, or one called 'ripped with
    EAC'. ``taper_curation`` already owns the vocabulary that tells them apart,
    so this defers to it and only adds the placeholders it does not carry yet.

    Args:
        name: Raw taper text.

    Returns:
        ``(handle, note)``. ``handle`` is "" when the text carries no
        attribution. ``note`` is "" when the handle is a known taper,
        'placeholder' when the text means unknown, 'not_a_taper' when the
        vocabulary bars it, and 'unrecognised' for a handle nobody has seen
        before — which is sent, since a new taper looks exactly like that, but
        is worth a curator's eye first.
    """
    cleaned = re.sub(r"\s+", " ", (name or "").strip())
    if not cleaned:
        return "", ""
    if cleaned.lower().strip(" .") in EXTRA_PLACEHOLDER_TAPERS:
        return "", "placeholder"
    if taper_curation.is_placeholder(cleaned):
        return "", "placeholder"

    canon = taper_curation.canonical(cleaned)
    reason = taper_curation.exclusion_reason(canon)
    if reason in ("not_taper_builtin", "not_taper_user"):
        return "", "not_a_taper"
    if reason == "unknown_text":
        # An unrecognised handle and a sentence of info-file prose are the same
        # thing to the vocabulary, so fall back to shape. Real handles are
        # short — 'cos11', 'shu', 'Clay C. Brennecke' — while the pollution in
        # this column is phrases ('excellent to outstanding sound'). Three
        # tokens is the cut: it keeps a three-part human name and drops prose.
        # It is a shape test, not a vocabulary one, so short pollution like
        # 'ripped with EAC' still gets through — with the warning below.
        if len(cleaned.split()) > MAX_TAPER_WORDS:
            return "", "not_a_taper"
        return cleaned, "unrecognised"
    return cleaned, ""


def quality_from_text(text: str) -> str:
    """Recover an ``audio_quality`` slug from free prose.

    Only used when ``entries.rating`` is blank. Tokens are matched longest
    first and on word boundaries, so the 'ex' in 'excellent' — or in
    'experimental' — never decides the grade.

    Args:
        text: Description or notes to scan.

    Returns:
        A slug from :data:`QUALITIES`, or "" when the text says nothing.
    """
    if not text:
        return ""
    low = text.lower()
    for token in sorted(QUALITY_TOKENS, key=len, reverse=True):
        if re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", low):
            return QUALITY_TOKENS[token]
    return ""


def scan_folder(folder: str | Path) -> tuple[dict[str, str], list[str]]:
    """Look for files that stop TUIT from accepting a folder.

    Args:
        folder: Recording folder to inspect.

    Returns:
        ``(blockers, warnings)``.
    """
    files = payload_files(folder)
    exts = {p.suffix.lower() for p in files}
    blockers: dict[str, str] = {}
    warnings: list[str] = []
    refused = sorted(e.lstrip(".") for e in exts & REFUSED_EXTS)
    if refused:
        blockers["refused_audio"] = (
            f"folder contains {'/'.join(refused)} — TUIT rejects the whole torrent")
    if {".flac", ".shn"} <= exts:
        blockers["mixed_format"] = "folder mixes flac and shn"
    wavs = sum(p.suffix.lower() == ".wav" for p in files)
    if wavs and not exts & {".flac", ".shn"}:
        blockers["wav_only"] = "folder holds only .wav — TUIT takes flac or shn"
    elif wavs:
        warnings.append(f"wav: {wavs} stray .wav file(s) alongside the lossless audio")
    empty = []
    for path in files:
        if path.suffix.lower() in AUDIO_EXTS:
            with path.open("rb") as fh:
                if not any(fh.read(4096)):
                    empty.append(path.name)
    if empty:
        blockers["empty_audio"] = f"no audio inside: {', '.join(empty[:5])}"
    return blockers, warnings


def check_catalogue(folder: str | Path, catalogue: list[dict]) -> dict:
    """Compare a folder's audio with the hashes Lossless Bob catalogued.

    A FLAC matches on its fingerprint, or on its whole-file MD5 where the
    catalogue has no fingerprint; everything else matches on MD5. An LB can have
    several catalogued versions (``source_file``), so the best one is used.

    Args:
        folder: Recording folder.
        catalogue: Rows from :meth:`TuitApi.lb_files`.

    Returns:
        Dict with ``status`` ('ok', 'partial', 'incomplete', 'mismatch' or
        'none'), ``matched``, ``mismatched``, ``missing``, ``extra``,
        ``retagged`` (fingerprint matches, MD5 differs) and ``version``. Only
        'ok' means every catalogued track is here and nothing else is.
    """
    def suffix(row: dict) -> str:
        return Path(row.get("filename") or "").suffix.lower()

    def base(name: str) -> str:
        return re.split(r"[/\\]", name)[-1].lower()

    versions: dict[str, list[dict]] = {}
    for row in catalogue:
        if suffix(row) in AUDIO_EXTS and (row.get("ffp_hash") or row.get("md5_hash")):
            versions.setdefault(row.get("source_file") or "", []).append(row)
    if len(versions) > 1:  # one lbdir per disc: the set is all of them together
        versions["all versions"] = [r for rows in versions.values() for r in rows]
    result = {"status": "none", "matched": 0, "mismatched": [], "missing": [],
              "extra": [], "retagged": [], "version": ""}
    if not versions:
        return result

    audio = [p for p in payload_files(folder) if p.suffix.lower() in AUDIO_EXTS]
    ffps = {p: compute_ffp(p) for p in audio if p.suffix.lower() == ".flac"}
    md5s = {p: compute_md5(p) for p in audio}
    names = {p.name.lower() for p in audio}

    def compare(version: str, rows: list[dict]) -> dict:
        if any(suffix(r) in (".flac", ".shn") for r in rows):
            # The decoded WAVs are sometimes listed beside the files themselves.
            rows = [r for r in rows if suffix(r) != ".wav"]
        found: set[Path] = set()
        out = {**result, "version": version, "mismatched": [], "missing": [], "retagged": []}
        for row in rows:
            ffp = (row.get("ffp_hash") or "").lower()
            md5 = (row.get("md5_hash") or "").lower()
            hits = [p for p in audio if ffp.strip("0") and ffps.get(p) == ffp]
            if not hits and not (ffp and suffix(row) == ".flac"):
                hits = [p for p in audio if md5 and md5s[p] == md5]
            if hits:
                found.update(hits)
                out["matched"] += 1
                if md5 and all(md5s[p] != md5 for p in hits):
                    out["retagged"].append(row["filename"])
            elif base(row["filename"]) in names:
                out["mismatched"].append(row["filename"])
            else:
                out["missing"].append(row["filename"])
        out["extra"] = [p.name for p in audio if p not in found]
        out["status"] = ("mismatch" if out["mismatched"] else "incomplete" if out["missing"]
                         else "partial" if out["extra"] else "ok")
        return out

    return min((compare(v, rows) for v, rows in versions.items()),
               key=lambda r: (r["status"] != "ok", len(r["mismatched"]) + len(r["missing"])
                              + len(r["extra"]), -r["matched"]))


def build_fields(lb_number: int, folder: str | Path, db_path=None) -> tuple[dict, list[str]]:
    """Compose every upload field this install can fill from local data.

    ``show_id`` and the file parts are not set here. Everything else comes out
    of ``entries``, ``olof_events`` and a probe of the folder.

    Args:
        lb_number: LB number being posted.
        folder: Collection folder holding the audio.
        db_path: Optional DB path override.

    Returns:
        ``(fields, warnings)``. Warnings name each value that could not be
        derived, so a curator can fill it in before the POST rather than
        discovering the gap on the tracker.
    """
    warnings: list[str] = []
    # get_entry returns {'entry': …, 'checksums': …, 'files': …}; only the
    # entry row carries the catalogue fields the form wants.
    entry = (database.get_entry(lb_number, db_path) or {}).get("entry") or {}
    facts = _local_show_facts(lb_number, db_path)
    audio = probe_audio(folder)

    fields: dict = {"lb_number": str(lb_number)}

    raw_source = (entry.get("source_type") or "").strip().lower()
    source = SOURCE_TYPE_MAP.get(raw_source, "")
    if source:
        fields["source_type"] = source
    else:
        warnings.append(
            f"source_type: entries has {entry.get('source_type')!r}, "
            "which maps to nothing TUIT has"
        )

    fmt = (audio.get("format") or "").lower()
    if fmt in FORMATS:
        fields["format"] = fmt
    else:
        warnings.append(f"format: probed {fmt or 'nothing'}; TUIT accepts flac or shn")

    rating = (entry.get("rating") or "").strip().lower()
    quality = QUALITY_MAP.get(rating, "")
    if quality:
        fields["audio_quality"] = quality
    else:
        # No letter grade. The curator usually still said how it sounds
        # somewhere in the description, in the tracker's own shorthand.
        quality = quality_from_text(entry.get("description") or "")
        if quality:
            fields["audio_quality"] = quality
            warnings.append(
                f"audio_quality: no rating — read {quality!r} out of the description"
            )
        else:
            warnings.append(f"audio_quality: entries.rating is {entry.get('rating')!r}")

    if audio.get("bit_depth") in BIT_DEPTHS:
        fields["bit_depth"] = str(audio["bit_depth"])
    elif fields.get("format") == "shn":
        # Only reached when ffprobe could not read the file at all — a readable
        # shorten stream reports s16p and resolves above. Shorten carried 8- or
        # 16-bit PCM only, and all 1,233 SHN recordings on TUIT are labelled
        # 16/44, so fall back to 16 and say so rather than post it blank.
        fields["bit_depth"] = "16"
        warnings.append(
            "bit_depth: fell back to 16 — shn present but nothing could read it"
        )
    else:
        warnings.append(f"bit_depth: probed {audio.get('bit_depth')!r}")
    if audio.get("sample_rate") in SAMPLE_RATES:
        fields["sample_rate"] = str(audio["sample_rate"])
    else:
        warnings.append(f"sample_rate: probed {audio.get('sample_rate')!r}")
    if audio.get("mixed"):
        warnings.append("audio is mixed format/depth/rate — the lowest was taken")

    raw_taper = (entry.get("taper_name") or "").strip()
    taper, taper_note = normalise_taper(raw_taper)
    if taper:
        fields["taper"] = taper
    if taper_note == "placeholder":
        warnings.append(
            f"taper: {raw_taper!r} means 'unknown' — sent blank rather than as a handle"
        )
    elif taper_note == "not_a_taper":
        warnings.append(
            f"taper: {raw_taper!r} is barred by the taper vocabulary (gear, source "
            "or label text, not a person) — sent blank"
        )
    elif taper_note == "unrecognised":
        warnings.append(
            f"taper: {raw_taper!r} is not a known handle — sending it anyway, but "
            "check it is a taper and not stray info-file text"
        )
    lineage = (entry.get("source_chain") or "").strip()
    if lineage:
        fields["lineage"] = lineage
    else:
        warnings.append("lineage: entries.source_chain is empty")

    description = (entry.get("description") or "").strip()
    if description:
        fields["description"] = description

    ffp = read_sidecars(folder, (".ffp",))
    if ffp:
        fields["ffp"] = ffp
    else:
        warnings.append("ffp: no .ffp sidecar in the folder")
    md5 = read_sidecars(folder, (".md5", ".st5"))
    if md5:
        fields["md5"] = md5
    # Read from the audio itself: lets the tracker recognise a renamed copy.
    prints = [(p.name, compute_ffp(p)) for p in payload_files(folder)
              if p.suffix.lower() == ".flac"]
    prints = [f"{name}:{value}" for name, value in prints if value and value.strip("0")]
    if prints:
        fields["fingerprints"] = "\n".join(prints)

    fields["show_date"] = facts["date_iso"]
    fields["venue"] = facts["venue"]
    fields["city"] = facts["city"]
    fields["state"] = facts["region"]
    fields["country"] = facts["country"]
    fields["tour"] = facts["tour"]
    if not facts["date_iso"]:
        warnings.append(
            f"date: entries.date_str is {entry.get('date_str')!r} — a circa date "
            "cannot resolve a show; set show_id by hand"
        )
    if not facts["venue"]:
        warnings.append(
            f"venue: no olof_events concert on {facts['date_iso'] or 'that date'}; "
            f"entries.location is {facts['location']!r}"
        )

    return {k: v for k, v in fields.items() if v}, warnings


_SHOW_FIELDS = ("show_date", "venue", "city", "state", "country", "tour")


def _apply_lookup(payload: UploadPayload, lookup: dict) -> None:
    """Fill gaps from the tracker's lookup, attach the show, and note duplicates.

    Local values win: the catalogue here is the same one, curated further. The
    tracker's are used only where ours are blank.
    """
    fields, warnings = payload.fields, payload.warnings
    lb = lookup.get("lb") or {}
    for key, source in (("lineage", "lineage"), ("equipment", "equipment"),
                        ("mastered_by", "mastered_by"),
                        ("recording_position", "recording_position"),
                        ("audio_quality", "audio_quality"), ("source_type", "source_hint")):
        if not fields.get(key) and lb.get(source):
            fields[key] = str(lb[source])
            warnings.append(f"{key}: blank here — took {fields[key]!r} from TUIT's lookup")

    show = pick_show(lookup.get("existing") or [], fields.get("venue", ""))
    if show:
        payload.show = show
        fields.setdefault("show_id", str(show["show_id"]))
        if show.get("needs_repair"):
            warnings.append(f"show: #{show['show_id']} has a bad venue or city — sending ours")
    else:
        if lookup.get("existing"):
            choices = ", ".join(
                f"{s.get('show_id')} ({s.get('venue')}, {s.get('set_label') or 'no label'})"
                for s in lookup["existing"])
            warnings.append(f"show_id: several shows on this date — set show_id to one of {choices}")
        hint = lookup.get("suggestion") or {}
        if hint.get("source") not in ("official", "setlist.fm"):
            hint = lb if lb.get("location_confident") else {}
        for key in ("venue", "city", "state", "country"):
            if not fields.get(key) and hint.get(key):
                fields[key] = str(hint[key])

    same_audio, same_lb = lookup.get("on_tracker"), lookup.get("lb_on_tracker")
    if same_audio:
        payload.blockers["duplicate"] = (
            f"TUIT already has this audio as /recordings/{same_audio.get('recording_id')} "
            f"(matched by {same_audio.get('matched_by') or 'fingerprint'})")
    if same_lb:
        payload.blockers["duplicate_lb"] = (
            f"TUIT already has this LB number as /recordings/{same_lb.get('recording_id')}")
    conflict = lookup.get("lb_conflict")
    if conflict:
        payload.blockers["lb_mismatch"] = (
            f"TUIT says this audio is LB-{conflict.get('audio_lb')}")


def _judge_catalogue(payload: UploadPayload) -> None:
    """Turn the catalogue comparison into ``lb_verified``, a blocker or a warning."""
    check = payload.lb_check
    status = check["status"]
    if status == "ok":
        payload.fields["lb_verified"] = "1"
    elif status == "none":
        payload.warnings.append("lb check: Lossless Bob has no audio hashes for this LB")
    elif status == "mismatch":
        payload.blockers["lb_mismatch"] = (
            f"{len(check['mismatched'])} track(s) differ from Lossless Bob's hashes: "
            + ", ".join(check["mismatched"][:5]))
    elif status == "incomplete":
        payload.blockers["incomplete"] = (
            f"{len(check['missing'])} catalogued track(s) are not in the folder: "
            + ", ".join(check["missing"][:5])
            + " — a genuine partial set needs allow_partial=1")
    else:
        payload.warnings.append(
            "lb check: not in the catalogue: " + ", ".join(check["extra"][:5]))
    if check["retagged"]:
        payload.warnings.append(
            f"lb check: {len(check['retagged'])} track(s) match on fingerprint "
            "but not on MD5 (tags or encoder differ)")


def _judge_fields(payload: UploadPayload, category: str) -> None:
    """Block on required fields that are empty and on out-of-scope categories."""
    fields = payload.fields
    for key, valid in (("source_type", SOURCE_TYPES), ("format", FORMATS),
                       ("audio_quality", QUALITIES)):
        if fields.get(key) not in valid:
            payload.blockers[key] = (
                f"required, but it is {fields.get(key) or 'blank'} — "
                f"set {key} to one of {', '.join(valid)}")
    if not fields.get("show_id"):
        blank = [k for k in ("show_date", "venue", "city", "country") if not fields.get(k)]
        if blank:
            payload.blockers["show"] = (
                f"no show matched, and a new one needs {', '.join(blank)}")
        elif any(w.startswith("show_id: several") for w in payload.warnings):
            payload.blockers["show"] = "several shows on this date — set show_id"
        else:
            payload.warnings.append(
                "show_id: no show on TUIT for this date — one will be created")
    if category in BLOCKED_CATEGORIES:
        payload.blockers["category"] = (
            f"entries calls this {category}; TUIT takes live concerts only")
    if fields.get("allow_partial") == "1" or fields.get("remaster") == "1":
        payload.blockers.pop("incomplete", None)
    for key, cap in TEXT_CAPS.items():
        if len(fields.get(key, "")) > cap:
            fields[key] = fields[key][:cap]
            payload.warnings.append(f"{key}: cut to TUIT's {cap:,}-character limit")


def _make_media(payload: UploadPayload, files: list[Path]) -> None:
    """Make the preview clip and spectrogram and pick the artwork."""
    payload.images, notes = tuit_media.pick_images(files)
    payload.warnings.extend(notes)
    track = tuit_media.longest_track(
        [p for p in files if p.suffix.lower() in (".flac", ".shn", ".wav")])
    if track is None:
        payload.warnings.append("preview: no readable track")
        return
    out = MEDIA_DIR / f"LB-{payload.lb_number:05d}"
    out.mkdir(parents=True, exist_ok=True)
    sample, picture = out / "sample.mp3", out / "spectrogram.png"
    error = tuit_media.make_sample(track, sample)
    if error:
        payload.warnings.append(f"preview: not made — {error}")
    else:
        payload.sample_path = sample
    error = tuit_media.make_spectrogram(track, picture)
    if error:
        payload.warnings.append(f"spectrogram: not made — {error}")
    else:
        payload.spectrogram_path = picture


def prepare_upload(
    lb_number: int,
    api: TuitApi | None = None,
    source_folder: str = "",
    make_torrent: bool = True,
    make_media: bool = True,
    overrides: dict[str, str] | None = None,
    db_path=None,
) -> UploadPayload:
    """Build everything an upload needs, without sending it.

    This is the dry run. It reads the tracker but never writes to it, and
    records a 'prepared' row in ``tuit_uploads``.

    Args:
        lb_number: LB number to post.
        api: Tracker client. Without one nothing can be looked up, and the
            payload is blocked from posting.
        source_folder: Folder override; otherwise the first folder
            ``db.get_folders_for_lb`` knows about is used.
        make_torrent: Generate the ``.torrent`` (reads every file).
        make_media: Make the preview clip and spectrogram.
        overrides: Field values that replace the composed ones.
        db_path: Optional DB path override.

    Returns:
        The composed :class:`UploadPayload`.

    Raises:
        RuntimeError: The LB number is not seedable, has no local folder, or
            the torrent could not be generated.
    """
    allowed, reason = database.is_seedable_to_tracker(lb_number, db_path)
    if not allowed:
        raise RuntimeError(f"LB-{lb_number:05d} refuses to seed: {reason}")

    folder = source_folder or next(
        iter(database.get_folders_for_lb(lb_number, db_path)), ""
    )
    if not folder or not Path(folder).is_dir():
        raise RuntimeError(f"LB-{lb_number:05d} has no local folder to upload")

    fields, warnings = build_fields(lb_number, folder, db_path)
    payload = UploadPayload(
        lb_number=lb_number, fields=fields, source_folder=folder, warnings=warnings,
        info_path=find_info_file(folder),
    )
    if payload.info_path:
        fields["notes"] = _read_text(payload.info_path).strip()
    else:
        warnings.append("notes: no .txt/.nfo/.log under 256 KB in the folder")
    overrides = overrides or {}
    fields.update(overrides)

    files = payload_files(folder)
    payload.blockers, notes = scan_folder(folder)
    warnings.extend(notes)

    if api is None:
        payload.blockers["lookup"] = "not signed in — duplicates and show not checked"
    else:
        ffp = re.search(r":([0-9a-fA-F]{32})\b", fields.get("fingerprints", ""))
        md5 = re.search(r"\b([0-9a-fA-F]{32})\b", fields.get("md5", ""))
        try:
            _apply_lookup(payload, api.show_lookup(
                date=fields.get("show_date"), lb_number=fields.get("lb_number"),
                ffp_hash=ffp.group(1) if ffp else "", md5_hash=md5.group(1) if md5 else "",
                size=sum(p.stat().st_size for p in files), city=fields.get("city"),
            ))
            payload.lb_check = check_catalogue(folder, api.lb_files(lb_number))
            _judge_catalogue(payload)
        except TuitApiError as exc:
            payload.blockers["lookup"] = f"TUIT could not be asked: {exc}"
    fields.update(overrides)

    entry = (database.get_entry(lb_number, db_path) or {}).get("entry") or {}
    _judge_fields(payload, (entry.get("lb_category") or "").strip().lower())
    if fields.get("show_id"):
        # An existing show keeps its own details; only a broken one takes ours.
        keep = ("venue", "city") if (payload.show or {}).get("needs_repair") else ()
        for key in _SHOW_FIELDS:
            if key not in keep:
                fields.pop(key, None)

    if make_media:
        _make_media(payload, files)
    if make_torrent:
        result = torrent_maker.make_torrent(
            lb_number, folder, trackers=[PLACEHOLDER_ANNOUNCE],
            name=Path(folder).name, db_path=db_path,
        )
        payload.torrent_path = result["torrent_path"]
        payload.info_hash = result["infohash"]
        if Path(payload.torrent_path).stat().st_size > MAX_TORRENT_BYTES:
            payload.blockers["torrent_size"] = "the .torrent is over TUIT's 512 KB limit"
    else:
        payload.blockers["torrent"] = "no .torrent built"

    # The scrape can know an infohash the live lookup does not match on.
    existing = database.tuit_has_recording(None, payload.info_hash, db_path)
    if existing:
        payload.blockers["duplicate"] = (
            f"TUIT already has this torrent as /recordings/{existing.get('rec_id')}")

    show_id = str(fields.get("show_id") or "")
    payload.upload_id = database.add_tuit_upload(
        lb_number=lb_number,
        status="prepared",
        info_hash=payload.info_hash or None,
        torrent_path=payload.torrent_path or None,
        show_id=int(show_id) if show_id.isdigit() else None,
        source_folder=folder,
        payload_json=json.dumps(payload.as_dict(), ensure_ascii=False),
        db_path=db_path,
    )
    return payload


# ── The POST ─────────────────────────────────────────────────────────────────


def _now() -> str:
    """Return the current UTC time as an ISO-8601 string."""
    return datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")


def upload_files(payload: UploadPayload) -> list[tuple]:
    """Return the payload's files as multipart tuples, named as the app names them."""
    parts = [("torrent_file", ("upload.torrent", Path(payload.torrent_path).read_bytes(),
                               "application/x-bittorrent"))]
    for i, path in enumerate(payload.images):
        ext = tuit_media.IMAGE_EXTS[path.suffix.lower()]
        mime = "image/jpeg" if ext == "jpg" else f"image/{ext}"
        parts.append(("images[]", (f"art-{i}.{ext}", path.read_bytes(), mime)))
    if payload.sample_path:
        parts.append(("sample", ("sample.mp3", payload.sample_path.read_bytes(), "audio/mpeg")))
    if payload.spectrogram_path:
        parts.append(("spectrogram", ("spectrogram.png", payload.spectrogram_path.read_bytes(),
                                      "image/png")))
    return parts


def post_upload(
    api: TuitApi,
    payload: UploadPayload,
    allow: frozenset[str] | set[str] = frozenset(),
    db_path=None,
) -> dict:
    """POST a prepared payload to the tracker.

    The only function in this module that writes to the tracker.

    Args:
        api: Tracker client.
        payload: A payload from :func:`prepare_upload`.
        allow: Blocker codes to overrule; only :data:`WAIVABLE` ones count.
        db_path: Optional DB path override.

    Returns:
        Dict with ``ok``, ``rec_id`` (int or None), ``url``, ``error`` and
        ``notes`` (what the tracker said about the preview and spectrogram).
    """
    def outcome(ok: bool, rec_id: int | None = None, error: str = "",
                status: str = "", notes: list[str] | None = None) -> dict:
        if status and payload.upload_id is not None:
            row = {"status": status}
            if ok:
                row.update(rec_id=rec_id, uploaded_at=_now())
            else:
                row["error"] = error
            database.update_tuit_upload(payload.upload_id, row, db_path)
        url = f"{tuit_scraper.BASE_URL}/recordings/{rec_id}" if rec_id else ""
        return {"ok": ok, "rec_id": rec_id, "url": url, "error": error, "notes": notes or []}

    standing = {c: r for c, r in payload.blockers.items() if c not in (set(allow) & WAIVABLE)}
    if standing:
        return outcome(False, error="; ".join(f"{c}: {r}" for c, r in standing.items()))
    if not payload.torrent_path or not Path(payload.torrent_path).is_file():
        return outcome(False, error="no .torrent to upload")

    try:
        status, body = api.upload(payload.fields, upload_files(payload))
    except (TuitApiError, OSError) as exc:
        return outcome(False, status="failed", error=(
            f"{exc} — the upload may still have gone through; run it again and TUIT "
            "will say if it already has it"))

    notes = [f"{key} not stored: {body[key]}" for key in ("sample", "spectrogram")
             if body.get(key) and body[key] != "stored"]
    if status == 201 and body.get("recording_id"):
        rec_id = int(body["recording_id"])
        logger.info("TUIT: LB-%05d uploaded as /recordings/%d", payload.lb_number, rec_id)
        return outcome(True, rec_id, status="uploaded", notes=notes)
    if status == 409 and body.get("uploaded_by_you") and body.get("duplicate_of"):
        # An earlier attempt whose reply was lost: carry on and seed it.
        return outcome(True, int(body["duplicate_of"]), status="uploaded",
                       notes=["an earlier attempt had already gone through"])
    error = body.get("error") or body.get("errors") or f"HTTP {status}"
    return outcome(False, status="rejected",
                   error=error if isinstance(error, str) else json.dumps(error))


def seed_uploaded(
    api: TuitApi,
    payload: UploadPayload,
    rec_id: int,
    opts: tracker_seed.SeedOptions | None = None,
    db_path=None,
) -> dict:
    """Fetch the tracker's own ``.torrent`` for an upload and seed that.

    Args:
        api: Tracker client.
        payload: The uploaded payload.
        rec_id: Recording id the tracker gave it.
        opts: Seeding options; a TUIT default is used when omitted.
        db_path: Optional DB path override.

    Returns:
        The :func:`backend.tracker_seed.seed_torrent` result.
    """
    opts = opts or tracker_seed.SeedOptions(tracker="tuit", overlay=True)
    try:
        TORRENT_DIR.mkdir(parents=True, exist_ok=True)
        path = TORRENT_DIR / f"LB-{payload.lb_number:05d} (TUIT {rec_id}).torrent"
        path.write_bytes(api.torrent(rec_id))
        seeded = tracker_seed.seed_torrent(payload.lb_number, str(path), opts)
    except (TuitApiError, OSError) as exc:
        seeded = {"ok": False, "folder": "", "reason": "", "error": str(exc)}
    if payload.upload_id is not None:
        database.update_tuit_upload(
            payload.upload_id,
            {"status": "seeded", "seeded_at": _now()} if seeded.get("ok")
            else {"error": seeded.get("error") or seeded.get("reason") or ""},
            db_path,
        )
    return seeded
