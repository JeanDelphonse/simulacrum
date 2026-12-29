# Growth Command Center v2 — report

The page is `/simulations/<id>/gcc`, on branch `feat/gcc-v2` (from master `33a8f31`). The commits
are local only; nothing is pushed. The plan and decisions (D1–D21) and open items are in
`GCC_V2_PLAN.md`. The counsel questions are in `COUNSEL_REVIEW_GCC.md`.

## What shipped

**One header on every tab.** It has:
- the back link;
- the simulation name;
- the pill "Cycle N of M · Exploring" (or Shifting to focus / Focusing / Paused);
- the next-cycle countdown;
- the only **Run cycle now** button, which posts to the existing endpoint with the same limits and
  disabled states and explains why when it can't run;
- Ask Simi, notification settings, and the schedule settings modal;
- five tabs as links with `aria-current`. Today carries a badge with the "Needs you" count.

The header shows no money.

**Today**
- **Needs you:** three counts (Drafts to approve, Decisions, Expert suggestions) that jump to their
  lists. The first `gcc_needs_inline` items are shown inline, with "See all N". Every
  approve/reject/apply/dismiss uses the existing endpoint. Informational items are listed under
  Updates and not counted. The footer says nothing is sent without approval. With nothing
  waiting, it reads "Nothing waiting. Your agents are working."
- **Suggested next step:** "Turn on <agent>" with the reason. It never suggests an agent that is
  already on or done. "Not now" hides it for `gcc_suggest_snooze_days`.
- **Last cycle:** why Simi chose it, and what it produced (Open and PDF).
- **Where each layer stands:** layer icons, with counts from the same source as the Agents tab.
- **Sidebar:**
  - Confirmed income, with Log income and See results;
  - the expert card (no phone, and no email shown as text);
  - the "Exploring, then focusing" bar, using the engine's real switch point.

**Activity**
- Every cycle, newest first: the latest is expanded, the rest are one line each, and long breaks
  collapse into a divider ("No cycles for 7 weeks · Nov 7 to Dec 27").
- **Load more** renders the next page on the server.
- **Each cycle:**
  - four plain step cards (Gather, Rank, Run, Report);
  - Gather → "Show the sources": each source's real state today (Built in, Connected with when it
    last worked, Needs attention, Not connected), with a Manage connections link;
  - Rank → "Show the ranking": every action scored that cycle, its score (0–100), the change since
    the previous cycle, and the layer's simulated range from the simulation's own income streams;
  - "Show the run order", which mounts the existing DAG inline with its layer filters and the
    decisions table;
  - why Simi chose it, and what it produced;
  - Watch replay and Share.
- **Compare** with Show changes (the existing diff, without the platform's AI usage cost).
- **Explore/focus switch** in the header line ("Switch to focusing now" / "Go back to exploring"),
  now honoured by the engine.
- `?cycle=<id>` opens that cycle.

**Results**
- **Confirmed income:** logged or verified only, with the return line and Share.
- **Simulated monthly:** a dashed card, labelled.
- **By layer**, and **Log income**, which now actually saves through `POST /layer6/outcomes`.
- **Leading signals:** fieldsets that autosave field by field, with per-field errors.
- "Fill these in automatically" links to Integrations.
- The income table.

**Agents**
- A view switch: **Table**, **Map** and **How Simi runs**, plus Manage agents.
- **Table:**
  - blocked-agent banners with Turn it on;
  - a real table with row headers, status, and Simulated value;
  - the footnote, and a shared detail panel.
- **Map:**
  - the light five-lane board, L5 at top and locked layers collapsed;
  - My N / All, a layer filter, and Compare with peers;
  - "Replay cycle N", with the `&replay=<id>` deep link;
  - the suggested card in dashed gold with Turn it on, and "needed by →" links;
  - a legend with the layer-totals note.
- **How Simi runs:**
  - the orchestrator banner;
  - four columns with plain labels and code chips;
  - the loop line;
  - "Show the full system graph": the existing `agent_network.js` graph and swimlane, light, with
    tiers, zoom, reset, Share and Diff.

**Videos**
- The voice-training gate, as before.
- **Builder:** sections (Opening and Call to action fixed), three formats drawn as shapes, then
  "Write the script" → edit → Record.
- **History:** play and delete, with overviews outside 60–90 s flagged.
- Cycle replays, when Run Videos is on.

**Kept as they were:**
- the advisor view, the share view and their templates (D1);
- every endpoint;
- the World cache and replay engine;
- the admin switches. With `world_enabled` off the Map is not offered; replay needs World and Run
  Videos on.

**Redirects.** Every old `?tab=` value goes to its new home with a 302, keeping the other
parameters (plan §4).

## Added settings (Admin, `gcc_*`)

| Setting | Default |
|---|---|
| `gcc_needs_inline` | 5 |
| `gcc_cycle_gap_days` | 7 |
| `gcc_cycles_page_size` | 10 |
| `gcc_suggest_snooze_days` | 14 |
| `gcc_overview_min_seconds` | 60 |
| `gcc_overview_max_seconds` | 90 |
| `gcc_autosave_ms` | 800 |
| `gcc_last_cycle_items` | 6 |

The wording is 16 `gcc_*` Legal Text keys. There is no new table and no SQL to run.

## Things found on the way

- **The Explore/Exploit switch did nothing.** `PUT /layer6/phase` set `explore_phase_end_month`,
  which `determine_phase` never read. The engine now honours the member's choice (0 = focus,
  99 = keep exploring); the untouched default (3) keeps the usual schedule, so members who never
  used the switch see no change (D18).
