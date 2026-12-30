# Dashboard v2 — plan

Branch `feat/dashboard-v2` (from master `4d3153d`). Brief: `docs/CLAUDE_CODE_PROMPT_Dashboard.md`.
Same route (`GET /dashboard`, `pages.dashboard`), same models, same endpoints. No migration.

The design artifact linked from the brief (claude.ai) cannot be opened from here, so the
build follows the brief's written spec; the design comparison in the report is against that spec.

## 1. Inventory (what the page does today)

| Today | Data | Kept where |
|---|---|---|
| Outcome check-in (day 30/90/180) | `outcome_service.due` | Notices stack, unchanged form + JS |
| SME meeting requests | `sme_meeting_service.pending_for_member` | Notices stack, unchanged |
| Transition package banner | `transition_service.live_seat` / session invite | Notices stack |
| Sponsoring-org banner + hide-badge checkbox | `org_service.member_org` | Notices stack |
| H1 "Welcome back, {first}" + "N simulations generated · $X invested" | `User.simulation_count`, `User.total_spend` | Greeting |
| "+ New Simulation" → `pages.resumes_view` | — | Greeting (navy), same href |
| Founder Track shortcut | `founder_feature.is_enabled`, `founder_ventures.ventures_for_user` | Side column, Founder card |
| Partner shortcut (pending payout, referred clients) | `ReferralPartner` | Side column, Partner card |
| Concierge pending / founder invites | `founder/_concierge_pending.html`, `_founder_invites.html` | Notices stack, same includes |
| Collaboration invites → Accept | `Collaboration` | Notices stack |
| My Sources: Add a source (uploader), list, Use for my bio, Go back to automatic, Open, Delete (2+), last-source message | `_sources_context`, `resumes/_uploader.html`, `_source_list.html` | Side column, "Your career source" card |
| Complete grid → View | `Simulation` (complete) | "Your simulations" rows, Open / Start |
| Pending grid: Watch live, refund / failed notices, Remove | `Simulation` (not complete) | Same rows, inline with progress bar |
| Partner welcome modal | `partner_welcome_shown` | Unchanged |

## 2. Design element → data source

