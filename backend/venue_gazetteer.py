"""Venue-level geocoding gazetteer (TODO-223).

A venue is played many times, so geocoding each *show* separately re-solves the
same coordinate over and over and scatters manual fixes across dates. This
module builds a ``venue_geocoded`` table keyed by normalized ``(venue, city)``
so each distinct venue is solved **once** and every show/entry at that venue
inherits the pin; a manual fix on the venue then persists for all its dates.

The first slice (bite 1) only **seeds** the table: it enumerates the distinct
concert venues Dylan has played from the three structured sources and inserts
them unresolved (``source='seeded'``, ``lat``/``lon`` NULL). The second slice
(bite 2) adds the resolution ladder (bounded Nominatim search near the
setlist.fm city coord, Wikidata SPARQL for demolished venues, setlist.fm
city-coord fallback). The third slice (bite 3, see
:mod:`backend.geocoder`'s ``_venue_key_for_location``/``run_batch``/
``place_manual``) wires the resolved pins into the geocoder's per-location
cascade: a resolved venue is inherited by every show at that venue with no
further Nominatim call, and a manual per-location fix propagates back to
every other show sharing the venue.

Sources, richest first (so a conflicting key keeps the most complete fields):
  1. ``olof_events`` concerts — clean, pre-split venue/city/region/country.
  2. ``setlistfm_shows`` — ``venue_name`` / ``city`` / ``city_state`` / ``country``.
  3. ``bobdylan_shows`` — ``venue`` / ``location`` (a bare city string; no split).
"""
from __future__ import annotations

import json
import logging
import math
import re
import sqlite3
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter

from backend.db import get_connection, init_db
from backend.geocoder import (
    _MAX_429_RETRIES,
    _RATE_LIMIT_SLEEP,
    _USER_AGENT,
    _city_viewbox,
    _RateLimitError,
    geocode_one,
)

logger = logging.getLogger(__name__)

# Politeness delay between Nominatim requests (OSM usage policy: <= 1 req/s).
_NOMINATIM_DELAY = 1.1
# Wikidata Query Service endpoint (SPARQL). Reached only as ladder step 2, when
# the bounded Nominatim search misses — so request volume stays low.
_WIKIDATA_SPARQL_URL = "https://query.wikidata.org/sparql"
_WIKIDATA_DELAY = 1.1
# A Wikidata coordinate is accepted only if it lands within this radius of the
# venue's city anchor — rejects same-name venues in the wrong city.
_WIKIDATA_MAX_KM = 50.0
# WKT point literal Wikidata returns for P625, e.g. "Point(-73.9857 40.7484)".
_WKT_POINT_RE = re.compile(r"Point\(\s*([-\d.]+)\s+([-\d.]+)\s*\)")

# Conservative normalization: casefold, drop punctuation (unicode letters and
# digits survive, so accented international venue names are preserved), collapse
# whitespace. Deliberately does NOT canonicalize spelling variants
# ("Theater"/"Theatre") — over-merging distinct venues is worse than a few
# duplicate keys the ladder/manual pass can reconcile.
_NON_WORD_RE = re.compile(r"[^\w]+", re.UNICODE)
_WS_RE = re.compile(r"\s+", re.UNICODE)


def _normalize(text: str | None) -> str:
    """Return the gazetteer key form of a venue or city string.

    Args:
        text: Raw venue or city text (may be ``None`` or empty).

    Returns:
        Casefolded, punctuation-stripped, whitespace-collapsed key (``''`` when
        the input is empty or all punctuation).
    """
    if not text:
        return ""
    folded = text.casefold().strip()
    folded = _NON_WORD_RE.sub(" ", folded)
    return _WS_RE.sub(" ", folded).strip()


def _norm_venue(venue: str | None) -> str:
    """Normalize a venue name into its gazetteer key (see :func:`_normalize`)."""
    return _normalize(venue)


def _norm_city(city: str | None, country: str | None = None) -> str:
    """Normalize a city (+ country) string into its gazetteer key.

    Takes only the first comma-segment before normalizing, so the same city
    keys identically regardless of an embedded state/country that varies by
    source (``bobdylan_shows.location`` is comma-soup ``"Birmingham, Alabama"``
    while olof/setlist.fm carry a bare ``"Birmingham"``). Without this the same
    venue fragments into a row per city-string variant, defeating the
    solve-each-venue-once goal.

    C6: *country* is folded into the key (``"birmingham|united kingdom"`` vs
    ``"birmingham|united states"``) so two identically-named cities in
    different countries never collide -- Birmingham, UK is not Birmingham,
    AL. Omitting *country* (or passing one for an already-plain-keyed city)
    keeps the bare city key, so old callers that don't have a country handy
    keep working; :func:`migrate_city_norm_with_country` rekeys existing
    ``venue_geocoded`` rows once a country is on file for them.
    """
    if not city:
        return ""
    base = _normalize(city.split(",", 1)[0])
    if not base or not country:
        return base
    country_norm = _normalize(country)
    return f"{base}|{country_norm}" if country_norm else base


