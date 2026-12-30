# Dashboard v2 — report

Branch `feat/dashboard-v2` (from master `4d3153d`), not pushed. Plan: `DASHBOARD_V2_PLAN.md`.
Counsel: `COUNSEL_REVIEW_DASHBOARD.md`. No migration; no new environment variables.

## What changed

**Same route and data.** `/dashboard` (`pages.dashboard`) is rebuilt in place, with the same models
and endpoints. Member-visible parts:
- **Greeting:** "Welcome back, {first}". The line under it keeps the old wording,
  "N simulations generated · $X invested", now as "$2,085" (see counsel item 1).
- **Greeting buttons:** "+ New simulation" (navy) goes to the same page as before. Next to it is
  **Your bio page** (outline), linking to `/u/<username>`. This was added at your request. When the
  page isn't published it says "Preview · not published", because `/u/<username>` shows the owner a
  preview.
- **Pick up where you left off** (navy card):
  - Picks the complete simulation with the most recent cycle; on a tie or with no cycles, the newest
    complete one. Hidden when nothing is complete.
  - The line is built from data:
    - "Your first cycle ran today.";
    - "Cycle 10 ran yesterday.";
    - "+ 2 drafts are waiting for your approval." or "2 items need your decision.";
    - "Ready to start…".
  - Gold "Open command center" goes to the GCC, or to `?tab=today#needs-you` when something waits.
    Outline "View simulation".
- **Your simulations:**
  - Filter chips All / Complete N / Pending N with `aria-pressed`.
  - Each row has a 44px monogram with a stable colour, the trimmed name, "Created · last cycle /
    no cycles yet · status", and a 5-segment layer bar ("5 layers · N cycles run" / "ready to start").
  - Actions: Open, Start (goes to `/setup`), or, while generating, a progress bar "N of 5 layers"
    with Watch live and Remove (both kept from the old page).
  - Empty state: a dashed hint row with "+ New simulation".
  - "Show all N" above the admin-set count. It works without JS through `?all=1`.
- **Founder Track card** (same gate):
  - With no venture: the headline and line from `/founder`, and "Start the Founder Track".
  - With a venture: name · stage · "Evidence ladder: rung N of 5" and Continue.
- **Own a venture card** (added at your request), under the Founder card:
  - Eyebrow, headline "Take over a venture. Run it as yours.", the `/ventures` lede, and "See the
    ventures" linking to `/ventures`.
  - Shown under the same switch as the nav item (`startup_pages_public`). No price; `/ventures`
    states it.
- **Your career source:**
  - "+ Add" opens the existing uploader.
  - The bio source is listed first, with a PDF/DOCX/IN tile, a name that breaks after `_`, and
    "Uploaded {date} · **Writes your bio**" in green.
  - Other sources get "Use for my bio", or "Not enough detail for a bio" when they lack detail.
  - Open and Delete are on every source; Delete only when there are 2+ sources.
  - The merged note, "Go back to automatic", and the last-source message are all kept. They use the
    same endpoints and script as `/resumes` (the script is now shared).
- **Notices:** these are kept above the columns with unchanged wording, now styled on tokens:
  - outcome check-in, expert meetings, transition and sponsor banners;
  - concierge, founder invites, collaboration invites.
  - The partner card sits in the side column. The partner welcome modal is unchanged.
- **Site nav:** the item for the current page gets `aria-current="page"` (a gold marker), site-wide.

**Admin settings.**
- Simulation page settings: `dash_show_all_after` (default 5) and `dash_pickup_rule`
  (`latest_cycle` | `latest_created`).
- Legal text: 30 `dash_*` strings.

## Files

- **Added:**
  - `app/services/dashboard_page.py`;
  - `app/templates/dashboard/_pickup.html`, `_sim_row.html`, `_founder_card.html`,
    `_venture_card.html`, `_sources_card.html`, `_notices.html`;
  - `app/static/css/dashboard.css`, `app/static/js/dashboard.js`;
  - `app/templates/resumes/_source_list_js.html`;
  - `test_dashboard_v2.py`.
- **Rewritten:** `app/templates/dashboard/index.html`, and `pages.dashboard()`. The `last_cycle_map`
  and `founder_card` template variables are gone.
