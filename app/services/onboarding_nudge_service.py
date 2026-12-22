"""Onboarding stages and "finish setting up" reminders.

Every member is in one stage:
  unverified  - signed up, email not confirmed
  wizard      - confirmed, stopped in the 7-step onboarding wizard (step N)
  draft_bio   - finished the wizard, bio page still a draft (usually no resume)
  published   - bio page live; the new-user drip (outreach_campaign_service) takes over

Admin -> Users shows the stage (stages_for). Admin -> Outreach -> Setup reminders
turns on a short reminder sequence per stage (days after the stage began, default
1, 3 and 7). A reminder goes only while the member is still in that stage, so it
stops by itself the moment they move on. Off until an admin turns it on.

Sends go through the outreach pipeline (outreach_campaign_service._dispatch_send):
suppression and unsubscribe, the one-outreach-email-per-24-hours cap, the postal
address requirement and the send log all apply. A reminder that can't go out
now (cap, no address) is not queued for later; it is tried again on the next
run, if the member is still in that stage.
"""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

KIND = 'nudge'
STAGES = ('unverified', 'wizard', 'draft_bio', 'published')
STAGE_LABELS = {'unverified': 'Email not verified', 'wizard': 'Onboarding wizard',
                'draft_bio': 'Draft bio', 'published': 'Published', 'staff': 'Admin or SME'}
STEP_NAMES = {1: 'Terms', 2: 'Resume', 3: 'Photo', 4: 'Username', 5: 'Profile', 6: 'Theme', 7: 'Preview'}
TEMPLATE_FOR = {'unverified': 'nudge_verify', 'wizard': 'nudge_wizard', 'draft_bio': 'nudge_draft_bio'}
TEMPLATE_KEYS = tuple(TEMPLATE_FOR.values())
VERIFY_LINK_HOURS = 24          # the same lifetime as the signup and resend links

SETTINGS = {
    'onboarding_nudge_enabled': 'false',
    'onboarding_nudge_days': '1,3,7',
    'onboarding_nudge_max_age_days': '60',
}

TOKENS = {
    'nudge_verify': ('first_name', 'verify_url'),
    'nudge_wizard': ('first_name', 'step_number', 'step_name', 'continue_url'),
    'nudge_draft_bio': ('first_name', 'resume_url', 'career_url', 'manual_roles', 'dashboard_url'),
}

DEFAULT_TEMPLATES = {
    'nudge_verify': {
        'name': 'Setup reminder: confirm email',
        'subject': 'Confirm your email to finish setting up SimiSI',
        'preview_text': 'One click and you can pick up where you left off.',
        'body': (
            "Hi {{first_name}},\n\n"
            "You started creating your SimiSI account but haven't confirmed your email yet. "
            "Confirm it here and you can pick up where you left off:\n\n"
            "{{verify_url}}\n\n"
            "The link works for 24 hours. Each reminder comes with a fresh one.\n\n"
            "If you didn't sign up for SimiSI, you can ignore this email.\n\n"
            "The SimiSI Team"
        ),
    },
    'nudge_wizard': {
        'name': 'Setup reminder: finish onboarding',
        'subject': 'Your SimiSI setup is waiting at step {{step_number}} of 7',
        'preview_text': 'A few minutes and you are done. You pick up exactly where you stopped.',
        'body': (
            "Hi {{first_name}},\n\n"
            "You got to step {{step_number}} of 7 ({{step_name}}) when you set up your SimiSI account. "
            "It takes a few minutes to finish, and you pick up exactly where you stopped:\n\n"
            "{{continue_url}}\n\n"
            "When you finish, you'll have a bio page you can publish and share, and you can start "
            "a simulation from your dashboard.\n\n"
            "The SimiSI Team"
        ),
    },
    'nudge_draft_bio': {
        'name': 'Setup reminder: publish your bio',
        'subject': 'Your SimiSI bio page is one step from going live',
        'preview_text': 'Add your resume or LinkedIn and you can publish it.',
        'body': (
            "Hi {{first_name}},\n\n"
            "Your bio page is saved as a draft. We only publish a bio we can back up with your real "
            "career history, so it needs one of these first:\n\n"
            "Upload a resume or import your LinkedIn profile: {{resume_url}}\n\n"
            "Or enter at least {{manual_roles}} roles in your career history: {{career_url}}\n\n"
            "Then publish it from your dashboard: {{dashboard_url}}\n\n"
            "The SimiSI Team"
        ),
    },
}


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def _setting(key):
    from app.models.platform_settings import PlatformSetting
    v = PlatformSetting.get(key)
    return SETTINGS[key] if v in (None, '') else v


