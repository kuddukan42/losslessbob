# Code Review — Bugs, Stability, Performance, Security (2026-11-15)

Reviewed at `90888ae26` on `backlog-batch1`. Written for implementing agents (Opus / Sonnet).
Complements `CODE_REVIEW_2026-10-17.md` (dead code) — nothing here repeats it.

## How to use this report

- Each finding is self-contained: evidence, why it matters, the fix, how to verify.
- **One finding = one commit** unless a finding says it pairs with another.
- **Tier** says who should implement: `opus` = cross-cutting or easy to get subtly wrong;
  `sonnet` = local, mechanical, well-specified.
- **Confidence**: `confirmed` = read the code path end to end (or measured it);
  `likely` = read the code, did not exercise it; `verify first` = plausible, reproduce before fixing.
- Line numbers are from the reviewed commit. Re-grep before editing.
- Repo rules still apply (`.claude/CLAUDE.md`): `/backend-restart` before verifying backend
  changes, `/gui-check` for gui_next changes, `/session-close` bookkeeping, 100-char lines,
  type hints + Google docstrings on new public functions.
- Do not "fix" by widening scope. Where a finding needs a product decision it says
  **Decision for tj** — stop and ask instead of picking.

## Coverage — what was and was not read

Read closely: `run_backend.py`, `backend/app.py`, `backend/db_queue.py`, `backend/db/__init__.py`
(connection, init, backup, master export/import, checksum lookup), `backend/credentials.py`,
`backend/sharing.py`, `backend/scheduler.py`, `backend/filer.py` (filing job),
`backend/routes/{dbedit,sharing,spectrogram,core,admin,export}.py`, parts of
`routes/{collection,entries,tapematch}.py`, `gui_next/src/main/index.ts`, renderer CSP.

Not reviewed (no findings here means *not looked at*, not *clean*): `tools/tapematch/`,
`concert_ranker/`, the dossier modules, scrapers/parsers (`olof_*`, `tuit_*`, `wtrf_*`,
`bobserve_*`), `qbittorrent.py`, `forum_poster.py`, `seed_overlay.py`, and nearly all renderer
screens. The renderer's fetch/caching layer was skimmed only — it already looks deliberately tuned.

## Summary

| ID | Sev | Area | Finding | Tier | Confidence |
|---|---|---|---|---|---|
| S1 | Critical | security | Share tunnel publishes the entire unauthenticated API | opus | confirmed |
| S2 | High | security | Backend binds `0.0.0.0`; `CORS(app)` allows every origin | opus | confirmed |
| S3 | High | security | Zip-slip in site-data restore | sonnet | confirmed |
| S4 | Medium | security | "Web password" protects no existing route | sonnet | confirmed |
| S5 | Medium | security | DB editor SQL denylist is bypassable; table names unvalidated | sonnet | confirmed |
| S6 | Low | security | Share listing page does not escape filenames | sonnet | confirmed |
| S7 | Low | security | `shell.openExternal` accepts any URL scheme | sonnet | confirmed |
| D1 | Critical | data | Master import copies columns by position; order differs on fresh installs | opus | confirmed |
| D2 | High | data | User-data restore overwrites the live SQLite file in place | opus | confirmed |
| D3 | High | data | Write-queue timeout reports failure for a write that still commits | opus | confirmed |
| D4 | Medium | data | Filing job can `rmtree` a destination it did not create | sonnet | likely |
| D5 | Medium | data | Any rename `OSError` is treated as cross-device | sonnet | confirmed |
| T1 | High | stability | Tunnel stdout pipe is never drained; failed start leaks a live tunnel | sonnet | confirmed |
| T2 | Medium | stability | Spectrogram worker sticks in `running` after a bad request | sonnet | confirmed |
| T3 | Medium | stability | Filing job sticks in `running` on an unguarded exception; start race | sonnet | confirmed |
| T4 | Medium | stability | Collection poller floods `integrity_events` when a mount is offline | sonnet | likely |
| T5 | Medium | stability | Direct-connection writers bypass the write queue | opus | confirmed |
| T6 | Low | stability | Stale tunnel PID can signal an unrelated process | sonnet | likely |
| T7 | Low | stability | `/api/admin/restart` does not reload code; docstring says it does | sonnet | confirmed |
| P1 | Medium | perf | Collection poller stats every folder every 60 s | sonnet | confirmed |
| P2 | Low | perf | `lookup_checksums` runs `COUNT(*)` over 708k rows per call | sonnet | measured |
| P3 | Low | perf | `collection/prefetch` stats torrent paths inline | sonnet | confirmed |
| P4 | Low | perf | `missing_from_set` duplicated onto every matched row | sonnet | confirmed |
| P5 | Low | perf | `attachments/cached` recomputes a distinct count each call | sonnet | measured |

