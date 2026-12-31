"""Tests for backend.taper_attribution: Layer 0 seeding, Layer 1 propagation,
conflict detection, taper_confirmations (confirm/reject), idempotency, and
the Phase 2 curator confirm/reject HTTP API.
"""
import json
import os
import shutil
import sqlite3
import tempfile

import backend.db as db
import backend.paths as _paths
import backend.taper_attribution as taper_attribution


def _make_db():
    tmp_dir = tempfile.mkdtemp(prefix="lb_taper_attr_test_")
    db_path = os.path.join(tmp_dir, "test.db")
    _paths.DATA_DIR = type(_paths.DATA_DIR)(tmp_dir)
    db.init_db(db_path)
    return db_path, tmp_dir


def _seed_entry(conn, lb, description, taper_name=None, taper_normalised=None,
                 same_as=None, derived_from=None):
    """Insert matching entries + entry_lineage rows, bypassing real text parsing
    so tests can exercise Layer 0/1 logic against controlled inputs."""
    conn.execute(
        "INSERT OR REPLACE INTO entries(lb_number, description) VALUES (?, ?)",
        (lb, description),
    )
    conn.execute(
        """INSERT OR REPLACE INTO entry_lineage
           (lb_number, taper_name, source_chain, taper_normalised, mentions_lb,
            same_as_lb, derived_from_lb, better_than_lb, parse_confidence, source_text_hash)
           VALUES (?, ?, NULL, ?, '[]', ?, ?, '[]', 'medium', 'test')""",
        (lb, taper_name, taper_normalised,
         json.dumps(same_as or []), json.dumps(derived_from or [])),
    )
    conn.commit()


def _seed_family(conn, fam_id, concert_date, members, review_flag=0, conf=0.9):
    conn.executemany(
        "INSERT OR REPLACE INTO recording_families(lb_number, fam_id, concert_date)"
        " VALUES (?, ?, ?)",
        [(lb, fam_id, concert_date) for lb in members],
    )
    conn.execute(
        """INSERT OR REPLACE INTO tapematch_family_meta
           (fam_id, concert_date, member_count, review_flag, conf) VALUES (?, ?, ?, ?, ?)""",
        (fam_id, concert_date, len(members), review_flag, conf),
    )
    conn.commit()


def _get_attr(conn, lb):
    row = conn.execute("SELECT * FROM taper_attributions WHERE lb_number = ?", (lb,)).fetchone()
    return dict(row) if row else None


# ── Layer 0 ────────────────────────────────────────────────────────────────────

def test_layer0_explicit_label_confirmed():
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 100, "Taper: Spot\nSource: Schoeps > DAT > FLAC",
                taper_name="spot", taper_normalised="spot")

    stats = taper_attribution.recompute(db_path=db_path)

    row = _get_attr(conn, 100)
    assert row is not None
    assert row["confidence"] == "confirmed"
    assert row["taper_normalised"] == "spot"
    evidence = json.loads(row["evidence_json"])
    assert any(e["kind"] == "explicit" for e in evidence)
    assert stats["confirmed"] == 1


def test_layer0_series_code_confirmed():
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 101, "LTB, DAT > FLAC, no further info.",
                taper_name="ltb", taper_normalised="ltb")

    taper_attribution.recompute(db_path=db_path)

    row = _get_attr(conn, 101)
    assert row["confidence"] == "confirmed"
    evidence = json.loads(row["evidence_json"])
    assert any(e["kind"] == "series_code" for e in evidence)


def test_layer0_hedged_series_code_is_propagated_not_confirmed():
    """Silver review C: "net taper D ?" keeps the credit but is not a confirmed one."""
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    db.reload_taper_aliases(db_path)
    for lb, text in ((102, 'version "d", net taper D ?, cut between songs'),
                     (103, "legendary taper F (?), Sennheiser > DAT"),
                     (104, "net taper D, Schoeps > DAT")):
        code = "ltf" if lb == 103 else "net taper d"
        _seed_entry(conn, lb, text, taper_name=code, taper_normalised=code)

    taper_attribution.recompute(db_path=db_path)

    for lb in (102, 103):
        row = _get_attr(conn, lb)
        assert row["confidence"] == "propagated"
        assert [e["kind"] for e in json.loads(row["evidence_json"])] == ["series_code_hedged"]
    assert _get_attr(conn, 104)["confidence"] == "confirmed"


def test_hedged_series_code_is_no_propagation_anchor():
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    db.reload_taper_aliases(db_path)
    _seed_entry(conn, 105, "net taper A ?, ?? -> cdr", taper_name="net taper a",
                taper_normalised="net taper a")
    _seed_entry(conn, 106, "Exact same recording as LB-105.", same_as=[105])

    taper_attribution.recompute(db_path=db_path)

    assert _get_attr(conn, 106) is None


def test_credit_through_a_private_entry_is_marked_via_private():
    """Silver review D: 1989-10-20 LB-01777 got "lte" only through private LB-6539."""
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 310, "LTE, DAT > FLAC", taper_name="lte", taper_normalised="lte")
    conn.execute("UPDATE entries SET status = 'private' WHERE lb_number = 310")
    _seed_entry(conn, 311, "Same recording as LB-310.", same_as=[310])
    _seed_entry(conn, 312, "Same recording as LB-311.", same_as=[311])
    # A second component where a public route exists alongside the private one.
    _seed_entry(conn, 320, "LTB, DAT > FLAC", taper_name="ltb", taper_normalised="ltb")
    _seed_entry(conn, 321, "LTB, private copy", taper_name="ltb", taper_normalised="ltb")
    conn.execute("UPDATE entries SET status = 'private' WHERE lb_number = 321")
    _seed_entry(conn, 322, "Same recording as LB-321 and LB-320.", same_as=[321, 320])
    conn.commit()

    taper_attribution.recompute(db_path=db_path)

    def via_private(lb):
        return any(e.get("via_private") for e in json.loads(_get_attr(conn, lb)["evidence_json"]))

    assert _get_attr(conn, 311)["taper_normalised"] == "lte" and via_private(311)
    assert via_private(312)                      # relayed onward from a private-sourced credit
    assert _get_attr(conn, 322)["taper_normalised"] == "ltb" and not via_private(322)


