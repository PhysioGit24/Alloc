# Data safety: export, restore, automatic backups

> Built task by task by the implementer subagent (ponytail: smallest complete change, failing test first). Tick each box when done.

**Goal:** a household can take all its data out, gets checked daily backups without setting anything up, hears about it when they stop, and can load one into an empty app.

**Architecture:** one new module, `app/backup.py`, holds copy, check, retention, restore and the CSV export. The daily job, the CLI and Settings call it. State lives in two settings keys. No new tables, no new dependencies.

**Branch:** `claude/data-safety` (worktree `.claude/worktrees/data-safety`). The main checkout is the live app's folder: never edit, build or run Docker there.

## Global constraints

- Money stays integer agorot; shekels are text made at export time (`f"{sign}{n // 100}.{n % 100:02d}"` on the absolute value), never floats.
- Schema changes additive and idempotent. Triggers are never dropped, disabled or changed.
- Strict CSP: no inline JS or CSS. Exports are plain POST forms (the origin check covers them).
- All new page text through `_()` or `|tr`, with Hebrew in `app/i18n.py`.
- No amounts, account names or people's names in alerts, notifications, job output or audit details.
- Never open, copy or write anything under `/srv/finance`.
- Computer version only: with `db.local_mode()` the new routes answer 404, the Settings card is hidden, and no backup runs or alert opens.
- Tests use the `conn` and `client` fixtures and `scripts/seed_demo.py`.
- Python: `python -m pytest` in the project's virtualenv. The full suite takes about 3 minutes in one process: split the test files into 4 groups and run them at the same time. Baseline: 832 passed.

## Decisions

| Question | Decision |
| --- | --- |
| Schema version | `db.SCHEMA_VERSION = 1`, stored as `PRAGMA user_version` by `init()`, only ever raised. Backups made before this have 0 and are accepted. |
| Newer-version file | Refused if its `user_version` is higher, or it has a table, column, trigger, view or index this version doesn't know (so a forgotten bump is still caught). No column has ever been dropped, so old files pass. |
| "Empty app" | Zero rows in every table except public data (`market_data`, `fx`, `source_status`, `price_runs`, `fund_list`, `fund_fees`, `fund_tracks`), `settings`, `alerts`, `audit_log` and the sign-in tables that aren't restored (`login_sessions`, `auth_challenges`, `invites`), so signing in or running `invite` first doesn't block it; no people yet, and no `setup_draft` setting. A future table counts as data by default. |
| Who you are after a restore | Restore comes before `invite`. Old passkeys work if the address is the same; otherwise `invite <name from the backup>` adds one. |
| Cut on 2026-12-26 (agreed) | Restoring from the setup screen, and a separate drill script: the drill is `restore` into a throwaway `FD_DB_PATH`. |
| Not restored | `login_sessions`, `auth_challenges`, `invites` (an old sign-in or link must not come back) and `backup_*` settings. |
| Locked months | Copy `sessions` last, with `PRAGMA defer_foreign_keys = ON`: the lock triggers look up the session's status, so they pass while it isn't there yet. |
| Clashing rows | `settings` and `alerts`: the backup wins. Public data: the fresh app's row stays. `audit_log`: both histories are kept. |
| Where copies go | `FD_BACKUP_DIR`, else `backup/` next to the database. Names are `alloc-YYYY-MM-DD.db` (UTC); retention touches only names matching exactly that, so existing files in that folder are safe. |
| When | In `jobs.daily`, before any fetching, once per UTC day; a failed one is retried on the next hourly run. |
| Nearly full | Free space under the larger of 1 GB and 3 times the database size, on the data folder's or the backup folder's disk. |
| Alerts page | There isn't a separate one: alerts are listed on the Overview, and that's where these appear. |
| Who can download | A signed-in member who signed in with a passkey in the last few minutes (the same check as connecting RiseUp); otherwise the card asks to sign in again. |
| `STATUS.md` | Not in this repository. `CHANGELOG.md` holds the changes and the test count, as in earlier plans. |

## Review focus

1. The app or price job writes while a copy or CLI restore runs: the copy is consistent, and restore checks emptiness inside its own `BEGIN IMMEDIATE`.
2. A restore fails half-way (full disk, clash): everything rolls back and the app is still empty.
3. An old backup without newer columns restores, with the columns filled by `init()` on a temporary copy; the backup file itself is unchanged.
4. A cell starting with `=`, `+`, `-` or `@` must not run as a formula in Excel; Hebrew opens correctly.
5. The backup folder is missing, read-only or full: prices still update, older copies stay, and the alert opens.

---

### Task 1: Checked copies and retention

**Files:** create `app/backup.py`, `tests/test_backup.py`; modify `app/db.py` (`SCHEMA_VERSION`, set in `init`), `app/cli.py` (`cmd_backup`).

