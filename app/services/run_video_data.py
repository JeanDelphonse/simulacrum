"""Run Videos: read one finished cycle into a PII-free record (RUN_VIDEOS_PLAN.md section 1).

Read only. Nothing here writes, and nothing changes the orchestrator, the cycle
engine or the value math.

    record, forbidden = collect(sim, cycle)

``record`` follows docs/World/sample_cycle.json, with counts instead of people:
contacts appear only as an industry tally. ``forbidden`` lists the contact
names, emails, companies and phone numbers seen while reading; the script
builder refuses any script that contains one of them. ``forbidden`` is never
stored.

The query count is fixed (it does not grow with the number of agents, emails
or contacts).
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime

# Queue statuses
_DISPATCHED = ('dispatched', 'complete', 'failed')
_TERMINAL = ('complete', 'failed', 'rejected', 'escalated')
_INDUSTRY_OK = re.compile(r"[^a-z0-9 &/\-']+")
INDUSTRY_MAX = 40


def _iso(dt):
    return dt.replace(microsecond=0).isoformat() if dt else None


def _clean_industry(text) -> str:
    v = _INDUSTRY_OK.sub(' ', str(text or '').lower())
    v = ' '.join(v.split())
    return v[:INDUSTRY_MAX].strip()


def _first_name(user, profile) -> str:
    name = (getattr(profile, 'display_name', None) or '').strip() or (getattr(user, 'full_name', None) or '').strip()
    return name.split()[0] if name else ''


def _initials(user, profile) -> str:
    name = (getattr(profile, 'display_name', None) or '').strip() or (getattr(user, 'full_name', None) or '').strip()
    parts = [p for p in name.split() if p]
    if len(parts) >= 2:
        return (parts[0][0] + parts[-1][0]).upper()
    return parts[0][0].upper() if parts else '?'


PHOTO_CHOICES = ('profile', 'bio', 'initials')


def bio_photo(user_id) -> str | None:
    """The photo on the member's bio page (its hero image), if they set one."""
    from app.models.bio_page import BioPage
    bp = BioPage.query.filter_by(user_id=user_id).first() if user_id else None
    path = ((bp.sections.get('hero') or {}).get('hero_image_url') or '').strip() if bp else ''
    return path or None


def member_photo(user, profile) -> str | None:
    """The photo the member chose for their videos (Settings > Video Overviews):
    their profile photo (default), their bio page photo, or none (initials)."""
    choice = (getattr(user, 'run_video_photo', None) or 'profile') if user is not None else 'profile'
    if choice == 'initials':
        return None
    if choice == 'bio':
        return bio_photo(getattr(user, 'id', None)) or (getattr(profile, 'avatar_path', None) or '').strip() or None
    return (getattr(profile, 'avatar_path', None) or '').strip() or None


def member_record(user, profile) -> dict:
    voice_on = bool(user is not None and user.elevenlabs_voice_id and user.voice_consent_accepted_at
                    and getattr(user, 'run_video_voice_opt_in_at', None))
    avatar = member_photo(user, profile)
    return {
        'first_name': _first_name(user, profile),
        'initials': _initials(user, profile),
        'avatar_path': avatar,
        'photo': bool(avatar),
        'voice_on': voice_on,
    }


def settled(cycle, queue_items, settle_minutes: int, now=None) -> bool:
    """A cycle is ready for a script once it finished and either every
    dispatched item reached a terminal status or the settle time passed."""
    if not cycle.cycle_completed_at:
        return False
    now = now or datetime.utcnow()
    if all(q.status in _TERMINAL for q in queue_items if q.dispatched_at or q.status in _DISPATCHED):
        return True
    return (now - cycle.cycle_completed_at).total_seconds() >= settle_minutes * 60


