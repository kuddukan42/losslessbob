"""Which-copy-sounds-better page: stored choices and the routes behind it."""
import pytest

PAIR = {"date": "1994-10-28", "lb_a": 3455, "lb_b": 3431}


@pytest.fixture
def client(tmp_path, monkeypatch):
    import backend.paths as _p
    from backend import db as database
    db_path = str(tmp_path / "t.db")
    monkeypatch.setattr(_p, "DATA_DIR", tmp_path)
    database.init_db(db_path)
    monkeypatch.setattr(database, "DB_PATH", db_path)
    from backend.app import create_app
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


def _choices(client):
    return client.get("/api/listening/choices").get_json()["choices"]


def test_choice_is_stored_once_per_pair_in_either_order(client):
    r = client.post("/api/listening/choices", json={**PAIR, "preferred_lb": 3431, "note": "airy"})
    assert r.status_code == 200
    (row,) = _choices(client)
    assert (row["lb_a"], row["lb_b"], row["preferred_lb"], row["note"]) == (3431, 3455, 3431, "airy")
    swapped = {"date": "1994-10-28", "lb_a": 3431, "lb_b": 3455, "preferred_lb": None}
    client.post("/api/listening/choices", json=swapped)
    (row,) = _choices(client)
    assert row["preferred_lb"] is None and row["note"] == ""


def test_choice_can_be_taken_back(client):
    client.post("/api/listening/choices", json={**PAIR, "preferred_lb": 3455})
    assert client.delete("/api/listening/choices", json=PAIR).status_code == 200
    assert _choices(client) == []


@pytest.mark.parametrize("body", [
    {**PAIR, "preferred_lb": 1}, PAIR, {"date": "x", "preferred_lb": None},
    {**PAIR, "lb_b": 3455, "preferred_lb": None}])
def test_bad_choice_is_refused(client, body):
    assert client.post("/api/listening/choices", json=body).status_code == 400
    assert _choices(client) == []


def test_page_is_served_and_stays_in_its_folder(client, tmp_path):
    assert client.get("/listen/").status_code == 404
    folder = tmp_path / "exports" / "ab_prefer"
    folder.mkdir(parents=True)
    (folder / "index.html").write_text("hello")
    (tmp_path / "exports" / "secret.txt").write_text("no")
    assert client.get("/listen/").data == b"hello"
    assert client.get("/listen/../secret.txt").status_code == 404


def test_verdict_is_stored_replaced_and_taken_back(client):
    url = "/api/listening/verdicts"
    assert client.post(url, json={**PAIR, "verdict": "same", "note": "claps"}).status_code == 200
    client.post(url, json={**PAIR, "lb_a": 3431, "lb_b": 3455, "verdict": "different"})
    (row,) = client.get(url).get_json()["verdicts"]
    assert (row["lb_a"], row["lb_b"], row["verdict"], row["note"]) == (3431, 3455, "different", "")
    assert client.post(url, json={**PAIR, "verdict": "maybe"}).status_code == 400
    assert client.post(url, json=PAIR).status_code == 400
    assert client.delete(url, json=PAIR).status_code == 200
    assert client.get(url).get_json()["verdicts"] == [] == _choices(client)


def test_named_page_is_served(client, tmp_path):
    folder = tmp_path / "exports" / "ab_prefer" / "weak"
    folder.mkdir(parents=True)
    (folder / "index.html").write_text("weak")
    assert client.get("/listen/weak/").data == b"weak"
    assert client.get("/listen/weak").headers["Location"] == "/listen/weak/"
