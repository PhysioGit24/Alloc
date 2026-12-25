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

**Not in this plan:** where the relay and the app are hosted, sync between phones, RiseUp,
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
- [ ] 3. **Feeding Python.** Python can't wait for the network on every phone browser, so
  `web/boot.py` swaps `sources._fetch` for one that reads answers already fetched and
  notes what is missing. The worker fetches the missing ones together and runs it again.
  - A GET (looking up a fund) is run again until nothing is missing, at most 6 rounds.
  - A POST is never run twice, so nothing is saved twice. It uses what the lookup already
    fetched; anything still missing comes with the next price update.
  - The daily job is rehearsed on a copy of the database, then run once on the real one.
  - A missing answer must not set off the backup source.
  *Test:* pytest for the swap (rounds, no double save, the copy leaves no trace).
- [ ] 4. **When.** After the first screen is up, once a day; only what failed is retried the
  next time the app opens. The TASE list and the track lists refresh weekly, and fund fees
  are skipped. *Test:* `check.js`: a second open on the same day makes no calls; taps wait less
  than 1 s with the processor slowed four times.
- [ ] 5. **Screens.** With prices on, the fund form, setup and broker files work as in the
  server version (number or ticker, units). Funds already typed by balance keep their
  balance and follow their price from that day. With no relay set at build time
  (`FD_RELAY_URL`), everything stays as it is today. Offline or on failure the last
  prices stay, with their date, and no error is shown.
  *Test:* `tests/test_local_mode.py` both ways, and Playwright.
- [ ] 6. **Docs.** README (what works, how to run the relay), PRIVACY.md (what the relay
  and the sources see), CHANGELOG.
- [ ] 7. Full tests, code review and fixes, a preview over home Wi-Fi with the relay on the
  same computer, Playwright, PR.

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
