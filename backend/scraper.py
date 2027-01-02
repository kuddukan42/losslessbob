from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable

import requests
from bs4 import BeautifulSoup, NavigableString, Tag

from backend.db import (
    DB_PATH,
    batch_reconcile_lb_status,
    classify_one_entry,
    extract_taper_and_source,
    get_connection,
    insert_missing_entry,
    is_lb_missing,
    is_setlist_para,
    reconcile_lb_status,
    record_entry_changes,
)
from backend.db_queue import get_write_queue
from backend.html_utils import decode_html, rewrite_links
from backend.paths import (
    SITE_BASE_URL,
    SITE_DETAIL_DIR,
    SITE_FILES_DIR,
    attachment_path,
    detail_page_path,
    to_long_path,
)

logger = logging.getLogger(__name__)

BASE_URL = SITE_BASE_URL
# A bare file name: the link text decides where the download is written.
_ATTACHMENT_NAME = re.compile(r"LBF-[^/\\\0]+")
DETAIL_URL = BASE_URL + "/detail/LB-{n}.html"
FILE_URL = BASE_URL + "/files/{filename}"
BYNUMBER_URL = BASE_URL + "/bynumber/LBM-bynumber.html"

# Server returns HTTP 200 with this text when a page doesn't exist (soft 404).
_SOFT_404_MARKER = "The requested URL was not found on this server."


# Every entry page carries its number in the title: "<title> LB-2908 </title>".
_LB_TITLE = re.compile(r"<title>[^<]*LB-?\s*\d+", re.IGNORECASE)
_LB_PAGE_HREF = re.compile(r"LB-\d+\.html", re.IGNORECASE)
# the page's own links below the text: attached files, "add a comment", year and Home
_PAGE_LINK_HREF = re.compile(
    r"files/LBF-|subject=LB-COMMENT-|LBM-year|LosslessBob\.html", re.IGNORECASE)


def _is_soft_404(html_text: str) -> bool:
    return _SOFT_404_MARKER in html_text

HEADERS = {"User-Agent": "LosslessBob-Archiver/1.0 (personal research tool)"}

_scrape_state = {
    "running": False,
    "current_lb": None,
    "last_lb": None,
    "total": 0,
    "done": 0,
    "errors": 0,
    "skipped": 0,
    "last_action": None,
    "last_source": None,
    "stop_requested": False,
}
_scrape_lock = threading.Lock()
_RECONCILE_BATCH = 100  # lb_master rows reconciled per write transaction in scrape_range


def get_scrape_status() -> dict:
    """Return a snapshot of the current scrape state.

    Returns:
        Dict with keys: running (bool), current_lb (int|None), last_lb (int|None),
        total (int), done (int), errors (int), skipped (int),
        last_action (str|None), last_source (str|None), stop_requested (bool).
    """
    with _scrape_lock:
        return dict(_scrape_state)


def stop_scrape() -> None:
    """Signal the active scrape_range call to stop after its current entry."""
    with _scrape_lock:
        _scrape_state["stop_requested"] = True


def _fetch(url: str, retries: int = 3, delay: float = 1.5) -> tuple[requests.Response | None, int]:
    """GET *url* with retry logic and 429 back-off.

    Args:
        url: Full URL to fetch.
        retries: Maximum number of attempts before giving up.
        delay: Base sleep in seconds between retries (multiplied by attempt number).

    Returns:
        (response, status_code) on success; (None, 404) on 404; (None, 0) after
        all retries are exhausted.
    """
    for attempt in range(retries):
        try:
            resp = requests.get(url, headers=HEADERS, timeout=30)
            if resp.status_code == 429:
                time.sleep(60)
                continue
            if resp.status_code == 404:
                return None, 404
            resp.raise_for_status()
            return resp, resp.status_code
        except requests.RequestException:
            if attempt < retries - 1:
                time.sleep(delay * (attempt + 1))
    return None, 0


