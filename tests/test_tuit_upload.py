"""Tests for backend.tuit_upload — payload composition and the POST gates.

Nothing here touches the network or the real database. The tracker is stubbed
with fake sessions, and every DB test runs against a temp-file schema.
"""
import hashlib
import os
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

import pytest

from backend import tuit_api, tuit_media, tuit_upload


def _make_db() -> tuple[str, str]:
    """Create a fresh temp DB with the full schema. Returns (db_path, tmp_dir)."""
    tmp_dir = tempfile.mkdtemp(prefix="lbtuitup_test_")
    db_path = os.path.join(tmp_dir, "test.db")

    import backend.paths as _paths
    _paths.DATA_DIR = type(_paths.DATA_DIR)(tmp_dir)

    import backend.db as db
    db.init_db(db_path)
    return db_path, tmp_dir


@pytest.fixture
def dbmod():
    """Yield backend.db bound to a throwaway database."""
    import backend.db as db
    db_path, tmp_dir = _make_db()
    try:
        yield db, db_path
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


@pytest.fixture
def folder():
    """Yield a throwaway recording folder with sidecars but no real audio."""
    tmp_dir = tempfile.mkdtemp(prefix="lbtuitup_folder_")
    try:
        yield tmp_dir
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


# ── Vocabulary mapping ───────────────────────────────────────────────────────


def test_every_mapped_value_is_a_real_form_option():
    """Nothing in the maps may fall outside the form's closed selects."""
    assert set(tuit_upload.SOURCE_TYPE_MAP.values()) <= set(tuit_upload.SOURCE_TYPES)
    assert set(tuit_upload.QUALITY_MAP.values()) <= set(tuit_upload.QUALITIES)


def test_source_type_map_covers_the_entries_vocabulary():
    """The six values entries.source_type actually holds all map."""
    for observed in ("Audience", "Soundboard", "ALD", "FM/Pre-FM", "Mixed"):
        assert tuit_upload.SOURCE_TYPE_MAP[observed.lower()] in tuit_upload.SOURCE_TYPES


def test_find_info_file_prefers_the_largest_non_checksum_text(folder):
    with open(os.path.join(folder, "info.txt"), "w", encoding="utf-8") as fh:
        fh.write("lineage and notes\n" * 50)
    with open(os.path.join(folder, "tiny.nfo"), "w", encoding="utf-8") as fh:
        fh.write("x")
    with open(os.path.join(folder, "set.md5.txt"), "w", encoding="utf-8") as fh:
        fh.write("checksums\n" * 500)
    picked = tuit_upload.find_info_file(folder)
    assert picked is not None and picked.name == "info.txt"


def test_find_info_file_skips_files_over_the_cap(folder):
    with open(os.path.join(folder, "huge.txt"), "w", encoding="utf-8") as fh:
        fh.write("x" * (tuit_upload.MAX_INFO_BYTES + 1))
    assert tuit_upload.find_info_file(folder) is None


def test_probe_audio_falls_back_to_the_extension(folder):
    """An unreadable file still tells us the format from its name."""
    with open(os.path.join(folder, "d1t01.shn"), "wb") as fh:
        fh.write(b"not really shorten")
    probed = tuit_upload.probe_audio(folder)
    assert probed["format"] == "shn"
    assert probed["bit_depth"] is None


def test_probe_audio_on_an_empty_folder(folder):
    assert tuit_upload.probe_audio(folder)["files_probed"] == 0


# ── Field composition ────────────────────────────────────────────────────────