def test_layer0_bare_mention_not_seeded():
    """A handle with no taper-context phrase is not taper evidence (BUG-344)."""
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 102, "Great show, thanks to spot for the tape.",
                taper_name="spot", taper_normalised="spot")

    taper_attribution.recompute(db_path=db_path)

    assert _get_attr(conn, 102) is None


def test_layer0_gear_name_not_seeded():
    """LB-08493: 'mm' in the gear name 'MM-EBM-1' must not credit the taper MM."""
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 105, "Source: SP-CMC-8 > MM-EBM-1(Power Supply) > MicroTrack 24/96",
                taper_name="mr mm", taper_normalised="mr mm")

    taper_attribution.recompute(db_path=db_path)

    assert _get_attr(conn, 105) is None


def test_layer0_context_mention_propagated():
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 106, "Audience tape. A master by spot on a Sony D5.",
                taper_name="spot", taper_normalised="spot")

    taper_attribution.recompute(db_path=db_path)

    row = _get_attr(conn, 106)
    assert row["confidence"] == "propagated"
    evidence = json.loads(row["evidence_json"])
    assert any(e["kind"] == "mention" for e in evidence)


def test_unknown_taper_not_seeded():
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 103, "Taper: J. Random Fan\nSource: unknown",
                taper_name="j random fan", taper_normalised="j random fan")

    taper_attribution.recompute(db_path=db_path)

    assert _get_attr(conn, 103) is None


def test_dolphinsmile_excluded_from_universe():
    assert "dolphinsmile" not in taper_attribution._TAPER_UNIVERSE

    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 104, "Taper: dolphinsmile\nSource: X",
                taper_name="dolphinsmile", taper_normalised="dolphinsmile")

    taper_attribution.recompute(db_path=db_path)

    assert _get_attr(conn, 104) is None


# ── Layer 1 propagation ────────────────────────────────────────────────────────

def test_layer1_family_propagation():
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 200, "Taper: Spot\nSource: Schoeps > DAT",
                taper_name="spot", taper_normalised="spot")
    _seed_entry(conn, 201, "Audience recording, no taper info given.")
    _seed_entry(conn, 202, "Another copy, no taper listed.")
    _seed_family(conn, "F1", "1975-01-01", [200, 201, 202])

    taper_attribution.recompute(db_path=db_path)

    for lb in (201, 202):
        row = _get_attr(conn, lb)
        assert row is not None, f"LB-{lb} should have been propagated"
        assert row["confidence"] == "propagated"
        assert row["taper_normalised"] == "spot"
        assert row["conflict"] == 0
        evidence = json.loads(row["evidence_json"])
        assert any(e["kind"] == "family" and e.get("fam_id") == "F1" for e in evidence)

    # confirmed row itself is untouched
    row200 = _get_attr(conn, 200)
    assert row200["confidence"] == "confirmed"


def test_layer1_no_propagation_through_low_conf_family():
    """A family merged below 0.5 confidence carries no taper (BUG-344, R-T2)."""
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 210, "Taper: Spot\nSource: Schoeps > DAT",
                taper_name="spot", taper_normalised="spot")
    _seed_entry(conn, 211, "Audience recording, no taper info given.")
    _seed_family(conn, "F-low", "1975-02-01", [210, 211], conf=0.3)

    taper_attribution.recompute(db_path=db_path)

    assert _get_attr(conn, 211) is None


def test_layer1_no_propagation_through_review_flagged_family():
    """A review-flagged family carries no taper, whatever its confidence."""
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 212, "Taper: Spot\nSource: Schoeps > DAT",
                taper_name="spot", taper_normalised="spot")
    _seed_entry(conn, 213, "Audience recording, no taper info given.")
    _seed_family(conn, "F-flag", "1975-02-02", [212, 213], review_flag=1, conf=0.9)

    taper_attribution.recompute(db_path=db_path)

    assert _get_attr(conn, 213) is None


def test_layer1_same_as_and_derived_from():
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 300, "Taper: Hide\nSource: Neumann > DAT",
                taper_name="hide", taper_normalised="hide")
    _seed_entry(conn, 301, "Exact same recording as LB-300.", same_as=[300])
    _seed_entry(conn, 302, "Transferred from LB-300 master.", derived_from=[300])

    taper_attribution.recompute(db_path=db_path)

    row301 = _get_attr(conn, 301)
    assert row301["taper_normalised"] == "hide"
    assert row301["confidence"] == "propagated"
    assert any(e["kind"] == "same_as" for e in json.loads(row301["evidence_json"]))

    row302 = _get_attr(conn, 302)
    assert row302["taper_normalised"] == "hide"
    assert any(e["kind"] == "derived_from" for e in json.loads(row302["evidence_json"]))


def test_layer1_multi_hop_propagation():
    """Propagated nodes push too (spec §4.2): confirmed -> A -> B via two hops."""
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 400, "Taper: Spot\nSource: X", taper_name="spot", taper_normalised="spot")
    _seed_entry(conn, 401, "No taper info.", same_as=[400])
    _seed_entry(conn, 402, "No taper info either.", same_as=[401])

    taper_attribution.recompute(db_path=db_path)

    row402 = _get_attr(conn, 402)
    assert row402 is not None
    assert row402["taper_normalised"] == "spot"
    assert row402["confidence"] == "propagated"


# ── Conflicts ──────────────────────────────────────────────────────────────────

