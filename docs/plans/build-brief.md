# Build brief: technical plan

Status: decisions taken (Eshed, 2026-12-22, see section 7). Next: Phase 0.
Source: Eshed's build brief of 21 December 2026, checked against `main` at PR #27.

## 1. Where the brief and the code disagree

The code wins in each case; the plan below follows the right-hand column.

| # | Brief or overview says | The code says |
|---|---|---|
| 1 | `main` is at PR #26 | `main` is at PR #27 (UI audit fixes merged). |
| 2 | Phase 0 work is new | Most of it is already planned, and partly built, in `docs/plans/ux-audit-fixes.md` (branch `claude/ux-audit-fixes`, steps 1 to 3 done). Phase 0 reuses that plan and only adds passkeys. |
| 3 | "List and remove passkeys, add recovery" | Half exists: `cli invite <name>` for an existing person already adds a backup passkey (`auth.create_invite`). Missing: any in-app screen, removing a passkey, and ending a lost device's sign-ins (sessions are tied to the person, not the passkey, and last up to 12 hours). |
| 4 | "Months without income" is new (Phase 4) | It exists on the Emergency group page: `monthly_expenses` in Settings, "{n} months of living costs. Goal: 3–4" (`main.py:752`). Phase 4 only moves it to Overview/Goals. |
| 5 | What if? is hidden on the Pension page | It still lives on `/retirement`, but the Overview already links to it ("What if?" under the retirement range). Moving it is still right. |
| 6 | Correct text that treats Har HaKesef as the clearinghouse | The repo has no such text. Only the project overview file (outside the repo) says it. Fix that file, not code. |
| 7 | Every import shows a preview and saves all or nothing | True for the Excellence import (`brokers.save_import`, one transaction). The CLI's `import-csv` and `load-holdings` are all-or-nothing but have no preview. Phase 5's spreadsheet import must go through the preview flow, not the CLI. |
| 8 | Full export (Phase 5) | Only `cli backup` (a copy of the SQLite file). There is no in-app export. |
| 9 | Money in integer agorot | True for every amount. Units, target shares, FX rates, fees and fetched prices are `REAL`, which is fine but new code must not put shekel amounts in them. |
| 10 | Withdrawal as a negative allocation (decision in the UX plan) | `allocations` has primary key `(session_id, bucket)`, so one month can't both add to and take from the same bucket. Either store the net per bucket, or add a small `withdrawals` table. Plan below takes the table (see Phase 0). |
| 11 | Passkeys only (rule) | True for self-hosted. The hosted version drops sign-in altogether (unlock with a passkey or passphrase plus a recovery code). Phase 0 passkey work is self-hosted only, so keep it small. |
| 12 | RiseUp README shows v0.1 and v0.4 | Current release is v0.11.0 (10 Dec). The README headings are stale. |

## 2. Investigation A: RiseUp

Facts (from `riseup-oss/mcp` master, docs and `src/client.ts`):

- API host `https://input.riseup.co.il`, `Authorization: Bearer riseup_pat_…`.
- `get_budget` = `GET /api/external/budget/{YYYY-MM}` (current or previous month), scope `budget:read`.
- `get_current_bank_balances_data` = `GET /api/external/balances/current`, scope `balances:read`.
- Token: made on `input.riseup.co.il/developer/tokens` after 2FA, 30 days, no refresh, revoke button on the same page, scopes fixed at creation.
- Limits: 60 requests a minute and 1,000 a day per token; a 429 carries `Retry-After`.
- The package is two dependencies (MCP SDK, zod), makes only fetch calls, no telemetry. RiseUp says "the exact JSON shape may evolve".
- **The API answers a browser preflight with 401 and no CORS headers** (checked with curl), so a page in the browser can't call it directly.

### A1. How should the Python app call it?

| Option | Attack surface | Image size | API stability |
|---|---|---|---|
| (a) Node sidecar running the MCP | A second container with Node, npm packages and an MCP stdio bridge; the token has to cross containers | +~150 MB image, a second service | Follows RiseUp's own client |
| (b) Node inside the app image | Node and npm in the locked-down app image; breaks "hashed lock files" for the Python side | +~100 MB | Same as (a) |
| (c) Python calls the same two GET endpoints | Two `urllib` calls with a fixed host, timeout and size cap; no new dependency | +0 | We follow changes ourselves; two endpoints is small |