def _seed_entry(db, db_path, **over):
    """Insert one entry plus an olof_events concert on the same date."""
    row = {"lb_number": 707, "date_str": "10/7/78", "location": "Providence, RI",
           "rating": "A-", "source_type": "Audience", "taper_name": "Some Taper",
           "source_chain": "AUD > Master Cassette > DAT > FLAC",
           "description": "excellent sound", "lb_category": "concert"}
    row.update(over)
    with db.get_connection(db_path) as conn:
        conn.execute(
            "INSERT INTO entries (lb_number, date_str, location, rating, source_type,"
            " taper_name, source_chain, description, lb_category)"
            " VALUES (:lb_number, :date_str, :location, :rating, :source_type,"
            " :taper_name, :source_chain, :description, :lb_category)", row)
        # olof_events.page_filename is a FK onto olof_pages.
        conn.execute("INSERT OR IGNORE INTO olof_pages (filename) VALUES ('x.htm')")
        conn.execute(
            "INSERT INTO olof_events (source, page_filename, event_type, date_str,"
            " venue, city, region, country, tour_name)"
            " VALUES ('dsn', 'x.htm', 'concert', '1978-10-07', 'Civic Center',"
            " 'Providence', 'Rhode Island', 'USA', 'Street Legal Tour')")
        conn.commit()
    return row


def test_build_fields_maps_the_catalogue_onto_the_form(dbmod, folder):
    db, db_path = dbmod
    _seed_entry(db, db_path)
    with open(os.path.join(folder, "d1t01.flac"), "wb") as fh:
        fh.write(b"fake")
    with open(os.path.join(folder, "set.ffp"), "w", encoding="utf-8") as fh:
        fh.write("d1t01.flac:abc\n")

    fields, warnings = tuit_upload.build_fields(707, folder, db_path)

    assert fields["lb_number"] == "707"
    assert fields["source_type"] == "audience"
    assert fields["audio_quality"] == "very-good"
    assert fields["format"] == "flac"
    assert fields["taper"] == "Some Taper"
    assert fields["lineage"].startswith("AUD >")
    assert fields["ffp"].startswith("d1t01.flac")
    assert fields["show_date"] == "1978-10-07"
    assert fields["venue"] == "Civic Center"
    assert fields["state"] == "Rhode Island"
    assert fields["tour"] == "Street Legal Tour"
    # The fake flac cannot be decoded, so depth and rate are honest gaps.
    assert any(w.startswith("bit_depth") for w in warnings)


def test_build_fields_warns_on_an_unmappable_source_type(dbmod, folder):
    db, db_path = dbmod
    _seed_entry(db, db_path, source_type="Wax cylinder")
    fields, warnings = tuit_upload.build_fields(707, folder, db_path)
    assert "source_type" not in fields
    assert any("source_type" in w for w in warnings)


def test_build_fields_warns_on_a_circa_date(dbmod, folder):
    db, db_path = dbmod
    _seed_entry(db, db_path, date_str="5/xx/87")
    fields, warnings = tuit_upload.build_fields(707, folder, db_path)
    assert "show_date" not in fields
    assert any(w.startswith("date:") for w in warnings)


# ── Bookkeeping ──────────────────────────────────────────────────────────────


def test_tuit_has_recording_matches_infohash_then_lb(dbmod):
    db, db_path = dbmod
    with db.get_connection(db_path) as conn:
        conn.execute(
            "INSERT INTO tuit_recordings (rec_id, lb_number, info_hash)"
            " VALUES (1837, 707, 'DEADBEEF')")
        conn.commit()
    assert db.tuit_has_recording(info_hash="deadbeef", db_path=db_path)["rec_id"] == 1837
    assert db.tuit_has_recording(lb_number=707, db_path=db_path)["rec_id"] == 1837
    assert db.tuit_has_recording(lb_number=999, db_path=db_path) is None


def test_upload_rows_round_trip(dbmod):
    db, db_path = dbmod
    upload_id = db.add_tuit_upload(lb_number=707, status="prepared",
                                   info_hash="abc", db_path=db_path)
    db.update_tuit_upload(upload_id, {"status": "uploaded", "rec_id": 1900}, db_path)
    row = db.get_tuit_uploads(707, db_path)[0]
    assert (row["status"], row["rec_id"]) == ("uploaded", 1900)