**Produces:**
- `class BackupError(Exception)`: its message is shown to people.
- `folder() -> Path`
- `check(path) -> dict[str, int]`: row count per table. Runs `PRAGMA integrity_check`, needs `users`, `accounts`, `snapshots`, `sessions`, `settings`, `audit_log`, and applies the newer-version rule. Never changes the file.
- `copy(conn, dest) -> dict[str, int]`: SQLite online backup into a 0600 temporary file beside `dest`, `journal_mode = DELETE`, `check`, fsync, `os.replace`. A failure removes the temporary file and leaves an existing `dest` alone.
- `keep(days: list[date]) -> set[date]`: the newest 7 days, plus the newest day in each of the latest 4 ISO weeks and each of the latest 12 months that have copies.

Messages, exact:
- `This file is damaged.`
- `This isn't an Alloc backup.`
- `This backup was made by a newer version of Alloc. Update Alloc first, then try again.`

- [x] 0. Plan written.
- [x] 1. Failing tests: `test_a_copy_has_every_row_and_is_private` (counts equal, mode 0600, no `-wal` beside it); `test_a_failed_copy_keeps_the_old_one` (patch `check` to raise; old bytes unchanged, no temporary file left); `test_check_refuses` for a truncated file, bytes overwritten in the middle, a text file, an empty file, another app's SQLite file, `user_version` 2, and an unknown column; `test_keep` over 400 consecutive days (exact set, newest always in it) and over sparse days.
- [x] 2. Implement; `cmd_backup` calls `copy` and exits with the message on `BackupError`.
- [x] 3. Tests pass; commit.

### Task 2: Daily backups and alerts

**Files:** `app/backup.py`, `app/jobs.py` (`daily`), `app/alerts.py` (`evaluate`, `_href`), `app/i18n.py` (`HE`/`PATTERNS`), `tests/test_backup.py`.

**Produces:**
- `run_daily(conn) -> bool`: True when the outcome changed between good and failed. Sets `backup_last_ok` (ISO time) and clears `backup_last_error`, or sets `backup_last_error` to `1`. Prunes only after a good copy. Catches everything, prints the error type only.
- `last_good(conn) -> str`: ISO time or empty.
- `disk_low() -> bool`

`daily()` calls `run_daily` first (never on the phone). A True result also triggers `_apply`, with its existing `push` rule, so nothing is pushed at night.

Alerts, all kind `stale`, linking to `/settings#backups`:

| Key | English | Hebrew |
| --- | --- | --- |
| `backup:old` | `The last good backup is from {date}.` | `הגיבוי התקין האחרון הוא מ־{date}.` |
| `backup:old`, none yet | `There is no backup yet.` | `עדיין אין גיבוי.` |
| `backup:failed` | `The latest backup didn't work. It is tried again every hour.` | `הגיבוי האחרון לא הצליח. ננסה שוב בכל שעה.` |
| `backup:disk` | `The disk that holds your data or backups is almost full.` | `הדיסק שבו נמצאים הנתונים או הגיבויים כמעט מלא.` |

`backup:old` opens when the last good one is over 2 days old, or when there is none and the first user was created over 2 days ago.

- [x] 1. Failing tests: one copy a day, a second run the same day adds none; retention leaves `finance.db` and `alloc-notes.db` alone; a failed check opens `backup:failed`, keeps older copies, doesn't stop price updates, and clears after the next good run; 2 days old is fine and 3 days opens the alert; low disk (patch `shutil.disk_usage`); a new app has no backup alert; none in local mode; the ntfy text is still the generic "N new alerts" and job output has no account name; Hebrew for each message; an unwritable `FD_BACKUP_DIR` opens the alert.
- [x] 2. Implement; tests pass, including `test_daily_updates.py`, `test_watch.py` and `test_phone_prices.py`; commit.

### Task 3: Restore into an empty app, and the drill test

**Files:** `app/backup.py`, `app/cli.py` (`restore <path>`), `tests/test_backup.py`.

**Produces:** `restore(conn, path) -> dict[str, int]`
- `check` the file, copy it to a private temporary folder, set `trusted_schema = OFF`, run `db.init` on the copy (adds missing columns) and read from that. The original is never written.
- One `BEGIN IMMEDIATE` transaction: the emptiness check, the copying by the rules in Decisions, row counts compared per table, `PRAGMA foreign_key_check`, and audit action `backup_restored` with row and table counts only. Then `db.init(conn)`, so new row IDs stay above the restored ones.
- The CLI prints table names and row counts, then a line saying to run `invite` if the address changed. A refusal exits 1 with the message.

Message: `This app already has data. A backup can only be loaded into an empty one.`

