"""Upcoming action steps in the GCC Activity tab: who each one goes to, and letting the member
change a scheduled email (subject, message, send time) or stop it before it sends.

The step runner already reads what is edited here: ActionStep.subject wins over the payload
subject, and payload['html_body'] wins over the artifact lookup (action_step_service
_execute_email_step), so an edit is exactly what goes out. Nothing here sends anything.
"""
from __future__ import annotations

import html as _html
import logging
import re
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

EMAIL_STEPS = ('email_send', 'email_followup', 'proposal_followup')
TYPE_WORDS = {'email_send': 'Email', 'email_followup': 'Follow-up email',
              'proposal_followup': 'Proposal follow-up', 'convertkit_broadcast': 'Newsletter broadcast',
              'drip_release': 'Course drip release'}
CONDITION_WORDS = {'no_reply': "Sends only if they haven't replied",
                   'no_purchase': "Sends only if they haven't bought",
                   'no_booking': "Sends only if they haven't booked",
                   'no_signature': "Sends only if they haven't signed"}
EDITABLE = ('scheduled', 'suspended')
# A send time a moment in the past is "now" (the clock in the browser and the server differ).
_CLOCK_SLACK = timedelta(minutes=2)


def _setting(key):
    from app.services import sim_page_config
    return sim_page_config.get(key)


def _contact_id(step):
    from app.services.action_step_service import _step_contact_id
    return _step_contact_id(step)


def contacts_for(steps) -> dict:
    from app.models.contact import Contact
    ids = list({c for c in (_contact_id(s) for s in steps) if c})
    return {c.id: c for c in Contact.query.filter(Contact.id.in_(ids)).all()} if ids else {}


def html_to_text(body: str) -> str:
    """A stored body as editable text: paragraphs and line breaks kept, a link kept as
    "text (address)". Plain text and markdown pass through unchanged."""
    t = body or ''
    if not re.search(r'<[a-zA-Z][^>]*>', t):
        return _html.unescape(t).strip()
    t = re.sub(r'(?is)<(script|style)\b.*?</\1>', '', t)
    t = re.sub(r'(?is)<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
               lambda m: m.group(2) if m.group(2).strip() == m.group(1) else '%s (%s)' % (m.group(2), m.group(1)), t)
    t = re.sub(r'(?i)<br\s*/?>', '\n', t)
    t = re.sub(r'(?i)</(p|div|h[1-6]|li|tr)>', '\n\n', t)
    t = re.sub(r'(?i)<li\b[^>]*>', '- ', t)
    t = re.sub(r'<[^>]+>', '', t)
    t = _html.unescape(t)
    t = re.sub(r'[ \t]+\n', '\n', t)
    t = re.sub(r'\n{3,}', '\n\n', t)
    return t.strip()


def current_content(step) -> tuple:
    """(subject, body text) that would send now, read the same way the runner reads it."""
    payload = step.payload or {}
    subject = step.subject or payload.get('subject', '')
    body = payload.get('html_body', '')
    if not body and step.agent_action_id and step.step_type in EMAIL_STEPS:
        from app.services.action_step_service import _lookup_cold_email_content
        fb_subject, body = _lookup_cold_email_content(step.agent_action_id, _contact_id(step) or '',
                                                      step.step_number)
        subject = subject or fb_subject
    return subject or '', html_to_text(body)


def already_sent(step):
    """The date a first email (step 1) already went to this person from the same run,
    by the agent's own post-run send; None if it has not. Such a step is only a repeat."""
    if step.step_type != 'email_send' or step.step_number != 1:
        return None
    cid = _contact_id(step)
    if not cid:
        return None
    from app.models.outreach_email import EmailLog
    row = EmailLog.query.filter(EmailLog.action_id == step.agent_action_id, EmailLog.contact_id == cid,
                                EmailLog.step_id.is_(None)).order_by(EmailLog.created_at).first()
    if not row:
        return None
    when = getattr(row, 'sent_at', None) or row.created_at
    return when.strftime('%b %d').replace(' 0', ' ') if when else 'an earlier day'


def when_words(when: datetime, now: datetime | None = None) -> str:
    now = now or datetime.utcnow()
    days = (when.date() - now.date()).days
    if when <= now:
        return 'Due now'
    if days == 0:
        return 'Today'
    if days == 1:
        return 'Tomorrow'
    return 'In %d days' % days