Suggested order: **D1 → S1 → S3 → D2 → S2 → D3 → T1**, then the Medium rows, then Low.
D1 and S3 are small and independent — good first commits. S1 and S2 share design; do S1 first.

---

## Security

### S1 — Share tunnel publishes the entire unauthenticated API (Critical)

**Evidence.** `backend/sharing.py:287` starts
`cloudflared tunnel --url http://localhost:5174`. Port 5174 is the whole Flask app, and
`backend/app.py:89` states `/api/*` is intentionally unauthenticated. So every share recipient —
and anyone the link reaches — can call, over the public `trycloudflare.com` URL:

- `POST /api/dbedit/query` — arbitrary SQL against the main DB (`routes/dbedit.py:296`)
- `POST /api/rename/apply` — move any path the backend user can write (`routes/spectrogram.py:186`)
- `POST /api/db/reset`, `POST /api/collection/purge`, `POST /api/admin/restart`
- `POST /api/package/restore`, `/api/db/import` with server-side paths
- `GET /api/share/list` — every other share's token and folder path

The share token only gates the three `/api/share/<token>/…` routes; it does not gate the host.

**Fix.** Give sharing its own listener.
1. New module constant `SHARE_PORT` (e.g. 5175) in `backend/sharing.py`.
2. A second, minimal Flask app that registers **only** `share_listing`, `share_file`,
   `share_zip` (split those three out of `routes/sharing.py` into their own blueprint; the
   create/list/revoke/tunnel-status routes stay on 5174).
3. Serve it from `run_backend.py` on `127.0.0.1:SHARE_PORT` in a daemon thread
   (`make_server(..., threaded=True)`), started lazily on first share or at boot.
4. Point `start_cloudflare_tunnel` at `SHARE_PORT`. Remove its `port` default of 5174.
5. `share_create` builds `share_url` from the tunnel URL or, for LAN use, the share port.
6. `named_tunnel_running()` reports a systemd `cloudflared` service the app does not configure.
   Add a visible warning in the Sharing screen if a named tunnel is active, since its ingress
   target is outside the app's control and may still be 5174. **Decision for tj:** whether the
   named-tunnel path is used at all, and what it points at.

**Verify.** With a share + tunnel up: `curl <tunnel>/api/status` → 404;
`curl <tunnel>/api/share/<token>/` → 200; ZIP and single-file download still work, including
Range requests. Add a test that the share app's URL map contains only the three routes.

### S2 — Backend binds all interfaces and allows every origin (High)

**Evidence.** `run_backend.py:76` `make_server("0.0.0.0", …)`; `backend/app.py:36` `CORS(app)`
with defaults (any origin). Consequences, independent of S1:

- Any device on the LAN can drive the full API (same list as S1).
- Any web page open in the user's browser can `fetch("http://127.0.0.1:5174/…")` and read the
  response. Routes using `get_json(force=True)` (`dbedit_query`, `share_create`) accept
  `text/plain`, so they are reachable by a no-preflight cross-site POST even without CORS.
- No `Host` check, so DNS rebinding works too.

