#!/usr/bin/env python3
"""Grade a folder of non-LB recordings and compare them with LB's copies by date.

Each recording folder is scanned with the shipped Concert Ranker, matched to the
``entries`` of the same concert date, and compared with the best library score
for that date. Audio is only read; the DB is opened read-only. Results are cached
per folder in the output directory, so an interrupted run resumes.

Usage:
  .venv/bin/python3 tools/compare_folder_quality.py ROOT [--list] [--workers N]
      [--margin PTS] [--out DIR] [--sample N]

  --list     Show the recordings, dates and LB candidates found; decode no audio.
  --sample N Compare only N randomly picked recordings that are lossless, not
             already in LB, and on a date LB has.

Verdicts:
  BETTER     at least --margin points (default one letter step) above LB's best
  MAYBE      ahead by less than that, or ahead with a caveat -- listen first
  SIMILAR    within the noise between two transfers of the same tape
  WORSE      LB's best scores higher
  PARTIAL    under half the length of LB's best (clips, single discs)
  LOSSY      lossy file type, lossy spectrum, or lossy source stated in the notes
  DTS        surround rip stored as PCM; decodes as noise, cannot be graded
  IN_LB      checksums match an existing LB number; not rescanned
  NO_LB      LB has no entry for this date
  UNSCORED   LB has entries for the date but none has been scanned
  NO_DATE / UNREADABLE   could not be compared
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import multiprocessing as mp
import os
import random
import re
import sqlite3
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.checksum_utils import _parse_checksum_file, compute_ffp  # noqa: E402
from concert_ranker.audio.io import UnreadableAudioError  # noqa: E402
from concert_ranker.lb import repo  # noqa: E402
from concert_ranker.lb.source_type import derive_source_class  # noqa: E402
from concert_ranker.picks import _parse_concert_date_iso  # noqa: E402
from concert_ranker.quality_score import grade  # noqa: E402
from concert_ranker.scan import AUDIO_EXTS, aggregate_tracks, extract_track  # noqa: E402
from concert_ranker.text_features import has_lossy_lineage  # noqa: E402

log = logging.getLogger("compare_folder_quality")

OUT_ROOT = repo.default_db_path().parent / "exports" / "quality_compare"
LOSSY_EXTS = {".mp3", ".ogg", ".opus"}
CHECKSUM_EXTS = {".ffp", ".md5", ".st5"}
TEXT_EXTS = {".txt", ".nfo", ".md"}

# One letter step on the 0-100 scale (13 grades). Two transfers of the same tape
# differ by <=3.3 pts in 75% of 3,628 library pairs and <=9.4 in 95%.
DEFAULT_MARGIN = 100 / 12
NOISE_PTS = 3.3
SHORT_RATIO = 0.8        # shorter than this share of LB's best = likely incomplete
OWNED_RATIO = 0.5        # share of tracks whose checksum must belong to one LB
PARTIAL_RATIO = 0.5      # shorter than this = a clip or fragment, not a rival
COMPILATION_DATES = 3    # distinct dates in the notes that mark a compilation
FIRST_YEAR = 1958

_DISC_RE = re.compile(r"^(?:cd|dis[ck]|d|set|part|vol(?:ume)?|tape|reel)[\s._-]*\d{1,2}\b"
                      r"|^(?:flac|shn|wav|audio|encore)s?$", re.I)
_DISC_SUFFIX_RE = re.compile(
    r"[\s._(\[-]*(?:(?:cd|dis[ck]|set)[\s._-]*|(?<=[\s._\d-])d)\d{1,2}"
    r"(?:\s*of\s*\d{1,2})?[)\]]?$", re.I)
_LB_RE = re.compile(r"\bLB[\s_-]*(\d{1,5})\b", re.I)
_SEP = r"[-._/ ]"
_YMD_RE = re.compile(rf"(?<!\d)((?:19|20)\d\d){_SEP}(\d{{1,2}}){_SEP}(\d{{1,2}})(?!\d)")
_YMD8_RE = re.compile(r"(?<!\d)((?:19|20)\d\d)(\d\d)(\d\d)(?!\d)")
_XXY_RE = re.compile(rf"(?<!\d)(\d{{1,2}}){_SEP}(\d{{1,2}}){_SEP}((?:19|20)\d\d|\d\d)(?!\d)")
_YMD6_RE = re.compile(r"(?<!\d)(\d\d)(\d\d)(\d\d)(?!\d)")
_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_MON = (r"(?<![a-z])(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?"
        r"|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)(?![a-z])")
_DAY = r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)?(?![\da-z])"
_YR = r"(?<!\d)'?((?:19|20)\d\d|\d\d)(?!\d)"
_GAP = r"[\s._,/-]*"
_MONTH_RES = (
    (re.compile(_MON + _GAP + _DAY + _GAP + _YR, re.I), (2, 0, 1)),
    (re.compile(_DAY + _GAP + _MON + _GAP + _YR, re.I), (2, 1, 0)),
    (re.compile(r"(?<!\d)((?:19|20)\d\d)" + _GAP + _MON + _GAP + _DAY, re.I), (0, 1, 2)),
)
_LOSSY_NAME_RE = re.compile(r"(?<![a-z])(?<!not )(?<!non )(?<!non-)(?:lossy|mp3)(?![a-z])", re.I)
_YEAR_RE = re.compile(r"(?<!\d)((?:19|20)\d\d)(?!\d)")
_MD_RE = re.compile(r"(?<![\d-])(\d{1,2})[-._/](\d{1,2})(?![\d])")
# Sync words of a DTS stream stored as 16-bit PCM (14- and 16-bit, both orders).
_DTS_SYNC = (b"\xff\x1f\x00\xe8", b"\x1f\xff\xe8\x00",
             b"\xfe\x7f\x01\x80", b"\x7f\xfe\x80\x01")


def _iso(year: int, month: int, day: int) -> str | None:
    """Return an ISO date when it is valid and within the touring years."""
    if year < 100:
        year += 1900 if year >= 30 else 2000
    if not FIRST_YEAR <= year <= date.today().year:
        return None
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def parse_dates(text: str) -> list[str]:
    """Return the ISO dates *text* could mean, most likely reading first.

    Only the most explicit format present is used. More than one result means
    the text is ambiguous (``4-5-97`` is April 5 or 4 May).

    Args:
        text: A folder name or a line of an info file.

    Returns:
        De-duplicated ISO dates; empty when there is no full date.
    """
    for rx in (_YMD_RE, _YMD8_RE):
        hits = [_iso(*map(int, m.groups())) for m in rx.finditer(text)]
        if any(hits):
            return list(dict.fromkeys(h for h in hits if h))
    out: list[str | None] = []
    for rx, (y, mo, dy) in _MONTH_RES:
        for m in rx.finditer(text):
            g = m.groups()
            out.append(_iso(int(g[y]), _MONTHS[g[mo][:3].lower()], int(g[dy])))
        if any(out):
            return list(dict.fromkeys(h for h in out if h))
    for m in _XXY_RE.finditer(text):
        a, b, c = map(int, m.groups())
        out += [_iso(c, a, b), _iso(c, b, a)]
        if len(m.group(3)) == 2:
            # 25-07-06 may be 2025-07-06; needs the zero-padded year
            out.append(_iso(a, b, c) if len(m.group(1)) == 2 else None)
    if not any(out):
        out = [_iso(*map(int, m.groups())) for m in _YMD6_RE.finditer(text)]
    return list(dict.fromkeys(h for h in out if h))


def recording_key(d: Path, root: Path) -> Path:
    """Return the folder a directory's audio belongs to.

    Disc folders join their parent, split siblings ("Show Disc 1", "Show Disc 2")
    join a common stem that need not exist on disk, and undated subfolders join
    their nearest dated ancestor.

    Args:
        d: A directory that holds audio files directly.
        root: Scan root.
    """
    while d != root and d.parent != root and _DISC_RE.match(d.name):
        d = d.parent
    if d == root:
        return d
    stem = _DISC_SUFFIX_RE.sub("", d.name).strip()
    if stem and stem != d.name:
        dates = parse_dates(stem)
        in_show = d.parent != root and parse_dates(d.parent.name)
        d = d.parent if in_show and (not dates or set(dates) & set(in_show)) \
            else d.with_name(stem)
    if not parse_dates(d.name):
        for up in d.parents:
            if up == root or root not in up.parents:
                break
            if parse_dates(up.name):
                return up
    return d


def find_recordings(root: Path) -> dict[Path, list[Path]]:
    """Walk *root* once and group its files into recordings.

    Args:
        root: Folder holding recordings at any depth.

    Returns:
        ``{recording: files}`` sorted by name; files include notes and checksums.
        Audio loose in a folder of shows becomes its own recording.
    """
    dirs = {Path(d): [Path(d, f) for f in files] for d, _, files in os.walk(root)}
    recs: dict[Path, list[Path]] = defaultdict(list)
    owner: dict[Path, Path] = {}
    for d, files in dirs.items():
        if any(f.suffix.lower() in AUDIO_EXTS for f in files):
            owner[d] = recording_key(d, root)
            recs[owner[d]] += files
    for d, files in dirs.items():       # notes kept beside or below the audio
        if d not in owner and d != root:
            up = next((u for u in (d, *d.parents) if u in recs), None)
            if up and up != root:
                recs[up] += files
    return {k: sorted(recs[k]) for k in sorted(recs)}


def read_notes(files: list[Path]) -> str:
    """Concatenate a recording's info files (capped) for date/lineage detection."""
    parts = []
    for p in files:
        if p.suffix.lower() in TEXT_EXTS:
            try:
                with p.open("rb") as fh:
                    parts.append(fh.read(20000).decode("cp1252", errors="replace"))
            except OSError as e:
                log.warning("cannot read %s: %s", p, e)
    return "\n".join(parts)[:20000]


