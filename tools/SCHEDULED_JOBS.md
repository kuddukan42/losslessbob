# Scheduled jobs: WTRF, TUIT and the weekly scraper update

`tools/wtrf.sh` and `tools/tuit.sh` run unattended as **systemd user timers**. They do not
run from cron. Their logins come from an **encrypted systemd credential**, not the
desktop keyring and not a plain-text file. Installer: `tools/lb_timers_setup.sh`.

## Why not cron + keyring

A cron job has no D-Bus session, so `backend/credentials.py` can't reach the keyring. It
falls back to `data/credentials.env`, and that file held no WTRF login. Every cron run
of `wtrf.sh` exited 1 with `WTRF credentials not configured`. There's no MTA, so cron
dropped the output and nothing reported the failure.

## How it works

| Piece | Location |
|---|---|
| Encrypted credential (TPM2 + host key, scoped to your UID) | `~/.config/credstore.encrypted/lb-creds.cred` |
| Units | `~/.config/systemd/user/lb-wtrf.{service,timer}`, `lb-tuit.{service,timer}`, `lb-weekly.{service,timer}` |
| Schedule | `lb-wtrf` daily 12:46, `lb-tuit` daily 01:30, `lb-weekly` Sundays 04:00 (`WTRF_CAL` / `TUIT_CAL` / `WEEKLY_CAL` in the script) |

After the nightly sync, `tuit.sh` also runs `tuit_sync.py --check-removed --every-days 6.5`: about
once a week it reads TUIT's whole listing (about 4 minutes, plus 3 seconds per unlisted recording),
dates taken-down recordings and rewrites `data/exports/tuit/*.csv`. The date of the last complete
check is in `data/tuit_removed_state.json`; delete that file to run it again the same night.

At run time systemd decrypts the credential into a private tmpfs, exposed to that service
only as `$CREDENTIALS_DIRECTORY/lb-creds` (mode 0400). The unit sets
`LB_CREDENTIALS_FILE=%d/lb-creds`, so the existing env-file loader in
`backend/credentials.py` reads it with no code change. The copy is removed when the job
exits. Lingering is enabled (`loginctl show-user tjenkins -p Linger`), so timers run
while you're logged out. With `Persistent=true`, a run missed while the machine was off
happens at next boot.

The credential file is a plain `KEY=VALUE` env file:

```
LB_WTRF_USER=...          LB_WTRF_PASSWORD=...
LB_TUIT_USER=...          LB_TUIT_PASSWORD=...
LB_QBT_APIKEY_USER=...    LB_QBT_APIKEY=...       # or LB_QBT_USER / LB_QBT_PASSWORD
```

## Setup (one time)

```
tools/lb_timers_setup.sh            # dry run: prints the units it would write
tools/lb_timers_setup.sh --apply    # edit secrets → encrypt → install → enable timers
tools/lb_timers_setup.sh --test     # wtrf --dry-run + tuit --listing-only via the credential
crontab -e                          # delete the old "46 12 * * * …/tools/wtrf.sh" line
```

`--apply` opens `$EDITOR` on a temp file in `$XDG_RUNTIME_DIR` (tmpfs, 0700). It is
pre-filled from `data/credentials.env`, or from the existing credential on a re-run.
Blank keys are added for anything missing. The temp file is shredded after encryption.

Once `--test` passes, `data/credentials.env` can be shredded (`shred -u`). Check the GUI
app first: it may read the TUIT login from that file if the keyring doesn't have it.

## The weekly update (`tools/weekly_scrape.py`)

Backs up the database (keeps the newest two `losslessbob_weekly_*.db`), then runs these
one after another through the app: LB release, private LBs (first week of the month only),
bootleg list, LB site copy (new and changed), bobdylan.com, setlist.fm, Olof, bobserve,
TUIT shows/venues/songs, geocoding, derived data. It starts the backend if it is not running.

- A failed step does not stop the others. Failures go to a desktop notification and
  `data/logs/weekly_scrape.log`; the unit then ends as failed.
- An LB release that removes or changes more than 500 checksums is not applied.
- A scraper without progress for 30 minutes is stopped. The LB steps are left out while a
  site copy is already running.
- `tools/weekly_scrape.py --only STEP` runs one step, `--list` names them. Install or change
  only this timer with `tools/lb_timers_setup.sh --weekly`.
- Not included: the full re-check of all LB pages (site crawler, scope `full`, about two days).

## Day to day

| Task | Command |
|---|---|
| Next/last run times | `systemctl --user list-timers 'lb-*'` |
| Logs | `journalctl --user -u lb-wtrf -u lb-tuit --since today` |
| Run now | `systemctl --user start lb-wtrf.service` (real run, not a dry run) |
| Change a password or schedule | edit `WTRF_CAL`/`TUIT_CAL` if needed, re-run `--apply` |
| Pause | `systemctl --user disable --now lb-wtrf.timer` |
| Remove | disable both timers, delete the four unit files + `lb-creds.cred`, `daemon-reload` |

## Security notes

- **Protected:** the secret at rest. The `.cred` file is useless if copied to a backup or
  another machine, because the key is in the TPM and `/var/lib/systemd/credential.secret`
  (root-only).
- **Not protected:** a process running as `tjenkins` *while a job runs* could read the
  decrypted copy. Isolating the secret from your own processes would need a dedicated
  system user.
- Use a WTRF password unique to WTRF. Prefer the qBittorrent API key over the WebUI password.
- Never `cat` the decrypted credential in a Claude session: tool output is transmitted.