def probe_detail_page(lb_number: int) -> dict:
    """Check live whether an LB's detail page exists on the site (nothing is stored).

    The site answers a missing page either with a 404 or with HTTP 200 and a
    "not found" body (soft 404); both count as absent.

    Args:
        lb_number: LB number to check.

    Returns:
        ``{lb_number, url, exists, status}`` — exists is True/False, or None when the
        site could not be reached (callers must not treat that as present).
    """
    url = DETAIL_URL.format(n=f"{lb_number:05d}")
    resp, status = _fetch(url, retries=2)
    if status == 404 or (resp is not None and _is_soft_404(resp.text)):
        exists: bool | None = False
    elif resp is None:
        exists = None
    else:
        exists = True
    return {"lb_number": lb_number, "url": url, "exists": exists, "status": status}


def _extract_setlist_from_lbbcd(lb_number: int, db_path: str) -> str:
    """Return a numbered setlist string parsed from the local LBBCD HTML for lb_number.

    Looks up bootleg_titles to find the lbbcd_id for this entry, then parses
    the cached LBBCD-{id}.html track table. Returns '' if no LBBCD page exists
    or the table cannot be parsed.

    Args:
        lb_number: LB entry number to look up.
        db_path: Path to the SQLite database.

    Returns:
        Newline-separated numbered setlist, e.g. "1. Song\\n2. Song\\n..."
        With "CD N" header lines when the bootleg spans multiple discs.
        Empty string if unavailable.
    """
    import sqlite3 as _sqlite3

    from backend.paths import SITE_LBBCD_DIR

    with _sqlite3.connect(db_path) as _conn:
        row = _conn.execute(
            "SELECT lbbcd_id FROM bootleg_titles WHERE lb_number=? AND lbbcd_id IS NOT NULL LIMIT 1",
            (lb_number,),
        ).fetchone()
    if not row:
        return ""

    lbbcd_id = row[0]
    # Files may be stored as LBBCD-198.html (no padding) or LBBCD-001.html (3-digit pad).
    html_path = SITE_LBBCD_DIR / f"LBBCD-{lbbcd_id}.html"
    if not html_path.exists():
        html_path = SITE_LBBCD_DIR / f"LBBCD-{lbbcd_id:03d}.html"
    if not html_path.exists():
        return ""

    try:
        html = html_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""

    soup = BeautifulSoup(html, "html.parser")
    tracks: list[tuple[str, str, str]] = []  # (cd, tr, song)

    for table in soup.find_all("table"):
        headers_row = table.find("tr")
        if not headers_row:
            continue
        headers = [th.get_text(strip=True).lower() for th in headers_row.find_all(["th", "td"])]
        if not ("cd" in headers and "tr" in headers):
            continue
        song_idx = next((i for i, h in enumerate(headers) if "song" in h), None)
        if song_idx is None:
            continue
        cd_idx = headers.index("cd")
        tr_idx = headers.index("tr")
        for data_row in headers_row.find_next_siblings("tr"):
            cells = data_row.find_all("td")
            if len(cells) <= max(cd_idx, tr_idx, song_idx):
                continue
            cd = cells[cd_idx].get_text(strip=True)
            tr = cells[tr_idx].get_text(strip=True)
            song = cells[song_idx].get_text(strip=True)
            if song:
                tracks.append((cd, tr, song))
        break

    if not tracks:
        return ""

    multi_cd = len({t[0] for t in tracks if t[0]}) > 1
    lines: list[str] = []
    n = 0
    current_cd: str | None = None
    for cd, _tr, song in tracks:
        if multi_cd and cd != current_cd:
            current_cd = cd
            lines.append(f"CD {cd}")
        n += 1
        lines.append(f"{n}. {song}")

    return "\n".join(lines)


def _para_text(p: Tag) -> str:
    """Return a paragraph's text without the page's own file, comment and year links.

    An unknown tag in LB's text ("<flac,>") keeps its paragraph open to the end of the
    page, so these links can end up inside it.
    """
    if not p.find("a", href=_PAGE_LINK_HREF):
        return p.get_text(strip=True)
    return "".join(s.strip() for s in p.strings if not s.find_parent("a", href=_PAGE_LINK_HREF))


