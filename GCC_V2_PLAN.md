# Growth Command Center v2 — plan

Branch `feat/gcc-v2` (from master `33a8f31`). Spec: `docs/CLAUDE_CODE_PROMPT_GCC_Rebuild.md`.
The approved design (claude.ai artifact) is private and could not be opened from here; the
layout follows the spec's written description of each artboard. See "Open items".

## 1. Inventory (what exists today)

| Piece | Where | Notes |
|---|---|---|
| Member GCC route | `pages.gcc_view` `/simulations/<id>/gcc` | One request renders all 8 tabs into `simulations/layer6.html` (4,061 lines: CSS, markup, ~1,900 lines of inline JS). |
| Advisor GCC route | `pages.advisor_gcc_view` | Partner coaching view; also renders `layer6.html` with `advisor_mode`. |
| Legacy `/layer6` | `pages.layer6_view` | 301 to `/gcc`. |
| Share view | `/share/layer6/<token>` → `layer6_share.html` | Read-only agent network; includes `_agent_network.html`. |
| World (map) | `_wealth_world.html` + `static/js/wealth_world.js` (1,520 lines, SVG) | Data `GET /api/simulations/<id>/world` → `world_service.build_world` (cached). Drawer form, Activate, Peers overlay (`/peers`, `/peer-stream`, `/api/blends/<id>/decision`), Auto/Reset/Run animation, zone theme. |
| Cycle replay | `static/js/world_replay.js` (169 lines) | Reads `GET /cycles/<cycle_id>/run-video` (storyboard); drives the board through `window.WealthWorldReplay` (`ready/show/focus/pulse/stopAuto/reduced`); mounts its bar after `#wewRoot .wew-bar`; `?tab=network&replay=<id>`. |
| Run video widget | `static/js/run_storyboard.js` | Mounted in an expanded cycle row; "Replay on World"; make/share video. |
| Agent network graph (the DAG/system graph) | `_agent_network.html` (modal markup + dark CSS) + `agent_network.js` (D3) + `swimlane.js` | `GET /layer6/network`, node/edge inspectors, T1–T7 tier filter, zoom ±/fit, Reset, Diff (`/layer6/cycles/compare`), Share, Run Now, live SSE. Shown inline in the old "List" view. |
| Orchestrator diagram (run order DAG) | `_orchestrator_diagram.html` + `orchestrator_diagram.js` | Harvest/Score/Schedule/Report SVG, step modal (connector table, score table, **Action DAG** `#dagSvg`, report), cycle selector, explore/exploit toggle (`PUT /layer6/phase`), Run Now, Share. Data `GET /layer6/cycles/<id>/detail`. |
| Cycle history | inline JS in `layer6.html` | `GET /layer6/cycles/summary?page=` (10 a page), `GET /layer6/cycles/<id>/activity` (agents, emails, contacts, steps, bookings), Diff (`GET /layer6/diff`). |
| Journey | inline JS | `GET /api/simulations/<id>/journey`. Focus "Suggested action" = top *queued* L1 agent in the latest cycle, else the first in-progress, else the first agent defined for L1 — none of these checks completion, hence the bug. Per-layer "0 of 0 agents" = agents dispatched in the latest cycle only. |
| Action Queue | server-rendered `ActionItem`s + SME card | Dismiss, social-post approve/reject, SME apply/dismiss. |
| Escalations | `GET /layer6/escalations`, approve/reject endpoints, detail modal | |
| Approvals (EXEC-001) | `PlanStep.approval_status='pending'` (+ `ActionApproval` history), `POST /api/plan-steps/<id>/decision`; draft variants `ArtifactUnit` | `simulation_page._pending_approvals` already counts escalations + plan steps + draft variants. |
| Income | `Layer6Outcome`; "+ Log income" was `alert('coming soon')`; `POST /layer6/outcomes` exists | |
| Momentum | `Layer6Momentum`; `POST /layer6/momentum` (no validation: `"abc"` → 500) | |
| Video overview | Visuals tab; `/api/voice/simulations/<id>/generate-script`, `/create-video`, `/api/voice/videos/<id>` (stream, embed, share-caption, delete) | |
| Settings modal / Ask Simi | inline in `layer6.html` | `/layer6/config`, `/layer6/suggest`, `/layer6/pause|resume`, `/simi/*`. |
| Run cycle | `POST /layer6/run` | Owner only; 400 when Layer 6 is paused; 404 without a config; Redis cycle lock → `skipped`. Duplicated in 4 places (Journey, Cycle, Visuals diagram, network header) plus the World's client-side animation "Run cycle". |
| Admin settings pattern | `sim_page_config._SPEC` (platform_settings, typed, validated, audited), rendered by `/admin/simulation-page` | Wording in `legal_text` DRAFT keys. |
| Links into the GCC | `simulation_page` (`?tab=journey`), `detail.html`, notifications/emails (`?tab=queue`, `?tab=escalations`, `?tab=network&replay=`, `?tab=cycle&cycle=`), Simi `navigate_to_tab`, integrations (`?tab=queue`) | Full list in section 6. |

