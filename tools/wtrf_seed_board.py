#!/usr/bin/env python3
"""Walk the WTRF board and seed every post the collection can already supply.

The seeding counterpart of ``tools/wtrf_fetch_missing.py``, which goes the
other way and fetches recordings *not* held. This crawls the board itself —
newest first, then backwards in time — so old posts whose swarm has died get a
seeder again.

Every topic seen is written to ``wtrf_downloads``, which doubles as the resume
state: re-running walks the same pages but only stops on topics never tried.
A full overlay drive stops the walk and marks that topic ``disk_full``, which
does not count as tried — once space is freed, ``--resume`` starts there again.

Examples::

    # What would the newest two pages do? No requests for torrents, no seeding.
    tools/wtrf_seed_board.py --pages 2 --dry-run

    # Seed the newest page for real.
    tools/wtrf_seed_board.py --pages 1

    # Pick up a deep walk where it stopped: probe for the first page that is
    # mostly unattempted, back up one page, and walk on from there.
    tools/wtrf_seed_board.py --resume --limit 5000

    # Work backwards through the board until 40 topics have been attempted,
    # however many pages that takes. --limit governs, --pages is ignored.
    tools/wtrf_seed_board.py --start-page 12 --limit 40

    # Catch up on new posts: walk from the newest page until a whole page's
    # worth of topics in a row were already attempted.
    tools/wtrf_seed_board.py --limit 5000 --stop-after-seen 20

    # Ten pages, however many topics they hold.
    tools/wtrf_seed_board.py --start-page 12 --pages 10
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from dataclasses import replace
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import db as database  # noqa: E402
from backend.credentials import SERVICE_WTRF, get_credentials  # noqa: E402
from backend.forum_poster import _get_session  # noqa: E402
from backend.paths import DATA_DIR  # noqa: E402
from backend.tracker_seed import SeedOptions  # noqa: E402
from backend.wtrf_board import (  # noqa: E402
    TOPICS_PER_PAGE,
    attempted_topics,
    board_page_count,
    board_page_url,
    parse_board_page,
    seed_board,
)
from backend.wtrf_short import (  # noqa: E402
    MAX_AGE_DAYS,
    MAX_PIECES,
    candidates,
    seed_short,
    sweep,
)

logger = logging.getLogger("wtrf_seed_board")


def _build_parser() -> argparse.ArgumentParser:
    """Return the CLI argument parser.

    Returns:
        The configured parser.
    """
    p = argparse.ArgumentParser(
        description="Seed WTRF posts whose recordings are already in the "
                    "collection, walking the board newest-first.",
        epilog="Attempts are recorded in wtrf_downloads; re-runs skip what was "
               "already tried unless --rescan is given.",
    )
    p.add_argument("--board-id", type=int, default=None,
                   help="WTRF SMF board number (default: the wtrf_board_id meta "
                        "key, or 16).")
    p.add_argument("--start-page", type=int, default=1,
                   help=f"Board page to start on, 1 = newest (default: 1). "
                        f"Page N covers topics {TOPICS_PER_PAGE}(N-1)"
                        f"..{TOPICS_PER_PAGE}N.")
    p.add_argument("--resume", action="store_true",
                   help="Find the start page automatically: binary-search the "
                        "board for the first page whose topics are mostly "
                        "unattempted, then start one page before it. "
                        "Overrides --start-page.")
    p.add_argument("--pages", type=int, default=None,
                   help=f"How many listing pages to walk this run "
                        f"(default: 1, i.e. {TOPICS_PER_PAGE} topics — or as "
                        f"many as --limit needs when --limit is given alone).")
    p.add_argument("--limit", type=int, default=None,
                   help="Stop after this many topics have been attempted. "
                        "Topics skipped as already-seen do not count. Given "
                        "without --pages, the walk keeps going back through "
                        "the board until the limit is filled.")
    p.add_argument("--stop-after-seen", type=int, default=None, metavar="N",
                   help="Stop once N topics in a row were already attempted — "
                        "the walk has caught up with earlier runs. "
                        f"{TOPICS_PER_PAGE} = one full page of known topics.")
    p.add_argument("--delay", type=float, default=2.0,
                   help="Seconds between HTTP requests (default: 2.0). "
                        "Be polite.")
    p.add_argument("--rescan", action="store_true",
                   help="Re-attempt topics that already have a wtrf_downloads "
                        "row (default: skip them, which is how a run resumes).")
    p.add_argument("--include-missing", action="store_true",
                   help="Also handle posts whose recording is not in the "
                        "collection — downloads the torrent so the swarm can "
                        "supply it. Off by default: this tool seeds.")
    p.add_argument("--save-path", default=str(DATA_DIR / "downloads" / "wtrf"),
                   help="Directory for downloaded .torrent files "
                        "(default: data/downloads/wtrf/).")
    p.add_argument("--fill-short", type=int, default=None, metavar="N",
                   help="No walk: seed the N youngest torrents that were refused "
                        "for a few missing pieces, up to --short-max-age days old.")
    p.add_argument("--dry-run", action="store_true",
                   help="Resolve each post and report, but download nothing "
                        "and seed nothing.")
    p.add_argument("--verbose", "-v", action="store_true",
                   help="Enable DEBUG logging.")

    seeding = p.add_argument_group("seeding policy")
    seeding.add_argument("--no-overlay", dest="overlay", action="store_false",
                         help="Refuse a post unless the collection folder can "
                              "seed in place (default: assemble an overlay "
                              "under <mount>/WTRF Seeds; the collection is "
                              "never written to).")
    seeding.add_argument("--overlay-root", default="",
                         help="Where overlays are created. Default "
                              "<mount>/WTRF Seeds, chosen on the source's own "
                              "filesystem so hardlinks work.")
    seeding.add_argument("--no-refetch-sidecars", dest="refetch_sidecars",
                         action="store_false",
                         help="Do not re-download sidecars from losslessbob.com "
                              "when the crawl's stored copy is the wrong size "
                              "(default: re-fetch; often the difference between "
                              "99.7%% and a fully local 100%%).")
    seeding.add_argument("--max-fetch-mb", type=float, default=25.0,
                         help="Refuse an overlay that would still leave more "
                              "than this many MB for the swarm (default: 25).")
    seeding.add_argument("--allow-partial-overlay",
                         dest="allow_partial_overlay", action="store_true",
                         help="Accept an overlay that still hashes short; the "
                              "remainder downloads into the overlay, never the "
                              "collection. Off by default: the walk reaches old "
                              "topics whose swarms never finish them (TODO-376 — "
                              "1,096 such seeds were retired). Use it only for "
                              "fresh posts.")
    seeding.add_argument("--no-allow-partial-overlay",
                         dest="allow_partial_overlay", action="store_false",
                         help=argparse.SUPPRESS)  # the default now; kept for old scripts
    seeding.add_argument("--short-max-age", type=float, default=MAX_AGE_DAYS, metavar="DAYS",
                         help=f"Seed a torrent made at most DAYS ago even when up "
                              f"to {MAX_PIECES} pieces, or only scans and texts, are missing; the next run "
                              f"removes it if the swarm did not complete it "
                              f"(default: {MAX_AGE_DAYS:g}; 0 = never).")
    seeding.add_argument("--paused", action="store_true",
                         help="Add each torrent to qBittorrent stopped.")
    return p


def _seed_options(args: argparse.Namespace) -> SeedOptions:
    """Translate parsed CLI arguments into a tracker_seed option set.

    Args:
        args: Parsed CLI arguments.

    Returns:
        The SeedOptions describing this run's WTRF seeding policy.
    """
    return SeedOptions(
        tracker="wtrf",
        overlay=args.overlay,
        overlay_root=args.overlay_root,
        refetch_sidecars=args.refetch_sidecars,
        max_fetch_mb=args.max_fetch_mb,
        allow_partial_overlay=args.allow_partial_overlay,
        paused=args.paused,
        # The walk only ever seeds posts that exist on the board, so a private
        # lb_status does not apply here — see SeedOptions.allow_private.
        allow_private=True,
    )


def _find_resume_page(session: requests.Session, board_id: int,
                      delay: float) -> int:
    """Return the board page a deep walk should resume on.

    The board lists topics by first-post date, newest first, and a walk marks
    every topic it tries in ``wtrf_downloads`` — so attempted pages form a
    prefix of the board. A binary search over listing pages finds the first
    page where fewer than half the topics are attempted (a few scattered
    older rows from search-based fetches don't fool it), and the walk starts
    one page earlier; topics already attempted there are skipped for free.

    Args:
        session: Authenticated WTRF session.
        board_id: SMF board number.
        delay: Seconds to sleep between listing requests.

    Returns:
        A 1-based page number (1 when the board is unreadable or untouched).
    """
    count = board_page_count(session, board_id)
    if not count:
        logger.warning("resume: board page count unreadable — starting at page 1")
        return 1
    attempted = attempted_topics()

    def mostly_attempted(page: int) -> bool:
        time.sleep(delay)
        offset = (page - 1) * TOPICS_PER_PAGE
        resp = session.get(board_page_url(board_id, offset), timeout=30)
        topics = parse_board_page(resp.text, offset)
        done = sum(t.url in attempted for t in topics)
        logger.info("resume probe: page %d/%d — %d/%d attempted",
                    page, count, done, len(topics))
        return bool(topics) and done * 2 >= len(topics)

    lo, hi = 1, count + 1          # invariant: pages < lo done, pages >= hi not
    while lo < hi:
        mid = (lo + hi) // 2
        if mostly_attempted(mid):
            lo = mid + 1
        else:
            hi = mid
    start = max(1, lo - 1)
    if lo > count:
        logger.info("resume: every page is mostly attempted — sweeping the "
                    "last page for stragglers")
    logger.info("resume: frontier at page %d of %d — starting on page %d",
                lo, count, start)
    return start


def _fill_short(args: argparse.Namespace) -> int:
    """Seed torrents an earlier run refused for a few missing pieces.

    Args:
        args: Parsed CLI arguments.

    Returns:
        Process exit code.
    """
    rows = candidates(args.short_max_age)
    logger.info("%d refused torrent(s) up to %g days old lack at most %d pieces",
                len(rows), args.short_max_age, MAX_PIECES)
    opts = replace(_seed_options(args), allow_partial_overlay=True,
                   max_short_pieces=MAX_PIECES)
    seeded = 0
    for row in rows[:args.fill_short]:
        if args.dry_run:
            logger.info("LB-%05d %4.1f days %s", row["lb_number"], row["age"],
                        row["topic_url"])
            continue
        result = seed_short(row, opts)
        seeded += result["ok"]
        logger.info("LB-%05d %4.1f days %s | %s", row["lb_number"], row["age"],
                    "seeded" if result["ok"] else "refused",
                    result["error"] or result["reason"])
        if result["disk_full"]:
            return 1
    logger.info("done: %d seeded", seeded)
    return 0


def main() -> int:
    """Run the board walk.

    Returns:
        Process exit code — 0 unless the crawl could not start.
    """
    args = _build_parser().parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    database.init_db()

    if args.fill_short is not None:
        return _fill_short(args)
    if not args.dry_run:
        try:
            logger.info("short seeds: %(done)d completed, %(removed)d removed, "
                        "%(waiting)d waiting, %(failed)d failed", sweep())
        except Exception:  # the walk is still worth doing
            logger.exception("short seeds: could not be checked")

    dest = Path(args.save_path)
    dest.mkdir(parents=True, exist_ok=True)

    session = None
    if args.resume:
        username, password = get_credentials(SERVICE_WTRF)
        session = _get_session(username, password) if username and password else None
        if session is None:
            logger.error("resume: WTRF login failed — check the stored credentials")
            return 1
        board_id = args.board_id or int(database.get_meta("wtrf_board_id") or 16)
        args.start_page = _find_resume_page(session, board_id, args.delay)

    start_offset = max(0, args.start_page - 1) * TOPICS_PER_PAGE

    # --limit governs the run: walk as far back as it takes to fill it, rather
    # than stopping at a page count the limit never reaches.
    if args.limit is not None:
        if args.pages is not None:
            logger.info("--limit %d given: ignoring --pages %d, the walk runs "
                        "until the limit is filled", args.limit, args.pages)
        pages = None
    else:
        pages = 1 if args.pages is None else args.pages

    exit_code = 0
    for event in seed_board(
        opts=_seed_options(args),
        dest_dir=dest,
        board_id=args.board_id,
        start_offset=start_offset,
        pages=pages,
        limit=args.limit,
        stop_after_seen=args.stop_after_seen,
        delay=args.delay,
        dry_run=args.dry_run,
        rescan=args.rescan,
        include_missing=args.include_missing,
        session=session,
        short_max_age_days=args.short_max_age or None,
    ):
        if event["event"] == "start":
            span = (f"pages {args.start_page}-{args.start_page + pages - 1}"
                    if pages is not None
                    else f"page {args.start_page} onwards, limit {args.limit}")
            logger.info("board %d: %s, %d topic(s) already attempted",
                        event["board_id"], span, event["known"])
        elif event["event"] == "topic":
            lb = f"LB-{event['lb_number']:05d}" if event["lb_number"] else "LB-?????"
            detail = event["error"] or event["reason"]
            logger.info("%-10s %-9s %-7s %s | %s", event["topic_id"], lb,
                        event["status"], event["title"][:58], detail[:90])
        else:
            if event.get("error"):
                logger.error("%s", event["error"])
                exit_code = 1
            logger.info("done: %d attempted, %d seeded, %d skipped, "
                        "%d refused, %d failed",
                        event.get("attempted", 0), event.get("seeded", 0),
                        event.get("skipped", 0), event.get("refused", 0),
                        event.get("failed", 0))

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
