# Run Videos: Phase 1 inventory and plan (SIM-PRD-RUNVIDEO-001)

Status: Phases 1-3 built (see each phase below). Phase 4 needs separate approval. Branch `feat/run-videos`.
Inputs read: `docs/World/CLAUDE_CODE_PROMPT_Run_Videos.md`, `build_run.py`, `sample_cycle.json`,
`sample_world.json`, `SimiSI_Run_Video_Sample_Cycle7.mp4` (74 s, 1280x720, 30 fps, about 3.9 MB).
**Missing:** the PRD itself ("SIM-PRD-RUNVIDEO-001, the Claude doc") isn't in the repo or the zip. This plan
follows the prompt; anything the PRD adds (state names, exact settings, wording) needs to be checked against it. See Q1.

---

## 1. Where the records live today

| Need | Lives in | Notes / gap |
|---|---|---|
| Cycle | `Layer6Cycle` / `layer6_cycles` (app/models/layer6.py:116) | `cycle_number`, `phase` (explore / transition / exploit), `orchestrator_reasoning` (= `cycle.reasoning`), `user_insight`, `cycle_started_at`, `cycle_completed_at`. **No status column**; running = `cycle_completed_at IS NULL`. |
| Cycle completion | `run_orchestrator_cycle()` app/services/layer6.py:838, completed at :1058, report email :1207 | **`cycle_completed_at` is set before the agents run** (Celery or a background thread afterwards). A video must wait until the cycle's dispatched items are finished. |
| Dispatched agents | `Layer6ActionQueue` / `layer6_action_queue` (layer6.py:170) | `cycle_id`, `action_type` (agent key), `status` (dispatched / complete / escalated / rejected / failed), `agent_action_id`, `outcome_summary`. No value or title. |
| Agent output | `AgentAction` / `agent_actions` (app/models/agent_action.py:7) | `artifact` text, `status`. **No artifact title column**; the builder's `{artifact_title}` fallback must use the agents.json `label`. |
| Projected value per agent | `AgentRun.projected_value` / `agent_runs` (app/models/observability.py:90) | Join `agent_runs.action_id` = queue `agent_action_id`. Used only to **order** lines (read-only; value math untouched). Spoken money stays as calibrated ranges (`calibration_runs` filtered by `action_id`). |
| Emails | `EmailLog` / `email_logs` (app/models/outreach_email.py:6) | **No `cycle_id`.** Attribute as the cycle accordion does (layer6/routes.py:676-710): `action_id` in the cycle's `agent_action_id`s, or `step_id` in executed `ActionStep`s whose parent is in the cycle. Opened / replied / bounced come from `opened_at` / `replied_at` / `bounced_at`, not from `status`. |
| Contacts | `Contact` / `contacts` (app/models/contact.py:21) | `source_cycle_id` gives "contacts added this cycle". Safe fields: `job_title`, `industry`, `seniority`, `department`, `company_size`, `country`. **PII never read by the builder:** names, email, phone, company, URLs, city, notes. |
| Signals | `IntegrationSignal` / `integration_signals` (app/models/integration_signal.py:6) | **No cycle or action link.** Only usable through a time window (this cycle's start until the next cycle's start). |
| Approvals | `ActionApproval` / `action_approvals` (app/models/agent_plan.py:89) | **No simulation or cycle column, and no `decided_at`** (the time is `ts`). Chain: `target_id` → `plan_steps` → `agent_plans.action_id` → queue `agent_action_id` → `cycle_id`. Also count `Layer6ExecutionLog` rows with `event_type` approved / rejected for the cycle (escalations). |
| Bookings | none | No bookings model; the accordion returns `bookings: []`. Best source: `ContactActivity.activity_type='call_booked'` (Cal.com webhook) with `action_id` chained to the cycle, else the time window. A video with no booking simply has no booking scene. |
| Active agents | `Simulation.selected_agents` (app/models/simulation.py:39), `agent_selector.effective_selection` | **The selection is current only; it isn't recorded per cycle.** A replay of an old cycle shows today's active set. Fine for the auto video (made right after the cycle); see Q4 for old cycles. |
| Agent catalog | `config/agents.json` (49 agents; L1 11, L2 8, L3 10, L4 10, L5 10) via `agent_registry` | Key is `action_type`. "N OF 49" must come from the registry, not a constant. |
| World read model | `world_service.build_world()` (app/services/world_service.py:364), API `GET /api/simulations/<id>/world` | Nodes, edges, layers, totals, and `suggest_next()` (:573) for the "next best agent". **Current state only; nothing is per cycle.** Layout is computed in JS (`wealth_world.js` `computeLayout`, :188). |
| Member photo | **`user_profiles.avatar_path`** (app/models/profile.py:18) | The prompt says `users.avatar_path`, which doesn't exist. Initials fallback: `qr_service._initials` / `_make_initials_avatar` (PIL circle) can be reused for a frame. |
| Member voice | `users.elevenlabs_voice_id`, `voice_consent_accepted_at` (app/models/user.py:41-43) | **`run_video_voice_opt_in_at` doesn't exist** (new column). Deleting the voice (`DELETE /api/voice`, voice/routes.py:232) clears the id and consent. |
| ElevenLabs | `elevenlabs_service.py`, `video_renderer.generate_tts_audio` (:46) | Key from `ELEVENLABS_API_KEY`. **No audio caching and no character or cost tracking today.** |

