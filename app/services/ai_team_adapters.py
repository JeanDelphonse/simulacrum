"""SimiSI wiring for the AI team module (ai_team/, admin page /admin/ai-team).

The module never touches SimiSI tables itself. Everything it reads or does goes
through SimiSIAdapters below, plus the two helpers it is registered with:
admin_required and current_admin_name. register(app) is called once per app by
create_app().

Privacy: the data methods return user IDs and dates or counts only. Names,
email addresses, resume text, simulation contents and coaching notes never
leave this file. Email addresses are read only to drop test accounts.

Who is counted (both rules apply to every data method):
  * People only. Admins (users.is_admin), staff (a user linked to an SME login,
    simi_smes.auth_user_id), deleted accounts (users.deleted_at) and test
    accounts are left out. A test account is one on a test-inbox domain
    (TEST_INBOX_DOMAINS, the list utils/validators.py blocks at sign-up and
    sql/tools/delete_test_inbox_accounts.sql deletes); SimiSI has no test flag.
  * Paid means cleared and not refunded: a simulation with a Stripe charge
    (stripe_charge_id), an amount above zero, and a status of processing,
    streaming or complete. Pending (unpaid), error and refunded simulations are
    left out, and so are free ones: comps, organization credits and 100%
    discounts all record amount_charged_cents = 0 and no charge.
    LIMIT: a refund of a simulation that finished is not recorded in the
    database (the charge.refunded webhook only marks one that had failed), so
    such a refund is still counted as paid. Stripe is the only full record.

Fields with no source are returned blank (None) and the reports show them as
not available: signups.visitors and spend; users.zones, workshop_invited,
workshop_completed and nps; customers.first_result.
"""
from __future__ import annotations

import logging
from datetime import date, datetime
from functools import wraps

from ai_team.adapters import Adapters

logger = logging.getLogger(__name__)

TEST_INBOX_DOMAINS = (
    'mailosaur.net', 'mailosaur.io', 'mailslurp.com', 'mailslurp.net', 'mailslurp.biz',
    'testmail.app', 'mailtrap.io', 'inbucket.org',
)

# A simulation the member actually started: paid, comped or credit-funded.
STARTED = ('processing', 'streaming', 'complete')

# Signup channel, first match wins. An organization or employer seat is how the
# person was provisioned, so it beats a partner link or a member's invitation.
CH_ORG, CH_PARTNER, CH_INVITE, CH_NONE = 'organization', 'partner', 'member invite', 'untracked'


class RecipientOptedOut(Exception):
    """The address is on the opt-out list (email_suppressions)."""


class NoPostalAddress(Exception):
    """Admin -> Outreach has no postal address, which every campaign email must carry."""


class AlreadyDone(Exception):
    """This draft's action already ran once. It is never repeated."""


# ── Access ──────────────────────────────────────────────────────────────────

def admin_required(f):
    """Signed-out visitors go to the login page; signed-in non-admins get 403.
    The same rule every Admin page view uses (login_required + is_admin)."""
    from flask import abort
    from flask_login import current_user, login_required

    @wraps(f)
    @login_required
    def decorated(*args, **kwargs):
        if not current_user.is_admin:
            abort(403)
        return f(*args, **kwargs)
    return decorated


def current_admin_name() -> str:
    from flask_login import current_user
    name = (getattr(current_user, 'full_name', '') or '').strip()
    return name or 'Admin %s' % current_user.id


# ── Helpers ─────────────────────────────────────────────────────────────────

def _day(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)[:10]


def _monday(d: date) -> date:
    return date.fromordinal(d.toordinal() - d.weekday())


def _is_test_email(email) -> bool:
    domain = (email or '').rsplit('@', 1)[-1].strip().lower()
    return any(domain == b or domain.endswith('.' + b) for b in TEST_INBOX_DOMAINS)