def page_texts(soup: BeautifulSoup, keep_links: bool = True) -> list[str]:
    """Return a detail page's paragraphs: every ``<p>``, then the loose body text.

    Args:
        soup: Parsed detail page; with *keep_links* its LB links are replaced by text.
        keep_links: Keep linked LB numbers in their sentence. False gives what the
            scraper stored before BUG-401, for tools/relink_descriptions.py.

    Returns:
        The non-empty paragraphs in page order.
    """
    texts = [_para_text(p) for p in soup.find_all("p")]
    body = soup.find("body")
    if body:
        if keep_links:
            # "same recording as <a>LB-1706</a> but ..." is one sentence: turn the links
            # into plain text, or the number would be lost with the tag.
            for a in body.find_all("a", href=_LB_PAGE_HREF, recursive=False):
                if re.match(r"\s*LB-?\s*\d", a.get_text(), re.IGNORECASE):
                    a.replace_with(a.get_text())
            body.smooth()
        texts += [str(n).strip() for n in body.children if isinstance(n, NavigableString)]
    return [t for t in texts if t]


def split_setlist(texts: list[str]) -> tuple[list[str], list[str]]:
    """Split paragraphs into ``(description, setlist)`` ones."""
    desc_parts: list[str] = []
    setlist_parts: list[str] = []
    for text in texts:
        (setlist_parts if is_setlist_para(text) else desc_parts).append(text)
    return desc_parts, setlist_parts


def _keep_corrections(lb_number: int, entry_data: dict, db_path=None) -> None:
    """Keep curator corrections that are in force in the entry when its page is read again.

    A date, place or track list stays corrected only while LB's page still says what was
    corrected; when LB changes the value itself, LB's new text wins. Corrections that are
    only shown beside LB's text (the entry holds LB's value) are left alone.

    Args:
        lb_number: The entry.
        entry_data: Fields just read from the page; corrected in place.
        db_path: Database path.
    """
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT field, original, corrected FROM corrections WHERE entity_kind = 'entry'"
            " AND entity_key = ? AND field IN ('date_str', 'location', 'setlist')"
            " ORDER BY decided_at, id", (str(lb_number),),
        ).fetchall()
        if not rows:
            return
        held = conn.execute("SELECT date_str, location, setlist FROM entries"
                            " WHERE lb_number = ?", (lb_number,)).fetchone()
    for row in {r["field"]: r for r in rows}.values():
        field = row["field"]
        if (held and held[field] == row["corrected"]
                and entry_data.get(field, "") == (row["original"] or "")):
            entry_data[field] = row["corrected"]


