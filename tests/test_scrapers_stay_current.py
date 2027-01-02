"""The scrapers bring in corrections and late setlists, and an error page never
replaces good data (review of all scrapers, 2026-12-30)."""
from __future__ import annotations

import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

PAGE = "<html><head><title> LB-{n} </title></head><body>{body}</body></html>"
TABLE = ("<table><tr><th>Date</th><th>Location</th><th>Rating</th></tr>"
         "<tr><td>7/28/00</td><td>{loc}</td><td>A</td></tr></table>")


@pytest.fixture
def app_db(tmp_path, monkeypatch):
    """A fresh database plus site folders, and no waiting."""
    import backend.db as db
    import backend.paths as paths
    from backend import bobdylan_scraper, scraper, setlistfm, site_crawler

    db_path = str(tmp_path / "test.db")
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", Path(db_path))
    db.init_db(db_path)
    site = tmp_path / "site"
    (site / "detail").mkdir(parents=True)
    monkeypatch.setattr(site_crawler, "SITE_DIR", site)
    monkeypatch.setattr(scraper, "SITE_DETAIL_DIR", site / "detail")
    monkeypatch.setattr(scraper, "detail_page_path", lambda i: site / "detail" / f"LB-{i}.html")
    monkeypatch.setattr(site_crawler, "_robots_loaded", True)
    monkeypatch.setattr(site_crawler, "_robots_crawl_delay", 0.0)
    for mod in (bobdylan_scraper, setlistfm, site_crawler):
        monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    yield SimpleNamespace(path=db_path, conn=db.get_connection(db_path), site=site)
    db.close_connection(db_path)


# ── LB mirror ────────────────────────────────────────────────────────────────


def _crawl(app_db, monkeypatch, answer, scope="full"):
    """Crawl with one known page; every other URL answers 304. Return (result, asked)."""
    from backend import site_crawler
    url = site_crawler.BASE_URL + "/detail/LB-04711.html"
    page = app_db.site / "detail" / "LB-04711.html"
    page.write_text(PAGE.format(n=4711, body=TABLE.format(loc="Denver, CO")))
    app_db.conn.execute(
        "INSERT INTO site_inventory(url, status, last_modified, relative_path) "
        "VALUES (?, 'downloaded', 'old', 'detail/LB-04711.html')", (url,))
    app_db.conn.execute("INSERT INTO entries(lb_number, date_str, location, status) "
                        "VALUES (4711, '7/28/00', 'Denver, CO', 'ok')")
    app_db.conn.commit()
    asked = []

    def fetch(session, u, last_modified, delay_ms):
        asked.append(u)
        return answer if u == url else (304, None, last_modified)

    monkeypatch.setattr(site_crawler, "_fetch_page", fetch)
    result = site_crawler.crawl(scope=scope, delay_ms=0, db_path=app_db.path)
    return result, url in asked, page.read_text()


def _location(app_db) -> str:
    return app_db.conn.execute("SELECT location FROM entries WHERE lb_number = 4711").fetchone()[0]


def test_full_crawl_brings_lb_corrections_into_the_entry(app_db, monkeypatch):
    new = PAGE.format(n=4711, body=TABLE.format(loc="Boulder, CO")).encode()
    result, asked, page = _crawl(app_db, monkeypatch, (200, new, "new"))
    assert asked and result["entries_updated"] == 1
    assert "Boulder" in page and _location(app_db) == "Boulder, CO"


