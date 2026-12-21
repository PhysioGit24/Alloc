# Broker file import: design

Status: draft for Eshed's approval, 2026-12-21.

## Why

Onboarding is the app's main hurdle: a new user has to copy every fund's name, TASE
number, units and purchase prices out of their broker's site by hand. Israeli brokers
let customers download their transactions and holdings as Excel files. Dropping those
files into the app should set up the funds in one step, more accurately than typing.

A second reason: a planned "smart sale" feature will choose which funds to sell, and how
much, to pay the least tax. Israeli tax on TASE securities goes by purchase order
(FIFO, oldest units first, per the capital gains regulations), so it needs every
purchase with its date, units and price from day one. This design records purchases; it
does not build smart sale.

## Goals

- Upload a broker's transactions file (main) and holdings file (optional, recommended),
  see a preview per fund with its purchases, untick rows, confirm. Nothing is saved
  before confirming.
- Record every purchase (and sell) per fund, so gain and tax can be worked out per
  purchase, oldest first.
- Work for new users (from the first-time setup) and existing users (from the accounts
  page), matching funds the user already has instead of duplicating them.
- Excellence first. Psagot when Eshed sends its sample files. Adding a broker means
  adding one column map.

## Non-goals

- Smart sale itself, per-purchase tax display, or any change to how tax is calculated
  beyond feeding it better numbers (see "Feeding existing features").
- Broker logins, scraping, or fetching files automatically.
- Cash balances, interest, fees not tied to a trade, deposits, transfers, tax-shield
  (מגן מס) rows: skipped.
- Monthly re-import as a replacement for the monthly session. Re-importing is safe
  (see Idempotency) but not a designed workflow.
- Brokers other than Excellence and Psagot.

## Anti-goals (a failure even if it works)

- Storing or logging the account number, customer name, ID number, or the file itself.
  Eshed asked for this explicitly: users stay private.
- Adding a third-party package to read Excel.
- Overwriting balances or history the user entered. Snapshots stay append-only.
- Quietly wrong numbers: when the files disagree, the preview says so.

## Constraints (from the codebase)

- Money is integer agorot; SQLite raw SQL; schema changes additive and idempotent in
  `db.SCHEMA` / `db.MIGRATIONS`; `with transaction(conn)` and `audit()` on every change.
- Strict CSP: no inline JS or styles; forms post back and redirect, errors in `_err`.
- Two users, one asyncio lock; handlers stay simple.
- Public repo: tests use synthetic files only. Never a real broker export.
- Upload handling: `python-multipart` is already a dependency.
- A separate thread is adding fund-name autocomplete (`lookup.py`, `/funds/search`,
  the add-fund form). Stay out of those files where possible; expect merge conflicts.

## Approaches considered

1. **Small built-in Excel reader (chosen by Eshed).** About 40 lines with `zipfile`
   and `xml.etree` reading the first sheet's cells and shared strings. No new
   dependency, which fits the repo's supply-chain story. Handles plain sheets like
   broker exports, not every Excel feature.
2. Add openpyxl. Reads anything, but a new pinned, hashed, watched dependency for two
   simple tables.
3. Ask users to save as CSV. Least code, but an extra step for every user and Excel's
   CSV export often garbles Hebrew; works against easy onboarding.

## The files (Excellence, from Eshed's redacted samples)

Both are `.xlsx`. A few title lines (report name, account number, dates) come before the
header row; the reader finds the header row by its known column names and ignores
everything above it. Prices are in agorot (28,420 = ₪284.20). Dates are `DD/MM/YYYY`.
Numbers may contain thousands separators.

**Transactions (תנועות היסטוריות):** שם נייר, מספר נייר, פעולה, תאריך הזנה, תאריך
נכונות, כמות, שער, שער המרה, סכום מס בחו"ל, סכום מס ישראל, אחוז מס, שווי כולל, שווי
כולל בשקלים, עמלה. A buy is `ק/רצף`. Rows to skip include הפקדה, ד.טפול, ריבית,
העברה and the מגן מס security. Sells and dividends have not been seen in a real file;
assume sell is `מ/רצף` and confirm against a real row before relying on it (unknown
actions are listed in the preview as skipped, never guessed).

**Holdings (יתרות מקוונות):** שם נייר, מספר נייר, שער אחרון, כמות בתיק, שווי אחזקה (₪),
שווי במטבע, שינוי יומי %, שינוי יומי במטבע, שער עלות, שינוי מעלות %, ... The
needed columns are number, name, last price, units and cost price (שער עלות).

Export covers at most the date range the user picks (Eshed's starts at account opening,
2023-12-21; others may have ten years or a cut-off history).

## Design

