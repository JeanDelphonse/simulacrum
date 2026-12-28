# Counsel review — Run Videos, "Your Cycle, Replayed" (SIM-PRD-RUNVIDEO-001) (DRAFT wording)

Status: **DRAFT, not reviewed by counsel.** Phase 1 (a silent storyboard on the member's own cycle card) is built and off by default; these strings appear there as drafts. Plan: `RUN_VIDEOS_PLAN.md`.

**What the feature is.** After an orchestrator cycle, a member gets a private 45–90 second video of their own AI
agents at work in that cycle. It is built only from that cycle's records. The video is:
- visible only to the simulation's owner, through expiring signed links;
- never shown to HR, partners or advisors;
- never posted anywhere by SimiSI.

Every line comes from a fixed template filled with record fields. The only free text is the orchestrator's own
reasoning for the cycle, trimmed to its first two sentences.

**How strings are stored.** Each string below will live in `app/services/legal_text.py` under the key in brackets,
editable in Admin → Legal text. Editing a string puts it back to draft until counsel approves it.
`{placeholders}` are filled at runtime from the cycle's records.

## 1. Items that need a decision

1. **Approval wording.** Members can pre-approve a whole channel; after that, agents send on it without approving each item. So the video may not always say "before anything went out". Proposed rule:
   - **G1** is used only when the records show an approval for every send in the cycle.
   - **G2** when the member approved some drafts and other sends went out on pre-approved channels.
   - **G4** when messages went out and the records show no per-item approval at all.
   - **G3** when nothing was sent and the member approved at least one draft. With no sends and no approvals, there is no approval scene.

   Confirm the four strings and the rule.
2. **Income and value.** The video never states income as a single number. Any money figure is a calibrated range with the label "Estimate, not a promise" (existing key `estimate_label`). Agent lines describe actions and counts ("14 contacts added", "8 emails sent"), not earnings. Confirm that counts with no money are fine without the estimate label.
3. **Layer 5 (wealth deployment) lines.** Layer 5 agents only generate education and planning material. Any Layer 5 scene carries **L1** and the narration says agents never move money. Confirm.
4. **The member's own AI voice.** The voice is used only when:
   - the member gave the existing voice-cloning consent (SIM-PRD-VOICE-001), **and**
   - they turned on "Use my voice in cycle videos".

   It speaks only fixed member templates (for example "Here's what my agents did in cycle {n}."), never free text. Until counsel decides whether a one-time review is enough, each member-voiced video waits for the member to click Generate after seeing the script; standard-voice videos are made without that step. Confirm **V1–V3**, and whether a one-time review can replace per-video review.
5. **The member's photo.** The photo from the member's profile settings is shown cropped to a circle, as a still. It is never animated or lip-synced. Members without a photo get an initials circle. Confirm no further consent is needed for showing a member their own photo in a private video.
6. **Prospects in the video.** No contact name, email, company or reply text is ever included. Contacts appear as a role plus an industry ("a VP of Product in fintech") or as "a prospect". Confirm this is sufficient de-identification for a private video.
7. **Other AI voices.** The orchestrator and the agents speak in standard ElevenLabs voices. The end card discloses that voices are AI-generated (**E2**).
8. **Retention and deletion.**
   - Videos are kept for `{retention_days}` days (an Admin setting), then deleted.
   - Deleting the simulation deletes its videos, scripts and audio.
   - Deleting the AI voice turns member narration off. Existing videos keep their audio until re-rendered in standard voices or deleted.

   Confirm this matches the VOICE-001 deletion promise ("deletion right"). **Note:** the current voice consent text on /settings/voice says the voice is "used only for my simulation videos". Confirm that covers cycle videos, or provide new consent wording (**V1**).

9. **Shared cut (Phase 4, off until Admin turns on `rv_share_enabled`).** A member can click Share on a finished video. SimiSI then makes a separate, shorter copy that anyone with its link can watch, without signing in. The shared copy:
   - uses standard AI voices only, never the member's own AI voice;
   - shows the member's first name only, and no photo (initials circle);
   - leaves out the orchestrator's reasoning, Layer 5 agents, replies, bookings, approvals, items waiting and the suggestion;
   - shows only three counts: agents dispatched, contacts added, emails sent;
   - ends with **S2** and the footer **E4**.

   The link expires after `{days}` days (Admin setting `rv_share_days`, default 7). The member can turn it off at any time, which deletes the file. The page is marked noindex. The member is told what is shared before clicking (**S3**). Confirm:
   - that the three counts are fine to show publicly without the estimate label;
   - that **S1–S5** are acceptable;
   - whether sharing needs its own consent step beyond **S3**.
10. **Other languages (Phase 4).** No language other than English is offered until an admin pastes a complete language pack: every template, every counsel string in this file, and every fixed word. Packs come from a human translator, never machine translation. Each pack must keep every `{placeholder}` and pass the banned-phrase check. In another language, the orchestrator's reasoning (English free text) is replaced by the pack's fixed fallback line. Confirm that translated counsel strings need counsel sign-off per language before the pack is pasted.
11. **Photo choice (Phase 4).** Members choose the still in their private videos: profile photo (default), bio page photo, or initials. It is still a circle crop, never animated. Shared copies never show a photo.

## 2. Strings (DRAFT)

### End card and disclaimer
- **E1 Private label:** [`rv_private_label`] "Private to you."
- **E2 Main disclaimer (every video):** [`rv_disclaimer`] "Voices are AI-generated. Figures come from this cycle's records; estimates, not promises."
- **E3 Member-voice addition:** [`rv_member_voice_note`] "Narrated with your AI voice model."
- **E4 Footer during the video:** [`rv_footer`] "Every scene comes from this cycle's records."
- **E5 Not advice (every video):** [`rv_not_advice`] "SimiSI agents draft and send only on the channels you allow. Not financial, legal or tax advice."

### Approval gate
- **G1 All sends approved:** [`rv_gate_all`] "You approved {approved} drafts before anything went out."
- **G2 Some channels pre-approved:** [`rv_gate_mixed`] "You approved {approved} drafts. Other messages went out on the channels you allowed."
- **G3 Nothing sent:** [`rv_gate_none`] "Nothing went out this cycle without your approval."
- **G4 Sends on pre-approved channels only:** [`rv_gate_channels`] "Messages went out on the channels you allowed."

### Layer 5
- **L1 Layer 5 scene note:** [`rv_l5_note`] "Education and planning only. Agents never move money; you and your advisers decide."

### Member voice
- **V1 Opt-in label (/settings/voice):** [`rv_voice_optin_label`] "Use my voice in cycle videos. My AI voice reads short lines about my own cycle, written from my records. It never says anything else, and I can turn this off at any time."
- **V2 Review step (before a member-voiced render):** [`rv_voice_review`] "Read the lines your voice will say, then click Generate. Nothing is recorded in your voice until you do."
- **V3 After voice deletion:** [`rv_voice_deleted`] "Your AI voice is deleted. New cycle videos use standard voices. You can re-make older videos in standard voices or delete them."

### Quiet cycle and notices
- **Q1 Quiet cycle card:** [`rv_quiet_cycle`] "Quiet cycle: no agents were dispatched, so there is no video this time."
- **Q2 Video ready notification:** [`rv_ready_title`] "Your cycle {n} video is ready" / [`rv_ready_notice`] "Your cycle {n} video is ready to watch on the cycle card. It's private to you." (in-app, and by email when the member's notification preferences allow; the email links to the cycle, never to the video file)
- **Q3 Quiet-cycle recap:** [`rv_quiet_recap`] "A quieter cycle, so no video was made automatically. The storyboard shows what happened, and you can still make a video."

### Shared cut (Phase 4)
- **S1 Opening line, orchestrator voice:** [`rv_share_intro`] "Here's one cycle of {first_name}'s SimiSI agents at work."
- **S2 End card and share page:** [`rv_share_note`] "Shared by {first_name}. One cycle of a SimiSI simulation: what the agents did, not results or promises. No contact is ever shown. Voices are AI-generated. Not financial, legal or tax advice."
- **S3 Shown to the member before sharing:** [`rv_share_explain`] "Anyone with the link can watch a shorter version of this video, without the reasoning, replies, bookings, Layer 5 planning, your photo or your AI voice. The link works for {days} days, and you can turn it off at any time."
- **S4 / S5 Link-ready notice:** [`rv_share_ready_title`] "Your share link for cycle {n} is ready" / [`rv_share_ready_notice`] "Copy it from the cycle card. It works for {days} days, and you can turn it off there at any time."

### Fixed member lines (member voice only; filled from records)
- **M1:** [`rv_member_intro`] "Here's what my agents did in cycle {n}."
- **M2:** [`rv_member_gate`]: G1 or G2 above, read in the member's voice.
- **M3:** [`rv_member_back`] "{replies} replies came back{booking_clause}."

## 3. What the video shows (for context)
A board:
- the member (photo or initials) on the left;
- their active agents in the middle, drawn as the SimiSI mascot, never as people;
- an approval gate;
- "the world" on the right, shown as anonymous prospect icons labelled by industry.

Scenes, in order:
1. Title card: cycle number, date, phase, the member's expertise and industry.
2. The orchestrator's reasoning (first two sentences of the cycle record).
3. Agents dispatched.
4. What each agent did (counts only).
5. Approvals.
6. Emails sent, then replies, opens and bounces as counts.
7. A booking, if one is recorded (type and time, no name).
8. Items waiting for the member.
9. The suggested next agent.
10. The end card with numbers and the disclaimers above.
