# Manage agents v2 — plan

The page is `/simulations/<id>/setup` ("Choose your agents"), on branch `feat/manage-agents-v2` (from master `4acaf7e`). The source is `docs/CLAUDE_CODE_PROMPT_Manage_Agents_Page.md`. The spec runs in one pass, so this plan records the decisions as they were made.

## 1. Inventory

| Piece | Where it lives today |
|---|---|
| Route | `pages.simulation_setup` in `app/blueprints/pages/routes.py`. Owner only (`first_or_404`). |
| Old view | `agent_selector.get_selector_data(sim)`. It **could call Haiku on page load**: personalised descriptions were regenerated when the cache was empty or the zones changed. |
| Old template | `simulations/agent_selector.html`: one file holding inline CSS and JS, with an accordion of layers and toggle switches. |
| Agents | `config/agents.json` via `agent_registry.get_all_agents()`: 49 agents (L1 11, L2 8, L3 10, L4 10, L5 10). |
| Prerequisites | `agent_registry.ACTION_PREREQUISITES` / `prerequisites`. |
| Parameters | `prompt_form` per agent (`key`, `label`, `type` text/textarea/select, `options`, `required`). Every agent has at least one required field (98 in total). |
| Parameter store | `AgentContext` (per simulation and layer; layer 0 is shared). Saved by `PUT /api/simulations/<id>/agents/<key>/params`. |
| Recommendations | `sim.agent_relevance_scores`: keyword scoring with no model, cached on the simulation; `recommended` means a score ≥ `RELEVANCE_THRESHOLD`. |
| Templates ("I am a…") | `agent_selector._PERSONA_DEFAULTS` (Consultant, Engineer, Creative, Executive, Educator). |
| Layer names, descriptions, unlock text | `agent_selector.LAYER_NAMES`, `LAYER_DESCRIPTIONS`, `LAYER_LOCK_CONDITIONS`; unlock rule in `_get_layer_unlock_status`. L4 opens after any L3 agent completes, L5 after any L4 agent completes, or all open with `unlock_all_layers`. |
| Root and triggered | `ROOT_AGENT_ID` (`rate_card`, always on) and `TRIGGERED_AGENT_IDS` (proposal, SOW, agreement, negotiation script, speaker rider). |
| "AUTO" badge | Marks the five triggered agents. `agent_triggers.py`: they are dispatched only when an event is seen (a reply, a Cal.com booking, a PandaDoc signature) and they **draft a document**. Sending still goes through EXEC-001 approval, so AUTO does *not* mean "sends without approval". |
| Save endpoints | `POST /api/simulations/<id>/agents/confirm`: sets `selected_agents` and `agent_selection_confirmed_at` ("Launch"). `PUT /api/simulations/<id>/agents`: sets `selected_agents` only ("Save changes"; the simulation page switches use it too). Neither checked locks on the server. |
| What "launch" starts | Confirmation makes the orchestrator use exactly the saved picks (`layer6._get_eligible_agents`). Cycles themselves run on the member's Growth Command Center schedule (`Layer6Config.is_active`). Launch does not start a cycle. |
| Admin settings pattern | `sim_page_config` (platform_settings rows, typed, audited), rendered generically at `/admin/simulation-page`. |
| Wording counsel reviews | `legal_text` DRAFT keys. |
| Links into the page | Simulation page: sidebar "Manage all agents" and the More menu ("Manage Agents"); the World panel (`wealth_world.js`); the redirect from `/simulations/<id>` for an unconfirmed owner with no cycles. All use the plain URL, and they still work. |

## 2. Design element → data source

