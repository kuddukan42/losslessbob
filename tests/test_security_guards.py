"""Security regressions: access guard, share isolation, path checks, DB editor, qBittorrent."""
import hashlib
import sqlite3
import zipfile

import pytest
from flask import Flask, jsonify

from backend import access_guard, checksum_utils, lbdir_status, sharing
from backend.paths import attachment_path, safe_join

TOKEN = "test-token"


@pytest.fixture
def client():
    app = Flask(__name__)
    access_guard.install(app, token=TOKEN)

    @app.route("/api/x", methods=["GET", "POST"])
    def _x():
        return jsonify({"ok": True})

    @app.route("/admin")
    def _admin():
        return "admin"

    return app.test_client()


# ── Access guard ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("host,status", [
    ("127.0.0.1:5174", 200), ("localhost:5174", 200), ("[::1]:5174", 200),
    ("evil.example", 403), ("127.0.0.1.evil.example", 403), ("10.0.0.5:5174", 403),
    ("abc.trycloudflare.com", 403),
])
def test_host_must_be_loopback(client, host, status):
    assert client.get("/api/x", headers={"Host": host}).status_code == status


@pytest.mark.parametrize("origin,token,status", [
    (None, None, 200),                          # curl / tools
    ("http://127.0.0.1:5174", None, 200),       # the backend's own pages
    ("http://localhost:5173", None, 403),
    ("http://localhost:5173", "wrong", 403),
    ("http://localhost:5173", TOKEN, 200),
    ("null", None, 403),                        # sandboxed iframe on a hostile page
    ("null", TOKEN, 200),                       # packaged renderer
    ("file://", TOKEN, 200),
    ("https://evil.example", TOKEN, 403),
    ("http://localhost.evil.example", TOKEN, 403),
])
def test_origin_and_token(client, origin, token, status):
    headers = {"Host": "127.0.0.1:5174"}
    if origin:
        headers["Origin"] = origin
    if token:
        headers["X-LB-Token"] = token
    assert client.post("/api/x", headers=headers).status_code == status


def test_preflight_only_for_known_origins(client):
    ok = client.options("/api/x", headers={"Origin": "null"})
    assert ok.status_code == 204 and "X-LB-Token" in ok.headers["Access-Control-Allow-Headers"]
    bad = client.options("/api/x", headers={"Origin": "https://evil.example"})
    assert bad.status_code == 403 and "Access-Control-Allow-Origin" not in bad.headers


def test_write_pages_cannot_be_framed(client):
    assert client.get("/admin").headers["X-Frame-Options"] == "SAMEORIGIN"
    assert "X-Frame-Options" not in client.get("/api/x").headers


def test_scraped_attachments_cannot_run_scripts(tmp_path, monkeypatch):
    from backend.routes import entries
    page = tmp_path / "LBF-00001-x.html"
    page.write_text("<script>1</script>")
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE entry_files(lb_number, clean_name, filename)")
    conn.execute("INSERT INTO entry_files VALUES(1, 'x.html', ?)", (page.name,))
    monkeypatch.setattr(entries.database, "get_connection", lambda *_: conn)
    monkeypatch.setattr(entries, "attachment_path", lambda n: tmp_path / n)
    app = Flask(__name__)
    app.register_blueprint(entries.bp)
    r = app.test_client().get("/api/attachment/1/x.html")
    assert r.status_code == 200 and r.headers["Content-Security-Policy"] == "sandbox"


def test_token_file_is_private_and_stable(tmp_path, monkeypatch):
    monkeypatch.delenv(access_guard.TOKEN_ENV, raising=False)
    path = tmp_path / "api_token"
    first = access_guard.load_token(path)
    assert len(first) >= 32 and access_guard.load_token(path) == first
    assert path.stat().st_mode & 0o077 == 0
    monkeypatch.setenv(access_guard.TOKEN_ENV, "from-electron")
    assert access_guard.load_token(path) == "from-electron" == path.read_text()


# ── Shares ───────────────────────────────────────────────────────────────────

def test_share_app_serves_only_the_download_routes():
    rules = {r.rule for r in sharing.create_share_app().url_map.iter_rules()}
    assert rules == {"/api/share/<token>/", "/api/share/<token>/file/<path:filename>",
                     "/api/share/<token>/zip"}