Baseline query counts (warm, page render plus the requests the tab makes when opened), seeded
simulation with 10 cycles: Journey 58, Action Queue 49, Escalations 50, Income 49, Momentum 49,
Cycle 90, Visuals 49, World 51, List 54.

## 2. Design element → data source

**Shared header** (`build_gcc_header`)
| Element | Source |
|---|---|
| ← Simulation | `pages.simulation_detail` |
| Title | `Simulation.name` |
| "Cycle 10 of 30 · Exploring" | latest `Layer6Cycle.cycle_number`; `Layer6Config.active_cycle_limit` (where the 30 lives today); phase word from `Layer6Cycle.phase` (explore → Exploring, exploit → Focusing); `Simulation.lifecycle_phase` maintenance/dormant shows Maintenance / Paused instead |
| Next cycle in 16h 6m | latest cycle start + cadence hours (same table the Journey endpoint uses); Paused when `Layer6Config.is_active` is false; Running now when the latest cycle has no completion time |
| Run cycle now | `POST /layer6/run` (unchanged) |
| Ask Simi | `/simi/*` (unchanged) |
| Notifications | `/settings/notifications` |
| Settings | Layer 6 settings modal (unchanged endpoints) |
| Today badge | `needs_you` total (one function, below) |

**Today** (`build_gcc_today`)
| Element | Source |
|---|---|
| Needs you: Drafts to approve | pending `PlanStep`s (EXEC-001) + draft `ArtifactUnit` variants + active approval `ActionItem`s (`social_post_approval`, `agent_approval_required`) |
| Decisions | escalated `Layer6ActionQueue` rows + other active tier 1–2 `ActionItem`s |
| Expert suggestions | `sme_console_service.pending_recommendations(user, sim)` |
| Inline items | the same rows, newest first, `gcc_needs_inline` (Admin) at most; existing endpoints for approve/reject/apply/dismiss |
| Updates (tier 3–4 action items) | active `ActionItem`s that only inform; dismissable; not counted |
| Suggested next step | `world_service.suggest_next` (the orchestrator lens) minus completed agents and recent dismissals |
| Turn it on / Not now | Manage Agents endpoints (`PUT /agents` when the selection is confirmed, `POST /agents/confirm` when not) / `POST /simulations/<id>/gcc/suggestion/dismiss` (AuditLog row, no table) |
| Last cycle | latest `Layer6Cycle` (`user_insight`, else `orchestrator_reasoning`), its queue rows, `AgentAction`s, current `ArtifactVersion` for Open/PDF |
| Where each layer stands | `gcc_page.engine_counts` (world nodes: on / done / waiting per layer, lock condition) |
| Confirmed income | `Layer6Outcome` sum (all time) |
| Your Simi expert | `sme_console_service.expert_card` + photo from the expert's own profile when linked |
| Exploring, then focusing | `Layer6Config.explore_phase_end_month` and latest cycle number / phase |

**Activity** (`build_gcc_activity`) — `Layer6Cycle` pages (size `gcc_cycles_page_size`), each with its
queue rows (one query per page), `AgentAction`s, `ArtifactVersion`s, `RunVideo` (duration), gap
dividers (`gcc_cycle_gap_days`). Step cards: Gather = `actions_scored` / connectors; Rank =
`actions_scored`; Run = `actions_dispatched`, escalations; Report = completion time. Detail modals
and the run-order DAG = `GET /layer6/cycles/<id>/detail` (unchanged). Activity sections =
`GET /layer6/cycles/<id>/activity`. Compare = `GET /layer6/diff`. Share = `POST /layer6/share`.

