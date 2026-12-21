# Broker file import Implementation Plan

> **For agentic workers:** build task by task through the implementer; tick each step here as it is done. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Upload Excellence's transactions file (and optionally its holdings file), preview each fund with its purchases, and on confirm save the funds, every trade, and the fund's units and cost.

**Architecture:** One new module `app/brokers.py` holds a stdlib xlsx reader, per-broker column maps, parsing, FIFO and the save. Routes live in `brokers.add_routes(app, conn, current_user, render)`, called from `main.py` like `setup.add_routes`. A new `trades` table stores each buy and sell.

**Tech Stack:** Python 3.13 stdlib (`zipfile`, `xml.etree.ElementTree`), FastAPI + `python-multipart` (already a dependency), Jinja2, SQLite.

**Spec:** `docs/superpowers/specs/2026-12-21-broker-file-import-design.md`

## Global Constraints

- No new dependencies. Never open a real broker file; tests build synthetic xlsx in code.
- Never store, log or return the account number, name or ID from the file's title lines; never store the file.
- Money is integer agorot. Broker prices (שער) are agorot per unit; amounts (שווי כולל בשקלים, עמלה) are shekels.
- Schema changes additive and idempotent (`CREATE TABLE IF NOT EXISTS` in `db.SCHEMA`).
- `with transaction(conn)` and `audit(conn, user, "broker_imported", {"broker", "funds", "trades"})` on save; nothing else in the audit detail.
- Strict CSP: no inline JS or styles. Every new template text in `_("...")` with a Hebrew entry in `app/i18n.py` (`tests/test_i18n.py` enforces it).
- Upload limit 5 MB per file; a bad or oversized file is a friendly `_err`, never a 500.
- Stay out of `app/lookup.py` and the add-fund form (another branch changes them).

## Review Focus

1. A file with title lines containing the account number: the number must appear nowhere in the DB (settings draft included) or audit log. Task 5 test.
2. The holdings file uploaded in the transactions slot (or a random xlsx): clear error naming which file is wrong. Task 2 test.
3. Importing the same files twice: no duplicate trades and no second identical snapshot. Task 4 test.
4. A fund already entered by hand with typed units and invested: matched by TASE number, not duplicated, values replaced only on confirm. Task 4 test.
5. Gain and tax pages after import use the imported cost (gains.py ignores `invested` once a fund has units, so `tracked_*` must be set too). Task 4 test.

---

### Task 1: xlsx reader

**Files:** Create `app/brokers.py`; Create `tests/test_brokers.py` (with a `make_xlsx(rows: list[list]) -> bytes` helper that writes a minimal xlsx using shared strings for text and plain numbers).

**Interfaces:** Produces `class BrokerFileError(ValueError)`, `read_xlsx(data: bytes) -> list[list[str]]` (first sheet, rows of cell texts, empty cells as `""`, cell positions from the `r` attribute so gaps stay aligned).

- [x] Test `test_read_xlsx_roundtrip`: `read_xlsx(make_xlsx([["שם נייר", "כמות"], ["X", 30]]))` returns `[["שם נייר", "כמות"], ["X", "30"]]`; also inline strings (`t="inlineStr"`) are read.
- [x] Test `test_read_xlsx_rejects_non_xlsx`: `b"not a zip"` and a zip without `xl/workbook.xml` raise `BrokerFileError`.
- [x] Run, see fail; implement; run, see pass. Read the sheet path from `xl/workbook.xml` + `xl/_rels/workbook.xml.rels`, falling back to `xl/worksheets/sheet1.xml`. Refuse any zip member over 20 MB uncompressed (zip bomb).
- [x] Commit "Broker import: read xlsx with the standard library".

### Task 2: Excellence parsing

**Files:** Modify `app/brokers.py`, `tests/test_brokers.py`.

**Interfaces:**
- Produces `@dataclass Trade(symbol: str, name: str, date: str, action: str, units: float, amount: int, fee: int)` (date ISO, action `"buy"|"sell"`, amount and fee in agorot, positive).
- `@dataclass Held(symbol: str, name: str, units: float, price: int, cost_price: int, value: int)` (price and cost_price agorot per unit, value agorot).
- `BROKERS = {"excellence": {"name": "Excellence", "transactions": {...}, "holdings": {...}, "buy": {"ק/רצף"}, "sell": {"מ/רצף"}}}`: column header names per field.
- `parse_transactions(rows, broker: str) -> tuple[list[Trade], dict[str, int], str | None]`: trades, skipped count per action label, earliest date in the file.
- `parse_holdings(rows, broker: str) -> dict[str, Held]` keyed by TASE number.