def test_share_listing_escapes_names_and_links_resolve(tmp_path, monkeypatch):
    name = 'a#b "c" <d>%.flac'
    (tmp_path / name).write_bytes(b"audio")
    share = {"folder_path": str(tmp_path), "files": [name], "lb_number": 1,
             "expires_at": "2999-01-01T00:00:00+00:00"}
    monkeypatch.setitem(sharing._active_shares, "tok", share)
    c = sharing.create_share_app().test_client()
    html = c.get("/api/share/tok/").get_data(as_text=True)
    assert "<d>" not in html and "&lt;d&gt;" in html
    href = html.split('class="dl" href="')[1].split('"')[0]
    assert c.get(f"/api/share/tok/{href}").data == b"audio"
    assert c.get("/api/share/nope/").status_code == 404


# ── Paths ────────────────────────────────────────────────────────────────────

BAD = ["../x", "a/../../x", "/etc/x", "..\\x", "\\x", "C:\\x", "C:/x", "", ".", "..", "a\0b"]


@pytest.mark.parametrize("rel", BAD)
def test_safe_join_refuses(tmp_path, rel):
    with pytest.raises(ValueError):
        safe_join(tmp_path, rel)


@pytest.mark.parametrize("rel", ["a.txt", "cd1/01.flac", "./a", "a..b/c", "...And Then.txt"])
def test_safe_join_accepts(tmp_path, rel):
    assert safe_join(tmp_path, rel) == tmp_path / rel


def test_safe_join_refuses_symlinked_dir(tmp_path):
    base, out = tmp_path / "base", tmp_path / "out"
    base.mkdir()
    out.mkdir()
    (base / "link").symlink_to(out)
    with pytest.raises(ValueError):
        safe_join(base, "link/x.txt")


def test_attachment_path_stays_in_mirror():
    with pytest.raises(ValueError):
        attachment_path("../../../x.txt")


@pytest.mark.parametrize("kind", ["relative", "absolute"])
def test_crafted_lbdir_cannot_move_files_out(tmp_path, kind):
    folder = tmp_path / "in" / "LB-99999"
    folder.mkdir(parents=True)
    target = "../../out.txt" if kind == "relative" else str(tmp_path / "out.txt")
    body = b"payload"
    (folder / "notes.txt").write_bytes(body)
    manifest = folder / "LBF-99999-lbdir.txt"
    manifest.write_text(f"{hashlib.md5(body).hexdigest()} *{target}\n")
    assert checksum_utils.find_reconcilable_files(folder, manifest)["proposals"] == []
    lbdir_status._lbdir_reconcile_text(folder, manifest, 99999)
    assert (folder / "notes.txt").exists() and not (tmp_path / "out.txt").exists()


def test_good_lbdir_still_reconciles(tmp_path):
    body = b"payload"
    (tmp_path / "notes.txt").write_bytes(body)
    manifest = tmp_path / "LBF-99999-lbdir.txt"
    manifest.write_text(f"{hashlib.md5(body).hexdigest()} *docs/notes.txt\n")
    result = lbdir_status._lbdir_reconcile_text(tmp_path, manifest, 99999)
    assert result["renamed"] == ["docs/notes.txt"] and (tmp_path / "docs/notes.txt").exists()


def test_lbdir_rename_route_refuses_escape(tmp_path):
    from backend.routes.lbdir import bp
    app = Flask(__name__)
    app.register_blueprint(bp)
    folder = tmp_path / "f"
    folder.mkdir()
    (folder / "a.txt").write_text("x")
    r = app.test_client().post("/api/lbdir/apply_reconcile", json={
        "folder": str(folder), "renames": [{"from": "a.txt", "to": "../b.txt"}]}).get_json()
    assert r["applied"] == 0 and r["errors"] and (folder / "a.txt").exists()


def test_sitedata_zip_slip(tmp_path, monkeypatch):
    from backend.routes import export
    site = tmp_path / "data" / "site"
    site.mkdir(parents=True)
    monkeypatch.setattr(export, "SITE_DIR", site)
    z = tmp_path / "p.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("site/../escape.txt", "bad")
        zf.writestr("site//abs.txt", "bad")
        zf.writestr("site/sub/ok.txt", "ok")
    res = export._restore_sitedata_zip(z)
    assert len(res["rejected"]) == 2 and (site / "sub/ok.txt").read_text() == "ok"
    assert not (site.parent / "escape.txt").exists()


def test_crawler_skips_climbing_urls():
    from backend.site_crawler import BASE_DOMAIN, _should_skip, _url_to_local
    url = f"http://{BASE_DOMAIN}/files/../../../x.html"
    assert _should_skip(url) and not _should_skip(f"http://{BASE_DOMAIN}/files/x.html")
    with pytest.raises(ValueError):
        _url_to_local(url)