**Recommend (c).** The MCP is a thin wrapper over two GET calls; running Node to reach them adds more risk than it removes. Pin the host in code (no env override, unlike the MCP), 5-second timeout, 1 MB response cap, and parse defensively (unknown fields ignored, missing ones mean "no suggestion"). Keep a synthetic fixture of each response in `tests/fixtures/riseup/` and note the MCP version they match.

### A2. Is there a "surplus" field?

No. Neither response has anything like surplus, remaining, expected income or pending. Budget envelopes have `type` (`fixed`, `trackingCategory`, `variable`, `variableIncome`, `riseupGoal`), `originalAmount` (planned, but `null` for `variable` and `variableIncome`), `balanceDate` and `actuals`. Balances have `balance`, `overdraftLimit`, `availableOverdraft`, `lastUpdated` per account. Card purchases are transactions (`sourceType: creditCard`), not in balances.

Proposed formula (all in agorot, shown line by line to the couple):

```
bank now          = sum of balance over the accounts the couple ticks (default: all, excluding overdraft room)
+ income to come  = fixed income envelopes not yet received this month (originalAmount, no actuals, balanceDate ahead)
- bills to come   = fixed expense envelopes not yet paid (same rule)
- spending to come = for each trackingCategory: max(0, originalAmount - actuals)
- card charges    = card spending this month not yet billed (needs transactions:read; if not granted, show "card charges not counted")
- buffer          = Settings value, default one month of monthly_expenses
- already invested this month = sum of this month's approved allocations, if any
= suggested amount, floored at 0
```

`variable` and `variableIncome` envelopes have no plan, so they are left out and named in the explanation. Several accounts: the couple ticks which ones count. Before building UI (as the brief says), Eshed checks this formula against one past month by hand.

### A3. Terms

Only the MIT licence for the client was found. No terms for third-party apps using the API or personal tokens. Ask RiseUp before any public release (decision 2).

## 3. Investigation B: no-install access

State: private repo `finance-dashboard-vercel`. `docs/architecture-vercel.md` (branch `claude/architecture-doc`): run the same FastAPI app in Pyodide in a web worker, `router.js` in place of the network, SQLite in memory saved encrypted to OPFS, no sign-in (unlock), sync by a trigger-fed change log and random row IDs. PR 3 (price feed and relay) is open and paused. The 2-day Pyodide spike has not run.

1. **How much is shared?** All of `app/` except `auth.py`, the CLI, ntfy push and the daily timer: routes, templates, SQL, triggers and every calculation module. The hosted repo should pull `family-finance` as upstream and keep its own changes to a thin layer (worker entry, router, storage, unlock, sync, feed). Anything that is a feature goes to `family-finance` first.
2. **Missing before two phones:** the spike (load time on a mid-range phone), the run-in-browser layer, random row IDs plus the `changes` table, the sync function and QR pairing, prices from feed and relay, the Vercel config. Of these, **random row IDs** is the one change that touches `family-finance` itself, so it should land there as its own PR, behind tests, before Phase 1 depends on it.
3. **Which repo:**

| Phase | Repo |
|---|---|
| 0 trust fixes (UX plan) | `family-finance` (both versions get them) |
| 0 passkeys | `family-finance` only (hosted has no passkey sign-in) |
| 1 hosted | `finance-dashboard-vercel`, plus the row-ID PR in `family-finance` |
| 2 RiseUp | `family-finance` (self-hosted). Hosted: not possible without a relay (CORS), which the brief rules out; it can offer "type the amount" only |
| 3 clearinghouse, 4 goals, 5 spreadsheets/brokers | `family-finance`, reaches hosted through upstream |

## 4. Phased plan

Each numbered item is one PR unless marked. Every PR: full test suite, Hebrew and English strings, check at 390px wide, independent review, preview on 8090, Eshed's OK, merge.

### Phase 0: fix what breaks trust (detailed)

The first four bullets of the brief are already the UX audit plan. Finish it there; don't re-plan it here.