@pytest.mark.parametrize(("held", "page", "expected"), [
    ("Boulder, CO", "Denver, CO", "Boulder, CO"),   # LB still has the error: correction stays
    ("Boulder, CO", "Aspen, CO", "Aspen, CO"),      # LB changed it itself: LB wins
    ("Denver, CO", "Denver, CO", "Denver, CO"),     # only shown beside LB's text
])
def test_correction_survives_a_new_reading_of_the_page(app_db, monkeypatch, held, page, expected):
    from backend import site_crawler
    app_db.conn.execute(
        "INSERT INTO corrections(entity_kind, entity_key, field, original, corrected, decided_at)"
        " VALUES ('entry', '4711', 'location', 'Denver, CO', 'Boulder, CO', '2027-01-02')")
    app_db.conn.commit()
    real = site_crawler._update_entries

    def update(lbs, db_path):
        app_db.conn.execute("UPDATE entries SET location = ? WHERE lb_number = 4711", (held,))
        app_db.conn.commit()
        return real(lbs, db_path)

    monkeypatch.setattr(site_crawler, "_update_entries", update)
    new = PAGE.format(n=4711, body=TABLE.format(loc=page) + "<p>new text</p>").encode()
    result, _asked, _page = _crawl(app_db, monkeypatch, (200, new, "new"))
    assert result["entries_updated"] == 1 and _location(app_db) == expected


@pytest.mark.parametrize("encoding", ["utf-8", "cp1252"])
def test_umlauts_survive_both_encodings(app_db, monkeypatch, encoding):
    new = PAGE.format(n=4711, body=TABLE.format(loc="Düsseldorf")).encode(encoding)
    _crawl(app_db, monkeypatch, (200, new, "new"))
    assert _location(app_db) == "Düsseldorf"


def test_incremental_crawl_does_not_ask_for_known_pages(app_db, monkeypatch):
    _result, asked, _page = _crawl(app_db, monkeypatch, (304, None, "old"), scope="incremental")
    assert not asked


@pytest.mark.parametrize("answer", [
    (503, b"<html><title>Down</title></html>", None),
    (403, b"Forbidden", None),
    (200, b"<html><title>Site under maintenance</title></html>", None),
])
def test_error_page_never_replaces_a_good_copy(app_db, monkeypatch, answer):
    result, _asked, page = _crawl(app_db, monkeypatch, answer)
    assert "Denver" in page and _location(app_db) == "Denver, CO"
    assert result["failed"] == 1


def test_new_link_is_fetched_before_the_remaining_known_pages(app_db, monkeypatch):
    """A full check takes days; a page it discovers must not wait for the end of it."""
    from backend import site_crawler
    known = [f"{site_crawler.BASE_URL}/detail/LB-{n:05d}.html" for n in (1, 2, 3)]
    new = f"{site_crawler.BASE_URL}/detail/LB-00099.html"
    app_db.conn.executemany(
        "INSERT INTO site_inventory(url, status) VALUES (?, 'downloaded')", [(u,) for u in known])
    app_db.conn.commit()
    asked = []

    def fetch(session, url, last_modified, delay_ms):
        asked.append(url)
        if url == known[0]:
            body = PAGE.format(n=1, body='<a href="LB-00099.html">LB-99</a>')
            return 200, body.encode(), "new"
        return (404 if url == new else 304), None, last_modified

    monkeypatch.setattr(site_crawler, "_fetch_page", fetch)
    site_crawler.crawl(scope="full", delay_ms=0, db_path=app_db.path)
    assert asked.index(new) == asked.index(known[0]) + 1
    row = app_db.conn.execute(
        "SELECT status, last_checked_at FROM site_inventory WHERE url = ?", (new,)).fetchone()
    assert row[0] == "not_found" and row[1]


def test_crawl_stops_when_the_site_is_down(app_db, monkeypatch):
    from backend import site_crawler
    app_db.conn.executemany(
        "INSERT INTO site_inventory(url, status) VALUES (?, 'downloaded')",
        [(f"{site_crawler.BASE_URL}/detail/LB-{n:05d}.html",) for n in range(1, 40)])
    app_db.conn.commit()
    monkeypatch.setattr(site_crawler, "_fetch_page", lambda *a: (0, None, None))
    result = site_crawler.crawl(scope="full", delay_ms=0, db_path=app_db.path)
    assert result["status"] == "error"
    assert result["failed"] == site_crawler._MAX_FAILED_IN_A_ROW