def parse_days(text) -> list:
    """'1, 3, 7' -> [1, 3, 7]. Strictly increasing whole days, 1 to 5 reminders."""
    parts = [p.strip() for p in str(text or '').replace(';', ',').split(',') if p.strip()]
    if not 1 <= len(parts) <= 5:
        raise ValueError('Give 1 to 5 reminder days, for example 1, 3, 7.')
    try:
        days = [int(p) for p in parts]
    except ValueError:
        raise ValueError('Reminder days must be whole numbers, for example 1, 3, 7.')
    if days[0] < 1 or any(b <= a for a, b in zip(days, days[1:])) or days[-1] > 365:
        raise ValueError('Reminder days must go up, from 1 to 365, for example 1, 3, 7.')
    return days


def config() -> dict:
    try:
        days = parse_days(_setting('onboarding_nudge_days'))
    except ValueError:
        days = parse_days(SETTINGS['onboarding_nudge_days'])
    try:
        max_age = max(1, int(_setting('onboarding_nudge_max_age_days')))
    except (TypeError, ValueError):
        max_age = int(SETTINGS['onboarding_nudge_max_age_days'])
    return {'enabled': str(_setting('onboarding_nudge_enabled')).lower() == 'true',
            'days': days, 'max_age_days': max_age}


def save_config(data: dict, admin_id=None) -> dict:
    """Validate and store. Raises ValueError with a message for the admin."""
    from app.models.platform_settings import PlatformSetting
    updates = {}
    if 'enabled' in data:
        updates['onboarding_nudge_enabled'] = 'true' if str(data['enabled']).lower() in ('true', '1', 'on', 'yes') else 'false'
    if 'days' in data:
        days = parse_days(data['days'] if not isinstance(data['days'], list) else ','.join(map(str, data['days'])))
        updates['onboarding_nudge_days'] = ','.join(map(str, days))
    if 'max_age_days' in data:
        try:
            n = int(data['max_age_days'])
        except (TypeError, ValueError):
            raise ValueError('Stop after (days) must be a whole number.')
        if not 1 <= n <= 3650:
            raise ValueError('Stop after (days) must be between 1 and 3650.')
        updates['onboarding_nudge_max_age_days'] = str(n)
    for k, v in updates.items():
        PlatformSetting.set(k, v, updated_by=admin_id)
    return updates


# ---------------------------------------------------------------------------
# Stages
# ---------------------------------------------------------------------------

def _staff_ids(user_ids=None) -> set:
    from app.models.sme import SimiSME
    q = SimiSME.query.filter(SimiSME.auth_user_id.isnot(None))
    if user_ids is not None:
        q = q.filter(SimiSME.auth_user_id.in_(list(user_ids)))
    return {s.auth_user_id for s in q.all()}


