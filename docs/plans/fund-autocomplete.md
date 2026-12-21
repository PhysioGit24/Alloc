# Fund autocomplete on the add-fund form

Goal: on the add-fund form, typing part of a fund's name (Hebrew or English), number or symbol opens a dropdown of matching TASE funds, ETFs and stocks; picking one puts its number in the box and runs the existing lookup.

## Decisions (Eshed, 2026-12-21)
- v1 covers TASE only (mutual funds, ETFs, foreign traded funds, stocks). Keren Hishtalmut / pension (Gemel-Net, Pensia-Net) later; no dropdown when the bucket is hishtalmut or pension.
- US tickers (VOO, QQQ) stay typed by hand; no dropdown source for them in v1.

## Findings
- Source: `https://api.tase.co.il/api/content/searchentities?lang=0` (Hebrew) and `lang=1` (English), header `referer: https://www.tase.co.il/` (same as `sources.TASE_HEADERS`). Free, no key, ~2 MB, ~11.5k rows `{Id, Name, Smb, ISIN, Type, SubTypeDesc, ...}`. Verified from slimpad 2026-12-21.
- Keep: `Type == 4` (mutual fund) -> kind `fund`; `Type == 1` and Hebrew `SubTypeDesc` starts with `קרן סל` or `קרן חוץ` -> `etf`; `== "מניות"` -> `stock`. Drop everything else (deleted 14/5, reports 15/16, bonds, indices, companies).
- TASE names have no spaces ("אינבסקו.חוץS&P500EW.UCITS"), so matching is on a normalised key: lowercase, every non-letter/digit removed (Hebrew letters kept). A query matches when each of its space-separated words, normalised, is a substring of the key. "s&p 500" -> words `sp`, `500` -> matches.
- The browser never calls TASE (CSP `connect-src 'self'`): the server stores the list and the page asks the server.
- `fund-lookup.js` runs the price lookup on every `input` (debounced). With names allowed in the box it must only do that for number/ticker-like text, or it will try "אינבסקו" as a Yahoo ticker.

## Files
- `app/sources.py`: `fetch_tase_list()` + pure `parse_tase_list(he, en)`.
- `app/db.py`: table `fund_list`.
- `app/funds_list.py` (new): `refresh(conn)`, `search(conn, q, limit=8)`, `normalise(text)`.
- `app/jobs.py`: refresh in `daily()`.
- `app/main.py`: `GET /funds/search`.
- `app/templates/_account_form.html`, `app/static/fund-lookup.js`, `app/static/style.css`, `app/i18n.py`.
- Tests: `tests/test_fund_search.py` (new), `tests/test_web.py`.

## Steps
- [x] 1. **Parse + store.** `sources.parse_tase_list(he: list, en: list) -> list[dict]` returns `{"number": Id, "name_he", "name_en", "symbol": Smb or "", "kind"}` for kept rows only (English name joined by `Id`, `""` if missing). `sources.fetch_tase_list() -> list[dict]` fetches both langs with `_get_json` and `TASE_HEADERS`, raises `SourceError` on failure. Schema: `fund_list(number TEXT PRIMARY KEY, name_he TEXT NOT NULL, name_en TEXT NOT NULL, symbol TEXT NOT NULL, kind TEXT NOT NULL, search TEXT NOT NULL)` (CREATE IF NOT EXISTS, additive). `funds_list.refresh(conn, rows=None) -> int`: rows default to `fetch_tase_list()`; replace the whole table in one `transaction` (skip and keep the old list if `rows` is empty); `search` = `normalise(name_he + name_en + number + symbol)`. Not audited (not a user change). Test with a small hand-written fixture of each Type: kept/dropped rows, kinds, English join, empty fetch keeps the old list.
- [x] 2. **Search.** `funds_list.search(conn, q: str, limit: int = 8) -> list[dict]` (`number, name_he, name_en, kind`): normalise each word of `q[:40]`; fewer than 2 normalised chars total -> `[]`; SQL `search LIKE ?` per word (escape `%`/`_`); order: number exact match first, then number prefix, then `kind` fund/etf before stock, then name. Tests: Hebrew partial, English with space and `&` ("s&p 500"), number prefix, case-insensitive English, 1 char -> `[]`, `%` in query doesn't match everything, limit.
- [x] 3. **Endpoint + refresh.** `GET /funds/search?q=` (logged in, like `/funds/lookup`) -> `JSONResponse(funds_list.search(...))`. If `fund_list` is empty, call `refresh` once first; a `SourceError` there logs to stderr and returns `[]` (form still works by hand). Add `refresh` to `jobs.daily()` after `update_accounts`, wrapped so a TASE failure prints and doesn't stop the job (record via `_status(conn, "tase_list", err)`). Add `/funds/search` to the "read by a script" path list next to `/funds/lookup` (`main.py` ~206) if that list is what lets fetch through. Tests in `test_web.py`: logged-out -> rejected like `/funds/lookup`; returns matches from a seeded table; empty table + failing fetch (monkeypatch) -> `[]`, 200. `test_daily_updates.py`: daily survives a failing `fetch_tase_list`.
- [x] 4. (Built as the listbox fallback: Chromium filters datalist options by typed text against value/label, so "s&p 500" would not show a numeric-valued option. Checked in Chromium 1.66 at 1280 and 390 px, English and Hebrew: names, arrows, Enter, Escape, click, blur.) **Dropdown.** Use a native `<datalist>` filled from `/funds/search`: input gets `list="fund-matches"`, `<datalist id="fund-matches">` in `_account_form.html`; label becomes "Fund name, number or ticker", placeholder "e.g. S&P 500, 1183441 or VOO"; drop `autocapitalize="characters"`. In `fund-lookup.js`: on `input`, debounce 200 ms, abort the previous request, fetch `/funds/search?q=`, replace the options (`value` = number, text = `name (kind)` in the page's language: `name_he` on a Hebrew page, `name_en` else, falling back to the other). Skip the search when the bucket is hishtalmut/pension. Run the existing price lookup on `input` only when the text matches `/^[0-9]{3,10}$|^[A-Za-z][A-Za-z0-9.\-]{0,11}$/`; picking an option sets a number, so `change`/`input` runs it. Hebrew strings in `i18n.py` for the new label, placeholder and kind words (fund/ETF/stock). Check in Chromium (Playwright, mobile and desktop width) that typing "אינבסקו" and "s&p 500" shows options, that options whose value (a number) doesn't contain the typed text are still shown, and that picking one fills the name. **If Chromium hides them, replace the datalist with a small `role="listbox"` under the input (arrow keys, Enter, Escape, click) and note it here.**
- [x] 5. CHANGELOG + STATUS (test count), full test run once.

## Aliases
`funds_list.ALIASES` adds old manager names (Psagot, Excellence) to a fund's search key when its current name has IBI, Phoenix, KSM or FNX.

## Not in v1
Gemel-Net/Pensia-Net names, US ticker search, the add-several and setup-wizard forms (they keep the number box; easy follow-up with the same endpoint).

## Preview note
`docker-compose.yml` binds `127.0.0.1:${FD_PORT:-8080}`; the live app may hold 8080, so preview on another free port with a LAN bind override.