def detect_dates(folder: Path, root: Path, notes: str) -> tuple[list[str], str]:
    """Return ``(candidate_dates, where_found)`` from names, then the notes.

    A year in a parent folder's name ("1992/Melbourne 4-1") narrows ambiguous
    readings and completes a month-day that has no year.
    """
    names = [folder.name]
    if folder != root:
        names += [u.name for u in folder.parents if root in u.parents]
    year = next((int(m.group(1)) for n in names for m in [_YEAR_RE.search(n)] if m), None)

    def narrow(dates: list[str]) -> list[str]:
        return [d for d in dates if d.startswith(f"{year}-")] or dates

    for name in names:
        if dates := parse_dates(name):
            return narrow(dates), "folder"
    # Notes naming several shows describe a compilation, not one concert; and a
    # date outside the folder's own year is a rip or upload date.
    by_line = [x for x in map(parse_dates, notes.splitlines()) if x]
    if by_line and len({x[0] for x in by_line}) < COMPILATION_DATES:
        dates = [x for x in by_line[0] if not year or x.startswith(f"{year}-")]
        if dates:
            return dates, "notes"
    if year and (m := _MD_RE.search(folder.name)):
        a, b = map(int, m.groups())
        dates = [d for d in (_iso(year, a, b), _iso(year, b, a)) if d]
        return list(dict.fromkeys(dates)), "folder+year"
    return [], ""


