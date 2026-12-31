"""Sync recordings from TUIT (tangledupintorrents.org) into the local DB.

Scrapes the newest recordings off ``/browse``, stores every field the site
exposes in ``tuit_recordings``, and can optionally fetch the personalised
``.torrent`` and hand it to qBittorrent pointed at files already in the
collection so the recording seeds without downloading anything.

Seeding is gated three ways and is otherwise skipped, never forced:

* ``lb_status`` must be 'public' (``db.is_seedable_to_tracker``);
* a linked collection folder must exist whose name matches the torrent root;
* the folder must hash to 100 % against the torrent's pieces, checked locally
  and read-only by ``backend.torrent_verify`` before qBittorrent is contacted.

The third gate is the important one: qBittorrent given a 99 %-complete torrent
downloads the remainder *into* the collection folder. Curated folders are
never modified, so an incomplete match is reported and dropped.

Usage::

    python tools/tuit_sync.py                          # newest 5, metadata only
    python tools/tuit_sync.py --limit 20               # newest 20
    python tools/tuit_sync.py --pages 3                # first 3 listing pages
    python tools/tuit_sync.py --rec 1837               # one recording by id
    python tools/tuit_sync.py --fetch-torrents         # also save .torrent files
    python tools/tuit_sync.py --fetch-torrents --seed  # …and seed from collection
    python tools/tuit_sync.py --crawl --max-pages 5    # resumable nightly catalogue crawl
    python tools/tuit_sync.py --dry-run                # show the queue, no writes
    python tools/tuit_sync.py --set-credentials        # store/rotate the password

Run from the project root. Credentials come from the OS keyring
(``losslessbob_tuit``). ``--set-credentials`` prompts for them without echoing
and verifies with a real login; ``--username``/``--password`` override for a
one-off but land in your shell history.

Politeness: TUIT is a ~21-member private tracker. The default 3s delay between
requests is deliberate — do not lower it for bulk runs.
"""
from __future__ import annotations

import argparse
import getpass
import json
import logging
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

_project_root = Path(__file__).resolve().parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from backend import db as database  # noqa: E402
from backend import tuit_scraper  # noqa: E402
from backend.credentials import (  # noqa: E402
    SERVICE_TUIT,
    SERVICE_TUIT_RSS,
    get_credentials,
    save_credentials,
)
from backend.seed_overlay import overlay_status  # noqa: E402
from backend.tracker_seed import (  # noqa: E402
    SeedOptions,
    find_seedable_folder,
    qbt_seed,
    recheck_repaired_seed,
)

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("tuit_sync")

DEFAULT_TORRENT_DIR = _project_root / "data" / "downloads" / "tuit"
DEFAULT_HTML_DIR = _project_root / "data" / "downloads" / "tuit" / "html"
DEFAULT_CRAWL_STATE = _project_root / "data" / "tuit_crawl_state.json"
DEFAULT_REMOVED_STATE = _project_root / "data" / "tuit_removed_state.json"
#: Share of the site's own total the listing walk must find to be trusted.
MIN_LISTING_SHARE = 0.95


