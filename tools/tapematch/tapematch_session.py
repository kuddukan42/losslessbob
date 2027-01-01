#!/usr/bin/env python3
"""tapematch_session.py — orchestrate a full tapematch analysis session.

Usage:
    python tapematch_session.py 1995-07-08
    python tapematch_session.py 1995-07-08 --dry-run
    python tapematch_session.py 1995-07-08 --no-tapematch
    python tapematch_session.py 1995-07-08 --report-only
    python tapematch_session.py --batch rerun_queue.txt

Steps:
    1. Query losslessbob.db for LB entries matching the date
    2. Resolve disk paths from my_collection; fall back to a MEDIA8 scan for any not found
    3. Clean examples/tapematch/ of existing folders
    4. Copy found folders to examples/tapematch/
    5. Run tapematch CLI (writes log + results.json), save full log
    6. Archive run to runs/TIMESTAMP_DATE/ with log, report, config, results.json
    7. Insert run/source/pair rows into observations.db
    8. Extract LB page commentary for each entry
    9. Write combined report to last_run_report.md
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from collections import defaultdict
from datetime import datetime
from itertools import combinations
from pathlib import Path

import drift_links  # TODO-388: drift-matcher scores for split pairs
import emb_live  # TODO-200: live emb_score/emb_score_global for addon_links.rule_d
from tapematch import calibration  # TODO-333: per-run calibration identity
from tapematch.ingest import extract_own_lb_number

log = logging.getLogger("tapematch_session")

try:
    from bs4 import BeautifulSoup
    _BS4 = True
except ImportError:
    _BS4 = False

# ── paths ──────────────────────────────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).parent.parent.parent           # losslessbob/
DB_PATH      = PROJECT_ROOT / "data" / "losslessbob.db"
PAGES_DIR    = PROJECT_ROOT / "data" / "site" / "detail"
EXAMPLES_DIR = Path("/mnt/DATA0/examples/tapematch")
SEARCH_ROOTS = [Path("/mnt/MEDIA8/LB-Public"), Path("/mnt/MEDIA8/LB-Private")]
VENV_PYTHON  = PROJECT_ROOT / ".venv" / "bin" / "python3"
SESSION_DIR  = Path(__file__).parent
REPORT_PATH  = SESSION_DIR / "last_run_report.md"
LOG_PATH     = SESSION_DIR / "last_run.log"
OBS_DB_PATH  = SESSION_DIR / "observations.db"
RUNS_DIR     = PROJECT_ROOT / "data" / "tapematch" / "runs"
CRAWL_DIR            = PROJECT_ROOT / "data" / "tapematch"
CRAWL_LAST_ATTEMPT_PATH = CRAWL_DIR / "crawl_last_attempt.txt"
CRAWL_SKIP_PATH         = CRAWL_DIR / "crawl_skip.txt"

AUDIO_EXTS = {".flac", ".wav", ".shn", ".aiff", ".aif", ".ape", ".m4a", ".mp3"}

TMP_BASE = Path("/mnt/DATA0/tmp")


# ── observations DB ────────────────────────────────────────────────────────────

OBS_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id          TEXT PRIMARY KEY,   -- YYYYMMDD_HHMMSS
    concert_date    TEXT NOT NULL,
    location        TEXT,
    n_sources_db    INTEGER,            -- entries in losslessbob.db for this date
    n_sources_found INTEGER,            -- folders actually found on disk
    n_sources_ran   INTEGER,            -- folders included in tapematch run
    n_families      INTEGER,            -- distinct source families detected
    config_json     TEXT,               -- full config.yaml as JSON
    -- TODO-333: stable identity of the verdict-relevant config subset, so a
    -- family can be asked which calibration produced it. See
    -- tapematch/calibration.py; NULL on runs written before 2026-09-03 until
    -- calibration_eras.py --backfill fills them in.
    calibration_hash TEXT,
    archive_dir     TEXT,               -- path to runs/RUN_ID/ archive folder
    run_at          TEXT,               -- ISO timestamp
    duration_sec    REAL                -- wall time for tapematch
);

CREATE TABLE IF NOT EXISTS sources (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          TEXT NOT NULL,
    concert_date    TEXT NOT NULL,
    lb_number       INTEGER,
    folder_name     TEXT,
    family_id       INTEGER,
    track_count     INTEGER,
    total_dur_sec   REAL,
    perf_dur_sec    REAL,
    trim_head_sec   REAL,
    trim_tail_sec   REAL,
    hf_ceiling_hz   REAL,
    noise_floor_db  REAL,
    dc_asymmetry    REAL,
    nyquist_capped  INTEGER,            -- 0/1 boolean
    speed_ppm       REAL,
    speed_kind      TEXT,               -- aligned/staircase/splice/constant-speed-offset/reference
    dominant_ext    TEXT,               -- .flac / .shn / .wav etc
    lb_rating       TEXT,               -- from LB page header
    lb_timing       TEXT,               -- from LB page header
    lb_source_text  TEXT,               -- full SOURCE/NOTE block from LB page
    FOREIGN KEY (run_id) REFERENCES runs(run_id)
);

CREATE TABLE IF NOT EXISTS pairs (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id              TEXT NOT NULL,
    concert_date        TEXT NOT NULL,
    lb_a                INTEGER,
    lb_b                INTEGER,
    folder_a            TEXT,
    folder_b            TEXT,
    corr                REAL,           -- residual cross-correlation (0-1)
    tapematch_verdict   TEXT,           -- same_family / different_family
    family_id_a         INTEGER,
    family_id_b         INTEGER,
    speed_ppm_a         REAL,
    speed_ppm_b         REAL,
    speed_kind_a        TEXT,
    speed_kind_b        TEXT,
    hf_ceiling_hz_a     REAL,
    hf_ceiling_hz_b     REAL,
    noise_floor_db_a    REAL,
    noise_floor_db_b    REAL,
    dc_asymmetry_a      REAL,
    dc_asymmetry_b      REAL,
    perf_dur_sec_a      REAL,
    perf_dur_sec_b      REAL,
    track_count_a       INTEGER,
    track_count_b       INTEGER,
    dominant_ext_a      TEXT,
    dominant_ext_b      TEXT,
    -- Secondary-match per-pair metrics (CC_TAPEMATCH_FIXES.md Tasks 3/4). Nullable;
    -- NULL on rows written before this column existed. Let verdict.py re-score
    -- threshold changes from stored data without re-running audio (score --cached).
    windowed_frac       REAL,
    hiss_frac           REAL,
    hiss_median         REAL,
    fp_score            REAL,
    fp_triplet_score    REAL,           -- ratio-invariant triplet-fingerprint Dice (Task 7)
    -- Tier B pretrained-embedding cosine scores (CC_TAPEMATCH_ADDON.md Task 6,
    -- addon_links rule_d). Nullable; NULL means "not scored yet" (Rule D
    -- abstains). Populated offline by persist_emb_scores.py from
    -- fullset_pairs_scores.json AND, when addon_links.rule_d.live_embed is on,
    -- live during a session by emb_live.py (TODO-200). emb_score = aligned
    -- +/-2s-window cosine; emb_score_global = whole-recording global cosine-max.
    emb_score           REAL,
    emb_score_global    REAL,
    -- Shared-flaw event fingerprint (CC_TAPEMATCH_ADDON.md Task 2). Nullable;
    -- NULL means "not measured" (enabled: false by default), never 0.0/0.
    flaw_match_score    REAL,           -- matched/min(|A|,|B|) dropout+click+cut events
    flaw_n_events_a     INTEGER,        -- event count on side A (verdict min_events gate)
    flaw_n_events_b     INTEGER,        -- event count on side B (verdict min_events gate)
    -- Spectral-ratio stationarity (CC_TAPEMATCH_ADDON.md Task 3). Nullable; NULL
    -- means "not measured" (enabled: false by default), never 0.0. Conjunctive-only
    -- signal -- no verdict OR-path; combination rules are Task 5.
    spec_stationarity   REAL,
    -- Band-limited envelope correlation (CC_TAPEMATCH_ADDON.md Task 4). Nullable;
    -- NULL means "not measured" (enabled: false by default), never 0.0. Conjunctive-only
    -- signal, high same-show collision risk -- no verdict OR-path even if calibrated
    -- (hard spec rule); combination rules are Task 5.
    env_corr             REAL,
    nyquist_capped_a    INTEGER,        -- 1=hf_ceiling reading is nyquist-capped (unknown)
    nyquist_capped_b    INTEGER,
    lb_says_same        INTEGER,        -- 1=yes 0=no NULL=silent/unknown
    lb_relation_text    TEXT,           -- snippet from LB page mentioning the other LB
    human_judgment      TEXT,           -- confirmed_same/confirmed_different/uncertain/lb_wrong (fill later)
    human_notes         TEXT,           -- free text annotation (fill later)
    run_at              TEXT,
    FOREIGN KEY (run_id) REFERENCES runs(run_id)
);

CREATE INDEX IF NOT EXISTS idx_pairs_latest ON pairs(concert_date, lb_a, lb_b, run_at);

-- Banter/ASR transcripts (FABLE_TAPEMATCH_LISTENING_SIGNALS.md §3). One row per
-- confidence-gated utterance found in a between-song gap. Times are seconds on
-- the TRIMMED performance clock (same clock as every other per-source metric),
-- not raw file offsets. Written only when config asr.enabled is on.
--
-- Stored keyed by lb + time rather than per-run-only because the spec's reuse
-- cases live outside TapeMatch: the mislabel hunter ("good evening <city>" vs
-- the claimed venue), the song-centric index (sung-lyric fragments confirming
-- setlist rows), and taper attribution (spoken credits).
CREATE TABLE IF NOT EXISTS transcripts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          TEXT NOT NULL,
    concert_date    TEXT NOT NULL,
    lb              INTEGER,
    folder_name     TEXT,
    t_start         REAL,           -- seconds from trimmed performance start
    t_end           REAL,
    text            TEXT,
    avg_logprob     REAL,           -- whisper mean token logprob (confidence)
    no_speech_prob  REAL,
    FOREIGN KEY (run_id) REFERENCES runs(run_id)
);

-- The app sync reads both tables by run, once per date.
CREATE INDEX IF NOT EXISTS idx_pairs_run ON pairs(run_id);
CREATE INDEX IF NOT EXISTS idx_sources_run ON sources(run_id);

CREATE INDEX IF NOT EXISTS idx_transcripts_lb ON transcripts(lb, t_start);
CREATE INDEX IF NOT EXISTS idx_transcripts_run ON transcripts(run_id);

-- One row per normalized (concert_date, lb_a, lb_b) key: the most recent
-- verdict by run_at (ties broken by id). See migrate_observations.py (Task 2
-- of instructions/CC_TAPEMATCH_FIXES.md).
CREATE VIEW IF NOT EXISTS latest_pairs AS
SELECT p.*
FROM pairs p
WHERE p.id = (
    SELECT p2.id FROM pairs p2
    WHERE p2.concert_date = p.concert_date
      AND p2.lb_a = p.lb_a
      AND p2.lb_b = p.lb_b
    ORDER BY p2.run_at DESC, p2.id DESC
    LIMIT 1
);
"""

