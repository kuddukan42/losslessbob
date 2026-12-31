"""GET /api/collection/routes: the private-LB folder's state for the Mounts screen."""

import pytest
from flask import Flask

import backend.filer as filer
from backend import db as database
from backend.routes.mounts import bp


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(database, "get_collection_routes", lambda *a, **k: [])
    app = Flask(__name__)
    app.register_blueprint(bp)
    return app.test_client()


def _get(client, monkeypatch, path):
    monkeypatch.setattr(filer, "private_collection_path", lambda *a, **k: path)
    return client.get("/api/collection/routes").get_json()


def test_reachable_folder(client, monkeypatch, tmp_path):
    got = _get(client, monkeypatch, str(tmp_path))
    assert got["private_path"] == str(tmp_path)
    assert got["private"]["online"] is True
    assert got["private"]["free"] != "—"


def test_unreachable_folder(client, monkeypatch, tmp_path):
    got = _get(client, monkeypatch, str(tmp_path / "gone"))
    assert got["private"]["online"] is False


def test_unset(client, monkeypatch):
    got = _get(client, monkeypatch, "")
    assert (got["private_path"], got["private"]) == ("", None)