def test_conflict_two_confirmed_tapers_in_family():
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 500, "Taper: Spot\nSource: X", taper_name="spot", taper_normalised="spot")
    _seed_entry(conn, 501, "Taper: Hide\nSource: Y", taper_name="hide", taper_normalised="hide")
    _seed_entry(conn, 502, "No taper info.")
    _seed_family(conn, "F2", "1976-01-01", [500, 501, 502])

    stats = taper_attribution.recompute(db_path=db_path)

    row500 = _get_attr(conn, 500)
    row501 = _get_attr(conn, 501)
    assert row500["confidence"] == "confirmed" and row500["conflict"] == 0
    assert row501["confidence"] == "confirmed" and row501["conflict"] == 0

    row502 = _get_attr(conn, 502)
    assert row502 is not None
    assert row502["conflict"] == 1
    evidence = json.loads(row502["evidence_json"])
    candidates = {e["detail"] for e in evidence if e["kind"] == "conflict"}
    assert any("spot" in d for d in candidates)
    assert any("hide" in d for d in candidates)
    assert stats["conflict"] == 1


def test_weak_edge_does_not_override_strong_resolution():
    """A review-flagged (weak) family with a candidate taper must not touch a
    node the strong pass already resolved (spec: weak loses to strong, no conflict)."""
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 600, "Taper: Spot\nSource: X", taper_name="spot", taper_normalised="spot")
    _seed_entry(conn, 601, "No taper info.", same_as=[600])  # strong: resolves to spot
    _seed_entry(conn, 602, "Taper: Hide\nSource: Y", taper_name="hide", taper_normalised="hide")
    # Weak (review-flagged) family linking the already-strong-resolved 601 to 602 (hide).
    _seed_family(conn, "F3-weak", "1977-01-01", [601, 602], review_flag=1)

    taper_attribution.recompute(db_path=db_path)

    row601 = _get_attr(conn, 601)
    assert row601["taper_normalised"] == "spot"
    assert row601["conflict"] == 0


# ── taper_confirmations (MASTER, F2) ───────────────────────────────────────────

def test_confirmation_is_sticky_confirmed():
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 700, "Plain audience recording, no taper info at all.")
    conn.execute(
        "INSERT INTO taper_confirmations(lb_number, taper_normalised, action) VALUES (?, ?, ?)",
        (700, "spot", "confirm"),
    )
    conn.commit()

    taper_attribution.recompute(db_path=db_path)

    row = _get_attr(conn, 700)
    assert row["confidence"] == "confirmed"
    assert row["taper_normalised"] == "spot"
    assert row["confirmed_at"] is not None
    assert any(e["kind"] == "confirmation" for e in json.loads(row["evidence_json"]))


def test_rejection_suppresses_output():
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 701, "Taper: Spot\nSource: X", taper_name="spot", taper_normalised="spot")
    conn.execute(
        "INSERT INTO taper_confirmations(lb_number, taper_normalised, action) VALUES (?, ?, ?)",
        (701, "spot", "reject"),
    )
    conn.commit()

    taper_attribution.recompute(db_path=db_path)

    assert _get_attr(conn, 701) is None


def test_rejection_does_not_suppress_different_taper():
    """A reject on (lb, taper=X) must not block a legitimately different taper Y
    for the same lb — only the specific rejected pair is suppressed."""
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 702, "Taper: Hide\nSource: Y", taper_name="hide", taper_normalised="hide")
    conn.execute(
        "INSERT INTO taper_confirmations(lb_number, taper_normalised, action) VALUES (?, ?, ?)",
        (702, "spot", "reject"),  # rejects a taper this entry doesn't even have
    )
    conn.commit()

    taper_attribution.recompute(db_path=db_path)

    row = _get_attr(conn, 702)
    assert row is not None
    assert row["taper_normalised"] == "hide"


# ── Idempotency (spec §7) ───────────────────────────────────────────────────────

def test_idempotent_rerun():
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 800, "Taper: Spot\nSource: X", taper_name="spot", taper_normalised="spot")
    _seed_entry(conn, 801, "No taper info.", same_as=[800])
    _seed_entry(conn, 802, "Taper: Hide\nSource: Y", taper_name="hide", taper_normalised="hide")
    _seed_entry(conn, 803, "No taper info.")
    _seed_family(conn, "F4", "1978-01-01", [802, 803])
    conn.execute(
        "INSERT INTO taper_confirmations(lb_number, taper_normalised, action) VALUES (?, ?, ?)",
        (900, "mjs", "confirm"),
    )
    _seed_entry(conn, 900, "No taper info.")

    stats1 = taper_attribution.recompute(db_path=db_path)
    rows1 = {
        r["lb_number"]: (r["taper_normalised"], r["confidence"], r["conflict"])
        for r in conn.execute("SELECT * FROM taper_attributions")
    }

    stats2 = taper_attribution.recompute(db_path=db_path)
    rows2 = {
        r["lb_number"]: (r["taper_normalised"], r["confidence"], r["conflict"])
        for r in conn.execute("SELECT * FROM taper_attributions")
    }

    assert rows1 == rows2
    for key in ("total", "confirmed", "propagated", "inferred", "conflict"):
        assert stats1[key] == stats2[key], f"Mismatch on {key}: {stats1[key]} vs {stats2[key]}"


def test_dry_run_does_not_write():
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 1000, "Taper: Spot\nSource: X", taper_name="spot", taper_normalised="spot")

    stats = taper_attribution.recompute(db_path=db_path, dry_run=True)

    assert stats["confirmed"] == 1
    assert _get_attr(conn, 1000) is None


def test_write_targets_db_path_not_queue_binding():
    """When the singleton queue is bound to another DB, the wholesale
    DELETE+reinsert of taper_attributions must still land in the recompute's
    db_path (BUG-246: first-init-wins queue caused reads and writes to split
    across databases, wiping the live table)."""
    import backend.db_queue as db_queue

    db_path_a, _ = _make_db()  # binds the queue (if this test runs first)
    db.init_db(db_path_a)
    queue_db = db_queue.get_write_queue().db_path

    db_path_b, _ = _make_db()
    assert str(queue_db) != str(db_path_b)  # queue still bound to its first DB
    conn_b = db.get_connection(db_path_b)
    _seed_entry(conn_b, 1300, "Taper: Spot\nSource: X",
                taper_name="spot", taper_normalised="spot")

    taper_attribution.recompute(db_path=db_path_b)

    in_b = conn_b.execute("SELECT COUNT(*) FROM taper_attributions").fetchone()[0]
    assert in_b == 1  # landed in the DB that was read from
    conn_q = db.get_connection(queue_db)
    in_q = conn_q.execute(
        "SELECT COUNT(*) FROM taper_attributions WHERE lb_number = 1300").fetchone()[0]
    assert in_q == 0  # and NOT in the queue's DB