**Fix — phase 1 (non-breaking for the desktop app and CLI tools).**
1. Default bind `127.0.0.1`. Add `--host` to `run_backend.py`; LAN access becomes opt-in.
   `run_backend.py`'s docstring advertises LAN/phone use — **Decision for tj:** keep LAN
   access as an explicit flag/setting, or drop it.
2. Replace `CORS(app)` with an explicit origin allowlist: the dev renderer origin (read it from
   the electron-vite config — do not guess) and what the packaged `file://` renderer sends.
3. `before_request`: reject requests whose `Host` is not `127.0.0.1:5174` / `localhost:5174`
   (plus the configured LAN host when opted in). Requests with no `Origin` (curl, `tools/*`,
   cron) must keep working.
4. `before_request`: for POST/PUT/PATCH/DELETE with a body, require
   `Content-Type: application/json` (415 otherwise). Remove `force=True` from `get_json` calls.

**Phase 2 (closes the remaining gap).** A packaged renderer's `Origin` is `null`, which a
sandboxed iframe on a hostile page can also produce, so an origin allowlist alone is not
airtight. Add a per-launch token: Electron main generates it, passes it to the backend via env,
exposes it through preload; `lib/api.ts` sends it as a header on mutating requests; the backend
requires it for mutating methods. GETs used by `<img>`/`<iframe>` stay token-free. Tools that
POST (`tools/lb_nc.py`, cron jobs) read the token from a `0600` file under `data/`. Audit every
`tools/` caller before enabling enforcement.

**Verify.** `ss -ltnp | grep 5174` shows `127.0.0.1`. From a scratch HTML page on another
origin, `fetch` to `/api/status` is blocked. `curl -H 'Host: evil.test' …` → 403.
`/verify --electron` still passes; `tools/ci_smoke.py` still passes.

### S3 — Zip-slip in site-data restore (High)

**Evidence.** `backend/routes/export.py:228-240`: for each archive name starting `site/`,
`dest = SITE_DIR / rel` then `dest.write_bytes(...)`. A member named `site/../../x` escapes
`SITE_DIR`. Reachable from `/api/package/restore` (local zip) and
`/api/sitedata/github_install` (release asset; the SHA-256 check uses a manifest from the same
release, so it proves integrity, not origin).

**Fix.** In `_restore_sitedata_zip`: resolve `dest` and skip-and-log (or abort) any entry where
`dest.resolve()` is not inside `SITE_DIR.resolve()`; also reject absolute names and names with
a drive letter. Stream with `zf.open` + `shutil.copyfileobj` instead of `zf.read` so a large
member is not held in memory.

**Verify.** Unit test with a crafted zip containing `site/../escape.txt` and `site/ok.txt`:
only `ok.txt` is written; the traversal entry is reported, nothing lands outside `SITE_DIR`.

### S4 — "Web password" protects nothing (Medium)

**Evidence.** `backend/app.py:90-114` enforces basic auth only for paths under `/web/` or
`/frontend/`. No route with either prefix exists in `backend/` any more. `/admin`,
`/taper-review`, `/taper-curation`, `/qc-review` and all of `/api/*` are open whether or not
`web_password` is set. The Setup screen still reports the password as "set"
(`routes/core.py:313`), which is a false assurance. The compare is also plain `==` on a
plaintext value stored in `meta`.

**Fix. Decision for tj:** remove the feature (delete the hook, the setting, and its UI), or make
it real by applying it to every request that does not arrive from loopback. If kept: store a
salted hash (`werkzeug.security`), compare with `hmac.compare_digest`. Removing is the smaller,
honest change once S2 makes the backend loopback-only by default.

**Verify.** With a password set and LAN access enabled, `curl http://<lan-ip>:5174/admin`
→ 401 (if kept), or the setting no longer appears anywhere (if removed).

### S5 — DB editor: denylist bypass and unvalidated table names (Medium)

