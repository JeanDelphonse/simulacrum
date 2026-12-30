"""The one source for disclaimer, disclosure and claims wording (hard rule 2).

Templates call the Jinja global ``legal('key', **values)``; Python (agent
prompts, emails, the Layer 5 fallback) calls ``legal_text.get('key', **values)``.
Nothing else may carry this wording: tests fail on copies pasted elsewhere.

Every default below is a DRAFT for counsel (COUNSEL_REVIEW.md). Rows are seeded
with status 'draft'; an admin marks one 'counsel_approved' from
Admin → Legal text after sign-off. Code never sets the approved status, and
editing an approved text puts it back to draft.

Placeholders use str.format names ({sender_name}); a missing value renders as
an empty string rather than raising.
"""
from __future__ import annotations

import logging
import string
from datetime import datetime

logger = logging.getLogger(__name__)

# key -> (label for Admin, default body)
DEFAULTS = {
    'estimate_label': ('Next to every projected income range', 'Estimate, not a promise'),
    'estimate_basis_intro': (
        'Top of the "How we estimated this" panel',
        'This range is a model estimate based on the assumptions and sources below. It is not a '
        'forecast of what you will earn. Your results depend on your field, effort, market and many '
        'factors we cannot see.'),
    'base_rate_l3_l4': (
        'Layers 3 and 4 estimates only',
        'Results for courses, products, newsletters and similar offers vary widely. Most people who '
        'try earn less than the upper end of this range, and many earn little or nothing.'),
    'self_reported_label': ('Income a member recorded themselves',
                            'Self-reported by the member, not verified by SimiSI'),
    'typical_results': (
        'Under any testimonial that mentions money, clients or results',
        'Individual experience. Results vary and are not typical; most members earn less. '
        'Testimonials are from real members and were not paid for.'),
    'typical_results_member': (
        "Under a member's own bio-page testimonial that mentions results",
        'Individual experience; results vary.'),
    'illustrative_label': ('Case studies and sample runs',
                           "Illustrative case study: a composite example, not a real customer's results."),
    'share_roi_disclosure': ('Public share-ROI card',
                             'Self-reported by the member and not verified. Results vary; most members earn less.'),
    'l5_banner': (
        'Top of every Layer 5 result',
        'Education and planning only, not investment, tax or legal advice. SimiSI is not a '
        'registered investment adviser, broker-dealer, CPA or law firm.'),
    'l5_note_short': ('Short Layer 5 note (home page, integrations, settings)',
                      'Education and planning only. These agents explain options; they never trade or move money.'),
    'l5_referral_adviser': (
        'End of allocation, projection, fund-type and policy outputs',
        'Before acting on any of this, talk to a fee-only fiduciary financial adviser who can look '
        'at your full situation.'),
    'l5_referral_cpa': ('End of tax and entity outputs',
                        'Before filing or changing your entity, review this with a CPA or enrolled agent.'),
    'l5_referral_attorney': (
        'End of estate and entity outputs',
        'Wills, trusts, beneficiaries and entity documents should be prepared or reviewed by a '
        'licensed attorney in your state.'),
    'l5_agent_rules': (
        'Prompt rules for every Layer 5 agent (not shown to users)',
        'You provide general financial, tax and legal education, not personalised advice. Never name '
        'a security, fund, ticker, crypto asset or financial product to buy or sell. Never tell the '
        'user to buy, sell, or allocate a specific amount or percentage; describe scenarios as general '
        "illustrations ('a common approach is…', 'in a scenario where…'). Do not give tax-filing or "
        'legal advice; explain concepts and list questions to ask a professional. Do not promise or '
        'imply returns. End with this exact line: {referral}'),
    'l5_agent_rules_strict': (
        'Stricter Layer 5 rules for the one regeneration after a filter hit',
        'Your previous draft named a specific product or told the user to trade. Rewrite it as pure '
        'education: no fund, ETF, stock, ticker, crypto asset, brokerage or product name anywhere; no '
        'verbs telling the user to buy, sell, move or allocate money; no amounts or percentages '
        'presented as what the user should do. Describe categories and trade-offs only.'),
    'l5_fallback': (
        'Shown when a Layer 5 output breaks the rules twice',
        "We couldn't produce this planning document within our education-only rules. Try again, or "
        'take your questions to a fee-only fiduciary adviser, CPA or attorney.'),
    'l5_unavailable': ('Layer 5 switched off by Admin',
                       'Wealth planning agents are temporarily unavailable. Your existing documents are still here.'),
    'email_footer': (
        'Bottom of every outreach and campaign email',
        'Sent by {sender_name} via SimiSI · {sender_postal_address} · You received this because '
        '{sender_name} thought it relevant to your work. Unsubscribe: {unsubscribe_url} · or reply STOP.'),
    'email_reply_optout': ('Reply-to-opt-out line', 'Reply STOP to stop receiving emails from {sender_name}.'),
    'postal_address_required': (
        'Blocks sending until the member sets an address',
        'Add your mailing address in Settings before sending. The law requires a valid postal address '
        'in commercial email.'),
    'campaign_paused': (
        'Automatic campaign pause',
        'We paused this campaign: {bounce_rate}% of recent emails bounced and {complaint_rate}% were '
        'marked as spam, above the safe limits. Check your list, then resume.'),
    'import_source_blocked': (
        'Purchased or scraped list import',
        "We can't import purchased, rented or scraped lists. Import only people you have a "
        'relationship with or who agreed to hear from you.'),
    'linkedin_manual': ('LinkedIn drafts',
                        "SimiSI doesn't post or message on LinkedIn for you. Copy this draft and post or "
                        'send it yourself.'),
    # Founder Track (FOUNDER_PLAN.md). Drafts for counsel.
    'founder_refund_terms': ('Founder Track refund terms',
                             'Refundable within {days} days of payment.'),
    'founder_report_disclaimer': (
        'Founder readiness report and scores',
        'Scores describe what your documents show today. They are not a prediction of funding or of '
        'investor decisions. Each finding cites the passage it comes from, so you can check it.'),
    'founder_not_advice': (
        'Founder agent outputs (legal, tax, finance, fundraising)',
        'This is planning help, not legal, tax or investment advice. Check decisions about your company, '
        'its securities and its taxes with a qualified attorney or CPA.'),
    'startup_projection_note': (
        'Startup page (new layout): under the founders\' plan chart and projected figures',
        'This is the founders\' own projection. It is not a SimiSI forecast and not a prediction of returns for '
        'investors.'),
    'startup_counsel_disclaimer': (
        'Startup page (new layout): footer, wording from counsel',
        'This page is for information only. It is not an offer to sell, or a solicitation of an offer to buy, any '
        'security.'),
    'startup_claims_note': (
        'Public startup page, next to traction and claims',
        'Information on this page is provided by the founders. Items marked founder-stated have not been '
        'checked against evidence. SimiSI does not verify, endorse or offer any investment.'),
    'investor_update_footer': (
        'Bottom of every investor update email',
        'Sent on behalf of {sender_name} by SimiSI. This update is information, not an offer to sell or a '
        'solicitation to buy securities. Unsubscribe: {unsubscribe_url}'),
    'founder_on_behalf_note': (
        'Founder outreach sent through SimiSI (intro requests, follow-ups, investor updates)',
        'Sent on behalf of {founder_name} by SimiSI. {founder_name} approved this message; replies go '
        'straight to them.'),
    'investor_access_terms': (
        'Startup page investor access (unlock page, investor view, one-pager)',
        'Investor access is a flat fee paid to SimiSI to read this startup page. Paying does not verify that '
        'you are an accredited investor, is not tied to any investment, and is not an offer to sell or a '
        'solicitation to buy securities. SimiSI does not verify, endorse or offer any investment. If the founders '
        'unpublish the page within {days} days of your payment, the fee is refunded.'),
    # Founder Track concierge onboarding (COUNSEL_REVIEW_CONCIERGE.md). Drafts for counsel.
    'concierge_consent': (
        'Concierge: consent checkbox on the admin create form (C1)',
        '{consent_given_by} authorized SimiSI to receive these documents and to evaluate them on behalf of '
        '{primary_name} for the purpose of preparing a Founder Track evaluation. Recorded by {admin_name} on {date}.'),
    'concierge_consent_source_label': (
        'Concierge: consent source field label (C2)',
        'Who gave consent (the founder, or the referrer acting for them)'),
    'concierge_nda_label': ('Concierge: NDA flag label (C3)',
                            'An NDA covers these documents (reference kept in notes)'),
    'concierge_confidentiality': (
        'Concierge: confidentiality banner in the admin area (C4)',
        'Founder documents are confidential. They are stored encrypted, visible only to admins with concierge '
        "permission and to the venture's primary founder, and are never public or used in analytics."),
    'concierge_not_advice': (
        'Concierge: required disclaimer on the evaluation, preview and result emails (E1)',
        'Not investment advice and not a promise of funding.'),
    'concierge_eval_basis': (
        'Concierge: evaluation basis (E2)',
        'This evaluation was prepared by SimiSI from the documents provided. Scores describe what those documents '
        "show today. Fields marked 'Needs founder input' could not be found in them."),
    'concierge_missing_docs': (
        'Concierge: lower-confidence note when documents are missing (E3)',
        'Some documents were not provided, so parts of this evaluation rest on less evidence.'),
    'concierge_ai_review': ('Concierge: AI and human review note (E4)',
                            'The evaluation was drafted with AI and reviewed by a SimiSI team member.'),
    'concierge_unlocks': (
        'Concierge preview: what accepting unlocks (P1)',
        'Accepting gives you the full evaluation, your recommended agent team, your step-by-step execution plan, '
        'your documents and a private startup page draft, in your own account.'),
    'concierge_ownership_terms': (
        'Concierge preview: ownership terms on acceptance (P2)',
        'When your payment is confirmed, this venture, its documents, the final evaluation, the agent team, the plan '
        'and the startup page draft become yours. SimiSI keeps read-only access for support; it edits only with your '
        'permission.'),
    'concierge_days_left': (
        'Concierge preview: days left (P3)',
        'This evaluation is available until {expires_on} ({days_left} days left). If it is not accepted by then, the '
        'documents and the evaluation are permanently deleted.'),
    'concierge_decline_confirm': (
        'Concierge preview: decline confirmation (P4)',
        'Decline this evaluation? It will be permanently deleted with your documents on {deletion_date}. You can '
        'still accept it until then.'),
    'concierge_revision_note': (
        'Concierge preview: revision request note (P5)',
        'Ask SimiSI for a revision. The {window_days}-day window keeps running unless SimiSI extends it.'),
    'concierge_fee_line': (
        'Concierge preview: fee line (F1)',
        'Consultation fee: {fee} (one time). This replaces the Founder Track fee for this venture; you will not be '
        'charged both.'),
    'concierge_refund_policy': (
        'Concierge: refund policy on the preview and receipt (F2; effect per decision D5)',
        "Refundable within {refund_days} days of payment. A refund locks the venture's paid features again; it stays "
        'in your account.'),
    'concierge_receipt_footer': (
        'Concierge: receipt email footer (F3)',
        'Payment received for the SimiSI consultation fee. This is not an investment and does not give anyone a '
        'stake in your company.'),
    'concierge_invite_subject': ('Concierge: share/invite email subject (M1)',
                                 'Your SimiSI Founder Track evaluation for {venture_name} is ready'),
    'concierge_invite_body': (
        'Concierge: share/invite email body (M1)',
        '{primary_name}, SimiSI has prepared a Founder Track evaluation of {venture_name} from the documents '
        '{consent_given_by} shared with us. Preview it and decide whether to accept it: {link}. The link works only '
        'for {primary_email} and expires on {expires_on}.'),
    'concierge_reminder': (
        'Concierge: reminder email (M2, day 7 / day 21)',
        'Your evaluation of {venture_name} is waiting. {days_left} days left before it and your documents are '
        'deleted.'),
    'concierge_final_reminder': (
        'Concierge: final reminder email (M3, days before expiry)',
        'Last reminder: on {expires_on} your evaluation of {venture_name} and the documents behind it will be '
        'permanently deleted unless you accept it.'),
    'concierge_accepted_email': (
        'Concierge: acceptance confirmation and receipt email (M4)',
        "{venture_name} is now in your SimiSI account. Start with the fields marked 'Needs founder input'."),
    'concierge_deleted_email': (
        'Concierge: deletion notice email to the founder (M5, optional)',
        'Your evaluation of {venture_name} was not accepted and has been permanently deleted, together with the '
        'documents shared with us, on {date}.'),
    'concierge_email_mismatch': (
        'Concierge: invitation opened by another or an unverified account (M6)',
        'This invitation was sent to another email address. Sign in with that address, or ask SimiSI to update it.'),
    'concierge_privacy_deletion': (
        'Concierge: deletion statement for the privacy policy and the preview (R1)',
        'If a concierge evaluation is declined or not accepted within {window_days} days of being shared, SimiSI '
        'permanently deletes the uploaded documents and the evaluation. A minimal record (dates, status and fee) is '
        'kept.'),
    'concierge_backups': (
        'Concierge: backup retention for the privacy policy (R2; backup_days to be confirmed with the host)',
        'Deleted data can remain in encrypted server backups for up to {backup_days} days, after which the backups '
        'are overwritten.'),
    'concierge_admin_access': (
        'Concierge: admin access after transfer (R3)',
        'After you accept, SimiSI staff can view your venture read-only to support you. They can change it only if '
        'you turn on support access.'),
    # Self-Directed Venture Agent (SIM-PRD-SDVA-001)
    'sdva_concept_test_disclosure': (
        'SDVA: disclosure on every concept-test landing page',
        'This is a concept test run by SimiSI. The product described on this page does not exist yet. We are '
        'measuring interest before anyone builds it. Nothing is for sale here and nothing will be charged.'),
    'sdva_test_privacy': (
        'SDVA: privacy note under the concept-test sign-up form',
        'If you leave your email, SimiSI uses it only to tell you whether this product goes ahead. It is never '
        'shared or sold, never passed to a future owner of the venture, and is deleted within {retention_days} '
        'days.'),
    'sdva_page_disclaimer': (
        'SDVA: no-warranty disclaimer on SDVA startup pages',
        'This venture was originated by SimiSI\'s Self-Directed Venture Agent. Its plans, documents and team design '
        'are hypotheses written by AI, not facts. Only the entries in the evidence ledger come from real tests, and '
        'they are small early samples. SimiSI gives no warranty about the venture, its market, its results or its '
        'value. This page is not an offer of securities or investment advice.'),
    'sdva_page_disclaimer_sold': (
        'SDVA: note on a sold SDVA startup page',
        'Originated by SimiSI\'s Self-Directed Venture Agent.'),
    'sdva_transfer_agreement': (
        'SDVA: venture transfer agreement shown before purchase (draft for counsel)',
        'Venture transfer agreement for {venture_name}.\n\n'
        '1. What you receive. On payment of {price}, SimiSI assigns to you all of its rights, including '
        'intellectual property, in the venture\'s startup page and address, its documents, team configuration, '
        'plan, evidence ledger and aggregate test results. You receive no personal data of anyone who took part '
        'in a test.\n\n'
        '2. SimiSI\'s stake. In return SimiSI keeps a {stake_pct}% equity stake in the venture, issued when the '
        'venture is incorporated or through the instrument counsel chooses ({instrument}). You agree to sign '
        'the documents needed to issue it.\n\n'
        '3. No warranty. The venture is provided as is. Its documents were written by AI and are hypotheses. '
        'SimiSI makes no warranty about the venture, its market, its results, its value, or that it does not '
        'infringe any right.\n\n'
        '4. Limitation of liability. SimiSI\'s total liability under this agreement is limited to the amount '
        'you paid. SimiSI is not liable for indirect or consequential loss.\n\n'
        '5. Refunds. {refund_policy}\n\n'
        '6. One buyer. The venture is sold once. If another buyer completes payment first, your payment is '
        'refunded in full.'),
    'sdva_refund_none': (
        'SDVA: refund policy (no refunds after transfer)',
        'No refund is given once ownership has been transferred to you.'),
    'sdva_refund_window': (
        'SDVA: refund policy (refund window)',
        'You may ask for a full refund within {refund_days} days of the transfer; the venture then returns to '
        'SimiSI.'),
    # Run Videos (SIM-PRD-RUNVIDEO-001), DRAFT: COUNSEL_REVIEW_RUN_VIDEOS.md
    'rv_private_label': ('Run videos: private label (E1)', 'Private to you.'),
    'rv_disclaimer': (
        'Run videos: main disclaimer, every video (E2)',
        "Voices are AI-generated. Figures come from this cycle's records; estimates, not promises."),
    'rv_member_voice_note': ('Run videos: member-voice note (E3)', 'Narrated with your AI voice model.'),
    'rv_footer': ('Run videos: footer during the video (E4)', "Every scene comes from this cycle's records."),
    'rv_not_advice': (
        'Run videos: not advice, every video (E5)',
        'SimiSI agents draft and send only on the channels you allow. Not financial, legal or tax advice.'),
    'rv_gate_all': ('Run videos: every send approved (G1)', 'You approved {approved} drafts before anything went out.'),
    'rv_gate_mixed': (
        'Run videos: some channels pre-approved (G2)',
        'You approved {approved} drafts. Other messages went out on the channels you allowed.'),
    'rv_gate_channels': (
        'Run videos: sends on pre-approved channels only (G4)',
        'Messages went out on the channels you allowed.'),
    'rv_gate_none': ('Run videos: nothing sent (G3)', 'Nothing went out this cycle without your approval.'),
    'rv_l5_note': (
        'Run videos: Layer 5 scene note (L1)',
        'Education and planning only. Agents never move money; you and your advisers decide.'),
    'rv_voice_optin_label': (
        'Run videos: member voice opt-in label (V1)',
        'Use my voice in cycle videos. My AI voice reads short lines about my own cycle, written from my '
        'records. It never says anything else, and I can turn this off at any time.'),
    'rv_voice_review': (
        'Run videos: review before a member-voiced render (V2)',
        'Read the lines your voice will say, then click Generate. Nothing is recorded in your voice until you do.'),
    'rv_voice_deleted': (
        'Run videos: after voice deletion (V3)',
        'Your AI voice is deleted. New cycle videos use standard voices. You can re-make older videos in '
        'standard voices or delete them.'),
    'rv_quiet_cycle': (
        'Run videos: quiet cycle card (Q1)',
        'Quiet cycle: no agents were dispatched, so there is no video this time.'),
    'rv_ready_notice': (
        'Run videos: video ready notification (Q2)',
        "Your cycle {n} video is ready to watch on the cycle card. It's private to you."),
    'rv_ready_title': ('Run videos: video ready notification title (Q2)', 'Your cycle {n} video is ready'),
    'rv_quiet_recap': (
        'Run videos: quiet-cycle recap note (Q3)',
        'A quieter cycle, so no video was made automatically. The storyboard shows what happened, and you can '
        'still make a video.'),
    'rv_share_intro': (
        'Run videos: share cut, opening line (S1)',
        "Here's one cycle of {first_name}'s SimiSI agents at work."),
    'rv_share_note': (
        'Run videos: share cut, end card and share page (S2)',
        'Shared by {first_name}. One cycle of a SimiSI simulation: what the agents did, not results or promises. '
        'No contact is ever shown. Voices are AI-generated. Not financial, legal or tax advice.'),
    'rv_share_explain': (
        'Run videos: share cut, what the member is told before sharing (S3)',
        'Anyone with the link can watch a shorter version of this video, without the reasoning, replies, '
        'bookings, Layer 5 planning, your photo or your AI voice. The link works for {days} days, and you can turn '
        'it off at any time.'),
    'rv_share_ready_title': ('Run videos: share link ready, notice title (S4)', 'Your share link for cycle {n} is ready'),
    'rv_share_ready_notice': (
        'Run videos: share link ready, notice text (S5)',
        'Copy it from the cycle card. It works for {days} days, and you can turn it off there at any time.'),
    'rv_member_intro': ('Run videos: member line, intro (M1)', "Here's what my agents did in cycle {n}."),
    'rv_member_back': ('Run videos: member line, what came back (M3)', '{replies} replies came back{booking_clause}.'),
    # Simulation page v2 (COUNSEL_REVIEW_SIMULATION_PAGE.md, DRAFT)
    'sp_numbers_note': ('Simulation page: under the confidence card (item 3)',
                        'Ranges, not point estimates, each anchored to a cited source.'),
    'sp_numbers_empty': ('Simulation page: number card with no data yet (item 3)',
                         'Not enough data yet. Your Rate Card agent fills this in.'),
    'sp_confidence_empty': ('Simulation page: confidence card with no data yet (item 3)',
                            'No rating yet. It appears with your first numbers.'),
    'sp_numbers_header': ('Simulation page: "Your numbers" header note (item 1)', 'Estimates, not promises'),
    'sp_opps_note': ('Simulation page: opportunities card header (item 1)',
                     'Monthly income ranges are estimates, not promises · scale $0 to {scale} a month'),
    'sp_agents_approval': ('Simulation page: agents sidebar (item 4)',
                           'Turning one on lets it draft; you approve every send.'),
    'sp_bulk_confirm': ('Simulation page: confirm "Turn on the N recommended" (item 4)',
                        'Turn on the recommended agents ({n})? They will draft for you; you approve every send.'),
    'sp_bullets_label': ('Simulation page: layer bullets heading (item 6)', 'Why this layer fits you'),
    'sp_next_generating': ('Simulation page: next step, still generating (item 5)', 'Your simulation is being written.'),
    'sp_next_review': ('Simulation page: next step, drafts waiting (item 5)',
                       'Drafts waiting for your approval: {n}.'),
    'sp_next_review_btn': ('Simulation page: next step button, drafts waiting (item 5)', 'Review drafts ({n})'),
    'sp_next_rate_card': ('Simulation page: next step, no numbers yet (item 5)',
                          'Run your Rate Card to see your numbers.'),
    'sp_next_rate_card_btn': ('Simulation page: next step button, no numbers yet (item 5)', 'Run your Rate Card'),
    'sp_next_run': ('Simulation page: next step, agents ready (item 5)',
                    'Agents ready to run in Layer {layer}: {n}.'),
    'sp_next_run_btn': ('Simulation page: next step button, agents ready (item 5)', 'Go to Layer {layer}'),
    'sp_next_turn_on': ('Simulation page: next step, layer has no agents on (item 5)',
                        'Turn on Layer {layer} agents.'),
    'sp_next_turn_on_btn': ('Simulation page: next step button, layer has no agents on (item 5)',
                            'Choose Layer {layer} agents'),
    'sp_next_working': ('Simulation page: next step, nothing waiting (item 5)',
                        'Your agents are working. See what they did.'),
    'sp_next_working_btn': ('Simulation page: next step button, nothing waiting (item 5)',
                            'Open Growth Command Center'),
    # Manage agents page v2 (COUNSEL_REVIEW_MANAGE_AGENTS.md, DRAFT)
    'ma_intro': ('Manage agents: intro line under the heading (item 1)',
                 'They draft; you approve every send. You can change this any time.'),
    'ma_ai_picks_btn': ('Manage agents: AI picks button (item 3)', 'Use the AI picks for my expertise'),
    'ma_start_note': ('Manage agents: note beside the starting points (item 3)',
                      'Either one replaces your current picks.'),
    'ma_start_note_one': ('Manage agents: note beside the template picker when there are no AI picks (item 3)',
                          'A template replaces your current picks.'),
    'ma_auto_label': ('Manage agents: label for event-triggered agents, was "AUTO" (item 2)',
                      'Starts on its own'),
    'ma_auto_help': ('Manage agents: explanation of event-triggered agents (item 2)',
                     'These draft a document when something happens, like a client reply, a booking or a '
                     'signature. You still approve every send.'),
    'ma_needs_note_one': ('Manage agents: note under one missing detail (item 4)',
                          'Saved as you type. This detail can\'t be filled in from your resume, so launch waits '
                          'until it\'s filled in.'),
    'ma_needs_note_many': ('Manage agents: note under several missing details (item 4)',
                           'Saved as you type. These {n} details can\'t be filled in from your resume, so launch '
                           'waits until they\'re filled in.'),
    'ma_settings_note': ('Manage agents: note inside an agent\'s Settings (item 4)',
                         'Saved as you type. An empty field uses the suggestion shown in it.'),
    'ma_launch_note': ('Manage agents: what "Save and launch" does (item 4)',
                       'Launch makes these picks the ones your agents use. They run on your Growth Command '
                       'Center schedule.'),
    # Growth Command Center v2 (COUNSEL_REVIEW_GCC.md)
    'dash_meta_line': ('Dashboard: line under "Welcome back" ({count}, {sims}, {amount})',
                       '{count} {sims} generated \u00b7 {amount} invested'),
    'dash_new_sim': ('Dashboard: the new simulation button', '+ New simulation'),
    'dash_bio_link': ('Dashboard: link to the member\'s bio page', 'Your bio page'),
    'dash_bio_unpublished': ('Dashboard: small note on the bio link when the page is not published',
                             'Preview \u00b7 not published'),
    'dash_pickup_eyebrow': ('Dashboard: small heading on the pick-up card', 'Pick up where you left off'),
    'dash_name_suffix': ('Dashboard: words trimmed from the end of a simulation name', ' Wealth Simulation'),
    'dash_pickup_first_today': ('Dashboard pick-up: first cycle ran today', 'Your first cycle ran today.'),
    'dash_pickup_ran': ('Dashboard pick-up: last cycle ({number}, {when})', 'Cycle {number} ran {when}.'),
    'dash_pickup_drafts_one': ('Dashboard pick-up: one draft waiting', '1 draft is waiting for your approval.'),
    'dash_pickup_drafts_many': ('Dashboard pick-up: drafts waiting ({count})', '{count} drafts are waiting for your approval.'),
    'dash_pickup_needs_one': ('Dashboard pick-up: one decision waiting', '1 item needs your decision.'),
    'dash_pickup_needs_many': ('Dashboard pick-up: decisions waiting ({count})', '{count} items need your decision.'),
    'dash_pickup_ready': ('Dashboard pick-up: no cycle yet',
                          'Ready to start. Choose your agents and run your first cycle.'),
    'dash_pickup_gcc': ('Dashboard pick-up: gold button', 'Open command center'),
    'dash_pickup_view': ('Dashboard pick-up: outline button', 'View simulation'),
    'dash_sims_title': ('Dashboard: simulations heading', 'Your simulations'),
    'dash_sims_empty': ('Dashboard: hint row when there are no simulations',
                        'Simulations that are still generating show up here with a progress bar.'),
    'dash_founder_eyebrow': ('Dashboard Founder card: small heading', 'Founder Track'),
    'dash_founder_headline': ('Dashboard Founder card: headline', 'Turn your startup plan into evidence, one step at a time'),
    'dash_founder_line': ('Dashboard Founder card: line under the headline',
                          'The evaluation preview is free. Start with whatever you have: a deck, a plan, or just a spoken pitch.'),
    'dash_founder_start': ('Dashboard Founder card: start button', 'Start the Founder Track'),
    'dash_founder_continue': ('Dashboard Founder card: continue button', 'Continue'),
    'dash_venture_eyebrow': ('Dashboard "Own a venture" card: small heading', 'Own a venture'),
    'dash_venture_headline': ('Dashboard "Own a venture" card: headline', 'Take over a venture. Run it as yours.'),
    'dash_venture_line': ('Dashboard "Own a venture" card: line under the headline',
                          "SimiSI's venture agent finds a problem and writes the starting plan. You bring the "
                          'industry knowledge and find the first customer.'),
    'dash_venture_button': ('Dashboard "Own a venture" card: button', 'See the ventures'),
    'dash_sources_title': ('Dashboard: career source card heading', 'Your career source'),
    'dash_sources_writes': ('Dashboard: label on the source the bio is written from', 'Writes your bio'),
    'dash_sources_note': ('Dashboard: how the bio source is chosen',
                          'Your bio comes from the newest source with enough career detail. Add a LinkedIn export '
                          'or another resume to switch, then pick Use for my bio.'),
    'dash_sources_empty': ('Dashboard: career source card with no source',
                           'No sources yet. Upload your resume or import from LinkedIn.'),
    'gcc_simulated_label': ('GCC: the word on every simulated (model) money figure', 'Simulated'),
    'gcc_simulated_note': ('GCC: the note next to every simulated money figure',
                           'an estimate, not earnings or a promise'),
    'gcc_confirmed_note': ('GCC: what "Confirmed income" means',
                           'Income you logged or a connected account verified. Nothing simulated is counted.'),
    'gcc_layer_totals_note': ('GCC Map: legend note on layer totals', 'Layer totals are simulated, not earned.'),
    'gcc_table_footnote': ('GCC Agents table: footnote under the table',
                           'Simulated value is a model estimate of what an agent could add in a month. It is not '
                           'money you have earned.'),
    'gcc_needs_empty': ('GCC Today: "Needs you" when nothing is waiting', 'Nothing waiting. Your agents are working.'),
    'gcc_needs_footer': ('GCC Today: footer of "Needs you"',
                         "When something lands here you'll get a notification. Nothing is sent without your "
                         'approval.'),
    'gcc_turn_on_note': ('GCC: next to "Turn it on"', 'Turning it on lets it draft; you approve every send.'),
    'gcc_explore_line': ('GCC Today: the explore/focus sentence while exploring',
                         'Simi is trying different approaches to learn what works for you. From cycle {end} it '
                         'focuses on what worked.'),
    'gcc_exploit_line': ('GCC Today: the explore/focus sentence while focusing',
                         'Simi is focusing on the approaches that worked best in your earlier cycles.'),
    'gcc_explore_hold_line': ('GCC Today: the explore/focus sentence after "Go back to exploring"',
                              'Simi keeps trying different approaches until you switch to focusing.'),
    'gcc_peers_note': ('GCC Map: what "Compare with peers" shows',
                       'Suggestions from your calibration circle, without names. Layers 1 and 2 only. Nothing '
                       'changes unless you accept it.'),
    'gcc_expert_empty': ('GCC Today: expert card with no suggestions', 'No suggestions right now.'),
    'gcc_video_intro': ('GCC Videos: intro under "Make a simulation overview"',
                        'A narrated overview of your simulation, about 60 to 90 seconds, in your own voice.'),
    'gcc_video_next_note': ('GCC Videos: under "Write the script"',
                            "Next you'll read and edit it, then choose to record."),
    'gcc_replay_note': ('GCC Activity: above the cycle list, after "Watch replay:"',
                        'A replay of what your agents did in this cycle, from its records.'),
}


