"""Tests for the venue-level gazetteer seeding (backend/venue_gazetteer.py, TODO-223).

Covers the first slice: normalization keys and ``seed_venues()`` enumerating
distinct concert venues into ``venue_geocoded`` unresolved, richest-source-wins
dedup, re-run idempotency, and never disturbing resolved / manual rows.
"""
from __future__ import annotations

import sqlite3

import pytest

from backend import venue_gazetteer as vg

# ═══════════════════════════════════════════════════════════════════════════════
# 1. normalization
# ═══════════════════════════════════════════════════════════════════════════════

class TestNormalize:
    @pytest.mark.parametrize("raw, expected", [
        ("Fox Theater", "fox theater"),
        ("  Massey   Hall  ", "massey hall"),
        ("St. James Theatre", "st james theatre"),
        ("O2 Arena", "o2 arena"),
        ("Café de Paris", "café de paris"),   # unicode letters preserved
        ("", ""),
        ("---", ""),
        (None, ""),
    ])
    def test_normalize_key_form(self, raw, expected):
        assert vg._normalize(raw) == expected

    def test_theater_and_theatre_stay_distinct(self):
        # Conservative: we do NOT canonicalize spelling variants.
        assert vg._norm_venue("Fox Theater") != vg._norm_venue("Fox Theatre")

    def test_city_key_drops_embedded_state_country(self):
        # City-string variants across sources must collapse to one key.
        assert vg._norm_city("Birmingham") == vg._norm_city("Birmingham, AL") \
            == vg._norm_city("Birmingham, Alabama") == "birmingham"

    def test_venue_key_keeps_commas(self):
        # Venue names can legitimately contain commas — do not truncate them.
        assert vg._norm_venue("Tucson Music Hall, Tucson Convention Center") \
            == "tucson music hall tucson convention center"


# ═══════════════════════════════════════════════════════════════════════════════
# 2. seed_venues()
# ═══════════════════════════════════════════════════════════════════════════════

def _make_db(tmp_path, monkeypatch):
    """Build a temp DB with the venue_geocoded schema + source tables and point
    venue_gazetteer's connection helpers at it."""
    db_file = str(tmp_path / "t.db")

    # venue_gazetteer calls init_db()+get_connection(); stub both to our file so
    # we control the schema without the full app init.
    def _conn(_db_path=None):
        c = sqlite3.connect(db_file)
        c.row_factory = sqlite3.Row
        return c

    monkeypatch.setattr(vg, "init_db", lambda _db_path=None: None)
    monkeypatch.setattr(vg, "get_connection", _conn)

    c = _conn()
    c.executescript(
        """
        CREATE TABLE venue_geocoded (
            venue_norm TEXT NOT NULL, city_norm TEXT NOT NULL,
            venue TEXT, city TEXT, region TEXT, country TEXT,
            lat REAL, lon REAL, source TEXT NOT NULL, confidence TEXT,
            manual_override INTEGER NOT NULL DEFAULT 0, note TEXT,
            geocoded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (venue_norm, city_norm)
        );
        CREATE TABLE olof_events (
            event_id INTEGER, source TEXT, event_type TEXT,
            venue TEXT, city TEXT, region TEXT, country TEXT
        );
        CREATE TABLE setlistfm_shows (
            setlistfm_id TEXT, venue_name TEXT, city TEXT,
            city_state TEXT, country TEXT
        );
        CREATE TABLE bobdylan_shows (
            bobdylan_url TEXT, venue TEXT, location TEXT
        );
        """
    )
    return db_file, c