def open_obs_db() -> sqlite3.Connection:
    conn = sqlite3.connect(str(OBS_DB_PATH))
    conn.executescript(OBS_SCHEMA)
    # Idempotent migration for DBs created before the secondary-match metric
    # columns existed (CC_TAPEMATCH_FIXES.md Tasks 3/4). ALTER TABLE ADD COLUMN
    # is a no-op-by-exception when the column is already present.
    for col, decl in (
        ("windowed_frac", "REAL"), ("hiss_frac", "REAL"),
        ("hiss_median", "REAL"), ("fp_score", "REAL"),
        ("fp_triplet_score", "REAL"),
        # CC_TAPEMATCH_ADDON.md Task 6 (Tier B, pretrained-embedding cosine
        # scores; addon_links rule_d). Populated offline by persist_emb_scores.py
        # and, when rule_d.live_embed is on, live by emb_live.py (TODO-200).
        ("emb_score", "REAL"), ("emb_score_global", "REAL"),
        # CC_TAPEMATCH_ADDON.md Task 2 (Tier A, shared-flaw event fingerprint).
        ("flaw_match_score", "REAL"),
        ("flaw_n_events_a", "INTEGER"), ("flaw_n_events_b", "INTEGER"),
        # CC_TAPEMATCH_ADDON.md Task 3 (Tier A, spectral-ratio stationarity).
        ("spec_stationarity", "REAL"),
        # CC_TAPEMATCH_ADDON.md Task 4 (Tier A, band-limited envelope correlation).
        ("env_corr", "REAL"),
        ("nyquist_capped_a", "INTEGER"), ("nyquist_capped_b", "INTEGER"),
        # CC_TAPEMATCH_ADDON.md Task 1 (Tier 0, FN forensic audit): 1=curator
        # label flagged as likely-wrong by audit_fn.py. NULL = not assessed
        # (never 0 for "assessed clean" — see audit_fn.py docstring). Tier C
        # training/eval excludes label_suspect=1 rows.
        ("label_suspect", "INTEGER"),
        # FABLE_TAPEMATCH_LISTENING_SIGNALS.md §3 (banter/ASR transcript
        # overlap). Dark-launched: populated when config asr.enabled is on, but
        # no verdict rule reads it. NULL = not transcribed or too few
        # utterances; 0.0 = transcribed with no corroborated shared banter.
        # banter_n_matched / banter_offset_sec are diagnostics, not evidence.
        # banter_offset_sec should track the pair's alignment lag — a score with
        # an implausible offset is a coincidence, not a match.
        # banter_score carries whichever scalar asr.score_mode selects
        # ('witnesses' by default, TODO-293 step 2); banter_score_rate always
        # carries the older yield-normalised scalar, so the calibration study
        # gets both distributions from a single transcription pass.
        ("banter_score", "REAL"), ("banter_score_rate", "REAL"),
        ("banter_n_utts_a", "INTEGER"), ("banter_n_utts_b", "INTEGER"),
        ("banter_n_matched", "INTEGER"), ("banter_offset_sec", "REAL"),
    ):
        try:
            conn.execute(f"ALTER TABLE pairs ADD COLUMN {col} {decl}")
        except sqlite3.OperationalError:
            pass  # column already exists
    # TODO-235: per-source piecewise lag model (segment breakpoints +
    # offset/rate vs the run's final reference source), so backend ab_clips
    # can build staircase perf->source time maps without re-running audio.
    for col, decl in (
        ("lag_ref_lb", "INTEGER"),
        ("lag_segments_json", "TEXT"),
    ):
        try:
            conn.execute(f"ALTER TABLE sources ADD COLUMN {col} {decl}")
        except sqlite3.OperationalError:
            pass  # column already exists
    # TODO-333: calibration identity per run (see tapematch/calibration.py).
    run_cols = {r[1] for r in conn.execute("PRAGMA table_info(runs)").fetchall()}
    if "calibration_hash" not in run_cols:
        conn.execute("ALTER TABLE runs ADD COLUMN calibration_hash TEXT")
    # TODO-333 follow-up: replay_writeback.py marks the runs it writes (threshold-
    # only re-decisions of a stored run, no audio) with their source run_id.
    if "replayed_from" not in run_cols:
        conn.execute("ALTER TABLE runs ADD COLUMN replayed_from TEXT")
    conn.commit()
    return conn


# ── date helpers ───────────────────────────────────────────────────────────────

def iso_to_db_date(iso: str) -> str:
    """1995-07-08  →  7/8/95"""
    d = datetime.strptime(iso, "%Y-%m-%d")
    return f"{d.month}/{d.day}/{str(d.year)[2:]}"


def parse_db_date(date_str: str) -> datetime:
    """Parse an entries-table M/D/YY date string with a 1960 century floor.

    ``datetime.strptime(date_str, "%m/%d/%y")`` follows the POSIX pivot
    (00-68 -> 2000-2068, 69-99 -> 1969-1999), which sends Dylan's 1961-1968
    material into 2061-2068 (BUG-280). This repo's corpus never has entries
    before 1960, so any parse that lands in the future is re-anchored to the
    prior century instead.

    Args:
        date_str: Date in ``M/D/YY`` or ``MM/DD/YY`` form (entries.date_str).

    Returns:
        The parsed ``datetime``, with the year corrected to the 1900s if the
        POSIX pivot placed it in the future relative to a 1960 floor.

    Raises:
        ValueError: If date_str does not match ``%m/%d/%y``.
    """
    d = datetime.strptime(date_str, "%m/%d/%y")
    if d.year > datetime.now().year:
        d = d.replace(year=d.year - 100)
    return d


def make_run_id() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _spawn(cmd: list[str]) -> int:
    """Run one per-date session subprocess and return its exit code.

    The single seam through which ``run_batch`` / ``run_year`` / ``run_crawl``
    launch real work (BUG-279). Isolating it in one named function gives tests
    something to patch: the suite's ``conftest.py`` replaces this with a stub
    that raises, so no test can ever decode real audio or commit a run to the
    production ``observations.db``. Patching ``run_date`` does NOT work -- these
    drivers deliberately spawn a fresh interpreter per date so heap and page
    cache are released between runs, and have done since 2026-06-18.

    Args:
        cmd: Full argv for the child session process.

    Returns:
        The child's exit code.
    """
    return subprocess.run(cmd, check=False).returncode


# ── losslessbob DB queries ─────────────────────────────────────────────────────

def query_db(date_iso: str) -> tuple[str, list[int]]:
    """Return (location, [lb_numbers]) for the date, or ('', []) if none."""
    if not DB_PATH.exists():
        raise FileNotFoundError(f"DB not found: {DB_PATH}")
    db_date = iso_to_db_date(date_iso)
    conn = sqlite3.connect(str(DB_PATH))
    rows = conn.execute(
        "SELECT lb_number, location FROM entries WHERE date_str = ? ORDER BY lb_number",
        (db_date,),
    ).fetchall()
    conn.close()
    if not rows:
        return "", []
    return rows[0][1], [r[0] for r in rows]


def resolve_from_collection(lb_numbers: list[int]) -> tuple[dict[int, Path], list[int]]:
    """Look up disk_path for each LB number in my_collection."""
    conn = sqlite3.connect(str(DB_PATH))
    placeholders = ",".join("?" * len(lb_numbers))
    rows = conn.execute(
        f"SELECT lb_number, disk_path FROM my_collection WHERE lb_number IN ({placeholders})",
        lb_numbers,
    ).fetchall()
    conn.close()
    found: dict[int, Path] = {}
    for lb_num, disk_path in rows:
        p = Path(disk_path)
        try:
            if p.is_dir():
                found[lb_num] = p
        except OSError:
            # Drive unmounted/unreachable (e.g. I/O error) — treat as not found
            # rather than crashing the whole session.
            continue
    missing = [n for n in lb_numbers if n not in found]
    return found, missing


# ── helpers ────────────────────────────────────────────────────────────────────

def _lb_tag(lb_num: int) -> str:
    return f"LB-{lb_num:05d}"


def _has_audio(folder: Path) -> bool:
    try:
        return any(f.suffix.lower() in AUDIO_EXTS for f in folder.rglob("*") if f.is_file())
    except PermissionError:
        return False


def _dominant_ext(folder: Path) -> str:
    counts: dict[str, int] = defaultdict(int)
    try:
        for f in folder.iterdir():
            if f.suffix.lower() in AUDIO_EXTS:
                counts[f.suffix.lower()] += 1
    except PermissionError:
        pass
    return max(counts, key=counts.__getitem__) if counts else ""


def scan_drives_for(lb_numbers: list[int], year: str) -> dict[int, Path]:
    """Fallback: scan the collection drive for LB numbers not in my_collection."""
    want = set(lb_numbers)
    found: dict[int, Path] = {}
    for root in SEARCH_ROOTS:
        if not root.exists() or not want:
            continue
        for folder in root.rglob("*"):
            if not folder.is_dir():
                continue
            try:
                if len(folder.relative_to(root).parts) > 5:
                    continue
            except ValueError:
                continue
            for n in list(want):
                if _lb_tag(n) in folder.name and _has_audio(folder):
                    found[n] = folder
                    want.discard(n)
            if not want:
                break
    return found