# ── Phase 2 curator confirm/reject HTTP API ────────────────────────────────────

class _AppClient:
    """Context manager wiring backend.app's create_app() to a temp DB path,
    mirroring tests/test_library_picks_api.py's pattern.
    """

    def __init__(self, db_path):
        self.db_path = db_path

    def __enter__(self):
        self._orig_db_path = _paths.DB_PATH
        self._orig_module_db_path = getattr(db, "DB_PATH", None)
        _paths.DB_PATH = self.db_path
        db.DB_PATH = self.db_path
        from backend.app import create_app
        app = create_app()
        return app.test_client()

    def __exit__(self, *exc):
        _paths.DB_PATH = self._orig_db_path
        if self._orig_module_db_path is not None:
            db.DB_PATH = self._orig_module_db_path


def _get_confirmation(conn, lb):
    row = conn.execute(
        "SELECT * FROM taper_confirmations WHERE lb_number = ?", (lb,)
    ).fetchone()
    return dict(row) if row else None


def test_confirm_route_sets_confirmed_and_records_confirmation():
    db_path, tmp_dir = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 1100, "Audience recording, no taper info given.")
    db.set_curator(True, db_path)

    with _AppClient(db_path) as client:
        resp = client.post("/api/tapers/attributions/1100/confirm", json={"taper": "spot"})
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["lb_number"] == 1100
        assert body["attribution"]["taper_normalised"] == "spot"
        assert body["attribution"]["confidence"] == "confirmed"
        assert body["attribution"]["confirmed_at"] is not None
        assert any(e["kind"] == "confirmation" for e in body["attribution"]["evidence"])

    conf = _get_confirmation(conn, 1100)
    assert conf["action"] == "confirm"
    assert conf["taper_normalised"] == "spot"
    row = _get_attr(conn, 1100)
    assert row["confidence"] == "confirmed"

    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_confirm_route_sources_taper_from_existing_attribution():
    db_path, tmp_dir = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 1101, "Great show, master by spot on a Sony D5.",
                taper_name="spot", taper_normalised="spot")
    taper_attribution.recompute(db_path=db_path)  # seeds a 'propagated' row
    assert _get_attr(conn, 1101)["confidence"] == "propagated"
    db.set_curator(True, db_path)

    with _AppClient(db_path) as client:
        resp = client.post("/api/tapers/attributions/1101/confirm", json={})
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["attribution"]["taper_normalised"] == "spot"
        assert body["attribution"]["confidence"] == "confirmed"

    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_confirm_route_400_when_no_attribution_and_no_taper():
    db_path, tmp_dir = _make_db()
    _seed_entry(db.get_connection(db_path), 1102, "No taper info at all.")
    db.set_curator(True, db_path)

    with _AppClient(db_path) as client:
        resp = client.post("/api/tapers/attributions/1102/confirm", json={})
        assert resp.status_code == 400

    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_reject_route_deletes_matching_attribution_and_records_confirmation():
    db_path, tmp_dir = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 1103, "Taper: Spot\nSource: X", taper_name="spot", taper_normalised="spot")
    taper_attribution.recompute(db_path=db_path)
    assert _get_attr(conn, 1103) is not None
    db.set_curator(True, db_path)

    with _AppClient(db_path) as client:
        resp = client.post("/api/tapers/attributions/1103/reject", json={})
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["lb_number"] == 1103
        assert body["attribution"] is None

    conf = _get_confirmation(conn, 1103)
    assert conf["action"] == "reject"
    assert conf["taper_normalised"] == "spot"
    assert _get_attr(conn, 1103) is None

    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_reconfirm_after_reject_overwrites_prior_decision():
    db_path, tmp_dir = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 1104, "Taper: Spot\nSource: X", taper_name="spot", taper_normalised="spot")
    taper_attribution.recompute(db_path=db_path)
    db.set_curator(True, db_path)

    with _AppClient(db_path) as client:
        resp = client.post("/api/tapers/attributions/1104/reject", json={})
        assert resp.status_code == 200
        assert resp.get_json()["attribution"] is None
        assert _get_confirmation(conn, 1104)["action"] == "reject"

        # Attribution row is gone, so the taper must be supplied explicitly.
        resp = client.post("/api/tapers/attributions/1104/confirm", json={"taper": "spot"})
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["attribution"]["confidence"] == "confirmed"
        assert body["attribution"]["taper_normalised"] == "spot"

    conf = _get_confirmation(conn, 1104)
    assert conf["action"] == "confirm"
    row = _get_attr(conn, 1104)
    assert row["confidence"] == "confirmed"

    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_confirm_and_reject_routes_403_when_not_curator():
    db_path, tmp_dir = _make_db()
    _seed_entry(db.get_connection(db_path), 1105, "Taper: Spot\nSource: X",
                taper_name="spot", taper_normalised="spot")
    taper_attribution.recompute(db_path=db_path)
    db.set_curator(False, db_path)

    with _AppClient(db_path) as client:
        resp = client.post("/api/tapers/attributions/1105/confirm", json={})
        assert resp.status_code == 403

        resp = client.post("/api/tapers/attributions/1105/reject", json={})
        assert resp.status_code == 403

    shutil.rmtree(tmp_dir, ignore_errors=True)


# ── Phase 2 read API: GET single + filtered list (no curator gate) ────────────

