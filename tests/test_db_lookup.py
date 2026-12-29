"""
Tests for lookup_checksums() in backend/db.py.

Covers the fix landed 2026-06-03:
  BUG-130 — SHN sets incorrectly flagged INCOMPLETE because the completeness
             check counted foo.wav (shntool) as a separate missing track even
             when the user provided the MD5 of foo.shn (the same track).

             Fix: completeness now groups DB checksums by base filename so that
             foo.shn and foo.wav share the same "track" — if ANY of a track's
             checksums was matched, the track is considered covered.

All tests use a temp-file DB seeded directly via SQL.  The bloom filter is
not populated (None), so all checksums pass through to SQLite — that is the
correct behaviour for tests (no false negatives possible).
"""

import os
import shutil
import tempfile

# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _make_db_with_shn_set(tracks: list[dict]) -> tuple[str, str]:
    """Create a temp DB seeded with checksum entries for LB-1.

    Each dict in `tracks` should have keys:
        shn_chk  — MD5 of the .shn file (chk_type='m', filename='<name>.shn')
        wav_chk  — shntool checksum of the decoded .wav (chk_type='s', filename='<name>.wav')
        name     — base track name, e.g. 'track01'

    Returns (db_path, tmp_dir).
    """
    tmp_dir = tempfile.mkdtemp(prefix="lb_lookup_test_")
    db_path = os.path.join(tmp_dir, "test.db")

    import backend.paths as _paths
    _paths.DATA_DIR = type(_paths.DATA_DIR)(tmp_dir)

    import backend.db as db
    db.init_db(db_path)
    conn = db.get_connection(db_path)

    # Minimal entries row so FK constraints don't block
    conn.execute(
        "INSERT OR IGNORE INTO entries(lb_number, status) VALUES(1, 'ok')"
    )

    for t in tracks:
        conn.execute(
            "INSERT INTO checksums(checksum, filename, chk_type, lb_number, xref)"
            " VALUES(?,?,?,?,?)",
            (t["shn_chk"], f"{t['name']}.shn", "m", 1, 0),
        )
        conn.execute(
            "INSERT INTO checksums(checksum, filename, chk_type, lb_number, xref)"
            " VALUES(?,?,?,?,?)",
            (t["wav_chk"], f"{t['name']}.wav", "s", 1, 0),
        )
    conn.commit()

    return db_path, tmp_dir


def _make_db_with_xref_set(lb_number: int = 2, xref_id: int = 42) -> tuple[str, str]:
    """Create a temp DB with a canonical fileset (xref=0) and one alternate
    xref fileset (xref=`xref_id`) for the same LB, two tracks each.

    Args:
        lb_number: LB entry both filesets belong to.
        xref_id: id of the alternate fileset group.

    Returns:
        (db_path, tmp_dir).
    """
    tmp_dir = tempfile.mkdtemp(prefix="lb_lookup_xref_test_")
    db_path = os.path.join(tmp_dir, "test.db")

    import backend.paths as _paths
    _paths.DATA_DIR = type(_paths.DATA_DIR)(tmp_dir)

    import backend.db as db
    db.init_db(db_path)
    conn = db.get_connection(db_path)

    conn.execute(
        "INSERT OR IGNORE INTO entries(lb_number, status) VALUES(?, 'ok')",
        (lb_number,),
    )

    rows = [
        ("1" * 32, "track01.flac", 0),
        ("2" * 32, "track02.flac", 0),
        ("3" * 32, "track01.flac", xref_id),
        ("4" * 32, "track02.flac", xref_id),
    ]
    for chk, fname, xref_val in rows:
        conn.execute(
            "INSERT INTO checksums(checksum, filename, chk_type, lb_number, xref)"
            " VALUES(?,?,?,?,?)",
            (chk, fname, "m", lb_number, xref_val),
        )
    conn.commit()

    return db_path, tmp_dir


# ---------------------------------------------------------------------------
# BUG-130: SHN completeness — foo.shn + foo.wav treated as same track
# ---------------------------------------------------------------------------