# BUG-370: US states + DC and Canadian provinces, name -> postal code. The city
# key carries no region, so "portland" is both Portland, ME and Portland, OR;
# region is what tells them apart. olof_events spells regions out ("Maine"),
# setlist.fm's city_state is the code ("ME"), and both land in venue_geocoded.
_REGION_CODES: dict[str, str] = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA",
    "colorado": "CO", "connecticut": "CT", "delaware": "DE", "district of columbia": "DC",
    "d c": "DC", "washington dc": "DC", "washington d c": "DC", "florida": "FL",
    "georgia": "GA", "hawaii": "HI", "idaho": "ID", "illinois": "IL", "indiana": "IN",
    "iowa": "IA", "kansas": "KS", "kentucky": "KY", "louisiana": "LA", "maine": "ME",
    "maryland": "MD", "massachusetts": "MA", "michigan": "MI", "minnesota": "MN",
    "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV",
    "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY",
    "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK",
    "oregon": "OR", "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC",
    "south dakota": "SD", "tennessee": "TN", "texas": "TX", "utah": "UT", "vermont": "VT",
    "virginia": "VA", "washington": "WA", "west virginia": "WV", "wisconsin": "WI",
    "wyoming": "WY",
    "alberta": "AB", "british columbia": "BC", "manitoba": "MB", "new brunswick": "NB",
    "newfoundland and labrador": "NL", "nova scotia": "NS", "ontario": "ON",
    "prince edward island": "PE", "quebec": "QC", "québec": "QC", "saskatchewan": "SK",
}
_KNOWN_CODES = frozenset(_REGION_CODES.values())


def _region_code(region: str | None) -> str | None:
    """Return the postal code for a US state / Canadian province, else ``None``.

    Accepts the spelled-out name in any case/punctuation ("Maine", "D. C.") or
    the code itself ("ME"). Anything else (a non-North-American region, a typo)
    is ``None`` -- callers treat that as "region can't disambiguate".
    """
    key = _normalize(region)
    if not key:
        return None
    if key.upper() in _KNOWN_CODES:
        return key.upper()
    return _REGION_CODES.get(key)


# BUG-404: the sources name countries differently (olof_events "England", setlist.fm
# "United Kingdom"); one form per country, so a city is only matched in its own.
_COUNTRY_ALIASES: dict[str, str] = {
    "england": "united kingdom", "scotland": "united kingdom", "wales": "united kingdom",
    "northern ireland": "united kingdom", "uk": "united kingdom",
    "great britain": "united kingdom", "usa": "united states", "us": "united states",
    "west germany": "germany", "east germany": "germany", "holland": "netherlands",
    "the netherlands": "netherlands", "czech republic": "czechia",
    "slovak republic": "slovakia", "macedonia": "north macedonia",
    "republic of singapore": "singapore", "hong kong": "hong kong sar china",
    "irelandw": "ireland", "south australia": "australia", "new south wales": "australia",
    "west australia australia": "australia",
}
_COUNTRIES = frozenset({
    "andorra", "argentina", "australia", "austria", "belgium", "brazil", "bulgaria", "canada",
    "chile", "china", "costa rica", "croatia", "czechia", "denmark", "estonia", "finland",
    "france", "germany", "greece", "hong kong sar china", "hungary", "iceland", "ireland",
    "israel", "italy", "japan", "lithuania", "luxembourg", "malaysia", "mexico",
    "netherlands", "new zealand", "north macedonia", "norway", "poland", "portugal",
    "romania", "russia", "serbia", "singapore", "slovakia", "slovenia", "south korea",
    "spain", "sweden", "switzerland", "taiwan", "turkey", "united kingdom", "united states",
    "uruguay", "vietnam",
})
_CANADA_CODES = frozenset({"AB", "BC", "MB", "NB", "NL", "NS", "ON", "PE", "QC", "SK"})
_CITY_ALIASES = {("newcastle", "united kingdom"): "newcastle upon tyne"}
# Cities setlist.fm has wrong or not at all: (city, country, state code) -> coordinate.
_CITY_COORDS: dict[tuple[str, str, str], tuple[float, float]] = {
    ("san luis obispo", "united states", "CA"): (35.2828, -120.6596),  # sign lost upstream
    ("hamburg", "united states", "NY"): (42.7159, -78.8295),  # upstream: another Hamburg, NY
    ("medford", "united states", "OR"): (42.3265, -122.8756),
    ("cordoba", "spain", ""): (37.8882, -4.7794),
    ("leeds", "united kingdom", ""): (53.7974, -1.5438),  # upstream: Leeds in Kent
    ("thunder bay", "canada", "ON"): (48.3822, -89.2461),
    ("barrie", "canada", "ON"): (44.3893, -79.6901),
    ("johnstown", "united states", "PA"): (40.3267, -78.9220),
    ("williamsport", "united states", "PA"): (41.2412, -77.0011),
}