def resolve_date(dates: list[str], text: str, library: dict[str, list[dict]],
                 ) -> tuple[str | None, bool]:
    """Pick one date from the candidates, using what LB holds.

    Args:
        dates: Candidate ISO dates, most likely first.
        text: Folder name and notes, searched for each date's LB location.
        library: LB entries by ISO date.

    Returns:
        ``(date, still_ambiguous)``.
    """
    if len(dates) < 2:
        return (dates[0] if dates else None), False
    known = [d for d in dates if d in library]
    if len(known) == 1:
        return known[0], False
    words = set(re.findall(r"[a-z]{4,}", text.lower()))
    placed = [d for d in known if words & {
        w for e in library[d] for w in re.findall(r"[a-z]{4,}", e["location"].lower())}]
    if len(placed) == 1:
        return placed[0], False
    return (known or dates)[0], True


def load_library(conn: sqlite3.Connection) -> tuple[dict[str, list[dict]], int | None]:
    """Load LB entries by ISO date, with their current grade where one exists.

    Recordings the ranker measured but left ungraded (short, non-concert) are
    graded here from their stored metrics by the same model.

    Args:
        conn: Open (read-only) connection to the app DB.

    Returns:
        ``({iso_date: [entry dicts]}, scan_id)``.
    """
    scan_id = repo.scored_scan_id(conn)
    by_date: dict[str, list[dict]] = defaultdict(list)
    sql = ("SELECT e.lb_number, e.date_str, e.location, e.rating, s.abs_score,"
           " s.abs_grade, s.vetoed, m.source_class, m.duration_sec, m.metric_json"
           " FROM entries e"
           " LEFT JOIN quality_recording_scores s"
           "   ON s.lb_number=e.lb_number AND s.scan_id=:sid"
           " LEFT JOIN quality_recording_metrics m"
           "   ON m.lb_number=e.lb_number AND m.scan_id=:sid")
    for r in conn.execute(sql, {"sid": scan_id}):
        iso = _parse_concert_date_iso(r["date_str"])
        if not iso:
            continue
        score, letter = r["abs_score"], r["abs_grade"]
        if score is None and r["metric_json"]:
            metrics = json.loads(r["metric_json"]).get("metrics", {})
            score, letter, _ = grade(metrics, r["source_class"])
        by_date[iso].append({
            "lb": r["lb_number"], "location": r["location"] or "",
            "rating": r["rating"] or "", "score": score, "grade": letter,
            "vetoed": bool(r["vetoed"]), "cls": r["source_class"],
            "dur": r["duration_sec"],
        })
    return by_date, scan_id


