"""Fetcher for bobserve.com's post-2021 setlist database — mirrors individual
show pages (bobserve.com/setlist?event=<id>) into data/olof/bobserve_pages/
for offline parsing by backend/bobserve_parser.py.

Background (TODO-228): the DSN corpus (backend/olof_fetcher.py) is Olof
Björner's authoritative setlist source only through 2021. TODO-228 originally
assumed 2022+ coverage would come from the Yearly Chronicle PDFs, but those
turned out to contain no per-show setlists at all (calendar diary + a bare
tour itinerary table, confirmed by extracting the 2022/2023 PDFs directly).
bobserve.com — Olof's own current site — instead publishes a full setlist
database with a page per show at /setlist?event=<id>, confirmed to carry real
per-song setlists (with cover-song credits) for 2022+ shows. This module
supersedes the PDF approach for setlist data; the itinerary-only PDF path was
not built.

Event query ids are NOT assigned chronologically (confirmed: id 4000 maps to
a 2004 show, id 3950 to a 2014 show), so individual ids can't be discovered
by walking a range or binary-searching by date. bobserve.com/eventsperiod?
period=<year> is the reliable index: it lists every show that year as an
`<a href=".../setlist?event=N">YYYY-MM-DD</a>` link, in chronological order.
Crawl is therefore two-step per year: fetch the period index, extract every
linked event id, then fetch each event page once (mirrored verbatim, skipped
on subsequent runs unless --refresh).

Public API:
    run_fetch(start_year, end_year, limit, refresh, dry_run, db_path, pages_dir)
        — claims the job itself (raises if already running) and records a
        refresh_step_runs row (trigger_source='cli').
    get_status(), stop(), try_begin() — job-progress surface for routes
        (TODO-306 Phase 2).
    run_fetch_claimed(...) — thread target for the route; the caller has
        already claimed the job via try_begin().

CLI:
    .venv/bin/python3 -m backend.bobserve_fetcher [--start-year N] [--end-year N]
        [--limit N] [--refresh] [--dry-run] [--index-only]

Schema: olof_pages (corpus='bobserve'), shared with the DSN/chronicle
corpora. Upsert on filename.

Stop support (TODO-306 Phase 2): shares olof_fetcher's ``_fetch()`` (and
thus its interruptible 429/retry backoff sleeps); the year-index politeness
sleep below uses this module's own JobState the same way.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import logging
import re
import sys
import time
from pathlib import Path

from bs4 import BeautifulSoup

from backend.db import get_connection, init_db, record_step_run
from backend.job_progress import JobState, JobStopped
from backend.olof_fetcher import _REQUEST_DELAY, _fetch
from backend.paths import DATA_DIR

_log = logging.getLogger(__name__)

BASE_URL = "https://bobserve.com/"
PAGES_DIR = DATA_DIR / "olof" / "bobserve_pages"

# DSN (Still On The Road) covers 1956-2021 (see module docstring) — bobserve.com's
# own setlist database is the only source consulted for 2022+ shows.
DEFAULT_START_YEAR = 2022
# --index-only covers Dylan's whole career (bobserve's first eventsperiod year).
INDEX_START_YEAR = 1956
_PROGRESS_EVERY = 20
# A setlist is often posted or corrected after the show, so a page saved within this many
# days of its show is fetched again, once a day at most.
_SETTLE_DAYS = 21
_MAX_DROPPED = 5   # more shows missing from the site than this means a broken year page

_JOB = JobState("bobserve-fetch")


def get_status() -> dict:
    """Return the current fetch job's progress snapshot."""
    return _JOB.snapshot()


def stop() -> None:
    """Request that the active fetch job stop as soon as possible."""
    _JOB.stop()


def try_begin(**fields) -> bool:
    """Atomically claim the fetch job. See JobState.try_begin."""
    return _JOB.try_begin(**fields)

_EVENT_LINK_RE = re.compile(r"(?:https://bobserve\.com)?/setlist\?event=(\d+)$")


def _period_url(year: int) -> str:
    """Build the eventsperiod index URL for *year*."""
    return f"{BASE_URL}eventsperiod?period={year}"


def _event_url(event_id: int) -> str:
    """Build the fully-qualified setlist page URL for *event_id*."""
    return f"{BASE_URL}setlist?event={event_id}"


def _filename(event_id: int) -> str:
    """olof_pages.filename key for a mirrored bobserve event page."""
    return f"bobserve_event_{event_id}.html"