def _country(text: str | None) -> str:
    """Return the one name used here for a country, or ``''`` if *text* is not one."""
    key = _normalize(text)
    key = _COUNTRY_ALIASES.get(key, key)
    return key if key in _COUNTRIES else ""


def _place(city: str | None, region: str | None, country: str | None) -> tuple[str, str]:
    """Work out which country and state a venue row's city is in.

    The sources put this in different fields: ``country``; ``region`` ("Alabama", but
    also "The Netherlands"); or the end of the city text ("Athens, Greece", "Hamburg, NY").

    Args:
        city: City text, possibly with a state or country after a comma.
        region: Region text.
        country: Country text.

    Returns:
        ``(country, state_code)``, each ``''`` when the row doesn't say.
    """
    tail = city.rsplit(",", 1)[1] if city and "," in city else ""
    land, state = "", ""
    for text in (country, region, tail):
        code = _region_code(text)
        # "Georgia" and friends are the state here; no show was in the country.
        land = land or _country(text) or (
            ("canada" if code in _CANADA_CODES else "united states") if code else "")
        state = state or code or ""
    return land, state if land in ("united states", "canada") else ""


def _city_key(city: str | None, country: str) -> str:
    """City name for matching between sources: no accents, "St." spelled out."""
    base = _normalize((city or "").split(",", 1)[0])
    base = "".join(ch for ch in unicodedata.normalize("NFKD", base)
                   if not unicodedata.combining(ch))
    base = re.sub(r"^st ", "saint ", base)
    return _CITY_ALIASES.get((base, country), base)


_NUMERIC_VENUE_RE = re.compile(r"^[\d\s]+$")


def _is_numeric_or_empty_venue(venue_norm: str) -> bool:
    """True if *venue_norm* is junk: empty, or nothing but digits/spaces.

    A handful of seeded rows come from scraper artifacts where a stray
    number (a day-of-month, a set number) landed in the venue field instead
    of a real venue name — these are not usable gazetteer keys and pollute
    the table. Real venue names retain at least one letter after
    normalization (e.g. ``"o2 arena"``), so a purely-numeric key is safe to
    treat as junk.

    Args:
        venue_norm: A normalized venue key, as produced by :func:`_norm_venue`.

    Returns:
        True if the key is empty or purely numeric/whitespace.
    """
    return not venue_norm or bool(_NUMERIC_VENUE_RE.fullmatch(venue_norm))


def _cleanup_numeric_junk(conn) -> int:
    """Delete existing ``venue_geocoded`` rows with a numeric/empty venue key.

    Cleans up rows seeded before :func:`seed_venues` started filtering them
    out (TODO-223 bite 3). Deletes regardless of ``source`` (seeded,
    resolved, whatever a stray earlier resolve run produced), but never a
    ``manual_override=1`` row — a manual fix, however oddly keyed, is a
    deliberate user action and is left alone.

    Args:
        conn: SQLite connection.

    Returns:
        Number of rows deleted.
    """
    rows = conn.execute(
        "SELECT venue_norm, city_norm FROM venue_geocoded WHERE manual_override = 0"
    ).fetchall()
    junk = [(r[0], r[1]) for r in rows if _is_numeric_or_empty_venue(r[0])]
    if junk:
        conn.executemany(
            "DELETE FROM venue_geocoded WHERE venue_norm = ? AND city_norm = ? "
            "AND manual_override = 0",
            junk,
        )
    if junk:
        logger.info("venue_gazetteer cleanup: deleted %d numeric/empty-venue junk row(s)",
                     len(junk))
    return len(junk)


def _gaz_row_rank(row) -> tuple[int, int]:
    """Rank a ``venue_geocoded`` row for collision merging (higher wins).

    Manual fixes beat everything; then a row with a real resolved pin beats a
    seeded / failed placeholder.

    Args:
        row: Row with ``manual_override``, ``lat``, ``lon`` and ``source``.

    Returns:
        ``(is_manual, has_pin)`` tuple, comparable across rows.
    """
    has_pin = (
        row["lat"] is not None and row["lon"] is not None
        and row["source"] not in ("seeded", "failed")
    )
    return (1 if row["manual_override"] else 0, 1 if has_pin else 0)


