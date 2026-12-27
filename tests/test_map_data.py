"""GET /api/map/data filters and /api/map/counts (BUG-399)."""
import pytest


@pytest.fixture()
def client(tmp_path, monkeypatch):
    import backend.paths as _p
    from backend import db
    path = str(tmp_path / "t.db")
    monkeypatch.setattr(_p, "DATA_DIR", tmp_path)
    db.init_db(path)
    monkeypatch.setattr(db, "DB_PATH", path)
    db.join_init_bg_threads()
    conn = db.get_connection(path)
    rows = [(1, "11/9/80", "A", "public"), (2, "10/13/02", "A", "public"),
            (3, "6/xx/1987", "B", "private"), (4, "xx/xx/xx", "B", "public"),
            (5, "1/1/30", "B", "public"), (6, "1/1/99", "nowhere", "missing")]
    for lb, date, loc, status in rows:
        conn.execute("INSERT INTO entries(lb_number, date_str, location, status)"
                     " VALUES (?,?,?,'ok')", (lb, date, loc))
        conn.execute("INSERT OR REPLACE INTO lb_master(lb_number, lb_status) VALUES (?,?)",
                     (lb, status))
    conn.executemany("INSERT INTO location_geocoded(location_text, lat, lon, source, confidence)"
                     " VALUES (?,?,?,'manual','high')", [("A", 37.5, -122.25), ("B", 10.0, 20.0)])
    conn.execute("INSERT INTO my_collection(lb_number, folder_name, disk_path)"
                 " VALUES (1, 'x', '/x')")
    conn.commit()
    from backend.app import create_app
    return create_app().test_client()


@pytest.mark.parametrize("query,lbs", [
    ("", {1, 2, 3, 4, 5}),
    ("year_min=1980&year_max=1989", {1, 3}),
    ("year_min=2000", {2, 5}),
    ("year_max=1980", {1}),
    ("owned=true", {1}),
    ("owned=false", {2, 3, 4, 5}),
    ("lat=37.5&lon=-122.25", {1, 2}),
    ("status=private", {3}),
])
def test_filters(client, query, lbs):
    data = client.get(f"/api/map/data?{query}").get_json()
    assert {m["lb_number"] for m in data["markers"]} == lbs


def test_counts(client):
    assert client.get("/api/map/counts").get_json() == {
        "plotted": 5, "unplotted": 1, "by_status": {"public": 4, "private": 1}}
