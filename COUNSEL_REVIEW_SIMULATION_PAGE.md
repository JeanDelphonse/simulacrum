# Counsel review: simulation page v2 (`/simulations/<id>`)

**Status: DRAFT.** Nothing here is live. The page is being redesigned; the wording below goes into
Admin → Legal Text (`legal_text` keys) so it can be changed without a code release.

**What the page is.** A member's private results page for one wealth simulation. It shows estimated
rate and income ranges, five income "layers" with suggested income opportunities, and the AI agents
that can work on each layer. It is seen only by the member and people they invite to view it.

**What does not change.** Agents only prepare drafts, and every send still needs the member's approval.
Income figures stay ranges, never single numbers. The PDF export keeps its current content and wording.

---

## 1. Where "Estimate, not a promise" now appears

**Today.** The label (`estimate_label`, "Estimate, not a promise") sits next to every income range on
every opportunity card, together with a "How we estimated this" link on each card.

**Proposed.**
- **Section headers.** The label appears once in the header of each section that shows money:
  - the "Your numbers" row;
  - each layer's opportunities card, which reads: "Monthly income ranges are estimates, not promises ·
    scale $0 to $Xk a month".
- **Each opportunity.** The "How we estimated this" explanation stays on every opportunity when it is
  opened.
- **Collapsed opportunities.** These rows show a range and a bar but no label of their own. The only
  label is in the card header directly above them.

**Question.** Is one label per section enough, given that collapsed rows show a range without a label
next to it?

## 2. Range bars and "Middle $X"

**What is shown.**
- **Rate and income cards.** The billable-rate and annual-income cards each show the range as a bar
  from low to high, with a marker and the words "Middle $X/hr" (or "Middle $X a year").
- **Opportunity bars.** Each opportunity shows its monthly range as a bar on a shared scale, $0 to
  $Xk a month.

**Where the numbers come from.** They are the calibrated range: low, middle and high of a reference
dataset matched to the member, with the source cited.

**Questions.**
- Could a marker plus "Middle" read as a projection or a target? Alternatives:
  - "Typical $X/hr";
  - drop the marker and show the range only.
- Could bars on a shared scale suggest one opportunity will out-earn another, rather than showing
  estimated ranges?

## 3. "Confidence: Moderate" and the sources link

**What is shown.**
- **Confidence card.** The card shows the calibration confidence tier (High, Moderate or
  Directional), with: "Ranges, not point estimates, each anchored to a cited source."
- **Today's ceiling.** Our reference data is still marked for review, so confidence is capped at
  Moderate.
- **"See sources".** This link opens the Rate Card result, where the source name, link, credibility
  tier and as-of date are shown.

**What happens with no data.** If the member has no calibrated numbers yet, the cards say
"Not enough data yet", never $0.

**Questions.**
- Is the confidence wording acceptable?
- Is one link to the sources enough, or should the source name appear on the card itself?

## 4. "Turn on the N recommended" and the approval sentence

**What the button does.**
- **Scope.** It turns on up to N agents (an Admin setting, default 3) that the platform recommends
  for this member's background.
- **Confirmation first.** A confirmation lists the agents before anything is turned on.
- **Sidebar sentence (DRAFT).** The sidebar always shows: "Turning one on lets it draft; you approve
  every send."

**Is that sentence true?** Yes:
- agents prepare drafts;
- outgoing messages wait for the member's approval;
- channels the member has pre-approved in their own autonomy settings are the existing exception,
  already covered in the cycle-video wording ("on the channels you allow").

**Questions.**
- Should the sentence mention pre-approved channels? Suggested wording: "Turning one on lets it
  draft; nothing is sent without your approval or a channel you've allowed."
- Is a one-click bulk action acceptable with the confirmation step?

## 5. "Your next step" wording (DRAFT)

The page shows one of these:
1. "Your simulation is being written."
2. "Drafts waiting for your approval: N." with the button "Review drafts (N)"
3. "Run your Rate Card to see your numbers"
4. "Agents ready to run in Layer X: N."
5. "Turn on Layer X agents"
6. "Your agents are working. See what they did."

**Question.** Does any of these imply an outcome or an income result? They are written as actions
only. Counts are written as "label: N" so they read correctly for one or many.

## 6. Stored AI summary bullets

**How the bullets are made.** Each layer gets a short headline and three "Why this layer fits you"
bullets.
- **New simulations.** They are written once, by the same AI call that writes the layer's analysis.
- **Existing simulations.** They are filled once, either:
  - from the first sentences of the analysis (no AI); or
  - by a one-time AI summary, run only if approved.
- **Never on page view.** They are never written when the page is viewed. The full analysis stays one
  click away ("Read the full analysis").
- **Same filter as the analysis.** Layer 5 text goes through the same compliance filter as the
  analysis: education and planning only, no investment advice.

**Questions.**
- Could a three-bullet summary overstate the full analysis? For example, it might drop a qualifier
  such as "if you build an audience first".
- Should the bullets carry a label such as "Summary of the analysis below"?
- Should the bullets be checked against the banned-phrase list before they are stored? The plan does
  this.

## 7. Strings to add to Admin → Legal Text (DRAFT)

| Key (proposed) | Text |
|---|---|
| `sp_numbers_note` | "Ranges, not point estimates, each anchored to a cited source." |
| `sp_numbers_empty` | "Not enough data yet. Your Rate Card agent fills this in." |
| `sp_confidence_empty` | "No rating yet. It appears with your first numbers." |
| `sp_opps_note` | "Monthly income ranges are estimates, not promises · scale $0 to {scale} a month" |
| `sp_agents_approval` | "Turning one on lets it draft; you approve every send." |
| `sp_bulk_confirm` | "Turn on the recommended agents ({n})? They will draft for you; you approve every send." |
| `sp_next_generating`, `sp_next_review`, `sp_next_rate_card`, `sp_next_run`, `sp_next_turn_on`, `sp_next_working` | the six sentences in item 5 |
| `sp_bullets_label` | "Why this layer fits you" |

Existing keys used unchanged: `estimate_label` and the estimate explanation ("How we estimated this").
