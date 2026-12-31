"""Sync TapeMatch family clustering from tools/tapematch/observations.db.

Ingests the offline TapeMatch CLI's per-show family detection results into
the main app DB (``recording_families`` / ``tapematch_family_meta``) so the
Library screen's recording lens can read ``fam`` / ``fam_label`` / ``fam_conf``
/ ``fam_by`` per recording with no clustering logic of its own. See
instructions/design_handoff_unified_library/07-tapematch-backend-integration.md
for the full design.
"""
import json
import logging
import re
import sqlite3
import time
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path

from backend.db import get_connection, init_db
from backend.dossier_fields import members_rig_conflict
from backend.paths import TAPEMATCH_RUNS_DIR, TOOLS_DIR
from backend.tapematch_autoflag import (
    RIG_RULE,
    VERDICT_ATTENTION,
    VERDICT_CLEAR,
    compute_triage,
)
from backend.taper_attribution import tapers_over_lb_links

log = logging.getLogger(__name__)

DEFAULT_OBSERVATIONS_DB_PATH = TOOLS_DIR / "tapematch" / "observations.db"

_OPEN_RETRY_ATTEMPTS = 3
_OPEN_RETRY_BACKOFF_SEC = 1.0

_VERDICT_LINE_RE = re.compile(r"^## Verdict:\s*(?P<text>.+)$", re.MULTILINE)

# TODO-210(a): one-time confidence bump when a family's members corroborate
# via matching Concert Ranker quality scores (see _has_quality_match).
_QUALITY_MATCH_BUMP = 0.05
_QUALITY_MATCH_TOL = 0.5

_TAPEMATCH_PKG_DIR = str(TOOLS_DIR / "tapematch")
_SHIPPED_CONFIG_PATH = TOOLS_DIR / "tapematch" / "config.yaml"


def current_calibration_hash(config_path: Path = _SHIPPED_CONFIG_PATH) -> "str | None":
    """TODO-333(4): the calibration hash of the shipped ``config.yaml``.

    Used to flag a family's stored ``tapematch_family_meta.calibration_hash``
    (the calibration that actually produced its verdict) as stale in the GUI
    when it no longer matches what would run today. Best-effort: returns None
    (never raises) if config.yaml is missing/unparseable or the tapematch
    package can't be imported, same fallback posture as other optional
    tapematch integrations (see backend.bobtalk._resolve_ingest_paths).

    Args:
        config_path: Path to the config.yaml to hash. Defaults to the shipped
            ``tools/tapematch/config.yaml``; overridable for tests.

    Returns:
        The 12-hex-char calibration hash, or None if it couldn't be computed.
    """
    import sys

    import yaml

    if _TAPEMATCH_PKG_DIR not in sys.path:
        sys.path.insert(0, _TAPEMATCH_PKG_DIR)
    try:
        from tapematch.calibration import calibration_hash as _calibration_hash
    except ImportError:
        log.warning("current_calibration_hash: tapematch package unavailable", exc_info=True)
        return None

    try:
        with open(config_path, encoding="utf-8") as fh:
            cfg = yaml.safe_load(fh) or {}
    except OSError:
        log.warning("current_calibration_hash: could not read %s", config_path, exc_info=True)
        return None

    try:
        return _calibration_hash(cfg)
    except Exception:
        log.warning("current_calibration_hash: hashing failed", exc_info=True)
        return None


def _resolve_run_dir(obs_conn: sqlite3.Connection, run_id: str, concert_date: str) -> Path:
    """Best-effort path to a tapematch run's archive directory.

    observations.db's stored ``archive_dir`` can be stale for older rows
    (predates a tools/tapematch/runs/ -> data/tapematch/runs/ relocation),
    so fall back to the current ``<run_id>_<concert_date>`` directory-naming
    convention when the stored path doesn't exist on disk.
    """
    row = obs_conn.execute(
        "SELECT archive_dir FROM runs WHERE run_id = ?", (run_id,)
    ).fetchone()
    if row and row["archive_dir"]:
        candidate = Path(row["archive_dir"])
        if candidate.exists():
            return candidate
    return TAPEMATCH_RUNS_DIR / f"{run_id}_{concert_date}"


def _parse_verdict(analysis_md_text: str) -> "tuple[bool, str | None]":
    """Parse an analysis.md's ``## Verdict:`` line for a needs-review flag + reason.

    Per tools/tapematch/ANALYSIS_WRITER_PROMPT.md the canonical flagged form is
    ``<N> recordings — <M> families — result needs review — <reason>``, but the
    written corpus also contains ``needs review: <reason>`` and
    ``needs review (<reason>)`` variants (the pre-2026-07-16 parser dropped
    those reasons, leaving NULL review_reason — the TODO-242 tooltip gap).
    All three delimiters are accepted; a bare ``needs review`` with no trailing
    reason yields ``(True, None)``. Returns ``(False, None)`` if there's no
    Verdict line or it doesn't flag review (e.g. "result looks correct" /
    "all sources confirmed different").
    """
    m = _VERDICT_LINE_RE.search(analysis_md_text)
    if not m:
        return False, None
    text = m.group("text")
    pos = text.lower().find("needs review")
    if pos < 0:
        return False, None
    rest = text[pos + len("needs review"):].strip()
    reason: str | None = None
    if rest.startswith("—"):
        reason = rest.lstrip("—").strip() or None
    elif rest.startswith(":"):
        reason = rest[1:].strip() or None
    elif rest.startswith("("):
        m2 = re.match(r"\((?P<r>.+)\)\s*$", rest, re.DOTALL)
        reason = (m2.group("r") if m2 else rest.strip("() ")).strip() or None
    return True, reason


def _read_review_flag(run_dir: Path) -> "tuple[bool, str | None]":
    """Read run_dir/analysis.md (if present) and parse its needs-review verdict."""
    analysis_path = run_dir / "analysis.md"
    if not analysis_path.exists():
        return False, None
    try:
        text = analysis_path.read_text(encoding="utf-8")
    except OSError:
        log.warning("Could not read %s for review-flag parsing", analysis_path)
        return False, None
    return _parse_verdict(text)


