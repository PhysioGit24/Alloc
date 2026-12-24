# Pension and Hishtalmut by hand, with track returns

## Goal

A customer onboards pensions and Keren Hishtalmut without paying for a clearinghouse report.
They pick their fund and track (מסלול) by name, type the balance and the monthly deposit, and
Alloc shows that track's past returns from the government's free data (Pensia-Net / Gemel-Net
on data.gov.il). A clearinghouse report import stays a possible later, optional shortcut.

## What already exists

- Pension and Hishtalmut accounts with a balance (setup wizard and the add-fund form).
- `price_source` `pensianet` / `gemelnet` with the fund number as `symbol`: the daily job fetches
  monthly returns (`sources.fetch_fund_returns`), and `fetch_fund_info` gets name and manager.
- One monthly pension deposit in Settings (`pension_monthly_contribution`), both partners together,
  used by the retirement projection.

## Gaps

1. The customer must know the track's fund number. They know the company and track name.
2. Monthly deposit is one total, not per fund (two partners, several funds).
3. Track returns aren't shown where the customer chooses or reviews a track.

## Steps

1. [ ] **Track list.** A job that downloads the latest month of Pensia-Net and Gemel-Net
   (fund number, track name, manager, fund type, 12-month / 3-year / 5-year return if published,
   else computed from monthly returns) into a local table, refreshed monthly by the daily job.
   *Test:* parsing a synthetic data.gov.il response; the table refreshes idempotently.
2. [ ] **Pick by name.** On the pension/Hishtalmut add form and the setup step, a search field
   (company + track, Hebrew or English) like the existing fund autocomplete; choosing one fills the
   fund number and source. Typing a number still works.
   *Test:* search returns the right tracks; saving stores symbol and source.
3. [ ] **Monthly deposit per fund.** An optional "monthly deposit" field on pension and Hishtalmut
   accounts. The projection uses the sum of these when any are set, else the Settings total.
   *Test:* projection uses per-fund deposits; old setups without them are unchanged.
4. [ ] **Show track returns.** On the Pension page, each fund shows its track's 1, 3 and 5-year
   returns, with the date of the data and "past returns, from Pensia-Net/Gemel-Net". When picking,
   the search results show the same figures.
   *Test:* page renders the figures; a fund with no data says so.
5. [ ] **Review, PR, preview** per the project rules.

## Not in this change

- Clearinghouse report import (optional, later).
- Fees (management fees) per track: available in the same data, could be added after.