def test_seed_enumerates_and_dedups(tmp_path, monkeypatch):
    _db, c = _make_db(tmp_path, monkeypatch)
    c.executemany(
        "INSERT INTO olof_events (event_type, venue, city, region, country) VALUES (?,?,?,?,?)",
        [
            ("concert", "Fox Theater", "Oakland", "California", ""),
            ("concert", "Fox Theater", "Oakland", "California", ""),   # dup key
            ("interview", "Radio Studio", "New York", "New York", ""),  # non-concert
            ("concert", "", "Nowhere", "", ""),                          # no venue -> skip
        ],
    )
    c.execute(
        "INSERT INTO setlistfm_shows (venue_name, city, city_state, country) VALUES (?,?,?,?)",
        ("Massey Hall", "Toronto", "ON", "Canada"),
    )
    c.execute("INSERT INTO bobdylan_shows (venue, location) VALUES (?,?)",
              ("Beacon Theatre", "New York"))
    c.commit()

    summary = vg.seed_venues()

    # per_source counts rows returned by each (already-filtered) SELECT: the
    # non-concert interview and the empty-venue concert are filtered in SQL, so
    # olof_events yields just the 2 Fox Theater concert rows.
    assert summary["per_source"] == {
        "olof_events": 2, "setlistfm_shows": 1, "bobdylan_shows": 1,
    }
    # Fox Theater dedups to one; interview + empty-venue rows never appear.
    assert summary["distinct_candidates"] == 3
    assert summary["inserted"] == 3
    assert summary["total_rows"] == 3

    rows = {r["venue_norm"]: r for r in c.execute("SELECT * FROM venue_geocoded")}
    assert set(rows) == {"fox theater", "massey hall", "beacon theatre"}
    fox = rows["fox theater"]
    assert (fox["source"], fox["lat"], fox["lon"], fox["confidence"]) == ("seeded", None, None, None)
    assert fox["region"] == "California"


def test_seed_is_idempotent_and_preserves_resolved_rows(tmp_path, monkeypatch):
    _db, c = _make_db(tmp_path, monkeypatch)
    c.execute(
        "INSERT INTO olof_events (event_type, venue, city, region, country) VALUES (?,?,?,?,?)",
        ("concert", "Fox Theater", "Oakland", "California", ""),
    )
    # A pre-existing manually-fixed row for the same venue must survive re-seed.
    c.execute(
        """INSERT INTO venue_geocoded
               (venue_norm, city_norm, venue, city, lat, lon, source,
                confidence, manual_override)
           VALUES ('fox theater','oakland','Fox Theater','Oakland',
                   37.8080, -122.2680, 'manual', 'high', 1)""",
    )
    c.commit()

    first = vg.seed_venues()
    assert first["inserted"] == 0            # already present
    assert first["already_present"] == 1

    second = vg.seed_venues()
    assert second["total_rows"] == 1         # no growth on re-run

    fox = c.execute("SELECT * FROM venue_geocoded WHERE venue_norm='fox theater'").fetchone()
    assert (fox["source"], fox["manual_override"], fox["lat"]) == ("manual", 1, 37.8080)


class TestIsNumericOrEmptyVenue:
    @pytest.mark.parametrize("venue_norm, expected", [
        ("", True),
        ("2", True),
        ("123 456", True),
        ("o2 arena", False),
        ("fox theater", False),
    ])
    def test_numeric_or_empty(self, venue_norm, expected):
        assert vg._is_numeric_or_empty_venue(venue_norm) == expected


def test_seed_skips_numeric_or_empty_venue(tmp_path, monkeypatch):
    _db, c = _make_db(tmp_path, monkeypatch)
    c.executemany(
        "INSERT INTO olof_events (event_type, venue, city, region, country) VALUES (?,?,?,?,?)",
        [
            ("concert", "2", "Somewhere", "", ""),         # purely numeric -> skip
            ("concert", "123 456", "Elsewhere", "", ""),   # numeric + space -> skip
            ("concert", "Fox Theater", "Oakland", "California", ""),
        ],
    )
    c.commit()

    summary = vg.seed_venues()
    assert summary["distinct_candidates"] == 1
    assert summary["inserted"] == 1

    rows = {r["venue_norm"] for r in c.execute("SELECT * FROM venue_geocoded")}
    assert rows == {"fox theater"}


def test_seed_cleanup_deletes_existing_numeric_row_but_not_manual(tmp_path, monkeypatch):
    _db, c = _make_db(tmp_path, monkeypatch)
    # Pre-existing junk row seeded before the numeric filter existed.
    c.execute(
        """INSERT INTO venue_geocoded (venue_norm, city_norm, venue, city, source, manual_override)
           VALUES ('2', 'somewhere', '2', 'Somewhere', 'seeded', 0)"""
    )
    # A manually-fixed row with a numeric key must survive — deliberate user action.
    c.execute(
        """INSERT INTO venue_geocoded (venue_norm, city_norm, venue, city, source,
               confidence, manual_override)
           VALUES ('3', 'elsewhere', '3', 'Elsewhere', 'manual', 'high', 1)"""
    )
    c.commit()

    summary = vg.seed_venues()
    assert summary["cleaned_numeric_junk"] == 1

    rows = {r["venue_norm"]: r for r in c.execute("SELECT * FROM venue_geocoded")}
    assert "2" not in rows
    assert "3" in rows
    assert rows["3"]["manual_override"] == 1