def test_crash_does_not_leave_the_crawler_running(app_db, monkeypatch):
    from backend import site_crawler
    monkeypatch.setattr(site_crawler, "_fetch_page", lambda *a: 1 / 0)
    assert site_crawler.crawl(delay_ms=0, db_path=app_db.path)["status"] == "error"
    status = site_crawler.get_crawler_status()
    assert status["running"] is False and status["stage"] == "error"


def test_robots_crawl_delay_is_the_lower_limit(monkeypatch):
    from backend import site_crawler
    monkeypatch.setattr(site_crawler, "_robots_loaded", False)
    monkeypatch.setattr(site_crawler, "_robots_crawl_delay", 0.0)
    monkeypatch.setattr(site_crawler, "_robots_disallowed", set())
    session = SimpleNamespace(get=lambda *a, **k: SimpleNamespace(
        status_code=200, text="User-agent: *\nCrawl-delay: 10\nDisallow: /admin/"))
    assert site_crawler.polite_delay_ms(1500, session) == 10_000
    assert site_crawler.polite_delay_ms(20_000, session) == 20_000
    assert not site_crawler._robots_allowed("https://x/admin/a.html")


# ── LB entries ───────────────────────────────────────────────────────────────

def test_page_that_is_no_entry_does_not_blank_the_entry(app_db, monkeypatch):
    from backend import scraper
    app_db.conn.execute("INSERT INTO entries(lb_number, date_str, location, status) "
                        "VALUES (4711, '7/28/00', 'Denver, CO', 'ok')")
    app_db.conn.commit()
    monkeypatch.setattr(scraper, "_fetch", lambda url: (
        SimpleNamespace(content=b"<html><title>Maintenance</title></html>"), 200))
    assert scraper.scrape_entry(4711, force=True, db_path=app_db.path) == {
        "error": "unrecognised_page"}
    assert _location(app_db) == "Denver, CO"