def migrate_city_norm_with_country_stats(conn: sqlite3.Connection) -> dict:
    """C6/TODO-352: rekey ``venue_geocoded.city_norm`` on city+country.

    Before this, ``city_norm`` was city-only, so Birmingham, UK and
    Birmingham, AL shared one key and a lookup for either city could return
    the other's geocode. Idempotent and safe to run on any DB shape:
    ``PRAGMA table_info`` checks the table/columns exist before touching
    anything (never assume a clean DB) and rows already keyed on
    city+country recompute to the same key and are left alone.

    Key collisions (another row already holds ``(venue_norm, new_key)``, e.g.
    a country-aware re-seed ran before the migration) are merged, not
    skipped: the better row survives (manual override first, then a resolved
    pin over a seeded/failed placeholder, ties keep the row already on the
    new key) and the other is deleted, so a re-run is a no-op. For every row
    that survives a rekey, ``qc_findings`` venue entity keys
    (``venue_norm:city_norm``) are moved to the new key so curator decisions
    follow the row (``UPDATE OR IGNORE``: an existing finding on the new key
    wins).

    Only mutates the connection it's given -- the caller decides whether and
    when to commit; it is never run against the live DB from a session.

    Args:
        conn: Open SQLite connection with write access.

    Returns:
        Dict with ``rekeyed`` (rows whose ``city_norm`` changed, incl. merge
        winners), ``collisions`` (rows that hit an existing key),
        ``merged_deleted`` (losing rows deleted in a merge) and
        ``qc_rekeyed`` (``qc_findings`` rows moved).
    """
    stats = {"rekeyed": 0, "collisions": 0, "merged_deleted": 0, "qc_rekeyed": 0}
    if not _table_exists(conn, "venue_geocoded"):
        return stats
    cols = {r[1] for r in conn.execute("PRAGMA table_info(venue_geocoded)")}
    if not {"city_norm", "city", "country", "venue_norm"} <= cols:
        return stats
    has_ranking = {"manual_override", "lat", "lon", "source"} <= cols
    has_qc = _table_exists(conn, "qc_findings")

    prev_factory = conn.row_factory
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute("SELECT rowid AS rid, * FROM venue_geocoded").fetchall()
        for row in rows:
            new_key = _norm_city(row["city"], row["country"])
            old_key = row["city_norm"]
            if not new_key or new_key == old_key:
                continue
            venue_norm = row["venue_norm"]
            other = conn.execute(
                "SELECT rowid AS rid, * FROM venue_geocoded"
                " WHERE venue_norm = ? AND city_norm = ?",
                (venue_norm, new_key),
            ).fetchone()
            if other is not None:
                stats["collisions"] += 1
                if has_ranking and _gaz_row_rank(row) > _gaz_row_rank(other):
                    conn.execute("DELETE FROM venue_geocoded WHERE rowid = ?",
                                 (other["rid"],))
                    stats["merged_deleted"] += 1
                else:
                    conn.execute("DELETE FROM venue_geocoded WHERE rowid = ?",
                                 (row["rid"],))
                    stats["merged_deleted"] += 1
                    if has_qc:
                        # Carry the loser's curator decisions onto the survivor's
                        # key; an existing finding there wins (OR IGNORE).
                        cur = conn.execute(
                            "UPDATE OR IGNORE qc_findings SET entity_key = ?"
                            " WHERE entity_kind = 'venue' AND entity_key = ?",
                            (f"{venue_norm}:{new_key}", f"{venue_norm}:{old_key}"),
                        )
                        stats["qc_rekeyed"] += cur.rowcount
                    logger.info(
                        "venue_gazetteer city+country migration: merged %r/%r into %r",
                        venue_norm, old_key, new_key,
                    )
                    continue
            conn.execute("UPDATE venue_geocoded SET city_norm = ? WHERE rowid = ?",
                         (new_key, row["rid"]))
            stats["rekeyed"] += 1
            if has_qc:
                cur = conn.execute(
                    "UPDATE OR IGNORE qc_findings SET entity_key = ?"
                    " WHERE entity_kind = 'venue' AND entity_key = ?",
                    (f"{venue_norm}:{new_key}", f"{venue_norm}:{old_key}"),
                )
                stats["qc_rekeyed"] += cur.rowcount
    finally:
        conn.row_factory = prev_factory
    return stats


def migrate_city_norm_with_country(conn: sqlite3.Connection) -> int:
    """Rekey ``venue_geocoded.city_norm`` on city+country (see the stats form).

    Args:
        conn: Open SQLite connection with write access.

    Returns:
        The number of rows whose ``city_norm`` changed.
    """
    return migrate_city_norm_with_country_stats(conn)["rekeyed"]


def _table_exists(conn, table_name: str) -> bool:
    """True if *table_name* exists (feature-detect optional source tables)."""
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table_name,)
    ).fetchone()
    return row is not None


# (table, SQL) pairs, richest source first. Each SELECT yields
# (venue, city, region, country) with blanks where a source lacks the field.
_SEED_SOURCES: tuple[tuple[str, str], ...] = (
    (
        "olof_events",
        """SELECT venue, city, region, country FROM olof_events
           WHERE event_type = 'concert' AND TRIM(COALESCE(venue, '')) <> ''""",
    ),
    (
        "setlistfm_shows",
        """SELECT venue_name, city, city_state, country FROM setlistfm_shows
           WHERE TRIM(COALESCE(venue_name, '')) <> ''""",
    ),
    (
        "bobdylan_shows",
        """SELECT venue, location, '', '' FROM bobdylan_shows
           WHERE TRIM(COALESCE(venue, '')) <> ''""",
    ),
)