def test_seed_tolerates_missing_optional_source_tables(tmp_path, monkeypatch):
    _db, c = _make_db(tmp_path, monkeypatch)
    c.execute("DROP TABLE setlistfm_shows")
    c.execute("DROP TABLE bobdylan_shows")
    c.execute(
        "INSERT INTO olof_events (event_type, venue, city, region, country) VALUES (?,?,?,?,?)",
        ("concert", "Fox Theater", "Oakland", "California", ""),
    )
    c.commit()

    summary = vg.seed_venues()
    assert summary["per_source"]["setlistfm_shows"] == 0
    assert summary["per_source"]["bobdylan_shows"] == 0
    assert summary["inserted"] == 1


# ═══════════════════════════════════════════════════════════════════════════════
# 3. resolution ladder
# ═══════════════════════════════════════════════════════════════════════════════

class TestHaversine:
    def test_zero_distance(self):
        assert vg._haversine_km(40.0, -74.0, 40.0, -74.0) == pytest.approx(0.0)

    def test_known_distance(self):
        # NYC <-> LA is ~3936 km.
        d = vg._haversine_km(40.7128, -74.0060, 34.0522, -118.2437)
        assert d == pytest.approx(3936, abs=30)


def _row(**kw):
    base = {"venue": "", "city": "", "region": "", "country": "",
            "venue_norm": "", "city_norm": ""}
    base.update(kw)
    return base


class TestCityAnchor:
    def test_prefers_setlistfm_coord(self, monkeypatch):
        monkeypatch.setattr(
            vg, "_setlistfm_city_coord", lambda conn, cn, country=None, region=None: (51.5, -0.1),
        )
        called = []
        monkeypatch.setattr(vg, "_geocode_retry", lambda *a, **k: called.append(1) or {})
        cache = {}
        coord, src = vg._city_anchor(None, _row(city="London", city_norm="london"), cache)
        assert (coord, src) == ((51.5, -0.1), "setlistfm_city")
        assert called == []  # no Nominatim call when setlist.fm has the coord

    def test_falls_back_to_city_geocode_and_caches(self, monkeypatch):
        monkeypatch.setattr(
            vg, "_setlistfm_city_coord", lambda conn, cn, country=None, region=None: None,
        )
        calls = []

        def fake_geo(query, viewbox=None, bounded=False):
            calls.append(query)
            return {"lat": 41.0, "lon": -73.0, "source": "nominatim", "confidence": "high"}

        monkeypatch.setattr(vg, "_geocode_retry", fake_geo)
        cache = {}
        row = _row(city="Oakland", region="California", city_norm="oakland")
        coord, src = vg._city_anchor(None, row, cache)
        assert (coord, src) == ((41.0, -73.0), "city_geocode")
        # Second venue in the same city hits the cache — no second geocode.
        vg._city_anchor(None, _row(city="Oakland", region="CA", city_norm="oakland"), cache)
        assert calls == ["Oakland, California"]

    def test_same_city_other_state_is_not_cached_together(self, monkeypatch):
        # BUG-370: Portland, ME must not reuse Portland, OR's anchor.
        monkeypatch.setattr(
            vg, "_setlistfm_city_coord", lambda conn, cn, country=None, region=None: None,
        )
        calls = []

        def fake_geo(query, viewbox=None, bounded=False):
            calls.append(query)
            lat = 43.66 if "Maine" in query else 45.52
            return {"lat": lat, "lon": -70.0, "source": "nominatim", "confidence": "high"}

        monkeypatch.setattr(vg, "_geocode_retry", fake_geo)
        cache = {}
        ore, _ = vg._city_anchor(None, _row(city="Portland", region="Oregon",
                                            city_norm="portland"), cache)
        me, _ = vg._city_anchor(None, _row(city="Portland", region="Maine",
                                           city_norm="portland"), cache)
        assert ore[0] == 45.52 and me[0] == 43.66
        assert calls == ["Portland, Oregon", "Portland, Maine"]


