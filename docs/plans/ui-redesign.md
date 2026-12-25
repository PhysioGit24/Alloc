# UI redesign: Alloc Forest Editorial

Goal: restyle every page of the app to Eshed's approved mock (2026-12-25): a calm,
private-banking dark look with forest-charcoal surfaces, hairline borders, rounded cards,
emerald for growth, ochre-gold for liquidity. Same pages, same features, same words
except where noted. No new features.

## Decisions already made (Eshed, 2026-12-25)

- Colors: background #111714, emerald #3B9E70, ochre-gold #C6984C, text #E6EAE8.
  Cards #161E1A, raised #1B2520, hairlines #25302A, grey text #95A29B (6.9:1 on the background).
- No neon glow, heavy shadows, sparkles or decorative widgets.
- Fonts: Rubik for all Hebrew text, amounts included. English: Heebo for text, Frank Ruhl
  Libre (serif) for the big amounts. All self-hosted woff2 (strict CSP), OFL licences added.
- Banner on top of the app (as Eshed's banner photo): green A tile, "ALLOC" in spaced capitals,
  green dot and "Updated: <date>".
- Bars: rounded ends; liquidity pieces touch, each tucked under the one before with a thin
  dark seam. No empty tail: the pieces always add up to 100%.
- Line charts: amount axis on the left, soft green fill under the line.
- Overview liquidity rows get a one-line explanation and a percentage.

## Open, my calls unless Eshed says otherwise

- Light mode: keep it, with a light version of the same palette (cream-free, green-grey).
- Heading stays "When you can use it" (plainer than "Smart Allocation & Liquidity").
- Chart line stays straight between points (no curve smoothing: smoothing can invent highs and lows).

## Files

- `app/static/style.css`: tokens, remove the square-corner rule, restyle components.
- `app/static/fonts/`: rubik-hebrew/latin, frank-ruhl-latin woff2 + OFL texts.
- `app/templates/base.html`, `_nav.html`: banner on every page.
- `app/templates/overview.html`, `_ui.html` (meter), `_line_chart.html`, `app/charts.py`,
  `app/static/chart.js`: hero card, liquidity bar, meters, left axis.
- `app/i18n.py`: Hebrew for the new words ("Updated: {date}", liquidity explanations).
- Every other template only where a page needs its own fix after the review in step 6.
- `web/` (phone version screens): last, after the "Hebrew-first language choice at sign-in" PR merges.

Reference: `docs/plans/ui-redesign-mock.css` is the approved mock's override layer (over the
old style.css with the square-corner rule removed). Mock-only parts: inline-style bars and the
hand-moved chart axis.

## Steps

- [x] 1. Tokens and fonts: new dark and light palettes, Rubik and Frank Ruhl Libre, drop the
      square-corner rule. Test: suite passes; screenshot Overview en/he.
- [x] 2. Banner on every page: move the topbar into `base.html` with "Updated: {date}" (Hebrew
      string too), hide its wordmark on desktop where the sidebar shows it. Test: a route test
      that the banner and date render on Overview and one other page.
- [x] 3. Shared parts: cards, pill range picker, buttons, inputs, tabs, tables, tab bar, sidebar.
      Test: screenshots of Funds, Goals, Settings en/he, phone and desktop.
- [x] 4. Overview: rate tiles, hero card with chart, liquidity explanations and percentages.
      Test: route test for the percentages (they add to 100).
- [x] 5. Bars without inline styles (CSP): liquidity bar drawn as SVG pieces in percent units,
      longest first so each tucks under the one before; meters with rounded fill; mirrored in
      Hebrew. Test: unit test of the piece widths; screenshot en/he.
- [x] 6. Charts: amount axis on the left in `charts.py` and `_line_chart.html`, green fill shown,
      `chart.js` read-out still lines up. Other charts (bands, year bars, pies) take the new colors.
      Test: chart tests updated; drag the chart in Playwright and check the read-out date.
- [x] 7. Page-by-page pass over all 38 templates in English and Hebrew, phone and desktop,
      fixing whatever breaks (long fund names, wide tables, forms). Test: screenshot sheet.
- [ ] 8. Checks: UI/UX Pro Max pre-delivery checklist (contrast, focus, 44px targets, reduced
      motion), break-ui worst-case names and numbers, full test suite, code review.
- [x] 9. Phone version screens in `web/`, after the sign-in language PR merges.
- [ ] 10. PR, preview on slimpad for Eshed, merge after OK.