def _people():
    """{user_id: created_at} for every counted person (see the module docstring)."""
    from app.extensions import db
    from app.models.user import User
    from app.models.sme import SimiSME
    staff = {r[0] for r in db.session.query(SimiSME.auth_user_id)
             .filter(SimiSME.auth_user_id.isnot(None)).all()}
    rows = (db.session.query(User.id, User.email, User.created_at)
            .filter(User.is_admin.is_(False), User.deleted_at.is_(None)).all())
    return {uid: created for uid, email, created in rows
            if uid not in staff and not _is_test_email(email)}


def _first_by_user(rows):
    out = {}
    for uid, when in rows:
        if when is not None and (uid not in out or when < out[uid]):
            out[uid] = when
    return out


def _activated():
    """{user_id: first started simulation's created_at}. "Activated" means the
    user reached a first simulation. created_at is the only simulation date
    SimiSI keeps (there is no started or completed time)."""
    from app.extensions import db
    from app.models.simulation import Simulation
    return dict(db.session.query(Simulation.user_id, db.func.min(Simulation.created_at))
                .filter(Simulation.status.in_(STARTED)).group_by(Simulation.user_id).all())


def _paid_filter(Simulation):
    return (Simulation.stripe_charge_id.isnot(None), Simulation.stripe_charge_id != '',
            Simulation.amount_charged_cents > 0, Simulation.status.in_(STARTED))


def _channels():
    """{user_id: channel} for users with a recorded source; the rest are untracked."""
    from app.extensions import db
    from app.models.partner import ReferralSignup
    from app.models.contact_invite import ContactInvite
    from app.models.corporate import CorporateEmployee
    from app.models.transition import TransitionSeat
    out = {}
    for uid, in db.session.query(ContactInvite.joined_user_id).filter(ContactInvite.joined_user_id.isnot(None)):
        out[uid] = CH_INVITE
    for uid, in db.session.query(ReferralSignup.referred_user_id):
        out[uid] = CH_PARTNER
    for uid, in db.session.query(CorporateEmployee.user_id).filter(CorporateEmployee.user_id.isnot(None)):
        out[uid] = CH_ORG
    for uid, in db.session.query(TransitionSeat.user_id).filter(TransitionSeat.user_id.isnot(None)):
        out[uid] = CH_ORG
    return out


def _cohorts():
    """{user_id: cohort id}: an employer transition cohort, or an organization of
    type 'cohort'. IDs only; other members have no cohort."""
    from app.extensions import db
    from app.models.corporate import CorporateAccount, CorporateEmployee
    from app.models.transition import TransitionSeat
    out = {}
    for uid, org_id in (db.session.query(CorporateEmployee.user_id, CorporateEmployee.org_id)
                        .join(CorporateAccount, CorporateAccount.id == CorporateEmployee.org_id)
                        .filter(CorporateEmployee.user_id.isnot(None),
                                CorporateAccount.org_type == CorporateAccount.ORG_COHORT)):
        out[uid] = 'org-%s' % org_id
    for uid, cohort_id in (db.session.query(TransitionSeat.user_id, TransitionSeat.cohort_id)
                           .filter(TransitionSeat.user_id.isnot(None))):
        out[uid] = 'transition-%s' % cohort_id
    return out


# ── Adapters ────────────────────────────────────────────────────────────────