- [x] Tests with synthetic rows mirroring the spec's columns, 4–7 title lines above the header (one containing `חשבון: 123-456789`):
  - `test_parse_transactions_buys`: row `["איישרס.חMSCIEUR","1159094","ק/רצף","12/10/2026","12/10/2026","30","35,500","1","0","0","0","10,650","10,650","7.46"]` → `Trade("1159094", ..., "2026-10-12", "buy", 30.0, 1_065_000, 746)`.
  - `test_parse_transactions_skips_cash_rows`: הפקדה, ד.טפול, ריבית, העברה and symbol `9993983` (מגן מס) rows are not trades and are counted in skipped; an unknown action is skipped, never guessed.
  - `test_parse_transactions_sell`: `מ/רצף` row → action `"sell"`, units positive.
  - `test_parse_transactions_foreign_rate_skipped`: שער המרה `"3.7"` → skipped as `"foreign currency"`.
  - `test_parse_holdings`: row `["X","1186063","28,420","85","24,157","24,157","0","0","22,073.32",...]` → `Held(units=85, price=28420, cost_price=22073, value=2_415_700)`.
  - `test_wrong_file_errors`: holdings rows given to `parse_transactions` (and vice versa) raise `BrokerFileError` whose message says which file was expected.
- [x] Run, fail; implement (find header row as the first row containing all required header names; read the date from תאריך נכונות); run, pass.
- [x] Commit "Broker import: parse Excellence transactions and holdings".

### Task 3: FIFO and combining the files

**Files:** Modify `app/brokers.py`, `tests/test_brokers.py`.

**Interfaces:**
- Produces `@dataclass Lot(date: str, units: float, cost: int, estimated: bool)` (cost agorot incl. fee).
- `held_lots(trades: list[Trade]) -> list[Lot]`: buys in date order, each sell removes units from the oldest lots first, cost reduced proportionally; a sell beyond holdings leaves nothing (the caller flags it).
- `@dataclass FundPlan(symbol, name, trades: list[Trade], lots: list[Lot], units: float, cost: int, value: int | None, flags: list[str])`.
- `combine(trades, holdings: dict[str, Held] | None, first_date: str | None) -> list[FundPlan]`, sorted by name.

- [x] Tests:
  - `test_held_lots_fifo`: buys 10@1000 (2024-01-01) and 10@2000 (2024-06-01), sell 15 → one lot of 5 units cost 10_000 dated 2024-06-01 (fees included in cost).
  - `test_combine_estimated_before_lot`: holdings 100 units, cost_price 1500; history buys 60 units costing 96_000 → an estimated lot dated the day before `first_date`, 40 units, cost `1500*100 - 96_000 = 54_000`, listed first.
  - `test_combine_estimated_falls_back_to_avg_cost`: if that residual is ≤ 0, the lot costs `cost_price * units` and the fund gets flag `"estimate uses the broker's average cost"`.
  - `test_combine_more_history_than_holdings`: history explains more units than held → flag `"history shows more units than the holdings file"`, lots from history kept.
  - `test_combine_without_holdings`: units = bought − sold, no estimated lot, value `None`.
  - `test_combine_holdings_only_fund`: a fund in holdings with no trades → one estimated lot at `cost_price * units`.
- [x] Run, fail; implement; run, pass.
- [x] Commit "Broker import: purchases still held, oldest sold first".

### Task 4: Saving

**Files:** Modify `app/db.py` (SCHEMA), `app/brokers.py`, `tests/test_brokers.py`.

**Interfaces:**
- Schema: `CREATE TABLE IF NOT EXISTS trades (id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL REFERENCES accounts(id), date TEXT NOT NULL, action TEXT NOT NULL, units REAL NOT NULL, amount INTEGER NOT NULL, fee INTEGER NOT NULL DEFAULT 0, estimated INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL)`. The estimated lot is stored as a buy with `estimated = 1`.
- `match_account(conn, symbol: str, name: str) -> sqlite3.Row | None`: first active account whose symbol (ignoring an exchange suffix) equals the TASE number, else by exact name (same rule as `cli._find_account`).
- `save_import(conn, user: str, broker: str, funds: list[FundPlan], choices: dict[str, dict], on: str) -> dict` where `choices[symbol] = {"bucket": "emergency"|"short_term"|"long_term"|"ira", "owner": str}` for ticked funds only; returns `{"funds": n, "trades": n, "created": n}`.

- [x] Tests (using the `conn` fixture):
  - `test_save_creates_fund_with_trades`: a new fund becomes an account with name, `symbol` = TASE number, `price_source='maya'`, `institution='Excellence'`, chosen bucket (`ira` → `long_term` + `portfolio='ira'`) and owner; its trades are stored; `shares` = units; `invested` = sum of held lot costs; `invested_date` = unit-weighted average date of held lots; `tracked_units`, `tracked_basis`, `tracked_since` equal shares, invested and invested_date; one entered snapshot of `value` dated `on`.
  - `test_save_matches_existing_fund`: an account entered by hand with symbol `1183441` and typed shares/invested is updated, not duplicated.
  - `test_save_twice_is_idempotent`: saving the same plan twice leaves the trade count and snapshot count unchanged (identical trades on one day are kept as two on the first save: match by count per `(account, date, action, units, amount)`).
  - `test_save_unticked_fund_untouched`: a fund absent from `choices` creates nothing.
  - `test_save_audit_has_counts_only`: the audit row's detail is exactly `{"broker", "funds", "trades"}`.
  - `test_gain_uses_imported_cost`: after save, `gains` reports the gain against the imported cost (call the function the returns/gain page uses; check its name in `app/gains.py`).
