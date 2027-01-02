"""Full-domain site crawler for losslessbob.wonderingwhattochoose.com.

Produces a complete offline mirror under ``data/site/`` whose relative links
work in a regular browser via ``file://``.  Uses ``If-Modified-Since`` for
efficient incremental updates — unchanged pages return HTTP 304 and cost only
one small request each.

Entry point: :func:`crawl`.
Status polling: :func:`get_crawler_status`.
Stop request: :func:`stop_crawler`.
"""
from __future__ import annotations

import hashlib
import logging
import random
import re
import threading
import time
from collections import deque
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from backend.db import (
    DB_PATH,
    create_scrape_session,
    finish_scrape_session,
    get_downloaded_urls,
    get_inventory_last_modified,
    get_known_pages,
    get_missing_attachment_urls,
    get_pending_urls,
    upsert_inventory,
)
from backend.db_queue import get_write_queue
from backend.html_utils import decode_html, rewrite_links
from backend.job_progress import SingleFlight
from backend.paths import SITE_BASE_URL, SITE_DIR, safe_join

_flight = SingleFlight("site-crawl")  # TODO-366: one run at a time

logger = logging.getLogger(__name__)

# ── Constants ─────────────────────────────────────────────────────────────────

BASE_URL    = SITE_BASE_URL
BASE_DOMAIN = urlparse(SITE_BASE_URL).netloc

# Real site entry point.  The domain root (/) serves a DreamHost placeholder.
SITE_HOME_URL = BASE_URL + "/LosslessBob.html"

# Extra seeds queued on every crawl as a safety net in case the home page
# restructures or doesn't link directly to the index pages.
SEED_URLS = [
    BASE_URL + "/bynumber/LBM-bynumber.html",                                    # master LB index (~13 000 entries)
    BASE_URL + "/detail/LB-bootleg-by-title.html",                               # bootleg title index
    BASE_URL + "/checksum_lookup/checksum_lookup_lb_zip_download.htm",           # flat-file download page
    BASE_URL + "/detail/LBM-year.html",                                          # entries by year index
]

_HEADERS = {"User-Agent": "LosslessBob-Archiver/1.0 (offline mirror)"}

# File extensions that are cached as raw bytes (no link rewriting)
_RAW_EXTS = {".txt", ".ffp", ".md5", ".st5", ".sha1", ".sha256",
             ".jpg", ".jpeg", ".png", ".gif", ".ico", ".css", ".js"}

# Everything under this path is an uploader's attachment, never a browsable page,
# and is mirrored byte-for-byte whatever its extension.  See is_rewritten_html.
_ATTACHMENT_PREFIX = "/files/"

_DETAIL_PAGE_RE = re.compile(r"/detail/LB-0*(\d+)\.html$", re.IGNORECASE)
_TITLE_RE = re.compile(rb"<title>[^<]*LB-?\s*\d+", re.IGNORECASE)   # on every entry page
_MAX_FAILED_IN_A_ROW = 10   # the site is down: stop instead of trying every page

# Extensions that are definitely not worth downloading
_SKIP_EXTS = {".mp3", ".flac", ".ape", ".wav", ".shn", ".m4a",
              ".zip", ".gz", ".tar", ".rar", ".exe", ".dmg",
              ".pdf", ".doc", ".docx", ".xls"}

# ── Shared crawler state ──────────────────────────────────────────────────────

_crawler_lock = threading.Lock()
_crawler_state: dict = {
    "running":       False,
    "stage":         "idle",     # idle | loading | crawling | done | stopped | error
    "current_url":   None,
    "last_url":      None,       # most recently finished URL …
    "last_result":   None,       # … and its outcome: fetched | 304 | 404 | skipped | failed
    "last_seq":      0,          # bumps per finished URL so pollers can spot new results
    "queue_size":    0,
    "fetched":       0,
    "not_modified":  0,
    "skipped":       0,
    "failed":        0,
    "not_found":     0,
    "session_id":    None,
    "message":       "",
    "stop_requested": False,
}


def get_crawler_status() -> dict:
    """Return a snapshot of the current crawler state."""
    with _crawler_lock:
        return dict(_crawler_state)


def stop_crawler() -> None:
    """Request the crawler to stop after the current URL."""
    with _crawler_lock:
        _crawler_state["stop_requested"] = True


def _set(**kwargs) -> None:
    with _crawler_lock:
        _crawler_state.update(kwargs)