def _extract_year_event_ids(html_bytes: bytes) -> list[tuple[int, str]]:
    """Extract every distinct setlist event id linked from an eventsperiod page.

    Args:
        html_bytes: Raw bytes of a fetched eventsperiod?period=YYYY page
            (UTF-8, unlike the windows-1252 DSN/chronicle corpora — this is
            a current React/Flux-rendered page, not a legacy Word export).

    Returns:
        (event_id, date_str) tuples in document order (chronological), one
        per unique event id — date_str is the index page's own link text
        (e.g. '2023-11-16'), kept only as a human-readable olof_pages hint;
        the authoritative date is re-derived from each event page itself.
    """
    text = html_bytes.decode("utf-8", errors="replace")
    soup = BeautifulSoup(text, "lxml")
    seen: dict[int, str] = {}
    for a in soup.find_all("a", href=True):
        m = _EVENT_LINK_RE.match(a["href"].strip())
        if not m:
            continue
        event_id = int(m.group(1))
        if event_id in seen:
            continue
        seen[event_id] = " ".join(a.get_text(" ", strip=True).split())
    return list(seen.items())


def _extract_year_index_rows(html_bytes: bytes) -> list[dict]:
    """Extract the eventsperiod table: one row per event id, with its listed columns.

    Args:
        html_bytes: Raw bytes of a fetched eventsperiod?period=YYYY page.

    Returns:
        ``{event_id, date_str, location, venue, event_type}`` dicts in document order.
        The table's columns are Date, (blank), Location, Venue, Type, Name.
    """
    soup = BeautifulSoup(html_bytes.decode("utf-8", errors="replace"), "lxml")
    rows: dict[int, dict] = {}
    for a in soup.find_all("a", href=True):
        m = _EVENT_LINK_RE.match(a["href"].strip())
        tr = a.find_parent("tr") if m else None
        if not m or tr is None or int(m.group(1)) in rows:
            continue
        cells = [" ".join(td.get_text(" ", strip=True).split()) for td in tr.find_all("td")]
        cells += [""] * (5 - len(cells))
        rows[int(m.group(1))] = {
            "event_id": int(m.group(1)), "date_str": cells[0], "location": cells[2],
            "venue": cells[3], "event_type": cells[4],
        }
    return list(rows.values())


def _upsert_index_rows(conn, rows: list[dict]) -> None:
    """Upsert eventsperiod rows into ``bobserve_event_index``."""
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    with conn:
        conn.executemany(
            "INSERT INTO bobserve_event_index"
            " (event_id, date_str, location, venue, event_type, indexed_at)"
            " VALUES (:event_id, :date_str, :location, :venue, :event_type, :now)"
            " ON CONFLICT(event_id) DO UPDATE SET date_str = excluded.date_str,"
            " location = excluded.location, venue = excluded.venue,"
            " event_type = excluded.event_type, indexed_at = excluded.indexed_at",
            [{**r, "now": now} for r in rows],
        )


def run_index(start_year: int = INDEX_START_YEAR, end_year: int | None = None,
              db_path: str | None = None) -> dict:
    """Crawl only the eventsperiod index pages into ``bobserve_event_index``.

    No event pages are fetched. Feeds the dossier's bobserve deep link for every year,
    not just the 2022+ shows whose pages are mirrored.

    Args:
        start_year: First year (default :data:`INDEX_START_YEAR`).
        end_year: Last year inclusive (default: current year).
        db_path: Optional database path override.

    Returns:
        ``{"years": n_years_fetched, "rows": n_rows, "failed": [years]}``.
    """
    end = end_year if end_year is not None else datetime.date.today().year
    init_db(db_path)
    conn = get_connection(db_path)
    n_rows, n_years, failed = 0, 0, []
    for year in range(start_year, end + 1):
        resp = _fetch(_period_url(year))
        if resp is None:
            _log.error("bobserve_fetcher: could not fetch eventsperiod for %d", year)
            failed.append(year)
            continue
        rows = _extract_year_index_rows(resp.content)
        _upsert_index_rows(conn, rows)
        n_years += 1
        n_rows += len(rows)
        _log.info("bobserve_fetcher: index %d -> %d rows", year, len(rows))
        time.sleep(_REQUEST_DELAY)
    return {"years": n_years, "rows": n_rows, "failed": failed}


# ---------------------------------------------------------------------------
# DB
# ---------------------------------------------------------------------------