class TestLookupChecksumsSnhCompleteness:
    """Providing only the SHN MD5s for a fully-owned SHN set must yield MATCHED, not INCOMPLETE.

    Before the fix the DB had N tracks each with two checksums (.shn MD5 and .wav shntool).
    Providing only the .shn MD5s left the N .wav shntool entries as "missing", so the set
    was marked MATCHED (INCOMPLETE) in detail and INCOMPLETE in the lb_summary.
    """

    TRACKS = [
        {"name": "track01", "shn_chk": "a" * 32, "wav_chk": "b" * 32},
        {"name": "track02", "shn_chk": "c" * 32, "wav_chk": "d" * 32},
        {"name": "track03", "shn_chk": "e" * 32, "wav_chk": "f" * 32},
    ]

    def test_shn_md5s_only_yields_matched_not_incomplete(self):
        """Providing only SHN MD5s for a fully-owned SHN set must give MATCHED status."""
        db_path, tmp = _make_db_with_shn_set(self.TRACKS)
        try:
            import backend.db as db
            # Input: only the .shn MD5 checksums (what a user would have in their .md5 file)
            parsed = [(t["shn_chk"], f"{t['name']}.shn", "m") for t in self.TRACKS]
            summary, detail = db.lookup_checksums(parsed, db_path=db_path)

            # Every detail row that matched should have status MATCHED, not MATCHED (INCOMPLETE)
            matched_rows = [d for d in detail if d["lb_number"] == 1]
            assert matched_rows, "No rows matched LB-1 — seed data not found"
            for row in matched_rows:
                assert row["status"] == "MATCHED", (
                    f"Expected MATCHED but got {row['status']!r} for {row['filename']!r}. "
                    "BUG-130 regression: wav shntool entries counted as missing tracks."
                )

            # lb_summary for LB-1 must not be INCOMPLETE
            lb1_summary = next(
                (s for s in summary["lb_summary"] if s["lb_number"] == 1), None
            )
            assert lb1_summary is not None
            assert lb1_summary["status"] != "INCOMPLETE", (
                f"lb_summary status is {lb1_summary['status']!r}, expected MATCHED. "
                "BUG-130 regression."
            )
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_wav_shntool_only_also_yields_matched(self):
        """Providing only the shntool .wav checksums should also yield MATCHED."""
        db_path, tmp = _make_db_with_shn_set(self.TRACKS)
        try:
            import backend.db as db
            parsed = [(t["wav_chk"], f"{t['name']}.wav", "s") for t in self.TRACKS]
            summary, detail = db.lookup_checksums(parsed, db_path=db_path)

            matched_rows = [d for d in detail if d["lb_number"] == 1]
            assert matched_rows
            for row in matched_rows:
                assert row["status"] == "MATCHED", (
                    f"Got {row['status']!r} for {row['filename']!r}"
                )
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_partial_set_still_incomplete(self):
        """Providing checksums for only 1 of 3 tracks must still yield INCOMPLETE."""
        db_path, tmp = _make_db_with_shn_set(self.TRACKS)
        try:
            import backend.db as db
            # Only provide the first track's SHN MD5
            first = self.TRACKS[0]
            parsed = [(first["shn_chk"], f"{first['name']}.shn", "m")]
            summary, detail = db.lookup_checksums(parsed, db_path=db_path)

            lb1_summary = next(
                (s for s in summary["lb_summary"] if s["lb_number"] == 1), None
            )
            assert lb1_summary is not None
            assert lb1_summary["status"] == "INCOMPLETE", (
                f"Expected INCOMPLETE for a partial match but got {lb1_summary['status']!r}"
            )
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_mixed_shn_and_wav_checksums_still_matched(self):
        """Providing a mix of SHN MD5s and WAV shntool checksums for different tracks
        must still resolve to MATCHED (all tracks covered by at least one checksum)."""
        db_path, tmp = _make_db_with_shn_set(self.TRACKS)
        try:
            import backend.db as db
            parsed = [
                (self.TRACKS[0]["shn_chk"], "track01.shn", "m"),
                (self.TRACKS[1]["wav_chk"], "track02.wav", "s"),
                (self.TRACKS[2]["shn_chk"], "track03.shn", "m"),
            ]
            summary, detail = db.lookup_checksums(parsed, db_path=db_path)

            lb1_summary = next(
                (s for s in summary["lb_summary"] if s["lb_number"] == 1), None
            )
            assert lb1_summary is not None
            assert lb1_summary["status"] != "INCOMPLETE", (
                f"Got {lb1_summary['status']!r}; all tracks should be covered."
            )
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# B1 (FABLE_XREF_INCORPORATION.md D1): lb_summary exposes xref_groups +
# matched_xref, built from the already-computed _lb_xref_missing map.
# ---------------------------------------------------------------------------

