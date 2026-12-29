"""
Scheduled Action Steps service (SIM-PRD-STEPS-001 Part A).

Handles creation, condition evaluation, and execution of multi-step agent artifacts.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Static step config for all 11 multi-step agents (A.6)
# Agents that produce a steps[] array in their artifact override these defaults.
# ---------------------------------------------------------------------------

AGENT_STEP_CONFIG = {
    'cold_email_campaign': {
        'steps': [
            {'step_number': 1, 'step_type': 'email_send',     'delay_hours': 0,   'per_contact': True,  'condition': None},
            {'step_number': 2, 'step_type': 'email_followup', 'delay_hours': 72,  'per_contact': True,  'condition': 'no_reply'},
            {'step_number': 3, 'step_type': 'email_followup', 'delay_hours': 168, 'per_contact': True,  'condition': 'no_reply'},
        ],
    },
    'consulting_outreach': {
        'steps': [
            {'step_number': 1, 'step_type': 'email_send',     'delay_hours': 0,   'per_contact': True,  'condition': None},
            {'step_number': 2, 'step_type': 'email_followup', 'delay_hours': 72,  'per_contact': True,  'condition': 'no_reply'},
            {'step_number': 3, 'step_type': 'email_followup', 'delay_hours': 120, 'per_contact': True,  'condition': 'no_reply'},
        ],
    },
    'consulting_proposal': {
        'steps': [
            {'step_number': 1, 'step_type': 'email_send',         'delay_hours': 0,   'per_contact': True,  'condition': None},
            {'step_number': 2, 'step_type': 'proposal_followup',  'delay_hours': 120, 'per_contact': True,  'condition': 'no_signature'},
        ],
    },
    'speaking_proposals': {
        'steps': [
            {'step_number': 1, 'step_type': 'email_send',     'delay_hours': 0,   'per_contact': True,  'condition': None},
            {'step_number': 2, 'step_type': 'email_followup', 'delay_hours': 168, 'per_contact': True,  'condition': 'no_reply'},
        ],
    },
    'corporate_training': {
        'steps': [
            {'step_number': 1, 'step_type': 'email_send',     'delay_hours': 0,   'per_contact': True,  'condition': None},
            {'step_number': 2, 'step_type': 'email_followup', 'delay_hours': 120, 'per_contact': True,  'condition': 'no_reply'},
        ],
    },
    'launch_sequence': {
        'steps': [
            {'step_number': 1, 'step_type': 'convertkit_broadcast', 'delay_hours': 0,   'per_contact': False, 'condition': None},
            {'step_number': 2, 'step_type': 'convertkit_broadcast', 'delay_hours': 72,  'per_contact': False, 'condition': None},
            {'step_number': 3, 'step_type': 'convertkit_broadcast', 'delay_hours': 168, 'per_contact': False, 'condition': None},
        ],
    },
    'alumni_reactivation': {
        'steps': [
            {'step_number': 1, 'step_type': 'email_send',     'delay_hours': 0,   'per_contact': True,  'condition': None},
            {'step_number': 2, 'step_type': 'email_followup', 'delay_hours': 96,  'per_contact': True,  'condition': 'no_reply'},
            {'step_number': 3, 'step_type': 'email_followup', 'delay_hours': 168, 'per_contact': True,  'condition': 'no_reply'},
        ],
    },
    'lapsed_buyer': {
        'steps': [
            {'step_number': 1, 'step_type': 'email_send',     'delay_hours': 0,   'per_contact': True,  'condition': None},
            {'step_number': 2, 'step_type': 'email_followup', 'delay_hours': 72,  'per_contact': True,  'condition': 'no_purchase'},
            {'step_number': 3, 'step_type': 'email_followup', 'delay_hours': 168, 'per_contact': True,  'condition': 'no_purchase'},
        ],
    },
    'client_winback': {
        'steps': [
            {'step_number': 1, 'step_type': 'email_send',     'delay_hours': 0,   'per_contact': True,  'condition': None},
            {'step_number': 2, 'step_type': 'email_followup', 'delay_hours': 72,  'per_contact': True,  'condition': 'no_reply'},
            {'step_number': 3, 'step_type': 'email_followup', 'delay_hours': 168, 'per_contact': True,  'condition': 'no_reply'},
        ],
    },
}


def create_steps_from_artifact(
    agent_action_id: str,
    simulation_id: str,
    action_type: str,
    artifact_json: str,
    parent_action_id: str = None,
    rebuild: bool = False,
) -> int:
    """
    Parse artifact and create ActionStep records for each contact × step.

    rebuild=True (repair_orphan_steps.py only): run even though steps exist for
    this action, and skip any (step, contact) that already has a live step.

    Returns the number of steps created.
    """
    import json as _json
    from app.extensions import db
    from app.models.action_step import ActionStep
    from utils.id_gen import generate_id

    from app.services.agent_registry import resolve_alias
    action_type = resolve_alias(action_type)
    step_config = AGENT_STEP_CONFIG.get(action_type)
    if not step_config:
        return 0

    # Idempotency guard — the unique constraint uq_step_action_num only covers
    # (agent_action_id, step_number), which collides for per-contact agents.
    # Guard here instead so a second call (e.g. Celery retry) is a no-op.
    existing = ActionStep.query.filter_by(agent_action_id=agent_action_id).count()
    live_pairs = set()
    # Whoever this run already emailed directly (the post-run send of the cold email /
    # consulting outreach hooks) needs no step-1 email: it would only be a duplicate.
    from app.models.outreach_email import EmailLog
    already_sent = {r[0] for r in EmailLog.query.with_entities(EmailLog.contact_id).filter(
        EmailLog.action_id == agent_action_id).all()}
    if rebuild:
        live_pairs = {(st.step_number, st.payload.get('contact_id') or st.condition_ref)
                      for st in ActionStep.query.filter(
                          ActionStep.agent_action_id == agent_action_id,
                          ActionStep.status.in_((ActionStep.STATUS_SCHEDULED, ActionStep.STATUS_SUSPENDED,
                                                 ActionStep.STATUS_EXECUTED))).all()}
    elif existing > 0:
        logger.info('Steps already exist for action %s (%d) — skipping', agent_action_id, existing)
        return existing

    # Parse artifact
    try:
        data = _json.loads(artifact_json) if isinstance(artifact_json, str) else artifact_json
    except Exception:
        logger.warning('create_steps_from_artifact: could not parse artifact for %s', agent_action_id)
        return 0

    # Prefer steps[] from artifact; fall back to static config
    artifact_steps = data.get('steps') or step_config['steps']

    # Extract contacts — minus anyone an earlier run of this agent already
    # targeted (recipient_ledger). Steps used to be created for every prospect,
    # including those the send hook had just skipped as already contacted.
    contacts = _extract_contacts(data, action_type, simulation_id)
    contacts = _drop_owned_by_other_runs(contacts, simulation_id, action_type, agent_action_id)
    total_steps = len(artifact_steps)
    now = datetime.utcnow()
    created = 0

    for step_def in artifact_steps:
        step_num = step_def.get('step_number', 1)
        step_type = step_def.get('step_type', 'email_send')
        delay_hours = step_def.get('delay_hours', 0)
        per_contact = step_def.get('per_contact', True)
        condition_str = step_def.get('condition')
        condition_type = condition_str if isinstance(condition_str, str) else (
            condition_str.get('type') if isinstance(condition_str, dict) else None
        )
        scheduled_for = now + timedelta(hours=delay_hours)

        if per_contact and not contacts:
            # A per-person step needs a person. With no CRM contact (none matched,
            # or every one already targeted by another run) it used to be created
            # as a global step with no recipient: it showed as "Unknown contact"
            # and could never send.
            logger.info('No recipients for %s step %s (action=%s) — step not created',
                        action_type, step_num, agent_action_id)
            continue
        if per_contact and contacts:
            for contact_id, contact_data in contacts.items():
                if (step_num, contact_id) in live_pairs:
                    continue
                if step_type == 'email_send' and contact_id in already_sent:
                    continue
                subject = _build_subject(step_def, step_num, data, contact_data)
                payload = _build_payload(step_def, data, contact_data)

                # condition_ref semantics by condition_type:
                #   no_reply/no_purchase/no_booking → contact_id
                #   no_signature → agent_action_id (to look up the proposal document)
                if condition_type in ('no_reply', 'no_purchase', 'no_booking'):
                    condition_ref = contact_id
                elif condition_type == 'no_signature':
                    condition_ref = agent_action_id
                else:
                    condition_ref = None

                step = ActionStep(
                    id=generate_id(),
                    agent_action_id=agent_action_id,
                    parent_action_id=parent_action_id,
                    simulation_id=simulation_id,
                    step_number=step_num,
                    total_steps=total_steps,
                    action_type=action_type,
                    step_type=step_type,
                    subject=subject,
                    scheduled_for=scheduled_for,
                    condition_type=condition_type,
                    condition_ref=condition_ref,
                )
                step.payload = payload
                db.session.add(step)
                created += 1
        elif rebuild:
            continue   # a repair only adds per-person steps
        else:
            # Global step (launch_sequence broadcasts, etc.)
            subject = _build_subject(step_def, step_num, data, {})
            payload = _build_payload(step_def, data, {})
            step = ActionStep(
                id=generate_id(),
                agent_action_id=agent_action_id,
                parent_action_id=parent_action_id,
                simulation_id=simulation_id,
                step_number=step_num,
                total_steps=total_steps,
                action_type=action_type,
                step_type=step_type,
                subject=subject,
                scheduled_for=scheduled_for,
                condition_type=condition_type,
                condition_ref=None,
            )
            step.payload = payload
            db.session.add(step)
            created += 1

    try:
        db.session.commit()
        logger.info('Created %d action steps for %s (action=%s)', created, action_type, agent_action_id)
    except Exception as exc:
        logger.error('create_steps_from_artifact commit failed: %s', exc)
        db.session.rollback()
        return 0

    return created


def _drop_owned_by_other_runs(contacts: dict, simulation_id: str, action_type: str,
                              agent_action_id: str) -> dict:
    """Keep only contacts this run owns (or that no run has claimed yet)."""
    if not contacts:
        return contacts
    try:
        from app.services.recipient_ledger import recipient_key, _state, _active_claim
        st = _state(simulation_id, action_type)
        # Only evidence that still blocks counts: an email sent, a send pending,
        # or a recent draft by another run (recipient_ledger rules 1-3).
        owners = dict(st['emailed_by'])
        for k, aid in st['pending_by'].items():
            owners.setdefault(k, aid)
        for k, row in st['claims'].items():
            if _active_claim(row, st):
                owners.setdefault(k, row.action_id or 'deleted-run')
    except Exception as exc:
        logger.warning('step recipient check failed for %s: %s', agent_action_id, exc)
        return contacts
    kept = {}
    for cid, item in contacts.items():
        key = recipient_key(item.get('email', ''), item.get('first_name', ''),
                            item.get('last_name', ''), item.get('company_name', ''))
        owner = owners.get(key)
        if owner and owner != agent_action_id:
            logger.info('Steps not created for contact %s — already targeted by run %s', cid, owner)
            continue
        kept[cid] = item
    return kept


def _extract_contacts(data: dict, action_type: str, simulation_id: str | None = None) -> dict:
    """Return {contact_id: prospect_dict} from artifact data.

    A person without crm_contact_id is matched to the member's CRM by email: the
    CRM write-back can land on a later artifact version than the one steps are
    built from, and without a match the person would get no follow-ups."""
    contacts = {}
    owner = None
    if simulation_id:
        try:
            from app.models.simulation import Simulation
            sim = Simulation.query.get(simulation_id)
            owner = sim.user_id if sim else None
        except Exception:
            owner = None

    # Standard contact arrays across agent types
    for key in ('prospects', 'contacts', 'alumni', 'sponsors', 'partners', 'clients'):
        items = data.get(key) or []
        for item in items:
            if not isinstance(item, dict):
                continue
            cid = item.get('crm_contact_id')
            if not cid and owner and item.get('email'):
                cid = _crm_id_for_email(owner, item['email'])
                if cid:
                    item['crm_contact_id'] = cid
            if cid:
                contacts[cid] = item

    return contacts


def _crm_id_for_email(user_id: str, email: str):
    try:
        from app.models.contact import Contact
        from app.services.contact_lookup import is_fallback_email
        e = (email or '').strip().lower()
        if not e or is_fallback_email(e):
            return None
        c = Contact.query.filter_by(user_id=user_id, email=e).first()
        return c.id if c else None
    except Exception as exc:
        logger.warning('step contact match failed: %s', exc)
        return None


def _draft(contact_data: dict) -> dict:
    """consulting_outreach keeps one written email per prospect in email_draft."""
    d = contact_data.get('email_draft') if isinstance(contact_data, dict) else None
    return d if isinstance(d, dict) else {}


def _followup_body(contact_data: dict, step_num: int) -> str:
    """consulting_outreach: email_draft.followups[0] is step 2, [1] is step 3, ..."""
    ups = _draft(contact_data).get('followups')
    if not isinstance(ups, list) or step_num < 2 or step_num - 2 >= len(ups):
        return ''
    item = ups[step_num - 2]
    return (item.get('body') or '').strip() if isinstance(item, dict) else ''


def _first_subject(data: dict, contact_data: dict) -> str:
    sequence = contact_data.get('sequence') or []
    if sequence:
        return sequence[0].get('subject', '')
    if _draft(contact_data).get('subject'):
        return _draft(contact_data)['subject']
    return (data.get('emails') or [{}])[0].get('subject', '')


def _build_subject(step_def: dict, step_num: int, data: dict, contact_data: dict) -> str:
    """Derive a subject for the step record."""
    # cold_email_campaign: content lives in prospect.sequence[step_num-1]
    sequence = contact_data.get('sequence') or []
    if sequence and step_num <= len(sequence):
        return sequence[step_num - 1].get('subject', '')

    if step_num == 1:
        if _draft(contact_data).get('subject'):          # consulting_outreach
            return _draft(contact_data)['subject']
        emails = data.get('emails') or []
        contact_idx = contact_data.get('contact_index', 0)
        for em in emails:
            if em.get('contact_index') == contact_idx:
                return em.get('subject', '')
        if emails:
            return emails[0].get('subject', '')

    # Follow-up fallback: "Re: <original subject>"
    payload = step_def.get('payload') or {}
    prefix = payload.get('subject_prefix', 'Re: ')
    original = _first_subject(data, contact_data)
    return f'{prefix}{original}' if original else ''


def _build_payload(step_def: dict, data: dict, contact_data: dict) -> dict:
    """Build the execution payload for the step."""
    payload = dict(step_def.get('payload') or {})
    step_num = step_def.get('step_number', 1)

    # cold_email_campaign: content lives in prospect.sequence[step_num-1]
    sequence = contact_data.get('sequence') or []
    if sequence and step_num <= len(sequence):
        seq_step = sequence[step_num - 1]
        payload['subject']   = seq_step.get('subject', '')
        payload['html_body'] = seq_step.get('body', '')
    elif step_num == 1 and _draft(contact_data).get('body'):
        # consulting_outreach: the one email the agent wrote for this person
        payload['subject']   = _draft(contact_data).get('subject', '')
        payload['html_body'] = _draft(contact_data).get('body', '')
    elif step_num >= 2 and _followup_body(contact_data, step_num):
        # consulting_outreach: the follow-up the agent wrote with the first email
        payload['subject']   = _build_subject(step_def, step_num, data, contact_data)
        payload['html_body'] = _followup_body(contact_data, step_num)
    else:
        # Other agents: embed from data.emails (step 1 only)
        contact_idx = contact_data.get('contact_index', 0)
        if step_num == 1:
            emails = data.get('emails') or []
            for em in emails:
                if em.get('contact_index') == contact_idx:
                    payload['html_body'] = em.get('html_body', '')
                    payload['subject']   = em.get('subject', '')
                    break
            if not payload.get('html_body') and emails:
                payload['html_body'] = emails[0].get('html_body', '')
                payload['subject']   = emails[0].get('subject', '')

    # Contact metadata for template rendering
    if contact_data:
        payload['first_name'] = contact_data.get('first_name', '')
        payload['last_name']  = contact_data.get('last_name', '')
        payload['contact_id'] = contact_data.get('crm_contact_id', '')

    return payload


# ---------------------------------------------------------------------------
# Condition evaluation (A.4, FR-STEP-05)
# ---------------------------------------------------------------------------

_EMAIL_STEPS = ('email_send', 'email_followup', 'proposal_followup')


def _step_contact_id(step):
    try:
        cid = (step.payload or {}).get('contact_id')
    except Exception:
        cid = None
    if not cid and step.condition_type in ('no_reply', 'no_purchase', 'no_booking'):
        cid = step.condition_ref
    return cid


def _contact_stop_reason(step):
    """Why an email step must not go to its contact any more, or None."""
    if step.step_type not in _EMAIL_STEPS:
        return None
    contact_id = _step_contact_id(step)
    if not contact_id:
        return None
    from app.models.contact import Contact
    from app.models.outreach_email import EmailLog
    from app.models.simulation import Simulation
    from app.services import suppression_service
    replied = EmailLog.query.filter(EmailLog.contact_id == contact_id, EmailLog.replied_at.isnot(None),
                                    EmailLog.replied_at > step.created_at).first()
    if replied:
        return 'Prospect replied on %s' % replied.replied_at.date()
    if EmailLog.query.filter(EmailLog.contact_id == contact_id, EmailLog.bounced_at.isnot(None)).first():
        return 'An earlier email to this person bounced'
    contact = Contact.query.get(contact_id)
    if not contact:
        return 'Contact no longer exists'
    sim = Simulation.query.get(step.simulation_id)
    reason = suppression_service.check(sim.user_id if sim else contact.user_id, contact.email, contact)
    if reason:
        return 'Stopped: ' + suppression_service.REASON_LABELS[reason].lower()
    return None


def evaluate_condition(step) -> bool:
    """
    Return True if the step should execute, False if it should be skipped.
    Sets step.skip_reason when returning False.
    """
    # COMPLIANCE_PLAN C5: any email step to a person stops once that person has
    # replied, bounced, opted out or been marked Do Not Contact, whatever the
    # step's own condition (no_purchase and no_signature follow-ups used to
    # keep going after a reply).
    stop = _contact_stop_reason(step)
    if stop:
        step.skip_reason = stop
        return False
    if step.condition_type is None:
        return True

    if step.condition_type == 'no_reply':
        from app.models.outreach_email import EmailLog
        replied = EmailLog.query.filter(
            EmailLog.contact_id == step.condition_ref,
            EmailLog.replied_at.isnot(None),
            EmailLog.replied_at > step.created_at,
        ).first()
        if replied:
            step.skip_reason = f'Prospect replied on {replied.replied_at.date()}'
            return False
        return True

    if step.condition_type == 'no_signature':
        # condition_ref = agent_action_id of the proposal agent
        from app.models.signing import SigningDocument
        query = SigningDocument.query.filter_by(simulation_id=step.simulation_id)
        if step.condition_ref:
            query = query.filter_by(action_id=step.condition_ref)
        doc = query.order_by(SigningDocument.created_at.desc()).first()
        if doc and doc.signed_at:
            step.skip_reason = f'Document signed on {doc.signed_at.date()}'
            return False
        return True

    if step.condition_type == 'no_purchase':
        # condition_ref = contact CRM id; LayerIncomeRecord doesn't store contact_id directly,
        # so check for any income for this simulation recorded after this step was created.
        from app.models.income import LayerIncomeRecord
        from datetime import timezone
        income = LayerIncomeRecord.query.filter(
            LayerIncomeRecord.simulation_id == step.simulation_id,
            LayerIncomeRecord.is_void.is_(False),
            LayerIncomeRecord.created_at > step.created_at,
        ).first()
        if income:
            step.skip_reason = f'Purchase recorded on {income.created_at.date()}'
            return False
        return True

    if step.condition_type == 'no_booking':
        from app.models.integration_signal import IntegrationSignal
        booking = IntegrationSignal.query.filter(
            IntegrationSignal.simulation_id == step.simulation_id,
            IntegrationSignal.signal_type == IntegrationSignal.SIGNAL_BOOKING_CREATED,
        ).first()
        if booking:
            step.skip_reason = f'Call booked on {booking.created_at.date()}'
            return False
        return True

    return True  # unknown condition type → execute


# ---------------------------------------------------------------------------
# Step execution (A.5)
# ---------------------------------------------------------------------------

def execute_step(step, user_id: str, from_email: str, from_name: str) -> bool:
    """
    Execute a due ActionStep. Returns True on success, False on skip/error.
    Does NOT commit — caller must commit after updating step.status.
    """
    step_type = step.step_type
    payload = step.payload

    if step_type in ('email_send', 'email_followup'):
        return _execute_email_step(step, payload, from_email, from_name)

    if step_type == 'proposal_followup':
        return _execute_email_step(step, payload, from_email, from_name)

    if step_type == 'convertkit_broadcast':
        return _execute_convertkit_step(step, payload, user_id)

    if step_type == 'drip_release':
        logger.info('drip_release step %s — Kajabi/ConvertKit drip not yet implemented', step.id)
        return True

    logger.warning('Unknown step_type %s for step %s', step_type, step.id)
    return False


def _execute_email_step(step, payload: dict, from_email: str, from_name: str) -> bool:
    contact_id = payload.get('contact_id') or step.condition_ref
    if not contact_id:
        logger.warning('email step %s has no contact_id in payload', step.id)
        return False

    subject   = step.subject or payload.get('subject', '')
    html_body = payload.get('html_body', '')

    # Fallback for steps created before the sequence-extraction fix: if the
    # payload has no body, pull it directly from the artifact at send time.
    if (not html_body or not subject) and step.agent_action_id:
        fb_subject, fb_body = _lookup_cold_email_content(
            step.agent_action_id, contact_id, step.step_number
        )
        html_body = html_body or fb_body
        if not subject and fb_subject:
            subject = fb_subject

    if not html_body:
        logger.warning(
            'email step %s: body is empty after artifact lookup — skipping to avoid 400 from SendGrid',
            step.id,
        )
        return False

    if not subject:
        subject = '(no subject)'

    # Ensure body is proper HTML (artifact may contain plain text or markdown)
    html_body = _to_html(html_body)

    # Render template variables
    first_name = payload.get('first_name', '')
    if first_name and '{{first_name}}' in html_body:
        html_body = html_body.replace('{{first_name}}', first_name)

    from app.services.outreach_email_service import send_outreach_email
    result = send_outreach_email(
        simulation_id=step.simulation_id,
        contact_id=contact_id,
        subject=subject,
        html_body=html_body,
        from_email=from_email,
        from_name=from_name,
        step_id=step.id,
        action_id=step.agent_action_id,
    )
    if result.get('status') == 'deferred':
        # Over a daily or warm-up cap (COMPLIANCE_PLAN C3): try again tomorrow.
        from datetime import timedelta as _td
        step.scheduled_for = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0) + _td(days=1, hours=1)
        return None
    return result.get('status') == 'sent'


def _to_html(text: str) -> str:
    """
    Convert plain-text email body to HTML.
    If the text already looks like HTML (starts with a tag), return it unchanged.
    Otherwise:
      - converts **bold** / *italic* markdown
      - splits double-newlines into <p> paragraphs
      - converts single newlines to <br>
    Wraps the result in a minimal styled <div>.
    """
    import re
    t = (text or '').strip()
    if not t:
        return t
    # Already HTML — leave untouched
    if re.search(r'<(p|br|div|html|table|strong|em|b|i)\b', t, re.I):
        return t

    # Markdown inline: **bold** → <strong>, *italic* → <em>
    t = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', t)
    t = re.sub(r'\*(.+?)\*',     r'<em>\1</em>',         t)

    # Split into paragraphs on blank lines
    paragraphs = re.split(r'\n{2,}', t)
    html_parts = []
    for para in paragraphs:
        para = para.strip()
        if para:
            # Single newlines within a paragraph → <br>
            para = para.replace('\n', '<br>\n')
            html_parts.append(f'<p style="margin:0 0 12px 0;">{para}</p>')

    body_html = '\n'.join(html_parts)
    return (
        '<div style="font-family:Arial,sans-serif;font-size:15px;'
        'line-height:1.6;color:#222;">\n'
        + body_html
        + '\n</div>'
    )


def _lookup_cold_email_content(action_id: str, contact_id: str, step_number: int):
    """
    (subject, body) for one person's step, read from the run's current artifact version
    (so edits made on the artifact page count), else the agent's original:
      cold_email_campaign  prospect.sequence[step_number - 1]
      consulting_outreach  prospect.email_draft for step 1; a follow-up gets
                           "Re: <first subject>" and email_draft.followups[step-2]
                           (empty for runs from before the agent wrote follow-ups)
    Returns ('', '') when the artifact can't be read or the person isn't found.
    """
    import json as _json
    try:
        from app.models.agent_action import AgentAction
        from app.models.artifact import ArtifactVersion
        from app.models.contact import Contact
        av = ArtifactVersion.query.filter_by(action_id=action_id, is_current=True).first()
        raw = av.content if av and av.content else None
        if not raw:
            action = AgentAction.query.get(action_id)
            raw = action.artifact if action else None
        if not raw:
            return '', ''
        data = _json.loads(raw)
        contact = Contact.query.get(contact_id) if contact_id else None
        email = (contact.email or '').strip().lower() if contact else ''
        for prospect in (data.get('prospects') or []):
            if not isinstance(prospect, dict):
                continue
            same = prospect.get('crm_contact_id') == contact_id or (
                email and (prospect.get('email') or '').strip().lower() == email)
            if not same:
                continue
            sequence = prospect.get('sequence') or []
            if sequence:
                if step_number <= len(sequence):
                    seq_step = sequence[step_number - 1]
                    return seq_step.get('subject', ''), seq_step.get('body', '')
                return '', ''
            draft = _draft(prospect)
            if step_number == 1:
                return draft.get('subject', ''), draft.get('body', '')
            return (('Re: ' + draft['subject']) if draft.get('subject') else '',
                    _followup_body(prospect, step_number))
    except Exception as exc:
        logger.warning('_lookup_cold_email_content failed for action %s: %s', action_id, exc)
    return '', ''


def _execute_convertkit_step(step, payload: dict, user_id: str) -> bool:
    try:
        from app.models.integration import UserIntegration
        ck = UserIntegration.query.filter_by(user_id=user_id, provider='convertkit').first()
        if not ck or not ck.is_connected:
            logger.info('convertkit_broadcast step %s — ConvertKit not connected', step.id)
            return True  # Not an error; mark executed

        # ConvertKit broadcast API call — wire_service integration pending
        logger.info(
            'convertkit_broadcast step %s subject="%s" — ConvertKit API wiring is pending',
            step.id, payload.get('subject', ''),
        )
        return True
    except Exception as exc:
        logger.error('convertkit_broadcast step %s failed: %s', step.id, exc)
        return False


# ---------------------------------------------------------------------------
# Autonomy gate — steps reach real people, so they need the channel approved
# ---------------------------------------------------------------------------

# Step type → Layer6Config.channel_approvals key. Before this gate, follow-up
# steps for cold_email_campaign / consulting_outreach sent even when the user had
# switched the email channel off (the post-completion hooks checked it; this
# path did not).
STEP_CHANNEL = {
    'email_send':           'email',
    'email_followup':       'email',
    'proposal_followup':    'email',
    'convertkit_broadcast': 'email_funnels',
    'drip_release':         'email_funnels',
}


def _channel_approvals(simulation_id: str) -> dict:
    """Fail closed: an unreadable config approves nothing."""
    try:
        from app.models.layer6 import Layer6Config
        cfg = Layer6Config.query.filter_by(simulation_id=simulation_id).first()
        return (cfg or Layer6Config()).channel_approvals
    except Exception as exc:
        logger.warning('step channel approvals unreadable for %s: %s', simulation_id, exc)
        return {}


def step_channel_approved(step, approvals: dict) -> bool:
    channel = STEP_CHANNEL.get(step.step_type)
    return channel is None or bool(approvals.get(channel, False))


# ---------------------------------------------------------------------------
# Cycle integration — called from run_orchestrator_cycle
# ---------------------------------------------------------------------------

def process_due_steps(simulation_id: str, user_id: str) -> dict:
    """
    Evaluate and execute all due scheduled steps for this simulation.
    Called at the start of each orchestrator cycle, before new agent dispatch.
    """
    from app.extensions import db
    from app.models.action_step import ActionStep
    from app.models.user import User

    user = User.query.get(user_id)
    from flask import current_app as _ca
    from_email = _ca.config.get('MAIL_DEFAULT_SENDER', 'simi@simisi.io')
    from_name = (user.full_name or '') if user else 'SimiSI'

    due_steps = ActionStep.query.filter(
        ActionStep.simulation_id == simulation_id,
        ActionStep.status == ActionStep.STATUS_SCHEDULED,
        ActionStep.scheduled_for <= datetime.utcnow(),
    ).order_by(ActionStep.scheduled_for).all()

    approvals = _channel_approvals(simulation_id) if due_steps else {}
    executed = skipped = errors = held = 0
    for step in due_steps:
        try:
            if not step_channel_approved(step, approvals):
                # Hold, don't skip: the step stays scheduled and goes out on the
                # first cycle after the user approves the channel.
                held += 1
                continue
            if evaluate_condition(step):
                success = execute_step(step, user_id, from_email, from_name)
                if success is None:          # deferred by a send cap; stays scheduled
                    held += 1
                    continue
                if success:
                    step.status = ActionStep.STATUS_EXECUTED
                    step.executed_at = datetime.utcnow()
                    executed += 1
                else:
                    # send_outreach_email already logged the error; keep scheduled so it doesn't retry
                    step.status = ActionStep.STATUS_SKIPPED
                    step.skipped_at = datetime.utcnow()
                    step.skip_reason = 'Execution failed — see email logs'
                    errors += 1
            else:
                step.status = ActionStep.STATUS_SKIPPED
                step.skipped_at = datetime.utcnow()
                skipped += 1
        except Exception as exc:
            logger.error('process_due_steps: step %s failed: %s', step.id, exc)
            errors += 1

    if due_steps:
        try:
            db.session.commit()
        except Exception as exc:
            logger.error('process_due_steps commit failed: %s', exc)
            db.session.rollback()

    if due_steps:
        logger.info(
            'process_due_steps sim=%s: %d executed, %d skipped, %d held, %d errors',
            simulation_id, executed, skipped, held, errors,
        )
    return {'executed': executed, 'skipped': skipped, 'errors': errors, 'held': held}


def cancel_pending_steps(simulation_id: str) -> int:
    """Cancel all scheduled steps for a simulation (used on pause/cancel)."""
    from app.extensions import db
    from app.models.action_step import ActionStep

    count = ActionStep.query.filter_by(
        simulation_id=simulation_id,
        status=ActionStep.STATUS_SCHEDULED,
    ).update({
        'status': ActionStep.STATUS_CANCELLED,
    })
    try:
        db.session.commit()
    except Exception as exc:
        logger.error('cancel_pending_steps failed: %s', exc)
        db.session.rollback()
        return 0
    return count