### `get_cycle_detail`
Only exists as a Simi chat tool (`simi_service._exec_get_cycle_detail`, :612), returning a short text block.
The cycle accordion's data comes from two view functions with no service layer
(`/layer6/cycles/summary` :606 and `/layer6/cycles/<id>/activity` :656, six sections, bookings always empty).
**The activity payload includes contact names and companies**, so it can't be reused as-is. Plan: a new
read-only `run_video_data.cycle_record(sim, cycle)` that queries the tables above directly and returns the
`sample_cycle.json` shape with no PII. The existing routes stay unchanged.

### Replay mode on the World page
`wealth_world.js` (1,480 lines) has no history or timeline. It animates with three `requestAnimationFrame`
loops (`animateToken`, `floatText`, `animateMote`), about six `setTimeout` calls, one `setInterval` (Auto), and
infinite CSS keyframes. Driving it from a steppable clock is moderate work: route those through a small
`clock` object (real time by default, `window.__rvClock` when `film=1`) and pause the CSS animations under a
`.wew-film` class. A cycle-scoped read model (`world_service.build_world_for_cycle`) would also be needed.

**Recommendation (Q2):** don't film the live World page. Instead build a dedicated **film page**,
`/simulations/<sid>/cycles/<cid>/film`. It reuses the World data (nodes, edges, labels, suggestion) and
draws the board shown in the sample video, with a deterministic `window.renderFrame(t)`, the same proven
pattern as the `simisi-video` engine. Reasons:
- the sample video is a board layout, not the World canvas;
- it leaves `wealth_world.js` and the World tests untouched;
- the film page is also what the storyboard stills and the replay are drawn from.

A `?tab=network&replay=<cycle_id>` replay on the World page can come later (Phase 4) on top of the same cycle record.

---

## 2. Render worker

GoDaddy cPanel/Passenger is shared hosting (Python 3.9, no root, process and memory limits). It's not
suitable for headless Chromium, and ffmpeg availability there is unproven (`video_renderer` already falls back
to audio-only). Rendering therefore runs **off cPanel**, as the prompt says.