def _open_observations_db(observations_db_path: "Path | str") -> sqlite3.Connection:
    """Open observations.db read-only, retrying briefly if it's write-locked.

    The tapematch CLI may hold a write lock mid-run; retry a few times before
    failing with a message the caller can surface to the user, rather than
    raising a bare ``sqlite3.OperationalError``.
    """
    uri = f"file:{Path(observations_db_path)}?mode=ro"
    last_err: sqlite3.OperationalError | None = None
    for attempt in range(_OPEN_RETRY_ATTEMPTS):
        try:
            conn = sqlite3.connect(uri, uri=True, timeout=5)
            conn.row_factory = sqlite3.Row
            # Force the connection open / readable now, not lazily on first query.
            conn.execute("SELECT 1")
            return conn
        except sqlite3.OperationalError as e:
            last_err = e
            if attempt < _OPEN_RETRY_ATTEMPTS - 1:
                time.sleep(_OPEN_RETRY_BACKOFF_SEC * (attempt + 1))
    raise RuntimeError(
        "Could not open tapematch observations.db (it may be locked by an "
        "in-progress tapematch run). Try the sync again in a moment."
    ) from last_err


def _pick_best_run(obs_conn: sqlite3.Connection) -> dict[str, str]:
    """Return {concert_date: run_id} for the best run per date.

    Best = highest n_sources_ran, ties broken by latest run_id. A later
    timestamp is not always an improvement (a partial rerun can score lower),
    so n_sources_ran is the primary signal.
    """
    best: dict[str, tuple[int, str]] = {}
    for row in obs_conn.execute(
        "SELECT run_id, concert_date, n_sources_ran FROM runs"
    ):
        date = row["concert_date"]
        n_ran = row["n_sources_ran"] or 0
        run_id = row["run_id"]
        current = best.get(date)
        if current is None or (n_ran, run_id) > current:
            best[date] = (n_ran, run_id)
    return {date: run_id for date, (_, run_id) in best.items()}


def sync_tapematch_families(
    db_path=None,
    observations_db_path: "Path | str | None" = None,
) -> dict:
    """Ingest TapeMatch family clusters into the main DB.

    Args:
        db_path: Main app DB path, or None for the default.
        observations_db_path: Path to tapematch's observations.db, or None
            for the default location under tools/tapematch/.

    Returns:
        Stats dict: ``{dates_processed, families_written, recordings_linked,
        errors}``.
    """
    observations_db_path = observations_db_path or DEFAULT_OBSERVATIONS_DB_PATH
    if not Path(observations_db_path).exists():
        raise FileNotFoundError(f"observations.db not found: {observations_db_path}")

    # Standalone CLI runs (no Flask backend up) never go through app.py's
    # startup init_db() call, so the review_flag/review_reason migration
    # (and any other pending schema migration) wouldn't otherwise apply.
    init_db(db_path)

    obs_conn = _open_observations_db(observations_db_path)
    conn = get_connection(db_path)
    abs_scores_by_lb = _load_latest_abs_scores(conn)

    stats = {
        "dates_processed": 0,
        "families_written": 0,
        "recordings_linked": 0,
        "errors": [],
    }

    try:
        best_run_by_date = _pick_best_run(obs_conn)
        stated_tapers = tapers_over_lb_links(conn)
        # Machine triage for every date, including the ones with no analysis.md
        # to parse a human verdict out of.  Computed in bulk (one pass over
        # sources/pairs) rather than per date inside the loop.
        triage_by_date = compute_triage(obs_conn, best_run_by_date)

        for concert_date, run_id in best_run_by_date.items():
            try:
                _sync_one_date(obs_conn, conn, concert_date, run_id, stats,
                               abs_scores_by_lb, triage_by_date, stated_tapers)
                stats["dates_processed"] += 1
            except Exception as e:  # noqa: BLE001 — one bad date shouldn't abort the rest
                log.exception("tapematch sync failed for %s (run %s)", concert_date, run_id)
                stats["errors"].append(f"{concert_date} ({run_id}): {e}")
    finally:
        obs_conn.close()

    return stats


def refresh_derived_after_sync(
    db_path: str | None = None, trigger_source: str = "tapematch_sync",
) -> dict:
    """Re-run the derived steps that read ``recording_families``: tapers, then picks.

    Taper propagation walks families and picks score "best transfer in its
    family", so both go stale on every family sync (BUG-345). Each step is
    recorded in ``refresh_step_runs`` like a ``/api/derived/recompute`` run; a
    failed taper step stops the chain rather than scoring picks on stale
    attributions.

    Args:
        db_path: Main app DB path, or None for the default.
        trigger_source: ``refresh_step_runs.trigger_source`` for both rows.

    Returns:
        ``{step_id: stats dict | "error"}`` for each step attempted.
    """
    from backend import config_version
    from backend.db import record_step_run
    from tools import attribute_tapers, compute_show_picks

    out: dict = {}
    for step_id, func in (
        ("attribute_tapers", attribute_tapers.run),
        ("compute_show_picks", compute_show_picks.run),
    ):
        started_at = time.strftime("%Y-%m-%d %H:%M:%S")
        try:
            result = func(db_path=db_path)
        except Exception:  # noqa: BLE001 — record the failure, don't mask the sync's result
            log.exception("post-sync %s failed", step_id)
            record_step_run(step_id, status="error", started_at=started_at,
                            trigger_source=trigger_source, db_path=db_path)
            out[step_id] = "error"
            break
        record_step_run(step_id, status="ok", started_at=started_at,
                        counters=result if isinstance(result, dict) else None,
                        trigger_source=trigger_source, db_path=db_path)
        config_version.stamp_for_step(step_id, db_path)
        out[step_id] = result
    return out