class SimiSIAdapters(Adapters):
    """Read-only data for the reports, plus the two approved actions."""

    def __init__(self, team=None):
        self.team = team   # set by register(); the actions keep their run-once claim in its records

    # --- Data ---

    def signups(self):
        """One row per Monday-start week and channel. activated counts the people
        who signed up that week and have since reached a first simulation."""
        people, activated, channels = _people(), _activated(), _channels()
        groups = {}
        for uid, created in people.items():
            if created is None:
                continue
            key = (_monday(created.date()), channels.get(uid, CH_NONE))
            g = groups.setdefault(key, [0, 0])
            g[0] += 1
            g[1] += 1 if uid in activated else 0
        return [{'week_start': wk.isoformat(), 'channel': ch, 'visitors': None,
                 'signups': n, 'activated': a, 'spend': None}
                for (wk, ch), (n, a) in sorted(groups.items())]

    def users(self):
        from app.extensions import db
        from app.models.audit_log import AuditLog
        from app.models.bio_page import BioPage
        from app.models.resume import Resume
        people = _people()
        cohorts, activated = _cohorts(), _activated()
        # A deleted resume leaves no resumes row, but the upload stays in the audit log.
        resume = _first_by_user(
            list(db.session.query(Resume.user_id, Resume.created_at))
            + list(db.session.query(AuditLog.user_id, AuditLog.created_at)
                   .filter(AuditLog.action == 'resume_uploaded', AuditLog.user_id.isnot(None))))
        bio = _first_by_user(db.session.query(BioPage.user_id, BioPage.published_at)
                             .filter(BioPage.published_at.isnot(None)))
        return [{'user_id': uid, 'cohort': cohorts.get(uid), 'signup': _day(created),
                 'resume': _day(resume.get(uid)), 'zones': None, 'bio': _day(bio.get(uid)),
                 'simulation': _day(activated.get(uid)), 'workshop_invited': None,
                 'workshop_completed': None, 'nps': None}
                for uid, created in sorted(people.items(), key=lambda kv: (kv[1] or datetime.min, kv[0]))]

    def customers(self):
        from app.extensions import db
        from app.models.outreach_campaign import OutreachSend
        from app.models.simulation import Simulation
        from app.models.sme import SmeMeetingRequest, SmeScheduledMeeting
        from app.models.transition import CoachingSession, TransitionSeat
        people, activated = _people(), _activated()

        paid = {}
        for uid, first, n in (db.session.query(Simulation.user_id, db.func.min(Simulation.created_at),
                                               db.func.count(Simulation.id))
                              .filter(*_paid_filter(Simulation)).group_by(Simulation.user_id)):
            paid[uid] = (first, n)

        zones = {}
        for uid, zone in (db.session.query(Simulation.user_id, Simulation.expertise_zone)
                          .filter(Simulation.status.in_(STARTED), Simulation.expertise_zone.isnot(None))):
            z = ' '.join(zone.lower().split())
            if z:
                zones.setdefault(uid, set()).add(z)

        coaching = dict(db.session.query(TransitionSeat.user_id, db.func.count(CoachingSession.id))
                        .join(TransitionSeat, TransitionSeat.id == CoachingSession.seat_id)
                        .filter(CoachingSession.status == CoachingSession.HELD,
                                TransitionSeat.user_id.isnot(None))
                        .group_by(TransitionSeat.user_id).all())

        # Last time SimiSI reached the person: a sent campaign email, an SME's
        # meeting request, or a held (not cancelled, not future) SME meeting.
        now = datetime.utcnow()
        last = {}
        for rows in (
            db.session.query(OutreachSend.user_id, db.func.max(OutreachSend.sent_at))
              .filter(OutreachSend.status == OutreachSend.STATUS_SENT).group_by(OutreachSend.user_id),
            db.session.query(SmeMeetingRequest.user_id, db.func.max(SmeMeetingRequest.created_at))
              .group_by(SmeMeetingRequest.user_id),
            db.session.query(SmeScheduledMeeting.user_id, db.func.max(SmeScheduledMeeting.scheduled_time))
              .filter(SmeScheduledMeeting.cancelled_at.is_(None), SmeScheduledMeeting.scheduled_time <= now)
              .group_by(SmeScheduledMeeting.user_id),
        ):
            for uid, when in rows:
                if when is not None and (uid not in last or when > last[uid]):
                    last[uid] = when

        return [{'user_id': uid, 'signup': _day(created), 'activated': _day(activated.get(uid)),
                 'first_paid': _day(paid.get(uid, (None, 0))[0]),
                 'paid_simulations': paid.get(uid, (None, 0))[1],
                 'zones_simulated': len(zones.get(uid, ())),
                 'coaching_sessions': coaching.get(uid, 0),
                 'first_result': None, 'last_contact': _day(last.get(uid))}
                for uid, created in sorted(people.items(), key=lambda kv: (kv[1] or datetime.min, kv[0]))]

    # --- Actions (run only after an admin approves one exact draft version) ---

    def _claim(self, action, key, data):
        """Write a run-once claim before acting. A second call with the same draft
        ID hits the unique (kind, rkey) key and stops, so nothing goes out twice."""
        from sqlalchemy.exc import IntegrityError
        from app.extensions import db
        m = self.team.m
        db.session.add(m.Record(kind='action_log', rkey='%s:%s' % (action, key),
                                data=dict(data, state='started', at=_day(datetime.utcnow())),
                                updated_by='ai team'))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            raise AlreadyDone('This draft was already %s once' % ('sent' if action == 'email' else 'published'))

    def _settle(self, action, key, **data):
        from app.extensions import db
        row = self.team.m.Record.query.filter_by(kind='action_log', rkey='%s:%s' % (action, key)).first()
        if row:
            row.data = dict(row.data or {}, **data)
            db.session.commit()

    def send_email(self, to, subject, body, idempotency_key):
        """One approved message to one person, through the site mailer, with the
        same opt-out check, postal address and unsubscribe link as Outreach."""
        from app.services import email_service, sender_identity
        from app.services import outreach_campaign_service as ocs
        to = (to or '').strip().lower()
        if ocs.is_suppressed(to):
            raise RecipientOptedOut('%s is on the opt-out list' % to)
        address = sender_identity.business_address()
        if not address:
            raise NoPostalAddress('Set the postal address in Admin -> Outreach first')
        self._claim('email', idempotency_key, {'to_domain': to.rsplit('@', 1)[-1]})
        trail = {'suppression': 'clear', 'postal_address_set': True, 'cap_check': 'not_applied'}
        try:
            unsub = ocs.unsubscribe_url_for(to)
            plain = '%s\n\n--\n%s\nUnsubscribe: %s' % (body.strip(), address, unsub)
            email_service._send(subject, [to], plain, ocs.render_email_html(body, unsub))
        except Exception as exc:
            self._settle('email', idempotency_key, state='failed', error=type(exc).__name__)
            sender_identity.record_send('ai_team_email', {'status': 'error', 'reason': type(exc).__name__},
                                        trail, resource_id=idempotency_key)
            raise
        self._settle('email', idempotency_key, state='sent')
        sender_identity.record_send('ai_team_email', {'status': 'sent'}, trail, resource_id=idempotency_key)
        return 'Sent to %s.' % to

    def publish_article(self, title, markdown, approved_by, idempotency_key):
        """Create the article as a Journal draft, credited to the approving admin.
        The Journal has a draft state, so nothing goes live from here."""
        from flask_login import current_user
        from app.extensions import db
        from app.models.blog import BlogPost
        from app.services import blog_service as svc
        title = ' '.join((title or '').split())
        error = svc.validate_post(title, markdown)
        if error:
            raise ValueError(error)
        self._claim('article', idempotency_key, {'title': title[:120]})
        try:
            post = BlogPost(author_user_id=current_user.id, slug=svc.make_slug(title),
                            status=BlogPost.STATUS_DRAFT)
            svc.apply_body(post, title, markdown)
            db.session.add(post)
            db.session.commit()
        except Exception as exc:
            db.session.rollback()
            self._settle('article', idempotency_key, state='failed', error=type(exc).__name__)
            raise
        self._settle('article', idempotency_key, state='drafted', post_id=post.id)
        return ('Saved to the Journal as a draft credited to %s (post %s). It is not live: '
                'open it in the Journal and publish it there.' % (approved_by, post.id))


def register(app):
    """Attach the AI team to this app. Called once per app from create_app()."""
    from ai_team import AITeam
    from app.extensions import db
    from utils.id_gen import generate_pk
    app.config.setdefault('AI_TEAM_BASE', 'admin/ai_team_base.html')
    adapters = SimiSIAdapters()
    team = AITeam(app, db, generate_pk, admin_required, current_admin_name, adapters)
    adapters.team = team
    return team