def seed_venues(db_path: str | None = None) -> dict:
    """Seed ``venue_geocoded`` with distinct concert venues, unresolved.

    Enumerates ``(venue, city, region, country)`` from each structured source
    (richest first), normalizes to a ``(venue_norm, city_norm)`` key, and
    inserts one placeholder row per distinct key with ``source='seeded'`` and
    NULL coordinates. Uses ``ON CONFLICT DO NOTHING`` so already-present rows —
    resolved pins or ``manual_override=1`` fixes — are never disturbed, making
    the seed safe to re-run. Rows whose venue normalizes to empty, or to
    nothing but digits/spaces (scraper artifacts — see
    :func:`_is_numeric_or_empty_venue`), are skipped as unusable keys. Also
    runs :func:`_cleanup_numeric_junk` to delete any such junk rows seeded by
    an earlier run, before this filter existed.

    Args:
        db_path: Optional DB path override (defaults to the app DB).

    Returns:
        Summary dict: ``per_source`` (candidate rows read per table),
        ``distinct_candidates`` (unique keys across all sources),
        ``inserted`` (new rows added), ``already_present`` (kept as-is),
        ``cleaned_numeric_junk`` (pre-existing numeric/empty-venue rows
        deleted), ``total_rows`` (venue_geocoded row count after seeding and
        cleanup).
    """
    init_db(db_path)
    conn = get_connection(db_path)

    # Dedup keeping the first (richest-source) occurrence of each key.
    candidates: dict[tuple[str, str], tuple[str, str, str, str]] = {}
    per_source: dict[str, int] = {}
    for table, sql in _SEED_SOURCES:
        if not _table_exists(conn, table):
            per_source[table] = 0
            continue
        rows = conn.execute(sql).fetchall()
        per_source[table] = len(rows)
        for venue, city, region, country in rows:
            key = (_norm_venue(venue), _norm_city(city, country))
            if _is_numeric_or_empty_venue(key[0]):
                continue
            candidates.setdefault(
                key,
                (
                    (venue or "").strip(),
                    (city or "").strip(),
                    (region or "").strip(),
                    (country or "").strip(),
                ),
            )

    before = conn.execute("SELECT COUNT(*) FROM venue_geocoded").fetchone()[0]
    conn.executemany(
        """INSERT INTO venue_geocoded
               (venue_norm, city_norm, venue, city, region, country,
                source, confidence, manual_override)
           VALUES (?, ?, ?, ?, ?, ?, 'seeded', NULL, 0)
           ON CONFLICT(venue_norm, city_norm) DO NOTHING""",
        [
            (vn, cn, venue, city, region, country)
            for (vn, cn), (venue, city, region, country) in candidates.items()
        ],
    )
    conn.commit()
    after_insert = conn.execute("SELECT COUNT(*) FROM venue_geocoded").fetchone()[0]
    inserted = after_insert - before

    cleaned = _cleanup_numeric_junk(conn)
    conn.commit()
    total_rows = conn.execute("SELECT COUNT(*) FROM venue_geocoded").fetchone()[0]

    summary = {
        "per_source": per_source,
        "distinct_candidates": len(candidates),
        "inserted": inserted,
        "already_present": len(candidates) - inserted,
        "cleaned_numeric_junk": cleaned,
        "total_rows": total_rows,
    }
    logger.info("venue_gazetteer seed: %s", summary)
    return summary


# ---------------------------------------------------------------------------
# Resolution ladder (bite 2): one coordinate per seeded venue.
# ---------------------------------------------------------------------------

def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometers between two WGS-84 points."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _geocode_retry(query: str, viewbox: str | None = None, bounded: bool = False) -> dict:
    """Call :func:`geocoder.geocode_one`, retrying a 429 with a backoff sleep.

    Mirrors ``run_batch``'s rate-limit handling but standalone (no shared
    progress/stop state — this is an operational batch, not the live run).
    A polite ``_NOMINATIM_DELAY`` sleep follows every attempt.
    """
    for attempt in range(_MAX_429_RETRIES + 1):
        try:
            result = geocode_one(query, viewbox=viewbox, bounded=bounded)
            time.sleep(_NOMINATIM_DELAY)
            return result
        except _RateLimitError:
            if attempt < _MAX_429_RETRIES:
                logger.warning("Nominatim 429 on %r; sleeping %ds (retry %d/%d)",
                               query, _RATE_LIMIT_SLEEP, attempt + 1, _MAX_429_RETRIES)
                time.sleep(_RATE_LIMIT_SLEEP)
            else:
                logger.error("Nominatim still 429 after %d retries on %r", _MAX_429_RETRIES, query)
                return {"lat": None, "lon": None, "source": "failed", "confidence": None,
                        "note": f"HTTP 429 after {_MAX_429_RETRIES} retries"}
    return {"lat": None, "lon": None, "source": "failed", "confidence": None}


