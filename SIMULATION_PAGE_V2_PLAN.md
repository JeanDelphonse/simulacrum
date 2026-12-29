# Simulation page v2: Phase 1 inventory and plan

Spec: `docs/CLAUDE_CODE_PROMPT_Simulation_Page_v2.md`. Branch: `feat/simulation-page-v2` (from master `0407fd5`).
Phase 1 is read-only: no code, template, migration or setting has changed. This file and
`COUNSEL_REVIEW_SIMULATION_PAGE.md` are the only new files.

> **The design could not be read.** The artifact link returns only an empty "Claude Artifact" shell to a
> fetch (it renders with JavaScript or needs sign-in). This plan follows the written layout in the prompt.
> For the Phase 4 side-by-side comparison, please save the mockup's HTML (or a 1440px screenshot) as
> `docs/simulation_page_v2_mockup.html` (or `.png`).

---

## 1. What the page is today

| Piece | Where |
|---|---|
| Route | `simulation_view`, `app/blueprints/pages/routes.py:605`. Owner **or accepted collaborator**; owner of a complete, unconfirmed sim with no cycles is redirected to `/setup`. |
| Template | `app/templates/simulations/detail.html` (998 lines: ~195 lines of inline CSS, ~215 of markup, ~580 of inline JS) + `_calibration_summary.html` (fetches `/api/simulations/<id>/calibration`). |
| Data calls from the browser | `GET /api/simulations/<id>/pyramid` (agent grid, prospect tiers; polled every 10 s while an agent runs), `GET .../calibration`. |
| Header buttons | Export PDF, Share (collaborator invite modal), Manage Agents (owner, confirmed), Open SME Console (owner, complete, `guide_available()`), Growth Command Center. |
| Per layer (accordion, L1 open) | Icon, L-badge, name, hardcoded subtitle (`layer_subs`), count pills, "High/Medium Priority" from `priority_score`, AI narrative, opportunity cards (estimate macro, channel tag, "AI Reasoning & Evidence" disclosure with evidence list, automation and launch pills), "Refine this layer" (`prompt()` → `POST .../layers/<n>/refine` → reload), agent grid (inactive / locked / ready / running / done cards). |
| Agent slide-over | Configure & Run: `prompt_form` fields, localStorage drafts, `last_inputs`, AI prefill (`GET .../agents/<t>/prefill`), "Deploys To" pills (stale hardcoded map), prospect-count select with paid upgrade → Stripe → return URL `?tier_upgraded&run_agent&run_layer` auto-dispatches the agent. |
| While generating | SSE stream (`sse.js`), "Generating…" banner, skeleton rows for layers not written yet. |
| Footer | "Got results from this Simulation?" + Share your results (owner, complete) → feedback/testimonial modal in `base.html`. |
| Export PDF | `POST /api/simulations/<id>/export` (owner, complete) renders `simulations/export.html` with WeasyPrint. **Independent of `detail.html`**, so the rewrite cannot reduce it. |
| Query count today | **93 per visit**: page render 76, `/pyramid` 14, `/calibration` 3 (probe `.ds_tmp/sp/baseline.py`: 5 layers × 4 opportunities, 3 completed agents). |

---

## 2. Every element of the new design → its data source

Gaps are marked **GAP** with the proposed answer; each one is also a decision in section 6.