def scrape_entry(
    lb_number: int,
    force: bool = False,
    download_files: bool = True,
    use_local_pages: bool = False,
    db_path: str | None = None,
    _reconcile: bool = True,
    file_delay_s: float = 0.5,
) -> dict:
    """Scrape a single LB entry page and persist the result to the database.

    Fetches the detail page for *lb_number* (from the live site or a local
    cache), parses metadata and attachment links, upserts the ``entries`` and
    ``entry_files`` rows, optionally downloads attachment files, and calls
    ``reconcile_lb_status`` to keep ``lb_master`` in sync.

    Args:
        lb_number: The LB number to scrape (e.g. 12345).
        force: When True, re-scrape and re-download even if the entry already
            exists and all files are present.
        download_files: When True, fetch attachment files that are not yet
            cached locally.
        use_local_pages: When True, read the detail page from
            ``data/site/detail/`` instead of making a network request.
        db_path: Override the default database path (used in tests).
        _reconcile: When False, skip the reconcile_lb_status call at the end so
            scrape_range can batch-reconcile via batch_reconcile_lb_status instead.
        file_delay_s: Seconds to wait before each attachment download.

    Returns:
        On skip: ``{"skipped": True}``.
        On 404: ``{"error": "404", "missing": True}``.
        On network failure: ``{"error": "fetch_failed"}``.
        On a page that is no LB entry: ``{"error": "unrecognised_page"}``; nothing is stored.
        On success: ``{"ok": True, "files_downloaded": list[str], "local_source": bool}``.
    """
    db_path = db_path or DB_PATH
    lb_id = f"{lb_number:05d}"

    # Never scrape entries confirmed to not exist — they are in lb_missing.
    if is_lb_missing(lb_number, db_path):
        return {"skipped": True, "reason": "nonexistent"}

    # Resolve local page path early so the skip logic can check its existence.
    local_page = to_long_path(detail_page_path(lb_id))

    if not force:
        conn = get_connection(db_path)
        row = conn.execute(
            "SELECT status FROM entries WHERE lb_number=?", (lb_number,)
        ).fetchone()
        if row is not None:
            if row["status"] in ("missing", "private"):
                # For live scrapes: always re-check — the page may have been added
                # to the site since the entry was first marked missing, and
                # formerly-private entries do get published later (TODO-245);
                # a successful scrape's INSERT OR REPLACE then supersedes the
                # private import (status→'ok', metadata_source→NULL).
                # For local-page mode: skip only if no local file exists to read.
                if use_local_pages and not local_page.exists():
                    return {"skipped": True}
            elif not download_files:
                return {"skipped": True}
            else:
                undownloaded = conn.execute(
                    "SELECT filename FROM entry_files WHERE lb_number=? AND downloaded=0",
                    (lb_number,)
                ).fetchall()
                to_mark = [r["filename"] for r in undownloaded
                           if attachment_path(r["filename"]).exists()]
                if to_mark:
                    _lb_tm, _tm = lb_number, list(to_mark)
                    get_write_queue().execute(
                        lambda c: c.executemany(
                            "UPDATE entry_files SET downloaded=1 WHERE lb_number=? AND filename=?",
                            [(_lb_tm, fn) for fn in _tm],
                        )
                    )
                if len(undownloaded) - len(to_mark) == 0:
                    return {"skipped": True}

    if use_local_pages and local_page.exists():
        html_text = local_page.read_text(encoding="utf-8", errors="replace")
        used_local = True
    else:
        url = DETAIL_URL.format(n=lb_id)
        resp, status = _fetch(url)
        if status == 404:
            insert_missing_entry(lb_number, db_path)
            if _reconcile:
                reconcile_lb_status(lb_number, trigger="scrape", db_path=db_path)
            return {"error": "404", "missing": True}
        if resp is None:
            return {"error": "fetch_failed"}
        html_text = decode_html(resp.content)
        used_local = False
        if not _is_soft_404(html_text) and not _LB_TITLE.search(html_text):
            # A maintenance or hosting page with status 200 would blank the entry.
            logger.error("scraper: %s is no LB entry page, nothing stored", url)
            return {"error": "unrecognised_page"}
        SITE_DETAIL_DIR.mkdir(parents=True, exist_ok=True)
        rewritten = rewrite_links(html_text, url, BASE_URL.split("//")[-1])
        local_page.write_text(rewritten, encoding="utf-8")

    if _is_soft_404(html_text):
        # Server returned 200 but with an error page — treat as missing. A private
        # entry never had a page; its details are the curator's own and stay.
        if local_page.exists():
            local_page.unlink(missing_ok=True)
        _lb_missing = lb_number
        get_write_queue().execute(
            lambda c: c.execute(
                """INSERT INTO entries(lb_number, date_str, location, cdr, rating, timing,
                       description, setlist, status)
                   VALUES(?, '', '', '', '', '', '', '', 'missing')
                   ON CONFLICT(lb_number) DO UPDATE SET
                   status='missing', date_str='', location='', cdr='', rating='',
                   timing='', description='', setlist=''
                   WHERE status != 'private' AND metadata_source IS NULL""",
                (_lb_missing,),
            )
        )
        if _reconcile:
            reconcile_lb_status(lb_number, trigger="scrape", db_path=db_path)
        return {"error": "404", "missing": True}

    soup = BeautifulSoup(html_text, "lxml")
    entry_data = {"lb_number": lb_number}

    # Parse the detail table — find the one with known header columns
    for table in soup.find_all("table"):
        headers_row = table.find("tr")
        if not headers_row:
            continue
        headers = [th.get_text(strip=True).lower() for th in headers_row.find_all(["th", "td"])]
        if not any(h in headers for h in ("date", "location", "rating")):
            continue
        data_row = headers_row.find_next_sibling("tr")
        if data_row:
            values = [td.get_text(strip=True) for td in data_row.find_all("td")]
            row_dict = dict(zip(headers, values, strict=False))
            entry_data["date_str"] = row_dict.get("date", row_dict.get("date_str", ""))
            entry_data["location"] = row_dict.get("location", "")
            entry_data["cdr"] = row_dict.get("cdr", "")
            entry_data["rating"] = row_dict.get("rating", "")
            entry_data["timing"] = row_dict.get("timing", "")
        break

    from backend.db import extract_setlist_from_description as _extract_sl
    desc_parts, setlist_parts = split_setlist(page_texts(soup))

    entry_data["description"] = "\n\n".join(desc_parts)
    # If the HTML parser found no setlist paragraphs, fall back to extracting
    # from description (covers pages where tracks land in desc_parts).
    _sl_raw = "\n\n".join(setlist_parts)
    entry_data["setlist"] = _sl_raw or _extract_sl(entry_data["description"])

    # For bootleg-CD entries, always prefer the structured LBBCD track table over
    # whatever free-text setlist was parsed from the LB detail page.
    _lbbcd_sl = _extract_setlist_from_lbbcd(lb_number, db_path)
    if _lbbcd_sl:
        entry_data["setlist"] = _lbbcd_sl
    if not entry_data["setlist"]:
        # No track list recognised on the page: keep the one already held (e.g. from
        # the private import, whose text this page replaces).
        _held = get_connection(db_path).execute(
            "SELECT setlist FROM entries WHERE lb_number=?", (lb_number,)
        ).fetchone()
        entry_data["setlist"] = (_held["setlist"] if _held else "") or ""

    # Collect attachment links
    file_links = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if "/files/LBF-" in href:
            filename = href.split("/files/")[-1].strip()
            if not _ATTACHMENT_NAME.fullmatch(filename):
                logger.warning("scraper: ignored attachment link with an unsafe name: %r", href)
                continue
            clean = re.sub(r'^LBF-\d+-', '', filename)
            full_url = BASE_URL + "/files/" + filename
            file_links.append((filename, clean, full_url))

    _keep_corrections(lb_number, entry_data, db_path)
    record_entry_changes(lb_number, entry_data, db_path)

    _lb_entry = lb_number
    _t, _s = extract_taper_and_source(entry_data.get("description", ""))
    _entry_row = {
        "lb_number": lb_number,
        "date_str": entry_data.get("date_str", ""),
        "location": entry_data.get("location", ""),
        "cdr": entry_data.get("cdr", ""),
        "rating": entry_data.get("rating", ""),
        "timing": entry_data.get("timing", ""),
        "description": entry_data.get("description", ""),
        "setlist": entry_data.get("setlist", ""),
        "taper_name": _t,
        "source_chain": _s,
    }
    _file_links = list(file_links)

    def _save_entry(c) -> None:
        _entry_row["lb_category"] = classify_one_entry(
            _entry_row["date_str"], _entry_row["description"], _entry_row["location"], c,
            lb_number=_entry_row["lb_number"],
        )
        # source_type is curator-only and not on the LB page; INSERT OR REPLACE
        # would NULL it, so carry it across the rewrite.
        _prev = c.execute(
            "SELECT source_type FROM entries WHERE lb_number = ?", (_entry_row["lb_number"],)
        ).fetchone()
        c.execute(
            """INSERT OR REPLACE INTO entries(lb_number, date_str, location, cdr, rating, timing,
               description, setlist, taper_name, source_chain, lb_category)
               VALUES(:lb_number,:date_str,:location,:cdr,:rating,:timing,
                      :description,:setlist,:taper_name,:source_chain,:lb_category)""",
            _entry_row,
        )
        if _prev and _prev[0]:
            c.execute(
                "UPDATE entries SET source_type = ? WHERE lb_number = ?",
                (_prev[0], _entry_row["lb_number"]),
            )
        for filename, clean, file_url in _file_links:
            c.execute(
                "INSERT OR IGNORE INTO entry_files(lb_number, filename, clean_name, file_url) VALUES(?,?,?,?)",
                (_lb_entry, filename, clean, file_url),
            )

    get_write_queue().execute(_save_entry)

    downloaded = []
    if download_files and file_links:
        SITE_FILES_DIR.mkdir(parents=True, exist_ok=True)
        newly_downloaded: list[str] = []
        for filename, clean, file_url in file_links:
            local_path = attachment_path(filename)   # data/site/files/LBF-XXXXX-name.ext
            if local_path.exists() and (not force or use_local_pages):
                # Already on disk (e.g. fetched first by site_crawler) — no need to
                # re-download, but entry_files.downloaded must still get flagged for
                # this lb_number or it stays 0 forever.
                newly_downloaded.append(filename)
                continue
            time.sleep(file_delay_s)
            file_resp, fstatus = _fetch(file_url)
            if file_resp and fstatus == 200:
                local_path.write_bytes(file_resp.content)
                newly_downloaded.append(filename)
                downloaded.append(clean)
        if newly_downloaded:
            _lb_nd, _nd = lb_number, list(newly_downloaded)
            get_write_queue().execute(
                lambda c: c.executemany(
                    "UPDATE entry_files SET downloaded=1 WHERE lb_number=? AND filename=?",
                    [(_lb_nd, fn) for fn in _nd],
                )
            )

    if _reconcile:
        reconcile_lb_status(lb_number, trigger="scrape", db_path=db_path)
    return {"ok": True, "files_downloaded": downloaded, "local_source": used_local}


