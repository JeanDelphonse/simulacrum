# Counsel review: Dashboard v2

Four member-facing statements on `/dashboard` need a decision. Each one is editable without a code
change: Admin → Legal text, under the keys shown (they start as drafts).

## 1. "… invested" (greeting line) — `dash_meta_line`

**Shown:** "3 simulations generated · $2,085 invested"

**What the number is:** `User.total_spend`. Each time a simulation finishes, the app adds what was
charged for it. When nothing was charged (a comp, a 100% voucher or an org credit), it adds the list
price instead. So the figure can be higher than what the member actually paid.

**What we did:** we kept the old wording ("invested") and did not use the brief's "invested in your
growth", which reads as a claim about real spend and its purpose. Format changed from "$2085.00" to
"$2,085".

**Question for counsel:** can we keep "invested" for a figure that may include comped list prices?
Options:
- (a) Keep as is.
- (b) Rename it to "simulation value".
- (c) Show only money actually paid. That is a code change: sum `amount_charged_cents`.
- (d) Drop the amount.

## 2. Pick-up approvals line — `dash_pickup_drafts_*`, `dash_pickup_needs_*`, `dash_pickup_ran`

**Shown:** "Cycle 10 ran yesterday. 2 drafts are waiting for your approval." or "… 2 items need your
decision."

**What it counts:** the same items as the command center's "Needs you", for that one simulation only:
- drafts awaiting approval (plan steps and draft variants);
- agent actions held for the member's approval (escalations);
- action items of type critical/action;
- expert suggestions.

Nothing is sent without the member's approval; the line only tells them something is waiting.
"Yesterday"/"today" use UTC dates.

**Question:** is "waiting for your approval" accurate wording for all of these? Expert suggestions
are recommendations, not approvals; they are counted under "items need your decision" only when no
drafts are waiting.

## 3. "Writes your bio" — `dash_sources_writes`

**Shown** in green on the career source the bio is generated from.

**Accuracy:** the bio is generated from that source's text (plus what the member entered in
Settings). This label marks which source that is; it does not mean SimiSI writes and publishes
without the member. Bios publish only when the member publishes, and only when the source-data gate
passes.

**Question:** is "Writes your bio" acceptable, or should it be "Used for your bio" (the wording on
`/resumes`)?

## 4. How a bio source is chosen — `dash_sources_note`

**Shown:** "Your bio comes from the newest source with enough career detail. Add a LinkedIn export or
another resume to switch, then pick Use for my bio."

**Accuracy:**
- The rule is `bio_readiness`: the member's chosen source if it still has enough detail; otherwise
  the newest source that passes the structural check (dated roles, length, resume sections).
- A member can also go back to automatic.
- When no source passes, the card says so, and the bio uses the career history the member entered
  in Settings, if there is enough of it.

**Question:** approve as written.

## Not changed

These were moved unchanged from the old dashboard:
- outcome check-in wording;
- partner welcome;
- sponsor and transition banners;
- the Founder Track headline and line, copied from `/founder`. The Founder line says "The evaluation
  preview is free", as the `/founder` page already does.