def collect(sim, cycle):
    """(record, forbidden) for one cycle of one simulation."""
    from app.extensions import db
    from app.models.action_step import ActionStep
    from app.models.agent_plan import ActionApproval, AgentPlan, PlanStep
    from app.models.artifact import ArtifactVersion
    from app.models.contact import Contact, ContactActivity
    from app.models.layer6 import Layer6ActionQueue, Layer6ExecutionLog
    from app.models.observability import AgentRun
    from app.models.outreach_email import EmailLog
    from app.models.profile import UserProfile
    from app.models.user import User
    from app.services.agent_registry import get_agent_meta

    user = db.session.get(User, sim.user_id)
    profile = UserProfile.query.filter_by(user_id=sim.user_id).first()

    queue = (Layer6ActionQueue.query.filter_by(cycle_id=cycle.id)
             .order_by(Layer6ActionQueue.created_at, Layer6ActionQueue.id).all())
    shown = [q for q in queue if q.dispatched_at or q.status in _DISPATCHED or q.status == 'escalated']
    queue_ids = [q.id for q in shown]
    aa_ids = [q.agent_action_id for q in shown if q.agent_action_id]
    by_aa = {q.agent_action_id: q for q in shown if q.agent_action_id}

    # Artifacts, projected value (ordering only)
    with_artifact = set()
    value = {}
    if aa_ids:
        with_artifact = {r.action_id for r in ArtifactVersion.query.filter(
            ArtifactVersion.action_id.in_(aa_ids), ArtifactVersion.is_current == True,   # noqa: E712
        ).with_entities(ArtifactVersion.action_id).all()}
        for r in (AgentRun.query.filter(AgentRun.action_id.in_(aa_ids))
                  .with_entities(AgentRun.action_id, AgentRun.projected_value).all()):
            if r.projected_value is not None:
                value[r.action_id] = max(value.get(r.action_id, 0.0), float(r.projected_value))

    # Emails: sent by a dispatched agent, or by an executed follow-up step of one
    step_parent = {}
    if queue_ids:
        for s in (ActionStep.query.filter(ActionStep.parent_action_id.in_(queue_ids),
                                          ActionStep.status == ActionStep.STATUS_EXECUTED)
                  .with_entities(ActionStep.id, ActionStep.parent_action_id).all()):
            step_parent[s.id] = s.parent_action_id
    filters = []
    if aa_ids:
        filters.append(EmailLog.action_id.in_(aa_ids))
    if step_parent:
        filters.append(EmailLog.step_id.in_(list(step_parent)))
    emails = []
    if filters:
        emails = (EmailLog.query.filter(db.or_(*filters))
                  .with_entities(EmailLog.id, EmailLog.action_id, EmailLog.step_id, EmailLog.contact_id,
                                 EmailLog.sent_at, EmailLog.opened_at, EmailLog.replied_at, EmailLog.bounced_at)
                  .all())
    qid_by_aa = {q.agent_action_id: q.id for q in shown if q.agent_action_id}

    def email_queue_id(e):
        if e.action_id and e.action_id in qid_by_aa:
            return qid_by_aa[e.action_id]
        return step_parent.get(e.step_id)

    # Approvals: plan steps of this cycle's agents, plus escalations the member approved
    approved_aa = set()
    approved = rejected = 0
    pending_by_aa = Counter()
    if aa_ids:
        plans = AgentPlan.query.filter(AgentPlan.action_id.in_(aa_ids)).with_entities(
            AgentPlan.id, AgentPlan.action_id).all()
        plan_aa = {p.id: p.action_id for p in plans}
        if plan_aa:
            steps = PlanStep.query.filter(PlanStep.plan_id.in_(list(plan_aa))).with_entities(
                PlanStep.id, PlanStep.plan_id, PlanStep.approval_status).all()
            step_aa = {s.id: plan_aa[s.plan_id] for s in steps}
            for s in steps:
                if s.approval_status == PlanStep.APPROVAL_PENDING:
                    pending_by_aa[plan_aa[s.plan_id]] += 1
            if step_aa:
                for a in (ActionApproval.query.filter(ActionApproval.target_type == 'plan_step',
                                                      ActionApproval.target_id.in_(list(step_aa)))
                          .with_entities(ActionApproval.target_id, ActionApproval.decision).all()):
                    if a.decision == 'approve':
                        approved += 1
                        approved_aa.add(step_aa[a.target_id])
                    elif a.decision == 'reject':
                        rejected += 1
    qid_to_aa = {q.id: q.agent_action_id for q in shown}
    for ev in (Layer6ExecutionLog.query.filter_by(cycle_id=cycle.id, actor=Layer6ExecutionLog.ACTOR_USER)
               .filter(Layer6ExecutionLog.event_type.in_((Layer6ExecutionLog.EVENT_APPROVED,
                                                          Layer6ExecutionLog.EVENT_REJECTED)))
               .with_entities(Layer6ExecutionLog.action_id, Layer6ExecutionLog.event_type).all()):
        if ev.event_type == Layer6ExecutionLog.EVENT_APPROVED:
            approved += 1
            if qid_to_aa.get(ev.action_id):
                approved_aa.add(qid_to_aa[ev.action_id])
        else:
            rejected += 1

    # Contacts: those added this cycle, and those emailed or booked (for the guard only)
    emailed_contacts = {e.contact_id for e in emails if e.contact_id}
    booking_filters = []
    if aa_ids:
        booking_filters.append(ContactActivity.action_id.in_(aa_ids))
    if emailed_contacts:
        booking_filters.append(ContactActivity.contact_id.in_(list(emailed_contacts)))
    bookings = []
    if booking_filters:
        bookings = (ContactActivity.query
                    .filter(ContactActivity.activity_type == 'call_booked',
                            ContactActivity.activity_date >= cycle.cycle_started_at,
                            db.or_(ContactActivity.simulation_id == sim.id, ContactActivity.simulation_id.is_(None)),
                            db.or_(*booking_filters))
                    .with_entities(ContactActivity.contact_id, ContactActivity.action_id,
                                   ContactActivity.activity_date)
                    .order_by(ContactActivity.activity_date).all())
    guard_ids = emailed_contacts | {b.contact_id for b in bookings if b.contact_id}
    contact_filter = [Contact.source_cycle_id == cycle.id]
    if guard_ids:
        contact_filter.append(Contact.id.in_(list(guard_ids)))
    contacts = Contact.query.filter(Contact.user_id == sim.user_id, db.or_(*contact_filter)).all()
    added = [c for c in contacts if c.source_cycle_id == cycle.id]

    forbidden = set()
    for c in contacts:
        for v in (c.display_name, c.last_name if len(c.last_name or '') >= 3 else None, c.email,
                  c.company_name, c.phone, c.linkedin_url):
            v = (v or '').strip()
            if len(v) >= 3:
                forbidden.add(v)

    industries = Counter(_clean_industry(c.industry) for c in added if _clean_industry(c.industry))
    added_by_aa = Counter(c.source_action_id for c in added if c.source_action_id)

    # Per-agent facts
    per_q = {q.id: Counter() for q in shown}
    for e in emails:
        qid = email_queue_id(e)
        if qid not in per_q:
            continue
        per_q[qid]['emails_sent'] += 1
        if e.opened_at:
            per_q[qid]['opened'] += 1
        if e.replied_at:
            per_q[qid]['replies'] += 1
        if e.bounced_at:
            per_q[qid]['bounced'] += 1

    agents = []
    for q in shown:
        meta = get_agent_meta(q.action_type) or {}
        f = per_q[q.id]
        agents.append({
            'queue_id': q.id,
            'action_type': q.action_type,
            'label': meta.get('label') or q.action_type.replace('_', ' ').title(),
            'layer': int(meta.get('layer') or q.source_layer or 0),
            'status': q.status,
            'dispatched': bool(q.dispatched_at or q.status in _DISPATCHED),
            'projected_value': round(value.get(q.agent_action_id, 0.0), 4),
            'facts': {
                'contacts_added': int(added_by_aa.get(q.agent_action_id, 0)) if q.agent_action_id else 0,
                'emails_sent': int(f['emails_sent']),
                'opened': int(f['opened']),
                'replies': int(f['replies']),
                'bounced': int(f['bounced']),
                'pending_approvals': int(pending_by_aa.get(q.agent_action_id, 0)) if q.agent_action_id else 0,
                'has_artifact': q.agent_action_id in with_artifact,
                'approved': q.agent_action_id in approved_aa,
            },
        })

    sent = len(emails)
    covered = sum(1 for e in emails
                  if (e.action_id in approved_aa)
                  or (qid_to_aa.get(step_parent.get(e.step_id)) in approved_aa))
    record = {
        'member': member_record(user, profile),
        'simulation': {'id': sim.id, 'expertise_zone': (sim.expertise_zone or '').strip()},
        'cycle': {
            'id': cycle.id,
            'number': int(cycle.cycle_number or 0),
            'phase': cycle.phase or '',
            'started_at': _iso(cycle.cycle_started_at),
            'completed_at': _iso(cycle.cycle_completed_at),
            'reasoning': (cycle.orchestrator_reasoning or '').strip(),
        },
        'agents': agents,
        'dispatched': sum(1 for a in agents if a['dispatched']),
        'approvals': {'approved': approved, 'rejected': rejected},
        'emails': {
            'sent': sent,
            'opened': sum(1 for e in emails if e.opened_at),
            'replied': sum(1 for e in emails if e.replied_at),
            'bounced': sum(1 for e in emails if e.bounced_at),
            'approved_sends': covered,
        },
        'contacts': {
            'added': len(added),
            'industries': dict(sorted(industries.items(), key=lambda kv: (-kv[1], kv[0]))),
        },
        'bookings': [{'type': 'call', 'when': _iso(b.activity_date)} for b in bookings],
        'pending': sum(pending_by_aa.values()),
    }
    return record, sorted(forbidden)


def cycle_record(sim, cycle) -> dict:
    return collect(sim, cycle)[0]


def world_record(sim) -> dict:
    """The parts of the World read model the script uses: active agents, the
    agent count and the orchestrator's suggestion (current state)."""
    from app.services.world_service import build_world
    world = build_world(sim)
    nodes = world.get('nodes') or []
    sug = world.get('suggestion')
    return {
        'active': [{'action_type': n['action_type'], 'label': n['label'], 'layer': n['layer']}
                   for n in nodes if n.get('active')],
        'total': len(nodes),
        'suggestion': ({'action_type': sug['action_type'], 'label': sug['label'], 'reason': sug['reason']}
                       if sug else None),
    }