class TestRegionCode:
    @pytest.mark.parametrize("text,code", [
        ("Maine", "ME"), ("ME", "ME"), ("me", "ME"), ("D. C.", "DC"),
        ("District Of Columbia", "DC"), ("Québec", "QC"), ("Ontario", "ON"),
    ])
    def test_known(self, text, code):
        assert vg._region_code(text) == code

    @pytest.mark.parametrize("text", ["", None, "The Netherlands", "West Australia"])
    def test_unknown(self, text):
        assert vg._region_code(text) is None


def test_setlistfm_city_coord_respects_state(tmp_path):
    c = sqlite3.connect(str(tmp_path / "s.db"))
    c.execute("CREATE TABLE setlistfm_shows (city TEXT, city_state TEXT, country TEXT,"
              " city_lat REAL, city_lon REAL)")
    c.executemany("INSERT INTO setlistfm_shows VALUES (?,?,?,?,?)", [
        ("Portland", "OR", "United States", 45.52, -122.68),
        ("Portland", "ME", "United States", 43.66, -70.26),
    ])
    assert vg._setlistfm_city_coord(c, "portland", None, "Maine") == (43.66, -70.26)
    assert vg._setlistfm_city_coord(c, "portland", None, "Oregon") == (45.52, -122.68)
    assert vg._setlistfm_city_coord(c, "portland", None, "Vermont") is None
    # No/unrecognised region: old first-match behaviour.
    assert vg._setlistfm_city_coord(c, "portland") == (45.52, -122.68)
    # BUG-404: a region that names another country never matches.
    assert vg._setlistfm_city_coord(c, "portland", None, "Holland") is None


def test_reset_region_conflicts(tmp_path, monkeypatch):
    _db, c = _make_db(tmp_path, monkeypatch)
    c.executemany(
        """INSERT INTO venue_geocoded (venue_norm, city_norm, venue, city, region, lat, lon,
               source, confidence, manual_override) VALUES (?,?,?,?,?,?,?,?,?,?)""",
        [
            ("state theater", "portland", "State Theater", "Portland", "Maine",
             45.4, -122.6, "bounded_venue", "low", 0),
            ("rose garden", "portland", "Rose Garden", "Portland", "OR",
             45.5, -122.6, "bounded_venue", "high", 0),
            ("fixed hall", "portland", "Fixed Hall", "Portland", "Maine",
             43.6, -70.2, "manual", "high", 1),
            ("civic", "oakland", "Civic", "Oakland", "California",
             37.8, -122.2, "bounded_venue", "high", 0),
            ("arena", "oakland", "Arena", "Oakland", "CA",
             37.7, -122.2, "bounded_venue", "high", 0),
        ],
    )
    c.commit()
    dry = vg.reset_region_conflicts()
    assert dry == {"rows": 2, "cities": ["portland"], "applied": False}
    assert c.execute("SELECT COUNT(*) FROM venue_geocoded WHERE source='seeded'"
                     ).fetchone()[0] == 0

    vg.reset_region_conflicts(apply=True)
    rows = {r["venue_norm"]: r for r in c.execute("SELECT * FROM venue_geocoded")}
    assert rows["state theater"]["source"] == "seeded"
    assert rows["state theater"]["lat"] is None
    assert rows["rose garden"]["source"] == "seeded"
    assert rows["fixed hall"]["source"] == "manual"  # manual untouched
    assert rows["civic"]["source"] == "bounded_venue"  # CA == California: no conflict

    def test_empty_city_cannot_anchor(self, monkeypatch):
        monkeypatch.setattr(
            vg, "_setlistfm_city_coord", lambda conn, cn, country=None, region=None: None,
        )
        monkeypatch.setattr(vg, "_geocode_retry", lambda *a, **k: pytest.fail("no geocode"))
        coord, src = vg._city_anchor(None, _row(city="", city_norm=""), {})
        assert (coord, src) == (None, "")