def _build_parser() -> argparse.ArgumentParser:
    """Return the CLI argument parser."""
    p = argparse.ArgumentParser(
        description="Scrape newest TUIT recordings into the local DB."
    )
    p.add_argument("--limit", type=int, default=5,
                   help="How many recordings to sync (default 5).")
    p.add_argument("--pages", type=int,
                   help="Sync whole listing pages instead of --limit rows "
                        "(50 rows/page). Overrides --limit.")
    p.add_argument("--rec", type=int, action="append",
                   help="Sync a specific recording id. Repeatable.")
    p.add_argument("--delay", type=float, default=tuit_scraper.DEFAULT_DELAY,
                   help="Seconds between HTTP requests (default 3.0).")
    p.add_argument("--fetch-torrents", action="store_true",
                   help="Also download each recording's personalised .torrent.")
    p.add_argument("--torrent-dir", default=str(DEFAULT_TORRENT_DIR),
                   help="Where to write .torrent files.")
    p.add_argument("--html-dir", default=str(DEFAULT_HTML_DIR),
                   help="Where the raw /recordings/<id> detail pages are "
                        "archived as rec-<id>.html (default "
                        "data/downloads/tuit/html).")
    p.add_argument("--no-save-html", action="store_true",
                   help="Do not archive the raw detail-page HTML.")
    p.add_argument("--seed", action="store_true",
                   help="With --fetch-torrents: locate the recording's files in "
                        "my_collection (then folder_lb_link) and add the torrent "
                        "to qBittorrent for seeding — only when lb_status is "
                        "'public' AND the folder already hashes to 100%%. "
                        "Collection folders are never written to.")
    p.add_argument("--paused", action="store_true",
                   help="Add torrents to qBittorrent in a stopped state.")
    p.add_argument("--overlay", action="store_true",
                   help="When the collection folder is not 100%%, assemble a "
                        "separate seed folder instead of giving up: audio "
                        "hardlinked from the collection (no extra disk space), "
                        "LBF sidecars copied from data/site/files. The "
                        "collection is never written to.")
    p.add_argument("--overlay-root", default="",
                   help="Where overlays are created. Default <mount>/TUIT Seeds, "
                        "chosen on the source's own filesystem so hardlinks work.")
    p.add_argument("--refetch-sidecars", action="store_true",
                   help="With --overlay: re-download sidecars from "
                        "losslessbob.com when the crawl's stored copy is the "
                        "wrong size (saved HTML was link-rewritten). Often the "
                        "difference between 99.7%% and a fully local 100%%.")
    p.add_argument("--max-fetch-mb", type=float, default=25.0,
                   help="Refuse an overlay that would still leave more than this "
                        "many MB for the swarm to download (default 25).")
    p.add_argument("--allow-partial-overlay", action="store_true", default=True,
                   help="Seed an overlay that is not yet 100%% (the default). The "
                        "remainder downloads into the overlay — never the collection.")
    p.add_argument("--no-allow-partial-overlay", dest="allow_partial_overlay",
                   action="store_false",
                   help="Refuse an overlay that still hashes short.")
    p.add_argument("--listing-only", action="store_true",
                   help="With --pages: refresh only the columns the /browse "
                        "listing carries (taper, uploader_url, added_at, swarm "
                        "counts) on recordings already in tuit_recordings, "
                        "without fetching any detail page. One request per page "
                        "instead of one per recording.")
    p.add_argument("--start-page", type=int, default=1,
                   help="With --listing-only: first listing page to read "
                        "(default 1), to resume a refresh.")
    p.add_argument("--crawl", action="store_true",
                   help="Resumable paced catalogue crawl: walk /browse from the "
                        "persisted cursor for --max-pages pages, store a detail "
                        "page for each recording not yet in tuit_recordings, "
                        "then save the cursor. Safe to run nightly from cron; "
                        "wraps to page 1 after the last page.")
    p.add_argument("--max-pages", type=int, default=5,
                   help="With --crawl: listing pages per run (default 5).")
    p.add_argument("--max-details", type=int, default=100,
                   help="With --crawl: detail fetches per run (default 100); "
                        "the cursor stays on a page that was cut short.")
    p.add_argument("--crawl-state", default=str(DEFAULT_CRAWL_STATE),
                   help="With --crawl: cursor file (default data/"
                        "tuit_crawl_state.json).")
    p.add_argument("--check-removed", action="store_true",
                   help="Read the whole /browse listing and date the stored "
                        "recordings TUIT has taken down (removed_at), each "
                        "confirmed by its own page being gone. Also stores "
                        "listed recordings we lack (up to --max-details) and "
                        "rewrites the spreadsheets of tools/tuit_export.py.")
    p.add_argument("--every-days", type=float, default=0,
                   help="With --check-removed: do nothing when the last "
                        "complete check is younger than this (default 0).")
    p.add_argument("--removed-state", default=str(DEFAULT_REMOVED_STATE),
                   help="With --check-removed: file holding the date of the "
                        "last complete check.")
    p.add_argument("--rescan", action="store_true",
                   help="Include recordings that already have a tuit_downloads "
                        "attempt (default: --pages/--limit skip them so re-runs "
                        "advance past what was already scanned). Ignored with "
                        "--rec, which always processes the ids given.")
    p.add_argument("--check-overlays", action="store_true",
                   help="List every recorded seed overlay and flag both "
                        "failure modes: the overlay directory has gone "
                        "missing (qBittorrent then reports 'missingFiles' "
                        "and stops seeding), or its collection folder was "
                        "deleted or moved to another drive, leaving the "
                        "overlay holding the only copy of those bytes. "
                        "Exits 1 if either is found.")
    p.add_argument("--sync-tours", action="store_true",
                   help="Scrape /tour and every tour page into tuit_shows "
                        "(46 requests) — the site's full concert spine, "
                        "including shows with no circulating tape.")
    p.add_argument("--sync-venues", action="store_true",
                   help="Scrape the /venue register into tuit_venues "
                        "(46 pages).")
    p.add_argument("--venue-pages", type=int, default=0,
                   help="With --sync-venues, stop after N pages (0 = all).")
    p.add_argument("--rss", action="store_true",
                   help="Discover new recordings from the RSS feed instead of "
                        "paging /browse — one unauthenticated request that "
                        "names the recording ids outright. The feed is a "
                        "rolling window of the newest 50 uploads, so fall back "
                        "to --pages after a long gap.")
    p.add_argument("--rss-backfill-pages", type=int, default=10,
                   help="With --rss, cap the /browse backfill that runs when the "
                        "feed comes back full with no overlap against what we "
                        "already hold — the one case where the window may have "
                        "rolled past uploads we never saw (default 10 pages of "
                        "50 rows, 0 = disable the backfill).")
    p.add_argument("--no-retry", action="store_true",
                   help="Do not re-queue recordings whose last attempt stopped "
                        "short of seeding. By default a run picks those up "
                        "first, so a qBittorrent outage mid-sync costs an hour, "
                        "not the recording.")
    p.add_argument("--retry-unseeded", action="store_true",
                   help="Also retry 'not_seeded' rows. Off by default — the "
                        "usual reasons (no LB number, an overlay one piece "
                        "short) do not change hour to hour.")
    p.add_argument("--retry-limit", type=int, default=25,
                   help="Cap re-queued recordings per run (default 25, 0 = no "
                        "cap) so a backlog cannot swamp a scheduled sync.")
    p.add_argument("--retry-max-attempts", type=int, default=3,
                   help="Give up on a recording after this many attempts that "
                        "never seeded (default 3, 0 = never give up). Stops a "
                        "recording deleted from the tracker being re-fetched "
                        "every run.")
    p.add_argument("--set-rss-key", action="store_true",
                   help="Prompt for the TUIT RSS passkey, store it in the OS "
                        "keyring, verify it against the live feed, and exit.")
    p.add_argument("--sync-songs", action="store_true",
                   help="Scrape /songs and every /song/<title> page into "
                        "tuit_songs + tuit_song_performances. ~850 requests — "
                        "expect half an hour at the default delay.")
    p.add_argument("--song-limit", type=int, default=0,
                   help="With --sync-songs, fetch only the first N song pages "
                        "(0 = all). The index is always read in full, and "
                        "already-scraped songs are skipped unless --rescan.")
    p.add_argument("--set-credentials", action="store_true",
                   help="Prompt for the TUIT username and password, store them "
                        "in the OS keyring, verify them with a login, and exit. "
                        "The password is never echoed, written to disk, or put "
                        "in your shell history. Use this after rotating it.")
    p.add_argument("--username", default="", help="Override the stored username.")
    p.add_argument("--password", default="",
                   help="Override the stored password for one run. Prefer "
                        "--set-credentials; an argument here lands in your "
                        "shell history.")
    p.add_argument("--dry-run", action="store_true",
                   help="Print the queue and exit without writing to the DB.")
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def _set_credentials(delay: float) -> int:
    """Prompt for TUIT credentials, store them in the keyring, verify by login.

    Args:
        delay: Seconds between the token fetch and the login POST.

    Returns:
        A process exit code — 0 when the stored credentials logged in.
    """
    current, _pw = get_credentials(SERVICE_TUIT)
    prompt = f"TUIT username [{current}]: " if current else "TUIT username: "
    username = input(prompt).strip() or current
    if not username:
        print("No username given.", file=sys.stderr)
        return 1

    password = getpass.getpass("TUIT password (not echoed): ")
    if not password:
        print("No password given.", file=sys.stderr)
        return 1

    stored = save_credentials(SERVICE_TUIT, username, password)
    print(f"Stored: {stored.label}")
    if "Session only" in stored.label:
        print("WARNING: no OS keyring backend — this will not survive a reboot.",
              file=sys.stderr)

    session = tuit_scraper.get_session(username, password, delay=delay)
    if session is None:
        print("Login FAILED with these credentials — they are stored but wrong.",
              file=sys.stderr)
        return 1
    print(f"Login OK as {username}.")
    return 0


