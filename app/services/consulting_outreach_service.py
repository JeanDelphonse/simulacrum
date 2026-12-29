"""
consulting_outreach Agent — SIM-PRD-L1AGENTS-001 addendum
Two-pass research: Pass 1 = standard ProspectResearchEngine (10 prospects, score >= 0.65)
                   Pass 2 = deep personalization per prospect (6 signal categories)
Email generation: Sonnet 4.6, one call per prospect (10 total).
CRM: save on research (Pass 1 via engine), advance on send (via Send API).
"""
import json
import logging
import time

from flask import current_app

from app.extensions import db

logger = logging.getLogger(__name__)

SIGNAL_CATEGORIES = [
    'linkedin_activity',
    'company_news',
    'mutual_connections',
    'conferences_events',
    'hiring_signals',
    'public_pain_points',
]

_EMAIL_SYSTEM = (
    'You are a B2B consultant writing highly personalized outreach emails. '
    'Every email must reference a specific, verifiable detail about this prospect. '
    'Return valid JSON only — no markdown fences, no commentary outside the JSON object.'
)

_EMAIL_PROMPT = """Write one personalized consulting outreach email from {user_first_name} to {prospect_first_name} {prospect_last_name}, {prospect_title} at {prospect_company}.

=== YOUR POSITIONING ===
{user_positioning}

=== CAMPAIGN BRIEF (from the planning step and the user's upstream artifacts) ===
{campaign_brief}

=== CALL TO ACTION ===
{call_to_action}

=== PERSONALIZATION CONTEXT ===

LinkedIn activity:
{linkedin_activity}

Company news:
{company_news}

Mutual connections:
{mutual_connections}

Conference / events:
{conferences}

Hiring signals:
{hiring_signals}

Public pain points (do NOT mention Glassdoor, Reddit, or any negative source — use insight to frame value):
{pain_points}

=== RULES ===
- Under 200 words
- Open with a SPECIFIC reference to one personalization signal — not "I came across your profile"
- If mutual connections exist, ALWAYS lead with that signal (highest converting opener)
- Connect that signal to {user_first_name}'s expertise naturally
- Exactly one CTA (the call to action above)
- Stay consistent with the offer and pricing in the campaign brief; never quote a price it does not contain
- Subject line: personal, non-deceptive, no "Re:", "Fwd:", or false urgency
- Tone: {tone}
{followup_rules}
Return ONLY this JSON (no extra keys):
{{"subject": "...", "body": "...", "personalization_signal_used": "one sentence", "signal_category": "linkedin_activity|company_news|mutual_connections|conferences_events|hiring_signals|public_pain_points"{followup_json}}}"""

_FOLLOWUP_RULES = """
=== FOLLOW-UPS ===
Also write {count} short follow-up email(s), sent only if {prospect_first_name} has not replied:
{schedule}
- Each follow-up is a reply in the same thread (the subject is set for you, so write only the body)
- Under 90 words; briefly refer back to the first email, do not repeat it
- Add one new, honest angle drawn ONLY from the positioning, campaign brief and personalization context above
- Never invent facts, results, clients, numbers or claims that are not in the material above
- Same single call to action; no guilt, no false urgency, no "just bumping this"
- The last follow-up closes the loop politely and leaves the door open
"""


def _followup_steps():
    """Follow-up steps the step engine will schedule for consulting_outreach."""
    from app.services.action_step_service import AGENT_STEP_CONFIG
    steps = (AGENT_STEP_CONFIG.get('consulting_outreach') or {}).get('steps') or []
    return [s for s in steps if s.get('step_number', 1) > 1
            and s.get('step_type') == 'email_followup']


def _followup_prompt_parts(prospect_first_name):
    """(rules text, JSON shape text, count) for the follow-ups this agent schedules."""
    ups = _followup_steps()
    if not ups:
        return '', '', 0
    schedule = '\n'.join(
        '- Follow-up %d: about %s after the first email' % (
            i + 1, _days(s.get('delay_hours') or 0))
        for i, s in enumerate(ups))
    rules = _FOLLOWUP_RULES.format(count=len(ups), prospect_first_name=prospect_first_name,
                                   schedule=schedule)
    shape = ', "followups": [%s]' % ', '.join('{"body": "..."}' for _ in ups)
    return rules, shape, len(ups)