| Brief bullet | Where it is done | Status |
|---|---|---|
| One retirement figure, "How is this calculated?" | UX plan Phase 2, steps 6–9 | To do. Add: the split and scenarios go behind a `<details>` "How is this calculated?" |
| Goal changes another goal's status, say why | UX plan Phase 1, steps 4–5 | Steps 1–3 done, 4–5 to do |
| Guidance on the monthly amount step | UX plan Phase 4, steps 13–15 | To do |
| A month with a withdrawal or nothing to invest | UX plan Phase 4, steps 16–17 | To do; step 17 changes, see 0.W |
| List and remove passkeys, recovery | New: 0.P below | To do |

UX plan Phases 3 (what-if on Goals) and 5–6 (household clarity, copy) move to Phase 4 and the user-testing backlog, so Phase 0 stays small.

**0.W Withdrawals (replaces UX step 17's storage).**
Files: `app/db.py`, `app/main.py` (session routes), `app/templates/session.html`, `app/returns.py`, `app/logic.py` (`recent_monthly`), `app/i18n.py`, `tests/test_web.py`, `tests/test_returns.py`.
1. Additive table `withdrawals (id, session_id, bucket, amount INTEGER > 0, note, created_at)` with the same lock triggers as `allocations` (no insert, update or delete once the session is approved). Test: inserting into an approved month raises.
2. Amount step: "We took money out this month" toggle, amount and bucket; saved with the draft; a change clears approvals like any other change. Test: post with a withdrawal, approve twice, row is locked.
3. Decision log shows "Took out ₪X from {bucket}". `returns.xirr` counts it as a cash flow out, `recent_monthly` as negative. Test: an approved withdrawal month lowers XIRR's net inflow by X.

**0.P Passkeys: list, remove, recover.** Self-hosted only.
Files: `app/db.py`, `app/auth.py`, `app/main.py` (settings routes), `app/templates/settings.html` (or a new `passkeys.html`), `app/i18n.py`, `app/alerts.py`, `tests/test_passkeys.py`, `README.md` (threat model row "A lost laptop or phone"), `SECURITY.md` if scope wording changes.
1. Additive columns: `credentials.label TEXT DEFAULT ''`, `credentials.last_used_at TEXT`, `login_sessions.credential_id INTEGER`. `login_verify` sets `last_used_at` and stores which passkey started the session. Test: sign in, both fields set.
2. Settings → "Your passkeys": each of your passkeys with its label (from the browser's user agent family, editable), added and last-used dates. No amounts on the page. Test: page lists only the signed-in person's passkeys.
3. Remove a passkey: POST with CSRF, refused if it is your last one ("Add another first"). Removing deletes its `login_sessions` rows, so the lost device is signed out at once. Audit `passkey_removed` (no IP, no names of devices). Test: removing ends that passkey's session; removing the last one is refused.
4. "Add a passkey on another device": shows a one-time invite link (the existing `create_invite` for yourself, 15 minutes) as text and a QR code drawn server-side as SVG (no new JS library; reuse `charts.py` style or a ~100-line QR encoder; check first whether `webauthn`'s deps already include one). Test: the link registers a second passkey for the same person.
5. Partner recovery: a signed-in person can make a recovery link for the other member (same invite code path, 24 hours). The other member gets a notice in the app on next sign-in ("A recovery link was made for you on {date}"); push, if on, says "A recovery link was created" with no names. Test: Eshed makes a link for the partner, the partner registers a new passkey, both old passkeys still listed.
6. Both locked out: README "Lost every device" section with the existing `docker compose exec app python -m app.cli invite <name>`. Update the threat model row.

**Done when:** the UX plan's Phase 1, 2 and 4 PRs plus 0.W and 0.P are merged, a new person finishes a session on the demo data without help, and removing a lost phone's passkey signs it out at once.

### Phase 1: no-install phone access (outline)

In `finance-dashboard-vercel`, following `docs/architecture-vercel.md`:
1. Pyodide spike, load time on a mid-range phone (go/no-go).
2. In `family-finance`: random row IDs for new rows (a PR on its own, whole test suite).
3. Run in the browser, single device: router, worker, OPFS save and load, unlock and recovery code.
4. `changes` table, sync function holding ciphertext only, QR pairing, restore.
5. Prices from feed and relay (PR 3).
6. Vercel config, signed deploys, privacy notice.
Data model: row IDs, `changes`. Risk: first load size; iPhone storage eviction.

### Phase 2: "left to invest" from RiseUp (outline, self-hosted)

1. `app/riseup.py`: two GET calls, fixed host, timeout, size cap, defensive parsing; synthetic fixtures; tests for connected, expired (401), down (timeout, 5xx), rate-limited (429) and missing fields.
2. Token storage: encrypted with a key derived (HKDF) from the existing secret key file, which already lives outside the database; add `cryptography` (already installed through `webauthn`) to `requirements.in` explicitly. Settings: paste, see the scopes read, Disconnect (deletes it, links to the revoke page), and a warning 5 days before the 30-day expiry.
3. Amount step: "Suggested ₪X" with the formula lines from A2; confirm or edit; only the confirmed amount is saved, raw responses never stored or logged.
4. PRIVACY.md and threat model: the token exposes bank data; where it is stored; what is sent.
Gate: Eshed checks the formula against one past month first.

### Phase 3: pension clearinghouse import (outline)

Blocked until Eshed has a real report (kept out of the repo). Then: parser per the real layout, match products to accounts by fund number and policy, preview new, changed and unmatched, yearly fee in ₪ and %. Re-importing the same report changes nothing. Reuses the broker preview flow.

### Phase 4: goals and What-if on the main screen (outline)

UX plan Phase 3 (goal dates slider on Goals, steps 10–12), then: per-goal on track / short by ₪X / ₪Y a month closes it, two or three saved scenarios side by side, and the existing months-of-living-costs figure moved to Overview. No probability figures.

### Phase 5: spreadsheets and more brokers (outline)

1. CSV/Excel import with column mapping through the broker preview flow (xlsx reading already exists in `brokers.py`).
2. Full export: one ZIP of CSVs per table, plus the SQLite copy, from Settings.
3. Meitav, IBI, Psagot holdings: each blocked on a sample file.

### User testing

After Phase 0: five couples run a session on a prepared install with demo data. Reorder Phases 2–5 by what they trip on.

## 5. Risks

- Phase 1 rests on the unproven Pyodide spike; if too slow, the fallback (TypeScript port) is far larger than this plan.
- RiseUp's API shape "may evolve", and its terms for third-party use are unknown.
- Whether the split and buy orders count as regulated advice is open (a lawyer's question).
- Hebrew wording has no native reviewer yet.

## 6. Decisions for Eshed

1. Phase 1: carry on in the private repo, and will it go public?
2. Will you ask RiseUp about third-party use before release?
3. Can you get a clearinghouse report and sample Meitav, IBI and Psagot files (kept outside the repo)?
4. Who reviews the Hebrew?
5. When does a lawyer look at the advice and hosted-privacy questions?
6. New: OK to store withdrawals in their own table instead of a negative allocation (the table's key blocks the earlier choice)?
7. New: OK to move UX plan Phases 3, 5 and 6 out of Phase 0 (to Phase 4 and the testing backlog)?
8. New: RiseUp in Python (option c), not the Node package?

## 7. Decisions (Eshed, 2026-12-22)

1. Phase 1 stays in the private repo; it goes public once it works on two phones.
2. RiseUp terms are not a hard block: build Phase 2; Eshed will contact RiseUp.
3. Clearinghouse report: explained (from swiftness.co.il, about ₪14, or free through a licensed agent). Phase 3 stays blocked until Eshed has one.
4. Hebrew review once there is something to test.
5. No lawyer for now: add a clear "not investment advice" disclaimer (setup, session split step, fund search, README). Eshed accepts the risk. Added to Phase 0 as 0.D.
6. Withdrawals get their own table (0.W).
7. What if (UX plan Phase 3) moves to Phase 4. UX plan Phases 5 (household clarity) and 6 (copy, empty states) stay in Phase 0.
8. RiseUp from Python (option c). Security and privacy come first.

**0.D Disclaimer.** Files: `app/templates/` (setup, session split and buy steps, fund search, footer of Settings), `app/i18n.py`, `README.md`, `tests/test_web.py`. One line in English and Hebrew: "This app follows the rules and targets you set. It is not investment, tax or pension advice." Shown once in setup (with a tick to continue), and as small print on the split, buy and fund search pages. Test: each page renders the line in both languages.
- [x] done