def _set_rss_key(delay: float) -> int:
    """Prompt for the RSS passkey, store it, and verify it against the feed.

    The passkey authorises the feed and its torrent enclosures on its own, so
    it is prompted without echo and never printed back.

    Args:
        delay: Seconds to sleep before the verification request.

    Returns:
        Process exit code.
    """
    passkey = getpass.getpass("TUIT RSS passkey (input hidden): ").strip()
    if not passkey:
        print("No passkey entered — nothing stored.", file=sys.stderr)
        return 1

    items = tuit_scraper.fetch_rss(passkey, delay=delay)
    if not items:
        print("That passkey returned no feed items — nothing stored.",
              file=sys.stderr)
        return 1

    result = save_credentials(SERVICE_TUIT_RSS, "rss", passkey)
    print(f"Passkey verified ({len(items)} items). {result.label}")
    return 0


def _check_overlays() -> int:
    """Report every recorded seed overlay and whether it is still healthy.

    Two things go wrong, and both are silent until a torrent stops seeding:

    * **Gone** — the overlay directory no longer exists. qBittorrent moves the
      torrent to 'missingFiles' and stops; nothing rebuilds it automatically.
    * **Orphaned** — the collection folder was deleted or moved to another
      drive. A same-volume rename is harmless, since hardlinks follow the
      inode, but a delete or cross-volume move drops the link count to 1 and
      the overlay silently becomes the only holder of those bytes, so the disk
      space is never reclaimed.

    Returns:
        A process exit code — 1 when any overlay is gone or orphaned.
    """
    # Newest row first, so the first row per (tracker, LB) is the seed
    # currently in force; earlier attempts have been superseded. Both TUIT and
    # WTRF seeds are covered (TODO-376).
    latest: dict[tuple[str, int], str] = {}
    with database.get_connection() as conn:
        for tracker, table in (("tuit", "tuit_downloads"), ("wtrf", "wtrf_downloads")):
            rows = conn.execute(
                f"SELECT lb_number, seed_folder FROM {table} "  # noqa: S608 — fixed literals
                "WHERE seed_folder IS NOT NULL AND seed_folder <> '' "
                "AND lb_number IS NOT NULL ORDER BY attempted_at DESC, id DESC"
            ).fetchall()
            for lb_number, folder in rows:
                latest.setdefault((tracker, int(lb_number)), folder)

    if not latest:
        print("No seed overlays recorded.")
        return 0

    collection_roots = [
        m["root_path"] for m in database.get_collection_mounts() if m.get("root_path")
    ]

    print(f"\n{len(latest)} recorded seed folder(s):\n")
    orphans = 0
    gone = 0
    pinned_total = 0
    for (tracker, lb_number), folder in sorted(latest.items(), key=lambda kv: kv[0][::-1]):
        status = overlay_status(folder)
        label = f"LB-{lb_number:05d} {tracker.upper()}"
        kind = (
            "direct" if any(folder.startswith(r) for r in collection_roots)
            else "overlay"
        )
        if not status.exists:
            gone += 1
            print(f"  {label}  GONE      {folder}")
            continue
        flag = "ORPHANED" if status.orphaned else "ok      "
        if status.orphaned:
            orphans += 1
            pinned_total += status.pinned_bytes
        print(f"  {label}  {flag}  [{kind}] {folder}")
        print(f"           {status.summary()}")

    if gone:
        print(
            f"\n{gone} recorded seed folder(s) no longer exist on disk. "
            f"qBittorrent reports those torrents as 'missingFiles' and stops "
            f"seeding them — rebuild the overlay, then force a recheck."
        )
    if orphans:
        print(
            f"\n{orphans} overlay(s) now hold the only copy of their audio "
            f"({pinned_total / 1e9:.2f} GB). Their collection folder was deleted "
            f"or moved to another drive. tools/overlay_rehome.py rebuilds them on "
            f"the collection folder's new drive and frees the old copy (dry run "
            f"by default)."
        )
    if gone or orphans:
        return 1
    print("\nAll overlays still share their audio with the collection.")
    return 0