def test_unreadable_shn_falls_back_to_16_bit(dbmod, folder):
    """Last resort only: a readable shorten stream reports s16p itself."""
    db, db_path = dbmod
    _seed_entry(db, db_path)
    with open(os.path.join(folder, "d1t01.shn"), "wb") as fh:
        fh.write(b"not really shorten")
    fields, warnings = tuit_upload.build_fields(707, folder, db_path)
    assert fields["format"] == "shn"
    assert fields["bit_depth"] == "16"
    assert any("fell back to 16" in w for w in warnings)


def test_flac_without_a_depth_is_left_blank(dbmod, folder):
    """The assumption is shn-only — a flac that will not decode stays a gap."""
    db, db_path = dbmod
    _seed_entry(db, db_path)
    with open(os.path.join(folder, "d1t01.flac"), "wb") as fh:
        fh.write(b"fake")
    fields, warnings = tuit_upload.build_fields(707, folder, db_path)
    assert "bit_depth" not in fields
    assert any(w.startswith("bit_depth: probed") for w in warnings)


def test_depth_from_probe_prefers_the_raw_sample_width():
    """A 24-bit FLAC decodes into an s32 buffer; the file is still 24-bit."""
    stream = {"bits_per_raw_sample": "24", "bits_per_sample": 0, "sample_fmt": "s32p"}
    assert tuit_upload._depth_from_probe(stream) == 24


def test_depth_from_probe_ignores_a_zero_bits_per_sample():
    """ffprobe writes 0 for every codec it has to decode — not a reading."""
    stream = {"bits_per_sample": 0, "sample_fmt": "s16p"}
    assert tuit_upload._depth_from_probe(stream) == 16


def test_depth_from_probe_reads_a_shorten_stream():
    """The real shape of a .shn stream: only sample_fmt carries the depth."""
    stream = {"codec_name": "shorten", "sample_fmt": "s16p", "sample_rate": "44100",
              "channels": 2, "bits_per_sample": 0, "bits_per_raw_sample": None}
    assert tuit_upload._depth_from_probe(stream) == 16


def test_depth_from_probe_gives_up_on_an_unknown_format():
    assert tuit_upload._depth_from_probe({"sample_fmt": "weird"}) is None
    assert tuit_upload._depth_from_probe({}) is None


# ── Normalisation borrowed from the official desktop uploader ────────────────


def test_normalise_taper_blanks_the_unknown_placeholders():
    """Both the repo's vocabulary and the extras the desktop uploader adds."""
    for placeholder in ("anonymous", "Unknown", "identity withheld", "n/a", "?",
                        "no info", "  VARIOUS  ", "self", "unidentified"):
        handle, note = tuit_upload.normalise_taper(placeholder)
        assert (handle, note) == ("", "placeholder"), placeholder


def test_normalise_taper_keeps_a_real_handle():
    handle, note = tuit_upload.normalise_taper("  cos11 ")
    assert handle == "cos11"
    assert note in ("", "unrecognised")
    # A handle that merely contains a placeholder word is still a handle.
    handle, _ = tuit_upload.normalise_taper("anon-tapes-crew")
    assert handle == "anon-tapes-crew"


def test_normalise_taper_sends_an_unrecognised_handle_with_a_note():
    """A brand-new taper looks exactly like stray text; send it, but say so."""
    handle, note = tuit_upload.normalise_taper("zzqx-not-a-real-handle")
    assert handle == "zzqx-not-a-real-handle"
    assert note == "unrecognised"


def test_normalise_taper_is_empty_on_empty_input():
    assert tuit_upload.normalise_taper("") == ("", "")
    assert tuit_upload.normalise_taper(None) == ("", "")


def test_quality_from_text_reads_the_trackers_shorthand():
    assert tuit_upload.quality_from_text("vg+ audience tape") == "very-good"
    assert tuit_upload.quality_from_text("sounds ex throughout") == "excellent"
    assert tuit_upload.quality_from_text("very good stereo AUD") == "very-good"


def test_quality_from_text_needs_a_whole_token():
    """The 'ex' inside another word must not decide a grade."""
    assert tuit_upload.quality_from_text("experimental set, next day") == ""
    assert tuit_upload.quality_from_text("") == ""


