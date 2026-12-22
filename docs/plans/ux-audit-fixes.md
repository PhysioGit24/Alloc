# UX audit fixes

Goal: act on the 2026-12-21 UX critique (`/mnt/project-files/family-finance-ux-critique.md`).
Make the savings what-if visible where decisions happen, make goals explain themselves,
use one retirement model with visible assumptions, give the monthly amount step context,
and show what is "ours to use" versus locked. No new dependencies, no JS framework,
CSP stays strict, and schema changes stay additive.

Each phase ships as its own PR with its own preview, so each one can be OK'd on its own.

## Phase 1: Goals that explain themselves (blocker 1)

Files: `app/planner.py`, `app/main.py` (goal routes), `app/templates/goals.html`,
`app/templates/_goal_form.html`, `app/i18n` strings, `tests/test_planner.py`, `tests/test_web.py`.

- [x] 1. `planner.goal_plans`: give each goal its own status instead of one per bucket.
  A goal is on track when the bucket's pace, after the earlier goals take their share,
  covers its own `monthly_needed`. Today one goal falling behind marks the whole bucket
  behind. Test: two goals in one bucket where only the later one is short. Only the later
  one is "behind".
- [x] 2. New statuses: `past_due` (date passed, not reached) and `unreachable` (needed per
  month is more than 3x the bucket's recent pace and more than its full monthly saving).
  For `unreachable`, compute `suggest_date` (the earliest month the current pace gets there,
  reusing `projected_months`) and `suggest_amount` (what the pace reaches by the date).
  Test: past date gives `past_due`, ₪99,999,999 in 6 months gives `unreachable` with
  both suggestions.
- [x] 3. Goals headline "Per month": sum only goals that aren't `past_due` or
  `unreachable`, and add a line under it: "1 goal can't be reached by its date." Test:
  the headline leaves out the huge goal.
- [x] 4. Impact check before saving: when an add or edit would change another goal's
  status, `POST /goals` re-renders the form with a notice ("This moves ₪45,000 away from
  Demo Holiday, which would fall behind.") and a "Save anyway" button (hidden
  `confirm=1`). Past-dated goals are funded last, so one never drains a current goal. Compare `goal_plans` before and after inside a transaction that is rolled
  back. Test: adding a past-dated goal in the holiday's bucket asks to confirm, and
  `confirm=1` saves.
- [x] 5. Copy for each status in `goals.html`: "Date passed. Mark it done or pick a new
  date.", "Not reachable by this date. Move it to {date} or lower it to {amount}.",
  "Needs {amount} more a month." Hebrew strings too.

## Phase 2: One retirement model, visible assumptions (blocker 2)

Files: `app/projection.py`, `app/templates/retirement.html`, `app/static/whatif.js`,
`app/templates/_ui.html` (new assumptions partial), `app/templates/overview.html`,
`app/templates/goals.html`, `tests/test_projection.py`, `tests/test_web.py`.

- [x] 6. `projection.retirement`: return two parts that add up. `pension_income` (pension
  and Hishtalmut balance ÷ conversion factor) plus `savings_income` (long-term and IRA at a
  4% withdrawal rate). Stop dividing liquid savings by the annuity factor. Test: the total
  equals the sum of the parts. Savings use 4%, pension uses the factor.
- [x] 7. `retirement.html`: one headline, "About {total} a month in retirement (today's
  shekels, before tax)", with the split under it. The scenarios table and the Trinity
  paragraph use the same two parts. The What if? shows the same three numbers, and
  `whatif.js` mirrors the new formula. Test: the page shows one monthly figure for the
  Expected scenario, and the JS formula matches `projection` on a fixed input (existing
  mirror test pattern, if any; otherwise a Python test of the server-side GET).
- [x] 8. Assumptions chip partial: "4% a year after inflation · today's shekels · before tax ·
  Edit" linking to the matching Settings fields. Show it next to every projected number:
  retirement headline, What if?, the goal planner footnote, the Overview retirement range.
  Test: each of those pages renders the chip with the values from Settings.
  (On Goals the chip is on the early-retirement rule only. The planner compounds at each bucket's past
  return, not adjusted for inflation, so "after inflation" would be wrong under its footnote.)
- [x] 9. Rename "monthly" labels so the three meanings are distinct: "You've been saving
  {x} a month" (log average), "Your goals need {x} a month" (planner), "Try saving {x} a
  month" (slider).

## Phase 3: The what-if where decisions happen (the "aha" moment)

Files: `app/planner.py`, `app/main.py`, `app/templates/goals.html`,
`app/static/goal-whatif.js` (new), `tests/test_planner.py`, `tests/test_web.py`.