def _done(url: str, result: str) -> None:
    """Record the outcome of one finished URL for the GUI's live log."""
    with _crawler_lock:
        _crawler_state["last_url"] = url
        _crawler_state["last_result"] = result
        _crawler_state["last_seq"] += 1


def _stopped() -> bool:
    with _crawler_lock:
        return _crawler_state["stop_requested"]


# ── URL helpers ───────────────────────────────────────────────────────────────

def _normalise(url: str) -> str:
    """Strip fragments and trailing slashes; return canonical URL string."""
    url, _ = urldefrag(url)
    parsed = urlparse(url)
    path = parsed.path or "/"
    return parsed._replace(path=path, query="").geturl()


def _is_same_domain(url: str) -> bool:
    host = urlparse(url).netloc
    return host == BASE_DOMAIN or host == ""


def _url_to_local(url: str) -> Path:
    """Map a site URL to its local mirror path under SITE_DIR.

    Examples::

        /detail/LB-00001.html   → data/site/detail/LB-00001.html
        /files/LBF-01234-x.txt  → data/site/files/LBF-01234-x.txt
        /                       → data/site/index.html
    """
    path = urlparse(url).path.lstrip("/") or "index.html"
    # If the path has no extension, treat as a directory index
    p = Path(path)
    if not p.suffix:
        path = path.rstrip("/") + "/index.html"
    return safe_join(SITE_DIR, path)


def _ext(url: str) -> str:
    return Path(urlparse(url).path).suffix.lower()


def _should_skip(url: str) -> bool:
    """Return True if this URL should never be downloaded."""
    e = _ext(url)
    if e in _SKIP_EXTS:
        return True
    parsed = urlparse(url)
    # The path decides where the page is saved, so it must not climb out of the mirror.
    if ".." in re.split(r"[/\\]", parsed.path):
        return True
    # Skip mailto:, javascript:, tel: etc.
    if parsed.scheme and parsed.scheme not in ("http", "https", ""):
        return True
    return False


# ── Link extraction ───────────────────────────────────────────────────────────

def _extract_links(html: str, page_url: str) -> list[str]:
    """Return normalised same-domain URLs found in *html*."""
    soup = BeautifulSoup(html, "html.parser")
    found: list[str] = []
    for tag in soup.find_all(["a", "link"], href=True):
        href = tag["href"].strip()
        abs_url = urljoin(page_url, href)
        abs_url = _normalise(abs_url)
        if not _is_same_domain(abs_url):
            continue
        if _should_skip(abs_url):
            continue
        found.append(abs_url)
    return found


# ── robots.txt ────────────────────────────────────────────────────────────────

_robots_disallowed: set[str] = set()
_robots_crawl_delay = 0.0   # seconds the site asks for between requests
_robots_loaded = False


def _load_robots(session: requests.Session) -> None:
    """Read robots.txt once: its Disallow paths and Crawl-delay."""
    global _robots_loaded, _robots_crawl_delay
    if _robots_loaded:
        return
    try:
        resp = session.get(BASE_URL + "/robots.txt", timeout=10)
        if resp.status_code == 200:
            ua_block = False
            for line in resp.text.splitlines():
                line = line.strip()
                if line.lower().startswith("user-agent"):
                    ua_block = "*" in line or "archiver" in line.lower()
                elif ua_block and line.lower().startswith("disallow"):
                    path = line.split(":", 1)[-1].strip()
                    if path:
                        _robots_disallowed.add(path)
                elif ua_block and line.lower().startswith("crawl-delay"):
                    try:
                        _robots_crawl_delay = max(0.0, float(line.split(":", 1)[-1]))
                    except ValueError:
                        logger.warning("Crawler: unreadable robots.txt line %r", line)
        _robots_loaded = resp.status_code in (200, 404)
    except Exception as exc:  # noqa: BLE001 — no robots.txt must not stop a crawl
        logger.warning("Crawler: robots.txt not read: %s", exc)


def polite_delay_ms(base_ms: int, session: requests.Session | None = None) -> int:
    """Return *base_ms*, raised to the pause the site's robots.txt asks for.

    Args:
        base_ms: The delay the caller or the user chose.
        session: Session used to read robots.txt if it was not read yet.

    Returns:
        Milliseconds to wait between two requests to the LosslessBob site.
    """
    _load_robots(session or requests.Session())
    return max(base_ms, int(_robots_crawl_delay * 1000))