def _load_latest_abs_scores(conn: sqlite3.Connection) -> "dict[int, tuple[int, float, str]]":
    """Return ``{lb_number: (scan_id, abs_score, abs_grade)}`` from each lb's
    own most recent scored scan.

    ``abs_score``/``abs_grade`` are feature-detected via ``PRAGMA table_info``
    (same idiom as ``backend.db._load_latest_abs_grades``) since they're added
    by Concert Ranker's ``ensure_schema`` migration, not this app's base
    schema — a DB that has never run Concert Ranker doesn't have them yet, so
    the quality-match confidence bump (TODO-210a) degrades silently to a
    no-op when they're absent.

    Unlike ``_load_latest_abs_grades`` (one global ``MAX(scan_id)`` for the
    whole library), this picks each lb_number's own newest scored scan
    independently, since different recordings can have last been scanned in
    different scan runs.
    """
    cols = {r[1] for r in conn.execute("PRAGMA table_info(quality_recording_scores)")}
    if "abs_score" not in cols or "abs_grade" not in cols:
        return {}
    rows = conn.execute(
        "SELECT lb_number, scan_id, abs_score, abs_grade FROM quality_recording_scores "
        "WHERE abs_score IS NOT NULL AND abs_grade IS NOT NULL "
        "ORDER BY lb_number, scan_id DESC"
    ).fetchall()
    out: dict[int, tuple[int, float, str]] = {}
    for row in rows:
        lb_number = row["lb_number"]
        if lb_number not in out:
            out[lb_number] = (row["scan_id"], row["abs_score"], row["abs_grade"])
    return out


def _has_quality_match(
    lb_numbers: "list[int]",
    abs_scores_by_lb: "dict[int, tuple[int, float, str]]",
) -> bool:
    """Whether any pair of ``lb_numbers`` corroborates via matching quality scores.

    A match requires both lb_numbers' most-recent-scan rows to come from the
    SAME ``scan_id`` (``abs_score`` isn't comparable across different scan
    configs), an absolute ``abs_score`` difference within
    ``_QUALITY_MATCH_TOL``, and the same leading grade letter (e.g. "B+" and
    "B-" both match on "B"). Per TODO-210's investigation, abs_score equality
    alone is too noisy library-wide to surface brand-new families, but is a
    good corroborating signal for a family TapeMatch has already acoustically
    matched.

    Args:
        lb_numbers: A family's member lb_numbers.
        abs_scores_by_lb: Output of ``_load_latest_abs_scores``.

    Returns:
        True if any member pair matches.
    """
    present = [abs_scores_by_lb[lb] for lb in lb_numbers if lb in abs_scores_by_lb]
    for i in range(len(present)):
        scan_a, score_a, grade_a = present[i]
        for j in range(i + 1, len(present)):
            scan_b, score_b, grade_b = present[j]
            if scan_a != scan_b:
                continue
            if not grade_a or not grade_b:
                continue
            if grade_a[0] != grade_b[0]:
                continue
            if abs(score_a - score_b) <= _QUALITY_MATCH_TOL:
                return True
    return False


def _human_cannot_links(
    obs_conn: sqlite3.Connection, concert_date: str,
) -> "set[frozenset[int]]":
    """Return the LB pairs a curator judged ``confirmed_different`` on this date.

    Judgments live on per-run ``pairs`` rows, so every run of the date is read
    and the latest judged run wins per pair: a judgment made against an older
    run survives a re-run, and a later ``confirmed_same`` (or any other value)
    on the same pair retracts it.

    Args:
        obs_conn: Open observations.db connection.
        concert_date: ``YYYY-MM-DD``.

    Returns:
        Unordered ``{lb_a, lb_b}`` pairs that must not share a family.
    """
    pair_cols = {r[1] for r in obs_conn.execute("PRAGMA table_info(pairs)").fetchall()}
    if "human_judgment" not in pair_cols:
        return set()
    latest: dict[frozenset[int], str] = {}
    for row in obs_conn.execute(
        "SELECT lb_a, lb_b, human_judgment FROM pairs "
        "WHERE concert_date = ? AND human_judgment IS NOT NULL "
        "AND lb_a IS NOT NULL AND lb_b IS NOT NULL ORDER BY run_id",
        (concert_date,),
    ):
        latest[frozenset((row["lb_a"], row["lb_b"]))] = row["human_judgment"]
    return {pair for pair, j in latest.items() if j == "confirmed_different" and len(pair) == 2}


@lru_cache(maxsize=4)
def _read_drift_block(config_path: Path, mtime_ns: int) -> "dict | None":
    """The ``drift_links`` block of one version of config.yaml, None when unreadable."""
    import yaml

    try:
        with open(config_path, encoding="utf-8") as fh:
            return (yaml.safe_load(fh) or {}).get("drift_links") or {}
    except (OSError, yaml.YAMLError):
        log.warning("tapematch sync: could not read %s", config_path, exc_info=True)
        return None


def _drift_block(config_path: Path) -> "dict | None":
    """The ``drift_links`` settings, parsed again only when the file changed.

    A sync asks for them several times per date; parsing each time took half of it.
    """
    try:
        mtime_ns = Path(config_path).stat().st_mtime_ns
    except OSError:
        log.warning("tapematch sync: could not read %s", config_path, exc_info=True)
        return None
    return _read_drift_block(Path(config_path), mtime_ns)


def _split_crowd_share(config_path: Path = _SHIPPED_CONFIG_PATH) -> "float | None":
    """``drift_links.split_max_crowd_share`` from config.yaml, None when splitting is off."""
    block = _drift_block(config_path)
    if block is None:
        return None
    if not block.get("enabled") or not block.get("split_by_crowd"):
        return None
    return float(block["split_max_crowd_share"])