def plan_range(
    start_lb: int = 1,
    end_lb: int | None = None,
    db_path: str | None = None,
) -> list[int]:
    """Build the ordered worklist of LB numbers to scrape over a range.

    Selects distinct ``checksums.lb_number`` rows in ``[start_lb, end_lb]``
    (or ``start_lb..`` when *end_lb* is omitted), excluding any LB whose
    ``lb_master.lb_status`` is ``'private'`` — private LBs are handled
    exclusively by the private-rescrape path, except a private LB with no
    ``entries`` row, which has never been scraped and is included. It then fills every sequential
    gap in the range so no LB number is left out of the database: the upper
    bound for gap-filling is *end_lb* if given, otherwise the highest known
    checksum LB number ("Scrape All Missing" path). Gap numbers are stubbed
    via :func:`backend.db.insert_missing_entry` and queued for scraping too
    (not just left as placeholders), unless they are themselves private.

    Has no Flask request-context dependency, so it is callable directly from
    a background chain executor.

    Args:
        start_lb: First LB number to include (inclusive). Defaults to 1.
        end_lb: Last LB number to include (inclusive). ``None`` means no
            upper bound is applied to the checksum query; the gap-fill upper
            bound then falls back to the highest known checksum LB number.
        db_path: Optional override DB path, forwarded to
            :func:`backend.db.get_connection` / ``insert_missing_entry``.

    Returns:
        Sorted list of LB numbers to scrape.
    """
    with get_connection(db_path) as conn:
        q = (
            "SELECT DISTINCT c.lb_number FROM checksums c "
            "LEFT JOIN lb_master m ON m.lb_number = c.lb_number "
            "WHERE c.lb_number >= ? "
            "AND (m.lb_status IS NULL OR m.lb_status != 'private' "
            # A 'private' LB with no entries row was never scraped -- its status
            # is a guess from checksums alone, so it still needs its first fetch.
            "OR NOT EXISTS (SELECT 1 FROM entries e WHERE e.lb_number = c.lb_number))"
        )
        params: list = [start_lb]
        if end_lb:
            q += " AND c.lb_number <= ?"
            params.append(end_lb)
        q += " ORDER BY c.lb_number"
        lb_numbers = [r[0] for r in conn.execute(q, params).fetchall()]

    # Always fill every sequential gap so no LB number is left out of
    # the database. Derive the upper bound from the highest checksum entry
    # when no explicit end_lb was given ("Scrape All Missing" path).
    # Gap numbers are also queued for scraping (not just stubbed), so a
    # user-specified start_lb/end_lb with no existing checksum row still
    # gets fetched instead of silently sitting as a "missing" placeholder.
    effective_end = end_lb or (lb_numbers[-1] if lb_numbers else None)
    if effective_end:
        known = set(lb_numbers)
        gap_range = [n for n in range(start_lb, effective_end + 1) if n not in known]
        private_gaps: set = set()
        if gap_range:
            with get_connection(db_path) as conn:
                ph = ",".join("?" * len(gap_range))
                private_gaps = {
                    r[0] for r in conn.execute(
                        f"SELECT lb_number FROM lb_master WHERE lb_number IN ({ph}) "
                        "AND lb_status='private'",
                        gap_range,
                    ).fetchall()
                }
        for n in gap_range:
            if n in private_gaps:
                continue
            insert_missing_entry(n, db_path=db_path)
            lb_numbers.append(n)
        lb_numbers.sort()

    return lb_numbers


