# RiseUp: suggest the monthly amount

Goal: on the monthly session's amount step, one tap suggests how much can be put aside, worked out
from the household's own RiseUp data, with the calculation shown. The person confirms or edits it.
Only the confirmed amount is saved. Self-hosted app only.

API: `https://input.riseup.co.il`, `Authorization: Bearer <token>`, documented in the public
`riseup-oss/mcp` repo (checked against v0.11.0, 2026-12-10). Tokens last at most 30 days, are made at
https://input.riseup.co.il/developer/tokens and need the scopes `balances:read` and `budget:read`.

## Decisions

- One token per household, in its own table (never in `settings`, which the Settings page prints).
- Encrypted with Fernet; key from HKDF-SHA256 over the app's secret key, info `riseup-token`. A changed
  secret key reads as "connect again", never an error page.
- RiseUp is called only on connect and on a tap of "Suggest from RiseUp", never on a plain page open
  or in the daily job. The app handles one request at a time, so a call has a total limit of 5 seconds.
- The host is a constant. No redirects are followed. Responses are capped at 1 MB. Nothing from RiseUp
  is stored, logged, audited or put in a URL; errors never include the token or a response body.
- Connecting needs a fresh passkey sign-in (`auth.fresh_sign_in`, and a session that a passkey started:
  `auth.current_passkey`), so the feature can't
  be connected while sign-in is bypassed. Disconnecting doesn't: cutting access should always be easy.
- Money already moved to savings is not subtracted: it has already left the bank balance.

## Calculation (agorot, rounded down to a whole ₪100, never below 0)

Days are Israel's (`Asia/Jerusalem`): today, and datetimes from RiseUp; one without an offset is Israel time.

1. Until: the last day of RiseUp's month = latest `details.endDate` (exclusive) of the trackingCategory
   envelopes, minus a day; without one, the end of the calendar month. Never before today.
2. Bank balance expected on that day: sum of `futurePredictedBalance` over `accounts`
   (`future-balances?futureDateForPrediction=`). It already covers known card charges, fixed bills and income.
3. Minus everyday spending still planned: for each `trackingCategory` envelope that hasn't ended and isn't
   type `saving`: max(0, originalAmount - spent), spent = expenses minus incomes in `actuals`, skipping
   `isExcluded`. No such envelope: no suggestion, the plan is unknown.
4. Minus card purchases billed later: expenses minus incomes over all envelopes' `actuals` (skipping
   `isExcluded`) whose `billingDate` is after "until", never below 0. A missing `billingDate` counts as in time.
   RiseUp documents the field on transactions, not on budget actuals.
5. Minus the safety cushion: own value from the RiseUp page, else `monthly_expenses`.

Only for the current month, not approved. Shown with it: spending without a plan isn't included, not every
later card charge may be known, and accounts RiseUp hasn't updated in the last 2 days are left out. No
accounts returned (also the case with rolling credit), no plan, or a missing field: no suggestion, with a
plain reason. Connecting still saves the code for the first two, as it works. Never guess a number.

## Steps

- [x] 1. `app/riseup.py`: `fetch(token, path, params)`, `RiseUpError` with plain messages, `suggest(...)` as a
  pure function over the two parsed responses. Test: `tests/test_riseup.py` with made-up JSON in
  `tests/fixtures/riseup/` (ok, 401, 403, 429, 5xx, timeout, redirect refused, too large, not JSON,
  missing fields, no accounts, weekly categories ended/current, savings category skipped, negative result).
- [x] 2. Token storage: table `riseup_connection` in `db.SCHEMA` (single row: token_encrypted, connected_by,
  connected_at), save/load/delete in `app/riseup.py`; `cryptography` in `requirements.in` at the version
  already locked. Test: the token isn't in the database file in clear; a changed secret key means "connect again".
- [x] 3. `/settings/riseup` page (linked from Settings, modelled on `passkeys.html`): how to make a token, paste it
  (password field), the connection is checked with both calls before it is saved, what the app reads, the
  expiry date, cushion, Disconnect with a link to revoke at RiseUp. Audit without values. English and Hebrew.
  Test: connecting needs a fresh sign-in; a bad token isn't saved; the token never appears in any page, audit row or URL.
- [x] 4. `alerts.py`: from 25 days after connecting "The RiseUp connection expires on <date>", then "has expired".
  Test: day 24, 25, 30.
- [x] 5. Amount step: "Suggest from RiseUp" (`?step=amount&riseup=1`) when connected; shows the lines above and
  fills the amount box; a problem shows its message and the step works as before. Test: plain open makes no call;
  nothing is saved until Continue; RiseUp down still gives a working page.
- [x] 6. `PRIVACY.md`, `README.md` (threat model: "no bank or broker logins" is no longer the whole story),
  `CHANGELOG.md`. Full test suite.
- [ ] 7. Independent review, fixes, pull request, preview, browser check (phone width, dark, Hebrew).

## Left out for now

Choosing which bank accounts count (each account is listed, so the amount can be edited), automatic monthly
refresh, a formula for rolling credit, the hosted phone version (RiseUp doesn't accept calls from browsers).

Before anyone relies on it: Eshed compares the first suggestion with their own judgement. Before a public
release with this in it: ask RiseUp whether third-party use is fine.
