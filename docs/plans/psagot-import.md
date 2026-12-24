# Psagot import

## Goal

A Psagot customer drops in Psagot's "History" export and gets their funds, purchase lots and
cost into Alloc, the same way the Excellence import works. The History file has no units or
price per unit, so Alloc estimates the units of each buy and sell from that day's closing price
and shows them in the preview, where the user checks them against the Psagot app and corrects
any that are off before saving.

Eshed's account opened with the file's first row (2025-04-17), so the file is the whole history.

## What the file holds (layout only, from Eshed's real file, kept outside the repo)

- One sheet, English headers in row 1, no title lines:
  `Name, Symbol, Action type, Total value, Commission, Currency, Date` (Date is `DD/MM/YYYY`).
- Actions: `Buy`, `Sell`, `Dividend`, `A benefit is received`, plus Hebrew cash rows
  (`העברה לרכישת/המרת מטחפ`, `התקבל מח.בסניף`, `ריבית חובה עו"ש`, `העברה מחשבון לחשבון`,
  `נע-...`). Cash rows have only 5 cells (no Symbol/Currency).
- Mostly US tickers in USD, a few TASE numbers in ILS.

## Files to touch

- `app/brokers.py`: a `psagot` entry in `BROKERS`, a parser for this layout, the unit estimate,
  USD cost in shekels, and routes/preview changes for editable units.
- `app/templates/` (the broker import preview template): an editable units field per fund,
  marked as an estimate.
- `tests/test_brokers.py` (or wherever the Excellence import tests live): synthetic Psagot files only.
- `STATUS.md`: what changed, test count.

## Steps

1. [x] **Parse the file.** Add `BROKERS["psagot"]` with the English headers, `Buy`/`Sell`, and the
   export instructions. Parse rows into trades with units still unknown, the amount and fee in the
   row's currency, and the currency. Other actions are counted as skipped, as in Excellence.
   Find out, with a private script that prints no amounts or names, what `A benefit is received`
   rows hold and whether `Total value` includes the commission.
   Found: `Total value` excludes the commission (negative on buys); benefit rows have zero value and
   commission, so they are skipped as unknown units.
   *Test:* a synthetic file with every row kind parses to the right trades and skipped counts.
2. [x] **Estimate units.** For each buy and sell, look up the close on that day with
   `sources.fetch_price_on` (Yahoo for tickers, Maya for TASE numbers), divide the amount (net of
   commission if step 1 says so) and round to a whole unit. Cache by (symbol, day). If a price
   can't be found, leave the units empty and flag the fund. Lots built by `held_lots` as today.
   *Test:* with a stubbed price lookup, amounts give the expected whole units; a missing price flags.
3. [x] **Shekel cost for USD buys.** Convert each USD trade with `sources.fetch_fx_on` on its date,
   store agorot like Excellence, and save the fund with the existing foreign-currency fields
   (`currency`, `invested_fx`, `tracked_fx`, `price_source='yahoo'`), so tax and gain work as for a
   USD fund typed in by hand.
   Also: units are now the whole number whose unit price is inside that day's low-high range
   (nearest the close estimate when several or none fit; none is flagged "units uncertain").
   *Test:* a USD buy saves the right shekel cost and USD cost; the fund page shows it.
4. [x] **Check and correct in the preview.** Show each fund's estimated units as an editable number,
   labelled "estimated from the closing price, check against the Psagot app". On save, a corrected
   total scales that fund's lots (newest lot takes the difference). The flag for a doubtful
   fit is already there (no whole number inside the day's range).
   *Test:* posting a corrected unit count saves it; the flag still shows.
5. [x] **Private check on the real file.** Run the import on a throwaway DB from the real file and
   compare the estimate with how many units the History implies; print only per-fund "fits / off by N
   units", never names or amounts. Eshed confirms the unit counts against the Psagot app in the preview.
   Ran end to end on a throwaway DB: every held fund saved with a balance, nothing flagged. The check of unit
   counts against the Psagot app is still Eshed's, in the preview.
6. [ ] **Review, PR, preview** per the project rules.

## Not in this change

- Free cash at Psagot (USD and ILS cash, dividends): left out, the user enters it by hand.
- Dividends as income: skipped rows, as in Excellence.
- A Psagot holdings export: not needed while the estimate plus the preview check works.
