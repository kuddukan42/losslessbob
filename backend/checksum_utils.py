import hashlib
import logging
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from collections.abc import Iterable
from pathlib import Path

from backend.paths import safe_join, to_long_path
from backend.tmp_utils import audio_tmp_dir

logger = logging.getLogger(__name__)


def _no_window_kwargs() -> dict:
    """Return subprocess kwargs that suppress console windows on Windows."""
    if sys.platform == "win32":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = subprocess.SW_HIDE
        return {"startupinfo": si, "creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def _find_shntool() -> list[str] | None:
    """Return the command prefix to invoke shntool, or None if unavailable."""
    if sys.platform == "win32":
        # 1. Bundled shntool in PyInstaller frozen build (_MEIPASS/tools/shntool.exe)
        if getattr(sys, "frozen", False):
            bundled = Path(sys._MEIPASS) / "tools" / "shntool.exe"  # type: ignore[attr-defined]
            if bundled.exists():
                return [str(bundled)]
        # 2. tools/shntool.exe alongside the source tree (dev and non-frozen installs)
        _local = Path(__file__).resolve().parent.parent / "tools" / "shntool.exe"
        if _local.exists():
            return [str(_local)]
        # 3. WSL shntool
        if shutil.which("wsl"):
            try:
                r = subprocess.run(
                    ["wsl", "which", "shntool"],
                    capture_output=True, text=True, timeout=10,
                    **_no_window_kwargs(),
                )
                if r.returncode == 0 and r.stdout.strip():
                    return ["wsl", "shntool"]
            except Exception:
                pass
        return None
    if shutil.which("shntool"):
        return ["shntool"]
    return None


_shntool_cmd_checked = False
_shntool_cmd_result: list[str] | None = None


def _get_shntool_cmd() -> list[str] | None:
    global _shntool_cmd_checked, _shntool_cmd_result
    if not _shntool_cmd_checked:
        _shntool_cmd_result = _find_shntool()
        _shntool_cmd_checked = True
    return _shntool_cmd_result


def check_shntool_version() -> str:
    """Return shntool version string, or empty string if unavailable."""
    cmd = _get_shntool_cmd()
    if not cmd:
        return ""
    try:
        r = subprocess.run(
            cmd + ["-v"],
            capture_output=True, text=True, timeout=8,
            **_no_window_kwargs(),
        )
        output = (r.stdout or r.stderr).strip()
        return output.splitlines()[0] if output else ""
    except Exception:
        return ""


class ShntoolNotFoundError(Exception):
    pass


AUDIO_EXTS = {'.flac', '.shn', '.wav', '.ape', '.m4a', '.wv', '.aif', '.aiff'}

# Name of the rename-audit log written by rename.write_rename_log().
RENAME_LOG_NAME = 'rename_log.txt'

# Destination subfolder used by /api/lbdir/move_extras.
EXTRAS_DIRNAME = 'extras'

# Standard subfolders of an LB folder for notes and evidence. Their files are never
# tracks of the LB, whatever their names or MD5s.
# LB Problems: something is wrong in LB's own records, and our files are fine.
PROBLEMS_DIRNAME = 'LB Problems'
# Local Problems: our copy is at fault (absent, damaged or not LB's files).
LOCAL_PROBLEMS_DIRNAME = 'Local Problems'
PROBLEM_DIRNAMES = (PROBLEMS_DIRNAME, LOCAL_PROBLEMS_DIRNAME)


def is_problem_evidence(rel_path: str) -> bool:
    """Whether a file belongs to ``LB Problems/`` or ``Local Problems/``.

    Args:
        rel_path: Path relative to the LB folder, with ``/`` separators.

    Returns:
        True for everything under such a folder at any depth: one LB's folder can
        sit inside another's.
    """
    return any(part in PROBLEM_DIRNAMES for part in rel_path.split('/')[:-1])


def _pair_shntool_names(shn_names: Iterable[str], listed: Iterable[str]) -> dict[str, str | None]:
    """Pair the shntool sections' file names with the MD5/FFP sections' names.

    shntool writes spaces and symbols as underscores, and its disc folder can be
    absent or wrong. The folder and name are compared first; the bare name decides
    only when a single listed file has it (BUG-407).

    Args:
        shn_names: Names from the shntool sections.
        listed: Names from the MD5 and FFP sections.

    Returns:
        Each shntool name with its listed name, with itself when no listed file has
        that name, or with None when it cannot be told which listed file it is for.
    """
    def loose(name: str) -> str:
        return re.sub(r'[^a-z0-9/]', '_', name.lower().replace('\\', '/'))

    by_path: dict[str, set[str]] = {}
    by_name: dict[str, set[str]] = {}
    for name in listed:
        key = loose(name)
        by_path.setdefault(key, set()).add(name)
        by_name.setdefault(key.rsplit('/', 1)[-1], set()).add(name)

    pairs: dict[str, str | None] = {}
    unpaired = []
    for name in shn_names:
        same_path = by_path.get(loose(name), set())
        if name in same_path:
            pairs[name] = name
        elif len(same_path) == 1:
            pairs[name] = next(iter(same_path))
        else:
            unpaired.append(name)
    taken = set(pairs.values())
    for name in unpaired:
        same_name = by_name.get(loose(name).rsplit('/', 1)[-1], set())
        if not same_name:
            pairs[name] = name
        else:
            free = same_name - taken
            pairs[name] = next(iter(free)) if len(same_name) == 1 and free else None
    return pairs


def _is_reconciled_extra(rel_path: str) -> bool:
    """Whether an unclaimed disk file is an expected post-reconcile artifact.

    Once extras have been moved to ``extras/`` and a rename has logged to
    ``rename_log.txt``, those entries are no longer "stray" files and shouldn't
    keep the lbdir status stuck on extra_files. The same goes for the problem folders.
    """
    return (rel_path == RENAME_LOG_NAME or rel_path.startswith(EXTRAS_DIRNAME + '/')
            or is_problem_evidence(rel_path))


# lbdir manifests self-reference their own name in their file listing. Since the
# manifest's own MD5/shntool line is written before the hash of the finished file
# can exist, the on-disk copy's checksum never matches the recorded one — the file
# is effectively unreconcilable. Treat a missing self-referenced manifest as a pass.
_LBDIR_MANIFEST_RE = re.compile(r'lbdir.*\.txt$', re.IGNORECASE)


def _is_lbdir_manifest_name(fname: str) -> bool:
    """Whether ``fname`` is a self-referencing ``lbdir-*.txt`` manifest entry."""
    basename = re.split(r'[/\\]', fname)[-1]
    return bool(_LBDIR_MANIFEST_RE.match(basename))


# DigiFlawFinder report pages are regenerated server-side on every download (the
# content varies even under an unchanged Last-Modified header), so no obtainable
# copy can ever match the MD5 recorded in an lbdir — BUG-252.
_REGEN_REPORT_RE = re.compile(r'digiflawfinder.*\.html?$', re.IGNORECASE)


def _is_regenerated_report_name(fname: str) -> bool:
    """Whether ``fname`` is a server-regenerated report (DigiFlawFinder html)."""
    basename = re.split(r'[/\\]', fname)[-1]
    return bool(_REGEN_REPORT_RE.match(basename))


def _is_unreconcilable_entry(fname: str) -> bool:
    """Whether an lbdir entry can never pass MD5 verification from any source.

    Covers self-referencing manifests (circular by construction) and
    server-regenerated reports (content not stable). These are excluded from
    missing counts, integrity status, and reconcile/site-recovery proposals
    (BUG-252).
    """
    return _is_lbdir_manifest_name(fname) or _is_regenerated_report_name(fname)

# Typographic apostrophes that differ between checksum files (e.g. EAC) and disk filenames.
_APOSTROPHE_TRANS = str.maketrans({
    '\u2018': "'",  # LEFT SINGLE QUOTATION MARK
    '\u2019': "'",  # RIGHT SINGLE QUOTATION MARK
    '\u201b': "'",  # SINGLE HIGH-REVERSED-9 QUOTATION MARK
    '\u02bc': "'",  # MODIFIER LETTER APOSTROPHE
    '\u02b9': "'",  # MODIFIER LETTER PRIME
})


def _read_checksum_text(filepath) -> str:
    """Read a checksum file, auto-detecting UTF-8 vs Windows-1252 encoding.

    EAC and similar tools write cp1252 files where 0x92 = RIGHT SINGLE QUOTATION MARK.
    Decoding as UTF-8 with errors='replace' silently converts 0x92 to U+FFFD, which
    then fails filename matching. Instead: try strict UTF-8; on failure use cp1252.
    """
    raw = Path(filepath).read_bytes()
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        return raw.decode('cp1252', errors='replace')


def _norm_fname(s: str) -> str:
    """Normalise typographic apostrophes → straight apostrophe for filename matching."""
    return s.translate(_APOSTROPHE_TRANS)


_MD5_RE = re.compile(r'^([0-9a-fA-F]{32})\s+\*?(.+)$')
_FFP_RE = re.compile(r'^(.+\.(?:flac|ape|wav))[:=]([0-9a-fA-F]{32,40})$', re.IGNORECASE)
_SHNTOOL_LINE_RE = re.compile(
    r'^([0-9a-fA-F]{32,40})\s+\[shntool\]\s+(.+\.wav)\s*$', re.IGNORECASE
)
# Groups: length, expanded_size, cdr, wave_problems_1, wave_problems_2, fmt, ratio, filename
_SHNTOOL_LEN_RE = re.compile(
    r'^\s*([\d:]+\.[\d]+)\s+([\d]+)\s+B\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+([\d.]+)\s+(.+?)\s*$'
)


def parse_lbdir_file(path):
    """
    Parse a lbdir*.txt file into sections.
    Returns dict: {mode, md5, ffp, shntool, shntool_len}.
      md5/ffp/shntool: list of (filename, hash)
      shntool_len: list of {filename, length, expanded_size, cdr, wave_problems, fmt, ratio}
    shntool entries map .wav -> .shn filename.
    """
    path = Path(path)
    try:
        text = _read_checksum_text(path)
    except OSError as e:
        return {
            'error': str(e), 'mode': 'flac',
            'md5': [], 'ffp': [], 'shntool': [], 'shntool_len': [],
        }

    result = {'mode': 'flac', 'md5': [], 'ffp': [], 'shntool': [], 'shntool_len': []}
    current_section = None
    has_shn = False
    has_flac = False
    # Subdirectory context from shntool section headers, e.g.
    # "=== shntool md5/hash for: archive\Disc1" → current_shn_dir = 'Disc1'
    # Shntool entries omit the subdirectory prefix, so we restore it here.
    current_shn_dir = ''

    def _shn_dir_from_header(header_stripped: str) -> str:
        """Extract subdir from '=== shntool * for: archive[\\subdir]'."""
        colon_pos = header_stripped.find(':')
        if colon_pos < 0:
            return ''
        after = header_stripped[colon_pos + 1:].strip().replace('\\', '/')
        slash_pos = after.find('/')
        return after[slash_pos + 1:] if slash_pos >= 0 else ''

    for line in text.splitlines():
        stripped = line.strip()
        sl = stripped.lower()

        # Separator lines are all '=' characters — skip without changing section
        if re.match(r'^=+$', stripped):
            continue

        if sl.startswith('=== md5 for:'):
            current_section = 'md5'
            continue
        elif sl.startswith('=== ffp for:'):
            current_section = 'ffp'
            continue
        elif sl.startswith('=== shntool md5/hash for:'):
            current_section = 'shntool'
            # Shntool entries list filenames without the subdirectory prefix;
            # the header tells us which subdirectory they belong to.
            current_shn_dir = _shn_dir_from_header(stripped)
            continue
        elif sl.startswith('=== shntool len for:'):
            current_section = 'shntool_len'
            current_shn_dir = _shn_dir_from_header(stripped)
            continue
        elif sl.startswith('==='):
            current_section = None
            continue

        if not stripped or stripped.startswith('#'):
            continue

        if current_section == 'md5':
            m = _MD5_RE.match(stripped)
            if m:
                fname = _norm_fname(m.group(2).strip().replace('\\', '/'))
                ext = Path(fname).suffix.lower()
                if ext == '.shn':
                    has_shn = True
                elif ext == '.flac':
                    has_flac = True
                result['md5'].append((fname, m.group(1).lower()))

        elif current_section == 'ffp':
            m = _FFP_RE.match(stripped)
            if m:
                fname = _norm_fname(m.group(1).replace('\\', '/'))
                if Path(fname).suffix.lower() == '.flac':
                    has_flac = True
                result['ffp'].append((fname, m.group(2).lower()))

        elif current_section == 'shntool':
            m = _SHNTOOL_LINE_RE.match(stripped)
            if m:
                wav_fname = _norm_fname(m.group(2).strip().replace('\\', '/'))
                if current_shn_dir:
                    wav_fname = current_shn_dir + '/' + wav_fname
                # Only convert .wav -> .shn when the md5 section already confirmed SHN files
                # on disk. WAV-format recordings (e.g. lbdir *.wavf.txt) store .wav files and
                # shntool hashes them directly — no conversion needed in that case.
                if has_shn:
                    fname = re.sub(r'\.wav$', '.shn', wav_fname, flags=re.IGNORECASE)
                else:
                    fname = wav_fname
                result['shntool'].append((fname, m.group(1).lower()))

        elif current_section == 'shntool_len':
            m = _SHNTOOL_LEN_RE.match(line)
            if m:
                raw_fname = _norm_fname(m.group(8).strip().replace('\\', '/'))
                # Skip the totals summary line
                if raw_fname.startswith('('):
                    continue
                if current_shn_dir:
                    raw_fname = current_shn_dir + '/' + raw_fname
                # Map .wav -> .shn only for SHN recordings (same logic as shntool section)
                fname = re.sub(r'\.wav$', '.shn', raw_fname, flags=re.IGNORECASE) if has_shn else raw_fname
                result['shntool_len'].append({
                    'filename': fname,
                    'length': m.group(1),
                    'expanded_size': m.group(2),
                    'cdr': m.group(3),
                    'wave_problems': f"{m.group(4)} {m.group(5)}",
                    'fmt': m.group(6),
                    'ratio': m.group(7),
                })

    # Flat-format fallback: if no section headers were found, treat every line as a
    # plain MD5/FFP entry (handles *.flacf.md5.txt, *.wavf.md5.txt, etc.)
    if not result['md5'] and not result['ffp'] and not result['shntool']:
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith('#') or stripped.startswith(';'):
                continue
            if re.match(r'^=+$', stripped) or stripped.lower().startswith('==='):
                continue
            m = _FFP_RE.match(stripped)
            if m:
                fname = m.group(1).replace('\\', '/')
                if Path(fname).suffix.lower() == '.flac':
                    has_flac = True
                result['ffp'].append((fname, m.group(2).lower()))
                continue
            m = _MD5_RE.match(stripped)
            if m:
                fname = m.group(2).strip().replace('\\', '/')
                ext = Path(fname).suffix.lower()
                if ext == '.shn':
                    has_shn = True
                elif ext == '.flac':
                    has_flac = True
                result['md5'].append((fname, m.group(1).lower()))

    if has_shn and has_flac:
        result['mode'] = 'mixed'
    elif has_shn:
        result['mode'] = 'shn'
    return result


def compute_ffp(filepath):
    """
    Read FLAC STREAM_INFO MD5-of-audio (bytes 18-33 of block).
    Scans metadata blocks to find STREAM_INFO regardless of position.
    Returns 32-char hex string or None if not valid FLAC.
    """
    try:
        with open(to_long_path(Path(filepath)), 'rb') as f:
            if f.read(4) != b'fLaC':
                return None
            while True:
                hdr = f.read(4)
                if len(hdr) < 4:
                    return None
                block_type = hdr[0] & 0x7F
                is_last = hdr[0] & 0x80
                block_len = struct.unpack('>I', b'\x00' + hdr[1:4])[0]
                if block_type == 0:  # STREAM_INFO
                    data = f.read(block_len)
                    return data[18:34].hex() if len(data) >= 34 else None
                f.seek(block_len, 1)
                if is_last:
                    return None
    except OSError:
        return None


def md5_file(path):
    """MD5 of full file bytes. Raises OSError on read failure."""
    h = hashlib.md5()
    with open(to_long_path(Path(path)), "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_md5(filepath):
    """MD5 of full file bytes. Returns 32-char hex or None on IOError."""
    try:
        return md5_file(filepath)
    except OSError:
        return None


def _cached_file_hashes(
    folder_path: str,
    fpath: str,
    rel_path: str,
    cache_map: "dict[str, dict]",
    need_md5: bool,
    need_ffp: bool,
) -> "tuple[str | None, str | None]":
    """Return (md5, ffp) for one file, consulting the pipeline hash cache (P1).

    A cached hash is trusted only when its row's stored ``(size, mtime)`` match a
    fresh ``os.stat`` of the file and the column is non-NULL (design rule R1 —
    validate at consumption). On any needed-hash MISS the file is read once and
    md5 + sha256 are computed together in that single pass (the design's "single
    hash pass": sha256 rides along free and later feeds filing's tree digest via
    ``derive_tree_digest``); ffp is read header-only via ``compute_ffp`` for FLAC.
    Everything computed is written back through ``upsert_file_hash`` (its merge
    keeps columns passed as None when the stats are unchanged).

    ANY failure in the cache layer — an uninitialised write queue in standalone
    tools that never called ``init_db``, stat errors, DB errors — degrades
    silently to plain ``compute_md5`` / ``compute_ffp`` with no caching. A
    verification verdict must never fail or change because the cache is
    unavailable. shntool hashes are never cached and are handled by callers.

    Args:
        folder_path: Absolute folder path — the cache scope key.
        fpath: Filesystem path of the file to hash.
        rel_path: Posix path of the file relative to ``folder_path`` (row key).
        cache_map: Preloaded ``database.get_folder_hashes(folder_path)`` result.
        need_md5: Whether the caller needs the md5 hash.
        need_ffp: Whether the caller needs the ffp fingerprint (FLAC only).

    Returns:
        ``(md5_hex or None, ffp_hex or None)`` — None for any hash not requested.
    """
    if not need_md5 and not need_ffp:
        return None, None
    try:
        from backend import db as database  # lazy: keep this module standalone-importable

        st = os.stat(to_long_path(Path(fpath)))
        row = cache_map.get(rel_path)
        valid = (row is not None and row.get("size") == st.st_size
                 and row.get("mtime") == st.st_mtime)
        md5_val = (row["md5"] if (valid and row.get("md5")) else None) if need_md5 else None
        ffp_val = (row["ffp"] if (valid and row.get("ffp")) else None) if need_ffp else None

        computed_md5 = computed_sha = computed_ffp = None
        if need_md5 and md5_val is None:
            md5_h = hashlib.md5()
            sha_h = hashlib.sha256()
            with open(to_long_path(Path(fpath)), 'rb') as f:
                for chunk in iter(lambda: f.read(65536), b''):
                    md5_h.update(chunk)
                    sha_h.update(chunk)
            computed_md5 = md5_h.hexdigest()
            computed_sha = sha_h.hexdigest()
            md5_val = computed_md5
        if need_ffp and ffp_val is None:
            computed_ffp = compute_ffp(str(fpath))
            ffp_val = computed_ffp

        if computed_md5 is not None or computed_sha is not None or computed_ffp is not None:
            database.upsert_file_hash(
                folder_path, rel_path, st.st_size, st.st_mtime,
                md5=computed_md5, ffp=computed_ffp, sha256=computed_sha,
            )
        return md5_val, ffp_val
    except Exception:
        # Cache layer unavailable → plain compute, no caching; never fail verify.
        md5_out = compute_md5(str(fpath)) if need_md5 else None
        ffp_out = compute_ffp(str(fpath)) if need_ffp else None
        return md5_out, ffp_out


def _compute_shntool_via_ffmpeg(invoke_path: str, cmd: list[str]) -> str | None:
    """
    Decode audio to a temp WAV via ffmpeg, then run shntool hash on the WAV.
    Used as fallback when the shorten decoder is not installed.
    Returns 32-char hex string or None on failure.
    """
    if not shutil.which('ffmpeg'):
        return None
    tmp_fd, tmp_path = tempfile.mkstemp(suffix='.wav', dir=audio_tmp_dir())
    try:
        os.close(tmp_fd)
        dec = subprocess.run(
            ['ffmpeg', '-y', '-i', invoke_path, '-f', 'wav', tmp_path],
            capture_output=True, text=True, timeout=600,
            **_no_window_kwargs(),
        )
        if dec.returncode != 0:
            return None
        result = subprocess.run(
            cmd + ['hash', tmp_path],
            capture_output=True, text=True, timeout=120,
            **_no_window_kwargs(),
        )
        for line in result.stdout.splitlines():
            if '[shntool]' in line:
                parts = line.split()
                if parts:
                    return parts[0].lower()
        return None
    except (subprocess.TimeoutExpired, Exception):
        return None
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def compute_shntool(filepath):
    """
    Compute the shntool audio-data MD5 for filepath.

    First attempts shntool hash directly (requires shorten for .shn files).
    If that produces no output and the file is .shn, falls back to decoding
    via ffmpeg then hashing the resulting WAV — handles systems where shorten
    is not installed.

    On Windows, auto-detects shntool via WSL if native binary is unavailable.
    Raises ShntoolNotFoundError if no shntool found by any method.
    Returns None if all methods fail or output is not parseable.
    """
    cmd = _get_shntool_cmd()
    if cmd is None:
        raise ShntoolNotFoundError(
            "shntool not found. "
            "On Windows: install WSL (wsl --install) then run: "
            "wsl sudo apt install shntool"
        )
    invoke_path = str(filepath)
    if sys.platform == "win32" and cmd[0] == "wsl":
        p = Path(filepath).resolve()
        drive = p.drive.rstrip(":").lower()
        rest = str(p)[len(p.drive):].replace("\\", "/")
        invoke_path = f"/mnt/{drive}{rest}"
    try:
        result = subprocess.run(
            cmd + ['hash', invoke_path],
            capture_output=True, text=True, timeout=120,
            **_no_window_kwargs(),
        )
        for line in result.stdout.splitlines():
            if '[shntool]' in line:
                parts = line.split()
                if parts:
                    return parts[0].lower()
    except subprocess.TimeoutExpired:
        return None
    except Exception:
        return None

    # shorten not installed — fall back to ffmpeg decode → shntool hash
    if Path(filepath).suffix.lower() == '.shn':
        return _compute_shntool_via_ffmpeg(invoke_path, cmd)
    return None


def detect_folder_mode(folder_path):
    """Return 'flac', 'shn', or 'mixed' based on audio files present in folder."""
    folder = Path(folder_path)
    def has(pattern: str) -> bool:
        return any(not is_problem_evidence(f.relative_to(folder).as_posix())
                   for f in folder.rglob(pattern))

    has_flac = has('*.flac')
    has_shn = has('*.shn')
    if has_flac and has_shn:
        return 'mixed'
    return 'shn' if has_shn else 'flac'


def _mychecksums_path(folder, basename, ext):
    """
    Return <folder>/<basename>_mychecksums.<ext>, incrementing suffix
    (_mychecksums_2, _mychecksums_3, ...) until a non-existing path is found.
    """
    folder = Path(folder)
    candidate = folder / f'{basename}_mychecksums.{ext}'
    if not candidate.exists():
        return str(candidate)
    n = 2
    while True:
        candidate = folder / f'{basename}_mychecksums_{n}.{ext}'
        if not candidate.exists():
            return str(candidate)
        n += 1


CHECKSUM_EXTS = ('.ffp', '.md5', '.st5')

# Names written by generate_checksums() via _mychecksums_path().
_GENERATED_CHECKSUM_RE = re.compile(r'_mychecksums(?:_\d+)?\.(?:ffp|md5|st5)$', re.IGNORECASE)


def _is_generated_checksum_name(fname: str) -> bool:
    """Whether ``fname`` is a checksum file this app generated (``*_mychecksums*``)."""
    return bool(_GENERATED_CHECKSUM_RE.search(fname))


def _sidecar_entries(path: Path, text: str, folder: Path) -> list[tuple[str, str, str]]:
    """Parse one sidecar's text into entries keyed by folder-relative filename.

    Bare filenames in a sidecar that lives in a subfolder (``disc1/``) are
    qualified with that subfolder, so they match the on-disk relative paths.

    Args:
        path: The checksum file the text came from.
        text: Its (possibly filtered) contents.
        folder: The show folder.

    Returns:
        List of ``(relative_posix_filename, hash_type, hash_value)``.
    """
    parent = path.parent.relative_to(folder).as_posix()
    prefix = '' if parent == '.' else parent + '/'
    out = []
    for fname, htype, hval in _parse_checksum_text(text):
        fname = fname.replace('\\', '/')
        if prefix and '/' not in fname:
            fname = prefix + fname
        out.append((fname, htype, hval))
    return out


def read_folder_checksums(folder_path: str | Path) -> list[tuple[Path, str]]:
    """Read a folder's checksum sidecars, dropping superseded generated lines.

    ``*_mychecksums*`` files record what was on disk when the app wrote them, so
    they go stale once a track is replaced. A line in one is therefore dropped
    when any other sidecar covers the same track with the same hash type; lines
    nothing else covers are kept, so a folder without original checksums still
    works. Sidecars under ``extras/`` are skipped (BUG-257, BUG-260).

    Args:
        folder_path: The show folder, scanned recursively.

    Returns:
        ``(path, text)`` per sidecar, sorted by path. Text of files the app did
        not generate is returned whole, with line endings normalised to LF.
    """
    folder = Path(folder_path)
    sources: list[tuple[Path, str]] = []
    covered: set[tuple[str, str]] = set()
    for f in sorted(folder.rglob('*')):
        if not f.is_file() or f.suffix.lower() not in CHECKSUM_EXTS:
            continue
        if _is_reconciled_extra(f.relative_to(folder).as_posix()):
            continue
        try:
            # Old Mac sidecars end lines with a lone CR, which parse_checksum_text()
            # does not split on.
            text = _read_checksum_text(f).replace('\r\n', '\n').replace('\r', '\n')
        except OSError:
            continue
        sources.append((f, text))
        if not _is_generated_checksum_name(f.name):
            covered.update((n, t) for n, t, _ in _sidecar_entries(f, text, folder))

    out: list[tuple[Path, str]] = []
    for f, text in sources:
        if _is_generated_checksum_name(f.name):
            text = '\n'.join(
                line for line in text.splitlines()
                if not any((n, t) in covered for n, t, _ in _sidecar_entries(f, line, folder))
            )
        out.append((f, text))
    return out


def _parse_checksum_file(filepath):
    """
    Parse a standalone .ffp, .md5, or .st5 checksum file.
    Returns list of (filename, hash_type, hash_value); empty if unreadable.
    """
    try:
        return _parse_checksum_text(_read_checksum_text(filepath))
    except OSError:
        return []


def _parse_checksum_text(text: str) -> list[tuple[str, str, str]]:
    """
    Parse the text of a .ffp, .md5, or .st5 checksum file.
    Returns list of (filename, hash_type, hash_value).
    hash_type is 'ffp', 'md5', or 'shntool'; shntool entries map .wav -> .shn filename.
    """
    entries = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith('#') or stripped.startswith(';'):
            continue

        m = _SHNTOOL_LINE_RE.match(stripped)
        if m:
            wav_fname = _norm_fname(m.group(2).strip())
            shn_fname = re.sub(r'\.wav$', '.shn', wav_fname, flags=re.IGNORECASE)
            entries.append((shn_fname, 'shntool', m.group(1).lower()))
            continue

        m = _FFP_RE.match(stripped)
        if m:
            entries.append((_norm_fname(m.group(1)), 'ffp', m.group(2).lower()))
            continue

        m = _MD5_RE.match(stripped)
        if m:
            fname = _norm_fname(m.group(2).strip())
            # Shntool run on non-.wav files produces "hash  [shntool]  file.flac";
            # _SHNTOOL_LINE_RE only matches .wav so this falls through here.
            # Strip the prefix and reclassify so the filename matches disk files.
            shn_pfx = re.match(r'^\[shntool\]\s+', fname, re.IGNORECASE)
            if shn_pfx:
                entries.append((fname[shn_pfx.end():], 'shntool', m.group(1).lower()))
            else:
                entries.append((fname, 'md5', m.group(1).lower()))

    return entries


def _cmp(exp, actual, on_disk):
    if exp is None:
        return 'na'
    if not on_disk:
        return 'missing'
    if actual is None:
        return 'fail'
    return 'pass' if exp.lower() == actual.lower() else 'fail'


def _file_verdict(checks):
    if 'fail' in checks or 'missing' in checks:
        return 'fail'
    if checks and all(s == 'pass' for s in checks):
        return 'pass'
    return 'missing'


def verify_folder(folder_path):
    """
    Verify audio files in a folder against their standalone checksum files (.ffp, .md5, .st5).
    Returns result dict matching the /api/verify response schema.
    """
    folder = Path(folder_path)
    if not folder.exists() or not folder.is_dir():
        return {'folder': str(folder_path), 'error': 'Folder not found'}

    mode = detect_folder_mode(folder_path)
    shntool_ok = _get_shntool_cmd() is not None

    # Build relative-posix-path→Path map recursively so files in subfolders are found.
    # Keys are posix-style relative paths ("subdir/file.flac") to match checksum entries
    # that store Windows backslash paths (normalised below when parsing checksums).
    # The extras/ subtree (move_extras' set-aside dir) is a superseded/alternate
    # fileset and stays out of the verify universe entirely — its sidecars would
    # otherwise report the other fileset's entries as missing (BUG-257 shape) and
    # its audio would show up as endless 'extra' rows.
    disk_audio_map: dict[str, Path] = {}
    for f in folder.rglob('*'):
        if (f.is_file() and f.suffix.lower() in AUDIO_EXTS
                and not _is_reconciled_extra(f.relative_to(folder).as_posix())):
            disk_audio_map[_norm_fname(f.relative_to(folder).as_posix())] = f
    disk_audio = set(disk_audio_map.keys())

    expected = {}  # filename -> {hash_type: hash_value}
    has_ffp = has_md5 = has_shntool_entries = False

    # read_folder_checksums() keeps a stale *_mychecksums* line from competing
    # with the original sidecar's value for the same track.
    for cf, text in read_folder_checksums(folder):
        ext = cf.suffix.lower()
        for fname, htype, hval in _sidecar_entries(cf, text, folder):
            if fname not in expected:
                expected[fname] = {}
            if ext == '.st5':
                expected[fname]['st5'] = hval
                # ST5 files contain shntool-format MD5s; use them for
                # verification when no shntool hash was already supplied
                # by a .md5 file.
                if not expected[fname].get('shntool'):
                    expected[fname]['shntool'] = hval
                has_shntool_entries = True
            else:
                expected[fname][htype] = hval
                if htype == 'ffp':
                    has_ffp = True
                elif htype == 'md5':
                    has_md5 = True
                elif htype == 'shntool':
                    has_shntool_entries = True

    audio_in_chk = {f for f in expected if Path(f).suffix.lower() in AUDIO_EXTS}
    extra_names = disk_audio - audio_in_chk

    missing_types = []
    if mode in ('flac', 'mixed'):
        if not has_ffp:
            missing_types.append('ffp')
        if not has_md5:
            missing_types.append('md5')
    if mode in ('shn', 'mixed'):
        if not has_md5 and 'md5' not in missing_types:
            missing_types.append('md5')
        if not shntool_ok and has_shntool_entries:
            missing_types.append('shntool')

    files = []
    n_pass = n_mismatch = n_missing = 0

    # Preload the P1 hash cache for this folder once (rule R1 validation happens
    # per-file inside _cached_file_hashes). Any failure degrades to no cache.
    try:
        from backend import db as database
        cache_map = database.get_folder_hashes(folder_path)
    except Exception:
        cache_map = {}

    for fname in sorted(audio_in_chk):
        fpath = disk_audio_map.get(fname, folder / fname)
        on_disk = fpath.exists()
        ext = Path(fname).suffix.lower()
        is_flac = ext == '.flac'
        is_shn = ext == '.shn'
        exp = expected.get(fname, {})

        md5_exp = exp.get('md5')
        ffp_exp = exp.get('ffp')
        shn_exp = exp.get('shntool')
        st5_exp = exp.get('st5')

        need_md5 = on_disk and md5_exp is not None
        need_ffp = on_disk and is_flac and ffp_exp is not None
        if need_md5 or need_ffp:
            # Cache key is the RAW posix rel-path of the on-disk file (the form
            # used by derive_tree_digest/upsert), not the apostrophe-normalised
            # fname used for checksum matching.
            rel_key = fpath.relative_to(folder).as_posix()
            md5_actual, ffp_actual = _cached_file_hashes(
                folder_path, str(fpath), rel_key, cache_map, need_md5, need_ffp)
        else:
            md5_actual = ffp_actual = None
        shn_actual = None
        if on_disk and is_shn and shn_exp is not None and shntool_ok:
            try:
                shn_actual = compute_shntool(str(fpath))
            except ShntoolNotFoundError:
                pass

        md5_st = _cmp(md5_exp, md5_actual, on_disk)
        ffp_st = _cmp(ffp_exp, ffp_actual, on_disk)
        shn_st = _cmp(shn_exp, shn_actual, on_disk)

        if not on_disk:
            overall = 'missing'
            n_missing += 1
        else:
            checks = []
            if is_flac:
                if ffp_exp is not None:
                    checks.append(ffp_st)
                if md5_exp is not None:
                    checks.append(md5_st)
            elif is_shn:
                if md5_exp is not None:
                    checks.append(md5_st)
                if shn_exp is not None and shntool_ok:
                    checks.append(shn_st)
            else:
                if md5_exp is not None:
                    checks.append(md5_st)

            overall = _file_verdict(checks)
            if overall == 'pass':
                n_pass += 1
            elif overall == 'fail':
                n_mismatch += 1
            else:
                n_missing += 1

        files.append({
            'filename': fname,
            'md5_expected': md5_exp, 'md5_actual': md5_actual, 'md5_status': md5_st,
            'ffp_expected': ffp_exp, 'ffp_actual': ffp_actual, 'ffp_status': ffp_st,
            'shntool_expected': shn_exp, 'shntool_actual': shn_actual, 'shntool_status': shn_st,
            'st5_expected': st5_exp, 'st5_status': 'na',
            'on_disk': on_disk, 'overall': overall,
        })

    for fname in sorted(extra_names):
        files.append({
            'filename': fname,
            'md5_expected': None, 'md5_actual': None, 'md5_status': 'na',
            'ffp_expected': None, 'ffp_actual': None, 'ffp_status': 'na',
            'shntool_expected': None, 'shntool_actual': None, 'shntool_status': 'na',
            'st5_expected': None, 'st5_status': 'na',
            'on_disk': True, 'overall': 'extra',
        })

    if not shntool_ok and mode == 'shn' and has_shntool_entries:
        status = 'shntool_missing'
    elif n_mismatch > 0:
        status = 'fail'
    elif n_missing > 0:
        status = 'incomplete'
    elif not has_ffp and not has_md5 and not has_shntool_entries and disk_audio:
        # Audio files present but no checksum files of any kind found
        status = 'no_checksums'
    else:
        status = 'pass'

    return {
        'folder': str(folder_path),
        'mode': mode,
        'status': status,
        'total': len(audio_in_chk),
        'pass': n_pass,
        'mismatch': n_mismatch,
        'missing': n_missing,
        'extra': len(extra_names),
        'missing_types': missing_types,
        'files': files,
    }


def _find_moved_audio(
    fname: str, candidates: list[tuple[str, Path]], md5_exp: str | None, ffp_exp: str | None,
    folder: Path, cache_map: dict,
) -> Path | None:
    """Return the file on disk that a listed audio path most likely means.

    Args:
        fname: Path as the lbdir lists it; not on disk under that name.
        candidates: (lower-case relative path, path) of same-named files no entry claims.
        md5_exp: Listed MD5, if any.
        ffp_exp: Listed FLAC fingerprint, if any.
        folder: Folder being checked.
        cache_map: Its preloaded hash cache.

    Returns:
        The one candidate whose path fits (one path ends in the other, as with a bare
        name or an extra top folder), else one whose hash matches, else None. Without a
        listed hash a lone candidate is accepted.
    """
    listed = f"/{fname.lower()}"
    fits = [p for rel, p in candidates
            if f"/{rel}".endswith(listed) or listed.endswith(f"/{rel}")]
    if len(fits) == 1:
        return fits[0]
    if md5_exp is None and ffp_exp is None:
        return candidates[0][1] if len(candidates) == 1 else None
    for _, path in candidates:
        want_ffp = ffp_exp is not None and path.suffix.lower() == ".flac"
        md5, ffp = _cached_file_hashes(
            str(folder), str(path), path.relative_to(folder).as_posix(), cache_map,
            md5_exp is not None, want_ffp)
        if (md5_exp and md5 and md5.lower() == md5_exp.lower()) or (
                want_ffp and ffp and ffp.lower() == ffp_exp.lower()):
            return path
    return None


def verify_folder_lbdir(folder_path, lbdir_path):
    """
    Verify all files listed in a parsed lbdir*.txt against actual files on disk.
    Returns result dict matching the /api/lbdir/check response schema (superset of /api/verify).
    """
    folder = Path(folder_path)
    parsed = parse_lbdir_file(lbdir_path)

    if 'error' in parsed:
        return {
            'folder': str(folder_path), 'error': parsed['error'],
            'mode': 'unknown', 'status': 'no_lbdir',
            'total': 0, 'pass': 0, 'mismatch': 0, 'missing': 0,
            'extra': 0, 'missing_types': [], 'files': [],
        }

    mode = parsed['mode']
    shntool_ok = _get_shntool_cmd() is not None

    md5_map = dict(parsed['md5'])
    ffp_map = dict(parsed['ffp'])
    raw_shn_map = dict(parsed['shntool'])

    # shntool replaces spaces AND special chars (e.g. '&') with underscores, so the
    # shntool-hash section's filenames differ from the md5 section's disk filenames.
    # Remap shntool keys to the md5 section's names to avoid duplicate file rows. A
    # hash whose disc is unknown is left out: the listed files are still MD5-checked.
    pairs = _pair_shntool_names(
        set(raw_shn_map) | {e['filename'] for e in parsed['shntool_len']},
        set(md5_map) | set(ffp_map))
    shn_map: dict[str, str] = {
        pairs[k]: v for k, v in raw_shn_map.items() if pairs[k] is not None}
    len_map: dict[str, dict] = {
        pairs[e['filename']]: e for e in parsed['shntool_len']
        if pairs[e['filename']] is not None}

    all_files = set(md5_map) | set(ffp_map) | set(shn_map)
    files = []
    n_pass = n_mismatch = n_missing = 0
    claimed_paths: set[Path] = set()

    # Normalised relpath → actual Path for all audio under the folder.
    # Keys are apostrophe-normalised so lbdir entries (possibly with typographic
    # apostrophes) match disk files regardless of which apostrophe variant either side uses.
    _disk_audio_map: dict[str, Path] = {}
    for _p in folder.rglob('*'):
        if (_p.is_file() and _p.suffix.lower() in AUDIO_EXTS
                and not is_problem_evidence(_p.relative_to(folder).as_posix())):
            _disk_audio_map[_norm_fname(_p.relative_to(folder).as_posix())] = _p
    # Bare-name fallback: when a lbdir lists filenames without a disc prefix
    # (e.g. LBF-01334 tracks that live in Disc3/), look up by basename only.
    # Only audio files are indexed — non-audio names may collide across disc dirs.
    # A file that another entry lists by its own path is never a stand-in (BUG-409).
    _spare_audio: dict[str, list[tuple[str, Path]]] = {}
    for _rel, _p in sorted(_disk_audio_map.items()):
        if _rel not in all_files:
            _spare_audio.setdefault(Path(_rel).name.lower(), []).append((_rel.lower(), _p))

    # Preload the P1 hash cache for this folder once (rule R1 validation happens
    # per-file inside _cached_file_hashes). Any failure degrades to no cache.
    try:
        from backend import db as database
        cache_map = database.get_folder_hashes(folder_path)
    except Exception:
        cache_map = {}

    for fname in sorted(all_files):
        fpath = _disk_audio_map.get(fname)
        if fpath is None and Path(fname).suffix.lower() in AUDIO_EXTS:
            fpath = _find_moved_audio(
                fname, [(rel, p) for rel, p in _spare_audio.get(Path(fname).name.lower(), [])
                        if p.resolve() not in claimed_paths],
                md5_map.get(fname), ffp_map.get(fname), folder, cache_map)
        if fpath is None:
            fpath = folder / fname
        on_disk = fpath.exists()
        if on_disk:
            claimed_paths.add(fpath.resolve())
        ext = Path(fname).suffix.lower()
        is_flac = ext == '.flac'
        is_shn = ext == '.shn'

        md5_exp = md5_map.get(fname)
        ffp_exp = ffp_map.get(fname)
        shn_exp = shn_map.get(fname)

        need_md5 = on_disk and md5_exp is not None
        need_ffp = on_disk and is_flac and ffp_exp is not None
        if need_md5 or need_ffp:
            # Cache key is the RAW posix rel-path of the on-disk file (the form
            # used by derive_tree_digest/upsert), not the matching name fname.
            rel_key = fpath.relative_to(folder).as_posix()
            md5_actual, ffp_actual = _cached_file_hashes(
                folder_path, str(fpath), rel_key, cache_map, need_md5, need_ffp)
        else:
            md5_actual = ffp_actual = None
        is_wav = ext == '.wav'
        shn_actual = None
        if on_disk and shn_exp is not None and shntool_ok and (is_shn or is_wav):
            try:
                shn_actual = compute_shntool(str(fpath))
            except ShntoolNotFoundError:
                pass

        md5_st = _cmp(md5_exp, md5_actual, on_disk)
        ffp_st = _cmp(ffp_exp, ffp_actual, on_disk)
        shn_st = _cmp(shn_exp, shn_actual, on_disk)

        if not on_disk and _is_unreconcilable_entry(fname):
            # Self-referencing manifest (circular checksum) or regenerated report
            # (unstable content): can never be reconciled from any source, so a
            # missing copy is a pass, not missing (BUG-252).
            overall = 'pass'
            n_pass += 1
        elif not on_disk:
            overall = 'missing'
            n_missing += 1
        else:
            checks = []
            if is_flac:
                if ffp_exp is not None:
                    checks.append(ffp_st)
                if md5_exp is not None:
                    checks.append(md5_st)
            elif is_shn:
                if md5_exp is not None:
                    checks.append(md5_st)
                if shn_exp is not None and shntool_ok:
                    checks.append(shn_st)
            else:
                if md5_exp is not None:
                    checks.append(md5_st)
                if shn_exp is not None and shntool_ok:
                    checks.append(shn_st)

            overall = _file_verdict(checks)
            if overall == 'fail' and _is_unreconcilable_entry(fname):
                # An on-disk copy of an unreconcilable entry (self-referencing
                # manifest / regenerated report) mismatching its recorded MD5 is
                # expected by construction — don't fail the folder over it. The
                # per-check statuses stay visible in the detail row (BUG-252).
                overall = 'pass'
            if overall == 'pass':
                n_pass += 1
            elif overall == 'fail':
                n_mismatch += 1
            else:
                n_missing += 1

        len_info = len_map.get(fname, {})
        files.append({
            'filename': fname,
            'md5_expected': md5_exp, 'md5_actual': md5_actual, 'md5_status': md5_st,
            'ffp_expected': ffp_exp, 'ffp_actual': ffp_actual, 'ffp_status': ffp_st,
            'shntool_expected': shn_exp, 'shntool_actual': shn_actual, 'shntool_status': shn_st,
            'st5_expected': None, 'st5_status': 'na',
            'on_disk': on_disk, 'overall': overall,
            'length': len_info.get('length'),
            'expanded_size': len_info.get('expanded_size'),
            'cdr': len_info.get('cdr'),
            'wave_problems': len_info.get('wave_problems'),
            'fmt': len_info.get('fmt'),
            'ratio': len_info.get('ratio'),
        })

    # Files on disk that aren't claimed by any lbdir entry (md5/ffp/shntool sections)
    # and aren't the lbdir manifest itself.
    lbdir_self = Path(lbdir_path).resolve()
    extra_names = sorted(
        p.relative_to(folder).as_posix()
        for p in folder.rglob('*')
        if p.is_file() and p.resolve() not in claimed_paths and p.resolve() != lbdir_self
        and not _is_reconciled_extra(p.relative_to(folder).as_posix())
    )
    for fname in extra_names:
        files.append({
            'filename': fname,
            'md5_expected': None, 'md5_actual': None, 'md5_status': 'na',
            'ffp_expected': None, 'ffp_actual': None, 'ffp_status': 'na',
            'shntool_expected': None, 'shntool_actual': None, 'shntool_status': 'na',
            'st5_expected': None, 'st5_status': 'na',
            'on_disk': True, 'overall': 'extra',
            'length': None, 'expanded_size': None, 'cdr': None,
            'wave_problems': None, 'fmt': None, 'ratio': None,
        })

    missing_types = []
    if mode in ('flac', 'mixed') and not ffp_map:
        missing_types.append('ffp')
    if not md5_map:
        missing_types.append('md5')
    if mode in ('shn', 'mixed') and not shntool_ok and shn_map:
        missing_types.append('shntool')

    if not shntool_ok and mode == 'shn' and shn_map:
        status = 'shntool_missing'
    elif n_mismatch > 0:
        status = 'fail'
    elif n_missing > 0:
        status = 'missing_files'
    elif extra_names:
        status = 'extra_files'
    else:
        status = 'pass'

    return {
        'folder': str(folder_path),
        'mode': mode,
        'status': status,
        'total': len(all_files),
        'pass': n_pass,
        'mismatch': n_mismatch,
        'missing': n_missing,
        'extra': len(extra_names),
        'missing_types': missing_types,
        'files': files,
    }


def _stays_inside(folder: Path, rel: str) -> bool:
    """Return True if a manifest entry names a path inside *folder*.

    A manifest is untrusted text: an absolute or ``..`` entry must not make the
    reconcile step move files out of the folder.
    """
    try:
        safe_join(folder, rel)
    except ValueError:
        logger.warning("lbdir: ignored manifest entry outside its folder: %r", rel)
        return False
    return True


def find_reconcilable_files(
    folder_path: str | Path,
    lbdir_path: str | Path,
) -> dict:
    """
    Identify disk files that match lbdir checksums but are at wrong paths.

    Scans all files recursively under folder_path, computes MD5, and matches
    against lbdir entries whose expected path does not exist on disk. Entries
    with no MD5 match fall back to a filename match (LBF-NNNNN- prefix
    stripped, apostrophe/case-normalised) flagged ``matched_by='name'`` with
    the actual and expected MD5s exposed — the disk copy is a different
    revision of the same file (BUG-252). Unreconcilable entries
    (self-referencing manifests, regenerated reports) are excluded outright.

    Args:
        folder_path: Root folder to scan.
        lbdir_path: Path to the lbdir*.txt file.

    Returns:
        dict with keys 'proposals', 'unmatched_lbdir', 'unmatched_disk', 'warnings'.
        Each proposal carries 'disk_rel', 'lbdir_rel', 'md5' (disk copy's hash),
        'expected_md5', and 'matched_by' ('md5' | 'name').
        On parse failure, returns {'error': '...'}.
    """
    folder = Path(folder_path)
    lbdir = Path(lbdir_path)

    parsed = parse_lbdir_file(str(lbdir))
    if "error" in parsed:
        return {"error": parsed["error"]}

    md5_map: dict[str, str] = dict(parsed.get("md5", []))
    if not md5_map:
        return {"error": "No MD5 section found in lbdir file"}

    # Unreconcilable entries (self-referencing manifests, regenerated reports)
    # can never match by MD5 from any source — leave them out of the missing
    # set entirely so they generate neither proposals nor unmatched noise
    # (BUG-252).
    missing_entries: dict[str, str] = {
        rel: md5 for rel, md5 in md5_map.items()
        if _stays_inside(folder, rel)
        and not (folder / rel).exists() and not _is_unreconcilable_entry(rel)
    }

    correct_rels: set[str] = set(md5_map.keys()) - set(missing_entries.keys())

    lbdir_rel_self = lbdir.relative_to(folder).as_posix()
    disk_md5_to_rel: dict[str, str] = {}
    disk_rel_to_md5: dict[str, str] = {}
    warnings: list[str] = []
    all_disk_rels: set[str] = set()

    for disk_file in sorted(folder.rglob("*")):
        if not disk_file.is_file():
            continue
        rel = disk_file.relative_to(folder).as_posix()
        if rel == lbdir_rel_self or is_problem_evidence(rel):
            continue
        if rel in correct_rels:
            continue
        md5 = compute_md5(str(disk_file))
        if md5 is None:
            continue
        if md5 in disk_md5_to_rel:
            warnings.append(
                f"Duplicate MD5 {md5[:12]}… on disk — using {disk_md5_to_rel[md5]}, ignoring {rel}"
            )
        else:
            disk_md5_to_rel[md5] = rel
        disk_rel_to_md5[rel] = md5
        all_disk_rels.add(rel)

    proposals: list[dict] = []
    unmatched_lbdir: list[str] = []
    matched_disk_rels: set[str] = set()

    for lbdir_rel, expected_md5 in missing_entries.items():
        if expected_md5 in disk_md5_to_rel:
            disk_rel = disk_md5_to_rel[expected_md5]
            proposals.append({
                "disk_rel": disk_rel,
                "lbdir_rel": lbdir_rel,
                "md5": expected_md5,
                "expected_md5": expected_md5,
                "matched_by": "md5",
            })
            matched_disk_rels.add(disk_rel)
        else:
            unmatched_lbdir.append(lbdir_rel)

    # Name-based fallback (BUG-252, mirrors BUG-174's site-recovery fallback):
    # a still-missing entry whose basename matches an unmatched disk file
    # (LBF-NNNNN- prefix stripped, apostrophe-normalised, case-insensitive) is
    # a near-duplicate revision at the wrong path — surface it as a rename
    # proposal flagged matched_by='name' with the MD5 mismatch visible, instead
    # of listing the same bytes as both "unmatched disk" and a site proposal.
    still_unmatched = [r for r in unmatched_lbdir]
    if still_unmatched:
        disk_by_name: dict[str, str] = {}
        for rel in sorted(all_disk_rels - matched_disk_rels):
            base = re.sub(r"^LBF-\d{4,6}-", "", Path(rel).name)
            disk_by_name.setdefault(_norm_fname(base).lower(), rel)
        unmatched_lbdir = []
        for lbdir_rel in still_unmatched:
            disk_rel = disk_by_name.get(_norm_fname(Path(lbdir_rel).name).lower())
            if disk_rel and disk_rel not in matched_disk_rels:
                proposals.append({
                    "disk_rel": disk_rel,
                    "lbdir_rel": lbdir_rel,
                    "md5": disk_rel_to_md5.get(disk_rel, ""),
                    "expected_md5": missing_entries[lbdir_rel],
                    "matched_by": "name",
                })
                matched_disk_rels.add(disk_rel)
            else:
                unmatched_lbdir.append(lbdir_rel)

    unmatched_disk = sorted(all_disk_rels - matched_disk_rels)

    return {
        "proposals": proposals,
        "unmatched_lbdir": unmatched_lbdir,
        "unmatched_disk": unmatched_disk,
        "warnings": warnings,
    }


def find_site_recoverable_files(
    folder_path: str | Path,
    lbdir_path: str | Path,
    site_files_dir: str | Path,
    lb_number: int,
) -> dict:
    """Find files in SITE_FILES_DIR that can recover entries still missing from folder.

    Tries an MD5 match first; entries with no MD5 match fall back to a filename
    match: the site file's `LBF-{lb_number:05d}-` prefix is stripped and the
    remainder is compared (case/apostrophe-normalised) against the missing
    entry's basename. Unreconcilable entries — self-referencing manifests and
    regenerated reports (e.g. DigiFlawFinder html), which can never match by
    MD5 from any source — are excluded from the missing set entirely rather
    than offered as permanent MD5-mismatch proposals (BUG-252).

    Args:
        folder_path: Root folder to check against.
        lbdir_path: Path to the lbdir*.txt file.
        site_files_dir: Path to data/site/files/ directory.
        lb_number: LB number used to filter site files (matches LBF-NNNNN- prefix).

    Returns:
        {'site_proposals': [{'site_path': str, 'lbdir_rel': str, 'md5': str,
        'expected_md5': str, 'matched_by': 'md5'|'name'}, ...]} or {'error': '...'}
        on parse failure. For 'name' matches, 'md5' (the site file's actual hash)
        differs from 'expected_md5' (what this folder's lbdir requires) — the site
        copy is a different revision of the same file.
    """
    folder = Path(folder_path)
    site_dir = Path(site_files_dir)

    parsed = parse_lbdir_file(str(lbdir_path))
    if "error" in parsed:
        return {"error": parsed["error"]}

    md5_map: dict[str, str] = dict(parsed.get("md5", []))
    missing_entries: dict[str, str] = {
        rel: md5 for rel, md5 in md5_map.items()
        if _stays_inside(folder, rel)
        and not (folder / rel).exists() and not _is_unreconcilable_entry(rel)
    }

    if not missing_entries or not site_dir.exists():
        return {"site_proposals": []}

    missing_by_md5: dict[str, str] = {md5: rel for rel, md5 in missing_entries.items()}
    missing_by_name: dict[str, str] = {
        _norm_fname(Path(rel).name).lower(): rel for rel in missing_entries
    }

    prefix = f"LBF-{lb_number:05d}-"
    site_proposals: list[dict] = []
    matched_rels: set[str] = set()
    for site_file in sorted(site_dir.iterdir()):
        if not site_file.is_file() or not site_file.name.startswith(prefix):
            continue
        md5 = compute_md5(str(site_file))
        if md5 and md5 in missing_by_md5:
            lbdir_rel = missing_by_md5[md5]
            if lbdir_rel in matched_rels:
                continue
            site_proposals.append({
                "site_path": str(site_file),
                "lbdir_rel": lbdir_rel,
                "md5": md5,
                "expected_md5": md5,
                "matched_by": "md5",
            })
            matched_rels.add(lbdir_rel)
            continue

        stripped = _norm_fname(site_file.name[len(prefix):]).lower()
        lbdir_rel = missing_by_name.get(stripped)
        if lbdir_rel and lbdir_rel not in matched_rels:
            site_proposals.append({
                "site_path": str(site_file),
                "lbdir_rel": lbdir_rel,
                "md5": md5 or "",
                "expected_md5": missing_entries[lbdir_rel],
                "matched_by": "name",
            })
            matched_rels.add(lbdir_rel)

    return {"site_proposals": site_proposals}


def find_extra_files(
    folder_path: str | Path,
    lbdir_path: str | Path,
) -> dict:
    """
    Find files in folder_path that are not referenced in the lbdir MD5 section.

    The lbdir file itself is never included in the result.

    Args:
        folder_path: Root folder to scan.
        lbdir_path: Path to the lbdir*.txt file.

    Returns:
        {'extra': ['rel/path', ...], 'lbdir_rel': 'lbdir.txt'}
        or {'error': '...'} on parse failure.
    """
    folder = Path(folder_path)
    lbdir = Path(lbdir_path)

    parsed = parse_lbdir_file(str(lbdir))
    if "error" in parsed:
        return {"error": parsed["error"]}

    expected: set[str] = set(dict(parsed.get("md5", [])).keys())
    lbdir_rel = lbdir.relative_to(folder).as_posix()

    extra = []
    for disk_file in sorted(folder.rglob("*")):
        if not disk_file.is_file():
            continue
        rel = disk_file.relative_to(folder).as_posix()
        if rel == lbdir_rel or is_problem_evidence(rel):
            continue
        if rel not in expected:
            extra.append(rel)

    return {"extra": extra, "lbdir_rel": lbdir_rel}


def generate_checksums(folder_path):
    """
    Generate FFP and/or MD5 checksum files for audio in folder.
    Uses _mychecksums_path naming to avoid overwriting existing files.
    FLAC: writes _mychecksums.ffp (FFP) + _mychecksums.md5 (file MD5 of all audio).
    SHN:  writes _mychecksums.md5 (shntool hashes in [shntool] line format).
    Returns {'folder': ..., 'generated': [...], 'errors': [...]}.
    """
    folder = Path(folder_path)
    if not folder.exists() or not folder.is_dir():
        return {'folder': str(folder_path), 'generated': [], 'errors': ['Folder not found']}

    mode = detect_folder_mode(folder_path)
    basename = folder.name
    generated = []
    errors = []

    # Scan recursively so multi-disc releases (audio under disc/CD subfolders) are
    # covered — detect_folder_mode() and verify_folder() both use rglob, so a
    # top-level-only iterdir() here would silently generate nothing for them.
    # Entry names are folder-relative posix paths ("CD1/t01.flac"); verify_folder()
    # normalises and qualifies these the same way, so a single top-level sidecar
    # covers every disc. For flat single-disc folders the relative path is just the
    # bare filename, keeping existing output byte-identical.
    # Audio under extras/ (move_extras' set-aside dir) is a superseded/alternate
    # fileset — hashing it into a fresh top-level sidecar would feed the other
    # fileset's checksums back into lookup and recreate the false multi-LB match
    # (BUG-257 via a new door).
    def _rel(f: Path) -> str:
        return f.relative_to(folder).as_posix()

    audio_files = sorted(
        (f for f in folder.rglob('*')
         if f.is_file() and f.suffix.lower() in AUDIO_EXTS
         and not _is_reconciled_extra(_rel(f))),
        key=_rel,
    )

    if mode in ('flac', 'mixed'):
        flac_files = [f for f in audio_files if f.suffix.lower() == '.flac']
        if flac_files:
            ffp_lines = []
            for f in flac_files:
                h = compute_ffp(str(f))
                if h:
                    ffp_lines.append(f'{_rel(f)}:{h}')
                else:
                    errors.append(f'FFP failed: {_rel(f)}')
            if ffp_lines:
                out = _mychecksums_path(folder, basename, 'ffp')
                try:
                    Path(out).write_text('\n'.join(ffp_lines) + '\n', encoding='utf-8')
                    generated.append(out)
                except OSError as e:
                    errors.append(f'Write FFP: {e}')

        md5_lines = []
        for f in audio_files:
            h = compute_md5(str(f))
            if h:
                md5_lines.append(f'{h}  {_rel(f)}')
            else:
                errors.append(f'MD5 failed: {_rel(f)}')
        if md5_lines:
            out = _mychecksums_path(folder, basename, 'md5')
            try:
                Path(out).write_text('\n'.join(md5_lines) + '\n', encoding='utf-8')
                generated.append(out)
            except OSError as e:
                errors.append(f'Write MD5: {e}')

    if mode in ('shn', 'mixed'):
        shn_files = [f for f in audio_files if f.suffix.lower() == '.shn']
        if shn_files:
            md5_lines: list[str] = []
            shn_lines: list[str] = []

            # File MD5 requires no external tool
            for f in shn_files:
                h = compute_md5(str(f))
                if h:
                    md5_lines.append(f'{h}  {_rel(f)}')
                else:
                    errors.append(f'MD5 failed: {_rel(f)}')

            # Shntool audio hash; falls back to ffmpeg decode when shorten is absent
            if _get_shntool_cmd() is None:
                errors.append('shntool not found; cannot generate SHN audio checksums')
            else:
                for f in shn_files:
                    try:
                        h = compute_shntool(str(f))
                        if h:
                            rel_wav = f.relative_to(folder).with_suffix('.wav').as_posix()
                            shn_lines.append(f'{h}  [shntool]  {rel_wav}')
                        else:
                            errors.append(f'shntool failed: {_rel(f)}')
                    except ShntoolNotFoundError:
                        errors.append('shntool not found')
                        break

            all_lines = md5_lines + shn_lines
            if all_lines:
                out = _mychecksums_path(folder, basename, 'md5')
                try:
                    Path(out).write_text('\n'.join(all_lines) + '\n', encoding='utf-8')
                    generated.append(out)
                except OSError as e:
                    errors.append(f'Write MD5: {e}')

    return {'folder': str(folder_path), 'generated': generated, 'errors': errors}