| Option | How | Fit |
|---|---|---|
| **A. Playwright + ffmpeg worker (recommended)** | Python container: Chromium steps the film page frame by frame (`renderFrame(t)`), pipes frames to ffmpeg (libx264), mixes the voice clips and a music bed. Same code path as `.claude/skills/simisi-video/engine/render.py`. | Proven in this repo; deterministic; one language. |
| B. Remotion | React compositions rendered by Remotion (Node + Chromium). | Adds a Node/React stack, and Remotion needs a paid company license above a small team size. Not worth it here. |
| C. Stills only on cPanel | PIL stills + captions (Phase 1 storyboard), optionally ffmpeg slideshow | Kept as the silent storyboard and as a fallback. |

**Hosting for A** (Q3): a small container job service that scales to zero, such as Google Cloud Run Jobs
(the team already uses Google Cloud elsewhere), Fly.io Machines or Render. The worker **pulls** jobs from the
app over HTTPS with a worker token. cPanel never needs to reach the worker: claim → fetch script + film URL →
render → upload MP4 → report. Videos are stored privately on the app (`UPLOAD_FOLDER/run_videos/<user>/<sim>/`)
and served only through signed, owner-checked links. Object storage can be added later.

**Cost per video (estimates to confirm before Phase 2; assumptions stated):**

| Item | Assumption | Estimate |
|---|---|---|
| Voice | 60–90 s narration ≈ 900–1,400 characters; ElevenLabs at an assumed $0.15–0.30 per 1,000 characters (depends on plan, confirm) | about $0.14–0.42 for a first render; cached lines are free on re-render |
| Voice cache reuse | Lines carry numbers, so only fixed lines (intro, gate wording, sign-off) repeat across cycles | expect 10–25% saved, more on re-renders |
| Render | 75 s × 30 fps = 2,250 frames; about 3–4 min of 2 vCPU time (skill engine: about 3 min per minute of video) | about $0.01–0.05 on a scale-to-zero container (confirm rates) |
| Storage | about 4 MB per video (sample: 3.9 MB) plus about 1 MB of clips | 1,000 videos ≈ 5 GB; a retention setting limits it |
| **Total** | | **≈ $0.20–0.50 per video**, mostly voice |

---

## 3. What gets built (mapped to files)

### Tables: one migration, `sql/096_run_videos.sql`, reversible (DROP lines in the header)
- **`run_videos`**:
  - `id` CHAR(9) `generate_pk()`, `simulation_id` (FK ON DELETE CASCADE), `cycle_id` (FK `layer6_cycles` ON DELETE CASCADE), `user_id`
  - `status`, `script_json`, `script_hash`, `voice_mode` (standard | member), `photo_used`
  - `duration_s`, `video_path`, `thumb_path`, `chars_used`, `voice_cost_usd`, `render_seconds`, `render_cost_usd`
  - `attempts`, `error`, `created_at`, `updated_at`, `ready_at`, `expires_at`
  - Unique (`cycle_id`, `voice_mode`).
- **`run_video_events`**: `id`, `run_video_id` (FK CASCADE), `event`, `from_status`, `to_status`, `actor` (user id | system | worker), `detail` JSON, `ts`. Every state change writes one.
- **`run_video_clips`**:
  - `id`, `voice_id`, `voice_mode`, `owner_user_id` (set only for member voices), `text_hash`, `chars`, `duration_ms`, `path`, `created_at`.
  - Unique (`voice_id`, `text_hash`): a member voice's clips are found only under that voice id, never reused for anyone else.
- **`users.run_video_voice_opt_in_at`**: DATETIME NULL (additive column).

Cascades handle simulation delete and the admin cycle delete (its tier-1 raw-SQL deletes hit `layer6_cycles`,
so FK cascade removes the video rows without editing `cycle_admin_service`). **Files on disk** are removed by
a sweep in `cron_run_videos.py` (files with no row). Voice deletion also deletes that member's clips.

