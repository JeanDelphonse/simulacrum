# Counsel review: Home page v2

Branch `feat/home-v2`. This file lists the claims on the rebuilt home page (`/`) that need a legal or compliance read before it goes live. Each item gives the exact wording, where it appears, and what changed from the current page.

Nothing here is a new figure. Every number on the page is either the same example figure as the current page, or comes from Admin (prices, partner share, minutes).

---

## 1. "21 days" in the headline, "24 months" elsewhere

The new H1 is **"Your next 21 days, mapped out before you live them."** The current H1 says "Your next 24 months…".

The product still produces a **24-month** plan, so 24-month wording remains. Every mention is listed below.

**On the home page (visible):**

| # | Where | Wording |
|---|---|---|
| 1 | H1 | "Your next **21 days**, mapped out before you live them." |
| 2 | Who it's for, first card | "Map my next **21 days**" |
| 3 | Sample plan card, axis | Ticks "Start · 6 · 12 · 18 · **24 mo**"; three bars over 24 months |
| 4 | Sample plan card, rows | "Months 1–3", "Months 4–12", "**Months 13–24**" |
| 5 | How it works, step 2 | "Get realistic income ranges for the next **24 months**, from your fastest option…" (unchanged) |
| 6 | Case study, third column | "**Months 13–24** · An online course" (unchanged) |
| 7 | Pricing, Full plan feature | "**24-month income plan**: realistic monthly ranges…" (unchanged) |

**On the home page (meta):**

| # | Where | Wording |
|---|---|---|
| 8 | `<title>`, `og:title`, `twitter:title` | "SimiSI: your next **21 days**, mapped out before you live them" (updated to match the H1) |
| 9 | Meta description | No duration (unchanged) |

**In the menu bar, which must stay unchanged:**

| # | Where | Wording |
|---|---|---|
| 10 | "For professionals" dropdown (`site_nav.py`) | "Free to start: **24 months** of income across five layers" |

**Elsewhere on the site (not touched by this change):**

| # | Where | Wording |
|---|---|---|
| 11 | `/methodology` meta description | "How SimiSI plans your next **24 months**…" |
| 12 | `/transition-package`, five places | "a **24-month** plan", "**24-month** career simulation", "over the next **24 months**", "**24-month** simulation, all five layers" |
| 13 | `/partners` | "…a **24-month** income plan they can act on." |
| 14 | `/transition/join` | "A full **24-month** simulation…" |
| 15 | Contact invite email (`contact_invite_service.py`) | "…a **24-month** career plan…" |

**Question for counsel:** the headline promises the next 21 days are "mapped out", but the deliverable is a 24-month range plan plus a first-5-steps checklist. Is "21 days" fair? The closest thing the product makes to a 21-day map is the first-steps checklist and the first cycle of agent work.

Options:
- (a) accept as is;
- (b) add a qualifier, for example "Your next 21 days, and the 24 months after";
- (c) go back to "24 months".

This also applies to item 2, "Map my next 21 days".

## 2. Sample figures (hero card and case study)

Same figures as the current page, now drawn as bars on one timeline:
- Consulting: $4K–$9K/month, months 1–3.
- Advising and workshops: $2K–$5K/month, months 4–12.
- An online course: $1K–$4K/month, months 13–24.
- First step: "Email 10 former colleagues offering a 4-week program review."

Labels:
- The card is tagged **"Example figures"**, and its caption reads "Example figures. Estimate, not a promise." (`estimate_label`).
- The step box is headed "Your first step · confidence: moderate". The confidence level is part of the example, not a computed value.

**Question:** is "confidence: moderate" on an example card clear enough as part of the illustration? It is styled like a real plan output.

## 3. Case study, "One career, five ways to earn"

- Under the H2: "Sample plan: senior program manager, 15 years, laid off in 2026." This line is unchanged.
- Below it, `legal('illustrative_label')`: "Illustrative case study: a composite example, not a real customer's results." followed by "Estimate, not a promise."
- The H2 says **five** ways to earn, but the three columns show **three** streams. The five layers are explained on `/methodology`, which is linked next to the H2.

**Question:** is "five ways" with three examples shown acceptable, or should the H2 say "One career, several ways to earn"?

## 4. Testimonial

- The slot shows the top approved, featured member feedback (unchanged logic). It is not shown when there is none.
- Under it, unchanged: `legal('typical_results')`, "Individual experience. Results vary and are not typical; most members earn less. Testimonials are from real members and were not paid for."
- No testimonial is written into the page or the seed data. The test data uses clearly fictional "test quote" strings that never ship.

## 5. "We never touch your money."

This trust point replaces "Your money never moves." Its body: "SimiSI doesn't trade, invest or transfer funds." The FAQ keeps `l5_note_short`.

**Question:** checkout takes the member's payment for the full plan, so "never touch your money" could be read literally. Is it acceptable given the body text? Alternatives:
- "We never move your money."
- "Your investments stay yours."

## 6. "You decide what goes out." (honesty rule of 2026-10-29)

The brief proposed "You approve what goes out" and "You edit, approve and send". Those were **not** used. Under the owner decision of 2026-10-29, outreach runs on the channels a member allows, and the email channel is on by default. The page therefore says:
- **Trust point:** "You decide what goes out. You review every draft and choose which channels each assistant can use. Switch a channel off and every message on it waits for your okay."
- **First-step box:** "Simi drafts it. You review it and choose the channels it can use."
- **FAQ:** "…send only on the channels you switch on…" and the email-permission answer, both verbatim.

**Question:** "You review every draft" on the trust point. With a channel on, an agent's message can go out before the member opens it, so "review" means the member *can* review it, not that review comes first. Is that acceptable, or should it read "You can review every draft"?

## 7. Launch pricing

- The price comes from Admin → Pricing (the checkout source). Nothing is hardcoded.
- During a discount, the Full plan card shows:
  - a gold pill with the Admin label, or "Launch special" if there is none;
  - the current price, with the regular price struck through (screen readers hear "Regular price");
  - the existing 72-hour countdown, when the discount has an end time.
- With no discount, it shows the regular price only.
- "No subscription. Prices in US dollars, confirmed at checkout." sits under the pricing H2.

**Question:** the regular price is struck through. Under FTC and state reference-price rules it must be a price the plan genuinely sold at for a reasonable period. Please confirm that holds for each discount Admin creates.

## 8. Partner line

The coach card reads **"Partner program · {N}%"**. N comes from `partner_commission_rate` (default 20%, currently 35% in production per the brief), and it updates when Admin changes it.

**Question:** a bare percentage on a card could be read as a guaranteed earning. Should it say what the percentage is of, for example "Partner program · {N}% commission"? The `/partners` page carries the full terms.

## 9. Founder note

"Built by JD Delphonse, a program manager with 15+ years at Adobe, Dell, JPMorgan Chase and Wells Fargo, who went independent himself." This is verbatim from the current page. The employer names are factual claims about the founder. Please confirm no employer agreement limits naming them.