def test_get_route_returns_null_when_no_attribution():
    db_path, tmp_dir = _make_db()
    _seed_entry(db.get_connection(db_path), 1200, "No taper info at all.")
    db.set_curator(False, db_path)  # explicitly non-curator: read route must not gate

    with _AppClient(db_path) as client:
        resp = client.get("/api/tapers/attributions/1200")
        assert resp.status_code == 200
        body = resp.get_json()
        assert body == {"lb_number": 1200, "attribution": None}

    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_get_route_returns_attribution_with_evidence():
    db_path, tmp_dir = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 1201, "Taper: Spot\nSource: X", taper_name="spot", taper_normalised="spot")
    taper_attribution.recompute(db_path=db_path)
    db.set_curator(False, db_path)

    with _AppClient(db_path) as client:
        resp = client.get("/api/tapers/attributions/1201")
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["lb_number"] == 1201
        assert body["attribution"]["taper_normalised"] == "spot"
        assert body["attribution"]["confidence"] == "confirmed"
        assert any(e["kind"] == "explicit" for e in body["attribution"]["evidence"])

    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_list_route_filters_by_confidence_taper_and_conflict():
    db_path, tmp_dir = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 1300, "Taper: Spot\nSource: X", taper_name="spot", taper_normalised="spot")
    _seed_entry(conn, 1301, "Taper: Hide\nSource: Y", taper_name="hide", taper_normalised="hide")
    _seed_entry(conn, 1302, "No taper info.")
    _seed_family(conn, "F5", "1979-01-01", [1300, 1301, 1302])
    db.set_curator(False, db_path)

    taper_attribution.recompute(db_path=db_path)

    with _AppClient(db_path) as client:
        resp = client.get("/api/tapers/attributions")
        assert resp.status_code == 200
        all_rows = resp.get_json()["attributions"]
        lb_set = {r["lb_number"] for r in all_rows}
        assert {1300, 1301, 1302}.issubset(lb_set)
        assert all("evidence" in r and isinstance(r["evidence"], list) for r in all_rows)

        resp = client.get("/api/tapers/attributions?confidence=confirmed")
        confirmed_lbs = {r["lb_number"] for r in resp.get_json()["attributions"]}
        assert {1300, 1301}.issubset(confirmed_lbs)
        assert 1302 not in confirmed_lbs

        resp = client.get("/api/tapers/attributions?taper=spot")
        spot_rows = resp.get_json()["attributions"]
        assert all(r["taper_normalised"] == "spot" for r in spot_rows)
        assert 1300 in {r["lb_number"] for r in spot_rows}

        resp = client.get("/api/tapers/attributions?conflict=1")
        conflict_rows = resp.get_json()["attributions"]
        assert all(r["conflict"] == 1 for r in conflict_rows)
        assert 1302 in {r["lb_number"] for r in conflict_rows}

    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_list_and_get_routes_no_curator_gate():
    """Read routes must return 200 (never 403) regardless of curator flag."""
    db_path, tmp_dir = _make_db()
    _seed_entry(db.get_connection(db_path), 1400, "No taper info at all.")
    db.set_curator(False, db_path)

    with _AppClient(db_path) as client:
        assert client.get("/api/tapers/attributions").status_code == 200
        assert client.get("/api/tapers/attributions/1400").status_code == 200

    shutil.rmtree(tmp_dir, ignore_errors=True)


# ── TODO-312: decision log, revert, and the curation-console queries ───────────

def _decisions(conn, lb=None):
    where, params = ("", ())
    if lb is not None:
        where, params = " WHERE lb_number = ?", (lb,)
    return [dict(r) for r in conn.execute(
        f"SELECT * FROM taper_decision_log{where} ORDER BY id", params)]


def _seed_console_corpus(conn):
    """Three entries with dates/locations, one attributed per confidence tier."""
    for lb, date_str, location in (
        (2001, "6/18/00", "George, WA"),
        (2002, "5/1/66", "Manchester, England"),
        (2003, "", "Unknown"),
    ):
        conn.execute(
            "INSERT OR REPLACE INTO entries(lb_number, date_str, location, description)"
            " VALUES (?, ?, ?, '')", (lb, date_str, location))
    conn.executemany(
        """INSERT OR REPLACE INTO taper_attributions
           (lb_number, taper_normalised, confidence, evidence_json, conflict)
           VALUES (?, ?, ?, '[]', ?)""",
        [(2001, "spot", "confirmed", 0), (2002, "spot", "propagated", 1)],
    )
    conn.commit()