- [ ] 10. `planner.goal_dates(conn, extra_monthly)`: for each goal, its projected reach month
  at the current pace plus `extra_monthly`, reusing `projected_months`. Test: +₪500 a
  month moves a goal earlier by the expected number of months.
- [ ] 11. Goals page, top: a "Try saving more or less" slider (−₪2,000 to +₪2,000, step
  100), GET `?extra=` for no-JS. Each goal row shows "Reached {month}" and, when
  `extra` isn't 0, "{n} months sooner" or "{n} months later". The data for live updates is
  in `data-` attributes, and `goal-whatif.js` recomputes on input like `whatif.js` does.
  Test: `/goals?extra=500` shows "months sooner" on a dated goal.
- [ ] 12. Overview: replace the treemap's spot with the goals list (moved up) and a one-line
  link "What if we saved more? ›" to `/goals#whatif`. The treemap moves to the Funds page
  below the table. (Treemap move done in PR 27; the rest is open.) Default chart range 1Y and drop 1W. Test: the overview has no
  treemap, and `/funds` does.

## Phase 4: Monthly session amount with context (blocker 3)

Files: `app/main.py` (session routes), `app/templates/session.html`, `app/logic.py`,
`tests/test_web.py`, `tests/test_logic.py`.

- [x] 13. Amount step: pre-fill with the recent average and show "Your goals need {x} ·
  last month {y}" under the box. Test: the step renders both numbers and the pre-filled value.
- [x] 14. Server-side messages instead of a silent reload: a negative amount, text or an
  empty box redirect with `_err` and a plain message ("Type an amount such as 3,000. To
  record money taken out, use the toggle below."). Test: posting "-3000" shows the message.
- [x] 15. Sanity check: an amount more than 3x the recent average (or above the total
  savings) asks "That's more than usual. Did you mean {amount/1000}? · Yes, it's right".
  Test: posting 999,999,999 asks to confirm.
- [x] 16. ₪0: skip the split and buy steps and go to approval with "Nothing to invest this
  month. That's fine, we'll note it." Test: a ₪0 plan lands on approve with that copy.
- [ ] 17. Withdrawals: "We took money out this month" toggle on the amount step, with an
  amount and a bucket. Stored as a negative allocation row on the session (additive, no
  trigger changes), shown in the decision log as "Took out {amount} from {bucket}", and
  counted in `recent_monthly` and the returns cash flows. **Needs your OK on the approach
  before building** (see open questions). Test: an approved withdrawal month shows in the
  log, and `returns.xirr` treats it as a cash flow out.
- [x] 24. One approval locks the month (Eshed dropped the both-partners rule). Test: an open
  month with one approval locks when either partner approves.

## Phase 5: Household clarity

Files: `app/templates/overview.html`, `app/portfolio.py`, `app/templates/accounts*.html`,
`app/templates/funds.html`, `app/templates/networth.html`, `app/static/style.css`,
`tests/test_web.py`.

- [x] 18. Overview headline: "Ours to use" (emergency + short-term + long-term + IRA where
  unlocked) as the one big number. After-tax and with-pension move to Net worth.
- [x] 19. Liquidity bar on Overview: "Available now" (emergency, short-term), "Invested,
  can sell" (long-term), "Locked" (Hishtalmut until its unlock date via
  `projection.hishtalmut_liquidity`, IRA, pension), with the unlock year where known.
  Server-rendered SVG via `charts.py`. Test: the three totals add up to net worth.
- [x] 20. Owner badge (initials, or "Joint") on rows in Accounts, Funds and Net worth, from the
  existing `owner` column. No new totals, and no amounts next to names in push or audit
  (privacy promise). Test: an account with an owner shows the badge.
- [x] 21. Mobile: a fade on the bucket tabs on Accounts so they read as scrollable, and fix the
  treemap label cut-off on Funds. Check at 390px.
  (The tab fade was already in `style.css` from ui-audit item 5. 390px visual check still open.)

## Phase 6: Copy and empty states

Files: templates, Hebrew translations, `tests/test_web.py` where copy is asserted.

- [ ] 22. Apply the copy table from the critique (labels, empty states, the "Real annual
  return" and calculator titles), in English and Hebrew.
- [ ] 23. Login page for a brand-new install: one line explaining passkeys, and a link to
  the README's first-time steps.

## Each phase

- Full test suite (`python -m pytest -q`), independent review, PR, preview on 8090 with demo
  data (per the preview rule), then your OK and merge. Update `STATUS.md` and the test count.

## Decisions (Eshed, 2026-12-21)

- Withdrawals: a negative allocation on that month's session.
- Treemap: moves to the Funds page.
- The ×3 thresholds for "unreachable" and "more than usual" are fine to start with.
