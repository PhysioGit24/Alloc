# Price reliability

Goal: people see a price and its date, never a provider's name or error. By noon UTC,
98% of the prices in use have been fetched that day, averaged over 30 days. A price
counts as fetched when any provider answered with a usable one, so closed markets
don't count as failures.

## Where each kind of holding stands (checked 2026-12-24)

| Holding | First | Backup today | Backup after this |
|---|---|---|---|
| US stocks and ETFs | Yahoo | Twelve Data, with a key | same |
| TASE-listed stocks and ETFs | Maya | none | Yahoo, `IN.FF1` -> `IN-FF1.TA` |
| Israeli mutual funds (money market) | Maya | none | none: Yahoo returns 404 |

Yahoo returned a price for all 6 TASE-listed ETFs tested. It quotes agorot (`ILA`)
where Maya's rows are in ILS, so the backup divides by 100.

## Files

`app/sources.py`, `app/jobs.py`, `app/lookup.py`, `app/alerts.py`, `app/db.py`,
`app/main.py`, `app/i18n.py`, `app/templates/tracks.html`, `docker-compose.yml`,
`tests/`, `STATUS.md`

## Steps

- [x] 1. **Yahoo as Maya's backup.** When `fetch_maya` fails in `jobs.update_accounts`,
      find the English ticker in `fund_list.symbol_en`
      (`symbol` is the Hebrew one; the list is refreshed before the accounts), swap `.` for `-`, add `.TA`, fetch from Yahoo
      and store the rows under the same `maya` number in ILS. No ticker: fail as now.
      Test: Maya down gives the Yahoo price / 100; a mutual fund keeps its last price;
      a currency other than ILA or ILS is refused.
- [x] 2. **Refuse unit mix-ups.** Before storing, compare with stored prices on the same
      dates (or the nearest within 10 days; a newer price with none that near is compared
      with the latest). A ratio near 100 or 1/100 is an error: keep the old prices and retry.
      Test: a 100x series is refused; a 10:1 split is accepted.
- [x] 3. **Hourly retry.** The `prices` service runs hourly. The first run from 05:00 UTC
      does everything (a new install, or `--full`, at once); other runs fetch only prices with
      no success since the last full run, then refresh alerts and estimates, pushing nothing
      before 05:00. A changed estimate is appended; the newest of a day counts. Test: a second run fetches only what failed, and does
      nothing when all succeeded.
- [x] 4. **Measure.** New additive table `price_runs(day, fetched, total)`, updated by each
      run until noon UTC; a day whose first run is later records that run's count.
      `check-sources` prints the 30-day rate.
      Test: 15 of 16 is stored; a day with no run counts as 0.
- [x] 5. **Watch the updater.** The app process checks hourly, for two problems tracked
      separately: no run finished in 26 hours, or the rate is under 98% over at least 7 days.
      One push when a problem begins, none while it continues, re-armed when it clears;
      no names, amounts or provider names.
      Test: silent when healthy, one push when late, re-arms, retries a failed push.
- [x] 6. **Hide provider details.** Remove "Data sources" from the Tracks page. Reword the
      3-day alert to "<fund>'s price is from <date>", in English and Hebrew.
      Errors stay in the logs and `check-sources`. Test: no provider name or error
      text on any page or alert when a source fails.
- [ ] 7. Full test suite, Playwright on a preview, `STATUS.md`, review, PR.
- [ ] 8. After merging, with Eshed's OK: move the live app from its systemd timer to the
      `prices` service.

## Not included

- A third US provider: those holdings already have two.
- The official TASE Data Hub for mutual funds: its 2025 price list shows a free "Mutual
  Funds (Basic)" product, but its contents, terms and sign-up haven't been checked.
- Provider terms. Yahoo's, TASE's and Twelve Data's must be checked before publishing.
  Twelve Data's business pricing page says its free plan isn't licensed for commercial use.