def _upsert_page(conn, event_id: int, filename: str, content: bytes,
                  fetched_at: str | None, year: int | None, segment_title: str) -> None:
    """Insert or replace one olof_pages row for a just-mirrored bobserve page.

    Args:
        conn: SQLite connection scoped to the target db_path — written to
            directly, not via the shared write-queue singleton, per BUG-246
            (this crawler always knows its own db_path, matching the
            existing olof_fetcher/olof_chronicle_parser convention).
        event_id: bobserve's own numeric event id (its `?event=` value).
        filename: olof_pages.filename key.
        content: Raw bytes as saved to disk (hashed here, not re-read).
        fetched_at: ISO-ish local timestamp; None reuses any existing value
            (backfill path — the file predates this crawl run).
        year: olof_pages.year — the eventsperiod year this id was
            discovered under.
        segment_title: The index page's date-string link text, for a
            human-readable olof_pages label.
    """
    sha256 = hashlib.sha256(content).hexdigest()
    if fetched_at is None:
        row = conn.execute(
            "SELECT fetched_at FROM olof_pages WHERE filename = ?", (filename,)
        ).fetchone()
        fetched_at = row[0] if row and row[0] else time.strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute(
        """INSERT INTO olof_pages (filename, url, corpus, segment_title, year, sha256, fetched_at)
           VALUES (:filename, :url, :corpus, :segment_title, :year, :sha256, :fetched_at)
           ON CONFLICT(filename) DO UPDATE SET
               url=excluded.url, corpus=excluded.corpus,
               segment_title=excluded.segment_title, year=excluded.year,
               sha256=excluded.sha256, fetched_at=excluded.fetched_at""",
        {
            "filename": filename, "url": _event_url(event_id), "corpus": "bobserve",
            "segment_title": segment_title, "year": year, "sha256": sha256,
            "fetched_at": fetched_at,
        },
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def _needs_refetch(show_date: str, fetched_at: str | None, today: datetime.date) -> bool:
    """Whether a mirrored page was saved too close to its show to be final.

    Args:
        show_date: ISO date of the show, from the year index.
        fetched_at: When the page was saved.
        today: Current date.

    Returns:
        False also when either date cannot be read.
    """
    try:
        show = datetime.date.fromisoformat((show_date or "")[:10])
        saved = datetime.date.fromisoformat((fetched_at or "")[:10])
    except ValueError:
        return False
    return saved < today and saved < show + datetime.timedelta(days=_SETTLE_DAYS)


def _remove_dropped_events(conn, listed: set[int], years: list[int]) -> int:
    """Remove mirrored shows the site no longer lists, such as cancelled ones.

    Args:
        conn: Database connection.
        listed: Every event id on the year pages just read.
        years: The years of those pages; other years are left alone.

    Returns:
        Number of shows removed; 0 if it would be more than a few, for then the year
        pages were probably incomplete.
    """
    rows = conn.execute(
        "SELECT filename, segment_title FROM olof_pages WHERE corpus = 'bobserve' "
        f"AND year IN ({','.join('?' * len(years))})", years).fetchall()  # noqa: S608
    gone = [(fn, title) for fn, title in rows
            if int(re.sub(r"\D", "", fn)) not in listed]
    if len(gone) > _MAX_DROPPED:
        _log.error("bobserve_fetcher: %d shows not listed any more, none removed", len(gone))
        return 0
    with conn:
        for fn, title in gone:
            _log.info("bobserve_fetcher: removed %s (%s), no longer listed", fn, title)
            conn.execute("DELETE FROM olof_songs WHERE event_id IN "
                         "(SELECT event_id FROM olof_events WHERE page_filename = ?)", (fn,))
            conn.execute("DELETE FROM olof_events WHERE page_filename = ?", (fn,))
            conn.execute("DELETE FROM olof_pages WHERE filename = ?", (fn,))
            conn.execute("DELETE FROM bobserve_event_index WHERE event_id = ?",
                         (int(re.sub(r"\D", "", fn)),))
    return len(gone)


def _run_fetch_inner(
    start_year: int,
    end_year: int | None,
    limit: int | None,
    refresh: bool,
    dry_run: bool,
    db_path: str | None,
    pages_dir: Path | None,
    trigger_source: str,
) -> dict:
    """Core fetch body — progress-aware, assumes the job is already claimed.

    Args:
        (same as run_fetch)
        trigger_source: 'route' | 'cli', recorded on the refresh_step_runs row.

    Returns:
        Summary dict, plus ``{"stopped": True}`` if a stop was requested
        mid-run (in which case the summary reflects partial progress).
    """
    started_at = time.strftime("%Y-%m-%d %H:%M:%S")
    resolved_pages_dir = pages_dir or PAGES_DIR
    resolved_end_year = end_year if end_year is not None else datetime.date.today().year
    if resolved_end_year < start_year:
        raise ValueError(
            f"end_year ({resolved_end_year}) must be >= start_year ({start_year})"
        )

    id_year: dict[int, int] = {}
    id_title: dict[int, str] = {}
    ordered_ids: list[int] = []
    years_crawled: list[int] = []
    index_rows: list[dict] = []
    summary: dict = {}
    status = "ok"

    try:
        _JOB.update(stage="discovering")
        for year in range(start_year, resolved_end_year + 1):
            _JOB.check_stop()
            _JOB.update(current=f"eventsperiod {year}")
            resp = _fetch(_period_url(year))
            if resp is None:
                _log.error("bobserve_fetcher: could not fetch eventsperiod for %d", year)
                continue
            years_crawled.append(year)
            pairs = _extract_year_event_ids(resp.content)
            if not dry_run:
                index_rows += _extract_year_index_rows(resp.content)
            _log.info("bobserve_fetcher: eventsperiod %d -> %d event ids", year, len(pairs))
            for event_id, date_hint in pairs:
                if event_id not in id_year:
                    id_year[event_id] = year
                    id_title[event_id] = date_hint
                    ordered_ids.append(event_id)
            _JOB.sleep(_REQUEST_DELAY, slice_s=0.25)

        if dry_run:
            _log.info("bobserve_fetcher: dry-run — %d event ids planned across years %s",
                       len(ordered_ids), years_crawled)
            summary = {"years": years_crawled, "planned": len(ordered_ids), "fetched": 0,
                       "skipped": 0, "errors": 0}
            return summary

        if limit is not None:
            ordered_ids = ordered_ids[:limit]

        init_db(db_path)
        conn = get_connection(db_path)
        _upsert_index_rows(conn, index_rows)
        removed = _remove_dropped_events(conn, set(id_year), years_crawled) if id_year else 0

        _JOB.update(stage="fetching", total=len(ordered_ids), done=0, errors=0, skipped=0)
        fetched = skipped = errors = 0
        for event_id in ordered_ids:
            _JOB.check_stop()
            _JOB.update(current=str(event_id))
            filename = _filename(event_id)
            path = resolved_pages_dir / filename
            recorded = conn.execute(
                "SELECT fetched_at FROM olof_pages WHERE filename = ?", (filename,)
            ).fetchone()
            already_recorded = recorded is not None

            if path.exists() and not refresh and not (already_recorded and _needs_refetch(
                    id_title[event_id], recorded[0], datetime.date.today())):
                if already_recorded:
                    skipped += 1
                    _JOB.bump("skipped")
                    _log.debug("bobserve_fetcher: skip (already fetched) event %d", event_id)
                    _JOB.update(done=fetched + skipped)
                    continue
                content = path.read_bytes()
                _upsert_page(conn, event_id, filename, content, fetched_at=None,
                             year=id_year[event_id], segment_title=id_title[event_id])
                skipped += 1
                _JOB.bump("skipped")
                _log.debug("bobserve_fetcher: backfilled DB row for existing event %d", event_id)
                _JOB.update(done=fetched + skipped)
                continue

            resp = _fetch(_event_url(event_id))
            if resp is None:
                errors += 1
                _JOB.bump("errors")
                _log.error("bobserve_fetcher: failed to fetch event %d", event_id)
                _JOB.update(done=fetched + skipped)
                continue
            content = resp.content
            resolved_pages_dir.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            _upsert_page(conn, event_id, filename, content,
                         fetched_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
                         year=id_year[event_id], segment_title=id_title[event_id])
            fetched += 1
            _JOB.update(done=fetched + skipped)
            if fetched % _PROGRESS_EVERY == 0:
                _log.info("bobserve_fetcher: %d/%d fetched (%d skipped, %d errors)",
                           fetched, len(ordered_ids), skipped, errors)
            _JOB.sleep(_REQUEST_DELAY, slice_s=0.25)

        _log.info("bobserve_fetcher: done — %d fetched, %d skipped, %d errors, %d planned "
                   "(years %s)", fetched, skipped, errors, len(ordered_ids), years_crawled)
        summary = {"years": years_crawled, "planned": len(ordered_ids), "fetched": fetched,
                   "skipped": skipped, "errors": errors, "removed": removed}
        return summary
    except JobStopped:
        status = "stopped"
        summary = {
            "years": years_crawled,
            "planned": len(locals().get("ordered_ids", [])),
            "fetched": locals().get("fetched", 0),
            "skipped": locals().get("skipped", 0),
            "errors": locals().get("errors", 0),
            "stopped": True,
        }
        _log.info("bobserve_fetcher: stopped by request")
        return summary
    except Exception:
        status = "error"
        raise
    finally:
        if not dry_run:
            record_step_run(
                "bobserve_fetch", status=status, started_at=started_at,
                counters=summary or None, trigger_source=trigger_source, db_path=db_path,
            )


def run_fetch(
    start_year: int = DEFAULT_START_YEAR,
    end_year: int | None = None,
    limit: int | None = None,
    refresh: bool = False,
    dry_run: bool = False,
    db_path: str | None = None,
    pages_dir: Path | None = None,
) -> dict:
    """Mirror bobserve.com setlist pages for *start_year*..*end_year*.

    Two-phase per year: fetch the eventsperiod index, then mirror each
    discovered event page, skipping ones already on disk unless
    refresh=True. Sequential, >=2s between requests (same Cloudflare
    politeness rule as backend/olof_fetcher.py), resume-safe.

    Claims the job itself (see JobState.try_begin) — raises RuntimeError if
    a fetch is already running. Use ``try_begin()`` + ``run_fetch_claimed()``
    from a route to avoid a check-then-set race across the HTTP boundary.

    Args:
        start_year: First year to crawl (default 2022, the year after DSN's
            2021 cutoff — see module docstring).
        end_year: Last year to crawl, inclusive. Defaults to the current
            calendar year.
        limit: Cap the number of event pages actually mirrored (testing).
            Applied after all years' ids are discovered, in discovery order.
        refresh: Re-fetch and overwrite pages already on disk.
        dry_run: Discover event ids per year only; no event-page fetches,
            no disk/DB writes.
        db_path: Optional DB path override.
        pages_dir: Optional override of the mirror directory (tests).

    Returns:
        Summary dict: {"years": [...], "planned": N, "fetched": N,
        "skipped": N, "errors": N}, plus "stopped": True if stop() was
        called mid-run.

    Raises:
        RuntimeError: a fetch job is already running.
    """
    if not _JOB.try_begin(stage="queued", start_year=start_year, end_year=end_year):
        raise RuntimeError("bobserve fetch already running")
    try:
        return _run_fetch_inner(start_year, end_year, limit, refresh, dry_run, db_path,
                                 pages_dir, trigger_source="cli")
    finally:
        _JOB.finish(stage="done")


def run_fetch_claimed(
    start_year: int = DEFAULT_START_YEAR,
    end_year: int | None = None,
    limit: int | None = None,
    refresh: bool = False,
    dry_run: bool = False,
    db_path: str | None = None,
    pages_dir: Path | None = None,
) -> dict:
    """Thread target for POST /api/bobserve/fetch — job already claimed by the route.

    Args: same as run_fetch.

    Returns:
        Same summary shape as run_fetch.
    """
    try:
        return _run_fetch_inner(start_year, end_year, limit, refresh, dry_run, db_path,
                                 pages_dir, trigger_source="route")
    finally:
        _JOB.finish(stage="done")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Mirror bobserve.com setlist pages for shows past DSN's 2021 cutoff."
    )
    parser.add_argument("--start-year", type=int, default=DEFAULT_START_YEAR,
                         help=f"First year to crawl (default {DEFAULT_START_YEAR}).")
    parser.add_argument("--end-year", type=int, default=None,
                         help="Last year to crawl, inclusive (default: current year).")
    parser.add_argument("--limit", type=int, default=None,
                         help="Cap the number of event pages mirrored (testing).")
    parser.add_argument("--refresh", action="store_true",
                         help="Re-fetch pages already on disk.")
    parser.add_argument("--index-only", action="store_true",
                         help="Only crawl eventsperiod pages into bobserve_event_index "
                              f"(default start {INDEX_START_YEAR}); no event pages.")
    parser.add_argument("--dry-run", action="store_true",
                         help="List what would be fetched; no mirroring, no network "
                              "beyond the eventsperiod index pages.")
    return parser.parse_args(argv)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
    )
    _args = _parse_args()
    if _args.index_only:
        _log.info("bobserve_fetcher: index summary %s", run_index(
            start_year=_args.start_year if _args.start_year != DEFAULT_START_YEAR
            else INDEX_START_YEAR, end_year=_args.end_year))
        sys.exit(0)
    _summary = run_fetch(
        start_year=_args.start_year, end_year=_args.end_year, limit=_args.limit,
        refresh=_args.refresh, dry_run=_args.dry_run,
    )
    _log.info("bobserve_fetcher: summary %s", _summary)