class TestResolveOne:
    def _anchor(self, monkeypatch, coord=(40.0, -74.0), src="city_geocode"):
        monkeypatch.setattr(vg, "_city_anchor", lambda conn, row, cache: (coord, src))

    def test_step1_bounded_venue_hit(self, monkeypatch):
        self._anchor(monkeypatch)
        monkeypatch.setattr(vg, "_geocode_retry",
                            lambda q, viewbox=None, bounded=False:
                            {"lat": 40.75, "lon": -73.99, "confidence": "high",
                             "display_name": "Beacon Theatre"})
        out = vg.resolve_one(None, _row(venue="Beacon Theatre"), {})
        assert out["source"] == "bounded_venue"
        assert (out["lat"], out["lon"], out["confidence"]) == (40.75, -73.99, "high")

    def test_step2_wikidata_when_bounded_misses(self, monkeypatch):
        self._anchor(monkeypatch)
        monkeypatch.setattr(vg, "_geocode_retry",
                            lambda *a, **k: {"lat": None, "lon": None, "source": "failed"})
        monkeypatch.setattr(vg, "_wikidata_venue_coord", lambda venue, anchor: (40.1, -74.1))
        out = vg.resolve_one(None, _row(venue="Old Boston Garden"), {})
        assert out["source"] == "wikidata"
        assert (out["lat"], out["lon"], out["confidence"]) == (40.1, -74.1, "high")

    def test_step3_city_fallback(self, monkeypatch):
        self._anchor(monkeypatch, coord=(40.0, -74.0), src="setlistfm_city")
        monkeypatch.setattr(vg, "_geocode_retry",
                            lambda *a, **k: {"lat": None, "lon": None, "source": "failed"})
        monkeypatch.setattr(vg, "_wikidata_venue_coord", lambda venue, anchor: None)
        out = vg.resolve_one(None, _row(venue="Nowhere Hall"), {})
        assert out["source"] == "setlistfm_city"
        assert (out["lat"], out["lon"], out["confidence"]) == (40.0, -74.0, "city")

    def test_failed_when_no_anchor(self, monkeypatch):
        monkeypatch.setattr(vg, "_city_anchor", lambda conn, row, cache: (None, ""))
        out = vg.resolve_one(None, _row(venue="Ghost Venue", city=""), {})
        assert out["source"] == "failed"
        assert out["lat"] is None


class TestWikidataVenueCoord:
    def _resp(self, monkeypatch, bindings):
        import io
        import json as _json

        class _Ctx:
            def __enter__(self_): return io.BytesIO(
                _json.dumps({"results": {"bindings": bindings}}).encode())
            def __exit__(self_, *a): return False

        monkeypatch.setattr(vg.time, "sleep", lambda *a: None)
        monkeypatch.setattr(vg.urllib.request, "urlopen", lambda *a, **k: _Ctx())

    def test_accepts_coord_within_radius(self, monkeypatch):
        self._resp(monkeypatch, [{"coord": {"value": "Point(-74.01 40.71)"}}])
        assert vg._wikidata_venue_coord("Madison Square Garden", (40.75, -73.99)) \
            == (40.71, -74.01)

    def test_rejects_coord_outside_radius(self, monkeypatch):
        # A same-name venue on the other side of the world must be rejected.
        self._resp(monkeypatch, [{"coord": {"value": "Point(151.2 -33.8)"}}])
        assert vg._wikidata_venue_coord("Fox Theatre", (40.75, -73.99)) is None

    def test_network_error_returns_none(self, monkeypatch):
        monkeypatch.setattr(vg.time, "sleep", lambda *a: None)

        def boom(*a, **k):
            raise vg.urllib.error.URLError("down")

        monkeypatch.setattr(vg.urllib.request, "urlopen", boom)
        assert vg._wikidata_venue_coord("Any", (0.0, 0.0)) is None


class TestResolveVenues:
    def test_updates_seeded_skips_manual_and_honors_limit(self, tmp_path, monkeypatch):
        _db, c = _make_db(tmp_path, monkeypatch)
        c.executemany(
            """INSERT INTO venue_geocoded (venue_norm, city_norm, venue, city, source,
                   manual_override) VALUES (?,?,?,?,?,?)""",
            [
                ("a hall", "oakland", "A Hall", "Oakland", "seeded", 0),
                ("b hall", "oakland", "B Hall", "Oakland", "seeded", 0),
                ("m hall", "oakland", "M Hall", "Oakland", "manual", 1),
            ],
        )
        c.commit()
        monkeypatch.setattr(vg, "_city_anchor",
                            lambda conn, row, cache: ((37.8, -122.3), "city_geocode"))
        monkeypatch.setattr(vg, "_geocode_retry",
                            lambda q, viewbox=None, bounded=False:
                            {"lat": 37.81, "lon": -122.27, "confidence": "high",
                             "display_name": q})
        monkeypatch.setattr(vg, "_wikidata_venue_coord", lambda venue, anchor: None)

        summary = vg.resolve_venues(limit=1)
        assert summary["processed"] == 1  # limit honored

        vg.resolve_venues()  # process the rest
        rows = {r["venue_norm"]: r for r in c.execute("SELECT * FROM venue_geocoded")}
        assert rows["a hall"]["source"] == "bounded_venue"
        assert rows["b hall"]["source"] == "bounded_venue"
        assert rows["a hall"]["lat"] == 37.81
        # manual row untouched.
        assert rows["m hall"]["source"] == "manual"
        assert rows["m hall"]["lat"] is None


