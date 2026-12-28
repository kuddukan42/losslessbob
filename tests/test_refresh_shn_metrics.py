"""tools/refresh_shn_metrics.py and the ranker's SHN probe (BUG-412, TODO-387)."""
import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import refresh_shn_metrics as refresh  # noqa: E402

from concert_ranker.audio import io  # noqa: E402

STORED = {
    "_v": 1, "n_tracks": 3, "completeness": None, "duration_sec": 30.0,
    "metrics": {"hf_ceiling_hz": 5000.0, "lufs": -20.0, "sibilance_ratio_db": -3.0},
    "tracks": [{"hf_ceiling_hz": hz, "lufs": -20.0, "duration_sec": 10.0}
               for hz in (4000, 5000, 6000)],
}


def test_merge_replaces_only_stored_native_metrics() -> None:
    found = {"0": {"hf_ceiling_hz": 9000, "sibilance_crest": 1.0},
             "1": {"hf_ceiling_hz": 8000}, "2": "length 9.00 s, stored 10.00 s"}
    new = refresh.merge(STORED, found)
    assert [t["hf_ceiling_hz"] for t in new["tracks"]] == [9000, 8000, 6000]
    assert new["metrics"] == {"hf_ceiling_hz": 8000.0, "lufs": -20.0, "sibilance_ratio_db": -3.0}
    assert "sibilance_crest" not in new["tracks"][0]
    assert STORED["tracks"][0]["hf_ceiling_hz"] == 4000  # the input is left alone


def test_match_tracks_refuses_a_different_track_count() -> None:
    files = [Path("a.shn"), Path("b.shn")]
    assert refresh.match_tracks(files, [{}, {}]) == [(files[0], 0), (files[1], 1)]
    assert refresh.match_tracks(files, [{}]) is None


def test_apply_updates_the_named_scan_only(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE quality_recording_metrics(lb_number, scan_id, metric_json)")
    conn.executemany("INSERT INTO quality_recording_metrics VALUES(7,?,?)",
                     [(1, json.dumps(STORED)), (2, json.dumps(STORED))])
    conn.commit()
    out = tmp_path / "r.jsonl"
    out.write_text(json.dumps({"lb": 7, "scan": 2, "note": "",
                               "tracks": {"1": {"hf_ceiling_hz": 7000}}}) + "\n")
    refresh.apply(db, out)
    got = {s: json.loads(j)["metrics"]["hf_ceiling_hz"] for s, j in
           conn.execute("SELECT scan_id, metric_json FROM quality_recording_metrics")}
    assert got == {1: 5000.0, 2: 6000.0}


def test_shn_probe_samples_the_same_windows_as_flac(monkeypatch: pytest.MonkeyPatch) -> None:
    """SHN is decoded once and sliced; the result must equal per-window seeking."""
    sr = io.NATIVE_SR
    rng = np.random.default_rng(5)
    whole = rng.standard_normal(sr * 200).astype("f4") * np.linspace(0.1, 1, sr * 200, dtype="f4")

    def decode(path, target_sr, *, channels, start=None, length=None):
        first = 0 if start is None else round(start * target_sr)
        last = None if length is None else first + round(length * target_sr)
        return whole[first:last].reshape(-1, 1)

    monkeypatch.setattr(io, "_ffmpeg_decode", decode)
    shn, flac = (io.load_native_probe(name, duration=200.0) for name in ("a.shn", "a.flac"))
    np.testing.assert_allclose(shn.psd_db, flac.psd_db, atol=1e-3)
    assert shn.window_psds_db.shape == flac.window_psds_db.shape == (io.NATIVE_N_WINDOWS,
                                                                     len(shn.psd_db))