def _db_time() -> str:
    """The database's own clock, which stamps ``last_seen_at``."""
    return database.get_connection().execute("SELECT CURRENT_TIMESTAMP").fetchone()[0]


def _sync_history(session, args) -> int:
    """Scrape TUIT's live history (/tour, /venue) into the local DB.

    Args:
        session: Authenticated TUIT session.
        args: Parsed CLI arguments.

    Returns:
        Process exit code.
    """
    if args.sync_tours:
        shows = tuit_scraper.fetch_tour_shows(session, delay=args.delay)
        if not shows:
            print("No tour rows parsed — the site layout may have changed.",
                  file=sys.stderr)
            return 1
        circ = sum(1 for s in shows if s.circulating)
        if args.dry_run:
            print(f"tours: {len(shows)} shows, {circ} circulating (dry run)")
        else:
            since = _db_time()
            written = database.upsert_tuit_shows([s.as_dict() for s in shows])
            tours = sorted({s.tour for s in shows})
            gone = database.prune_tuit_rows(
                "tuit_shows", since, f"tour IN ({','.join('?' * len(tours))})", tuple(tours))
            print(f"tuit_shows: {gone} rows removed that the site no longer lists")
            print(f"tuit_shows: {written} rows written, {circ} circulating, "
                  f"{len(shows) - circ} with no circulating tape")

    if args.sync_venues:
        venues = tuit_scraper.fetch_venues(
            session, delay=args.delay, max_pages=args.venue_pages
        )
        if not venues:
            print("No venue rows parsed — the site layout may have changed.",
                  file=sys.stderr)
            return 1
        if args.dry_run:
            print(f"venues: {len(venues)} rows (dry run)")
        else:
            written = database.upsert_tuit_venues([v.as_dict() for v in venues])
            recovered = database.backfill_tuit_venues_from_shows()
            print(f"tuit_venues: {written} rows written "
                  f"({len(venues)} scraped, the register's unstable pagination "
                  f"repeats rows), {recovered} more recovered from tuit_shows")

    if (args.sync_tours or args.sync_venues) and not args.dry_run:
        # TODO-338: venue_xref is derived from tuit_shows/tuit_venues — rebuild it.
        from backend import venue_xref
        stats = venue_xref.refresh(database.get_connection())
        print(f"venue_xref: {stats['written']} links ({stats['date_links']} by date, "
              f"{stats['name_links']} by name)")

    if args.sync_songs:
        songs = tuit_scraper.fetch_songs(session, delay=args.delay)
        if not songs:
            print("No songbook rows parsed — the site layout may have changed.",
                  file=sys.stderr)
            return 1
        if args.dry_run:
            print(f"songs: {len(songs)} in the songbook (dry run)")
            return 0

        since = _db_time()
        database.upsert_tuit_songs([s.as_dict() for s in songs])
        gone = database.prune_tuit_rows("tuit_songs", since)
        done = set() if args.rescan else database.get_tuit_scraped_songs()
        queue = [s for s in songs if s.song not in done]
        if done:
            logger.info("  resuming: %d song page(s) already read", len(done))
        if args.song_limit:
            queue = queue[:args.song_limit]
        total = 0
        for n, song in enumerate(queue, 1):
            perfs = tuit_scraper.fetch_song_performances(
                session, song, delay=args.delay
            )
            if not perfs:
                logger.warning("  %s: no performances parsed", song.song)
                continue
            read_at = _db_time()
            total += database.upsert_tuit_song_performances(
                [p.as_dict() for p in perfs]
            )
            gone += database.prune_tuit_rows(
                "tuit_song_performances", read_at, "song = ?", (song.song,))
            database.upsert_tuit_songs([{
                **song.as_dict(),
                "n_listed": len(perfs),
                "scraped_at": datetime.now(UTC).isoformat(timespec="seconds"),
            }])
            logger.info("  [%d/%d] %s: %d performance(s)",
                        n, len(queue), song.song, len(perfs))
        print(f"tuit_songs: {len(songs)} songs, "
              f"tuit_song_performances: {total} rows over {len(queue)} song page(s)")
        gone += database.prune_tuit_rows(
            "tuit_song_performances", _db_time(),
            "song NOT IN (SELECT song FROM tuit_songs)", max_share=1)
        print(f"{gone} rows removed that the site no longer lists")

    return 0


def _seed_options(args) -> SeedOptions:
    """Translate parsed CLI arguments into a tracker_seed option set.

    Args:
        args: Parsed CLI arguments.

    Returns:
        The SeedOptions describing this run's TUIT seeding policy.
    """
    return SeedOptions(
        tracker="tuit",
        overlay=args.overlay,
        overlay_root=args.overlay_root,
        refetch_sidecars=args.refetch_sidecars,
        max_fetch_mb=args.max_fetch_mb,
        allow_partial_overlay=args.allow_partial_overlay,
        paused=args.paused,
    )