**Evidence.** `routes/dbedit.py:316-322` blocks statements by `startswith`. A leading comment
or `;` defeats it (`/* */ DROP TABLE …`), and `ALTER`, `REINDEX`, `CREATE TRIGGER`,
`PRAGMA writable_schema` are not listed. Read classification (`:324`) lets
`WITH … DELETE … RETURNING` and write-PRAGMAs run on the reader connection, outside the write
queue. Separately, `<name>` is interpolated as `[{name}]` in seven routes with no check that it
is a real table; `]` in the name breaks out of the quoting. The CSV export puts `name` into a
`Content-Disposition` header unquoted.

This is a curator power tool, so the goal is guard rails, not a sandbox. After S1/S2 it is no
longer remotely reachable.

**Fix.**
1. One helper `_valid_table(conn, name) -> bool` checking `sqlite_master`; 404 on miss. Use it
   in every `<name>` route.
2. For `/api/dbedit/query` reads, open the connection read-only
   (`file:…?mode=ro` URI, or `PRAGMA query_only=ON` on a dedicated connection) so
   classification mistakes cannot write.
3. For writes, enforce policy with `conn.set_authorizer` on the statement (deny
   `SQLITE_DROP_*`, `SQLITE_ATTACH`, `SQLITE_DETACH`, schema-altering actions) instead of
   prefix matching. The authorizer must be removed afterwards — the write connection is shared.
4. `fetchmany` on the write path runs on the writer's cursor from the request thread after
   COMMIT (`:339-344`); move the fetch inside `_run` and return rows, not the cursor.

**Verify.** Tests: `/* x */ DROP TABLE meta` rejected; `WITH d AS (DELETE … RETURNING *)`
rejected on the read path; unknown table name → 404; `UPDATE … RETURNING` returns rows.

### S6 — Share listing does not escape filenames (Low)

**Evidence.** `backend/sharing.py:458` writes `fname` raw into `href` and link text. A filename
containing `#`, `?` or `%` yields a broken download link; `<` or `"` yields markup injection on
a public page.

**Fix.** `urllib.parse.quote(fname)` for the href, `html.escape(fname)` for the text.
`share_zip`'s `Content-Disposition` (`routes/sharing.py:116`) is fine for int LB numbers.

**Verify.** Test `render_listing` with `a#b "c" <d>.flac`: href is percent-encoded and the
route resolves it back to the same file.

### S7 — `shell.openExternal` accepts any scheme (Low)

**Evidence.** `gui_next/src/main/index.ts:252-255` passes every `window.open` URL to
`shell.openExternal`. The renderer shows scraped third-party HTML/text, so a `file:` or
custom-protocol link would be handed to the OS. `sandbox: false` is also set on both windows
(`:243`, `:332`); the dossier print window needs no preload at all.

**Fix.** Allow only `http:`/`https:` (parse with `new URL`, ignore failures). Add a
`will-navigate` handler that prevents navigation away from the app origin. Set `sandbox: true`
on the print window. Try `sandbox: true` on the main window; the preload uses only
`contextBridge`/`ipcRenderer`, so it should work — confirm with `/verify --electron`.

---

## Data integrity

### D1 — Master import copies columns by position (Critical)

**Evidence.** `backend/db/__init__.py:1679`:
`INSERT INTO main.{tbl} SELECT * FROM incoming.{tbl}`. `SELECT *` is positional. The snapshot
comes from the publisher's DB via `VACUUM INTO` (`:1352`), so it carries the publisher's
column order — a DB that grew by `ALTER TABLE ADD COLUMN`. A subscriber created from
`SCHEMA_SQL` has the declared order. Compared directly (fresh `SCHEMA_SQL` vs the live DB):

```
location_geocoded
  fresh: … manual_override, note, lb_number, geocoded_at
  live : … manual_override, note, geocoded_at, lb_number
tapematch_family_meta
  fresh: … run_id, review_flag, review_reason, auto_triage, auto_triage_reasons,
           calibration_hash, imported_at
  live : … run_id, imported_at, review_flag, review_reason, auto_triage,
           auto_triage_reasons, calibration_hash
```