def test_scraper_attachment_names():
    from backend.scraper import _ATTACHMENT_NAME
    assert _ATTACHMENT_NAME.fullmatch("LBF-00001-lbdir.txt")
    assert not _ATTACHMENT_NAME.fullmatch("../../../LBF-1.txt")
    assert not _ATTACHMENT_NAME.fullmatch("LBF-1/../../x")


@pytest.mark.parametrize("name,path", [
    (b"..", [b"a"]), (b"X", [b"..", b"a"]), (b"X", [b"/etc", b"a"]), (b"X", [b"b/../../a"]),
])
def test_torrent_with_climbing_path_refused(tmp_path, name, path):
    from backend.torrent_verify import BencodeError, read_torrent

    def _s(b):
        return str(len(b)).encode() + b":" + b
    info = (b"d5:filesld6:lengthi1e4:pathl" + b"".join(map(_s, path)) + b"eee4:name" + _s(name)
            + b"12:piece lengthi16384e6:pieces20:" + b"x" * 20 + b"e")
    f = tmp_path / "t.torrent"
    f.write_bytes(b"d4:info" + info + b"e")
    with pytest.raises(BencodeError, match="unsafe path"):
        read_torrent(f)


# ── qBittorrent credentials ──────────────────────────────────────────────────

def test_stored_qbt_credentials_only_go_to_saved_host(monkeypatch):
    from backend import credentials
    from backend.routes import torrents
    monkeypatch.setattr(torrents.database, "get_meta",
                        lambda k, **_: {"qbt_host": "saved", "qbt_port": "8080"}.get(k))
    monkeypatch.setattr(credentials, "get_credentials", lambda s: ("u", "secret"))
    assert torrents._qbt_target({}) == ("saved", 8080, "", "", "secret")
    for body in ({"host": "evil"}, {"port": 9999}):
        with pytest.raises(ValueError):
            torrents._qbt_target(body)
    assert torrents._qbt_target({"host": "o", "username": "a", "password": "b"}) == (
        "o", 8080, "a", "b", "")


# ── DB editor ────────────────────────────────────────────────────────────────

@pytest.fixture
def dbedit(tmp_path, monkeypatch):
    from backend.db_queue import DatabaseWriteQueue
    from backend.routes import dbedit as mod
    path = tmp_path / "t.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE t(a TEXT); INSERT INTO t VALUES('x'),('y');"
        "CREATE VIRTUAL TABLE f USING fts5(a);"
        "CREATE TRIGGER tr AFTER UPDATE ON t BEGIN INSERT INTO f(a) VALUES(new.a); END;")
    conn.close()
    q = DatabaseWriteQueue(str(path))
    monkeypatch.setattr(mod.database, "DB_PATH", path)
    monkeypatch.setattr(mod.database, "get_write_queue", lambda: q)
    app = Flask(__name__)
    app.register_blueprint(mod.bp)
    c = app.test_client()
    yield lambda sql: c.post("/api/dbedit/query", json={"sql": sql}), c


@pytest.mark.parametrize("sql", [
    "DROP TABLE t", "/* x */ DROP TABLE t", "; -- hi\nDROP TABLE t", "ALTER TABLE t ADD b",
    "ATTACH 'x.db' AS x", "VACUUM", "CREATE TRIGGER z AFTER INSERT ON t BEGIN SELECT 1; END",
    "WITH d AS (SELECT 1) DELETE FROM t", "PRAGMA user_version=9", "COMMIT",
])
def test_query_box_refuses(dbedit, sql):
    run, _ = dbedit
    assert run(sql).status_code == 400
    assert run("SELECT COUNT(*) FROM t").get_json()["rows"] == [[2]]


def test_query_box_reads_and_writes(dbedit):
    run, _ = dbedit
    assert run("/* c */ SELECT a FROM t").get_json()["row_count"] == 2
    assert run("UPDATE t SET a='z' WHERE a='x'").get_json()["rows_affected"] == 1
    assert run("UPDATE t SET a='q' WHERE a='y' RETURNING a").get_json()["rows"] == [["q"]]
    assert run("SELECT COUNT(*) FROM f").get_json()["rows"] == [[2]]


def test_table_and_sort_names_are_checked(dbedit):
    _, c = dbedit
    assert c.get("/api/dbedit/table/t/rows").get_json()["total"] == 2
    assert c.get("/api/dbedit/table/nope/rows").status_code == 404
    assert c.get("/api/dbedit/table/t] WHERE 1=0 --/export").status_code == 404
    assert c.get("/api/dbedit/table/t/rows?sort_col=a] --").status_code == 400
    assert c.get("/api/dbedit/table/t/rows?sort_col=a").status_code == 200