# ═══════════════════════════════════════════════════════════════════════════════
# 6. C6: city+country keying + migration
# ═══════════════════════════════════════════════════════════════════════════════

class TestCityCountryKey:
    def test_country_distinguishes_same_named_cities(self):
        uk = vg._norm_city("Birmingham", "United Kingdom")
        us = vg._norm_city("Birmingham", "United States")
        assert uk != us
        assert uk == "birmingham|united kingdom"
        assert us == "birmingham|united states"

    def test_no_country_keeps_bare_city_key(self):
        # Backward compatible: a caller without a country still gets the
        # plain city key, same as before C6.
        assert vg._norm_city("Birmingham") == "birmingham"


def test_migrate_city_norm_with_country(tmp_path, monkeypatch):
    _db, c = _make_db(tmp_path, monkeypatch)
    c.executemany(
        """INSERT INTO venue_geocoded (venue_norm, city_norm, venue, city, country,
               source) VALUES (?,?,?,?,?,?)""",
        [
            ("nec", "birmingham", "NEC", "Birmingham", "United Kingdom", "seeded"),
            ("legion field", "birmingham", "Legion Field", "Birmingham",
             "United States", "seeded"),
            ("no country hall", "smallville", "No Country Hall", "Smallville",
             "", "seeded"),
        ],
    )
    c.commit()

    changed = vg.migrate_city_norm_with_country(c)
    c.commit()
    assert changed == 2  # the "no country" row has nothing to rekey on

    rows = {r["venue_norm"]: r["city_norm"] for r in c.execute("SELECT * FROM venue_geocoded")}
    assert rows["nec"] == "birmingham|united kingdom"
    assert rows["legion field"] == "birmingham|united states"
    assert rows["no country hall"] == "smallville"
    assert rows["nec"] != rows["legion field"]


def test_migrate_city_norm_is_idempotent(tmp_path, monkeypatch):
    _db, c = _make_db(tmp_path, monkeypatch)
    c.execute(
        """INSERT INTO venue_geocoded (venue_norm, city_norm, venue, city, country, source)
           VALUES ('nec', 'birmingham', 'NEC', 'Birmingham', 'United Kingdom', 'seeded')"""
    )
    c.commit()

    first = vg.migrate_city_norm_with_country(c)
    c.commit()
    second = vg.migrate_city_norm_with_country(c)
    assert first == 1
    assert second == 0  # already keyed on city+country -- nothing left to change