### Code (all new files unless noted)
| File | Role |
|---|---|
| `app/models/run_video.py` | the three models |
| `app/services/run_video_config.py` | typed Admin settings, `rv_` prefix, `founder_config` `_SPEC` pattern with ranges and choices |
| `app/services/run_video_data.py` | `cycle_record(sim, cycle)` → the `sample_cycle.json` shape, PII-free; `world_record(sim)` from `build_world` |
| `app/services/run_video_builder.py` | pure, deterministic script builder ported from `build_run.py`: templates from settings, `source_refs` per scene, stable hash, PII guard, banned-phrase guard (`compliance_filter.banned_phrases`), reasoning checker |
| `app/services/run_video_service.py` | state machine, events, eligibility (activity score), caps, signed links (`URLSafeTimedSerializer`, own salt), retention |
| `app/services/run_video_voice.py` | ElevenLabs TTS with the clip cache, character counting, voice-mode decision |
| `app/blueprints/run_videos/` | member routes, signed stream, film page, worker API, admin page |
| `app/templates/run_videos/` | storyboard partial, film page, admin page |
| `app/static/js/run_film.js` | film renderer with `renderFrame(t)` |
| `app/templates/simulations/layer6.html` (**edit, additive**) | the cycle card's detail view gets a storyboard / video block (`_renderCycleDetail` :3676) |
| `app/templates/settings/index.html` (**edit, additive**) | "Use my voice in cycle videos" toggle on /settings/voice |
| `app/blueprints/voice/routes.py` (**edit, additive**) | voice delete also clears the opt-in and the member clips |
| `cron_run_videos.py` | on cPanel: finds finished cycles, builds scripts, queues renders (Phase 3), sweeps expired and orphaned files |
| `worker/` | the render worker (Dockerfile, `render.py`); **not in `simulacrum_deploy.zip`** |
| `COUNSEL_REVIEW_RUN_VIDEOS.md`, `legal_text` keys `rv_*` | end card, disclaimer, gate and L5 wording (DRAFT) |

### Endpoints
- `GET  /simulations/<sid>/cycles/<cid>/run-video`: owner only; storyboard or status JSON.
- `POST /simulations/<sid>/cycles/<cid>/run-video`: owner only; "Make my video" (standard voices).
- `POST /simulations/<sid>/cycles/<cid>/run-video/generate`: owner only; approve the script for a member-voice render.
- `GET  /rv/<token>`: signed stream (expires after `rv_link_minutes`). It also requires the owner's session; anyone else gets 403.
- `GET  /simulations/<sid>/cycles/<cid>/film?t=<worker token>`: film page for the worker only.
- Worker API (`Authorization: Bearer` worker token): `POST /api/run-videos/worker/claim`, `GET …/<id>/job`, `POST …/<id>/clips`, `POST …/<id>/upload`, `POST …/<id>/fail`.
- `GET/PUT /admin/run-videos`: settings, recent videos and costs. Costs are also summarized as a card in `/admin/observability`.

### Admin → Run Videos (no hardcoded values)
- **On/off and modes:** `rv_enabled`, `rv_auto_enabled` (Phase 3), `rv_plan_inclusion` (see Q5).
- **Activity score:** `rv_weight_dispatch`, `rv_weight_email`, `rv_weight_reply`, `rv_weight_booking`, `rv_weight_approval`, `rv_activity_threshold`.
- **Caps:**
  - `rv_cap_per_member_month`, `rv_cap_platform_month_usd`
  - `rv_max_seconds`, `rv_max_agent_lines`, `rv_max_member_lines`
- **Voices and wording:**
  - `rv_voice_orchestrator`, `rv_voices_agents` (JSON list), `rv_voice_model`
  - `rv_line_templates` (JSON; agent lines per `action_type`, member lines, fallback)
- **Timing and limits:**
  - `rv_settle_minutes` (wait after `cycle_completed_at` for agents to finish)
  - `rv_link_minutes`, `rv_retention_days`, `rv_max_retries`
- **Cost estimate inputs:** `rv_voice_usd_per_1k_chars`, `rv_render_usd_per_min`. These are used for the cost estimate only; actual billing comes from the providers' dashboards.