- [x] 1. Failing tests: **the drill** (demo data, `copy`, restore into a fresh app through the CLI, every row of every table equal except what Decisions says isn't restored and the new audit row, and the main pages answer 200 with the same total); approved months arrive and are still locked; changing a restored snapshot or audit row still fails; refused with one user, one account or one net-worth item present, changing nothing; each bad file from Task 1 is refused and leaves the app empty; a failure on the last table rolls back; a backup with one `MIGRATIONS` column missing restores and its bytes are unchanged; old login sessions and invites don't come back; public data already fetched in the new app doesn't get in the way; a new row after a restore gets a higher ID.
- [x] 2. Implement; tests pass; commit.

### Task 4: Exports and the backup date in Settings

**Files:** `app/backup.py`, `app/main.py` (`POST /settings/export/csv`, `POST /settings/export/db`, `settings_page`), `app/templates/settings.html`, `app/i18n.py`, `tests/test_backup.py`.

**Produces:** `export_zip(conn, dest) -> None`, plus `MONEY: dict[str, set[str]]` (table to agorot columns) and `MONEY_SETTINGS` (exact keys, and the prefixes `income_` and `other_income_`).

- ZIP: `README.txt` and one CSV per table, UTF-8 with BOM, a header row, empty for NULL. Left out: `credentials`, `invites`, `login_sessions`, `auth_challenges`, `riseup_connection`, and the settings `setup_draft` and `broker_import:*`. The README names every table and column, the units, and what was left out and why.
- `MONEY`: `holdings.unit_price`, `trades.amount`/`fee`, `goals.target_amount`, `sessions.savings_amount`, `allocations.amount`, `withdrawals.amount`, `snapshots.balance`, `transfers.amount`, `net_values.value`, `accounts.monthly_deposit`/`unit_price`/`invested`/`invested_fx`/`tracked_basis`. `invested_fx` is in the fund's own currency; the README says so.
- `sessions.answers` and `transfers.applied` are JSON and stay exactly as stored; the README says amounts inside them are in agorot.
- Text cells starting with `=`, `+`, `-`, `@`, tab or return get a leading `'`; the README says so. Numbers never do.
- Database download: `copy()` to a temporary file, sent as `alloc-YYYY-MM-DD.db` and deleted afterwards.
- Each export writes audit action `data_exported` with `{"format": "csv"}` or `{"format": "database"}`, only once the file is ready.
- Settings card, `id="backups"`: heading `Your data and backups`; `Last good backup: {date}` or `No backup yet`; buttons `Download as CSV files` and `Download the full database`; the line `These files are not encrypted. Anyone who has one can read all your data.`; and `Automatic copies are kept on this computer. Save one somewhere else too.`

- [x] 1. Failing tests: every table is either in the ZIP or on the left-out list; every INTEGER column is in `MONEY` or in a test list of IDs, flags and counts, so a new column can't be missed; `-5` agorot is `-0.05` and `123456` is `1234.56`; Hebrew and a comma survive; a name `=1+1` is prefixed; no token, key or hash appears in the ZIP; the downloaded database passes `check`; each export adds one audit row with no amounts; signed-out POSTs go to `/login` and give no file; a wrong Origin gets 403; 404 in local mode; the Settings page in Hebrew has no English left.
- [x] 2. Implement; tests pass; commit.

### Task 5: Phone version

**Files:** `web/check.js` only if a case is missing; `web/*` only if something fails.

- [x] 1. In `web/`: build, then run `check.js`, `check-net.mjs` and `check-prices.mjs` as CI does. The first covers the reminder, the download, starting from the file, and text that isn't a backup.
- [x] 2. Add only the missing cases to `check.js`: a backup cut in half, one with a changed byte in `db`, and a computer-version `.db` file are refused and leave the start screen usable. Confirm the phone's Settings shows no computer backup card.
- [x] 3. Fix only what fails; commit.

### Task 6: Docs

**Files:** `README.md`, `CHANGELOG.md`, `.env.example`, `deploy/SETUP.md`, `PRIVACY.md`, `SECURITY.md` only if it contradicts the change.

- [x] 1. README "Backups and restore": what runs by itself, where, how many are kept; copying one off the computer (a copy on the same disk doesn't survive that disk); restoring by command, before the first `invite`; needing an `invite` when the address changed; RiseUp needing to be connected again when the secret key is new; the drill (`restore` into a throwaway `FD_DB_PATH`). Replace the old "Back up" line.
- [x] 2. `.env.example`: `FD_BACKUP_DIR`, a path inside the container that both services must have mounted. `deploy/SETUP.md`: restic stays the off-site copy.
- [x] 3. `PRIVACY.md`: exports and automatic copies are not encrypted by the app. CHANGELOG entry with the new test count. Commit.

### Task 7: Review, QA, PR

- [x] 1. Full suite and the three phone checks.
- [x] 2. requesting-code-review with a fresh reviewer (sonnet); the implementer fixes what it finds.
- [x] 3. pre-deploy-qa on this change, including the real compose loop in a throwaway project with its own volume: a copy appears, an upgraded older database gets one, `restore` works on an empty volume while the services run, and the Settings card works in English and Hebrew at phone and desktop widths.
- [ ] 4. PR with green checks, demo-data preview on the LAN, then merge only on the owner's OK. Updating the live app is separate and needs its own OK.
