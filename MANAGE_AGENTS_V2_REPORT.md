# Manage agents v2 — report

The page is `/simulations/<id>/setup`, on branch `feat/manage-agents-v2` (from master `4acaf7e`). The commits are local only; nothing is pushed. The plan and decisions are in `MANAGE_AGENTS_V2_PLAN.md`; the counsel questions are in `COUNSEL_REVIEW_MANAGE_AGENTS.md`.

## What shipped

- **Same route and URL.** The page is rebuilt in place: a view-model (`manage_agents_page.build_setup_page`), six partials, `manage_agents.css` and `manage_agents.js` (vanilla).
- **Header:**
  - Back link.
  - Eyebrow "ROLE · WEALTH SIMULATION".
  - Heading **Choose your agents**.
  - Intro: "They draft; you approve every send. You can change this any time."
  - The "We recommended N agents" sentence is gone.
- **Start bar:** **Use the AI picks for my expertise** (hidden when no picks are stored), or a template (a labelled select) with **Apply**. Either replaces the current picks after a confirm if anything is unsaved. Both are server calls that read stored data and save nothing.
- **Two columns:**
  - **Layer list.** Each entry shows the layer's icon (💼 🎤 📖 📈 🛡️, the same as the simulation page) and one of these states:
    - *done*: tick;
    - *current*: layer blue with a gold badge;
    - *needs attention*: amber;
    - *empty*: "None picked yet";
    - *locked*: dashed, padlock and the unlock condition.

    It uses `aria-current`, keeps `?layer=N` in step with `replaceState`, and becomes a sideways row under 900px.
  - **Layer panel:**
    - eyebrow "LAYER 3 · 2 OF 10 PICKED", the name with its icon, and the description;
    - **Pick recommended** and **Clear**;
    - chips All / Picked / Available / Locked (`aria-pressed`, live counts);
    - rows ordered picked → recommended → available → locked.
- **Rows:**
  - real checkboxes with labels and a "Recommended" pill;
  - picked rows are blue with "Ready";
  - **Needs N details** rows are amber, with their fields inline in a two-column grid (one column on a phone) and autosaved;
  - other picked rows show **Settings ▾**, with the suggestions as placeholders;
  - locked rows are dashed with "Needs <display name>" and **Pick both**;
  - the old "AUTO" badge is now a "Starts on its own" group with a plain explanation;
  - footer links to the previous and next layers, or "Layer 4 is locked".
- **Sticky save bar:**
  - "N agents picked across M layers · K need details · unsaved changes";
  - a calm empty-layer line;
  - **Save for later** and **Save and launch**, with a note saying what launch does.

  Launch with missing details stops and focuses the first missing field, and says how many are left. The page warns before you leave with unsaved picks.
- **Server rules:**
  - `PUT /agents` and `POST /agents/confirm` now refuse any newly added locked agent, with a plain message. This closes the simulation page's open item D9, and the simulation page's toast now shows that message.
  - Confirm refuses launch while a picked agent has a required detail nothing can fill (Admin switch `ma_launch_needs_details`).
  - The parameter endpoint validates each field: select values must be on the list, and answers have a length cap.
  - New: `POST /agents/start-from`.
- **No model call on page load.** Personalised descriptions are now generated once when a simulation completes, and only read here (decision D4).
- **Admin:** four `ma_` settings on the existing Simulation page settings screen.
- **Counsel wording:** ten `ma_` DRAFT strings in `legal_text`.
- **No migration and no new tables.**

## The decisions to look at first

- **D3, "needs details".** A required field counts only if it isn't saved *and* the prefill engine's own rules can't fill it. Agents never actually wait at dispatch (the engine fills fields), so blocking launch on every empty required field would have blocked nearly everyone. The flagged fields are the personal facts: client name, prices, list size, income. The setting `ma_launch_needs_details` turns the launch block off, which restores the old behaviour.
- **D2, Pick both.** A prerequisite picked on the page unlocks its dependent at once, because the server accepts both in one save. So "Unlocks when you save" never appears. Unpicking a prerequisite also removes what depends on it, and the page says so.
- **D5, AUTO.** The five triggered agents draft when an event happens and still need approval to send. They're always on and stay out of the counts.