**Results** (`build_gcc_results`) — Confirmed: `Layer6Outcome` (all time, this month, by layer);
Simulated per month: `world.totals.monthly_income`; Leading signals: latest `Layer6Momentum`;
Income received: last 20 `Layer6Outcome`s.

**Agents** (`build_gcc_agents(view)`) — Table and Map: `world_service.build_world` nodes, edges,
suggestion, layers (lock conditions); "Needs details": `manage_agents_page.missing_details`;
Last ran: latest `AgentAction` per type. How Simi runs: the network node catalog and
`_node_states_for_cycle` for the latest cycle (ticks); full graph: `GET /layer6/network`
(unchanged) on demand.

**Videos** (`build_gcc_videos`) — `SimulationVideo` history, voice state (`User.elevenlabs_voice_id`,
`voice_training_paid_at`), `RunVideo` rows per cycle (when Run Videos is on).

## 3. Files

Added
- `app/services/gcc_page.py` — view models, shared counts, redirects, gap logic, money labels.
- `app/services/gcc_codes.py` — the one code → plain-label map.
- `app/templates/simulations/gcc/` — `base.html` (header, tabs, shared modals), `today.html`,
  `activity.html`, `results.html`, `agents.html`, `videos.html`, partials `_cycle.html`,
  `_cycles_page.html`, `_needs.html`, `_agents_table.html`, `_agents_map.html`,
  `_agents_how.html`, `_agent_panel.html`, `_settings_modal.html`, `_copilot.html`. The run-order
  DAG lives in a parked panel inside `activity.html` (`#orchPark`) and moves into the cycle that
  asks for it.
- `app/static/css/gcc.css` — light theme for the whole GCC, including restyles of the graph,
  the DAG modal and the replay bar.
- `app/static/js/gcc_shell.js` (header, countdown, Run cycle, settings modal, Ask Simi),
  `gcc_today.js`, `gcc_activity.js`, `gcc_results.js`, `gcc_agents.js` (shared detail panel),
  `gcc_agents_toggle.js` (Turn it on / off), `gcc_map.js` (board filters, peers,
  `WealthWorldReplay` interface), `gcc_how.js` (graph disclosure), `gcc_videos.js`.
- `test_gcc_v2.py`.

Changed
- `pages/routes.py` `gcc_view`: redirects + per-tab render; new fragment route
  `/simulations/<id>/gcc/cycles` (Load more) and `POST /simulations/<id>/gcc/suggestion/dismiss`.
- `layer6/routes.py` `update_momentum`: per-field validation (400 `{error:'invalid', errors}`),
  same contract on success.
- `world_service.suggest_next`: optional `exclude` set (additive).
- `orchestrator_diagram.js`: small public hook `window.OrchDiagram` (`load(cycleId)`, `reset()`)
  over the existing functions; status colours darkened to pass contrast on white.
- `agent_network.js`: reads plain labels from `window.GCC_CODE_LABELS` when present (accessible name
  = label, code, badge state); the canvas SVG is a `group`, not an `img`, because its nodes are
  buttons; the page-wide keyboard shortcuts ignore keys typed outside the inline graph. Light
  colours come from CSS.
- `swimlane.js`: a light palette, used when it renders inside the GCC (`.gcc-graph`); the advisor
  view keeps the dark one.
- `world_replay.js`: `start(cycleId, apiBase, onEmpty)` — the optional third argument is called
  when there is nothing to play, so the Map can say why (same words as the Activity storyboard).
- `_agent_network.html`: canvas containers are `role="group"` (they hold buttons).
- `sim_page_config.py`: `gcc_*` settings. `legal_text.py`: `gcc_*` DRAFT wording.
- Links: see §6.
- Existing tests that requested old tab URLs now request the new ones (`test_world`,
  `test_peer_calibration`, `test_run_videos`, `test_run_videos_auto`, `test_run_videos_share`,
  `test_simulation_page`, `test_guide`); the rules they check are unchanged.
- `simi` client mapping (old tab names ↔ new tabs) lives in `gcc_shell.js`; the server is unchanged.

Deleted — none from the member path that something else still uses. `layer6.html`,
`_wealth_world.html`, `wealth_world.js`, `_orchestrator_diagram.html` stay because the advisor
view (`advisor_gcc_view`) and the share view still render them (see D1).

## 4. Redirects