### Page header
| Element | Source |
|---|---|
| ← Dashboard | `url_for('pages.dashboard')` |
| H1 role title | `Simulation.name` (there is no separate role-title field). The duplicated subtitle goes. |
| Meta: specialisation · "Wealth simulation" · status · created | `expertise_zone` · fixed label · `status` (Complete in green; Generating / Paused as today) · `created_at` |
| Share | existing collaborator invite modal, `POST /api/simulations/<id>/collaborators` (owner) |
| More ▾ menu | Export PDF (owner, complete), Manage Agents (owner, confirmed), Open SME Console (owner, complete, `guide_available()`), Refine is per layer (stays in the panel) |
| Open Growth Command Center | `pages.gcc_view` (today's button goes through the `layer6_view` 301; link straight to gcc) |

### Your numbers
| Element | Source |
|---|---|
| Billable rate range, bar, "Middle $X/hr" | `CalibrationRun` latest per field via `calibration_service.runs_for_simulation(sim_id)`: `agent_key='rate_card'`, `output_field='billable_hourly_rate'`, unit `usd_hour` → `cal_low / cal_mid / cal_high`, formatted with `calibration_service.format_value`. |
| Annual income range | same, `rate_card` / `projected_annual_income` (`usd_year`). |
| **GAP: no calibration data** | A new simulation has none until the Rate Card agent runs (runs come only from agent artifacts). Cards show **"Not enough data yet"** with "Your Rate Card agent fills this in", never $0. Calibration switched off (`calibration_enabled`) → same. |
| Confidence | the billable-rate run's `confidence_tier` (else annual's) → `TIER_LABELS` ("Moderate confidence"…). Seeded datasets are `needs_review`, so today it is at most Moderate. |
| "See sources" | **GAP: the page shows no sources today.** Citations live in the artifact methodology drawer. Link to `/simulations/<id>/artifacts/<rate_card action_id>` (the run's `action_id`), which shows source, URL, credibility tier and as-of date. |
| Your next step (navy card) | view-model rule, section 6 D1. Counts from `Layer6ActionQueue(status='escalated')`, `PlanStep(approval_status='pending')` on live plans, `ArtifactUnit(kind='variant', status='draft')`, plus agent states below. |

### Layer tabs
| Element | Source |
|---|---|
| L number, name | `SimulationLayer.layer_number`, `layer_name` (part before " — ") |
| Segmented bar + count line | per layer, from agent states (below): done / ready / not on |
| Start here / Next badges | view-model rule, section 6 D2 |
| Selected layer | `?layer=N`, else the Admin default rule (D3) |
| Locked layer (L4/L5) | `agent_selector._get_layer_unlock_status` + `LAYER_LOCK_CONDITIONS` |

**Agent states** (one definition, the one Manage Agents shows), per agent of the layer, from `config/agents.json` via `agent_registry.get_agents_by_layer(n)`:
- **done**: a `complete` `AgentAction` exists (aliases resolved, as the selector and World do);
- **ready**: on (in `agent_selector.effective_selection(sim)`) and not done. Sub-states for the sidebar chip: *running* (pending/in_progress action), *needs a prerequisite run* (on, but prerequisites not complete, so `/run` would 422), *ready to run*;
- **not on**: not in the effective selection. *Locked* is a subset: `agent_locked` (prerequisites neither complete nor on, as in the selector) or the layer is locked.

Note: `/pyramid` and the orchestrator treat *every* agent as active before the first confirmation; `effective_selection` uses the recommended set. Owners can't reach this page unconfirmed unless cycles already ran (redirect), so the difference only shows for those edge cases; the new page uses `effective_selection` everywhere, which matches Manage Agents.

### Selected layer panel: main column
| Element | Source |
|---|---|
| Eyebrow "LAYER 2 · ONE TO MANY" | **GAP: taglines are hardcoded in the template** (`layer_subs`). Move them to an Admin setting `sp_layer_taglines` (defaults = today's text). |
| H2 headline | **GAP: nothing stored.** Proposal: store it with the bullets (D7), fallback = the layer's short name. |
| "Why this layer fits you" (3 bullets) | new `SimulationLayer.analysis_bullets` (JSON), filled at generation and on refine; fallback = first three sentences of `ai_narrative`. |
| "Read the full analysis" | `ai_narrative` (note: it is only 2–3 sentences today, per the generation prompt) |
| Priority badge | `priority_score` (High ≥ 0.7, else Medium), kept as today inside the intro card |
| "N opportunities, by potential" | `layer.income_streams`, sorted by `est_monthly_high` desc (nulls last, then name) |
| Header disclaimer + scale | `legal_text.get('estimate_label')` once in the card header, scale max per D4/settings |
| Expanded opportunity: name, range, bar, description | `IncomeStream.name`, `est_monthly_low/high` (monthly, dollars), `description` |
| Format line (format · duration · audience) | **GAP: not stored.** Proposal (D6): use what exists, "Automation: medium · Launch in 6 weeks" (`automation_level`, `launch_timeline_weeks`); no audience size. |
| "Sell through" pills | `IncomeStream.platform`, split on `,` `;` `/` " and " " or ", trimmed, de-duplicated |
| How we estimated this | the existing `est.estimate` macro's basis (`ai_reasoning`), kept per opportunity |
| Why we suggest it (disclosure) | `ai_reasoning` + `deliverable_refs` list + automation/launch pills (today's "AI Reasoning & Evidence") |
| Build this with agents | mapping per D5 |
| Collapsed rows | same data; `<button aria-expanded>` |
| Refine this layer | existing endpoint (owner or editor collaborator); replace `prompt()` with a small inline form, same request |

### Sidebar "Layer N agents"
| Element | Source |
|---|---|
| "X of Y on", approval sentence | agent states; sentence is counsel wording (new legal_text key) |
| Turn on the N recommended | `agent_selector.relevance_scores(sim)` where `recommended` and `layer == N`, not on, not locked, by score desc, capped at Admin `sp_recommended_n` (default 3). Confirmation lists them. Writes through `PUT /api/simulations/<id>/agents` with the merged list (one write, same invariants and owner check as Manage Agents) |
| Switch per agent | `POST /api/simulations/<id>/agents/<type>/activate {active}` (the World's per-agent endpoint: owner only, same storage `selected_agents`, keeps root + triggered agents on) |
| Recommended pill | `relevance_scores(sim)[at]['recommended']` |
| Description | `agents.json` `description` (personalised description from `agent_personalized_descriptions` when cached, as the selector does) |
| Lock + "Unlocks after <prerequisite> is on" | `agents.json` `prerequisites` → first missing prerequisite's label; layer lock → `LAYER_LOCK_CONDITIONS` text |
| Root / triggered agents | switch shown on and disabled, "Always on" (the endpoints refuse to turn them off) |
| Order | recommended, other available, locked |
| **Not in the design, must keep a place: Run** | Running is separate from turning on. Each *on* agent row shows its state chip: Done (link "View result" → artifact page), Running, "Run" (opens the existing Configure & Run slide-over), "Needs <prereq> to run first". The slide-over, prefill, drafts, prospect upgrade and the Stripe return auto-dispatch move over unchanged. |
| Manage all agents | `pages.simulation_setup` (owner) |

### Footer
| Share your results | unchanged: `openFeedbackModal({simulation_id})` (owner, complete) |

### While generating (not in the design, kept)
SSE stream, banner, and a placeholder tab for each layer not written yet ("Being written…", disabled).

---

## 3. Files

**Rewrite in place**
- `app/templates/simulations/detail.html`: becomes a short shell that includes the partials. All inline CSS and JS move out.
- `simulation_view` in `app/blueprints/pages/routes.py`: same URL, access rules and redirect; calls the view-model and passes one object.

**Add**
- `app/services/simulation_page.py`: `build_simulation_page(sim, user)`, the whole view-model (numbers, next step, tabs, badges, default layer, panels, opportunities, scale, agents, recommended, locks). No queries in templates.
- `app/services/sim_page_config.py`: settings registry, the `run_video_config` pattern (`_SPEC`, `get`, `set` with audit, `rows`).
- Admin page `/admin/simulation-page` (+ `GET/PUT /api/admin/simulation-page/settings`) in a small blueprint, linked from `partials/_admin_subnav.html` (Platform group).
- Partials: `simulations/_sp_header.html`, `_numbers.html`, `_layer_tabs.html`, `_layer_panel.html`, `_opportunity.html`, `_agents_sidebar.html`, `_agent_slideover.html`.
- `app/static/css/simulation_page.css` (brand tokens from `system.css`; print stylesheet inside).
- `app/static/js/simulation_page.js` (tabs, accordion, More menu, switches, bulk enable, next-step refresh, refine form) and `app/static/js/agent_run.js` (the slide-over and run/prospect/return logic moved out of the template, `DEPLOY_MAP` replaced by `agents.json` `integrations`, `_CONTACT_AGENTS` replaced by `agent_registry.CONTACT_AGENTS` passed in).
- `sql/098_simulation_page_v2.sql`: one column (section 5).
- `backfill_analysis_bullets.py` (root, like the cron scripts): `--dry-run` default.
- Tests: `test_simulation_page.py` (view-model + page), Playwright check in `.ds_tmp/sp/`.

**Change (small)**
- `app/services/claude.py` `generate_simulation_layer` prompt: add `analysis_headline` + `analysis_bullets` keys to the JSON it already returns (no extra call). `refine_simulation_layer` returns the same structure, so refine fills them too.
- `app/tasks/simulation.py` and `app/blueprints/simulations/sse.py` (both save layers) + `refine_layer` route: store the new key.
- `SimulationLayer`: the column + `to_dict`.
- `app/services/legal_text.py`: new DRAFT keys for the page wording (section 7 of the counsel file).
- `test_compliance.py`: it asserts the estimate label appears once **per opportunity card**; the new page shows it once per section header. The assertion changes to the new rule (counsel item 1); the "How we estimated this" basis stays per opportunity.

**Delete** (only page code nothing else uses)
- The inline `<style>` and `<script>` of `detail.html` (replaced by the files above).
- `GET /api/simulations/<id>/pyramid` **stays** for now: only this page calls it, but the slide-over's polling while an agent runs still needs a light status call. Phase 3 decides whether the page polls `/pyramid` or a smaller status call; if `/pyramid` ends up unused, its removal is listed in the report, not done silently.
- The `_calibration_summary.html` include is replaced by the numbers cards (server-rendered). The partial is only used by this page, so it is deleted in Phase 3; the `/api/simulations/<id>/calibration` endpoint stays (Admin → Calibration and the API use it).

**Every current feature has a place:** Export PDF (More), Share (header), Manage Agents (More + "Manage all agents"), SME Console (More), GCC (primary), AI narrative (Read the full analysis), estimate + basis (opportunity), reasoning/evidence/automation/launch (Why we suggest it), channels (Sell through), priority badge (intro card), Refine (under the list), agent grid (sidebar), Configure & Run + prefill + drafts + prospect upgrade + Stripe return (slide-over from the sidebar), running poll (kept), SSE + skeletons (kept), Share your results (footer), calibration rows (numbers cards; the "See all" of other calibrated fields such as consulting blended rate stays reachable from the artifacts).

---

## 4. Admin settings (Admin → Simulation page, prefix `sp_`)

| Key | Type | Default | What it does |
|---|---|---|---|
| `sp_recommended_n` | int 1–10 | 3 | N in "Turn on the N recommended" |
| `sp_default_layer` | choice `start` / `next` / `first` | per D3 | which layer opens when the URL has none |
| `sp_badge_finished_rule` | choice `all_on_done` / `any_done` | `all_on_done` | when a layer counts as finished for the badges |
| `sp_opp_scale_max_usd` | int ≥ 0 | 0 | opportunity bar max per month; 0 = automatic (largest high end in the layer, rounded up) |
| `sp_opp_scale_round_usd` | int ≥ 1 | 1000 | the "rounded up" step for the automatic scale |
| `sp_number_scale_pad_pct` | int 0–100 | 25 | the numbers-card bar runs from 0 to high + this % |
| `sp_bullets_count` | int 1–5 | 3 | bullets shown (and requested from the generator) |
| `sp_layer_taglines` | JSON {1..5: text} | today's `layer_subs` | the eyebrow text |
| `sp_next_step_enabled` | bool | true | show the next-step card |
| `sp_agent_match_min` | float 0–1 | 0.25 | minimum match score for "Build this with agents" (D5) |

Wording a business person or counsel changes (next-step sentences, approval sentence, numbers footnote, empty states) goes in `legal_text` (Admin → Legal Text), not here.

---

## 5. Migration and backfill

`sql/098_simulation_page_v2.sql` (additive, reversible):
```sql
ALTER TABLE simulation_layers
    ADD COLUMN analysis_bullets TEXT NULL COMMENT 'JSON {"headline": str, "bullets": [str]} from layer generation';
-- Undo: ALTER TABLE simulation_layers DROP COLUMN analysis_bullets;
```
One column holds both the headline and the bullets, so no second migration if D7 is approved.

**Backfill** `python backfill_analysis_bullets.py [--apply] [--llm] [--limit N]`:
- default is a dry run: prints how many layers lack bullets and a sample of what would be written;
- without `--llm`: no API cost; writes the first `sp_bullets_count` sentences of `ai_narrative` (the same text as the page fallback, so it changes nothing visible; it only makes later pages read stored data);
- with `--llm`: one Haiku call per layer that turns `ai_narrative` + the stream names into a headline + bullets, through the same compliance filter as generation; dry run prints the layer count and estimated cost first. Needs your yes before `--apply`.

Page views never call a model: the view-model only reads the column or falls back to splitting `ai_narrative`.

---

## 6. Decisions for you

**D1. Next-step priority** (first match wins; each links where the work happens):
1. Still generating → "Your simulation is being written." (no button)
2. Approvals waiting (escalated queue items + pending plan steps + draft sends) → "Review N drafts" → GCC escalations tab (`/gcc?tab=escalations`), or the artifact page when they all belong to one artifact.
3. No numbers yet and the Rate Card agent isn't done → "Run your Rate Card to see your numbers" → opens the Rate Card slide-over (it is always on).
4. Agents ready to run in the lowest unlocked layer that has any → "Run the N agents that are ready in Layer X" → selects that layer tab and scrolls to its sidebar.
5. Lowest unlocked layer with no agent on → "Turn on Layer X agents" → selects that tab and focuses its "Turn on the N recommended" button.
6. Otherwise → "Your agents are working. See what they did." → GCC.

Collaborators (view only) don't get the card: every target is owner-only.

**D2. Badges.** *Start here* = the lowest unlocked layer that isn't finished; *Next* = the next unlocked layer after it. "Finished" = at least one agent on and every on agent done (`sp_badge_finished_rule` can relax it to "any done"). Locked layers never get a badge.

**D3. Default layer** (no `?layer=`): the prompt suggests the *Next* layer. I recommend **Start here** instead, because that is where the member's next action is, and *Next* can be a locked or empty layer for a new member. It's a setting either way.

**D4. Opportunity scale.** Automatic (largest high end in the selected layer, rounded up to `sp_opp_scale_round_usd`) unless Admin sets a fixed max. Per layer, so a Layer 1 bar isn't flattened by a Layer 4 number.

**D5. Opportunity → agents ("Build this with agents").** There is no mapping today; opportunities are free text from the model. Proposal: a deterministic match, no model call. Score each agent of the layer by its `agents.json` `expertise_relevance` keywords and its label against the opportunity's name, description and channels; keep those at or above `sp_agent_match_min`, at most `sp_recommended_n`; if none match, use the layer's recommended set. The button scrolls to the sidebar and marks those agents ("For this opportunity"), where the member turns them on with the normal switches. It does not turn anything on by itself.

**D6. Format line.** Use the stored "Automation · Launch in N weeks" now. Format, duration and audience size would need new generation fields and a second migration; I suggest not adding them in this project.

**D7. Headline.** Generate an `analysis_headline` with the bullets (same call, same column). Fallback: the layer's short name ("Leveraged Income").

**D8. Layers: toggle-all, not partial fetch.** Render all five panels server-side and show one. The data is small (3–5 opportunities and ~10 agents per layer), the print stylesheet needs all five anyway, a tab switch is instant and works without JS, and there's no second endpoint to secure. The cost is a heavier first HTML (estimate under 60 KB uncompressed).

**D9. Lock enforcement.** The activate and save endpoints don't check locks today (only the UI does). The new page never offers a switch on a locked agent. Adding a server-side check changes Manage Agents and World behaviour too, so I'd leave it out of this project; say if you want it.

**D10. Workflow.** The prompt says "never commit to main" and "don't push or open a PR unless I ask". This repo's main branch is `master`; I'll keep every phase on `feat/simulation-page-v2`, commit locally per phase, and push only when you ask.

---

## 7. Algorithms to Live By

- **Explore / exploit.** The top opportunity is opened because it is the best-known bet (exploit); the others stay one click away as collapsed rows, so exploring costs one tap rather than a scroll past walls of text.
- **Why sort by the high end.** Members come to this page to see how far a layer can go; the high end is that ceiling, and the range bar shows the low end beside it, so a wide, uncertain range is visible rather than hidden by the sort. Sorting by the middle would bury a long-tail opportunity that may be the reason the layer is worth doing; sorting by the low end would reward timid estimates. Ties break by name, so the order is stable.
- **Bounded choice.** "Turn on the N recommended" with an Admin-set N (default 3) limits the choice to a few good options. A lower N means less to weigh; the full list stays under it for members who want more.
- **One next step.** A fixed priority order gives one sentence and one button instead of a dashboard of to-dos: always the cheapest unblocking action first (approve what's waiting before starting more).

---

## 8. Test plan

**View-model unit tests** (`test_simulation_page.py`, in-memory SQLite, fictional data):
- next step: each of the six rules wins in order; counts are right; collaborator gets none;
- badges: new sim (Start here L1, Next L2), L1 finished (Start here L2), locked L4/L5 never badged, `any_done` rule;
- default layer: URL value wins, bad URL value falls back, each `sp_default_layer` choice;
- opportunities sorted by high end desc, nulls last, stable on ties; scale automatic + rounding + fixed max;
- recommended selection: only recommended, in layer, not on, not locked, capped at N, by score;
- locked agents: prerequisite text, layer lock text, never a switch; root/triggered shown as always on;
- empty layer (no streams / not generated yet); generating sim (placeholders);
- no calibration data → "Not enough data yet", never $0; calibration disabled; partial data (rate only);
- bullets: stored value used; fallback to sentences; never a model call (network blocked in the test);
- channel splitting; agent match (D5) deterministic.

**Page tests**: owner 200; accepted collaborator 200 with no switches, no bulk button, no next step; stranger 403; revoked 403/404; unconfirmed owner still redirected; `?layer=3` selects L3; `tier_upgraded&run_agent&run_layer` still auto-dispatches; compliance phrases; estimate label once per section + "How we estimated this" per opportunity (updated `test_compliance.py`); SME Console link still present (`test_guide.py`); query count ≤ 93.

**Interactions** (Playwright over the test client, no server): tabs with arrow keys + `aria-selected` + URL update without reload; accordion `aria-expanded`; switch on/off through the real endpoint, counts/bars/next step update, failure reverts the switch and shows the error; bulk enable confirmation lists the agents; More menu opens/closes with Escape; slide-over Run; 1440px and 390px screenshots (complete sim with L2 selected, new sim, drafts waiting); horizontal tab scroll keeps the selected tab visible; 44px targets.

**Quality**: all existing suites; Lighthouse accessibility ≥ 95 at both widths (if Lighthouse is unavailable locally, axe-core via Playwright as the closest check, stated in the report); Export PDF bytes/text before vs after (export template unchanged, so identical); print preview shows every layer and opportunity expanded with disclaimers; query count logged here.

## Phase 2 notes (2026-12-28)

- Built: `sim_page_config.py`, `sql/098`, `SimulationLayer.analysis`, `layer_summary.py`, generation/refine hooks,
  `legal_text` sp_* strings + `bodies()`/`render()`, `simulation_page.build_simulation_page()`,
  Admin → Platform → Simulation Page (`/admin/simulation-page`, `/api/admin/simulation-page/settings`),
  `backfill_analysis_bullets.py`, `test_simulation_page.py` (134 checks).
- Layer icons kept (user request): `simulation_page.LAYER_ICONS` 💼 🎤 📖 📈 🛡️, same as the current page,
  exposed as `tab.icon` and `panel.icon`.
- Backfill has no `--llm` mode: a cost estimate would need hardcoded token prices. It stores the first
  sentences of the narrative; refines and new generations store the model's own headline + bullets.
- Event-triggered agents are not counted in "Agents ready to run in Layer X" (they run when their event fires).
- Count strings reworded to read correctly for 1 or many ("Review drafts (N)", "Agents ready to run in Layer X: N.").
- Confidence card shows the weakest tier among the shown numbers (never overstates).
- Query count: 14 per build on a fresh simulation, 10 with work in progress (baseline 93 per visit).

## Phase 3 notes (2026-12-28)

- `detail.html` rewritten as a shell + partials `_sp_header`, `_numbers`, `_layer_tabs`, `_layer_panel`,
  `_opportunity`, `_agents_sidebar`; `static/css/simulation_page.css`; `static/js/simulation_page.js`;
  `static/js/agent_run.js` (Configure & Run moved out; "Deploys to" from agents.json integrations).
- Switches and "Turn on the N recommended" save through `PUT /api/simulations/<id>/agents` (the Manage
  Agents edit-mode endpoint), then re-render the live parts from a new read-only
  `GET /simulations/<id>/page-state` (owner or collaborator; HTML fragments rendered from the same partials).
- Running agents: the page refreshes page-state every 10 s while any runs (was `/pyramid`).
- Generating: recover call + poll `/api/simulations/<id>` every 3 s, reload as layers arrive (sse.js targeted
  an old structure; it stays for the resume page).
- `legal_text.get` caches per request (one query per key per page, was one per call).
- `_estimate.html` gains `show_label` (default True everywhere else); this page shows the label once per
  section header; `test_compliance.py` assertion updated to that rule.
- Badges ignore event-triggered agents (they would keep a layer unfinished forever). Triggered agents keep
  their manual Run button (the old page allowed it).
- New draft string `sp_confidence_empty`.
- Deleted: `simulations/_calibration_summary.html` (only this page used it; `/calibration` endpoint kept).
  Now unused, kept: `GET /api/simulations/<id>/pyramid` (listed for removal in the report).
- Query count: page 41 (was 93 incl. /pyramid + /calibration); view-model build 16–20.

## Phase 4 notes (2026-12-28)

- Results and screenshots are in `SIMULATION_PAGE_V2_REPORT.md`. Lighthouse a11y scores 96 for all three states at 1440 and 390; the only failure is the site logo, a logotype that's exempt. axe found 0 violations in page content.
- Fixed:
  - the Stripe return now dispatches once (sequential poll);
  - `run_layer` opens the agent's layer;
  - print restores the details it opened, even when `beforeprint` fires twice.
- Query count holds at 41 per page view (baseline 93).
- Export PDF HTML is byte-identical to master.