## Screenshots

These are local, in `.ds_tmp/ma/` (not committed), at 1440 and 390:

| State | Files |
|---|---|
| New simulation with AI picks | `new_1440.png`, `new_390.png` |
| Nothing picked | `none_1440.png`, `none_390.png` |
| Picked agent missing details | `needs_1440.png`, `needs_390.png` |
| Layers 4 and 5 locked | `locked45_1440.png`, `locked45_390.png` |
| (extra) Layer 4 open after a Layer 3 sale | `l4open_1440.png`, `l4open_390.png` |

**Design comparison:** not done. The design link (claude.ai artifact) is private and can't be fetched from here. The build follows the spec's written layout. Send an export (PNG or HTML) and I'll compare and fix the differences.

## Results

**Tests.**

| Suite | Result |
|---|---|
| `test_manage_agents.py` (new) | 74 / 74 |
| test_simulation_page | 171 / 171 |
| test_compliance | 162 / 162 |
| test_world | 117 / 117 |
| test_run_videos | 97 / 97 |
| test_contact_masking | 91 / 91 |
| test_security_fixes | 77 / 77 |
| test_calibration | 67 / 67 |
| test_guide | 66 / 66 |
| test_cycle_admin | 60 / 60 |
| test_agent_pipeline | 52 / 52 |
| test_partner_payouts | 51 / 51 |
| test_agent_execution | 44 / 44 |
| test_bio_quick_wins | 37 / 37 |
| test_artifact_actions | 33 / 33 |
| test_compliance_phrases | 30 / 30 |

`test_manage_agents.py` covers:
- layer states, the default layer, row order, lock reasons by display name, needs details, AI picks absent, and only L1 open;
- save for later, launch blocked by missing details, a forged locked agent refused, apply template and AI picks, parameter validation;
- the counts-agree test on the rendered HTML: the save bar total equals the sum of the layer list, the eyebrows equal the list, and the chips equal the eyebrows;
- the query count.

**Accessibility (Lighthouse 13.9.1).**

| State | 1440 | 390 |
|---|---|---|
| New simulation with AI picks | 96 | 96 |
| Nothing picked | 96 | 96 |
| Missing details | 96 | 96 |
| Layers 4 and 5 locked | 96 | 96 |

The only failing audit is the gold "SI" in the shared site logo. It's a logotype, so it's exempt, and it's the same on every page. axe found 0 violations in the page itself, including with Settings open and a chip filter applied.

**Keyboard only:** 52 of 52 checks pass at 1440 and 390. Focus is visible on every stop.
- Tab reaches the layer list; Enter switches the panel, moves focus to its heading and updates `?layer`.
- Chips toggle with Enter and the filter applies.
- Space ticks a checkbox and the save bar updates.
- Typing in a parameter field autosaves it.
- **Pick both** works and focus lands on the agent.
- **Save for later** saves ("Nothing was started").
- **Save and launch** with missing details focuses the first missing field and sends nothing.

**Layout:** no sideways scrolling at 390 or 1440, and no script errors.

**Query count:** 30 → 28 on a warm load.

## Open items

1. **Design comparison** is pending an exported copy of the design.
2. **Counsel review** of the `ma_*` DRAFT strings in `COUNSEL_REVIEW_MANAGE_AGENTS.md`. In particular: whether "AI picks" reads as advice, and whether members should be able to switch off the agents that start on their own.
3. **Existing simulations with no stored descriptions** show the template descriptions. They get personalised ones only through a new simulation. Running `prepare_selector_cache` for old simulations would be an optional backfill with model calls; I haven't done it.
4. **Site logo contrast** (the gold "SI") is the only thing keeping Lighthouse at 96.
5. **Deploy:** code only, no SQL.