def test_decision_log_records_prev_state_for_each_action():
    db_path, tmp_dir = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 1500, "Audience recording.")

    taper_attribution.confirm(1500, taper="spot", db_path=db_path)
    taper_attribution.confirm(1500, taper="bach", db_path=db_path, source="bulk")
    taper_attribution.reject(1500, db_path=db_path, note="wrong handle")
    taper_attribution.mark_unresolved(1500, db_path=db_path)

    rows = _decisions(conn, 1500)
    assert [r["action"] for r in rows] == ["confirm", "confirm", "reject", "unresolved"]
    # First decision has no prior state; each later one records the one before it.
    assert rows[0]["prev_action"] is None and rows[0]["prev_taper"] is None
    assert rows[1]["prev_action"] == "confirm" and rows[1]["prev_taper"] == "spot"
    assert rows[2]["prev_action"] == "confirm" and rows[2]["prev_taper"] == "bach"
    assert rows[3]["prev_action"] == "reject"
    assert rows[0]["source"] == "ui" and rows[1]["source"] == "bulk"
    assert rows[2]["note"] == "wrong handle"

    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_revert_restores_previous_decision():
    db_path, tmp_dir = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 1501, "Audience recording.")

    taper_attribution.confirm(1501, taper="spot", db_path=db_path)
    taper_attribution.confirm(1501, taper="bach", db_path=db_path)
    second = _decisions(conn, 1501)[1]

    result = taper_attribution.revert_decision(second["id"], db_path=db_path)
    assert result["restored"] == "confirm"
    assert result["needs_recompute"] is False
    assert _get_confirmation(conn, 1501)["taper_normalised"] == "spot"
    assert _get_attr(conn, 1501)["taper_normalised"] == "spot"
    # The revert is itself logged, so the trail stays append-only.
    assert _decisions(conn, 1501)[-1]["source"] == "revert"

    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_revert_of_first_decision_clears_confirmation():
    db_path, tmp_dir = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 1502, "Audience recording.")

    taper_attribution.confirm(1502, taper="spot", db_path=db_path)
    first = _decisions(conn, 1502)[0]

    result = taper_attribution.revert_decision(first["id"], db_path=db_path)
    assert result["restored"] is None
    assert result["needs_recompute"] is True
    assert _get_confirmation(conn, 1502) is None
    # The derived row goes too — the undone confirm had stamped it
    # confidence='confirmed', which would otherwise outlive its confirmation.
    assert _get_attr(conn, 1502) is None
    assert _decisions(conn, 1502)[-1]["action"] == "revert"

    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_revert_unknown_log_id_raises():
    db_path, tmp_dir = _make_db()
    try:
        taper_attribution.revert_decision(999999, db_path=db_path)
        raise AssertionError("expected ValueError")
    except ValueError as exc:
        assert "999999" in str(exc)
    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_list_review_rows_filters_and_pages():
    db_path, tmp_dir = _make_db()
    conn = db.get_connection(db_path)
    _seed_console_corpus(conn)

    everything = taper_attribution.list_review_rows(db_path=db_path)
    assert everything["total"] == 3
    assert taper_attribution.list_review_rows(attributed=True, db_path=db_path)["total"] == 2
    # The unattributed slice is the entry with no taper_attributions row at all.
    unattributed = taper_attribution.list_review_rows(attributed=False, db_path=db_path)
    assert [r["lb_number"] for r in unattributed["rows"]] == [2003]

    assert taper_attribution.list_review_rows(
        confidence="propagated", db_path=db_path)["total"] == 1
    assert taper_attribution.list_review_rows(conflict=True, db_path=db_path)["total"] == 1
    assert taper_attribution.list_review_rows(taper="spot", db_path=db_path)["total"] == 2
    assert taper_attribution.list_review_rows(q="2002", db_path=db_path)["total"] == 1
    assert taper_attribution.list_review_rows(q="Manchester", db_path=db_path)["total"] == 1

    # Entry context is joined in, so the console needs no per-row /api/entry call.
    row = taper_attribution.list_review_rows(q="2001", db_path=db_path)["rows"][0]
    assert row["location"] == "George, WA" and row["date_str"] == "6/18/00"

    page = taper_attribution.list_review_rows(limit=1, offset=1, db_path=db_path)
    assert page["total"] == 3 and [r["lb_number"] for r in page["rows"]] == [2002]

    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_list_review_rows_state_filter_and_counts():
    db_path, tmp_dir = _make_db()
    conn = db.get_connection(db_path)
    _seed_console_corpus(conn)
    taper_attribution.confirm(2001, db_path=db_path)

    assert taper_attribution.list_review_rows(
        state="confirm", db_path=db_path)["total"] == 1
    assert taper_attribution.list_review_rows(
        state="undecided", db_path=db_path)["total"] == 2

    # Facet counts leave their own dimension open: the state chips are computed
    # without the active state filter, so they show what switching would yield.
    counts = taper_attribution.list_review_rows(state="confirm", db_path=db_path)["counts"]
    assert counts["state"] == {"undecided": 2, "confirm": 1, "reject": 0, "unresolved": 0}
    assert counts["total"] == 1

    try:
        taper_attribution.list_review_rows(state="bogus", db_path=db_path)
        raise AssertionError("expected ValueError")
    except ValueError as exc:
        assert "state must be" in str(exc)

    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_list_review_rows_sorts_m_d_yy_dates_chronologically():
    db_path, tmp_dir = _make_db()
    conn = db.get_connection(db_path)
    _seed_console_corpus(conn)

    rows = taper_attribution.list_review_rows(
        attributed=True, sort="date", db_path=db_path)["rows"]
    # 5/1/66 precedes 6/18/00 chronologically but follows it as text — the
    # sortable-date rewrite is what makes this pass.
    assert [r["lb_number"] for r in rows] == [2002, 2001]
    assert [r["sort_date"] for r in rows] == ["1966-05-01", "2000-06-18"]

    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_taper_rollup_counts_and_date_span():
    db_path, tmp_dir = _make_db()
    conn = db.get_connection(db_path)
    _seed_console_corpus(conn)
    taper_attribution.confirm(2001, db_path=db_path)

    rollup = taper_attribution.taper_rollup(db_path=db_path)
    assert len(rollup) == 1
    spot = rollup[0]
    assert spot["taper"] == "spot"
    assert spot["total"] == 2 and spot["confirmed"] == 1 and spot["propagated"] == 1
    assert spot["conflicts"] == 1
    assert spot["decided"] == 1 and spot["undecided"] == 1
    assert spot["first_date"] == "1966-05-01" and spot["last_date"] == "2000-06-18"

    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_list_decisions_scopes_to_one_lb():
    db_path, tmp_dir = _make_db()
    conn = db.get_connection(db_path)
    _seed_console_corpus(conn)
    taper_attribution.confirm(2001, db_path=db_path)
    taper_attribution.confirm(2002, db_path=db_path)

    assert len(taper_attribution.list_decisions(db_path=db_path)) == 2
    scoped = taper_attribution.list_decisions(lb=2001, db_path=db_path)
    assert len(scoped) == 1 and scoped[0]["lb_number"] == 2001
    assert scoped[0]["date_str"] == "6/18/00"

    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_bulk_route_applies_and_reports_per_lb_failures():
    db_path, tmp_dir = _make_db()
    conn = db.get_connection(db_path)
    _seed_console_corpus(conn)
    db.set_curator(True, db_path)

    with _AppClient(db_path) as client:
        resp = client.post("/api/tapers/attributions/bulk",
                           json={"action": "confirm", "lbs": [2001, 2002, 2003]})
        assert resp.status_code == 200
        body = resp.get_json()
        # 2003 has no attribution to source a taper from, so it fails alone.
        assert body["ok_count"] == 2 and body["fail_count"] == 1
        failed = [r for r in body["results"] if not r["ok"]]
        assert failed[0]["lb"] == 2003 and "no existing attribution" in failed[0]["error"]

    assert _get_confirmation(conn, 2001)["action"] == "confirm"
    assert _get_confirmation(conn, 2003) is None
    assert all(r["source"] == "bulk" for r in _decisions(conn))

    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_bulk_route_validates_action_and_batch_size():
    db_path, tmp_dir = _make_db()
    db.set_curator(True, db_path)

    with _AppClient(db_path) as client:
        assert client.post("/api/tapers/attributions/bulk",
                           json={"action": "nope", "lbs": [1]}).status_code == 400
        assert client.post("/api/tapers/attributions/bulk",
                           json={"action": "confirm", "lbs": []}).status_code == 400
        over = list(range(taper_attribution.REVIEW_MAX_LIMIT + 1))
        resp = client.post("/api/tapers/attributions/bulk",
                           json={"action": "confirm", "lbs": over})
        assert resp.status_code == 400 and "per batch" in resp.get_json()["message"]

    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_console_write_routes_403_when_not_curator():
    db_path, tmp_dir = _make_db()
    conn = db.get_connection(db_path)
    _seed_console_corpus(conn)
    db.set_curator(False, db_path)

    with _AppClient(db_path) as client:
        assert client.post("/api/tapers/attributions/bulk",
                           json={"action": "confirm", "lbs": [2001]}).status_code == 403
        assert client.post("/api/tapers/decisions/1/revert").status_code == 403
        # Reads stay open, matching the other attribution read routes.
        assert client.get("/api/tapers/review").status_code == 200
        assert client.get("/api/tapers/review/tapers").status_code == 200
        assert client.get("/api/tapers/decisions").status_code == 200

    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_review_routes_return_filtered_payloads():
    db_path, tmp_dir = _make_db()
    conn = db.get_connection(db_path)
    _seed_console_corpus(conn)

    with _AppClient(db_path) as client:
        body = client.get("/api/tapers/review?state=undecided&attributed=1").get_json()
        assert body["total"] == 2 and body["limit"] == 100
        assert body["counts"]["conflict"] == 1

        assert client.get("/api/tapers/review?state=bogus").status_code == 400
        assert client.get("/api/tapers/review?sort=bogus").status_code == 400
        assert client.get("/api/tapers/review?kind=bogus").status_code == 400

        tapers = client.get("/api/tapers/review/tapers").get_json()["tapers"]
        assert [t["taper"] for t in tapers] == ["spot"]

    shutil.rmtree(tmp_dir, ignore_errors=True)