def _crowd_cannot_links(
    obs_conn: sqlite3.Connection, concert_date: str, run_id: str,
    tapers: "Mapping[int, str] | None" = None,
) -> "set[frozenset[int]]":
    """Return pairs whose applause shows two microphones in one hall (BUG-424).

    Two tapers hear the same loudspeakers, so their music correlates and a run can
    merge them; the people clapping around each of them differ. A pair counts when
    ``drift_scores`` has its music at ``min_median`` or more and its applause below
    ``split_max_crowd_share`` of that, or when not even its music reaches
    ``min_median`` and LB's text credits the two to different tapers (tj, 2026-12-29).
    LB calling the pair the same, a curator's
    ``confirmed_same`` or a run correlation of 0.5 or more overrules it.

    Args:
        obs_conn: Open observations.db connection.
        concert_date: ``YYYY-MM-DD``.
        run_id: The date's chosen run.
        tapers: Output of :func:`tapers_over_lb_links`; None skips the second rule.

    Returns:
        Unordered ``{lb_a, lb_b}`` pairs that must not share a family.
    """
    bars, max_share = _drift_bars(), _split_crowd_share()
    if bars is None or max_share is None or not _has_drift_scores(obs_conn):
        return set()
    apart = {frozenset((r["lb_a"], r["lb_b"])) for r in obs_conn.execute(
        "SELECT lb_a, lb_b FROM drift_scores WHERE concert_date = ? "
        "AND median >= ? AND crowd_share < ?", (concert_date, bars[0], max_share))}
    if tapers:
        apart |= {frozenset((r["lb_a"], r["lb_b"])) for r in obs_conn.execute(
            "SELECT lb_a, lb_b FROM drift_scores WHERE concert_date = ? AND median < ?",
            (concert_date, bars[0]))
            if r["lb_a"] in tapers and r["lb_b"] in tapers
            and tapers[r["lb_a"]] != tapers[r["lb_b"]]}
    if not apart:
        return apart
    judged = ("human_judgment" if "human_judgment" in
              {r[1] for r in obs_conn.execute("PRAGMA table_info(pairs)")} else "NULL")
    return apart - {frozenset((r["lb_a"], r["lb_b"])) for r in obs_conn.execute(
        f"SELECT lb_a, lb_b FROM pairs WHERE concert_date = ? AND (lb_says_same = 1 "  # noqa: S608
        f"OR {judged} = 'confirmed_same' OR (run_id = ? AND corr >= 0.5))",
        (concert_date, run_id))}


def _split_cannot_links(
    obs_conn: sqlite3.Connection,
    run_id: str,
    members_by_family: "dict[int, list[int]]",
    cannot: "set[frozenset[int]]",
) -> "dict[int, list[int]]":
    """Re-cluster only the families that hold a cannot-link pair.

    Within such a family the run's ``same_family`` edges are re-unioned
    strongest-corr first, skipping any union that would put a cannot-link pair
    in one component. Families without a violation, and every edge leaving a
    family, are untouched, so this can only split, never merge.

    Args:
        obs_conn: Open observations.db connection.
        run_id: The date's chosen run.
        members_by_family: ``{tapematch family_id: [lb, ...]}`` from the run.
        cannot: Pairs from :func:`_human_cannot_links` and :func:`_crowd_cannot_links`.

    Returns:
        A new membership map; split-off pieces get fresh ids above the run's max.
    """
    out = {fam: list(lbs) for fam, lbs in members_by_family.items()}
    next_id = max(out, default=0) + 1
    for fam, lbs in members_by_family.items():
        members = set(lbs)
        if not any(pair <= members for pair in cannot):
            continue
        parent = {lb: lb for lb in members}

        def find(x: int, parent: dict[int, int] = parent) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        edges = obs_conn.execute(
            "SELECT lb_a, lb_b, corr FROM pairs WHERE run_id = ? "
            "AND tapematch_verdict = 'same_family'",
            (run_id,),
        ).fetchall()
        edges = sorted(
            (e for e in edges if e["lb_a"] in members and e["lb_b"] in members),
            key=lambda e: -(e["corr"] or 0.0),
        )
        for e in edges:
            ra, rb = find(e["lb_a"]), find(e["lb_b"])
            if ra == rb:
                continue
            comp_a = {lb for lb in members if find(lb) == ra}
            comp_b = {lb for lb in members if find(lb) == rb}
            if any(frozenset((a, b)) in cannot for a in comp_a for b in comp_b):
                continue
            parent[rb] = ra
        pieces: dict[int, list[int]] = {}
        for lb in sorted(members):
            pieces.setdefault(find(lb), []).append(lb)
        ordered = sorted(pieces.values(), key=lambda p: (-len(p), p[0]))
        out[fam] = ordered[0]
        for piece in ordered[1:]:
            out[next_id] = piece
            next_id += 1
        log.info("tapematch sync: run %s family %s split by cannot-link pairs -> %s",
                 run_id, fam, ordered)
    return out


def _drift_bars(config_path: Path = _SHIPPED_CONFIG_PATH) -> "tuple[float, float, float | None] | None":
    """``(min_median, min_crowd_share, silent_min_median)`` from config.yaml, None when off.

    The last is None unless ``join_silent`` is on.
    """
    block = _drift_block(config_path)
    if block is None:
        return None
    if not block.get("enabled"):
        return None
    return (float(block["min_median"]), float(block["min_crowd_share"]),
            float(block["silent_min_median"]) if block.get("join_silent") else None)


def _confirmed_tapers(
    conn: sqlite3.Connection, members_by_family: "dict[int, list[int]]",
) -> "dict[int, str]":
    """``{lb_number: taper}`` of these recordings, confirmed and undisputed credits only."""
    lbs = [lb for members in members_by_family.values() for lb in members]
    return {r[0]: r[1] for r in conn.execute(
        "SELECT lb_number, taper_normalised FROM taper_attributions "
        "WHERE confidence = 'confirmed' AND conflict = 0 "
        f"AND lb_number IN ({','.join('?' * len(lbs))})", lbs)}  # noqa: S608 — placeholders


def _has_drift_scores(obs_conn: sqlite3.Connection) -> bool:
    """Whether tools/tapematch/drift_links.py has stored any scores in this database."""
    return obs_conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'drift_scores'"
    ).fetchone() is not None


