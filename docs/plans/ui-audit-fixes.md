# UI audit fixes

Goal: fix the visual, layout and interaction issues from the 2026-12-21 UI audit
(`/mnt/project-files/family-finance-ui-audit-20261221T200109-8a31.md`; issue numbers below
match it). CSS tokens only, no inline styles or scripts (strict CSP), no new dependencies,
both themes, English and Hebrew.

Out of scope here (already in `docs/plans/ux-audit-fixes.md` on `claude/ux-audit-fixes`):
goal statuses, the one retirement model, the goals what-if slider, the session amount step,
"Ours to use" and the liquidity bar.

## Steps

- [x] 1. **Critical 1, Net worth tax table on phones.** Below 640px each fund row becomes a
  stacked block: name on its own line, then Value, Gain/loss and After tax with `data-label`
  captions; Cost and Method hidden; the per-fund note becomes a 12px muted `.row-note` under
  the row. Test: `/networth` HTML has `data-label` on the cells. Check at 375px: no column
  cut off and no note narrower than the row.
- [x] 2. **Critical 2, treemap.** Move "Today's map" (and its bucket filter) from Overview
  to Funds, below the table. Overview keeps the hero, chart and goals. Tiles: label
  `clamp(12px,1.4vw,16px)`/600, two lines max with ellipsis, hidden when the tile is under
  64×48; always a sign and arrow in the text ("▼ 0.6%"); moves under ±0.25% use the neutral
  fill; darker `--down-1`/lighter `--up-1` steps so up and down differ in lightness too; 1px
  inner edge. Test: overview has no `.treemap`, `/funds` has it; a tile with −0.6% shows "▼".
- [x] 3. **Critical 3, What if? sliders.** `accent-color: var(--accent)`, 44px hit area,
  28px thumb (webkit and moz). Next to each money slider a number input kept in sync both
  ways (in `whatif.js`), the label formatted "₪4,000". Savings slider max = max(2× the plan,
  ₪5,000), step ₪100 kept for the number input but − / + buttons (44×44) step ₪500. Hide
  "Recalculate" when JS runs (`.js` class on `<html>` set by an existing static script; keep it for no-JS).
  Test: `/retirement` renders the number inputs; a GET with `monthly=4500` still works.
- [x] 4. **Major 4 and 9, headings and buttons.** `h2`: 15px/650 `var(--text)`; keep the
  12px muted look as `.eyebrow` and switch the labels that sit above a number to it. One
  button scale: `.primary`/`.secondary` min-height 44px, 15px/600, radius 10px; full width
  below 640px for a form's submit; real `:disabled` (opacity .45, not-allowed). Check pages
  at 375px and 1366px for anything that now looks wrong.
- [x] 5. **Major 5 and 6, Pension page and Overview hero.** Pension: visible `h1`; the hero
  uses `var(--card)` like Overview (both themes); bucket tabs get a right-edge fade mask and
  scroll the active tab into view. Overview hero: one change figure (since the last approved
  month; drop the second), "After tax · With pension" removed (they're on Net worth), each
  change chunk `white-space: nowrap`; the ₪ glyph `.cur` at .62em muted (in the `money`
  filter only where it's used for hero-size numbers, via a `hero` flag or a macro).
- [x] 6. **Major 7, calculator "Now vs target".** 100%-wide 8px bar with a 2px target tick
  and a text chip: "On target" / "+2.9 pts over" / "−3.1 pts under". No green text for state.
  Below 640px Target and Unit price stack under the fund name. Test: chip text for the three cases.
- [x] 7. **Major 8, tap targets.** Footer links/buttons, `details > summary`, fund-name links
  on Funds, session Exit: 44px minimum. All checkboxes 20×20 with `accent-color`.
- [x] 8. **Major 10, retirement chart.** 3–4 y-ticks via a nice-number step in `charts.py`,
  end-of-line labels "Strong ₪1.55M / Expected ₪1.17M / Cautious ₪886K" in place of the
  sentence legend. Light theme band: `fill: var(--accent); fill-opacity: .12` with 1px edges
  `stroke: var(--accent-2)` at .5. Test in `test_charts.py`: ticks count and labels present.
- [x] 9. **Polish 11–18.** No border on nested cards (24px gaps instead); Net worth total row
  bold 16px with a top rule; overview chart hint "Hover the chart…" on hover devices;
  long muted parentheticals moved to `.row-note`; Accounts row meta drops the ticker below
  400px; `th { white-space: nowrap }`; Calculator title "What to buy" with a one-line intro
  and the amount input first; light `--ctl: #7a838c`.
- [x] 10. Full suite, update STATUS.md if present, independent review, PR, preview on 8090. (Preview on 8090 not done; no STATUS.md.)
