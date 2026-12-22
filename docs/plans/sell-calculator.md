# Sell calculator: "I need ₪X in hand. What do I sell?"

Status: approved by Eshed for PR 1, 22 December 2026. Checked against `main` at `7b39b9f` (after PR 28).

Goal: enter the cash you need and pick a fund. The app shows how many units to sell, the estimated tax and the cash left, using real purchase lots, oldest first. This is also the engine for the planned "smart sale".

Not in this plan: choosing funds for you, minimising tax automatically, placing orders, filing returns, or withdrawing from IRA, pension or Hishtalmut.

## 1. Tax rules, checked December 2026

For an Israeli-resident individual investor. An estimate, not tax advice.

| # | Rule | Source | Confidence |
|---|---|---|---|
| 1 | 25% on the real gain from listed securities and fund units. 30% for a holder of 10% or more (out of scope) | [Form 1325, 2025](https://www.gov.il/BlobFolder/service/reporting-and-payment-2025-annual-tax-report-for-individuals/he/Service_Pages_Income_tax_annual-report-2026_1325-2025-ACC.pdf) | High |
| 2 | 15% on the nominal gain for bonds and similar debt not linked to CPI, held directly (out of scope) | Form 1325 | High |
| 3 | Identical securities are sold oldest first, unless the seller proves which one was sold | [Capital gain regulations](https://www.btl.gov.il/Laws1/02_0103_100223.pdf) | High |
| 4 | Real gain = nominal gain minus the inflationary part. The part can't be negative, so a falling index never increases the gain | [Section 88](https://he.wikisource.org/wiki/%D7%A4%D7%A7%D7%95%D7%93%D7%AA_%D7%9E%D7%A1_%D7%94%D7%9B%D7%A0%D7%A1%D7%94), [analysis](https://www.capitax.co.il/content/2/565) | High |
| 5 | The CPI to use is the one **last published before** the purchase or sale date, not that month's index | Section 88, Form 1325 note 4 | High |
| 6 | For an individual, a security denominated in or linked to foreign currency uses the exchange rate instead of CPI | Section 88, Form 1325 note 4 | High |
| 7 | Funds listed in Tel Aviv differ **fund by fund**, whatever currency they are quoted in (see below) | Fund tax annexes | High for the two checked |
| 8 | Cost includes the purchase commission. Proceeds are after the sale commission. Periodic fees don't count | Form 1325 notes 3 and 5 | High |
| 9 | A broker offsets gains and losses it manages within the same tax year, in either order | Withholding regulations, reg. 11 (he.wikisource) | High |
| 10 | Losses at another broker, or from earlier years, need an annual return | [Bizportal](https://www.bizportal.co.il/guides/news/article/20040132) | Medium |
| 11 | Surtax has two parts: 3% on **all** taxable income above ₪721,560, plus 2% on **capital-source** income that by itself passes ₪721,560 | [Tax Authority instruction 5/2025](https://www.gov.il/BlobFolder/policy/inst-05-2025/he/IncomeTax_inst-05-2025.pdf) | High |
| 12 | A foreign broker doesn't withhold. Tax is reported and paid later, with advances due by 31 July and 31 January | [Bizportal](https://www.bizportal.co.il/additives/3084/portfolio-tax-book.html) | Medium |

**Rule 7 in practice.** Both funds below are Irish S&P 500 funds quoted in shekels:

| TASE number | Fund | Tax index for an individual | Source |
|---|---|---|---|
| 1159250 | iShares Core S&P 500 | **US dollar rate** (while at least 90% is in dollar assets) | [Annex](https://mayafiles.tase.co.il/rpdf/1244001-1245000/P1244042-01.pdf) |
| 1183441 | Invesco S&P 500 | **CPI** (section 12.1.6; an earlier section has a conditional currency rule) | [Annex](https://mayafiles.tase.co.il/rpdf/1428001-1429000/P1428719-01.pdf) |

Israeli mutual funds can also be dollar-linked if registered as a "foreign investment fund" with a main currency. So never infer the tax index from quote currency, issuer or exposure.

**What may change.** In mid-November 2026 there was no approved 2027 budget. A proposed tax-deferred "investment account" was expected in 2027 but still needed legislation. Recheck rates every January and after a budget passes.

**Still uncertain**
- Losses on currency-linked funds. The app counts only the smaller of the currency-measured loss and the shekel loss. That is the cautious reading; keep it.
- Which day's exchange rate each broker uses, and how it rounds.
- Whether a broker ever withholds surtax. Show it as possible extra tax, not as a deduction from the cash.

## 2. What the code does today

| # | Finding | Effect |
|---|---|---|
| 1 | `foreign_fx` on a fund quoted in ILS uses an exchange rate of 1.0 | A fund like 1159250 gets **no** currency adjustment. Test case: taxable gain ₪5,000 instead of ₪3,000 |
| 2 | `cpi_at()` uses the purchase month's own index | A 10 January 2024 purchase uses January's index, published in mid-February. It should use November's. Tax is usually slightly too high |
| 3 | `surtax_amount()` applies 5% to a person's capital gain above the threshold, ignoring salary | ₪700,000 salary plus ₪100,000 gain shows ₪0. The 3% part alone is about ₪2,353. Only affects users who turned surtax on |
| 4 | `fund_tax()` uses one cost and one date per fund | Fine for a net worth estimate, not for a partial sale |
| 5 | `trades` holds broker imports only. Purchases ticked off in the app live in `transfers.applied` | Lots go out of date after an import |
| 6 | A ticked sale reduces cost proportionally, not oldest first | Cost of the remaining units is wrong for tax |

Reuse: `brokers.held_lots` (oldest-first logic), `portfolio.market_price`, `tax.ils_cpi_tax`, `tax.foreign_fx_tax`.

## 3. The calculation

For `u` units, sold oldest lot first:

1. Gross = units × price. Fee = the broker's commission.
2. For each lot used, take its share of cost, proceeds and fee. Compute the real gain or loss with that lot's own index.
3. Taxable = gains − losses in this sale − losses already realised this year at this broker. Never below zero.
4. Tax = 25% × taxable. Net = gross − fee − tax.

Find the **smallest whole number of units** whose net reaches the target, by binary search. If selling everything isn't enough, say so and show the most the fund can produce.

Work in agorot. Round each lot's real gain or loss with the existing functions and round tax once at the end.

### Test cases (synthetic, 25% tax)

Case B lots: 100 units costing ₪6,000 at CPI 100, then 300 units costing ₪24,000 at CPI 104. CPI now 110. Price ₪100.

| Case | Target | Units | Tax | Net |
|---|---|---|---|---|
| A. One lot, cost ₪60, price ₪100, no inflation | ₪20,000 | 223 | ₪2,230.00 | ₪20,070.00 |
| B. Two lots, as above | ₪20,000 | 213 | ₪1,284.62 | ₪20,015.38 |
| B2. B, with ₪1,000 of losses this year | ₪20,000 | 211 | ₪1,026.92 | ₪20,073.08 |
| B3. B, with a commission of 0.1%, minimum ₪5 | ₪20,000 | 214 | ₪1,283.11 | ₪20,095.49 |
| B4. B, target above the maximum | ₪40,000 | none | | Most possible: ₪37,996.15 |
| C. Dollar-linked, cost ₪80, price ₪120, rate 3.00 to 3.60 | ₪20,000 | 176 | ₪1,056.00 | ₪20,064.00 |
| C2. C, but the rate fell to 2.80 | ₪20,000 | 182 | ₪1,820.00 | ₪20,020.00 |
| D. 100 units at ₪120, then 200 at ₪70, price ₪100 | ₪15,000 | 150 | ₪0 | ₪15,000.00 |

Case B using one averaged lot gives 211 units, two short. That is why real lots matter.

## 4. Build it in five PRs

### PR 1: Fix the tax base
Files: `app/tax.py`, `app/db.py`, account form and routes, Settings, `app/i18n.py`, `tests/test_tax.py`

- [x] 0. Reproduce findings 1 to 3 as failing tests.
- [x] 1. Add `accounts.tax_currency` (additive, default empty). `foreign_fx` uses it, falling back to `currency` only when that isn't ILS. If neither gives a foreign currency, return "tax currency missing" instead of using 1.0.
- [x] 2. Add a small dated table of verified tax indexes by TASE number, with the source link. Start with the two funds above. Suggest the value; never change a saved choice silently.
- [x] 3. Ask about any other Irish fund: "Is the tax index CPI or a currency? Look for בסיס ההצמדה in the fund's tax annex on Maya."
- [x] 4. Replace `cpi_at(day)` with "last published before the day": from the 16th, last month's index; until the 15th, the month before. CBS sometimes publishes a day early, so the 15th can be one month off. Accept and document that.
- [x] 5. Check that the CBS request returns history back to the oldest lot. A missing index must show as an estimate.
- [x] 6. Split surtax into its 3% and 2% parts. Ask each person for other taxable income this year; without it, show "can't estimate surtax".
- [x] 7. Keep rates and thresholds together with "last checked" and tax year. Warn when the year is newer.

Done when: 1159250 gives the currency-adjusted gain, 10 January 2024 uses November 2023's index, and the surtax example gives about ₪2,353.

### PR 2: One reliable list of lots
Files: new `app/lots.py`, `app/db.py`, `app/brokers.py`, `app/jobs.py`, new `tests/test_lots.py`

- [ ] `lots.held(conn, account)` returns date, units, cost with fee, exchange rate, and exact or estimated. Move `held_lots` here and reuse it for the import.
- [ ] Merge imported trades with purchases and sales ticked in the app. Imports win up to their last trade date; add only later ticks.
- [ ] With no trades, use one estimated lot from the existing cost and date.
- [ ] Compare lot units with `accounts.shares`. If they differ, show the gap and don't calculate until it is fixed.
- [ ] Add nullable `trades.fx`. Fill it on import and in the daily job, never while a page loads.
- [ ] Treat a fund held at two brokers as separate lists, and say so.

Done when: import, tick a purchase, tick a sale and re-import still gives the right lots.

### PR 3: The engine
Files: new `app/sale.py`, new `tests/test_sale.py`

- [ ] Pure `quote(lots, units, price, ...)` and `solve(lots, target, price, ...)`. No database access.
- [ ] Every case in section 3, plus a random test against brute force.
- [ ] Whole units by default. Allow a fraction only when selling everything.

### PR 4: The page
Files: routes, new `app/templates/sell.html`, fund page link, `app/i18n.py`, `tests/test_web.py`

- [ ] Entry points: "Need cash from this fund?" on the fund page, and a link under More.
- [ ] Inputs: fund, cash needed. Under "More options": commission, losses already realised this year at this broker, and "This broker withholds Israeli tax" (on by default).
- [ ] Result first: **"Sell 213 units to get about ₪20,015"**. Then gross, commission, tax and cash.
- [ ] Expandable: which lots are sold, each one's gain, the index used and the assumptions.
- [ ] If the broker doesn't withhold: "You'll receive ₪X now. Set aside about ₪Y for tax."
- [ ] Label it an estimate when any lot, index or rate is estimated. Show the price date and note that the sale price may differ.
- [ ] Optional 1% cushion, off by default.
- [ ] Exclude IRA, pension, Hishtalmut and funds without units, with a one-line reason.
- [ ] Use POST so amounts stay out of URLs and access logs. Calculating saves nothing and writes nothing to the audit log.
- [ ] Hebrew and English, 390px wide, no inline script or style, works without JavaScript.

### PR 5: Compare and connect
- [ ] Show the same cash target for each eligible fund side by side: units, tax, and the effect on target shares. Keep the household's own order and don't label one "best".
- [ ] When withdrawal months exist (UX plan item 17), add "Use this in the month". Both partners approve as usual.
- [ ] When a sale is ticked, remove cost oldest first and keep undo exact.

Before starting PR 5, get the legal check on whether comparing funds counts as advice.

## 5. Prove it against a real sale

1. Compare at least three quotes with the broker's own tax simulator: one CPI fund, one dollar-linked fund and one partial sale across several lots.
2. Compare with a real past sale confirmation or Form 867, if there is one.
3. Aim for a tax difference under ₪5 or 0.5%, whichever is larger. Explain every larger gap before release.
4. Have an Israeli accountant or tax adviser review section 1 and the test cases once.

Keep real files outside the repo. Turn any gap into a synthetic test.

## 6. Open decisions for Eshed

1. Ship PR 1 first by itself? Recommended, and asked for.
2. Which funds do you hold on TASE? Each one's tax annex needs checking once.
3. Does your broker have a tax simulator you can compare with?
4. Is one fund at a time enough for the first version? Recommended: yes.
