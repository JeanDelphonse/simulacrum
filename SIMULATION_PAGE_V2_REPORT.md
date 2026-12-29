# Simulation Page v2 — report

Branch `feat/simulation-page-v2` (from master `0407fd5`). Local commits only; nothing pushed.

| Phase | Commit | What |
|---|---|---|
| 1 | — | Read-only inventory and plan (`SIMULATION_PAGE_V2_PLAN.md`) |
| 2 | `ab1643f` | Settings, layer bullets, view-model |
| 3 | `c2c2e56` | New page template and interactions |
| 4 | this commit | Quality checks, three bug fixes, this report |

## What shipped

**Page (`/simulations/<id>`, same route and URL)**
- Header: the title, plus the meta line (field, type, status, created date). The actions are Share and Export PDF. A More menu holds Duplicate, Re-run, Manage agents, Run history, the Guide and Delete.
- Your numbers: billable rate and annual income as ranges with a midpoint bar. A confidence card shows the weakest tier among the numbers shown and links to the sources. A next-step card picks one action, by priority: generating → review drafts → rate card → run → turn on → working.
- Five layer tabs. They keep the icons 💼 🎤 📖 📈 🛡️ and carry Done / Waiting / Off counts plus "Start here" / "Finished" badges. Arrow keys move between tabs, and `?layer=N` deep-links to one.
- Layer panel:
  - the heading;
  - "Why this layer fits you", with 3 bullets (new `simulation_layers.analysis_bullets`) and the full analysis on demand;
  - opportunities ranked by potential, with a shared-scale range bar (accordion);
  - "Build this with agents".
- Agents sidebar for each layer:
  - a switch per agent, saved through the existing Manage Agents endpoint `PUT /api/simulations/<id>/agents` (same permissions and CSRF);
  - "Turn on the N recommended", with a confirm step;
  - Run opens the Configure & Run slide-over;
  - a View result link, and the missing prerequisites by name.
  - The copy says "Turning one on lets it draft; you approve every send."
- A new read-only `GET /simulations/<id>/page-state` re-renders the live parts after a change, and every 10 s while an agent is running. It replaces the page's `/pyramid` polling.
- No LLM calls on page load.

**Admin:** `/admin/simulation-page` holds every page value (recommended count, default layer, badge rule, opportunity scale, number padding, bullet count, layer taglines, next-step on/off, agent match minimum). The defaults live in `sim_page_config`, and each change is audited.

**Copy:** the new `sp_*` strings live in `legal_text` as DRAFT and are listed in `COUNSEL_REVIEW_SIMULATION_PAGE.md`. Ranges keep "estimates, not promises" once per section header. The source and compliance text is unchanged.

**Deleted:** `app/templates/simulations/_calibration_summary.html` (only the old page used it).

## Screenshots

These are local, in `.ds_tmp/sp/` (not committed):

| State | 1440 | 390 |
|---|---|---|
| Complete simulation, Layer 2 selected | `complete_L2_1440.png` | `complete_L2_390.png` |
| Brand-new simulation, nothing on | `fresh_1440.png` | `fresh_390.png` |
| Drafts awaiting approval | `drafts_1440.png` | `drafts_390.png` |
| Configure & Run slide-over | `slideover_1440.png` | `slideover_390.png` |
| Print / Save as PDF | `print_preview.png`, `print_top.png` | — |

**Design comparison:** not done. The design mockup isn't in `docs/` (or wasn't readable), so I can't list the differences at 1440. Send the file and I'll do the comparison.

## Results

**Tests.** Each suite is a standalone script.

| Suite | Result |
|---|---|
| test_simulation_page | 169 / 169 |
| test_compliance | 162 / 162 |
| test_world | 117 / 117 |
| test_run_videos | 97 / 97 |
| test_contact_masking | 91 / 91 |
| test_security_fixes | 77 / 77 |
| test_calibration | 67 / 67 |
| test_guide | 66 / 66 |
| test_cycle_admin | 60 / 60 |
| test_agent_execution | 44 / 44 |
| test_bio_quick_wins | 37 / 37 |
| test_compliance_phrases | 30 / 30 |
| test_admin_subnav | 22 passed, 3 failed |