Prices (if videos are ever charged) go under the Admin pricing section, never in these settings.

### State machine (each change writes `run_video_events`)
```
(cycle finished, all its dispatched items terminal or rv_settle_minutes passed)
  no dispatches ───────────────────────────────▶ quiet          (Quiet cycle card, no video)
  score < threshold (Phase 3 auto only) ───────▶ quiet_recap    (Phase 3)
  otherwise ───────────────────────────────────▶ scripted       (storyboard visible)
scripted ── Make my video / auto (std voice) ──▶ queued
scripted ── member voice on ───────────────────▶ awaiting_review ── Generate ──▶ queued
queued ── cap reached ─────────────────────────▶ capped
queued ── worker claims ───────────────────────▶ rendering ── ok ──▶ ready ── retention ──▶ expired
rendering ── error, attempts < max ────────────▶ queued ;  otherwise ──▶ failed
ready ── voice deleted / re-render ────────────▶ superseded (new row in standard voice)
```

---

## 4. Ordered edits (one phase at a time, approval between phases)

**Phase 1: builder, tables, silent storyboard**

> **Built (Dec 28, 2026)**, off by default (`rv_enabled`). Beyond the list below: a small settings-only Admin > Run Videos page
> (Phase 1 needs a switch to turn it on), the `rv_enabled_since` launch stamp (Q4), the legal-text drafts, and one extra gate
> string G4 (`rv_gate_channels`) for sends with no per-item approval. Tests: `test_run_videos.py`.
1. `sql/096` + models + `run_video_config`. *Risk: low (additive). Verify: migration up/down on SQLite and MySQL syntax; all existing tests pass.*
2. `run_video_data.cycle_record`. *Risk: medium (attribution joins). Verify:*
   - *seeded cycle → expected counts;*
   - *seeded contact name, email or company never appear in the output;*
   - *query count stays flat as the number of agents grows.*
3. `run_video_builder`, ported from `build_run.py` with these fixes:
   - "Sent" counts sends only (the reference adds opened, replied and bounced into "sent", so the sample end card says 11 instead of 3 + …);
   - no hardcoded "49", layout, voices, caps or wording;
   - no crash when there's no booking or no role-search agent;
   - reasoning = first two sentences, matching the PRD's checker fallback (no model shortening in Phase 1).

   *Verify:*
   - *same input → same hash;*
   - *every scene has `source_refs`;*
   - *seeded name, email or banned phrase → build fails;*
   - *no dispatches → no script and "Quiet cycle".*
4. Storyboard: stills + captions on the cycle card (HTML/CSS from the script, no rendering). *Risk: low; edit to `layer6.html` is additive. Verify: cycle card at 390 px, no console errors, cycle tests unchanged.*

**Phase 2: voices, worker, film page, links, admin, costs (manual "Make my video" only)**

*Risk: medium-high (new infrastructure, spend). Verify:*
- *cached line costs nothing the second time;*
- *member voice only with consent + opt-in;*
- *403 for another member;*
- *link expiry;*
- *costs shown in observability;*
- *the ElevenLabs key and worker token only in cPanel env vars.*