def _setlistfm_city_coords(
    conn, city_norm: str, country: str | None = None, region: str | None = None,
    venue_norm: str | None = None,
) -> list[tuple[float, float]]:
    """Return setlist.fm's coordinates for a city, the most used one first.

    A candidate must be in the row's own country (BUG-404: Birmingham, England took
    Birmingham, Alabama's coordinate) and state (BUG-370: Portland, ME took Portland,
    OR's). There can be several: setlist.fm has a few wrong ones, and a US row without
    a state matches the city in every state.

    Args:
        conn: SQLite connection.
        city_norm: The gazetteer city key to match (C6: city+country).
        country: The row's country text.
        region: The row's region text, or its state code.
        venue_norm: Only count shows at this venue.
    """
    land, state = _place(None, region, country)
    want = _city_key(city_norm.partition("|")[0], land)
    if (want, land, state) in _CITY_COORDS:
        return [_CITY_COORDS[want, land, state]]
    if not _table_exists(conn, "setlistfm_shows"):
        return []
    cols = {r[1] for r in conn.execute("PRAGMA table_info(setlistfm_shows)")}
    if "city_lat" not in cols or (state and "city_state" not in cols):
        return []
    sel = ", ".join(c if c in cols else "''" for c in ("city_state", "country", "venue_name"))
    found: Counter = Counter()
    for city, lat, lon, row_state, row_country, venue in conn.execute(
        f"SELECT city, city_lat, city_lon, {sel} FROM setlistfm_shows "
        "WHERE city_lat IS NOT NULL AND city_lon IS NOT NULL"
    ):
        row_land = _country(row_country)
        code = _region_code(row_state) or ""
        if (_city_key(city, row_land) != want or (land and row_land and row_land != land)
                or (state and code != state)
                or (venue_norm and _norm_venue(venue) != venue_norm)):
            continue
        found[_CITY_COORDS.get((want, row_land, code), (float(lat), float(lon)))] += 1
    return [coord for coord, _n in found.most_common()]


def _setlistfm_city_coord(
    conn, city_norm: str, country: str | None = None, region: str | None = None,
) -> tuple[float, float] | None:
    """Return the best setlist.fm coordinate for a city, or ``None``.

    Best-effort (TODO-222): the ladder falls back to a Nominatim city geocode on
    ``None``. See :func:`_setlistfm_city_coords` for the matching and the arguments.
    """
    coords = _setlistfm_city_coords(conn, city_norm, country, region)
    return coords[0] if coords else None


def _city_anchor(conn, row, cache: dict) -> tuple[tuple[float, float] | None, str]:
    """Return a city-level anchor coordinate for a venue row, plus its source.

    Anchors the bounded venue search and the city fallback. Prefers a stored
    setlist.fm city coordinate; when absent, geocodes the city text once via
    Nominatim. Cached so each city costs at most one Nominatim call across all
    its venues. The cache key includes the place (BUG-370, BUG-404): Portland, ME
    and Portland, OR share ``city_norm`` but not an anchor.

    Returns:
        ``((lat, lon), anchor_source)`` where ``anchor_source`` is
        ``'setlistfm_city'`` or ``'city_geocode'``; ``(None, '')`` if the city
        cannot be anchored (empty city, or the city geocode failed).
    """
    city_norm = row["city_norm"]
    land, state = _place(row["city"], row["region"], row["country"])
    key = (city_norm, land, state or _normalize(row["region"]))
    if key in cache:
        return cache[key]

    coord = _setlistfm_city_coord(conn, city_norm, land, state)
    if coord is not None:
        cache[key] = (coord, "setlistfm_city")
        return cache[key]

    city_query = ", ".join(
        p for p in (row["city"], row["region"], row["country"]) if (p or "").strip()
    ).strip()
    if not city_query:
        cache[key] = (None, "")
        return cache[key]

    res = _geocode_retry(city_query)
    if res.get("lat") is not None:
        cache[key] = ((float(res["lat"]), float(res["lon"])), "city_geocode")
    else:
        cache[key] = (None, "")
    return cache[key]


def _wikidata_venue_coord(venue: str, anchor: tuple[float, float]) -> tuple[float, float] | None:
    """Look up a venue coordinate via Wikidata (P625), validated against *anchor*.

    Searches Wikidata entities by venue name (mwapi EntitySearch inside SPARQL)
    and returns the first coordinate landing within ``_WIKIDATA_MAX_KM`` of the
    anchor — covering demolished venues OSM/Nominatim lack. Best-effort: any
    network/parse error returns ``None`` so the ladder falls through.
    """
    query = (
        "SELECT ?place ?coord WHERE { "
        "SERVICE wikibase:mwapi { "
        'bd:serviceParam wikibase:api "EntitySearch" ; '
        'wikibase:endpoint "www.wikidata.org" ; '
        f'mwapi:search "{venue}" ; mwapi:language "en" . '
        "?place wikibase:apiOutputItem mwapi:item . } "
        "?place wdt:P625 ?coord . } LIMIT 10"
    )
    url = f"{_WIKIDATA_SPARQL_URL}?{urllib.parse.urlencode({'query': query, 'format': 'json'})}"
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, ValueError, TimeoutError) as exc:
        logger.warning("Wikidata query failed for %r: %s", venue, exc)
        return None
    finally:
        time.sleep(_WIKIDATA_DELAY)

    for binding in data.get("results", {}).get("bindings", []):
        m = _WKT_POINT_RE.search(binding.get("coord", {}).get("value", ""))
        if not m:
            continue
        lon, lat = float(m.group(1)), float(m.group(2))
        if _haversine_km(lat, lon, anchor[0], anchor[1]) <= _WIKIDATA_MAX_KM:
            return lat, lon
    return None