def _refresh_from_listing(session, args) -> int:
    """Update listing-borne columns from /browse without detail fetches.

    The detail page never names a taper, so a recording synced through the
    RSS path before the feed's ``taped by`` was parsed has none. The listing
    does, and one pass over its pages is cheap.

    Args:
        session: Authenticated TUIT session.
        args: Parsed CLI arguments (``--start-page``..``--pages`` bounds the walk).

    Returns:
        Process exit code.
    """
    seen = updated = skipped = 0
    for page in range(args.start_page, args.pages + 1):
        rows, total, _ = tuit_scraper.fetch_browse_page(
            session, page=page, delay=args.delay
        )
        if page == 1 and total:
            logger.info("TUIT catalogue: %s recordings", f"{total:,}")
        if not rows:
            logger.info("  page %d empty — stopping", page)
            break
        for row in rows:
            if not row.rec_id:
                continue
            seen += 1
            if database.get_tuit_recording(row.rec_id) is None:
                skipped += 1
                continue
            fields = {"rec_id": row.rec_id}
            if row.taper:
                fields["taper"] = row.taper
            if row.uploader_url:
                fields["uploader_url"] = row.uploader_url
            if row.added_at:
                fields["added_at"] = row.added_at
            for attr in ("seeders", "leechers", "snatched"):
                if getattr(row, attr) is not None:
                    fields[attr] = getattr(row, attr)
            if args.dry_run:
                updated += 1
                continue
            database.upsert_tuit_recording(fields)
            updated += 1
        logger.info("  page %d: %d row(s), %d updated so far", page, len(rows), updated)
    print(f"listing refresh: {seen} rows seen, {updated} updated, "
          f"{skipped} not in tuit_recordings (skipped)"
          + (" [dry run]" if args.dry_run else ""))
    return 0


def load_crawl_state(path: str | Path) -> dict:
    """Read the crawl cursor file.

    Args:
        path: Cursor JSON path.

    Returns:
        Dict with at least ``next_page`` (>= 1); defaults when missing/corrupt.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        data["next_page"] = max(1, int(data.get("next_page", 1)))
        return data
    except (OSError, ValueError, TypeError, AttributeError):
        return {"next_page": 1}


def save_crawl_state(path: str | Path, state: dict) -> None:
    """Atomically persist the crawl cursor (temp file + rename).

    Args:
        path: Cursor JSON path.
        state: State dict to write.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def _needs_detail(rec_id: int) -> bool:
    """True when ``rec_id`` has no stored detail page (absent or listing-only stub)."""
    existing = database.get_tuit_recording(rec_id)
    return existing is None or not existing.get("files_json")


def _crawl(session, args) -> int:
    """Run one bounded slice of the resumable catalogue crawl.

    Reads the cursor, walks up to ``--max-pages`` listing pages, fetches detail
    for recordings missing from ``tuit_recordings`` (up to ``--max-details``),
    and persists the next page. A failed listing fetch leaves the cursor on the
    failing page; an empty page past the end wraps the cursor to 1.

    Args:
        session: Authenticated TUIT session.
        args: Parsed CLI arguments.

    Returns:
        Process exit code (1 on a listing fetch failure).
    """
    state = load_crawl_state(args.crawl_state)
    page = state["next_page"]
    pages_done = fetched = known = 0
    counts: dict[str, int] = {}
    rc = 0
    wrapped = False
    while pages_done < max(1, args.max_pages):
        rows, total, _html = tuit_scraper.fetch_browse_page(
            session, page=page, delay=args.delay
        )
        if not rows and total is None:
            logger.warning("  page %d: listing fetch failed - cursor held", page)
            rc = 1
            break
        if total:
            state["catalogue_total"] = total
        if not rows:
            logger.info("  page %d empty - end of catalogue, wrapping to 1", page)
            page, wrapped = 1, True
            state["last_complete_at"] = datetime.now(UTC).isoformat()
            break
        cut_short = False
        for row in rows:
            if not row.rec_id:
                continue
            if not _needs_detail(row.rec_id):
                known += 1
                continue
            if fetched >= args.max_details:
                cut_short = True
                break
            fetched += 1
            if args.dry_run:
                continue
            status = _sync_one(session, row.rec_id, row, args)
            counts[status] = counts.get(status, 0) + 1
        if cut_short:
            logger.info("  page %d cut short at --max-details=%d", page, args.max_details)
            break
        pages_done += 1
        page += 1
    state["next_page"] = page
    state["last_run_at"] = datetime.now(UTC).isoformat()
    if not args.dry_run:
        save_crawl_state(args.crawl_state, state)
    total_txt = f", catalogue={state['catalogue_total']:,}" if state.get("catalogue_total") else ""
    counts_txt = "  " + " ".join(f"{k}={v}" for k, v in sorted(counts.items())) if counts else ""
    print(f"crawl: {pages_done} page(s), {fetched} detail fetch(es), {known} already stored, "
          f"next_page={page}" + (" (wrapped)" if wrapped else "") + total_txt + counts_txt
          + (" [dry run]" if args.dry_run else ""))
    return rc


def _check_is_due(args) -> bool:
    """Whether the last complete removal check is at least --every-days old."""
    last = load_crawl_state(args.removed_state).get("last_complete_at")
    if not args.every_days or not last:
        return True
    age = datetime.now(UTC) - datetime.fromisoformat(last)
    return age.total_seconds() >= args.every_days * 86400