> **Built (Dec 28, 2026)**, no migration (sql/096 already has the columns). What shipped:
> - "Make my video" on the cycle card (manual only); a member-voiced script stops in `awaiting_review` and shows the
>   fixed member lines with a Generate button, or "Use standard voices".
> - Narration recorded app-side through ElevenLabs with-timestamps, cached per (voice id, model, text) in `run_video_clips`;
>   member clips are filtered by owner and never reused for anyone else. Batches of `rv_clip_batch` lines per worker call.
> - Render worker in `worker/` (Playwright + ffmpeg, Cloud Run Jobs recommended; excluded from the deploy zip). It holds
>   no ElevenLabs key: it claims, asks the app to record clips, downloads its own clips, films `/run-videos/film/<id>`
>   (signed film token), mixes voice + ducked music at -16 LUFS, uploads MP4 + poster.
> - Worker API under `/api/run-videos/worker/*`, Bearer `RUN_VIDEO_WORKER_TOKEN` (cPanel env var; 503 when unset).
> - Signed, expiring owner-only links `/rv/<token>` (`rv_link_minutes`), range requests for seeking, `no-store`.
> - Retries up to `rv_max_retries`, stuck renders retried after `rv_render_timeout_minutes`, expiry after
>   `rv_retention_days`, orphan files swept; member monthly cap and platform monthly USD cap (0 = no videos).
> - Member voice opt-in on Settings > Voice (V1); deleting the voice supersedes member-voiced videos, deletes their
>   files and clips, and clears the opt-in (V3).
> - Admin > Run Videos: setup checklist, voice picker (premade/professional/generated only, never cloned voices),
>   status counters; Admin > Observability: "Run videos" tab with this month's costs.
> - Tests: `test_run_videos_render.py` (68 checks) plus a local end-to-end render over the test client.

**Phase 3: auto-render, notifications, quiet-cycle recaps, caps**

*Risk: medium (spend at scale). Verify: caps stop rendering; quiet recap; notification type `run_video_ready` added to `NOTIFICATION_TYPES`.*