def resolve_one(conn, row, cache: dict) -> dict:
    """Resolve one seeded venue row to a coordinate via the ladder.

    Ladder (stop at first hit): (1) bounded Nominatim venue-name search near the
    city anchor; (2) Wikidata P625 validated against the anchor; (3) the city
    anchor itself as a city-level pin. Yields ``source='failed'`` when the city
    cannot be anchored at all.

    Args:
        conn: SQLite connection.
        row: A ``venue_geocoded`` row (needs venue/city/region/country/*_norm).
        cache: Per-run city-anchor cache (see :func:`_city_anchor`).

    Returns:
        Dict with ``lat``, ``lon``, ``source``, ``confidence``, ``note``.
    """
    venue = (row["venue"] or "").strip()
    anchor, anchor_source = _city_anchor(conn, row, cache)

    if anchor is None:
        return {"lat": None, "lon": None, "source": "failed", "confidence": "none",
                "note": "no city anchor (setlist.fm coord absent, city geocode failed)"}

    # Step 1 — bounded Nominatim venue search near the anchor.
    if venue:
        res = _geocode_retry(venue, viewbox=_city_viewbox(*anchor), bounded=True)
        if res.get("lat") is not None:
            return {"lat": float(res["lat"]), "lon": float(res["lon"]),
                    "source": "bounded_venue", "confidence": res.get("confidence") or "medium",
                    "note": res.get("display_name")}

    # Step 2 — Wikidata (demolished venues OSM lacks), validated against anchor.
    if venue:
        wd = _wikidata_venue_coord(venue, anchor)
        if wd is not None:
            return {"lat": wd[0], "lon": wd[1], "source": "wikidata",
                    "confidence": "high", "note": "Wikidata P625"}

    # Step 3 — city-level fallback pin (anchor coordinate).
    return {"lat": anchor[0], "lon": anchor[1], "source": anchor_source,
            "confidence": "city", "note": f"city-level pin ({anchor_source})"}