class TestXrefGroupsAndMatchedXref:
    """A copy matching an xref fileset group is MATCHED with matched_xref set
    to that group's id; a copy matching the canonical fileset gets
    matched_xref = 0. No "XREF" lookup status is introduced — copy-level xref
    stays a dimension alongside MATCHED/INCOMPLETE/DUPLICATE."""

    LB = 2
    XREF_ID = 42

    def test_full_match_against_xref_group_yields_matched_and_matched_xref(self):
        """A folder fully matching an xref group's checksums yields MATCHED
        with matched_xref equal to that group's id."""
        db_path, tmp = _make_db_with_xref_set(self.LB, self.XREF_ID)
        try:
            import backend.db as db
            parsed = [
                ("3" * 32, "track01.flac", "m"),
                ("4" * 32, "track02.flac", "m"),
            ]
            summary, detail = db.lookup_checksums(parsed, db_path=db_path)

            lb_summary = next(
                (s for s in summary["lb_summary"] if s["lb_number"] == self.LB), None
            )
            assert lb_summary is not None
            assert lb_summary["status"] == "MATCHED"
            assert lb_summary["matched_xref"] == self.XREF_ID

            groups = {g["xref"]: g for g in lb_summary["xref_groups"]}
            assert groups.get(self.XREF_ID) == {
                "xref": self.XREF_ID, "given": 2, "matched": 2, "missing": 0,
                "missing_checksums": [],
            }
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_canonical_match_yields_matched_xref_zero(self):
        """A folder matching the canonical fileset yields matched_xref = 0,
        and an untouched alternate xref group is not listed."""
        db_path, tmp = _make_db_with_xref_set(self.LB, self.XREF_ID)
        try:
            import backend.db as db
            parsed = [
                ("1" * 32, "track01.flac", "m"),
                ("2" * 32, "track02.flac", "m"),
            ]
            summary, detail = db.lookup_checksums(parsed, db_path=db_path)

            lb_summary = next(
                (s for s in summary["lb_summary"] if s["lb_number"] == self.LB), None
            )
            assert lb_summary is not None
            assert lb_summary["status"] == "MATCHED"
            assert lb_summary["matched_xref"] == 0

            groups = {g["xref"]: g for g in lb_summary["xref_groups"]}
            assert groups.get(0) == {"xref": 0, "given": 2, "matched": 2, "missing": 0,
                                     "missing_checksums": []}
            assert self.XREF_ID not in groups
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def test_accepted_alternate_md5_counts_as_the_lb_track():
    """TODO-299: the uploader's MD5 of the same audio completes the set, once accepted."""
    import sqlite3

    from backend import checksum_provenance as prov
    from backend import db

    ours = "a" * 32
    tracks = [{"name": f"track0{i}", "shn_chk": f"{i}" * 32, "wav_chk": f"{i}f" * 16}
              for i in (1, 2)]
    db_path, tmp_dir = _make_db_with_shn_set(tracks)
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        prov.ensure_schema(conn)
        for typ, ref in (("m", "2" * 32), ("f", "2f" * 16)):
            conn.execute(
                "INSERT INTO checksum_disputes (lb_number, filename, chk_type, reference_kind,"
                " reference_checksum, source_checksum, source_file, source_kind, source_scope,"
                " kind, confidence, rows_agree, rows_disagree)"
                " VALUES (1,'track02.shn',?,'db',?,?,'up.md5','uploader','self',"
                " 'isolated_mismatch','high',1,1)", (typ, ref, ours))
        conn.commit()
        given = [("1" * 32, "track01.shn", "m"), (ours, "track02.shn", "m")]

        def look():
            summary, detail = db.lookup_checksums(given, db_path)
            return {d["checksum"]: d for d in detail}, summary

        before, _ = look()
        assert before[ours]["status"] == "NOT FOUND"

        prov.set_dispute_status(conn, 1, "alternate")
        conn.commit()
        for _ in range(2):  # without and with the bloom filter
            after, _ = look()
            assert after[ours]["status"] == "MATCHED"
            assert after[ours]["lb_number"] == 1
            assert after[ours]["alternate"] is True
            assert after["1" * 32]["status"] == "MATCHED"  # set is complete
            assert after["1" * 32]["alternate"] is False
            db.rebuild_bloom(db_path)

        import pytest
        with pytest.raises(ValueError):
            prov.set_dispute_status(conn, 2, "alternate")  # an FFP is other audio
        conn.close()
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