def _days(hours):
    d = round(hours / 24)
    return '%d day%s' % (d, '' if d == 1 else 's') if d >= 1 else '%d hours' % hours


def _clean_followups(raw, count):
    """Keep at most `count` non-empty {body} items; anything else becomes []."""
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw[:count]:
        body = item.get('body') if isinstance(item, dict) else item
        body = body.strip() if isinstance(body, str) else ''
        if not body:
            break          # keep positions aligned with step numbers
        out.append({'body': body})
    return out


# ── Web search helper ─────────────────────────────────────────────────────────

def _web_search(query, api_key, model):
    """Run a single web search via Claude's web_search tool. Returns text summary."""
    import anthropic
    client = anthropic.Anthropic(api_key=api_key)
    messages = [{'role': 'user', 'content': query}]
    try:
        for _ in range(3):
            response = client.messages.create(
                model=model,
                max_tokens=1200,
                tools=[{'type': 'web_search_20250305', 'name': 'web_search', 'max_uses': 1}],
                messages=messages,
            )
            if response.stop_reason == 'end_turn':
                return '\n'.join(b.text for b in response.content if hasattr(b, 'text'))
            if response.stop_reason == 'tool_use':
                messages.append({'role': 'assistant', 'content': response.content})
                tool_results = [
                    {'type': 'tool_result', 'tool_use_id': b.id, 'content': ''}
                    for b in response.content
                    if hasattr(b, 'type') and b.type == 'tool_use'
                ]
                if tool_results:
                    messages.append({'role': 'user', 'content': tool_results})
                continue
            break
    except Exception as exc:
        logger.warning('Web search error for "%s": %s', query[:60], exc)
    return ''


def _extract_signal(raw, category, prospect_name, api_key, haiku_model):
    """Extract one useful personalization signal from raw web text using Haiku."""
    if not raw or len(raw.strip()) < 40:
        return ''
    import anthropic
    client = anthropic.Anthropic(api_key=api_key)
    prompt = (
        f'From this research about {prospect_name}, extract the single most useful '
        f'{category} signal for a personalized B2B consulting outreach email. '
        f'Be specific and concrete (max 2 sentences). '
        f'If nothing clearly useful, return an empty string.\n\n{raw[:2000]}'
    )
    try:
        resp = client.messages.create(
            model=haiku_model,
            max_tokens=150,
            messages=[{'role': 'user', 'content': prompt}],
        )
        return resp.content[0].text.strip()
    except Exception as exc:
        logger.warning('Signal extraction failed (%s): %s', category, exc)
        return ''


# ── Pass 2 — deep research per prospect ──────────────────────────────────────