def _read_listing(session, delay: float) -> dict[int, object] | None:
    """Read every /browse page.

    Args:
        session: Authenticated TUIT session.
        delay: Seconds between requests.

    Returns:
        BrowseRow by recording id, or None when the listing was not read whole.
    """
    listed: dict[int, object] = {}
    page, last, total = 1, 1, None
    while page <= last:
        rows, total, html = tuit_scraper.fetch_browse_page(session, page=page, delay=delay)
        shown = tuit_scraper.browse_pages(html)
        if not rows or not shown or not total:
            logger.warning("  page %d: listing not readable - check abandoned", page)
            return None
        last = shown[1]
        listed.update((r.rec_id, r) for r in rows if r.rec_id)
        page += 1
    logger.info("TUIT listing: %d page(s), %d of %d recordings", last, len(listed), total)
    if len(listed) < MIN_LISTING_SHARE * total:
        logger.warning("  too few recordings found - check abandoned")
        return None
    return listed


def _check_removed(session, args) -> int:
    """Date the stored recordings that are gone from TUIT.

    The listing can repeat and drop rows between pages, so being unlisted only
    makes a recording a candidate; its own page must answer "not found" too.
    Nothing is marked unless a recording that is listed still answers "found".

    Args:
        session: Authenticated TUIT session.
        args: Parsed CLI arguments.

    Returns:
        Process exit code (1 when the check could not be completed).
    """
    listed = _read_listing(session, args.delay)
    if listed is None:
        return 1
    with database.get_connection() as conn:
        stored = {r["rec_id"]: r["removed_at"] for r in conn.execute(
            "SELECT rec_id, removed_at FROM tuit_recordings")}
    candidates = sorted(i for i, gone in stored.items() if i not in listed and not gone)
    if candidates and not tuit_scraper.recording_exists(
            session, next(iter(listed)), delay=args.delay):
        logger.warning("  a listed recording did not answer - check abandoned")
        return 1
    logger.info("%d stored recording(s) are not listed; asking for each", len(candidates))
    answers = {i: tuit_scraper.recording_exists(session, i, delay=args.delay)
               for i in candidates}
    gone = [i for i, a in answers.items() if a is False]
    unclear = sum(a is None for a in answers.values())
    new = [i for i in listed if i not in stored]

    marked = back = added = 0
    if not args.dry_run:
        back = database.mark_tuit_seen(
            [i for i in listed if i in stored] + [i for i, a in answers.items() if a])
        marked = database.mark_tuit_removed(gone)
        added = sum(_sync_one(session, i, listed[i], args) != "failed"
                    for i in new[:args.max_details])
        if not unclear:
            save_crawl_state(args.removed_state,
                             {"last_complete_at": datetime.now(UTC).isoformat()})
        from tools import tuit_export
        tuit_export.export()
    print(f"removal check: {len(listed)} listed, {len(gone)} gone ({marked} newly marked), "
          f"{back} back, {len(new)} not stored yet ({added} added), {unclear} unclear"
          + (" [dry run]" if args.dry_run else ""))
    return 1 if unclear else 0


def _sync_one(session, rec_id: int, row, args) -> str:
    """Fetch, store and optionally seed a single recording.

    Args:
        session: Authenticated TUIT session.
        rec_id: Site recording id.
        row: The BrowseRow that led here, or None.
        args: Parsed CLI arguments.

    Returns:
        A short status word for the summary counter.
    """
    html_dir = None if args.no_save_html else args.html_dir
    rec = tuit_scraper.fetch_recording(
        session, rec_id, delay=args.delay, html_dir=html_dir
    )
    if rec is None:
        logger.warning("  rec %s: detail page unavailable", rec_id)
        if args.fetch_torrents:
            # Record the attempt. A recording pulled from the tracker never
            # gets further than this, and without a row the retry queue has no
            # attempt count to give up on, so it would re-fetch the 404 hourly.
            database.add_tuit_download(
                rec_id, None, None, "failed", error="detail page unavailable"
            )
        return "failed"
    if row is not None:
        tuit_scraper.merge_row_into_recording(rec, row)

    stored = rec.as_dict()
    stored.pop("lineage_nodes", None)
    stored.pop("setlist", None)
    stored.pop("files", None)
    stored.pop("siblings", None)
    stored.update(tuit_scraper.recording_to_json_fields(rec))
    if row is not None:
        if row.added_at:
            stored["added_at"] = row.added_at
        if row.uploader_url:
            stored["uploader_url"] = row.uploader_url
    if not rec.taper:
        # The detail page never names a taper; only a listing row or feed item
        # does. A re-sync without one (retry, --rec) must not blank the value
        # an earlier browse pass stored.
        stored.pop("taper", None)

    database.upsert_tuit_recording(stored)
    logger.info(
        "  stored rec %s | LB-%s | %s | %s | %s | %s files | %s",
        rec.rec_id, rec.lb_number or "?", rec.date_str or "?",
        rec.title or rec.venue, rec.source_type, rec.n_files or "?", rec.quality,
    )

    if not args.fetch_torrents:
        return "stored"

    result = tuit_scraper.download_torrent(
        session, rec, args.torrent_dir, delay=args.delay
    )
    if not result["ok"]:
        database.add_tuit_download(
            rec.rec_id, rec.lb_number, None, "failed", error=result["error"]
        )
        logger.warning("  torrent: %s", result["error"])
        return "failed"

    torrent_path = result["torrent_path"]
    logger.info("  torrent: %s", torrent_path)

    if not args.seed:
        database.add_tuit_download(
            rec.rec_id, rec.lb_number, torrent_path, "downloaded"
        )
        return "downloaded"

    opts = _seed_options(args)
    # `seed_details` comes back carrying what the overlay repair changed, which
    # decides whether qBittorrent has to be told to re-hash (TODO-337).
    seed_details: dict = {}
    folder, reason = find_seedable_folder(
        rec.lb_number, torrent_path, opts, details=seed_details
    )
    if folder is None:
        database.add_tuit_download(
            rec.rec_id, rec.lb_number, torrent_path, "not_seeded", error=reason
        )
        logger.info("  seed: skipped, folder untouched — %s", reason)
        return "not_seeded"

    dl_id = database.add_tuit_download(
        rec.rec_id, rec.lb_number, torrent_path, "downloaded", seed_folder=folder
    )
    qbt = qbt_seed(torrent_path, folder, opts)
    if qbt.get("ok"):
        database.update_tuit_download(dl_id, {
            "status": "qbt_added",
            "qbt_added_at": datetime.now(UTC).isoformat(),
        })
        if qbt.get("already_present"):
            logger.info("  seed: already in qBittorrent, nothing to do")
        else:
            logger.info("  seed: qBittorrent added, seeding from %s (%s)",
                        folder, reason)
        # An already-present torrent was hashed before the overlay repair
        # swapped a file, so it keeps reporting the old shortfall until it is
        # told to look again.
        recheck_repaired_seed(folder, seed_details, qbt)
        return "qbt_added"

    database.update_tuit_download(dl_id, {
        "status": "failed", "error": qbt.get("error", "qbt add failed"),
    })
    logger.warning("  seed: qBittorrent refused — %s", qbt.get("error"))
    return "failed"