def test_revert_route_round_trips_a_decision():
    db_path, tmp_dir = _make_db()
    conn = db.get_connection(db_path)
    _seed_console_corpus(conn)
    db.set_curator(True, db_path)

    taper_attribution.confirm(2001, taper="spot", db_path=db_path)
    taper_attribution.confirm(2001, taper="bach", db_path=db_path)
    log_id = _decisions(conn, 2001)[1]["id"]

    with _AppClient(db_path) as client:
        resp = client.post(f"/api/tapers/decisions/{log_id}/revert")
        assert resp.status_code == 200
        assert resp.get_json()["restored"] == "confirm"
        assert client.post("/api/tapers/decisions/999999/revert").status_code == 400

    assert _get_confirmation(conn, 2001)["taper_normalised"] == "spot"

    shutil.rmtree(tmp_dir, ignore_errors=True)


# ── Golden review 3 (2006-04-30) ──────────────────────────────────────────────

def test_family_with_a_mix_member_does_not_propagate():
    """A mix matches every tape it was built from, so its family can hold two
    different tapes -- "jh mix of jh and m&a" must not spread m&a to the jh tape."""
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 300, "jh mix of jh and m&a  Alt Mix; Source 1 - Stealth Taper: Spot",
                taper_name="spot", taper_normalised="spot")
    _seed_entry(conn, 301, "jh; Source: SoundPro SP-CMC4c > Sony MZ-M100")
    _seed_family(conn, "F3", "2006-04-30", [300, 301])

    taper_attribution.recompute(db_path=db_path)

    assert _get_attr(conn, 300)["confidence"] == "confirmed"
    assert _get_attr(conn, 301) is None


def test_entry_opening_with_handle_recording_is_confirmed():
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 310, "Spot Recording, MBHO 603a---> Sound Devices 722, 8th row",
                taper_name="spot", taper_normalised="spot")
    _seed_entry(conn, 311, "Spot recording  10/14 - reported that taper spot confirmed this is"
                " NOT his recording", taper_name="spot", taper_normalised="spot")

    taper_attribution.recompute(db_path=db_path)

    assert _get_attr(conn, 310)["confidence"] == "confirmed"
    row = _get_attr(conn, 311)
    assert row is None or row["confidence"] != "confirmed"


def test_same_as_across_dates_does_not_propagate():
    """Golden review 3 (LB-05661 -> LB-02841): a same_as link between two dates
    is no evidence of a shared taper."""
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    _seed_entry(conn, 320, "Taper: Spot", taper_name="spot", taper_normalised="spot")
    _seed_entry(conn, 321, "identical to LB-320", same_as=[320])
    _seed_entry(conn, 322, "identical to LB-320", same_as=[320])
    conn.execute("UPDATE entries SET date_str = '8/18/04' WHERE lb_number IN (320, 321)")
    conn.execute("UPDATE entries SET date_str = '1/14/98' WHERE lb_number = 322")
    conn.commit()

    taper_attribution.recompute(db_path=db_path)

    assert _get_attr(conn, 321)["taper_normalised"] == "spot"
    assert _get_attr(conn, 322) is None


def test_drop_rejected_edges_removes_vetoed_pair_both_directions():
    """TODO-234 E: a curator-vetoed lineage edge never carries a taper."""
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE lineage_edge_rejects (lb_a INTEGER, lb_b INTEGER)")
    conn.execute("INSERT INTO lineage_edge_rejects VALUES (14518, 14519)")
    same_as = {14518: [10677, 14519], 14519: [14518], 10677: [14518]}
    out_same, out_derived = taper_attribution._drop_rejected_edges(conn, same_as, {})
    assert out_same == {14518: [10677], 10677: [14518]}
    assert out_derived == {}