| Old | New |
|---|---|
| no tab, `tab=journey` | `tab=today` |
| `tab=queue` | `tab=today#needs-you` |
| `tab=escalations` (any `view`) | `tab=today#needs-you` (`view` dropped) |
| `tab=income` | `tab=results` |
| `tab=momentum` | `tab=results#signals` |
| `tab=cycle` | `tab=activity` (`cycle=<id>` kept: opens that cycle) |
| `tab=visuals` | `tab=activity` |
| `tab=network` (`view=world` or none) | `tab=agents&view=map` |
| `tab=network&view=list` | `tab=agents&view=how` |
| `tab=network&replay=<id>` | `tab=agents&view=map&replay=<id>` |
| unknown `tab` | `tab=today` |
| `tab=agents` with no/unknown `view` | `view=table` (no redirect; rendered) |

All other query parameters are kept. Redirects are 302 (a cached 301 caused trouble on this route
before, see `artifact_view/routes.py`).

## 5. Every current feature has a new home

| Feature | New home |
|---|---|
| Journey focus + insight + "Your actions for today" steps | Today: Suggested next step; Last cycle "Why Simi chose this"; the cycle's to-do steps stay under it (stored `cycle_steps`) |
| Journey per-layer accordions | Today: Where each layer stands (counts from the Agents source) + Activity for per-cycle detail |
| ROI bar + Share | Results: Confirmed card (ROI line and Share link kept) |
| Action Queue items | Today: Needs you (counted) and Updates |
| SME expert card + recommendations | Today sidebar card + Needs you "Expert suggestions" |
| Escalations list + detail modal | Today: Needs you "Decisions" (approve/reject inline; detail modal kept) |
| Income tab | Results |
| Momentum tab | Results: Leading signals (autosave) |
| Cycle history accordion, Load more | Activity |
| Cycle Diff | Activity: Compare + Show changes |
| Orchestrator diagram (steps, Harvest and Score modals) | Activity: four step cards; Gather "Show the sources" and Rank "Show the ranking" from real records (D17, D20) |
| Run-order DAG (Schedule step) | Activity: "Show the run order" mounts the existing DAG inline |
| Explore/exploit toggle | Activity header, same `PUT /layer6/phase`, now honoured by the engine (D18) |
| Visuals Run Now / every other Run cycle | Header "Run cycle now" only |
| Visuals/diagram Share, network Share | Activity: Share per cycle; full graph keeps its Share |
| **Cycle replay** | Agents → Map "Replay cycle N" and `&replay=<id>`; Activity "Watch replay"; same `world_replay.js`. As before, only when the World and Run Videos are both on |
| Run video storyboard / make / share | Activity: expanded cycle "Run video" section (`run_storyboard.js`), Videos: Cycle replays |
| World board, drawer, Activate, Peers | Agents → Map (board, detail panel, Turn on/off, Settings → Manage agents, Compare with peers) |
| **Agent network graph (DAG)** — tiers, zoom, reset, Diff, inspectors, node editor, swimlane | Agents → How Simi runs → "Show the full system graph", same `agent_network.js` + `swimlane.js` |
| Video overview | Videos |
| Settings modal, Ask Simi, lifecycle banners | Shared header / base |
| `?tab=cycle&cycle=<id>` (video-ready notice) | Activity opens that cycle |
| `?peers=1`, `?agent=<type>` (world deep links) | Map: opens peers / selects the agent |

## 6. Links into the GCC (updated to the new form)

Updated: `simulation_page.py` (`?tab=escalations` → `?tab=today#needs-you`),
`integrations/routes.py` (`?tab=queue` → `?tab=today#needs-you`), `run_video_service` "video ready"
notice (`?tab=cycle&cycle=` → `?tab=activity&cycle=`), `peer_service`
(`?tab=network&peers=1` → `?tab=agents&view=map&peers=1`), `proactive_alerts_service`
(`?tab=income` → `?tab=results`, `?tab=journey` → `?tab=today`). Links without a tab
(`/simulations/<id>/gcc`) land on Today. `layer6.html` keeps its own old links (advisor view, D1).
Stored notifications that already carry an old URL are covered by the redirects, which are tested
row by row.

## 7. Code → label map (`gcc_codes.py`)

Checked against `_NODE_CATALOG` in `layer6/routes.py`. Two of the spec's guesses were wrong:
**CON is ConvertKit** (an email-list connector), not "Connectors"; **CAL is Cal.com**.