def best_lb(entries: list[dict]) -> dict | None:
    """Highest-scored entry, preferring ones the ranker did not disqualify."""
    scored = [e for e in entries if e["score"] is not None]
    return max(scored, key=lambda e: (not e["vetoed"], e["score"]), default=None)


def owned_by(conn: sqlite3.Connection, files: list[Path]) -> int | None:
    """Return the LB number whose checksums cover most of the recording's tracks.

    Uses the audio MD5 inside a few FLACs, then any checksum files.

    Args:
        conn: Open connection to the app DB.
        files: All files of the recording.

    Returns:
        An LB number, or None when no LB covers :data:`OWNED_RATIO` of tracks.
    """
    flacs = [f for f in files if f.suffix.lower() == ".flac"]
    step = max(1, len(flacs) // 4)
    sources = [lambda: {compute_ffp(f) for f in flacs[::step]}]
    sources += [lambda p=p: {h for _, _, h in _parse_checksum_file(p)}
                for p in files if p.suffix.lower() in CHECKSUM_EXTS]
    for read in sources:
        hashes = [h for h in read() if h and set(h) != {"0"}]
        hits: Counter = Counter()
        for h in hashes:
            for (lb,) in conn.execute(
                    "SELECT DISTINCT lb_number FROM checksums WHERE checksum=?", (h,)):
                hits[lb] += 1
        if hits:
            lb, n = hits.most_common(1)[0]
            if n / len(hashes) >= OWNED_RATIO:
                return int(lb)
    return None


def judge(rec: dict, best: dict | None, n_lb: int, margin: float) -> tuple[str, list[str]]:
    """Return ``(verdict, caveats)`` for one graded recording.

    Args:
        rec: Needs ``score``, ``cls``, ``dur``, ``lossy`` (reason or ``""``),
            ``ambiguous`` (more than one possible date) and ``date_from``.
        best: LB's best scored entry for the date, or None.
        n_lb: LB entries for the date, scored or not.
        margin: Points needed for BETTER.
    """
    notes: list[str] = []
    if rec["ambiguous"]:
        notes.append("date ambiguous")
    if rec["date_from"] == "notes":
        notes.append("date from notes")
    if rec["lossy"]:
        return "LOSSY", [rec["lossy"], *notes]
    if not n_lb:
        return "NO_LB", notes
    if best is None:
        return "UNSCORED", notes
    if best["dur"] and rec["dur"] < PARTIAL_RATIO * best["dur"]:
        return "PARTIAL", [f"{rec['dur'] / 60:.0f} vs {best['dur'] / 60:.0f} min", *notes]
    if (rec["cls"] in ("SBD", "FM")) != (best["cls"] in ("SBD", "FM")):
        notes.append(f"{rec['cls']} vs {best['cls']}: different grading curves")
    if best["dur"] and rec["dur"] < SHORT_RATIO * best["dur"]:
        notes.append(f"shorter ({rec['dur'] / 60:.0f} vs {best['dur'] / 60:.0f} min)")
    delta = rec["score"] - best["score"]
    if delta >= margin:
        return ("MAYBE" if notes else "BETTER"), notes
    if delta > NOISE_PTS:
        return "MAYBE", notes
    return ("SIMILAR" if delta >= -NOISE_PTS else "WORSE"), notes


def is_dts(path: Path) -> bool:
    """True when a "PCM" file really carries a DTS surround stream."""
    r = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-t", "3", "-f", "s16le", "-"],
        capture_output=True)
    return any(r.stdout.count(sync) >= 20 for sync in _DTS_SYNC)


