# Home page v2: report

Branch `feat/home-v2` (from master `8a83ae2`). Not pushed. Plan and decisions: `HOME_V2_PLAN.md`. Legal items: `COUNSEL_REVIEW_HOME.md`.

## What changed

`/` is rebuilt in place as one partial per section under `app/templates/home/`. The data comes from `app/services/home_page.build_home()`, and the page uses the brand tokens only.

Sections, in page order:

1. **Hero:**
   - the H1 "Your next 21 days, mapped out before you live them." and the existing subheadline;
   - See my plan (gold) and Start with a free bio page (outline);
   - the note line, whose minutes come from settings, with the walkthrough button;
   - the sample plan card: three range bars on one 24-month axis, a "Your first step · confidence: moderate" box, labelled "Example figures";
   - the faded mascot.
2. **Who it's for:**
   - professional (selected) → `#how`;
   - founder → `/founder` (only while the Founder Track is public);
   - HR → Transition Package;
   - coach → `/partners` · {partner %}.
3. **Problem:** two columns, with the three worries and their gold ?, →, ! glyphs.
4. **How it works** (`#how`): three cards with navy numbers and CSS illustrations. The 60-second overview video stays under them.
5. **Case study** (`#model`, grey band): the composite label, the methodology link, three columns.
6. **You stay in control** (teal band): four trust points under gold rules, the testimonial with its disclaimer, and the founder note.
7. **Pricing** (`#plan` on the section, `#pricing` on the cards):
   - the Free card keeps all seven bullets verbatim;
   - the Full plan card has the gold border, the launch pill, the strikethrough and the merged features.
8. **FAQ** (`#faq`, grey): six questions verbatim as `<details>` in two columns, the first open.
9. **Closing**, then the footer.

What stayed the same:
- **Menu bar, sub-menu bar and footer** match the pre-change snapshots byte for byte. The only change is "People on SimiSI" added to the footer's Company column.
- **Business values** come from Admin:
  - the price, the launch special and its label from Admin → Pricing;
  - the partner share from `partner_commission_rate`;
  - "about N minutes" and the "N-minute walkthrough" from two new settings, `home_setup_minutes` and `home_walkthrough_minutes`, both on Admin → Simulation page.
- **`css/home.css`** went from 327 to 113 lines: only the `/methodology` rules are left, and that page renders pixel-identical. The mascot moved to `css/mascot_bg.css`.

## Tests

| Suite | Result |
|---|---|
| `test_home_v2.py` (new) | 61 / 61 |
| `test_home_rewrite.py` (updated to the new structure, same guarantees) | 94 / 94 |
| `test_site_pricing.py` (launch-price and trust-copy assertions updated) | 36 / 36 |
| `test_mascot`, `test_public_listings`, `test_startup_directory`, `test_transition_page` (old-page assertions moved to the new markup) | 23/23, 20/20, 40/40, 30/30 |
| Full suite (100 files) | All pass except files that fail the same way on master (`test_admin_subnav`, `test_apollo_research` console encoding, `test_delete_user_sql` and `test_founder_foundation` unclassified `run_video_events`, `test_favicon`, `test_footer`, `test_site_nav_browser`), plus `test_email` and `test_outreach_email`, which need an address argument |

The mascot test now follows the brief: a 5 s loop at 13% opacity. That replaces the 10 s loop at 7% opacity the owner set on 2026-11-04.

What `test_home_v2.py` covers:
- the menu, sub-menu and footer snapshots;
- one `<h1>`, and a target for every anchor;
- the compliance lines;
- prices: regular, launch on and off, the Admin label, paywall off, pricing unavailable;
- the partner share at 20%, 35% and 12.5%;
- no business literals in the partials;
- the minutes settings;
- every link and card, including the Founder card gate;
- members' links;
- the mascot's CSS contract;
- the seven Free-tier bullets.

## Quality checks

- **Screenshots** at 1440, 768 and 390 are in `.ds_tmp/home/shots/` (`after2_*`; not committed). Under 640px:
  - the buttons stack;
  - the sample labels sit above their bars;
  - the grids are single-column;
  - the sub-menu scrolls.
- **Mascot:**
  - its print sits at 0.13 opacity;
  - a lift-off runs every 5 s;
  - `elementFromPoint` over its whole box never hits it (`pointer-events:none`), so it never blocks a click;
  - under reduced motion the lift stops and the print stays.
- **Keyboard:**
  - 42 tab stops in a logical order, each with a visible focus ring;
  - every control in the page body is at least 44px tall;
  - the walkthrough dialog opens with Enter, puts focus on its 44px close button and closes with Escape;
  - FAQ items toggle from the keyboard;
  - the Who it's for card jumps to `#how` below the fixed bars.
  - The only controls under 44px are in the menu, sub-menu and footer, which had to stay unchanged.
- **Accessibility (axe-core, the engine Lighthouse uses):**
  - before: 3 color-contrast nodes (the logo "SI", the "Free, no card" badge, and one more);
  - after: only the logo "SI", which is accepted ("leave the logo as is");
  - no console errors.
- **Performance** (same Playwright harness, local render, 3 runs each, median):

| Width | LCP before | LCP after | CLS before | CLS after |
|---|---|---|---|---|
| 1440 | 2212 ms | 2136 ms | 0 | 0 |
| 768 | 336 ms | 260 ms | 0 | 0 |
| 390 | 316 ms | 280 ms | 0 | 0 |

- **Lighthouse** can't run here: it needs a running server, and the no-local-server rule rules that out. Run it on the live page after deploy; axe above covers the accessibility rules.

## Open items

1. **Counsel** (`COUNSEL_REVIEW_HOME.md`):
   - "21 days" against the 24-month plan; 15 mentions are listed, including the menu's "24 months" line, which had to stay unchanged;
   - "confidence: moderate" on the example card;
   - "five ways" with three examples shown;
   - "We never touch your money";
   - "You review every draft";
   - the launch strikethrough (reference-price rule);
   - the bare partner percentage;
   - the employer names in the founder note.
2. **Honesty rule:** the brief's "You approve what goes out" was replaced with "You decide what goes out", per the owner decision of 2026-10-29 (plan decision 1).
3. **Deploy:** no SQL migration. The two new settings use their defaults until changed in Admin.