def _rss_window_may_have_rolled(
    items: list, skipped_known: int, known_ids: set, args
) -> bool:
    """Return True when the RSS poll cannot prove it saw every new upload.

    The feed is a rolling window of the newest ``RSS_WINDOW`` uploads. One
    already-known item in it is proof the window still overlaps what we hold,
    so nothing fell off the end. A *full* window with zero overlap is the only
    ambiguous case: either exactly that many uploads landed since the last
    poll, or more did and the surplus rolled off unseen.

    Args:
        items: Feed items as returned by ``fetch_rss``.
        skipped_known: How many feed items were already in the database.
        known_ids: Recording ids already downloaded; empty on a first run.
        args: Parsed CLI arguments.

    Returns:
        True if the /browse backfill should run.
    """
    if not args.rss_backfill_pages or args.rescan:
        return False
    # An empty known_ids is a first run (or --rescan), not a rolled window —
    # backfilling there would page the whole catalogue for no reason.
    if not known_ids:
        return False
    return len(items) >= tuit_scraper.RSS_WINDOW and skipped_known == 0


def _rss_backfill(session, args, known_ids: set, rows_by_id: dict,
                  queue: list) -> tuple[int, bool]:
    """Page /browse newest-first to recover uploads the RSS window dropped.

    Stops as soon as a page contains a recording we already hold — that
    re-establishes the overlap the feed failed to prove — or after
    ``--rss-backfill-pages`` pages. Mutates ``rows_by_id`` and ``queue`` in
    place, appending recovered ids after the ones the feed supplied.

    Args:
        session: Authenticated TUIT session.
        args: Parsed CLI arguments.
        known_ids: Recording ids already downloaded.
        rows_by_id: Map of recording id to BrowseRow, extended here.
        queue: Recording ids to sync, extended here.

    Returns:
        A tuple of (how many already-known recordings the backfill skipped,
        whether the cap was exhausted without ever re-establishing overlap —
        the gap may exceed ``--rss-backfill-pages`` and reach further back
        than this run could see).
    """
    logger.warning(
        "  RSS returned a full %d-item window with no overlap — uploads may "
        "have rolled off the feed; backfilling from /browse (max %d page(s))",
        tuit_scraper.RSS_WINDOW, args.rss_backfill_pages,
    )
    skipped = 0
    recovered = 0
    for page in range(1, args.rss_backfill_pages + 1):
        rows, _total, _html = tuit_scraper.fetch_browse_page(
            session, page=page, delay=args.delay
        )
        if not rows:
            break
        overlap = False
        for row in rows:
            if not row.rec_id:
                continue
            if row.rec_id in known_ids:
                overlap = True
                if row.rec_id not in rows_by_id:
                    skipped += 1
                continue
            if row.rec_id in rows_by_id:
                continue
            rows_by_id[row.rec_id] = row
            queue.append(row.rec_id)
            recovered += 1
        if overlap:
            logger.info("  backfill: overlap re-established on page %d", page)
            break
    else:
        # Every fetched page — including the oldest, the last one we looked
        # at — had rows outside known_ids, so at least
        # rss_backfill_pages * 50 uploads landed since the last successful
        # poll. The true gap may run further back than the cap let us see.
        logger.warning(
            "  backfill: still no overlap after %d page(s) — the upload gap "
            "may exceed --rss-backfill-pages=%d; run --pages N by hand to "
            "reach further back", args.rss_backfill_pages, args.rss_backfill_pages,
        )
        logger.info(
            "  backfill: recovered %d recording(s) the feed did not name",
            recovered,
        )
        return skipped, True
    logger.info("  backfill: recovered %d recording(s) the feed did not name",
                recovered)
    return skipped, False