def _join_drift_links(
    obs_conn: sqlite3.Connection,
    concert_date: str,
    run_id: str,
    members_by_family: "dict[int, list[int]]",
    cannot: "set[frozenset[int]]",
    tapers: "dict[int, str]",
) -> "tuple[dict[int, list[int]], list[tuple[int, int, float]]]":
    """Join families whose pair LB calls the same and the drift matcher confirms (TODO-388).

    The matcher follows a tape whose speed drifts, which the run's own correlation
    cannot. A link counts when the run holds the pair as ``lb_says_same = 1`` and its
    ``drift_scores`` row clears both bars; with ``drift_links.join_silent`` a pair LB
    says nothing about counts too, from ``silent_min_median`` on: with no word from LB
    most pairs are different tapes, so a middling score is more often wrong than right.
    Links are taken best first, LB's own ones before the silent ones; one that would
    put a curator cannot-link pair, or a pair LB calls different, in one family for
    the first time is skipped, and a silent one also when it would join two
    confirmed tapers.

    Args:
        obs_conn: Open observations.db connection.
        concert_date: ``YYYY-MM-DD``.
        run_id: The date's chosen run.
        members_by_family: ``{family_id: [lb, ...]}``, after any curator split.
        cannot: Output of :func:`_human_cannot_links`.
        tapers: Output of :func:`_confirmed_tapers`.

    Returns:
        The new membership map and the links used, as ``(lb_a, lb_b, median)``.
    """
    settings = _drift_bars()
    if settings is None or not _has_drift_scores(obs_conn):
        return members_by_family, []
    links = obs_conn.execute(
        "SELECT lb_a, lb_b, median FROM drift_scores WHERE concert_date = ? "
        "AND median >= ? AND crowd_share >= ? ORDER BY median DESC, lb_a, lb_b",
        (concert_date, *settings[:2]),
    ).fetchall()
    if not links:
        return members_by_family, []
    says = [(frozenset((r["lb_a"], r["lb_b"])), r["lb_says_same"]) for r in obs_conn.execute(
        "SELECT lb_a, lb_b, lb_says_same FROM pairs WHERE run_id = ?", (run_id,))]
    claimed = {pair for pair, same in says if same == 1}
    silent = {pair for pair, same in says if same is None} - claimed if settings[2] is not None else set()
    links = ([r for r in links if frozenset((r["lb_a"], r["lb_b"])) in claimed]
             + [r for r in links if frozenset((r["lb_a"], r["lb_b"])) in silent
                and r["median"] >= settings[2]])
    apart = set(cannot) | {pair for pair, same in says if same == 0}
    out = {fam: list(lbs) for fam, lbs in members_by_family.items()}
    family_of = {lb: fam for fam, lbs in out.items() for lb in lbs}
    used: list[tuple[int, int, float]] = []
    for row in links:
        fam_a, fam_b = family_of.get(row["lb_a"]), family_of.get(row["lb_b"])
        if fam_a is None or fam_b is None:
            continue
        if fam_a != fam_b:
            clash = [(a, b) for a in out[fam_a] for b in out[fam_b]
                     if frozenset((a, b)) in apart
                     or (frozenset((row["lb_a"], row["lb_b"])) in silent
                         and tapers.get(a, "") != tapers.get(b, "")
                         and a in tapers and b in tapers)]
            if clash:
                log.info("tapematch sync: %s drift link %s/%s skipped, it would join %s",
                         concert_date, row["lb_a"], row["lb_b"], clash)
                continue
            for lb in out[fam_b]:
                family_of[lb] = fam_a
            out[fam_a] += out.pop(fam_b)
        used.append((row["lb_a"], row["lb_b"], row["median"]))
    return out, used


