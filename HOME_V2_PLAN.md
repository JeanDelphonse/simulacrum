# Home page v2 — plan

Branch `feat/home-v2` (from master `8a83ae2`). Brief: `docs/CLAUDE_CODE_PROMPT_Home_Page.md`.
Same route (`GET /`, `pages.index`), same endpoints, no migration.

The design artifact (claude.ai) cannot be opened from here; the build follows the brief's written
layout. The report says so and the 1440px comparison is against the brief.

## 1. Inventory

| Piece | Where it lives today |
|---|---|
| Route | `pages.index` → `landing.html`; testimonials (`_get_landing_data`, 5-min cache), `pricing` (`site_context.pricing_context()` = Admin → Pricing, the checkout source), `partner_pct` (`partner_commission_rate` setting), `member_plan_url`, `playbook_url` (config) |
| Menu bar + drawer | `base.html` + `partials/_site_nav.html`, data `app/services/site_nav.py` |
| Sub-menu bar | `partials/_page_subnav.html`, called from `landing.html` with How it works / What you get / Pricing / FAQ + "See my plan" |
| Footer | `partials/_footer_public.html` (literal colours, `pf-` classes), included by `landing.html` |
| Mascot | `partials/_mascot_svg.html` (shared with the logo) + the lift-off "drop-in" in `css/home.css` (print + lift + shadow, 10 s loop, still under reduced motion). No random body colour exists |
| Prices | `pricing_context()`: `current_price`, `original_price`, `is_discounted`, `label`, `expires_at`, `free` (paywall off) |
| Partner share | `partner_commission_rate` (default 0.20) |
| "About 3 minutes", "3 min" walkthrough | hardcoded in `landing.html` → new settings |
| Walkthrough video | `static/media/simisi_onboarding_full.mp4` in a `<dialog>`; 60-second overview `simisi_onboarding_60s.mp4` beside How it works |
| Disclaimers | legal text `estimate_label`, `illustrative_label`, `typical_results`, `l5_note_short`; "Prices in US dollars…" literal; footer "Not financial, legal or tax advice…" |
| Testimonial | top approved `UserFeedback` (featured first) |
| FAQ, problem, steps, sample plan, plan features, trust, founder line | literal in `landing.html` |
| Founder photo | none in the repo → initials fallback |
| SEO | `<title>`/OG/Twitter quote the H1 ("your next 24 months…"); meta description; canonical; no structured data; no client analytics events (page views are server-side) |
| Anchors used elsewhere | footer "The model for professionals" → `/#model` (**no such id today**); menu "For professionals" → `/#how`; sub-menu `#how #plan #pricing #faq` |
| `css/home.css` | also loaded by `/methodology` (layer chart, `.stack/.layer`, `.why`, `.sec-head`, `.hp-eyebrow`) |

## 2. Design element → content source

| Element | Source |
|---|---|
| H1 "Your next 21 days, mapped out before you live them." | Brief (new) |
| Eyebrow "For professionals after a layoff…" | Existing (kept) |
| Subheadline | Existing wording, verbatim |
| See my plan / Start with a free bio page | Existing destinations (`plan_url`, `/register`; members: dashboard) |
| Note line | `home_setup_minutes`, `home_walkthrough_minutes` (new settings, default 3); walkthrough = existing dialog |
| Sample plan card | Existing sample figures: Consulting months 1–3 $4K–$9K/mo; Advising and workshops 4–12 $2K–$5K; Online course 13–24 $1K–$4K. Labels `estimate_label` + "Example figures" |
| First step box | Existing step ("Email 10 former colleagues offering a 4-week program review") + true line about drafts and channels |
| Who it's for strip | Brief; partner % = `partner_commission_rate`; Founder card gated by `founder_public()` (as the menu) |
| Problem | Existing H2, paragraph, three worries + one-line answers |
| How it works | Existing H2 and step copy; CSS illustrations; existing 60-second overview video kept below the cards |
| Case study | Existing sample plan ("senior program manager…"), `illustrative_label`, methodology link; gets `id="model"` |
| Trust | Brief titles (first one kept honest, see §6) with existing body lines; testimonial + `typical_results`; founder line verbatim |
| Pricing | `pricing_context()`; existing feature lists merged; pill = Admin discount label, else "Launch special" |
| FAQ | Six existing Q&As verbatim |
| Closing | Existing heading, lede and buttons |

## 3. Files

Rewritten
- `app/templates/landing.html` — the page shell; one partial per section.
- `pages.index` — renders from `home_page.build_home()`.

