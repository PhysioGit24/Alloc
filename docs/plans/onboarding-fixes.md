# Onboarding fixes

Goal: fix items 1-6 and 8 from the onboarding review of 2026-12-22 (Eshed's OK, same day).
Item 7 (invite the partner from inside the app) is out of scope.

Base: `claude/phase0-household` (PR 35, which already contains PR 34), so the session,
Overview and wording changes there don't conflict. If 34/35 change before merging, rebase.

Rules: smallest change that works (ponytail). Every new user-facing string gets a Hebrew
entry in `app/i18n.py`. Never word anything as advice. Tests go next to the feature
(`tests/test_web.py` for routes, the matching logic test file otherwise).

## Files to touch

`app/setup.py`, `app/templates/setup.html`, `app/brokers.py`, `app/templates/import_preview.html`,
`app/templates/overview.html`, `app/main.py` (overview, register), `app/alerts.py`,
`app/templates/_plan.html` / `app/calculator.py`, `app/templates/session.html`,
`app/static/fund-lookup.js` (only if it needs a hook), `app/i18n.py`, `app/templates/register*.html`,
`STATUS.md`, tests.

## Steps

- [x] 1. **Import inside setup.** When `setup.is_open(conn)` is true (draft open, not done), a confirmed
  broker import redirects to `/setup?step=funds` instead of Accounts. Overview shows a
  "Continue setup ›" banner linking to `/setup` while a draft exists and setup isn't done.
  Test: import with an open draft lands on setup step funds; Overview shows the banner, and not after finish.
- [x] 2. **Keep the typed split.** When `read_split` raises, the three typed numbers come back in the
  boxes with the error (store them in the draft or the redirect, whichever is smaller).
  Test: post 70/20/5, the page shows the error and the values 70, 20, 5.
- [x] 3. **Day-one wording.** "New household" = no approved session yet, or no price run yet (pick the one
  the code already tracks). While new: the alert says "Prices arrive overnight" for a fund with no
  price yet, instead of "No price found… check its number"; the Buy step hides the band and
  "within N years" lines. When fund targets don't add up to 100%, the note links to where targets are set.
  Test: fresh household shows the overnight wording and no band line; after a price exists the old wording returns.
- [x] 4. **Monthly split step.** Add a Continue button that submits the selected card, like the other steps.
  Rename "Suggested by your priority rules" to "Suggested for your goals" (Hebrew too).
  Test: the split step renders a Continue button; posting it moves to the next step.
- [x] 5. **Negative free cash in broker import.** If the computed cash is negative: untick it, set it to 0,
  show one line why ("The file starts after the account opened, so the cash can't be worked out."),
  and format the amount. Unticked fields aren't validated, so Save always works.
  Test: preview with negative cash shows it unticked at 0; confirming saves.
- [x] 6. **Fund name search in setup.** The setup funds form uses the same lookup as Add a fund
  (`fund-lookup.js` hooks/markup). Drop "add it once more and we'll keep it" for text that isn't a
  number or ticker; say to pick from the suggestions or type the number.
  Test: setup step funds renders the lookup hooks; a name like "S&P 500" is refused without the keep offer.
- [x] 7. **Small fixes (item 8).**
  a. No "Your {year} in review is ready" on a household with no data in that year.
  b. No "{month}'s session isn't approved yet" for a month before the household existed.
  c. A used, expired or unknown invite says so on load, with what to do: "Ask the person who
     invited you for a new link."
  d. The second person's first visit to Overview shows a one-time welcome line naming who set it up
     and the first thing to do.
  e. Hebrew fund names inside English text render in the right order (`<bdi>` where missing).
  f. Setup step 1: a short line by Continue says to tick "I understand" first.
  g. After "Skip setup", a visible way back (e.g. a link on Settings or Overview while nothing is entered).
  Test: one test each for a-d and g; e and f by a render check.
- [ ] 8. Full test run, update `STATUS.md` (what changed, test count), review, PR, preview.
  Done: full test run, changelog, independent review and its fixes. Open: PR, preview. The public repo has no `STATUS.md`, so changes are in `CHANGELOG.md`.

## How to test the whole thing

`.venv/bin/python -m pytest -q` from the worktree, then the LAN preview (preview-recipe) on an empty DB
to walk setup → import → Overview → first session in English and Hebrew.