| Element | Source | Rule |
|---|---|---|
| Bio page link (added at the member's request, 2026-12-30) | `UserProfile.username`, `BioPage.status` | `/u/<username>`; owner can preview an unpublished page, so the link shows with "Preview · not published" |
| Nav `aria-current="page"` | `site_nav` items whose endpoint is the request endpoint | Applies to every page, not just this one |
| H1 first name | `User.full_name` first word, else email local part | |
| Meta line | `User.simulation_count`, `User.total_spend` | See §4 "invested" |
| Pick-up card | `Simulation` (complete), `Layer6Cycle` grouped max | §4 pick-up rule |
| Pick-up line | latest `Layer6Cycle.cycle_number` + date; `gcc_page.needs_you` for that one simulation | Wording in `legal_text` `dash_pickup_*` |
| Gold button | `/simulations/<id>/gcc`, or `?tab=today#needs-you` when anything waits | |
| Row monogram | initials of the trimmed name; colour = `crc32(sim.id) % 5` → CSS class | Stable across renames and reloads |
| Row name | `Simulation.name` minus the admin-set suffix (`dash_name_suffix`, default " Wealth Simulation") | |
| Row meta | `created_at`, max cycle date, status word | |
| Layer bar | distinct `Layer6ActionQueue.source_layer` with status `complete`, one grouped query | "layers with at least one completed cycle action" |
| "N cycles run" | `count(Layer6Cycle)` grouped | |
| Action | Open (has cycles) → `pages.simulation_view`; Start (complete, no cycles) → `pages.simulation_setup`; pending → progress label | |
| Pending progress | `count(SimulationLayer)` of 5, grouped | No ETA is stored, so none is shown |
| Filter chips | counts from the rows | `aria-pressed` |
| Show all N | `dash_show_all_after` (sim_page_config) | Falls back to `?all=1` without JS |
| Founder card | `founder_feature.is_enabled`; ventures not archived | Continue / Start → `founder.intro` |
| Own a venture card (added at the member's request) | `site_nav.startup_pages_public` (same switch as the nav item) | "See the ventures" → `ventures.index`; no price |
| Sources card | `_sources_context` (unchanged) + `Resume` | Same endpoints and JS as `/resumes` |

## 3. Files

Added
- `app/services/dashboard_page.py` — `build_dashboard(user)`: plain dicts, no ORM in templates for the new parts.
- `app/templates/dashboard/_pickup.html`, `_sim_row.html`, `_founder_card.html`, `_sources_card.html`, `_notices.html`.
- `app/static/css/dashboard.css` — brand tokens only (`system.css`).
- `app/static/js/dashboard.js` — filter chips, Show all, Add-source toggle.
- `app/templates/resumes/_source_list_js.html` — the Use for my bio / Delete script, moved out of `_source_list.html` so `/resumes` and the dashboard share one copy.
- `test_dashboard_v2.py`.

Rewritten
- `app/templates/dashboard/index.html`.
- `pages.dashboard()` — gathers the same inputs, hands simulations/cycles to `build_dashboard`.

Changed
- `app/services/sim_page_config.py` — `dash_show_all_after`, `dash_pickup_rule`.
- `app/services/legal_text.py` — `dash_*` wording.
- `app/services/site_nav.py` + `partials/_site_nav.html` — `current` flag, `aria-current="page"`.
- `app/templates/resumes/_source_list.html` — includes the shared script instead of inlining it.
- `app/services/bio_readiness.py` — readiness settings read once per request (`g` cache, cleared on
  admin save). `readiness()` and `source_verdicts()` each re-read five settings, per resume; this is
  what keeps the page under today's query count.
- `app/services/founder_feature.py` — `mode()` read once per request (cleared by `set_mode`).
- `app/static/css/system.css` — style for the current nav item; cache-buster bumped in `base.html`.

Deleted (only what nothing else uses — checked with grep over templates, JS and CSS)
- `main.css`: `.sim-grid`, `.sim-card*`, `.sim-meta`, `.sim-actions`, `.sim-notice*`, `.partner-shortcut*`, `.collab-invites`, `.invite-card`. Kept `.dashboard-header`, `.dashboard-meta`, `.dashboard-section`, `.sim-name`, `.sim-zone`, `.status-badge`, `.empty-state`, `.section-title` (other pages use them).

## 4. Rules

**Pick-up (`dash_pickup_rule`, default `latest_cycle`).** Among the member's *complete*
simulations, the one whose newest cycle is most recent (cycle time = completed, else started).
On a tie, or when none has a cycle, the most recently created complete simulation.
`latest_created` skips the cycle test. No complete simulation → the card is not shown.

**"Invested".** `User.total_spend` is added on completion as `amount_charged_cents or
SIMULATION_PRICE_CENTS`, so a comped or $0 simulation counts at list price. It is not
reliably money paid, so the brief's "invested in your growth" is not used; the old wording
("… generated · $X invested") stays, now as thousands without cents. Counsel item.

**Pick-up approvals line.** Counts come from `gcc_page.needs_you` (the same count the GCC
"Needs you" shows) for the pick-up simulation only: drafts first, otherwise other decisions.

## 5. Feature check — every feature keeps a place

| Feature | v2 place |
|---|---|
| New Simulation | Greeting button; empty-state button |
| Founder Track | Side card (Start / Continue), same gate |
| Add a source | Sources card "+ Add" → existing uploader |
| Open (source) | Sources card rows |
| Use for my bio / Go back to automatic | Sources card rows / note |
| The source rule (≥1 source, delete refused) | Delete only with 2+; message with 1; API still 409s |
| Complete list | "Your simulations" (chip Complete N) |
| Pending list | Same list inline (chip Pending N), Watch live, notices, Remove |
| View (simulation) | Row Open; pick-up "View simulation" |
| Notices, partner, collab, org, transition, outcome, meetings | Notices stack / side column |

## 6. Decisions

1. **Row "Open" goes to the simulation page, not the GCC.** The pick-up card already has the GCC
   button; the simulation page links on to the GCC. Keeps today's "View" destination.
2. **Pending rows keep Remove and Watch live.** The brief allows one action; removing a stuck
   simulation and watching a live one are existing features. Remove is a quiet text button.
3. **Chips filter the whole list; Show all applies only under All.** A filtered view never hides
   a matching row behind the cap.
4. **Founder "in progress" = any venture not archived.** Newest first; status shown when paused.
5. **Monogram colours** are five CSS classes on brand tokens, each pair ≥ 4.5:1; Python only
   picks the index.
6. **Dates are UTC** ("today"/"yesterday"), like the rest of the app (no member time zone stored).
7. **Wording is admin-editable** (`legal_text` `dash_*`); numbers and rules in Simulation page
   settings (`dash_*`).
8. **No LLM calls**; the page reads stored data only.
9. **Bio page link** next to "+ New simulation" (outline), shown whenever the member has a username;
   unpublished pages get "Preview · not published", since `/u/<username>` shows the owner a preview.
10. **Notices restyled on tokens** (transition/org banners, meeting card) with no wording change; the
    outcome check-in's small controls raised to 44px.

## 7. Algorithms to Live By

- **Caching.** Settings and wording are read once per request (`all_settings`, `legal_text.bodies`);
  `gcc_page.context` caches per request, so the needs count is computed once.
- **Search cost.** Per-simulation facts (cycle count, last cycle, layers done, pending progress)
  are three grouped queries for all simulations, not N lazy loads per card (the old grid loaded
  `sim.layers` per card). The needs count runs for one simulation, not all.
- **One queue.** The pick-up card is the single "what next" answer: one simulation, one primary
  button. Everything else is a list the member scans when they choose to.