Added
- `app/services/home_page.py` — `build_home(user)`: plain data (prices, flags, links, sample rows, timeline).
- `app/templates/home/_hero.html`, `_audience.html`, `_problem.html`, `_how.html`, `_case.html`, `_trust.html`, `_pricing.html`, `_faq.html`, `_closing.html`.
- `app/static/css/home_v2.css` (brand tokens), `app/static/css/mascot_bg.css` (the lift-off moved out of `home.css` unchanged except for the brief's 5 s / 13%).
- `test_home_v2.py`, `test_fixtures/home_v2/{menu,subnav,footer}.html` (snapshots taken before the change).

Changed
- `app/services/sim_page_config.py` — `home_setup_minutes`, `home_walkthrough_minutes`.
- `partials/_footer_public.html` — adds "People on SimiSI" to Company (the brief: only if missing; it was).
- `test_home_rewrite.py` — updated for the new structure (same guarantees: prices from Admin, partner share, honesty, disclaimers, links).
- `test_site_pricing.py` — the launch-price and trust-copy assertions follow the new markup ("Launch special" pill, `hm-was` strikethrough, "You stay in control.", "We never touch your money.").
- `app/static/css/system.css` — one token, `--teal-band: #EAF7F5` (the trust band).
- `css/home.css` 327 → 113 lines. `/methodology` (the only other `.home` page) renders pixel-identical before and after at 1440 and 390 (Playwright screenshot diff, no differing pixels).

Deleted (only what no other page uses; `/methodology` keeps its rules)
- From `css/home.css`: the mascot drop-in (moved), hero plan card, problem cards, steps, plan list, sample expander, trust, testimonial, two-tier pricing, FAQ, closing band, "Also for", hero video and walkthrough dialog rules.
- From `landing.html`: the "Also for" strip (its links now live in the Who it's for strip and the footer).

## 4. Menu bar, sub-menu bar and footer

- Menu bar and drawer: **untouched** (same partials, no edits). Test: byte-identical to the snapshot.
- Sub-menu bar: **untouched**, same macro call. Test: byte-identical. `#plan` now marks the pricing
  section and `#pricing` its card grid, so both links land.
- Footer: same partial, colours and columns; the only change is "People on SimiSI" in Company. Test:
  identical to the snapshot apart from that one line.

## 5. Compliance lines

| Line | Where now |
|---|---|
| "Example figures" (+ `estimate_label` "Estimate, not a promise") | Sample plan card label |
| `illustrative_label` ("…a composite example, not a real customer's results") | Case study, under the H2 |
| `typical_results` (unpaid testimonial; most members earn less) | Under the testimonial |
| "Not financial, legal or tax advice" | Footer (unchanged) and the FAQ answer with `l5_note_short` |
| `l5_note_short` + "SimiSI doesn't trade, invest or transfer funds." | FAQ / trust point |
| "Prices in US dollars, confirmed at checkout" | Under the pricing H2 |
| Email-permission FAQ answer | FAQ, verbatim |

## 6. Decisions

1. **"You decide what goes out", not "You approve what goes out"; no "You edit, approve and send".**
   The owner decision of 2026-10-29 (guarded by `test_home_rewrite.py`) is that outreach runs on the
   channels a member allows, on by default, so the page never claims every message is approved
   first. The first-step box says "Simi drafts it. You review it and choose the channels it can use."
   Counsel item.
2. **Sample figures stay the existing ones** (10 colleagues, 4-week review, the three ranges). The
   brief's "three former colleagues / short program review" differs from the current page; the
   brief says to use the current figures.
3. **Subheadline and founder line verbatim from today's page** (the brief paraphrases them slightly).
4. **The 60-second overview video stays**, under the three step cards (not in the design). It is
   existing content the walkthrough link doesn't replace; it loads `preload="metadata"` below the
   fold, so LCP is unaffected.
5. **The hero eyebrow stays** above the H1.
6. **Founder strip card follows `founder_public()`** like the menu: while `/founder` is off the card
   is hidden rather than linking to a 404.
7. **Launch special.** Pill text = the Admin discount label, else "Launch special"; regular price
   struck through; countdown kept. Paywall off → "Free"; price unavailable → "See price at checkout".
8. **`#model` anchor** added to the case study, so the footer's "The model for professionals" link
   (already on every page) lands.
9. **Members** keep today's behaviour: "See my plan" → latest resume; the bio-page button becomes
   "Go to your dashboard".
10. **Mascot** moves to the brief's spec: print at 13% opacity, lifts every 5 s (keyframes doubled
    from the 10 s version), peak opacity 13% so it stays faded, still under reduced motion.
    `pointer-events:none`, `aria-hidden`.
11. **Settings** live in Admin → Simulation page (`sim_page_config`), labelled "Home page: …".
12. **Lighthouse** needs a URL served by a running app; the no-local-server rule rules that out here. Before/after
    LCP and CLS are measured in the same Playwright harness (local render, same assets); accessibility
    via axe-core (Lighthouse's engine). Lighthouse itself runs on the live page after deploy.

## 7. Algorithms to Live By

- **Sorting.** The Who it's for strip sorts visitors right under the hero: professional, founder, HR,
  coach. Each finds their path in one click instead of reading the whole page.
- **Choice overload.** One primary (gold) action per section — See my plan — with the free bio page
  as the only alternative.
- **Search cost.** "What you get" and Pricing were two sections listing the same features; merged,
  the visitor reads the features once, next to the price.