def scrape_range(
    lb_numbers: list[int],
    force: bool = False,
    download_files: bool = True,
    use_local_pages: bool = False,
    delay_ms: int = 1500,
    db_path: str | None = None,
    progress_cb: Callable[[int, int, int], None] | None = None,
) -> None:
    """Scrape a sequence of LB entries, updating shared state for GUI progress.

    Iterates over *lb_numbers* calling :func:`scrape_entry` for each one.
    Updates ``_scrape_state`` so the Setup tab progress bar and Stop button
    work without extra wiring.  Respects ``stop_requested`` between entries.
    Runs ``PRAGMA optimize`` on the connection when done.

    Args:
        lb_numbers: Ordered list of LB numbers to scrape.
        force: Passed through to :func:`scrape_entry`.
        download_files: Passed through to :func:`scrape_entry`.
        use_local_pages: Passed through to :func:`scrape_entry`.
        delay_ms: Milliseconds to sleep between live web requests.  Skipped
            entries and local-page reads do not incur the delay.
        db_path: Override the default database path (used in tests).
        progress_cb: Optional callback invoked after each entry as
            ``progress_cb(done, total, lb_number)``.
    """
    try:
        _scrape_range(lb_numbers, force, download_files, use_local_pages, delay_ms,
                      db_path or DB_PATH, progress_cb)
    except Exception:
        logger.exception("scraper: run crashed")
        with _scrape_lock:
            _scrape_state["errors"] += 1
            _scrape_state["last_action"] = "error"
        raise
    finally:
        # Without this a crash would leave the app showing a scrape that never ends.
        with _scrape_lock:
            _scrape_state.update({"running": False, "current_lb": None})


