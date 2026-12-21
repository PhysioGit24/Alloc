# Sort fund search results by yearly cost

Goal: when searching for a fund (add-fund form, PR 23's dropdown), rank the results from
the most efficient (lowest estimated yearly cost) at the top to the least efficient at the
bottom. No cost label is shown (Eshed, 2026-12-21: "just rank them"). An exact fund-number
match stays first; funds with no known cost and stocks go last, in today's order.

## Estimated yearly cost

cost % = management + trustee + variable fee
       + dividend drag, where drag = 1.2% assumed dividend yield × withholding rate:
         IE domicile 15%, IL fund investing abroad 25%, domestic IL fund 0.

- Domicile: ISIN prefix from the TASE list we already download (field `ISIN`).
- IL funds and IL ETFs: fees from Maya, `/api/v1/funds/mutual/{id}` or `/funds/etf/{id}`
  (`managementFee`, `trusteeFee`, `variableFee`, `isInternational`). Checked 2026-12-21.
- Irish ETFs (43 on TASE): fees aren't on TASE, so a small dated table of TERs typed in
  from issuer factsheets (like `makeup.py`). Unknown ones get no cost.
- Funds with no known cost sort after those with one. Stocks have no cost.

## Files

- `app/sources.py`: keep `ISIN` in `parse_tase_list`; `fetch_maya_fees(number, kind)`.
- `app/db.py`: `fund_list.isin` (additive), new `fund_fees(number, fee, abroad, checked)`.
- `app/fund_cost.py` (new): IE TER table, `cost(isin, fee, abroad)`.
- `app/funds_list.py`: `search` joins fees, orders by exact number match, then cost (unknown last), then today's order.
- `app/jobs.py`: daily job refreshes up to 400 fees, oldest first, a pause between requests.
- `tests/test_fund_search.py`: ordering, label, missing fees; parser test for Maya fees.

## Steps

1. [x] Store ISIN from the TASE list (column added idempotently). Test: parser keeps it.
2. [x] `fund_fees` table + `fetch_maya_fees` + daily batch. Test: parser on a saved sample,
       batch skips fresh rows and survives a failed fetch.
3. [x] `fund_cost.py` with the IE table and the formula. Test: IE S&P 500 < IL tracker.
4. [x] Search ordering (exact number match still first, cost before the LIMIT). Test:
       route returns the cheaper fund first; unknown cost and stocks last.
5. [~] (CHANGELOG done; STATUS.md not in this branch) STATUS/CHANGELOG, review, PR, preview.