def _sync_one_date(
    obs_conn: sqlite3.Connection,
    conn: sqlite3.Connection,
    concert_date: str,
    run_id: str,
    stats: dict,
    abs_scores_by_lb: "dict[int, tuple[int, float, str]]",
    triage_by_date: "dict[str, tuple[str, str]]",
    stated_tapers: "dict[int, str]",
) -> None:
    """Compute and upsert families for a single concert_date's chosen run."""
    # TODO-333: the calibration that produced this run's verdicts. NULL when the
    # run predates the column, when the observations DB is older than the
    # migration in tapematch_session.open_obs_db(), or when the run has not been
    # backfilled by tools/tapematch/calibration_eras.py --backfill.
    _run_cols = {r[1] for r in obs_conn.execute("PRAGMA table_info(runs)").fetchall()}
    calibration_hash = None
    if "calibration_hash" in _run_cols:
        _cal_row = obs_conn.execute(
            "SELECT calibration_hash FROM runs WHERE run_id = ?", (run_id,)
        ).fetchone()
        calibration_hash = _cal_row["calibration_hash"] if _cal_row else None

    sources = obs_conn.execute(
        "SELECT lb_number, family_id FROM sources "
        "WHERE run_id = ? AND lb_number IS NOT NULL",
        (run_id,),
    ).fetchall()

    members_by_family: dict[int, list[int]] = {}
    for row in sources:
        members_by_family.setdefault(row["family_id"], []).append(row["lb_number"])

    # TODO-234(A): a curator's confirmed_different overrides the run's clustering.
    cannot = (_human_cannot_links(obs_conn, concert_date)
              | _crowd_cannot_links(obs_conn, concert_date, run_id,
                                    stated_tapers))
    if cannot:
        members_by_family = _split_cannot_links(obs_conn, run_id, members_by_family, cannot)
    members_by_family, drift_links = _join_drift_links(
        obs_conn, concert_date, run_id, members_by_family, cannot,
        _confirmed_tapers(conn, members_by_family))

    families = {
        fam_id: sorted(set(lbs))
        for fam_id, lbs in members_by_family.items()
        if len(set(lbs)) >= 2
    }
    # Singletons: TapeMatch processed these but found no acoustic match among
    # siblings on the same date.  Synced as label='Solo' so the Library UI
    # renders them as "Solo LB-XXXXX" rather than a raw orphan "Recording" row.
    singletons: dict[int, int] = {
        fam_id: sorted(set(lbs))[0]
        for fam_id, lbs in members_by_family.items()
        if len(set(lbs)) == 1
    }

    pair_rows = obs_conn.execute(
        "SELECT lb_a, lb_b, corr, lb_says_same FROM pairs "
        "WHERE run_id = ? AND tapematch_verdict = 'same_family'",
        (run_id,),
    ).fetchall()
    # Keyed through the (possibly split) membership, not the run's family_id
    # columns, so a curator split gets its own corr/lb-says-same evidence.
    family_of_lb = {lb: fam for fam, lbs in members_by_family.items() for lb in lbs}
    corrs_by_family: dict[int, list[float]] = {}
    lb_says_same_by_family: dict[int, bool] = {}
    for row in pair_rows:
        fam = family_of_lb.get(row["lb_a"])
        if fam is None or fam != family_of_lb.get(row["lb_b"]):
            continue
        if row["corr"] is not None:
            corrs_by_family.setdefault(fam, []).append(row["corr"])
        if row["lb_says_same"] == 1:
            lb_says_same_by_family[fam] = True
    run_linked = {frozenset((r["lb_a"], r["lb_b"])) for r in pair_rows}
    for lb_a, lb_b, median in drift_links:
        fam = family_of_lb[lb_a]
        lb_says_same_by_family[fam] = True
        if frozenset((lb_a, lb_b)) not in run_linked:
            corrs_by_family.setdefault(fam, []).append(median)

    # Label order: member_count desc, ties broken by lowest tapematch family_id.
    ordered = sorted(families.items(), key=lambda kv: (-len(kv[1]), kv[0]))

    # The needs-review verdict lives in the batch-write analysis.md for this
    # date's chosen run, not in observations.db — applies uniformly to every
    # family on the date since the verdict judges the whole show's identity
    # picture, not one family in isolation.
    run_dir = _resolve_run_dir(obs_conn, run_id, concert_date)
    review_flag, review_reason = _read_review_flag(run_dir)

    # Machine triage — same uniform-per-date application as review_flag, and
    # likewise independent of it: a date can be auto-'attention' while a human
    # has already read it and judged it fine.
    auto_triage, auto_reasons = triage_by_date.get(concert_date, (VERDICT_CLEAR, "[]"))
    # TODO-356: a family whose members state different rigs gets a reader, not a split.
    rig_notes = [n for _tm, lbs in families.items() for n in members_rig_conflict(conn, lbs)]
    if rig_notes:
        log.info("tapematch sync: %s stated-rig conflict (%s)", concert_date, "; ".join(rig_notes))
        auto_triage = VERDICT_ATTENTION
        auto_reasons = json.dumps(sorted(set(json.loads(auto_reasons)) | {RIG_RULE}))

    fresh_fam_ids: set[str] = set()
    fresh_lb_numbers: set[int] = set()
    family_rows = []
    member_rows = []
    for i, (tm_family_id, lb_numbers) in enumerate(ordered):
        fam_id = f"{concert_date}#" + "-".join(str(lb) for lb in lb_numbers)
        label = f"Family {chr(ord('A') + i)}"
        corrs = corrs_by_family.get(tm_family_id, [])
        conf = sum(corrs) / len(corrs) if corrs else None
        if conf is not None and _has_quality_match(lb_numbers, abs_scores_by_lb):
            bumped = min(1.0, conf + _QUALITY_MATCH_BUMP)
            log.info(
                "tapematch sync: quality-match bump for %s (tapematch family %s): "
                "conf %.4f -> %.4f",
                fam_id, tm_family_id, conf, bumped,
            )
            conf = bumped
        by = "ai+lb" if lb_says_same_by_family.get(tm_family_id) else "ai"
        member_count = len(lb_numbers)

        fresh_fam_ids.add(fam_id)
        family_rows.append(
            (fam_id, concert_date, label, by, conf, member_count, run_id,
             review_flag, review_reason, auto_triage, auto_reasons, calibration_hash)
        )
        for lb_number in lb_numbers:
            fresh_lb_numbers.add(lb_number)
            member_rows.append((lb_number, fam_id, concert_date, run_id))

    for _tm_fam_id, lb_number in singletons.items():
        fam_id = f"{concert_date}#{lb_number}"
        fresh_fam_ids.add(fam_id)
        family_rows.append(
            (fam_id, concert_date, "Solo", "ai", None, 1, run_id,
             review_flag, review_reason, auto_triage, auto_reasons, calibration_hash)
        )
        fresh_lb_numbers.add(lb_number)
        member_rows.append((lb_number, fam_id, concert_date, run_id))

    with conn:
        conn.execute("BEGIN IMMEDIATE")
        for row in family_rows:
            conn.execute(
                """
                INSERT INTO tapematch_family_meta
                    (fam_id, concert_date, label, by, conf, member_count, run_id,
                     review_flag, review_reason, auto_triage, auto_triage_reasons,
                     calibration_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(fam_id) DO UPDATE SET
                    label=excluded.label,
                    by=excluded.by,
                    conf=excluded.conf,
                    member_count=excluded.member_count,
                    run_id=excluded.run_id,
                    review_flag=excluded.review_flag,
                    review_reason=excluded.review_reason,
                    auto_triage=excluded.auto_triage,
                    auto_triage_reasons=excluded.auto_triage_reasons,
                    calibration_hash=excluded.calibration_hash,
                    imported_at=CURRENT_TIMESTAMP
                """,
                row,
            )
        for lb_number, fam_id, c_date, r_id in member_rows:
            conn.execute(
                """
                INSERT INTO recording_families
                    (lb_number, fam_id, concert_date, run_id)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(lb_number) DO UPDATE SET
                    fam_id=excluded.fam_id,
                    concert_date=excluded.concert_date,
                    run_id=excluded.run_id,
                    imported_at=CURRENT_TIMESTAMP
                """,
                (lb_number, fam_id, c_date, r_id),
            )

        # Cleanup: drop rows for this date whose family dissolved or whose
        # membership changed (and thus produced a different fam_id).
        if fresh_fam_ids:
            placeholders = ",".join("?" * len(fresh_fam_ids))
            conn.execute(
                f"DELETE FROM tapematch_family_meta WHERE concert_date = ? "
                f"AND fam_id NOT IN ({placeholders})",
                (concert_date, *fresh_fam_ids),
            )
        else:
            conn.execute(
                "DELETE FROM tapematch_family_meta WHERE concert_date = ?",
                (concert_date,),
            )
        if fresh_lb_numbers:
            placeholders = ",".join("?" * len(fresh_lb_numbers))
            conn.execute(
                f"DELETE FROM recording_families WHERE concert_date = ? "
                f"AND lb_number NOT IN ({placeholders})",
                (concert_date, *fresh_lb_numbers),
            )
        else:
            conn.execute(
                "DELETE FROM recording_families WHERE concert_date = ?",
                (concert_date,),
            )

    stats["families_written"] += len(family_rows)
    stats["drift_links"] = stats.get("drift_links", 0) + len(drift_links)
    stats["recordings_linked"] += len(member_rows)


