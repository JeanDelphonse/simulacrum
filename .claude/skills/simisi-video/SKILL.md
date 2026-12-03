---
name: simisi-video
description: Make a SimiSI marketing or walkthrough video from a script (docs/marketing/*.md) - real screens of the app captured with fictional seeded data, ElevenLabs voiceover, burned-in captions, upbeat synthesized music, a full video plus a short muted hero cut - and put it on a page. Use when the user asks for a new video, a video from a script, or changes to an existing video's voice, music, captions or timing.
---

# SimiSI video

Turns a script into two MP4s and a page player:

- **Full video** (3–6 min): opens with ~3 s of music alone on the brand card, then the walkthrough. It plays with sound in a dialog.
- **Short cut** (40–60 s): no intro, big captions. It loops muted in the page hero, with a "Sound on" toggle.

Produced so far (their working folders are in `.ds_tmp/`; use them as worked examples while they exist):

| Video | Page | Folder | Builder |
|---|---|---|---|
| onboarding | home (`landing.html`) | `.ds_tmp/video` | `build.py` |
| founder | `/founder` (`founder/intro.html`) | `.ds_tmp/fvideo` | `fbuild.py` |
| transition | `/transition-package` (`marketing/transition_package.html`) | `.ds_tmp/tvideo` | `tbuild.py` |
| partner | `/partners` (`partners/apply.html`) | `.ds_tmp/partner` | `build.py` (seed `world.py`; the first video made with this skill) |

The engine in this skill's `engine/` folder is the latest of those, plus a built-in music-intro card and a color-range fix.

**Re-rendering the onboarding, founder or transition video:** their workspaces predate the built-in intro. Render, `publish.py <slug> full`, then run `python .ds_tmp/intro/intro.py <slug>`, which prepends the brand card and shifts the voice, and copy `.ds_tmp/intro/<slug>_full.mp4` over `app/static/media/simisi_<slug>_full.mp4`. Their workspaces also lack `publish.py`; copy it from `engine/`. Run long renders as a detached process (PowerShell `Start-Process`), because a Bash background command is killed at 10 minutes. Camera stops should come from `box(...)` positions, not fixed pixel offsets, so they survive page changes.

## Rules (learned the hard way)

- **Real screens, fictional data.** Capture the live app's pages, seeded through the real routes and services. Every person, company, email and figure is invented (`*.example` domains). Never use a real user's data.
- **No prices.** Never say or show a dollar figure. Mask `$` on screenshots (`capture.py` `mask` action). In the VO, say "priced per seat", "the Founder Track fee" or "a one-time access fee".
- **No statistics that go stale.** Never bake a figure that changes into the video or the VO. If a scene needs one, render it blank and let the page draw the live number over the video (the transition video does this with BLS figures: `app/services/labor_stats.py` and the `#tpLs` overlay). Every figure needs a cited source. Flag any figure you can't verify before you produce anything.
- **The script is a draft, the app is the truth.** Check every screen, label and flow in the script against the real app before you write the narration, and adapt the lines to what the app actually does. Tell the user what you changed and why.
- **Promises must be true.** On-screen promises (privacy, approval before sending, no cost to the employee) must match the product. Check the code.
- **Pronunciation.** "SimiSI" is "Simmy S.I."; put each URL in the `say` map.
- **Music before voice.** Full videos open with ~3 s of music on the brand card (`brand_card(tl, URL)` plus `vo_times(start=3.2)`). Short cuts have no intro.
- **Never** start a local Flask server (capture uses the test client), commit `.ds_tmp/` or `docs/`, or put an `.mp4` in the deploy zip.

## Workflow

Work in `.ds_tmp/<slug>/`. It is gitignored, and the scripts find the repo two levels up.

### 1. Plan (confirm with the user before producing)
- Read the script in `docs/marketing/`, then walk the real pages it covers: routes, templates, labels.
- Ask only what you can't decide: target page, full and/or short cut, anything the script promises that the app doesn't do, and any figure without a source.
- Confirm `ELEVENLABS_API_KEY` is in `.env`. `tts.py` reads it and never prints it.

### 2. Set up
```bash
mkdir -p .ds_tmp/<slug> && cp .claude/skills/simisi-video/engine/* .ds_tmp/<slug>/
cp .claude/skills/simisi-video/templates/{seed.py,capture.py,build.py,narration.json} .ds_tmp/<slug>/
```
Deps: `playwright` (with Chrome), `imageio-ffmpeg`, `Pillow`, `numpy`.

### 3. Seed and capture
- `seed.py`: build the demo world with `client.post(...)` against the real API, or the services the matching `test_*.py` uses. Stub email, Stripe and any network. Set wizard state through the model (for example `onboarding_step`); query strings like `?step=` are often ignored.
- `capture.py`: list the shots (user, path, full page, actions, extra selectors). Run `python capture.py`, then open the PNGs and check them: no real data, no `$` amounts, nothing broken. Boxes go to `boxes.json` (keys `h_<heading>`, `b_<button>`).

### 4. Narration and voice
- Write `narration.json`. In `full` and `short`, each line is `{scene, id, text}` with one idea per sentence. Calm, plain, second person. No hype words.
- `python tts.py full`, then `python tts.py short`. This writes `vo/<id>.mp3` plus character timestamps and skips lines that already exist. To re-record a line, delete its `vo/<id>.*` first. The voice is ElevenLabs Bella, `eleven_multilingual_v2`.

### 5. Timeline
- `build.py`: one block per scene, timed from `S('id')` and `E('id')`, using `tl.seg` (shot, camera, cursor, rings), `tl.ost`, `tl.chip`, `tl.mascot` and overlays (see Engine). `python build.py`.
- Preview before rendering: `python render.py full preview 3 12 30 ...` writes `preview_full_<t>.jpg`. Make a contact sheet and look at it. Check:
  - rings sit on the right element;
  - captions don't cover what's being shown;
  - no blank or half-loaded frames.

### 6. Render (slow: ~3 min per minute of video; run in the background)
```bash
python render.py full video     # -> out_full.mp4 (frames, music, ducked voice, -16 LUFS)
python render.py short video    # -> out_short.mp4
```
Spot-check frames from `out_*.mp4` at scene boundaries.

### 7. Publish to the page
```bash
python publish.py <slug> full  [--poster SECONDS]   # -> app/static/media/simisi_<slug>_full.mp4/.jpg
python publish.py <slug> short [--poster SECONDS]   # -> app/static/media/simisi_<slug>_60s.mp4/.jpg
```
It must report `yuv420p(tv)`. Pick poster frames with no burned-in caption (the default is the end card).

Add the player from `templates/embed_snippet.html` to the page. Give it a unique id prefix. Keep the reduced-motion fallback and the centered dialog.

If the page draws anything over the video, add `controlsList="nofullscreen"` to the full video; native fullscreen hides page overlays.

Test the page with a test-client and Playwright check, like `.ds_tmp/tvideo/overlay_check.py`. Serve media with `route.fulfill(path=...)`; seeking won't work there, so let the video play in real time.

### 8. Ship (only when the user says commit / push / deploy)
- Branch from master, `git diff --cached --stat` before committing, fast-forward master, push.
- The code goes in `simulacrum_deploy.zip` (`build_zip.py` from a clean worktree of master; check `wsgi.py` is 2356 bytes and there's no `.htaccess`, `docs` or `.env`). The videos ship separately in `simisi_videos.zip`, built with `zipfile`, paths `app/static/media/...`, holding only the changed `.mp4` files. The user extracts it in `public_html/simisi/`.
- After the user says it's deployed: `python live_check.py <slug> <path>` (copied from `templates/`). Every file should match local; the hero should play; the full video should open centered, play, and show its close button. Report what you saw.
- Update the script in `docs/marketing/` to match the produced narration: line-for-line tables with real timecodes, a "Short cut" section and a "Production record" section. `docs/` is never committed.

## Engine reference

**`buildlib.py`**
- `vo_times(lines, start, gap=0.45, scene_gap=1.0, extra={id: extra_pause})` returns `{id: (start, end)}` from the voice timestamps.
- `captions(lines, T, maxlen)`: caption chunks timed to the words.
- `TL()` is the timeline:
  - `.seg(t0, shot, cam=[{t,cx,cy,z}], cursor=[{t,x,y,click}], rings=[...], url=..., xf=crossfade_s, cursorHold=...)`;
  - `.ost(t0, t1, html)`;
  - `.chip(t0, t1, html)`;
  - `.mascot.append({t0,t1,x,y,size,wave,say,bx,by})`;
  - `.ov[name] = {...}`;
  - `.capSize`.
- Coordinates are shot pixels (1.5× capture).
- Helpers: `box(shot, key)`, `ctr`, `ring(shot, key, t0, t1, pad)`, `focus(shot, key, z)`, `thumbs(names)`, `brand_card(tl, url)` (opening) / `brand_card(tl, url, t0, t1)` (closing).

**Overlays (`stage.html`).** Each takes `t0`, `t1` and `fade`, plus:

| key | what it draws | params |
|---|---|---|
| `hook_open` / `hook_close` | brand card: mascot, logo, URL pill | via `brand_card()` |
| `hook` | resume → skill tiles → five layers → logo | `beats: {tiles, layers, logo}` |
| `title` | big text lines typing in, optional mascot | `lines: [{t, text, color, size, y, dur, out}]`, `mascotAt` |
| `ben` | benefit cards in turn | `beats: [{t, icon: eye/tag/list/bot/split, text}]` |
| `net` | contact network map | `nodes: [{x, y, name, tag, path}]` |
| `appr` | agent draft with Approve clicked | `clickAt` |
| `recap` | thumbnails of the steps | `thumbs: thumbs([...])` |
| `ladder` | five-rung evidence ladder | `at: [5 times]` |
| `counter` | big count-up (`blank: true` draws nothing for page overlays) | `total, tech, countFor, techAt, inviteAt, blank` |
| `cards` | three package cards plus a missing fourth | `emptyAt, fillAt` (copy is transition-specific) |
| `roster` | a CSV table filling in | `rows: [[...]]` |
| `phone` | a screenshot in a phone frame | `src` |
| `fx` | confetti burst | `x, y` |

New overlay: add a `<div class="ov" id="ov-NAME">` (its place in the DOM sets its layer), add `NAME` to the list in `renderFrame`, and add `NAME(lt, s)` to `OV`, returning HTML. `lt` is the time since `t0`.

**`render.py`** `full|short preview t...` | `video` | `audio`. **`music.py`** `<seconds> <out.wav>`: 108 BPM I–V–vi–IV, deterministic. **`tts.py`** `full|short`. **`publish.py`** as above.