def test_quality_from_text_ignores_generation_words():
    """'low gen' and 'off master' describe lineage, not how it sounds."""
    assert tuit_upload.quality_from_text("low gen off master") == ""


def test_quality_falls_back_to_the_description(dbmod, folder):
    db, db_path = dbmod
    _seed_entry(db, db_path, rating="", description="vg+ audience recording")
    fields, warnings = tuit_upload.build_fields(707, folder, db_path)
    assert fields["audio_quality"] == "very-good"
    assert any("read 'very-good'" in w for w in warnings)


def test_unknown_taper_is_not_posted_as_a_handle(dbmod, folder):
    db, db_path = dbmod
    _seed_entry(db, db_path, taper_name="unknown")
    fields, warnings = tuit_upload.build_fields(707, folder, db_path)
    assert "taper" not in fields
    assert any(w.startswith("taper:") for w in warnings)


def test_normalise_taper_rejects_info_file_prose():
    """entries.taper_name holds phrases as well as handles; only handles ship."""
    handle, note = tuit_upload.normalise_taper("excellent to outstanding sound")
    assert (handle, note) == ("", "not_a_taper")


def test_normalise_taper_keeps_a_three_part_human_name():
    handle, note = tuit_upload.normalise_taper("Clay C. Brennecke")
    assert handle == "Clay C. Brennecke"
    assert note in ("", "unrecognised")


# ── Sidecars, info file and folder scan ─────────────────────────────────────


def _flac(path: Path, fingerprint: str = "ab" * 16, body: bytes = b"audio") -> None:
    """Write a file with a real STREAMINFO block and nothing decodable after it."""
    info = b"\0" * 18 + bytes.fromhex(fingerprint)
    path.write_bytes(b"fLaC" + struct.pack(">I", 0x80000000 | len(info)) + info + body)


def test_sidecars_of_every_disc_are_joined_once(tmp_path):
    (tmp_path / "d1.ffp").write_text("d1t01.flac:aa")
    (tmp_path / "d2.ffp").write_text("d2t01.flac:bb")
    (tmp_path / "copy.ffp").write_text("d2t01.flac:bb\n")
    (tmp_path / "x_mychecksums.ffp").write_text("ours")
    text = tuit_upload.read_sidecars(tmp_path, (".ffp",))
    assert sorted(text.splitlines()) == ["d1t01.flac:aa", "d2t01.flac:bb"]


def test_lbdir_is_never_the_info_file(tmp_path):
    (tmp_path / "LBF-00003-lbdir-bd00-07-30.shnf.txt").write_text("x" * 900)
    assert tuit_upload.find_info_file(tmp_path) is None
    (tmp_path / "notes.txt").write_text("Schoeps > DAT")
    assert tuit_upload.find_info_file(tmp_path).name == "notes.txt"


@pytest.mark.parametrize("names, code", [
    (["a.flac", "b.mp3"], "refused_audio"),
    (["a.flac", "b.shn"], "mixed_format"),
    (["a.wav"], "wav_only"),
])
def test_scan_folder_blocks_what_the_tracker_refuses(tmp_path, names, code):
    for name in names:
        (tmp_path / name).write_bytes(b"data")
    assert list(tuit_upload.scan_folder(tmp_path)[0]) == [code]


def test_scan_folder_blocks_a_zero_filled_track(tmp_path):
    (tmp_path / "a.flac").write_bytes(b"\0" * 9000)
    assert "empty_audio" in tuit_upload.scan_folder(tmp_path)[0]


def test_scan_folder_passes_an_ordinary_folder(tmp_path):
    (tmp_path / "a.flac").write_bytes(b"fLaC")
    assert tuit_upload.scan_folder(tmp_path) == ({}, [])


# ── Catalogue check ─────────────────────────────────────────────────────────


def _row(name, ffp=None, md5=None, source="v1"):
    return {"filename": name, "ffp_hash": ffp, "md5_hash": md5, "source_file": source}