def step_row(step, contacts: dict, agent_label: str = '') -> dict:
    """One upcoming or processed step for the Activity list."""
    cid = _contact_id(step)
    c = contacts.get(cid or '')
    is_email = step.step_type in EMAIL_STEPS
    payload = step.payload or {}
    # An email step with no person attached (made by an older bug in step creation)
    # can never send; say so plainly instead of "Unknown contact".
    no_recipient = is_email and not cid
    name = (c.display_name if c else '') or ' '.join(
        x for x in (payload.get('first_name'), payload.get('last_name')) if x)
    stop = None
    subject = step.subject or payload.get('subject', '')
    sent_on = None
    no_message = False
    if step.status in EDITABLE and is_email and not no_recipient:
        try:
            from app.services.action_step_service import _contact_stop_reason
            stop = _contact_stop_reason(step)
        except Exception:
            logger.warning('step %s: stop-reason check failed', step.id, exc_info=True)
        sent_on = already_sent(step)
        subj, body = current_content(step)
        subject = subject or subj
        no_message = not body
    if sent_on:
        wont = 'Already sent on %s when the agent finished; this repeat will be skipped.' % sent_on
    elif no_recipient and step.status in EDITABLE:
        wont = 'No one is attached to this email, so it will be skipped. You can stop it.'
    elif stop:
        wont = stop
    elif no_message:
        wont = "Simi didn't write this message. Write it with View and edit, or it will be skipped."
    else:
        wont = None
    return {
        'id': step.id, 'status': step.status, 'agent_label': agent_label,
        'type_word': TYPE_WORDS.get(step.step_type, step.step_type.replace('_', ' ').capitalize()),
        'step_of': '%d of %d' % (step.step_number, step.total_steps) if step.total_steps > 1 else '',
        'is_email': is_email,
        'to_name': ('' if no_recipient else name or ('Unknown contact' if is_email else '')),
        'no_recipient': no_recipient,
        'to_company': (c.company_name or '') if c else '',
        'subject': subject,
        'already_sent': bool(sent_on), 'no_message': no_message,
        'condition': CONDITION_WORDS.get(step.condition_type or '', ''),
        'when_iso': step.scheduled_for.strftime('%Y-%m-%dT%H:%M:%SZ'),
        'when_words': when_words(step.scheduled_for),
        'edited': bool(payload.get('edited_by_member')),
        'editable': step.status in EDITABLE,
        'wont_send': wont,
        'skip_reason': step.skip_reason or '',
    }


def detail(step) -> dict:
    """Everything the editor shows for one step."""
    c = contacts_for([step]).get(_contact_id(step) or '')
    subject, body = current_content(step)
    label = ''
    if step.parent_action_id:
        from app.models.layer6 import Layer6ActionQueue
        q = Layer6ActionQueue.query.get(step.parent_action_id)
        label = q.action_type.replace('_', ' ').title() if q else ''
    row = step_row(step, {c.id: c} if c else {}, label)
    first = (c.first_name if c else '') or (step.payload or {}).get('first_name', '')
    row.update({
        'to_email': c.email if c else '', 'body': body, 'subject': subject,
        'first_name': first or '',
        'max_body': int(_setting('gcc_step_body_max_chars')),
        'max_subject': 255,
    })
    return row


def _parse_when(value):
    if not value:
        return None
    try:
        s = str(value).strip().replace('Z', '+00:00')
        dt = datetime.fromisoformat(s)
    except ValueError:
        return False
    if dt.tzinfo is not None:
        from datetime import timezone
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def apply_edit(step, data: dict, user_id: str) -> tuple:
    """Save the member's changes. Returns (ok, error message). Only fields sent are changed."""
    if step.status not in EDITABLE:
        return False, 'This step has already been handled, so it can no longer be changed.'
    changed = []
    payload = dict(step.payload or {})
    if 'subject' in data or 'body' in data or 'scheduled_for' in data:
        if step.step_type in EMAIL_STEPS and not _contact_id(step):
            return False, 'No one is attached to this email, so it cannot send. You can stop it.'
    if ('subject' in data or 'body' in data) and already_sent(step):
        return False, ('This first email already went out when the agent finished, so this repeat '
                       'will be skipped. Edit the follow-ups instead, or stop this one.')
    if 'subject' in data or 'body' in data:
        if step.step_type not in EMAIL_STEPS:
            return False, 'Only emails can be edited. You can change when this step runs or stop it.'
    if 'subject' in data:
        subject = re.sub(r'[\r\n]+', ' ', str(data.get('subject') or '')).strip()
        if not subject:
            return False, 'Add a subject.'
        if len(subject) > 255:
            return False, 'The subject is too long (255 characters at most).'
        if subject != (step.subject or payload.get('subject', '')):
            step.subject = subject
            payload['subject'] = subject
            changed.append('subject')
    if 'body' in data:
        body = str(data.get('body') or '').replace('\r\n', '\n').strip()
        limit = int(_setting('gcc_step_body_max_chars'))
        if not body:
            return False, 'Add a message.'
        if len(body) > limit:
            return False, 'The message is too long (%d characters at most).' % limit
        shown_subject, shown_body = current_content(step)
        if body != shown_body:
            # Stored as text: the runner turns it into paragraphs (action_step_service._to_html).
            payload['html_body'] = _html.escape(body, quote=False)
            changed.append('message')
            # Keep the subject the editor showed (e.g. "Re: ...") when none is stored yet.
            if not (step.subject or payload.get('subject')) and shown_subject:
                step.subject = shown_subject
                payload['subject'] = shown_subject
    if 'scheduled_for' in data:
        when = _parse_when(data.get('scheduled_for'))
        if when is False or when is None:
            return False, 'Choose a valid date and time.'
        now = datetime.utcnow()
        if when < now - _CLOCK_SLACK:
            return False, 'Choose a time that has not passed yet.'
        when = max(when, now)
        if when != step.scheduled_for:
            step.scheduled_for = when
            changed.append('send time')
    if not changed:
        return True, None
    payload['edited_by_member'] = True
    step.payload = payload
    from app.models.audit_log import AuditLog
    AuditLog.log('gcc_step_edited', user_id=user_id, resource_id=step.id,
                 metadata={'simulation_id': step.simulation_id, 'changed': changed})
    return True, None


def cancel(step, user_id: str) -> tuple:
    """"Don't send": the step is cancelled and will not run."""
    if step.status not in EDITABLE:
        return False, 'This step has already been handled.'
    step.status = 'cancelled'
    step.skipped_at = datetime.utcnow()
    step.skip_reason = 'You stopped it'
    from app.models.audit_log import AuditLog
    AuditLog.log('gcc_step_cancelled', user_id=user_id, resource_id=step.id,
                 metadata={'simulation_id': step.simulation_id})
    return True, None