On a fresh-install subscriber, importing a snapshot silently swaps `lb_number`/`geocoded_at`
and rotates six columns of `tapematch_family_meta`. SQLite's type affinity accepts it, so there
is no error. Column counts match today; the day they do not, the import fails outright instead.
The other 22 master tables currently agree. (`checksum_disputes` is created outside
`SCHEMA_SQL` and was not comparable this way — check it by the same method.)

**Fix.** In `import_master_db`, per table: read column names from both
`PRAGMA main.table_info` and `PRAGMA incoming.table_info`, take the intersection in local
order, and run `INSERT INTO main.t (cols) SELECT cols FROM incoming.t`. Log columns present on
only one side. Quote identifiers (`by` is a keyword-adjacent column name in
`tapematch_family_meta`). Update the docstring at `:1562`.

Also fix a latent hazard in the same block: the import runs on the caller's thread-local
connection under `_write_lock`, not the write queue (see T5).

**Verify.** New test: build a snapshot DB whose `location_geocoded` has the live column order,
import into a fresh `SCHEMA_SQL` DB, assert `lb_number` is an int and `geocoded_at` a timestamp
for every row. Add a regression test that fails if any `MASTER_TABLES` import uses `SELECT *`.
Add a cheap CI guard comparing column *sets* between a fresh schema and a migrated fixture.

**Follow-up for tj:** any install that was created fresh and has already imported a master
snapshot may hold swapped values in those two tables. A read-only check:
`SELECT COUNT(*) FROM location_geocoded WHERE typeof(lb_number)='text'`.

### D2 — User-data restore overwrites the live database file (High)

**Evidence.** `routes/export.py:296-310`: `dest.write_bytes(zf.read("losslessbob.db"))` onto
`DATA_DIR / "losslessbob.db"` while the write queue and every request thread hold open WAL
connections to it. The old `-wal`/`-shm` files stay in place and get replayed against the new
main file. That is a textbook way to corrupt a SQLite database. It also loads the whole DB
(1.3 GB here) into memory.

**Fix.** Never write over the open file. Extract to `losslessbob.db.restore` (streamed), run
`PRAGMA quick_check` on it, take `backup_database(reason="pre_restore")`, then either
(a) stop the write queue, close connections, `os.replace` the file, delete stale `-wal`/`-shm`,
and trigger the in-process restart; or (b) mark the staged file and swap it during the next
backend start before any connection opens. (b) is simpler and safer — recommend it, with the
GUI telling the user a restart is required.

**Verify.** Restore a user-data package while a scrape or other writer is active; after
restart `PRAGMA integrity_check` returns `ok` and row counts match the package.

### D3 — Write-queue timeout reports failure for a write that still commits (High)

**Evidence.** `backend/db_queue.py:129-131`: on timeout `execute()` raises `TimeoutError` but
the item stays queued and runs later. Default timeout is 30 s; `importer.py:175` runs a merge
with `timeout=300`, during which every other writer is waiting behind it. A route that calls
`set_meta` (or any of the ~110 `get_write_queue().execute` call sites) during an import returns
500, the user retries, and both writes land. Only one call site passes a timeout.

**Fix.**
1. Give each queued item a `cancelled` flag; on caller timeout set it, and have the writer
   skip cancelled items it has not started. An item already executing cannot be cancelled —
   in that case keep waiting (bounded by a second, longer cap) rather than lying to the caller.
2. Raise a dedicated `WriteQueueTimeout` carrying whether the item was cancelled or in flight.
3. Log queue depth and the running callable's name whenever a wait exceeds ~5 s, so the next
   long-writer is visible.
4. Break the importer's 300 s merge into chunked transactions if its atomicity allows
   (**verify first** — read `importer._do_merge` before changing it).

