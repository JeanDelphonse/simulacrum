# Home hero: mascot under the white page — report

Branch `feat/home-mascot-lift`, from master `094bb42` (Home v2). Not pushed. Brief: `docs/CLAUDE_CODE_PROMPT_Home_Mascot_Update.md`.

## What changed

Only the hero changed: the mascot layers, the headline and subheadline markup, and their CSS. The menu bar, sub-menu bar, footer, every other section, the copy, prices, links and the mascot anywhere else on the site are untouched. The menu, sub-menu and footer snapshot tests still pass.

| § | Brief | Done |
|---|---|---|
| 1 | Layering | The mascot layers sit in one `.mascot-stage` at `z-index: 0`. The hero content wrapper (`.hm-hero-grid`) is `position: relative; z-index: 1` (it was 3, above the old over-the-text mascot). The hero was already `position: relative; overflow: hidden` (`.has-mascot-bg`). Position unchanged: between the end of the headline and the plan card's left edge. |
| 2 | Mascot whitened | The old 13% print, the lift copy, its shadow and the `mbLift`/`mbShadow` keyframes are removed. It reuses the existing SVG macro (`partials/_mascot_svg.html`, one copy, not redrawn) with `filter: grayscale(1) contrast(.14) brightness(1.85)`. The wrapper runs `ml-emerge` with the exact values from the brief. |
| 3 | Veil | `.mascot-veil`, 420 × 440, centred on the mascot, with the brief's gradient and `ml-veil` keyframes. |
| 4 | Sheet | `.mascot-sheet`, a 560px circle centred on the mascot, with the brief's gradient and `ml-sheet` keyframes. |
| 5 | Words ride the bulge | Each H1 word is a `<span class="warp" style="--k;--d">` with the brief's values. The subheadline is `warp` with `--k .3; --d 1`, origin `100% 0`. The `ml-warp` keyframes use the brief's formulas. Under 900px a `--ml-ks: .5` multiplier halves every `--k`. |
| 6 | Timing | All four share `--ml-loop: 5s` (ease-in-out, infinite), with the same stops: flat until 60%, peak at 78%, settled by 90%. CSS only; there was no JS hook. A reduced-motion rule stops all four. |

Already in place, so kept:
- the hero's `position: relative; overflow: hidden`;
- the mascot position;
- the mascot SVG macro;
- the blink and wave hooks being switched off in the hero.

No random body-colour behaviour exists on the site (nothing in the JS or CSS), so there was nothing to disable. A comment in `mascot_bg.css` says to keep any future one out of the hero.

### Headline from a map

The headline was hardcoded in the template. It now lives in `home_page.HEADLINE`, and the template builds the spans from `home_page.WARP`, a map from word to (k, d). A word not in the map gets `WARP_DEFAULT` (0.2, -1), so changing the copy can't break the page.

The `<h1>` carries `aria-label` with the full headline, so screen readers hear one phrase rather than ten separate words. Its text content is unchanged (tested). There is one `<h1>`, and the SEO tags are unchanged. There are no analytics events on the hero.

### Tuning

All sizes and timing are custom properties at the top of `css/mascot_bg.css`:
- `--ml-loop`, `--ml-ease`;
- `--ml-sheet`, `--ml-veil-w`, `--ml-veil-h`;
- `--ml-ks`.

The keyframe values are exactly the brief's.

### Values I adjusted

- **Under 640px**, the sheet shrinks to 320px and the veil to 240 × 250. At full size they'd be wider than the phone (390px) and would wash out the whole hero instead of bulging around a 110px mascot.
- **The subheadline** stays `display: block`, so `transform-origin: 100% 0` (its right edge) works as briefed. A paragraph can't be inline-block without changing its layout.

## Tests

| Suite | Result |
|---|---|
| `test_home_v2.py` | 68 / 68 |
| `test_mascot.py` | 23 / 23 |
| `test_home_rewrite.py` | 94 / 94 |
| `test_site_pricing`, `test_startup_directory`, `test_transition_page`, `test_public_listings`, `test_site_nav` | 36, 40, 30, 20, 60, all passing |

What `test_home_v2.py` checks:
- one `<h1>`, whose text content equals `HEADLINE`, with the `aria-label`;
- every word wrapped, with the map's `--k` and `--d`;
- a changed headline still renders word for word;
- the subheadline is a `warp`, with its text unchanged;
- the stage is `aria-hidden`, with sheet, mascot and veil in that order;
- `pointer-events: none` on the stage and every layer;
- z-index 0 for the layers and 1 for the content;
- one shared 5s loop;
- the peak values;
- the whitening filter;
- the reduced-motion rule;
- the halved `--k` under 900px;
- the menu, sub-menu and footer byte-identical to the snapshots.

`test_mascot.py` and `test_home_rewrite.py` were updated from the old lift-off to the new structure.

## Quality checks

All captures are in `.ds_tmp/home/mlift/` (not committed).

- **Loop recordings:**
  - `loop_1440.webm` and `loop_390.webm`: one full 5s loop each.
  - `rest_*`, `peak_*` and `settle_*`: frames at 1.0s, 3.9s (78%) and 4.5s (90%), taken by seeking the CSS animations.
  - `cmp_1440.png` and `cmp_390.png`: rest and peak side by side.
- **Measured at each frame** (computed styles, 1440):

| Frame | Mascot opacity | Mascot lift | Veil | Sheet | "before" |
|---|---|---|---|---|---|
| Rest | 0.9 | 0 | 1 | 0.2, scale .9 | still |
| Peak | **0.68** (a shade more transparent) | -14px, scale 1.025 | 0.55 | 1, scale 1.07, -10px, skewed | -9px, scale 1.045, tilted, shadow |
| Settle | 0.82 | -3px | 0.85 | 0.5 | -2px |

  At 390, "before" peaks at -4.5px (the halved `--k`).
- **What the frames show:** at rest the mascot is a faint white shape behind the text. At the peak the ring around it bulges and shifts, the nearby words rise and tilt, and the text stays readable. Then it all settles flat.
- **Clicks:** `elementFromPoint` on a grid over the mascot area and 180px around it never hits a mascot layer (0 of 1760 points at 1440, 0 of 1088 at 390).
- **Reduced motion:** 0 running animations, and everything sits at the rest frame (`reduced_1440.png`).
- **Contrast (axe, at the peak frame):** only the accepted logo "SI". No console errors.
- **CLS:** 0 before and after at every width. The animations use transform, opacity and filter only, plus text-shadow on the words.
- **LCP**, same Playwright harness, local render:

| Width | Before (6 runs, median) | After (6 runs, median) |
|---|---|---|
| 1440 | 2176 ms | 2174 ms |
| 768 | 284 ms | 360 ms |
| 390 | 288 ms | 322 ms |

  Between separate runs, mobile LCP comes out 40–70ms later after the change. The LCP element is the subheadline both times. To find the cause, I switched each layer off in turn within one browser process at 390 (4 loads each): sheet, veil, filters, the word ride, and the whole stage. Every variant scores 236–260ms, the same as the full effect (252–256ms). So the effect costs at most about 10ms locally; the rest of the gap is noise between processes in this harness. Run Lighthouse on the live page after deploy to confirm. It can't run here without a local server.

## To review

- Watch `loop_1440.webm` and `loop_390.webm`.
- The two values adjusted under 640px (above).