def stage_of(user, profile=None, bio_page=None, staff=False) -> dict:
    """{'key', 'label', 'step', 'since'}; 'since' is when the stage began (for reminders)."""
    if staff or getattr(user, 'is_admin', False):
        return {'key': 'staff', 'label': STAGE_LABELS['staff'], 'step': None, 'since': None}
    if not getattr(user, 'email_verified', False):
        return {'key': 'unverified', 'label': STAGE_LABELS['unverified'], 'step': None, 'since': user.created_at}
    if getattr(user, 'onboarding_completed_at', None) is None:
        step = max(1, min(7, int(getattr(user, 'onboarding_step', 1) or 1)))
        return {'key': 'wizard', 'step': step, 'since': user.created_at,
                'label': 'Wizard %d/7 (%s)' % (step, STEP_NAMES[step])}
    from app.services import bio_readiness
    if bio_readiness.publicly_visible(profile, bio_page):
        return {'key': 'published', 'label': STAGE_LABELS['published'], 'step': None, 'since': None}
    return {'key': 'draft_bio', 'label': STAGE_LABELS['draft_bio'], 'step': None,
            'since': user.onboarding_completed_at or user.created_at}


def stages_for(users, profiles: dict = None) -> dict:
    """{user_id: stage} for a page of users in three queries (profiles, bio pages, SMEs)."""
    from app.models.bio_page import BioPage
    from app.models.profile import UserProfile
    ids = [u.id for u in users]
    if not ids:
        return {}
    if profiles is None:
        profiles = {p.user_id: p for p in UserProfile.query.filter(UserProfile.user_id.in_(ids)).all()}
    pages = {b.user_id: b for b in BioPage.query.filter(BioPage.user_id.in_(ids)).all()}
    staff = _staff_ids(ids)
    return {u.id: stage_of(u, profiles.get(u.id), pages.get(u.id), u.id in staff) for u in users}


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------

def get_template(key: str) -> dict:
    """The stored copy if an admin saved one, else the default."""
    from app.models.outreach_campaign import OutreachTemplate
    if key not in DEFAULT_TEMPLATES:
        raise KeyError(key)
    row = OutreachTemplate.query.filter_by(template_key=key).first()
    d = DEFAULT_TEMPLATES[key]
    if row is None:
        return dict(d, template_key=key, is_default=True, updated_at=None, tokens=list(TOKENS[key]))
    return {'template_key': key, 'name': row.name or d['name'], 'subject': row.subject,
            'preview_text': row.preview_text or '', 'body': row.body, 'is_default': False,
            'updated_at': row.updated_at.isoformat() if row.updated_at else None, 'tokens': list(TOKENS[key])}


def save_template(key: str, subject: str, preview_text: str, body: str, admin_id=None) -> dict:
    from app.extensions import db
    from app.models.outreach_campaign import OutreachTemplate
    if key not in DEFAULT_TEMPLATES:
        raise KeyError(key)
    subject, body = (subject or '').strip(), (body or '').replace('\r\n', '\n').strip()
    if not subject or not body:
        raise ValueError('Subject and body are required.')
    link = {'nudge_verify': 'verify_url', 'nudge_wizard': 'continue_url', 'nudge_draft_bio': 'dashboard_url'}[key]
    if '{{%s}}' % link not in body:
        raise ValueError('The body must keep the {{%s}} link, or the reminder has nowhere to send them.' % link)
    row = OutreachTemplate.query.filter_by(template_key=key).first()
    if row is None:
        row = OutreachTemplate(template_key=key, is_drip=False, name=DEFAULT_TEMPLATES[key]['name'],
                               subject=subject[:300], body=body)
        db.session.add(row)
    row.subject, row.preview_text, row.body = subject[:300], (preview_text or '').strip()[:200] or None, body
    row.updated_by = admin_id
    db.session.commit()
    return get_template(key)


def reset_template(key: str) -> dict:
    from app.extensions import db
    from app.models.outreach_campaign import OutreachTemplate
    if key not in DEFAULT_TEMPLATES:
        raise KeyError(key)
    OutreachTemplate.query.filter_by(template_key=key).delete()
    db.session.commit()
    return get_template(key)


def _base():
    from app.services import outreach_campaign_service as ocs
    return ocs.BASE_URL


def _manual_roles() -> int:
    try:
        from app.services import bio_readiness
        return int(bio_readiness.setting('bio_ready_min_manual_roles'))
    except Exception:
        return 2