| Design element | Source | Gap and how it's filled |
|---|---|---|
| Eyebrow "ROLE · WEALTH SIMULATION" | `sim.name` in caps | — |
| Intro line | `legal_text` `ma_intro` (DRAFT) | New key, wording from the spec |
| "Use the AI picks" | stored `agent_relevance_scores` (`recommended`) | Hidden when none are stored or when Admin `ma_show_ai_picks` is off |
| Template select | `_PERSONA_DEFAULTS` | — |
| Layer list states | counts computed from the picks and missing details | "Needs details" is a new concept; see D3 |
| Layer icons | `simulation_page.LAYER_ICONS` (💼 🎤 📖 📈 🛡️) | Added at your request so the two pages match |
| Locked text | `LAYER_LOCK_CONDITIONS` | — |
| Panel eyebrow, name, description | counts; `LAYER_NAMES` with the "L3 ·" prefix removed; `LAYER_DESCRIPTIONS` | — |
| Chips | counts from the same state | — |
| Row "Recommended" | stored scores | — |
| Row "Ready" / "Needs N details" | `prompt_form` `required` + `AgentContext` + the prefill rules | D3 |
| Row lock "Needs <name>" | `ACTION_PREREQUISITES` + completed actions + picks | Display names via `display_name()`, never keys |
| "Runs on its own" (was AUTO) | `TRIGGERED_AGENT_IDS` | Shown as its own small "Starts on its own" group; D5 |
| Save bar line | counts | Empty-layer line kept as a calm sentence |
| "Save and launch" note | `legal_text` `ma_launch_note` | New, so the member knows what launch does |

## 3. Files

- **Rewritten:**
  - `app/templates/simulations/agent_selector.html` (same filename, same route);
  - `pages.simulation_setup`.
- **Added:**
  - `app/services/manage_agents_page.py` (view-model plus the server rules);
  - `app/templates/simulations/setup/` with `_start_bar`, `_layer_list`, `_layer_panel`, `_agent_row`, `_param_fields` and `_save_bar`;
  - `app/static/css/manage_agents.css`;
  - `app/static/js/manage_agents.js`;
  - `test_manage_agents.py`.
