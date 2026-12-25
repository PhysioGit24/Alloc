# Automatic prices on the phone

**Goal:** in the phone version (`web/`), prices, fund returns and exchange rates update by
themselves, and a fund is found by its number or ticker, as in the server version. Today
people type every balance by hand.

**Why it needs something new:** a web page may not read Yahoo, Maya or the Bank of Israel
directly; the browser blocks it.

**How:** the phone makes the encrypted connection to each price source itself, and a small
relay only passes the encrypted bytes on. The relay sees the phone's address, which price
source is called, and how much data passes. It can't see which funds, and it never gets
units, amounts or names. The price source sees the relay's address, not the phone's.
The app's own fetchers and parsers (`app/sources.py`, `app/jobs.py`) are reused as they are.

**Checked on 2026-12-25** (Chromium on a computer, relay on the same computer): Yahoo, the TASE
list, a Maya fund, Bank of Israel, CBS and data.gov.il all answered through the relay,
0.43 s for all six at once.

**Not in this plan:** where the relay and the app are hosted, sync between phones,
Hebrew on the unlock screens (its own thread), yearly fund fees (hundreds of requests).

## Files

- New: `relay/server.mjs`, `relay/server.test.mjs`, `relay/package.json` and its lock file
- New: `web/net.js`, `web/net/` (vendored libcurl.js with its licences), `THIRD_PARTY_NOTICES.md`
- Change: `web/boot.py`, `web/worker.js`, `web/router.js`, `web/index.html` (CSP), `web/build.py`, `web/check.js`
- Change: `app/db.py`, `app/lookup.py`, `app/brokers.py`, `app/jobs.py`, `app/funds_list.py`,
  `app/static/fund-lookup.js`, the fund form templates, `tests/test_local_mode.py`
- Change: `README.md`, `PRIVACY.md`, `CHANGELOG.md`, `.github/workflows/tests.yml`

## Steps

- [x] 1. **Relay.** Forwards only to the hosts in `sources.py`, port 443, and only for the
  app's own address. Logs nothing. Limits per visitor on connections, bytes and calls per
  minute. *Test:* `node --test` in `relay/`: other hosts, ports, raw IPs and other web
  origins are refused; limits hold; what the relay receives contains no fund number.
- [x] 2. **Phone side.** `web/net.js` `get(requests)`: HTTPS only, the same host list, a
  20 s limit, certificate checks on. *Test:* `web/check-net.mjs` with a fake source: a wrong
  certificate is refused, a dead relay gives an error and nothing hangs.
- [x] 3. **Feeding Python.** Python can't wait for the network on every phone browser, so every
  tap and every job is an attempt (`app/attempts.py`). `web/boot.py` swaps `sources._fetch` for
  one that reads answers already fetched and notes what is missing. A tap that needs a missing
  answer is undone completely (database and cookies) and attempted again once the worker has
  fetched it, so nothing is saved twice. At most 6 rounds and 20 s of network time for a tap (10
  and 100 s for a job); after that the missing answer is an ordinary source failure. A missing
  answer doesn't set off the backup source. Only when a relay is set at build time.
  *Test:* `tests/test_attempts.py`.
- [x] 4. **When.** After the first screen is up, once a day; only what failed is retried the
  next time the app opens. The TASE list and the track lists are separate attempts after it
  (TASE weekly, tracks every 30 days), and fund fees are skipped. *Test:* `web/check-prices.mjs`.
  Measured on slimpad: taps during the job wait about 0.1 s (0.4 s slowed four times); while the
  lists are read about 0.8 s, and about 4 s slowed four times, once a week.
- [x] 5. **Screens.** With prices on, the fund form, setup and broker files work as in the
  server version (number or ticker, units). Funds already typed by balance keep their
  balance and follow their price from that day. With no relay set at build time
  (`FD_RELAY_URL`), everything stays as it is today. Offline or on failure the last
  prices stay, with their date, and no error is shown.
  *Test:* `tests/test_local_mode.py` both ways, and Playwright.
- [x] 6. **Docs.** README (what works, how to run the relay), PRIVACY.md (what the relay
  and the sources see), CHANGELOG.
- [ ] 7. Full tests, code review and fixes, a preview over home Wi-Fi with the relay on the
  same computer, Playwright, PR.
  - [x] Full tests, and an independent review with everything it found fixed (`c70361f` to `bf72576`).
  - [x] Preview checked in a phone-sized browser against the real price sites: a US ticker, a
    TASE ETF and a mutual fund were found by number or ticker and saved.
  - [x] Mutual fund prices are in agorot, and `parse_maya_fund` read them as shekels, so a fund
    held by units showed 100 times too much, on the server version too. Divide by 100 there;
    correct the prices already in `market_data` once, in `db.init()` behind a settings key
    (7 digits starting with 5, except what the TASE list calls a stock or ETF); fix the tests
    that assume shekels; test that the correction runs once only.
    Source of the unit: the Israel Securities Authority guide says a fund launches at its face
    value, usually 1 shekel, and Maya's first price for a new fund is 100.0.
  - [x] All suites again, rebuild `web/dist`, and check fund 5112628 shows about 4.40 shekels a unit.
  - [ ] Open the PR. Merging waits for an OK after the preview.

## Open before customers use it

- Hosting (checked 2026-12-25). Vercel fits the app's own files (a commercial app needs its Pro
  plan). It doesn't fit the relay: Vercel Functions accept WebSockets, but Vercel's acceptable
  use policy bans proxies, and the relay is one. The relay needs another small host. Fly.io's
  policy doesn't list proxies among its banned uses, and its smallest always-on machine is
  $2.19 a month in the US. Not tried on either host yet.
- Free machines (checked 2026-12-25). Oracle's Always Free machines have no end date, and its
  agreement doesn't ban proxies, but Oracle may take back one that looks idle for 7 days
  (CPU, network and, on Arm, memory all under 20%), which a relay this small will. There is no
  SLA. AWS's free plan for new accounts ends after 6 months or when its credits run out.
  On a machine we run ourselves: only the relay's port open to everyone, key-only login,
  automatic security updates, the relay as an unprivileged user. Losing the relay only stops
  price updates; the last prices stay.
- All phones reach a source from the relay's one address. Yahoo or TASE may slow or block
  it when there are many users, or refuse a hosting company's address. Check from the
  chosen host before launch.
- Yahoo and TASE prices come from the addresses behind their websites. Their terms need
  checking before launch (see README, data sources).