def find_lb_folders(lb_numbers: list[int], year: str) -> tuple[dict[int, Path], set[int]]:
    """Resolve LB folder paths: my_collection first, drive scan as fallback.

    Returns (found, excluded) where excluded contains LB numbers dropped because
    they are private/no-torrent or have no locally analyzable audio.  Callers
    can use excluded to distinguish "deliberately skipped" from "missing on disk".
    """
    found, missing = resolve_from_collection(lb_numbers)
    if missing:
        found.update(scan_drives_for(missing, year))
    excluded: set[int] = set()
    # Drop private LBs — no local page means no commentary to compare against
    private = [
        n for n, p in list(found.items())
        if any(part in str(p).upper() for part in ("PRIVATE", "NOTORRENT", "NO TORRENT"))
    ]
    for n in private:
        del found[n]
        excluded.add(n)
    if private:
        print(f"  Excluded (private/no-torrent): {', '.join(_lb_tag(n) for n in sorted(private))}")
    # Drop folders with no locally analyzable audio (e.g. cover-scan/EAC-log-only
    # entries) — including one crashes ingest.concat_source with "no audio in ...".
    no_audio = [n for n, p in found.items() if not _has_audio(p)]
    for n in no_audio:
        del found[n]
        excluded.add(n)
    if no_audio:
        print(f"  Excluded (no audio found): {', '.join(_lb_tag(n) for n in sorted(no_audio))}")
    return found, excluded


# ── LB page parsing ────────────────────────────────────────────────────────────

def _strip_bittorrent_blocks(text: str) -> str:
    """Remove (a bittorrent from ...) blocks from curator text.

    These parentheticals describe what an uploader said about their own upload,
    not what the LB curator says about relationships between LB entries.
    Uses a balanced-paren walk so nested parens inside the description don't
    truncate the removal early.
    """
    marker = "(a bittorrent from "
    parts: list[str] = []
    pos = 0
    while pos < len(text):
        idx = text.lower().find(marker, pos)
        if idx == -1:
            parts.append(text[pos:])
            break
        parts.append(text[pos:idx])
        depth = 0
        i = idx
        limit = min(idx + 3000, len(text))
        while i < limit:
            if text[i] == "(":
                depth += 1
            elif text[i] == ")":
                depth -= 1
                if depth == 0:
                    i += 1
                    break
            i += 1
        pos = i
    return "".join(parts)


def _page_text(lb_num: int) -> str:
    """Return curator-only plain text from a local LB page.

    Uses BeautifulSoup's full get_text() so bare text nodes between <hr/>
    separators (where key relationship notes like "same recording as LB-XXXX"
    often live) are included, then strips (a bittorrent from ...) parentheticals
    which describe other people's uploads rather than curator relationship notes.
    """
    page = PAGES_DIR / f"{_lb_tag(lb_num)}.html"
    if not page.exists():
        return ""
    html = page.read_text(errors="replace")
    if _BS4:
        soup = BeautifulSoup(html, "lxml")
        text = soup.get_text(separator=" ", strip=True)
    else:
        text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"\s+", " ", text)
    return _strip_bittorrent_blocks(text)


def extract_lb_commentary(lb_num: int) -> str:
    """Return the commentary block from the local LB page."""
    page = PAGES_DIR / f"{_lb_tag(lb_num)}.html"
    if not page.exists():
        return "*(no local page)*"
    html = page.read_text(errors="replace")
    if _BS4:
        soup = BeautifulSoup(html, "lxml")
        # Older page format: td containing "SOURCE:"
        for td in soup.find_all("td"):
            t = td.get_text(separator=" ", strip=True)
            if re.search(r"SOURCE:", t, re.IGNORECASE):
                return re.sub(r"\s+", " ", t).strip()[:3000]
        # Most pages: commentary lives in the first substantial <p>
        for p in soup.find_all("p"):
            t = p.get_text(separator=" ", strip=True)
            if len(t) > 50:
                return re.sub(r"\s+", " ", t).strip()[:3000]
    # Plain-text fallbacks
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"\s+", " ", text)
    m = re.search(r"SOURCE:.{20,3000}", text, re.IGNORECASE | re.DOTALL)
    if m:
        return m.group(0)[:3000]
    m = re.search(r"<p[^>]*>(.*?)</p>", html, re.IGNORECASE | re.DOTALL)
    if m:
        t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(1))).strip()
        if len(t) > 50:
            return t[:3000]
    return "*(could not parse page)*"


def extract_lb_header(lb_num: int) -> dict[str, str]:
    """Extract rating/timing from LB page header table."""
    page = PAGES_DIR / f"{_lb_tag(lb_num)}.html"
    if not page.exists():
        return {}
    html = page.read_text(errors="replace")
    result: dict[str, str] = {}
    if _BS4:
        soup = BeautifulSoup(html, "lxml")
        for tr in soup.find_all("tr"):
            if tr.find("th") and "Date" in tr.get_text():
                data_row = tr.find_next_sibling("tr")
                if data_row:
                    cells = [td.get_text(strip=True) for td in data_row.find_all("td")]
                    result = dict(zip(["date", "location", "cdr", "rating", "timing"], cells))
                break
    return result