def test_drop_rejected_edges_without_table_is_noop():
    conn = sqlite3.connect(":memory:")
    adj = {1: [2], 2: [1]}
    assert taper_attribution._drop_rejected_edges(conn, adj, {}) == (adj, {})


def test_explicit_credit_accepts_label_colon_and_source():
    """'Recorded by: soomlos' and 'Source: soomlos' credit the taper (522 soomlos misses)."""
    taper_attribution._rebuild_alias_index()
    ec = taper_attribution.explicit_credit
    assert ec("mk4v soomlos 24, Recorded by: soomlos, schoeps mk4v > mixpre-3", "soomlos")
    assert ec("skm140 soomlos, source: soomlos, neumann skm140 > pcm-m10", "soomlos")
    assert ec("Source - stevemtl audience recording", "stevemtl")


def test_source_credit_ignores_gear_model_numbers():
    """'Source: MM-HLSC-2 cardioids' names a microphone, not the taper MM."""
    taper_attribution._rebuild_alias_index()
    ec = taper_attribution.explicit_credit
    assert not ec('Source: MM-HLSC-2 "Sennheiser Driven" Cardioids', "mr mm")
    assert not ec("Source: Radio Shack 33-1065 stereo mic > Sony WM-D6", "radioshack")


def test_mm_is_mr_mm_and_never_mike_millard():
    """BUG-414: 'Taper: MM / Mr M' (1998-2018) is not Mike Millard, who died in 1994."""
    taper_attribution._rebuild_alias_index()
    for credit in ("MM", "Mr M", "Mr. M", "Mr.MM"):
        assert db._normalise_taper(credit) == "mr mm", credit
    assert db._normalise_taper("Mike Millard") == "mike millard"
    stated = taper_attribution.stated_taper
    assert stated("mm, Taper: MM / Mr M, Equipment: DPA 4061's > Sony PCM-M10")[0] == "mr mm"
    assert stated("DPA 4061's > Edirol R-05, Recorded by: Mr M / MM")[0] == "mr mm"


def test_lowgen_is_never_credited_as_a_taper():
    """BUG-416: lowgen seeds others' tapes; the word also just means low generation."""
    db_path, _ = _make_db()
    conn = db.get_connection(db_path)
    text = "Lowgen audio recording by NET Taper A, Lineage: Taper>CDR>EAC>FLAC"
    taper, _chain = db.extract_taper_and_source(text)
    _seed_entry(conn, 2272, text, taper_name=taper, taper_normalised=db._normalise_taper(taper))

    taper_attribution.recompute(db_path=db_path)

    row = _get_attr(conn, 2272)
    assert row is None or row["taper_normalised"] != "lowgen"


def test_explicit_credit_accepts_second_job_line_break_and_quotes():
    """The credit forms LB pages use that went unread (TODO-339)."""
    taper_attribution._rebuild_alias_index()
    for text, taper in (
        ("Recorded and compiled by:, Soomlos, Source:, FOB", "soomlos"),
        ("taped + mastered by: RCM, uploaded by: RCM", "rcm"),
        ("taped, edited & transferred by hhtfp, seeded by helm", "hhtfp"),
        ("Recorded by 'JF', Equipment: Sennheiser MKE 2002", "jf"),
        ('Source:, "Hide" recording, Equipment:, COS-11PTs', "hide"),
    ):
        assert taper_attribution.explicit_credit(text, taper), text


def test_explicit_credit_ignores_other_jobs_and_other_copies():
    """Mastering someone else's recording, or naming another copy, is no credit."""
    taper_attribution._rebuild_alias_index()
    for text, taper in (
        ("(CC Recording, ASM by Schubert), with additional SoundMastering", "schubert"),
        ('mis-described as "Source:, BW version (shure r184b)', "bw"),
        ("Recorded by JF, Mixed by audiowhore", "audiowhore"),
    ):
        assert not taper_attribution.explicit_credit(text, taper), text


def test_credits_over_lb_links_do_not_depend_on_families():
    """BUG-424: 1995-12-16 was split at one sync and joined again at the next."""
    db_path, _tmp = _make_db()
    try:
        conn = db.get_connection(db_path)
        conn.executemany("INSERT INTO entries(lb_number, date_str, source_type) VALUES(?,?,?)", [
            (1, "12/16/95", ""), (2, "12/16/95", ""), (3, "12/16/95", ""), (4, "12/16/95", ""),
            (5, "12/16/95", "Soundboard"), (6, "12/17/95", ""), (7, "12/16/95", "")])
        conn.executemany("INSERT INTO entry_lineage(lb_number, same_as_lb) VALUES(?,?)", [
            (2, "[1]"), (3, "[2]"), (5, "[1]"), (6, "[1]"), (7, "[1, 4]")])
        conn.executemany(
            "INSERT INTO taper_attributions(lb_number, taper_normalised, confidence, "
            "evidence_json, conflict) VALUES(?,?,?,?,0)", [
                (1, "ltf", "confirmed", "[]"), (4, "romeo", "confirmed", "[]"),
                (3, "romeo", "propagated", '[{"kind": "family"}]')])
        conn.commit()
        # 3 over two links and not from its family; 5 is a soundboard, 6 another date,
        # 7 is linked to two tapers
        assert taper_attribution.tapers_over_lb_links(conn) == {
            1: "ltf", 4: "romeo", 2: "ltf", 3: "ltf"}
    finally:
        db.close_connection(db_path)


def test_all_recorded_by_is_no_credit():
    """LB-8431: "All recorded by CB" is an uploader's word about a whole set of discs."""
    from backend.taper_attribution import explicit_credit

    text = "DVD DATA DISC # 3, All recorded by CB, except 8th Oct"
    assert not explicit_credit(text, "cb")
    assert explicit_credit("recorded by CB", "cb")