def identify(root: Path, conn: sqlite3.Connection, library: dict[str, list[dict]],
             sample: int = 0) -> list[dict]:
    """Find the recordings under *root* and work out date, class and ownership.

    Args:
        root: Folder of recordings.
        conn: Open connection to the app DB.
        library: LB entries by ISO date, from :func:`load_library`.
        sample: When set, stop after this many comparable recordings, picked at random.

    Returns:
        One dict per recording: ``folder``, ``path``, ``audio``, ``date``, ``date_from``,
        ``ambiguous``, ``lossy``, ``owner``, ``lb_tag``, ``cls``.
    """
    recs: list[dict] = []
    found = find_recordings(root)
    folders = list(found)
    holders = {u for f in folders for u in f.parents}
    if sample:
        random.shuffle(folders)
    for i, folder in enumerate(folders):
        if sample and len(recs) >= sample:
            break
        if i and i % 250 == 0:
            sys.stderr.write(f"identified {i}/{len(folders)}\n")
        files = found[folder]
        audio = [f for f in files if f.suffix.lower() in AUDIO_EXTS]
        # Notes beside a folder of shows do not describe its loose files.
        holds_shows = folder in holders
        notes = "" if holds_shows else read_notes(files)
        dates, source = detect_dates(folder, root, notes)
        iso, ambiguous = resolve_date(dates, f"{folder.name}\n{notes}", library)
        owner = owned_by(conn, files)
        tag = _LB_RE.search(folder.name)
        lossy = ("lossy files" if {f.suffix.lower() for f in audio} & LOSSY_EXTS else
                 "lossy per folder name" if _LOSSY_NAME_RE.search(str(folder.relative_to(root)))
                 else "lossy source in notes" if has_lossy_lineage(notes) else "")
        if sample and (owner or lossy or iso not in library):
            continue
        recs.append({
            "folder": str(folder.relative_to(root)) if folder != root else folder.name,
            "path": folder, "audio": audio, "date": iso, "date_from": source,
            "ambiguous": ambiguous, "lossy": lossy, "owner": owner,
            "lb_tag": int(tag.group(1)) if tag else None,
            "cls": derive_source_class(f"{folder.name}\n{notes}", None),
        })
    return recs