class _Blank(dict):
    def __missing__(self, key):
        return ''


def _render(body: str, values: dict) -> str:
    try:
        return string.Formatter().vformat(body, (), _Blank(values))
    except (ValueError, IndexError):
        return body


def ensure_seeded() -> None:
    """Insert any missing default as a draft. Never touches an existing row."""
    from app.extensions import db
    from app.models.compliance import LegalText
    have = {k for (k,) in db.session.query(LegalText.key).all()}
    added = False
    for key, (_label, body) in DEFAULTS.items():
        if key not in have:
            db.session.add(LegalText(key=key, body=body, status=LegalText.STATUS_DRAFT))
            added = True
    if added:
        db.session.commit()


def _request_cache():
    """Per-request {key: body}: a page that repeats a text (one estimate per
    opportunity) reads it once. Outside a request nothing is cached."""
    try:
        from flask import has_request_context, request
        if not has_request_context():
            return None
        cache = getattr(request, '_legal_text_cache', None)
        if cache is None:
            cache = {}
            setattr(request, '_legal_text_cache', cache)
        return cache
    except Exception:
        return None


def _forget(key: str) -> None:
    cache = _request_cache()
    if cache is not None:
        cache.pop(key, None)


def get(key: str, **values) -> str:
    """The current wording for ``key`` (the stored row, else the draft default)."""
    if key not in DEFAULTS:
        raise KeyError('unknown legal text key %r' % key)
    cache = _request_cache()
    if cache is not None and key in cache:
        return _render(cache[key], values)
    body = DEFAULTS[key][1]
    try:
        from app.models.compliance import LegalText
        row = LegalText.query.filter_by(key=key).first()
        if row and row.body:
            body = row.body
    except Exception:            # table missing before the migration: use the draft
        logger.debug('legal_texts unavailable; using default for %s', key)
    if cache is not None:
        cache[key] = body
    return _render(body, values)