def _robots_allowed(url: str) -> bool:
    path = urlparse(url).path
    for disallowed in _robots_disallowed:
        if path.startswith(disallowed):
            return False
    return True


# ── Rate limiting ─────────────────────────────────────────────────────────────

def _sleep(base_ms: int, jitter: bool = True) -> None:
    """Sleep for base_ms milliseconds plus up to 20% jitter (never less than asked for)."""
    ms = base_ms
    if jitter:
        ms = int(ms * random.uniform(1.0, 1.2))
    time.sleep(ms / 1000.0)


# ── Fetch with If-Modified-Since ──────────────────────────────────────────────

def _fetch_page(
    session: requests.Session,
    url: str,
    last_modified: str | None,
    delay_ms: int,
) -> tuple[int, bytes | None, str | None]:
    """Fetch *url* with conditional GET.

    Args:
        session:       Requests session (connection pooling).
        url:           Absolute URL to fetch.
        last_modified: Stored ``Last-Modified`` header from previous fetch.
        delay_ms:      Base delay in ms before the request.

    Returns:
        ``(http_status, body_bytes_or_None, new_last_modified_or_None)``
        Status 304 means unchanged — body is None.
    """
    _sleep(delay_ms)
    hdrs = dict(_HEADERS)
    if last_modified:
        hdrs["If-Modified-Since"] = last_modified

    for attempt in range(3):
        try:
            resp = session.get(url, headers=hdrs, timeout=30)
            if resp.status_code == 429:
                retry_after = int(resp.headers.get("Retry-After", 60))
                logger.warning("Crawler: 429 — sleeping %ds", retry_after)
                time.sleep(retry_after)
                continue
            new_lm = resp.headers.get("Last-Modified")
            if resp.status_code == 304:
                return 304, None, last_modified
            return resp.status_code, resp.content, new_lm
        except requests.RequestException as e:
            wait = 5 * (2 ** attempt)
            logger.warning("Crawler: fetch error %s (attempt %d) — waiting %ds", e, attempt + 1, wait)
            time.sleep(wait)

    return 0, None, None


# ── Save page ─────────────────────────────────────────────────────────────────

def is_rewritten_html(url: str) -> bool:
    """Return True if *url* is saved as link-rewritten HTML rather than verbatim bytes.

    This is the single source of truth for the mirror's hash provenance: rewritten
    files are re-encoded on save, so their on-disk bytes can never match the
    ``body_sha256`` of the raw HTTP body.  Verbatim files always match.

    Only *pages* are rewritten — the ones browsed offline via ``file://``, whose
    server-absolute links must become relative to resolve.  Anything under
    ``/files/`` is an **attachment**: a taper's md5 listing, a DigiFlawFinder
    report, an info sheet.  Those are uploaded artefacts that happen to carry an
    ``.html`` extension, they contain no site links worth rewriting, and a torrent
    seeded from the collection needs them byte-identical to the uploader's copy.
    Passing them through BeautifulSoup re-serialises the whole document — bare
    attributes gain quotes, tags are lowercased and closed — which inflated the
    LBF DigiFlawFinder reports by 5-8% and broke that byte-identity (TODO-329).

    Args:
        url: Absolute or site-relative URL.

    Returns:
        True for a browsable page (``.html`` or extension-less directory index)
        outside the attachment store, else False.
    """
    if urlparse(url).path.startswith(_ATTACHMENT_PREFIX):
        return False
    return _ext(url) in (".html", "")


def _save(url: str, content: bytes) -> tuple[Path, str]:
    """Write *content* to the mirror path for *url*, rewriting links if HTML.

    Args:
        url: URL being saved; determines the local path and whether links are rewritten.
        content: Raw HTTP response body.

    Returns:
        Tuple of (path written, sha256 hex digest of the bytes actually written).
        The digest differs from the raw body's for HTML, which is rewritten here.
    """
    local = _url_to_local(url)
    local.parent.mkdir(parents=True, exist_ok=True)
    if is_rewritten_html(url):
        html = decode_html(content)
        html = rewrite_links(html, url, BASE_DOMAIN)
        # write_bytes, not write_text: text mode would translate newlines on
        # Windows, making the saved bytes platform-dependent and unhashable here.
        written = html.encode("utf-8")
        local.write_bytes(written)
    else:
        written = content
        local.write_bytes(written)
    return local, hashlib.sha256(written).hexdigest()


# ── Main crawl loop ───────────────────────────────────────────────────────────