**Where.** A new page, "Import from broker file", reachable from the accounts page and
from the setup wizard's funds step. One form: pick the broker, attach the transactions
file and optionally the holdings file. Max upload size a few MB; anything else is an
error message, not a crash.

**Privacy.** Files are read from memory and discarded. Only the fund columns are read;
title lines (account number, name) are never parsed into anything. The preview is kept
between "preview" and "confirm" as the parsed fund rows only (in a short-lived server-side
draft, e.g. a setting keyed per user, cleared on confirm or cancel), not the file. The
audit entry records the broker and counts only.

**Per fund, putting the two files together:**
1. Group trades by TASE number.
2. With a holdings file: holdings units decide what the user has today. Units the history
   doesn't explain (held minus net bought) become one purchase dated "before <first date
   in the file>", marked estimated, priced so that all purchases still held cost the
   broker's average cost (שער עלות) times units. Being oldest, FIFO sells use it first.
   If the history explains more units than holdings shows, the preview flags the fund
   and the user decides.
3. Without a holdings file: units = bought minus sold; no estimated purchase.
4. A trade's cost includes its fee (fees count for capital gains tax).

**Preview.** One table per fund: name, TASE number, matched existing fund or "new",
units, total cost, then its purchases (date, units, price, fee), estimated ones labelled.
Each fund has a checkbox. Skipped rows are counted ("12 cash and fee rows skipped").
Confirm or cancel.

**Saving.** New table `trades` (account_id, holding_id nullable, date, action buy|sell,
units REAL, price agorot per unit, fee agorot, estimated 0/1, source e.g. 'excellence',
created_at). Append-only like snapshots is fine but not required; keep it simple.
For each ticked fund: find the existing fund by TASE number (same matching as
`cli._find_account`, symbol then name), or create it with price source TASE/Maya and
the TASE number as symbol. Insert its trades. Set units. Add one entered snapshot of
today's value when a holdings file gave one.

**Idempotency.** Importing the same file twice must not double purchases: a trade
already stored for that fund with the same date, action, units and price is skipped
(count duplicates per key, so two identical trades on one day both survive the first
import and neither is added again).

**Feeding existing features.** From the purchases still held (FIFO after sells), set the
fund's `invested` (total cost) and `invested_date` (unit-weighted average date) so the
existing gain and tax pages use the real numbers immediately. These come from the broker,
not a guess. The estimated "before" purchase is the broker's own average cost.

**Remaining purchases (FIFO).** One pure function: given a fund's trades in date order,
return the purchases still held, with sells taken from the oldest first. Smart sale
will build on it later.

## Calls made after the builder check (Claude's, for Eshed to check)

1. **Sells.** `מ/רצף` is read as a sell and taken oldest first. It is unconfirmed, so
   with a holdings file any mismatch between units held and units from history flags
   the fund in the preview; without one, the preview notes that sells are unverified.
   Unknown actions are listed as skipped.
2. **Price of the "before" purchase.** (broker average cost × units held − cost of the
   known purchases still held) ÷ unexplained units. If that is zero or negative, use the
   broker's average cost per unit instead and flag the fund.
3. **Preview draft.** Stored as JSON in the `settings` table under a per-user key,
   holding only fund rows (name, TASE number, trades). Replaced by the next upload,
   deleted on confirm or cancel, and ignored if older than a day.
4. **Where new funds go.** The preview has a goal dropdown per new fund (default long
   term) and one owner dropdown for the file (default joint). Each fund is its own
   account, institution = the broker, like funds added by hand.
5. **Existing values.** For a matched fund, imported broker figures replace typed
   `invested`, `invested_date` and units; the preview shows the old and new value side
   by side so nothing changes unseen. Entered snapshots are never touched.
6. **Snapshot.** One entered snapshot per fund from שווי אחזקה, dated the file's
   date; skipped if that fund already has the same balance on that date.
7. **Currency.** Rows with שער המרה other than 1 are skipped and listed; TASE-listed
   funds trade in agorot, so this should not happen for Eshed's files.
8. **Same fund in two accounts.** Match the first active one, as `cli._find_account`
   does; the preview shows which one so the user can untick.

## Left to the builder

- Module layout (suggest `app/brokers.py`: xlsx reader, column maps, parse, combine,
  FIFO; routes in `main.py` or a small `add_routes` like `setup.py`).
- Exact template and styling, following existing pages and CSS tokens.
- Price source for new TASE funds: whatever the add-fund form uses for a TASE number.
- How the setup wizard links in, as long as it stays open while its draft is unfinished.
- Tests: synthetic xlsx files built in the test itself (write a tiny xlsx with zipfile),
  covering header detection, agorot, skipped rows, the estimated purchase, FIFO with a
  sell, idempotent re-import, matching an existing fund, and that the account number
  appears nowhere in the DB or audit log.