| Code | Catalog label | Plain label |
|---|---|---|
| ORC | L6 Orchestrator | Orchestrator |
| BAY | Bayesian Outcome Model | Ranking |
| EXP | Explore/Exploit Engine | Explore or focus |
| DAG | Dependency Graph | Scheduler |
| ESC | Escalation Queue | Escalations |
| GCC | Growth Command Center | Command Center |
| NUM / ACT / MOM | Numbers / Actions / Momentum panels | Numbers / Actions / Signals |
| APO | Apollo | Apollo contact search |
| LIN | LinkedIn OAuth | LinkedIn |
| CON | ConvertKit | ConvertKit email list |
| CAL | Cal.com | Calendar (Cal.com) |
| STR | Stripe | Stripe payments |
| FIN | Plaid / Alpaca | Bank and brokerage (off) |
| AUT | Autonomy Boundary | Your limits |
| CHN / SPD / QHR | Channels / Spend Ceiling / Quiet Hours | Channels / Spend limit / Quiet hours |
| LOG | Execution Audit Log | Run log |
| L1–L5 | layer names | Active income … Wealth deployment |
| agent codes (APR, CRF, PRC, AGT, …) | registry labels | the agent's display name from `agents.json` (e.g. CRF Course curriculum, PRC Pricing research, AGT Agreement template) |

How Simi runs columns therefore read: **Gather** Apollo (APO), ConvertKit (CON), Your accounts
(LIN · CAL · STR); **Rank** Ranking (BAY), Explore or focus (EXP); **Run** Scheduler (DAG), Your
agents (L1–L5), Your limits (AUT · CHN · SPD · QHR), Escalations (ESC); **Report** Run log (LOG),
Command Center (GCC), Signals (MOM · ACT · NUM).

## 8. Decisions

- **D1 Advisor and share views keep the old templates.** `advisor_gcc_view` (partner coaching
  overlay) and `/share/layer6/<token>` are other audiences with their own rules; the spec covers the
  member GCC. Their templates and scripts are untouched, so nothing they use is deleted.
- **D2 The Map is a new server-rendered board over the same World data.** The light five-lane
  board with cards that become stacked lists under 640px cannot be the fixed-viewBox SVG. The board
  is HTML from `build_world` (same cache, same numbers). The replay engine `world_replay.js` is
  reused unchanged: the board implements the `window.WealthWorldReplay` interface it calls and
  keeps the `#wewRoot` / `.wew-bar` anchors it mounts on.
- **D3 Removed from the Map:** the client-side "Run cycle" animation, Auto, Reset, the zone theme
  select and the Monthly income / Wealth / Cycle boxes. Auto and Reset only drove that animation;
  the theme only changed accent colours (brand tokens now); the header is the one Run cycle.
  The `world_*` motion settings stay in Admin (still read by the share/advisor World if enabled).
- **D4 Agent settings are edited on Manage agents.** The detail panel's Settings opens
  `/setup?layer=N` at that agent; one place to edit parameters, with its validation and autosave.
- **D5 Turn it on / Turn off go through the Manage Agents endpoints:** `PUT /agents` when the
  selection is confirmed, `POST /agents/confirm` when it is not (an unconfirmed simulation runs the
  recommended set, so a plain save would change nothing). Both carry the server lock checks; a
  confirm that hits "needs details" says so and links to Manage agents.
- **D6 Needs you** counts drafts (plan steps, draft variants, approval action items), decisions
  (escalations, other tier 1–2 action items) and expert suggestions. Informational action items
  (tier 3–4) are listed as Updates and not counted, so "Nothing waiting" stays true.
- **D7 Suggested next step = `suggest_next`**, excluding completed agents and suggestions
  dismissed within `gcc_suggest_snooze_days`. Dismissals are AuditLog rows (no table).
- **D8 Simulated value per agent is per month.** `world_service` converts every value with
  `_to_monthly`; the World labelled it "/cy" because its animation treated a cycle as a month. Real
  cycles are daily or weekly, so "/ cycle" would overstate it. Labelled "Simulated · $X / month".
  The rate card's multiplier reads "Lifts your other agents ×1.34".
- **D9 Load more renders HTML on the server** (`/simulations/<id>/gcc/cycles?page=N`, same partial),
  so an earlier cycle expands to the same detail as the latest. The JSON summary endpoint stays.
- **D10 Momentum validation added** (non-negative numbers, opt-in rate 0–100 %), returning 400 with
  per-field errors instead of a 500; the success contract is unchanged.
