# GBP and EUR support

Goal: funds priced in GBP or EUR convert to ILS correctly everywhere (totals, units, gains, tax, returns, estimates, history).

## Findings
- FX: `sources.fetch_fx` / `parse_boi` read every currency the Bank of Israel publishes, so GBP and EUR rates are already stored (verify against the live response shape in a test fixture).
- All conversions go through `estimates.fx_rate` + `estimates.in_major_units` (portfolio.market_price, price_line, lookup), so GBP/EUR work once the currency string is right.
- **Bug: LSE pence.** Yahoo reports LSE funds (e.g. IMID.L) as `GBp`. `in_major_units` only knows `GBX`, and its callers (`portfolio.py:37`, `:51`, `lookup.py:89`) `.upper()` the string first, turning `GBp` into `GBP`. Prices come out 100x too high.
- Exposure-currency dropdown (`_account_form.html:55`, `main.py:1187`, `lookup.py:105`, `makeup.CURRENCY_NAMES`) has USD/ILS/EUR/other, no GBP.
- Fund currency field is free text, so GBP/EUR are typeable; lookup fills it from Yahoo.
- IMID.L in the live app: memory says it was set as USD. After deploy its currency must be changed to GBP (re-lookup or edit); can't be checked without reading live data.

## Steps
- [x] 1. `estimates.in_major_units`: treat exact `GBp`/`GBX` as pence, `ILA` as agorot, case-insensitive for the rest. Remove the `.upper()` before it at the three callers. Test: GBp, GBX, GBP, EUR, ILA, USD.
- [x] 2. Add GBP to the exposure-currency choices (form, `main.py` validation, `lookup`, `makeup.CURRENCY_NAMES`). Test: lookup of a GBp fund gives currency GBP, price in pounds, `exposure_currency` GBP.
- [x] 3. Tests for `parse_boi` with GBP and EUR rows, and for ILS conversion of unit price, `price_line` and a holdings total for a GBP-pence fund and a EUR fund.
- [x] 4. CHANGELOG entry; full test run once.

## Preview note
`docker-compose.yml` binds `127.0.0.1:${FD_PORT:-8080}`, so a LAN link needs a port/bind override; the live app may also hold 8080.
