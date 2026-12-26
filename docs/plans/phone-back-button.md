# Back button in the phone version

**Goal:** Back (Android button or gesture, iPhone edge swipe) goes to the screen before, still unlocked,
instead of leaving Alloc.

**Why it leaves today:** `web/router.js` shows each screen by setting `frame.srcdoc`, which adds nothing to the browser's history.

## Design

- A screen opened by a link or a sent form adds one history entry holding **only a number**. The addresses stay in an
  array in memory (`visited`), so nothing private reaches the browser's history list.
- `go()` takes `{ method, body, type, opened }`. Only a tapped link and a sent form pass `opened: true`. The first screen, the
  daily price refresh and Back itself replace the current address. An answer with the address already shown adds no entry.
- `popstate`: first, an entry with no address (left from before a lock or reload) is passed over with another `back()`,
  never at entry 0. Then check the idle time, do nothing while locked or locking, close the Security screen if it is
  open, and load the remembered address with GET when it is not the one shown. A form is never sent again.
  While a save is on its way, Back or Forward is undone (a new entry for the screen shown, dropping the forward ones),
  so the history matches the screen whatever the save answers: a new screen, an error, a crash sentence or a download.
- A new entry also gives the current one this screen's address if it has none: the oldest kept after more than 50.
- A POST answered without a redirect (an error page) can't be opened again by its address: its entry remembers the screen the form was
  on. `web/boot.py` adds the final `method` to its answer so the router can tell.
- Security (`/security`) is a layer over the app: it does not open while a save is on its way. Otherwise opening it
  adds an entry and drops a screen still on its way, Back closes it, and its Close button closes it and goes back. The copy opened from the "couldn't open your data" banner has
  no entry and just closes. A lock that failed makes the current entry stand for the screen still shown.
- Lock or reload: the memory is gone but the browser keeps the entries. At start, go back to the first one (out of reach
  after more than about 50, which is why entries with no address are passed over), so Back on the
  lock screen leaves Alloc at once and never shows a screen.
  `router.js` makes the `#page` frame itself: a browser ties a frame written in the HTML to its history entries, and Firefox
  then keeps the screens in its saved session and puts one back behind the lock. A script's frame gets neither.
- `.back-link` on a fund page: when it names the screen the page was opened from (same path, any query; a saved form's
  entries of the same page are walked over), go back to that entry instead of adding one, or the next Back would reopen
  the fund. It looks no further than that screen. `swipe-back.js` clicks that link, so the swipe follows.
  A second tap on it does nothing.
- iPhone and iPad swipe back by themselves. There `swipe-back.js` does nothing **inside the phone version's frame**, so only
  one of the two goes back. The server version is never in a frame (`frame-ancestors 'none'`), so it stays the same.

## Files

`web/router.js`, `web/boot.py` (one key), `app/static/swipe-back.js` (one condition), `web/check-phone.mjs`, `CHANGELOG.md`

## Steps

- [x] 1. **Failing check** in `web/check-phone.mjs`, early in part 2 (right after the demo data restores), with real taps: Accounts, a
  fund, Back, and Accounts is shown with no unlock screen. Test: it fails on a build without the fix.
- [x] 2. **Fix** as designed. Test: step 1 passes.
- [x] 3. **The other cases**, in the same part of the check:
  - save a form, Back: nothing is saved twice; an error page after a form, Back: the form's screen
  - every `history.state` is a number or null, and the page's address never changes
  - fund, its back link, Back: not the fund again
  - Security, Back: closed, same screen; Security, Close, Back: the screen before
  - reload with several entries: the lock screen stays on Back, and no screen shows
  - the swipe: with an iPhone user agent it does nothing in the phone version; otherwise it goes back once
- [x] 4. **Other engines:** the same taps in Playwright's WebKit and Firefox, on the real build if it runs there, else on a small page
  with the same frame and history calls. Not added to CI.
- [x] 5. **Server version:** `web/check-server.mjs` passes, and the swipe still works there with an iPhone user agent.
- [x] 6. **All checks** on a fresh build: `check.js`, `check-phone.mjs`, `check-net.mjs`, `check-prices.mjs`, the test suite.
- [x] 7. Review, fixes, changelog.
- [ ] 8. One PR with the list to try on real phones, then that phone test. No merge, no deploy.
