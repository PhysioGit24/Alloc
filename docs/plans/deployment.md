# Put Alloc online

**Goal:** anyone in Israel can open the phone version (`web/`) at a public address, free, with prices
that update through a hosted relay (`relay/`). The self-hosted server stays private, on each
household's own machine: it is reviewed here, but not hosted for anyone.

**Status:** plan only. Nothing here is deployed or built yet.

## Decisions (2026-12-26)

| Topic | Decision |
|---|---|
| Prices | A small invited test with prices on. Data rights are settled before the public launch |
| Hosting | App files on Cloudflare, relay on Fly.io in Frankfurt |
| Monitoring | Hosts' dashboards and a check that asks for one fixed public price. Phones report nothing |
| Audience | Israel, free |

**The owner still has to choose:** the domain, the legal name on the legal pages, and a public contact address.

## How it fits together

```
phone browser ── app files ──> Cloudflare (static files, sees IP address and time)
     │
     └── wss:// ──> relay on Fly.io ── still encrypted ──> Yahoo, TASE, Bank of Israel, CBS, data.gov.il
                    (sees IP address, price site, amount of data; not which funds)
```

The household's data never leaves the phone, except in a backup file the person makes.

## Hosting, checked 2026-12-26

| Option | For | Price | Terms and limits |
|---|---|---|---|
| **Cloudflare static assets** (chosen) | App files | [Requests are free and unlimited](https://developers.cloudflare.com/workers/static-assets/billing-and-limitations/) | [25 MiB a file](https://developers.cloudflare.com/workers/platform/limits/); ours is 9.6 MB at most. [Custom headers](https://developers.cloudflare.com/workers/static-assets/headers/) work. No ban on commercial use found, and no clear permission either |
| Vercel Pro | App files | [$20 a month](https://vercel.com/pricing) | The free plan is [for non-commercial use](https://vercel.com/terms) |
| **Fly.io, 256 MB, Frankfurt** (chosen) | Relay | [$2.53 a month, plus $0.02 a GB](https://fly.io/pricing.md) | Its [acceptable use policy](https://fly.io/legal/acceptable-use-policy/) bans proxying spam and doesn't name other proxies |
| Oracle Always Free | Relay | Free | [May take back a machine that looks idle](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm), which this relay would |
| Cloudflare or Vercel | Relay | – | Ruled out: [Cloudflare](https://www.cloudflare.com/terms/) and [Vercel](https://vercel.com/legal/acceptable-use-policy) both have terms against proxy services |

Cloudflare's agreement changes on 2027-01-15. Read the new one before launch. The relay's address must
not go through Cloudflare's proxy: use a DNS-only record.

## Launch steps

- [ ] 1. **Address.** Buy a domain. The app gets `app.<domain>` and the relay `relay.<domain>`.
  Saved data and passkeys belong to the exact address, so `app.<domain>` can never change after the
  first tester. Turn on auto-renewal, registrar lock and two-step sign-in.
  *Test:* a phone set up at the address still opens after a new release.
- [ ] 2. **Relay memory.** `relay/server.mjs` allows 200 connections of up to 30 MB each, far more than
  a 256 MB machine holds (see its `shortcut:` comment). Pause the source when the phone reads slowly,
  or lower the limits. *Test:* in a container limited to 256 MB, 200 slow readers don't stop the relay,
  and a normal phone still gets its prices.
- [ ] 3. **Relay on Fly.io.** One always-on machine, a container that isn't root, `HOST=0.0.0.0`,
  `RELAY_ORIGINS=https://app.<domain>`, `RELAY_IP_HEADER=fly-client-ip`, automatic certificate.
  Needs a relay `Dockerfile` and a `fly.toml`.
  Fly's docs don't say it overwrites a `Fly-Client-IP` header sent by a visitor, so prove it.
  *Test:* another origin, host, port or a raw IP address is refused; a forged address header doesn't
  escape the visitor limits; each price site answers from Frankfurt; no address appears in the logs.
- [ ] 4. **App files on Cloudflare.** Build with `FD_RELAY_URL=wss://relay.<domain>`. Upload only the files
  the service worker lists, plus `sw.js`: not the wheels or `python_stdlib.zip`. Serve at the root of
  the address, because the app's pages link to `/static/`. Add the headers below. Needs a `wrangler` config.
  - **Blocks the launch:** by default Cloudflare [redirects `.html` addresses](https://developers.cloudflare.com/workers/static-assets/routing/advanced/html-handling/).
    `sw.js` would store the redirects, and a browser refuses to open a page from one. Try
    `html_handling = "none"`, and check that `/` still opens. If not, store clean copies in `sw.js`.
  - Keep the headers file out of the service worker's list: Cloudflare doesn't serve it, so the install would fail.
  - A phone keeps the headers it saved with each file. After changing only a header, change an app file too,
    so `VERSION` changes and phones fetch everything again.

  *Test:* `web/check.js` runs only against a local copy, so on the hosted one do this by hand, with the
  browser console open: first open, reload, reopen with no network, unlock, the legal pages, prices.
  No CSP errors, and `curl -I` shows every header on `/`, `/unlock.html`, `/worker.js` and `/sw.js`.
- [ ] 5. **Releases.** Protect `main`: pull request and passing checks required, no force push.
  Publish from GitHub Actions with a token that can only deploy this site, after an approval.
  Build once: the files that were reviewed are the files that get published. Record their checksums,
  the commit and the `VERSION` in `sw.js`. (Two builds of the same code differ, because zip files hold the time.)
  *Test:* a failing check stops a release; the published files match the recorded checksums.
- [ ] 6. **Updates and rollback.** A phone keeps its cached version until every Alloc screen is closed.
  Roll back by publishing the older build again; `sw.js` then differs, so phones take it.
  Database changes only add, so older code must open newer data.
  *Test:* old, new, old again with the same saved data, on a real phone. Time how long it takes to
  reach a phone that stays open.
- [ ] 7. **Real phones.** iPhone Safari first, then Android Chrome, then an older phone (floor: iOS 16.4,
  Chrome 112, Firefox 114). First open with an empty cache, Home Screen, passphrase, passkey, prices,
  airplane mode, backup, restore on another phone, update, lock after 15 minutes, Hebrew.
  *Test:* a written pass or fail for each line on each phone.
- [ ] 8. **Reviews 1 to 4** below, then fixes.
- [ ] 9. **Legal pages final.** *Test:* this prints nothing:
  `grep -rnE '\[(LAWYER|LEGAL NAME|CONTACT|DOMAIN|DATE)|Draft, not|טיוטה' app/static/legal`.
  Remove "draft" from `PRIVACY.md` and `README.md` too
- [ ] 10. **Review 5** on the exact build to be published.
- [ ] 11. **Invited test.** A few couples, told that prices may stop. *Done when:* two weeks with no lost data
  and no open serious problem.
- [ ] 12. **Data rights.** Yahoo's [terms](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html) list
  automated collection as prohibited, and TASE's terms could not be read. Before the public launch: get permission,
  pay for a source, or launch with prices off. An invited test doesn't remove this risk.
- [ ] 13. **Public launch.**

### Response headers for the app files

| Header | Value |
|---|---|
| Content-Security-Policy | `default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self'; img-src 'self' data:; connect-src 'self' wss://relay.<domain>; frame-ancestors 'self'; base-uri 'none'; form-action 'self'` |
| X-Frame-Options | `SAMEORIGIN` |
| Strict-Transport-Security | `max-age=31536000` |
| X-Content-Type-Options | `nosniff` |
| Referrer-Policy | `same-origin` |
| Permissions-Policy | `camera=(), microphone=(), geolocation=()` |
| Cross-Origin-Opener-Policy | `same-origin` |
| Cache-Control for `sw.js` and `.html` | `no-cache` |

Framing must allow the app's own address: `web/router.js` shows the unlock screen and every page in a
frame, so `DENY` or `frame-ancestors 'none'` would leave a blank app. The self-hosted server keeps `DENY`.

### Settings

| Where | Name | Value |
|---|---|---|
| Phone build | `FD_RELAY_URL` | `wss://relay.<domain>`. Public: it ends up in the built files |
| Relay | `RELAY_ORIGINS` | `https://app.<domain>` |
| Relay | `RELAY_IP_HEADER` | `fly-client-ip` |
| Relay | `HOST`, `PORT` | `0.0.0.0` and Fly's internal port |
| GitHub | Cloudflare and Fly deploy tokens | Secret, one per service, smallest rights, renewed yearly |

The public service uses no `FD_SECRET_KEY`, `FD_TWELVEDATA_KEY`, RiseUp code or ntfy token. Those belong to
self-hosted servers. `web/boot.py` makes a new random signing key each time the app opens.

## Reviews

Each review runs on its own branch. Serious means: data can be read, changed or lost by the wrong
person, or the app can't be used.

### Review 1: security

- **Goal:** nobody but the household can read or change its data, and our hosting can't be abused.
- **Covers:** `app/`, `web/`, `relay/`, the container, `deploy/`, `.github/`, and the hosted headers.
- **Tools:** `/security-review`, CodeQL, `pip-audit` and `npm audit`, a secret scanner over the full git history
  (gitleaks or trufflehog), Playwright, and hand-made requests with `curl` and a small WebSocket script.
- **Done when:** every row below has a recorded result, each fix has a test that fails without it, and
  no serious problem is open.

Who already covers each row is in [security-coverage.md](../security-coverage.md).

| Area | Exact checks |
|---|---|
| Sign-in (server) | A challenge works once and expires. Origin, address and user verification are enforced. An invite, new-device or recovery link works once, expires, and is void after a passkey is removed. The user limit holds when two people register together |
| Passwords | None exist on the server. If ever added: Argon2id, at least 12 characters, a check against leaked passwords, the same rate limits, and a reset that ends every session |
| Phone encryption | 600,000 PBKDF2 rounds, a new salt for each passphrase, a new nonce for each save, and the data key can't be exported to the worker. A changed file is refused. Ten characters is the only passphrase rule: decide if common ones should be refused |
| Someone holding the phone | Locked: only encrypted data and the settings in browser storage are readable. Clearing the wrong-try count gives no faster guessing than the file itself. Unlocked: locks after 15 minutes; test the app in the background and after the phone sleeps |
| Backup file | Nothing readable inside. A doctored file can't freeze the app, change the key or replace good data when restoring fails |
| Secrets | Scan the full history, the built phone files and every layer of the container image for keys, home addresses and personal data. Test that no error page or log shows `FD_SECRET_KEY`, `FD_TWELVEDATA_KEY` (it is part of a request address), the RiseUp code or the ntfy token |
| Sessions | The cookie is `__Host-`, Secure, HttpOnly and SameSite=Strict. A session ends after 12 hours. After signing out, or removing that passkey, the old cookie is refused |
| Access | List every route from the app itself; each one without a session redirects or refuses, except a written list of public ones. Passkey, invite and RiseUp changes need a sign-in from the last 5 minutes. `FD_LOCAL=1` can't start on a server |
| Rate limits | Sign-in and registration: 10 failures from one address and 30 in all in 15 minutes. Confirm the server sees each visitor's own address in every setup the README describes. Measure fund lookup and uploads by a signed-in person. Relay: connections, calls and bytes for each visitor, including IPv6 |
| Relay abuse | Only the hosts in `relay/hosts.mjs`, port 443, and our origin. Refuse UDP, raw and private addresses, other protocol modes and paths. Note: a script can fake its origin, so the host list and limits are the real protection |
| CSRF, CORS, WebSocket | Every change with a missing or foreign `Origin` is refused. No CORS header appears anywhere. An unknown `Host` is refused |
| Database | Every query with text built in Python is read by hand. Files belong to the app user only. A failure in the middle of a save leaves nothing half-saved. Locked months, balances and the activity log refuse changes. An old database opens in new code |
| Input and XSS | Script text in names, notes, file names, broker files and price answers is shown as text, in the pages, the charts and the JSON inside pages. Refuse too-large, negative, NaN and infinite numbers |
| Broker files | Over 5 MB, a member over 20 MB, many members that add up, a bad zip, deeply nested or entity-filled XML, and a wrong file type. Each is refused with a clear message and bounded memory |
| Headers | Every header on every kind of answer: page, error, static file, `sw.js`, and the hosted copy |
| Supply chain | Every download is pinned and checksummed. Actions are pinned to commits with the smallest rights. The reviewed files are the published files. Only the owner can publish. Two-step sign-in on GitHub, Cloudflare, Fly.io, the registrar and email |
| Monitoring | Failed sign-ins, passkey changes and approvals are logged, with no amounts or raw addresses. Decide if account and goal names, logged today, should go. Access logs are off in every way of starting the app |
| Backups | Restore a restic backup to an empty machine and sign in. Restore a phone backup on another phone. Write down how long each took |

### Review 2: code

- **Goal:** less code, the same behavior.
- **Covers:** every module and feature. Start with `app/main.py` (1,920 lines, every page in one function),
  `app/i18n.py`, `app/brokers.py`, `app/logic.py` and `app/sources.py`; then templates, scripts, `web/`, `relay/`, tests and `deploy/`.
- **Checks:** duplicated logic, dead routes, templates, styles and translations; settings nobody uses;
  packages nothing imports; rules written twice (`whatif.js` repeats `projection.future_value`);
  tests that check nothing; plans in `docs/plans/` that are finished or stale.
- **Tools:** `/ponytail:ponytail-audit` for the whole repo, `/code-review` for each area, `/simplify` for the
  fixes, and `ruff` and `vulture` run once without adding them to the project.
- **Done when:** every feature in the README was read, each finding is fixed or refused with a reason,
  the line count before and after is recorded, and all tests pass.

### Review 3: performance

- **Goal:** quick on an ordinary phone, and steady for many phones.
- **Tools:** Playwright with a slow network and CPU, a load script for the relay, and real phones.
- **Done when:** each limit below is met, or the owner accepts the miss.

| Measure | Limit | Known so far |
|---|---|---|
| First open, 9 Mbps | 20 s | 14 s, emulated, before prices were added |
| Later open, real phone | 4 s | 2.7 s Android, 1.6 s iPhone |
| Tap | 0.5 s | 0.04 to 0.16 s Android |
| Tap while the weekly list is read | 1 s | About 0.8 s; about 4 s on a phone four times slower |
| Relay with 200 connections | Stays under 200 MB | Not measured |
| Server page | 0.2 s | 3 to 30 ms |
| Ten years of data | Same limits | Not measured |

### Review 4: ease of use and edge cases

- **Goal:** a new couple finishes setup and a month without help, and nothing bad loses data.
- **Tools:** Playwright at 320, 390 and 1280 pixels in both languages, axe for accessibility, a keyboard-only
  pass, VoiceOver and TalkBack, real phones, and one couple who has never seen Alloc.
- **Done when:** every row has the expected result in both languages, axe finds no serious problem, and a
  native reader has approved the Hebrew. Includes: contents links on the legal pages move keyboard focus, not only the view.

| Situation | Expected |
|---|---|
| No network, or it drops while saving | The app opens and saves; the last prices show with their date |
| Relay down, or a price site blocks us | Same. No error, no waiting beyond 20 s on a tap |
| Interrupted first download | A clear message, and a second try works |
| Nothing entered yet | Every page says what to do next |
| Storage full, or a save fails | A banner stays, with a backup offer. Locking doesn't throw the change away |
| Browser data cleared | The start screen offers to restore a backup |
| Forgotten passphrase | A plain message that only a passkey or a backup with a known passphrase helps |
| Backup: wrong passphrase, wrong or damaged file | Refused; what was there stays |
| Two open tabs | The second one waits and says why |
| Old or unsupported browser, private window | The update page, or a warning before anything is typed |
| Double tap, or resending a form | Saved once |
| Hebrew and English mixed with numbers | Correct order, signs and dates |
| 320 pixels wide, 200% text, dark and light | Nothing cut off or overlapping |
| iPhone not on the Home Screen | A warning that data can be deleted after 7 days |

### Review 5: final audit

- **Goal:** the exact files being published are safe.
- **Covers:** everything changed since review 1, the hosted app and relay, account settings, and the legal pages
  against the code.
- **Tools:** `/security-review` on the release commit, the security-guidance plugin (not installed today),
  a repeat of review 1's attack tests against the hosted addresses, and a header scanner.
  `/code-review ultra` is an optional paid extra that only the owner can start.
- **Done when:** no serious problem is open, the published checksums match, and the owner says go.

## After each review

1. Run every suite:
   ```bash
   python -m pytest
   (cd relay && npm ci && node --test)
   python web/build.py && (cd web && npm ci && npx playwright install chromium)
   node web/check-net.mjs && node web/check-prices.mjs && node web/check.js
   ```
   `web/check.js` covers the phone version only. **The server has no browser test today:** passkey sign-in,
   invite, recovery, sign-out, the monthly session by two people, and the RiseUp screens are tested
   without a browser. Review 1 adds one Playwright test for them, using Chromium's virtual passkey.
2. Write `docs/reviews/<date>-<name>.md` with four headings: **Checked**, **Changed**, **Decisions for you**,
   **Steps only you can do** (GitHub, Cloudflare, Fly.io, domain).
3. The repo is public. The report never describes an unfixed security problem, real household data or
   anyone's home server. The owner gets those privately, or in a private GitHub security advisory.

## Monitoring (design only)

### For a household, on its own server

Extends the Activity log page (`/audit`). No new page and no new table except the daily totals.

| Shows | From |
|---|---|
| Failed sign-ins and registrations, by day | `audit_log` (`login_failed`, `register_failed`) |
| Sensitive actions: passkeys, invites, recovery, RiseUp, approvals | `audit_log`, as a filter |
| Many failures in a short time | `audit_log`, with the limits already in `app/auth.py` |
| Blocked requests: wrong origin, wrong host, no session | New daily totals. Not one row each: `audit_log` can't be deleted, so an attacker could fill the disk |
| Price updates: last run, share fetched, sources that fail | `price_runs`, `source_status`, `last_run_at` |
| Open warnings | `alerts` |
| Unexpected errors: time and page, no content | New daily totals |

**Protection:** the normal passkey sign-in. Both members see it, like everything else; there is no admin role.
It is read-only and shows no amounts or addresses. The log already names
some accounts and goals (for example when one is saved); the new totals must not.

### For the public service, seen only by the owner

| Shows | From |
|---|---|
| Is the app up, is the relay up | An outside uptime check of `app.<domain>` and the relay's port |
| Relay load, memory, restarts, traffic | Fly.io's dashboard |
| App requests and errors, totals | Cloudflare's dashboard |
| Refused connections and failed connections to a price site | Totals counted in the relay's memory and printed once an hour, with no address. This changes "writes nothing to a log" in `PRIVACY.md` and the comment in `relay/server.mjs`: update both with it |
| A price site blocks us | A scheduled job that asks each site through the relay for one fixed public item |

The relay can't see that a price site refused a request: that answer is encrypted. Only the scheduled job can.

**Protection:** the hosts' own sign-in with two steps. No page of ours, so nothing new to attack.
Build our own only if these prove too little.

**Privacy:** PRIVACY.md promises no analytics, telemetry or error reporting. That stays true: phones send
nothing for monitoring, and Cloudflare Web Analytics stays off.

## Also needed before launch

- [ ] **Landing page** on `<domain>`: what it is, who it's for, privacy in three lines, screenshots with demo data. Hebrew first.
- [ ] **Search and sharing:** title, description, `lang`, link preview image, canonical address, `hreflang`, `robots.txt` and a site map for the landing page. Nothing asks search engines to skip the app today: add `X-Robots-Tag: noindex` to `app.<domain>`'s headers.
- [ ] **Manifest and icons:** add `id`, `lang`, `dir` and a description to `web/manifest.webmanifest`; check the icon on iPhone and Android.
- [ ] **Error pages:** a Hebrew and English page for unknown addresses on Cloudflare, and for a failed first load.
- [ ] **Domain email:** a contact address that works, with SPF, DKIM and DMARC.
- [ ] **Security contact:** `/.well-known/security.txt` pointing to the private report form. First add `web/`, `relay/` and the hosted addresses to the scope in `SECURITY.md`, and say what testing is allowed on them.
- [ ] **Deleting data:** the phone version has no "delete everything" button; people must clear the browser's data. Decide whether to add one.
- [ ] **Accessibility:** results of review 4 go into the statement. Israeli rules ask for [Standard 5568 at level AA](https://he.wikisource.org/wiki/תקנות_שוויון_זכויות_לאנשים_עם_מוגבלות_(התאמות_נגישות_לשירות)). A lawyer checks if the small-business exemption applies: sources give different turnover limits.
- [ ] **Supported browsers** on the landing page and `update.html`.
- [ ] **Licences:** a link to the source of the exact version that is running (AGPL section 13), and the notices in `THIRD_PARTY_NOTICES.md`, reachable from the app.
- [ ] **RiseUp:** not in the phone version. Its terms must be read again before that changes. Don't suggest a partnership.
- [ ] **When something goes wrong:** one page on how to take the app or relay offline, publish a fix, tell users, and check the duty to report a serious security incident.
- [ ] **Costs:** a spending alert on Fly.io.
- [ ] **Analytics:** none.