def _crawl(
    start_url: str = SITE_HOME_URL,
    scope: str = "full",
    force: bool = False,
    delay_ms: int = 1500,
    daily_cap: int = 99999,
    db_path=None,
) -> dict:
    """Crawl the LosslessBob site and cache all pages under data/site/.

    Args:
        start_url:  Entry point URL.  Defaults to the site root.
        scope:      ``'incremental'`` looks for new pages only. ``'full'`` also asks
                    for every known page whether it changed (attachments excepted);
                    an unchanged page costs one small 304 reply.
        force:      When True, re-fetch pages that already exist on disk and
                    ignore ``If-Modified-Since``.
        delay_ms:   Base milliseconds between page requests.
        daily_cap:  Maximum requests in this session (safety limit).
        db_path:    Override DB path (tests).

    Returns:
        Dict with final counts.
    """
    db_path = db_path or DB_PATH

    _set(running=True, stage="loading", fetched=0, not_modified=0,
         skipped=0, failed=0, not_found=0, stop_requested=False,
         current_url=None, last_url=None, last_result=None,
         message="Loading inventory…")

    session_id = create_scrape_session(scope, start_url, db_path)
    http_session = requests.Session()
    delay_ms = polite_delay_ms(delay_ms, http_session)
    _set(session_id=session_id)

    # Build visited set and pending queue from the inventory table + disk
    _set(stage="loading", message="Building queue from inventory…")
    visited: set[str] = set() if force else get_downloaded_urls(db_path)
    pending_db = get_pending_urls(db_path)   # [{url, last_modified}]
    lm_map: dict[str, str | None] = {r["url"]: r["last_modified"] for r in pending_db}

    # Always re-crawl the start URL and known index/seed pages so newly posted LB
    # entries are discovered on every incremental run.  Remove them from `visited`
    # so _seed() queues them regardless of prior status, and load their stored
    # Last-Modified header into lm_map so the fetch uses If-Modified-Since — a 304
    # means nothing changed, a 200 means new links can be extracted and queued.
    _index_urls = [_normalise(start_url)] + [_normalise(u) for u in SEED_URLS]
    if not force:
        visited -= set(_index_urls)
        stored_lm = get_inventory_last_modified(_index_urls, db_path)
        for url in _index_urls:
            if url not in lm_map:
                lm_map[url] = stored_lm.get(url)

    known_pages: list[str] = []
    old_sha: dict[str, str | None] = {}
    if scope == "full" and not force:
        known = get_known_pages(db_path)
        known_pages = [r["url"] for r in known]
        visited -= set(known_pages)
        lm_map.update({r["url"]: r["last_modified"] for r in known})
        old_sha = {r["url"]: r["body_sha256"] for r in known}

    recheck = set(known_pages)

    queue: deque[str] = deque()
    queued: set[str] = set()   # everything ever put in *queue*
    changed_lbs: list[int] = []

    def _seed(url: str, discovered_by: str = "start") -> None:
        norm = _normalise(url)
        if norm not in visited and norm not in queued:
            queue.append(norm)
            queued.add(norm)
            if norm not in lm_map:
                upsert_inventory(norm, db_path, status="pending",
                                 discovered_by=discovered_by, session_id=session_id)

    _seed(start_url)
    # Always seed known index pages — the root URL is a placeholder with no links.
    for seed in SEED_URLS:
        _seed(seed)

    # Seed every attachment URL the scraper knows about that the mirror lacks
    # (entry_files.downloaded=0, xref attachments included). Many of these are
    # not linked from any page the crawler re-fetches, so BFS discovery alone
    # never reaches them.
    for url in get_missing_attachment_urls(db_path):
        if _is_same_domain(url) and not _should_skip(url):
            _seed(url, discovered_by="entry_files")

    # Re-queue anything marked pending in the DB
    for row in pending_db:
        url = row["url"]
        if url not in visited and url not in queued:
            queue.append(url)
            queued.add(url)

    # Known pages last, so that new ones never wait for a long check. Those checked
    # longest ago come first: a stopped run continues where it left off.
    for url in known_pages:
        _seed(url)

    counts = {"fetched": 0, "not_modified": 0, "skipped": 0,
              "failed": 0, "not_found": 0}

    failed_in_a_row = 0

    _set(stage="crawling", queue_size=len(queue),
         message=f"Starting crawl — {len(queue)} URLs queued")

    while queue and not _stopped() and counts["fetched"] + counts["not_modified"] < daily_cap:
        url = queue.popleft()

        if url in visited:
            continue
        if not _robots_allowed(url):
            visited.add(url)
            upsert_inventory(url, db_path, status="skipped", session_id=session_id)
            counts["skipped"] += 1
            continue

        stored_lm = lm_map.get(url) if not force else None

        # Attachment URLs may already be on disk if scraper.scrape_entry() downloaded
        # them first — it shares the same file layout (see attachment_path() /
        # _url_to_local()) but writes to entry_files, not this crawler's inventory
        # table, so the URL may still look "pending" here. Avoid a redundant network
        # fetch, but still perform the usual bookkeeping so state stays consistent.
        url_path = urlparse(url).path
        if not force and url_path.startswith("/files/"):
            local_path = _url_to_local(url)
            if local_path.exists():
                logger.debug("Crawler: %s already on disk, skipping fetch", url)
                visited.add(url)
                counts["skipped"] += 1
                upsert_inventory(
                    url, db_path,
                    status="downloaded",
                    relative_path=str(local_path.relative_to(SITE_DIR)),
                    last_checked_at="CURRENT_TIMESTAMP",
                    session_id=session_id,
                )
                filename = url_path[len("/files/"):]
                if filename:
                    try:
                        get_write_queue().execute(
                            lambda c, _fn=filename: c.execute(
                                "UPDATE entry_files SET downloaded=1 WHERE filename=?",
                                (_fn,),
                            )
                        )
                    except Exception:
                        logger.exception(
                            "Failed to update entry_files.downloaded for %s", filename
                        )
                _set(skipped=counts["skipped"])
                _done(url, "skipped")
                continue

        _set(current_url=url, queue_size=len(queue),
             **{k: counts[k] for k in counts},
             message=f"{'↺' if stored_lm else '↓'} {url}")

        status, body, new_lm = _fetch_page(http_session, url, stored_lm, delay_ms)

        if status == 304:
            visited.add(url)
            counts["not_modified"] += 1
            upsert_inventory(url, db_path, status="downloaded",
                             last_checked_at="CURRENT_TIMESTAMP",
                             session_id=session_id)
            _set(not_modified=counts["not_modified"])
            _done(url, "304")
            continue

        if status == 404:
            visited.add(url)
            counts["not_found"] += 1
            upsert_inventory(url, db_path, status="not_found",
                             http_status=404, last_checked_at="CURRENT_TIMESTAMP",
                             session_id=session_id)
            # A 404'd attachment URL is permanently dead (stale seed from an
            # older page version, or a source-mangled href — BUG-255): mark the
            # entry_files row downloaded=2 (dead) so it stops being re-seeded
            # and the missing-attachments count converges to 0.
            if urlparse(url).path.startswith("/files/"):
                try:
                    get_write_queue().execute(
                        lambda c, _u=url: c.execute(
                            "UPDATE entry_files SET downloaded=2"
                            " WHERE file_url=? AND downloaded=0",
                            (_u,),
                        )
                    )
                except Exception:
                    logger.exception(
                        "Failed to mark entry_files row dead for %s", url
                    )
            _set(not_found=counts["not_found"])
            _done(url, "404")
            continue

        # Only a 200 is the page itself: an error page must never replace a good copy.
        m_detail = _DETAIL_PAGE_RE.search(urlparse(url).path)
        if status != 200 or body is None or (m_detail and not _TITLE_RE.search(body)):
            counts["failed"] += 1
            failed_in_a_row += 1
            upsert_inventory(url, db_path, status="failed",
                             http_status=status, session_id=session_id)
            _set(failed=counts["failed"])
            _done(url, "failed")
            if failed_in_a_row >= _MAX_FAILED_IN_A_ROW:
                logger.error("Crawler: %d requests failed in a row, stopping", failed_in_a_row)
                break
            continue
        failed_in_a_row = 0

        # Save to disk
        sha = hashlib.sha256(body).hexdigest()
        saved_path, local_sha = _save(url, body)
        visited.add(url)
        counts["fetched"] += 1

        upsert_inventory(
            url, db_path,
            status="downloaded",
            relative_path=str(saved_path.relative_to(SITE_DIR)),
            content_type="text/html" if is_rewritten_html(url) else "application/octet-stream",
            last_fetched_at="CURRENT_TIMESTAMP",
            last_checked_at="CURRENT_TIMESTAMP",
            last_modified=new_lm,
            body_sha256=sha,
            local_sha256=local_sha,
            size_bytes=len(body),
            http_status=status,
            session_id=session_id,
        )

        # Keep entry_files.downloaded in sync: when the crawler saves a /files/ URL,
        # mark the matching row as downloaded so the Attachments tab can see it.
        url_path = urlparse(url).path
        if url_path.startswith("/files/"):
            filename = url_path[len("/files/"):]
            if filename:
                try:
                    get_write_queue().execute(
                        lambda c, _fn=filename: c.execute(
                            "UPDATE entry_files SET downloaded=1 WHERE filename=?",
                            (_fn,),
                        )
                    )
                except Exception:
                    logger.exception("Failed to update entry_files.downloaded for %s", filename)

        _set(fetched=counts["fetched"])
        _done(url, "fetched")

        # we had asked for this page before, and LB has changed or published it
        if m_detail and url in recheck and sha != old_sha.get(url):
            changed_lbs.append(int(m_detail.group(1)))

        # Discover new links from HTML pages
        if _ext(url) in (".html", ""):
            html = decode_html(body)
            new_links: list[str] = []
            for link in _extract_links(html, url):
                if link not in visited and link not in queued:
                    new_links.append(link)
                    queued.add(link)
                    if link not in lm_map:
                        upsert_inventory(link, db_path, status="pending",
                                         discovered_by=url, session_id=session_id)
                        lm_map[link] = None
            # Ahead of the known pages: a full check takes days, new ones must not wait.
            queue.extendleft(reversed(new_links))

        _set(queue_size=len(queue))

    entries_updated = _update_entries(changed_lbs, db_path)

    final_status = ("stopped" if _stopped()
                    else "error" if failed_in_a_row >= _MAX_FAILED_IN_A_ROW else "done")
    finish_scrape_session(
        session_id,
        status=final_status,
        pages_fetched=counts["fetched"],
        pages_304=counts["not_modified"],
        pages_skipped=counts["skipped"],
        pages_failed=counts["failed"],
        db_path=db_path,
    )

    _set(running=False, stage=final_status, current_url=None,
         message=f"Done — {counts['fetched']} fetched, "
                 f"{counts['not_modified']} unchanged (304), "
                 f"{counts['failed']} failed, {entries_updated} entries updated.")

    return {"status": final_status, "entries_updated": entries_updated, **counts}