- **Changed:**
  - `simulations/routes.py`:
    - lock check on `PUT /agents` and `POST /agents/confirm`;
    - needs-details check on confirm;
    - parameter validation;
    - new `POST /agents/start-from`.
  - `agent_selector.prepare_selector_cache`.
  - `tasks/simulation.py` and `simulations/sse.py` (call it when a simulation completes).
  - `sim_page_config` (`ma_*` settings).
  - `legal_text` (`ma_*` DRAFT wording).
  - `admin/simulation_page.html` (subtitle).
  - `simulation_page.js` (shows the server's plain message when a switch is refused).
- **Deleted:** nothing. The old template was replaced in place. `get_selector_data` stays because `GET /api/simulations/<id>/agents/selector` still uses it.
- **No new tables and no migration.**

## 4. Every current feature has a place

| Current feature | New place |
|---|---|
| Templates ("Load a starting template") | Start bar: the select and **Apply** (server call, nothing saved until the member saves) |
| AI recommendations | Start bar: **Use the AI picks**, plus "Recommended" pills and **Pick recommended** per layer |
| Select recommended (per layer) | **Pick recommended** |
| Clear all (per layer) | **Clear** |
| Parameters (expander + "Save parameters") | Inline fields when details are missing; **Settings ▾** otherwise; autosave (no button) |
| Prefilled suggestions | Shown as placeholders ("Suggested: …") when Settings opens, from the same read-only endpoint |
| Prerequisites ("Requires X — turn it on") | Lock line "Needs <name>" with **Pick both**; on a picked row, "Pick <name>" |
| Layer locks | Locked layer entries (dashed, padlock, unlock text) |
| Agent locks | Locked rows (dashed, padlock, reason) |
| Root agent always on | Checkbox ticked and disabled, with an "Always on" pill |
| Triggered agents (AUTO) | "Starts on its own" group with a plain explanation |
| Empty-layer warning | A calm line in the save bar |
| Launch | **Save and launch** (same confirm endpoint) |
| Save changes (edit mode) | **Save for later** (same PUT endpoint) |
| L5 admin switch notice | Kept at the top |

## 5. Decisions

- **D1. Only the server decides locks.** `PUT /agents` and `POST /agents/confirm` refuse any agent the save would *add* if its layer is locked, or if a prerequisite has neither run nor been submitted with it. Agents already in the member's selection are never refused, so legacy picks aren't lost. This also closes the simulation page's open item D9.
- **D2. A prerequisite picked on the page unlocks its dependents at once.** The server accepts both in one save, so "Unlocks when you save" is never needed. Instead the row offers **Pick both**, or "Pick <name>" on a picked row whose prerequisite was removed. Unpicking a prerequisite also unpicks what depends on it, and the page says so.
- **D3. "Needs details" means a required field nothing can fill.** At dispatch, the prefill engine fills empty fields from saved answers, earlier outputs and resume and zone rules, so an agent never actually waits for a detail. Blocking launch on every empty required field would stop nearly every member (98 required fields). So a field "needs details" only when it is required, not saved, and the engine's own rules (zone, resume, platform defaults) give it no value. Those rules read no database rows, so this is cheap. Measured on the registry: without a resume, 31 of 98 required fields; with one, 25. They are the genuinely personal facts: client name, prices, list size, income. Triggered agents are excluded, because their event supplies the details. Launch waiting for these is an Admin setting, `ma_launch_needs_details` (default on; off restores the old behaviour). The note under the fields says what is true: "This detail can't be filled in from your resume, so launch waits until it's filled in."
- **D4. No model call on page load.** Personalised descriptions are generated once when a simulation finishes (`prepare_selector_cache`, in the task and SSE recovery paths) and only read here, with a fallback to the agent's template description. The completion "heal" inside `GET /api/simulations/<id>` doesn't generate them, because pages poll that URL. Relevance scores are pure keyword scoring and are still computed and stored on first view if missing, as before.
- **D5. AUTO becomes "Starts on its own".** The five triggered agents draft when something happens; every send still needs approval. They are always on and the member can't change them, so they sit in a small group under the rows, with the explanation, and stay out of the counts and chips. Recorded for counsel.
- **D6. Counts exclude the triggered agents** in every place (layer list, eyebrow, chips, save bar). The root agent counts, because it is a real pick that runs.
- **D7. Row order is fixed when the page loads** (picked, recommended, available, locked; ties keep the registry order). Rows don't jump while the member ticks them.
- **D8. "Save for later" never launches.** On an unconfirmed simulation, picks are saved without the confirmation date, and the page then shows the saved picks rather than the recommendation. Other surfaces are unchanged.
- **D9. Locked layers are not sent on save,** as the old page didn't send them (only enabled toggles were collected). A save never *adds* a locked agent (D1).
- **D10. Parameters autosave** (debounced 700 ms; this timing is technical, not a business value) to the existing endpoint. That endpoint now validates per field: select values must be on the list, and answers are capped at Admin `ma_param_max_chars`. Errors show under the field.
- **D11. Settings added:** `ma_default_layer` (first_empty | first), `ma_show_ai_picks`, `ma_launch_needs_details`, `ma_param_max_chars`. They sit in the existing simulation-page settings group (one Admin page).
- **D12. Warning text uses the existing `--warn-text` token** (#8A4A06, which passes 4.5:1) rather than adding #8A5300. The spec asks for existing variables first.
- **D13. Design comparison:** the design link is a private claude.ai artifact and can't be fetched from here. The layout follows the spec's written description. See the report.

## 6. Algorithms to Live By

- **Picked rows first is caching.** The working set stays at the top, where the member looks again.
- **Recommended defaults are explore/exploit.** Start from the exploit picks (stored AI picks or a template); everything else is one click away.
- **One layer at a time reduces search cost.** Five short lists instead of one list of 49.
- **"Pick both" resolves a dependency in one step,** instead of sending the member on a scavenger hunt for the prerequisite.

## 7. Query count

The old page took 30 queries on a warm load (`.ds_tmp/ma/baseline.py`). The new page takes 28, and the test checks it stays at 30 or fewer.