The three `test_admin_subnav` failures are pre-existing: they fail the same way on master (Founder Track subnav).

**Accessibility (Lighthouse 13.9.1 plus axe-core).**

| State | Lighthouse 1440 | Lighthouse 390 |
|---|---|---|
| Complete, Layer 2 | 96 | 96 |
| Brand-new | 96 | 96 |
| Drafts awaiting | 96 | 96 |

- The single failing audit is the contrast of the gold "SI" in the shared site logo (`_logo.html`, `.ss-logo b`). WCAG 1.4.3 exempts logotypes. It's site-wide and not part of this page, so I didn't change it.
- axe found 0 violations in the page's own content, across 12 states: the three states plus menu open, bulk confirm and slide-over, each at both widths. All text meets 4.5:1. Teal text uses `#0B6E66`, and secondary text uses `#46526B`.

**Keyboard only (1440 and 390): all pass.**
- Tab reaches More; Enter opens it with focus on the first item; ArrowDown moves; Escape closes it and returns focus to More.
- Share: the dialog traps focus, and Escape closes it and returns focus.
- Tabs: Tab lands on the selected tab; ArrowLeft and ArrowRight select; the next Tab moves into the panel.
- Accordion: Enter expands an opportunity and Space collapses it.
- Switches: Space toggles a switch, and focus stays on it after the re-render.
- Run: Enter opens the slide-over with focus inside it; Escape closes it and returns focus to Run.

**Layout:** no horizontal overflow at 390 or 1440. The page doesn't scroll on load.

**Inbound links.** Every link to this page is a plain `/simulations/<id>`:
- the dashboard;
- the collaboration accept;
- the confirmed page;
- the Stripe success and cancel returns.

Nothing links to the old anchors (`#pyr-…` and the like). The Stripe return (`?run_layer=N&agent=…`) now opens the right layer and resumes the agent once (see the bugs below).

**Export PDF:** nothing is lost. The export HTML, rendered from the same fixed data on master and on this branch, is byte-identical (9,197 bytes). Export keeps the per-figure estimate labels.

**Print / Save as PDF from the page:**
- every panel prints (5 of 5);
- every opportunity body prints (8 of 8);
- every details block prints (21 of 21);
- every section note prints (6 of 6);
- no controls show, and ranges show.

**Query count:** 41 per page view, down from 93 (which counted the page plus its `/pyramid` and `/calibration` calls). The view-model build takes 16–20 queries. This is logged in the plan.

**Python 3.9:** every changed file parses.

## Bugs found and fixed in Phase 4

1. **The Stripe return dispatched the agent up to 7 times.** Overlapping interval polls caused it, and the old page had the same race. The poll is now sequential and dispatches at most once. Retest: 1 dispatch.
2. **The Stripe return opened Layer 2 instead of the agent's layer.** The server now honours `run_layer` when `layer` is absent, and the JS selects that layer. There's a test for it.
3. **Print didn't close the details it had opened** when `beforeprint` fired twice. Guarded. Retest: they are restored.

## Before deploy

- Run `sql/098_simulation_page_v2.sql` in phpMyAdmin (adds `simulation_layers.analysis_bullets`).
- Optional: `python backfill_analysis_bullets.py`. It's a dry run by default and needs `--apply` to write. It fills the bullets for existing simulations from their stored analysis, with no LLM. If you skip it, the page falls back to the first sentences of the analysis.

## Open items

- **Design comparison at 1440:** waiting on the mockup file.
- **`GET /api/simulations/<id>/pyramid` is now unused.** I propose removing it in a follow-up; it's kept for now.
- **Site logo contrast:** the gold "SI" fails automated contrast checks site-wide. It's a logotype, so it's exempt, but you could darken it if you want a clean 100.
- **D9 server-side lock check:** not added. The page disables locked switches, and the endpoint behaves as it did before.
- **Counsel review:** the `sp_*` strings are DRAFT; see `COUNSEL_REVIEW_SIMULATION_PAGE.md`.
- **`test_admin_subnav`:** the 3 pre-existing failures (Founder Track) are unrelated to this page.