def test_migrate_collision_merges_and_keeps_resolved_pin(tmp_path, monkeypatch):
    """TODO-352: a bare-key row colliding with an already country-keyed row is
    merged (better row wins), not stranded; re-running is a no-op."""
    _db, c = _make_db(tmp_path, monkeypatch)
    c.executemany(
        """INSERT INTO venue_geocoded (venue_norm, city_norm, venue, city, country,
               lat, lon, source, manual_override) VALUES (?,?,?,?,?,?,?,?,?)""",
        [
            # old bare row holds the resolved pin; new-key row is a seeded placeholder
            ("nec", "birmingham", "NEC", "Birmingham", "United Kingdom",
             52.45, -1.72, "nominatim", 0),
            ("nec", "birmingham|united kingdom", "NEC", "Birmingham",
             "United Kingdom", None, None, "seeded", 0),
            # old bare row is a placeholder; new-key row is a manual pin -> manual stays
            ("hall", "paris", "Hall", "Paris", "France", None, None, "seeded", 0),
            ("hall", "paris|france", "Hall", "Paris", "France", 48.8, 2.3, "manual", 1),
        ],
    )
    c.execute(
        "CREATE TABLE qc_findings (id INTEGER PRIMARY KEY, rule_id TEXT, "
        "entity_kind TEXT, entity_key TEXT, UNIQUE(rule_id, entity_kind, entity_key))"
    )
    c.execute("INSERT INTO qc_findings (rule_id, entity_kind, entity_key) "
              "VALUES ('R-G1','venue','nec:birmingham')")
    c.commit()

    stats = vg.migrate_city_norm_with_country_stats(c)
    c.commit()
    assert stats["collisions"] == 2
    assert stats["merged_deleted"] == 2
    assert stats["rekeyed"] == 1
    assert stats["qc_rekeyed"] == 1

    rows = {(r["venue_norm"], r["city_norm"]): r for r in c.execute("SELECT * FROM venue_geocoded")}
    assert set(rows) == {("nec", "birmingham|united kingdom"), ("hall", "paris|france")}
    assert rows[("nec", "birmingham|united kingdom")]["lat"] == 52.45
    assert rows[("hall", "paris|france")]["manual_override"] == 1
    assert c.execute("SELECT entity_key FROM qc_findings").fetchone()[0] == \
        "nec:birmingham|united kingdom"

    again = vg.migrate_city_norm_with_country_stats(c)
    assert again == {"rekeyed": 0, "collisions": 0, "merged_deleted": 0, "qc_rekeyed": 0}


def test_migrate_two_bare_rows_same_new_key(tmp_path, monkeypatch):
    """Two rows whose countries differ only by spelling variant normalise to the
    same new key: exactly one row survives."""
    _db, c = _make_db(tmp_path, monkeypatch)
    c.executemany(
        """INSERT INTO venue_geocoded (venue_norm, city_norm, venue, city, country, source)
           VALUES (?,?,?,?,?,?)""",
        [
            ("nec", "birmingham", "NEC", "Birmingham", "United Kingdom", "seeded"),
            ("nec", "birmingham uk", "NEC", "Birmingham", "United  Kingdom", "seeded"),
        ],
    )
    c.commit()
    stats = vg.migrate_city_norm_with_country_stats(c)
    c.commit()
    assert stats["rekeyed"] == 1 and stats["collisions"] == 1
    assert [r[0] for r in c.execute("SELECT city_norm FROM venue_geocoded")] == \
        ["birmingham|united kingdom"]


def test_migrate_missing_columns_is_a_noop(tmp_path, monkeypatch):
    """PRAGMA table_info guard: an old-schema venue_geocoded (or none at all)
    is left alone rather than raising (plan: never assume a clean DB)."""
    db_file = str(tmp_path / "old.db")
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE venue_geocoded (venue_norm TEXT, city_norm TEXT)")
    conn.commit()
    assert vg.migrate_city_norm_with_country(conn) == 0

    conn2 = sqlite3.connect(str(tmp_path / "empty.db"))
    conn2.row_factory = sqlite3.Row
    assert vg.migrate_city_norm_with_country(conn2) == 0


# ── BUG-404: same-named cities in other countries ────────────────────────────