def _update_entries(lb_numbers: list[int], db_path) -> int:
    """Re-read the entries whose page LB changed, from the copy just saved.

    Args:
        lb_numbers: LB numbers of the changed detail pages.
        db_path: Database path.

    Returns:
        Number of entries read again without an error.
    """
    from backend import scraper

    updated = 0
    for lb in lb_numbers:
        try:
            result = scraper.scrape_entry(lb, force=True, download_files=False,
                                          use_local_pages=True, db_path=db_path)
        except Exception:  # noqa: BLE001 — one bad page must not lose the others
            logger.exception("Crawler: could not update LB-%05d from its changed page", lb)
            continue
        updated += bool(result.get("ok"))
    if lb_numbers:
        logger.info("Crawler: %d of %d changed entries updated", updated, len(lb_numbers))
    return updated


def _crawl_guarded(**kwargs) -> dict:
    """Run :func:`_crawl`; a crash ends as stage ``error``, never as a stuck "running"."""
    try:
        return _crawl(**kwargs)
    except Exception as exc:
        logger.exception("Crawler: crashed")
        _set(stage="error", message=f"Error: {exc}")
        return {"status": "error", "error": str(exc)}
    finally:
        _set(running=False, current_url=None)


def crawl(
    start_url: str = SITE_HOME_URL,
    scope: str = "full",
    force: bool = False,
    delay_ms: int = 1500,
    daily_cap: int = 99999,
    db_path=None,
) -> dict:
    """Run :func:`_crawl` unless a crawl is already in progress.

    Returns:
        Final counts, or ``{"status": "busy"}`` when another crawl holds the claim.
    """
    if not _flight.try_claim():
        return {"status": "busy"}
    try:
        return _crawl_guarded(start_url=start_url, scope=scope, force=force,
                              delay_ms=delay_ms, daily_cap=daily_cap, db_path=db_path)
    finally:
        _flight.release()


def start_crawl_async(**kwargs) -> bool:
    """Start :func:`_crawl` in a daemon thread if idle.

    Args:
        kwargs: Keyword arguments for :func:`crawl`.

    Returns:
        True if started, False if a crawl is already in progress.
    """
    return _flight.start_thread(_crawl_guarded, **kwargs)