# _SAME_RE / _DIFF_RE canonical definitions live in backend.db; import them so
# both modules stay in sync without duplicating the patterns.
if str(Path(__file__).resolve().parent.parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from backend.db import _SAME_RE, _DIFF_RE  # noqa: E402



# TODO-322: LB info-file prose packs several distinct claims into one
# paragraph, e.g. "...; same recording as fendert LB-1785 based on same
# clapping wavs...; different recording than JvV LB-7416 and LB-3914 based on
# different crowd...". A raw +/-250-char window around an LB-NNNNN mention can
# span into a *neighbouring* clause about a different LB (or a different
# portion of the same recording, e.g. bonus/filler tracks), so a same/
# different keyword found anywhere in that window used to get attributed to
# the wrong pair. Scoping the keyword search to the delimiter-bounded clause
# that actually contains the LB mention fixes this. Semicolons are the
# dominant clause separator in this prose; ". " (sentence end) is the other.
_CLAUSE_LEFT_RE  = re.compile(r"[;.]\s")
_LINEAGE_TERM_RE = re.compile(
    r"\b(?:tape|taper|source|master|gen(?:eration)?|transfer(?:red)?|eac|"
    r"recording|reel|dat|flac|wav|spectral|fingerprint|dub(?:bed)?|"
    r"mic(?:s|rophone)?|soundboard|sbd|aud|clone|channels?|crowd|"
    r"clap(?:ping)?|talking|identical|duplicate)\b",
    re.IGNORECASE,
)


def _clause_around(text: str, start: int, end: int) -> str:
    """Return the delimiter-bounded clause of *text* containing text[start:end].

    Args:
        text: Full page text to search within.
        start: Start offset of the span the clause must contain.
        end: End offset of the span the clause must contain.

    Returns:
        The substring between the nearest ``;`` or ``. `` boundary before
        *start* and the nearest one after *end* (or the string edges, if
        none found).
    """
    left = 0
    for m in _CLAUSE_LEFT_RE.finditer(text, 0, start):
        left = m.end()
    right_match = _CLAUSE_LEFT_RE.search(text, end)
    right = right_match.start() if right_match else len(text)
    return text[left:right].strip()


def _relationship_from_text(text: str, lb_b: int) -> tuple[int | None, str]:
    """Scan *text* for a same/different claim about LB-*lb_b*.

    Returns (lb_says_same, relation_text):
        lb_says_same = 1 if same, 0 if different, None if not mentioned.

    Iterates ALL occurrences of the LB number so that an early mention in a
    page header doesn't shadow a relationship note later in the commentary.
    A same/different keyword only counts (TODO-322) when BOTH:
      1. it falls in the same delimiter-bounded clause as the LB-b mention
         (not just somewhere in the wider display window) -- this is what
         "names another LB number" means in practice, since the clause is
         anchored on that very reference; and
      2. that clause also contains a lineage/source-identity term (tape,
         recording, taper, eac, master, ...), which excludes boilerplate
         (page-header repeats, track-listing filler) that happens to sit
         near an LB mention without actually making a lineage claim.
    """
    if not text:
        return None, ""

    pattern = rf"LB-0*{lb_b}\b"
    first_ctx = ""
    for m in re.finditer(pattern, text, re.IGNORECASE):
        start = max(0, m.start() - 250)
        end   = min(len(text), m.end() + 250)
        ctx   = text[start:end].strip()
        if not first_ctx:
            first_ctx = ctx
        clause = _clause_around(text, m.start(), m.end())
        if not _LINEAGE_TERM_RE.search(clause):
            continue
        if _SAME_RE.search(clause):
            return 1, ctx
        if _DIFF_RE.search(clause):
            return 0, ctx
        # ambiguous occurrence — keep iterating

    return None, first_ctx


def extract_lb_relationship(lb_a: int, lb_b: int) -> tuple[int | None, str]:
    """Check LB-a's page for mentions of LB-b.

    Returns (lb_says_same, relation_text):
        lb_says_same = 1 if same, 0 if different, None if not mentioned.

    See `_relationship_from_text` for the clause-scoping rules (TODO-322)
    that decide whether a same/different keyword hit actually counts.
    """
    return _relationship_from_text(_page_text(lb_a), lb_b)


# ── file ops ───────────────────────────────────────────────────────────────────

def _make_writable(root: Path) -> None:
    """Add owner write permission to `root` and every directory beneath it.

    Some source folders on the archive volumes are read-only (mode 0o555), and
    `shutil.copytree` preserves that mode on the copy. Entries of a read-only
    directory cannot be unlinked, so a single such folder left in EXAMPLES_DIR
    makes every later `clean_examples()` die with PermissionError and wedges the
    whole crawl (BUG-272).

    Args:
        root: Directory to make writable, recursively. Missing paths are ignored.
    """
    if not root.is_dir():
        return
    for d in (root, *(p for p in root.rglob("*") if p.is_dir())):
        try:
            d.chmod(d.stat().st_mode | 0o700)
        except OSError as exc:  # noqa: PERF203 - best effort, rmtree reports the real failure
            print(f"  Warning: could not make {d} writable: {exc}")


def clean_examples() -> None:
    for item in EXAMPLES_DIR.iterdir():
        if item.is_dir():
            _make_writable(item)
            shutil.rmtree(item)
        else:
            item.unlink(missing_ok=True)


def copy_folders(folders: dict[int, Path]) -> None:
    # Merged folders (e.g. "… (LB-05034 + LB-07279)") map several lb ids to the
    # same source directory — copy each physical folder only once.
    copied: set[Path] = set()
    for lb_num, src in sorted(folders.items()):
        if src in copied:
            print(f"  Skipping {_lb_tag(lb_num)}: {src.name} (merged folder, already copied)")
            continue
        dest = EXAMPLES_DIR / src.name
        print(f"  Copying {_lb_tag(lb_num)}: {src.name} …")
        shutil.copytree(str(src), str(dest))
        # copytree preserves a read-only source mode; strip it now so the next
        # clean_examples() can always remove this copy (BUG-272).
        _make_writable(dest)
        copied.add(src)


# ── tapematch runner ───────────────────────────────────────────────────────────

def _tmp_dir_in_use(d: Path, recent_sec: float = 600.0) -> bool:
    """Check whether `d` looks actively in use by any process, from any session.

    Two independent signals, either of which counts as "in use": a live
    process holds an open file descriptor somewhere inside `d` (memmaps keep
    a duped fd open even after the opening Python file object is closed), or
    `d` itself or a file inside it was modified within `recent_sec`. The mtime
    check covers the window between a subprocess creating `d` and opening its
    first memmap, when `d` is still empty and the fd scan would miss it.
    """
    try:
        newest = max([d.stat().st_mtime,
                      *(p.stat().st_mtime for p in d.rglob("*") if p.is_file())])
        if (time.time() - newest) < recent_sec:
            return True
    except OSError:
        pass
    d_resolved = str(d.resolve())
    proc_root = Path("/proc")
    if not proc_root.exists():
        return False
    for pid_dir in proc_root.iterdir():
        if not pid_dir.name.isdigit():
            continue
        try:
            for fd in (pid_dir / "fd").iterdir():
                try:
                    if str(fd.resolve()).startswith(d_resolved):
                        return True
                except OSError:
                    continue
        except (FileNotFoundError, PermissionError, NotADirectoryError):
            continue
    return False


def _clean_stale_tmp_dirs() -> None:
    """Delete any tapematch_* dirs left behind by a previously OOM-killed subprocess.

    cli.py registers atexit cleanup, but SIGKILL bypasses atexit.  Calling this
    before each new subprocess ensures orphaned memmaps don't accumulate on disk.
    Every tapematch.cli subprocess shares this same TMP_BASE regardless of which
    script launched it, so a dir is skipped if `_tmp_dir_in_use` finds it's still
    live -- otherwise a concurrently-running subprocess (this session or another)
    gets its in-flight memmaps deleted out from under it.
    """
    if not TMP_BASE.exists():
        return
    for d in TMP_BASE.glob("tapematch_*"):
        if not d.is_dir():
            continue
        if _tmp_dir_in_use(d):
            print(f"  [cleanup] skipping in-use tmp dir: {d.name}")
            continue
        shutil.rmtree(d, ignore_errors=True)
        print(f"  [cleanup] removed stale tmp dir: {d.name}")


def run_tapematch(json_out: Path, root_dir: Path = EXAMPLES_DIR,
                  set_offset: str | None = None,
                  concert_date: str | None = None) -> tuple[str, float]:
    """Run tapematch CLI, streaming output live. Returns (stdout_text, duration_sec).

    ``concert_date`` (BUG-278) keys the nmfp embedding cache so the CLI can score
    pairs before clustering and ``addon_links.rule_d`` can actually fire. Omitted
    -> the CLI leaves emb scores None and Rule D abstains, the prior behaviour.
    """
    _clean_stale_tmp_dirs()
    debug_log = SESSION_DIR / "last_debug.log"
    cmd = [
        str(VENV_PYTHON), "-m", "tapematch.cli",
        str(root_dir),
        "--config", str(SESSION_DIR / "config.yaml"),
        "--json-out", str(json_out),
        "--debug-log", str(debug_log),
    ]
    if set_offset:
        cmd += ["--set-offset", set_offset]
    if concert_date:
        cmd += ["--concert-date", concert_date]
    t0 = time.monotonic()
    # Popen + line-by-line streaming so progress and any errors appear immediately.
    # stderr merged into stdout so nothing is silently swallowed on crash.
    proc = subprocess.Popen(
        cmd, cwd=str(SESSION_DIR),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    lines: list[str] = []
    for line in proc.stdout:
        print(line, end="", flush=True)
        lines.append(line)
    proc.wait()
    duration = time.monotonic() - t0
    output = "".join(lines)
    if proc.returncode != 0:
        output += f"\n[EXIT CODE {proc.returncode}]\n"
    return output, duration


# ── run archiving ──────────────────────────────────────────────────────────────

def archive_run(run_id: str, date_iso: str, log_text: str, report_text: str,
                results_json: Path | None) -> Path:
    """Copy run artifacts into runs/RUN_ID/. Returns archive dir path."""
    arch = RUNS_DIR / f"{run_id}_{date_iso}"
    arch.mkdir(parents=True, exist_ok=True)
    (arch / "tapematch.log").write_text(log_text, encoding="utf-8")
    (arch / "report.md").write_text(report_text, encoding="utf-8")
    shutil.copy(SESSION_DIR / "config.yaml", arch / "config.yaml")
    if results_json and results_json.exists():
        shutil.copy(results_json, arch / "results.json")
    debug_log = SESSION_DIR / "last_debug.log"
    if debug_log.exists():
        shutil.copy(debug_log, arch / "debug.log")
    return arch


# ── DB insertion ───────────────────────────────────────────────────────────────

def insert_run(conn: sqlite3.Connection, run_id: str, date_iso: str, location: str,
               n_db: int, n_found: int, n_ran: int, n_families: int,
               config_json: str, archive_dir: str, run_at: str, duration_sec: float,
               calibration_hash: str | None = None) -> None:
    """Write one run row.

    Args:
        calibration_hash: TODO-333 identity of the verdict-relevant config
            subset, from ``tapematch.calibration.calibration_hash``. None only
            for callers that have no config to hash.
    """
    conn.execute(
        """INSERT OR REPLACE INTO runs
           (run_id, concert_date, location, n_sources_db, n_sources_found,
            n_sources_ran, n_families, config_json, calibration_hash,
            archive_dir, run_at, duration_sec)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (run_id, date_iso, location, n_db, n_found, n_ran, n_families,
         config_json, calibration_hash, archive_dir, run_at, duration_sec),
    )


def insert_sources(conn: sqlite3.Connection, run_id: str, date_iso: str,
                   results: dict, found_folders: dict[int, Path], run_at: str,
                   root_dir: Path = EXAMPLES_DIR) -> None:
    name_to_lb: dict[str, int] = {p.name: n for n, p in found_folders.items()}
    for folder_name, s in results["sources"].items():
        lb_num = _lb_num_from_folder(folder_name, name_to_lb)
        dom_ext = _dominant_ext(root_dir / folder_name)
        hdr = extract_lb_header(lb_num) if lb_num else {}
        commentary = extract_lb_commentary(lb_num) if lb_num else ""
        # TODO-235: absent on results.json written by pre-2026-07-16 engines.
        lag_ref_lb = _lb_num_from_folder(s["lag_ref"], name_to_lb) \
            if s.get("lag_ref") else None
        lag_segments = json.dumps(s["lag_segments"]) \
            if s.get("lag_segments") else None
        conn.execute(
            """INSERT INTO sources
               (run_id, concert_date, lb_number, folder_name, family_id,
                track_count, total_dur_sec, perf_dur_sec, trim_head_sec, trim_tail_sec,
                hf_ceiling_hz, noise_floor_db, dc_asymmetry, nyquist_capped,
                speed_ppm, speed_kind, dominant_ext,
                lb_rating, lb_timing, lb_source_text,
                lag_ref_lb, lag_segments_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (run_id, date_iso, lb_num, folder_name, s["family_id"],
             s["track_count"], s["total_dur_sec"], s["perf_dur_sec"],
             s["trim_head_sec"], s["trim_tail_sec"],
             s["hf_ceiling_hz"], s["noise_floor_db"], s["dc_asymmetry"],
             int(s["nyquist_capped"]),
             s["speed_ppm"], s["speed_kind"], dom_ext,
             hdr.get("rating", ""), hdr.get("timing", ""), commentary,
             lag_ref_lb, lag_segments),
        )


def _assert_no_self_pair(lb_a: int | None, lb_b: int | None, na: str, nb: str,
                          run_id: str, date_iso: str) -> None:
    """Raise if two distinct source folders resolved to the same LB number.

    BUG-277: a folder-name collision (an embedded cross-reference shadowing
    a folder's own trailing LB tag) makes two different recordings resolve
    to one LB number. Such a self-pair correlates 1.0 by construction and
    reads as a spurious same_family merge, so a run must fail loudly here
    rather than write a corrupt pair row.

    Args:
        lb_a: Resolved LB number for the first folder, or None if unresolved.
        lb_b: Resolved LB number for the second folder, or None if unresolved.
        na: First folder's name (for the error message).
        nb: Second folder's name (for the error message).
        run_id: The current run's id (for the error message).
        date_iso: The current run's concert date (for the error message).

    Raises:
        AssertionError: If lb_a and lb_b are both resolved and equal.
    """
    if lb_a is not None and lb_b is not None and lb_a == lb_b:
        raise AssertionError(
            f"BUG-277 guard: run {run_id} ({date_iso}) resolved both "
            f"folders {na!r} and {nb!r} to the same LB-{lb_a} -- "
            "refusing to insert a self-pair"
        )


def insert_pairs(conn: sqlite3.Connection, run_id: str, date_iso: str,
                 results: dict, found_folders: dict[int, Path], run_at: str,
                 root_dir: Path = EXAMPLES_DIR) -> None:
    names  = results["correlation_matrix"]["names"]
    matrix = results["correlation_matrix"]["values"]
    srcs   = results["sources"]
    name_to_lb: dict[str, int] = {p.name: n for n, p in found_folders.items()}

    for i, j in combinations(range(len(names)), 2):
        na, nb = names[i], names[j]
        sa, sb = srcs[na], srcs[nb]
        lb_a = _lb_num_from_folder(na, name_to_lb)
        lb_b = _lb_num_from_folder(nb, name_to_lb)
        _assert_no_self_pair(lb_a, lb_b, na, nb, run_id, date_iso)

        # Normalize pair-key ordering so (A, B) and (B, A) never coexist as
        # distinct rows (see migrate_observations.py, Task 2).
        if lb_a is not None and lb_b is not None and lb_a > lb_b:
            lb_a, lb_b = lb_b, lb_a
            na, nb = nb, na
            sa, sb = sb, sa

        corr = matrix[i][j]
        same_family = sa["family_id"] == sb["family_id"]

        # Secondary-match per-pair metrics (Tasks 3/4). Keyed by original folder
        # names in either order; absent for pairs the secondary pass skipped.
        sec_pairs = results.get("secondary_pairs", {}) or {}
        sec = sec_pairs.get(f"{na}|{nb}") or sec_pairs.get(f"{nb}|{na}") or {}
        windowed_frac = sec.get("windowed_frac")
        hiss_frac_v = sec.get("hiss_frac")
        hiss_median_v = sec.get("hiss_median")
        fp_score_v = sec.get("fp_score")
        fp_triplet_v = sec.get("fp_triplet_score")
        flaw_score_v = sec.get("flaw_match_score")
        flaw_n_a = sec.get("flaw_n_events_a")
        flaw_n_b = sec.get("flaw_n_events_b")
        spec_stationarity_v = sec.get("spec_stationarity")
        env_corr_v = sec.get("env_corr")

        # Banter/ASR (§3): its own results map, since it scores every pair, not
        # just the ones the secondary pass reached. Absent (-> NULL) whenever
        # asr.enabled was off for the run.
        banter_pairs = results.get("banter_pairs", {}) or {}
        bant = (banter_pairs.get(f"{na}|{nb}") or banter_pairs.get(f"{nb}|{na}") or {})
        banter_score_v = bant.get("banter_score")
        # n_a/n_b follow the ORIGINAL name order in the run JSON; after the
        # lb-order normalization above na/nb may have been swapped, so re-read
        # them by which key actually matched rather than assuming a/b.
        if banter_pairs.get(f"{na}|{nb}") is not None:
            banter_n_a, banter_n_b = bant.get("n_a"), bant.get("n_b")
        else:
            banter_n_a, banter_n_b = bant.get("n_b"), bant.get("n_a")
        nq_a = int(bool(sa["nyquist_capped"])) if sa.get("nyquist_capped") is not None else None
        nq_b = int(bool(sb["nyquist_capped"])) if sb.get("nyquist_capped") is not None else None

        # Check both directions; prefer a definitive answer
        says_same_ab, rel_ab = extract_lb_relationship(lb_a, lb_b) if lb_a and lb_b else (None, "")
        says_same_ba, rel_ba = extract_lb_relationship(lb_b, lb_a) if lb_a and lb_b else (None, "")
        if says_same_ab is not None:
            lb_says_same, lb_rel = says_same_ab, rel_ab
        elif says_same_ba is not None:
            lb_says_same, lb_rel = says_same_ba, rel_ba
        else:
            lb_says_same, lb_rel = None, ""

        conn.execute(
            """INSERT INTO pairs
               (run_id, concert_date, lb_a, lb_b, folder_a, folder_b,
                corr, tapematch_verdict, family_id_a, family_id_b,
                speed_ppm_a, speed_ppm_b, speed_kind_a, speed_kind_b,
                hf_ceiling_hz_a, hf_ceiling_hz_b, noise_floor_db_a, noise_floor_db_b,
                dc_asymmetry_a, dc_asymmetry_b, perf_dur_sec_a, perf_dur_sec_b,
                track_count_a, track_count_b, dominant_ext_a, dominant_ext_b,
                windowed_frac, hiss_frac, hiss_median, fp_score, fp_triplet_score,
                flaw_match_score, flaw_n_events_a, flaw_n_events_b, spec_stationarity,
                env_corr,
                banter_score, banter_score_rate, banter_n_utts_a, banter_n_utts_b,
                banter_n_matched, banter_offset_sec,
                nyquist_capped_a, nyquist_capped_b,
                lb_says_same, lb_relation_text, human_judgment, human_notes, run_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (run_id, date_iso, lb_a, lb_b, na, nb,
             corr, "same_family" if same_family else "different_family",
             sa["family_id"], sb["family_id"],
             sa["speed_ppm"], sb["speed_ppm"], sa["speed_kind"], sb["speed_kind"],
             sa["hf_ceiling_hz"], sb["hf_ceiling_hz"],
             sa["noise_floor_db"], sb["noise_floor_db"],
             sa["dc_asymmetry"], sb["dc_asymmetry"],
             sa["perf_dur_sec"], sb["perf_dur_sec"],
             sa["track_count"], sb["track_count"],
             _dominant_ext(root_dir / na), _dominant_ext(root_dir / nb),
             windowed_frac, hiss_frac_v, hiss_median_v, fp_score_v, fp_triplet_v,
             flaw_score_v, flaw_n_a, flaw_n_b, spec_stationarity_v,
             env_corr_v,
             banter_score_v, bant.get("score_rate"), banter_n_a, banter_n_b,
             bant.get("n_matched"), bant.get("offset_sec"),
             nq_a, nq_b,
             lb_says_same, lb_rel, None, None, run_at),
        )


def insert_transcripts(conn: sqlite3.Connection, run_id: str, date_iso: str,
                       results: dict, found_folders: dict[int, Path]) -> None:
    """Persist the run's banter/ASR utterances to the ``transcripts`` table.

    No-op when the run carried no ``transcripts`` payload (``asr.enabled``
    false, faster-whisper unavailable, or nothing cleared the confidence gate).

    Args:
        conn: Open observations.db connection.
        run_id: This run's id.
        date_iso: Concert date (DB format), stored on every row.
        results: The tapematch run JSON.
        found_folders: LB number -> staged folder, for the folder->LB mapping.
    """
    payload = results.get("transcripts") or {}
    if not payload:
        return
    name_to_lb: dict[str, int] = {p.name: n for n, p in found_folders.items()}
    rows = [
        (run_id, date_iso, _lb_num_from_folder(folder, name_to_lb), folder,
         u.get("t_start"), u.get("t_end"), u.get("text"),
         u.get("avg_logprob"), u.get("no_speech_prob"))
        for folder, utts in payload.items() for u in utts
    ]
    if not rows:
        return
    conn.executemany(
        """INSERT INTO transcripts
           (run_id, concert_date, lb, folder_name, t_start, t_end, text,
            avg_logprob, no_speech_prob)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        rows,
    )


def _lb_num_from_folder(folder_name: str, name_to_lb: dict[str, int] | None = None) -> int | None:
    """Return the LB number that *folder_name* belongs to.

    The session-level DB lookup (*name_to_lb*, built from ``found_folders``)
    is authoritative whenever it is supplied: a caller that passes a
    *name_to_lb* map is telling us every folder in this session is
    DB-resolved, so a miss against it is logged rather than silently
    papered over by the regex (BUG-277 -- the regex fallback used to agree
    with a wrong DB miss instead of flagging it). Falls back to
    ``extract_own_lb_number()`` -- which strips bracketed cross-reference
    segments (e.g. "1989-07-16 Bristol, CT [fixed LB-2204]-LB-10437-v") and
    takes the LAST remaining LB-NNNNN match -- only when no *name_to_lb* map
    is available at all (e.g. run_manual's DB-free sessions).
    """
    if name_to_lb is not None:
        if folder_name in name_to_lb:
            return name_to_lb[folder_name]
        log.warning(
            "_lb_num_from_folder: %r not in the session's DB-resolved name_to_lb "
            "map; falling back to folder-name regex", folder_name,
        )
    return extract_own_lb_number(folder_name)


# ── report writer ──────────────────────────────────────────────────────────────

def _build_commentary_audit(
    lb_numbers: list[int],
    found_folders: dict[int, Path],
    results: dict,
) -> str:
    """Return a markdown commentary-vs-tapematch audit block, or '' if nothing to report.

    For every pair of LBs that have a local page commentary which makes an explicit
    same/different claim, compare that claim against the tapematch family assignment
    and emit AGREES or DISAGREES.
    """
    if not results or "sources" not in results:
        return ""

    name_to_lb: dict[str, int] = {p.name: n for n, p in found_folders.items()}
    lb_family: dict[int, int] = {}
    for folder_name, info in results["sources"].items():
        lb_num = name_to_lb.get(folder_name)
        if lb_num is not None:
            lb_family[lb_num] = info["family_id"]

    rows: list[str] = []
    checked: set[tuple[int, int]] = set()
    for lb_a in lb_numbers:
        if lb_a not in found_folders:
            continue
        for lb_b in lb_numbers:
            if lb_b not in found_folders or lb_b == lb_a:
                continue
            key = (min(lb_a, lb_b), max(lb_a, lb_b))
            if key in checked:
                continue
            checked.add(key)
            lb_says_same, rel_text = extract_lb_relationship(lb_a, lb_b)
            if lb_says_same is None:
                lb_says_same, rel_text = extract_lb_relationship(lb_b, lb_a)
            if lb_says_same is None:
                continue
            fam_a = lb_family.get(lb_a)
            fam_b = lb_family.get(lb_b)
            tapematch_same = fam_a is not None and fam_b is not None and fam_a == fam_b
            if lb_says_same == 1 and tapematch_same:
                verdict = "AGREES"
            elif lb_says_same == 1 and not tapematch_same:
                verdict = "**DISAGREES** — commentary says same, tapematch says different family"
            elif lb_says_same == 0 and not tapematch_same:
                verdict = "AGREES"
            else:
                verdict = "**DISAGREES** — commentary says different, tapematch grouped together"
            snippet = rel_text[:120].replace("\n", " ").strip()
            if len(rel_text) > 120:
                snippet += "…"
            rows.append(f"| {_lb_tag(lb_a)} / {_lb_tag(lb_b)} | {verdict} | {snippet} |")

    if not rows:
        return ""
    lines = [
        "",
        "## Commentary vs tapematch audit",
        "",
        "| Pair | Verdict | Commentary snippet |",
        "|------|---------|-------------------|",
    ] + rows
    return "\n".join(lines)


def _lb_source_snippet(lb_num: int, max_len: int = 90) -> str:
    """Return a short first-line source description from the LB commentary."""
    text = extract_lb_commentary(lb_num)
    if text.startswith("*("):
        return ""
    # Trim at first newline or "> " lineage arrow, whichever comes first
    for sep in ("\n", " > ", " >,"):
        idx = text.find(sep)
        if 0 < idx < max_len:
            text = text[:idx]
            break
    text = text.strip().rstrip(",;")
    if len(text) > max_len:
        text = text[:max_len].rsplit(" ", 1)[0] + "…"
    return text


def build_report(date_iso: str, location: str, lb_numbers: list[int],
                 found_folders: dict[int, Path], tapematch_output: str,
                 results: dict | None = None,
                 extra_folders: list[Path] | None = None) -> str:
    extra_folders = extra_folders or []
    lines: list[str] = [
        f"# tapematch session — {date_iso} — {location}",
        f"*Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}*",
        "",
        "## Coverage",
        f"DB entries: **{len(lb_numbers)}** | Found on disk: **{len(found_folders)}**"
        + (f" | Manual (no LB): **{len(extra_folders)}**" if extra_folders else ""),
        "",
        "| LB | On disk | Rating | Timing | Source | Folder |",
        "|----|---------|--------|--------|--------|--------|",
    ]
    for n in lb_numbers:
        on_disk = "✓" if n in found_folders else "—"
        folder  = found_folders[n].name if n in found_folders else "*(not found)*"
        hdr     = extract_lb_header(n) if n in found_folders else {}
        rating  = hdr.get("rating", "")
        timing  = hdr.get("timing", "")
        snippet = _lb_source_snippet(n) if n in found_folders else ""
        lines.append(f"| {_lb_tag(n)} | {on_disk} | {rating} | {timing} | {snippet} | {folder} |")
    for ef in extra_folders:
        lines.append(f"| *(no LB)* | ✓ | | | | {ef.name} |")

    lines += ["", "## tapematch output", "```", tapematch_output.strip(), "```", "",
              "## LB page commentary"]

    for n in lb_numbers:
        if n not in found_folders:
            continue
        hdr    = extract_lb_header(n)
        rating = hdr.get("rating", "")
        timing = hdr.get("timing", "")
        meta   = (f" | rating: {rating}" if rating else "") + (f" | timing: {timing}" if timing else "")
        lines += ["", f"### {_lb_tag(n)}{meta}", extract_lb_commentary(n)]
    for ef in extra_folders:
        lines += ["", f"### {ef.name}", "*(no LB page — manual source)*"]

    report = "\n".join(lines)
    if results:
        report += _build_commentary_audit(lb_numbers, found_folders, results)
    return report


# ── main ───────────────────────────────────────────────────────────────────────

def suggest_dates(n: int = 20, min_entries: int = 3, max_entries: int = 5) -> None:
    """Print candidate concert dates: collected + paged + not yet analysed."""
    # LB numbers that have a local page
    paged = {
        int(m.group(1))
        for p in PAGES_DIR.glob("LB-*.html")
        if (m := re.search(r"LB-(\d+)\.html", p.name))
    }

    # Already-run dates from observations DB
    done: set[str] = set()
    if OBS_DB_PATH.exists():
        conn = open_obs_db()
        done = {r[0] for r in conn.execute("SELECT DISTINCT concert_date FROM runs").fetchall()}
        conn.close()

    # Query: dates where 3–5 entries are both in my_collection AND have a local page
    lb_conn = sqlite3.connect(str(DB_PATH))
    rows = lb_conn.execute("""
        SELECT e.date_str, e.location, GROUP_CONCAT(e.lb_number ORDER BY e.lb_number) as lbs
        FROM entries e
        JOIN my_collection mc ON e.lb_number = mc.lb_number
        GROUP BY e.date_str
        ORDER BY e.date_str
    """).fetchall()
    lb_conn.close()

    candidates = []
    for date_str, location, lbs_csv in rows:
        lbs = [int(x) for x in lbs_csv.split(",")]
        paged_lbs = [lb for lb in lbs if lb in paged]
        if min_entries <= len(paged_lbs) <= max_entries:
            try:
                d = parse_db_date(date_str)
                iso = d.strftime("%Y-%m-%d")
            except ValueError:
                continue
            if iso in done:
                continue
            candidates.append((iso, len(paged_lbs), location, paged_lbs))

    if not candidates:
        print("No candidates found.")
        return

    import random
    random.shuffle(candidates)
    print(f"{'Date':<12}  {'N':>2}  {'Location':<45}  LBs")
    print("-" * 90)
    for iso, cnt, loc, lbs in candidates[:n]:
        lb_str = ", ".join(f"LB-{lb:05d}" for lb in lbs)
        print(f"{iso:<12}  {cnt:>2}  {loc[:45]:<45}  {lb_str}")


def get_year_dates(year: str, min_entries: int = 2) -> list[tuple[str, int, str, list[int]]]:
    """Return collected+paged concert dates for a year, sorted chronologically.

    Returns list of (date_iso, n_paged_entries, location, lb_numbers).
    Only includes dates where at least min_entries LBs are both in
    my_collection and have a local HTML page.  Non-concert entries
    (studio, rehearsal, interview, radio, tv, etc.) are excluded.
    """
    paged = {
        int(m.group(1))
        for p in PAGES_DIR.glob("LB-*.html")
        if (m := re.search(r"LB-(\d+)\.html", p.name))
    }
    lb_conn = sqlite3.connect(str(DB_PATH))
    rows = lb_conn.execute("""
        SELECT e.date_str, e.location, GROUP_CONCAT(e.lb_number ORDER BY e.lb_number) as lbs
        FROM entries e
        JOIN my_collection mc ON e.lb_number = mc.lb_number
        WHERE e.lb_category = 'concert'
        GROUP BY e.date_str
        ORDER BY e.date_str
    """).fetchall()
    lb_conn.close()

    results = []
    for date_str, location, lbs_csv in rows:
        try:
            d = parse_db_date(date_str)
            iso = d.strftime("%Y-%m-%d")
        except ValueError:
            continue
        if not iso.startswith(year):
            continue
        lbs = [int(x) for x in lbs_csv.split(",")]
        paged_lbs = [lb for lb in lbs if lb in paged]
        if len(paged_lbs) >= min_entries:
            results.append((iso, len(paged_lbs), location, paged_lbs))
    return sorted(results, key=lambda x: x[0])


def get_all_dates(min_entries: int = 2) -> list[tuple[str, int, str, list[int]]]:
    """Return all collected+paged concert dates across every year, sorted chronologically."""
    paged = {
        int(m.group(1))
        for p in PAGES_DIR.glob("LB-*.html")
        if (m := re.search(r"LB-(\d+)\.html", p.name))
    }
    lb_conn = sqlite3.connect(str(DB_PATH))
    rows = lb_conn.execute("""
        SELECT e.date_str, e.location, GROUP_CONCAT(e.lb_number ORDER BY e.lb_number) as lbs
        FROM entries e
        JOIN my_collection mc ON e.lb_number = mc.lb_number
        WHERE e.lb_category = 'concert'
        GROUP BY e.date_str
        ORDER BY e.date_str
    """).fetchall()
    lb_conn.close()

    results = []
    for date_str, location, lbs_csv in rows:
        try:
            d = parse_db_date(date_str)
            iso = d.strftime("%Y-%m-%d")
        except ValueError:
            continue
        lbs = [int(x) for x in lbs_csv.split(",")]
        paged_lbs = [lb for lb in lbs if lb in paged]
        if len(paged_lbs) >= min_entries:
            results.append((iso, len(paged_lbs), location, paged_lbs))
    return sorted(results, key=lambda x: x[0])


def _decade_priority(date_iso: str) -> int:
    year = int(date_iso[:4])
    if 1990 <= year <= 1999:
        return 0
    if 2000 <= year <= 2009:
        return 1
    if 2010 <= year <= 2019:
        return 2
    if 2020 <= year <= 2029:
        return 3
    return 4


def _decade_label(date_iso: str) -> str:
    year = int(date_iso[:4])
    if 1990 <= year <= 1999:
        return "1990s"
    if 2000 <= year <= 2009:
        return "2000s"
    if 2010 <= year <= 2019:
        return "2010s"
    if 2020 <= year <= 2029:
        return "2020s"
    return "pre-1990"


def run_date(date_iso: str, dry_run: bool = False,
             no_tapematch: bool = False, report_only: bool = False,
             set_offset: str | None = None, allow_missing: bool = False) -> int:
    """Run a full tapematch session for one concert date.

    By default (allow_missing=False) the run is skipped with RC=3 if any
    non-excluded source is absent from disk.  Pass allow_missing=True (or
    --allow-missing on the CLI) to proceed with whatever is found.
    """
    run_id  = make_run_id()
    run_at  = datetime.now().isoformat()
    year    = date_iso[:4]
    print(f"=== tapematch session: {date_iso}  [{run_id}] ===")

    # 1. DB lookup
    print("\n[1] Querying DB …")
    location, lb_numbers = query_db(date_iso)
    if not lb_numbers:
        print(f"  No entries for {date_iso} ({iso_to_db_date(date_iso)})", file=sys.stderr)
        return 1
    print(f"  {len(lb_numbers)} entries — {location}")
    for n in lb_numbers:
        print(f"    {_lb_tag(n)}")

    # 2. Resolve paths
    print("\n[2] Resolving paths from my_collection …")
    found_folders, excluded = find_lb_folders(lb_numbers, year)
    truly_missing = [n for n in lb_numbers if n not in found_folders and n not in excluded]
    print(f"  Found {len(found_folders)}/{len(lb_numbers)}")
    for n, p in sorted(found_folders.items()):
        print(f"    {_lb_tag(n)}: {p}")
    if truly_missing:
        print(f"  Not found on disk: {', '.join(_lb_tag(n) for n in truly_missing)}")
    if truly_missing and not allow_missing:
        print(f"  [SKIP] {len(truly_missing)} source(s) missing from disk — "
              f"use --allow-missing to run anyway.")
        no_run_output = "(source(s) missing from disk — tapematch not run)"
        report_text = build_report(date_iso, location, lb_numbers, found_folders, no_run_output)
        report_text += (
            "\n\n## Status\n\n"
            f"**missing_sources** — {len(truly_missing)} of {len(lb_numbers)} DB entries "
            f"have no folder on disk: {', '.join(_lb_tag(n) for n in truly_missing)}. "
            "Re-run with --allow-missing to proceed with what's available, or delete this "
            "run's archive dir under data/tapematch/runs/ once the source(s) appear on disk "
            "to make --next/--year/--crawl pick the date up again.\n"
        )
        REPORT_PATH.write_text(report_text, encoding="utf-8")
        archive_run(run_id, date_iso, no_run_output + "\n", report_text, None)
        return 3
    if len(found_folders) < 2:
        print(f"  Only {len(found_folders)} folder(s) with audio found — "
              f"need ≥2 sources for tapematch.")
        no_run_output = "(insufficient sources — tapematch not run)"
        report_text = build_report(date_iso, location, lb_numbers, found_folders, no_run_output)
        report_text += (
            "\n\n## Status\n\n"
            f"**insufficient_sources** — only {len(found_folders)} of {len(lb_numbers)} "
            "DB entries have a locally analyzable recording (private/no-torrent and "
            "no-audio folders excluded). tapematch requires ≥2 sources to compare.\n"
        )
        REPORT_PATH.write_text(report_text, encoding="utf-8")
        archive_run(run_id, date_iso, no_run_output + "\n", report_text, None)
        return 2

    if dry_run:
        print("\n[DRY RUN] — stopping before clean/copy/run.")
        return 0

    # ── report-only: skip clean/copy/run ──────────────────────────────────────
    if report_only:
        json_path = SESSION_DIR / "last_results.json"
        log_text  = LOG_PATH.read_text() if LOG_PATH.exists() else "(no log found)"
        results   = json.loads(json_path.read_text()) if json_path.exists() else None
        print("\n[REPORT ONLY] — using existing last_run.log + last_results.json")
        report_text = build_report(date_iso, location, lb_numbers, found_folders,
                                   log_text, results)
        REPORT_PATH.write_text(report_text, encoding="utf-8")
        arch = archive_run(run_id, date_iso, log_text, report_text,
                           json_path if json_path.exists() else None)
        if results is not None:
            _log_to_obs_db(run_id, run_at, date_iso, location, lb_numbers,
                           found_folders, results, 0.0, arch)
        print(f"\nReport → {REPORT_PATH}")
        return 0

    # 3. Clean
    print(f"\n[3] Cleaning {EXAMPLES_DIR} …")
    clean_examples()

    # 4. Copy
    print(f"\n[4] Copying {len(found_folders)} folders to {EXAMPLES_DIR} …")
    copy_folders(found_folders)

    # 5. tapematch
    json_path = SESSION_DIR / "last_results.json"
    duration  = 0.0
    if no_tapematch:
        log_text = LOG_PATH.read_text() if LOG_PATH.exists() else "(tapematch skipped)"
        print("\n[5] tapematch skipped — reusing existing log")
    else:
        print("\n[5] Running tapematch …")
        json_path.unlink(missing_ok=True)  # clear stale results from any prior run
        log_text, duration = run_tapematch(json_path, set_offset=set_offset,
                                           concert_date=date_iso)
        LOG_PATH.write_text(log_text)

    # 6. Archive — load results first so build_report can include commentary audit
    print("\n[6] Archiving run …")
    results = json.loads(json_path.read_text()) if json_path.exists() else None
    report_text = build_report(date_iso, location, lb_numbers, found_folders,
                               log_text, results)
    arch = archive_run(run_id, date_iso, log_text, report_text,
                       json_path if json_path.exists() else None)
    print(f"  Archive → {arch}")

    # 7. Log to observations DB
    if results is not None:
        print("\n[7] Logging to observations.db …")
        _log_to_obs_db(run_id, run_at, date_iso, location, lb_numbers,
                       found_folders, results, duration, arch)
    else:
        print("\n[7] No results.json — skipping DB logging (tapematch may have been skipped)")

    # 8. Write report
    REPORT_PATH.write_text(report_text, encoding="utf-8")
    print(f"\nReport → {REPORT_PATH}")

    return 0


def year_run(year: str, min_entries: int = 2, dry_run: bool = False,
             allow_missing: bool = False) -> int:
    """Process all candidate dates for a year, skipping already-done ones.

    Each date is run as a fresh subprocess so that Python heap, page cache,
    and all OS resources are fully released between dates.  The parent process
    only orchestrates: build the todo list, spawn, wait, move on.

    Resumable: dates already recorded in observations.db are skipped.
    Ctrl+C cleanly aborts the loop; re-run with the same --year to continue.
    """
    dates = get_year_dates(year, min_entries)

    done: set[str] = set()
    if OBS_DB_PATH.exists():
        conn = open_obs_db()
        done = {r[0] for r in conn.execute("SELECT DISTINCT concert_date FROM runs").fetchall()}
        conn.close()

    # Also skip dates that already have a run folder in RUNS_DIR (catches runs whose
    # DB insert failed or partial runs that were archived but not logged).
    if RUNS_DIR.exists():
        for d in RUNS_DIR.iterdir():
            if d.is_dir():
                parts = d.name.split("_", 2)
                if len(parts) == 3:
                    done.add(parts[2])

    todo = [(iso, n, loc) for iso, n, loc, _ in dates if iso not in done]
    n_skip = len(dates) - len(todo)

    print(f"=== tapematch year run: {year} ===")
    print(f"  Dates with ≥{min_entries} collected+paged entries : {len(dates)}")
    print(f"  Already done (skipping)                          : {n_skip}")
    print(f"  To process                                       : {len(todo)}")

    if not todo:
        print("  Nothing to do.")
        return 0

    script = str(Path(__file__).resolve())

    for idx, (iso, n, loc) in enumerate(todo, 1):
        print(f"\n{'='*60}")
        print(f"  [{idx}/{len(todo)}]  {iso}  —  {loc[:50]}  ({n} entries)")
        print(f"{'='*60}")
        cmd = [str(VENV_PYTHON), script, iso]
        if dry_run:
            cmd.append("--dry-run")
        if allow_missing:
            cmd.append("--allow-missing")
        try:
            rc = _spawn(cmd)
            if rc == 2:
                print(f"  [SKIP] {iso}: only 1 source folder on disk")
            elif rc == 3:
                print(f"  [SKIP] {iso}: sources missing from disk")
            elif rc != 0:
                print(f"  [WARN] {iso}: run_date returned rc={rc} — continuing")
        except KeyboardInterrupt:
            print(f"\nInterrupted at {iso} (date {idx}/{len(todo)}).")
            print(f"Resume:  tapematch_session.py --year {year}")
            return 130

    print(f"\n=== Year {year}: processed {len(todo)} date(s). ===")
    return 0


def crawl_run(min_entries: int = 2, dry_run: bool = False,
              allow_missing: bool = False) -> int:
    """Process all unprocessed concert dates, prioritised 90s→00s→10s→20s→pre-1990.

    Resumable: dates already in observations.db are skipped.
    Ctrl+C cleanly aborts; re-run with --crawl to continue.
    """
    from collections import Counter

    all_dates = get_all_dates(min_entries)

    done: set[str] = set()
    if OBS_DB_PATH.exists():
        conn = open_obs_db()
        done = {r[0] for r in conn.execute("SELECT DISTINCT concert_date FROM runs").fetchall()}
        conn.close()

    if RUNS_DIR.exists():
        for d in RUNS_DIR.iterdir():
            if d.is_dir():
                parts = d.name.split("_", 2)
                if len(parts) == 3:
                    done.add(parts[2])

    todo = [(iso, n, loc) for iso, n, loc, _ in all_dates if iso not in done]
    todo.sort(key=lambda x: (_decade_priority(x[0]), x[0]))

    n_skip = len(all_dates) - len(todo)
    print(f"=== tapematch crawl run ===")
    print(f"  Total candidate dates  : {len(all_dates)}")
    print(f"  Already done (skipping): {n_skip}")
    print(f"  To process             : {len(todo)}")
    print(f"  Priority order         : 90s → 00s → 10s → 20s → pre-1990")

    decade_counts: Counter = Counter(_decade_label(iso) for iso, _, _ in todo)
    for label in ["1990s", "2000s", "2010s", "2020s", "pre-1990"]:
        if decade_counts[label]:
            print(f"    {label}: {decade_counts[label]}")

    if not todo:
        print("  Nothing to do.")
        return 0

    script = str(Path(__file__).resolve())

    for idx, (iso, n, loc) in enumerate(todo, 1):
        print(f"\n{'='*60}")
        print(f"  [{idx}/{len(todo)}]  {iso}  —  {loc[:50]}  ({n} entries)")
        print(f"{'='*60}")
        cmd = [str(VENV_PYTHON), script, iso]
        if dry_run:
            cmd.append("--dry-run")
        if allow_missing:
            cmd.append("--allow-missing")
        try:
            rc = _spawn(cmd)
            if rc == 2:
                print(f"  [SKIP] {iso}: only 1 source folder on disk")
            elif rc == 3:
                print(f"  [SKIP] {iso}: sources missing from disk")
            elif rc != 0:
                print(f"  [WARN] {iso}: run_date returned rc={rc} — continuing")
        except KeyboardInterrupt:
            print(f"\nInterrupted at {iso} (date {idx}/{len(todo)}).")
            print(f"Resume:  tapematch_session.py --crawl")
            return 130

    print(f"\n=== Crawl complete: processed {len(todo)} date(s). ===")
    return 0


RC_QUEUE_EMPTY = 75  # exit code: no unprocessed dates remain


def next_run(min_entries: int = 2, dry_run: bool = False,
             allow_missing: bool = False) -> int:
    """Process exactly one unprocessed concert date (highest priority) then exit.

    Returns RC_QUEUE_EMPTY (75) when nothing remains so the caller (run_crawl.sh)
    knows to stop.  Every other return code mirrors run_date().
    """
    all_dates = get_all_dates(min_entries)

    done: set[str] = set()
    if OBS_DB_PATH.exists():
        conn = open_obs_db()
        done = {r[0] for r in conn.execute("SELECT DISTINCT concert_date FROM runs").fetchall()}
        conn.close()

    if RUNS_DIR.exists():
        for d in RUNS_DIR.iterdir():
            if d.is_dir():
                parts = d.name.split("_", 2)
                if len(parts) == 3:
                    done.add(parts[2])

    todo = [(iso, n, loc) for iso, n, loc, _ in all_dates if iso not in done]
    todo.sort(key=lambda x: (_decade_priority(x[0]), x[0]))

    skip_dates: set[str] = set()
    if CRAWL_SKIP_PATH.exists():
        for line in CRAWL_SKIP_PATH.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                skip_dates.add(line)
    if skip_dates:
        before = len(todo)
        todo = [t for t in todo if t[0] not in skip_dates]
        skipped = before - len(todo)
        if skipped:
            print(f"=== tapematch --next: skipping {skipped} date(s) listed in {CRAWL_SKIP_PATH.name} ===")

    if not todo:
        print("=== tapematch --next: queue empty, nothing to do. ===")
        return RC_QUEUE_EMPTY

    iso, n, loc = todo[0]
    remaining = len(todo)
    print(f"=== tapematch --next: {iso}  —  {loc[:50]}  ({n} entries, {remaining} remaining) ===")
    CRAWL_DIR.mkdir(parents=True, exist_ok=True)
    CRAWL_LAST_ATTEMPT_PATH.write_text(iso + "\n")
    return run_date(iso, dry_run=dry_run, allow_missing=allow_missing)


def run_batch(queue_path: Path, dry_run: bool = False, no_tapematch: bool = False,
              report_only: bool = False, set_offset: str | None = None,
              allow_missing: bool = False) -> int:
    """Process a re-run queue file sequentially (see build_rerun_queue.py).

    Blank lines, lines starting with '#', and lines already marked with a
    trailing '# done <timestamp>' are skipped. For each remaining line, the
    first whitespace-delimited token is treated as a concert date (YYYY-MM-DD).
    On completion (any return code other than a KeyboardInterrupt), '# done
    <timestamp>' is appended to that line and the file is rewritten, so an
    interrupted batch is resumable by re-running with the same file.
    """
    lines = queue_path.read_text().splitlines()
    todo = [
        (idx, line.split()[0]) for idx, line in enumerate(lines)
        if line.strip() and not line.lstrip().startswith("#") and "# done" not in line
    ]

    print(f"=== tapematch batch run: {queue_path} ===")
    print(f"  {len(todo)} date(s) to process")

    script = str(Path(__file__).resolve())

    for n, (idx, date_iso) in enumerate(todo, 1):
        print(f"\n{'='*60}")
        print(f"  [{n}/{len(todo)}]  {date_iso}")
        print(f"{'='*60}")
        # Spawn a fresh subprocess per date so Python heap, page cache, and OS
        # resources are fully released between runs (mirrors year_run/crawl_run).
        cmd = [str(VENV_PYTHON), script, date_iso]
        if dry_run:
            cmd.append("--dry-run")
        if no_tapematch:
            cmd.append("--no-tapematch")
        if report_only:
            cmd.append("--report-only")
        if set_offset:
            cmd += ["--set-offset", set_offset]
        if allow_missing:
            cmd.append("--allow-missing")
        try:
            rc = _spawn(cmd)
        except KeyboardInterrupt:
            print(f"\nInterrupted at {date_iso} ({n}/{len(todo)}).")
            print(f"Resume:  tapematch_session.py --batch {queue_path}")
            return 130

        if rc == 2:
            print(f"  [SKIP] {date_iso}: only 1 source folder on disk")
        elif rc == 3:
            print(f"  [SKIP] {date_iso}: sources missing from disk")
        elif rc != 0:
            print(f"  [WARN] {date_iso}: run_date returned rc={rc} — continuing")

        if not dry_run:
            lines[idx] = lines[idx].rstrip() + f"  # done {datetime.now().isoformat()}"
            queue_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"\n=== Batch complete: {len(todo)} date(s) processed. ===")
    return 0


def run_manual(root_dir: Path, date_iso: str | None = None, location: str = "",
               set_offset: str | None = None) -> int:
    """Run a full tapematch session on an arbitrary folder without DB lookup or copying."""
    run_id = make_run_id()
    run_at = datetime.now().isoformat()
    if date_iso is None:
        date_iso = datetime.now().strftime("%Y-%m-%d")
    label = location or root_dir.name

    print(f"=== tapematch manual session: {root_dir}  [{run_id}] ===")

    if not root_dir.is_dir():
        print(f"Error: {root_dir} is not a directory", file=sys.stderr)
        return 1

    subfolders = sorted(d for d in root_dir.iterdir() if d.is_dir() and _has_audio(d))
    if len(subfolders) < 2:
        print(f"Need ≥2 subfolders with audio in {root_dir}", file=sys.stderr)
        return 1

    print(f"  Sources ({len(subfolders)}):")
    for sf in subfolders:
        print(f"    {sf.name}")

    # Split subfolders into LB-numbered and anonymous
    found_folders: dict[int, Path] = {}
    extra_folders: list[Path] = []
    for sf in subfolders:
        lb_num = _lb_num_from_folder(sf.name)
        if lb_num is not None:
            found_folders[lb_num] = sf
        else:
            extra_folders.append(sf)
    lb_numbers = sorted(found_folders.keys())

    # Run tapematch
    json_path = SESSION_DIR / "last_results.json"
    json_path.unlink(missing_ok=True)
    print("\n[5] Running tapematch …")
    log_text, duration = run_tapematch(json_path, root_dir=root_dir, set_offset=set_offset,
                                       concert_date=date_iso)
    LOG_PATH.write_text(log_text)
    print(log_text)

    # Archive
    print("\n[6] Archiving run …")
    results = json.loads(json_path.read_text()) if json_path.exists() else None
    report_text = build_report(date_iso, label, lb_numbers, found_folders, log_text, results,
                               extra_folders=extra_folders)
    arch = archive_run(run_id, date_iso, log_text, report_text,
                       json_path if json_path.exists() else None)
    print(f"  Archive → {arch}")

    # Log to observations.db
    if results is not None:
        print("\n[7] Logging to observations.db …")
        _log_to_obs_db(run_id, run_at, date_iso, label, lb_numbers, found_folders,
                       results, duration, arch, root_dir=root_dir)
    else:
        print("\n[7] No results.json — skipping DB logging")

    REPORT_PATH.write_text(report_text, encoding="utf-8")
    print(f"\nReport → {REPORT_PATH}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run a full tapematch analysis session for a concert date")
    ap.add_argument("date", nargs="?", help="Concert date YYYY-MM-DD  (e.g. 1995-07-08)")
    ap.add_argument("--suggest", action="store_true",
                    help="List candidate dates (3–5 collected+paged entries, not yet analysed)")
    ap.add_argument("--suggest-n", type=int, default=20, metavar="N",
                    help="How many candidates to show with --suggest (default 20)")
    ap.add_argument("--year", metavar="YYYY",
                    help="Process all candidate dates for a year, skipping already-done ones")
    ap.add_argument("--crawl", action="store_true",
                    help="Process all unprocessed dates across every year, "
                         "prioritised 90s→00s→10s→20s→pre-1990; resumable")
    ap.add_argument("--next", action="store_true",
                    help="Process exactly one unprocessed date (highest priority) then exit; "
                         "exits 75 when the queue is empty (used by run_crawl.sh loop)")
    ap.add_argument("--min-entries", type=int, default=2, metavar="N",
                    help="Minimum collected+paged entries per date for --year/--crawl (default 2)")
    ap.add_argument("--dry-run",     action="store_true",
                    help="Show what would be done without cleaning/copying/running")
    ap.add_argument("--no-tapematch", action="store_true",
                    help="Skip the tapematch run (still cleans and copies folders)")
    ap.add_argument("--report-only", action="store_true",
                    help="Skip clean/copy/run; regenerate report+DB from existing last_run.log/results.json")
    ap.add_argument("--set-offset", default=None, metavar="HH:MM:SS",
                    help="clip all sources to start at this offset before analysis "
                         "(HH:MM:SS or decimal seconds); use for co-headline shows where "
                         "the target set starts mid-recording (e.g. '1:30:00')")
    ap.add_argument("--batch", default=None, type=Path, metavar="FILE",
                    help="Process dates from a re-run queue file sequentially "
                         "(see build_rerun_queue.py); resumable across interruptions")
    ap.add_argument("--manual-dir", default=None, metavar="DIR",
                    help="Run on this folder directly, skipping DB lookup and copy steps")
    ap.add_argument("--label", default="", metavar="LABEL",
                    help="Location/label for --manual-dir run (used in report; defaults to folder name)")
    ap.add_argument("--allow-missing", action="store_true",
                    help="Run even if some sources are absent from disk (default: skip such dates)")
    args = ap.parse_args(argv)

    if args.suggest:
        suggest_dates(n=args.suggest_n)
        return 0

    if args.year:
        return year_run(args.year, args.min_entries, dry_run=args.dry_run,
                        allow_missing=args.allow_missing)

    if args.crawl:
        return crawl_run(args.min_entries, dry_run=args.dry_run,
                         allow_missing=args.allow_missing)

    if args.next:
        return next_run(args.min_entries, dry_run=args.dry_run,
                        allow_missing=args.allow_missing)

    if args.batch:
        return run_batch(args.batch, dry_run=args.dry_run,
                         no_tapematch=args.no_tapematch,
                         report_only=args.report_only,
                         set_offset=args.set_offset,
                         allow_missing=args.allow_missing)

    if args.manual_dir:
        return run_manual(Path(args.manual_dir),
                          date_iso=args.date,
                          location=args.label,
                          set_offset=args.set_offset)

    if not args.date:
        ap.error("date is required unless --suggest, --year, --crawl, --batch, or --manual-dir is used")

    return run_date(args.date,
                    dry_run=args.dry_run,
                    no_tapematch=args.no_tapematch,
                    report_only=args.report_only,
                    set_offset=args.set_offset,
                    allow_missing=args.allow_missing)


def _log_to_obs_db(run_id: str, run_at: str, date_iso: str, location: str,
                   lb_numbers: list[int], found_folders: dict[int, Path],
                   results: dict, duration: float, arch: Path,
                   root_dir: Path = EXAMPLES_DIR) -> None:
    run_cfg = results.get("config", {}) or {}
    cfg_json = json.dumps(run_cfg)
    cal_hash = calibration.calibration_hash(run_cfg) if run_cfg else None

    conn = open_obs_db()
    try:
        insert_run(
            conn, run_id, date_iso, location,
            n_db=len(lb_numbers),
            n_found=len(found_folders),
            n_ran=len(results["sources"]),
            n_families=results["n_families"],
            config_json=cfg_json,
            calibration_hash=cal_hash,
            archive_dir=str(arch),
            run_at=run_at,
            duration_sec=duration,
        )
        insert_sources(conn, run_id, date_iso, results, found_folders, run_at, root_dir=root_dir)
        insert_pairs(conn, run_id, date_iso, results, found_folders, run_at, root_dir=root_dir)
        # §3 banter/ASR: no-op unless the run carried transcripts (asr.enabled).
        insert_transcripts(conn, run_id, date_iso, results, found_folders)
        # TODO-200: populate emb_score/emb_score_global so addon_links.rule_d fires
        # live. No-op unless rule_d.enabled AND rule_d.live_embed; any failure leaves
        # emb NULL (Rule D abstains). Runs before commit, same transaction.
        emb_live.populate_live_emb_scores(
            conn, run_id, date_iso,
            emb_live.sources_from_results(results, found_folders))
        conn.commit()
        n_pairs = len(results["correlation_matrix"]["names"])
        n_pairs = n_pairs * (n_pairs - 1) // 2
        print(f"  Logged: 1 run, {len(results['sources'])} sources, {n_pairs} pairs")
        # TODO-388: score the pairs LB calls the same and this run split. The run is
        # already committed; a failure here must never cost it.
        drift_cfg = run_cfg.get("drift_links") or {}
        if drift_cfg.get("enabled"):
            try:
                n_drift = drift_links.measure_run(
                    conn, run_id, date_iso, found_folders,
                    gaps=bool(drift_cfg.get("search_gaps")),
                    weak_bars=drift_cfg if drift_cfg.get("split_by_crowd") else None)
                conn.commit()
                print(f"  Drift matcher: {n_drift} pair(s) scored")
            except Exception as exc:  # noqa: BLE001
                conn.rollback()
                print(f"  Warning: drift matcher failed: {exc!r}")
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