- [x] Run, fail; implement in one `with transaction(conn)`; run, pass.
- [x] Commit "Broker import: save funds and trades".

### Task 5: Pages

**Files:** Modify `app/brokers.py` (`add_routes`), `app/main.py` (one call next to `setup.add_routes`), `app/templates/accounts.html` (link), `app/templates/setup.html` (link on the funds step), `app/i18n.py`; Create `app/templates/import.html`, `app/templates/import_preview.html`; Test `tests/test_web.py`.

**Interfaces:** Routes:
- `GET /accounts/import`: form (broker select, transactions file required, holdings file optional), `enctype="multipart/form-data"`.
- `POST /accounts/import`: read both files (≤ 5 MB each), parse, combine, store the draft as JSON in setting `broker_import:<user>` = `{"broker", "on", "saved_at", "skipped", "funds": [FundPlan as dict]}`; redirect to preview. Errors → `/accounts/import?_err=...`.
- `GET /accounts/import/preview`: per fund a checkbox (`take_<symbol>`), goal select for new funds (`bucket_<symbol>`, default long term), matched fund name or "New", old → new units and invested for matched funds, the lots table (estimated ones labelled), flags; one owner select for the file; skipped counts. Draft older than a day or missing → redirect to the form.
- `POST /accounts/import/confirm` → `save_import`, delete the draft, redirect to `/accounts` with a done message. `POST /accounts/import/cancel` → delete the draft.

- [x] Tests in `test_web.py`: `test_import_flow` (upload synthetic files → preview lists both funds → confirm → accounts exist, draft setting gone); `test_import_bad_file` (non-xlsx → 303 to form with `_err`, no 500); `test_import_no_account_number_stored` (after upload and after confirm, `123-456789` appears in no row of `settings`, `audit_log`, `accounts`, `trades`); `test_import_too_large` (5 MB + 1 byte → error).
- [x] Run, fail; implement; run the whole suite (`/home/slimpad/finance_dashboard/.venv/bin/python -m pytest -q`), all pass including `test_i18n.py`.
- [x] Commit "Broker import: upload, preview and confirm pages".

### Task 6: Docs

**Files:** `CHANGELOG.md`, `README.md` (feature list line), `STATUS.md` if present (test count).

- [x] Add an entry: "Import funds and every purchase from an Excellence export file". Note that Psagot is next and sells are read as `מ/רצף`, unconfirmed.
- [x] Commit "Changelog: broker file import".

### Task 7: Free cash (added 2026-12-21 at Eshed's request)

Excellence shows no cash balance, so it is worked out from the transactions file.

**Files:** Modify `app/brokers.py`, templates `import_preview.html`, `app/i18n.py`; tests in `tests/test_brokers.py`, `tests/test_web.py`.

**Interfaces:**
- `parse_transactions` also returns (or the draft carries) `cash: int` agorot: for each ILS row, buy → −(amount + fee); sell → +(amount − fee); every other row (deposit, transfer, interest, fee, tax shield) → its שווי כולל בשקלים with the file's own sign. Foreign-rate rows are left out.
- `save_import(..., cash: int | None, cash_bucket: str)`: when cash is not None and ticked, find or create one account named `"<Broker name> cash"` (institution = broker name, no price source, `exposure_market='cash'`, `exposure_currency='ILS'`, chosen goal and the file's owner) and add one entered snapshot of the cash dated the confirm date, skipped if the same balance on the same date already exists.

- [ ] Tests: `test_cash_from_transactions` with the spec's sample rows (transfer +20,000, three buys with fees, ד.טפול −15, ריבית 0.44, מגן מס 3.75) → `20000 − (10650+7.46) − (2993.98+3) − (6617.10+4.63) − 15 + 0.44 + 3.75` in agorot; `test_cash_sell_adds_back`; `test_save_cash_account_once` (two imports → one account, two snapshots only when the balance differs); web test that the preview shows the cash box and confirm saves the typed (edited) value.
- [ ] Preview: "Free cash" row with an editable amount (parsed with `logic.parse_money`), a tick box, a goal dropdown (default emergency... use short term? → default `emergency`), and the note "Worked out from the file. Right only if the file starts on the day the account opened." The skipped-rows note says these rows count toward cash.
- [ ] Full suite passes; commit "Broker import: free cash from the transactions file".