def _clamp01(x: float) -> float:
    """Clamp ``x`` to the closed interval [0.0, 1.0]."""
    return max(0.0, min(1.0, x))


def similarity_pct(
    corr: "float | None", emb_score: "float | None", same_family: bool
) -> "int | None":
    """Map raw TapeMatch similarity signals to a presentation-friendly 0-100 %.

    Raw ``corr`` (residual cross-correlation) is not a linear "percent
    similar" — it collapses toward the noise floor for unrelated recordings,
    where e.g. 0.12 vs 0.08 is meaningless. ``emb_score`` (pretrained-embedding
    cosine similarity) tracks perceptual "sounds similar" better for
    cross-family comparisons. This applies a banded, monotone blend
    calibrated against the verdict distribution
    (instructions/FABLE_LISTENING_INSIGHT_IDEAS.md §1.2) so same-family pairs
    render ~85-100 and unrelated pairs render ~0-40, leaving the raw signals
    available separately (e.g. a tooltip) for anyone who wants them.

    Breakpoints measured 2026-07-10 from observations.db (n=10,369 pairs):
    same_family corr p50=0.108/p75=0.883, different_family corr p95=0.041,
    same_family emb p25=0.316/p95=0.987, different_family emb p50=0.208/p95=0.644.

    Args:
        corr: Residual cross-correlation (0-1), or None if not measured.
        emb_score: Pretrained-embedding cosine similarity, or None if not
            scored (addon_links rule_d abstains — see tapematch_session.py).
        same_family: Whether TapeMatch's verdict paired these two LBs as the
            same source family (``tapematch_verdict == 'same_family'``).

    Returns:
        An integer percent 0-100, or None when neither signal is available
        for a different-family pair — "not comparable", which the GUI should
        render as "n/c" rather than implying a real 0% match.
    """
    if same_family:
        corr_term = _clamp01((corr - 0.05) / 0.85) if corr is not None else 0.0
        emb_term = _clamp01((emb_score - 0.30) / 0.65) if emb_score is not None else 0.0
        return 85 + round(15 * max(corr_term, emb_term))

    if emb_score is not None:
        return round(40 * _clamp01(emb_score / 0.65))
    if corr is not None:
        return round(40 * _clamp01(corr / 0.041) * 0.5)
    return None


def sync_tapematch_pairs(
    db_path=None,
    observations_db_path: "Path | str | None" = None,
) -> dict:
    """Ingest TapeMatch pairwise similarity data into the main DB.

    Slim per-pair sync into ``tapematch_pairs`` (concert_date, lb_a, lb_b,
    corr, emb_score, fp_score, same_family, similarity_pct, run_id), mirroring
    ``sync_tapematch_families``'s latest-complete-run-per-date rule
    (``_pick_best_run``) and wholesale replace-per-date semantics — a date's
    rows are always deleted and reinserted together so they never blend two
    different tapematch runs. See
    instructions/FABLE_LISTENING_INSIGHT_IDEAS.md §1.

    Args:
        db_path: Main app DB path, or None for the default.
        observations_db_path: Path to tapematch's observations.db, or None
            for the default location under tools/tapematch/.

    Returns:
        Stats dict: ``{dates_processed, pairs_written, errors}``.
    """
    observations_db_path = observations_db_path or DEFAULT_OBSERVATIONS_DB_PATH
    if not Path(observations_db_path).exists():
        raise FileNotFoundError(f"observations.db not found: {observations_db_path}")

    # Standalone CLI runs never go through app.py's startup init_db() call —
    # see sync_tapematch_families's docstring for the same rationale.
    init_db(db_path)

    obs_conn = _open_observations_db(observations_db_path)
    conn = get_connection(db_path)

    stats = {
        "dates_processed": 0,
        "pairs_written": 0,
        "errors": [],
    }

    try:
        best_run_by_date = _pick_best_run(obs_conn)
        stated_tapers = tapers_over_lb_links(conn)

        for concert_date, run_id in best_run_by_date.items():
            try:
                _sync_pairs_for_date(obs_conn, conn, concert_date, run_id, stats, stated_tapers)
                stats["dates_processed"] += 1
            except Exception as e:  # noqa: BLE001 — one bad date shouldn't abort the rest
                log.exception(
                    "tapematch pairs sync failed for %s (run %s)", concert_date, run_id
                )
                stats["errors"].append(f"{concert_date} ({run_id}): {e}")
    finally:
        obs_conn.close()

    return stats