def sample_tokens(key: str) -> dict:
    b = _base()
    return {'first_name': 'Alex', 'verify_url': b + '/api/auth/verify/sample-link',
            'step_number': 2, 'step_name': 'Resume', 'continue_url': b + '/onboarding',
            'resume_url': b + '/resumes', 'career_url': b + '/settings/profile#career',
            'manual_roles': _manual_roles(), 'dashboard_url': b + '/dashboard'}


def _verify_url(user) -> str:
    """A fresh verification link (the signup link may have expired)."""
    from flask import url_for
    from app.extensions import db
    user.email_verify_token = secrets.token_urlsafe(32)
    user.email_verify_token_expires = datetime.utcnow() + timedelta(hours=VERIFY_LINK_HOURS)
    db.session.commit()
    try:
        return _base() + url_for('auth.verify_email', token=user.email_verify_token)
    except RuntimeError:                      # no app/request context for url_for
        return _base() + '/api/auth/verify/' + user.email_verify_token


def tokens_for(user, stage: dict) -> dict:
    b = _base()
    first = ((user.full_name or '').strip().split() or ['there'])[0]
    t = {'first_name': first, 'dashboard_url': b + '/dashboard'}
    if stage['key'] == 'unverified':
        t['verify_url'] = _verify_url(user)
    elif stage['key'] == 'wizard':
        t.update(step_number=stage['step'], step_name=STEP_NAMES[stage['step']], continue_url=b + '/onboarding')
    elif stage['key'] == 'draft_bio':
        t.update(resume_url=b + '/resumes', career_url=b + '/settings/profile#career', manual_roles=_manual_roles())
    return t


# ---------------------------------------------------------------------------
# Who is due
# ---------------------------------------------------------------------------

def _history(user_ids) -> dict:
    """{(user_id, template_key): [sent_at, ...]} for sent reminders."""
    from app.models.outreach_campaign import OutreachSend
    out = {}
    if not user_ids:
        return out
    rows = (OutreachSend.query.filter(OutreachSend.kind == KIND, OutreachSend.status == OutreachSend.STATUS_SENT,
                                      OutreachSend.user_id.in_(list(user_ids)))
            .order_by(OutreachSend.sent_at).all())
    for r in rows:
        out.setdefault((r.user_id, r.template_key), []).append(r.sent_at)
    return out


def due_reminder(stage: dict, sent: list, cfg: dict, now: datetime):
    """The reminder number (1-based) due now for a member in this stage, or None.
    Reminder k is due once the stage is days[k-1] days old, and at least the gap
    between days[k-2] and days[k-1] after the previous reminder, so a member who
    stalled long ago still gets them spaced out rather than all at once."""
    if stage['key'] not in TEMPLATE_FOR or stage.get('since') is None:
        return None
    days, k = cfg['days'], len(sent)
    if k >= len(days):
        return None
    since = stage['since']
    if since < now - timedelta(days=cfg['max_age_days']):
        return None
    if now < since + timedelta(days=days[k]):
        return None
    if k and sent[-1] and now < sent[-1] + timedelta(days=days[k] - days[k - 1]):
        return None
    return k + 1


def plan(now: datetime = None) -> dict:
    """Stage counts and who is due a reminder now: {'counts', 'due': [...]}."""
    from app.models.outreach_email import EmailSuppression
    from app.models.user import User
    cfg = config()
    now = now or datetime.utcnow()
    users = User.query.filter(User.deleted_at.is_(None)).all()
    stages = stages_for(users)
    counts = {k: 0 for k in STAGES}
    waiting = [u for u in users if stages[u.id]['key'] in TEMPLATE_FOR]
    for u in users:
        k = stages[u.id]['key']
        if k in counts:
            counts[k] += 1
    hist = _history([u.id for u in waiting])
    suppressed = {s.email for s in EmailSuppression.query.all()}
    due = []
    for u in waiting:
        st = stages[u.id]
        key = TEMPLATE_FOR[st['key']]
        email = (u.email or '').lower().strip()
        if not email or email in suppressed:
            continue
        n = due_reminder(st, hist.get((u.id, key), []), cfg, now)
        if n:
            due.append({'user_id': u.id, 'name': u.full_name or '', 'email': u.email, 'stage': st['key'],
                        'stage_label': st['label'], 'template_key': key, 'reminder': n, 'of': len(cfg['days'])})
    return {'counts': counts, 'due': due, 'config': cfg}