- **Two panels showed untrue or unlabelled figures.** The Harvest panel showed every connector as
  "Live", and the Score panel showed fixed dollar ranges with no Simulated label. The GCC now
  builds both from real records (D17, D20). The advisor view still has the old ones (O6).
- **Members saw the platform's AI cost in Compare.** It is no longer sent to members (D21).
- **The settings modal called the model on open.** Suggestions now load only on click (D15).
- **Momentum save returned 500 on bad input.** It now returns 400 with per-field errors, and a new
  day's row copies the previous values instead of zeroing them (D10).
- **Log income was an alert.** It now saves (D11).
- **The old graph's keyboard shortcuts were page-wide.** They now ignore keys typed outside the
  graph.

## Tests

- **`test_gcc_v2.py`: 203 checks, all pass.** They cover:
  - every redirect row;
  - `&replay=` for the first and last cycle;
  - the Needs-you counts;
  - the suggestion (never on or done, Not now, Turn it on via `PUT /agents` and `POST
    /agents/confirm`, including the needs-details rule);
  - layer counts agreeing across Today, Table and Map;
  - confirmed vs simulated, and the gap divider;
  - code-map coverage against `/layer6/network` and the How columns;
  - momentum validation;
  - the Run cycle limits (400 when paused, 404 without a schedule, the disabled button, exactly one
    Run button per tab);
  - the World and Run Videos switches;
  - the Explore/Focus switch reaching the engine (focus now, go back, the default schedule) and
    the Activity and Today wording after each;
  - the Gather states (built in, connected, needs attention, not connected, advanced hidden, no
    "Live"), the Rank scores and changes, and no AI cost in Compare for the member;
  - no model call on any page load;
  - a rendered-HTML scan of every tab, which fails if a simulated figure is not near "Simulated" or
    "estimate".
- **The existing suites still pass.** Seven of them requested old tab URLs and now request the new
  ones, with the same checks (`test_world`, `test_peer_calibration`, `test_run_videos`,
  `test_run_videos_auto`, `test_run_videos_share`, `test_simulation_page`, `test_guide`).
- **Six suites fail, but they fail the same way on a clean master checkout,** so this branch did
  not cause them:
  - `test_admin_subnav` (Founder Track nav group);
  - `test_delete_user_sql` and `test_founder_foundation` (the `run_video_events` table is not
    classified);
  - `test_favicon` (three templates without the partial);
  - `test_footer`;
  - `test_apollo_research`, which fails only under a cp1252 console and passes with UTF-8 output.
- **Two need an argument.** `test_email` and `test_outreach_email` need a to-address, so they were
  not run.

## Quality checks

The browser checks use Playwright against the Flask test client through `route.fulfill`, not a
server. The scripts and screenshots are in `.ds_tmp/gcc/`, which is not committed.

- **Screenshots** at 1440 and 390 of all five tabs and three Agents views, plus:
  - replay mid-play on the Map, at both widths;
  - the run-order DAG opened;
  - the full system graph opened, in both views;
  - quiet and empty simulations.
- **Console errors: none.** The only failed request is Google Fonts, which the harness blocks.
- **Accessibility:** axe-core 4 (WCAG 2.0/2.1 A and AA plus best practice) on every tab, with the
  DAG, an earlier cycle and the system graph opened.
  - Nothing found apart from the gold "SI" in the site logo, which WCAG 1.4.3 exempts as part of a
    logotype.
  - **Fixed along the way:** a second `<main>`, a separator role inside a list, graph names that
    did not contain the visible text, and graph containers marked `img` that hold buttons.
  - **Lighthouse itself was not run.** It needs a live URL, and the no-local-server rule rules
    that out. Its accessibility score is built on these axe rules.
- **Keyboard run-through (Today):** the tab order is site nav → header actions → tabs → Needs you
  counts → items → suggestion → last cycle. Every GCC control has a visible focus ring and is at
  least 44 px; the exception is one inline text link, which WCAG exempts. The settings modal takes
  focus, traps Tab, closes on Esc, and returns focus to its button.
- **Theme:** light throughout. The swimlane got a light palette inside the GCC; the DAG and graph
  are restyled. Body text uses #46526B and teal text #0B6E66; no #13A89E text on white.
- **Design comparison not done.** The design is a private claude.ai artifact the build could not
  open (O5). The pages follow the written spec and the brand rules.

**Query counts per tab** (page plus the requests it makes on open, warm, same fictional data):

| Tab | New | Old tab(s) it replaces |
|---|---|---|
| Today | 42 | Journey 58 · Queue 49 · Escalations 50 |
| Activity | 33 | Cycle 90 · Visuals 49 |
| Results | 29 | Income 49 · Momentum 49 |
| Agents → Table | 37 | (new) |
| Agents → Map | 37 | Network (World) 51 |
| Agents → How Simi runs | 30 | Network (list) 54 |
| Videos | 35 | Visuals 49 |

## On deploy

No SQL and no new environment variables. Extract the zip and restart, as usual.

**One behaviour change for existing members:** anyone who used the old switch now gets what they
chose from their next cycle (0 = focusing, 99 = exploring). To see how many simulations that is
before deploying, this read-only query counts them:

```sql
SELECT explore_phase_end_month, COUNT(*) FROM layer6_configs
WHERE explore_phase_end_month IN (0, 99) GROUP BY explore_phase_end_month;
```

## Open items

1. **O5 Design comparison:** still to do.
2. **O6 Advisor view:** still shows the old "Live" connector rows and fixed Score ranges.
3. **Counsel:** review the questions in `COUNSEL_REVIEW_GCC.md`.
