# Data safety: export, restore, automatic backups

> Built task by task by the implementer subagent (ponytail: smallest complete change, failing test first). Tick each box when done.

**Goal:** a household can take all its data out, gets checked daily backups without setting anything up, hears about it when they stop, and can load one into an empty app.

**Architecture:** one new module, `app/backup.py`, holds copy, check, retention, restore and the CSV export. The daily job, the CLI, Settings and setup call it. State lives in two settings keys. No new tables, no new dependencies.

**Branch:** `claude/data-safety` (worktree `.claude/worktrees/data-safety`). The main checkout is the live app's folder: never edit, build or run Docker there.

## Global constraints

- Money stays integer agorot; shekels are text made at export time (`f"{sign}{n // 100}.{n % 100:02d}"` on the absolute value), never floats.
- Schema changes additive and idempotent. Triggers are never dropped, disabled or changed.
- Strict CSP: no inline JS or CSS. Exports and restore are plain POST forms (the origin check covers them).
- All new page text through `_()` or `|tr`, with Hebrew in `app/i18n.py`.
- No amounts, account names or people's names in alerts, notifications, job output or audit details.
- Never open, copy or write anything under `/srv/finance`.
- Computer version only: with `db.local_mode()` the new routes answer 404, the Settings card and setup option are hidden, and no backup runs or alert opens.
- Tests use the `conn` and `client` fixtures and `scripts/seed_demo.py`.
- Python: `python -m pytest` in the project's virtualenv. The full suite takes about 3 minutes in one process: split the test files into 4 groups and run them at the same time. Baseline: 832 passed.

## Decisions

| Question | Decision |
| --- | --- |
| Schema version | `db.SCHEMA_VERSION = 1`, stored as `PRAGMA user_version` by `init()`, only ever raised. Backups made before this have 0 and are accepted. |
| Newer-version file | Refused if its `user_version` is higher, or it has a table, column, trigger, view or index this version doesn't know (so a forgotten bump is still caught). No column has ever been dropped, so old files pass. |
| "Empty app" | Zero rows in every table except sign-in (`users`, `credentials`, `invites`, `login_sessions`, `auth_challenges`), public data (`market_data`, `fx`, `source_status`, `price_runs`, `fund_list`, `fund_fees`, `fund_tracks`), `settings`, `alerts`, `audit_log`; and no setup draft with answers in it. A future table counts as data by default. |
| Who you are after a restore | Setup needs a sign-in, so the empty app already has a user. Their name must be in the backup; their passkey and sign-in move to that person. If a name isn't in the backup, refuse and say so. |
| Not restored | `login_sessions`, `auth_challenges`, `invites` (an old sign-in or link must not come back) and `backup_*` settings. |
| Locked months | Copy `sessions` last, with `PRAGMA defer_foreign_keys = ON`: the lock triggers look up the session's status, so they pass while it isn't there yet. |
| Clashing rows | `settings` and `alerts`: the backup wins. Public data: the fresh app's row stays. `audit_log`: both histories are kept. |
| Where copies go | `FD_BACKUP_DIR`, else `backup/` next to the database. Names are `alloc-YYYY-MM-DD.db` (UTC); retention touches only names matching exactly that, so existing files in that folder are safe. |
| When | In `jobs.daily`, before any fetching, once per UTC day; a failed one is retried on the next hourly run. |
| Nearly full | Free space under the larger of 1 GB and 3 times the database size, on the data folder's or the backup folder's disk. |
| Alerts page | There isn't a separate one: alerts are listed on the Overview, and that's where these appear. |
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
- `This file is damaged, so nothing was loaded.`
- `This isn't an Alloc backup.`
- `This backup was made by a newer version of Alloc. Update Alloc first, then try again.`

- [x] 0. Plan written.
- [ ] 1. Failing tests: `test_a_copy_has_every_row_and_is_private` (counts equal, mode 0600, no `-wal` beside it); `test_a_failed_copy_keeps_the_old_one` (patch `check` to raise; old bytes unchanged, no temporary file left); `test_check_refuses` for a truncated file, bytes overwritten in the middle, a text file, an empty file, another app's SQLite file, `user_version` 2, and an unknown column; `test_keep` over 400 consecutive days (exact set, newest always in it) and over sparse days.
- [ ] 2. Implement; `cmd_backup` calls `copy` and exits with the message on `BackupError`.
- [ ] 3. Tests pass; commit.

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

- [ ] 1. Failing tests: one copy a day, a second run the same day adds none; retention leaves `finance.db` and `alloc-notes.db` alone; a failed check opens `backup:failed`, keeps older copies, doesn't stop price updates, and clears after the next good run; 2 days old is fine and 3 days opens the alert; low disk (patch `shutil.disk_usage`); a new app has no backup alert; none in local mode; the ntfy text is still the generic "N new alerts" and job output has no account name; Hebrew for each message; an unwritable `FD_BACKUP_DIR` opens the alert.
- [ ] 2. Implement; tests pass, including `test_daily_updates.py`, `test_watch.py` and `test_phone_prices.py`; commit.

### Task 3: Restore into an empty app