def _sync_pairs_for_date(
    obs_conn: sqlite3.Connection,
    conn: sqlite3.Connection,
    concert_date: str,
    run_id: str,
    stats: dict,
    stated_tapers: "dict[int, str]",
) -> None:
    """Compute and wholesale-replace pairwise rows for one date's chosen run."""
    rows = obs_conn.execute(
        "SELECT lb_a, lb_b, corr, emb_score, fp_score, tapematch_verdict "
        "FROM pairs WHERE run_id = ? AND lb_a IS NOT NULL AND lb_b IS NOT NULL",
        (run_id,),
    ).fetchall()

    # Families joined on a drift link (TODO-388) hold pairs the run itself split, and
    # a cannot-link pair parts recordings the run had together (BUG-424).
    members: dict[int, list[int]] = {}
    cannot: set[frozenset[int]] = set()
    drift_links: list[tuple[int, int, float]] = []
    if _has_drift_scores(obs_conn):
        for src in obs_conn.execute(
            "SELECT lb_number, family_id FROM sources "
            "WHERE run_id = ? AND lb_number IS NOT NULL",
            (run_id,),
        ):
            members.setdefault(src["family_id"], []).append(src["lb_number"])
        cannot = (_human_cannot_links(obs_conn, concert_date)
                  | _crowd_cannot_links(obs_conn, concert_date, run_id,
                                        stated_tapers))
        if cannot:
            members = _split_cannot_links(obs_conn, run_id, members, cannot)
        members, drift_links = _join_drift_links(
            obs_conn, concert_date, run_id, members, cannot,
            _confirmed_tapers(conn, members))
    regrouped = ({lb: fam for fam, lbs in members.items() for lb in lbs}
                 if drift_links or cannot else {})
    drift_corr = {(a, b): m for a, b, m in drift_links}

    # Key on the normalised (lb_a, lb_b) pair so a source-data duplicate can
    # never collide with tapematch_pairs' PK during insert.
    pairs_by_key: dict[tuple[int, int], tuple] = {}
    for row in rows:
        lb_a, lb_b = row["lb_a"], row["lb_b"]
        if lb_a == lb_b:
            continue
        if lb_a > lb_b:
            lb_a, lb_b = lb_b, lb_a
        if lb_a in regrouped and lb_b in regrouped:
            same_family = regrouped[lb_a] == regrouped[lb_b]
        else:
            same_family = row["tapematch_verdict"] == "same_family"
        pct = similarity_pct(max(row["corr"] or 0.0, drift_corr[(lb_a, lb_b)])
                             if (lb_a, lb_b) in drift_corr else row["corr"],
                             row["emb_score"], same_family)
        pairs_by_key[(lb_a, lb_b)] = (
            concert_date, lb_a, lb_b, row["corr"], row["emb_score"], row["fp_score"],
            int(same_family), pct, run_id,
        )

    pair_rows = list(pairs_by_key.values())

    with conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM tapematch_pairs WHERE concert_date = ?", (concert_date,))
        conn.executemany(
            """
            INSERT INTO tapematch_pairs
                (concert_date, lb_a, lb_b, corr, emb_score, fp_score, same_family,
                 similarity_pct, run_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            pair_rows,
        )

    stats["pairs_written"] += len(pair_rows)


def duplicate_encode_candidates(conn: sqlite3.Connection) -> "list[dict]":
    """Surface same-date recording pairs with byte-identical quality metrics.

    Read-only signal for TODO-210(b): two distinct ``lb_number``s scored in
    the SAME ``quality_recording_metrics.scan_id`` whose ``metric_json`` is a
    byte-for-byte match are near-certainly the same underlying tape with only
    a track-split difference (per TODO-210's investigation, full metric_json
    identity is near-collision-free within one scan config, unlike abs_score
    equality alone, which is too noisy library-wide). Grouped by
    ``entries.date_str`` (the show date as scraped) rather than TapeMatch's
    normalised ``concert_date`` — most of these candidates predate or fall
    outside TapeMatch's clustering coverage entirely (never appear in
    ``recording_families``) and would otherwise be silently dropped by
    joining through it. This function never writes anything; it is purely a
    curation lead for a human to review, never an auto-merge.

    Args:
        conn: Open connection to the main app DB.

    Returns:
        List of dicts sorted by date then lb_a/lb_b, each:
        ``{"date", "lb_a", "lb_b", "scan_id", "same_family", "reason"}``.
        ``same_family`` is True only when both lb_numbers already share a
        ``recording_families.fam_id`` — i.e. this is corroboration of an
        already-known family, not a new lead.
    """
    rows = conn.execute(
        "SELECT e.lb_number AS lb_number, e.date_str AS date_str, "
        "m.scan_id AS scan_id, m.metric_json AS metric_json "
        "FROM quality_recording_metrics m "
        "JOIN entries e ON e.lb_number = m.lb_number "
        "WHERE e.date_str IS NOT NULL AND e.date_str != ''"
    ).fetchall()

    groups: dict[tuple[str, int, str], list[int]] = {}
    for row in rows:
        key = (row["date_str"], row["scan_id"], row["metric_json"])
        groups.setdefault(key, []).append(row["lb_number"])

    fam_by_lb = {
        r["lb_number"]: r["fam_id"]
        for r in conn.execute("SELECT lb_number, fam_id FROM recording_families")
    }

    candidates: list[dict] = []
    for (date_str, scan_id, _metric_json), lb_numbers in groups.items():
        distinct = sorted(set(lb_numbers))
        if len(distinct) < 2:
            continue
        for i in range(len(distinct)):
            for j in range(i + 1, len(distinct)):
                lb_a, lb_b = distinct[i], distinct[j]
                same_family = (
                    fam_by_lb.get(lb_a) is not None
                    and fam_by_lb.get(lb_a) == fam_by_lb.get(lb_b)
                )
                candidates.append(
                    {
                        "date": date_str,
                        "lb_a": lb_a,
                        "lb_b": lb_b,
                        "scan_id": scan_id,
                        "same_family": same_family,
                        "reason": "likely duplicate encode",
                    }
                )

    candidates.sort(key=lambda c: (c["date"], c["lb_a"], c["lb_b"]))
    return candidates


def _main() -> int:
    """CLI entry point: `.venv/bin/python3 -m backend.tapematch_sync`.

    Runs standalone, without the Flask backend — tapematch batch runs happen
    via shell scripts and may not have the app server up. Syncs families
    then pairs, same combined order as the POST /api/tapematch/sync route.
    Pass ``--dup-encodes`` to instead print TODO-210(b)'s duplicate-encode
    candidates (one per line) and skip the sync entirely.
    """
    import argparse
    import json

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dup-encodes",
        action="store_true",
        help="Print likely-duplicate-encode candidates (TODO-210b) and exit.",
    )
    args = parser.parse_args()

    if args.dup_encodes:
        conn = get_connection()
        candidates = duplicate_encode_candidates(conn)
        for c in candidates:
            print(
                f"{c['date']} LB-{c['lb_a']} / LB-{c['lb_b']} "
                f"(scan_id={c['scan_id']}, same_family={c['same_family']}): {c['reason']}"
            )
        return 0

    stats = sync_tapematch_families()
    pair_stats = sync_tapematch_pairs()
    stats["pairs_synced"] = pair_stats["pairs_written"]
    stats["pair_dates"] = pair_stats["dates_processed"]
    stats["errors"] = [*stats["errors"], *pair_stats["errors"]]
    if stats["dates_processed"]:
        derived = refresh_derived_after_sync()
        stats["derived_refresh"] = {k: "error" if v == "error" else "ok" for k, v in derived.items()}
    print(json.dumps(stats, indent=2))
    return 1 if stats["errors"] else 0


if __name__ == "__main__":
    import sys

    sys.exit(_main())