def test_catalogue_check_verdicts(tmp_path):
    _flac(tmp_path / "t1.flac", "aa" * 16)
    _flac(tmp_path / "t2.flac", "bb" * 16)
    one, two = _row("t1.flac", "aa" * 16), _row("t2.flac", "bb" * 16)

    def status(*rows):
        return tuit_upload.check_catalogue(tmp_path, list(rows))["status"]

    assert status(one, two) == "ok"
    assert status(one) == "partial"
    assert status(one, two, _row("t3.flac", "cc" * 16)) == "incomplete"
    assert status(one, _row("t2.flac", "cc" * 16)) == "mismatch"
    assert status(_row("show.md5", None, "dd" * 16)) == "none"
    # A second catalogued version does not spoil a full match with the first.
    assert status(one, two, _row("t1.flac", "ee" * 16, source="v2")) == "ok"
    # One lbdir per disc.
    assert status(one, {**two, "source_file": "v2"}) == "ok"


def test_catalogue_check_uses_md5_for_shn_and_notes_retagged_flac(tmp_path):
    (tmp_path / "t1.shn").write_bytes(b"ajkg")
    md5 = hashlib.md5(b"ajkg").hexdigest()
    rows = [_row("t1.shn", None, md5), _row("t1.wav", None, "ff" * 16)]
    assert tuit_upload.check_catalogue(tmp_path, rows)["status"] == "ok"
    (tmp_path / "t1.shn").unlink()
    _flac(tmp_path / "t1.flac", "aa" * 16)
    check = tuit_upload.check_catalogue(tmp_path, [_row("t1.flac", "aa" * 16, "ff" * 16)])
    assert (check["status"], check["retagged"]) == ("ok", ["t1.flac"])


# ── Show choice ─────────────────────────────────────────────────────────────


def test_pick_show():
    a = {"show_id": 1, "venue": "Orpheum Theatre"}
    b = {"show_id": 2, "venue": "Boston Garden"}
    assert tuit_upload.pick_show([]) is None
    assert tuit_upload.pick_show([a]) is a
    assert tuit_upload.pick_show([a, b], "boston garden") is b
    assert tuit_upload.pick_show([a, b], "The Boston Garden") is b
    assert tuit_upload.pick_show([a, b]) is None
    # Early and late at one venue cannot be told apart.
    assert tuit_upload.pick_show([a, {**a, "show_id": 3}], "Orpheum Theatre") is None


# ── Prepare ─────────────────────────────────────────────────────────────────


class _FakeApi:
    """Stands in for TuitApi; records every upload."""

    def __init__(self, lookup=None, files=None, reply=(201, {"recording_id": 9})):
        self.lookup = {"existing": [{"show_id": 5, "venue": "Civic Center"}], **(lookup or {})}
        self.files, self.reply, self.sent = files or [], reply, []

    def show_lookup(self, **params):
        self.params = params
        return self.lookup

    def lb_files(self, lb_number):
        return self.files

    def upload(self, fields, files):
        self.sent.append((fields, files))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply

    def torrent(self, rec_id):
        return b"d4:infoe"


@pytest.fixture
def ready(dbmod, tmp_path, monkeypatch):
    """Yield ``prepare(api, **kw)`` for a complete one-track LB-707."""
    db, db_path = dbmod
    _seed_entry(db, db_path)
    _flac(tmp_path / "t1.flac", "aa" * 16)
    (tmp_path / "notes.txt").write_bytes(b"It\x92s a master")
    (tmp_path / "x.torrent").write_bytes(b"d")
    monkeypatch.setattr(tuit_upload.database, "is_seedable_to_tracker", lambda *a, **k: (True, ""))
    monkeypatch.setattr(tuit_upload.database, "get_folders_for_lb", lambda *a: [str(tmp_path)])
    monkeypatch.setattr(tuit_upload, "TORRENT_DIR", tmp_path / "served")
    monkeypatch.setattr(
        tuit_upload.torrent_maker, "make_torrent",
        lambda *a, **k: {"torrent_path": str(tmp_path / "x.torrent"), "infohash": "f" * 40})

    def prepare(api, **kw):
        return tuit_upload.prepare_upload(707, api=api, make_media=False, db_path=db_path, **kw)

    prepare.db = (db, db_path)
    return prepare