def main() -> int:
    """Entry point. Returns a process exit code."""
    args = _build_parser().parse_args()
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    if args.set_credentials:
        return _set_credentials(args.delay)

    if args.set_rss_key:
        return _set_rss_key(args.delay)

    database.init_db()

    if args.check_overlays:
        return _check_overlays()

    if args.check_removed and not _check_is_due(args):
        print("removal check: not due yet")
        return 0

    session = tuit_scraper.get_session(
        args.username, args.password, delay=args.delay
    )
    if session is None:
        print("TUIT login failed — check the keyring credentials.", file=sys.stderr)
        return 1

    if args.sync_tours or args.sync_venues or args.sync_songs:
        return _sync_history(session, args)

    if args.check_removed:
        return _check_removed(session, args)

    if args.crawl:
        return _crawl(session, args)

    if args.listing_only:
        if not args.pages:
            print("--listing-only needs --pages N.", file=sys.stderr)
            return 2
        return _refresh_from_listing(session, args)

    rows_by_id: dict[int, object] = {}
    queue: list[int] = []
    known_ids = set() if args.rescan else database.get_tuit_download_rec_ids()
    skipped_known = 0
    backfill_gap_exceeds_cap = False

    if args.rec:
        queue = list(dict.fromkeys(args.rec))
    elif args.rss:
        items = tuit_scraper.fetch_rss(delay=args.delay)
        for item in items:
            if not item.rec_id or item.rec_id in rows_by_id:
                continue
            if item.rec_id in known_ids:
                skipped_known += 1
                continue
            # A sparse BrowseRow: the feed is the only place a feed-discovered
            # recording's taper appears (the detail page has none), so it has
            # to reach merge_row_into_recording. Everything else stays blank
            # and the detail page fills it.
            rows_by_id[item.rec_id] = item.as_browse_row()
            queue.append(item.rec_id)
        if not queue and not skipped_known:
            print("RSS returned nothing — store a passkey with --set-rss-key.",
                  file=sys.stderr)
            return 1
        if _rss_window_may_have_rolled(items, skipped_known, known_ids, args):
            backfill_skipped, backfill_gap_exceeds_cap = _rss_backfill(
                session, args, known_ids, rows_by_id, queue
            )
            skipped_known += backfill_skipped
    elif args.pages:
        for page in range(1, args.pages + 1):
            rows, total, _ = tuit_scraper.fetch_browse_page(
                session, page=page, delay=args.delay
            )
            if page == 1 and total:
                logger.info("TUIT catalogue: %s recordings", f"{total:,}")
            for row in rows:
                if not row.rec_id or row.rec_id in rows_by_id:
                    continue
                if row.rec_id in known_ids:
                    skipped_known += 1
                    continue
                rows_by_id[row.rec_id] = row
                queue.append(row.rec_id)
    else:
        page = 1
        while len(queue) < args.limit:
            rows, _total, _html = tuit_scraper.fetch_browse_page(
                session, page=page, delay=args.delay
            )
            if not rows:
                break
            for row in rows:
                if not row.rec_id or row.rec_id in rows_by_id:
                    continue
                if row.rec_id in known_ids:
                    skipped_known += 1
                    continue
                rows_by_id[row.rec_id] = row
                queue.append(row.rec_id)
                if len(queue) >= args.limit:
                    break
            page += 1

    # Re-queue partial attempts first: they already cost a fetch, and a
    # recording stranded by a dead client is invisible to known_ids forever
    # (any tuit_downloads row excludes it).
    if args.fetch_torrents and not args.no_retry and not args.rec:
        retry = database.get_tuit_retry_rec_ids(
            include_unseeded=args.retry_unseeded,
            limit=args.retry_limit or None,
            max_attempts=args.retry_max_attempts,
        )
        new_retries = [r for r in retry if r not in rows_by_id]
        if new_retries:
            logger.info("  re-queued %d recording(s) from earlier attempts",
                        len(new_retries))
            queue = new_retries + queue
            for rec_id in new_retries:
                rows_by_id.setdefault(rec_id, None)

    if skipped_known:
        logger.info(
            "  skipped %s already-scanned recording(s) (use --rescan to include)",
            skipped_known,
        )

    if not queue:
        if backfill_gap_exceeds_cap:
            print(
                "Nothing to sync, but the RSS backfill exhausted "
                f"--rss-backfill-pages={args.rss_backfill_pages} without "
                "re-establishing overlap — the gap may exceed the cap.",
                file=sys.stderr,
            )
            return 1
        print("Nothing to sync.")
        return 0

    if args.dry_run:
        print(f"\n[dry-run] {len(queue)} recording(s) would be synced:")
        for rec_id in queue:
            row = rows_by_id.get(rec_id)
            if row is None or not row.date_str:
                print(f"  rec {rec_id}" + (f"  taper={row.taper}" if row and row.taper else ""))
            else:
                print(f"  rec {rec_id:>6}  LB-{row.lb_number or '?':<7} "
                      f"{row.date_str:<12} {row.source_type:<4} "
                      f"{row.venue_location[:44]}")
        print("\nNo requests beyond the listing were sent.")
        return 0

    print(f"\nTUIT sync — {len(queue)} recording(s) | delay={args.delay}s")
    counts: dict[str, int] = {}
    for i, rec_id in enumerate(queue, 1):
        print(f"[{i}/{len(queue)}] rec {rec_id}")
        status = _sync_one(session, rec_id, rows_by_id.get(rec_id), args)
        counts[status] = counts.get(status, 0) + 1

    print("\n" + "  ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    if backfill_gap_exceeds_cap:
        print(
            "RSS backfill gap may exceed --rss-backfill-pages="
            f"{args.rss_backfill_pages} — see the WARNING above.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