def _setlistfm(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS setlistfm_shows (venue_name TEXT, city TEXT,"
                 " city_state TEXT, country TEXT, city_lat REAL, city_lon REAL)")
    conn.executemany(
        "INSERT INTO setlistfm_shows (venue_name, city, city_state, country, city_lat, city_lon)"
        " VALUES (?,?,?,?,?,?)", [
            ("BJCC", "Birmingham", "AL", "United States", 33.52, -86.80),
            ("NEC", "Birmingham", "ENG", "United Kingdom", 52.47, -1.92),
            ("NCE", "Newcastle", "NSW", "Australia", -32.93, 151.78),
            ("City Hall", "Newcastle upon Tyne", "ENG", "United Kingdom", 54.97, -1.61),
            ("Rec Center", "San Luis Obispo", "CA", "United States", 35.0, 120.0),
            ("Millett Hall", "Oxford", "OH", "United States", 39.51, -84.75),
            ("Tad Smith Coliseum", "Oxford", "MS", "United States", 34.37, -89.52),
        ])


@pytest.mark.parametrize("city,region,country,place", [
    ("Birmingham", "", "England", ("united kingdom", "")),
    ("Birmingham", "Alabama", "", ("united states", "AL")),
    ("Athens, Greece", "", "", ("greece", "")),
    ("Athens", "Georgia", "", ("united states", "GA")),
    ("Hamburg, NY", "", "", ("united states", "NY")),
    ("Hamilton", "Ontario", "Canada", ("canada", "ON")),
    ("Newcastle", "New South Wales", "Australia", ("australia", "")),
    ("Magdeburg", "", "", ("", "")),
])
def test_place(city, region, country, place):
    assert vg._place(city, region, country) == place


def test_city_coord_stays_in_its_country():
    c = sqlite3.connect(":memory:")
    _setlistfm(c)
    assert vg._setlistfm_city_coord(c, "birmingham|england", "England") == (52.47, -1.92)
    assert vg._setlistfm_city_coord(c, "birmingham", None, "Alabama") == (33.52, -86.80)
    assert vg._setlistfm_city_coord(c, "newcastle|england", "England") == (54.97, -1.61)
    assert vg._setlistfm_city_coord(c, "birmingham|france", "France") is None
    # Wrong upstream coordinate, corrected here also when the row has no state.
    assert vg._setlistfm_city_coord(c, "san luis obispo|united states",
                                    "United States") == (35.2828, -120.6596)


def test_anchor_cache_keeps_bare_city_keys_of_two_countries_apart():
    c = sqlite3.connect(":memory:")
    _setlistfm(c)
    cache: dict = {}
    uk, _ = vg._city_anchor(c, _row(city="Birmingham, England", city_norm="birmingham"), cache)
    us, _ = vg._city_anchor(c, _row(city="Birmingham, AL", city_norm="birmingham"), cache)
    assert (uk, us) == ((52.47, -1.92), (33.52, -86.80))


def test_misplaced_rows_and_the_map_locations_that_inherited_them():
    from tools.fix_misplaced_venues import inherited
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    _setlistfm(c)
    c.execute("CREATE TABLE venue_geocoded (venue_norm, city_norm, venue, city, region, country,"
              " lat REAL, lon REAL, source, confidence, manual_override)")
    al, uk = (33.52, -86.80), (52.47, -1.92)
    c.executemany("INSERT INTO venue_geocoded VALUES (?,?,?,?,?,?,?,?,?,?,?)", [
        ("nec", "birmingham|england", "NEC", "Birmingham", "", "England", *al,
         "setlistfm_city", "city", 0),
        ("nec", "birmingham|united kingdom", "NEC", "Birmingham", "", "United Kingdom",
         52.45, -1.72, "wikidata", "high", 0),
        ("odeon", "birmingham|england", "Odeon", "Birmingham", "", "England", *al,
         "setlistfm_city", "city", 1),
        ("bjcc", "birmingham", "BJCC", "Birmingham", "Alabama", "", *al,
         "setlistfm_city", "city", 0),
        ("tad smith coliseum", "oxford|united states", "Tad Smith Coliseum", "Oxford", "",
         "United States", 51.75, -1.26, "setlistfm_city", "city", 0),
        ("some hall", "oxford|united states", "Some Hall", "Oxford", "", "United States",
         51.75, -1.26, "setlistfm_city", "city", 0),
    ])
    fixes = {f["row"]["venue_norm"]: f for f in vg.misplaced_rows(c)}
    assert set(fixes) == {"nec", "tad smith coliseum", "some hall"}  # manual row untouched
    assert (fixes["nec"]["lat"], fixes["nec"]["confidence"]) == (52.45, "high")
    assert (fixes["tad smith coliseum"]["lat"], fixes["tad smith coliseum"]["lon"]) \
        == (34.37, -89.52)  # its own shows say which Oxford
    assert fixes["some hall"]["lat"] is None  # Ohio or Mississippi: not guessed

    c.execute("CREATE TABLE location_geocoded (location_text, lat REAL, lon REAL, note,"
              " manual_override)")
    note = "venue_geocoded: nec | birmingham (setlistfm_city)"
    c.executemany("INSERT INTO location_geocoded VALUES (?,?,?,?,?)", [
        ("Birmingham NEC", *al, note, 0), ("fixed by hand", *al, note, 1),
        ("already moved", *uk, note, 0)])
    assert [n for n, _ in inherited(c, list(fixes.values()))] == ["Birmingham NEC"]