def region_conflict_rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Rows whose pin may have come from a same-named city in another state (BUG-370).

    Before BUG-370 the city anchor was cached and setlist.fm-matched on
    ``city_norm`` alone, so within a ``city_norm`` that spans two or more
    North American regions, every row after the first could be anchored in the
    wrong state. Returns the non-manual, non-seeded rows with a recognised
    region in every such group.

    Args:
        conn: Connection with ``row_factory = sqlite3.Row``.

    Returns:
        ``venue_geocoded`` rows to re-resolve, ordered by city then venue.
    """
    by_city: dict[str, list[sqlite3.Row]] = {}
    for row in conn.execute(
        "SELECT * FROM venue_geocoded WHERE manual_override = 0 AND source <> 'seeded'"
        " AND TRIM(COALESCE(region, '')) <> '' ORDER BY city_norm, venue_norm"
    ):
        if _region_code(row["region"]):
            by_city.setdefault(row["city_norm"], []).append(row)
    out: list[sqlite3.Row] = []
    for rows in by_city.values():
        if len({_region_code(r["region"]) for r in rows}) > 1:
            out.extend(rows)
    return out


def misplaced_rows(conn: sqlite3.Connection, max_km: float = 150.0) -> list[dict]:
    """Rows pinned far from every place their city could be (BUG-404).

    Uses stored coordinates only, no network. A better pin is taken from another row
    of the same venue in the right city, else it is the city's own coordinate.

    Args:
        conn: Connection with ``row_factory = sqlite3.Row``.
        max_km: Distance from the city coordinate that still counts as right.

    Returns:
        One dict per misplaced row: ``row``, ``km`` (how far off the pin is) and the new
        ``lat``, ``lon``, ``source`` and ``confidence``. ``lat`` is ``None`` when the row
        names no state and the city exists in several.
    """
    rows = conn.execute("SELECT * FROM venue_geocoded WHERE lat IS NOT NULL"
                        " AND source NOT IN ('seeded', 'failed')").fetchall()
    places: dict = {}
    good: dict[str, list[sqlite3.Row]] = {}
    bad = []
    for row in rows:
        land, state = _place(row["city"], row["region"], row["country"])
        key = (row["city_norm"], land, state)
        if not land:
            continue
        if key not in places:
            places[key] = _setlistfm_city_coords(conn, row["city_norm"], land, state)
        if not places[key]:
            continue
        km = min(_haversine_km(row["lat"], row["lon"], *p) for p in places[key])
        if km <= max_km:
            good.setdefault(row["venue_norm"], []).append(row)
        elif not row["manual_override"]:
            bad.append((row, km, land, state, places[key]))
    out = []
    for row, km, land, state, coords in bad:
        if any(_haversine_km(*coords[0], *p) > max_km for p in coords[1:]) and not state:
            coords = _setlistfm_city_coords(conn, row["city_norm"], land, state,
                                            row["venue_norm"])
        fix = {"row": row, "km": km, "lat": None, "lon": None, "source": None,
               "confidence": None}
        if coords:
            twin = next((g for g in good.get(row["venue_norm"], [])
                         if g["confidence"] != "city"
                         and _haversine_km(g["lat"], g["lon"], *coords[0]) <= 50), None)
            fix.update({k: twin[k] for k in ("lat", "lon", "source", "confidence")} if twin
                       else {"lat": coords[0][0], "lon": coords[0][1],
                             "source": "setlistfm_city", "confidence": "city"})
        out.append(fix)
    return out


def reset_region_conflicts(db_path: str | None = None, apply: bool = False) -> dict:
    """Send :func:`region_conflict_rows` back to ``seeded`` for a fresh resolve.

    The pin is cleared with the source, so until :func:`resolve_venues` runs
    the dossier falls back to its city-centre locator instead of showing a
    possibly wrong-state pin. Manual rows are never touched.

    Args:
        db_path: Optional DB path override.
        apply: Write the reset; ``False`` (default) only reports.

    Returns:
        ``{"rows": n, "cities": [...], "applied": bool}``.
    """
    init_db(db_path)
    conn = get_connection(db_path)
    rows = region_conflict_rows(conn)
    if apply and rows:
        with conn:
            conn.executemany(
                "UPDATE venue_geocoded SET source='seeded', lat=NULL, lon=NULL,"
                " confidence=NULL, note='BUG-370 reset: region-blind anchor'"
                " WHERE venue_norm=? AND city_norm=? AND manual_override=0",
                [(r["venue_norm"], r["city_norm"]) for r in rows],
            )
    cities = sorted({r["city_norm"] for r in rows})
    logger.info("BUG-370 region-conflict reset: %d row(s) in %d cities (applied=%s)",
                len(rows), len(cities), apply)
    return {"rows": len(rows), "cities": cities, "applied": apply}


def resolve_venues(db_path: str | None = None, limit: int | None = None,
                   retry_failed: bool = False) -> dict:
    """Run the resolution ladder over unresolved venues, updating ``venue_geocoded``.

    Processes rows with ``source='seeded'`` (and ``source='failed'`` when
    ``retry_failed``), skipping ``manual_override=1``. Updates in place; never
    touches a manual row. Network-bound (Nominatim + Wikidata) — use ``limit``
    for a smoke test.

    Args:
        db_path: Optional DB path override.
        limit: Max venues to process this run (``None`` = all).
        retry_failed: Also re-attempt rows previously marked ``source='failed'``.

    Returns:
        Summary dict with per-source resolved counts and totals.
    """
    init_db(db_path)
    conn = get_connection(db_path)

    sources = "('seeded','failed')" if retry_failed else "('seeded')"
    sql = (f"SELECT * FROM venue_geocoded WHERE source IN {sources} "
           f"AND manual_override = 0 ORDER BY venue_norm, city_norm")
    if limit is not None:
        sql += f" LIMIT {int(limit)}"
    rows = conn.execute(sql).fetchall()

    cache: dict = {}
    by_source: dict[str, int] = {}
    processed = 0
    for row in rows:
        result = resolve_one(conn, row, cache)
        conn.execute(
            """UPDATE venue_geocoded
                   SET lat=?, lon=?, source=?, confidence=?, note=?,
                       geocoded_at=CURRENT_TIMESTAMP
                   WHERE venue_norm=? AND city_norm=? AND manual_override=0""",
            (result["lat"], result["lon"], result["source"], result["confidence"],
             result.get("note"), row["venue_norm"], row["city_norm"]),
        )
        by_source[result["source"]] = by_source.get(result["source"], 0) + 1
        processed += 1
        # Commit per venue: each row's UPDATE otherwise holds the SQLite write
        # lock across the NEXT venues' network waits (a 25-row batch = minutes
        # locked), starving the live backend's writes.
        conn.commit()
        if processed % 25 == 0:
            logger.info("venue resolve progress: %d/%d", processed, len(rows))
    conn.commit()

    summary = {
        "processed": processed,
        "by_source": by_source,
        "cities_anchored": sum(1 for v in cache.values() if v[0] is not None),
        "cities_seen": len(cache),
    }
    logger.info("venue_gazetteer resolve: %s", summary)
    return summary


if __name__ == "__main__":  # pragma: no cover
    import sys

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    if len(sys.argv) > 1 and sys.argv[1] == "resolve":
        lim = int(sys.argv[2]) if len(sys.argv) > 2 else None
        print(resolve_venues(limit=lim))
    elif len(sys.argv) > 1 and sys.argv[1] == "reset-region-conflicts":
        print(reset_region_conflicts(apply="--apply" in sys.argv))
    else:
        print(seed_venues())