**Files:** `app/backup.py`, `app/cli.py` (`restore <path>`), `app/setup.py` (`POST /setup/restore`, registered before `/setup/{step}`), `app/templates/setup.html` (welcome step), `app/main.py` (local-mode 404), `app/i18n.py`, `tests/test_backup.py`, `tests/test_setup.py`.

**Produces:**
- `opened(path)`: context manager. Checks the file, copies it to a private temporary folder, sets `trusted_schema = OFF`, runs `db.init` on the copy and yields its connection. The original is never written.
- `is_empty(conn) -> bool`, by the rule in Decisions.
- `restore(conn, path, user: str) -> dict[str, int]`: one transaction. After copying, compares row counts per table and runs `PRAGMA foreign_key_check` before committing, writes audit action `backup_restored` with row and table counts only, then runs `db.init(conn)` so new row IDs stay above the restored ones.

Messages: `This app already has data. A backup can only be loaded into an empty one.` and `This backup doesn't include the person who is signed in here. Make the invitation with a name from the backup, then try again.` The CLI wording of the second lists no names either.

Setup's welcome step gets a second card, shown only while `is_empty`: heading `Start from a backup`, a file field, the button `Load backup`, and the line `This replaces the settings in this empty app. Nothing else is changed.` An upload over 100 MB is refused with `This file is larger than 100 MB. Use the restore command instead.` Success goes to `/`.

- [ ] 1. Failing tests: full round trip of demo data through the CLI; approved months arrive and are still locked; updating a restored snapshot or audit row still fails; refused with an account present, with only a net-worth item present, and with an answered setup draft, changing nothing; each bad file from Task 1 is refused and leaves the app empty; a failure on the last table rolls back; a backup with one `MIGRATIONS` column missing restores and its bytes are unchanged; the signed-in person keeps their passkey and session under the restored user; an unknown name is refused; old login sessions and invites don't come back; the setup page shows the option on an empty app and not otherwise; a signed-out POST goes to `/login`; 404 in local mode; a new row after a restore gets a higher ID.
- [ ] 2. Implement; tests pass; commit.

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

- [ ] 1. Failing tests: every table is either in the ZIP or on the left-out list; every INTEGER column is in `MONEY` or in a test list of IDs, flags and counts, so a new column can't be missed; `-5` agorot is `-0.05` and `123456` is `1234.56`; Hebrew and a comma survive; a name `=1+1` is prefixed; no token, key or hash appears in the ZIP; the downloaded database passes `check`; each export adds one audit row with no amounts; signed-out POSTs go to `/login` and give no file; a wrong Origin gets 403; 404 in local mode; the Settings page in Hebrew has no English left.
- [ ] 2. Implement; tests pass; commit.

### Task 5: Restore drill

**Files:** create `scripts/restore_drill.py`, `tests/test_restore_drill.py`.

**Produces:** `differences(source, restored) -> list[str]`: names of tables whose rows differ, ignoring only what Decisions says isn't restored and the restored app's own audit rows. `python -m scripts.restore_drill <backup.db>` works in a temporary folder, restores into a new database there, prints table names and row counts (no values), and exits 1 on any difference or refusal.

- [ ] 1. Failing tests: demo data, `copy`, restore into a new app, `differences == []` for every table, and the restored app's main pages answer 200 with the same total; changing one balance in the source makes `differences` name `snapshots`; the script leaves the backup's bytes unchanged.
- [ ] 2. Implement; run the script on a demo backup; commit.

### Task 6: Phone version

**Files:** `web/check.js` only if a case is missing; `web/*` only if something fails.

- [ ] 1. In `web/`: build, then run `check.js`, `check-net.mjs` and `check-prices.mjs` as CI does. The first covers the reminder, the download, starting from the file, and text that isn't a backup.
- [ ] 2. Add only the missing cases to `check.js`: a backup cut in half, one with a changed byte in `db`, and a computer-version `.db` file are refused and leave the start screen usable. Confirm the phone's Settings shows no computer backup card.
- [ ] 3. Fix only what fails; commit.

### Task 7: Docs

**Files:** `README.md`, `CHANGELOG.md`, `.env.example`, `deploy/SETUP.md`, `PRIVACY.md`, `SECURITY.md` only if it contradicts the change.

- [ ] 1. README "Backups and restore": what runs by itself, where, how many are kept; copying one off the computer (a copy on the same disk doesn't survive that disk); restoring by setup and by command; needing an `invite` when the address changed; RiseUp needing to be connected again when the secret key is new; the drill command. Replace the old "Back up" line.
- [ ] 2. `.env.example`: `FD_BACKUP_DIR`, a path inside the container that both services must have mounted. `deploy/SETUP.md`: restic stays the off-site copy.
- [ ] 3. `PRIVACY.md`: exports and automatic copies are not encrypted by the app. CHANGELOG entry with the new test count. Commit.

### Task 8: Review, QA, PR

- [ ] 1. Full suite and the three phone checks.
- [ ] 2. requesting-code-review with a fresh reviewer (sonnet); the implementer fixes what it finds.
- [ ] 3. pre-deploy-qa on this change, including the real compose loop in a throwaway project with its own volume: a copy appears, an upgraded older database gets one, and restore works from the setup page in English and Hebrew at phone and desktop widths.
- [ ] 4. PR with green checks, demo-data preview on the LAN, then merge only on the owner's OK. Updating the live app is separate and needs its own OK.