def _scrape_range(
    lb_numbers: list[int],
    force: bool,
    download_files: bool,
    use_local_pages: bool,
    delay_ms: int,
    db_path: str,
    progress_cb: Callable[[int, int, int], None] | None,
) -> None:
    """Loop of :func:`scrape_range`, which owns the running flag."""
    total = len(lb_numbers)

    with _scrape_lock:
        _scrape_state.update({
            "running": True,
            "total": total,
            "done": 0,
            "errors": 0,
            "skipped": 0,
            "last_action": None,
            "last_source": None,
            "stop_requested": False,
        })

    if not use_local_pages:
        from backend.site_crawler import polite_delay_ms
        delay_ms = polite_delay_ms(delay_ms)
    file_delay_s = max(0.5, delay_ms / 1000.0) if delay_ms else 0.5

    pending_reconcile: list[int] = []

    for i, lb in enumerate(lb_numbers):
        with _scrape_lock:
            if _scrape_state["stop_requested"]:
                break
            _scrape_state["current_lb"] = lb

        result = scrape_entry(
            lb, force=force, download_files=download_files,
            use_local_pages=use_local_pages, db_path=db_path, _reconcile=False,
            file_delay_s=file_delay_s,
        )
        was_skipped = result.get("skipped", False)

        with _scrape_lock:
            _scrape_state["done"] = i + 1
            _scrape_state["last_lb"] = lb
            if result.get("missing"):   # not published (yet): an answer, not a failure
                _scrape_state["skipped"] += 1
                _scrape_state["last_action"] = "skipped"
                _scrape_state["last_source"] = None
            elif "error" in result:
                _scrape_state["errors"] += 1
                _scrape_state["last_action"] = "error"
                _scrape_state["last_source"] = None
            elif was_skipped:
                _scrape_state["skipped"] += 1
                _scrape_state["last_action"] = "skipped"
                _scrape_state["last_source"] = None
            else:
                _scrape_state["last_action"] = "scraped"
                _scrape_state["last_source"] = "local" if result.get("local_source") else "web"

        if not was_skipped:
            pending_reconcile.append(lb)
            if len(pending_reconcile) >= _RECONCILE_BATCH:
                batch_reconcile_lb_status(pending_reconcile, trigger="scrape", db_path=db_path)
                pending_reconcile.clear()

        if progress_cb:
            progress_cb(i + 1, total, lb)

        if not was_skipped and not result.get("local_source") and i < total - 1:
            time.sleep(delay_ms / 1000.0)

    if pending_reconcile:
        batch_reconcile_lb_status(pending_reconcile, trigger="scrape", db_path=db_path)

    get_connection(db_path).execute("PRAGMA optimize")