**Verify.** Test: enqueue a slow callable, then a second with `timeout=0.1`; assert the second
raises and its side effect never appears. Test the in-flight case separately.

### D4 — Filing job can delete a destination it did not create (Medium)

**Evidence.** `backend/filer.py:853-860`: on any exception, `if dest.exists() and
folder.exists(): shutil.rmtree(dest)`. But `_copy_verified` stages in `.partial`, cleans its own
staging dir, and only creates `dest` by an atomic rename; a same-device `os.rename` is also
atomic. So this job never leaves a *partial* `dest`. If `dest` exists while the source also
exists, something else created it (the window between `resolve_destination_for_lb`'s existence
check at `:246/:269` and the move, or the start race in T3), and this code deletes it.

**Fix.** Remove the `rmtree(dest)` branch. Keep the error result. If a defensive cleanup is
wanted, limit it to the staging path.

**Verify.** Test: make `dest` appear after resolution and before the move (monkeypatch);
assert the job fails with `fs_error`/`dest_exists` and the pre-existing folder is untouched.

### D5 — Any rename error is treated as cross-device (Medium)

**Evidence.** `backend/filer.py:815-825`: `except OSError:` after `os.rename` falls through to
copy + verify + delete-source. `EACCES`, `ENOTEMPTY`, `ENAMETOOLONG`, `EROFS` are not
cross-device conditions; for those the fallback either fails later with a less useful message
or, where the copy succeeds, turns a metadata rename into a full copy and source delete.

**Fix.** Only fall back when `exc.errno == errno.EXDEV`; re-raise otherwise so the existing
`fs_error` handler reports the real cause.

**Verify.** Unit test with `os.rename` patched to raise `PermissionError`: no copy is attempted.

---

## Stability

### T1 — Tunnel output pipe never drained; failed start leaks a live tunnel (High)

**Evidence.** `backend/sharing.py:287-320`.
- `stdout=PIPE, stderr=STDOUT`, read only until the URL appears, then never again.
  `cloudflared` keeps logging; when the pipe buffer (64 KiB on Linux) fills, it blocks on
  write and the tunnel stalls. Shares die mid-download some time after creation.
- The 15 s deadline is checked only when a line arrives, so a silent `cloudflared` blocks the
  request thread indefinitely.
- If no URL is parsed, the process is neither killed nor recorded: a public tunnel keeps
  running with no PID in state, so nothing ever stops it.
- The URL match takes the first `https://` token on any line, which can be a docs link rather
  than the tunnel URL.

**Fix.** Read stdout on a daemon thread for the process's lifetime (forward lines to the logger
at DEBUG); signal the URL through a `threading.Event`/queue with a real timeout; on timeout or
parse failure `terminate()` then `kill()` the process. Match
`https://[a-z0-9-]+\.trycloudflare\.com` specifically. Keep the `Popen` handle so
`stop_cloudflare_tunnel` can `wait()` and avoid a zombie.

**Verify.** Fake `cloudflared` script on PATH in a test: one that prints 200 KiB of logs after
the URL (must not block), one that prints nothing (start returns `None` within the timeout and
the child is gone).

### T2 — Spectrogram worker sticks in `running` (Medium)

**Evidence.** `routes/spectrogram.py:87-95`: status is set to `"running"` under the lock, then
an empty `folders` returns 400 without resetting it. A non-numeric `width`/`height` raises at
`:98-100` with the same effect. Every later request gets 409 "Generation already running" until
the backend restarts.

**Fix.** Validate the body and build `opts` before taking the lock and flipping the state; or
reset to `"idle"` on every early exit. Make the worker's own exit path set a terminal state in
a `finally`.

**Verify.** Test: POST with `{}` → 400, then a valid POST → 200.

### T3 — Filing job: unguarded exception and start race (Medium)

**Evidence.** `backend/filer.py`.
- `_run` (`:794`) calls `_scan_tree(folder)` outside any `try`. If it raises (permission
  error, folder removed), `_FILE_JOB["running"]` stays `True` forever and all filing reports
  "already in progress".