> **Built (Dec 28, 2026)**, no migration. What shipped:
> - `cron_run_videos.py` (cPanel, every 10 minutes): sweep, then automatic videos when "Make videos automatically"
>   (`rv_auto_enabled`) is on. It scripts each cycle that finished after "Turned on at" and within
>   `rv_auto_lookback_days`, at most `rv_auto_max_per_run` per run, and queues a **standard-voice** video when the
>   activity score (the `rv_weight_*` settings) reaches `rv_activity_threshold`.
> - Below the threshold the cycle becomes `quiet_recap`: storyboard kept, Q3 note, Make my video still offered.
> - Automatic videos never use a member's own voice. Opted-in members get "Remake in my voice" (action `member`),
>   which goes through review + Generate; the standard video is kept and the member version shows on the card.
> - `run_video_ready` notification (in-app, email by the member's preferences, digest-eligible), linking to
>   `/simulations/<sid>/gcc?tab=cycle&cycle=<cid>`, which opens that cycle's row. Off with `rv_notify_ready`.
> - Caps: automatic renders count toward the member and platform caps; refusals are recorded (actor `auto`).
> - Count words: "1 new contacts" / "One replies" now read in the singular in every scene.
> - Tests: `test_run_videos_auto.py` (36 checks).

**Phase 4: redacted share cut, photo choice, languages, World replay**

> **Built (Dec 28, 2026)**. Needs `sql/097_run_videos_phase4.sql` **before** the code deploys (the User model reads the new
> columns). What shipped:
> - **Share cut** (off until `rv_share_enabled`): Share on a ready video makes a separate `cut='share'` row (unique key is
>   now cycle + voice + cut), built by `build(..., cut='share')`: standard voices, first name only, no photo, S1 instead of
>   the reasoning, no Layer 5 agents, no reply clause, no gate/results/booking/waiting/suggest scenes, three stats, S2 + E4.
>   It renders through the normal queue and counts toward the caps. At ready it gets `share_token`
>   (`secrets.token_urlsafe`), and link + file expire after `rv_share_days`. Public page `/s/<token>` and
>   `/s/<token>/file` (range requests, noindex, no-store, no-referrer) 404 when revoked, expired, not ready or sharing is
>   off. "Turn link off" deletes the file (status superseded, event `share_revoked`); sharing again mints a new link. The
>   share copy never becomes the card's video (every card lookup filters `cut='private'`).
> - **Photo choice**: Settings > Video Overviews > Cycle videos: profile photo (default), bio page photo
>   (`hero_image_url`, falls back to the profile photo), or initials. Stored on `users.run_video_photo`.
> - **Language packs** (`rv_language_packs`, `run_video_lang.py`): a complete pack per language (templates, every counsel
>   string, every fixed word of the builder and film page, 12 month names, optional agent names and voice model), pasted in
>   Admin. Validation: same placeholders as English, banned-phrase check. Members see a language only once its pack is
>   saved; their choice is `users.run_video_language`. Non-English scripts use digits for counts and the pack's fallback
>   line instead of the English reasoning. English scripts are byte-identical to Phase 3 (hashes unchanged). Admin can
>   download the English text as a pack template.
> - **World replay** (no migration): "Replay on World" on the cycle card, or `?tab=network&replay=<cycle_id>`, plays the
>   cycle's storyboard on the live World canvas: caption bar with Play/Pause/Prev/Next/Close above the canvas, the
>   agents each scene talks about lit and the rest dimmed, the orchestrator lit on its scenes, the end card's numbers and
>   notes in the bar. Silent, owner only (loaded only when `run_videos_on` and the World is on), nothing saved.
>   `wealth_world.js` gained a read-only `window.WealthWorldReplay` hook (show / focus / pulse); the player is
>   `world_replay.js`. The video itself is still filmed from the board page, not the World (Q2).
> - Tests: `test_run_videos_share.py` (86 checks); browser check over the test client at 1280 and 390 px.

---

## 5. Conflicts with the prompt and "additive only" (need your decisions)

1. **Secrets in `.env` (rule 8) vs. your standing rule.** Env vars live only in the cPanel app (no `.env`). Plan:
   - `ELEVENLABS_API_KEY` (exists) and a new `RUN_VIDEO_WORKER_TOKEN` go in cPanel;
   - the worker gets its own secrets in its host's secret store.
2. **`users.avatar_path` doesn't exist.** The photo is `user_profiles.avatar_path`; the plan uses that.
3. **No post-cycle hook, and the orchestrator can't be edited.** Instead, `cron_run_videos.py` polls for finished cycles whose dispatched items are terminal (or `rv_settle_minutes` passed). No orchestrator change. The alternative, a SQLAlchemy listener on `Layer6Cycle`, would fire before the agents finish, so I don't recommend it.
4. **The "approval gate" claim may be untrue.** A member can approve a whole channel in their autonomy settings (`layer6._check_autonomy_bounds`, `config.channel_approvals`); after that, agents on that channel send without approving each item. Email sequences are gated at send time. The video may say "You approved N drafts before anything went out" only when the cycle's records show an approval for every send. Otherwise it says how many items you approved, and that the rest went out "on the channels you allowed". Wording is in the counsel file.
5. **"Plan inclusion".** Members have no plans or subscriptions; pricing is per product plus the members paywall switch. See Q5.
6. **Existing bug, not ours:** `simulation_videos` has an FK to `simulations` with no ON DELETE, so on MySQL a simulation with overview videos can't be deleted. Additive-only means I won't fix it here; flagged for a separate change.
7. **Member-voice review.** Until counsel rules, a member-voiced video waits in `awaiting_review` for a Generate click; standard-voice videos render without it (Phase 3 auto).

## 6. Questions
- **Q1.** Can you add SIM-PRD-RUNVIDEO-001 to `docs/World/`? I'll reconcile state names, settings and wording against it before Phase 1 code.
- **Q2.** Use a dedicated film page (recommended) instead of filming the live World page? World replay would move to Phase 4.
- **Q3.** Where should the render worker run? Cloud Run Jobs (recommended), Fly.io or Render. Who owns that account?
- **Q4.** Old cycles: allow videos only for cycles finished after launch (recommended; the active set is current-only), or for any past cycle with that caveat?
- **Q5.** "Plan inclusion": included for everyone while the members paywall is off, and later a price in the Admin pricing section? Or another rule?
- **Q6.** Music bed: reuse the skill's synthesized music (`music.py`, deterministic, no licensing), as I recommend?