def test_a_clean_recording_is_ready_to_post(ready):
    api = _FakeApi(files=[_row("t1.flac", "aa" * 16)])
    payload = ready(api)
    assert payload.blockers == {}
    assert payload.fields["show_id"] == "5"
    assert payload.fields["lb_verified"] == "1"
    assert payload.fields["notes"] == "It\u2019s a master"
    assert payload.fields["description"] == "excellent sound"
    assert payload.fields["fingerprints"] == "t1.flac:" + "aa" * 16
    assert "venue" not in payload.fields  # the existing show keeps its own
    assert api.params["ffp_hash"] == "aa" * 16


@pytest.mark.parametrize("lookup, code", [
    ({"on_tracker": {"recording_id": 1}}, "duplicate"),
    ({"lb_on_tracker": {"recording_id": 1}}, "duplicate_lb"),
    ({"lb_conflict": {"audio_lb": 4}}, "lb_mismatch"),
    ({"existing": [{"show_id": 1, "venue": "X"}, {"show_id": 2, "venue": "X"}]}, "show"),
])
def test_the_lookup_blocks(ready, lookup, code):
    assert list(ready(_FakeApi(lookup)).blockers) == [code]


def test_choosing_the_show_by_hand_clears_its_blocker(ready):
    twins = {"existing": [{"show_id": 1, "venue": "X"}, {"show_id": 2, "venue": "X"}]}
    payload = ready(_FakeApi(twins), overrides={"show_id": "2"})
    assert payload.blockers == {} and payload.fields["show_id"] == "2"


def test_a_missing_track_blocks_until_marked_partial(ready):
    files = [_row("t1.flac", "aa" * 16), _row("t2.flac", "bb" * 16)]
    assert list(ready(_FakeApi(files=files)).blockers) == ["incomplete"]
    payload = ready(_FakeApi(files=files), overrides={"allow_partial": "1"})
    assert payload.blockers == {} and "lb_verified" not in payload.fields


def test_an_unreachable_tracker_blocks(ready):
    api = _FakeApi()
    api.show_lookup = lambda **k: (_ for _ in ()).throw(tuit_api.TuitApiError("down"))
    assert "lookup" in ready(api).blockers
    assert "lookup" in ready(None).blockers


def test_prepare_refuses_a_private_entry_or_a_missing_folder(ready, monkeypatch):
    monkeypatch.setattr(tuit_upload.database, "get_folders_for_lb", lambda *a: [])
    with pytest.raises(RuntimeError, match="no local folder"):
        ready(_FakeApi())
    monkeypatch.setattr(tuit_upload.database, "is_seedable_to_tracker",
                        lambda *a, **k: (False, "private"))
    with pytest.raises(RuntimeError, match="refuses to seed"):
        ready(_FakeApi())


def test_studio_material_is_blocked(ready):
    db, db_path = ready.db
    with db.get_connection(db_path) as conn:
        conn.execute("UPDATE entries SET lb_category='studio' WHERE lb_number=707")
        conn.commit()
    assert list(ready(_FakeApi()).blockers) == ["category"]


# ── Post and seed ───────────────────────────────────────────────────────────


def test_prepare_never_posts_and_a_blocker_stops_a_post(ready):
    api = _FakeApi({"on_tracker": {"recording_id": 1}})
    payload = ready(api)
    result = tuit_upload.post_upload(api, payload, allow={"duplicate"}, db_path=ready.db[1])
    assert not result["ok"] and api.sent == []


def test_a_waivable_blocker_can_be_overruled(ready):
    api = _FakeApi({"lb_on_tracker": {"recording_id": 1}})
    payload = ready(api)
    db_path = ready.db[1]
    assert not tuit_upload.post_upload(api, payload, db_path=db_path)["ok"]
    assert tuit_upload.post_upload(api, payload, allow={"duplicate_lb"}, db_path=db_path)["ok"]