- `:729-731` checks `running` under the lock, releases it, and only sets `running = True` at
  `:771`. Two near-simultaneous requests both pass the check and share one progress dict.

**Fix.** Claim under a single lock acquisition (check-and-set), release the claim on every
early return before the thread starts, and wrap the whole of `_run` in `try/except` that calls
`_finish` with an `fs_error` result. `job_progress.py` already has a single-flight
`try_claim`/`release` — use it rather than a second hand-rolled flag.

**Verify.** Test: `_scan_tree` patched to raise → status ends `failed`, a second job can start.
Test: two threads calling `start_file_job` → exactly one `ok`.

### T4 — Collection poller floods integrity events when a mount is offline (Medium)

**Evidence.** `backend/scheduler.py:114-142`. Every 60 s it checks `Path(disk_path).exists()`
for every collection row and logs a `missing` event for each new miss. The de-dup set
`reported_missing` is in memory only. Unmount one drive and every LB on it gets an event, one
synchronous write-queue transaction each; restart the backend with the drive still offline and
they are all logged again. No check that the owning mount is online was found in this function.
**Verify first:** confirm no upstream guard exists (e.g. in `integrity_monitor`), then fix.

**Fix.** Group rows by mount; if a mount root is absent (or not a mountpoint), emit one
mount-level event and skip its rows. De-dup against existing unacknowledged `missing` events in
the DB, not just process memory. Batch inserts in one queue call.

**Verify.** Test with two fake mounts, one removed: exactly one event; restart the worker:
still one.

### T5 — Writers that bypass the write queue (Medium)

**Evidence.** The design (`db_queue.py` docstring) is a single writer. These write on a
request thread's own connection under `_write_lock` or with a bare `commit()`:
`routes/core.py:333` (db reset), `routes/collection.py:972/985/999` (purges),
`db/__init__.py:226` (init/migrations), `:1657` (master import), plus direct `commit()` in
`venue_gazetteer.py`, `olof_parser.py`, `olof_chronicle_parser.py`, `checksum_provenance.py`,
`wtrf_discovery.py`, `routes/trading.py`, `bootleg_scraper.py`, `routes/map.py`,
`routes/tapematch.py`, `olof_fetcher.py`, `bobserve_fetcher.py`, `bobtalk.py`.
`_write_lock` does not exclude the queue's writer thread, so these contend with it at the
SQLite level (30 s busy timeout, then `database is locked`). `db_reset` additionally drops
tables out from under the writer connection's cached statements.

Related: functions such as `set_meta(key, value, db_path)` accept `db_path` but always write to
the singleton queue's database (`db/__init__.py:746`). The mismatch is only logged.

**Fix.** Do not convert everything at once. (1) Move the three purge routes to the queue — they
are one-liners. (2) For multi-statement work that must stay on one connection (reset, master
import with `ATTACH`), add a queue method that runs a callable on the writer connection with
`BEGIN IMMEDIATE` and an extended timeout — the writer connection can `ATTACH` as well as any
other. (3) Triage the remaining direct `commit()` sites one module per commit; some may be
separate DB files, which are fine. (4) Make `db_path` mismatches raise in debug/test builds.

**Verify.** Existing suite green; a test that runs a purge while the queue holds a slow write
completes without `database is locked`.

### T6 — Stale tunnel PID can signal an unrelated process (Low)

**Evidence.** `sharing.py:67-73, 256-264, 329`. The PID is persisted to disk and trusted on the
next start if `os.kill(pid, 0)` succeeds. After a reboot that PID may belong to anything; the
app then reports the tunnel as alive with a dead URL and later sends it `SIGTERM`.

**Fix.** Persist the process start time alongside the PID (from `/proc/<pid>/stat`, or
`psutil` if already a dependency — do not add one for this) and check the command name is
`cloudflared` before trusting or signalling it.