def _scan(job: tuple[str, list[Path]]) -> tuple[str, dict]:
    """Worker: scan one recording's files, keeping only what grading needs."""
    key, audio = job
    try:
        if is_dts(audio[len(audio) // 2]):
            return key, {"dts": True}
        tracks, failed = [], 0
        for f in audio:
            try:
                tracks.append(extract_track(f))
            except UnreadableAudioError:
                failed += 1
        if not tracks:
            return key, {"error": "no decodable audio"}
        return key, {"metrics": aggregate_tracks(tracks), "failed": failed,
                     "dur": sum(t.get("duration_sec") or 0.0 for t in tracks)}
    except Exception as e:  # noqa: BLE001 -- one bad folder must not stop the batch
        return key, {"error": str(e)}


def _load_cache(path: Path) -> dict[str, dict]:
    """Read cached scans, ignoring a line cut short by an interrupted run."""
    cache: dict[str, dict] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                cache[row["key"]] = row["result"]
            except (ValueError, KeyError):
                log.warning("skipping damaged cache line in %s", path)
    return cache


def _cache_key(folder: Path, audio: list[Path]) -> str:
    """Identify a folder's audio so a changed folder is scanned again."""
    return f"{folder}|{len(audio)}|{sum(f.stat().st_size for f in audio)}"


def _row_line(r: dict) -> str:
    new = f"{r['grade']:>2} {r['score']:5.1f}" if r.get("score") is not None else " -     -"
    lb = (f"LB-{r['best_lb']:05d} {r['best_grade']:>2} {r['best_score']:5.1f}"
          if r.get("best_lb") else " " * 17)
    delta = f"{r['delta']:+6.1f}" if r.get("delta") is not None else " " * 6
    caveat = f"  [{'; '.join(r['caveats'])}]" if r["caveats"] else ""
    return (f"{r['verdict']:<10} {r['date'] or '-':<10}  {new}  {lb}  {delta}  "
            f"{r['n_lb']:>2} LB  {r['folder']}{caveat}")


_ORDER = ("BETTER", "MAYBE", "NO_LB", "UNSCORED", "SIMILAR", "WORSE", "PARTIAL", "LOSSY",
          "DTS", "IN_LB", "NO_DATE", "UNREADABLE")
_FIELDS = ("verdict", "date", "folder", "score", "grade", "cls", "minutes", "delta",
           "best_lb", "best_score", "best_grade", "best_lb_rating", "best_cls",
           "best_location", "n_lb", "n_lb_scored", "lb_tag", "date_from", "caveats")


def main(argv: list[str] | None = None) -> int:
    """Run the comparison; see the module docstring."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", type=Path)
    ap.add_argument("--list", action="store_true", help="match dates only; decode nothing")
    ap.add_argument("--sample", type=int, default=0, metavar="N")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--margin", type=float, default=DEFAULT_MARGIN)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--db", type=Path, default=repo.default_db_path())
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    say = sys.stdout.write

    root = args.root.resolve()
    if not root.is_dir():
        ap.error(f"not a folder: {root}")
    out = (args.out or OUT_ROOT / re.sub(r"\W+", "_", str(root)).strip("_")).resolve()
    if out == root or root in out.parents:
        ap.error("--out must not be inside the scanned folder")

    conn = sqlite3.connect(f"{args.db.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    library, scan_id = load_library(conn)

    recs = identify(root, conn, library, args.sample)
    if not recs:
        say(f"no audio found under {root}\n")
        return 1

    if args.list:
        for r in recs:
            lbs = library.get(r["date"], [])
            own = f"  = LB-{r['owner']:05d}" if r["owner"] else ""
            amb = "  [date ambiguous]" if r["ambiguous"] else ""
            say(f"{r['date'] or 'NO DATE':<10}  {len(r['audio']):>3} files  "
                f"{len(lbs):>2} LB  {r['folder']}{own}{amb}\n")
        say(f"{len(recs)} recordings\n")
        return 0

    out.mkdir(parents=True, exist_ok=True)
    cache_path = out / "scans.jsonl"
    cache = _load_cache(cache_path)
    todo: dict[str, list[Path]] = {}
    for r in recs:
        r["key"] = _cache_key(r["path"], r["audio"])
        if not (r["owner"] or r["lossy"]) and r["date"] and r["key"] not in cache:
            todo[r["key"]] = r["audio"]
    if todo:
        with cache_path.open("a", encoding="utf-8") as fh, \
                mp.get_context("spawn").Pool(max(1, min(args.workers, len(todo)))) as pool:
            for i, (key, res) in enumerate(pool.imap_unordered(_scan, todo.items()), 1):
                cache[key] = res
                if "error" not in res:      # failures are retried next run
                    fh.write(json.dumps({"key": key, "result": res}) + "\n")
                    fh.flush()
                say(f"[{i}/{len(todo)}] {Path(key.split('|')[0]).name}"
                    f"{'  FAILED: ' + res['error'] if 'error' in res else ''}\n")
                sys.stdout.flush()

    rows = []
    for r in recs:
        lbs = library.get(r["date"], [])
        row = {k: None for k in _FIELDS} | {
            "folder": r["folder"], "date": r["date"], "date_from": r["date_from"],
            "cls": r["cls"], "lb_tag": r["lb_tag"], "n_lb": len(lbs),
            "n_lb_scored": sum(e["score"] is not None for e in lbs), "caveats": []}
        res = cache.get(r["key"], {})
        if r["owner"]:
            row |= {"verdict": "IN_LB", "caveats": [f"same files as LB-{r['owner']:05d}"]}
        elif not r["date"]:
            row["verdict"] = "NO_DATE"
        elif r["lossy"]:
            row |= {"verdict": "LOSSY", "caveats": [r["lossy"]]}
        elif res.get("dts"):
            row["verdict"] = "DTS"
        elif "metrics" not in res:
            row |= {"verdict": "UNREADABLE", "caveats": [res.get("error", "not scanned")]}
        else:
            score, letter, _ = grade(res["metrics"], r["cls"])
            if not r["lossy"] and (res["metrics"].get("lossy_flag") or 0) > 0.5:
                r["lossy"] = "lossy spectrum"
            best = best_lb(lbs)
            verdict, caveats = judge(r | {"score": score, "dur": res["dur"]},
                                     best, len(lbs), args.margin)
            if res["failed"]:
                caveats.append(f"{res['failed']} unreadable tracks")
            row |= {"verdict": verdict, "caveats": caveats, "score": round(score, 1),
                    "grade": letter, "minutes": round(res["dur"] / 60, 1)}
            if best:
                row |= {"best_lb": best["lb"], "best_score": round(best["score"], 1),
                        "best_grade": best["grade"], "best_lb_rating": best["rating"],
                        "best_cls": best["cls"], "best_location": best["location"],
                        "delta": round(score - best["score"], 1)}
        rows.append(row)
    rows.sort(key=lambda r: (_ORDER.index(r["verdict"]), -(r["delta"] or 0), r["folder"]))

    say("\n")
    for r in rows:
        say(_row_line(r) + "\n")
    counts = Counter(r["verdict"] for r in rows)
    say("\n" + "  ".join(f"{v}:{counts[v]}" for v in _ORDER if counts[v]) + "\n")

    with (out / "report.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=_FIELDS)
        w.writeheader()
        w.writerows(r | {"caveats": "; ".join(r["caveats"])} for r in rows)
    say(f"LB scores from scan {scan_id}. Report: {out / 'report.csv'}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