@pytest.mark.parametrize("reply, ok, rec_id, error", [
    ((201, {"recording_id": 9}), True, 9, ""),
    ((409, {"duplicate_of": 8, "uploaded_by_you": True}), True, 8, ""),
    ((409, {"duplicate_of": 8, "error": "Already here"}), False, None, "Already here"),
    ((422, {"errors": {"venue": ["bad"]}}), False, None, "venue"),
    ((500, {}), False, None, "HTTP 500"),
    (tuit_api.TuitApiError("upload: ReadTimeout"), False, None, "may still have gone through"),
])
def test_post_reads_the_reply(ready, reply, ok, rec_id, error):
    api = _FakeApi(reply=reply)
    result = tuit_upload.post_upload(api, ready(api), db_path=ready.db[1])
    assert (result["ok"], result["rec_id"]) == (ok, rec_id)
    assert error in result["error"]


def test_the_trackers_own_torrent_is_what_gets_seeded(ready, monkeypatch):
    seen = {}

    def seed(lb_number, path, opts):
        seen["bytes"] = Path(path).read_bytes()
        return {"ok": True}

    monkeypatch.setattr(tuit_upload.tracker_seed, "seed_torrent", seed)
    api = _FakeApi()
    result = tuit_upload.seed_uploaded(api, ready(api), 9, db_path=ready.db[1])
    assert result["ok"] and seen["bytes"] == b"d4:infoe"


# ── API client ──────────────────────────────────────────────────────────────


class _Reply:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body or {}, headers or {}

    def json(self):
        return self._body


def test_client_waits_out_429_and_never_follows_redirects(monkeypatch):
    waits, calls = [], []
    replies = [_Reply(429, headers={"Retry-After": "7"}), _Reply(200, {"ok": True, "files": [1]})]
    monkeypatch.setattr(tuit_api.time, "sleep", waits.append)
    api = tuit_api.TuitApi("a" * 32, delay=0)

    def request(method, url, **kw):
        calls.append((url, kw))
        return replies.pop(0)

    monkeypatch.setattr(api._session, "request", request)
    assert api.lb_files(1) == [1]
    assert waits == [7]
    assert all(kw["allow_redirects"] is False for _, kw in calls)
    assert all("a" * 32 not in url for url, _ in calls)


def test_client_needs_a_passkey_and_reports_a_bad_reply(monkeypatch):
    monkeypatch.setattr(tuit_api, "get_credentials", lambda *a: ("", ""))
    with pytest.raises(tuit_api.TuitApiError, match="passkey"):
        tuit_api.TuitApi()
    api = tuit_api.TuitApi("a" * 32, delay=0)
    monkeypatch.setattr(api._session, "request", lambda *a, **k: _Reply(503))
    with pytest.raises(tuit_api.TuitApiError, match="HTTP 503"):
        api.show_lookup(date="2000-01-01")


# ── Media ───────────────────────────────────────────────────────────────────


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
@pytest.mark.parametrize("seconds", [5, 20])
def test_clip_and_spectrogram_are_made(tmp_path, seconds):
    track = tmp_path / "t.flac"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    f"sine=frequency=440:duration={seconds}", str(track)], check=True)
    assert tuit_media.make_sample(track, tmp_path / "s.mp3") == ""
    assert tuit_media.make_spectrogram(track, tmp_path / "s.png") == ""
    assert (tmp_path / "s.png").read_bytes().startswith(b"\x89PNG")


def test_images_put_the_front_cover_first_and_drop_huge_ones(tmp_path):
    for name in ("back.jpg", "front.png", "notes.txt"):
        (tmp_path / name).write_bytes(b"x")
    with (tmp_path / "scan.jpg").open("wb") as fh:
        fh.truncate(tuit_media.MAX_COVER_BYTES + 1)
    images, notes = tuit_media.pick_images(sorted(tmp_path.iterdir()))
    assert [p.name for p in images] == ["front.png", "back.jpg"]
    assert len(notes) == 1