- **D11 Log income works** through the existing `POST /layer6/outcomes` (it was an alert).
- **D12 Light theme everywhere**, including the system graph and the DAG modal, via scoped CSS
  overrides; no dark variant is needed by either renderer.
- **D13 Ask Simi:** the client maps new tab names to the ones the Simi service knows
  (today→journey, activity→cycle, results→income, agents→network, videos→visuals) and maps
  `navigate_to_tab` results to the new URLs. No server change.
- **D14 Expert card:** no phone or email shown; Message is a `mailto:` to the expert's address (the
  existing contact path); photo from the expert's linked SimiSI profile, else initials.

- **D15 Settings suggestions load on click only.** The old modal called `/layer6/suggest` (a model
  call) when it opened; the new one shows "Suggest settings for me" while unconfigured and calls it
  only when pressed, so no page load or tab switch calls a model.
- **D16 Layer icons kept.** The emoji layer icons stay next to each layer name (as on the
  simulation page), decorative (`aria-hidden`), always beside the text name.
- **D17 The old Harvest and Score modals are replaced, not reused.** The Harvest modal listed every
  connector as "Live" whether connected or not, and the Score modal showed fixed dollar ranges per
  layer with no Simulated label. The member GCC renders its own panels from real records instead
  (D20). The old modals remain in the advisor view (D1).
- **D18 The Explore/Focus switch is honoured (decided 2026-12-29).** `layer6.determine_phase` now
  reads the member's choice: `explore_phase_end_month` 0 = focus from the next cycle, 99 = keep
  exploring until switched back. Any other value (the column default 3, which no screen sets)
  means no choice was made and the schedule applies (explore through cycle 19, shift for 3, then
  focus, re-exploring if yield drops). A member's choice is not overridden by the re-explore rule.
  Activity shows this cycle's and the next cycle's phase with the switch; Today's line follows it.
- **D19 World and Run Videos switches still apply.** With `world_enabled` off the Map is not offered
  (a map link opens the Table), as the old tab fell back to its list. Replay on the Map needs both
  switches, as before. A cycle with nothing to play says why.

- **D20 Gather and Rank panels (decided 2026-12-29).** Each cycle's Gather card has "Show the
  sources": every source with its real state today (Built in / Connected / Needs attention / Not
  connected, and when it last worked), saying plainly that it is today's state; advanced
  integrations appear only once connected. The Rank card has "Show the ranking": every action
  scored that cycle with its real score (0–100), the change since the previous cycle, and the
  layer's range from the simulation's own income streams, labelled Simulated with the note.
- **D21 No AI usage cost for members (decided 2026-12-29).** `/layer6/diff` drops the "Cycle Cost"
  card when the simulation's owner asks; an advisor reading the cycle still gets it. The page
  filters it too.

## 9. Admin settings (`sim_page_config`, prefix `gcc_`)

`gcc_needs_inline` (5), `gcc_cycle_gap_days` (7), `gcc_cycles_page_size` (10),
`gcc_suggest_snooze_days` (14), `gcc_overview_min_seconds` (60), `gcc_overview_max_seconds` (90),
`gcc_autosave_ms` (800), `gcc_last_cycle_items` (6).

## 10. Algorithms to Live By

- **Interrupts first.** Today opens on "Needs you", so a member handles the interruptions in one
  batch instead of polling eight tabs for them.
- **Explore/exploit stays visible.** The header pill, Today's "Exploring, then focusing" bar and the
  Map's suggested card keep the trade-off in view: early cycles try things, later ones focus.
- **Caching.** Activity shows the latest cycle expanded and the rest one line each; gaps collapse to
  a divider; older pages load on demand. Recent first, the rest when asked.
- **One path to one action.** A single Run cycle button replaces five.

## 11. Open items

Decided 2026-12-29: O1 honour the switch (D18), O2 bring Gather/Rank back with real data (D20),
O3 hide the AI cost from members (D21).

- **O4 Activity detail request.** Expanding an earlier cycle calls `/layer6/cycles/<id>/activity`
  once (lazy, cached in the page). No model call.
- **O5 Design comparison.** The design is a private claude.ai artifact the build could not open;
  the pages follow the written spec and the brand rules. A side-by-side check is still to do.
- **O6 Advisor view.** The old page advisers see still has the Harvest "Live" rows and the fixed
  Score ranges (D17). Not changed here.
