# Counsel review — Manage agents page v2

The page is `/simulations/<id>/setup`. Every string below is a DRAFT `legal_text` row (`ma_*` keys), editable in Admin → Legal Text. Nothing here has been approved.

## 1. "They draft; you approve every send."
- **Key:** `ma_intro`. "They draft; you approve every send. You can change this any time."
- **Is it true?** Agents create drafts. Every outbound send goes through the EXEC-001 approval queue (`action_approvals`), and this release doesn't change any execution rule.
- **Question:** is "every send" accurate for every channel the member connects (email, LinkedIn, booking links)? Engineering believes yes.

## 2. The AUTO badge, now "Starts on its own"
- **Keys:**
  - `ma_auto_label`: "Starts on its own".
  - `ma_auto_help`: "These draft a document when something happens, like a client reply, a booking or a signature. You still approve every send."
- **What AUTO meant:** five agents (consulting proposal, SOW, agreement, negotiation script, speaker fee rider) start on their own when the platform sees a trigger event: an email reply, a Cal.com booking, or a PandaDoc signature. They draft documents. They do not send without approval.
- **The member can't turn them off.** This is unchanged from the old page.
- **Question:** is "starts on its own" clear enough that an agent may draft without being asked? Should the member be able to switch these off?

## 3. "Use the AI picks for my expertise"
- **Key:** `ma_ai_picks_btn`.
- **What it does:** loads the agents our keyword scoring marked as relevant to the member's expertise zones. It's a starting point; nothing is saved until the member saves.
- **Question:** does "AI picks" imply advice, or a recommendation the member should rely on? Alternatives: "Start from the suggested agents", or "Start from agents that match my expertise".
- **Related:** `ma_start_note`, "Either one replaces your current picks."; and `ma_start_note_one`, "A template replaces your current picks." (used when there are no AI picks).

## 4. "Save and launch"
- **Key:** `ma_launch_note`, shown under the buttons: "Launch makes these picks the ones your agents use. They run on your Growth Command Center schedule."
- **What it does:**
  - It confirms the selection; the orchestrator then uses exactly these agents.
  - It doesn't start a cycle on its own. Cycles run on the member's Growth Command Center schedule, if one is set up.
- **Missing details:**
  - Launch waits while a picked agent has a required detail we can't fill from the resume (`ma_needs_note_one` / `ma_needs_note_many`).
  - Admin can switch this off (`ma_launch_needs_details`).
  - In that case the agent runs with what it has, as before.
- **"Save for later"** saves without launching. The confirmation message says "Saved. Nothing was started."
- **Question:** does the member understand what launching starts before they click?

## 5. The "We recommended N agents" sentence is removed
- **Old text:** "We recommended N agents based on your expertise in X. Review, adjust, and launch."
- **Why it went:** it showed "0" while agents were selected. The picks and the "Recommended" pills now carry that information.
- **Question:** was that sentence relied on anywhere as a disclosure? We don't believe it was.

## 6. Other new strings (for completeness)
- **`ma_settings_note`:** "Saved as you type. An empty field uses the suggestion shown in it."
- **Empty-layer line (template text, not `legal_text`):** "Layer N has no agents, so that income stream won't be built."