### T7 — `/api/admin/restart` does not reload code (Low)

**Evidence.** `routes/admin.py:130-149` docstring: "Restart the entire application process to
pick up code changes … uses os.execv". With `run_backend.py` the callback path
(`run_backend.py:33-38, 71-86`) only rebuilds the Flask app in the same interpreter: modules
are not re-imported, background threads and module state survive, and `create_app()` re-runs
`init_db()` and restarts the scheduler threads. This is the "stale process" trap the project
rules warn about.

**Fix. Decision for tj:** make it real (`os.execv` after closing the server socket and
shutting the write queue down cleanly), or keep the soft recycle and correct the docstring and
the admin-page label. A real re-exec is what the button's name promises.

---

## Performance

Measured on the live DB (1.38 GB, 708,215 checksum rows). None of these is urgent; the
renderer already caches the large payloads in IndexedDB.

### P1 — Collection poller stats every folder every 60 s (Medium)

`scheduler.py:117-142`. One `stat` per collection row per minute keeps spun-down or network
drives awake and blocks the thread on a hung mount. Fix together with T4: check mount roots
each minute, and sample member folders on a slower rotation (the integrity scan already covers
depth). Make the interval a `meta` setting.

### P2 — `COUNT(*) FROM checksums` on every lookup (Low)

`db/__init__.py:868`. 4 ms per call here, paid on every `lookup_checksums` to detect a stale
pre-filter. Replace with `PRAGMA data_version` plus a generation counter bumped by the import
path, or compare `MAX(rowid)`. Keep BUG-261's guarantee: a stale filter must never produce a
false NOT FOUND — write the test for that first.

### P3 — `collection/prefetch` stats paths inline (Low)

`routes/collection.py:907-916`. Two filesystem checks per torrent row inside the request that
warms the whole Collection screen; a slow or offline mount stalls it. Cache the results with a
short TTL, or compute them in a separate lightweight endpoint the screen can await lazily.

### P4 — `missing_from_set` duplicated per row (Low)

`db/__init__.py:1000-1007`. The full missing-checksum list of an (LB, xref) group is copied
onto every matched detail row of that group, so an incomplete 30-track set carries the list 30
times. Return it once per group in the summary and reference it by key. This changes the
response shape — update the renderer consumers in the same commit and run `/gui-check`.

### P5 — `attachments/cached` distinct count (Low)

`routes/entries.py:248`. `COUNT(DISTINCT lb_number) FROM checksums` is ~6 ms per call; the
value only changes on import. Use `lb_master` row count if it is equivalent
(**verify first**), or cache it keyed on the import hash.

### Checked and not a problem

- Per-request SQLite connections (werkzeug spawns a thread per request, so the thread-local
  connection is new each time): measured 1.2 ms to open, set PRAGMAs and run a query. Not worth
  a pool.
- DB free pages: 12,833 of 336,477 (3.8%). No `VACUUM` needed.
- WAL size 4.5 MB with default autocheckpoint. Healthy.

---

## Smaller notes (fold into nearby commits, no separate tickets)

- `app.py:51-57` and most routes return `str(e)` to the client. Harmless on loopback; after S1
  the share listener must not do this — give it a generic 500.
- `routes/core.py:296-299`: POST `/api/db/settings` writes any key, including master meta keys
  and `web_password`, and stores `None` as the string `"None"`. Allowlist the keys.
- `routes/export.py:673-680`: a failed site-data download leaves a partial zip in
  `data/imports/`. Download to `*.part` and rename on success.
- `scheduler.py:43-84`: any `.txt` created in `data/` triggers an import attempt. Match the
  flat-file naming pattern instead of the extension alone.
- `gui_next/src/main/index.ts:104-123`: `killPortProcess` kills whatever listens on 5174, even
  an unrelated program. Check the process command line before killing.
- `credentials.py:1-5` says credentials are never written to SQLite; `web_password` is. Fixing
  or removing S4 makes the docstring true again.