def download_pages_range(lb_numbers: list[int], force: bool = False, delay_ms: int = 1500) -> None:
    """Fetch and cache HTML detail pages for *lb_numbers* without parsing metadata.

    Saves each page to ``data/site/detail/LB-{n:05d}.html``.  Does not write to the
    database, parse entry fields, or download attachment files.  Existing pages
    are skipped unless *force* is True.

    Uses the same ``_scrape_state`` as :func:`scrape_range` so the Setup-tab
    progress bar and Stop button work without any extra wiring.

    Args:
        lb_numbers: Ordered list of LB numbers to download.
        force: When True, re-download pages that already exist on disk.
        delay_ms: Milliseconds to sleep between successful web fetches.
    """
    from backend.site_crawler import polite_delay_ms

    total = len(lb_numbers)
    delay_ms = polite_delay_ms(delay_ms)
    SITE_DETAIL_DIR.mkdir(parents=True, exist_ok=True)

    with _scrape_lock:
        _scrape_state.update({
            "running": True,
            "total": total,
            "done": 0,
            "errors": 0,
            "skipped": 0,
            "last_action": None,
            "last_source": None,
            "stop_requested": False,
            "current_lb": None,
            "last_lb": None,
        })

    for i, lb in enumerate(lb_numbers):
        with _scrape_lock:
            if _scrape_state["stop_requested"]:
                break
            _scrape_state["current_lb"] = lb

        lb_id = f"{lb:05d}"
        local_page = to_long_path(detail_page_path(lb_id))

        if not force and local_page.exists():
            with _scrape_lock:
                _scrape_state["done"] = i + 1
                _scrape_state["last_lb"] = lb
                _scrape_state["skipped"] += 1
                _scrape_state["last_action"] = "skipped"
                _scrape_state["last_source"] = None
            continue

        url = DETAIL_URL.format(n=lb_id)
        resp, status = _fetch(url)

        with _scrape_lock:
            _scrape_state["done"] = i + 1
            _scrape_state["last_lb"] = lb

        if resp is None or status in (0, 404):
            with _scrape_lock:
                if status == 404:
                    _scrape_state["skipped"] += 1
                    _scrape_state["last_action"] = "skipped"
                else:
                    _scrape_state["errors"] += 1
                    _scrape_state["last_action"] = "error"
                _scrape_state["last_source"] = None
            continue

        if not _LB_TITLE.search(resp.text):   # soft 404 or a maintenance page
            with _scrape_lock:
                _scrape_state["skipped"] += 1
                _scrape_state["last_action"] = "skipped"
                _scrape_state["last_source"] = None
            continue

        rewritten = rewrite_links(decode_html(resp.content), url, BASE_URL.split("//")[-1])
        local_page.write_text(rewritten, encoding="utf-8")

        with _scrape_lock:
            _scrape_state["last_action"] = "downloaded"
            _scrape_state["last_source"] = "web"

        if i < total - 1:
            time.sleep(delay_ms / 1000.0)

    with _scrape_lock:
        _scrape_state.update({"running": False, "current_lb": None})


# check_for_update() was removed — it scraped the bynumber page to count LB links
# which missed corrections and checksum additions that didn't extend the max LB number.
# Use backend.flat_file.discover_flat_file_release() and the /api/flat_file/* routes instead.
