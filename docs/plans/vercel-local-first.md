# Private Vercel version (local-first, shared by partners and devices)

Goal: anyone can open the app from a web address. Their data lives encrypted on
their own devices, syncs between their phone, laptop and partner through a relay
that only sees ciphertext, and prices come from one public file that is the same
for everyone. The design is `vercel-local-first-design.md` (project files).

Decisions so far (Eshed, 2026-12-21):
- Build for sharing from the start, not one device. Multi-device is required:
  phone day to day, laptop for onboarding. The encrypted sync copy is also the backup.
- If every device is lost, the data is lost unless there's a backup or the recovery code.
- Google Play comes later.
- Times assume Claude writes the code; Eshed's reviews and phone testing set the pace.
- Work goes one phase at a time, and each phase gets its own OK before code.

## Phase 1: shared daily price feed (1 to 2 days)

Files: new `app/feed.py`, `app/jobs.py` (new `feed` command), `app/sources.py`
(bulk fetchers only where needed), new `.github/workflows/feed.yml`,
`tests/test_feed.py`, `README.md`, `STATUS.md`.

- [ ] 1. Check sources and terms. For each source, find out whether there is one
  bulk request for all prices: TASE/Maya (securities and mutual funds), Gemel-Net
  and Pensia-Net (data.gov.il, already bulk), BoI FX, CBS CPI, Yahoo. Read each
  one's terms on republishing. Output: a short table in this file showing source,
  bulk yes or no, requests per day, and whether republishing is allowed. **Stop here
  and show Eshed.** Any source we can't republish is dropped or stays as it is today.
- [ ] 2. `app/feed.py` `build(day) -> dict[name, rows]`: calls the existing fetchers
  for the full list (the TASE searchentities list, every Gemel/Pensia fund, FX, CPI,
  a fixed list of common foreign tickers). Writes `feed/<day>/{tase,gemel,fx,cpi,global}.json.gz`
  plus `feed/latest.json` (the day and file hashes). One failing source doesn't stop
  the others; it's listed in `latest.json`. Test: fake fetchers, check the files and that
  a failing source is reported.
- [ ] 3. `python -m app.jobs feed <out_dir>` command. Test: runs on fake fetchers.
- [ ] 4. GitHub Action `feed.yml`: daily cron, runs the command, publishes `feed/`
  to GitHub Pages (free, static, the same for everyone). It needs no secrets
  except an optional Twelve Data key. Test: a manual run, then fetch `latest.json`.
- [ ] 5. Self-hosted app reads the feed: in `jobs.daily`, take a price from the feed
  first and fall back to the direct source. Gated by `FD_FEED_URL` (off by default).
  Test: a feed with a price is used; a missing price falls back.
- [ ] 6. Docs (README, PRIVACY.md line on the feed, STATUS.md), full tests, review,
  PR, preview, merge after Eshed's OK.

## Phase 2: Pyodide spike (2 days, throwaway branch)

- [ ] 7. Plan in detail after phase 1. Run `logic` + `charts` + SQLite-wasm in a phone
  browser, measure first and repeat load on a mid-range Android. Under about 3 s
  repeat load means keep Python; otherwise port to TypeScript. Report to Eshed.

## Phase 3: local app with encrypted storage (1 to 2 weeks)

- [ ] 8. Plan in detail after the spike: local SQLite in OPFS, data key wrapped by
  passkey PRF or passphrase, 24-word recovery code, encrypted backup file,
  setup warning about loss.

## Phase 4: sync between devices and partners (about 1 week)

- [ ] 9. Plan in detail after phase 3: blind relay on Vercel (ciphertext only, random
  household ID, no accounts), QR pairing for a new device or partner, append-only
  records merge as a union, latest edit wins for accounts, goals and settings.
  Restoring from the relay with the recovery code is the backup.

## Phase 5: hardening and release

- [ ] 10. Signed, tagged deploys from a GitHub Action only, provenance, CSP review,
  privacy notice, an independent crypto review. Google Play later.