- **Changed:**
  - `sim_page_config.py`, `legal_text.py`;
  - `bio_readiness.py`: settings are read once per request;
  - `founder_feature.py`: the Founder Track switch is read once per request (cleared by `set_mode`).
    The nav, the gates and the dashboard each read it several times per page.
  - `site_nav.py`, `_site_nav.html`, `system.css`, `base.html` (cache-buster);
  - `resumes/_source_list.html`: now includes the shared script.
- **Deleted from `main.css`** (grep found no other users):
  - `.sim-grid`, `.sim-card*`, `.sim-meta`, `.sim-actions`, `.sim-notice*`;
  - `.partner-shortcut*`, `.collab-invites`, `.invite-card`.
  - `#sim-card-<slug>` in `embed_badge.js` is a separate inline-styled id and is untouched.
- **Tests updated:** `test_founder_obs_nav.py` now looks for the new Founder card eyebrow instead of
  the old `partner-shortcut-label` class.

## Checks

| Check | Result |
|---|---|
| `test_dashboard_v2.py` | **91 passed, 0 failed**. Covers: pick-up (latest cycle, no cycles, tie, nothing complete → hidden, rule setting); pick-up line (first today, yesterday, drafts, decisions, ready); name trimming; monogram + stable colour; layer segments; Open/Start/pending; chip counts; Show all + setting; Founder start/continue/archived; Own a venture card on/off, its position and no price; sources one/several; bio link; nav `aria-current`; Use for my bio; last source refused (409); links |
| Existing tests run | 30 suites pass, including bio_readiness 111, compliance 162, gcc_v2 258, simulation_page 172, site_nav 60, founder_* (all), sdva 188, transition 65, contact_masking 91 |
| Failing before and after | `test_site_nav_browser` (4: "Own a venture" item; same failures on master), `test_favicon`, `test_footer`, `test_founder_foundation`, `test_admin_subnav`. All were already failing before this branch |
| Query count (4 seeded accounts, warm) | old page **67 / 54 / 54 / 55** → new **52 / 48 / 48 / 50** (current / newbie / pending / drafts). None higher |
| axe-core (WCAG 2.0/2.1 A+AA), 1440 + 390, 4 accounts | **0 violations** except the logo "SI" contrast you accepted |
| Lighthouse | **Not run.** It needs a URL served by a running app, and the no-local-server rule rules that out. axe-core is the engine behind Lighthouse's accessibility audit, and it reports no violations; run Lighthouse on the deployed page after deploy |
| Keyboard only (1440, current account) | The tab order follows reading order: check-in → bio page → New → pick-up buttons → chips → rows → Show all → Founder → + Add → sources. Focus is visible on every stop. Space/Enter toggle chips; Pending with none shows "No simulations here." Enter on Show all reveals the rest and moves focus to the first revealed row. + Add opens the uploader and focuses the file input. **No stop under 44px** (the moved check-in form was raised to 44px) |
| No LLM calls | The model client is stubbed to raise in the tests and harness; none fired |
| Console errors | None on any account or width |

Screenshots are in `.ds_tmp/dash/shots/` (not committed), as `before_*` and `after_*` for current /
newbie / pending / drafts at 1440 and 390. All accounts are fictional (`*.example`).

## Against the design

The design artifact linked in the brief (claude.ai) can't be opened from here, so the comparison is
against the brief's written spec.

**Met:**
- greeting, navy pick-up card with eyebrow, H2 and data line, gold + outline buttons;
- two columns (main + 340px side) that stack under 900px;
- chips, monogram rows, 5-segment bar, single action, dashed empty row, Show all;
- Founder card, career-source card with tile, `_` breaks and green "Writes your bio";
- under 640px: the greeting button drops below, pick-up buttons stack, rows take 3 lines.

**Deviations (decisions in the plan):**
- Pending rows keep Watch live and Remove beside the progress label.
- Row Open goes to the simulation page; the GCC is the pick-up card's button.
- No ETA is shown, because none is stored.
- "Writes your bio" uses the `--ok-text` token (#15703A, darker than the brief's #1A7F4B).

Please compare it with the mockup on the deployed page.

## Open for you

1. The counsel items: "invested", the approvals wording, "Writes your bio", and the source note.
2. Whether pending rows should drop Remove (the brief says one action).
3. Lighthouse on the live page after deploy.