# ---------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------

def send_due(now: datetime = None, force: bool = False) -> dict:
    """Send every reminder due now. Called by the outreach scheduler (every 30 min)
    and by Admin -> Send due reminders now. Does nothing while switched off,
    unless force (admin's explicit click). Never raises."""
    from app.extensions import db
    from app.models.outreach_campaign import OutreachSend
    from app.models.user import User
    from app.services import outreach_campaign_service as ocs
    out = {'sent': 0, 'not_sent': 0, 'due': 0, 'skipped': None}
    try:
        cfg = config()
        if not cfg['enabled'] and not force:
            out['skipped'] = 'Setup reminders are off.'
            return out
        p = plan(now)
        out['due'] = len(p['due'])
        for d in p['due']:
            user = db.session.get(User, d['user_id'])
            if user is None:
                continue
            if ocs._recently_sent(user.id, within_hours=24):
                out['not_sent'] += 1            # tried again on the next run
                continue
            st = stage_of(user, *_profile_and_page(user.id))
            if st['key'] != d['stage']:
                continue                          # moved on since the plan was made
            tpl = get_template(d['template_key'])
            tokens = tokens_for(user, st)
            send = OutreachSend(user_id=user.id, kind=KIND, template_key=d['template_key'],
                                step_number=d['reminder'],
                                subject=ocs.render_tokens(tpl['subject'], tokens)[:300],
                                preview_text=ocs.render_tokens(tpl['preview_text'] or '', tokens)[:200],
                                body_snapshot=ocs.render_tokens(tpl['body'], tokens),
                                to_email=(user.email or '').lower().strip(), status=OutreachSend.STATUS_QUEUED)
            db.session.add(send)
            db.session.commit()
            result = ocs._dispatch_send(send)
            if result.get('status') == 'sent':
                out['sent'] += 1
            else:
                out['not_sent'] += 1
                if send.status != OutreachSend.STATUS_SENT:
                    # Never left queued for later: by then the member may have moved on.
                    if send.status in OutreachSend.PENDING_STATUSES:
                        send.status = OutreachSend.STATUS_SKIPPED
                    db.session.commit()
                if result.get('reason') == 'no_business_address':
                    out['skipped'] = 'Set the postal address in Admin -> Outreach settings first.'
                    break
        if out['sent'] or out['not_sent']:
            logger.info('Setup reminders: %s', out)
    except Exception as exc:
        try:
            db.session.rollback()
        except Exception:
            pass
        logger.error('Setup reminders failed: %s', exc, exc_info=True)
        out['error'] = str(exc)[:200]
    return out


def _profile_and_page(user_id):
    from app.models.bio_page import BioPage
    from app.models.profile import UserProfile
    return (UserProfile.query.filter_by(user_id=user_id).first(),
            BioPage.query.filter_by(user_id=user_id).first())


def send_test(key: str, to_email: str, subject: str, preview_text: str, body: str) -> dict:
    """A copy with sample values to the admin. Not logged as a reminder."""
    from app.services import outreach_campaign_service as ocs
    t = sample_tokens(key)
    return ocs.send_test_email(to_email, ocs.render_tokens(subject, t), ocs.render_tokens(body, t),
                               ocs.render_tokens(preview_text or '', t))


def preview(key: str, subject: str, preview_text: str, body: str) -> dict:
    from app.services import outreach_campaign_service as ocs
    t = sample_tokens(key)
    to = 'alex@example.com'
    return {'subject': ocs.render_tokens(subject, t),
            'html': ocs.render_email_html(ocs.render_tokens(body, t), ocs.unsubscribe_url_for(to),
                                          preheader=ocs.render_tokens(preview_text or '', t))}