def render(body: str, **values) -> str:
    return _render(body or '', values)


def bodies(keys) -> dict:
    """{key: unrendered current wording} for many keys in one query (pages
    that show many strings); fill with render(body, **values)."""
    keys = [k for k in keys if k in DEFAULTS]
    out = {k: DEFAULTS[k][1] for k in keys}
    try:
        from app.models.compliance import LegalText
        for row in LegalText.query.filter(LegalText.key.in_(keys)).all():
            if row.body:
                out[row.key] = row.body
    except Exception:
        logger.debug('legal_texts unavailable; using defaults')
    cache = _request_cache()
    if cache is not None:
        cache.update(out)
    return out


def all_rows() -> list:
    from app.models.compliance import LegalText
    ensure_seeded()
    rows = {r.key: r for r in LegalText.query.all()}
    return [{'key': k, 'label': DEFAULTS[k][0], 'body': rows[k].body, 'status': rows[k].status,
             'version': rows[k].version, 'updated_at': rows[k].updated_at,
             'is_default': rows[k].body == DEFAULTS[k][1]} for k in DEFAULTS if k in rows]


def update(key: str, body: str, admin_id: str) -> None:
    """Edit wording. Any edit makes the text a draft again (counsel re-reviews it)."""
    from app.extensions import db
    from app.models.audit_log import AuditLog
    from app.models.compliance import LegalText
    if key not in DEFAULTS:
        raise KeyError(key)
    body = (body or '').strip()
    if not body:
        raise ValueError('Text cannot be empty.')
    ensure_seeded()
    row = LegalText.query.filter_by(key=key).first()
    old = row.body
    row.body, row.status = body, LegalText.STATUS_DRAFT
    row.version = (row.version or 1) + 1
    _forget(key)
    row.updated_by, row.updated_at = admin_id, datetime.utcnow()
    AuditLog.log('legal_text_updated', user_id=admin_id, resource_id=row.id,
                 metadata={'key': key, 'version': row.version, 'old': old[:500], 'new': body[:500]})
    db.session.commit()


def set_status(key: str, approved: bool, admin_id: str) -> None:
    """Admin-only: record that counsel approved (or withdrew approval of) a text."""
    from app.extensions import db
    from app.models.audit_log import AuditLog
    from app.models.compliance import LegalText
    ensure_seeded()
    row = LegalText.query.filter_by(key=key).first()
    if not row:
        raise KeyError(key)
    row.status = LegalText.STATUS_APPROVED if approved else LegalText.STATUS_DRAFT
    row.updated_by, row.updated_at = admin_id, datetime.utcnow()
    AuditLog.log('legal_text_status', user_id=admin_id, resource_id=row.id,
                 metadata={'key': key, 'status': row.status, 'version': row.version})
    db.session.commit()