def _deep_research_one(prospect, user_id, expertise_keywords, api_key, haiku_model):
    """Run 6-category Pass 2 research for one prospect. Returns context dict.
    Web searches run in parallel (max 3 concurrent); extractions follow in parallel."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    name = prospect.display_name
    company = prospect.company_name or ''
    industry = prospect.industry or ''

    # Search queries per category (None = skip). Trimmed to the 3 highest-yield
    # signals for consulting outreach — the two dropped ones (LinkedIn activity,
    # conference appearances) rarely surface usable hooks for cold prospects and
    # were the largest contributor to per-prospect research latency.
    _queries = {
        'company_news':       f'{company} news announcement funding 2025 2026',
        'hiring_signals':     f'{company} hiring {expertise_keywords} job opening' if company and expertise_keywords else None,
        'public_pain_points': f'{company} challenges growth problem 2025 2026',
    }
    _category_labels = {
        'company_news':       'recent company news',
        'hiring_signals':     'hiring signals matching your expertise',
        'public_pain_points': 'challenges and business pain points',
    }

    # Step 1: parallel web searches
    raw_results: dict = {}
    with ThreadPoolExecutor(max_workers=3) as ex:
        fs = {ex.submit(_web_search, q, api_key, haiku_model): key
              for key, q in _queries.items() if q}
        for f in as_completed(fs):
            key = fs[f]
            try:
                raw_results[key] = f.result()
            except Exception:
                raw_results[key] = ''

    # Step 2: parallel signal extractions (depend only on their own raw result)
    context: dict = {}
    with ThreadPoolExecutor(max_workers=3) as ex:
        fs = {ex.submit(_extract_signal, raw_results.get(key, ''),
                        label, name, api_key, haiku_model): key
              for key, label in _category_labels.items()}
        for f in as_completed(fs):
            key = fs[f]
            try:
                context[key] = f.result()
            except Exception:
                context[key] = ''

    # Mutual connections — fast DB query, no need to parallelize
    context['mutual_connections'] = _find_mutual_connections(user_id, company, industry)

    return context


def _find_mutual_connections(user_id, company, industry):
    """Query CRM for active/client contacts at the same company or industry."""
    try:
        from app.models.contact import Contact
        from sqlalchemy import or_
        q = Contact.query.filter(
            Contact.user_id == user_id,
            Contact.pipeline_stage.in_(['active', 'client']),
            Contact.is_archived == False,
        )
        filters = []
        if company:
            filters.append(Contact.company_name.ilike(f'%{company}%'))
        if industry:
            filters.append(Contact.industry.ilike(f'%{industry}%'))
        if filters:
            q = q.filter(or_(*filters))
        matches = q.limit(5).all()
        if not matches:
            return ''
        return '; '.join(
            f'{c.display_name} ({c.company_name or "unknown company"})' for c in matches
        )
    except Exception as exc:
        logger.warning('Mutual connections query failed: %s', exc)
        return ''


# ── Email generation ──────────────────────────────────────────────────────────

def _generate_one_email(prospect, ctx, user_info, api_key, sonnet_model):
    """Generate one personalized email for a prospect. Returns email dict."""
    import anthropic

    def _fmt(val):
        return val if val else 'No data found'

    tone_map = {
        'conservative': 'warm and curious, no hard ask — suggest a conversation',
        'balanced': 'confident, specific value proposition, soft ask to connect',
        'aggressive': 'bold, direct claim of value, clear ask to meet',
    }
    tone = tone_map.get(user_info.get('tone', 'balanced'), user_info.get('tone', 'balanced'))

    followup_rules, followup_json, followup_count = _followup_prompt_parts(prospect.first_name)
    prompt = _EMAIL_PROMPT.format(
        followup_rules=followup_rules,
        followup_json=followup_json,
        user_first_name=user_info['first_name'],
        prospect_first_name=prospect.first_name,
        prospect_last_name=prospect.last_name,
        prospect_title=prospect.job_title or 'professional',
        prospect_company=prospect.company_name or 'their company',
        user_positioning=user_info['positioning'],
        campaign_brief=user_info.get('campaign_brief') or 'No additional brief.',
        # No booking URL on file: ask for a reply instead of sending prospects the
        # literal placeholder text "your booking link".
        call_to_action=('Book a discovery call: %s' % user_info['booking_url']
                        if user_info.get('booking_url')
                        else 'Invite them to reply to set up a short call (no link available).'),
        tone=tone,
        linkedin_activity=_fmt(ctx.get('linkedin_activity')),
        company_news=_fmt(ctx.get('company_news')),
        mutual_connections=_fmt(ctx.get('mutual_connections')),
        conferences=_fmt(ctx.get('conferences_events')),
        hiring_signals=_fmt(ctx.get('hiring_signals')),
        pain_points=_fmt(ctx.get('public_pain_points')),
    )

    client = anthropic.Anthropic(api_key=api_key)
    try:
        resp = client.messages.create(
            model=sonnet_model,
            # room for the first email plus each short follow-up
            max_tokens=700 + 300 * followup_count,
            system=_EMAIL_SYSTEM,
            messages=[{'role': 'user', 'content': prompt}],
        )
        raw = resp.content[0].text.strip()
        if raw.startswith('```'):
            raw = raw.split('\n', 1)[1].rsplit('```', 1)[0].strip()
        draft = json.loads(raw)
        draft['followups'] = _clean_followups(draft.get('followups'), followup_count)
        return draft
    except Exception as exc:
        logger.warning('Email generation failed for %s: %s', prospect.display_name, exc)
        return {
            'subject': f'Quick question, {prospect.first_name}',
            'body': '',
            'personalization_signal_used': 'Fallback — generation error',
            'signal_category': 'none',
            'followups': [],
        }


# ── CRM helpers ───────────────────────────────────────────────────────────────

def _lookup_crm_id(user_id, email):
    """Return existing CRM contact_id for this user+email, or None."""
    try:
        from app.models.contact import Contact
        c = Contact.query.filter_by(user_id=user_id, email=email.lower().strip()).first()
        return c.id if c else None
    except Exception:
        return None


def send_prospect_email(artifact_id, prospect_idx, user_id, simulation_id):
    """
    Mark one prospect as sent, advance CRM to active, log activity, attempt Apollo send.
    Updates ArtifactVersion.content in place.
    Returns (updated_prospect_dict, error_str).
    """
    from app.models.agent_action import AgentAction
    from app.models.artifact import ArtifactVersion
    from app.models.contact import Contact, ContactActivity
    from utils.id_gen import generate_id
    import datetime

    action = AgentAction.query.get(artifact_id)
    if not action:
        return None, 'Action not found'

    current = ArtifactVersion.current_for(artifact_id)
    if not current or not current.content:
        return None, 'No artifact content'

    try:
        data = json.loads(current.content)
    except Exception:
        return None, 'Invalid artifact JSON'

    prospects = data.get('prospects', [])
    if prospect_idx < 0 or prospect_idx >= len(prospects):
        return None, 'Invalid prospect index'

    p = prospects[prospect_idx]
    if p.get('send_status') == 'sent':
        return p, None  # already sent, no-op

    # Attempt send BEFORE marking status — only mark 'sent' if it actually goes through
    sent_ok = _try_apollo_send(p, user_id, action)

    if sent_ok:
        p['send_status'] = 'sent'
        p['sent_at'] = datetime.datetime.utcnow().isoformat()
    else:
        # Leave send_status as 'draft' so the next dispatch attempt can retry
        from app.models.artifact import ArtifactVersion as _AV
        current = _AV.ensure_writable(current)   # send tracking never edits the original
        current.content = json.dumps(data, ensure_ascii=False)
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
        return None, 'Send failed — see server logs'

    # Advance CRM contact to 'active' + log activity
    crm_id = p.get('crm_contact_id')
    if crm_id:
        contact = Contact.query.get(crm_id)
        if contact:
            contact.advance_stage(
                'active', created_by='user',
                simulation_id=simulation_id, action_id=artifact_id,
            )
            contact.last_contacted_at = datetime.datetime.utcnow()
            activity = ContactActivity(
                id=generate_id(),
                contact_id=contact.id,
                simulation_id=simulation_id,
                action_id=artifact_id,
                activity_type='outreach_sent',
                notes='Consulting outreach email sent',
                created_by='user',
            )
            db.session.add(activity)

    # Persist updated JSON in place (not a new version — status change only)
    from app.models.artifact import ArtifactVersion as _AV
    current = _AV.ensure_writable(current)   # send tracking never edits the original
    current.content = json.dumps(data, ensure_ascii=False)
    try:
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        logger.error('send_prospect_email commit failed: %s', exc)
        return None, 'Database error'

    return p, None


def skip_prospect_email(artifact_id, prospect_idx, user_id, simulation_id):
    """
    Mark one prospect as skipped, log CRM activity. Contact stays at 'prospect'.
    Updates ArtifactVersion.content in place.
    Returns (updated_prospect_dict, error_str).
    """
    from app.models.agent_action import AgentAction
    from app.models.artifact import ArtifactVersion
    from app.models.contact import Contact, ContactActivity
    from utils.id_gen import generate_id
    import datetime

    action = AgentAction.query.get(artifact_id)
    if not action:
        return None, 'Action not found'

    current = ArtifactVersion.current_for(artifact_id)
    if not current or not current.content:
        return None, 'No artifact content'

    try:
        data = json.loads(current.content)
    except Exception:
        return None, 'Invalid artifact JSON'

    prospects = data.get('prospects', [])
    if prospect_idx < 0 or prospect_idx >= len(prospects):
        return None, 'Invalid prospect index'

    p = prospects[prospect_idx]
    p['send_status'] = 'skipped'

    crm_id = p.get('crm_contact_id')
    if crm_id:
        contact = Contact.query.get(crm_id)
        if contact:
            activity = ContactActivity(
                id=generate_id(),
                contact_id=contact.id,
                simulation_id=simulation_id,
                action_id=artifact_id,
                activity_type='outreach_skipped',
                notes='Consulting outreach email skipped — contact stays at prospect stage',
                created_by='user',
            )
            db.session.add(activity)

    from app.models.artifact import ArtifactVersion as _AV
    current = _AV.ensure_writable(current)   # send tracking never edits the original
    current.content = json.dumps(data, ensure_ascii=False)
    try:
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        logger.error('skip_prospect_email commit failed: %s', exc)
        return None, 'Database error'

    return p, None


def _filter_uncontacted(user_id, prospects, simulation_id=None):
    """Return only prospects that have NOT been contacted before.

    Each run cycle emails fresh contacts only. Drops: prospects with no email,
    suppressed emails, and any whose CRM contact has already been emailed
    (outreach_count > 0 / last_contacted_at set), is do-not-contact, or has
    advanced past the 'prospect' stage.
    """
    from app.models.contact import Contact
    from app.models.outreach_email import EmailSuppression
    from sqlalchemy import func as _func

    kept = []
    for p in prospects:
        email = (getattr(p, 'email', '') or '').strip().lower()
        if not email:
            continue
        from app.services import suppression_service as _suppression
        if _suppression.check(user_id, email):
            continue
        c = (Contact.query
             .filter(Contact.user_id == user_id, _func.lower(Contact.email) == email)
             .first())
        if c and (c.do_not_contact
                  or (c.outreach_count or 0) > 0
                  or c.last_contacted_at is not None
                  or c.pipeline_stage in ('active', 'client', 'closed_lost')):
            continue
        kept.append(p)
    # Unique per agent across cycles: also drop anyone an earlier
    # consulting_outreach run in this simulation already targeted, even if the
    # email was never sent (held for approval).
    if simulation_id:
        from app.services import recipient_ledger as _ledger
        kept = _ledger.filter_unused(simulation_id, 'consulting_outreach', kept)
    return kept


def _try_apollo_send(prospect_dict, user_id, action):
    """Send one outreach email via SendGrid. Apollo is used for research only — it has no
    direct-send API. Returns True if the email was actually sent, False otherwise."""
    email_draft = prospect_dict.get('email_draft', {})
    crm_id = prospect_dict.get('crm_contact_id')
    simulation_id = action.simulation_id if action else None

    if not crm_id or not simulation_id or not email_draft.get('subject'):
        logger.warning(
            'Outreach email skipped — missing crm_contact_id=%s, simulation_id=%s, subject=%s',
            crm_id, simulation_id, bool(email_draft.get('subject')),
        )
        return False

    # PRD-SIM-OBS-001 §9, carve-out two: a real outbound send is irreversible,
    # so its guardrail is evaluated at the tool-call boundary rather than on the
    # completed run. A ToolBlocked here reads as a failed send, which the
    # callers already handle by leaving the draft unsent for a later retry.
    from app.services import observability_service as _obs
    from app.services.guardrail_service import ToolBlocked as _ToolBlocked

    try:
        from app.services.outreach_email_service import send_outreach_email as _soe
        from app.models.user import User as _User
        from flask import current_app as _ca
        _user = _User.query.get(user_id)
        # Use the platform-verified sender address — personal email addresses cannot
        # be verified as SendGrid senders and will be rejected with 403.
        _from_email = _ca.config.get('MAIL_DEFAULT_SENDER', 'simi@simisi.io')
        _from_name = (_user.full_name or '') if _user else 'SimiSI'
        body_text = email_draft.get('body', '')
        html_body = '<br>'.join(body_text.split('\n')) if body_text else ''
        with _obs.tool_span('outbound_email_send',
                            {'contact_id': crm_id, 'subject': email_draft['subject']},
                            side_effecting=True) as _span:
            result = _soe(
                simulation_id=simulation_id,
                contact_id=crm_id,
                subject=email_draft['subject'],
                html_body=html_body,
                from_email=_from_email,
                from_name=_from_name,
                action_id=str(action.id) if action else None,
            )
            status = result.get('status')
            _span['output'] = 'status=%s' % status
        logger.info('Outreach email to contact %s: %s', crm_id, status)
        return status == 'sent'
    except _ToolBlocked as blocked:
        logger.warning('Outreach send withheld by a guardrail: %s', blocked)
        return False
    except Exception as exc:
        logger.warning('SendGrid outreach send failed (non-fatal): %s', exc)
        return False


def _empty_reason(prospect_records, result, dropped, apollo_connected):
    """Human-readable explanation of a light/empty run, for the artifact view.

    Returns None when at least one emailable prospect was produced — the UI only
    surfaces this when the prospect list is empty, so a run never renders as a
    bare 0/0/0/0 with no explanation.
    """
    if prospect_records:
        return None
    if result.total_researched == 0:
        if not apollo_connected:
            return (
                "No prospects found this run. Apollo isn't connected, so sourcing "
                "relied on web search alone, which surfaced no contactable "
                "decision-makers for this expertise zone. Connect Apollo for "
                "reliable prospect sourcing, or broaden your target industries."
            )
        return (
            "No prospects found this run. Apollo and web search returned no "
            "contactable decision-makers matching your targeting. Try broadening "
            "your target industries, company sizes, or seniority."
        )
    if dropped > 0:
        return (
            f"Researched {result.total_researched} prospect(s), but all had already "
            f"been contacted in a previous cycle — no new outreach this run."
        )
    return "No prospects were available to contact this run."


# ── Main entry point ──────────────────────────────────────────────────────────

def execute_consulting_outreach(
    user_id,
    simulation_id,
    action_id,
    expertise_zone,
    parsed_text,
    user_inputs,
    prospect_count=None,
    campaign_brief='',
):
    """
    Execute the two-pass consulting_outreach agent.
    Returns a JSON string stored as ArtifactVersion.content.
    """
    from app.services.prospect_research_engine import (
        build_targeting_criteria, ProspectResearchEngine,
        _extract_expertise_tags,
    )
    from app.models.user import User
    from app.models.profile import UserProfile
    from utils.model_router import get_model, MODELS, ModelTier

    api_key = current_app.config['CLAUDE_API_KEY']
    haiku_model = MODELS[ModelTier.HAIKU]
    sonnet_model = MODELS[ModelTier.SONNET]

    t_start = time.time()

    # ── Pass 1: standard research ─────────────────────────────────────────────
    targeting = build_targeting_criteria('consulting_outreach', expertise_zone, user_inputs)
    engine = ProspectResearchEngine()
    # Default to 3 prospects/cycle: Pass 2 runs deep per-prospect web research, so
    # each additional prospect is expensive. Users can raise this via the agent's
    # prospect_count parameter on the setup page.
    _target = prospect_count or 3
    from app.services import recipient_ledger as _ledger
    result = engine.research(
        user_id=user_id,
        simulation_id=simulation_id,
        action_id=action_id,
        targeting=targeting,
        target_count=_target,
        # Search only for people new to this agent, within a time budget.
        exclude_keys=_ledger.used_keys(simulation_id, 'consulting_outreach'),
    )
    # Only email contacts not previously contacted — fresh outreach each cycle.
    # (All discovered prospects are still saved to the CRM by the research engine;
    # this filter just decides who receives an email this run.)
    _uncontacted = _filter_uncontacted(user_id, result.prospects, simulation_id=simulation_id)
    _dropped = len(result.prospects) - len(_uncontacted)
    if _dropped:
        logger.info('consulting_outreach: skipped %d already-contacted prospect(s); '
                    '%d fresh contact(s) remain', _dropped, len(_uncontacted))
    prospects = _uncontacted[:_target]
    pass1_duration = round(time.time() - t_start, 2)

    # Populate crm_contact_id for any prospects the engine didn't tag
    for p in prospects:
        if not p.crm_contact_id and p.email:
            p.crm_contact_id = _lookup_crm_id(user_id, p.email)

    # ── Build user context for email generation ───────────────────────────────
    user = User.query.get(user_id)
    full_name = (user.full_name or '') if user else ''
    user_first_name = full_name.split()[0] if full_name else 'There'

    # Booking URL from UserProfile
    profile = UserProfile.query.filter_by(user_id=user_id).first()
    booking_url = (profile.booking_url or '') if profile else ''

    # Expertise keywords for hiring signal searches
    expertise_keywords = ' '.join(_extract_expertise_tags(expertise_zone)[:5])

    # Positioning from expertise zone + user inputs
    value_prop = user_inputs.get('value_proposition', '') or parsed_text[:400]
    positioning = f'{expertise_zone}. {value_prop}'[:600]

    user_info = {
        'first_name': user_first_name,
        'positioning': positioning,
        'booking_url': booking_url,
        'tone': user_inputs.get('tone', 'balanced'),
        'campaign_brief': campaign_brief or '',
    }

    # ── Pass 2 + email generation — parallel across prospects ────────────────
    from concurrent.futures import ThreadPoolExecutor, as_completed

    t_pass2 = time.time()

    def _research_and_email(p):
        try:
            ctx = _deep_research_one(p, user_id, expertise_keywords, api_key, haiku_model)
        except Exception as exc:
            logger.warning('Pass 2 research failed for %s: %s', p.display_name, exc)
            ctx = {k: '' for k in SIGNAL_CATEGORIES}

        signals_found = sum(1 for v in ctx.values() if v)

        try:
            email_draft = _generate_one_email(p, ctx, user_info, api_key, sonnet_model)
        except Exception as exc:
            logger.warning('Email generation failed for %s: %s', p.display_name, exc)
            email_draft = {
                'subject': f'Quick question, {p.first_name}',
                'body': '',
                'personalization_signal_used': '',
                'signal_category': 'none',
            }
        return ctx, signals_found, email_draft

    # max_workers=3 keeps concurrent Anthropic connections within safe limits
    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = {executor.submit(_research_and_email, p): i for i, p in enumerate(prospects)}
        ordered: dict = {}
        for f in as_completed(futures):
            idx = futures[f]
            try:
                ordered[idx] = f.result()
            except Exception as exc:
                logger.warning('Prospect %d failed entirely: %s', idx, exc)
                p = prospects[idx]
                ordered[idx] = (
                    {k: '' for k in SIGNAL_CATEGORIES}, 0,
                    {'subject': f'Quick question, {p.first_name}',
                     'body': '', 'personalization_signal_used': '', 'signal_category': 'none'},
                )

    prospect_records = []
    total_signals = 0
    for i, p in enumerate(prospects):
        ctx, signals_found, email_draft = ordered[i]
        total_signals += signals_found
        prospect_records.append({
            'first_name': p.first_name,
            'last_name': p.last_name,
            'email': p.email or '',
            'job_title': p.job_title or '',
            'company_name': p.company_name or '',
            'linkedin_url': p.linkedin_url or '',
            'qualifying_score': float(p.qualifying_score_preview or 0),
            'crm_contact_id': p.crm_contact_id,
            'pipeline_stage': 'prospect',
            'send_status': 'draft',
            'personalization_context': ctx,
            'signals_found': signals_found,
            'email_draft': email_draft,
        })

    pass2_duration = round(time.time() - t_pass2, 2)

    # Sourcing diagnostics — let the artifact view explain a light/empty run
    # instead of rendering a bare 0/0/0/0 that reads as a failure.
    apollo_connected = ProspectResearchEngine._has_integration(user_id, 'apollo')

    artifact = {
        'version': '1.0',
        'agent': 'consulting_outreach',
        'prospects': prospect_records,
        'research_summary': {
            'total_researched': result.total_researched,
            'total_verified': len(prospects),
            'total_from_apollo': result.total_from_apollo,
            'total_from_web': result.total_from_web,
            'total_from_crm': result.total_from_crm,
            'already_contacted_dropped': _dropped,
            'apollo_connected': apollo_connected,
            'empty_reason': _empty_reason(
                prospect_records, result, _dropped, apollo_connected,
            ),
            'pass1_duration_seconds': pass1_duration,
            'pass2_duration_seconds': pass2_duration,
            'pass2_signals_found_per_prospect': round(
                total_signals / max(len(prospects), 1), 1
            ),
        },
    }

    return json.dumps(artifact, ensure_ascii=False)
