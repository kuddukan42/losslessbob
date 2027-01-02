# LosslessBob Checksum Lookup — Project Overview

**Purpose:** Cross-platform desktop replacement for the original Windows-only `Checksum_Lookup` utility used by collectors of Bob Dylan lossless recordings from the [LosslessBob archive](http://www.losslessbob.wonderingwhattochoose.com). Users paste or load checksum files (FFP, MD5, ST5/SHA1) and the app matches them against the archive database to identify which LosslessBob entry (LB number) a recording belongs to, and whether the set is complete or has missing/duplicate files.

---

## Contents

Grep for the exact `## ` header to jump to a section:
Tech Stack · File Structure · Database Schema ·
Backend: Flask API / Database Layer / Geocoder / Checksum Utilities / Importer /
Scraper / Scheduler / Site Crawler ·
GUI (Next): Electron/React Frontend ·
Key Data Flows · Checksum Format Reference ·
GUI (Next) Conventions · Notable Implementation Details · Change Log

---

## Tech Stack

| Layer | Technology | Version |
|-------|------------|---------|
| GUI | Electron + React + TypeScript | electron-vite |
| REST backend | Flask (Werkzeug), loopback only; `backend/access_guard.py` | 3.1.3 (3.1.9) |
| WSGI server (optional) | Waitress | 3.0.1 |
| Database | SQLite3 | (stdlib) |
| Checksum pre-filter | numpy (sorted hash array, `db._ChecksumFilter`) | 2.4.6 |
| Fast hashing | xxhash | 3.7.0 |
| Web scraping | BeautifulSoup4 + lxml | 4.12.3 / 6.1.0 |
| HTTP client | Requests (urllib3 / certifi) | 2.33.0 (2.8.0 / 2026.10.18) |
| File watching | Watchdog | 4.0.1 |
| Torrent generation | torf | 4.3.1 |
| Credential storage | keyring | 25.7.0 |
| Numerical computing | numpy | 2.4.6 |
| Audio I/O | soundfile | 0.13.1 |
| Signal processing | scipy | 1.17.1 |
| Speech recognition (optional) | faster-whisper | 1.2.1 |
| CUDA runtime (optional, GPU only) | nvidia-cublas-cu12 / nvidia-cudnn-cu12 | 12.9.1.4 / 9.13.1.26 |
| Language | Python | 3.11+ |

`faster-whisper` is optional and feature-gated: `tools/tapematch/tapematch/asr.py` imports it
lazily, and only when `tools/tapematch/config.yaml`'s `asr.enabled` is true (ships false).
Absent, the TapeMatch banter signal is NULL and nothing else changes. `tools/bobtalk_locate.py`
(TODO-303) also uses it, on demand rather than through that gate.

The two NVIDIA wheels are optional and GPU-only, ~1.2 GB installed. CTranslate2 links cuBLAS and
cuDNN at first CUDA use rather than at model load, and `asr.transcribe_gaps` swallows per-window
failures, so their absence would otherwise read as "the tape is silent" (BUG-314) — hence
`bobtalk_locate.preload_cuda_libs()` dlopens them and falls back to CPU unless all load. On the
RTX 3080 the locate pass decodes ~14x faster than CPU int8; omit them and it runs correctly but
that much slower. Installing needs pip scratch space on a large filesystem (`/tmp` here is 1.8 GB,
so `TMPDIR=~/.cache/pip-tmp`).

**Architecture pattern:** The GUI and backend are separated by a local Flask REST API (port 5174). The GUI makes HTTP requests to `localhost:5174` for all data operations. `gui_next` (Electron/React) is the sole GUI; Flask is launched as a child process from the Electron main process (or standalone via `run_backend.py`).

**GUI strategy:** All screens, features, and bug fixes target `gui_next`. The legacy PyQt6 GUI (`gui/`) was removed 2026-07-16 (see archive/specs/LEGACY_GUI_REMOVAL_SPEC.md); its map page lives on at `backend/resources/map.html`.

---

## File Structure

```
losslessbob/
├── cli.py                    # Headless CLI: lookup / search / stats / import / serve / checksum-audit
├── run_backend.py            # Headless entrypoint: Flask only, no GUI (127.0.0.1 only)
├── requirements.txt
├── requirements-dev.txt      # Dev-only tools: ruff, pre-commit, pytest (CI installs this; not bundled in builds)
├── .github/workflows/
│   ├── ci.yml                 # Push/PR CI: backend-tests (compileall+pytest), backend-smoke (fixture-backed boot), gui-check (typecheck+build) — TODO-261
│   └── release.yml            # Tag-triggered release build (Windows/Linux/Docker) — unchanged by TODO-261
├── PROJECT.md                # This file
├── backend/
│   ├── app.py                # Flask app factory: create_app() registers the routes/ Blueprints (TODO-369 S1)
│   ├── routes/               # 30 Flask Blueprints, one per domain (dbedit, core, entries, collection, lbdir, wtrf, lb_master, tapematch, dossier, pipeline, …); _state.py holds process_start_time (TODO-369 S1)
│   ├── folder_lb.py          # Folder → LB / lbdir-manifest lookup helpers shared by the LBDir routes (TODO-369)
│   ├── github_upload.py      # GitHub release-asset upload with progress events (master publish + data package export, TODO-369)
│   ├── lbdir_status.py       # LBDIR verify verdict helpers + cached per-LB status (forum gate, pipeline rows; TODO-369)
│   ├── scrape_worker.py      # Single scrape / download-pages worker thread guard (TODO-369)
│   ├── spectro_worker.py     # Spectrogram batch worker state + thread body (TODO-369)
│   ├── access_guard.py       # Loopback Host check, origin check, API token (X-LB-Token, data/api_token), CORS headers
│   ├── activity.py           # TODO-262: unified activity aggregator — JOB_ADAPTERS table + snapshot() (/api/activity/jobs), SSE tee registry track()
│   ├── platform_utils.py     # Cross-platform process helpers (open_in_vlc)
│   ├── resources/
│   │   ├── map.html          # Leaflet map page served at GET /map; fetches /api/map/data
│   │   └── leaflet/          # Bundled Leaflet 1.9.4 + markercluster 1.5.3 + leaflet.heat 0.2.0 assets
│   ├── templates/            # Flask's default Jinja template dir — first template in the repo (TODO-257)
│   │   └── dossier.html      # Show dossier: self-contained, print-first HTML render; sepia redesign + inline SVG map (spec D3, TODO-260)
│   ├── assets/               # Bundled render-time data assets
│   │   ├── world_countries_110m.json  # 168KB GeoJSON (177 countries, Natural Earth names) for the dossier locator map; decoded from world-atlas@2.0.2 (TODO-260)
│   │   └── official_releases.json  # D-03 curated allowlist (TODO-342 C19, draft — tj sign-off pending): [{title, year, kind, official, patterns[]}], case-insensitive regexes; a string naming several releases takes the one named earliest (file order breaks ties); loaded by backend.dossier_fields.load_official_releases()
│   ├── admin.html            # Mobile-friendly admin control panel (served at /admin)
│   ├── taper_review.html     # Taper curation console (served at /taper-review) — Queue/Entries/Tapers tabs, bulk decisions, decision history, alias admin (TODO-312)
│   ├── taper_curation.html   # Taper curation workbench (served at /taper-curation) — all sources per entry side by side, isolated-text and per-taper tabs (TODO-327)
│   ├── qc_review.html        # QC review console (served at /qc-review, experimental) — Findings workbench + Queue tab (one-card, keyboard-driven, curator-gated writes) over qc_findings (TODO-342 C12)
│   ├── db/                   # SQLite layer package (TODO-369 S2); `import backend.db` re-exports every submodule name
│   │   ├── __init__.py       # Core: connection pool, bloom filter, init_db + migrations, meta, checksum parse/lookup, backup, master export/import
│   │   ├── schema.py         # SCHEMA_SQL + MASTER/USER table ownership model
│   │   ├── taper.py          # Taper/source extraction, taper aliases + vocabulary, lineage refs, run records (rebound globals forwarded by __init__.__getattr__)
│   │   ├── lb_categories.py  # What ~1,080 entries hold, read by hand from LB's text ({lb: lb_category})
│   │   ├── library.py        # Search, entry lookups, library performances payload + categories
│   │   ├── collection.py     # My Collection, wishlist, duplicates, personal metadata, integrity events
│   │   ├── integrity.py      # Collection integrity monitor + file-level integrity inventory
│   │   ├── posting.py        # Torrents, forum posts, WTRF downloads, rename history
│   │   ├── tuit.py           # TUIT tracker mirror tables
│   │   ├── lb_master.py      # lb_master status/reconcile/overrides, lb_missing, curator flag
│   │   ├── aliases.py        # lb_alias + folder_lb_link
│   │   ├── bootlegs.py / site_inventory.py / lb_problems.py / listening.py / curated.py / archive_uploads.py / mounts.py
│   │   └── pipeline_cache.py / olof.py / map_data.py / dylan_performances.py
│   ├── db_queue.py           # DB-09: DatabaseWriteQueue — single writer thread, serialises all writes
│   ├── db_restore.py         # Staged restore of the main DB, swapped in by run_backend.py before any connection opens
│   ├── path_exists.py        # 60 s cache of torrent folder/file existence checks
│   ├── audio_seek.py         # ffmpeg excerpt arguments that also work for SHN
│   ├── paths.py              # Central path resolver: normal / PyInstaller-frozen / portable-ZIP builds; SITE_* dirs. `LOSSLESSBOB_APP_ROOT` env var overrides APP_ROOT in the unfrozen branch (CI/cloud-agent/fixture use, TODO-261) — unset behavior unchanged
│   ├── version.py            # App VERSION string, read from the VERSION file at APP_ROOT
│   ├── checksum_utils.py     # Shared: FFP/MD5/shntool compute, lbdir parse, verify, generate
│   ├── checksum_provenance.py # Cross-checks checksums vs the uploader files in data/site/files/ (TODO-296)
│   ├── credentials.py        # OS keyring credential storage (SERVICE_QBT, SERVICE_WTRF, SERVICE_IA, SERVICE_TUIT); falls back to env vars / data/credentials.env for headless callers (cron)
│   ├── flat_file.py          # Flat-file update pipeline: discover/download/diff/apply + audit tables
│   ├── xref_ingest.py        # Site-mirror xref ingest: scan/stage/approve reviewed import path (TODO-252)
│   ├── importer.py           # Flat-file import logic (legacy: imports from local file path)
│   ├── folder_naming.py      # Shared helpers: apply_nft_suffix, strip_nft_suffix, nft_discrepancy, build_standard_name
│   ├── filer.py              # Pipeline step 5: file a folder into the collection (mounts/routing)
│   ├── rename.py             # write_rename_log() — rename_log.txt + rename_history DB row
│   ├── scraper.py            # Web scraper for losslessbob.com (per-entry metadata)
│   ├── site_crawler.py       # Full-domain BFS site mirror spider (data/site/)
│   ├── html_utils.py         # rewrite_links(): server-absolute → relative for file:// browsing
│   ├── bootleg_scraper.py    # Bootleg-CD catalog (LBBCD index) scraper
│   ├── bobdylan_scraper.py   # bobdylan.com official setlist scraper (bobdylan_shows/bobdylan_setlist)
│   ├── setlistfm.py          # setlist.fm API integration (setlistfm_shows/setlistfm_setlist)
│   ├── job_progress.py       # TODO-306 P2: JobState/JobStopped — shared thread-safe progress+stop+atomic-claim primitive for background pipeline jobs; SingleFlight (TODO-366) — one-run-at-a-time claim for workers with their own status shape
│   ├── config_version.py     # TODO-306 P2: config-only version signals — hashes _KNOWN_TAPER_ALIASES + concert_ranker/config.py constants into meta, closing the Phase 1 §1c gap
│   ├── olof_fetcher.py       # Olof Björner (bobserve.com) page mirror → data/olof/pages/ (TODO-162 P1); TODO-306 P2: JobState-backed run_fetch/run_fetch_claimed, POST /api/olof/fetch
│   ├── olof_parser.py        # DSN event+song parser: olof_pages → olof_events + olof_songs (TODO-162 P2–P3)
│   ├── olof_chronicle_parser.py  # Yearly Chronicles parser: calendar + new-tapes (2022+ appendix superseded, see below) (TODO-162 P4)
│   ├── bobserve_fetcher.py   # bobserve.com setlist page mirror (2022+, supersedes chronicle appendix) → data/olof/bobserve_pages/ (TODO-228); TODO-306 P2: JobState-backed run_fetch/run_fetch_claimed, POST /api/bobserve/fetch; --index-only / run_index() → bobserve_event_index (all years, index pages only)
│   ├── bobserve_parser.py    # bobserve setlist parser: olof_pages(corpus=bobserve) → olof_events + olof_songs, source='bobserve' (TODO-228)
│   ├── qc/                   # Show Dossier QC engine (TODO-342 Phase 2): rules.py (pure (conn)->Iterable[Finding] functions in RULES; R-O1/R-O2/R-O3/R-O4/R-T1/R-T2/R-T3/R-T4/R-G1/R-E1/R-E2/R-F1/R-F2/R-S1/R-R1 shipped, also holds MONTH_YEAR_RE/ROTATION_FRAGMENT_RE for tools/ reuse), corroborate.py (Phase 3a/audit Q1-a: setlist_quorum()/corroborate_all() cross-source setlist corroboration feeding R-O4 — see its own PROJECT.md entry), decisions.py (write model for /qc-review: decide/bulk_decide/add_correction/classify_release — D-03 C19's classify_release() upserts release_classifications and immediately closes any matching open R-R1 finding), store.py (run_rule/run_all reconcile against qc_findings per the decision vocabulary; quarantined()), __main__.py (`python -m backend.qc run`)
│   ├── scheduler.py          # Watchdog file watcher, auto-import, scheduled integrity scans
│   ├── integrity_monitor.py  # TODO-284: lbdir-based collection integrity scan engine
│   ├── file_integrity.py     # TODO-267: per-file xxh3+sha256 bit-rot inventory (index/verify/rolling)
│   ├── collection_check.py   # daily quick check: missing/changed/new files by name, size, date (own record, data/collection_check.db)
│   ├── disk_scanner.py       # TODO-250: os.scandir walk for audio folders outside the collection
│   ├── sox_utils.py          # SoX/ffmpeg tool detection + spectrogram generation
│   ├── startup_log.py        # Startup timing logger → data/logs/startup.log
│   ├── tmp_utils.py          # BUG-323: audio_tmp_dir() — temp WAVs go to a large-disk scratch base, not the 2.7 GB /tmp
│   ├── taper_attribution.py  # Taper attribution engine: evidence harvest → confirmed/propagated/inferred designations
│   ├── taper_curation.py     # Curation workbench read model (TODO-327): wide per-entry join across entries/lineage/attributions/TUIT/TapeMatch + isolated-text scans
│   ├── taper_fingerprints.py # Layer 2 vocabulary fingerprints (TODO-214): log-odds profiles + 3-gate infer; LAYER2_ENABLED=False pending precision sign-off
│   ├── song_index.py         # Song-centric index: song_canonical seeding + song_performances recompute (TODO-230)
│   ├── gap_analysis.py       # Gaps view (TODO-256): live coverage classifier, no derived table — olof_events vs entries
│   ├── timeline.py           # Timeline navigator (TODO-268): live Decade→Tour→Night grade rollup, no derived table — olof_events vs entries, GRADE_RANK best-grade
│   ├── lb_coverage.py        # Coverage award (`design_handoff_lb_coverage_award`): read-only snapshot/coverage/stats rollup for GET /api/lb/coverage, plus get_ledger()/get_snapshots() behind /api/lb/coverage/ledger and /api/lb/snapshots (TODO-305); alias-folded held test shared with db.get_missing_from_collection (BUG-321)
│   ├── refresh.py            # Freshness planner (`archive/specs/PIPELINE_REFRESH_PHASE1.md` + `PHASE2.md`): 27-step registry + DAG, backlog/watermark signals read from existing computed_at/parsed_at/imported_at columns, `_parse_ts()` cross-format normalizer, publish-lag (D7); powers GET /api/refresh/status. TODO-306 P2: `_last_run_record()` merges `refresh_step_runs` into `last_run`/`last_run_source`, `version` block (`config_version.version_state()`) takes precedence over backlog in `_step_state()`, a newest `status='error'` run marks a step stale. TODO-310 P4: every step dict carries an `attention` list and the response carries `queues`/`queue_pending_total`, fed by a *lazy, guarded* import of `backend/queues.py` (dependency runs queues→refresh, never the reverse) — `attention` is orthogonal to `state`, which Phase 4 does not touch
│   ├── queues.py             # Pipeline refresh Phase 4 (`instructions/PIPELINE_REFRESH_PHASE4.md`): `RefreshQueue` registry of the four human review queues (taper conflicts, setlist-fingerprint suggestions, staged xref filesets, TapeMatch date curation) counted from the app DB only — never `tools/tapematch/observations.db`, which the nightly analysis runs hold locked. Two kinds: `gate` (expected to drain to zero; badged, produces step `attention` + chain advisories) and `backlog` (open-ended; reported as a ratio, never badged). `queue_counts()`/`attention_by_step()`/`pending_total()`/`snapshot()`; no new tables, counts derived on read; powers GET /api/refresh/queues
│   ├── refresh_exec.py       # Pipeline refresh Phase 3 (`archive/specs/PIPELINE_REFRESH_PHASE3.md`): `StepExecutor` registry mapping every `refresh.STEPS` step_id to an in-process call or a `JobState`-backed background worker; `plan_chain()` walks the DAG from a step_id/trigger seed pulling in stale ancestors (`_pull_stale_ancestors`), `run_chain_claimed()` runs the plan sequentially with a single-flight claim (`try_begin`/`finish`) and per-step `sub_progress`; TODO-310 P4 adds `advisories` to the plan (`_chain_advisories()` — one per pending `gate` queue blocking a runnable step, plus a `kind='publish'` entry when `master_publish` is runnable) which are display-only and never affect `/start` or the 409 path; all executor targets are resolved lazily inside wrapper functions so `concert_ranker`/`bs4`/`lxml` are never pulled into backend startup; 2026-09-21: `plan_chain(all_steps=True)` whole-pipeline scope (history `scope_kind='all'`) and `step_bucket()`/`annotate_buckets()` sort every step into ready/long/needs_you/fresh/untracked for the Updates card (a `ready` step is exactly what the all-scope chain runs); powers POST /api/refresh/chain/preview, /start, /stop, GET /status, /history
│   ├── ranker_jobs.py        # TODO-306 P2: backend-side concert_ranker wrapper — plan_scan/run_scan_claimed/run_rerank, JobState-backed, POST /api/ranker/scan + /api/ranker/rerank; reuses concert_ranker.cli.collection_worklist/rerank (promoted from private names)
│   ├── dossier.py            # Show dossier (TODO-257/260): build_dossier() assembly + filter_dossier_sections/render_bbcode presentation layer; _render_locator_svg() server-side Mercator map
│   ├── dossier_fields.py     # Dossier field requirements (TODO-342 Phase 4 home): clean_track_title() (durations/suffixes/glued headers and "Encore N" stripped, slash-glued intros dropped, non-songs incl. "(encore break)" → None), parse_entry_tracklist() (per-track raw/title/is_song/partial/missing), match_track() (exact [spacing-insensitive, Talkin'→Talking folded] → no-subtitle → song_canonical alias → db.titles_match) + build_setlist_index(). C17: completeness(conn, event_id, lb_numbers) — D-01 per-source present/missing/partial setlist positions, basis tracklist/runtime/None, confidence corroborated/stated/inferred vs TUIT's per-LB present-count, show_bar; fits_show() + is_glued_tracklist() are the G2 source–show fit test, shared with QC rule R-E2. Accept: tools/dossier_acceptance.py --d01. C18: song_history(conn, event_id) — D-02 per-position tour_premiere / career_debut / last_played / gap_shows / times_played over concert-filtered song_performances in (date_str, event_id) order; three-part premiere gate (count = olof_events.tour_new_count, setlist.fm confirms each via corroborate.tour_premieres, no open R-O1/R-O4 on the tour up to this event) → premiere_badge; gap_badge at gap_shows ≥ GAP_BADGE_SHOWS (100) with no open R-O1 in the span. Accept + gate rate: --d02. C19: official_release(conn, event_id) — D-03 status full/partial/none from a whole-show `olof_events.releases_raw` line (no leading position-list digit) or per-position `olof_songs.released_on` coverage against `backend/assets/official_releases.json` (draft allowlist, tj sign-off pending) with `release_classifications` winning; `(part)`/`(uncertain)` tokens count toward partial, never full; `normalize_title_key()`, `classify_release_string()`, `split_release_tokens()`, `strip_release_prefix()`, `release_overrides()` are shared with rule R-R1 and the `/api/qc/releases/<title_key>` route. Accept: --d03. C20: run_context(conn, event_id) — D-07 tour object (Olof leg, NET #, position/size, is_first/is_last; "Recording sessions" year buckets suppressed), venue_run (consecutive concerts at one exact venue within the tour, nothing between), city_history ({year, venue, count} grouped by setlist.fm (city, country) with Olof's city as fallback; G5 sum invariant), claims_ok completeness guard (parsed songs, no open R-O1); rotation_rank(conn, event_id, venue_run) — D-04 rank / median / tie and superlative_ok via corroborate.rotation_check. Accept: --d07. C21: classify_generation(conn, lb) — D-05 silver / vinyl / broadcast / low_gen / master / unknown with basis stated/inferred and the firing evidence (a quarantined taper counts as no taper); classify_medium(conn, lb) — D-13 audio / audio_from_video plus a broadcast flag; media_available(); broadcast_tapers() feeds QC rule R-T5. Accept + audit table: --d05
│   ├── dossier_anchors.py    # Dossier view model (TODO-342 C25): Field {value, tier, source, confidence, derived_from}; ANCHORS registry (98 anchors — the 96 of spec §6 plus setlist.range_notes[] and sources.also_on[]: tier, section, fallback kind, local_analysis flag); build_view(d1, conn, link_mode) → {fields: {key: Field}, rows: {prefix: [{sub: Field}]}} — every anchor present, derivation failures degrade to the fallback; filter_view() strips local_analysis anchors / unselected sections. Taper anchors via dossier_fields.taper_render(reload_aliases=False)
│   ├── dossier_claims.py     # Dossier claim engine (TODO-342 C26): Claim {kind, text_key, slots, scope, verified_by, ties, derived_from, local_analysis}; TEMPLATES; comparators superlative/exclusive/comparison + D-04/D-07/D-02 claim builders; attach_claims() adds view["claims"] and the verdict.why / context.chronicle slot templates
│   ├── dossier_qc.py         # Dossier QC gate (TODO-342 C28): run_gate() G1–G8 at the end of build_dossier → dossier["qc"] {checks_run, passed, withheld, refused, reasons, notices, input_fingerprint} + prov.withheld[]; rule → anchor quarantine maps; G1 refusal → /api/dossier/html + /bbcode 422 (TODO-371: when Olof lists nothing, G1 passes on an external identity — dossier.identity basis 'external' from setlist.fm/bobdylan.com via dossier._external_identity, reduced dossier with the external setlist and every Olof field on its fallback; disagreeing external rows → HTTP 300 chooser; refusal reasons 'not a dated concert' (year placeholder / no concert recordings) vs 'no Olof event and no external show row'); lint_l1 / lint_data_lb (G9)
│   ├── qc/corroborate.py     # Cross-source setlist corroboration (TODO-342 Phase 3a, audit Q1-a): setlist_quorum(conn, date_iso) compares Olof's primary-event setlist against setlistfm_setlist/bobdylan_setlist/tuit_song_performances aligned with the D-01 matcher (not by count); TUIT has no usable order (its `id` is alphabetical-by-song, verified on 1986-02-24), so it only ever corroborates on set+count; multi-show dates (early/late) pick the group best matching Olof; verdict 'disputed' (>=2 independent sources agree with each other against Olof) > 'corroborated' (>=1 agrees) > 'stated' (Olof has songs, neither holds) > 'unavailable' (nobody has a setlist — an empty Olof page against sources with data still runs the full comparison, so it reads 'disputed', not 'unavailable'); corroborate_all(conn) is the corpus-wide path (one preload query per source table) feeding R-O4; a local "Talkin'"→"Talking" fold handles the one D15 source-spelling gap the D-01 matcher's containment tier misses. C15 (Phase 3 rows (b)/(c), audit Q1-b/c, P10) adds three more on-the-fly checks, no new tables/rules: tour_premieres(conn, event_id) — per-song tour-premiere agreement between our corpus (song_performances joined olof_events, concert filter, (date_str, event_id) order) and setlist.fm, scoped to *our* tour's date span (_tour_start_date: the tour_name's earliest concert-filtered olof_events date through the day before this show — a C16 fix; setlist.fm's own tour_name buckets every NET-era show into one decades-wide "Never Ending Tour", which read real tour premieres like 2010-03-29's "Forever Young" as setlist.fm=False); 'ours'/'setlistfm' per position, 'setlistfm' is None when the source has no data for the date or doesn't list that song); verified live on 2010-03-29 (badges positions 4 and 14, premiere_count=2=tour_new_count, matching the D-02 accept case) in ~30ms (a DISTINCT on the earlier-tour-history query cuts ~36k NET rows to ~400 distinct titles). rotation_check(conn, event_id) — recomputes "songs not in the previous concert" from song_performances (previous concert = immediately preceding concert-filtered olof_events row by (date_str, event_id), not scoped to tour/venue) and compares to olof_events.rotation_new/rotation_pct (rotation_pct = floor(rotation_new/n_songs*100)); verified exactly on the 2010 Zepp Tokyo 7-night run (52,52,58,64,70,52,72) and agrees 87.3% corpus-wide (3068 stated events; close to the audit's cited ~86%, residual mostly 1974 shows where song_performances has far fewer rows than Olof's stated count). tracklist_check(conn, lb_number) — entries.setlist (dossier_fields.parse_entry_tracklist, song tracks only, missing excluded) vs tuit_recordings.setlist_json for the same lb_number, compared set+count (no order assertion) via the shared _compare helper; agrees 76.9% corpus-wide (3816 LBs with both sources live, vs the audit's ~3,881/82%-within-±2 figures — order-agnostic set+count agreement is a stricter measure than the ±2-length check); _parse_setlist_json_titles treats a valid-but-empty '[]' the same as no row at all (C16 fix — 294 LBs, 223 with an entries.setlist, previously read as "TUIT disagrees" instead of "TUIT has no tracklist"). rotation_corpus_agreement(conn) and tracklist_corpus_agreement(conn) are the corpus-wide paths (one preload pass each), surfaced by tools/dossier_acceptance.py --corroborate; --premieres runs the 2010-03-29 tour_premieres accept case. C16 (Phase 3 rows (d)/(e)/(f), audit Q1-d/e/f, D-11) adds three more, still no new tables/rules: file_format_check(conn, lb_number) — TUIT's lb_verified format ("FLAC 16/44") vs resolution figures parsed from entries.description's own unstructured "Lineage:" clause plus tuit_recordings.lineage (both read, concatenated, so a truncated side doesn't drop figures); parse_resolution_tokens(text) is the reusable regex (D-11/C22 will reuse it), whitelisted to real bit-depths/sample-rates only (a bare "N/M" scan without that whitelist matched date-like noise — "10/1", "11/0" — in live lineage text, a C16 fix); _recorded_and_final only reports a final_res when the text names a second, distinct (documented-conversion) figure, or when a lone recorder-only figure matches the file record — a lone figure that disagrees with the file is ambiguous (an undocumented conversion is plausible), not a false "disagrees" (C16 fix, found sampling live disagreements); agrees 99.3% corpus-wide (301/303), the 2 residual disagreements (LB-12156/12163) are a real bit-depth mismatch between a stated "convert to 24/44" and the actual 16/44 file. taper_check(conn, lb_number) — taper_attributions vs TUIT's taper field, through taper_agreement(ours, raws), the same verdict function R-T4 (rules.rule_t4) now calls, so the two can't drift (R-T4 open count unchanged at 67); corroborated 94.9% corpus-wide (1234/1301), the 67 disputes are genuine conflicting taper claims (curator review), not fold gaps. venue_check(conn, date_iso) — olof_events.venue/city vs setlistfm_shows.venue_name/city and bobdylan_shows.venue/location (split on its first comma for city), each folded (case/punctuation/accents/leading "The"; city also gets a small alias table for "New York City" vs "New York"); a multi-show date's source row is picked by _best_id_for_date, scored the same way the setlist checks pick among groups, but over every row the source has for the date (not just ones with a tracklist — an earlier version missed venue-only rows entirely); a source row that exists for the date but has a blank venue field doesn't count toward the verdict at all (C16 fix — was misread as "disputed" instead of "unavailable"); corroborated 82.9% corpus-wide (3362/4057), the disputes sampled are almost all genuine spelling/identity differences across sources (e.g. "Studio A" vs "Gerde's Folk City", "Montewese Hotel" vs "Montowese House") that per-spec exact-fold matching correctly declines to auto-merge. file_format_corpus_agreement(conn), taper_corpus_agreement(conn) and venue_corpus_agreement(conn) are the corpus-wide paths, surfaced by tools/dossier_acceptance.py --corroborate. Tests: tests/test_corroborate.py
│   ├── setlist_fingerprint.py # Setlist fingerprinting: score entries.setlist vs olof_songs, curator suggestion queue (TODO-225)
│   ├── torrent_maker.py      # torf-based .torrent generation; tracker CDN fetch
│   ├── qbittorrent.py        # qBittorrent WebUI API v2 integration
│   ├── forum_poster.py       # SMF 2.x WTRF forum topic posting
│   ├── country_flags.py      # Olof country/region name → flag emoji; forum subject-line prefix
│   ├── wtrf_scraper.py       # Searches the WTRF SMF forum for torrent posts matching missing items
│   ├── tuit_scraper.py       # TUIT private tracker (tangledupintorrents.org): login, /browse + /recordings parsers, torrent fetch (TODO-314)
│   ├── tuit_olof_spine.py    # CLI: read-only TUIT show spine vs olof_events -> docs/TUIT_OLOF_SPINE.md: date-residue classes + venue join-key scores (TODO-338)
│   ├── tuit_api.py           # Client for TUIT's uploader API (/api/v1/*, X-Passkey header): show-lookup, lb-files, upload, torrent (TODO-343)
│   ├── tuit_media.py         # ffmpeg preview clip + spectrogram and artwork choice for a TUIT upload, with the official app's settings (TODO-343)
│   ├── tuit_upload.py        # Outbound TUIT: composes an upload from entries + olof_events + a folder scan + the tracker's show-lookup, checks the audio against LB's hashes, lists blockers, POSTs, then seeds the tracker's own .torrent via tracker_seed (TODO-343)
│   ├── torrent_verify.py     # Bencode reader + read-only piece-hash check of a folder against a .torrent; gates seeding so incomplete folders are never written to (TODO-314)
│   ├── seed_overlay.py       # Assembles a seedable folder outside the collection: audio hardlinked, LBF sidecars copied from data/site/files or re-fetched from the LB site (TODO-314). Sources recursively by longest path-suffix + exact size, so nested box-set torrents (<root>/<show>/cd-1/…) resolve and colliding basenames don't cross discs; `link_dirs` hardlinks from several collection folders for a torrent spanning >1 LB entry
│   ├── sidecar_rebuild.py    # Rebuilds a torrent's missing .md5/.ffp/text files from known checksums and our own texts; accepted only on the torrent's piece hashes. Called by tracker_seed.build_seed_overlay (TODO-376)
│   ├── overlay_rehome.py     # Re-homes TUIT/WTRF seed overlays left on the old drive by a cross-drive move: rebuilds on the new drive (audio hardlinked to the moved collection, overlay-only files copied), 100% piece verify, qBittorrent remove (deleteFiles=false) + re-add stopped, then unlinks the old overlay file by file. Collection-safety guard on every write/delete, before/after snapshot latches meta overlay_rehome_disabled (TODO-376)
│   ├── wtrf_repost.py        # Retires old incomplete WTRF seeds (qBittorrent remove deleteFiles=false, overlay unlinked through overlay_rehome's guard, wtrf_downloads status 'retired') and reposts them: torrent built from the collection folder (named after it), seeded in place at 100%, replied into the original topic via forum_poster.post_reply (TODO-376)
│   ├── tracker_seed.py       # Tracker-agnostic seeding pipeline (gates → overlay → qBittorrent), parameterised per tracker: <mount>/<TRACKER> Seeds + qbt tag. Shared by TUIT and WTRF
│   ├── wtrf_board.py         # Walks the WTRF board newest-first (SMF pagination, stickies dropped) and seeds every post the collection already holds; resumes off wtrf_downloads.topic_url, drops posts whose LB is not held before downloading anything
│   ├── wtrf_post_editor.py   # TODO-136: edits a topic's opening post via SMF's edit flow — topic page → msg id → action=post;msg=N form (subject/BBCode + session/seqnum tokens) → POST action=post2; dry-run returns a diff only
│   ├── wtrf_discovery.py     # TODO-135: finds existing WTRF topics per LB (subject/attachment LB parse) from the board archive or a paced board crawl → scraped_topics/scraped_topic_lbs via the write queue
│   ├── wtrf_review.py        # TODO-193: curator review of wtrf_downloads rows — list/filter, confirm (resume or add in qBt), reject
│   ├── qbt_seeding.py        # TODO-330: paced bulk seeding — announce preflight, add paused, batched release thread, per-torrent tracker status; add_locked() = single add, locked before start
│   ├── wtrf_short.py         # Short seeds of fresh WTRF posts (1-3 pieces missing, torrent <= 21 days old): mark, and remove at the next walk if the swarm did not complete them
│   ├── wtrf_topics.py        # Which forum topics have their torrent in qBittorrent (for the WTRF skin)
│   ├── wtrf_seed.py          # Pasted WTRF topic links → first post → LB number + .torrent attachment → tracker_seed. Also seeds from bare LB numbers (a plain-text round-up paste keeps no hrefs) via the board search; content, not prose, picks between several nominated LBs
│   ├── ab_clips.py           # Aligned A/B listening clip service (LISTENING §2, TODO-231/232/233)
│   ├── bobtalk.py            # Locates Olof's curated bobtalk quotes in our audio; scoring, confidence, persistence (TODO-303)
│   ├── bobtalk_decodes.py    # Discardable cache of raw ASR window decodes, so re-scoring costs no CPU (TODO-303, BUG-314)
│   ├── archive_org.py        # Internet Archive (archive.org) S3-like upload integration
│   ├── proton_bundle.py      # Pasted LB list -> one Proton Drive folder + share link (via ../protondrive_uploader)
│   ├── sharing.py            # File-sharing: ephemeral token-based share state, streaming, Cloudflare Tunnel
│   ├── tapematch_autoflag.py # Rule-based clear/attention triage per date, from observations.db
│   ├── tapematch_sync.py     # Syncs TapeMatch family clustering from tools/tapematch/observations.db
│   ├── rarity.py             # TODO-335: per-LB source-tape copy count + only-known-copy flag over recording_families (GET /api/tapematch/rarity)
│   ├── geocoder.py           # Nominatim geocoder: geocode_one, place_manual, run_batch, get_progress
│   ├── venue_gazetteer.py    # TODO-223: venue_geocoded seed + resolution ladder (bounded Nominatim → Wikidata P625 → city anchor)
│   └── venue_xref.py         # TODO-338: TUIT↔Olof venue cross-reference (pairwise: shared date, then unique geo25 name match; no transitive merge) + tuit_longer_venue() for the dossier's secondary venue line; shared normalisers/loaders for tools/tuit_olof_spine.py. CLI: python -m backend.venue_xref [--apply]
├── concert_ranker/           # Audio quality scoring + ranking (TODO-183). Run: python -m concert_ranker.cli
│   ├── config.py             # All thresholds/weights/bands (# CALIBRATE markers), externalized
│   ├── features.py           # DSP feature extractors: clarity/crowd/tonal/distortion/spatial/hf_native
│   ├── scoring.py            # Banding, hard disqualifiers, MAD-z sibling normalization, fusion, explain
│   ├── calibrate.py          # Calibration harness: score_separation/fit_thresholds/validate_labels
│   ├── scan.py               # Per-folder decode→extract→aggregate (one decode/STFT per track)
│   ├── runner.py             # Process-pool driver + producer/consumer staging loop (crash=scrap)
│   ├── families.py           # Rank within recording_families; standalone fallback (absolute bands)
│   ├── picks.py              # Per-date "best of show" pick scoring → show_picks (FABLE_UNIFIED_RANKING §3/§4)
│   ├── calibration.py        # Orchestration: stratified rating×source_class sample → scan → fit
│   ├── quality_score.py      # Standalone 0-100 absolute quality score + A+..F letter grade
│   ├── text_features.py      # Text feature extraction from LosslessBob curator description fields
│   ├── cli.py                # scan / calibrate / rerank / report subcommands
│   ├── audio/
│   │   ├── cache.py          # TrackCache + NativeProbe — the one-decode/one-STFT shared cache
│   │   └── io.py             # ffmpeg decode (bulk 22.05k + 8×20s native 44.1k windows)
│   └── lb/                   # LosslessBob DB bridge
│       ├── repo.py           # USER-table persistence (quality_scans / *_metrics / *_scores)
│       ├── source_type.py    # SBD/AUD/FM/UNKNOWN derivation (reuses backend.db classifier)
│       └── commentary.py     # Mine entries.description → calibrate.LABEL_KEYWORDS (validation oracle)
├── gui_next/                 # THE GUI — Electron + React + TypeScript (electron-vite)
│   ├── package.json / electron.vite.config.ts / tsconfig*.json
│   ├── resources/            # icon.png, installer.nsh, losslessbob-next.desktop
│   └── src/
│       ├── main/index.ts     # Electron main process: window, FLASK_PORT, ensureBackend(), IPC handlers
│       ├── preload/index.ts  # contextBridge: typed `window.api` surface (see GUI (Next) section for the full list)
│       └── renderer/src/
│           ├── App.tsx, main.tsx, store.ts, i18n.ts, index.css
│           ├── components/   # AppShell, EvidenceList, OnboardingWizard, table.tsx, primitives.tsx, etc.
│           │   ├── library/  # actions.tsx, DetailPanel.tsx, DossierExportModal.tsx (Library screen shared pieces)
│           │   └── pipeline/ # PipelineParts, LookupDetail, VerifyDetail, LbdirDetail, CollectDetail, ConfirmDialog
│           ├── screens/      # 24 ScreenXxx.tsx components — see GUI (Next) screens table
│           ├── lib/          # zustand stores + shared helpers — see GUI (Next) shared stores table
│           └── locales/      # en/de/fr/es/it/nl.json (i18next)
├── conftest.py               # pytest: autouse fixture resets DatabaseWriteQueue singleton + thread-local connections between tests
├── tests/
│   ├── test_lb_master.py     # lb_master schema, reconcile, override, forum guard
│   ├── test_master_data.py   # MASTER/USER table classification, export/import, SHA + schema-version guards
│   ├── test_scraper_crawler.py # scrape_sessions + site_inventory table write functions
│   ├── test_site_mirror_verify.py # tools/verify_site_mirror.py: baseline/verify, HTML hash-provenance trap, drift/missing/orphan, CLI exit codes (TODO-265 B1)
│   ├── test_site_snapshot.py # tools/make_site_snapshot.py: hardlink staging, manifest/seal, embedded verifier pass+tamper, build determinism, refusal to seal a drifted mirror (TODO-265 B2)
│   ├── test_mirror_links.py  # tools/check_mirror_links.py: link extraction/resolution, Word-scaffolding skip, seed-page gating, deterministic sampling (TODO-265 B3)
│   ├── test_scraper.py       # backend/scraper.py: entry metadata parsing, scrape_entry/scrape_range, download_pages_range
│   ├── test_bootleg_scraper.py # backend/bootleg_scraper.py: date/row parsing, diff/apply, scrape_bootlegs (mocked HTTP)
│   ├── test_bobdylan_scraper.py # backend/bobdylan_scraper.py: sitemap + show-page parsing, run_discover/run_scrape/run_update (mocked HTTP)
│   ├── test_bobserve_parser.py # backend/bobserve_parser.py: bobserve.com setlist parser (TODO-228)
│   ├── test_setlistfm.py     # backend/setlistfm.py: date/setlist parsing, API key storage, run_update pagination (mocked HTTP)
│   ├── test_geocoder.py      # backend/geocoder.py: date conversion, performances/bobdylan_shows/olof_events/setlistfm_shows lookup + priority, concert eligibility, geocode_one/run_batch (mocked urllib)
│   ├── test_venue_gazetteer.py # backend/venue_gazetteer.py: venue-level gazetteer seeding (TODO-223)
│   ├── test_wtrf_scraper.py  # backend/wtrf_scraper.py: WTRF forum torrent scraper
│   ├── test_tuit_scraper.py  # backend/tuit_scraper.py: TUIT browse/detail parsers, row merge, bencode root name (TODO-314)
│   ├── test_torrent_verify.py # backend/torrent_verify.py: bencode decode, torrent parse, folder piece verification, read-only guarantees (TODO-314)
│   ├── test_seed_overlay.py  # backend/seed_overlay.py: link/copy/refetch planning, piece-boundary safety rule, collection-untouched assertions (TODO-314)
│   ├── test_sidecar_rebuild.py # backend/sidecar_rebuild.py: rebuilt lists, rejected guesses, neighbours proved together (TODO-376)
│   ├── test_overlay_rehome.py # backend/overlay_rehome.py: path guard (collection root/inside/parent/symlink/traversal), link/copy planning, filer manifest, success, failed verify and qBittorrent rollback leave the collection byte-identical, disabled latch (TODO-376)
│   ├── test_wtrf_repost.py   # backend/wtrf_repost.py + forum_poster.post_reply: retiree selection (age/tag/progress), match kinds, retire keeps the collection byte-identical, in-place seeds never deleted, private LBs held, reply URL found after WTRF's board redirect (TODO-376)
│   ├── test_wtrf_board.py    # backend/wtrf_board.py: board listing parse, page walk, the ownership gate and resume/rescan
│   ├── test_mounts_private_folder.py # GET /api/collection/routes: state of the private-LB folder
│   ├── test_route_status.py  # Collection route drift: private LBs belong in the private folder
│   ├── test_wtrf_short.py    # backend/wtrf_short.py: age limit, candidates, cleanup of unfinished seeds
│   ├── test_wtrf_topics.py   # backend/wtrf_topics.py: topic -> torrent by seed folder, infohash or repost
│   ├── test_wtrf_seed.py     # backend/wtrf_seed.py: link parsing/canonicalisation, LB-resolution priority, ambiguity refusal, per-tracker overlay roots
│   ├── test_tuit_db.py       # backend/db.py: tuit_recordings/tuit_downloads accessors + get_folders_for_lb (TODO-314)
│   ├── test_tuit_removed.py  # tuit_recordings.removed_at, tuit_sync.py --check-removed, tuit_export.py lists
│   ├── test_tuit_upload.py   # backend/tuit_upload.py, tuit_api.py, tuit_media.py: field maps, folder scan, catalogue check, blockers, reply handling, clip + spectrogram (TODO-343)
│   ├── test_checksum_utils_site_recovery.py # find_site_recoverable_files: MD5 + filename-fallback matching against data/site/files/
│   ├── test_db_writes.py     # 114-test battery: all DB write functions, constraint violations, rollback, thread safety
│   ├── test_db_lookup.py     # lookup_checksums() in backend/db.py
│   ├── test_dbedit_lb_filter.py # TODO-175: DB Editor LB filter (multi comma/space-separated values)
│   ├── test_pipeline_cache.py # TODO-205 Phase-1 pipeline hash/state cache (backend/db.py)
│   ├── test_pipeline_smoke.py # Pipeline smoke test: sample N collection folders, run all 4 steps
│   ├── test_hash_cache_verify.py # TODO-205 Phase-4 hash-cache consultation
│   ├── test_p8_blocked_severity.py # TODO-205 Phase 6 (P8): "blocked" collect severity split
│   ├── test_sitedata_packaging.py # ONBOARDING spec Phases P1+P2 (backend/app.py)
│   ├── test_lineage.py       # entry_lineage: extract_lb_references, parse_confidence, taper_normalised
│   ├── test_taper_aliases.py # user_taper_aliases merge/reload semantics + /api/tapers/aliases routes (TODO-241)
│   ├── test_taper_attribution.py # backend/taper_attribution.py: Layer 0 seeding, Layer 1 propagation
│   ├── test_stated_taper.py  # the taper LB's text states is fact; labels give way, nearest statement is copied (TODO-339)
│   ├── test_taper_curation.py # backend/taper_curation.py: cross-source agreement, filters, isolated-text populations (TODO-327)
│   ├── test_taper_fingerprints.py # backend/taper_fingerprints.py: Layer 2 vocabulary fingerprints (TODO-214)
│   ├── test_setlist_fingerprint.py # backend/setlist_fingerprint.py: candidate-entry matching (TODO-225)
│   ├── test_song_index.py    # backend/song_index.py: song-centric index (LISTENING §3, TODO-230)
│   ├── test_gap_analysis.py  # backend/gap_analysis.py: classify_date + summary/year/date routes (TODO-256)
│   ├── test_timeline.py      # backend/timeline.py: GRADE_RANK + summary/decade/tour rollup, three-state circulating (TODO-268)
│   ├── test_refresh.py       # backend/refresh.py: _step_state truth table (incl. backlog-beats-watermark false-positive guard), _parse_ts cross-format regression, every registry SQL executes against a real schema, DAG integrity/no cycles, missing-table → unknown; P4 additions pin the `attention` shape and assert **no step's `state` changes** when queues are unavailable
│   ├── test_queues.py        # backend/queues.py (TODO-310 P4): registry integrity (every `blocks` entry is a real step_id, gate/backlog total_sql rules), each `count_sql` against a fixture (decided conflicts and dismissed suggestions drop out; suggestions counted per LB, not per row), missing-table → `state='unknown'`, `attention_by_step` inversion, backlog never `pending` and never in `pending_total`
│   ├── test_lb_coverage.py   # backend/lb_coverage.py: payload contract, by_decade bucketing, ledger-hash determinism, fresh-DB zeroing, alias folding (BUG-321)
│   ├── test_dossier.py       # backend/dossier.py: fresh-install degrade, channel gating, rarity flags, ambiguous-date, family grouping, bbcode digest (TODO-257)
│   ├── test_dossier_anchors.py # backend/dossier_anchors.py: every anchor's fallback on a fresh DB, populated subset, local_analysis filter, registry key convention (TODO-342 C25)
│   ├── test_dossier_claims.py # backend/dossier_claims.py: ties, partial scope, disputed input → no claim, position/premiere guards, T4 templates, filter_view claims (TODO-342 C26)
│   ├── test_dossier_qc.py    # backend/dossier_qc.py: pass + fail per G1–G9, loose venue match, G7 scope drop, G8 refusal, 422 routes (TODO-342 C28)
│   ├── test_dossier_fields.py # backend/dossier_fields.py: clean_track_title, glued-marker split, partial/missing flags, match_track tiers (TODO-342 C13)
│   ├── test_qc.py            # backend/qc/: init_db idempotence, R-O1/R-O2/R-O3/R-T1/R-T2/R-T3/R-G1/R-E1/R-E2/R-F1/R-S1 fire/don't-fire, open→fixed→reopened lifecycle, false_positive stays/reopens on evidence change, quarantine lookup (TODO-342 Phase 2)
│   ├── test_official_release.py # backend.dossier_fields D-03 (official_release, normalize_title_key, classify_release_string) + qc.rules.rule_r1 (TODO-342 C19)
│   ├── test_show_picks.py    # concert_ranker.picks: one date fixture per §4 scoring term
│   ├── test_picks_tonight.py # LISTENING §9 "this night in Dylan history"
│   ├── test_library_picks_api.py # FABLE_UNIFIED_RANKING phases 3-4: Library payload extension
│   ├── test_olof_bobtalk_search.py # TODO-226 Part A: BobTalk/notes full-text search
│   ├── test_olof_parser_fixes.py # TODO-342 Phase 1: new Olof columns + migration, tools/olof_reparse_diff.py classifier
│   ├── test_concert_ranker.py # concert_ranker LB-integration layer
│   ├── test_concert_ranker_pipeline.py # Synthetic end-to-end concert_ranker pipeline test
│   ├── test_listening_choices.py # /listen/ page and /api/listening/choices
│   ├── test_ab_clips.py      # backend/ab_clips.py: aligned A/B listening clip service (LISTENING §2, TODO-231)
│   ├── test_bobtalk.py       # backend/bobtalk.py: quote parsing, the separation rule, persistence (TODO-303)
│   ├── test_bobtalk_decodes.py # backend/bobtalk_decodes.py: cache key isolation + failed-decode guards (BUG-314)
│   ├── test_tapematch_routes.py # LISTENING §1 read routes in backend/app.py
│   ├── test_tapematch_sync.py # backend/tapematch_sync.py
│   ├── test_rarity.py        # backend/rarity.py + GET /api/tapematch/rarity (TODO-335)
│   ├── test_tuit_olof_spine.py # tools/tuit_olof_spine.py (TODO-338)
│   ├── test_venue_xref.py    # backend/venue_xref.py: date/name links, no transitive merge, tuit_longer_venue (TODO-338)
│   ├── test_rarity_census.py # tools/tapematch/rarity_census.py (TODO-335)
│   ├── test_compare_folder_quality.py # tools/compare_folder_quality.py: date parsing, recording discovery, verdicts
│   ├── test_find_unique_tapes.py # tools/find_unique_tapes.py + tape_identity.py
│   ├── test_lb_migrate.py    # tools/lb_migrate.py plan step (TODO-378)
│   ├── test_lb_migrate_copy.py # tools/lb_migrate_copy.py copy + verify steps (TODO-378)
│   ├── test_fill_info_files.py # tools/fill_info_files.py
│   ├── test_restore_lbdir_paths.py # tools/restore_lbdir_paths.py
│   ├── test_lb_migrate_menu.py # LB move menu, background jobs, closing programs (TODO-378)
│   ├── test_lb_migrate_switch.py # tools/lb_migrate_switch.py switch / confirm / rollback (TODO-378)
│   └── test_batch_verify.py  # tools/batch_verify.py helper functions
├── losslessbob_backend.spec  # PyInstaller onefile spec: backend-only; bundled inside Electron AppImage
├── tools/
│   ├── ledger.py              # CLI: BUG/TODO ledger ops (next-id, bug-open/close, todo-open/close, --dry-run); used by /session-close
│   ├── make_fixture_db.py    # CLI: builds a deterministic synthetic install (~101 entries) for CI/onboarding tests, no real data required (TODO-261); --golden instead cuts the show-dossier golden fixture (tests/golden/dossier/fixture.jsonl.gz) from live data for the spec dates, private-entry metadata scrubbed (TODO-342 C31)
│   ├── dossier_audit.py      # CLI: adversarial audit of an exported dossier set — link sweep, setlist diff vs bobserve/bobdylan.com, structural lints, 390px overflow; exit 1 on structural findings (C32g)
│   ├── import_boblinks_index.py # CLI: crawl boblinks.com tour guides → boblinks_pages (dry run default, --apply writes) (C32f)
│   ├── fix_misplaced_venues.py # Offline: move venue/map pins out of same-named cities elsewhere (BUG-404)
│   ├── relink_descriptions.py  # Put linked LB numbers back into old descriptions from cached pages (TODO-379)
│   ├── venue_wiki_lookup.py  # CLI: Wikidata → venue_wiki_links (dry run default, --apply writes; --set-override/--no-link) (TODO-346)
│   ├── dossier_golden.py     # CLI + helpers for the dossier golden set: load_fixture(), snapshot() (anchor value/confidence/source + rows + claims + map marker + gate outcome, timestamps stripped), --check (fixture vs live per spec, must be 15/15 before committing a re-cut), --show NAME (snapshot for tj's C32 verification) (TODO-342)
│   ├── dossier_sweep.py      # CLI: nightly corpus sweep — builds every date's dossier through the gate, writes data/logs/dossier_sweep_<date>.md/.json, --notify (notify-send) when refused/withheld/gate/build errors rise night over night; cron via data/dossier_sweep_cron.sh 03:15 (C33)
│   ├── dossier_verify_export.py # CLI: re-check an exported dossier HTML — rebuilds from its #lb-dossier-id identity and diffs the #lb-qc fingerprint/refusal/withheld set; exit 0 OK / 1 drift / 2 error (C33)
│   ├── ci_smoke.py           # CLI: builds a fixture DB, boots the real backend against it, curls 4 boot-smoke routes — used by ci.yml's backend-smoke job (TODO-261)
│   ├── geocode_locations.py  # CLI: batch-geocode entries.location via Nominatim (--limit, --retry-failed, --dry-run)
│   ├── import_curated_lists.py # CLI: import curator "best of" picks (TODO-181) — carbonbit's FLglist.xlsx + 10haaf's dylan_boots.zip/years.zip → curated_lists/curated_list_entries
│   ├── attribute_tapers.py   # CLI wrapper: backend.taper_attribution recompute → taper_attributions (--dry-run, --calibrate-fingerprints)
│   ├── compute_show_picks.py # CLI wrapper: concert_ranker.picks recompute → show_picks (--dry-run)
│   ├── olof_reparse_diff.py  # CLI: snapshot olof_events/olof_songs → .debug/olof_before.db, then diff a reparse and bucket every change by fix P1a–P1g; UNEXPLAINED exits 1 (TODO-342)
│   ├── dossier_acceptance.py # CLI: dossier-redesign live acceptance — one PASS/FAIL line per plan criterion (--parser; --before snapshot column; --corroborate; --premieres; --d01; --d02; --d03 D-03 official_release on 1965-06-01 full / 1986-02-24 partial / 1975-12-08 none) (TODO-342)
│   ├── compute_song_performances.py # CLI wrapper: backend.song_index recompute → song_performances (--dry-run)
│   ├── shntool.exe           # Windows shntool binary (GPL-2); bundled via losslessbob_backend.spec
│   ├── flac.exe              # Windows flac 1.5.0 Win64 binary (GPL-2); bundled via losslessbob_backend.spec (TODO-146)
│   ├── libFLAC.dll           # Required by tools/flac.exe (LGPL-2.1); bundled alongside it
│   ├── check_project_refs.py # CLI: drift checker — routes/tables/screens/backend modules on disk vs PROJECT.md (used by /session-close and pre-commit review; TODO-244)
│   ├── debug_forum_post.py   # CLI: dumps/replays a single WTRF forum post render for debugging
│   ├── batch_verify.py       # CLI: batch-verify checksums across many folders at once
│   ├── batch_lbdir_copy.py   # CLI: batch-copy lbdir*.txt into many folders at once
│   ├── scan_collection_folders.py # CLI: scan disk for candidate collection folders not yet in my_collection
│   ├── lb_nc.py / lb-nc      # TUI: Norton Commander-style two panes over the collection mounts; files misfiled/stray LB folders and moves folders between mounts via /api/pipeline/file/*; live queue saved to data/lb_nc_queue.json and resumed at the next start
│   ├── import_private_metadata.py # CLI: TODO-245 private-LB metadata import (data/private docs + collection folder txts; fill-blank-only)
│   ├── private_meta_review.py # CLI: review page + apply for private LBs missing date/location (Olof suggestions; dry-run default)
│   ├── parse_dff_reports.py  # CLI: parse DigiFlawFinder reports attached to entries
│   ├── checksum_dispute_report.py # CLI: render checksum_disputes as a standalone HTML report (.debug/checksum_disputes.html); pairs the db+lbdir references per track to derive db_error / audio_differs / retag / receipt_unknown / lbdir_only (TODO-300, 302)
│   ├── parse_lineage.py      # CLI wrapper: backend.taper_attribution / entry_lineage batch parse (see backend/db.py extract_lb_references)
│   ├── wtrf_fetch_missing.py # CLI: batch WTRF torrent fetch for missing items (wraps /api/wtrf/fetch_torrent logic)
│   ├── tuit.sh               # wrapper: tuit_sync.py --pages 2 --fetch-torrents --seed --overlay
│   ├── lb_timers_setup.sh    # installs lb-wtrf/lb-tuit systemd user timers + encrypted credential (see tools/SCHEDULED_JOBS.md)
│   ├── weekly_scrape.py      # weekly update of all scraped sources through the app (lb-weekly timer)
│   ├── SCHEDULED_JOBS.md     # how wtrf.sh/tuit.sh run unattended: timers, systemd-creds, setup, ops
│   ├── wtrf.sh               # wrapper: wtrf_seed_board.py --delay 10; --limit 5000 unless --pages/--limit given (walks to the board's last page)
│   ├── wtrf_seed_board.py    # CLI: crawl the WTRF board and seed what is held (--start-page/--pages walk back in time, --limit, --rescan, --include-missing, --dry-run)
│   ├── tuit_sync.py          # CLI: sync TUIT recordings into tuit_recordings; --fetch-torrents / --seed adds to qBittorrent pointed at the existing collection (TODO-314); --sync-tours / --sync-venues fill tuit_shows + tuit_venues; --sync-songs fills tuit_songs + tuit_song_performances; --check-removed [--every-days N] reads the whole listing and dates removed recordings (weekly, from tuit.sh)
│   ├── tuit_export.py        # CLI: data/exports/tuit/{on_tuit,removed,gaps}.csv — what is on TUIT, what was taken down, which public LBs we hold that TUIT lacks
│   ├── overlay_rehome.py     # CLI: move seed overlays to the drive their LB now lives on. Dry run by default (every link/copy/delete with full paths); --apply one overlay at a time, stops at the first error; --lb N, --brief, --limit. Log: data/logs/overlay_rehome.log (TODO-376)
│   ├── wtrf_retire.py        # CLI: retire incomplete WTRF torrents older than --min-age-days (30); dry run lists them + writes data/logs/wtrf_retire_<ts>.csv; --apply [--limit N] (TODO-376)
│   ├── wtrf_reseed.py        # CLI: seeds retired WTRF torrents again when our files complete them 100% (backend/wtrf_repost.py reseed); IDS.txt [--limit N]; dry run by default, --apply backs up the DB first; row becomes 'reseeded' (TODO-376)
│   ├── wtrf_repost.py        # CLI: work the wtrf_reposts queue by hand — list [--status], approve/skip LB|URL, post --next N|--lb N|--topic URL [--apply] prints each reply's URL (TODO-376)
│   ├── tuit_reconcile.py     # CLI: read-only TUIT vs entries report -> docs/tuit_reconcile.md (TODO-332/339); --fill stages additive values in corrections (decided_by='tuit_reconcile'), dry run unless --apply (backup + audit JSONL); --revert
│   ├── tuit_upload.py        # CLI: post one recording to TUIT and seed it. Dry run by default (fields, .torrent, clip, spectrogram, warnings, blockers); --apply is the only flag that sends. --no-torrent, --no-media, --set FIELD=VALUE, --allow CODE to overrule category/duplicate_lb/lb_mismatch, --no-seed, --paused (TODO-343)
│   ├── fit_aud_quality_model.py # CLI: fit the AUD quality regression model used by concert_ranker
│   ├── refit_aud_model.py    # CLI: refit/recalibrate the AUD quality model against new labels
│   ├── gui_next_locale_parity.py # CLI: check gui_next locales/*.json for missing/extra keys vs en.json
│   ├── compare_folder_quality.py # CLI: grade a folder of non-LB recordings and compare with LB's best score per date (--list, --sample N, --workers, --margin); resumable; → data/exports/quality_compare/
│   ├── tape_identity.py      # Shared: decode/features/compare — do two recordings come from the same tape? (aligned band-envelope correlation)
│   ├── find_unique_tapes.py  # CLI: recordings that differ from every LB copy of their date, strict cutoffs; resumable; → data/exports/unique_tapes/
│   ├── quality_review_page.py # CLI: builds review.html (+ .template.html) from a compare_folder_quality.py report: suggestions, score charts, verdicts/notes kept in the browser, CSV/JSON export
│   ├── ab_listen_page.py    # CLI: local A/B listening page (+ .template.html) for LB pairs; excerpts lined up on the waveform, verdicts kept in the browser; --name NAME: the same page inside the app at /listen/NAME/, verdicts kept in the app; --prefer N: which copy of a tape sounds better, served at /listen/, choices kept in the app
│   ├── refresh_shn_metrics.py # CLI: re-measure (read-only, resumable) and apply the native-rate quality metrics of SHN recordings (TODO-387)
│   ├── lb_migrate.py         # CLI: plan (read-only) / copy (--apply) / verify / check (damaged audio) / switch / confirm / rollback, --lb N for a trial, the move of my_collection folders + seed overlays + torrents to one drive; size with/without duplicate overlay audio; → data/exports/lb_migrate/ incl. relink.csv (TODO-378)
│   ├── lb_migrate_copy.py    # copy + verify steps for lb_migrate.py: one hashed copy per inode, hardlinks recreated, resumable via copy_state.db; old drives only read
│   ├── lb_migrate_jobs.py    # detached job runner for the menu: data/logs/lb_migrate/<id>.log + .json state, one job at a time (TODO-378)
│   ├── lb_migrate_menu.py    # phone-width curses menu for lb_migrate.py: run/watch/stop steps, logs, problem lists; --tmux, --status (TODO-378)
│   ├── lb_migrate_switch.py  # switch / confirm / rollback steps for lb_migrate.py: edits app DB paths + qBittorrent torrents.db save paths (both closed), journal in switch.db (TODO-378)
│   ├── audit_media8.py       # read-only audit of MEDIA8 against the lbdirs and LB's MD5s, from the MD5s stored by the lbmove; writes data/exports/media8_audit/
│   ├── collection_check.py   # daily quick check of LB-Public/LB-Private by name, size and date (12:30, lb-collection-check.timer); desktop notification + problems.csv; --accept PATH
│   ├── ttd_seed.py           # seeds Traders' Den torrents from data/tdd in place (timer lb-ttd-seed)
│   ├── wanted_audio.py       # tracks on wanted_audio.csv that have arrived leave the list, their 'Local Problems' notes are updated (--apply; daily after lb-wtrf)
│   ├── fill_info_files.py    # places missing lbdir-listed info files in collection folders from MD5-exact sources; torrents' files are never changed; dry run by default
│   ├── restore_lbdir_paths.py # gives collection files the names and folders their LB's own lbdir lists; torrents follow via qBittorrent renameFile; --apply, --undo (dry run by default)
│   ├── lbmove.sh             # launches lb_migrate_menu.py --tmux from any folder; passes its arguments on (TODO-378)
│   ├── lb_migrate_names.py    # canonical folder names for the move; hand-written ones in lb_migrate_names.csv (TODO-378)
│   ├── check_private_pages.py # read-only: which private LBs now have a page on the LB site (TODO-378)
│   ├── lb_migrate_programs.py # close/start qBittorrent, close the app, for the LB move menu (TODO-378)
│   ├── ledger_dedup.py       # CLI: de-duplicate BUG/TODO ledger entries (tools/ledger.py helper)
│   ├── wiki_staleness.py     # CLI: flag docs/wiki/ pages whose `> Sources:` paths have commits newer than their Status date; feeds the [wiki] session-briefing line + /wiki-update page picking
│   ├── taper_aliases.py      # CLI: list/add/remove known-taper alias overrides (user_taper_aliases, TODO-241); --recompute reruns attribution
│   ├── test_site_headers.py  # CLI: probe losslessbob.com HTTP headers (Last-Modified/ETag support check)
│   ├── verify_site_mirror.py # CLI: site-mirror integrity check — --baseline records site_inventory.local_sha256, default mode re-hashes and reports missing/drift/orphans (TODO-265 B1); --report → data/exports/
│   ├── make_site_snapshot.py # CLI: sealed BagIt-style archive snapshot → data/exports/snapshots/lbsnap-YYYY-MM-DD/ (site + olof mirrors + full-channel DB export, hardlinked; manifest.txt + seal.txt + embedded stdlib verify_snapshot.py; --tar, --no-db, --no-verify) (TODO-265 B2). Friends-only, no upload path
│   ├── check_mirror_links.py # CLI: mirror restore test — resolves internal href/src/action links against disk over 4 seed pages + a seeded 500-page sample (--full for all); serve the mirror with `python3 -m http.server -d data/site 8080` (TODO-265 B3)
│   ├── electron_driver.mjs   # Visual-verification driver (single engine since 2026-07-22): default mode = Playwright _electron vs the REAL built app on Xvfb (PNGs → .debug/electron/; scale-matrix/main-eval; /verify --electron; TODO-247); --renderer-only = headless Chromium vs the Vite server (PNGs → .debug/; fast /verify default; absorbed the retired browser_driver.mjs)
│   ├── driver_core.mjs       # Shared session-JSON action runner for both drivers (screenshot/navigate/click/fill/wait/eval/resize/...)
│   ├── electron_preflight.mjs # CLI: display-backend probe matrix (Wayland/XWayland/Xvfb/ozone-headless); writes + preserves the `selected` decision
│   ├── electron_display.mjs  # Shared X11/Wayland socket discovery + Xvfb lifecycle helpers (preflight + electron_driver)
│   ├── electron_driver.config.json # Committed display-backend decision (Xvfb, screen 2920x1860x24) + probe matrix; electron_driver.mjs reads it, never re-probes
│   ├── debug_screens.json    # Tier-agnostic screen tour (session action list) — same file feeds both drivers
│   └── nemo/                 # Cinnamon/Nemo "Send to LosslessBob pipeline" right-click action (multi-folder)
│       ├── lb-send-to-pipeline.sh      # Drops the selected folders in ~/.local/share/losslessbob/pipeline-inbox/, launches the app if ~/.local/share/losslessbob/gui.pid names no live process
│       ├── losslessbob-pipeline.nemo_action # Action template (<INSTALL_DIR> substituted at install time)
│       └── install-nemo-action.sh      # Installs/uninstalls (--uninstall) into ~/.local/share/nemo/actions/
├── instructions/              # Fable spec pack + working docs (not shipped; planning/reference only)
│   ├── README.md              # Index of instructions/ docs and how to use them
│   ├── SPEC_INTEGRATION_NOTES.md # Cross-spec integration notes; read before implementing any spec-pack item
│   ├── WORK_PACKAGE_2026-07-14.md # Active work-package tracking doc
│   ├── FABLE_IDEAS.md, FABLE_TAPEMATCH_LISTENING_SIGNALS.md, FABLE_PLATFORM_ROADMAP.md
│   ├── TAPEMATCH_CALIBRATION_GUIDE.md, CC_TRADING_PLAN.md
│   ├── complete/               # Finished spec docs, kept for history
│   └── future/                 # Not-yet-started spec docs
├── docs/
│   ├── index.html            # GitHub Pages marketing/landing page
│   ├── CLI.md                # CLI usage reference
│   ├── scraping.md           # Scraper behaviour and queue logic
│   ├── data_ownership.md     # Master vs. user data split, export/import enforcement
│   ├── schema.html           # Auto-deployed DB schema browser (Cloudflare Pages, losslessbob-schema.pages.dev)
│   ├── lb_missing_vs_missing_status.md # Explains lb_missing table vs lb_master 'missing' status distinction
│   ├── wiki/                 # Agentic wiki: Home.md + 15 topic pages (Architecture, Backend-API, Database, Data-Flows, GUI, Concert-Ranker, TapeMatch, Dev-Workflow, Visual-Verification, Taper-Attribution-Flow, Setlist-Sources, Show-Dossier, Master-Data-Sync, Collection-Pipeline, Integrations), refreshed via /wiki-update
│   └── screenshots/          # Real app screenshots (Tier A driver captures) used by index.html, README.md, wiki
│       └── README.md         # Inventory + refresh recipe for the screenshot set
├── archive/                  # Obsolete material moved out of the tree, never deleted (see archive/README.md)
│   ├── attic/                # The former top-level attic/ holding pen, folded in verbatim
│   ├── tools-throwaway/      # Retired tools/_<name> one-off scripts
│   ├── venvs/                # Dead virtualenvs (gitignored)
│   ├── build-artifacts/      # Superseded gui_next build output (gitignored)
│   ├── debug/                # .debug/ artifacts older than 2026-08-01 (gitignored)
│   └── scratch/              # The former .scratch/ working set (gitignored)
└── data/
    ├── losslessbob.db        # SQLite database
    ├── *_flat_file.txt       # Tab-delimited flat-file (user-provided)
    ├── site/                 # Offline mirror of losslessbob.wonderingwhattochoose.com
    │   ├── detail/
    │   │   └── LB-{N}.html   # Entry detail pages (links rewritten for file:// browsing)
    │   ├── files/
    │   │   └── LBF-{N}-*.ext # Attachment files (.ffp, .txt, .md5, etc.)
    │   ├── lbbcd/
    │   │   └── LBBCD-{N}.html# LBBCD detail pages
    │   └── bynumber/
    │       └── *.html        # Bynumber index pages
    ├── gui_state.json        # Persistent GUI state: column widths, window geometry (user data — not in master)
    ├── backups/              # Auto + manual DB backups (VACUUM INTO snapshots, last 10 kept)
    ├── downloads/            # Downloaded flat-file zips (kept after apply for audit purposes)
    ├── exports/              # Master-data snapshots + .manifest.json sidecars for publishing
    └── torrents/
        └── *.torrent          # Generated .torrent files (excluded from git)
```

---

## Database Schema

**File:** `data/losslessbob.db`

Xref semantics (fileset ids, copy-level vs entry-level) are defined in
`docs/XREF_SEMANTICS.md` — the authority for every `xref` column below.

### `checksums` — Core lookup table
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| checksum | TEXT NOT NULL | MD5/SHA1/FFP hash value |
| filename | TEXT NOT NULL | Audio filename |
| chk_type | TEXT | `'f'` FFP, `'s'` ST5/SHA1, `'m'` MD5 |
| lb_number | INTEGER NOT NULL | Links to LosslessBob entry |
| xref | INTEGER | Fileset id: 0 = canonical fileset, N = alternate fileset xref-N (NOT a flag or an LB number — see docs/XREF_SEMANTICS.md) |

Unique index on `(checksum, lb_number)`.

### `entries` — Entry metadata scraped from losslessbob.com
| Column | Type | Notes |
|--------|------|-------|
| lb_number | INTEGER PK | LosslessBob number |
| date_str | TEXT | Concert date |
| location | TEXT | Venue / city |
| cdr | TEXT | CDR info |
| rating | TEXT | Archive rating |
| timing | TEXT | Recording length |
| description | TEXT | Full text description |
| setlist | TEXT | Setlist text |
| status | TEXT | `'ok'`, `'missing'`, `'private'` (private = Jeff assigned the number but never published the page; TODO-245) |
| scraped_at | TIMESTAMP | When row was last scraped |
| taper_name | TEXT | Parsed taper handle/name (via `extract_taper_and_source`) |
| source_chain | TEXT | Parsed recording equipment chain (via `extract_taper_and_source`) |
| lb_category | TEXT | Entry category: `'concert'`, `'interview'`, `'studio'`, `'compilation'`, `'tv'`, `'radio'`, `'rehearsal'`, `'soundcheck'`, `'other'`, `'unknown'`. LB's text decides: entries read by hand (`backend/db/lb_categories.py`), then a kind stated in the location or at the start of the text, then the date, then keywords (`classify_entry_categories()`). |
| source_type | TEXT | Curator-edited source type: `'Soundboard'`, `'Audience'`, `'FM/Pre-FM'`, `'Master'`, `'Mixed'` (SBD/AUD/FM/MST/MTX badge in the Library screen). NULL until a curator sets it — never heuristically parsed or backfilled. |
| metadata_source | TEXT | Provenance of the row's metadata (TODO-245). NULL = scraped from the public site; `'private_import'` = filled from tj's private-entry material via `tools/import_private_metadata.py`. A later successful scrape resets it to NULL (scraper INSERT OR REPLACE) so public data supersedes. `status='private'` marks private LBs at the entries level (mirrors `lb_master.lb_status`). |

### `entry_files` — Attachment files per entry
| Column | Type | Notes |
|--------|------|-------|
| lb_number | INTEGER NOT NULL | |
| filename | TEXT | Remote filename (`LBF-N-name.ext`) |
| clean_name | TEXT | Display name (prefix stripped) |
| file_url | TEXT | Full remote URL |
| downloaded | INTEGER | 0 = missing, 1 = cached locally in `data/site/files/`, 2 = dead (URL 404s permanently — stale seed or source-mangled href, BUG-255; excluded from crawler seeding) |

PK: `(lb_number, filename)`.

### `entries_fts` — FTS5 full-text search index (virtual table)
Content table over `entries`. Columns: `description`, `setlist`, `location`, `date_str`. Maintained by `entries_fts_insert/update/delete` triggers. Rebuilt by `init_db()` on first run when index is empty but `entries` is not.

### `entry_changes` — Field-level scrape diff log
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| lb_number | INTEGER NOT NULL | Entry that changed |
| field | TEXT NOT NULL | Field name from `TRACKED_ENTRY_FIELDS` |
| old_value | TEXT | Previous value |
| new_value | TEXT | New value after scrape |
| changed_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |

Index: `idx_changes_lb ON entry_changes(lb_number, changed_at DESC)`.

### `integrity_events` — Watchdog file-change / integrity-scan alert log
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| lb_number | INTEGER | Owning collection entry |
| disk_path | TEXT | Path being watched |
| event_type | TEXT | `'missing'` (watcher); `'content_changed'`, `'tags_changed'`, `'files_missing'`, `'restored'` (TODO-284 integrity scan) |
| detail | TEXT | Human-readable description |
| occurred_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |
| acknowledged | INTEGER | 0 = unread, 1 = dismissed |
| mount_id | INTEGER | TODO-284: FK → `collection_mounts(id)`, set by integrity scans (NULL for watcher events) |

### `torrents` — Generated .torrent file records
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| lb_number | INTEGER | FK to entries |
| torrent_path | TEXT | Absolute path to .torrent in data/torrents/ |
| source_folder | TEXT | Absolute path to LB folder on disk |
| created_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |
| infohash | TEXT | Read from .torrent via torf at creation time |
| added_to_qbt | INTEGER | 0 / 1 |
| added_to_qbt_at | TIMESTAMP | NULL if never added |
| qbt_infohash_confirmed | INTEGER | 0 / 1 |
| last_seen_at | TIMESTAMP | Last time source_folder verified on disk |
| excluded_files | TEXT | JSON list of files excluded from torrent |

### `rename_history` — Folder rename audit log
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| lb_number | INTEGER | FK to entries (nullable) |
| old_path | TEXT | Full path before rename |
| new_path | TEXT | Full path after rename |
| renamed_at | TIMESTAMP | Set explicitly to local time by `add_rename_history()` |
| source | TEXT | 'rename_tab', 'collection_tab', or 'auto' |
| notes | TEXT | Warnings, mismatch details, relocation notes |

### `forum_posts` — Forum post log
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| lb_number | INTEGER | FK to entries |
| subject | TEXT | Post subject line |
| topic_url | TEXT | Full URL to the created topic |
| board_id | INTEGER | SMF board number posted to |
| posted_at | TEXT | UTC datetime, defaults to datetime('now') |

### `scraped_topics` / `scraped_topic_lbs` — WTRF topics found on the board (USER tables, TODO-135)

`scraped_topics(topic_id PK, board_id, subject, subtitle, topic_url, poster, posted_at, source ['board_archive'|'board_index'], attachments_checked, fetched_at)`; `scraped_topic_lbs` links each topic to the LB numbers parsed from its subject/attachments. Merged into `GET /api/entry/<lb>/forum_posts` as `source='wtrf_scrape'` rows.

### `wtrf_downloads` — WTRF forum torrent-fetch attempts (USER table)
One row per attempt to locate and download a missing item's torrent from the WTRF forum
(`backend/forum_poster.py` / `POST /api/wtrf/fetch_torrent`, `POST /api/wtrf/crawl_missing`), and
one row per attempt to *seed* to WTRF (`backend/wtrf_seed.py` / `POST /api/wtrf/seed_links`,
`POST /api/entry/<lb>/seed_wtrf`). Only the seeding paths ever write `seed_folder`, which is how the
two are told apart — the fetch path also reaches `'qbt_added'`, but for a download, not a seed.
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| lb_number | INTEGER NOT NULL | Entry the fetch was for |
| topic_url | TEXT | Matched WTRF topic URL, if found |
| torrent_path | TEXT | Local path of the downloaded .torrent, if any |
| confidence | TEXT | `'definitive'`, `'high'`, `'medium'`, `'needs_review'`, `'ambiguous'`, `'not_found'` |
| signals_json | TEXT | JSON blob of the matching signals used to score confidence |
| status | TEXT NOT NULL | `'pending'`, `'downloaded'`, `'qbt_added'`, `'not_seeded'`, `'failed'`, `'skipped'` (default `'pending'`). `'not_seeded'` = the torrent was fetched but a seed was refused (not public, no matching folder, or the folder is not 100% complete) |
| error | TEXT | Failure detail, if any |
| seed_folder | TEXT | Folder handed to qBittorrent — the collection folder, or a `<mount>/WTRF Seeds` overlay. NULL on the fetch-only path |
| attempted_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |
| qbt_added_at | TIMESTAMP | When the torrent was added to qBittorrent, if applicable |

Indexes: `idx_wtrf_downloads_lb(lb_number, attempted_at DESC)`, `idx_wtrf_downloads_status(status, attempted_at DESC)`.

### `tuit_recordings` — TUIT private-tracker catalogue mirror (USER table)
One row per recording on tangledupintorrents.org, keyed by the site's own recording id and
written by `backend/tuit_scraper.py` via `tools/tuit_sync.py`. Every field the site renders is
kept so the mirror can be diffed against `lb_master` later without a re-crawl (TODO-314/315).
| Column | Type | Notes |
|--------|------|-------|
| rec_id | INTEGER PK | Site `/recordings/<id>` |
| show_id | INTEGER | Site `/shows/<id>`; also the `/show/<id>/download` torrent id |
| lb_number | INTEGER | LB number the uploader assigned |
| detail_url | TEXT | Canonical recording URL |
| title / eyebrow / headline | TEXT | Hero copy: `'Providence, Civic Center'`, `'7 Oct 1978 · Street Legal Tour · Audience'`, `'Source 1 of 2 circulating…'` |
| date_str, venue, location, tour | TEXT | From the Information panel |
| source_type | TEXT | `AUD` / `SBD` / `FM` / `MTX` |
| source_label | TEXT | `'Audience'`, `'Soundboard'`, … |
| format | TEXT | e.g. `'FLAC 16/44'`, `'SHN 16/44'` |
| quality / quality_slug | TEXT | `'Very good'` / `'very-good'` |
| info_hash | TEXT | Full 40-char hash (read from the `title` attribute; the page text truncates it) |
| size_label / size_bytes | TEXT / INTEGER | `'1,006.42 MB'` and its parsed byte count |
| n_files, n_sources | INTEGER | File count; sources circulating for the same show |
| seeders, leechers, snatched | INTEGER | Swarm counts at last scrape |
| freeleech, lb_verified | INTEGER | 0/1 flags |
| taper, uploader, uploader_url | TEXT | Taper handle where credited; uploading member |
| uploaded_label | TEXT | Site's coarse upload label |
| added_at | TEXT | ISO-8601 from the listing `<time datetime>` |
| lineage / lineage_json | TEXT | `' > '`-joined chain, plus the node array |
| info_text | TEXT | The recording's info-file body |
| setlist_json | TEXT | `[{track, song, song_url}]` |
| files_json | TEXT | `[{name, size_label, size_bytes}]` — includes the .ffp/.md5 sidecar names |
| siblings_json | TEXT | Other sources for the same show: `[{title, note, source_type, url, rec_id, is_current, size_label, seeders, snatched}]` |
| spectrogram_url, preview_url | TEXT | `/storage/spectrograms/<id>.png`, `/storage/samples/<id>.mp3` |
| torrent_url | TEXT | `/show/<id>/download` (personalised — embeds the member passkey) |
| first_seen_at | TIMESTAMP | Preserved across refreshes |
| last_seen_at | TIMESTAMP | Bumped on every upsert |
| removed_at | TIMESTAMP | When the recording was found gone from TUIT (`tuit_sync.py --check-removed`); NULL = still there. The row is kept |

Indexes: `idx_tuit_rec_lb(lb_number)`, `idx_tuit_rec_hash(info_hash)`, `idx_tuit_rec_date(date_str)`,
`idx_tuit_rec_seen(added_at DESC)`.

### `tuit_downloads` — TUIT torrent fetch/seed attempts (USER table)
Mirrors `wtrf_downloads`, written by `tools/tuit_sync.py --fetch-torrents [--seed]`.
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| rec_id | INTEGER NOT NULL | Site recording fetched |
| lb_number | INTEGER | LB number the recording claims |
| torrent_path | TEXT | Local path of the downloaded .torrent |
| seed_folder | TEXT | Collection folder the torrent was pointed at (`db.get_folders_for_lb()`) |
| status | TEXT NOT NULL | `'pending'`, `'downloaded'`, `'qbt_added'`, `'not_seeded'`, `'failed'` (default `'pending'`) |
| error | TEXT | Failure detail, or why a seed was refused |
| attempted_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |
| qbt_added_at | TIMESTAMP | When the torrent was added to qBittorrent |

Indexes: `idx_tuit_dl_rec(rec_id, attempted_at DESC)`, `idx_tuit_dl_status(status, attempted_at DESC)`.

### `overlay_moves` — seed overlay re-homes (USER table, TODO-376)
Written by `backend/filer.py` (a `'pending'` row with the pre-delete manifest when a seeded LB
moves across drives) and `backend/overlay_rehome.py` / `tools/overlay_rehome.py`.
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| lb_number | INTEGER NOT NULL | LB being moved |
| tracker | TEXT NOT NULL | `'tuit'` or `'wtrf'` |
| old_overlay | TEXT NOT NULL | Overlay folder on the old drive |
| new_overlay | TEXT | Rebuilt overlay on the collection folder's drive |
| src_folder / dest_folder | TEXT | Collection folder before / after the move |
| manifest_json | TEXT | `{overlay rel: collection rel}` for files that shared an inode with the source |
| state | TEXT NOT NULL | `'pending'`, `'built'`, `'done'`, `'done_leftover'`, `'failed'` |
| error | TEXT | Failure detail |
| created_at / updated_at | TIMESTAMP | |

Index: `idx_overlay_moves_old(old_overlay)`.

### `wtrf_reposts` — retired WTRF seeds and their reposts (USER table, TODO-376)
Written by `tools/wtrf_retire.py` (one row per retired topic) and `tools/wtrf_repost.py`.
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| topic_url | TEXT NOT NULL UNIQUE | Original WTRF topic |
| lb_number | INTEGER NOT NULL | LB the topic was matched to |
| old_infohash / old_name / old_folder | TEXT | The retired torrent and its overlay |
| progress | REAL | How far it got (0–1) |
| shortfall | TEXT | Why it was short |
| match | TEXT | `'definitive'`, `'content'` (≥90% of bytes matched ours) or `'suspect'` |
| status | TEXT NOT NULL | `'queued'`, `'review'`, `'held_private'`, `'posted'`, `'reseeded'`, `'unverified'`, `'failed'`, `'skipped'` |
| torrent_path / new_infohash | TEXT | Replacement torrent |
| post_url | TEXT | The reply on WTRF |
| error | TEXT | |
| retired_at / posted_at | TIMESTAMP | |

### `tuit_uploads` — TUIT upload attempts (USER table)
The outbound counterpart of `tuit_downloads`, written by `backend/tuit_upload.py` via
`tools/tuit_upload.py`. A `'prepared'` row is a dry run: the payload was composed and the
torrent built, but nothing was POSTed. `info_hash` is the duplicate key a later attempt
checks against `tuit_recordings` (see `db.tuit_has_recording`).
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| lb_number | INTEGER NOT NULL | LB number being posted |
| rec_id | INTEGER | `/recordings/<id>` once the POST lands |
| info_hash | TEXT | Infohash of the generated .torrent |
| torrent_path | TEXT | Local path of that .torrent |
| show_id | INTEGER | Site show id resolved via `/api/v1/show-lookup`, if any |
| source_folder | TEXT | Collection (or overlay) folder the torrent covers |
| payload_json | TEXT | The fields, files, blockers and warnings composed, as JSON |
| status | TEXT NOT NULL | `'prepared'`, `'uploaded'`, `'seeded'`, `'rejected'`, `'failed'` (default `'prepared'`) |
| error | TEXT | The tracker's error, or the failure |
| attempted_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |
| uploaded_at | TIMESTAMP | When the POST was accepted |
| seeded_at | TIMESTAMP | When qBittorrent took the torrent |

Indexes: `idx_tuit_up_lb(lb_number, attempted_at DESC)`, `idx_tuit_up_status(status,
attempted_at DESC)`, `idx_tuit_up_hash(info_hash)`.

### `tuit_shows` — TUIT live-history concert spine (LOCAL table)
Every show the tracker knows about, circulating or not. Written by
`tools/tuit_sync.py --sync-tours` from `/tour/<name>`. Keyed by (date, venue) because a
circulating row links to `/recordings/<id>` and a gap row to `/shows/<id>` — no single site
id spans the table.
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| date_str | TEXT NOT NULL | ISO `YYYY-MM-DD`; year comes from the page's `.tl-year` divider |
| venue | TEXT NOT NULL | May carry a `· Afternoon`/`· Evening` suffix |
| location | TEXT | Free text, `City, Region, Country` |
| tour | TEXT | One of TUIT's 46 coarse tours (vs `olof_events.tour_name`'s 204 legs) |
| row_url | TEXT | `/recordings/<id>` or `/shows/<id>` |
| rec_id | INTEGER | Top circulating recording, when one exists |
| show_id | INTEGER | Site show id; set on gap rows |
| circulating | INTEGER | 0 = no tape **on the tracker** (not "no tape exists") |
| in_collection | INTEGER | The site's own "in your collection" marker |
| has_sbd / has_aud | INTEGER | Source-type badges on the row |
| seeders | INTEGER | Swarm size of the top recording |
| first_seen_at / last_seen_at | TIMESTAMP | Default CURRENT_TIMESTAMP |

Indexes: `idx_tuit_shows_date(date_str)`, `idx_tuit_shows_tour(tour)`, `idx_tuit_shows_circ(circulating)`.
UNIQUE(date_str, venue).

### `tuit_venues` — TUIT venue register (LOCAL table)
Written by `tools/tuit_sync.py --sync-venues` from `/venue`, then completed by
`db.backfill_tuit_venues_from_shows()` — the register's pagination sorts by show count with
no tiebreak, so a sweep repeats rows and drops others (2,744 fetched → 1,931 distinct, 685 missed).
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| venue | TEXT NOT NULL | Venue name |
| city | TEXT | `''` not NULL, so the UNIQUE key fires |
| country | TEXT | `''` not NULL |
| year_first / year_last | INTEGER | Year span the site advertises |
| n_shows | INTEGER | Shows at this venue |
| venue_url | TEXT | `/venue/<name>` |
| source | TEXT | `'register'` (scraped) or `'shows'` (recovered from `tuit_shows`) |
| first_seen_at / last_seen_at | TIMESTAMP | Default CURRENT_TIMESTAMP |

Indexes: `idx_tuit_venues_name(venue)`. UNIQUE(venue, city, country).


### `venue_xref` — TUIT ↔ Olof venue cross-reference (USER-tier, derived, TODO-338)
Rebuilt whole by `backend/venue_xref.py:refresh()` — `python -m backend.venue_xref --apply`, and
automatically after `tools/tuit_sync.py --sync-tours/--sync-venues`. Pairwise links only, never a
transitive closure (one bad link would chain Carnegie Chapter Hall into Carnegie Hall).
| Column | Type | Notes |
|--------|------|-------|
| tuit_venue / tuit_city | TEXT | TUIT's display strings (session suffix stripped) |
| tuit_venue_id | INTEGER | `tuit_venues.id` when the show resolved to the register |
| tuit_vn / tuit_cn / olof_vn / olof_cn | TEXT | normalised keys (`venue_xref.norm_venue` / `norm_city`); UNIQUE(tuit_vn, tuit_cn, olof_vn, olof_cn) |
| olof_venue / olof_city | TEXT | Olof's display strings |
| method | TEXT | `date` (named on the same date(s)) or `name` (geo25 fuzzy name, exactly one Olof candidate) |
| n_dates | INTEGER | shared dates behind a `date` link (0 for `name`) |
| relation | TEXT | `equal` / `tuit_longer` / `olof_longer` / `different` |
| built_at | TEXT | ISO UTC |

The dossier keeps `olof_events.venue` as its header; `venue_xref.tuit_longer_venue()` adds
TUIT's string as anchor `show.venue_detail` (local_analysis) only when it strictly extends Olof's.
### `tuit_songs` — TUIT songbook (LOCAL table)
Written by `tools/tuit_sync.py --sync-songs` from `/songs` (paged `sort=alpha`, since the
default `sort=plays` has no tiebreak). Same Olof-derived corpus as `song_performances`, so
it serves as a cross-check — it is what surfaced BUG-337.
| Column | Type | Notes |
|--------|------|-------|
| song | TEXT PK | Song title as the site renders it |
| song_url | TEXT | `/song/<title>` |
| n_performances | INTEGER | Count advertised by the `/songs` index |
| n_listed | INTEGER | Rows actually parsed off the song page — the two disagree on the site (2,285 vs 2,252 for All Along The Watchtower) |
| year_first / year_last | INTEGER | Year span |
| scraped_at | TIMESTAMP | Set when the song's own page was read |
| first_seen_at / last_seen_at | TIMESTAMP | Default CURRENT_TIMESTAMP |

### `tuit_song_performances` — per-performance rows from `/song/<title>` (LOCAL table)
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| song | TEXT NOT NULL | Joins `tuit_songs.song` |
| date_str | TEXT NOT NULL | ISO `YYYY-MM-DD` |
| venue_text | TEXT | `Venue — City, Country` as rendered; `''` not NULL |
| show_id | INTEGER | Joins `tuit_shows.show_id` |
| n_sources | INTEGER | Tapes circulating for that night; NULL when none |
| is_encore | INTEGER | From the row's `Encore` tag |
| note | TEXT | Lineup annotation, e.g. `Bob on electric keyboard` — not in the Olof parse |
| first_seen_at / last_seen_at | TIMESTAMP | Default CURRENT_TIMESTAMP |

Indexes: `idx_tuit_sperf_song(song)`, `idx_tuit_sperf_date(date_str)`, `idx_tuit_sperf_show(show_id)`.
UNIQUE(song, date_str, venue_text) — a song can be played twice on one date at two shows.

### `lb_master` — Unified per-LB status/integrity record (MASTER table)
The single source of truth for whether an LB number is public/private/missing/nonexistent;
reconciled from `entries`, `checksums`, `entry_files`, and `lb_missing` by `reconcile_lb_master()`.
Referenced throughout PROJECT.md (badges, NFT suffix logic, forum-guard).
| Column | Type | Notes |
|--------|------|-------|
| lb_number | INTEGER PK | LosslessBob number |
| lb_status | TEXT NOT NULL | `'public'`, `'private'`, `'missing'`, `'nonexistent'` |
| has_webpage | INTEGER NOT NULL | 1 if a detail page was ever scraped |
| has_checksums | INTEGER NOT NULL | 1 if any checksum row exists |
| has_attachments | INTEGER NOT NULL | 1 if any attachment file was downloaded |
| first_seen_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |
| last_status_at | TIMESTAMP | Last time `lb_status` changed |
| previous_status | TEXT | Prior `lb_status` value, for transition logging |
| manual_override | INTEGER NOT NULL | 1 if a curator has pinned `manual_status`. A pinned 'private' is released once the LB has a page on the site (page = public) |
| manual_status | TEXT | Curator-set status, wins over the reconciled value |
| manual_notes | TEXT | Curator note explaining the override |
| manual_set_by | TEXT | Who set the override |
| manual_set_at | TIMESTAMP | When the override was set |
| needs_review | INTEGER NOT NULL | 1 if reconciliation flagged an ambiguous case |
| public_no_checksums | INTEGER NOT NULL | 1 if `lb_status='public'` but no checksum rows exist |

Indexes: `idx_lb_master_status(lb_status)`, `idx_lb_master_override(manual_override) WHERE manual_override=1`,
`idx_lb_master_review(needs_review) WHERE needs_review=1`.

### `lb_status_history` — Per-LB status transition log (MASTER table)
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| lb_number | INTEGER NOT NULL | Entry that transitioned |
| old_status | TEXT | Previous `lb_status` |
| new_status | TEXT NOT NULL | New `lb_status` |
| changed_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |
| trigger_event | TEXT | What caused the transition (e.g. `'reconcile'`, `'import'`, `'manual'`) |

Index: `idx_lb_history_lb ON lb_status_history(lb_number, changed_at DESC)`.

### `lb_missing` — Confirmed non-existent LB entries (MASTER table)
Permanently records LB numbers that are allocated but never had (or permanently lost) a page on the LosslessBob site. Seeded with 36 known entries on first run. Entries in this table receive `lb_status='nonexistent'` in `lb_master` and are never scraped.
| Column | Type | Notes |
|--------|------|-------|
| lb_number | INTEGER PK | LB number confirmed to not exist |
| confirmed_date | TEXT | ISO date when confirmed |
| notes | TEXT | Free-text note |

### `lb_alias` — Curator-authored alias mappings (MASTER table)
| Column | Type | Notes |
|--------|------|-------|
| alias_lb | INTEGER PK | The secondary / duplicate LB number |
| canonical_lb | INTEGER NOT NULL | The authoritative LB number it maps to |
| relationship | TEXT NOT NULL | `'duplicate'`, `'supersedes'`, or `'see_also'` (default `'duplicate'`) |
| note | TEXT | Optional curator note |
| created_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |

CHECK constraint: `alias_lb != canonical_lb`. Chains are rewritten to max 1 hop on insert.
Index: `idx_lb_alias_canonical ON lb_alias(canonical_lb)`.

### `my_collection` — User's owned recordings (USER table)
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| lb_number | INTEGER NOT NULL UNIQUE | LosslessBob number, FK to `entries` |
| folder_name | TEXT NOT NULL | Folder name on disk |
| disk_path | TEXT NOT NULL | Absolute path to the folder |
| confirmed_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |
| notes | TEXT | Free-text user note |
| xref | INTEGER NOT NULL DEFAULT 0 | Copy-level fileset id this copy matched (0 = canonical), from the pipeline's `matched_xref` |

### `collection_meta` — Personal per-recording metadata (USER table)
| Column | Type | Notes |
|--------|------|-------|
| lb_number | INTEGER PK | FK to `my_collection(lb_number)`, cascades on delete |
| personal_rating | INTEGER | 1–5, CHECK constrained |
| listen_count | INTEGER | Defaults 0; incremented via `/api/collection/<lb>/listen` |
| last_listened | TIMESTAMP | Last listen timestamp |
| tags | TEXT | Free-text tags |

### `my_wishlist` — User's wanted-but-not-owned recordings (USER table)
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| lb_number | INTEGER NOT NULL UNIQUE | LosslessBob number, FK to `entries` |
| added_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |
| priority | INTEGER | 1–5, CHECK constrained, default 3 |
| notes | TEXT | Free-text user note |

Index: `idx_wishlist_lb ON my_wishlist(lb_number)`.

### `folder_lb_link` — User-saved folder→LB sticky links (USER table)
| Column | Type | Notes |
|--------|------|-------|
| folder_path | TEXT PK | Absolute path of the folder |
| lb_number | INTEGER NOT NULL | LB number the user pinned this folder to |
| linked_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |
| note | TEXT | Optional user note |
| xref | INTEGER NOT NULL DEFAULT 0 | Copy-level fileset id the folder matched (0 = canonical); refreshed on re-link |

Index: `idx_folder_link_lb ON folder_lb_link(lb_number)`.

### `pipeline_file_hash` — Pipeline per-file hash cache (USER table, TODO-205 P1)
| Column | Type | Notes |
|--------|------|-------|
| folder_path | TEXT PK part | Absolute folder path, forward-slash normalised |
| rel_path | TEXT PK part | Posix-style path relative to folder_path |
| size | INTEGER NOT NULL | os.stat st_size — validation column, not key |
| mtime | REAL NOT NULL | os.stat st_mtime — validation column, not key |
| md5 | TEXT | Full-file md5 hex (audio subset only; NULL otherwise) |
| ffp | TEXT | FLAC fingerprint hex (FLAC only; NULL otherwise) |
| sha256 | TEXT | Full-file sha256 hex — feeds filing's tree digest (every file) |
| hashed_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |

A read is a hit only when stored `(size, mtime)` match a fresh `os.stat` (rule R1).
Paths containing lone surrogates are never cached (SQLite TEXT can't bind them) and
are always hashed fresh. Design: `instructions/PIPELINE_STRUCTURAL_TIER_DESIGN.md` §2a.
Inert until structural-tier Phases 3/4 consult it.

### `pipeline_folder_state` — Pipeline per-folder step state (USER table, TODO-205 P7)
| Column | Type | Notes |
|--------|------|-------|
| folder_path | TEXT PK | Absolute folder path, forward-slash normalised |
| fingerprint | TEXT NOT NULL | Per-file stat-sweep aggregate (never the dir's own mtime) |
| verify_json / lookup_json / lbdir_json / rename_json / file_json | TEXT | Cached step verdict dicts as JSON; `file_json` is warm-start display only (P8: File is a live view) |
| steps_json | TEXT | JSON list of step names that have run |
| updated_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |

Index: `idx_pipeline_state_fp ON pipeline_folder_state(fingerprint)`. Cached verdicts
are valid only while the recomputed fingerprint matches (rules R2/R3, design §3).

### `lb_snapshot_history` — LB catalogue import history (USER table, TODO-305)
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK AUTOINCREMENT | |
| master_version / master_published_at | TEXT | Copied from the incoming manifest |
| imported_at | TIMESTAMP | ISO-8601 UTC stamp of the import |
| source | TEXT | `github` (installed release) or `file` (manual/local import) |
| entries_total / entries_held | INTEGER | `lb_master` rows after the import, and how many are in `my_collection` |
| entries_added | INTEGER | `entries_total` delta vs the previous history row (first import = its full size) |
| lb_status_changes | INTEGER | LBs whose `lb_status` moved in this import |
| status_counts_json / row_counts_json | TEXT | Post-import status histogram; rows written per master table |
| backup_path | TEXT | The `pre_master_import` backup taken before the swap |

Index: `idx_lb_snapshot_hist_at ON lb_snapshot_history(imported_at DESC)`. Written by
`db.import_master_db()` (best-effort — a bookkeeping failure never fails the import);
`meta` only holds the *current* `master_version`, so this is the only per-update diff.
Feeds `GET /api/lb/snapshots` and the `/lbdir/sync` screen.

### `bootleg_titles` — LBBCD catalog index (MASTER table)
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| lb_number | INTEGER NOT NULL | Canonical LB this bootleg maps to |
| title | TEXT | As displayed; empty string when blank on page |
| date_str | TEXT | Raw page date string, e.g. `"xx/xx/67"` |
| date_iso | TEXT | Best-effort ISO date (`YYYY-MM-DD`, `YYYY-MM`, or `YYYY`); NULL if unparseable |
| year | INTEGER | 4-digit year for fast filtering; NULL if wholly unknown |
| location | TEXT | |
| cd_count | INTEGER | 0 is valid (vinyl-only / unreleased) |
| lbbcd_id | INTEGER | e.g. 275 from `LBBCD-275.html`; NULL if no link |
| lbbcd_url | TEXT | Relative URL to the LBBCD detail page; NULL if no link |
| scraped_at | TIMESTAMP | |

Natural key for diffing: `(lb_number, title, date_str)`. Indexes: `idx_bootleg_lb`, `idx_bootleg_lbbcd` (partial WHERE lbbcd_id NOT NULL), `idx_bootleg_year`, `idx_bootleg_title COLLATE NOCASE`.

### `bootleg_scrapes` — Scrape audit log (MASTER table)
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| source_url | TEXT NOT NULL | |
| scraped_at | TIMESTAMP | |
| http_etag | TEXT | |
| http_last_modified | TEXT | |
| body_sha256 | TEXT | |
| rows_total | INTEGER | |
| rows_added | INTEGER | |
| rows_changed | INTEGER | |
| rows_removed | INTEGER | |
| status | TEXT NOT NULL | `success`, `no_change`, or `failed` |

### `dylan_performances` — Dylan performance location supplement (MASTER table)
Populated once at startup from `data/2026-05-22_Dylan_Performance_fixed.ods` via
`import_dylan_performances()` when the table is empty. Included in master-data export/import
so all users receive the same reference dataset when installing a master update. Linked to
`entries` by converting `entries.date_str` → ISO via `geocoder._entry_date_to_iso()`.
| Column | Type | Notes |
|--------|------|-------|
| event_id | TEXT PK | e.g. `'1962092201'` (YYYYMMDDNN) |
| date_str | TEXT | ISO date from ODS, e.g. `'1962-09-22'` |
| category | TEXT | `HOME`, `NET` (Never Ending Tour era, not "internet"), `MCONCERT`, `GUEST` (other artist's show), `SIDEMAN`, `RADIO`, etc. — see `_PERF_CATEGORY_MAP` in `db.py` for which map to `entries.lb_category` |
| city | TEXT | City name |
| state | TEXT | State/province code |
| country | TEXT | Country code (e.g. `USA`) |
| venue | TEXT | Venue name |
| imported_at | TIMESTAMP | When the row was loaded |

Indexes: `idx_perf_date`, `idx_perf_category`, `idx_perf_country`.
Queried via `GET /api/performances?lb=<n>` or `?date=YYYY-MM-DD`.

### `bobdylan_shows` / `bobdylan_setlist` — bobdylan.com official setlist data (MASTER tables)
One row per concert page on bobdylan.com/date/, joined to `entries`/`dylan_performances` on
`date_str`. Populated by `backend/bobdylan_scraper.py` (`POST /api/bobdylan/update`).

`bobdylan_shows`:
| Column | Type | Notes |
|--------|------|-------|
| bobdylan_url | TEXT PK | Source page URL |
| date_str | TEXT NOT NULL | ISO date, `YYYY-MM-DD` |
| venue | TEXT NOT NULL | Venue name |
| location | TEXT NOT NULL | City/state/country |
| notes | TEXT NOT NULL | Free-text page notes |
| scraped_at | TEXT | ISO timestamp of last scrape |

Index: `idx_bobdylan_shows_date ON bobdylan_shows(date_str)`.

`bobdylan_setlist` — ordered track list per show:
| Column | Type | Notes |
|--------|------|-------|
| bobdylan_url | TEXT NOT NULL | FK to `bobdylan_shows`, cascades on delete |
| position | INTEGER NOT NULL | Track order |
| track_name | TEXT NOT NULL | Song title |
| song_url | TEXT NOT NULL | bobdylan.com song page URL |

PK: `(bobdylan_url, position)`. Index: `idx_bobdylan_setlist_url`.

### `setlistfm_shows` / `setlistfm_setlist` — setlist.fm API data (MASTER tables)
One row per setlist fetched from the setlist.fm API, joined to `entries`/`bobdylan_shows` via
`date_str`. Populated by `backend/setlistfm.py` (`POST /api/setlistfm/update`).

`setlistfm_shows`:
| Column | Type | Notes |
|--------|------|-------|
| setlistfm_id | TEXT PK | setlist.fm setlist ID |
| date_str | TEXT NOT NULL | ISO date |
| tour_name | TEXT NOT NULL | Tour name, if known |
| venue_name | TEXT NOT NULL | Venue name |
| city | TEXT NOT NULL | City |
| country | TEXT NOT NULL | Country |
| info | TEXT NOT NULL | Free-text setlist.fm info field |
| setlistfm_url | TEXT NOT NULL | Public setlist.fm URL |
| city_lat | REAL | Venue city latitude (TODO-222) |
| city_lon | REAL | Venue city longitude (TODO-222) |
| city_state | TEXT NOT NULL | State/province code (TODO-222) |

Indexes: `idx_setlistfm_shows_date`, `idx_setlistfm_shows_tour`.

`setlistfm_setlist` — one row per song; `(set_index, position)` reconstructs set structure:
| Column | Type | Notes |
|--------|------|-------|
| setlistfm_id | TEXT NOT NULL | FK to `setlistfm_shows`, cascades on delete |
| set_index | INTEGER NOT NULL | Set number (main set = 0, encores follow) |
| set_name | TEXT NOT NULL | Set label (e.g. `'Encore'`) |
| is_encore | INTEGER NOT NULL | 1 if part of an encore set |
| position | INTEGER NOT NULL | Overall track order (PK component) |
| set_position | INTEGER NOT NULL | Position within this set |
| track_name | TEXT NOT NULL | Song title |
| info | TEXT NOT NULL | Free-text per-song info |
| is_cover | INTEGER NOT NULL | 1 if a cover song |
| cover_artist | TEXT NOT NULL | Original artist, if a cover |
| is_tape | INTEGER NOT NULL | 1 if noted as tape playback |

PK: `(setlistfm_id, position)`. Indexes: `idx_setlistfm_setlist_id`, `idx_setlistfm_setlist_track`.

### `recording_families` / `tapematch_family_meta` — TapeMatch family clustering (MASTER tables)
Synced from `tools/tapematch/observations.db` via `backend/tapematch_sync.py:sync_tapematch_families()`,
triggered manually via `POST /api/tapematch/sync` (not run at startup). Groups circulating LB#
recordings of the same show that are the same master tape transferred multiple times. Singletons
(family of one) are excluded — those recordings fall through to the no-families fallback. `fam_id`
is deterministic (`"{concert_date}#" + "-".join(sorted member lb_numbers)`), not tied to tapematch's
own run-scoped `family_id` integer, so re-syncs never silently repoint an existing `fam_id` at a
different recording set. See `instructions/design_handoff_unified_library/07-tapematch-backend-integration.md`.
| Column (`recording_families`) | Type | Notes |
|--------|------|-------|
| lb_number | INTEGER PK | |
| fam_id | TEXT NOT NULL | Deterministic, see above |
| concert_date | TEXT NOT NULL | ISO date |
| run_id | TEXT | tapematch run that produced this membership |
| imported_at | TIMESTAMP | |
The sync also joins two families when LB calls a pair the same and its `drift_scores` row (observations.db, written by
`tools/tapematch/drift_links.py`) clears the `drift_links` bars in config.yaml; with `join_silent` pairs LB says nothing about count too, from `silent_min_median` on and after the ones it names, but never two different confirmed tapers (on since 2026-12-31, TODO-388). With `split_by_crowd` (off by default, BUG-424) it also splits a family where a `drift_scores` pair has matching music but `crowd_share` below `split_max_crowd_share`: two microphones in one hall. LB calling the pair the same, a curator's `confirmed_same` or corr >= 0.5 overrules that.

| Column (`tapematch_family_meta`) | Type | Notes |
|--------|------|-------|
| fam_id | TEXT PK | |
| concert_date | TEXT NOT NULL | |
| label | TEXT | Auto-generated `"Family A"`/`"Family B"`/… by member_count desc |
| label_override | TEXT | Reserved for a future curator-naming UI; never touched by sync upserts |
| by | TEXT NOT NULL | `'ai'`, bumped to `'ai+lb'` if the LB page text corroborates the grouping |
| conf | REAL | Mean pairwise correlation within the family |
| note | TEXT | Unused (NULL) in this pass |
| member_count | INTEGER NOT NULL | |
| run_id | TEXT | |
| review_flag | INTEGER NOT NULL DEFAULT 0 | Set when the run's `analysis.md` verdict line reads "needs review"; applies to every family on that `concert_date` (the verdict judges the whole show, not one family) |
| review_reason | TEXT | Short reason text parsed from the verdict line, if present |
| auto_triage | TEXT | `'clear'` / `'attention'` — `backend/tapematch_autoflag.py`'s machine verdict, computed from `observations.db` for **every** date including the ~54% with no `analysis.md`. Also per-`concert_date`. Deliberately separate from `review_flag`: that means a human read the prose, this is a ~0.19-precision prioritisation hint whose value is the inverse (97.4% of `'clear'` dates were human-judged clean) |
| auto_triage_reasons | TEXT | JSON array of fired rule names (`[]` when clear) |
| calibration_hash | TEXT | TODO-333: which tapematch calibration produced this family, carried through from `observations.db` `runs.calibration_hash` (see `tools/tapematch/tapematch/calibration.py` — a stable hash of the verdict-relevant config subset, normalised so a key added later at its existing default is not a new era). NULL means unknown provenance, **not** current. Report: `tools/tapematch/calibration_eras.py` |
| imported_at | TIMESTAMP | |

Exposed flat (no clustering logic client-side) via `GET /api/tapematch/families` →
`[{lb_number, fam_id, fam_label, fam_conf, fam_by, concert_date, fam_needs_review, fam_review_reason}]`,
merged client-side by `lb_number` rather than joined into `/api/search`.

Sync trigger: manual only, two equivalent entry points — `POST /api/tapematch/sync` (needs the
Flask backend up) or `.venv/bin/python3 -m backend.tapematch_sync` (standalone CLI, no backend
needed). The latter is wired as the final step of the `/tapematch-batch` skill
(`.claude/commands/tapematch-batch.md`), run once a batch of analysis write-ups is done.

Quality-score corroboration (TODO-210a): during family sync, a family whose members include a
same-scan pair with `|Δabs_score| ≤ 0.5` and the same grade letter gets a one-time
`conf + 0.05` bump (clamped to 1.0). Feature-detected — DBs without Concert Ranker's
`abs_score`/`abs_grade` columns skip it silently.

Duplicate-encode leads (TODO-210b): `GET /api/tapematch/dup_encodes` (or
`python -m backend.tapematch_sync --dup-encodes`) lists same-date pairs whose
`quality_recording_metrics.metric_json` is byte-identical within one scan_id — near-certain
split-only duplicates. Read-only curation signal, never auto-merged; no GUI yet (TODO-215).

### `quality_scans` / `quality_recording_metrics` / `quality_recording_scores` — Concert Ranker (USER tables)
Audio-quality analysis of the user's own copies, produced by the `concert_ranker/` package. USER-tier
(in `USER_TABLES`, never shipped in master). The RAW aggregated metrics (`metric_json`) are stored
**separately** from the derived scores so re-banding/re-ranking (`concert_ranker rerank`) never needs an
audio rescan — the "scan once, store RAW metrics" guarantee. Created by `init_db()`.
| Column (`quality_scans`) | Type | Notes |
|--------|------|-------|
| scan_id | INTEGER PK | Auto-increment; one row per scan run |
| started_at | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP |
| config_json | TEXT | Thresholds/weights used, for reproducibility |
| notes | TEXT | Free-text |
| extraction_key | TEXT | Hash of the extraction-relevant config only (`config.extraction_fingerprint()`, i.e. everything except `SCORING_ONLY_FIELDS` = polarity/family weights). Scans sharing a key hold interchangeable measurements: a backlog run appends to the richest one and adopts its siblings' rows (`repo.adopt_metrics`) instead of re-measuring, so a scoring-only config change costs a rerank, not a corpus re-scan (TODO-311) |

| Column (`quality_recording_metrics`) | Type | Notes |
|--------|------|-------|
| lb_number | INTEGER | PK part; FK → entries |
| scan_id | INTEGER | PK part; FK → quality_scans |
| source_class | TEXT | SBD/AUD/FM/UNKNOWN (derived at scan time) |
| metric_json | TEXT NOT NULL | RAW aggregated metric dict (`{"_v","metrics","tracks",…}`) |
| completeness | REAL | Sibling-relative; filled at rank time (NULL at scan time) |
| duration_sec | REAL | Absolute recording length |
| scored_at | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP |

PK `(lb_number, scan_id)`; index `idx_quality_metrics_scan`.

| Column (`quality_recording_scores`) | Type | Notes |
|--------|------|-------|
| lb_number | INTEGER | PK part; FK → entries |
| scan_id | INTEGER | PK part |
| family_id | INTEGER | Dense per-scan id into `recording_families.fam_id`; NULL if ungrouped |
| final_score | REAL | Fused score; NULL if vetoed |
| rank_in_family | INTEGER | 1 = best transfer of the show; NULL if vetoed/standalone-singleton |
| vetoed | INTEGER | 1 = hard-disqualified (lossy/etc.), excluded from ranking |
| verdict_text | TEXT | `explain_recording()` human-readable verdict |

PK `(lb_number, scan_id)`; indexes `idx_quality_scores_scan`, `idx_quality_scores_family`. Rewritten
wholesale on every rerank (derived data — recomputable from `quality_recording_metrics`).

### `entry_lineage` — Per-LB parsed lineage signals (USER table)
Structured lineage metadata extracted from `entries.description` for use by the recording-family
clustering / learning phase. Never exported in master data. Populated by `tools/parse_lineage.py`.
Exposed via GET `/api/lineage/<lb>`.
| Column | Type | Notes |
|--------|------|-------|
| lb_number | INTEGER PK | LosslessBob entry number |
| taper_name | TEXT | From `extract_taper_and_source()` |
| source_chain | TEXT | From `extract_taper_and_source()` |
| taper_normalised | TEXT | Lowercase, punctuation-stripped taper_name (e.g. "j smith") |
| mentions_lb | TEXT | JSON: `[[lb_number, snippet], ...]` — all LB refs found in description |
| same_as_lb | TEXT | JSON: `[lb_number, ...]` — LB numbers claimed as same source |
| derived_from_lb | TEXT | JSON: `[lb_number, ...]` — LB numbers this was derived from |
| better_than_lb | TEXT | JSON: `[lb_number, ...]` — LB numbers this supersedes |
| parse_confidence | TEXT | `'high'` / `'medium'` / `'low'` / `'none'` |
| parsed_at | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP |
| source_text_hash | TEXT | SHA256 of `entries.description` at parse time (skip-guard) |

Index: `idx_lineage_taper_norm ON entry_lineage(taper_normalised) WHERE taper_normalised IS NOT NULL`.

`parse_confidence` rules: `high` = explicit `Taper:` label + source_chain both found;
`medium` = one of the two found; `low` = only heuristic-path taper match, no chain; `none` = both NULL.

### `taper_attributions` — Derived per-LB taper designations (USER table)
Recomputed wholesale by `tools/attribute_tapers.py` (engine in `backend/taper_attribution.py`)
from `entry_lineage` / `recording_families` / `taper_confirmations`. Never exported in master
data — curator decisions live in the MASTER-tier `taper_confirmations` table instead (finding F2,
`instructions/SPEC_INTEGRATION_NOTES.md`), so a master import can never clobber locally-computed
propagation.
| Column | Type | Notes |
|--------|------|-------|
| lb_number | INTEGER PK | LosslessBob entry number |
| taper_normalised | TEXT NOT NULL | Canonical key into `_KNOWN_TAPER_ALIASES` values |
| confidence | TEXT NOT NULL | `'confirmed'` / `'propagated'` / `'inferred'` |
| evidence_json | TEXT NOT NULL | JSON list of evidence records `{kind, detail, ...}` |
| conflict | INTEGER DEFAULT 0 | 1 = contradictory evidence, needs curator review |
| confirmed_at | TIMESTAMP | Set only for rows sourced from `taper_confirmations` |
| computed_at | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP |

Indexes: `idx_taper_attr_name(taper_normalised)`, `idx_taper_attr_conf(confidence)`.

### `bobtalk_locations` — Located Olof bobtalk quotes (USER table, TODO-303)
Written by `tools/bobtalk_locate.py` via `backend/bobtalk.py`. Stores a **reference, never a
transcript**: the words already live in `olof_events.bobtalk`, so a row is a timestamp plus the
quote's index into `bobtalk.parse_bobtalk(block)`, joined back at read time — edits to Olof's text
flow through, and a re-locate with a better model replaces a recording's rows rather than appending.
Confidence is decided by SEPARATION, not magnitude: a match must clear `MIN_DICE` 0.30 *and* beat
the runner-up window by `MIN_RATIO` 2.0. A non-confident match degrades to "no play button" rather
than to a button that jumps to the wrong moment.
| Column | Type | Notes |
|--------|------|-------|
| lb_number | INTEGER | Recording searched (PK part 1) |
| event_id | INTEGER | `olof_events.event_id` supplying the text (PK part 2) |
| quote_index | INTEGER | Index into `parse_bobtalk(block)` (PK part 3) |
| t_start | REAL NOT NULL | Source-local seconds, an offset into `ingest.list_tracks` order |
| dice | REAL NOT NULL | Best window's Dice overlap |
| runner_up | REAL NOT NULL | Second-best window's Dice — the separation denominator |
| confident | INTEGER NOT NULL | 1 = clears both `MIN_DICE` and `MIN_RATIO` |
| model | TEXT | ASR model that produced the decode, for provenance |
| located_at | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP |

Index: `idx_bobtalk_loc_lb(lb_number)`.

### `bobtalk_decode_runs` / `bobtalk_decode_windows` — ASR decode cache (`data/bobtalk_decodes.db`)
**Not in `losslessbob.db`.** Derived, discardable data in its own file (the `fingerprints.db`
precedent) so it can be deleted wholesale once the locate thresholds settle, without touching the
main DB or its backups. Managed by `backend/bobtalk_decodes.py`; see it for the full rationale.
Keeps the decoded window TEXT so re-scoring costs no CPU (`--rescore`: 0.3 s vs 67 s per recording).
Both tables key on `(lb_number, model, compute_type, pre_sec, post_sec)` — changing a threshold or
`content_tokens` re-scores from cache, while changing the model, quantisation or window geometry
misses and re-decodes, because those genuinely change what was heard. `device` is recorded but
deliberately NOT part of the key, so a CPU and a GPU pass at the same quantisation share an entry.
Sizing: ~10 KB per recording, so a full 3,275-recording corpus run is ~30-50 MB.

Two reads are refused as misses rather than served (BUG-314): a run row whose `n_windows` disagrees
with the stored windows (a decode killed halfway is not a complete one), and an entry whose every
window is textless (a dead decoder, not a silent tape — `asr.transcribe_gaps` swallows per-window
failures, so a missing cuBLAS library produces exactly that shape).
| Column (`bobtalk_decode_windows`) | Type | Notes |
|--------|------|-------|
| lb_number, model, compute_type, pre_sec, post_sec | | Cache key |
| window_index | INTEGER | Position in the recording's boundary sequence (PK part 6) |
| t_start / t_end | REAL NOT NULL | Window bounds, source-local seconds |
| text | TEXT NOT NULL | Raw decoded text, stored **un-tokenised** so a tokenizer change re-scores free |

`bobtalk_decode_runs` carries the same key minus `window_index`, plus `n_windows`, `audio_sec`,
`decode_sec`, `device`, `decoded_at`. Index: `idx_bobtalk_dec_lb(lb_number)`.

### `listening_choices` — Which copy of one tape sounded better (USER table)
Answers from the `/listen/` page, one row per pair: `lb_a` < `lb_b` (PK), `concert_date`,
`preferred_lb` (NULL = no audible difference), `note`, `decided_at`. Access: `backend/db/listening.py`.
Stored only; `show_picks` does not read it yet.

### `listening_verdicts` — Same tape or not, by ear (USER table)
Answers from a `/listen/<name>/` page, one row per pair: `lb_a` < `lb_b` (PK), `concert_date`,
`verdict` (`same` / `different` / `unsure`), `note`, `decided_at`. Access: `backend/db/listening.py`.
Stored only; the families do not read it.

### `show_picks` — Derived per-date "best of" ranking (USER table)
Recomputed wholesale by `tools/compute_show_picks.py` (scoring in `concert_ranker/picks.py`)
from `entries.rating`, `curated_lists`, `entry_lineage`, `quality_recording_scores`, and (if
present) `taper_attributions`. Never exported in master data. Scoring model:
`instructions/FABLE_UNIFIED_RANKING.md` §3/§4.
| Column | Type | Notes |
|--------|------|-------|
| concert_date | TEXT NOT NULL | PK part 1 — raw LB-site format `M/D/YY`, may contain `xx` components |
| lb_number | INTEGER NOT NULL | PK part 2 |
| pick_score | REAL NOT NULL | Comparable within a date only |
| pick_rank | INTEGER NOT NULL | 1 = recommended for the date |
| evidence_json | TEXT NOT NULL | Ordered list of `{kind, detail, points}` |
| concert_date_iso | TEXT | `YYYY-MM-DD` parsed from `concert_date` (two-digit-year pivot 30); NULL when any component is `xx` (LISTENING §9) |
| computed_at | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP |
| event_id | INTEGER | PK part 3 (C32d) — `olof_events` show ranked; two-show days rank each show separately, an unassigned source ranks in both; NULL when the date has no Olof event. Older DBs are rebuilt once by an `init_db` migration |

### `boblinks_pages` — Bob Links per-show page index (C32f)
Filled by `tools/import_boblinks_index.py --apply` (crawls boblinks.com tour guides, verifies
each page); `backend.dossier._build_xref` links a date's Bob Links page only when a row exists.
| Column | Type | Notes |
|--------|------|-------|
| date_iso | TEXT | PK — `YYYY-MM-DD` |
| url | TEXT NOT NULL | Verified per-show page (e.g. `https://boblinks.com/032910s.html`) |
| found_at | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP |

Indexes: `idx_show_picks_lb(lb_number)`, `idx_show_picks_date_iso(concert_date_iso)`.

### `song_canonical` / `song_performances` — Song-centric index (USER tables, TODO-230)
LISTENING §3, olof_songs spine. `song_canonical(alias_norm PK, canonical, source 'auto'|'curator',
updated_at)` — normalised-alias → display-spelling map, auto-seeded from `olof_songs.song_title`
norm-groups (most frequent raw spelling wins); curator rows are sticky against re-seeding.
`song_performances(event_id+position PK, song_norm, song_canonical, concert_date_iso, is_encore,
take_status, event_type, computed_at)` — derived wholesale (guarded DELETE+reinsert) from
`olof_songs JOIN olof_events` by `backend/song_index.py` (`tools/compute_song_performances.py`
CLI; 4th step of `/api/derived/recompute`). Normalisation: NFKD/casefold/apostrophe-unify/
punct→space/ws-collapse. Both USER-tier — never in master export (rebuilt from local olof_*).
Indexes: `idx_song_perf_norm(song_norm)`, `idx_song_perf_date(concert_date_iso)`.

### `setlist_fingerprint_suggestions` — Setlist fingerprinting review queue (USER table, TODO-225)
Curator suggestions only, never auto-applied. `(lb_number+rank PK, event_id, score, matched_count,
entry_song_count, olof_song_count, matches_json, missing_json, status 'pending'|'dismissed',
computed_at)`. `backend/setlist_fingerprint.py:run_fingerprint_scan()` scores every candidate
entry's folder tracklist (`entries.setlist`) against every `olof_songs` setlist and keeps the top
3 by score. Candidates = entries with no clean parseable date or a location parked in
`location_geocoded.source='skipped_not_concert'` (TODO-221) — the unknown/junk-metadata tail
only, not bulk re-dating. Scoring blends entry_coverage (0.5), order_score via longest-increasing-
subsequence of matched positions (0.3), and olof_coverage (0.2); matching reuses
`db.normalize_title_for_match`/`db.titles_match` (same containment-tolerant rule as
`compare_olof_setlist`). Wholesale-replaced per scan but `status` is preserved per (lb_number,
event_id) so a curator's dismiss survives a rescan. USER-tier — never in master export.
Indexes: `idx_fp_suggest_status(status)`, `idx_fp_suggest_event(event_id)`.

### `tapematch_pairs` — Per-date pairwise similarity (USER table)
Slim mirror of `tools/tapematch/observations.db` `pairs`, synced by
`backend/tapematch_sync.py:sync_tapematch_pairs()` (chained after the families sync in both
`POST /api/tapematch/sync` and the standalone CLI). Same latest-complete-run-per-date rule as
`recording_families`; wholesale replaced per `concert_date` so a date's rows never blend two
runs. Never exported in master data. Feeds the TapeMatch screen's similarity matrix
(LISTENING §1, `instructions/FABLE_LISTENING_INSIGHT_IDEAS.md`).
| Column | Type | Notes |
|--------|------|-------|
| concert_date | TEXT NOT NULL | PK part 1 (YYYY-MM-DD) |
| lb_a | INTEGER NOT NULL | PK part 2; always lb_a < lb_b (normalised on sync) |
| lb_b | INTEGER NOT NULL | PK part 3 |
| corr | REAL | Residual cross-correlation (0–1) |
| emb_score | REAL | Pretrained-embedding cosine similarity |
| fp_score | REAL | Fingerprint match score |
| same_family | INTEGER NOT NULL | 1 = tapematch_verdict was `same_family` |
| similarity_pct | INTEGER | 0–100 banded blend (`similarity_pct()`, breakpoints 2026-07-10); NULL = not comparable |
| run_id | TEXT | tapematch run the row came from |
| imported_at | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP |

Index: `idx_tapematch_pairs_date(concert_date)`.

### `tapematch_date_curation` — Curator sign-off per date (USER table)
Written by `POST /api/tapematch/dates/accept` (the curation screen's §3 `Accept families`),
read back as the `curated` state on `GET /api/tapematch/dates` — the triage rail's fourth
status, which wins over conflict/review because it is the curator's own terminal verdict.
One row per date, replaced on re-accept. Never exported in master data.

Deliberately in the app DB and not in `tools/tapematch/observations.db` alongside the
pair-level `human_judgment` it summarises: nothing in the tapematch pipeline reads an accept,
and observations.db is write-locked for hours by the nightly analysis runs, so an accept
stored there could fail purely because a batch was mid-flight. The route still *reads*
observations.db (read-only) to resolve the run and take the two provenance counts.
| Column | Type | Notes |
|--------|------|-------|
| concert_date | TEXT PK | YYYY-MM-DD |
| run_id | TEXT | Run accepted (a rerun can move it) |
| accepted_at | TEXT NOT NULL | ISO-8601 UTC |
| n_judged | INTEGER | Pairs with a `human_judgment` at accept time (provenance snapshot; the live count is always recomputed from the pairs) |
| n_families | INTEGER | `runs.n_families` for the accepted run |
| note | TEXT | Optional free text |

### `lb_problems` — Known problems with specific LB entries (MASTER table)
Curator-authored table for flagging LB entries with known issues (bad checksums,
incomplete torrent, corrupt files, mislabelled metadata, etc.). Included in master-data export.
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| lb_number | INTEGER NOT NULL | FK → lb_master.lb_number |
| notes | TEXT NOT NULL | Free-text description of the problem |
| added | TEXT NOT NULL | ISO date (YYYY-MM-DD) the note was added |

Index: `idx_lb_problems_lb ON lb_problems(lb_number)`.
Managed via `GET/POST /api/lb_problems` and `PUT/DELETE /api/lb_problems/<id>`.

### `checksum_disputes` — checksums that disagree with their own provenance (TODO-296/300, MASTER table)
Findings from `backend/checksum_provenance.py`: places where the checksum an uploader
published for a file (read from the mirrored attachments in `data/site/files/`)
disagrees with a reference. Distinct from a user's local file mismatching the DB — here
one of the site's own reference values is suspect.

Each source is judged against **two** references, recorded as separate rows keyed by
`reference_kind`, because they answer different questions:
- `db` — the `checksums` table: *is the value user lookups are scored against wrong?*
- `lbdir` — the LB's own `lbdir-*` manifest. Jeff generates those from the folder
  **after** downloading it (he does not transcribe the uploader's values), so this asks
  *did Jeff receive the fileset exactly as the uploader published it?* A disagreement
  means the bytes that reached him are not the bytes the uploader hashed.

| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| lb_number | INTEGER NOT NULL | Entry the disputed checksum belongs to |
| filename | TEXT NOT NULL | As the reference records it (may carry a `Disc 1\` prefix) |
| chk_type | TEXT NOT NULL | `m` / `f` / `s` |
| reference_kind | TEXT NOT NULL | `db` \| `lbdir` — what the source was compared against |
| reference_checksum | TEXT NOT NULL | What that reference holds |
| reference_file | TEXT | lbdir attachment name; NULL when `reference_kind='db'` |
| source_checksum | TEXT NOT NULL | What the uploader's file holds |
| source_file | TEXT NOT NULL | `LBF-*` attachment basename the source value came from |
| source_kind | TEXT NOT NULL | `lbdir` \| `uploader` (mirrored attachment) \| `collection` (uploader sidecar read from a `my_collection` folder — checksums shipped inside the torrent that were never attached to the site; `lb checksum-audit --include-collection`) |
| source_scope | TEXT NOT NULL | `self` (this LB's own manifest) \| `xref` (another LB's identical fileset) |
| source_suspect | INTEGER NOT NULL | 1 when the source filename says its values are the discarded ones (`…bad.md5.txt`) |
| displaced_to | TEXT | Reference filename that holds the source's value under another track name (same audio, renumbered) |
| kind | TEXT NOT NULL | `isolated_mismatch` (agrees on ≥3 rows, disagrees on ≤25% → a per-file fault) \| `set_divergence` (whole set differs → different version, informational) |
| confidence | TEXT NOT NULL | `high` (self, non-suspect source) \| `medium` (xref/suspect source) \| `low` (set divergence) |
| rows_agree / rows_disagree | INTEGER NOT NULL | Agreement counts for the source file that produced the row |
| status | TEXT NOT NULL | `open` \| `confirmed` \| `dismissed` \| `reference_ok` (LB is right; lookups still explain it) \| `alternate` (same audio: lookups accept the uploader's MD5 as LB's track) — survives re-running the audit |
| note | TEXT | Curator rationale |
| detected_at | TIMESTAMP | First detection |

`UNIQUE(lb_number, filename, chk_type, source_checksum, source_file, reference_kind)`;
indexes on `lb_number`, `source_checksum`, `(status, confidence)`. `ensure_schema()`
drops a pre-`reference_kind` table rather than migrating it — every row is derived data
the audit regenerates in ~30s.

Populated by `lb checksum-audit`; read via `GET /api/checksum-disputes`, triaged via
`PUT /api/checksum-disputes/<id>`. `lookup_checksums()` uses the `source_checksum`
index to annotate a NOT FOUND, filtered to `reference_kind='db'` — only the DB is what
the lookup scored against. `tools/checksum_dispute_report.py` renders the isolated
mismatches as a standalone HTML report, pairing the two references per track to derive
which party is at fault: `db_error` (only the DB differs), `audio_differs` (DB+lbdir
agree against the uploader and the FFP moved → different/damaged audio), `retag` (same
shape but MD5-only with an agreeing FFP → identical audio, rewritten container),
`receipt_unknown` (MD5-only, no FFP to decide), `lbdir_only`.

### `curated_lists` / `curated_list_entries` — Curator "best of" picks (TODO-181, MASTER tables)
Named lists of curator-picked best LB recordings (e.g. carbonbit, 10haaf), imported via
`tools/import_curated_lists.py` from `data/lists/`. Routes: `GET/POST /api/curated_lists`,
`DELETE /api/curated_lists/<name>` (POST/DELETE curator-gated). Surfaced as performance-lens
filter views + badges on the Library screen (TODO-181/186, closed 2026-07-09).
| Column (`curated_lists`) | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| name | TEXT NOT NULL UNIQUE | Slug, e.g. `'carbonbit'`, `'10haaf'` |
| label | TEXT NOT NULL | Display name, e.g. `"carbonbit's picks"` |
| source | TEXT NOT NULL | Free-text note on the source file(s) |
| created_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |

| Column (`curated_list_entries`) | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| list_id | INTEGER NOT NULL | FK → curated_lists.id |
| lb_number | INTEGER NOT NULL | |
| note | TEXT NOT NULL | Free-text context (e.g. carbonbit's date/venue line); empty for 10haaf |
| added_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |

UNIQUE `(list_id, lb_number)` — a date can have multiple LB picks (multiple rows, same list_id),
but re-running the import is idempotent. Indexes: `idx_curated_entries_lb`, `idx_curated_entries_list`.

### `taper_confirmations` — Curator taper attribution decisions (MASTER table)
Sticky curator confirm/reject decisions on taper attribution, exported in master data (finding
F2, `instructions/SPEC_INTEGRATION_NOTES.md`). `tools/attribute_tapers.py` reads it first on
every recompute: `'confirm'` rows seed a sticky confirmed-tier attribution; `'reject'` rows
suppress that pair from output. Phase 1 ships schema + recompute support only — the
confirm/reject curator API lands in TAPER phase 2.
| Column | Type | Notes |
|--------|------|-------|
| lb_number | INTEGER PK | LosslessBob entry number |
| taper_normalised | TEXT NOT NULL | Canonical key into `_KNOWN_TAPER_ALIASES` values |
| action | TEXT NOT NULL | `'confirm'` / `'reject'` / `'unresolved'` (convention only, no CHECK) |
| decided_at | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP |

### `lineage_edge_rejects` — Curator vetoes of lineage edges (TODO-234 E)
`(lb_a, lb_b) PK` (stored lb_a < lb_b), `note`, `decided_at`. `entry_lineage` is re-parsed from LB
text, so a wrong same_as/derived_from edge can't be deleted there; `taper_attribution._drop_rejected_edges`
removes these pairs from both adjacencies on every recompute. Local-only (not in the master export).

### `taper_decision_log` — Taper decision audit trail (USER table, TODO-312)
Append-only history behind the `/taper-review` curation console. The decisions themselves live in
the MASTER-tier `taper_confirmations` above; this is the local record of how they got there, so it
is USER-tier and never exported. Every write goes through
`backend.taper_attribution.{confirm,reject,mark_unresolved,revert_decision}`, which call
`_log_decision()` *inside* the same transaction and before the `taper_confirmations` upsert — that
ordering is what captures `prev_action`/`prev_taper`, and that pair is what makes a decision
revertible without a full recompute. Logging in the engine rather than the route means CLI callers
(`tools/attribute_tapers.py`) are recorded too.
Reverting to a NULL `prev_action` (undoing a first-ever decision) deletes both the
`taper_confirmations` row and the derived `taper_attributions` row — the undone decision had already
rewritten the latter, so leaving it would claim curator approval that no longer exists. The API
returns `needs_recompute: true` for that case.
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | AUTOINCREMENT |
| lb_number | INTEGER NOT NULL | LosslessBob entry number |
| action | TEXT NOT NULL | `'confirm'` / `'reject'` / `'unresolved'` / `'revert'` |
| taper_normalised | TEXT | Taper the decision applies to (NULL if none resolved) |
| prev_action | TEXT | `taper_confirmations.action` before this write; NULL = no prior decision |
| prev_taper | TEXT | `taper_confirmations.taper_normalised` before this write |
| source | TEXT NOT NULL | `'ui'` / `'bulk'` / `'cli'` / `'revert'` (DEFAULT `'ui'`) |
| note | TEXT | Optional free-text curator note |
| decided_at | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP |

Index: `idx_taper_declog_lb (lb_number, id DESC)`.

### `user_taper_flags` — Curator not-a-taper overrides (USER table, TODO-313)
Overrides on top of `backend.db._NOT_TAPER`, which is a code-level frozenset and therefore
un-editable from the UI. USER-tier, never exported. Rows key on a **canonical** taper name, not an
alias key. `'not_taper'` excludes a canonical from `_TAPER_UNIVERSE` — the name stays a
`_KNOWN_TAPER_ALIASES` value so the parser still collapses its spellings to one token, but the
attribution engine never seeds it as a candidate (the dolphinsmile/lk/jtt call: curator or
transferer, not taper). `'is_taper'` is the inverse, re-admitting a canonical the shipped
`_NOT_TAPER` excludes. Applied in `reload_taper_aliases` **after** the `_NOT_TAPER` subtraction, so
an explicit local call always beats the shipped default. Existing `taper_attributions` rows are
unaffected until the next recompute.
| Column | Type | Notes |
|--------|------|-------|
| canonical | TEXT PK | Canonical taper name (lowercased) |
| action | TEXT NOT NULL | `'not_taper'` / `'is_taper'` (CHECK-constrained) |
| note | TEXT | Optional free-text provenance note |
| created_at / updated_at | TEXT | DEFAULT CURRENT_TIMESTAMP |

### `scrape_sessions` — Crawler session log (MASTER table)
One row per site-crawler run started via POST /api/crawler/start.
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| started_at | TIMESTAMP | Session start time (DEFAULT CURRENT_TIMESTAMP) |
| finished_at | TIMESTAMP | Session end time |
| scope | TEXT | `'full'`, `'incremental'`, etc. |
| start_url | TEXT | Entry-point URL for this session |
| pages_fetched | INTEGER | HTTP 200 responses (new/changed body saved) |
| pages_304 | INTEGER | HTTP 304 (unchanged) responses |
| pages_skipped | INTEGER | Skipped by robots.txt or duplicate |
| pages_failed | INTEGER | Network errors or non-200/304 responses |
| files_fetched | INTEGER | Attachment files downloaded |
| status | TEXT | `'running'`, `'done'`, `'stopped'`, `'error'` |
| notes | TEXT | Optional freeform notes |

### `refresh_step_runs` — Pipeline step run log (USER table, TODO-306 P2)
One row per completed run of a wrapped `refresh.STEPS` step (`olof_fetch`, `bobserve_fetch`,
`ranker_scan`, `ranker_rerank`, plus the four `/api/derived/recompute` steps). One insert at
completion, not a start/finish pair — "currently running" is covered by `activity.snapshot()`;
avoids orphan `running` rows after a crash. Written via `db.record_step_run()`.
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| step_id | TEXT NOT NULL | `refresh.STEPS` step_id |
| started_at | TIMESTAMP NOT NULL | `'YYYY-MM-DD HH:MM:SS'` naive local |
| finished_at | TIMESTAMP | Same format |
| status | TEXT NOT NULL | `'running'`/`'ok'`/`'noop'`/`'stopped'`/`'error'` (only completed rows are ever written, so `'running'` never actually appears) |
| trigger_source | TEXT | `'route'` / `'cli'` / `'cron'` |
| counters_json | TEXT | Worker summary dict, verbatim JSON |
| notes | TEXT | Optional free-text note (e.g. a version-change reason) |

### `refresh_chain_runs` — Pipeline chain run log (USER table, TODO-306 P3)
One row per completed `backend.refresh_exec.run_chain_claimed()` run (a chain, not a single
step — `steps_json` freezes the whole plan). Never exported in master data. Written via
`db.record_chain_run()`.
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| scope_kind | TEXT NOT NULL | `'step'` / `'trigger'` — what the chain was seeded from |
| scope_value | TEXT NOT NULL | The step_id or trigger (e.g. `'T1'`) that seeded the plan |
| started_at | TIMESTAMP NOT NULL | `'YYYY-MM-DD HH:MM:SS'` naive local |
| finished_at | TIMESTAMP | Same format |
| status | TEXT NOT NULL | `'ok'` / `'partial'` / `'stopped'` / `'error'` |
| steps_json | TEXT | The frozen plan plus per-step outcome, verbatim JSON |
| notes | TEXT | Optional free-text note |

### `site_inventory` — Per-URL crawl state (MASTER table)
One row per unique URL discovered or fetched by the site crawler.
| Column | Type | Notes |
|--------|------|-------|
| url | TEXT PK | Absolute URL |
| status | TEXT | `'pending'`, `'downloaded'`, `'not_found'`, `'failed'`, `'skipped'` |
| relative_path | TEXT | Path relative to `data/site/`, e.g. `detail/LB-00001.html` |
| content_type | TEXT | MIME type from response header |
| size_bytes | INTEGER | Body size in bytes |
| http_status | INTEGER | Last HTTP status code received |
| last_fetched_at | TIMESTAMP | When the body was last saved |
| last_checked_at | TIMESTAMP | When the URL was last checked (including 304 hits) |
| last_modified | TEXT | `Last-Modified` header from last fetch |
| body_sha256 | TEXT | SHA-256 of the **raw HTTP body**. HTML is saved link-rewritten, so this never matches the file on disk for HTML; it does for verbatim (non-HTML) files |
| local_sha256 | TEXT | SHA-256 of the file **as saved on disk** — the mirror-integrity baseline used by `tools/verify_site_mirror.py` (TODO-265 B1) |
| discovered_by | TEXT | URL of the page that linked here, or `'start'` |
| session_id | INTEGER | FK → `scrape_sessions.id` of last session that touched this row |

Indexes: `idx_inventory_status`, `idx_inventory_session`.

### `olof_pages` / `olof_events` / `olof_songs` — Olof Björner mirror + parsed events (TODO-162, local-only)
Spec: `instructions/FABLE_OLOF_FILES.md` §4 (authoritative column list). `olof_pages` = one row
per mirrored page (filename PK, url, corpus `'dsn'`/`'chronicle'`/`'bobserve'`, segment_title,
year, sha256, fetched_at, parsed_at, parse_status, event_count); DSN/chronicle pages live
verbatim in `data/olof/pages/` via `backend/olof_fetcher.py`, bobserve setlist pages in
`data/olof/bobserve_pages/` via `backend/bobserve_fetcher.py`. `olof_events` = one row per
event (event_id PK = DSN number `source='dsn'`, `year*1000+seq` `source='chronicle_appendix'`,
or `9_000_000 + bobserve event id` `source='bobserve'` — three disjoint ranges, no collision;
date_str ISO + raw, venue/city/region/country split fields, event_type
`concert|session|rehearsal|broadcast|interview|other` (bobserve also emits richer compound
labels like `concert - outlaw music festival` verbatim), tour_name, NET/year concert numbers,
lineup, recording kind/mins, notes, bobtalk, releases_raw, references_raw, raw_text safety net;
plus, for the show-dossier redesign (TODO-342 Phase 1, added by `init_db`'s idempotent
migration): `rotation_new` / `rotation_pct` / `tour_new_count` INTEGER from Olof's "N new songs
(P%) compared to previous concert. N new songs for this tour" line, and `venue_history_raw` TEXT
for the "Other/Previous Bob Dylan concerts in X:" date/venue lists moved out of the section
text — NULL / '' on bobserve rows)
`bobserve_event_index` = bobserve.com eventsperiod rows for every year (event_id PK = bobserve
`?event=` id, date_str, location, venue, event_type Concert/Soundcheck/TV/…, indexed_at), filled
by `bobserve_fetcher.py --index-only`; feeds the dossier's bobserve setlist deep link
(`dossier._bobserve_index_event_id`) for pre-2022 shows.
via `backend/olof_parser.py` (DSN) / `backend/bobserve_parser.py` (2022+). `olof_songs` = one
row per performed song / studio take (event_id+position PK, song_title, credits, is_encore,
take_number, take_status, annotations, released_on, subtitle — a parenthetical alternate title,
not a credit (TODO-342 P1e); annotation/release position-ranges
resolved per song for DSN — a released_on token starts "(part) " for a partial release and
"(uncertain) " when Olof lists the position with "or"; bobserve rows are title+credits only, parsed from the page's
`data-clipboard-text` blob). `olof_chronicle` = one row per dated calendar/diary entry
(year+seq PK, date_str ISO where resolvable, date_raw, entry_text — Word field junk stripped);
`olof_new_tapes` = one row per 'New tapes & bootlegs' subsection (year+seq PK, title, date_str
ISO show date or '', body_text) — both via `backend/olof_chronicle_parser.py`. The chronicle
appendix's `source='chronicle_appendix'` setlist path (`_APPENDIX_CUTOFF_YEAR=2022`) is
superseded and was never populated: TODO-228 found the 2013+ Yearly Chronicle PDFs carry no
per-show setlists at all (a calendar + bare tour-itinerary table only, confirmed by extracting
real 2022/2023 PDFs) — bobserve.com's own setlist database (`/setlist?event=N`, one page per
show, real setlists incl. cover-song credits) is the actual 2022+ source, mirrored/parsed by
`backend/bobserve_fetcher.py` + `backend/bobserve_parser.py` instead. Indexes:
`idx_olof_events_date`, `idx_olof_events_tour`, `idx_olof_songs_title`,
`idx_olof_chronicle_date`, `idx_olof_new_tapes_date`. Not in `MASTER_TABLES` yet —
master/sitedata export tier is a P5 decision.

### `qc_findings` / `qc_decision_log` / `qc_runs` / `release_classifications` / `corrections` — Show Dossier QC (TODO-342 Phase 2, USER-tier, local-only)
Spec: `archive/specs/SHOW_DOSSIER_REDESIGN_PLAN.md` "Phase 2" (schema/rules) and "Decision
vocabulary" (status state machine). All five in `USER_TABLES`, never exported. `qc_findings`
holds one row per `(rule_id, entity_kind, entity_key)` (UNIQUE) — severity `error|warn|info`,
`detail`, `evidence_json`/`evidence_hash` (sha256 of canonical JSON, used to detect whether a
curator dismissal has gone stale), `first_seen`/`last_seen` UTC ISO, and
`status` `open|confirmed|false_positive|corrected|fixed` (index on `status, severity`).
`qc_decision_log` is an append-only audit trail mirroring `taper_decision_log`, written on every
status transition. `qc_runs` is one row per rule invocation (`n_open`/`n_new`/`n_fixed`/
`n_reopened`) for the `/qc-review` trend lines. `release_classifications` holds curator verdicts
on release titles (`title_key` PK, `official`), read by R-R1/D-03 alongside the asset allowlist
(this table wins). `corrections` holds curator field overrides (`entity_kind`, `entity_key`,
`field`, `original`, `corrected`, `reason`) — source tables are never edited in place.

Run engine + rules live in `backend/qc/` (`rules.py`: pure `(conn) -> Iterable[Finding]`
functions in the `RULES` registry — `R-O1` (Olof raw numbered-song count exceeds parsed
`olof_songs` count), `R-O2` (Olof `olof_events` city/country anomalies on concerts,
`source != 'bobserve'`: a country name embedded in the city text — checked against the
corpus's own distinct `country` values, e.g. 'London England' — an empty city, or a city
string paired with ≥2 different non-empty countries; an empty `country` alone is not a
finding), `R-O3` (date-shaped (`MONTH_YEAR_RE`) or stat-shaped (`ROTATION_FRAGMENT_RE`) song
annotations, both regexes defined here since backend code must not import from `tools/`, with
`tools/olof_reparse_diff.py` and `tools/dossier_acceptance.py` importing the shared copies),
`R-G1` (a `venue_geocoded` row's venue-name tokens don't cover the geocoder's POI name in
`note`'s first comma component — generic building/administrative words are dropped from the
venue tokens first, falling back to the full token set if nothing distinctive remains; rows
only ever pinned to a city centroid, `source='setlistfm_city'`/confidence `'city'`, are
excluded; catches Zepp Tokyo → Zepp DiverCity), `R-E1` (`entries` field ranges: `timing`
non-empty with no 'min' unit, `cdr` parsed as an int ≤0 or >6, `rating` non-empty and not in
the standard letter-grade set mirroring `backend.timeline._GRADE_ORDER`), `R-E2` (error,
entity `entry`: an entry's tracklist doesn't fit its dated show — `entries.setlist` parsed by
`backend/dossier_fields.parse_entry_tracklist`, `date_str` mapped via `entry_date_to_iso`,
song tracks (non-songs and `missing` tracks excluded) matched by `match_track` against the
union of every Olof event's songs on that date; fires when <20% (`E2_MIN_SHARE`) of the
entry's song tracks match; skips entries with <3 song tracks (`E2_MIN_SONG_TRACKS`), dates
with no Olof songs, entries covering ≥50% of the date's Olof songs (`E2_MAX_OLOF_COVER` —
Olof lists a subset), and glued tracklists; evidence: date, song-track/matched counts, share,
Olof song/matched counts, ≤8 unmatched titles; catches LB-06654 "Mono Mixes" on 1965-06-01;
`entry_setlist_fit()` exposes the per-entry scores), `R-O4` (error; warn when the dispute is
order-only per `is_order_only_dispute()`; entity `olof_event` keyed
like `R-O1`: `backend/qc/corroborate.py`'s `corroborate_all()` verdict for the date is
'disputed' — evidence holds the full `Quorum` dict; live corpus 2026-09-11: 292 error + 33 warn
open, 81.1%/8.1%/7.2%/3.6% corroborated/stated/disputed/unavailable across 4,494 dated concerts;
198 of the errors correlate with an open `R-O1` truncation on the same event, the rest are genuine
Olof-vs-sources content gaps such as 1965-05-10 (Olof lists 1 song, setlist.fm+TUIT both list
a full 15) — not matcher noise), `R-T1` (a
non-confirmed `taper_attributions` row whose evidence is a `mention` not bound to a
taper-context phrase — shares `taper_attribution.mention_has_taper_context`, reloading
`user_taper_aliases` first), `R-T2` (a propagated row whose `family` evidence names a
review-flagged family or one below `taper_attribution.FAMILY_MIN_CONF` 0.5), `R-T3` (a
non-conflict propagated row dated more than 5 years outside the min–max year of that taper's
confirmed-tier LBs; tapers with no dated confirmed LB are skipped) — all entity `lb`, `R-F1`
(`tapematch_family_meta` row with `conf < 0.1` or `review_flag` set, entity `family` keyed by
`fam_id`), `R-F2` (TODO-356: a family's members state 2+ different microphone brands — `dossier_fields.family_rig_conflicts`; review-only, entity `family`, context panel lists each member's `source_chain` + read brand), and `R-S1` (a derived table older than its inputs: `show_picks.computed_at` vs
`recording_families.imported_at` (table-level), per-`entries.lb_number` latest
`quality_recording_metrics` scan newer than the last rerank (highest `quality_recording_scores`
scan_id; an LB that rerank left unscored is not stale) (entity `lb`), `song_performances.computed_at` vs `olof_pages.parsed_at`
(table-level) — each check no-ops if either side's table is missing or empty, and `R-R1` (warn,
entity `release` keyed by `backend.dossier_fields.normalize_title_key`: a raw Olof release
string — a whole-show `olof_events.releases_raw` line with no leading position-list digit, or
an `olof_songs.released_on` token, `(part)`/`(uncertain)` prefix stripped — matches neither
`backend/assets/official_releases.json` nor a `release_classifications` override; evidence
`{raw, count, dates}` groups trivial spelling/whitespace variants of one string into a single
finding; live corpus 2026-09-11: 659 open); `store.py`:
`run_rule()`/`run_all()` reconcile a rule's output against `qc_findings` per the decision
vocabulary (new key → `open`; `open`/`confirmed` refresh in place; a sticky
`false_positive`/`corrected` with an unchanged evidence hash is left alone, a changed hash
reopens it; `fixed` that fires again reopens; `open`/`confirmed` that stops firing becomes
`fixed`), plus `quarantined()` — error-severity, open/confirmed rule IDs
for an entity, returning empty when the tables don't exist yet so dossier rendering degrades
gracefully on a fresh install). CLI: `.venv/bin/python3 -m backend.qc run [--rule ID]
[--db PATH]`, one line per rule (id, severity, open/new/fixed/reopened). Tests:
`tests/test_qc.py`, `tests/test_corroborate.py`.

### `location_geocoded` — Geocoded concert locations (MASTER TABLE)
| Column | Type | Notes |
|--------|------|-------|
| location_text | TEXT PK | Matches `entries.location` verbatim |
| lat | REAL | WGS-84 latitude (NULL if geocoding failed) |
| lon | REAL | WGS-84 longitude (NULL if geocoding failed) |
| source | TEXT NOT NULL | `'nominatim'` / `'performances'` / `'bobdylan_shows'` / `'olof_events'` / `'setlistfm_shows'` (each also with `-city` suffix for the venue-stripped fallback) / `'bounded_venue'` (TODO-222: bare venue name, Nominatim search bounded to a ~30km box around a known setlist.fm city coordinate) / `'setlistfm_city'` (TODO-222: setlist.fm's own city coordinate used directly, no Nominatim call) / `'manual'` / `'failed'` / `'skipped_not_concert'` |
| confidence | TEXT | `'high'` / `'medium'` / `'low'` / NULL |
| display_name | TEXT | Full display name returned by Nominatim |
| manual_override | INTEGER | 1 = curator-placed pin; batch run never overwrites |
| note | TEXT | Optional curator note |
| lb_number | TEXT | LB entry that prompted this override (traceability) |
| geocoded_at | TIMESTAMP | Last geocode attempt timestamp |

Index: `idx_geo_source ON location_geocoded(source)`.
Populated by `backend/geocoder.py:run_batch()` or `place_manual()`. Included in master-data export/import (`MASTER_TABLES`).

### `venue_geocoded` — Venue-level gazetteer (TODO-223, in progress)
One coordinate per DISTINCT `(venue, city)` so a venue is solved once and every
date at it inherits the pin; keyed by normalized `(venue_norm, city_norm)`.
| Column | Type | Notes |
|--------|------|-------|
| venue_norm | TEXT | PK part 1 — casefold + punctuation-stripped venue |
| city_norm | TEXT | PK part 2 — casefold + first-comma-segment of city (drops embedded state/country so source variants collapse) |
| venue / city / region / country | TEXT | Display fields from the richest seeding source |
| lat / lon | REAL | WGS-84 coordinate (NULL until resolved) |
| source | TEXT NOT NULL | `'seeded'` (unresolved) / `'bounded_venue'` / `'wikidata'` / `'setlistfm_city'` / `'city_geocode'` (Nominatim city anchor — used while setlist.fm city coords are NULL) / `'manual'` / `'failed'` |
| confidence | TEXT | `'high'` / `'medium'` / `'city'` / `'none'` / NULL |
| manual_override | INTEGER | 1 = curator-placed; seed/resolve never overwrite |
| note / geocoded_at | TEXT / TIMESTAMP | Optional note; last write time |

Index: `idx_venue_geo_source ON venue_geocoded(source)`. Seeded by
`backend/venue_gazetteer.py:seed_venues()` from concert venues in
`olof_events`/`setlistfm_shows`/`bobdylan_shows`; resolved by `resolve_venues()`
(bounded Nominatim → Wikidata P625 → city-anchor fallback). The city anchor is
region-aware (BUG-370): `city_norm` carries no state, so the anchor cache and the
setlist.fm city match also key on the US state / Canadian province code
(`_region_code`). `python -m backend.venue_gazetteer reset-region-conflicts [--apply]`
re-seeds rows in same-name, multi-state city groups for a fresh `resolve`. Bite 3 (geocoder
`run_batch` inheritance + `place_manual` propagation) is pending.

### `venue_wiki_links` — Venue → Wikipedia article cache (TODO-346)
Keyed exactly like `venue_geocoded`. Filled offline by `tools/venue_wiki_lookup.py`
(Wikidata entity search, enwiki sitelink, graded by name + distance from the gazetteer
pin) or a curator override; read-only at render time by
`backend/dossier_fields.py:venue_wiki_link()` → the `venue.wiki` anchor (venue card).
| Column | Type | Notes |
|--------|------|-------|
| venue_norm / city_norm | TEXT | PK — same keys as `venue_geocoded` |
| venue / city | TEXT | Display names at lookup time |
| wiki_title / wiki_url | TEXT | Article; `wiki_url` NULL = looked up, nothing found (`wikidata`) or explicit "no link" (`override`) |
| source | TEXT NOT NULL | `'wikidata'` / `'override'` (lookups never overwrite overrides) |
| confidence | TEXT | `'high'` (name + ≤2 km of a venue-level pin) / `'medium'` (name + ≤25 km) / `'low'` (cached, never rendered) / NULL |
| note / looked_up_at | TEXT / TIMESTAMP | QID + distance or why rejected; last write time |

Index: `idx_venue_wiki_source ON venue_wiki_links(source)`. No row = not looked up yet.

### `meta` — Key-value configuration store
Persists settings between runs. Key examples:
- `import_hash` — MD5 of last imported flat file (skip re-import if unchanged)
- `last_import_date` — ISO timestamp of last import
- `auto_scrape` — `'1'` or `'0'`
- `scrape_delay_ms` — Delay between scrape requests
- `download_files` — Whether to cache attachment files
- `use_local_pages` — `'1'` or `'0'` — read metadata from `data/site/detail/` instead of web when available
- `search_page_size` — integer string, results per page in Search tab (default `'50'`)
- `qbt_host` — qBittorrent WebUI hostname (default `'localhost'`)
- `qbt_port` — qBittorrent WebUI port (default `'8080'`)
- `qbt_category` — optional category label for added torrents
- `qbt_tags` — optional comma-separated tag string for added torrents
- `tracker_list` — tracker list name for torrent generation (default `'best'`)
- `ui_language` — ISO 639-1 language code for the GUI (`'en'` default; `'de'`/`'fr'`/`'es'`/`'it'`/`'nl'` once translation files are installed)

### `flat_file_releases` — Flat-file update release log (MASTER table)
One row per discovered/downloaded/applied release of the LosslessBob flat-file zip.
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| detected_at | TIMESTAMP | When the release was first noticed |
| downloaded_at | TIMESTAMP | When the zip was fully downloaded |
| applied_at | TIMESTAMP | When the release was applied to the DB |
| deferred_until | TIMESTAMP | Set when user defers the prompt |
| source_page_url | TEXT | URL of the download page |
| zip_url | TEXT | Direct URL of the zip |
| zip_filename | TEXT | e.g. `Checksum_Lookup_flat_file_LastLB_12345.zip` |
| last_lb_in_name | INTEGER | LB number parsed from zip filename |
| page_timestamp | TEXT | Timestamp string shown on the download page |
| http_last_modified | TEXT | HTTP Last-Modified header from zip URL |
| zip_size_bytes | INTEGER | File size in bytes |
| zip_sha256 | TEXT | SHA-256 of the downloaded zip |
| rows_added | INTEGER | Checksum rows added on apply |
| rows_changed | INTEGER | Checksum rows updated on apply |
| rows_removed | INTEGER | Checksum rows deleted on apply |
| new_lb_min | INTEGER | Lowest LB touched by apply |
| new_lb_max | INTEGER | Highest LB touched by apply |
| status | TEXT | `detected`, `downloaded`, `applied`, `applied_legacy`, `deferred`, `failed` |
| failure_reason | TEXT | Error detail if status=failed |

Index: `idx_flat_releases_status ON flat_file_releases(status, detected_at DESC)`.

### `flat_file_changelog` — Per-row diff log for each applied release (MASTER table)
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| release_id | INTEGER | FK → flat_file_releases.id |
| lb_number | INTEGER | LB number of the changed checksum |
| op | TEXT | `add`, `change`, or `remove` |
| checksum | TEXT | The checksum value |
| filename | TEXT | New filename (after op) |
| chk_type | TEXT | `f` / `s` / `m` |
| xref | INTEGER | Fileset id (0 = canonical, N = alternate fileset xref-N) |
| old_filename | TEXT | Previous filename (op=change only) |
| old_xref | INTEGER | Previous xref (op=change only) |

Indexes: `idx_flat_changelog_release(release_id)`, `idx_flat_changelog_lb(lb_number)`.

### `xref_ingest_filesets` / `xref_ingest_rows` — Site-mirror xref ingest staging (USER tables)
Reviewed import path for mirror xref checksum files (TODO-252 / xref B8; `backend/xref_ingest.py`,
flat_file.py pattern). Staging rows are the audit/provenance record for every site-mirror-ingested
checksum; never exported. Approve inserts only `is_new=1` rows into `checksums`.

`xref_ingest_filesets`:
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| lb_number | INTEGER NOT NULL | LB entry the fileset belongs to |
| xref | INTEGER NOT NULL | Fileset id (see docs/XREF_SEMANTICS.md); UNIQUE with lb_number |
| source_file | TEXT NOT NULL | Mirror path of the parsed `LBF-*-xref-*-text.txt` |
| row_count | INTEGER NOT NULL | Parsed checksum rows in the file |
| new_count | INTEGER NOT NULL | Rows absent from `checksums` at scan time |
| status | TEXT | `staged` / `approved` / `rejected` |
| staged_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |
| decided_at | TIMESTAMP | Set on approve/reject |

`xref_ingest_rows`: `fileset_id` (FK), `checksum`, `filename`, `chk_type`, `is_new` (0/1).
Indexes: `idx_xref_ingest_filesets_status(status)`, `idx_xref_ingest_rows_fileset(fileset_id)`.

### `user_taper_aliases` — Known-taper alias overrides (USER table, TODO-241)
Install-local add/remove overrides on top of the code-only `db._BUILTIN_TAPER_ALIASES` dict;
never exported. `reload_taper_aliases()` merges these into the live `_KNOWN_TAPER_ALIASES` /
`_TAPER_UNIVERSE` globals at backend startup, after every alias API write, and on every
`list_taper_aliases()` call (so out-of-band `tools/taper_aliases.py` edits converge).

| Column | Type | Notes |
|--------|------|-------|
| alias_norm | TEXT PK | Normalised alias key (`_normalise_alias_key`) |
| canonical | TEXT NOT NULL | Canonical taper name (lowercase) |
| action | TEXT NOT NULL | `add` (add/override mapping) or `remove` (suppress builtin key); CHECK-constrained |
| approved | INTEGER NOT NULL | Default 1; only approved rows merge |
| note | TEXT | Optional provenance note |
| created_at / updated_at | TEXT | CURRENT_TIMESTAMP defaults |

Index: `idx_user_taper_aliases_action(action, approved)`.

### `friend_collections` / `friend_collection_entries` — Collection trading data (USER tables)
Never exported in the master snapshot. Populated by `POST /api/trading/friends` from an imported
`.lbcollection` JSON blob (see `/api/trading/export`); compared against the user's own collection
via `GET /api/trading/compare/<friend_id>`.

`friend_collections`:
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| friend_name | TEXT NOT NULL UNIQUE | Display name for the friend |
| imported_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |
| updated_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |
| lb_count | INTEGER | Cached count of entries, default 0 |

`friend_collection_entries`:
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| friend_id | INTEGER NOT NULL | FK to `friend_collections`, cascades on delete |
| lb_number | INTEGER NOT NULL | LB number the friend owns |
| date_str | TEXT | Concert date, as supplied by the friend's export |
| location | TEXT | Venue/city, as supplied |
| lb_status | TEXT | `lb_master` status, as supplied |

Unique constraint: `(friend_id, lb_number)`.

### `archive_org_uploads` — Internet Archive upload history (USER table)
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| lb_number | INTEGER NOT NULL | LB entry being uploaded |
| identifier | TEXT NOT NULL | IA item identifier (e.g. `losslessbob-lb-01234`) |
| folder_path | TEXT NOT NULL | Absolute path to source folder |
| files_total | INTEGER | Number of audio files to upload |
| files_uploaded | INTEGER | Files successfully uploaded |
| status | TEXT NOT NULL | `pending`, `running`, `done`, `failed`, `stopped` |
| started_at | TIMESTAMP | Upload start time |
| finished_at | TIMESTAMP | NULL until complete |
| error | TEXT | Error message if status=failed |

Indexes: `idx_archive_uploads_lb(lb_number)`, `idx_archive_uploads_status(status, started_at DESC)`.

### `proton_bundles` — Proton Drive bundle history (USER table)
One row per pasted-LB upload (`backend/proton_bundle.py`). Nothing is staged on disk:
the collection folders go straight to `pdupload-gui.sh upload <remote> <folders…>`.
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| name | TEXT NOT NULL | Drive folder name (one path component) |
| remote_path | TEXT NOT NULL | `<LB_PROTON_REMOTE_ROOT>/<name>`, default root `/my-files/LosslessBob` |
| lb_numbers | TEXT NOT NULL | Comma list of the LBs actually uploaded |
| lb_count | INTEGER | Count of the above |
| expiry | TEXT | Share-link expiry: `none`, `24h`, `7d`, `30d` |
| share_requested | INTEGER | 1 = make a link after the upload |
| status | TEXT | `checking` (read-through of every file), `uploading`, `sharing`, `done`, `incomplete` (done, but unreadable files were skipped and their folders uploaded as `<folder> - INCOMPLETE - SEE LOG` with an `INCOMPLETE - SEE LOG.txt` from `data/proton_bundles/<id>/`), `failed`, `cancelled`, `share_failed`, `interrupted` (backend restarted mid-run) |
| share_url | TEXT | Public link; its `#fragment` is the decryption key — never logged |
| error | TEXT | First error line from the uploader log (e.g. `EIO: i/o error, read`) |
| log_path | TEXT | Uploader's kept `logs/gui-*.log` for a failed/cancelled run (added by `ensure_columns()`) |
| started_at / finished_at | TIMESTAMP | |

### `collection_mounts` — User-defined collection storage mounts (USER table)
Named root paths where filed recordings are stored. Referenced by `collection_routes`.
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| label | TEXT NOT NULL UNIQUE | Human-readable name (e.g. `"NAS"`, `"External SSD"`) |
| root_path | TEXT NOT NULL | POSIX-normalised absolute path to mount root |
| notes | TEXT | Optional free-text notes |
| created_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |

### `collection_routes` — Year → mount routing table (USER table)
Maps each concert year to a destination mount + optional sub-path. Used by `filer.py` to resolve where to file a recording.
| Column | Type | Notes |
|--------|------|-------|
| year | INTEGER PK | Concert year (1958–2026+) |
| mount_id | INTEGER NOT NULL | FK → `collection_mounts(id)` ON DELETE RESTRICT |
| sub_path | TEXT NOT NULL | Sub-directory under mount root (default `''`) |

Index: `idx_routes_mount ON collection_routes(mount_id)`.
`meta` key `pipeline_file_mode` (`'move'` or `'copy'`) controls whether `filer.py` moves or copies folders.
`meta` key `private_collection_path` (absolute folder, `""` = unset; set via `POST /api/db/settings`):
when set, an LB whose `lb_master.lb_status` is `private` files flat into that folder instead of its
year route (no `mount_id` override only; `resolve_destination_for_lb` returns `private: true`).
`GET /api/collection/routes` returns it as `private_path`; `tools/lb_nc.py` then treats a private LB
anywhere else as misfiled.

### `collection_integrity_status` — TODO-284: latest per-LB integrity scan result
| Column | Type | Notes |
|--------|------|-------|
| lb_number | INTEGER PK | Owning collection entry |
| mount_id | INTEGER | FK → `collection_mounts(id)` ON DELETE SET NULL; best-prefix match of `disk_path` |
| disk_path | TEXT NOT NULL | Folder verified |
| status | TEXT NOT NULL | `pass \| content_issue \| tag_issue \| missing_files \| no_lbdir \| error` |
| content_issues | INTEGER | Count of files with `ffp_status == 'fail'` (bitrot/corruption) |
| tag_issues | INTEGER | Count of files with `md5_status == 'fail'` and `ffp_status` pass/na (tags-only edit) |
| missing_count | INTEGER | Count of lbdir-listed files with `overall == 'missing'` |
| total_files | INTEGER | Total lbdir-listed files considered (excludes `overall == 'extra'`) |
| checked_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP, updated on each scan |

Index: `idx_cistatus_mount ON collection_integrity_status(mount_id, status)`.

### `collection_integrity_scans` — TODO-284: integrity scan run history
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| mount_id | INTEGER | FK → `collection_mounts(id)` ON DELETE CASCADE; NULL = whole-collection scan |
| status | TEXT NOT NULL | `running \| done \| error \| cancelled` |
| started_at | TIMESTAMP | Defaults to CURRENT_TIMESTAMP |
| finished_at | TIMESTAMP | NULL while running |
| folders_checked / folders_pass / folders_content_issue / folders_tag_issue / folders_missing / folders_no_lbdir | INTEGER | Aggregate per-status folder counts |
| error | TEXT | Error message if status=error |

Index: `idx_ciscans_mount ON collection_integrity_scans(mount_id, started_at DESC)`.
`meta` key `integrity_scan_interval_hours` (default `"0"` = disabled) controls the
scheduled scan interval, checked hourly by `scheduler._integrity_scan_worker`.

### `file_inventory` — TODO-267: per-file bit-rot hash inventory (USER table)
Durable per-file hash of **every** file on a mount — not a stat-keyed cache like
`pipeline_file_hash` (rot never touches mtime, so a cache can't see it) and not
manifest-scoped like `collection_integrity_status`.
| Column | Type | Notes |
|--------|------|-------|
| mount_id | INTEGER NOT NULL | FK → `collection_mounts(id)` ON DELETE CASCADE |
| rel_path | TEXT NOT NULL | Posix, relative to `mounts.root_path`; PK is `(mount_id, rel_path)` |
| lb_number | INTEGER | Owning LB folder when resolvable |
| size / mtime | INTEGER / REAL | Validation columns; both-unchanged + hash-changed ⇒ rot |
| xxh3 | TEXT NOT NULL | xxh3_128 hex — primary rot detector |
| sha256 | TEXT | Interop digest (cross-check vs checksums / lbdir / site_inventory) |
| status | TEXT NOT NULL | `ok \| rot \| changed \| missing \| unreadable` |
| first_seen / last_hashed | TIMESTAMP | last_hashed = content last read |
| last_verified | TIMESTAMP | Last deep-verify that MATCHED; NULL sorts first, driving the rolling verify |

Indexes: `idx_finv_verify(mount_id, last_verified)` (rolling order),
`idx_finv_status` (partial, `status != 'ok'`), `idx_finv_lb`, `idx_finv_sha`.
On `rot` the stored hash is deliberately kept as the known-good baseline (restore
confirmation); only an operator `rebaseline` replaces it.

### `file_integrity_scans` — TODO-267: file-scan run history
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | Auto-increment |
| mount_id | INTEGER | FK → `collection_mounts(id)` ON DELETE CASCADE |
| mode | TEXT NOT NULL | `index` (stat-skip) \| `verify` (full re-read) |
| status | TEXT NOT NULL | `running \| done \| partial \| cancelled \| error` (only `done` trusts the missing sweep) |
| started_at / finished_at | TIMESTAMP | |
| files_seen / files_hashed / files_new / files_ok / files_rot / files_changed / files_missing / files_unreadable / bytes_hashed | INTEGER | Aggregate counts |
| error | TEXT | Message if status=error |

Index: `idx_fiscans_mount(mount_id, started_at DESC)`. `meta` keys
`file_verify_enabled` (opt-in), `file_verify_interval_hours`,
`file_verify_budget_seconds`, `file_verify_files_per_mount` drive the nightly
rolling deep verify (`scheduler._file_verify_worker`, hourly-checked). The interval
clock reads `verify` runs only, so a manual index scan cannot defer it.

---

## Backend: Flask API (`backend/app.py`)

**Base URL:** `http://localhost:5174`

### Checksum Lookup
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/lookup` | Parse text input and match checksums. Body: `{text}`. Returns `{summary, detail}` arrays; each `summary.lb_summary` entry carries `matched_xref` + `xref_groups` (copy-level fileset resolution, docs/XREF_SEMANTICS.md). |

### Database Management
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/status` | Combined DB + bootleg stats in one round-trip (halves GUI status-bar poller overhead). |
| GET | `/api/db/stats` | Row counts, latest LB number, last import date |
| GET | `/api/home/stats` | `{collection_count, wishlist_count, missing_count, bootleg_count, checksum_count, latest_lb, last_import, collection_size}` — single-query counts for the Home dashboard and AppShell footer. `collection_size` is `{bytes, human, folders, computed_at, computing}` — total on-disk bytes across all `my_collection` folders, cached in `meta` (`collection_size_bytes`/`_folders`/`_computed_at`) and refreshed via a background thread (`backend/filer.py: get_collection_size_stats()`) when older than 24h rather than walked per request. |
| GET | `/api/activity/jobs` | `{busy, jobs:[{id, kind, state, progress?:{current?,total?,pct?,label?}, started_at?, finished_at?, cancel_route?, screen}]}` (TODO-262). Normalized snapshot of every polled worker (15 adapters) plus live SSE-tracked request-scoped jobs (`master/sitedata` publish+install, `derived/recompute`, `wtrf/crawl_missing`, registered via `activity.track()`); `state` ∈ `running`/`done`/`error`/`cancelled`; 50-entry in-memory finished-job history. Drives the AppShell status-bar activity tray. |
| GET | `/api/activity/log` | Unified activity log merging DB imports, renames, and forum posts. Query param: `limit` (default 20; 0 = unlimited). Returns `[{when, action, target, result, type}]`. |
| GET | `/api/system/uptime` | `{uptime_seconds}` since the Flask process started (About screen uptime clock) |
| GET | `/api/db/missing_lb_numbers` | List of integers in 1..max_lb absent from checksums table |
| POST | `/api/db/import` | Start async flat-file import. Returns `{ok, running}` immediately. |
| GET | `/api/db/import/status` | Poll import progress: `{running, stage, rows_parsed, rows_total, rows_merged, new_lb_count, message, error}` |
| GET | `/api/db/settings` | Load all `meta` key-value pairs |
| POST | `/api/db/settings` | Save `meta` key-value pairs |
| POST | `/api/db/reset` | Drop and recreate all tables (destructive) |
| POST | `/api/db/backup` | Create a manual DB backup via VACUUM INTO. Body `{reason?}`. Returns `{ok, path, size_bytes}`. |

### App Update & Data Download
| Method | Route | Description |
|--------|-------|-------------|

### Integrity Events (Watchdog)
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/integrity/events` | Watchdog file-change / integrity-scan alert events (`integrity_events`). |
| POST | `/api/integrity/ack` | Acknowledge integrity events by ID. |

### Flat File Update Pipeline
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/flat_file/discover` | Live check for a new flat-file release on the download page. Returns `{available, current_release, last_applied_release, error}`. Inserts a `detected` row in `flat_file_releases` when a new release is found. |
| POST | `/api/flat_file/download/<id>` | Download the zip for a detected release. Long-running. Returns `{path, release_id}`. |
| GET | `/api/flat_file/diff/<id>` | Return `{rows_added, rows_changed, rows_removed, new_lb_min, new_lb_max}` without applying. Release must be in `downloaded` status. |
| POST | `/api/flat_file/apply/<id>` | Apply a downloaded release. Auto-backs up DB first. Updates checksums, writes changelog, reconciles lb_master, then scrapes the release's never-scraped LBs in the background. Returns diff counts + `new_lb_numbers`, `scrape_started`. |
| POST | `/api/flat_file/defer/<id>` | Defer prompting. Body: `{days: int}` or `{until_next: true}`. |
| GET | `/api/flat_file/releases` | List all `flat_file_releases` rows, newest first. |
| GET | `/api/flat_file/changelog/<id>` | Paginated `flat_file_changelog` for a release. Query params: `limit` (default 100), `offset` (default 0). |

### Site-Mirror Xref Ingest (reviewed import path, TODO-252)
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/xref_ingest/scan` | Parse mirror `LBF-*-xref-*-text.txt` files, stage filesets with rows absent from `checksums`. Idempotent; never touches approved/rejected filesets. Returns scan summary counts. |
| GET | `/api/xref_ingest/filesets` | List staging rows. Query: `status` (optional: `staged`/`approved`/`rejected`). |
| POST | `/api/xref_ingest/approve` | Approve staged filesets: insert their `is_new` rows into `checksums` (`INSERT OR IGNORE`). Body: `{ids:[...]}`. Non-staged ids refused. |
| POST | `/api/xref_ingest/reject` | Mark staged filesets rejected without touching `checksums`. Body: `{ids:[...]}`. |

### Master Data (publish / subscribe)
| Method | Route | Description |
|--------|-------|-------------|
| GET  | `/api/curator` | Returns `{is_curator: bool}` (reads `meta.is_curator`). |
| POST | `/api/curator` | Body `{enabled: bool}`. Toggles the curator flag (local-only, never shipped). |
| GET  | `/api/master/status` | Current master snapshot version and publish timestamp. |
| POST | `/api/master/export` | **Curator-only** (returns 403 `curator_required` otherwise). Body (optional) `{reason, channel}`; `channel` defaults `'public'` — blanks all private-entry metadata (TODO-253; `entries.status='private'` flag survives, checksums retained) — `'full'` keeps it for friends-only distribution. Builds a master-only snapshot in `data/exports/`: VACUUM INTO → drops every `USER_TABLES` table → filters `meta` to `MASTER_META_KEYS` → stamps `master_version` / `master_published_at` / `master_schema_version` → strips private metadata (public channel) + FTS rebuild → verifies (no user data, no residual private metadata) → SHA256 → writes `.manifest.json` sidecar (incl. `channel`, `private_rows_stripped`). Returns `{ok, path, manifest_path, manifest}`. |
| POST | `/api/master/github_release` | **Curator-only**, `text/event-stream`. Uploads a snapshot `.db` + manifest as a GitHub release (`master-YYYY-MM-DD[.N]` tag) on the public repo via the REST API (token from `gh auth token`), 1 MB chunks with byte-accurate progress. **Refuses (400 `private_data`) any manifest whose `channel` is not `'public'`** — incl. legacy manifests without the field (TODO-253 guard). Body `{db_path, manifest_path, version, prev_published_at?}`. |
| POST | `/api/master/import` | Body `{path}`. Validates manifest SHA256, refuses schema versions newer than this client (400 `schema_too_new`), takes a `pre_master_import` backup, ATTACHes the snapshot, copies only `MASTER_TABLES` rows, replaces only `MASTER_META_KEYS` rows in `meta`, rebuilds `entries_fts`. Returns the import summary (row counts, pre/post status distribution, backup path). Errors: 400 `sha256_mismatch`, 404 `not_found`. |
| GET  | `/api/master/github_check` | Queries `kuddukan42/losslessbob`'s latest GitHub release, downloads its `.manifest.json` sidecar, and compares `master_version` against the local `meta` table. Returns `{available, tag, remote_version, remote_published_at, local_version, local_published_at, asset_name, asset_size, release_url}`, or `{available: false, message}` if no usable release exists. |
| POST | `/api/master/github_install` | `text/event-stream`. Downloads the latest master `.db` + `.manifest.json` from GitHub Releases into `data/imports/`, verifies SHA256, and applies via `import_master_db()`. Events: `progress` (`label`, `pct`), `done` (`summary`), `error` (`error`, `message`) — same shape as `/api/master/github_release`. |

### Site-Data Packaging & Onboarding (FABLE_ONBOARDING_SYNC §3–§4, P1+P2)
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/package/scrape_data` | Bundles `data/site/` into a dated zip in `data/exports/` + `.manifest.json` sidecar (`type`, `created_at`, `file_count`, `total_bytes`, `sha256`). Query `part=core` (all but `files/`, `type: sitedata_core`), `part=files` (`files/` only, `type: sitedata_files`); omitted = legacy whole-tree zip (`type: scrape_data`, backward compatible with ScreenSetup). Returns `{ok, path, manifest_path, manifest}`; 400 `invalid_part` / `no_site_data`. |
| POST | `/api/sitedata/github_release` | **Curator-only** (403 otherwise). `text/event-stream`. Builds core+files zips + manifests, creates GitHub release `sitedata-YYYY-MM-DD[.N]` on `kuddukan42/losslessbob`, uploads 4 assets (2 zips + 2 manifest sidecars) with progress. Same event shapes as the master release flow. First release published 2026-07-10 (`sitedata-2026-07-10`). |
| GET | `/api/sitedata/github_check` | Latest `sitedata-*` release on `kuddukan42/losslessbob`. Matches part zips by `_core_`/`_files_` substring (collision-suffix tolerant) + `.manifest.json` sidecar pairing; parts missing their sidecar are omitted. Returns `{available, tag, release_url, published_at, parts: {core?, files?: {asset_name, asset_size, manifest}}}` or `{available: false, message}`. |
| POST | `/api/sitedata/github_install` | `text/event-stream`, same event shapes as master install. Body `{parts: ["core"\|"files", …]}` (default `["core"]`, 400 `invalid_part`). Per part: downloads zip to `data/imports/`, verifies SHA256 vs manifest **before** extraction (mismatch deletes zip, errors, site dir untouched), extracts into `data/site/` (overwrite semantics), writes `.sitedata_<part>_manifest.json` marker in `data/site/`. |
| GET | `/api/onboarding/status` | Cheap first-run progress for wizard/Home checklist (spec §4): `{entries_count, master_version, sitedata_core_present, sitedata_files_count, mounts_configured, collection_count, complete}`. `complete` = entries ∧ master_version ∧ ≥1 mount. Reads install markers when present; falls back to dir checks/scandir. Live: ~63 ms. |
| POST | `/api/package/user_data` | Bundle user data (DB + settings + `gui_state`) into a dated zip in `data/exports/`. |
| POST | `/api/package/restore` | Restore a zip archive produced by `/api/package/user_data` or `/api/package/scrape_data`. The database is staged and swapped in at the next full start (`restart_required`). |

### LB Master Integrity
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/lb/coverage` | `backend.lb_coverage.get_coverage()` — read-only award/progress payload for `/about/coverage`: `snapshot` (LB master label/version/published_at, last import, entry count), `coverage` (`entries_total`/`held`/`missing`, `coverage_pct`, `complete`, per-decade `total`/`held`, `recordings`, `families`, deterministic sorted-`recording_families` `ledger_sha256`, `signed_by`) and `stats` (`first_entry_filed_at`, `days_active`). "Held" folds `lb_alias` twins in either direction and the denominator excludes only `lb_status='nonexistent'`, so the figure agrees with the Collection screen's "Not in collection" list (BUG-321). Every table is feature-detected — a fresh DB returns a zeroed payload, never a 500. |
| GET | `/api/lb/coverage/ledger` | `backend.lb_coverage.get_ledger()` (TODO-305) — one page of the per-entry LB ledger behind `/lbdir/ledger`. Query: `page`, `per_page` (clamped to 500), `filter` (`all`/`held`/`missing`/`unmatched`/`review`; unknown values fall back to `all`), `q` (LB#/date/location), `lb` (deep link — returns the page holding that LB, ignoring `q`/`page`). Rows carry `lb_number`, `lb_status`, `date_str`, `location`, `fam_id`, `folder_name`, `filed_at`, `verified`, `needs_review`, `held` and a derived `state` (`verified`/`held`/`unmatched`/`missing`). Shares `_held_sql()` and the `nonexistent`-only exclusion with `/api/lb/coverage`, so the ledger and the coverage figure can never disagree. Feature-detected per table; a fresh DB returns an empty page, never a 500. |
| GET | `/api/lb/snapshots` | `backend.lb_coverage.get_snapshots()` (TODO-305) — LB catalogue import history for `/lbdir/sync`, newest first (`?limit=`, clamped to 200). Returns `{snapshots[], current, total}` from `lb_snapshot_history`; a DB whose catalogue predates that table gets one `synthetic: true` row derived from `meta` + live coverage instead of an empty page. |
| GET | `/api/refresh/status` | `backend.refresh.compute_plan()` — pipeline-freshness snapshot (`archive/specs/PIPELINE_REFRESH_PHASE1.md` + `PHASE2.md`). Returns `steps[]` (`step_id`, `trigger` T1–T4, `kind`, `state` `fresh`/`stale`/`blocked`/`unknown`, `reason`, `last_run`, `last_run_source` `run_record`/`watermark`/`None`, `last_run_status`, `age_days`, `backlog`, `blocked_by`, `upstream`, `how_to_run`, `cost`, `human_gate`, `version` `{key, state, expected, stored}`), `stale_count`/`blocked_count`/`unknown_count`, `by_trigger`, and `publish_lag` (the D7 fix: `days_since` + `lb_status_changes_since` from `lb_status_history` + `entries_scraped_since`). Optional `?trigger=T1` filter narrows `steps` and all counts. State precedence (TODO-306 P2): `version.state=='changed'` → stale (even at backlog 0) → **backlog** count where computable → newest `refresh_step_runs` row `status='error'` with no later success → stale → upstream blocked/stale → **watermark** comparison (only when no backlog signal exists, so `backlog=0` is never overridden) → `unknown`/`fresh`; `version.state=='unstamped'` never downgrades state, only annotates `reason`. `last_run` is `max(watermark, newest successful refresh_step_runs row)`. All timestamps are normalized through `_parse_ts()` before comparison and no timestamp is ever compared in SQL across tables. GET is read-only, no curator gate; a missing table degrades that step to `unknown` rather than raising. TODO-310 P4: every step also carries `attention[]` (`{queue_id, count, kind}`, empty for the 23 steps no queue names) and the response carries `queues[]` + `queue_pending_total` (gate queues only). `attention` never affects `state`. |
| GET | `/api/refresh/queues` | `backend.queues.snapshot()` (`instructions/PIPELINE_REFRESH_PHASE4.md`). Returns `{queues[], pending_total, computed_at}`; each queue is `{queue_id, label, kind gate/backlog, count, total, blocks[], screen, action, state pending/open/clear/unknown}`. Four sub-millisecond counts — the standalone route exists so the sidebar badge can poll without recomputing the 27-step plan. `state='unknown'` when the table is absent; `pending_total` sums `gate` queues only. Read-only, no curator gate. |
| POST | `/api/olof/fetch` | Body `{corpus?, limit?, refresh?, dry_run?}`. TODO-306 P2: claims `backend.olof_fetcher`'s `JobState`, runs `run_fetch_claimed` in a background thread; `{"status":"started"}` / 409 if already running / 400 bad corpus. Ungated (same rationale as `/api/geocode/run`). |
| GET/POST | `/api/olof/fetch/status`, `/api/olof/fetch/stop` | Job progress snapshot / cooperative stop request. |
| POST | `/api/bobserve/fetch` | Body `{start_year?, end_year?, limit?, refresh?, dry_run?}`. Same shape/pattern as `/api/olof/fetch`. |
| GET/POST | `/api/bobserve/fetch/status`, `/api/bobserve/fetch/stop` | Job progress snapshot / cooperative stop request. |
| POST | `/api/ranker/scan` | Body `{mode?, lb?, workers?, notes?}`. `mode` defaults to `'backlog'` (a full rescan needs an explicit `{mode:'all'}`, GUI confirms). Claims the job, calls `ranker_jobs.plan_scan()` (fast, sync) — `{"status":"noop", ...}` and releases the claim on an empty backlog; otherwise starts `run_scan_claimed` in a background thread, chunked `4×workers` per `scan_folders()` call so `stop()` is honored between chunks. `{"status":"started","scan_id","planned","reused_scan","config_changed"}`; 409 if already running. |
| GET/POST | `/api/ranker/scan/status`, `/api/ranker/scan/stop` | Job progress snapshot / cooperative stop request. |
| POST | `/api/ranker/rerank` | Body `{scan_id?}`. Synchronous, pure-DB (no thread) — re-bands/ranks from stored `quality_recording_metrics` only, no audio re-decode. `{"ok":true,"scan_id","rows"}`; 409 while a scan is running (avoids racing the scan's own trailing rerank); 404 if no scans exist. |
| GET | `/api/lb_master/stats` | Return `{public, private, missing, nonexistent, max_lb, overrides, needs_review, public_no_checksums}` counts. |
| GET | `/api/lb_master` | Paginated lb_master rows. Query params: `status`, `override=1`, `review=1`, `limit` (max 2000), `offset`. |
| GET | `/api/lb_master/<lb>` | Single lb_master row joined with entry metadata. |
| GET | `/api/lb_master/<lb>/live` | Live check on the LB site (read-only, no DB write): `{lb_number, url, exists: true\|false\|null, status}` — a 404 or soft-404 page is `false`, unreachable is `null` (`scraper.probe_detail_page`). tools/lb_nc.py refuses to move a private-marked folder unless `exists` is true. |
| POST | `/api/lb_master/reconcile` | Full rebuild of lb_master. Backs up DB first. Returns `{ok, stats}`. |
| GET | `/api/lb_master/history/<lb>` | Transition history for an LB, newest first. Query param: `limit` (default 50). |
| PUT | `/api/lb_master/<lb>/manual` | Set a manual override. Body: `{status, notes}`. |
| DELETE | `/api/lb_master/<lb>/manual` | Clear a manual override and immediately reconcile. Returns `{ok, new_status}`. |
| GET | `/api/lb_master/<lb>/nft` | Return `{nft: bool, reason}` for folder naming guidance. |
| GET | `/api/lb_master/overrides/export` | Export all `manual_override=1` rows as a JSON array. Read-only; no curator check required. Returns `[{lb_number, manual_status, manual_notes, manual_set_by, manual_set_at}, ...]`. |
| POST | `/api/lb_master/overrides/import` | **Curator-only.** Body: same JSON array. Upserts each row via `set_lb_manual_override`, writes `lb_status_history` with `trigger_event='import'`, skips lb_numbers outside current max. Returns `{imported, skipped}`. |
| POST | `/api/olof/parse` | Body `{file?}`. TODO-306 P3: synchronous reparse of local DSN pages (`corpus='dsn'`) via `backend.olof_parser.run_parse()`; 409 while the olof fetch job is running; 503 if `backend.olof_parser` isn't importable (bs4/lxml missing). Records a `refresh_step_runs` row (`olof_parse`). |
| POST | `/api/olof/chronicle_parse` | Body `{file?}`. TODO-309: same shape as `/api/olof/parse` for the chronicle corpus, via `backend.olof_chronicle_parser.run_parse()` — a separate module owns those pages, and `olof_parse` selects `corpus='dsn'` only. Records a `refresh_step_runs` row (`olof_chronicle_parse`). |
| POST | `/api/bobserve/parse` | Body `{file?}`. Same shape/pattern as `/api/olof/parse`, via `backend.bobserve_parser.run_parse()`; 409 while the bobserve fetch job is running. Records a `refresh_step_runs` row (`bobserve_parse`). |
| POST | `/api/refresh/chain/preview` | Body `{step_id?, trigger?, all?, include_expensive?}` (exactly one of `step_id`/`trigger`/`all`; `all` = every stale/blocked step, the Updates card's single button). `backend.refresh_exec.plan_chain()` — read-only DAG walk from the seed pulling in stale ancestors; claims nothing, starts nothing, safe to call on every keystroke. 400 on a bad seed. TODO-310 P4: also returns `advisories[]` (`{queue_id, count, step_id, kind queue/publish}`) for the preview dialog — advisory text only, never a gate. |
| POST | `/api/refresh/chain/start` | Same body shape as `/preview`. Re-plans server-side (never trusts a client-side plan) and starts `run_chain_claimed` in a background thread. 409 if the re-plan finds anything in `blocked_by_running` or the chain job is already claimed; `{"status":"noop"}` if nothing is left to run; otherwise `{"status":"started","steps":[...]}`. |
| GET | `/api/refresh/chain/status` | `backend.refresh_exec.get_status()` — running chain's progress snapshot, including per-step `sub_progress`. |
| POST | `/api/refresh/chain/stop` | Request that the active chain stop as soon as possible; returns the post-stop status snapshot. |
| GET | `/api/refresh/chain/history` | `refresh_chain_runs` rows, newest first. Query param: `limit` (default 10). Each row's `steps_json` is parsed into `steps` before returning. |

### LB Missing (confirmed non-existent entries)
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/lb_missing` | List all lb_missing rows ordered by lb_number. |
| POST | `/api/lb_missing` | **Curator-only.** Add entry. Body: `{lb_number, confirmed_date?, notes?}`. Returns `{ok, lb_number}`. |
| DELETE | `/api/lb_missing/<lb>` | **Curator-only.** Remove entry; immediately reconciles lb_master status. Returns `{ok, lb_number}`. |

### Dylan Performances
| Method | Route | Description |
|--------|-------|-------------|

### Bob Dylan Setlist Scraper (`backend/bobdylan_scraper.py`, `bobdylan_shows`/`bobdylan_setlist`)
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/bobdylan/update` | Start background discover + scrape of bobdylan.com setlists. |
| POST | `/api/bobdylan/discover` | Start background sitemap URL discovery (no page scraping). |
| POST | `/api/bobdylan/scrape` | Start background scrape of unscraped show pages. |
| POST | `/api/bobdylan/stop` | Signal the active bobdylan scrape worker to stop. |
| GET | `/api/bobdylan/status` | Current bobdylan scraper progress state. |
| GET | `/api/bobdylan/show` | bobdylan.com show record and setlist for a given date. |
| GET | `/api/bobdylan/stats` | Counts for `bobdylan_shows` coverage. |

### Setlist.fm Integration (`backend/setlistfm.py`, `setlistfm_shows`/`setlistfm_setlist`)
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/setlistfm/key` | Store the setlist.fm API key. Body `{api_key: str}`. |
| GET | `/api/setlistfm/key` | Whether an API key is configured (never returns the key itself). |
| POST | `/api/setlistfm/update` | Start background fetch from setlist.fm. New and changed shows are stored; stops at the first unchanged page unless `{force: true}`, which reads all ~210 pages (~6 min) and removes shows deleted there. |
| POST | `/api/setlistfm/stop` | Signal the active setlistfm worker to stop. |
| GET | `/api/setlistfm/status` | Current setlistfm worker progress state. |
| GET | `/api/setlistfm/show` | setlist.fm show + structured setlist for a given date. |
| GET | `/api/setlistfm/stats` | setlist.fm coverage counts. |

### TapeMatch Family + Pairs Sync
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/tapematch/sync` | Ingests `tools/tapematch/observations.db` into `recording_families`/`tapematch_family_meta` then `tapematch_pairs` (chained, one trigger). Manual trigger only. Returns `{ok, dates_processed, families_written, recordings_linked, pairs_synced, pair_dates, errors}`. |
| GET | `/api/tapematch/families` | Flat list for client-side merge by `lb_number`. Returns `[{lb_number, fam_id, fam_label, fam_conf, fam_by, concert_date}]`. |
| GET | `/api/tapematch/pairs?date=` | One date's `tapematch_pairs` rows for the similarity matrix: `{date, run_id, pairs: [{lb_a, lb_b, corr, emb_score, fp_score, same_family, similarity_pct, human_judgment, human_notes, ab_eligible, lb_says_same, lb_relation_text, windowed_frac, hiss_median}]}`. `human_*`, `ab_eligible` (TODO-231/233), `lb_says_same`/`lb_relation_text` and `windowed_frac`/`hiss_median` read LIVE (best-effort) from observations.db; null on lock/missing. Neither the LB-page claim nor the two secondary-evidence metrics are in `tapematch_pairs` — they ride the same enrichment read so ScreenTapeMatchCuration's matrix can mark conflicts (`lb_says_same && !same_family`) and its dossier can draw the §8 evidence bars. All six enriched columns post-date observations.db's first schema, so they are probed with `PRAGMA table_info` — an older DB nulls exactly the columns it lacks rather than raising and collapsing the whole enrichment (`ab_eligible` included). `ab_eligible` is resolved per pair via `ab_clips.get_pair_source_info` (each pair's own latest common tapematch run) + the speed-kind and post-2026-07-06 run gates, matching what `POST /api/ab_clip` will accept — not the (possibly stale) run_id synced into `tapematch_pairs`. 200 with `pairs: []` for un-synced dates. |
| POST | `/api/tapematch/pairs/judgment` | Curator match feedback (TODO-215). Body `{date, lb_a, lb_b, run_id?, judgment, notes?}`; `judgment` ∈ `confirmed_same\|confirmed_different\|uncertain\|lb_wrong` or null to clear. Writes `human_judgment`/`human_notes` into observations.db pairs (read-write). 400 `bad_judgment`/`missing_fields`, 404 `no_run`/`pair_not_found`, 409 `locked`. |
| GET | `/api/tapematch/analysis?date=` | Best run's `analysis.md` for a date: `{date, run_id, verdict: {needs_review, reason}\|null, analysis_md\|null}`. 409 `locked` when observations.db is write-locked. |
| GET | `/api/tapematch/sources?date=` | Per-recording speed/lag facts for the curation screen's §6 speed & lag strip: `{date, run_id, sources: [{lb_number, speed_kind, speed_ppm, family_id, folder_name, lag_ref_lb}]}`, read live from observations.db's `sources`. Source-shaped rather than pair-shaped, hence its own route — and the only tapematch view with something to show on a single-recording date. Rows come from the LATEST run holding sources for the date (same rule as `ab_clips.get_source_info`), not the possibly-stale run_id synced into `tapematch_pairs`, so a rerun's new `speed_kind` shows immediately. Columns probed with `PRAGMA table_info`; a missing/locked DB or an unanalysed date returns `sources: []` with a null run_id rather than an error. |
| GET | `/api/tapematch/report?date=` | Best run's `report.md` for a date (curation screen §11): `{date, run_id, run_dir, report_md\|null}`. Same run resolution and read-only disk read as `/api/tapematch/analysis` — the two documents are siblings in the run's archive dir — plus `run_dir`, which the sheet header prints so a curator can find the file on disk. `report_md` null (run_id/run_dir still populated) when the run predates the report writer; all four null when the date has no run. 409 `locked`. |
| GET | `/api/tapematch/runs?date=` | Every run recorded for a date, newest first (curation §12's two run pickers — 1989-06-04 has 17): `{date, runs: [{run_id, run_at, n_sources_db, n_sources_found, n_sources_ran, n_families, duration_sec}]}`, straight off observations.db's `runs` table with the optional columns probed. `runs: []` for an unknown date or an absent/locked DB. |
| GET | `/api/tapematch/run_snapshot?date=&run_id=` | One named run's own `sources` + `pairs` rows for the §12 diff: `{date, run_id, run: {...}|null, sources: [{lb_number, family_id, folder_name, speed_kind, speed_ppm}], pairs: [{lb_a, lb_b, corr, emb_score, windowed_frac, hiss_median, fp_score, family_id_a, family_id_b, tapematch_verdict, human_judgment}]}`. The named run, never the latest — comparing two runs is the whole point. The diff itself is computed in the renderer (README §12: neither run is mutated by viewing). Unknown run → `run` null + empty lists; 400 `missing_fields`. |
| GET | `/api/tapematch/dates` | Left-rail summary, date DESC: `{dates: [{date, run_id, n_lbs, n_pairs, has_analysis, needs_review, location, curated, curated_at}]}`. `location` resolved via the date's LB numbers (entries.date_str is US-format, never joined on). has/needs fields null when observations.db missing/locked. `curated`/`curated_at` come from the app DB's `tapematch_date_curation` (see the accept route below) — the curation screen's fourth triage state, which wins over conflict/review because it is the curator's own terminal verdict, and which survives a locked observations.db unlike the has/needs fields. |
| POST | `/api/tapematch/dates/accept` | Curation screen §3 `Accept families` (design handoff Q4). Body `{date, run_id?, note?}`; run defaults to the date's best run. Upserts one row per date into the app DB's `tapematch_date_curation` (USER table) — **not** observations.db, because nothing in the tapematch pipeline reads an accept and a nightly batch holding that DB must not be able to block one. observations.db is still read (read-only) to resolve the run, count `pairs.human_judgment` server-side for `n_judged` (never taken from the client), and copy `runs.n_families`. Re-accepting replaces the row. 200 `{ok, date, run_id, accepted_at, n_judged, n_families}`; 400 `missing_fields`; 404 `no_run`; 409 `locked` (only from the observations.db read). |
| GET | `/api/tapematch/crawl/status` | Read-only crawl status (mirrors `tools/tapematch/crawl_status.sh`): `{running, pid, runs_on_disk, distinct_dates, log_tail}`. |
| POST | `/api/tapematch/crawl/start` | Launches the detached library crawl via `crawl_start.sh` (script is the single-instance authority). Optional body `{min_entries?, allow_missing?}` → script flags. 200 `{ok, message}`; 409 `already_running` when the script's pgrep guard refuses; 400 bad body. |
| POST | `/api/tapematch/crawl/stop` | Stops the crawl via `crawl_stop.sh` (SIGINT, no-op if idle — always 200 `{ok, message}`). |
| GET | `/api/tapematch/dup_encodes` | Likely-duplicate-encode curation leads (TODO-210b): same-date pairs with byte-identical `metric_json` within one scan_id. `{candidates: [{date, lb_a, lb_b, scan_id, same_family, reason}]}`. Read-only, never auto-merges; no GUI yet (TODO-215). |
| GET | `/api/tapematch/rarity` | Source-tape rarity per analysed LB (TODO-335): flat list `[{lb_number, fam_id, concert_date, copies, only_known_copy, unanalysed_on_date}]` from `recording_families` via `backend/rarity.py`. `unanalysed_on_date` = non-compilation entries on the date with no family (a copy may exist unmeasured). Read-only; feeds the Library 'Only copy' badge. Census report: `tools/tapematch/rarity_census.py` -> `docs/RARITY_CENSUS.md`. |
| POST | `/api/ab_clip` | Aligned A/B listening (LISTENING §2, TODO-231/232/233). Body `{date, lb_a, lb_b, t_sec?, dur_sec?}` (`dur_sec` clamped 5-60, default 20; `t_sec` OPTIONAL — omit it and the backend auto-picks a quiet-vocal start point per the LB curator method via `ab_clips.auto_pick_t_sec`/`pick_start_frame` over a `concert_ranker` TrackCache, returning the chosen value in `t_sec`, TODO-232). Eligible pairs: both sources' `speed_kind ∈ {reference, aligned, constant-speed-offset}` in observations.db `sources` (latest common run) from a run on/after the 2026-07-06 confidence gate (`is_run_eligible`, TODO-233). Maps `t_sec` to each source's local offset via `trim_head + t*factor` (factor from `speed_ppm`); a constant-speed-offset source is resampled to reference speed (`asetrate`/`aresample`) and both clips are RMS level-matched to -20 dBFS (TODO-232). Extracts WAV clips (16-bit/44.1k/stereo, may span track boundaries) from `my_collection.disk_path` via `backend/ab_clips.py`, caches in `data/ab_clips/` (LRU-pruned to 40). Returns `{date, lb_a, lb_b, t_sec, dur_sec, clip_a, clip_b}` (`/api/ab_clip/<name>` URLs). 400 `bad_request`/`t_out_of_range`, 404 `pair_not_found`/`folder_missing`, 409 `not_eligible`/`locked`. |
| GET | `/api/ab_clip/<name>` | Serves one cached A/B WAV clip from `data/ab_clips/`. 404 `clip_not_found` if pruned/absent. |
| GET | `/listen/` | "Which copy sounds better?" page and its clips, from `data/exports/ab_prefer/` (built by `tools/ab_listen_page.py --prefer N`). Served by the app so that it can save choices. |
| GET, POST, DELETE | `/api/listening/choices` | The user's choices from that page (`listening_choices`). GET `{choices: [{concert_date, lb_a, lb_b, preferred_lb, note, decided_at}]}`; POST `{date, lb_a, lb_b, preferred_lb, note?}` (`preferred_lb` null = no audible difference, replaces an earlier choice); DELETE `{lb_a, lb_b}`. |
| GET, POST, DELETE | `/api/listening/verdicts` | Same tape or not, from a page built with `tools/ab_listen_page.py --name NAME` and served at `/listen/NAME/` (`listening_verdicts`). GET `{verdicts: [{concert_date, lb_a, lb_b, verdict, note, decided_at}]}`; POST `{date, lb_a, lb_b, verdict, note?}` (`same`, `different`, `unsure`); DELETE `{lb_a, lb_b}`. |
| GET | `/api/bobtalk/<int:lb>` | Located Olof bobtalk quotes for one recording (TODO-303). Joins `bobtalk_locations` back to `olof_events.bobtalk` at read time, so each quote's text comes from Olof's block and is never stored twice. Low-confidence matches are EXCLUDED unless `?all=1` — an unresolved match must degrade to "no play button", not to one that jumps to the wrong moment. Returns `{lb, event_id, quotes: [{quote_index, text, t_start, dice, runner_up, confident, model}]}`; an empty list is normal for a recording that has not been through the locate pass. |
| POST | `/api/bobtalk/clip` | Cuts the audio for one located quote on demand. Body `{lb, t_start, dur_sec?}`. Resolves tracks through tapematch's `ingest.list_tracks` ordering (rglob, directories first, natural sort) because a stored `t_start` is an offset into that exact concatenation and plain glob would miss `d1/`-style disc layouts. Reuses the A/B clip cache and its range-capable `/api/ab_clip/<name>` serving route. |

### Derived-Data Recompute
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/derived/recompute` | SSE-streamed chained recompute: `tools.parse_lineage.run()` → `tools.attribute_tapers.run()` → `tools.compute_show_picks.run()` in canonical order (finding F1/F5, `instructions/SPEC_INTEGRATION_NOTES.md`). Events: `start`/`done` (with per-step `stats`)/`skipped` (module not importable — later phase not shipped)/`error` (aborts chain)/`chain_done`. Manual trigger only (onboarding "Done" step + curator recompute button); not curator-gated — rewrites only USER-tier derived tables (`entry_lineage`, `taper_attributions`, `show_picks`, `song_canonical`/`song_performances` — `backend.song_index.run()` appended as 4th step 2026-07-11, TODO-230). |
| GET | `/api/songs?q=` | Song-centric index (LISTENING §3, TODO-230): distinct songs from `song_performances`, most-performed first; `q` = substring filter on canonical/norm. Returns `{songs: [{song_norm, canonical, n_performances, n_concerts, n_dates_with_recordings, first_date, last_date}]}` (`n_dates_with_recordings` via `show_picks.concert_date_iso`). |
| GET | `/api/songs/performances?song=` | Every performance of one `song_norm`: `{song_norm, canonical, performances: [{date_iso, event_id, event_type, venue, city, is_encore, take_status, recordings: [{lb_number, pick_rank, abs_grade}]}]}` — venue/city from `olof_events`, recordings via `show_picks` + latest quality scan. 404 unknown. |
| POST | `/api/songs/alias` | Curator-only (403). Body `{alias, canonical}` — normalises alias, upserts `song_canonical` `source='curator'` (sticky against re-seeding), re-runs the song_performances recompute. |

### Show Detail (`backend/gap_analysis.py`; formerly TODO-256's Gaps View, `archive/specs/FABLE_GAPS_VIEW.md`)
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/shows/<iso>/olof` | Drill-down for one date: full `olof_events` rows, exact-date `entries` (lb_number/rating/status/taper_name), month-partial candidate entries, `recording_families` on that date if the table exists. Backs the Library DetailPanel's Olof tab for `uncirculated`/`upcoming` (recording-less) performance rows. Renamed off its original route when the standalone Gaps screen was retired — its coverage grid became the Library performance lens's `coverage` field/`uncirculated` view/Coverage facet, fed by `gap_analysis.uncirculated_dates()` via `db.get_performances`. |
| GET | `/api/timeline/summary` | Decade-by-decade rollup, computed live (no derived table — `backend/timeline.py`). Concert-only `olof_events` grouped by `date_str`, best letter-grade per decade via `GRADE_RANK`. Returns `{available, generated_at, decades: [{decade, label, night_count, circulating_count, best_grade}]}`; `available: false` (HTTP 200) when `olof_events` is absent. |
| GET | `/api/timeline/decade/<int:decade>` | Tours whose earliest show falls in that decade: `{available, decade, label, tours: [{tour_name, start_date, end_date, night_count, circulating_count, best_grade}]}`, sorted by start date. |
| GET | `/api/timeline/tour` | `?name=<tour_name>&decade=<int>` (query params — tour names carry spaces, aren't globally unique). Night-by-night: `{available, tour_name, decade, nights: [{date_iso, venue, city, best_grade, circulating}]}` — three states: graded (best_grade set), held-but-ungraded (best_grade null, circulating true → dossier exists), no-tape (circulating false). |

### Show Dossier (TODO-257, `instructions/FABLE_SHOW_DOSSIER.md`)
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/dossier?date=&location?=&channel?=` | `backend.dossier.build_dossier()` — everything the app knows about one date: show identity, historical context (`olof_chronicle`/bobtalk/notes/lineup), rarity-flagged setlist (`song_performances` all-time counts; `only`/`first`/`last`/`rare` at ≤10 performances), sources grouped by `recording_families`/`tapematch_family_meta` with taper credit (`taper_attributions`, conflicted rows skipped), lineage notes (`entry_lineage`), pick ranking + evidence (`show_picks`), quality verdicts (`quality_recording_scores`), curated-list endorsements, alt-fileset counts (`checksums` xref), and a rank-1 `recommendation`, plus (TODO-342 C25) an additive `view` — the anchor view model from `backend.dossier_anchors.build_view()` (absent only if view assembly raised, which is logged). Every section is feature-detected and omitted (never null-faked) when its source table is absent or empty — a fresh install still returns a valid, smaller dossier. Ambiguity is detected via distinct `olof_events.venue` values for the date (not `entries.location`, which is noisy free text with many spellings of the same real venue) — HTTP 300 with `{ambiguous, date_iso, candidates}` when more than one exists and `location` wasn't given. `channel='public'` (default) reduces any `entries.status='private'` source to `{lb, private: true}` only; `channel='full'` includes everything. Disk paths, collection ownership, friend data and wishlists are never touched. |
| GET | `/api/dossier/html` | Same params as `/api/dossier` plus `sections?=` and `local_analysis?=`. Self-contained, print-first HTML render (`backend/templates/dossier.html`, Flask's built-in Jinja — first template in the repo) via `backend.dossier.filter_dossier_sections()`. `sections=context,setlist` toggles those two sections; `local_analysis=0` strips pick/quality/curated/family-confidence and the recommendation, leaving outward-facing facts only. Returned as an HTML attachment (`dossier-<date>.html`); zero external URLs, `@media print` rules for clean pagination. |
| GET | `/api/dossier/bbcode` | Same params as `/api/dossier/html`. Compact BBcode digest (`backend.dossier.render_bbcode()`) for forum posts — shares the same filtered view as the HTML route so the two can never disagree. Returns `{text}`. |
| GET | `/api/picks/for/<lb>` | One LB's `show_picks` row: `{concert_date, lb_number, pick_score, pick_rank, evidence, computed_at}` with `evidence` parsed from `evidence_json` (F3 record shape). 204 when no row (pre-recompute, or entry has no usable date). Feeds DetailPanel's Picks tab / `EvidenceList`. |
| GET | `/api/picks?date=` | All `show_picks` rows for one ISO date (`YYYY-MM-DD`, matched on `concert_date_iso`), rank-ordered, evidence parsed (LISTENING §9). |
| GET | `/api/picks/tonight` | Rank-1 picks whose `concert_date_iso` falls on today's month-day across all years (`?mmdd=MM-DD` override for testing), best `pick_score` first. Returns `{mmdd, candidates: [{lb_number, year, concert_date_iso, location, rating, pick_score, description}]}`; empty candidates is a normal 200. Feeds the Home "Tonight in Dylan history" card. |

### Taper Attribution (FABLE_TAPER_ATTRIBUTION phase 2)
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/tapers/attributions/<lb>` | One LB's `taper_attributions` row: `{lb_number, attribution: {taper_normalised, confidence, evidence, conflict, confirmed_at, computed_at} \| null}` with `evidence` parsed (F3 record shape). 200 with `attribution: null` when no row. Feeds DetailPanel's Taper tab / `EvidenceList`. |
| GET | `/api/tapers/attributions?confidence=&taper=&conflict=1&kind=` | Filtered list with parsed evidence, ordered by `lb_number`. `taper` accepts raw or canonical names (normalised server-side). `kind` sub-classifies conflict rows: `mention` drops series-vs-series conflicts (two legit taper series on one over-merged family — the un-pickable TODO-234 bucket) leaving the genuine hand-review queue; `series` keeps only them; 400 on any other value. The `/taper-review` page fetches `conflict=1&kind=mention`. Open (no curator gate). |
| POST | `/api/tapers/attributions/<lb>/confirm` | Curator-only. Body `{taper?}` (else sourced from the existing attribution row; 400 if neither). Upserts a sticky `taper_confirmations` 'confirm' row (MASTER, F2) and immediately upserts `taper_attributions` to `confidence='confirmed'` — recompute-equivalent, so a later `/api/derived/recompute` is a no-op for this lb. Taper must be in the known-taper universe. |
| POST | `/api/tapers/attributions/<lb>/reject` | Curator-only. Body `{taper?}`. Upserts a sticky 'reject' row and deletes the matching `taper_attributions` row (same pair-match rule as recompute's `_apply_rejects`); future recomputes stay suppressed via `taper_confirmations`. |
| POST | `/api/tapers/attributions/<lb>/unresolved` | Curator-only. No body. "Can't determine" verdict for a genuine historical conflict (same recording documented with two different tapers, no ground truth): upserts a sticky `taper_confirmations` 'unresolved' row and deletes the `taper_attributions` row so the entry shows no pill and leaves the review queue. Suppressed across recomputes via `_apply_unresolved` (drops every taper for the lb, not just one). Reversible — a later confirm/reject overwrites the row. |
| GET | `/api/tapers/review?state=&confidence=&conflict=&kind=&taper=&q=&attributed=&limit=&offset=&sort=` | TODO-312. One page of the curation console's entry view: `{rows, total, limit, offset, counts}`. Rows join `entries` → `taper_attributions` → `taper_confirmations`, so each carries date/location/parsed-taper/source-chain alongside the derived attribution and any sticky decision — the console needs no per-row `/api/entry/<lb>` call. `state` ∈ `any\|undecided\|confirm\|reject\|unresolved` (`undecided` = no `taper_confirmations` row). `attributed=0` surfaces the ~8k entries with no attribution at all; `=1` only those with one. `q` matches `lb_number` exactly when all-digits, else a substring over taper/date/location/parsed-taper. `sort` ∈ `lb\|date\|taper\|confidence`, `-` prefix descends; `date` sorts via a SQL rewrite of `entries.date_str` (`M/D/YY`, two-digit year pivoting at 40) to `YYYY-MM-DD`, since it sorts wrong as text. `limit` clamps to ≤500. `counts` are facet totals with each facet's own dimension left open, so a chip's number is what switching to it would yield. 400 on bad `state`/`sort`/`kind`. Open (no curator gate). |
| GET | `/api/tapers/review/tapers?state=&confidence=&conflict=&q=` | TODO-312. Per-taper rollup for the console's grouped view: `{tapers: [{taper, total, confirmed, propagated, inferred, conflicts, decided, undecided, first_date, last_date}]}`, one GROUP BY over the same join, ordered by `undecided` desc. Restricted to rows that have an attribution. This is the alias-variant/outlier spotting surface. Open. |
| GET | `/api/tapers/curation?state=&confidence=&conflict=&taper=&q=&attributed=&tuit=&family=&agreement=&limit=&offset=&sort=` | One page of the `/taper-curation` workbench: per entry, the LB text + full description, the `entry_lineage` parse, the attribution + evidence, the curator decision, the TUIT recording (`null` = never scraped), the TapeMatch family with `best_similarity`/`pair_count`, the known-alias hits found in the text, and the derived `agreement` verdict (agree/conflict/tuit_only/lb_only/attr_only/none). `confidence=none` selects unattributed rows; `tuit` is scraped/not_scraped/has_taper/taper_only; `family` is has/none/review. `agreement` is computed, so it resolves over a cheap projection first and only the page's LBs are re-selected in full. 400 on a bad enum/sort. Open (no curator gate). |
| GET | `/api/tapers/curation/isolated?kind=&q=&limit=&refresh=1` | The two texts-that-never-became-a-credit populations, grouped by canonical with variants, entry counts and sample LBs. `excluded` = resolves to a vocabulary-barred canonical (`_NOT_TAPER` builtins, `user_taper_flags`) — only recoverable from raw description text, since the parser drops those names before `entry_lineage`, so it is a full-corpus regex scan (~12s) cached on an entry-count/vocabulary fingerprint; `refresh=1` forces a rescan. `unknown` = normalises to nothing the vocabulary knows. Open. |
| GET | `/api/tapers/curation/tapers` | Per-canonical rollup across attribution tiers, curator decisions and TUIT tag counts, ordered by undecided count. Open. |
| GET | `/api/tapers/curation/tuit_candidates?include_decided=&limit=&offset=` | Recordings where entries has no credible taper and TUIT names one, with TUIT provenance; read-only (TODO-339). |
| GET | `/api/qc/summary` | TODO-342 Phase 2b (`backend/qc/review.py`). Per rule: description, default severity, counts by severity × status, last `qc_runs` row; plus total open (open+confirmed) errors and warnings and the last run time. Open. |
| GET | `/api/qc/findings?rule=&severity=&status=&entity_kind=&date=&q=&page=&page_size=` | One page of `qc_findings`, newest `last_seen` first, each row with `affected_dates` (ISO dossier dates the entity touches) and `shows_affected`. `date` filters on affected dates (computed, so resolved before paging); `page_size` ≤ 200. Open. |
| GET | `/api/qc/findings/<id>` | One finding: parsed evidence, rule description, `quarantined`, a rule-family `context` panel (taper attribution + entry + TUIT tapers · Olof raw text vs parsed songs · `venue_geocoded` row · entry row · family meta + members · staleness evidence) and `affected_dates`. 404 when missing. Open. |
| GET | `/api/qc/decisions?page=&page_size=&finding_id=` | `qc_decision_log`, newest first, optionally one finding's history. Open. |
| POST | `/api/qc/findings/<id>/decision` | TODO-342 Phase 2b C12 (`backend/qc/decisions.py`), curator-only. Body `{status: 'confirmed'\|'false_positive', note?}`. Legal from `open`/`confirmed`/`false_positive`; `fixed`/`corrected` → 409. `false_positive` binds to the finding's current `evidence_hash` — `qc/store.run_rule` reopens it if the evidence changes on a later run. 404 unknown id, 400 bad status. |
| POST | `/api/qc/findings/bulk` | Curator-only. Body `{ids: [int], status: 'confirmed'\|'false_positive', note?}` — one rule per batch (400 on a mixed-rule batch, nothing written), all-or-nothing. |
| POST | `/api/qc/corrections` | Curator-only. Body `{finding_id, field, corrected, reason?, original?}` — inserts a `corrections` row and moves the finding to `corrected`. 404 unknown finding, 409 illegal transition. |
| POST | `/api/qc/releases/<title_key>` | TODO-342 C19 (`backend/qc/decisions.py` `classify_release`), curator-only. Body `{official: bool, note?}` — upserts `release_classifications` (wins over `backend/assets/official_releases.json`) and immediately closes (`fixed`) any open/confirmed/false_positive `R-R1` finding sharing that `title_key`; 400 on a non-bool `official`. |
| POST · GET | `/api/qc/run` | Curator-only POST starts a rules run (`backend/qc/jobs.py`, `JobState`-backed like `backend/ranker_jobs.py`), body `{rule_id?}` for one rule or all; 409 if already active, 400 unknown rule_id. GET (open) polls progress/result. |
| GET | `/api/tapers/decisions?lb=&limit=` | TODO-312. `taper_decision_log` rows newest-first (joined to `entries` for date/location), scoped to one LB or the global recent feed. `limit` clamps to ≤1000. Open. |
| POST | `/api/tapers/attributions/bulk` | TODO-312, curator-only. Body `{action: 'confirm'\|'reject'\|'unresolved', lbs: [int], taper?, note?}`. Applies each LB independently through the single-LB engine functions with `source='bulk'`, returning `{results: [{lb, ok, error?}], ok_count, fail_count}` — one bad row (e.g. a taper outside the known-taper universe) does not sink the batch. 400 on a bad action, an empty `lbs`, or a batch over 500. |
| POST | `/api/tapers/decisions/<log_id>/revert` | TODO-312, curator-only. Undoes one logged decision by replaying its recorded `prev_action`/`prev_taper` through the matching engine function (`source='revert'`, itself logged, so the trail stays append-only). A NULL `prev_action` instead deletes both the `taper_confirmations` and `taper_attributions` rows and returns `needs_recompute: true`. Returns `{log_id, lb_number, restored, attribution, needs_recompute}`; 400 on an unknown log id. |
| GET | `/api/tapers/vocabulary` | TODO-313. The canonical-centric master taper list: `{tapers: [{canonical, aliases: [{alias, origin}], alias_count, origin, in_universe, not_taper_origin, flag, note, attributions, confirmations}], counts}`. Groups the flat alias table by canonical and unions in `_NOT_TAPER` plus any flagged names — 32 of the 35 shipped exclusions (`dolphinsmile` among them) are never alias *values*, so grouping the alias table alone would hide them and leave the call un-reversible from the UI. `not_taper_origin` (`builtin`/`user`/None) distinguishes a shipped judgement from a local one. Reloads the merged tables first, so it never serves a stale import-time snapshot. Open (no curator gate). |
| POST | `/api/tapers/vocabulary` | TODO-313, curator-only. Body `{name, note?}` — registers a brand-new canonical taper. A new taper is just an alias whose canonical is itself, so this delegates to `add_taper_alias` rather than inventing a second way for a name to enter the vocabulary. 400 on a blank name. |
| POST | `/api/tapers/vocabulary/<canonical>/flag` | TODO-313, curator-only. Body `{is_taper: bool, note?}` to set a `user_taper_flags` override, or `{clear: true}` to drop it and fall back to the shipped `_NOT_TAPER` default. Returns `{canonical, action, in_universe, needs_recompute: true}` — excluding a taper does not retract attributions already computed under it. 400 if neither field is given. |
| POST | `/api/tapers/vocabulary/merge` | TODO-313, curator-only. Body `{source, target}` — merges one canonical into another, or renames it (a target that doesn't exist yet). Repoints user alias rows, writes user 'add' overrides for builtin alias keys (the builtin table is code and is never edited), and rewrites `taper_confirmations` — leaving those behind would point sticky MASTER-tier decisions at a canonical nothing resolves to any more. Derived `taper_attributions` are deliberately *not* rewritten; the next recompute rebuilds them, and `attributions_pending` says how many are stale until then. 400 on blank/equal names or an unknown source. |
| GET | `/api/tapers/aliases` | Merged known-taper alias table (TODO-241): `{entries: [{alias, canonical, origin: builtin\|user}], suppressed: [alias_norm], counts}`. Reloads from `user_taper_aliases` first, so it always reflects the DB. Open (no curator gate). |
| POST | `/api/tapers/aliases` | Curator-only. Body `{alias, canonical, note?}`. Upserts an 'add' override, reloads the merged tables + `taper_attribution`'s alias index. 400 on missing/blank fields. |
| DELETE | `/api/tapers/aliases/<alias>` | Curator-only. Deletes a user 'add' row outright, or upserts a 'remove' row to suppress a builtin key (`result: deleted\|suppressed`); 404 if neither. Existing attributions are only re-scored by a later `/api/derived/recompute` (button on `/taper-review`). |

### Curated Lists
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/curated_lists` | All curated lists with entry counts. Open (no curator gate). |
| POST | `/api/curated_lists` | Curator-only. Create-or-fetch a list. Body `{name, label?, source?}`; 400 on missing name. |
| DELETE | `/api/curated_lists/<name>` | Curator-only. Delete a list and all its entries; 404 if no such name. |

### Library — Performance/Show Grouping
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/library/performances` | `db.get_performances()` — groups `entries` by raw `(date_str, location)` into shows for the Library screen's performance lens (TODO-150 step 5). `lb_category = 'concert'` entries are always grouped — as of TODO-151 (2026-06-18) this includes dates only known via `dylan_performances` category `GUEST` (guest spot at another artist's show) or `NET` (Never Ending Tour era), both now mapped to `'concert'` in `_PERF_CATEGORY_MAP`; when `bobdylan_shows` has no row for the date, `venue` falls back to `dylan_performances.venue`. `lb_category = 'unknown'` entries are ALSO grouped when they have a fully-specified date + non-blank location, flagged `confirmed: false` (degraded fallback for whatever `dylan_performances` still doesn't cover, e.g. category `FILM` — ~19 shows after the GUEST/NET fix, down from 198). Other non-concert categories (radio/tv/interview/studio/etc.) and bare 'unknown' rows (no date or no location) stay recording-lens-only. Cross-references `bobdylan_shows` (venue/setlist key/track count), `dylan_performances` (venue fallback), `setlistfm_shows` (tour; as of TODO-290/162 P5a dates setlistfm leaves blank fall back to `olof_events.tour_name` — setlistfm always wins, +757 dated shows gained a tour), `bootleg_titles` (release title). Returns `[{id, date, disp, year, venue, city, status, recordings: [{lb, lbNumber, src, rating, status}], dow?, tour?, setlist?, tracks?, title?, confirmed?}]` — optional keys omitted (not null-faked) when no source data exists; `confirmed` omitted (true by default) except `false` on degraded unknown-only rows. TapeMatch family data is **not** joined in; the GUI merges `/api/tapematch/families` client-side by `lb_number`, same pattern as `/api/collection/prefetch`. As of 2026-07-09 (FABLE_UNIFIED_RANKING phase 3, finding F4) each recording also carries flat optional `pickRank` (`show_picks.pick_rank`, 1 = recommended), `absGrade` (latest Concert Ranker scan grade), and `curated` (curated-list names) — omitted when the signal doesn't exist for that LB. |
| GET | `/api/library/badges` | `db.get_pick_badges()` — flat `{lb_number: {pickRank?, absGrade?, curated?, taperConfirmed?, taperPropagated?, taperReview?}}` map (`taperPropagated` = canonical taper for conflict-free `confidence='propagated'` rows → outline pill, TODO-242 decision 2026-07-16; also merged into `/api/library/performances` recordings) so the **recording** lens (sourced from `/api/search` + `/api/collection/prefetch`, which join none of `show_picks`/`quality_recording_scores`/`curated_lists`/`taper_attributions`) can surface the same badges the performance lens gets inline. Reuses the exact loaders `get_performances()` uses; only LBs with a signal appear, absent fields omitted; empty on a fresh install pre-recompute. GUI merges it client-side by `lb_number`, same pattern as `/api/tapematch/families` (SPEC_INTEGRATION_NOTES.md F4, TODO-212). |

### Olof Björner (Still On The Road + Yearly Chronicles — TODO-162 P5a, local-only tables)
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/olof/date/<date_str>` | Everything Olof's corpus knows about an ISO show date: `{date_str, events: [olof_events row + songs: [{position, song_title, credits, is_encore, take_number, take_status, annotations, released_on}]], chronicle: [...], new_tapes: [...]}`. Lists are empty (never 404) — olof_* is local-only, most installs have no data. Feeds DetailPanel's Olof tab. |
| GET | `/api/olof/event/<int:event_id>` | One `olof_events` row (all columns incl. bobtalk/raw trailers) + ordered `songs`. 404 if unknown. |
| GET | `/api/olof/chronicle/<int:year>` | `{year, entries: [olof_chronicle rows]}` in seq order — year-timeline surface. |
| GET | `/api/olof/status` | `{pages, events, songs, chronicle_rows, new_tapes, chronicle_years, max_dsn_year}` — the GUI gates all Olof UI on `events > 0`. |
| GET | `/api/olof/bobtalk_search` | Full-text search over `olof_events.bobtalk`/`notes` (`?q=` min 2 chars, `limit` capped 200; LIKE with escaped wildcards). Returns `{q, hits: [{event_id, date_str, venue, city, country, event_type, concert_no_net, field, snippet}]}` — bobtalk hits before notes hits. Feeds the Library lens BobTalk search (TODO-226 Part A). |
| POST | `/api/olof/compare` | Setlist-vs-folder comparison. Body `{date_str, titles?: [...], lb_number?}` (`lb_number` resolves titles server-side from `entries.setlist` free text). Returns `{olof_event_id, olof_setlist, matches: [{input_title, matched_position, matched_title}], olof_missing, match_pct, recording_info, recording_kind, recording_mins}`. Order-independent matching via `db.normalize_title_for_match` (cp1252 apostrophe fold, case/punctuation collapse, leading-"The" strip) + conservative containment. 400 without date_str or resolvable titles. |

### Setlist Fingerprinting (TODO-225, `backend/setlist_fingerprint.py`)
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/fingerprint/scan` | (Re)scans candidate entries (no clean date, or a `skipped_not_concert` location) and wholesale-rebuilds `setlist_fingerprint_suggestions`. Body `{limit?: int}`. Returns `{candidates_scanned, candidates_matched, suggestions_written, skipped_no_titles}`. Not curator-gated (local-only derived table, like `/api/derived/recompute`); a full-catalog scan takes ~30-40s synchronously. |
| GET | `/api/fingerprint/suggestions` | Query `status` = `pending` (default) \| `dismissed` \| `all`. Returns `{suggestions: [{lb_number, rank, event_id, score, matched_count, entry_song_count, olof_song_count, matched: [...], missing: [...], status, computed_at, entry_date_str, entry_location, event_date, venue, city, region, country, event_type}]}`. |
| POST | `/api/fingerprint/suggestions/dismiss` | Curator-only (403). Body `{lb_number, event_id}` — sets `status='dismissed'`, sticky across rescans. 404 if no matching row. |

### LB Problems (known issues with LB entries)
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/checksum-disputes` | List `checksum_disputes` rows. Query params: `lb=<int>`, `status=<str>` (default `open`, empty for any), `all=1` to include low-confidence set divergences. Returns the full rows. |
| PUT | `/api/checksum-disputes/<id>` | **Curator-only.** Record a verdict. Body: `{status: open\|confirmed\|dismissed\|reference_ok\|alternate, note?}`. Returns `{ok, id, status}`. |
| GET | `/api/lb_problems` | List all lb_problems rows. Optional query param `lb=<int>` to filter to one LB. Returns `[{id, lb_number, notes, added}]`. |
| POST | `/api/lb_problems` | **Curator-only.** Add a problem note. Body: `{lb_number, notes, added?}`. Returns `{ok, id, lb_number}`. |
| PUT | `/api/lb_problems/<id>` | **Curator-only.** Update notes on a row. Body: `{notes}`. Returns `{ok, id}`. |
| DELETE | `/api/lb_problems/<id>` | **Curator-only.** Delete a problem note. Returns `{ok, id}`. |

### Folder Naming
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/folder_naming/standard/<lb>` | Return `{standard_name, lb_status, nft}` — canonical `YYYY-MM-DD Location (LB-XXXXX)[-NFT]` folder name for an LB. Falls back to `LB-XXXXX` when the entry has no metadata. |

### LB Alias (disambiguation — master data)
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/lb_alias` | List all `lb_alias` rows. Optional query param `canonical_lb` to filter. |
| POST | `/api/lb_alias` | **Curator-only.** Add alias. Body: `{alias_lb, canonical_lb, relationship, note}`. Rewrites chains (max 1 hop). Returns `{alias_lb, canonical_lb, rewrote_chain}`. 403 if not curator; 400 on validation error. |
| DELETE | `/api/lb_alias/<alias_lb>` | **Curator-only.** Remove an alias entry. |
| GET | `/api/lb_alias/resolve` | Collapse a list of LB numbers through alias table. Query param `lbs=1,2,3`. Returns `{canonical: [int, ...]}` — de-duped, order-preserving. |

### Folder→LB Sticky Links (user data)
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/folder_link` | Get the sticky link for a folder. Query param `path=...`. Returns `{folder_path, lb_number, linked_at, note}` or `{}` if not linked. |
| PUT | `/api/folder_link` | Set or replace a link. Body: `{folder_path, lb_number, note?}`. Returns `{ok}`. |
| DELETE | `/api/folder_link` | Clear a link. Query param `path=...`. Returns `{ok}`. |

### Entry Listing & Reclassification
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/entries/reclassify` | Re-classify all entries' `lb_category`: the reviewed list, LB's text, then `bobdylan_shows` / `dylan_performances` dates and keywords. |

### Entry Detail
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/entry/<lb>` | Full entry record + checksums + files + `corrections` (latest `corrections` row per field: TUIT fills and curator edits, rendered by the Library detail panel's 'Filled in' zone — TODO-332) |
| GET | `/api/entry/<lb>/files` | List attachment files for entry |
| GET | `/api/entry/<lb>/changes` | Field-level scrape diff history. Query param: `limit` (default 50). Returns `[{field, old_value, new_value, changed_at}]`. |
| GET | `/api/quality/<lb>` | Latest Concert Ranker score for one recording from `quality_recording_scores` (`final_score`/`rank_in_family`/`vetoed`/`verdict_text`/`abs_score`/`abs_grade`), plus a `metrics` sub-dict (stereo/mono + width, `clip_fraction`, `crowd_snr_db`, bass/mud/harsh tonal ratios, source-type flags) banded from `quality_recording_metrics.metric_json` via `concert_ranker.scoring.band_metric()`; 204 if never scanned. |
| GET | `/api/attachment/<lb>/<filename>` | Serve cached attachment file |
| POST | `/api/attachments/reconcile` | Mark `entry_files.downloaded=1` for rows present in `site_inventory`. Returns `{updated: N}`. |
| GET | `/api/attachments/cached` | Grouped downloaded files by LB + total entry count. Returns `{entries: [...], total: N}`. |
| POST | `/api/entry/<lb>/scrape` | Trigger scrape of single entry |

### Search
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/search?q=&field=` | `field`: `all`, `location`, `date`, `description`. Returns all matching entries (no limit). As of 2026-07-09 (BUG-245) each entry also carries `taper_known` (bool) — whether `taper_name` canonicalises into `db._TAPER_UNIVERSE`, the same curated set `taper_attribution.py` uses; the gui_next Library grid's taper pill gates on it so unvalidated free-text guesses (rule-12 parser artifacts) never render as if they were attribution-engine output. |
| GET | `/api/checksums/xref_map` | Return `{lb_number: [xref_values]}` for all LBs with xref checksums. |

### Site Mirror Crawler
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/crawler/start` | Start a full-domain crawl in a background thread. Body: `{scope?, force?, delay_ms?, daily_cap?}`. Returns `{ok}` or `{ok:false, error:"already running"}`. |
| GET | `/api/crawler/status` | Poll crawler state: `{running, stage, current_url, fetched, not_modified, skipped, failed, not_found, queue_size, session_id, message, stop_requested}` |
| POST | `/api/crawler/stop` | Request crawler to stop after current URL |
| GET | `/api/crawler/sessions` | Recent `scrape_sessions` rows. Query: `limit` (max 100, default 20). |
| GET | `/api/crawler/inventory` | Paginated `site_inventory` rows. Query: `status`, `path_prefix`, `limit` (max 1000), `offset`. Returns `{rows, total}`. |
| GET | `/api/crawler/inventory/stats` | Aggregate counts from `site_inventory` grouped by status. |

### Preservation stack
Backed by `backend/preservation.py` — one job at a time, process-wide. See "Preservation stack" under Site Crawler for what each job does.

| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/preservation/start` | Start a job in a background thread. Body: `{job}` — `verify`\|`baseline`\|`linkcheck`\|`snapshot` — plus per-job options: `limit` (baseline), `full`/`sample_size` (linkcheck), `with_db`/`verify_first`/`tar` (snapshot). 409 if a job is running, 400 on an unknown job name. |
| GET | `/api/preservation/status` | Poll job state: `{running, job, stage, message, done, total, started_at, finished_at, result, error, report, mirror}`. `stage` is `idle`\|`running`\|`done`\|`cancelled`\|`error`; `result` is the job-specific summary payload; `mirror` carries snapshot counts and the restore command. |
| POST | `/api/preservation/stop` | Ask the running job to stop at its next checkpoint. Returns `{ok, stopping}`. |
| GET | `/api/preservation/snapshots` | Sealed snapshots on disk, newest first: name, path, created, files, size_bytes, seal, sealed, has_tar. |
| GET | `/api/preservation/reports` | Recent preservation report files. Query: `limit` (max 50, default 10). |
| GET | `/api/preservation/report` | Text of one report. Query: `path` — rejected with 400 if it resolves outside `data/exports/`. |

### Entry Metadata Scraper
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/scrape/start` | Start bulk scrape. Body: `{start_lb?, end_lb?, force?, download_files?, delay_ms?, use_local_pages?}` — omitted options fall back to saved settings. Skips private LBs unless never scraped (no entries row). 409 if a scrape is already running. |
| GET | `/api/scrape/status` | Poll progress: `{running, current_lb, done, total, errors, skipped, last_action, last_source}` |
| POST | `/api/scrape/stop` | Request stop |
| POST | `/api/scrape/private_rescrape` | Force re-scrape all Private LBs (from lb_master) to detect newly-published pages. Returns `{ok, total}`; 409 if a scrape is already running. |
| POST | `/api/scrape/download_pages` | Fetch and cache `data/site/detail/LB-XXXXX.html` for a range of LBs without parsing metadata or writing to the DB. Body: `{start_lb?, end_lb?, force?}`. Returns `{ok, total}`; 409 if a scrape is already running. |

### Bootleg-CD Catalog
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/bootlegs/scrape` | Start a catalog scrape. Body: `{force: bool}`. Returns `{ok, running}`. |
| GET | `/api/bootlegs/scrape/status` | Poll scrape progress: `{running, stage, rows_total, rows_added, rows_changed, rows_removed, message, error}`. |
| GET | `/api/bootlegs` | Paginated filtered list. Query params: `q`, `year_min`, `year_max`, `cd_min`, `cd_max`, `lb_status`, `owned` (true/false), `has_lbbcd` (true/false), `sort_col`, `sort_dir`, `limit` (max 1000), `offset`. Returns `{rows, total}`. |
| GET | `/api/bootlegs/by_lb/<lb>` | All bootleg titles for one LB. |
| GET | `/api/bootlegs/scrapes` | Recent scrape history. Query param: `limit` (default 20). |
| GET | `/api/bootlegs/stats` | Summary: `{total, last_scraped_at, last_status}`. |

### My Collection (CRUD, `my_collection`/`collection_meta`)
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/collection` | All entries in the user's collection. Rows include `xref` (copy-level fileset id, 0 = canonical). |
| POST | `/api/collection` | Add an LB entry to the user's collection. Body accepts optional `xref` (default 0). |
| PATCH | `/api/collection/<lb>` | Update fields on an existing collection entry. |
| DELETE | `/api/collection/<lb>` | Remove an LB entry from the user's collection. |
| POST | `/api/collection/reassign` | Move a filed folder to a different LB (TODO-259). Body `{old_lb, new_lb}` → `db.reassign_collection()`; repoints the `my_collection` row and migrates its `collection_meta`. Validation failures (target absent/already-owned/same-LB) → 400. Surfaced from the Collection screen's right-click "Reassign LB…". |
| GET | `/api/collection/missing` | Collection entries whose `disk_path` no longer exists on disk. |
| GET | `/api/collection/lb_numbers` | All LB numbers currently in the user's collection. |
| GET | `/api/collection/duplicates` | Collection entries that share the same LB number (duplicates). |
| GET | `/api/collection/<lb>/meta` | Personal metadata (`collection_meta`) for a collection entry. |
| POST | `/api/collection/<lb>/meta` | Set personal metadata for a collection entry. |
| POST | `/api/collection/<lb>/listen` | Increment the listen count for a collection entry. |
| GET | `/api/collection/<lb>/audioinfo` | Audio format / bit-depth / sample-rate for a collection entry. |

### Wishlist (`my_wishlist`)
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/wishlist` | All entries in the user's wishlist. |
| POST | `/api/wishlist` | Add an LB entry to the user's wishlist. |
| PATCH | `/api/wishlist/<lb>` | Update priority and/or notes on a wishlist entry. |
| DELETE | `/api/wishlist/<lb>` | Remove an LB entry from the user's wishlist. |

### Collection Data Management
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/collection/purge` | Purge a data scope. Body: `{scope}`. Scopes: `collection`, `wishlist`, `personal_meta`, `integrity_events`, `entry_changes`. |
| GET | `/api/collection/audit` | Cross-check my_collection against checksums table. Returns `{total, missing_checksums, entries:[{lb_number, folder_name, disk_path, date_str, location, lb_status}]}` for entries with no checksum rows. |
| GET | `/api/collection/export/html` | Download My Collection as a self-contained HTML table. Optional `?cols=` (comma-separated, ordered) picks which columns to render/export — `lb` always included; see `_EXPORT_COLUMN_DEFS` in `app.py` for the full set (base six plus `disk_path`/`confirmed_at`/`source_type`/`lb_category`/`rating`). Falls back to the base six if omitted/invalid. Optional `?lb_numbers=1,2,3` restricts the export to a subset (the GUI passes its currently filtered/searched rows). Returns `collection.html` attachment. |
| GET | `/api/collection/export/html/missing` | Download the "Not in collection" LB list (`database.get_missing_from_collection()`) via the same interactive HTML report, with a column set for never-owned entries (`_EXPORT_MISSING_COLUMN_DEFS`: lb/status/date/location/rating/description). Optional `?lb_numbers=1,2,3` restricts the export. Returns `missing_lbs.html` attachment. |
| GET | `/api/collection/export/m3u` | Download My Collection (or a subset) as an M3U playlist of audio files. Walks each entry's `disk_path`; skips missing folders. Optional `?lb_numbers=1,2,3` restricts the export (used by the Library performance lens's "Export show as M3U" action, TODO-150 step 9 follow-up) — returns `show.m3u` when filtered, `collection.m3u` for the full export. |
| POST | `/api/rename_history/purge` | Purge all rows from `rename_history` (lookup history). |
| POST | `/api/flat_file/purge` | Purge all `flat_file_releases`/`flat_file_changelog` rows (import log). |
| POST | `/api/scraper/purge` | Purge all `scrape_sessions`/`site_inventory` rows (scraper cache). |
| GET | `/api/purge/stats` | Row counts for each purgeable data group, plus recoverable disk bytes. |

### Collection Routing & Pipeline Filing (Step 5)
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/collection/mounts` | List all mounts with live `online` boolean (concurrent reachability checks) and disk usage. Returns `{mounts:[{id, label, root_path, notes, created_at, online, free, total, used_pct}]}`. |
| POST | `/api/collection/mounts` | Create a mount. Body: `{label, root_path, notes?}`. Normalises `root_path` to POSIX. Returns `{ok, id}`. |
| PATCH | `/api/collection/mounts/<id>` | Update mount fields. Body: any subset of `{label, root_path, notes}`. Returns `{ok}`. |
| DELETE | `/api/collection/mounts/<id>` | Delete mount. Returns 409 if any routes reference it. Returns `{ok}` or `{ok:false, error}`. |
| GET | `/api/collection/routes` | List all year routes joined with mount label. Returns `{routes:[{year, mount_id, sub_path, label, root_path}], private_path, private}`; `private` is the private-LB folder's `{online, free, total, used_pct}`, null when unset (the "Private LBs" row on the Mounts screen). |
| POST | `/api/collection/routes/bulk` | Upsert routes for a year range. Body: `{year_from, year_to, mount_id, sub_path}`. Returns `{ok, rows_written}`. |
| DELETE | `/api/collection/routes/<year>` | Remove route for one year. Returns `{ok}`. |
| GET | `/api/collection/routes/preview/<year>` | Dry-run resolve for a year: returns `{ok, year, mount_label, mount_root, sub_path, dest_parent, mount_online, error, error_code}`. |
| POST | `/api/pipeline/file/start` | Start filing one folder into the collection (async, background thread). Body: `{folders:[{path, lb_number, mount_id?}]}` — only the first entry is used. `mount_id`, if given and different from the year-routed mount, overrides the destination mount (same routed sub_path). `file_mode` (`move`\|`copy`, optional) overrides the `pipeline_file_mode` setting for this job; any other value is `bad_input` (400). Returns `{ok, error?, error_code?}` immediately; error codes include `busy`, `src_missing`, `stale_verify` (folder contents changed since its last pipeline check — re-run the pipeline; TODO-205 §3a guard), `no_date`, `no_route`, `mount_offline`, `dest_exists`, `db_error`. Poll `/api/pipeline/file/status` for progress and the final result. |
| GET | `/api/pipeline/file/status` | Poll the running/last filing job started via `/api/pipeline/file/start`. Returns `{running, stage, path, dest, file_mode, lb_number, files_done, files_total, bytes_done, bytes_total, current_file, result}` where `stage` is `idle\|scanning\|copying\|moving\|verifying\|removing\|done\|failed` and `result` (once `running` is false) is `{ok, filed_to, dest, file_mode, error, error_code}`. Whenever data is actually copied (`file_mode=copy`, or a cross-device move that falls back to copy+delete), the copy is staged in a hidden `.<name>.partial` sibling of the destination, fsynced, SHA-256 hash-verified against the source (`filer.hash_tree`) and renamed into place (`filer._copy_verified`) before the original is removed or the job is reported done; a hash mismatch deletes the staged copy, leaves the source untouched, and returns `error_code: "hash_mismatch"`. |
| POST | `/api/pipeline/file/preview` | Pre-flight resolve without moving files. Same body as `/api/pipeline/file/start` (incl. optional `mount_id`). Returns per-folder `{ok, dest, mount_label, error, error_code}`. |
| POST | `/api/pipeline/run/start` | Start an async multi-folder pipeline job (TODO-205 P2; stages 1–4 + file *resolution* only — the file *move* stays on `/api/pipeline/file/start`). Body: `{folders:[path,...], steps?:[verify\|lookup\|lbdir\|rename\|file], workers?:1–4 (default 2), force?:bool}` (`force` bypasses the P7 folder-state cache; without it, unchanged folders get verify/lbdir served `cached:true` — TODO-205 P7). Folders are grouped by source device (`st_dev`), max one in-flight folder per device, `workers` in flight globally. Returns `{ok, started}` immediately, or `{ok:false, error_code:"busy"}` if a job is running. The synchronous `/api/pipeline/run` keeps working unchanged. |
| GET | `/api/pipeline/run/status` | Poll the async pipeline job. Returns `{running, folders_total, folders_done, in_progress:[path], results:{path: PipelineRow}, errors:[{folder,message}], steps, started_at, cancelled}`. Rows land in `results` as each folder completes. |
| POST | `/api/pipeline/run/cancel` | Cooperatively cancel the async pipeline job: in-flight folders finish, no new folder starts. Returns `{ok, was_running}`. |
| POST | `/api/pipeline/state` | Warm-start (TODO-205 P7): return last-known cached verdicts for a set of folders so the GUI paints buckets immediately after a restart, before any re-run. Body: `{folders:[path,...]}`. Returns `{ok, results:{path: PipelineRow}}` — only folders whose stored fingerprint still matches on disk (design R3) are included, each with a freshly computed `severity`; the file step is appearance-only and re-resolved live on the next run (P8). |
| POST | `/api/pipeline/scan-tree` | Walk a root directory and return subdirectories containing audio files. |
| POST | `/api/pipeline/scan-dir` | Walk a directory and return LB-numbered subdirectories. |

### Collection Integrity Monitor (TODO-284)
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/collection/integrity/scan` | Start a background integrity scan. Body: `{mount_id?}` — omit for whole-collection scan. Returns `{ok}` or `409 {ok:false, error}` if a scan is already running. |
| POST | `/api/collection/integrity/scan/cancel` | Request cancellation of the running scan. Returns `{ok}` (false if none running). |
| GET | `/api/collection/integrity/scan/status` | Poll scan progress. Returns `{running, mount_id, folders_done, folders_total, current_folder, result}`. |
| GET | `/api/collection/integrity/scan/history` | Recent scan history. Query param: `mount_id` (optional; omit = whole-collection scans). Returns `{history:[...]}` rows from `collection_integrity_scans`. |
| GET | `/api/collection/integrity/summary` | Per-mount status counts for GUI badges. Returns `{<mount_id>: {pass, content_issue, tag_issue, missing_files, no_lbdir, error}, ...}` (mount_id `"0"` = unmatched). |
| GET | `/api/collection/integrity/status` | Per-LB integrity rows. Query params: `mount_id`, `status` (both optional). Returns `{status:[...]}` rows from `collection_integrity_status`. |

#### File-level integrity / bit-rot inventory (TODO-267)
Per-**file** across a whole mount (distinct from the per-LB, lbdir-driven routes above). Backed by `backend/file_integrity.py` — one scan per mount, different mounts concurrent.
| Method | Route | Purpose |
|--------|-------|---------|
| POST | `/api/file-integrity/scan` | Start a scan. Body: `{mount_id, mode}` — `index`\|`verify`\|`rolling` — plus optional `max_seconds`, `limit`. 409 if that mount is already scanning, 400 on bad args/offline mount. |
| POST | `/api/file-integrity/scan/cancel` | Body: `{mount_id}`. Signal the running scan to stop. |
| GET | `/api/file-integrity/status` | Live progress. Query `mount_id` (optional; omit = all mounts). |
| GET | `/api/file-integrity/summary` | Per-mount file counts by status + bytes, for GUI badges. |
| GET | `/api/file-integrity/problems` | Files flagged non-ok, rot-first. Query `limit` (default 200), `status`. |
| GET | `/api/file-integrity/history` | Recent scan runs. Query `mount_id`, `limit`. |
| POST | `/api/file-integrity/rebaseline` | Body: `{mount_id, rel_paths:[...]}`. Accept current content as the new baseline — the only path that clears a sticky `rot` flag. |
| GET | `/api/collection-check` | Last daily quick check (`run`) and every open problem (`problems`), from `data/collection_check.db`. |
| POST | `/api/collection-check/accept` | Body: `{rels:[...]}`. Take these files as right in their present state. |

### Disk Scanner (TODO-250)
One-shot discovery of audio folders **outside** the collection, backed by `backend/disk_scanner.py`.
No index is persisted — each scan walks the given roots fresh, with `os.scandir()` early pruning
(hidden dirs, `DEFAULT_EXCLUDES`, symlinked dirs never followed). Roots/excludes persist as the
`scanner_roots` (JSON array) / `scanner_excludes` (comma string) meta keys via `/api/db/settings`.
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/scanner/scan` | Start a background walk. Body: `{roots:[...], extensions?:[...], excludes?:[...]}`. 400 if `roots` is empty, 409 if a scan is already running. |
| POST | `/api/scanner/scan/cancel` | Signal the running walk to stop; partial results are kept. Returns `{ok}` (false if none running). |
| GET | `/api/scanner/scan/status` | Poll progress. Returns `{running, roots, dirs_scanned, found, current_dir, results, error, cancelled}`; `results` rows are `{path, name, file_count, extensions, size_bytes, in_collection, lb_number}`. |
| POST | `/api/scanner/add` | Bulk-add scanned folders. Body: `{paths:[...]}`. Returns `{results:[{path, ok, lb_number, error}], added}` — `error` is `no_lb` when the folder can't be attributed, `already_in_collection` when its LB is already filed. |

LB resolution per folder (`disk_scanner._resolve_lb`): an existing `my_collection` row for the path
wins, then a single `folder_lb_link` pin, then the `LB-NNNNN` folder-name convention. Unattributable
folders are still listed but can't be added — `my_collection` keys on `lb_number`.

### DB Editor
All routes below accept `?db=` (or body `db` on `/api/dbedit/query`): omitted/unknown →
`losslessbob.db`; `batchverify` → `batch_verify.db`; `tapematch` → `tools/tapematch/observations.db`.
The latter two are always read-only (`_DBEDIT_READONLY_DBS` in `app.py`) — writes 403.

| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/dbedit/tables` | List all tables with row counts and edit flags (`readonly`, `audit`, `warn`). |
| GET | `/api/dbedit/table/<name>/schema` | Return `PRAGMA table_info` for the named table. |
| GET | `/api/dbedit/table/<name>/rows` | Paginated rows. Query params: `page`, `limit` (max 500), `search`, `sort_col`, `sort_dir`. Returns `{columns, rows, total, page, limit}`. |
| PATCH | `/api/dbedit/table/<name>/row` | Update one row by rowid. Body: `{rowid, updates:{col:val,...}}`. Blocked for readonly/audit tables. |
| DELETE | `/api/dbedit/table/<name>/rows` | Delete rows by rowid list. Body: `{rowids:[...]}`. Blocked for readonly tables. |
| GET | `/api/dbedit/table/<name>/export` | Download entire table as CSV attachment. |

### Torrent Generation
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/torrent/create` | Generate a .torrent for one LB entry. Body: `{lb_number, source_folder, tracker_list?}`. Returns `{ok, torrent_path, infohash, torrent_id, name, excluded_files}`. |
| GET | `/api/torrent/<lb>` | List all torrent records for an LB entry. Each row includes `source_folder_exists` and `torrent_file_exists` booleans. |
| PATCH | `/api/torrent/<id>` | Update a torrents row (e.g. source_folder after relocation). |
| GET | `/api/trackers` | Return tracker list. Query params: `list_name`, `force_refresh`. |
| DELETE | `/api/torrent/<id>/file` | Delete the `.torrent` file from disk and clear `torrent_path` in the DB. |

### qBittorrent Integration
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/qbt/test` | Test WebUI connectivity. Body: `{host, port, username?, password?}`. Returns `{ok, version}`. |
| POST | `/api/qbt/add` | Add torrent(s) to qBittorrent. Body: `{torrent_id?, lb_numbers?, host?, port?, username?, password?, category?, tags?}`. Returns `{ok, added, total, results}`. |
| POST | `/api/qbt/tracker_status` | Body `{hashes: [...]}` → per-torrent tracker state (working/not_working/not_contacted/…) + messages. Bulk `/api/qbt/add` (>1 LB) adds paused and releases in batches (`qbt_batch_size`/`qbt_interval_s`/`qbt_max_adds`/`qbt_max_announces` meta or body), 409 when the announce preflight refuses (TODO-330). |
| POST | `/api/torrent/<id>/qbt_remove` | Remove a torrent from qBittorrent (content files are NOT deleted). |
| GET | `/api/torrent/<id>/qbt_check` | Check whether a torrent is present in qBittorrent and sync the DB flag. |

### Credentials Storage
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/credentials/wtrf` | Stored WTRF username only — never the password. |
| POST | `/api/credentials/wtrf` | Save WTRF forum credentials to the OS keyring. |
| DELETE | `/api/credentials/wtrf` | Remove WTRF forum credentials from the OS keyring. |
| POST | `/api/credentials/qbt` | Save qBittorrent credentials to the OS keyring. |
| DELETE | `/api/credentials/qbt` | Remove qBittorrent credentials from the OS keyring. |

### Forum Posting
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/wtrf/test` | Test WTRF forum credentials. Body: `{username?, password?}`. Returns `{ok, username}`. |
| GET | `/api/entry/<lb>/preview_forum` | Return the auto-generated subject and BBcode body for an LB entry without posting. Returns `{subject, body}`. |
| GET | `/api/entry/<lb>/lbdir_status` | LBDIR verdict for the LB's filed collection folder (shown in the forum post preview). Audio-first: `audio_status` is green when every audio entry passes, with the text entries described separately (`text_label_key`). Missing non-audio entries are auto-reconciled first (exact-MD5 in-folder moves + site-mirror copies; never audio, never deletes). Reuses the cached `pipeline_folder_state` verdict while the folder fingerprint matches; `?force=1` re-verifies. Returns `{status, label_key, label_params, check, audio_status, audio_label_key, audio_label_params, text_label_key, text_label_params, split, reconciled, folder, manifest, cached, checked_at}`. |
| POST | `/api/entry/<lb>/post_forum` | Post a topic to the WTRF forum. Body: `{username?, password?, torrent_id?, subject?, body?}`. Optional `subject`/`body` override the auto-generated values (used when the user edits the preview). Gated by an LBDIR integrity check (`checksum_utils.verify_folder` on the entry's `my_collection.disk_path`, if any) — 400 if status is `fail`/`incomplete`. If no torrent exists, one is auto-generated from the collection folder and added to qBittorrent before posting (qBittorrent failure is non-fatal). Returns `{ok, topic_url, torrent_auto_created?, qbt_auto_add?}`. |
| GET | `/api/entry/<lb>/forum_posts` | List all logged forum posts for an LB entry, newest first. |
| DELETE | `/api/forum_post/<id>` | Delete a forum post log record by id. |
| GET | `/api/forum_post/edit_form` | Current subject/BBCode body of a WTRF topic's opening post, from SMF's edit form (TODO-136). Query `topic_url`. Read-only; tokens stay server-side. Returns `{ok, topic_id, msg_id, subject, body}`. |
| POST | `/api/forum_post/edit` | Edit a WTRF topic's opening post (TODO-136). Body `{topic_url, subject, body, confirm}`. **Dry-run unless `confirm` is JSON `true`** — returns `{ok, dry_run, saved, changed, current, proposed}`; a confirmed save also rewrites local `forum_posts.subject` for that topic. |

### WTRF Torrent Search (`wtrf_downloads`)
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/wtrf/fetch_torrent` | Search WTRF for a torrent matching a single LB entry and download it. |
| GET | `/api/wtrf/topic_torrents` | Forum topics whose torrent is in qBittorrent (`backend/wtrf_topics.py`), for the WTRF skin's seeding flag on topics without an LB number. `{topics: {topic_id: {lb, state, seeding}}}`; 502 when qBittorrent is unreachable. |
| GET | `/api/wtrf/downloads` | List `wtrf_downloads` records, optionally filtered by `lb_number`. |
| GET | `/api/wtrf/review?filter=` | Latest wtrf_downloads row per LB with parsed signals and tied candidates, filter tabs + counts (TODO-193). |
| POST | `/api/wtrf/review/<int:download_id>/confirm` | Resume a paused qBt add, or download the chosen topic's torrent and add it. |
| POST | `/api/wtrf/review/<int:download_id>/reject` | Mark the row rejected; its topic(s) are never offered again for that LB. |
| POST | `/api/wtrf/sync_posts` | Body `{mode: archive|board, full?, max_pages?}` — import/crawl existing WTRF topics into scraped_topics (TODO-135). |
| POST | `/api/wtrf/crawl_missing` | Start a background batch crawl of missing items (SSE stream). |
| POST | `/api/wtrf/seed_links` | Seed everything a pasted blob names (SSE stream: start/link/done). Targets are topic links, **or** bare LB numbers when the paste has no usable links — copying a forum round-up as plain text collapses every hyperlink to its display text, so only the LB numbers survive; those are resolved by searching the board. `LB-11486/88` shorthand expands to its same-date siblings. Body: `{links, save_path?, delay?, dry_run?, board_id?}` plus the seeding-policy fields (`overlay`, `overlay_root`, `refetch_sidecars`, `max_fetch_mb`, `allow_partial_overlay` (default true), `paused`). Single-instance guarded. |
| POST | `/api/entry/<lb>/seed_wtrf` | Seed one LB entry to WTRF. Uses `topic_url` when given, else searches the board. Refuses a non-public entry before any forum round-trip. Returns `{ok, folder, overlay, reason, confidence, error}`. |

### Archive.org Upload
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/archive_org/credentials` | Save IA S3 credentials to keyring. Body: `{access_key, secret_key}`. Returns `{ok, label}`. |
| GET | `/api/archive_org/credentials` | Check if IA credentials are stored. Returns `{stored: bool}`. |
| DELETE | `/api/archive_org/credentials` | Clear stored IA credentials. Returns `{ok}`. |
| POST | `/api/archive_org/test` | Test IA S3 credentials. Body: `{access_key?, secret_key?}`. Returns `{ok, error?}`. |
| POST | `/api/archive_org/upload` | Start async upload for one LB. Body: `{lb_number, folder_path, identifier?, collection?, title?, subject?, access_key?, secret_key?}`. Returns `{ok, error?}`. |
| GET | `/api/archive_org/status` | Poll upload progress. Returns `{running, lb_number, identifier, current_file, files_done, files_total, bytes_done, bytes_total, status, error, stop_requested}`. |
| POST | `/api/archive_org/stop` | Request running upload to stop after current file. Returns `{ok}`. |
| GET | `/api/archive_org/uploads` | List upload history rows, newest first. Query param: `lb=<int>`. Returns `[{id, lb_number, identifier, folder_path, files_total, files_uploaded, status, started_at, finished_at, error, date_str?, location?}]`. |

### Proton Drive bundles (`backend/routes/proton.py`)
Uploader location: `LB_PDUPLOAD_DIR` (default `~/Documents/projects/protondrive_uploader`).
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/proton/status` | `{available, dir, remote_root}` — whether the uploader scripts exist. |
| POST | `/api/proton/resolve` | Read-only preview. Body `{text, include_private?}`. Line-based: an LB marker anywhere in a line (torrent/folder names) wins, bare numbers only on number-only lines; returns `{items:[{lb_number, folder_name, disk_path, lb_status, ok, reason, bytes}], unmatched, unmatched_count, ok_count, total_bytes, default_name}`. Reasons: `not_in_collection`, `folder_missing`, `duplicate_folder`, `not_public`, `not_public_included`. |
| POST | `/api/proton/bundle` | Body `{text, name?, include_private?, expiry?, share?}`. Starts a background upload of the OK folders into one Drive folder through the uploader's window, then `pdupload.sh share --apply`. 202 `{id, remote_path, count}`; 400 on nothing to upload / bad expiry / uploader missing. |
| GET | `/api/proton/bundles` | `proton_bundles` rows, newest first (with `share_url`). |
| POST | `/api/proton/bundle/<id>/share` | (Re)create the link for a `done`/`share_failed`/`interrupted` bundle. `{ok, share_url}` or `{ok:false, error}`. |

### Trading / Friend Collections (`friend_collections`/`friend_collection_entries`)
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/trading/export` | Export the user's collection as a `.lbcollection` JSON blob. |
| GET | `/api/trading/friends` | List all stored friend collections. |
| POST | `/api/trading/friends` | Import or update a friend's collection. |
| DELETE | `/api/trading/friends/<id>` | Remove a stored friend collection. |
| GET | `/api/trading/compare/<id>` | Diff the user's collection against a friend's. |
| GET | `/api/trading/friends/<int:friend_id>/entries?q=&limit=&offset=` | Paginated raw entries of one friend (TODO-251). |
| POST | `/api/trading/batch-compare` | `{friend_ids, mode: all|want|offer, q, limit, offset}` → friends × shows matrix with per-row best trade partner (TODO-251). |

### File Sharing (Cloudflare Tunnel)
The three download routes (`/api/share/<token>/…`, `routes/share_public.py`) are served only by the
share server on 127.0.0.1:5180, which is what the tunnel points at. The rest are on 5174.

| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/share/create` | Create a new file share for a collection entry folder. |
| GET | `/api/share/<token>/` | Serve the self-contained HTML file listing for a share. |
| GET | `/api/share/<token>/file/<filename>` | Serve a single audio file from a share (supports Range / 206). |
| GET | `/api/share/<token>/zip` | Stream the entire share as a ZIP archive (chunked transfer). |
| GET | `/api/share/list` | JSON list of all active shares for GUI status display. |
| DELETE | `/api/share/<token>` | Revoke a share and stop tunnel if no shares remain. |
| GET | `/api/share/tunnel/status` | Cloudflare Tunnel availability and current state. |

### Map
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/map` | Serve `backend/resources/map.html` — Leaflet map page (OpenStreetMap tiles, OSM attribution); embedded by gui_next's ScreenMap iframe. |
| GET | `/leaflet/<filename>` | Serve bundled Leaflet JS/CSS from `backend/resources/leaflet/`. |
| GET | `/api/map/data` | Marker data: `{markers: [{lb_number, lat, lon, date_str, location, display_name, lb_status, owned, city_level}], unplottable_count}`. Filters: `status`, `owned` (true/false), `year_min`, `year_max`, `q`, `lat`+`lon` (one pin). |
| GET | `/api/map/counts` | `{plotted, unplotted, by_status}` for the Map screen. |

### Geocoding
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/geocode/run` | **Curator-only.** Start batch Nominatim geocode of all un-geocoded `location` values. Returns `{ok, queued}` immediately; progress polled via `/api/geocode/status`. |
| GET | `/api/geocode/status` | Poll batch geocode state: `{running, done, total, errors, skipped, stop_requested, current, stage, succeeded}`. |
| GET | `/api/geocode/stats` | Cache and coverage stats for the geocoder tab. |
| POST | `/api/geocode/stop` | **Curator-only.** Signal the running batch to stop (checked per location + inside 429 backoff); returns current progress dict. |
| POST | `/api/geocode/location` | **Curator-only.** Manually place or correct a coordinate. Body: `{location, lat, lon}`. Sets `manual=1` so the batch geocoder never overwrites it. |
| GET | `/api/geocode/locations` | **Curator-only.** List all rows in `location_geocoded` with geocode status. Returns `[{location, lat, lon, display_name, geocoded_at, manual}]`. |
| POST | `/api/geocode/purge` | **Curator-only.** Purge cached geocoding rows. Body: `{scope: "failed"\|"all"}`. `"failed"` removes source='failed'/lat IS NULL rows; `"all"` removes entire table. Returns `{ok, deleted}`. |

### Admin
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/admin` | Serve mobile-friendly admin control panel (`backend/admin.html`). |
| GET | `/taper-curation` | Serve the taper curation workbench (`backend/taper_curation.html`) — self-contained, no build step, opened directly in a browser. **Workbench**: a dense grid over all 16.7k entries (LB / date+place / attribution / TUIT / LB text / match / state) beside a detail pane carrying the full source comparison, the LB description with every known alias highlighted by vocabulary verdict, the TUIT info file, and the decide row; `j`/`k` move, `c` confirms the attribution, `t` confirms the TUIT tag, `r` rejects, `u` marks unresolved, `x` multi-selects for bulk. Presets cover the queues that matter: TUIT taper with no attribution, sources disagree, engine conflicts, propagated + undecided. **Isolated text**: the excluded/unknown groups with add-as-taper, alias-of and not-a-taper actions. **Tapers**: the per-canonical rollup. Reads are ungated; writes reuse the curator-gated confirm/reject/unresolved, bulk and vocabulary routes, so decisions land in `taper_decision_log` exactly as `/taper-review` records them (TODO-327). |
| GET | `/qc-review` | Serve the QC review console (`backend/qc_review.html`, TODO-342 Phase 2b, experimental, English-only) — self-contained like `/taper-curation`. Header: open errors · open warnings · last run · **Run rules** (posts `/api/qc/run`, polls to completion). **Queue** (default tab): one open finding at a time (error before warn, then rule_id, then id; optional rule filter), rule-family evidence panel (taper mention highlight + Reject attribution + Open in /taper-review for R-T; Olof raw vs parsed for R-O; geocoder match for R-G1; raw release string + Official/Not official buttons calling
`/api/qc/releases/<title_key>` for R-R1; raw row dumps for R-E1/R-F1/R-S1), affected-shows Open-dossier links, decision row (Confirm/False positive/Correct…/Skip + note), keys `c f e s j k o`. Current id + skipped ids persist to `localStorage` (try/catch-wrapped) so a reload resumes. **Findings**: `qc_findings` workbench with rule/severity/status chips, search, pager, detail drawer, and multi-select bulk Confirm/False-positive (one rule per batch, else disabled). A curator pill reflects `/api/curator`; any 403 surfaces "curator mode is off", not a silent failure. |
| GET | `/taper-review` | Serve the taper curation console (`backend/taper_review.html`) — a self-contained page (no build step, no external deps) opened directly in a browser, not linked from gui_next. Four tabs sharing one filter vocabulary: **Queue** (the original one-card-at-a-time flow, defaulting to `conflict=1&kind=mention` so the pre-TODO-312 workflow is unchanged, with selectable presets), **Entries** (`/api/tapers/review` table — facet chips, search, pagination, checkbox multi-select → bulk confirm/reject/unresolved, per-row expander with evidence + decision history + Revert), **Tapers** (`/api/tapers/review/tapers` rollup; clicking a handle drills into Entries filtered to it), and **Taper list** (TODO-313 — the master vocabulary: 331 canonical names searchable by canonical *or* alias, six filters, and a per-row curate panel with alias add/remove, the not-a-taper toggle, reset-to-shipped-default, and merge/rename; the TODO-241 alias admin section retired into this tab). Tab/filters/page live in `location.hash`, so any view is linkable. Write controls are disabled wholesale with a banner when `GET /api/curator` reports non-curator, rather than 403-toasting per click. Confirming a handle outside the known-taper universe offers to register it via `POST /api/tapers/aliases` and retry. |
| GET | `/api/admin/status` | Combined snapshot: `{db, scrape, import_status, master, uptime_seconds}`. |
| POST | `/api/admin/restart` | Restart the entire process to pick up code changes. Body `{force}`. Returns 202 before exit, or 409 with the job names while jobs run. |

### Spectrogram
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/spectrogram/check` | Tool availability: `{sox_available, sox_version, ffmpeg_available}` |
| POST | `/api/spectrogram/generate` | Start batch generation. Body: `{folders, width, height, dyn_range, force}` |
| GET | `/api/spectrogram/status` | Poll batch state: `{status, current, done, total, errors, skipped, stop_requested}` |
| POST | `/api/spectrogram/stop` | Request stop after current file |
| POST | `/api/spectrogram/list` | Inventory PNGs per folder. Body: `{folders}`. Returns `{folder -> [{audio_file, audio_name, png_path, has_png}]}` |
| GET | `/api/spectrogram/png` | Serve a spectrogram PNG from an arbitrary absolute path. Query param: `path`. Returns PNG bytes. |

### Rename
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/rename/apply` | Apply folder/file renames on disk and log each to `rename_history`. Body: `{renames: [{old_path, new_path, lb_number?}]}`. Returns `{applied, errors}`. If `lb_number` is given, also best-effort syncs qBittorrent's save path/root folder name (BUG-228). |
| POST | `/api/folder/rename` | Rename a single folder in place (pipeline "rename" step). Body: `{folder, new_name}`. Returns `{ok, new_path}`. Syncs `my_collection`/`folder_lb_link` and, if the folder is qBittorrent-tracked, best-effort syncs qBittorrent's save path/root folder name (BUG-228). |

### Verify (Local Checksums)
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/verify` | Verify audio files against `.ffp`/`.md5`/`.st5` in each folder. Body: `{folders:[...]}`. |
| POST | `/api/verify/generate` | Generate `_mychecksums.ffp` and/or `_mychecksums.md5` for each folder. Body: `{folders:[...]}`. |

### LBDir
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/lbdir/check` | Find `lbdir*.txt` in each folder, parse, and verify all listed files. Returns extended result with `lbdir_found`, `lbdir_path`, `lb_number`, plus `length`/`expanded_size`/`cdr`/`wave_problems`/`fmt`/`ratio` per file from shntool_len section. `lb_number` resolves via `my_collection.disk_path` -> `LB-NNNNN` in the folder name -> optional `lb_number_hint` body param (pipeline passes the Lookup step's resolved LB# since LBDIR now runs before Rename). |
| POST | `/api/lbdir/retrieve` | Copy `lbdir*.txt` from `data/site/files/` to the target folder (triggering a scrape if not yet cached). Looks up LB number from `my_collection` by `disk_path`, then folder name, then optional `lb_number_hint` body param. |
| POST | `/api/lbdir/reconcile` | Preview-only: scan disk files recursively, compute MD5, match against missing lbdir entries. Returns `{results: [{folder, proposals:[{disk_rel,lbdir_rel,md5,expected_md5,matched_by}], unmatched_lbdir, unmatched_disk, warnings, site_proposals}]}`. Does NOT move any files. Both `proposals` and `site_proposals` carry `matched_by`: `'md5'` (exact content match) or `'name'` (filename matches after stripping `LBF-{N:05d}-`, but `md5` != `expected_md5` — the copy is a different revision, BUG-252). Unreconcilable entries (self-referencing `lbdir-*.txt` manifests, regenerated DigiFlawFinder reports) are excluded from missing sets and proposals entirely. `site_proposals` lb_number resolves via `my_collection` -> folder name -> optional `lb_number_hint` body param. |
| POST | `/api/lbdir/apply_reconcile` | Apply selected rename proposals from `/api/lbdir/reconcile`. Body: `{folder, renames:[{from,to}]}`. Uses `shutil.move`; creates subdirectories as needed; never deletes. If folder is qBittorrent-tracked, best-effort syncs the new file paths via `renameFile` + recheck (BUG-229) so applied renames don't break seeding. Returns `{applied, errors}`. |
| POST | `/api/lbdir/find_extra` | List files in each folder not referenced in the lbdir MD5 section (lbdir file itself excluded). Returns `{results: [{folder, extra:['rel/path',...], lbdir_rel}]}`. |
| POST | `/api/lbdir/move_extras` | Move extra files (not in lbdir) to `<folder>/extras/`, preserving relative path structure. Body: `{folder, files:['rel/path',...]}`. Prunes empty subdirs after move. If folder is qBittorrent-tracked, best-effort syncs the new file paths via `renameFile` + recheck (BUG-229) so the move doesn't break seeding. Returns `{moved, errors}`. |

### Misc Utilities
| Method | Route | Description |
|--------|-------|-------------|
| POST | `/api/open/vlc` | Launch VLC with a list of paths. |

### API Error-Shape Convention
Two response shapes coexist across `backend/app.py`: `jsonify({"error": ...})` (majority of routes)
and `jsonify({"ok": False, ...})` (older bulk/batch-style routes). **New routes should use the
`{"error": ...}` shape.** As of 2026-07-15 an app-wide `@app.errorhandler(Exception)` also catches
any unhandled exception and returns `{"error": ...}` JSON (instead of Flask's default HTML 500
page), so every client can assume JSON on error regardless of which route it called.

---

## Backend: Database Layer (`backend/db/` package)

### Checksum parsing (`parse_checksum_text`)
Regex-based parser supporting three formats:

```
FFP:   filename.flac:8d08d2e3b1e3c3c8...
MD5:   8d08d2e3b1e3c3c8...  filename.flac
       8d08d2e3b1e3c3c8... *filename.flac
ST5:   8d08d2e3b1e3c3c8f3a3c3c3c3c3c3c3c3c3c3c3 *filename.shn  (40-char hex)
```

### Lookup logic (`lookup_checksums`)
For each parsed checksum, queries `checksums` table, then aggregates per LB number:
- **MATCHED** — all files in the DB set were found in input
- **MATCHED (INCOMPLETE)** — some files from DB set not in input
- **DUPLICATE** — same checksum exists in multiple LB entries
- **NOT FOUND** — no DB match at all

There is no XREF status. Copy-level xref is a *dimension* orthogonal to the
statuses: each `lb_summary` entry carries `matched_xref` (the winning fileset
id, 0 = canonical) and `xref_groups` (`[{xref, given, matched, missing}]`, one
per `(lb, xref)` group touched). Completeness is judged within the winning
group (docs/XREF_SEMANTICS.md §3).

### Map data (`get_map_data`)
Returns `{"markers": [...], "unplottable_count": int}`. Each marker dict: `{lb_number, date_str, location, lb_status, owned (bool), lat, lon, display_name, city_level (bool — pin is city-precision only, TODO-223)}`. Entries with no geocoded coordinates are counted in `unplottable_count` and omitted from `markers`. Supported filter keys: `status` (str), `owned` (bool), `year_min` (int), `year_max` (int), `q` (text LIKE on lb_number/location).

---

## Backend: Geocoder (`backend/geocoder.py`)

Nominatim-based geocoder for concert location strings. Uses stdlib `urllib` only — no extra dependencies.

| Function | Description |
|----------|-------------|
| `geocode_one(location_text, viewbox, bounded)` | Single Nominatim lookup. `viewbox`/`bounded` (TODO-222) bias/restrict results to a box. Returns dict with lat, lon, display_name, source, confidence. source='failed' on error or no result. |
| `place_manual(location_text, lat, lon, note)` | UPSERT with manual_override=1; batch run never overwrites manual rows. TODO-223: when the location derives a venue key, also upserts a manual_override venue_geocoded row and immediately propagates the coordinate to every other location_geocoded row at that venue (source='gazetteer_manual'). |
| `run_batch(limit, retry_failed, dry_run, db_path)` | Batch-geocode all un-geocoded entries.location values. TODO-223: eligible locations first inherit a resolved venue_geocoded pin (source='gazetteer_venue'/'gazetteer_city', no API call); only misses go to the Nominatim cascade, with a 1.1 s sleep between requests (Nominatim ToS). Updates thread-safe _progress dict. |
| `get_progress()` | Snapshot of {running, done, total, current, errors, skipped, succeeded, stop_requested} for GUI polling. |

**Concert-only eligibility (TODO-221, olof-authoritative TODO-224):** before geocoding,
`_is_concert_location()` checks whether the location's date matches an `olof_events` row
(when the table exists) — that row's `event_type` decides outright (`'concert'` eligible,
anything else skipped with the type recorded in `note`). Otherwise it falls back to the
original heuristic (no non-venue keyword match + a clean date matching `bobdylan_shows` or
`setlistfm_shows`). Ineligible locations are written `source='skipped_not_concert'`, never
sent to Nominatim.

**Structured-source cascade (TODO-220, +olof_events TODO-224, +TODO-222):** for eligible
locations, `run_batch()` checks four tables in priority order — via each entry's ISO date
(`entries.date_str` converted by `_entry_date_to_iso()`) — for a structured
`(full, city_only, venue_only)` string: `bobdylan_shows` (`_get_bobdylan_shows_location_string`,
most standardized), `olof_events` (`_get_olof_events_location_string`), `setlistfm_shows`
(`_get_setlistfm_location_string`), then `dylan_performances`
(`_get_performance_location_string`) as a last resort. Cascade order: every source's full
string first (in priority order); then, if a bare venue name and setlist.fm's own city
coordinate (`setlistfm_shows.city_lat`/`city_lon`, TODO-222 step 1 — populated from the
API's `venue.city.coords` at scrape time, zero geocoding) are both known, a Nominatim search
for just the venue name bounded to a ~30km box around that coordinate
(`source='bounded_venue'`, `_city_viewbox()`); then, if everything above misses and the city
coordinate is known, it's used directly with no further Nominatim call
(`source='setlistfm_city'`, confidence capped medium — `_get_setlistfm_city_coords()`);
otherwise each source's venue-stripped city-only variant (`-city` suffix, confidence capped
medium), then the raw `entries.location` text last. Every attempted query is recorded in
`note`. Wikidata SPARQL (TODO-222's optional step 3, for demolished venues Nominatim lacks)
is deferred to TODO-238's venue-level table.

**CLI tool:** `tools/geocode_locations.py` — run `python tools/geocode_locations.py --help` from project root.

---

## Backend: Checksum Utilities (`backend/checksum_utils.py`)

Shared module for local file verification and checksum generation. Used by `/api/verify`, `/api/verify/generate`, `/api/lbdir/check`, and `/api/lbdir/retrieve`.

### Functions

| Function | Description |
|----------|-------------|
| `parse_lbdir_file(path)` | Parse a `lbdir*.txt` into `{mode, md5, ffp, shntool, shntool_len}` sections. Detects mode from content. Maps shntool `.wav` → `.shn`. |
| `compute_ffp(filepath)` | Scan FLAC metadata blocks for STREAM_INFO, return bytes 18–33 as 32-char hex (MD5 of unencoded audio). Returns `None` if not valid FLAC. |
| `compute_md5(filepath)` | Streaming `hashlib.md5` of full file bytes. Returns `None` on IOError. |
| `compute_shntool(filepath)` | Shell out to `shntool md5 <file>`, parse `[shntool]` line. Raises `ShntoolNotFoundError` if binary not in PATH. |
| `detect_folder_mode(folder_path)` | Returns `'flac'`, `'shn'`, or `'mixed'` by globbing for `.flac`/`.shn` files. |
| `_mychecksums_path(folder, basename, ext)` | Returns `<folder>/<basename>_mychecksums.<ext>`, incrementing to `_mychecksums_2`, `_mychecksums_3`, … until a non-existent path is found. |
| `is_problem_evidence(rel_path)` | True for files under the two standard note folders inside an LB folder (`PROBLEM_DIRNAMES`): `LB Problems/` for errors in LB's own records (`LB-NNNNN problem note.txt` plus one subfolder per source) and `Local Problems/` for faults in our copy (`LB-NNNNN local problem.txt`). Never counted as the LB's own files: left out of lbdir checks, repair, generated checksums, torrents, seed overlays, TUIT uploads and the MEDIA8 audit. |
| `read_folder_checksums(folder_path)` | `(path, text)` of every `.ffp`/`.md5`/`.st5` in the folder, `extras/` skipped, line endings normalised. Drops `*_mychecksums*` lines when another sidecar covers the same track and hash type (BUG-406). Used by verify and the pipeline lookup. |
| `verify_folder(folder_path)` | Verify audio files against standalone `.ffp`/`.md5`/`.st5` checksum files in the folder. |
| `verify_folder_lbdir(folder_path, lbdir_path)` | Verify all files listed in a `lbdir*.txt` (audio + non-audio), including `length`/`cdr`/`wave_problems` from shntool_len section. Also scans the folder for files not referenced by any lbdir entry (excluding the manifest itself), appends them to `files` with `overall: "extra"`, and reports them in `extra`/status `extra_files`. Files under `extras/` (from `/api/lbdir/move_extras`) and `rename_log.txt` are whitelisted via `_is_reconciled_extra()` — if those are the only unclaimed files, status resolves to `pass` instead of `extra_files`. |
| `find_reconcilable_files(folder_path, lbdir_path)` | Scan disk files recursively, compute MD5, match against missing lbdir entries. Returns `{proposals, unmatched_lbdir, unmatched_disk, warnings}`. |
| `find_extra_files(folder_path, lbdir_path)` | Return all disk files not referenced in the lbdir MD5 section (lbdir file itself excluded). Returns `{extra:['rel/path',...], lbdir_rel}`. |
| `generate_checksums(folder_path)` | FLAC: write `_mychecksums.ffp` + `_mychecksums.md5`. SHN: write `_mychecksums.md5` with shntool `[shntool]` format lines. Never overwrites existing files. |

### Verify result schema (per folder)
```json
{
  "folder": "/path",
  "mode": "flac|shn|mixed",
  "status": "pass|fail|incomplete|shntool_missing",
  "total": 12, "pass": 10, "mismatch": 1, "missing": 1, "extra": 0,
  "missing_types": ["ffp"],
  "files": [
    {
      "filename": "01 - Track.flac",
      "md5_expected": "...", "md5_actual": "...", "md5_status": "pass|fail|missing|na",
      "ffp_expected": "...", "ffp_actual": "...", "ffp_status": "pass|fail|missing|na",
      "shntool_expected": null, "shntool_actual": null, "shntool_status": "na",
      "st5_expected": null, "st5_status": "na",
      "on_disk": true, "overall": "pass|fail|missing|extra"
    }
  ]
}
```
`/api/lbdir/check` adds `lbdir_found`, `lbdir_path`, `lb_number` at the top level and `length`, `expanded_size`, `cdr`, `wave_problems`, `fmt`, `ratio` per file (all six shntool_len fields). Its `status` is one of `pass|fail|missing_files|extra_files|shntool_missing|no_lbdir|no_lb`, where `extra_files` means every lbdir-listed file is present and verified but disk has files not referenced in the lbdir manifest (listed in `files` with `overall: "extra"`).

### lbdir file format
```
=== md5 for: LB-01234 ===
d41d8cd98f00b204e9800998ecf8427e *01 - Track.flac

=== ffp for: LB-01234 ===
01 - Track.flac:a9f1234...

=== shntool md5/hash for: LB-01234 ===
e5d3a...  [shntool]  01 - Track.wav

=== shntool len for: LB-01234 ===
  3:47.15  39,684,620  -  ---  FLAC  0.5012  01 - Track.wav
```

---

## Backend: Importer (`backend/importer.py`)

Accepts a tab-delimited flat file:
```
checksum<TAB>filename<TAB>type<TAB>lb_number<TAB>xref
```

**Process:**
1. MD5-hash the source file
2. Compare against stored `import_hash` in meta — skip if identical
3. Parse into temporary SQLite
4. `INSERT OR IGNORE` merge into main DB
5. Store new hash + timestamp in meta

---

## Backend: Scraper (`backend/scraper.py`)

**Target site:** `http://www.losslessbob.wonderingwhattochoose.com`

**URL pattern:** `http://...losslessbob.wonderingwhattochoose.com/detail/LB-{N:05d}.html`
- LB numbers are zero-padded to 5 digits (e.g., `LB-00042`, `LB-01025`)

**Single entry scrape:**
1. If `use_local_pages=True` and `data/site/detail/LB-{N:05d}.html` exists → read from disk (no network request)
2. Otherwise fetch `/detail/LB-{N:05d}.html` → save HTML to `data/site/detail/LB-{N:05d}.html` for future reuse
3. Parse HTML table for date, location, CDR, rating, timing
4. Extract description from `<p>` tags + bare text nodes
5. Extract setlist from numbered lines (`1. song`, `2. song`)
6. Find attachment links matching `/files/LBF-*`
7. Optionally download files to `data/site/files/`; skip if file already on disk unless `force=True` and `use_local_pages=False`
8. 404 → write `status='missing'` to DB

**Rate limiting:** 3 retries with exponential backoff; 60-second pause on HTTP 429.

**Skip logic:** `scrape_entry` skips an entry (returns `{skipped: True}`) when `force=False` and any of:
- Entry exists in DB with `status='missing'`
- Entry exists and `download_files=False` (metadata already present)
- Entry exists and all `entry_files` records have `downloaded=1` (including files synced from disk — see below)

**Filesystem sync:** Before counting pending downloads, the skip check updates any `downloaded=0` record to `downloaded=1` if the corresponding file already exists in `data/site/files/`. This handles files placed there from external sources.

**Bulk scrape:** Thread-safe progress state `{running, current_lb, done, total, errors, skipped, last_action, last_source, stop_requested}` polled by GUI every 1 second. `last_action` is `'scraped'`, `'skipped'`, or `'error'`. `last_source` is `'local'`, `'web'`, or `None`.

**Delay suppression:** The inter-request delay is suppressed when an entry was read from a local page file (`last_source='local'`) since no network I/O occurred. Web fallbacks still observe the configured delay.

---

## Backend: Scheduler (`backend/scheduler.py`)

Watchdog observer monitors the `data/` directory for `.txt` file changes.

**On file change:**
1. Debounce 2 seconds
2. MD5-hash the file
3. Compare to `import_hash` in meta
4. If different: call `run_import()` in background thread
5. If `auto_scrape` meta is `'1'`: scrape any newly imported LB numbers

**Pipeline cache prune** (`start_pipeline_cache_pruner`): hourly check, runs
`db.prune_pipeline_cache()` once per 24 h (last run in meta `pipeline_cache_pruned_at`).
Drops `pipeline_file_hash` / `pipeline_folder_state` rows for folders that are gone while
their parent still exists — an unmounted drive's folders are never pruned. No age cap.

---

## Backend: Site Crawler (`backend/site_crawler.py`)

Full-domain BFS spider that produces a complete offline mirror of `losslessbob.wonderingwhattochoose.com` under `data/site/`. Uses `If-Modified-Since` for efficient incremental updates.

**Entry point:** `crawl(start_url, scope, force, delay_ms, daily_cap)` — run in a daemon thread via `POST /api/crawler/start`.

**Change detection:** Per-page GET with `If-Modified-Since: <stored last_modified>`. HTTP 304 = unchanged (only `last_checked_at` updated). HTTP 200 = changed (body saved, links rewritten, inventory updated). Any other status, or a detail page without an LB title, counts as failed and never replaces the saved copy; 10 failures in a row end the crawl.

**Scope:** `incremental` fetches the index pages and whatever they newly link to. `full` also asks for every known page (`get_known_pages()`, longest unchecked first, no attachments), and re-reads the `entries` row of each detail page whose body changed. A stopped full run continues where it was.

**Pace:** `polite_delay_ms()` raises any chosen delay to the `Crawl-delay` in robots.txt (10 s); `scraper.scrape_range()` uses it too.

**Link discovery:** `_extract_links(html, page_url)` finds all same-domain `<a href>` and `<link href>` targets. External links, `mailto:`, `javascript:`, `data:`, and fragment-only anchors are ignored. Binary file extensions (`.flac`, `.mp3`, `.zip`, etc.) are skipped.

**Link rewriting:** `backend/html_utils.rewrite_links()` converts server-absolute paths to relative paths so cached pages work in a browser via `file://`.

**URL → disk mapping:** `_url_to_local(url)` maps site paths to `data/site/` sub-dirs:
- `/detail/LB-XXXXX.html` → `data/site/detail/LB-XXXXX.html`
- `/files/LBF-*` → `data/site/files/LBF-*`
- `/lbbcd/LBBCD-*.html` → `data/site/lbbcd/LBBCD-*.html`
- `/bynumber/*.html` → `data/site/bynumber/*.html`
- `/` → `data/site/index.html`

**Rate limiting:** 1500ms base delay ±20% jitter. On HTTP 429: honor `Retry-After` header (default 60s). On connection error: exponential backoff 5s → 15s → 45s. Configurable daily request cap (default 5,000). Always sequential (no concurrency). `robots.txt` read once per session.

**State:** Separate `_crawler_state` dict and `_crawler_lock` (no shared state with `scraper.py`). Fields: `running`, `stage`, `current_url`, `fetched`, `not_modified`, `skipped`, `failed`, `not_found`, `queue_size`, `session_id`, `message`, `stop_requested`.

### Preservation stack (TODO-265, spec `archive/specs/FABLE_PRESERVATION_STACK.md`)

Three CLI tools keep the mirror archival-grade. All are read-only against the live DB except the one baseline column write, and safe to run while the app is up.

**Hash provenance — the trap.** `site_inventory.body_sha256` is the sha256 of the **raw HTTP body**, but HTML is saved link-rewritten and re-encoded, so its on-disk bytes can never match it; non-HTML is written verbatim and does match. `local_sha256` records the bytes **as saved** and is the only sound baseline for HTML. `site_crawler.is_rewritten_html(url)` is the single source of truth for that distinction — use it, don't re-derive the rule.

| Tool | Purpose |
|------|---------|
| `tools/verify_site_mirror.py` | `--baseline` records `local_sha256` for rows lacking one (a verbatim file disagreeing with `body_sha256` is flagged and deliberately *not* baselined — rot must keep surfacing). Default mode re-hashes and reports missing / drift / orphans / unbaselined; non-zero exit on real problems. |
| `tools/make_site_snapshot.py` | Builds `data/exports/snapshots/lbsnap-YYYY-MM-DD[.N]/` — site + olof mirrors + full-channel DB export, hardlinked (a 2.9 GB snapshot costs only the DB export in real disk). Writes `manifest.txt` (`sha256␠␠size␠␠relpath`, sorted), `seal.txt` (one hash over the manifest), `README.txt` and a standalone stdlib `verify_snapshot.py`. Refuses to seal a mirror that fails verification (`--no-verify` overrides, loudly). |
| `tools/check_mirror_links.py` | Restore test: resolves internal links against disk over 4 seed pages + a seeded 500-page sample (`--full` for all). Seed breaks fail the run; sample findings are report-only. |

**Driving it from the GUI (TODO-266).** `backend/preservation.py` wraps the same functions for the Preservation tab on `/scraper` — one job at a time process-wide, on a daemon thread, with a pollable status (`/api/preservation/*`). The tools take optional `progress_cb`/`should_stop` hooks for this; the defaults leave every CLI call unchanged. Cancellation is cooperative — verify/baseline stop between rows, the link check between pages, a snapshot between build stages. **A cancelled snapshot deletes its partial directory**, because an unsealed tree could be mistaken for a real snapshot; a cancelled verify skips the orphan sweep, since a partial file list would report every unvisited file as an orphan.

**Restoring the mirror** is just serving the directory — its links are already relative:

```bash
python3 -m http.server -d data/site 8080
```

**Distribution is a manual human act.** Snapshots carry full-channel data (private-entry metadata, friends-only tier). `make_site_snapshot.py` has no upload path and must never gain one; `POST /api/master/github_release` already refuses any non-public channel. A private dark archive is preservation — publishing the mirror is a separate decision needing Jeff's blessing.

---

## GUI (legacy) — removed

The PyQt6 GUI (`gui/`, 14 tabs) was removed on 2026-07-16 — gui_next is the sole
frontend. Historical per-tab documentation lives in git history
(`git show 674249bb^:PROJECT.md`) and the Change Log below.

---

## GUI (Next): Electron/React Frontend (`gui_next/`)

Second-generation GUI (primary, merged into main 2026-05-29) built with **Electron + React + TypeScript** (Vite + electron-vite). Communicates with the same Flask backend on port 5174 via `fetch()`. Preload bridge (`preload/index.ts`) exposes a typed `window.api` surface: `flaskPort`, `flaskBase`, `platform` (plain values, not IPC calls) plus IPC handlers `pickFolders`, `pickDir`, `pickFile`, `openPath`, `saveFile`, `pickAndReadFile`, `pickAndReadFiles` — `pickFiles` (plural, no read-back) no longer exists under that name; use `pickAndReadFiles`. All screens are registered in `App.tsx` and routed via a sidebar nav. **All development happens here** — the legacy PyQt6 frontend was removed 2026-07-16.

### Screens (20 files in `screens/`, drop-in registered via `App.tsx` routes)

| Screen | File | Status |
|--------|------|--------|
| ScreenHome | `screens/ScreenHome.tsx` | Done — dashboard, live stats, activity log, flat-file update; first-run onboarding (TODO-217): auto-opens `components/OnboardingWizard.tsx` (4-step modal: master install → sitedata install → mounts/pipeline nav → done + `/api/derived/recompute`) once per launch when `entries_count == 0`, plus a setup-checklist card while `/api/onboarding/status` `complete == false`; `components/DataFreshnessCard.tsx` is the **Updates** card (redesigned 2026-09-21; design in Claude Design project "LosslessBob — Updates card redesign"): steps are grouped by who does the work, using the server-side `bucket` from `/api/refresh/status` — **Ready to update** (numbered in `update_order`, why/source/time-word columns; one primary "Update N steps" button opens a confirm dialog fed by `/api/refresh/chain/preview {all:true}` with queue advisories, and starts `/chain/start {all:true}`; while running the card shows a progress bar + per-step ✓/› list and a "Stop after this step" action), **Long jobs** (cost `very_slow` job steps: `scrape_entries` via `/api/scrape/*`, `ranker_scan` via `/api/ranker/scan` with "Scan N new" / "Rescan all…" confirm; never part of Update), and **Needs you** (pending gate queues + manual steps, one Open button to the owning screen, copyable command when no screen owns it; publish lag shows as the Publish master row's reason). Footer: backlog-queue ratio bars and a collapsed "N up to date · M not tracked" list. Trigger groups, Stale/Blocked chips, cost pills and the include-expensive checkbox are no longer shown. Hides itself entirely when the route is absent or errors. `AppShell.tsx` polls `/api/refresh/queues` every 60s and badges the Library and Fingerprint nav items via `lib/navigation.ts`'s `NAV_QUEUE_BADGES` (TapeMatch and xref are deliberately unbadged) |
| ScreenSetup | `screens/ScreenSetup.tsx` | Done — all 16 handlers: credentials, purge, import/export, master, data packages |
| ScreenMounts | `screens/ScreenMounts.tsx` | Done — storage mounts, year routing, filing mode, preview tester (split out of ScreenSetup) |
| ScreenFileIntegrity | `screens/ScreenFileIntegrity.tsx` | Done (2026-07-24, TODO-267) — `/fileintegrity`, Settings group, shield icon. Per-file bit-rot inventory over `/api/file-integrity/*`: collection roll-up (files/bytes/corrupt/missing), per-mount cards with Index / Deep Verify + live progress bar + Stop, nightly rolling-verify toggle (`file_verify_enabled`), rot-first problems list with per-file Re-baseline, recent-scans strip. Health badge says "clean" (no problems), not "verified" — index baselines, it does not deep-verify. |
| ScreenScanner | `screens/ScreenScanner.tsx` | Done (2026-07-24, TODO-250) — `/scanner`, Ingest group, folderPlus icon. Left panel: root list (native folder picker) + comma-separated exclude names, both persisted to `scanner_roots`/`scanner_excludes`; Scan/Cancel with live `dirs_scanned`/`found` progress. Right panel: results table (folder, files, size, formats, LB #, status) with per-row checkboxes and bulk "Add to collection". Rows already in `my_collection` are greyed and unselectable; rows with no resolvable LB # show a warn pill and can't be added. |
| ScreenCollection | `screens/ScreenCollection.tsx` | Done — sortable columns, wishlist, forum, torrents, duplicates, batch actions |
| ScreenSearch | `screens/ScreenSearch.tsx` | Done — virtual table, sort, group-by-year, CSV export, column picker, saved views |
| ScreenLibrary | `screens/ScreenLibrary.tsx`, `components/library/actions.tsx`, `components/library/DetailPanel.tsx` | In progress (TODO-150) — "By performance \| By recording" lens toggle (defaults to performance). Both lenses share the same merged `RecordingRow[]` (from `/api/search` + `/api/collection/prefetch` + `/api/library/badges` — the last merged by `lb_number` for pick/curated/taper badges, TODO-212); the performance lens additionally fetches `/api/library/performances` + `/api/tapematch/families` and groups recordings by show → TapeMatch family → member. The recording lens renders ★ recommended / curated / `absGrade` / confirmed-taper (upgrading the raw taper pill) badges inline; the performance lens's view menu includes a combined "Any curated pick" (`curatedAny`) filter alongside the per-curator ones. Each lens has its own facet rail and virtual year-grouped table. Right-click context menu and a checkbox bulk-select bar (recording lens: Create torrent/Add to qBittorrent/Update location/Remove) are wired in via `actions.tsx`'s shared registry. Selecting a row opens a zoned detail panel (`DetailPanel.tsx`: ActionBar/ShareSeed/AssetStrip/Setlist, step 8; recording lens also has a Quality tab showing LB Rating + Concert Ranker AI Quality Index side by side, a Picks tab (show-pick rank/score + `EvidenceList`, lazy `/api/picks/for/<lb>`), and a Taper tab (attribution tier/conflict + `EvidenceList`, lazy `/api/tapers/attributions/<lb>`, confirm/reject buttons in curator mode) as a third column on either lens; TODO-162 P5b added an Olof tab on both lenses (Still On The Road setlist with encore/credits/annotations/take status, NET + year concert #s, recording info, notes, BobTalk quote, chronicle diary entries, circulation provenance, and a per-copy setlist comparison via `POST /api/olof/compare`) — gated on `/api/olof/status` `events > 0` (react-query `staleTime: Infinity`), so it never renders on installs without local Olof data. Live at `/library`, sidebar nav item "Library" (featured, top of the Library group, above My Collection) — step 9. Performance lens show rows and the detail panel render an "Unconfirmed" pill for degraded (`confirmed: false`) shows recovered from the `lb_category='unknown'` bucket (TODO-151). `m3u` (Export show as M3U) is wired for performance rows. `sources`/`notify` row actions and the TapeMatch family `note` field remain unexposed (no backend/UI to wire to). i18n pass (step 10) **done** — all in-screen strings extracted to the `library` namespace in `locales/*.json` and the three files converted to `t()` (the shared action registry takes a `TFunction` param since the builders are plain functions; counts pluralised via `_one`/`_other` keys); the 5 non-English locales filled via DeepL. The performance lens absorbed the retired standalone Gaps screen: `db.get_performances` unions in recording-less rows for every `olof_events` concert date with no circulating recording (`gap_analysis.uncirculated_dates`), carrying an explicit `coverage: 'uncirculated'` (past, no tape) or `'upcoming'` (not yet happened) field; a matching `uncirculated` view and Coverage facet surface them, and the detail panel's Olof tab falls back to `GET /api/shows/<iso>/olof` (`OlofShowZone`) for these rows since they have no lbNumber to key the recording-aware Olof/compare fetches on. TODO-310 P4: a one-shot `?view=<PerfView>` search param (same consume-then-clear shape as `?lb=`) switches to the performance lens and applies that view — this is what the Data Freshness card's taper-conflict "Review →" button targets (`/library?view=taperReview`). |
| ScreenBootlegs | `screens/ScreenBootlegs.tsx` | Done — year/CDs filters, catalog browser, CSV export |
| ScreenTapeMatchCuration | `screens/ScreenTapeMatchCuration.tsx` | **The** TapeMatch screen at `/tapematch` (Library nav group) since 2026-07-28, built from `archive/specs/design_handoff_tapematch_curation/` (README §1–§12; build state + decisions in that folder's `WORK_PACKAGE.md`). It replaced the read-only `ScreenTapeMatch.tsx` (deleted) once the phase-6 write path reached parity; `/tapematch/curation` redirects to `/tapematch`, query string preserved. §1 top bar (crawl status + start/stop, carried over from the old screen), §2 triage queue rail (j/k/enter/esc, needs/conflicts/all/done filters), §3 date header with family chips, verdict clamp and `Accept families`, §5 family-ordered similarity matrix off `/api/tapematch/pairs` (same-family cells tinted by family colour, non-family cells on an accent ramp, `n/c` hatching, LB-page conflict dot, symmetric selection with cross-dimming, `role="grid"` roving-tabindex nav, compact 22px columns past 20 recordings), §6 speed & lag strip off `/api/tapematch/sources` (signed-√ ppm axis, A4 glyph vocabulary, greedy lane packing, two-click pair building per D7), §7 analysis verdict cards parsed client-side by `lib/analysisMd.ts` with the raw `analysis.md` behind a disclosure (also carried over), and the §8 pair dossier — docked ≥1520px, scrim-backed drawer below — with verdict block, conflict callout, A/B listening panel, four threshold-marked evidence bars, the LB-page claim quote, LB headings deep-linking to `/library?lb=`, and the judgment control writing `human_judgment`/`human_notes` via `POST /api/tapematch/pairs/judgment` (explicit Cancel/Save per D4, §10.7 save-status line). `Accept families` posts to `/api/tapematch/dates/accept` → `tapematch_date_curation`, which is what makes a date `curated`. §11 `report.md` overlay (phase 7): `Open report.md` in the date header opens `components/tapematch/ReportSheet.tsx`, a portalled read-only sheet over the workspace off `/api/tapematch/report`, parsed by `lib/reportMd.ts` — Coverage as a stat row with warn-barred not-on-disk rows (A3), the `## tapematch output` fence split into one collapsible x-scrolling monospace panel per `=== MARKER ===` with DIAGNOSTICS/CLUSTERS open by default (A1), an outline rail nesting those markers with counts only where a count means something (A2), LB chips and clickable audit rows that select a recording or open a pair's dossier, a stale banner plus dashed `YOUR JUDGMENT` annotations wherever a judgment post-dates the file, a Rendered/Raw toggle (line gutter + four-token tinting), Copy/Download/Print, and a §11.1 print block that re-inks the document for paper. Prose blocks render through `react-markdown` + `remark-gfm` (Q5). §10's edge and transient states (phase 9): skeletons that render the real grid so nothing reflows, a fetch-error block carrying the real request/error/run/attempt, per-filter rail empty copy, mute zero-recording and solo-recording states, and the dossier drawer's slide-in + focus trap. §12's run diff (phase 8): `Compare runs` in the date header opens `components/tapematch/RunDiffSheet.tsx` — the same `SheetShell` overlay as §11 — with two run pickers off `/api/tapematch/runs`, two snapshots off `/api/tapematch/run_snapshot`, and the diff itself computed in `lib/runDiff.ts` (successor-mapped family regrouping, a delta matrix whose fill is magnitude and whose ring is a flipped call, a pair-change table and a judgment-impact list). §12.1's pipeline-cause list is stated as underivable rather than guessed: runs record no threshold set. The build is complete — all nine phases shipped. **Not internationalised** — all strings are hardcoded English (TODO-275); the retired screen's `tapematch.*` locale keys are kept for that pass. |
| ScreenSongs | `screens/ScreenSongs.tsx` | Song-centric browser at `/songs` (Library nav group; 2026-07-11, TODO-230). Debounced song search rail (`/api/songs?q=`), per-song performance table (`/api/songs/performances`): date, venue/city, event-type pill, take status, encore marker, recordings as LB deep-link buttons (pick pill for `pick_rank===1`, abs_grade letter). Sort: date (default) or best-first (rank-1 recording's grade). Curator-gated canonical-rename → `POST /api/songs/alias` (hidden for non-curators via `useSettingsStore.curatorMode`). |
| ScreenTimeline | `screens/ScreenTimeline.tsx` | Read-only timeline navigator at `/timeline` (Library nav group; 2026-07-24, TODO-268, `archive/specs/FABLE_TIMELINE.md`). Zoomable Decade→Tour→Night grid with breadcrumb back-out, cells colored by best grade on the sequential `--lbb-seq-*` ramp (`tokens.ts`). Three visual states per tier — graded (ramp), circulating-ungraded (neutral held-fill), no-tape (`--lbb-mute-*`). Fed by `/api/timeline/summary` → `/decade/<int>` → `/tour?name=&decade=`. Clicking a graded or held-but-ungraded night opens an in-app dossier iframe viewer (`/api/dossier/html?...&inline=1`) with an "Open full export…" hand-off to `DossierExportModal`. Empty state when `olof_events` is absent. |
| ScreenFingerprint | `screens/ScreenFingerprint.tsx` | Setlist-fingerprinting curator review queue at `/fingerprint` (Curator nav group, gated; 2026-07-13, TODO-225). "Scan for matches" button runs `POST /api/fingerprint/scan`; expandable-row table (`GET /api/fingerprint/suggestions`) lists each suggestion's LB, raw entry date/location, matched show (date/venue/type pill), score %, matched/total song count, and an expand toggle revealing matched vs. missing song lists. Status filter chips (pending/dismissed/all). Curator-only Dismiss button → `POST /api/fingerprint/suggestions/dismiss`. Suggestions are never auto-applied — the curator hand-edits the entry's date via DB Editor after reviewing a match. |
| ScreenChecksumDisputes | `screens/ScreenChecksumDisputes.tsx` | Curator triage of checksum_disputes at `/checksumdisputes` (Curator nav group, gated; TODO-299). Reads `GET /api/checksum-disputes?grouped=1` — findings pair the db/lbdir rows for one disputed value, bucketed db_error / audio_differs / retag / receipt_unknown / lbdir_only (`checksum_provenance.get_findings`); verdict + reference filters; confirm/dismiss via `PUT /api/checksum-disputes/<id>`. Library detail panel shows an open-dispute badge; Lookup flags NOT FOUND rows the uploader's checksum vouches for. |
| ScreenWtrfReview | `screens/ScreenWtrfReview.tsx` | Curator review of WTRF fetch results at `/wtrfreview` (TODO-193): confidence, signals, topic links, per-candidate confirm on ties, reject. |
| ScreenCoverage | `screens/ScreenCoverage.tsx` | "Complete against LB" progress/award screen at `/about/coverage` (2026-08-12, `instructions/design_handoff_lb_coverage_award`). Not a sidebar destination — reached from the About dialog's "Collection progress" row, but a real deep-linkable route so the milestone survives a reload. One component; the gold award treatment is a state of it (`coverage.complete`), not a separate screen. Fed by `/api/lb/coverage`; per-decade bars, catalogue-snapshot provenance, and a client-side 2× canvas certificate renderer + export modal (PNG). Award gold is the fixed per-mode `--lbb-award-*` ramp in `tokens.ts`, never an accent, so it reads identically under all eight accents and both frame palettes. |
| ScreenLbdirLedger | `screens/ScreenLbdirLedger.tsx` | Full per-entry LB ledger at `/lbdir/ledger` (2026-08-17, TODO-305). Reached from ScreenCoverage's "View full ledger"; not a sidebar destination. Fed by `/api/lb/coverage/ledger`: filter chips (all / in collection / missing / no family yet / needs review), free-text search over LB#/date/location, 100-row paging, per-row state pill (verified/held/unmatched/missing) with matching edge tone; a row click opens `/library?lb=<n>`. `filter`/`page`/`q` are URL state so a view is shareable and survives a reload; `?lb=<n>` deep-links to the page holding that entry (backend resolves the page, then the URL is rewritten to it). |
| ScreenLbdirSync | `screens/ScreenLbdirSync.tsx` | LB catalogue sync at `/lbdir/sync` (2026-08-17, TODO-305). Installed-catalogue header (snapshot label/version/published/imported/entries), a manual "Check LB for an update" (`GET /api/master/github_check` — the install itself still happens in Setup, which the newer-version banner links to), and the import history table from `/api/lb/snapshots` with per-update entry delta and status-change count. Rows predating `lb_snapshot_history` are shown as one muted `synthetic` row labelled as such. |
| ScreenThemes | `screens/ScreenThemes.tsx` | Done — mode/density/accent, frame theme (palette) + card style (framed/flat), typeface/font-size, custom color tokens |
| ScreenPipeline | `screens/ScreenPipeline.tsx` | Done — folder queue, 5-step workflow (verify/lookup/lbdir/rename/collect), bulk-actions menu, Auto-run + Auto-rename toggles. 2026-07-16: absorbed the four standalone "Advanced tools" screens (ScreenVerify/ScreenLookup/ScreenRename/ScreenLBDIR deleted): lbdir stage gained a Re-scan button (`POST /api/lbdir/check` re-run anytime); rename stage gained the multi-LB disambiguation panel ("Choose LB" → `/api/folder_link` + `/api/lb_alias/resolve`, Pin/Standardize/Unpin) |
| ScreenQuickLookup | `screens/ScreenQuickLookup.tsx` | Done — paste/clipboard/drop zone, per-row checksum results table; accepts a router-state `seed` (from Collection missing-LB flows) and auto-runs it on arrival |
| ScreenAttachments | `screens/ScreenAttachments.tsx` | Done — LB rail, file list, text/HTML/image/binary viewer |
| ScreenSpectrograms | `screens/ScreenSpectrograms.tsx` | Done — tool dots, batch generate, PNG viewer |
| ScreenMap | `screens/ScreenMap.tsx` | Done — filter rail + browser map launcher |
| ScreenDbEditor | `screens/ScreenDbEditor.tsx` | Done — multi-DB (`losslessbob`/`batchverify`/`tapematch`) table browser, query console, curator-gated edit/delete/export at `/dbeditor`. Sidebar side-panels (losslessbob DB only): DB Integrity, LB Aliases, and **Known Tapers** (TODO-258) — a filterable list of merged known-taper aliases with builtin/user origin tags (`/api/tapers/aliases`), curator-gated inline add + remove, and a "Recompute derived data" button that streams the chained `/api/derived/recompute` SSE with per-step status dots. |
| ScreenScraper | `screens/ScreenScraper.tsx` | Done — curator-gated (`CuratorRoute`) at `/scraper`: site crawler, entry scraper, bootleg catalog, bobdylan.com, setlist.fm, geocoder, per-tab live log (`scraperLogStore`). **WTRF Seeding** tab (2026-08-30): paste a list of WTRF topic links, resolve each to its LB number and `.torrent` attachment, and seed via `POST /api/wtrf/seed_links` (SSE) — options for the overlay, sidecar re-fetch, partial overlay and paused-add, a Dry run that downloads nothing, and a recent-attempts table. **Preservation** tab (2026-07-23, TODO-266) drives the preservation stack via `/api/preservation/*`: job chips (verify/baseline/linkcheck/snapshot) with per-job options, Run/Stop, a 2 s poll feeding progress bar + stage pill + diffed log lines, a per-job result StatGrid with failed/cancelled banners and an Open report button, the mirror restore one-liner, and a "Snapshots on disk" table (files, size, seal, sealed state, folder-open). Note the screen's table convention: `TR` injects a 3px edge-bar `<td>`, so every colgroup needs a leading `<col width=3>` and every thead a leading `<TH />` (BUG-273). |
| ScreenSharing | `screens/ScreenSharing.tsx` | Done — Cloudflare Tunnel file-sharing at `/sharing`: create/list/revoke shares, copy share URL |
| ScreenTrading | `screens/ScreenTrading.tsx` | Done — collection trading at `/trading`: export `.lbcollection`, import/manage friend collections, compare diffs |

### Shared stores (`lib/`)

| Store | Purpose |
|-------|---------|
| `folderQueueStore.ts` | Canonical folder list shared across Pipeline, Library, Collection, Spectrograms |
| `lookupStore.ts` | Lookup-step shared types only (store stripped 2026-07-16 with the standalone screens) |
| `verifyStore.ts` | Verify-step shared types only (store stripped 2026-07-16) |
| `lbdirStore.ts` | LBDIR-step shared types only (store stripped 2026-07-16) |
| `spectrogramStore.ts` | Spectrogram job state |
| `attachmentsStore.ts` | Attachments viewer state |
| `scraperLogStore.ts` | Scraper screen per-tab live log lines (module-level, survives tab navigation) |
| `tokens.ts` | CSS design tokens (colors, spacing, typography) |
| `lbUrl.ts` | Consolidated `losslessbob.com` base URL + `detail_url()`/link builders (BUG-221 GUI-side fix — backend twin is `paths.py: SITE_BASE_URL`/`detail_url()`) |
| `useResizableColumns.ts` | Shared hook for draggable/persisted virtual-table column widths |

---

## Key Data Flows

### Lookup
```
User pastes text / drops files
  → POST /api/lookup {text}
    → parse_checksum_text() — regex extraction
    → lookup_checksums() — SQLite query per checksum
    → aggregate per LB number
  ← {summary[], detail[]}
  → Color-code tables
  → Signal → Rename tab auto-populates
```

### Import
```
User clicks Import / file dropped in data/
  → POST /api/db/import {file_path}
    → MD5 hash file; skip if matches stored import_hash
    → parse tab-delimited rows
    → INSERT OR IGNORE into checksums
    → store import_hash in meta
  → If auto_scrape: scrape new LB numbers
```

### Scrape
```
User clicks Scrape All / Range / Single
  → POST /api/scrape/start {lb_numbers, force, use_local_pages}
    → Background thread: for each LB:
        if use_local_pages and data/site/detail/LB-{N:05d}.html exists:
            read HTML from disk (no network)
        else:
            GET /detail/LB-{N:05d}.html
            save HTML → data/site/detail/LB-{N:05d}.html
        Parse HTML → entries table
        Download missing files → data/site/files/
        Sleep delay_ms only if source was web
  ← GET /api/scrape/status every 1s
  → Progress bar + log update ([local] / [web] label per entry)
```

---

## Checksum Format Reference

```
# FFP (FLAC Fingerprint)
filename.flac:8d08d2e3b1e3c3c8f3a3c3c3c3c3c3c3

# MD5 (with or without asterisk)
8d08d2e3b1e3c3c8f3a3c3c3c3c3c3c3 *filename.flac
8d08d2e3b1e3c3c8f3a3c3c3c3c3c3c3  filename.flac

# ST5 / SHA1 (40-hex)
8d08d2e3b1e3c3c8f3a3c3c3c3c3c3c3c3c3c3c3 *filename.shn
```

---

## GUI (Next) Conventions

- **State: zustand stores, not Context/Redux.** `store.ts` holds app-wide settings (`useSettingsStore`, persisted to localStorage via `zustand/middleware`'s `persist`). Screen-scoped shared state (folder queues, job progress, viewer state) lives in one small store per concern under `lib/` (`folderQueueStore.ts`, `verifyStore.ts`, `lbdirStore.ts`, `spectrogramStore.ts`, `attachmentsStore.ts`, `scraperLogStore.ts`, `lookupStore.ts`) — never one giant store. `ScreenLibrary.tsx`'s `useLibraryFilterStore` (both lenses' filters + view state) is persisted to localStorage (`lbb-library-filters`, Set-aware replacer/reviver) so the exact Library view survives app restarts (BUG-271). Data fetched from the backend is NOT put in zustand; it goes through `@tanstack/react-query` instead — whose cache is itself persisted for the four bulk keys (`collection-prefetch`, `library-catalog`, `library-performances`, `library-badges`) to IndexedDB via `PersistQueryClientProvider` + `idb-keyval` in `App.tsx` (7-day maxAge, buster `lbb-cache-v1`), so relaunches render instantly from the last snapshot while a staggered background refetch reconciles. `App.tsx` also persists the last route (`lbb-last-route`) and reopens on that screen at launch.

- **Refetch after mutation:** The dominant pattern is `@tanstack/react-query`'s `queryClient.invalidateQueries({ queryKey: [...] })` right after a successful mutation (e.g. `ScreenLibrary.tsx` invalidates `['library-catalog']`/`['collection-prefetch']` after an edit). Where a value must be threaded down as a plain prop instead of re-queried (no query involved), bump a local numeric "version" state (`useState(0)`, incremented on save) and pass it as a prop so the child's own `useEffect` re-derives from it — see `ScreenCollection.tsx`'s `personalSaveVer`/`personalMetaVersion`. Long-lived reference data uses `staleTime: Infinity` (e.g. Library's `library-catalog` query) since it only changes via an explicit recompute action.

- **Virtual tables:** Large row sets (Search, Library, similar screens) use `@tanstack/react-virtual`'s `useVirtualizer` — `count` = flattened row+group-header item list, `getScrollElement` = the table's scrolling container ref, `estimateSize` per item kind (group header vs. data row), `overscan: 12`. Group headers (e.g. year dividers) are flattened into the same virtualized item list as regular rows, not rendered separately, so scroll math stays correct.

- **Toast:** `components/primitives.tsx` exports a shared `Toast` component (`ToastTone = 'ok' | 'bad' | 'info'`), ported from an original per-screen implementation in `ScreenCollection.tsx`. New screens should import the shared one rather than re-implementing a local toast.

- **i18n `t()` rules:** All in-screen user-facing strings go through `react-i18next`'s `useTranslation()` / `t()` — no hardcoded English strings in JSX. Each screen (or closely related screen group, e.g. Library's three files) gets its own namespace key in `locales/*.json`; counts that pluralise use `_one`/`_other` key suffixes (i18next pluralization), not manual `count === 1 ? … : …` ternaries. New keys are added to `en.json` first, then translated into `de`/`fr`/`es`/`it`/`nl` via `/gui-next-i18n` (DeepL) before merging — see CLAUDE.md's i18n bookkeeping rule.

- **Command palette (Ctrl+K, TODO-263):** `components/CommandPalette.tsx`, mounted once in `AppShell`. One fuzzy box: type an LB number (`^(lb[-\s]?)?0*(\d{1,5})$` → "Go to LB-N" top hit → `/library?lb=N`), a screen name (fuzzy over the shared nav registry), or a date/venue fragment (debounced `GET /api/search`, ≥2 chars, stale-response guarded, degrades silently on backend error). `lib/navigation.ts` is now the **single source of truth for screens** — `NAV_GROUPS` + types moved out of `AppShell.tsx`; both the sidebar and the palette consume it, so curator-gated screens vanish from both when `curatorMode` is off. `lib/commandRegistry.ts` is the extension point: `registerCommands()`/`getCommands()` let future feature modules add palette actions (each `PaletteCommand.run` returns `void` to close or `Promise<string>` to show a footer outcome) with no palette-file edit — v1 ships nav commands + `action.checkUpdate` (`/api/flat_file/discover`). `lib/fuzzyMatch.ts` is the standalone scorer (subsequence match weighted by consecutive runs, word-start hits, position). SSE-backed actions (recompute, scans) are deferred to the activity center per the spec's D4. i18n keys under the top-level `palette` namespace.

---

## Notable Implementation Details

- **LB number URL padding:** LosslessBob URLs use 5-digit zero-padded numbers (`LB-00042`). The scraper and directory names use `f"{lb_number:05d}"` formatting.
- **Checksum generation (FFP):** Reads raw FLAC file bytes 18–34 from the `STREAM_INFO` metadata block, which is the MD5 signature of the decoded audio stream — not a hash of the file itself.
- **Local API port:** Flask runs on port 5174, hardcoded in every place below — change atomically and log it in CHANGELOG.md:
  - `backend/app.py` (fallback when run as `__main__`)
  - `gui_next/src/main/index.ts` (`FLASK_PORT`, Electron main process)
  - `gui_next/src/preload/index.ts:7` (`FLASK_PORT`, exposed to renderer as `window.api.flaskPort`/`flaskBase`)
  - `run_backend.py:40` (`--port` default)
  - `cli.py` (`--port` default, `serve`/interactive subcommands)
- **File access restriction:** `.claude/settings.json` restricts Claude Code to read/write only within this project directory and `~/.claude/` (memory). Bash commands are not path-restricted.

---

## Change Log

**Frozen as of 2026-07-07.** This table is historical only — no new rows are added. The
sole narrative change log is now `CHANGELOG.md` (rolling ~2-month window) plus
`CHANGELOG_ARCHIVE.md` (older entries).

| Date | Change |
|------|--------|
| 2026-07-05 | Docs restructure for context efficiency: `.claude/CLAUDE.md` rewritten (grep-first reads, skill delegation); nested rules added at `gui/CLAUDE.md` + `tools/tapematch/CLAUDE.md`; `CHANGELOG.md` now rolling ~2-month window with 2026-05 entries moved to new `CHANGELOG_ARCHIVE.md`; PROJECT.md gains this `## Contents` index. |
| 2026-07-04 | TapeMatch `addon_links.rule_d` SHIPPED (both-convention nmfp embedding merge, t_emb 0.75): observations.db `pairs` gains `emb_score`/`emb_score_global` (REAL nullable, idempotent ALTER); `verdict.py` `_rule_d_emb_both`; `regression.py` gains `score --set PATH` + additive-passthrough (`_passthrough_with_rule_d`). New label sets/tooling: `regression_set_v2.json` (3 objective negative flips; frozen v1 untouched), `fn_label_census.py`, `emb_fullset_eval.py`, `persist_emb_scores.py`. Frozen-set result: recall 41.8%→43.4% at abs fp=9 (zero new FP); v2 43.5% at fp=6. See `tools/tapematch/TIER_B_FULLSET_REPORT.md`. |
| 2026-07-04 | Tier B nmfp harness extended beyond the pilot eval set to the full frozen set: new `tools/tapematch/build_fullset_worklist.py` (every frozen negative + every currently-FN frozen positive with corr<0.05, sourced/derived via imported `regression.py`/`tapematch.verdict` logic — not reimplemented) writes `fullset_pairs.json`/`fullset_sources.json` (+ `--pilot N --seed 42` restricted variants) in the `embed_eval_set.json` schema so `nmfp_embed.py --eval-set` consumes them unchanged. New `tools/tapematch/emb_score_pairs.py` scores any such pairs file against `embed_cache/` by importing `embed_eval.py`'s existing `_load_source`/`_pair_score` (tol=2s aligned + tol=0 global), writing `<stem>_scores.json`. `nmfp_embed.py` docstring-only update (documents the pre-existing `--eval-set` option); `--workers` was evaluated and deliberately not added (TF/essentia state after model+checkpoint load is not fork-safe). Read-only against `observations.db`; no schema/config/verdict changes, no audio/model runs. |
| 2026-07-03 | BUG-235 fix: `tools/tapematch/tapematch/trim.py` `performance_envelope` gains a dynamic-range guard (`trim.min_dynamic_range_db`, new config key, default 10.0) — skips trim and keeps the full recording when whole-source energy contrast (p90-p10) is too narrow to trust (heavily normalised/compressed sources caused the fixed p10+6dB energy gate to chatter, cutting 30-70% of a recording as spurious "crowd padding"). Found live via 2025-11-16/17 Glasgow test runs. New `tools/tapematch/tests/test_trim.py`. No losslessbob.db schema/route changes. |
| 2026-07-03 | CC_TAPEMATCH_ADDON effort CONCLUDED — Tier C (Task 7) rejected. New isolated env `tools/tapematch/.venv-emb` (torch 2.6.0+cu124) + package `tools/tapematch/embedding/` (config.yaml, melspec.py, augment.py — 7-op AugmentChain, model.py — ConvEncoder 587,712-param contrastive encoder + symmetric NT-Xent, data.py — hard-neg mining from `observations.db`, train.py, infer.py, aug_sanity.py, ckpt/tierc.pt trained checkpoint). Trained 30 epochs/7170 steps (69.8 min) on 61,253 same-show-hard-negative windows; Gate 7.3.1 (aug-sanity) passed, Gate 7.3.2 (decisive TP/TN separation) REJECTED (gap -0.017/-0.074, worse than Tier B's pretrained-nmfp -0.034 baseline) — no verdict/schema/route changes shipped. Closes CC_TAPEMATCH_ADDON at the unchanged **recall 41.6% / precision 98.6% / fp=9**. New audit tooling: `tools/tapematch/dump_calibration_audit.py` + `build_calibration_audit_html.py` → `calibration_audit.json`/`.html` (self-contained interactive table of all 2965 frozen pairs' truth label vs current verdict vs LB catalog relation-text, for manually auditing the `lb_says_same` ground truth — a meaningful slice of which is known to be curator label noise). No losslessbob.db schema/route changes. |
| 2026-07-02 | CC_TAPEMATCH_ADDON Task 3 (Tier A): spectral-ratio stationarity. `match.py` gains `spectral_ratio_stationarity` (windowed-coverage grid, own `spectral_stationarity.*` knobs; per-window log-mel ratio via `librosa.filters.mel`, capped at `min(hf_ceiling_a, hf_ceiling_b, 0.45*sr)`, quiet-frame excluded per side; `1 - mean_band(std_w(R_w))/stationarity_norm_db` clipped [0,1], `None`-safe below `stationarity_min_windows`). `observations.db` `pairs` gains nullable `spec_stationarity` REAL (CREATE + idempotent ALTER; `insert_pairs` persists it). `verdict.py` `METRIC_KEYS` gains the column but **no OR-path** — conjunctive-only per spec, combination rules deferred to Task 5's `addon_links`. New config block `spectral_stationarity:` (**enabled=false**, uncalibrated). `cli.py`'s per-source lineage pre-pass (`hf_ceiling`/`noise_floor`) moved earlier — unconditional, pure reordering — so the cross-pair loop can read it; scores `spec_stationarity` gated on `spectral_stationarity.enabled` (zero cost while dormant). 185 tests green (7 new stationarity + 1 new verdict-equivalence + 177 prior). Not yet calibrated on real audio. No losslessbob.db schema/route changes. |
| 2026-07-02 | CC_TAPEMATCH_ADDON Task 2 (Tier A): shared-flaw event fingerprint. `match.py` gains `extract_flaw_events` (per-source dropout/click/cut timeline — content-blind, lineage-only) and `flaw_match_score` (pair scoring under speed-mapping, `None`-safe below `flaw_min_events`). `observations.db` `pairs` gains nullable `flaw_match_score` REAL, `flaw_n_events_a`/`flaw_n_events_b` INTEGER (CREATE + idempotent ALTER; `insert_pairs` persists them). `verdict.py` OR-path (gated `flaw_fingerprint.enabled`, inert on NULL — same dormant pattern as the triplet path). New config block `flaw_fingerprint:` (**enabled=false**, uncalibrated). `cli.py` computes flaw timelines per source (gated, zero cost while disabled) and persists per-source event count + serialized timeline into the run JSON `sources` section (not the DB — variable-length). 177 tests green (10 new + 167 verdict-equivalence, 3 new proving byte-identical inert behaviour). Not yet calibrated on real audio. No losslessbob.db schema/route changes. |
| 2026-07-02 | CC_TAPEMATCH_ADDON Task 1 (Tier 0): new `tools/tapematch/audit_fn.py` recomputes the current corr<0.05 FN population (859 pairs, via `verdict.cluster_verdicts`), draws a stratified 60-pair sample (speed-corrected/speed-unknown/staircase x hf_ceiling-gap), and assesses each via a transparent `label_assessment` heuristic (explicit "different recording" text, taper-name conflict, duration-ratio mismatch, explanatory lossy/band-limited lineage, throwaway 4-band envelope-corr quick check). Writes `tools/tapematch/FN_AUDIT_REPORT.md`: label-noise rate 36.7% (22/60, Wilson 95% CI 25.6–49.3%) → **re-based recall ceiling ~80.0%** (CI 73.1–86.0%). `observations.db` `pairs` gains nullable `label_suspect` INTEGER (CREATE + idempotent ALTER in `tapematch_session.open_obs_db`; NULL=not-assessed, 1=suspect — 22 rows flagged). Frozen-set labels (`regression_set.json`) not edited. No losslessbob.db schema/route changes. |
| 2026-07-02 | TapeMatch recall-recovery Tasks 5–7 (CC_TAPEMATCH_FIXES) + Phase-2 verdict. `match.py`: `estimate_ratio_v2` (prior-centered, confidence-reporting; old `estimate_ratio`→`estimate_ratio_v1_deprecated` for A/B), `duration_ratio_prior`, `pitch_ratio_pyin` (Tasks 5/6.2), and a DORMANT ratio-invariant triplet fingerprint (`triplet_hashes`/`triplet_window`/`_fingerprint_peaks`, Task 7). `align.py`: `residual_ppm_from_lag_curve` (r²-guarded, Task 6.1) on the primary path only. `cli.py`: v2 confidence gate → `speed-unknown` routing. `verdict.py`: triplet OR-path (inert when disabled). `observations.db` `pairs` gains nullable `fp_triplet_score` (CREATE + idempotent ALTER; `insert_pairs` persists it). New config keys `align.ratio_confidence_min=6.0`, `align.pyin_fallback=true`, `fingerprint.triplet.*` (**enabled=false**). New `calibrate_triplet.py`, `RECALL_RECOVERY_REPORT.md`. **Triplet REJECTED** (same-show pairs collide, made 5 false merges → disabled). Final precision-safe recall **41.6% / precision 98.6% / fp=9** (vs 38.3%/98.2% audit baseline); 93% of FN are non-correlating even when correctly speed-aligned → >80% needs the out-of-scope contrastive-embedding model. 175 tests green. No losslessbob.db schema/route changes. |
| 2026-07-02 | TapeMatch recall-recovery Task 1 (CC_TAPEMATCH_FIXES): new `tools/tapematch/tapematch/verdict.py` (single source of truth for the pairwise clustering decision — `pair_links`, conditional `fp_threshold`, lo-fi `_effective_hiss_median`, transitive `cluster_verdicts`, `load_lineage_pairs`) and `tools/tapematch/regression.py` (freeze/score/score --cached harness reproducing the labeled-pair baseline). `match.cluster()` gains a `link_fn` predicate; `cli.py` routes clustering through `verdict.pair_links`. `observations.db` `pairs` table gains nullable `windowed_frac`/`hiss_frac`/`hiss_median`/`fp_score`/`nyquist_capped_a`/`nyquist_capped_b` (CREATE + idempotent ALTER in `open_obs_db`; populated by `insert_pairs`). New config keys `fingerprint.cluster_threshold_staircase/_curator`, `secondary_match.hiss_merge_median_lofi`/`hiss_lofi_ceiling_hz`. New `tools/tapematch/rerun_cat3.py` (Task 2). Recovered `observations.db` from Trash (was 0-byte stubs). No losslessbob.db schema/route changes. |
| 2026-07-01 | Quality tab gains Concert Ranker raw-signal visualizations: `GET /api/quality/<lb>` (`backend/app.py`, new `_quality_metrics_for()` helper) reads `quality_recording_metrics.metric_json` for the same scan and bands stereo width/mono, `clip_fraction`, `crowd_snr_db`, bass/mud/harsh tonal ratios, and source-type flags (lossy/minidisc/32k DAT/cassette/TV-band) into human labels via `concert_ranker.scoring.band_metric()` + `config.resolve_band_set()` (same thresholds `verdict_text` already uses); `DetailPanel.tsx` gains `QualityMetricsPanel` (tone-colored `MetricBar` meters + `FlagChip` pills) rendered below the LB Rating/AI Quality Index tiles. New i18n keys `library.quality.metrics.*` in all 6 locales. No schema changes. |
| 2026-07-01 | New "Quality" page on the library detail panel: `GET /api/quality/<lb>` (`backend/app.py`) reads the latest Concert Ranker scan row from `quality_recording_scores`; `gui_next/.../DetailPanel.tsx` `RecordingDetailPanel` gains a fourth "Quality" tab (owned rows only) showing bold `Fact` cards for the catalog LB Rating and Concert Ranker's AI Quality Index (`abs_grade` + `abs_score`/100) side by side, plus `verdict_text`. New i18n keys `library.panel.tabQuality` / `library.quality.*` in all 6 locales. No schema changes (reuses existing `quality_recording_scores`). |
| 2026-07-01 | BUG-231/232: `backend/wtrf_scraper.py` WTRF matcher gains a deterministic checksum body-search (primary lookup; `_search_board` gained `subject_only` flag, `_checksum_search_terms` helper) that resolves straight to the correct taper's post regardless of topic-title date format; date-variant subject search demoted to fallback and now unions across all variants. Cross-recording guard disqualifies candidates whose body checksums resolve to a different lb_number (new `backend/db.py` `lookup_checksum_owners()`), ending false "ambiguous" ties. No schema/route changes. |
| 2026-07-01 | BUG-219: `gui_next/src/renderer/src/screens/ScreenLibrary.tsx` gains a module-scope `useLibraryFilterStore` (zustand) holding both lenses' search/filter state, so it survives the screen unmounting on navigation instead of resetting via local useState. No schema/route changes. |
| 2026-07-01 | BUG-220: `/api/scrape/start` (`scrape_start`, `backend/app.py`) now queues gap LB numbers (no existing checksums row within [start_lb, end_lb]) into the actual scrape thread, not just an `insert_missing_entry()` stub — private-status gaps still excluded. No schema/route-signature change. |
| 2026-06-30 | BUG-228: `/api/rename/apply` and `/api/folder/rename` (`backend/app.py`) now best-effort sync qBittorrent's save path/root folder name via `backend.filer._sync_qbt_location()` after a successful rename, so a torrent already tracked in qBittorrent keeps seeding instead of erroring on missing files until an unrelated later "file" step happened to fix it. `relocate_tracked_torrent()`'s DB-tracked branch (`backend/qbittorrent.py`) now also calls `rename_torrent_root()`/`recheck_torrent()`, matching its fallback branch. No schema/dependency changes. |
| 2026-06-30 | TODO-193: `backend/qbittorrent.py` `add_torrent_for_download()` gains a `paused` param (sends `paused`+`stopped` form keys on add); `tools/wtrf_fetch_missing.py` gains `--paused` CLI flag so batch WTRF fetches can queue matches in qBittorrent without starting the download. Used for a full batch run against the 220 missing LB entries above LB-16000 (113 paused-added, 22 downloaded-only, 85 unmatched — see `wtrf_skipped_review.md`). |
| 2026-06-30 | TODO-183: Concert Ranker — true 5-9 kHz sibilance. `concert_ranker/features.py` `_sibilance_native()` computes `sibilance_ratio_db`/`sibilance_crest` from `NativeProbe` (native-rate, per-window PSDs) instead of the bulk-rate averaged-PSD approximation, wired into `extract_hf_native()`. No schema/route changes — new keys ride in the existing `metric_json` blob. Not yet in `QUALITY_MODEL` (needs a calibration run against real scanned audio). |
| 2026-06-29 | TODO-183: Concert Ranker filtering + floors, scan_id=18 (full-library rescan post hum-fix). Non-concert categories (studio/interview/tv/compilation/rehearsal/radio/soundcheck) and private/missing/non-public entries excluded from worklist + rerank (`concert_ranker/cli.py` `_filter_non_concerts()`/`_filter_non_public()`); xx-date entries reclassified to 'compilation' (`backend/db.py` `classify_entry_categories` tier 0). `hf_ceiling_hz` forced back into `QUALITY_MODEL` (10th predictor). New `_HF_FLOOR_RULES`/`_apply_hard_floors()` in `quality_score.py` caps rank post-prediction (hf_ceiling_hz < 4000 Hz -> D-, < 6000 Hz -> D). `_MIN_CONCERT_DURATION_SEC` = 1800s gate drops sub-30-min recordings. Final scored set 13752 rows (was 16099). |
| 2026-06-27 | CC_LINEAGE_PARSE: New USER table `entry_lineage` in `backend/db.py` (schema DDL + USER_TABLES). Lineage regexes (`_SAME_RE`/`_DIFF_RE`/`_DERIVED_RE`/`_BETTER_RE`) now canonical in `backend/db.py` and imported by `tapematch_session.py`. New functions: `extract_lb_references()`, `_normalise_taper()`, `_compute_parse_confidence()`, `upsert_entry_lineage()`, `get_lineage()`. New `tools/parse_lineage.py` batch script. `GET /api/lineage/<lb>` route. `tests/test_lineage.py` (8 tests). |
| 2026-06-24 | TODO-181: New MASTER tables `curated_lists` / `curated_list_entries` (schema v9->v10) for curator "best of" picks. `tools/import_curated_lists.py` (stdlib-only) imports carbonbit's `data/lists/FLglist.xlsx` (4503 entries) and 10haaf's `data/lists/dylan_boots.zip`+`years.zip` (7572 entries, unioned across both archives). DB + import only — no API routes or Library-screen filter yet. |
| 2026-06-24 | TODO-183: Concert Ranker calibrated against real audio (4 rounds + overnight 697-show decade scan). `concert_ranker/features.py` de-confounded harsh/hiss (level-independent) and reworked hum (harmonic comb) + dropout (isolated-discontinuity, worst-track aggregation); `config.py` bands fitted from the corpus and made **per-decade** (`DECADE_BANDS` 1960s-2010s — each recording banded against its own era; `scoring`/`families` thread the decade; `cli --by-decade` sampler). Calibration scans stored as `quality_scans` (scan_id 6 = current basis). hiss is now the strongest AUD quality predictor (rho -0.64). |
| 2026-06-23 | TODO-183: Concert Ranker v1. New repo-root `concert_ranker/` package (audio quality scoring) — the pre-built scoring brain (`config`/`scoring`/`features`/`calibrate`/`audio/cache`) wired to the real machine: `lb/repo.py` (USER-table persistence, scan-once raw metrics + derived scores), `lb/source_type.py` (SBD/AUD/FM/UNKNOWN), `lb/commentary.py` (commentary mining), `audio/io.py` (ffmpeg decode), `scan.py`/`runner.py` (per-folder scan + staging loop, crash=scrap), `families.py` (rank within `recording_families`, standalone fallback), `calibration.py` (rating×source_class fit harness), `cli.py` (`scan`/`calibrate`/`rerank`/`report`). New USER tables `quality_scans` / `quality_recording_metrics` / `quality_recording_scores` in `backend/db.py`. No new deps. `tests/test_concert_ranker.py`. |
| 2026-06-22 | `tapematch_family_meta` gained `review_flag`/`review_reason` (schema v8->v9); `backend/tapematch_sync.py` now parses each date's `analysis.md` "## Verdict:" line and upserts the flag/reason so analysis-write-up "needs review" calls are queryable via `GET /api/tapematch/families` and surfaced as a warn-tone "Needs review" Pill in the Library recording lens. |
| 2026-06-22 | TODO-289: Unified Library visual refinement (instructions/library Pixel Spec). `lib/tokens.ts` gained nine `--t-*` type-scale role variables (display/title/strong/body/meta/label/micro/mono/mono-sm), four `--w-*` weights (reg/med/semi/bold) and `--track-eyebrow`, emitted in `applyTheme()` and scaled by base fontSize (legacy `--lbb-fs-*` retained for other screens). `screens/ScreenLibrary.tsx`: all raw fontSize/fontWeight literals replaced with role vars; performance-table column model reworked (dead 32px spacer removed, fixed widths Date 104·Show 345·Tour 155·Families 116·Recs 52·★ 46·Coverage 112, trailing flex spacer); recording ★ col 54→48; both summary strips height:40·nowrap (fixes BUG-217). `components/library/DetailPanel.tsx`: both detail panels converted from flat scroll to pinned identity + `TabStrip` + swappable pane (perf tabs Overview/Recordings/Setlist/Seed&Share; recording tabs Overview/Assets/Seed&Share; scroll resets on tab change); `ShareSeedZone`/`AssetStripZone` gained `hideLabel`. `components/primitives.tsx`: `Pill` routed to `--t-micro`/`--w-semi`. New i18n keys `library.panel.tab{Overview,Recordings,Setlist,Assets,Share}` in all 6 locales. Fixed BUG-218 (★ clip). |
| 2026-06-20 | TODO-155: implemented the `design_handoff_pipeline_icons` handoff in gui_next — new `components/pipeline/PipelineIcon.tsx` (`<PipelineIcon stage status size />`, `PipelineGlyph`, `PIPELINE_STAGES`, `PipelineStage`/`PipelineStatus` types) for the five-stage Verify→Lookup→Rename→LBDIR→Collect tiles (Option D tactile tile · Pulse animation · Vivid palette). Tile geometry, radial-gradient fill, bevel/lift shadows, and the `pipeRing`/`pipeSheen` keyframes (wrapped in `prefers-reduced-motion: no-preference`) added to `index.css` under `.pipe-tile*`; derived shades via `color-mix(in oklab,…)` off a single `--pipe-mid` per status. Wired in: `StageNode` in `PipelineParts.tsx` now renders a `PipelineIcon` tile (was a 22px circle), so both the per-row `StageTracker` (queue table) and full-width `StageStepper` (detail view) in ScreenPipeline show the tiles; `STAGE_TO_TILE`/`STATE_TO_TILE` maps bridge the tracker's `file`/`mute` vocabulary to `collect`/`pending`, and running stages now Pulse instead of spin. |
| 2026-06-18 | TODO-150 loose ends tied up: (1) TODO-151 audit — root cause was `_PERF_CATEGORY_MAP` missing `GUEST`/`NET`/`SIDEMAN` mappings for `dylan_performances` categories, so guest-spot/Never-Ending-Tour dates fell through to 'unknown' instead of 'concert'; fixed + backfill version bumped to `_v2` to auto-reclassify existing installs (concert 14092→14329). `get_performances()` also gained a `dylan_performances.venue` fallback and a `confirmed: false` degraded-row path for the remainder (~19 shows now, down from an earlier 198-show heuristic-only estimate); GUI renders an "Unconfirmed" pill on these. (2) `m3u` performance-row action wired: `/api/collection/export/m3u` gained an optional `lb_numbers` filter, `buildPerformanceActions()`/`ScreenLibrary.tsx` wired the handler. `sources`/`notify` actions and the TapeMatch family `note` field stay unexposed — no backend/UI to wire to (would be new features, not loose ends). i18n (step 10) deferred per user decision — English-only is fine for now. |
| 2026-06-18 | TODO-150 phase 9: `ScreenLibrary.tsx` wired into real nav/routing — `App.tsx`'s temporary `/library-dev` route replaced with `/library`; `AppShell.tsx`'s `NAV_GROUPS` Library group gained a new featured "Library" item (id `library`, icon `library`) above "My Collection", showing the existing "NEW" badge. No i18n changes needed — `appShell.nav.library` already existed (reused from the group-header translation) in all 6 locales. i18n for in-screen Library strings (step 10) still open. |
| 2026-06-18 | TODO-150 phase 8: new `components/library/DetailPanel.tsx` — `RecordingDetailPanel`/`PerformanceDetailPanel`, zoned per the design handoff (header, ActionBar, ShareSeed, AssetStrip, optional Setlist). ShareSeed's unified activity log is built client-side from `/api/collection/prefetch`'s existing `torrents`/`forum_posts` arrays (no new endpoint); AssetStrip adds a bulk `/api/attachments/cached` query and a lazy per-row `/api/spectrogram/list` check. `ScreenLibrary.tsx`: both lenses render the panel as a third column on row selection (recording lens reuses its existing `selectedLb`; performance lens adds `selectedMemberLb` alongside `selectedId`, member-row selection taking precedence). |
| 2026-06-18 | TODO-150 decision: `get_performances()` filters to `lb_category = 'concert'` — non-concert recordings (radio/tv/interview/studio/rehearsal/soundcheck/compilation/other/unknown) no longer get grouped into bare show rows; recording lens unaffected. See TODO-151 to audit `lb_category` accuracy now that it gates lens membership. |
| 2026-06-18 | TODO-150 phase 7: new `components/library/actions.tsx` — shared Library action registry (`LibAction` vocabulary, `buildRecordingActions()`/`buildPerformanceActions()`, grouped `ActionMenu`/`useActionMenu()`, `BulkActionBar`); `components/primitives.tsx` gained shared `Toast`/`ConfirmDialog` (ported from ScreenCollection.tsx's local copies). `ScreenLibrary.tsx`: recording lens gained a checkbox column + bulk bar (Create torrent/Add to qBittorrent/Update location/Remove, batched); right-click context menu wired into both lenses (recording rows, performance show rows, performance member rows). All handlers reuse ScreenCollection.tsx's existing backend endpoints — no backend changes. `sources`/`notify`/performance `m3u` action ids omitted (no backend/UI to wire to yet). |
| 2026-06-18 | TODO-150 phase 6: `ScreenLibrary.tsx` gained a performance lens — "By performance \| By recording" toggle, new `PerformanceLensView` merging `/api/library/performances` + `/api/tapematch/families` into the recording lens's existing `RecordingRow[]` (shared by reference, not re-derived), `familiesOf()`/`rollupOf()` TS port of the design handoff's family-clustering/coverage helpers, show → family → member expandable virtualized table with its own facet rail. No detail panel/bulk bar/context menu yet (steps 7/8). |
| 2026-06-18 | TODO-150 phase 5: new `db.get_performances()` + `GET /api/library/performances` — groups `entries` by `(date_str, location)` into shows, cross-referencing `bobdylan_shows`/`setlistfm_shows`/`bootleg_titles` for venue/tour/setlist-key/track-count/title. Dedicated backend aggregate endpoint per the locked TODO-150 decision (not client-side groupBy, not bolted onto `/api/search`); family data stays a separate client-side merge of `/api/tapematch/families`. |
| 2026-06-18 | TODO-150 phase 4: new `ScreenLibrary.tsx` recording lens — flat LB#-keyed table, client-side adapter merging `/api/search` (catalog incl. `source_type`) with `/api/collection/prefetch` (collection/fingerprints/wishlist/duplicates/xref), facet rail (scope/decade/status/rating/source/health), virtualized year-grouped table. No backend changes. Deliberately bare: no context menu/detail panel/bulk bar (steps 7/8) and no nav entry yet — reachable via a temporary `/library-dev` route in `App.tsx` (same pattern as `/quicklookup`). |
| 2026-06-18 | TODO-150 phase 3: `entries.source_type` TEXT column added (MASTER_SCHEMA_VERSION 7→8) for the Library design doc's `src` field (Soundboard/Audience/FM-Pre-FM/Master/Mixed). Curator-edited only — never heuristically parsed/backfilled, unlike `taper_name`/`source_chain`/`lb_category`. Wired into `search_entries()`, `get_entries_by_lb_list()`, `get_collection()` read paths. |
| 2026-06-18 | TODO-150 phase 2: theme engine additions (unified Library design handoff doc 01) — `tokens.ts` ThemeOptions gained `palette` (frame theme: slate/blue/purple/green/graphite, tints surfaces over the mode) and `cardStyle` (`framed`\|`flat`, default `flat`); `applyTheme()` now resolves `mode: 'system'` via `getSystemMode()` before indexing any color table, fixing a silent fallback-to-light bug; `index.css` gained the `--sep-*` framed-card token block (inert until `data-sep="framed"`); `ScreenThemes.tsx` gained "Frame theme" and "Card style" panel cards and a fix so theme-JSON import round-trips the new fields. i18n for the two new keys deferred — `en.json` only for now. |
| 2026-06-18 | TODO-150 phase 1: TapeMatch backend integration — `recording_families`/`tapematch_family_meta` MASTER tables (schema v7); `backend/tapematch_sync.py` ingests `tools/tapematch/observations.db` with deterministic, re-sync-safe `fam_id`s; `POST /api/tapematch/sync` + `GET /api/tapematch/families`; `import_master_db()` gained a missing-table skip guard (`skipped_tables` in its return) so older pre-feature snapshots import cleanly. |
| 2026-06-15 | v1.5.1 release: BUG-146/165/168/176/185/186 fixes (flat-file update download/apply flow, live footer status bar, date-prefix and tapematch reliability fixes) plus 115 new scraper/integration unit tests; `gui_next/package.json` version bumped 1.5.0 -> 1.5.1. |
| 2026-06-15 | Added 115 unit tests across 5 new files covering the scraper/integration backends: `tests/test_scraper.py` (entry metadata scraper), `tests/test_bootleg_scraper.py` (LBBCD catalog), `tests/test_bobdylan_scraper.py` (bobdylan.com setlists), `tests/test_setlistfm.py` (setlist.fm API), `tests/test_geocoder.py` (Nominatim geocoding). All network calls mocked via `unittest.mock`. Discovered and documented BUG-187 (pre-existing, Open): a global `_bloom` filter rebuilt by a background thread in `init_db()` leaks between test DBs, causing intermittent `tests/test_db_lookup.py` failures in full-suite runs. |
| 2026-06-15 | BUG-300: `ScreenHome.tsx`/`ScreenSetup.tsx` `handleCheckUpdate` fixed to read the real `/api/flat_file/discover` response shape (`available`/`current_release.zip_filename` instead of nonexistent `new_release`/`zip_filename`), so "Check for update" correctly reports an available release on a fresh install. `ScreenSetup.tsx`'s flat file history table gained per-row "Download" and "Review & Apply" actions wired to the existing `/api/flat_file/download/<id>`, `/diff/<id>`, `/apply/<id>` routes, with a confirm dialog showing added/changed/removed counts before applying. New `setup.flatFile.{download,downloading,downloadDone,reviewApply,applying,applyConfirmTitle,applyConfirmBody,applyDone}` locale keys (de/fr/es/it/nl pending DeepL translation). |
| 2026-06-15 | BUG-185/186: `gui_next/.../AppShell.tsx` footer `StatusBar` now shows live data instead of hardcoded placeholders — `DB/Checksums/Last import/Bootlegs` fetch `GET /api/home/stats`; the "Synced/idle" badge now reflects `GET /api/master/github_check` (master-data sync vs. curator's GitHub release) and a new `GET /api/activity/busy` (aggregates import/scrape/bootleg-scrape/integrity-scan/file-job/update-download worker state, polled every 5s). New backend route `activity_busy()` in `backend/app.py`. New locale keys under `appShell.statusBar.{synced,updateAvailable,idle,activity.*}` in all 6 languages. |
| 2026-06-15 | BUG-146/165/176: `backend/torrent_maker.py` `_parse_date` preserves `xx` month/day placeholders as ISO `YYYY-xx-xx`/`YYYY-MM-xx`; `tools/tapematch/tapematch_session.py` `_lb_num_from_folder` prefers a DB-resolved `name_to_lb` map over its regex scan (fixes self-pair rows from cross-referenced folder names); `tools/tapematch/tapematch/{audio,ingest,cli}.py` add `UnreadableAudioError`/`UnreadableSourceError` so one undecodable source file is skipped with a `[SKIP]` message instead of aborting the whole tapematch run. |
| 2026-06-14 | BUG-184: `gui_next/src/main/index.ts` gains `killProcessTree(pid)` — on Windows `taskkill /F /T /PID` kills the full process tree (not just `LosslessBobBackend.exe`), so in-flight ffmpeg/sox/shntool subprocesses no longer survive a normal app quit. Used in `before-quit` and `killStalePid`; `/T` added to `killPortProcess`'s taskkill. |
| 2026-06-14 | BUG-183: new `gui_next/resources/installer.nsh` (`customInit` NSIS macro, `taskkill /F /IM LosslessBobBackend.exe`) — fixes Windows installer "LosslessBob cannot be closed" prompt caused by an orphaned backend process locking its own exe. |
| 2026-06-14 | v1.5.0 release: tapematch reliability fixes (TODO-139 tasks 2-7), qBittorrent save-path sync, hash-verified pipeline filing, LBDIR site recovery, mount drive stats, pipeline GUI fixes (BUG-166/172-182, TODO-282/143/145), Windows font fix (BUG-175); `gui_next/package.json` version bumped 1.4.0 -> 1.5.0. |
| 2026-06-13 | TODO-143: Restored the GitHub "Check for Updates" path for master snapshots in `gui_next` (previously only the file-picker `Install from file…` fallback was ported from the frozen PyQt GUI's `_GitHubMasterThread`). New `GET /api/master/github_check` and `POST /api/master/github_install` (SSE) routes in `backend/app.py`; new button + handlers in `ScreenSetup.tsx`'s `CuratorToggle`. |
| 2026-06-12 | BUG-172: `find_torrent_by_path()` now also matches torrents renamed by the pipeline's rename step before filing — checks `rename_history` for the pre-rename folder name and matches qBittorrent's `content_path` on that. New `rename_torrent_root()` (`POST /api/v2/torrents/renameFolder`) and `recheck_torrent()` (`POST /api/v2/torrents/recheck`); `relocate_tracked_torrent()`'s external-match branch relocates, renames the root folder to the on-disk name, then rechecks. |
| 2026-06-12 | `backend/qbittorrent.py` gains `find_torrent_by_path()` (unfiltered `GET /api/v2/torrents/info`, matches `content_path`/`save_path`+`name` against a folder path) and `_track_external_torrent()` (records a discovered infohash into `torrents`); `relocate_tracked_torrent()` falls back to these when no DB-tracked row matches, so folders seeded outside the "Add to qBittorrent" workflow still get their save path synced on filing. |
| 2026-06-12 | `backend/qbittorrent.py` gains `set_location()` (`POST /api/v2/torrents/setLocation`) and `relocate_tracked_torrent()`; `backend/filer.py` `start_file_job` calls the new `_sync_qbt_location()` helper after a successful filing move — if the filed folder is tracked in qBittorrent (`torrents.added_to_qbt=1` with a known `infohash`), it points qBittorrent at the new parent directory (qBittorrent hash-rechecks and resumes seeding without re-downloading) and updates `source_folder`. Filing result gains `qbt_synced`/`qbt_error`; `ScreenPipeline.tsx` shows a toast on either outcome (`pipeline.file.qbtSynced`/`qbtSyncFailed`, all 6 locales). |
| 2026-06-12 | BUG-169: `master_github_release` now writes `master_version`/`master_published_at` from the manifest sidecar into the live DB's `meta` table via `database.set_meta()` after a successful GitHub release, so the Setup screen's "Master version" / "Last published" fields update (previously only the exported snapshot's meta was stamped). |
| 2026-06-12 | `backend/filer.py`: `start_file_job` now hash-verifies copied folders. New `hash_tree()` computes a SHA-256 over every file's relative path + content. Whenever data is actually copied (`file_mode="copy"`, or a cross-device move falling back to copy+delete), the destination is hashed and compared against the source before the original is removed (move) or the job is marked done (copy); a mismatch deletes the bad copy and returns `error_code: "hash_mismatch"`, leaving the source untouched. Same-device moves still use atomic `os.rename` (no file content rewritten, so not hash-verified). New job stages `verifying`/`removing` surfaced in `FileProgressBar` (`pipeline.file.progress.*`, all 6 locales). |
| 2026-06-12 | TODO-284: collection integrity monitor — new `backend/integrity_monitor.py` reuses `checksum_utils.verify_folder_lbdir()` per collection folder, classifying `ffp_status`/`md5_status`/`overall` into `content_issue`/`tag_issue`/`missing_files`/`no_lbdir`/`pass` (ignoring `overall == 'extra'`); new `collection_integrity_status`/`collection_integrity_scans` tables, `integrity_events.mount_id` column + new event types, 6 new `/api/collection/integrity/*` routes, optional hourly-checked scheduler (`integrity_scan_interval_hours`); `ScreenMounts.tsx` gains MountCard integrity badges/scan buttons and a "4 · Integrity Monitor" section (scan controls, progress, findings table, change log with acknowledge). |
| 2026-06-12 | GUI reorg: `CollectionRoutingCard` (mounts, year routing, filing mode, preview tester) split out of `ScreenSetup` into a new `ScreenMounts` screen, with its own nav item directly below Setup in the Settings group, `/mounts` route, and "mounts" hard-drive icon. |
| 2026-06-12 | TODO-282: `get_mounts_with_stats()` adds `total` (capacity) and `used_pct` to each mount via `shutil.disk_usage()`; pipeline Collect step's `CollectDetail.tsx` MountPicker cards show "free of total" plus a colour-coded usage bar (warn ≥75%, bad ≥90%), updating reactively as the pipeline re-resolves the Collect step. |
| 2026-06-12 | TODO-282 follow-up: disk-usage calc extracted into `backend/filer.py` `get_disk_usage_stats(root_path, online)`, reused by `get_mounts_with_stats()` and `/api/collection/mounts` (now returns `free`/`total`/`used_pct` per mount); `ScreenMounts.tsx` MountCard shows the same "free of total" usage bar as the Collect step. |
| 2026-06-12 | TODO-285: backend uptime clock — new `GET /api/system/uptime` (`{uptime_seconds}`) sharing a single `_process_start_time` with `/api/admin/status`; About dialog's About tab shows a live HH:MM:SS uptime field next to version/build, to help confirm whether a backend restart actually happened. |
| 2026-06-11 | BUG-161: pipeline `/api/pipeline/run` LBDIR step (step 4) now calls `database.set_lbdir_verified()` on a `pass`, so the Collect stage's "Confirmed" date (`my_collection.lbdir_verified_at`) updates for owned folders re-checked in place. |
| 2026-06-11 | BUG-159: `verify_folder_lbdir()` whitelists `extras/` (from `/api/lbdir/move_extras`) and `rename_log.txt` when computing unclaimed "extra" files — once those are the only leftovers, status resolves to `pass` so pipeline step 4 turns green after a reconcile. |
| 2026-06-11 | BUG-158: `verify_folder_lbdir()` now detects files on disk not referenced by any lbdir entry, reporting them as `overall: "extra"` rows and a real `extra` count; new lbdir status `extra_files` (everything checksums-clean but stray files present) so such folders no longer show green and the reconcile/move-to-extras flow is reachable. |
| 2026-06-10 | Pipeline v2 cleanup phase 5: `backend/filer.py` gains `get_mounts_with_stats()` (mount span/free/online) and a `mount_id_override` param on `resolve_destination_for_lb`/`file_folder`; `/api/pipeline/file` and `/api/pipeline/file/preview` accept optional `mount_id`; pipeline file step result gains `mounts`/`recommended_mount`/`routed_year`/`collection_count`; new `components/pipeline/CollectDetail.tsx` (MountPicker + TagTable) rendered by `CollectReadyDetail` in the pipeline Collect panel, with live `/api/pipeline/file/preview` re-resolve on mount override. |
| 2026-06-10 | Pipeline v2 cleanup phase 4: `components/pipeline/LbdirDetail.tsx` (CheckDot, LbdirFileTable with resizable MD5/Disk/Overall/Length/Fmt/Ratio columns, ReconcilePanel incl. site/files recovery) harvested from ScreenLBDIR, shared by ScreenLBDIR and the pipeline LBDIR panel; pipeline `LbdirStageContent` now shows the full file table and reconcile UI (previously a truncated 12-row list with no site recovery section). |
| 2026-06-10 | Pipeline v2 cleanup phase 3: `components/pipeline/LookupDetail.tsx` (LookupSummaryTable, LookupChecksumTable, LookupNotFoundHint) harvested from ScreenLookup, shared by ScreenLookup and the pipeline Lookup panel; pipeline `LookupStageContent` now shows category pill + matched/given stat, "Which show is this?" picker with per-LB "Pin {lb} & continue" → `PUT /api/folder_link`; backend lookup step returns `summary`/`detail` and honors `folder_lb_link` pins. |
| 2026-06-09 | Pipeline v2: `collection_mounts` + `collection_routes` DB tables; `backend/filer.py` (normalise_path, resolve_destination_for_lb, file_folder); 10 new API routes (mounts CRUD, routes bulk/delete/preview, pipeline/file, pipeline/file/preview); `CollectionRoutingCard` in ScreenSetup (mounts list, year routing, filing mode, preview tester); 5 stage detail panels in ScreenPipeline (VerifyStage, LookupStage, RenameStage, LBDIRStage, CollectStage); ScreenQuickLookup (paste/clipboard/drop zone, results table); pipeline/filer/PipelineParts/ConfirmDialog components added. |
| 2026-05-30 | Archive.org upload integration: `backend/archive_org.py` (IA S3 PUT, progress state, stop support); `archive_org_uploads` table; `SERVICE_IA` keyring slot; 8 `/api/archive_org/` routes; `ArchiveOrgSection` component in `ScreenSharing` with credentials form, upload form, progress bar, history table. (TODO-093) |
| 2026-05-30 | Collection Trading + File Sharing features (branch feat/trading-and-sharing): `friend_collections` + `friend_collection_entries` tables; 5 `/api/trading/` routes; `backend/sharing.py` module (ephemeral share state, ZIP streaming, Cloudflare Tunnel); 7 `/api/share/` routes; `ScreenTrading` + `ScreenSharing` in gui_next; Trading + Sharing nav items under Library group. |
| 2026-06-01 | `lb_category` TEXT column added to `entries` (MASTER_SCHEMA_VERSION→6). `classify_entry_categories()` in `db.py` classifies all entries: concerts via `bobdylan_shows` date-join (84.7%), other categories via `dylan_performances` map + keyword heuristics, fallback to `'unknown'`. One-time backfill in `init_db()`; re-run via `POST /api/entries/reclassify` (curator). |
| 2026-05-30 | `taper_name` + `source_chain` TEXT columns added to `entries` via ALTER TABLE migration. `extract_taper_and_source()` in `db.py` parses free-text descriptions with 14 pattern rules; ~80.5% coverage on 16k entries. Backfill run on first `init_db()` after migration. `scraper.py` computes both columns on every scrape. `ScreenSearch.tsx` shows Taper/Source as toggleable columns and in the detail panel meta grid. |
| 2026-05-29 | Windows installer + portable switched to Electron/React (gui_next): `losslessbob_backend.spec` made cross-platform (Windows watchdog, shntool.exe, no fingerprinting); `backend/paths.py` frozen-Windows data dir → `%LOCALAPPDATA%\LosslessBob`; electron-builder NSIS + portable targets; `release.yml` build-windows rebuilt. |
| 2026-05-29 | Linux AppImage switched to Electron/React (gui_next): new `losslessbob_backend.spec` (onefile PyInstaller, no PyQt6); `gui_next/package.json` gains electron-builder + dist:linux script; `gui_next/src/main/index.ts` ensureBackend() uses bundled binary when packaged; `release.yml` build-linux job rebuilt around electron-builder. |
| 2026-05-29 | TODO-106: ScreenFingerprint (gui_next Assets group) — date → collection_by_date → build LB fingerprints → identify mystery folder → ranked results. New backend routes: GET /api/fingerprint/collection_by_date, POST /api/fingerprint/identify_folder + status + stop. Icon + nav item + route registered. All strings i18n-wrapped. |
| 2026-05-29 | Development direction locked: `gui_next` (Electron/React) is the sole active development target. `gui/` (PyQt6) is frozen — no new features or bug fixes. PROJECT.md, tech stack, architecture note, and file structure all updated to reflect this. |
| 2026-05-28 | gui_next Sprint 6: ScreenThemes fully wired — typeface picker, font size buttons, custom token color editor, export/import JSON. New IPC: `dialog:saveFile`, `dialog:pickAndReadFile`. `tokens.ts` extended with `Font`, `FontSize`, `customTokens` fields; `--lbb-font`/`--lbb-font-size` CSS vars drive global typography. |
| 2026-05-24 | DB-09: DatabaseWriteQueue in `backend/db_queue.py`; all write paths across db.py, scraper.py, site_crawler.py, app.py, importer.py, flat_file.py, geocoder.py routed through single writer thread; write_connection() removed; busy-timeout races eliminated. |
| 2026-05-22 | Cross-tab folder sync: `add_folders_from_lookup()` added to `gui/lbdir_tab.py`; `main_window.py _on_tab_changed` wires lbdir pre-population on tab switch (mirrors existing Verify guard). (TODO-081) |
| 2026-05-22 | Multi-LB alias folder naming: `get_aliases_for_canonical()` in `backend/db.py`; Rename tab `populate_from_lookup` and `_on_save_alias` fetch all aliases via `GET /api/lb_alias?canonical_lb=<lb>` after alias collapse and include them in proposed suffix (`LB-canonical-LB-alias1...`). (TODO-080) |
| 2026-05-19 | Mobile-friendly admin panel: `backend/admin.html` + 3 routes (`GET /admin`, `GET /api/admin/status`, `POST /api/admin/restart`). Dark theme, no external deps, auto-polls every 5 s, DB stats/backup/reset, flat-file update, scraper start/stop, LB master reconcile, server restart. (TODO-042) |
| 2026-05-18 | Disambiguation: `lb_alias` (MASTER) and `folder_lb_link` (USER) tables; 7 new endpoints under `/api/lb_alias` + `/api/folder_link`; Rename tab resolution order + 🔗 indicator + Link/Unlink/Alias context menu; DB Editor LB Aliases panel (curator-gated). (CC_LB_INTEGRITY item 8, TODO-019) |
| 2026-05-18 | Flat-file update check rework: new `backend/flat_file.py` pipeline (discover/download/diff/apply); `flat_file_releases` + `flat_file_changelog` tables in MASTER_TABLES; 7 new `/api/flat_file/*` endpoints; removed broken `check_for_update()` from scraper.py; Setup tab "Check for Flat File Update" button + `_UpdateAvailableDialog` + Flat File History panel. (CC_LB_INTEGRITY item 9, TODO-026) |
| 2026-05-18 | Click-to-sort on all major tables: `gui/widgets/sort_keys.py` (SortableTableItem + sort_key_for); lbdir/verify QTableWidget client-side sort; search/collection/dbedit server-side sort via sectionClicked; backend /api/search, /api/collection, /api/collection/missing accept sort_col/sort_dir. (CC_LB_INTEGRITY item 10, TODO-025) |
| 2026-05-18 | Override export/import JSON: `export_overrides()` + `import_overrides()` in db.py; `GET /api/lb_master/overrides/export` + `POST /api/lb_master/overrides/import`; DB Editor Export/Import Overrides buttons in Integrity panel. (TODO-024) |
| 2026-05-19 | Map tab added: `gui/map_tab.py` (QWebEngineView + Open-in-Browser fallback), `gui/resources/map.html` (Leaflet 1.9.4, markercluster, leaflet.heat, filter bar, stats bar). |
| 2026-05-17 | Standardize folder name: `build_standard_name()` in `backend/folder_naming.py`; `GET /api/folder_naming/standard/<lb>`; "Standardize Selected" button + right-click action in Rename tab; `RenameModel.update_state()`; fixed BUG-064 (_on_strip_wrong_lb now transitions state to needs_rename). (CC_LB_INTEGRITY item 13) |
| 2026-05-17 | lb_status filter + tinting across Lookup (filter combobox + row tint), Attachments tree (page-level batch tint), Rename LB Found column, Lbdir LB# column. `get_lb_statuses_batch()` in db.py. (TODO-021) |
| 2026-05-17 | -NFT suffix for Private LB folder names: new `backend/folder_naming.py` module; `should_mark_nft()` + `lb_status` annotation in `lookup_checksums()` in `db.py`; Rename tab applies NFT suffix to proposed names and shows discrepancy colours; Collection tab `_get_standard_lb_name()` calls `/api/lb_master/<lb>/nft`. (TODO-018) |
| 2026-05-17 | Re-scrape Private LBs button in Setup tab (Row 3 of Scraper grid): `POST /api/scrape/private_rescrape` + GUI handler with confirmation dialog, progress tracking, and promotion count in completion message. (TODO-017) |
| 2026-05-17 | Master/user data ownership split: `MASTER_TABLES`/`USER_TABLES`/`MASTER_META_KEYS`/`MASTER_SCHEMA_VERSION` constants in `backend/db.py`. New `export_master_db()` and `import_master_db()` with SHA256 manifest and schema-version guard. Curator mode (`meta.is_curator`) gates publish UI. Endpoints `GET/POST /api/curator`, `POST /api/master/export`, `POST /api/master/import`. Setup tab "Master Data" group adds Curator-mode checkbox + Publish/Install Master Update buttons. 13 tests in `tests/test_master_data.py`. (TODO-020) |
| 2026-05-06 | Fixed scraper URL/directory formatting: LB numbers now zero-padded to 5 digits (`LB-{n:05d}`) in `backend/scraper.py` |
| 2026-05-06 | Added `.claude/settings.json` — restricts file access to project directory + deny rules for sensitive system paths |
| 2026-05-06 | Created this document |
| 2026-05-26 | BUG-112: added downgrade guard to `import_master_db()` (db.py). TODO-091: bundled `tools/shntool.exe` into PyInstaller Windows dist via losslessbob.spec; updated `_find_shntool()` (checksum_utils.py) to resolve bundled and dev-tree paths before WSL/PATH. |
| 2026-05-06 | Removed SDF/Wine/ExportSqlCE40 import path; flat-file only. Renamed `sdf_hash` meta key to `import_hash`. Deleted `tools/` directory. |
| 2026-05-06 | QSS modernization: Fusion base style, rounded corners, flat buttons, tab underline indicator, slim progress bar, `font-weight 700`, drop shadows on result panels. |
| 2026-05-06 | Rename tab: added `wrong_lb` state (purple) for folders with mismatched LB numbers; "Select Wrong LB" and "Strip Wrong LB from Selected" buttons; "Select All" now only checks actionable rows. |
| 2026-05-06 | Scraper: skip logic no longer fires delay for already-complete entries; `_scrape_state` gains `skipped` count and `last_action`; log distinguishes scraped vs skipped. |
| 2026-05-06 | Setup tab: added "Force re-scrape" checkbox applied to all three scrape modes; `_SingleScrapeThread` accepts `force` parameter. |
| 2026-05-06 | Added `backend/checksum_utils.py`: FFP/MD5/shntool compute, lbdir parsing, `verify_folder`, `verify_folder_lbdir`, `generate_checksums`, `_lbgen_path`. |
| 2026-05-06 | Added four new API routes: `POST /api/verify`, `POST /api/verify/generate`, `POST /api/lbdir/check`, `POST /api/lbdir/retrieve`. |
| 2026-05-06 | Lookup tab: checksum generation now calls `POST /api/verify/generate` instead of doing file I/O in the GUI worker; output uses `_lbgen` naming convention. |
| 2026-05-07 | Added `gui/verify_tab.py`: folder-level verification against local checksum files; three workers (verify, generate, retrieve); summary + detail tables with color coding. |
| 2026-05-07 | Added `gui/lbdir_tab.py`: verification against official lbdir*.txt archive records; detail table with truncated hash columns + tooltip; info panel for shntool_len data; double-click opens LB detail page. |
| 2026-05-07 | `checksum_utils.verify_folder_lbdir` now passes all six shntool_len fields per file (`length`, `expanded_size`, `cdr`, `wave_problems`, `fmt`, `ratio`). |
| 2026-05-07 | Tab order updated: Lookup(0) Rename(1) Verify(2) lbdir(3) Search(4) Collection(5) Attachments(6) Setup(7) Themes(8). All `setCurrentIndex` calls replaced with `indexOf()` for future-proofing. |
| 2026-05-07 | lbdir_tab, verify_tab: "Show all files" checkbox now checked by default. |
| 2026-05-07 | scraper.py: Fixed three skip/download bugs (see BUGS.md BUG-001–003). |
| 2026-05-07 | scraper.py, app.py, setup_tab.py: Added `use_local_pages` feature — metadata scraped from `data/pages/LB-XXXXX.html` when available; web scrapes cache HTML to `data/pages/` for reuse; delay suppressed for local reads; `last_source` field in scrape state. |
| 2026-05-07 | data/pages/: New directory for cached detail page HTML files. |
| 2026-05-07 | Search tab: client-side pagination with Prev/Next buttons; Setup tab: "Results per page" spinner (10–500); db.py search_entries limit removed; search_page_size meta key added. |
| 2026-05-07 | Scraper log now persisted to data/scraper.log; log management UI (size, Open, Purge) added; [web]/[local] label bug fixed via last_lb state field; error entries now logged explicitly. |
| 2026-05-07 | Search tab: added Missing only / Owned only / Not owned client-side filter checkboxes (AND-combinable); fixed double-click URL to zero-pad LB number to 5 digits. Setup tab: renamed "Mark sequential gaps as MISSING" → "Skip LB numbers with no checksum data"; Scrape All/Scrape/Scrape Range buttons moved to same grid column so they render at equal width. My Collection tab: auto-loads on startup; client-side pagination (shares Results per page from Setup tab); year dropdown filter. |
| 2026-05-12 | DB-01/02: WAL mode + performance PRAGMAs; persistent per-thread connection pool in db.py. |
| 2026-05-12 | DB-03: idx_chk_covering and idx_lb_xref0 partial index added to checksums. |
| 2026-05-12 | DB-04: lookup_checksums uses temp table JOIN instead of IN clause. |
| 2026-05-12 | DB-05: entries_fts FTS5 virtual table + triggers; search_entries uses FTS MATCH with LIKE fallback. |
| 2026-05-12 | DB-06: PRAGMA optimize called after import (importer.py) and after scrape_range (scraper.py). |
| 2026-05-12 | DB-07: ScalableBloomFilter pre-filters definite-miss checksums; pybloom-live==4.0.0 added. |
| 2026-05-12 | DB-08: entry_changes table + record_entry_changes(); GET /api/entry/lb/changes endpoint; db_reset drops FTS and entry_changes. |
| 2026-05-12 | Import progress: async import with stage/row-count state; GET /api/db/import/status; import progress bar in Setup tab. |
| 2026-05-12 | Added backend/sox_utils.py: SoX/ffmpeg detection, generate_spectrogram(), spectrogram batch worker. Five /api/spectrogram/* routes. |
| 2026-05-12 | Added gui/spectrogram_tab.py: two-pane spectrogram viewer tab. Registered as tab 7 (Spectrograms). |
| 2026-05-12 | gui/setup_tab.py: SoX availability indicator with Re-check button added to Database group. |
| 2026-05-13 | FEAT-13: integrity_events schema added; purge_* / delete_collection_entries in db.py; POST /api/collection/purge and /delete_bulk; Select All/None + bulk _on_remove in collection_tab; Data Management group in setup_tab. |
| 2026-05-13 | FEAT-14: _DBEDIT constants and 6 /api/dbedit/* routes in app.py; gui/dbedit_tab.py (DbEditTab) created; registered as DB Editor tab (index 8) in main_window.py. Tab count: 11. |
| 2026-05-13 | Added backend/startup_log.py; instrumented main.py, backend/app.py, gui/main_window.py with startup timing probes → data/startup.log. |
| 2026-05-13 | Lookup: duplicate resolution prefers MATCHED over INCOMPLETE; folder/summary click filtering; verify NO CHECKSUMS yellow status; lookup→verify folder carry. |
| 2026-05-14 | Rename: Multiple IDs cyan color + right-click resolve; xref-aware naming (LB-N-xrefXXXX); _fmt_lb helper; populate_from_lookup filters to MATCHED status only. |
| 2026-05-14 | Added GET /api/checksums/xref_lb_numbers; db.get_xref_lb_numbers(); "Xref only" filter on Search and Collection tabs. |
| 2026-05-14 | Phase 1: Added torrents + rename_history tables; backend/credentials.py, rename.py, torrent_maker.py, qbittorrent.py, forum_poster.py; 7 new API routes; qBt/WTRF/Torrent sections in Setup tab; Create Torrent/Add to qBt/Post to Forum in My Collection; write_rename_log() wired to Rename tab; torf==4.3.1 + keyring==25.7.0 added. |
| 2026-05-14 | Added POST /api/wtrf/test and "Test Connection" button to WTRF Forum group in Setup tab. |
| 2026-05-14 | Forum preview: GET /api/entry/lb/preview_forum; preview_lb_topic() in forum_poster.py; preview dialog with editable subject+body before posting. |
| 2026-05-14 | TODO-012/013: Torrent history sub-panel in My Collection — lists all torrents records per selected entry with green/red/orange status indicator, per-row context menu, Add to qBittorrent / Regenerate / Relocate Source buttons; path relocation flow with file cross-check, rename_log.txt logging, and optional rename to standard format. |
| 2026-05-15 | lbdir Reconcile Files: find_reconcilable_files() in checksum_utils.py; POST /api/lbdir/reconcile + /apply_reconcile; ReconcilePreviewDialog + "Reconcile Files" button in lbdir_tab.py; _find_lbdir_in_folder() DRY refactor in app.py. |
| 2026-05-16 | Added 7 new preset themes to theme_tab.py: Nord, Gruvbox, Monokai, Tokyo Night, Solarized, Everforest, Catppuccin (14 total). |
| 2026-05-16 | Added "Forum History" and "Torrent History" inner tabs to My Collection — global all-entry views backed by GET /api/forum_posts and GET /api/torrents; db.get_all_forum_posts() and db.get_all_torrents() added. |
| 2026-05-16 | Search tab: added "Xref" column (col 5) showing xref numbers per entry; GET /api/checksums/xref_map added. Collection "Xref only" filter now matches folder_name containing "xref" instead of checking the master DB xref list. |
| 2026-05-17 | CC_LB_INTEGRITY item 11: GuiStateStore in gui/widgets/state_store.py; all tabs migrated from QSettings/hardcoded widths to attach_table / data/gui_state.json; window geometry migrated too. |
| 2026-05-18 | Override export/import JSON: export_overrides() + import_overrides() in db.py; GET /api/lb_master/overrides/export + POST /api/lb_master/overrides/import in app.py; "Export Overrides" + "Import Overrides" buttons in DB Integrity panel (dbedit_tab.py). |
| 2026-05-18 | CC_LB_INTEGRITY item 10: Click-to-sort on all major tables. gui/widgets/sort_keys.py added. lbdir+verify QTableWidget tables use SortableTableItem. Search/Collection/Missing QTableView tables sort in-memory via sectionClicked. DB Editor sectionClicked wired to server-side sort. Backend /api/search, /api/collection, /api/collection/missing accept sort_col/sort_dir. |
| 2026-05-18 | Download Missing Pages: `download_pages_range()` in scraper.py; `POST /api/scrape/download_pages`; Row 4 "Download Missing Pages" button in Setup tab scraper grid. (TODO-002) |
| 2026-05-18 | Bootleg-CD Catalog (LBBCD): `backend/bootleg_scraper.py`; `bootleg_titles` + `bootleg_scrapes` tables (MASTER); MASTER_SCHEMA_VERSION→2; 7 `/api/bootlegs/*` routes; `gui/bootlegs_tab.py` (Bootlegs tab, index 5); 🎵 badge in Search tab; Scrape Bootleg Catalog button + history panel in Setup tab; Bootlegs count in status bar. (TODO-030) |
| 2026-05-19 | Map feature: location_geocoded table (MASTER) + get_map_data(); backend/geocoder.py (Nominatim); tools/geocode_locations.py CLI; GET /map + /api/map/data + /api/geocode/* routes; gui/map_tab.py + gui/resources/map.html (Leaflet); curator geocoding UI in setup_tab + dbedit_tab; Map tab wired into main_window.py. |
| 2026-05-19 | Map feature complete (CC_MAP_FEATURE.md): bundled Leaflet assets in gui/resources/leaflet/ (served via GET /leaflet/<filename>); QWebChannel bridge (_MapBridge) in map_tab.py for "Open in Search" popup button + "List in Search" viewport filter; _LbListWorker + SearchTab.load_lb_list() in search_tab.py; get_entries_by_lb_list() in db.py; GET /api/entries/by_lb_list in app.py. |
| 2026-05-19 | i18n infrastructure (TODO-067): gui/i18n.py (load_language, supported_languages); gui/locales/ directory for .ts/.qm files; ui_language meta key; Preferences group in Setup tab; startup language load in main.py; "ui_language" added to GET /api/db/settings. |
| 2026-05-20 | Audio filename reconcile: db_filename added to lookup_checksums() detail dicts; POST /api/checksums/reconcile_audio + apply_reconcile_audio routes; gui/widgets/reconcile_dialog.py (AudioReconcileDialog); "Reconcile Audio Files" button on Lookup tab (auto-enabled on filename mismatch) and Rename tab (_ReconcileAudioWorker scans checksum files in checked folders). |
| 2026-05-20 | Map tab rework (TODO-074): map_tab.py rewritten as browser-only (no QWebEngineView); Open Map in Browser button + Map Filters group (year, lb_status, owned, text); Geocoding group + Location Overrides group moved from setup_tab/dbedit_tab; curator_mode_changed signal added to SetupTab; Tech Stack updated (WebEngine for attachments only). |
| 2026-05-24 | DB-09 fix: rewrote DatabaseWriteQueue._worker with isolation_level=None and explicit BEGIN/COMMIT/ROLLBACK; added startup ready-event to eliminate WAL-pragma race; purged implicit transaction leak from init_db(); added conftest.py test isolation fixture; updated stale TestWriteConnectionRollback tests. |
| 2026-05-26 | TODO-278/090: `dylan_performances` promoted from USER→MASTER (schema v3); new `lb_problems` MASTER table (id, lb_number, notes, added); 4 DB functions; `GET /api/performances` (date/lb/category filter); `GET/POST /api/lb_problems` + `PUT/DELETE /api/lb_problems/<id>` (curator-only write). |
| 2026-05-27 | gui_next Sprint 1 (ScreenSetup 100%): all stubs wired; new backend routes: `POST /api/credentials/wtrf`, `POST /api/credentials/qbt`, `POST /api/rename_history/purge`, `POST /api/flat_file/purge`, `POST /api/scraper/purge`, `POST /api/fingerprint/purge`; `data_dir` added to `GET /api/db/settings`; `flac_available` added to `GET /api/spectrogram/check`; `pickFile` IPC added to main/preload. |
| 2026-05-28 | gui_next Sprint 2 (ScreenCollection ~90%): all 17 stubs wired; `lbNumberInt` + `isXref` fields added to `CollectionRow`; year filter via `/api/search/years`; xref filter via `/api/checksums/xref_lb_numbers`; `AddFolderModal` (per-row LB# input); `ForumModal` with editable BBCode before `preview_forum` → `post_forum`; version-bump refetch pattern established. |
| 2026-05-28 | gui_next Sprint 3 (ScreenSearch ~95%): virtual table sort (6 keys), group-by-year toggle, CSV export, column visibility (localStorage), saved views (localStorage + 3 built-ins), `owned` field wired to `GET /api/collection/lb_numbers`, entry detail panel (`GET /api/entry/<lb>`) with files list + "Scrape entry", per-row ⋯ menu (`position:fixed`, `POST /api/entry/<lb>/scrape`), Toast component. (TODO-094 Stage: Sprint 3 done) |
| 2026-06-01 | Batch verification pipeline: tools/batch_verify.py — lbdir-centric CLI for large collections; 4-phase pipeline (identify/retrieve/verify/reconcile-preview); report SQLite DB (data/batch_verify.db, never touches losslessbob.db); resume/dry-run/reprocess/report modes. (BATCH-VERIFY) |
| 2026-06-11 | BUG-160 fix: `rename_history.renamed_at` now written as local time by `add_rename_history()` instead of SQLite's UTC `CURRENT_TIMESTAMP` default; one-time migration converts existing rows to local time. |
| 2026-06-11 | Pipeline Collect tag preview (`CollectDetail.tsx` TagTable) now shows real data: `lb_master.lb_status` + collection-ownership for "Status" and `my_collection.lbdir_verified_at` for "Confirmed", replacing hardcoded "Public · Owned"/"Today"; removed the unused "Fingerprint: Queued · AcoustID" row. `/api/pipeline/status` file step gains `lb_status`/`owned`/`lbdir_verified_at`. |
| 2026-06-12 | v1.4.0 release: merged `feat/pipeline-v2-storage-mounts` into `main` — collection mount management, Quick Lookup screen, pipeline lookup/rename/lbdir/collect stage panels, background copy/move with progress; `gui_next/package.json` version bumped 1.3.0 -> 1.4.0. |
| 2026-06-12 | TODO-137: pipeline step order swapped so LBDIR (now step 3) reconciles before Rename (now step 4) — `verify -> lookup -> lbdir -> rename -> collect`. `_pipeline_process_folder` reordered; `/api/lbdir/check` and `/api/lbdir/reconcile` gained an `lb_number_hint` fallback (LBDIR runs before the folder has `LB-NNNNN` in its name); `DEFAULT_STAGES` and all step-key iteration orders in ScreenPipeline.tsx updated to match, including the auto-complete "stale" check (now resumes on `lbdir.status === 'mute'`). |
| 2026-06-12 | TODO-138: Pipeline "Auto-rename" toggle added to ScreenPipeline.tsx header (default off). When on, rows with verify/lookup/lbdir all "ok" and a single proposed rename auto-apply via the existing `applyRename()` path, marking step 4 green and advancing to Collect with no manual click. |
| 2026-06-13 | BUG-175 fix: Inter/IBM Plex Sans/Source Sans 3/JetBrains Mono now self-hosted via `@fontsource` (no more fonts.googleapis.com fetch — fixes wrong-fallback-font on offline/firewalled Windows installs); `-webkit-font-smoothing: antialiased` scoped to `html.platform-darwin` only (was disabling ClearType on Windows). `window.api.platform` added via preload. |
