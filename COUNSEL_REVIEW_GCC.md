# Counsel review: Growth Command Center v2 (`/simulations/<id>/gcc`)

**Status: DRAFT.** Nothing here is live. The page is on the branch `feat/gcc-v2`. All the new
wording is in Admin → Legal Text (`gcc_*` keys), so it can be changed without a code release.

**What the page is.** A member's private control page for one simulation. It shows:
- what the member's AI agents did each cycle;
- what is waiting for the member's decision;
- income the member logged;
- model estimates of what each agent could add.

Only the member sees it. Partner advisers and share links keep the old page unchanged.

**What does not change.**
- Agents only prepare drafts. Every send still needs the member's approval, and the send gates are
  the same.
- The run schedule, limits and the Run cycle rules are the same.
- No existing disclaimer was removed.

---

## 1. Two kinds of money, kept apart

**Confirmed income.** This is income the member logged, or that a connected account verified. It is
the only money in the "Confirmed income" card (Today and Results) and in the return line on Results
("Return so far: N× what you paid ($X confirmed · $Y paid)"). The card says: "Income you logged or a
connected account verified. Nothing simulated is counted."

**Simulated figures.** These are model estimates: per agent, per layer, and per month on Results.
Every one carries the word **Simulated**, and most also carry "an estimate, not earnings or a
promise". Where they appear:

| Where | Label next to the figure |
|---|---|
| Results: "Simulated monthly" card (dashed border) | "Simulated" + "an estimate, not earnings or a promise" + "How it's worked out" link |
| Agents → Table: Simulated value column | column header "Simulated value" + footnote: "Simulated value is a model estimate of what an agent could add in a month. It is not money you have earned." |
| Agents → Map: each agent card and each layer total | "SIMULATED $X / month" on each + legend: "Layer totals are simulated, not earned." |
| Agent detail panel | "Simulated" + the note |

A test fails the build if any simulated figure on any tab appears more than 160 characters from the
word "Simulated" or "estimate". The page header shows no money at all.

**Questions.**
1. Is "Simulated" plus "an estimate, not earnings or a promise" enough, or should every figure
   carry the full note? On the Map, each card has only the word, and the note is in the legend.
2. The Map shows "/ month" for each agent's value. The model's value is monthly, and cycles run
   daily or weekly, so "/ cycle" would overstate it. Is "/ month" acceptable?
3. The return line divides confirmed income by what the member paid. Should it carry its own note,
   for example "based on income you logged"?

## 2. "Nothing is sent without your approval"

This line is the footer of "Needs you" on Today (`gcc_needs_footer`). The same promise sits next to
every "Turn it on" button: "Turning it on lets it draft; you approve every send." (`gcc_turn_on_note`)

The code supports both lines:
- Plan steps that send wait for Approve.
- Escalated actions wait for Approve or Reject.
- Social posts are drafted and opened for the member to post.
- Turning an agent on goes through the same server checks as Manage agents.

**Question.** Is the absolute wording ("nothing is sent") acceptable? It holds today. A future
automatic-send feature would have to change this line first.

## 3. Expert card

Today shows the member's assigned expert: name, area, photo or initials, Message, View bio, and
"Change expert".
- The expert's phone number is not shown.
- The expert's email address is not shown as text. Message opens the member's own email program
  addressed to the expert, which is the existing contact path.

**Question.** Is a `mailto:` link acceptable? The address can be read from the link.

## 4. Compare with peers

This is an optional toggle on Agents → Map, using the existing peer calibration feature (Layers 1
and 2). Note (`gcc_peers_note`): "Suggestions from your calibration circle, without names. Layers 1
and 2 only. Nothing changes unless you accept it." The data and the consent rules are the same as
before.

## 5. Things removed because they could mislead

- **Harvest panel.** It listed every connector as "Live", whether connected or not. Members now see
  each source's real state today, and the panel says it is today's state, not the cycle's.
- **Score panel.** It showed fixed dollar ranges per layer, with no "Simulated" label. Members now
  see each action's real score and, per layer, the simulation's own range labelled "Simulated" with
  the note "an estimate, not earnings or a promise", and that it is the layer's estimate, not the
  action's result.
- **Explore/exploit switch.** It had no effect on the engine. The engine now honours it, so the
  switch and the "Next cycle" wording are true.
- **AI usage cost.** The platform's per-cycle AI cost is no longer shown to members in Compare.
- **Old map stat boxes.** These were "Monthly income" and "Wealth (cum.)" with no label. The Map
  no longer has them.

Advisers still see the old page, which includes the old Harvest and Score panels. Counsel may want to review
that page separately.

## 6. Wording to approve (Admin → Legal Text)

| Key | Text |
|---|---|
| `gcc_simulated_label` | Simulated |
| `gcc_simulated_note` | an estimate, not earnings or a promise |
| `gcc_confirmed_note` | Income you logged or a connected account verified. Nothing simulated is counted. |
| `gcc_layer_totals_note` | Layer totals are simulated, not earned. |
| `gcc_table_footnote` | Simulated value is a model estimate of what an agent could add in a month. It is not money you have earned. |
| `gcc_needs_empty` | Nothing waiting. Your agents are working. |
| `gcc_needs_footer` | When something lands here you'll get a notification. Nothing is sent without your approval. |
| `gcc_turn_on_note` | Turning it on lets it draft; you approve every send. |
| `gcc_explore_line` | Simi is trying different approaches to learn what works for you. From cycle {end} it focuses on what worked. |
| `gcc_exploit_line` | Simi is focusing on the approaches that worked best in your earlier cycles. |
| `gcc_explore_hold_line` | Simi keeps trying different approaches until you switch to focusing. |
| `gcc_peers_note` | Suggestions from your calibration circle, without names. Layers 1 and 2 only. Nothing changes unless you accept it. |
| `gcc_expert_empty` | No suggestions right now. |
| `gcc_video_intro` | A narrated overview of your simulation, about 60 to 90 seconds, in your own voice. |
| `gcc_video_next_note` | Next you'll read and edit it, then choose to record. |
| `gcc_replay_note` | A replay of what your agents did in this cycle, from its records. |

The existing texts the page reuses are unchanged: the settings modal disclaimer, the voice training
price line and the cycle replay notices.