def test_crash_does_not_leave_the_scrape_running(app_db, monkeypatch):
    from backend import scraper
    monkeypatch.setattr(scraper, "scrape_entry", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        scraper.scrape_range([1, 2], db_path=app_db.path)
    assert scraper.get_scrape_status()["running"] is False


@pytest.mark.parametrize(("text", "is_setlist"), [
    ("01-Watching the River Flow, 02-Love Sick, 03-It Ain't Me, Babe", True),
    ("1-01-I Can't Be Satisfied [0:05:14.96], 1-02-Isis, 1-03-Sara", True),
    ("CMC-8 mics, SBM-1, recorded 10-12-95, 11-04-95, 12-14-95", False),
])
def test_setlist_numbered_with_dashes(text, is_setlist):
    from backend.db import is_setlist_para
    assert is_setlist_para(text) is is_setlist


# ── bootleg catalog ──────────────────────────────────────────────────────────

def test_page_without_rows_does_not_empty_the_bootleg_catalog(app_db, monkeypatch):
    from backend import bootleg_scraper
    app_db.conn.executemany(
        "INSERT INTO bootleg_titles(lb_number, title, date_str, location, cd_count) "
        "VALUES (?, 't', '1/1/66', 'x', 1)", [(n,) for n in range(1, 11)])
    app_db.conn.commit()
    resp = SimpleNamespace(headers={}, content=b"<html><body>Not found</body></html>",
                           raise_for_status=lambda: None)
    monkeypatch.setattr(bootleg_scraper.requests, "head", lambda *a, **k: resp)
    monkeypatch.setattr(bootleg_scraper.requests, "get", lambda *a, **k: resp)
    assert bootleg_scraper.scrape_bootlegs(db_path=app_db.path)["status"] == "failed"
    assert app_db.conn.execute("SELECT COUNT(*) FROM bootleg_titles").fetchone()[0] == 10


# ── bobdylan.com ─────────────────────────────────────────────────────────────

def test_recent_show_without_setlist_is_read_again(app_db, monkeypatch):
    from backend import bobdylan_scraper as bd
    today = datetime.date.today()
    ago = lambda n: (today - datetime.timedelta(days=n)).isoformat()  # noqa: E731
    shows = {  # url: (show date, read on)
        "same-day": (ago(5), ago(5)), "read-today": (ago(5), ago(0)),
        "long-ago": (ago(900), ago(400)), "has-setlist": (ago(6), ago(6))}
    app_db.conn.executemany(
        "INSERT INTO bobdylan_shows(bobdylan_url, date_str, scraped_at) VALUES (?, ?, ?)",
        [(u, d, f"{s}T12:00:00") for u, (d, s) in shows.items()])
    app_db.conn.execute("INSERT INTO bobdylan_setlist(bobdylan_url, position, track_name) "
                        "VALUES ('has-setlist', 0, 'Hurricane')")
    app_db.conn.commit()
    monkeypatch.setattr(bd, "fetch_sitemap_urls", lambda: [(ago(5), "same-day")])
    bd.run_discover(db_path=app_db.path)
    assert [r[0] for r in app_db.conn.execute(
        "SELECT bobdylan_url FROM bobdylan_shows WHERE scraped_at IS NULL")] == ["same-day"]


def test_empty_sitemaps_are_an_error_not_done(app_db, monkeypatch):
    from backend import bobdylan_scraper as bd
    monkeypatch.setattr(bd, "fetch_sitemap_urls", lambda: [])
    bd.run_update(db_path=app_db.path)
    assert bd.get_status()["status"] == "error"


# ── setlist.fm ───────────────────────────────────────────────────────────────

def _show(songs):
    return {"itemsPerPage": 20, "total": 1, "setlist": [{
        "id": "a", "eventDate": "08-12-2026", "sets": {"set": [
            {"song": [{"name": s} for s in songs]}]}}]}


def test_setlistfm_correction_replaces_the_stored_setlist(app_db, monkeypatch):
    from backend import setlistfm

    def run(songs):
        monkeypatch.setattr(setlistfm, "_fetch_page", lambda page, key: _show(songs))
        setlistfm.run_update(db_path=app_db.path, api_key="k")
        return ([r[0] for r in app_db.conn.execute(
            "SELECT track_name FROM setlistfm_setlist ORDER BY position")],
            setlistfm.get_status()["shows_changed"])

    assert run([]) == ([], 1)                                       # listed before the songs
    assert run(["Hurricane", "Isis", "Sara"]) == (["Hurricane", "Isis", "Sara"], 1)
    assert run(["Isis", "Sara"]) == (["Isis", "Sara"], 1)
    assert run(["Isis", "Sara"]) == (["Isis", "Sara"], 0)
    assert run([]) == (["Isis", "Sara"], 0)                         # emptied: ours is kept


@pytest.mark.parametrize(("complete", "left"), [(True, ["a"]), (False, ["a", "gone"])])
def test_setlistfm_drops_deleted_shows_only_after_a_complete_pass(
        app_db, monkeypatch, complete, left):
    from backend import setlistfm
    app_db.conn.execute("INSERT INTO setlistfm_shows(setlistfm_id, date_str) "
                        "VALUES ('gone', '1995-12-07')")
    app_db.conn.commit()
    first = _show(["Isis"]) | {"itemsPerPage": 1, "total": 1 if complete else 2}
    monkeypatch.setattr(setlistfm, "_fetch_page", lambda page, key: first if page == 1 else None)
    setlistfm.run_update(db_path=app_db.path, api_key="k", force=True)
    assert [r[0] for r in app_db.conn.execute(
        "SELECT setlistfm_id FROM setlistfm_shows ORDER BY 1")] == left


# ── Olof and bobserve ────────────────────────────────────────────────────────

def test_olof_index_is_asked_for_and_falls_back_to_disk(tmp_path, monkeypatch):
    from backend import olof_fetcher
    monkeypatch.setattr(olof_fetcher, "_REQUEST_DELAY", 0)
    page = tmp_path / "still.htm"
    page.write_bytes(b"old")
    seen = []

    def answer(resp):
        def fetch(url, retries=3, if_modified_since=None):
            seen.append(if_modified_since)
            return resp
        monkeypatch.setattr(olof_fetcher, "_fetch", fetch)
        return olof_fetcher._load("still.htm", "u", tmp_path, refresh=False, persist=True)

    assert answer(None) == b"old"
    assert answer(SimpleNamespace(status_code=304, content=b"")) == b"old"
    assert answer(SimpleNamespace(status_code=200, content=b"new")) == b"new"
    assert page.read_bytes() == b"new"
    assert all(s and s.endswith("GMT") for s in seen)


@pytest.mark.parametrize(("show", "saved", "again"), [
    ("2026-12-08", "2026-12-14", True),     # the setlist may still have been incomplete
    ("2026-12-08", "2026-12-30", False),    # already asked today
    ("2026-11-01", "2026-12-14", False),    # saved long after the show
    ("2027-03-01", "2026-12-14", True),     # saved before the show
    ("unknown", "2026-12-14", False),
])
def test_bobserve_page_saved_near_its_show_is_fetched_again(show, saved, again):
    from backend.bobserve_fetcher import _needs_refetch
    assert _needs_refetch(show, f"{saved}T10:00:00", datetime.date(2026, 12, 30)) is again




@pytest.mark.parametrize(("listed", "left"), [
    ({1, 2, 3, 4, 5, 6}, 6), ({1, 2, 3, 4, 5}, 5),      # one cancelled show goes
    (set(), 6),                                         # a broken year page removes nothing
])
def test_bobserve_show_dropped_by_the_site_is_removed(app_db, listed, left):
    from backend.bobserve_fetcher import _remove_dropped_events
    app_db.conn.executemany(
        "INSERT INTO olof_pages(filename, url, corpus, year) VALUES (?, 'u', ?, 2026)",
        [(f"bobserve_event_{n}.html", "bobserve") for n in range(1, 7)] + [("DSN9.htm", "dsn")])
    app_db.conn.commit()
    _remove_dropped_events(app_db.conn, listed, [2026])
    count = app_db.conn.execute("SELECT COUNT(*) FROM olof_pages WHERE corpus = ?", ("bobserve",))
    assert count.fetchone()[0] == left
    assert app_db.conn.execute("SELECT 1 FROM olof_pages WHERE corpus = 'dsn'").fetchone()


def test_unpublished_lb_is_not_counted_as_an_error(app_db, monkeypatch):
    from backend import scraper
    monkeypatch.setattr(scraper, "_fetch", lambda url: (None, 404 if "04711" in url else 0))
    monkeypatch.setattr(scraper.time, "sleep", lambda s: None)
    scraper.scrape_range([4711, 4712], force=True, delay_ms=0, db_path=app_db.path)
    status = scraper.get_scrape_status()
    assert (status["skipped"], status["errors"]) == (1, 1)


def test_torrent_search_skips_lbs_held_under_a_linked_number(app_db):
    from backend import db
    from backend.db.aliases import held_sql
    app_db.conn.executemany("INSERT OR REPLACE INTO lb_master(lb_number, lb_status) "
                            "VALUES (?, 'public')", [(n,) for n in range(4711, 4716)])
    app_db.conn.executemany("INSERT OR IGNORE INTO entries(lb_number) VALUES (?)",
                            [(n,) for n in range(4711, 4716)])
    app_db.conn.executemany("INSERT INTO my_collection(lb_number, folder_name, disk_path) "
                            "VALUES (?, 'f', ?)", [(4711, "/x/1"), (4714, "/x/4")])
    app_db.conn.executemany("INSERT INTO lb_alias(alias_lb, canonical_lb) VALUES (?, ?)",
                            [(4712, 4711), (4714, 4713)])
    app_db.conn.commit()
    assert db.get_wtrf_pending_lb_numbers(app_db.path) == [4715]
    marks = app_db.conn.execute(f"SELECT lb_number, {held_sql('lb_number')} FROM "  # noqa: S608
                                "(SELECT lb_number FROM entries WHERE lb_number BETWEEN 4711 "
                                "AND 4715 UNION ALL SELECT NULL)").fetchall()
    assert {lb: held for lb, held in marks} == {
        4711: 1, 4712: 1, 4713: 1, 4714: 1, 4715: 0, None: 0}
