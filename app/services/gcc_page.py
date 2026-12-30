"""Growth Command Center v2 view models (GCC_V2_PLAN.md).

One builder per tab plus the shared header. They read stored records only (no model call)
and return plain data, so templates hold no queries. The counts every tab shows (agents on
per layer, what is done, what needs the member) come from one function each, so the header
badge, Today, the Agents table and the Map can never disagree.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

TABS = ('today', 'activity', 'results', 'agents', 'videos')
AGENT_VIEWS = ('table', 'map', 'how')
TAB_LABELS = {'today': 'Today', 'activity': 'Activity', 'results': 'Results', 'agents': 'Agents',
              'videos': 'Videos'}
VIEW_LABELS = {'table': 'Table', 'map': 'Map', 'how': 'How Simi runs'}

PHASE_WORDS = {'explore': 'Exploring', 'transition': 'Shifting to focus', 'exploit': 'Focusing'}
# Same cadence table the Journey endpoint used for "next run".
_CADENCE_HOURS = {'daily': 24, 'every_3_days': 72, 'weekly': 168, 'every_12h': 12, 'every_48h': 48,
                  'every_72h': 72, 'every_168h': 168}

APPROVAL_ITEM_TYPES = {'social_post_approval', 'agent_approval_required'}

MOMENTUM_FIELDS = (
    # (layer, field, label, kind, help)
    (1, 'consulting_bookings_mo', 'Consulting calls booked this month', 'int', ''),
    (1, 'pipeline_value', 'Value of open proposals ($)', 'money', 'Proposals sent and not yet decided.'),
    (2, 'linkedin_connections', 'LinkedIn connections', 'int', ''),
    (3, 'course_enrollments', 'Course sign-ups', 'int', ''),
    (3, 'newsletter_subscribers', 'Newsletter subscribers', 'int', ''),
    (4, 'email_list_size', 'Email list size', 'int', ''),
    (4, 'funnel_opt_in_rate', 'Sign-up rate on your landing page (%)', 'pct',
     'Of the people who visit, how many join your list.'),
    (4, 'seo_organic_sessions', 'Organic search visits', 'int', 'Visits from search engines this month.'),
    (5, 'investment_balance', 'Invested so far ($)', 'money', ''),
)


# ---------------------------------------------------------------------------
# Redirects from the eight-tab GCC
# ---------------------------------------------------------------------------

def legacy_target(args) -> tuple | None:
    """(new query dict, fragment) when the request uses an old or missing tab, else None.
    Every other query parameter is kept."""
    tab = (args.get('tab') or '').strip()
    view = (args.get('view') or '').strip()
    keep = {k: v for k, v in args.items() if k not in ('tab', 'view')}
    if tab in TABS:
        return None
    frag = ''
    if tab in ('', 'journey'):
        new = {'tab': 'today'}
    elif tab in ('queue', 'escalations'):
        new, frag = {'tab': 'today'}, 'needs-you'
    elif tab == 'income':
        new = {'tab': 'results'}
    elif tab == 'momentum':
        new, frag = {'tab': 'results'}, 'signals'
    elif tab in ('cycle', 'visuals'):
        new = {'tab': 'activity'}
    elif tab == 'network':
        new = {'tab': 'agents', 'view': 'how' if view == 'list' else 'map'}
    else:
        new = {'tab': 'today'}
    new.update(keep)
    return new, frag


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def money(value) -> str:
    try:
        v = float(value or 0)
    except (TypeError, ValueError):
        v = 0.0
    return '${:,.0f}'.format(v)


def _settings() -> dict:
    from app.services import sim_page_config
    return sim_page_config.all_settings()


def _text(keys) -> dict:
    from app.services import legal_text
    return legal_text.bodies(keys)


def simulated(value_text: str, text: dict) -> dict:
    """A simulated money figure always travels with its label and note (hard rule 7)."""
    return {'text': value_text, 'label': text['gcc_simulated_label'], 'note': text['gcc_simulated_note']}


def _fmt_dt(dt) -> str:
    if not dt:
        return ''
    return '{d:%b} {d.day}, {d.year} · {h}:{d:%M} {ampm}'.format(
        d=dt, h=(dt.hour % 12) or 12, ampm='AM' if dt.hour < 12 else 'PM')


def _fmt_date(dt) -> str:
    return '{d:%b} {d.day}'.format(d=dt) if dt else ''


def _span_words(days: int) -> str:
    if days >= 14:
        w = days // 7
        return '%d weeks' % w
    return '%d days' % days


def _agent_meta() -> dict:
    from app.services.agent_registry import get_all_agents
    from app.services.manage_agents_page import display_name
    return {a['action_type']: {'name': display_name(a['label']), 'layer': a['layer']} for a in get_all_agents()}


def _name_for(action_type: str, meta: dict) -> str:
    from app.services.agent_registry import resolve_alias
    m = meta.get(resolve_alias(action_type))
    return m['name'] if m else action_type.replace('_', ' ').capitalize()


# ---------------------------------------------------------------------------
# Per-request context: what several builders need, read once
# ---------------------------------------------------------------------------

class _Ctx:
    def __init__(self, sim, user):
        from app.models.layer6 import Layer6Config, Layer6Cycle
        self.sim, self.user = sim, user
        self.config = Layer6Config.query.filter_by(simulation_id=sim.id).first()
        self.latest = Layer6Cycle.query.filter_by(simulation_id=sim.id).order_by(
            Layer6Cycle.cycle_number.desc()).first()
        self._world = None
        self._needs = None
        self._counts = None
        self._settings = None
        self._meta = None
        self._connections = None
        self._layer_ranges = None

    @property
    def connections(self) -> list:
        if self._connections is None:
            self._connections = connections(self.user.id)
        return self._connections

    @property
    def layer_ranges(self) -> dict:
        if self._layer_ranges is None:
            self._layer_ranges = layer_ranges(self.sim.id)
        return self._layer_ranges

    @property
    def settings(self) -> dict:
        if self._settings is None:
            self._settings = _settings()
        return self._settings

    @property
    def meta(self) -> dict:
        if self._meta is None:
            self._meta = _agent_meta()
        return self._meta

    @property
    def world(self) -> dict | None:
        if self._world is None:
            from app.services import world_service
            try:
                self._world = world_service.build_world(self.sim)
            except Exception:
                logger.exception('GCC: world model failed for %s', self.sim.id)
                self._world = {}
        return self._world or None


def context(sim, user) -> _Ctx:
    """One context per request and simulation."""
    try:
        from flask import g, has_request_context
        if has_request_context():
            cache = getattr(g, '_gcc_ctx', None)
            if cache is None:
                cache = g._gcc_ctx = {}
            if sim.id not in cache:
                cache[sim.id] = _Ctx(sim, user)
            return cache[sim.id]
    except Exception:
        pass
    return _Ctx(sim, user)


# ---------------------------------------------------------------------------
# Shared counts
# ---------------------------------------------------------------------------

def engine_counts(ctx: _Ctx) -> dict:
    """Agents on, done and waiting, per layer, from the World model (which reads the same
    selection Manage agents saves). Event-triggered agents are always on and, as on Manage
    agents, stay out of the counts. Used by the header, Today, the Agents table and the Map."""
    if ctx._counts is not None:
        return ctx._counts
    from app.services.agent_selector import TRIGGERED_AGENT_IDS
    from app.services.simulation_page import LAYER_ICONS
    world = ctx.world or {}
    layers = {l['layer']: l for l in world.get('layers', [])}
    per = {}
    for n in range(1, 6):
        meta = layers.get(n, {})
        per[n] = {'layer': n, 'name': meta.get('name', ''), 'icon': LAYER_ICONS.get(n, ''),
                  'unlocked': meta.get('unlocked', True),
                  'lock_condition': meta.get('lock_condition'), 'on': 0, 'done': 0, 'waiting': 0,
                  'auto': 0}
    active = []
    for node in world.get('nodes', []):
        if not node.get('active'):
            continue
        row = per[node['layer']]
        if node['action_type'] in TRIGGERED_AGENT_IDS:
            row['auto'] += 1
            continue
        active.append(node)
        row['on'] += 1
        if node.get('status') == 'complete':
            row['done'] += 1
        elif node.get('prerequisites') and not node.get('prerequisites_met'):
            row['waiting'] += 1
    ctx._counts = {'layers': [per[n] for n in range(1, 6)], 'on': len(active),
                   'done': sum(per[n]['done'] for n in per), 'active_nodes': active}
    return ctx._counts


def _actions_done_by_layer(sim_id: str) -> dict:
    from app.extensions import db
    from app.models.agent_action import AgentAction
    from sqlalchemy import func
    rows = db.session.query(AgentAction.layer_number, func.count(AgentAction.id)).filter_by(
        simulation_id=sim_id, status=AgentAction.STATUS_COMPLETE).group_by(AgentAction.layer_number).all()
    return {int(ln or 0): int(c) for ln, c in rows}


def needs_you(ctx: _Ctx, limit: int | None = None) -> dict:
    """What is waiting for the member: drafts to approve, decisions, expert suggestions.
    Informational action items are returned as updates and are not counted."""
    if ctx._needs is not None and limit is None:
        return ctx._needs
    from app.extensions import db
    from app.models.agent_action import AgentAction
    from app.models.agent_plan import AgentPlan, PlanStep
    from app.models.artifact_exec import ArtifactUnit
    from app.models.layer6 import ActionItem, Layer6ActionQueue
    sim, user = ctx.sim, ctx.user
    meta = ctx.meta
    drafts, decisions, expert, updates = [], [], [], []

    for step, plan in db.session.query(PlanStep, AgentPlan).join(
            AgentPlan, AgentPlan.id == PlanStep.plan_id).filter(
            AgentPlan.simulation_id == sim.id, AgentPlan.status != AgentPlan.STATUS_SUPERSEDED,
            PlanStep.approval_status == PlanStep.APPROVAL_PENDING).all():
        drafts.append({'kind': 'plan_step', 'id': step.id, 'agent': _name_for(plan.agent_key, meta),
                       'title': step.expected or step.method.replace('_', ' ').capitalize(),
                       'at': plan.created_at, 'action_id': plan.action_id})

    for artifact_id, n, at_type, first in db.session.query(
            ArtifactUnit.artifact_id, db.func.count(ArtifactUnit.id), AgentAction.action_type,
            db.func.min(AgentAction.created_at)).join(
            AgentAction, AgentAction.id == ArtifactUnit.artifact_id).filter(
            AgentAction.simulation_id == sim.id, ArtifactUnit.kind == ArtifactUnit.KIND_VARIANT,
            ArtifactUnit.status == ArtifactUnit.STATUS_DRAFT).group_by(
            ArtifactUnit.artifact_id, AgentAction.action_type).all():
        drafts.append({'kind': 'variants', 'id': artifact_id, 'agent': _name_for(at_type, meta),
                       'title': '%d draft%s ready to review' % (n, '' if n == 1 else 's'), 'count': int(n),
                       'at': first, 'action_id': artifact_id})

    for q in Layer6ActionQueue.query.filter_by(simulation_id=sim.id,
                                               status=Layer6ActionQueue.STATUS_ESCALATED).all():
        decisions.append({'kind': 'escalation', 'id': q.id, 'agent': _name_for(q.action_type, meta),
                          'title': q.escalation_reason or 'Needs your approval before it runs',
                          'layer': q.source_layer, 'at': q.created_at})

    for item in ActionItem.query.filter_by(simulation_id=sim.id, user_id=user.id,
                                           status=ActionItem.STATUS_ACTIVE).all():
        row = {'kind': 'item', 'id': item.id, 'item_type': item.item_type, 'title': item.title,
               'description': item.description, 'agent': '', 'layer': item.layer_number,
               'action_label': item.action_label, 'action_url': item.action_url,
               'dismissable': bool(item.is_dismissable), 'source_action_id': item.source_action_id,
               'at': item.created_at}
        if item.item_type in APPROVAL_ITEM_TYPES:
            drafts.append(row)
        elif item.urgency_tier in (ActionItem.TIER_CRITICAL, ActionItem.TIER_ACTION):
            decisions.append(row)
        else:
            row['is_update'] = True   # not 'update': Jinja would read dict.update
            updates.append(row)

    try:
        from app.services import sme_console_service as smc
        for rec in smc.pending_recommendations(user.id, simulation_id=sim.id):
            expert.append({'kind': 'rec', 'id': rec.id,
                           'title': rec.rationale, 'agent': rec.type.replace('_', ' ').capitalize(),
                           'one_click': rec.type in rec.ONE_CLICK_TYPES, 'at': rec.created_at})
    except Exception:
        logger.warning('GCC: SME recommendations unavailable', exc_info=True)

    def newest(rows):
        return sorted(rows, key=lambda r: r.get('at') or datetime.min, reverse=True)

    drafts, decisions, expert, updates = newest(drafts), newest(decisions), newest(expert), newest(updates)
    for rows in (drafts, decisions, expert, updates):
        for r in rows:
            r['when'] = _fmt_date(r.get('at'))
    counts = {'drafts': len(drafts), 'decisions': len(decisions), 'expert': len(expert)}
    out = {'counts': counts, 'total': sum(counts.values()), 'drafts': drafts, 'decisions': decisions,
           'expert': expert, 'updates': updates}
    if limit is None:
        ctx._needs = out
    return out


# ---------------------------------------------------------------------------
# Suggested next step
# ---------------------------------------------------------------------------

def _dismissed_suggestions(ctx: _Ctx) -> set:
    days = int(ctx.settings['gcc_suggest_snooze_days'])
    if days <= 0:
        return set()
    from app.models.audit_log import AuditLog
    since = datetime.utcnow() - timedelta(days=days)
    out = set()
    for row in AuditLog.query.filter(AuditLog.action == 'gcc_suggestion_dismissed',
                                     AuditLog.resource_id == ctx.sim.id,
                                     AuditLog.created_at >= since).all():
        md = _audit_meta(row)
        if md.get('action_type'):
            out.add(md['action_type'])
    return out


def _audit_meta(row) -> dict:
    try:
        return row.extra or {}
    except (TypeError, ValueError):
        return {}


def suggested_step(ctx: _Ctx) -> dict | None:
    """The orchestrator's next suggestion: never an agent that is already on, never one
    that has already completed, never one dismissed recently. None hides the card."""
    world = ctx.world
    if not world:
        return None
    from app.services import world_service
    completed = {n['action_type'] for n in world['nodes'] if n.get('status') == 'complete'}
    exclude = completed | _dismissed_suggestions(ctx)
    sug = world_service.suggest_next(world['nodes'], world['edges'], exclude=exclude)
    if not sug:
        return None
    node = next((n for n in world['nodes'] if n['action_type'] == sug['action_type']), None)
    if node is None or node.get('active') or node.get('status') == 'complete':
        return None
    from app.services.manage_agents_page import display_name
    return {'action_type': sug['action_type'], 'name': display_name(node.get('base_label') or node['label']),
            'layer': sug['layer'], 'reason': sug['reason'][0].upper() + sug['reason'][1:] + '.',
            'description': node.get('description', '')}


def selection_state(ctx: _Ctx) -> dict:
    """What the Turn it on / Turn off buttons send: the current picks and whether they are
    confirmed (PUT /agents when confirmed, POST /agents/confirm when not; GCC_V2_PLAN D5)."""
    from app.services.agent_registry import resolve_alias
    from app.services.agent_selector import effective_selection
    return {'confirmed': ctx.sim.agent_selection_confirmed_at is not None,
            'picks': sorted({resolve_alias(a) for a in effective_selection(ctx.sim)})}


# ---------------------------------------------------------------------------
# Header
# ---------------------------------------------------------------------------

def build_gcc_header(ctx: _Ctx, tab: str) -> dict:
    sim, cfg, latest = ctx.sim, ctx.config, ctx.latest
    cycle_n = latest.cycle_number if latest else 0
    limit = int(cfg.active_cycle_limit) if cfg else None
    phase = (latest.phase if latest else None) or 'explore'
    lp = sim.lifecycle_phase or 'active'
    if lp == 'maintenance':
        pill = 'Cycle %d · Maintenance' % cycle_n
    elif lp == 'dormant':
        pill = 'Cycle %d · Paused' % cycle_n
    elif latest:
        pill = 'Cycle %d%s · %s' % (cycle_n, (' of %d' % limit) if limit else '', PHASE_WORDS.get(phase, phase))
    else:
        pill = 'No cycles yet'

    running = bool(latest and latest.cycle_completed_at is None)
    paused = bool(cfg and not cfg.is_active)
    next_at = None
    if cfg and latest and not paused:
        hours = _CADENCE_HOURS.get(cfg.cadence, 24)
        next_at = latest.cycle_started_at + timedelta(hours=hours)
    if running:
        next_label = 'Running now'
    elif paused:
        next_label = 'Paused'
    elif not cfg:
        next_label = 'Not scheduled'
    elif next_at:
        next_label = 'Next cycle ' + next_in(next_at)
    else:
        next_label = 'First cycle soon'

    needs = needs_you(ctx)
    tabs = []
    for key in TABS:
        tabs.append({'key': key, 'label': TAB_LABELS[key], 'current': key == tab,
                     'badge': needs['total'] if key == 'today' and needs['total'] else 0})
    return {
        'sim_id': sim.id, 'title': sim.name, 'pill': pill, 'phase': phase,
        'phase_word': PHASE_WORDS.get(phase, phase), 'lifecycle': lp,
        'cycle_number': cycle_n, 'cycle_limit': limit,
        'next_label': next_label, 'next_at': next_at.strftime('%Y-%m-%dT%H:%M:%SZ') if next_at else '',
        'running': running, 'paused': paused, 'configured': bool(cfg),
        'can_run': bool(cfg and cfg.is_active),
        'run_hint': ('' if cfg and cfg.is_active else
                     'Resume your schedule in Settings to run a cycle' if cfg else
                     'Set up your schedule in Settings first'),
        'tabs': tabs, 'tab': tab, 'needs_total': needs['total'],
        'run_poll_ms': int(ctx.settings['gcc_run_poll_seconds']) * 1000,
        'config': cfg.to_dict() if cfg else None,
    }


def next_in(when: datetime, now: datetime | None = None) -> str:
    now = now or datetime.utcnow()
    secs = (when - now).total_seconds()
    if secs <= 0:
        return 'soon'
    hours = int(secs // 3600)
    mins = int((secs % 3600) // 60)
    if hours < 48:
        return 'in %dh %dm' % (hours, mins)
    return 'in %d days' % (hours // 24)


# ---------------------------------------------------------------------------
# Today
# ---------------------------------------------------------------------------

def _expert_card(ctx: _Ctx) -> dict | None:
    from app.models.profile import UserProfile
    try:
        from app.services import sme_console_service as smc
        profile = UserProfile.query.filter_by(user_id=ctx.user.id).first()
        card = smc.expert_card(profile)
    except Exception:
        logger.warning('GCC: expert card failed', exc_info=True)
        return None
    if not card:
        return None
    from app.models.sme import SimiSME
    photo = None
    sme = SimiSME.query.get(card['sme_id'])
    if sme and sme.auth_user_id:
        sp = UserProfile.query.filter_by(user_id=sme.auth_user_id).first()
        if sp and sp.avatar_path:
            from flask import url_for
            photo = url_for('public.serve_avatar', filename=sp.avatar_path)
    initials = ''.join(p[:1] for p in (card['name'] or '').split()[:2]).upper()
    zone = (card.get('zone') or '').strip()
    return {'name': card['name'], 'role': (zone.capitalize() + ' expert') if zone else 'Simi expert',
            'photo': photo, 'initials': initials, 'bio_url': card.get('bio_url'),
            # Message uses the existing contact path (email); the address is not shown (D14).
            'message_href': ('mailto:' + card['email']) if card.get('email') else None}


def _last_cycle(ctx: _Ctx) -> dict | None:
    c = ctx.latest
    if not c:
        return None
    detail = cycle_details(ctx, [c])[c.id]
    limit = int(ctx.settings['gcc_last_cycle_items'])
    steps = []
    try:
        from app.services.email_service import _parse_cycle_steps
        steps = _parse_cycle_steps(c.cycle_steps) if c.cycle_steps else []
    except Exception:
        steps = []
    return {'id': c.id, 'number': c.cycle_number, 'when': _fmt_dt(c.cycle_started_at),
            'agents_ran': detail['agents_ran'], 'why': c.user_insight or c.orchestrator_reasoning or '',
            'produced': detail['produced'][:limit], 'more': max(0, len(detail['produced']) - limit),
            'steps': steps, 'runs': detail['runs']}


def build_gcc_today(ctx: _Ctx) -> dict:
    s = ctx.settings
    text = _text(['gcc_needs_empty', 'gcc_needs_footer', 'gcc_turn_on_note', 'gcc_explore_line',
                  'gcc_exploit_line', 'gcc_explore_hold_line', 'gcc_expert_empty', 'gcc_confirmed_note'])
    needs = needs_you(ctx)
    n_inline = int(s['gcc_needs_inline'])
    counts = engine_counts(ctx)
    done_by_layer = _actions_done_by_layer(ctx.sim.id)
    layers = []
    for row in counts['layers']:
        actions = done_by_layer.get(row['layer'], 0)
        if not row['unlocked']:
            status = row['lock_condition'] or 'Not open yet'
        elif row['on'] == 0:
            status = 'No agents on'
        elif actions == 0:
            status = '%d agent%s on · waiting' % (row['on'], '' if row['on'] == 1 else 's')
        else:
            status = '%d agent%s on · %d action%s done' % (row['on'], '' if row['on'] == 1 else 's',
                                                          actions, '' if actions == 1 else 's')
        layers.append(dict(row, actions_done=actions, status=status,
                           segments=[i < row['done'] for i in range(row['on'])]))

    confirmed = _confirmed_totals(ctx.sim.id)
    cfg, latest = ctx.config, ctx.latest
    from app.services import layer6 as _l6
    # The member's switch wins (layer6.phase_override); otherwise the engine's own
    # switch point. Either way, what the line says is what the next cycle will do.
    forced = _l6.phase_override(cfg)
    end = _engine_switch_cycle() if (cfg and not forced) else None
    cycle_n = latest.cycle_number if latest else 0
    limit = int(cfg.active_cycle_limit) if cfg else None
    phase = (latest.phase if latest else None) or 'explore'
    if forced == 'explore':
        line = text['gcc_explore_hold_line']
    elif forced == 'exploit' or phase != 'explore':
        line = text['gcc_exploit_line']
    else:
        line = _render(text['gcc_explore_line'], end=end or '')
    explore = {
        'cycle': cycle_n, 'limit': limit, 'end': end, 'phase_word': PHASE_WORDS.get(phase, phase),
        'pct': min(100, round(100 * cycle_n / limit)) if limit else 0,
        'switch_pct': min(100, round(100 * end / limit)) if (limit and end) else None,
        'line': line,
    }

    all_items = needs['drafts'] + needs['decisions'] + needs['expert']
    all_items.sort(key=lambda r: r.get('at') or datetime.min, reverse=True)
    return {
        'needs': needs, 'inline': all_items[:n_inline], 'more_items': max(0, len(all_items) - n_inline),
        'updates': needs['updates'][:n_inline],
        'suggestion': suggested_step(ctx), 'selection': selection_state(ctx),
        'last_cycle': _last_cycle(ctx), 'layers': layers,
        'confirmed': confirmed, 'expert': _expert_card(ctx), 'explore': explore, 'text': text,
        'guide_url': _guide_url(ctx.sim),
    }


def _render(body, **values):
    from app.services import legal_text
    return legal_text.render(body, **values)


def _guide_url(sim):
    """The SME Console link, when the guide is on for this member (same check as before)."""
    try:
        from flask import url_for
        from flask_login import current_user
        from app.services import guide_service
        if sim.status == 'complete' and current_user.is_authenticated and guide_service.is_enabled(current_user):
            return url_for('guide.console_page', sim=sim.id)
    except Exception:
        return None
    return None


def _confirmed_totals(sim_id: str) -> dict:
    from app.extensions import db
    from app.models.layer6 import Layer6Outcome
    from sqlalchemy import func
    rows = db.session.query(Layer6Outcome.layer_number, Layer6Outcome.reporting_month,
                            func.sum(Layer6Outcome.actual_income)).filter_by(simulation_id=sim_id).group_by(
        Layer6Outcome.layer_number, Layer6Outcome.reporting_month).all()
    this_month = datetime.utcnow().strftime('%Y-%m')
    by_layer = {n: 0.0 for n in range(1, 6)}
    total = month = 0.0
    for ln, m, amt in rows:
        amt = float(amt or 0)
        total += amt
        by_layer[int(ln)] = by_layer.get(int(ln), 0.0) + amt
        if m == this_month:
            month += amt
    return {'total': total, 'total_text': money(total), 'month': month, 'month_text': money(month),
            'by_layer': by_layer}


# ---------------------------------------------------------------------------
# Activity
# ---------------------------------------------------------------------------

def connections(user_id: str) -> list:
    """The Gather step's sources and their real state today (GCC_V2_PLAN D20).
    Built-in services are always available; accounts the member connects show
    Connected, Needs attention (token expired or failing) or Not connected. Advanced
    integrations appear only once connected, as everywhere else (CONNECT-001)."""
    from app.models.integration import UserIntegration
    from app.services import integration_registry as reg
    recs = {r.provider: r for r in UserIntegration.query.filter_by(user_id=user_id).all()}
    out = []
    for meta in reg.get_all():
        key, tier = meta.get('key'), meta.get('tier')
        name = meta.get('status_label') or meta.get('display_name') or key
        if tier == reg.TIER_BROKERED:
            out.append({'name': name, 'state': 'built_in', 'word': 'Built in', 'last': ''})
            continue
        rec = recs.get(reg.runtime_provider(key) or '')
        status = rec.connection_status if rec else 'not_connected'
        if status == 'connected' and rec.health_status not in (None, '', 'healthy'):
            status = 'expired'
        if tier == reg.TIER_ADVANCED and status == 'not_connected':
            continue
        word = {'connected': 'Connected', 'expired': 'Needs attention'}.get(status, 'Not connected')
        out.append({'name': name, 'state': status, 'word': word,
                    'last': _fmt_date(rec.last_api_success_at) if rec and rec.last_api_success_at else ''})
    return out


def layer_ranges(sim_id: str) -> dict:
    """{layer: '$low–$high / month'} from the simulation's own income streams (model
    estimates, always shown with the Simulated label)."""
    from app.models.simulation import IncomeStream, SimulationLayer
    rows = IncomeStream.query.join(SimulationLayer, IncomeStream.layer_id == SimulationLayer.id).with_entities(
        SimulationLayer.layer_number, IncomeStream.est_monthly_low, IncomeStream.est_monthly_high).filter(
        SimulationLayer.simulation_id == sim_id).all()
    sums = {}
    for n, lo, hi in rows:
        a, b = sums.get(n, (0.0, 0.0))
        sums[n] = (a + float(lo or 0), b + float(hi or 0))
    return {n: '%s–%s / month' % (money(lo), money(hi)) for n, (lo, hi) in sums.items() if hi > 0}


def _prior_scores(sim_id: str, cycles: list) -> dict:
    """{cycle_number: {action_type: score}} for the cycle before each one given."""
    from app.models.layer6 import Layer6ActionQueue, Layer6Cycle
    wanted = {c.cycle_number - 1 for c in cycles if c.cycle_number and c.cycle_number > 1}
    if not wanted:
        return {}
    prev = Layer6Cycle.query.with_entities(Layer6Cycle.id, Layer6Cycle.cycle_number).filter(
        Layer6Cycle.simulation_id == sim_id, Layer6Cycle.cycle_number.in_(wanted)).all()
    by_id = {cid: n for cid, n in prev}
    out = {}
    if by_id:
        for cid, at, score in Layer6ActionQueue.query.with_entities(
                Layer6ActionQueue.cycle_id, Layer6ActionQueue.action_type, Layer6ActionQueue.priority_score).filter(
                Layer6ActionQueue.cycle_id.in_(list(by_id))).all():
            d = out.setdefault(by_id[cid] + 1, {})
            d[at] = max(d.get(at, 0.0), float(score or 0))
    return out


def _rank_rows(ctx: _Ctx, rows: list, prior: dict) -> list:
    """The Rank step: every action scored this cycle, highest first, with its real
    score (0–100), the change since the previous cycle, and the layer's simulated range."""
    best = {}
    for q in rows:
        s = float(q.priority_score or 0)
        if q.action_type not in best or s > best[q.action_type][0]:
            best[q.action_type] = (s, q.source_layer)
    out = []
    for at, (s, layer) in sorted(best.items(), key=lambda kv: -kv[1][0]):
        before = prior.get(at)
        if before is None:
            change = 'New'
        else:
            d = round(100 * s) - round(100 * before)
            change = ('Up %d' % d) if d > 0 else ('Down %d' % -d) if d < 0 else 'Same'
        out.append({'name': _name_for(at, ctx.meta), 'layer': layer, 'score': round(100 * s),
                    'change': change, 'range': ctx.layer_ranges.get(layer, '')})
    return out


def cycle_details(ctx: _Ctx, cycles: list) -> dict:
    """{cycle_id: detail} for a page of cycles, in a fixed number of queries."""
    from app.models.agent_action import AgentAction
    from app.models.artifact import ArtifactVersion
    from app.models.layer6 import Layer6ActionQueue
    if not cycles:
        return {}
    ids = [c.id for c in cycles]
    queue = Layer6ActionQueue.query.filter(Layer6ActionQueue.cycle_id.in_(ids)).order_by(
        Layer6ActionQueue.priority_score.desc()).all()
    action_ids = [q.agent_action_id for q in queue if q.agent_action_id]
    actions = {a.id: a for a in AgentAction.query.filter(AgentAction.id.in_(action_ids)).all()} if action_ids else {}
    with_version = {r[0] for r in ArtifactVersion.query.with_entities(ArtifactVersion.action_id).filter(
        ArtifactVersion.action_id.in_(action_ids), ArtifactVersion.is_current.is_(True)).all()} if action_ids else set()
    videos = _run_videos(ctx.sim.id, ids)
    priors = _prior_scores(ctx.sim.id, cycles)
    meta = ctx.meta
    out = {}
    from flask import url_for
    for c in cycles:
        rows = [q for q in queue if q.cycle_id == c.id]
        ran = [q for q in rows if q.status != Layer6ActionQueue.STATUS_QUEUED]
        names = []
        for q in ran:
            nm = _name_for(q.action_type, meta)
            if nm not in names:
                names.append(nm)
        produced = []
        for q in ran:
            a = actions.get(q.agent_action_id)
            if a and a.status == AgentAction.STATUS_COMPLETE:
                has = a.id in with_version
                produced.append({'name': _name_for(q.action_type, meta), 'action_id': a.id,
                                 'open_url': url_for('artifact_view.page_full_view', sim_id=ctx.sim.id,
                                                     artifact_id=a.id) if has else None,
                                 'pdf_url': url_for('artifact_view.api_export_pdf', artifact_id=a.id) if has else None})
        runs = list(queue_runs(ctx, rows, actions, with_version).values())
        escalated = sum(1 for q in rows if q.status == Layer6ActionQueue.STATUS_ESCALATED)
        done = sum(1 for q in rows if q.status == Layer6ActionQueue.STATUS_COMPLETE)
        complete = c.cycle_completed_at is not None
        dispatched = int(c.actions_dispatched or len(ran))
        steps = [
            {'key': 'harvest', 'n': 1, 'title': 'Gather', 'done': complete or bool(rows),
             'line': 'Collected what your agents and connected accounts reported'},
            {'key': 'score', 'n': 2, 'title': 'Rank', 'done': complete or bool(rows),
             'line': 'Scored %d possible action%s' % (c.actions_scored or len(rows),
                                                    '' if (c.actions_scored or len(rows)) == 1 else 's')},
            {'key': 'schedule', 'n': 3, 'title': 'Run', 'done': complete and not escalated,
             'warn': bool(escalated),
             'line': ('Ran %d agent%s' % (dispatched, '' if dispatched == 1 else 's'))
                     + (' · %d waiting for you' % escalated if escalated else '')},
            {'key': 'report', 'n': 4, 'title': 'Report', 'done': complete,
             'line': ('Wrote this summary · %s' % _fmt_dt(c.cycle_completed_at)) if complete else 'Still running'},
        ]
        v = videos.get(c.id)
        out[c.id] = {
            'id': c.id, 'number': c.cycle_number, 'when': _fmt_dt(c.cycle_started_at),
            'date': _fmt_date(c.cycle_started_at), 'phase_word': PHASE_WORDS.get(c.phase, c.phase or ''),
            'phase': c.phase if c.phase in PHASE_WORDS else 'explore',
            'latest': bool(ctx.latest and c.id == ctx.latest.id),
            'agents_ran': len(names), 'names': names, 'done': done, 'escalated': escalated,
            'summary': ('%d agent%s ran' % (len(names), '' if len(names) == 1 else 's'))
                       + ((' · ' + ', '.join(n.lower() if i else n for i, n in enumerate(names[:3]))) if names else '')
                       + (' and more' if len(names) > 3 else ''),
            'why': c.orchestrator_reasoning or c.user_insight or '',
            'produced': produced, 'runs': runs, 'steps': steps, 'complete': complete,
            'video': v, 'rank': _rank_rows(ctx, rows, priors.get(c.cycle_number, {})),
            'connections': ctx.connections,
        }
    return out


def _run_videos(sim_id: str, cycle_ids: list) -> dict:
    """{cycle_id: {'duration': 'm:ss', 'ready': bool}} from stored run videos (no model call)."""
    try:
        from app.models.run_video import RunVideo
    except Exception:
        return {}
    out = {}
    try:
        rows = RunVideo.query.filter(RunVideo.cycle_id.in_(cycle_ids),
                                     RunVideo.status != RunVideo.STATUS_SUPERSEDED).order_by(
            RunVideo.created_at.desc()).all()
    except Exception:
        return {}
    for v in rows:
        if v.cycle_id in out:
            continue
        if getattr(v, 'cut', 'private') not in (None, '', 'private'):
            continue
        secs = float(v.duration_s) if v.duration_s else 0.0
        if not secs and v.script_json:
            try:
                secs = sum(float(s.get('dur') or 0) for s in (json.loads(v.script_json).get('scenes') or []))
            except (TypeError, ValueError, AttributeError):
                secs = 0.0
        out[v.cycle_id] = {'ready': v.status == RunVideo.STATUS_READY,
                           'duration': '%d:%02d' % (int(secs) // 60, int(secs) % 60) if secs else ''}
    return out


def cycles_page(ctx: _Ctx, page: int = 0) -> dict:
    """One page of cycles, newest first, with gap dividers (gcc_cycle_gap_days)."""
    from app.models.layer6 import Layer6Cycle
    size = int(ctx.settings['gcc_cycles_page_size'])
    gap_days = int(ctx.settings['gcc_cycle_gap_days'])
    page = max(0, int(page or 0))
    q = Layer6Cycle.query.filter_by(simulation_id=ctx.sim.id).order_by(Layer6Cycle.cycle_number.desc())
    rows = q.offset(page * size).limit(size + 1).all()
    has_more = len(rows) > size
    rows = rows[:size]
    prev = q.offset(page * size - 1).limit(1).first() if page > 0 else None
    details = cycle_details(ctx, rows)
    items = []
    newer = prev
    for c in rows:
        if newer is not None:
            divider = gap_divider(newer.cycle_started_at, c.cycle_started_at, gap_days)
            if divider:
                items.append({'kind': 'gap', 'text': divider})
        items.append({'kind': 'cycle', 'cycle': details[c.id]})
        newer = c
    total = q.count()
    first = page * size + 1
    return {'items': items, 'has_more': has_more, 'page': page, 'next_page': page + 1,
            'shown_to': page * size + len(rows), 'total': total, 'first': first}


def gap_divider(newer_start, older_start, gap_days: int) -> str | None:
    """"No cycles for 7 weeks · Nov 10 to Dec 28" when two cycles are more than gap_days apart."""
    if not newer_start or not older_start:
        return None
    days = (newer_start.date() - older_start.date()).days
    if days <= gap_days:
        return None
    return 'No cycles for %s · %s to %s' % (_span_words(days), _fmt_date(older_start), _fmt_date(newer_start))


def _engine_switch_cycle() -> int:
    """The first cycle in which the engine starts shifting from exploring to focusing."""
    from app.services import layer6 as _l6
    return int(_l6.EXPLORE_CYCLES) + 1


def build_gcc_activity(ctx: _Ctx, open_cycle: str | None = None) -> dict:
    page = cycles_page(ctx, 0)
    from app.models.layer6 import Layer6Cycle
    cycles = Layer6Cycle.query.with_entities(Layer6Cycle.id, Layer6Cycle.cycle_number).filter_by(
        simulation_id=ctx.sim.id).order_by(Layer6Cycle.cycle_number.desc()).all()
    phase = (ctx.latest.phase if ctx.latest else None) or 'explore'
    # The next cycle's phase as the engine will decide it, the member's switch included
    # (layer6.determine_phase: a query, no model).
    next_phase = phase
    if ctx.config is not None:
        from app.services import layer6 as _l6
        next_phase = _l6.determine_phase(ctx.sim.id, (ctx.latest.cycle_number if ctx.latest else 0) + 1,
                                         ctx.config)
    return {'page': page, 'compare': [{'id': cid, 'number': n} for cid, n in cycles],
            'open_cycle': open_cycle, 'phase': phase, 'phase_word': PHASE_WORDS.get(phase, phase),
            'next_phase': next_phase, 'next_phase_word': PHASE_WORDS.get(next_phase, next_phase),
            'configured': ctx.config is not None, 'text': _text(['gcc_replay_note'])}


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------

def build_gcc_results(ctx: _Ctx) -> dict:
    from app.models.layer6 import Layer6Momentum, Layer6Outcome
    text = _text(['gcc_simulated_label', 'gcc_simulated_note', 'gcc_confirmed_note'])
    confirmed = _confirmed_totals(ctx.sim.id)
    top = max(confirmed['by_layer'].values() or [0]) or 0
    by_layer = []
    world = ctx.world or {}
    names = {l['layer']: l['name'] for l in world.get('layers', [])}
    for n in range(1, 6):
        amt = confirmed['by_layer'].get(n, 0.0)
        by_layer.append({'layer': n, 'name': names.get(n) or 'Layer %d' % n, 'amount': amt,
                         'text': money(amt), 'pct': round(100 * amt / top) if top else 0})
    totals = world.get('totals') or {}
    sim_month = simulated(money(totals.get('monthly_income', 0)), text) if world else None

    snap = Layer6Momentum.query.filter_by(simulation_id=ctx.sim.id).order_by(
        Layer6Momentum.snapshot_date.desc()).first()
    groups = []
    for n in range(1, 6):
        fields = []
        for ln, key, label, kind, help_text in MOMENTUM_FIELDS:
            if ln != n:
                continue
            raw = getattr(snap, key, 0) if snap else 0
            if kind == 'pct':
                value = round(float(raw or 0) * 100, 1)
            elif kind == 'money':
                value = int(float(raw or 0))
            else:
                value = int(raw or 0)
            fields.append({'key': key, 'label': label, 'kind': kind, 'help': help_text, 'value': value})
        groups.append({'layer': n, 'name': names.get(n) or 'Layer %d' % n, 'fields': fields})
    recent = Layer6Outcome.query.filter_by(simulation_id=ctx.sim.id).order_by(
        Layer6Outcome.created_at.desc()).limit(20).all()
    income = [{'month': r.reporting_month, 'amount': money(r.actual_income), 'layer': r.layer_number,
               'layer_name': names.get(r.layer_number, ''),
               'source': (r.integration_source or r.reported_by or '').replace('_', ' ').capitalize()}
              for r in recent]
    cost = (ctx.sim.amount_charged_cents or 0) / 100
    roi = round(confirmed['total'] / cost, 1) if cost > 0 and confirmed['total'] > 0 else None
    return {'confirmed': confirmed, 'by_layer': by_layer, 'simulated_month': sim_month,
            'signals': groups, 'signals_updated': _fmt_date(snap.snapshot_date) if snap else None,
            'income': income, 'roi': roi, 'cost_text': money(cost), 'text': text,
            'this_month': datetime.utcnow().strftime('%Y-%m'),
            'autosave_ms': int(ctx.settings['gcc_autosave_ms'])}


def validate_momentum(data: dict) -> tuple:
    """(clean values, errors) for the leading-signals autosave."""
    clean, errors = {}, {}
    kinds = {key: kind for _l, key, _lab, kind, _h in MOMENTUM_FIELDS}
    for key, value in (data or {}).items():
        if key not in kinds:
            continue
        if isinstance(value, bool) or value is None or (isinstance(value, str) and not value.strip()):
            errors[key] = 'Enter a number.'
            continue
        try:
            num = float(str(value).strip().replace(',', ''))
        except ValueError:
            errors[key] = 'Enter a number.'
            continue
        if num < 0:
            errors[key] = 'Use 0 or more.'
            continue
        kind = kinds[key]
        if kind == 'pct':
            if num > 100:
                errors[key] = 'Use a percentage from 0 to 100.'
                continue
            clean[key] = num / 100.0
        elif kind == 'int':
            if num != int(num):
                errors[key] = 'Use a whole number.'
                continue
            clean[key] = int(num)
        else:
            clean[key] = num
    return clean, errors


# ---------------------------------------------------------------------------
# Agents
# ---------------------------------------------------------------------------

STATUS_WORDS = {'done': 'Done', 'queued': 'Queued', 'waiting': 'Waiting on another agent',
                'needs': 'Needs details', 'auto': 'Starts on its own', 'off': 'Off', 'locked': 'Locked'}


# ---------------------------------------------------------------------------
# Agent runs: status, controls and results (brought back from the old Journey tab)
# ---------------------------------------------------------------------------

RUN_WORDS = {'pending': 'Starting soon', 'in_progress': 'Running', 'waiting': 'Waiting its turn',
             'complete': 'Finished', 'failed': 'Failed', 'cancelled': 'Stopped',
             'escalated': 'Waiting for you', 'rejected': 'You said no', 'none': 'Not run yet'}
# The filter group each run status belongs to (Agents -> Table filters).
RUN_GROUPS = {'pending': 'running', 'in_progress': 'running', 'waiting': 'running', 'complete': 'finished',
              'failed': 'failed', 'cancelled': 'failed', 'escalated': 'running', 'rejected': 'finished',
              'none': 'notrun'}
RUN_FILTERS = (('all', 'All'), ('running', 'Running or waiting'), ('finished', 'Finished'),
               ('failed', 'Failed or stopped'), ('notrun', 'Not run yet'))
ACTIVE_RUNS = {'pending', 'in_progress', 'waiting'}
# A cycle's queue entry with no agent run yet (layer6 queue statuses).
_QUEUE_RUN = {'dispatched': 'waiting', 'escalated': 'escalated', 'rejected': 'rejected', 'failed': 'failed',
              'complete': 'complete'}


def run_view(key: str, status: str, action_id: str | None, has_doc: bool, name: str, sim_id: str,
             error: str | None = None) -> dict:
    """What one agent run shows: its status in words, the buttons that apply, and its result.
    The buttons call the existing stop/restart endpoints; Start and Retry are a restart.
    A failed or stopped run also says why (run_failure); `detail` is the raw error, admins only."""
    from flask import url_for
    from app.services import run_failure
    controls = []
    if action_id:
        if status == 'in_progress':
            controls = [('stop', 'Stop'), ('restart', 'Restart')]
        elif status == 'pending':
            controls = [('stop', 'Stop'), ('restart', 'Start now')]
        elif status in ('failed', 'cancelled'):
            controls = [('restart', 'Retry')]
    elif status == 'failed' and key.startswith('q:'):
        # Never started (no agent run): Retry puts the cycle's entry back in the queue
        controls = [('requeue', 'Retry')]
    done = status == 'complete' and action_id and has_doc
    return {
        'key': key, 'status': status, 'word': RUN_WORDS.get(status, status.replace('_', ' ')),
        'group': RUN_GROUPS.get(status, 'finished'), 'active': status in ACTIVE_RUNS,
        'action_id': action_id, 'name': name,
        'controls': [{'act': a, 'label': lbl, 'target': key[2:] if a == 'requeue' else action_id}
                     for a, lbl in controls],
        'reason': run_failure.reason(error, started=bool(action_id)) if status in ('failed', 'cancelled') else None,
        'detail': (run_failure.detail(error) if status in ('failed', 'cancelled') and error
                   and run_failure.viewer_is_admin() else None),
        'open_url': url_for('artifact_view.page_full_view', sim_id=sim_id, artifact_id=action_id) if done else None,
        'pdf_url': url_for('artifact_view.api_export_pdf', artifact_id=action_id) if done else None,
    }


def _with_docs(action_ids) -> set:
    from app.models.artifact import ArtifactVersion
    ids = [i for i in action_ids if i]
    if not ids:
        return set()
    return {r[0] for r in ArtifactVersion.query.with_entities(ArtifactVersion.action_id).filter(
        ArtifactVersion.action_id.in_(ids), ArtifactVersion.is_current.is_(True)).all()}


def latest_runs(ctx: _Ctx, action_types=None) -> dict:
    """{action_type: run_view} for the newest run of each agent ("Not run yet" when none)."""
    from app.models.agent_action import AgentAction
    from app.services.agent_registry import resolve_alias
    from app.models.layer6 import Layer6ActionQueue
    newest = {}
    for aid, at, st, when, err in AgentAction.query.with_entities(
            AgentAction.id, AgentAction.action_type, AgentAction.status, AgentAction.created_at,
            AgentAction.error_message).filter_by(simulation_id=ctx.sim.id).order_by(
            AgentAction.created_at.desc()).all():
        key = resolve_alias(at)
        if key not in newest:
            newest[key] = (aid, st, when, err)
    # Sent to run but not started yet: waiting its turn, as Activity says. Any cycle, because
    # a Retry puts an older cycle's entry back in the queue (agent_worker.requeue).
    for at, when in Layer6ActionQueue.query.with_entities(Layer6ActionQueue.action_type,
                                                          Layer6ActionQueue.dispatched_at).filter(
            Layer6ActionQueue.simulation_id == ctx.sim.id,
            Layer6ActionQueue.status == Layer6ActionQueue.STATUS_DISPATCHED,
            Layer6ActionQueue.agent_action_id.is_(None)).all():
        key = resolve_alias(at)
        prev = newest.get(key)
        if not prev or (when and prev[2] and when > prev[2]):
            newest[key] = (None, 'waiting', when, None)
    docs = _with_docs([v[0] for v in newest.values()])
    out = {}
    for at in (action_types if action_types is not None else newest.keys()):
        aid, st, _, err = newest.get(at, (None, 'none', None, None))
        out[at] = run_view('t:' + at, st, aid, aid in docs, _name_for(at, ctx.meta), ctx.sim.id, err)
    return out


def queue_runs(ctx: _Ctx, queue_rows: list, actions: dict | None = None, docs: set | None = None) -> dict:
    """{queue_id: run_view} for a cycle's entries that were sent to run (not the ranked-only ones)."""
    from app.models.agent_action import AgentAction
    from app.models.layer6 import Layer6ActionQueue
    rows = [q for q in queue_rows if q.status != Layer6ActionQueue.STATUS_QUEUED]
    if actions is None:
        ids = [q.agent_action_id for q in rows if q.agent_action_id]
        actions = {a.id: a for a in AgentAction.query.filter(AgentAction.id.in_(ids)).all()} if ids else {}
    if docs is None:
        docs = _with_docs(actions.keys())
    out = {}
    for q in rows:
        a = actions.get(q.agent_action_id) if q.agent_action_id else None
        if a:
            st, aid, err = a.status, a.id, a.error_message
        else:
            st, aid, err = _QUEUE_RUN.get(q.status, q.status), None, None
        out[q.id] = run_view('q:' + q.id, st, aid, bool(aid and aid in docs), _name_for(q.action_type, ctx.meta),
                             ctx.sim.id, err)
    return out


def run_cells(ctx: _Ctx, keys) -> dict:
    """Fresh run views for the keys a page shows ('t:<action_type>' or 'q:<queue id>'), for the
    poll that keeps statuses current while agents run. Clears dead runs first, as Journey did."""
    from app.models.layer6 import Layer6ActionQueue
    try:
        from app.services.layer6 import recover_stale_dispatches
        recover_stale_dispatches(ctx.sim.id)
    except Exception:
        logger.warning('GCC: stale run recovery failed for %s', ctx.sim.id, exc_info=True)
    keys = [k for k in keys if isinstance(k, str)][:500]
    types = [k[2:] for k in keys if k.startswith('t:')]
    qids = [k[2:] for k in keys if k.startswith('q:')]
    out = {}
    if types:
        for at, v in latest_runs(ctx, types).items():
            out[v['key']] = v
    if qids:
        rows = Layer6ActionQueue.query.filter(Layer6ActionQueue.simulation_id == ctx.sim.id,
                                              Layer6ActionQueue.id.in_(qids)).all()
        for v in queue_runs(ctx, rows).values():
            out[v['key']] = v
    return out


def value_text(node: dict) -> str:
    """The simulated value of one agent, per month (GCC_V2_PLAN D8)."""
    role = node.get('role')
    if role == 'flow' and (node.get('value') or 0) > 0:
        return money(node['value']) + ' / month'
    if role == 'multiplier':
        return 'Lifts your other agents ×%s' % ('%g' % (node.get('multiplier') or 1))
    if role == 'router':
        return 'Moves income into investments'
    if role == 'compound':
        return 'Grows what you invest'
    return 'Makes other agents possible'


def _last_ran(sim_id: str) -> dict:
    from app.extensions import db
    from app.models.agent_action import AgentAction
    from app.services.agent_registry import resolve_alias
    from sqlalchemy import func
    out = {}
    for at, when in db.session.query(AgentAction.action_type, func.max(AgentAction.created_at)).filter_by(
            simulation_id=sim_id).group_by(AgentAction.action_type).all():
        key = resolve_alias(at)
        if when and (key not in out or when > out[key]):
            out[key] = when
    return out


def _produced(sim_id: str) -> dict:
    """{action_type: newest completed action id that has a document}, in two queries."""
    from app.models.agent_action import AgentAction
    from app.models.artifact import ArtifactVersion
    from app.services.agent_registry import resolve_alias
    rows = AgentAction.query.with_entities(AgentAction.id, AgentAction.action_type).filter_by(
        simulation_id=sim_id, status=AgentAction.STATUS_COMPLETE).order_by(AgentAction.created_at.desc()).all()
    if not rows:
        return {}
    with_doc = {r[0] for r in ArtifactVersion.query.with_entities(ArtifactVersion.action_id).filter(
        ArtifactVersion.action_id.in_([r[0] for r in rows]), ArtifactVersion.is_current.is_(True)).all()}
    out = {}
    for aid, at in rows:
        key = resolve_alias(at)
        if key not in out and aid in with_doc:
            out[key] = aid
    return out


def agent_rows(ctx: _Ctx, with_details: bool = True, scope: str = 'mine') -> list:
    """One row per agent for the Table and the Map. scope 'mine' = active agents, 'all' = every agent."""
    from app.services.agent_selector import TRIGGERED_AGENT_IDS
    from app.services.manage_agents_page import display_name
    world = ctx.world or {}
    nodes = world.get('nodes', [])
    index = {n['action_type']: n for n in nodes}
    missing = set()
    if with_details:
        try:
            from app.services import manage_agents_page
            active = [n['action_type'] for n in nodes if n.get('active')]
            missing = {m['action_type'] for m in manage_agents_page.missing_details(ctx.sim, active)}
        except Exception:
            logger.warning('GCC: missing details check failed', exc_info=True)
    ran = _last_ran(ctx.sim.id)
    produced = _produced(ctx.sim.id) if with_details else {}
    runs = latest_runs(ctx) if with_details else {}
    from flask import url_for
    used_by = {}
    for e in world.get('edges', []):
        used_by.setdefault(e['source'], []).append(e['target'])
    rows = []
    for n in nodes:
        at = n['action_type']
        if scope == 'mine' and not n.get('active'):
            continue
        triggered = at in TRIGGERED_AGENT_IDS
        if n.get('layer_locked'):
            status = 'locked'
        elif not n.get('active'):
            status = 'off'
        elif triggered:
            status = 'auto'
        elif n.get('status') == 'complete':
            status = 'done'
        elif at in missing:
            status = 'needs'
        elif n.get('prerequisites') and not n.get('prerequisites_met'):
            status = 'waiting'
        else:
            status = 'queued'
        uses = [display_name(index[p].get('base_label') or index[p]['label']) for p in n.get('prerequisites', [])
                if p in index]
        feeds = [display_name(index[t].get('base_label') or index[t]['label']) for t in used_by.get(at, [])
                 if t in index and index[t].get('active')]
        off_prereqs = [p for p in n.get('prerequisites', []) if p in index and not index[p].get('active')]
        rows.append({
            'action_type': at, 'name': display_name(n.get('base_label') or n['label']), 'layer': n['layer'],
            'status': status, 'status_text': STATUS_WORDS[status], 'active': bool(n.get('active')),
            'triggered': triggered, 'root': bool(n.get('is_root')),
            'value_text': value_text(n), 'role': n.get('role'),
            'value_source': n.get('value_source_label') or '',
            'last_ran': _fmt_date(ran.get(at)) if ran.get(at) else 'Not yet',
            'uses': uses, 'feeds': feeds, 'description': n.get('description', ''),
            'blocked_by': [display_name(index[p].get('base_label') or index[p]['label']) for p in off_prereqs],
            'blocked_by_types': off_prereqs,
            'prereq_types': [p for p in n.get('prerequisites', []) if p in index],
            'lock_condition': n.get('lock_condition') or '',
            'produced_url': (url_for('artifact_view.page_full_view', sim_id=ctx.sim.id, artifact_id=produced[at])
                             if at in produced else None),
            'run': (runs.get(at) or run_view('t:' + at, 'none', None, False, '', ctx.sim.id)) if with_details else None,
        })
    return rows


def lane_order(cards: list) -> list:
    """Cards in one lane with each agent after the ones it needs, so a dependency can be
    drawn as a short "needed by →" connector between neighbours instead of crossing edges.
    Sets 'needs_prev' on a card whose left neighbour is one of its prerequisites."""
    by_type = {c['action_type']: c for c in cards}
    placed, out = set(), []

    def visit(c, stack=()):
        at = c['action_type']
        if at in placed or at in stack:
            return
        for p in c.get('prereq_types', []):
            if p in by_type:
                visit(by_type[p], stack + (at,))
        placed.add(at)
        out.append(c)

    # active agents first, then the suggestion, then everything off; names break ties
    for c in sorted(cards, key=lambda c: (not c['active'], not c.get('suggested'), c['name'])):
        visit(c)
    for i, c in enumerate(out):
        c['needs_prev'] = bool(i and out[i - 1]['action_type'] in c.get('prereq_types', []))
    return out


def blocked_banners(rows: list) -> list:
    """Active agents waiting on an agent that is off."""
    out = []
    for r in rows:
        if r['active'] and r['blocked_by'] and not r['triggered']:
            out.append({'name': r['name'], 'needs': r['blocked_by'][0], 'needs_type': r['blocked_by_types'][0]})
    return out


def build_gcc_agents(ctx: _Ctx, view: str, world_on: bool = True, replay_on: bool = False) -> dict:
    """world_on: the Admin world_enabled switch. Off, the Map view is not offered and a map
    link opens the Table, as the old page fell back to its list. replay_on: cycle replay on
    the Map, which (as before) needs both the World and Run Videos switched on."""
    views = [k for k in AGENT_VIEWS if world_on or k != 'map']
    view = view if view in views else 'table'
    text = _text(['gcc_simulated_label', 'gcc_simulated_note', 'gcc_layer_totals_note', 'gcc_table_footnote',
                  'gcc_turn_on_note', 'gcc_peers_note'])
    counts = engine_counts(ctx)
    out = {'view': view, 'views': [{'key': k, 'label': VIEW_LABELS[k], 'current': k == view} for k in views],
           'replay_on': bool(world_on and replay_on),
           'counts': counts, 'text': text, 'selection': selection_state(ctx),
           'world_ok': bool(ctx.world)}
    if view in ('table', 'map'):
        rows = agent_rows(ctx, with_details=True, scope='all')
        mine = [r for r in rows if r['active'] and not r['triggered']]
        out['rows'] = [r for r in mine]
        out['all_rows'] = rows
        groups = [r['run']['group'] for r in mine if r.get('run')]
        out['run_filters'] = [{'key': k, 'label': lbl, 'n': len(groups) if k == 'all' else groups.count(k)}
                              for k, lbl in RUN_FILTERS]
        out['runs_active'] = any(r['run']['active'] for r in mine if r.get('run'))
        out['banners'] = blocked_banners(rows)
        out['suggestion'] = suggested_step(ctx)
        layers = []
        world = ctx.world or {}
        totals_by_layer = {}
        for n in (world.get('nodes') or []):
            if n.get('active') and n.get('role') == 'flow':
                totals_by_layer[n['layer']] = totals_by_layer.get(n['layer'], 0) + (n.get('value') or 0)
        sug = out['suggestion']['action_type'] if out['suggestion'] else None
        for r in rows:
            r['suggested'] = r['action_type'] == sug
        for row in reversed(counts['layers']):   # L5 at the top of the board
            lane = [r for r in rows if r['layer'] == row['layer']]
            layers.append(dict(row, total_text=money(totals_by_layer.get(row['layer'], 0)) + ' / month',
                               cards=lane_order([r for r in lane if not r['triggered']]),
                               auto=[r['name'] for r in lane if r['triggered'] and r['active']]))
        out['lanes'] = layers
        out['latest_cycle'] = ({'id': ctx.latest.id, 'number': ctx.latest.cycle_number}
                               if ctx.latest else None)
        out['total_agents'] = len(rows)
    if view == 'how':
        out['columns'] = gcc_how_columns(ctx)
        out['total_agents'] = len(ctx.meta)
        from app.models.layer6 import Layer6Cycle
        # the system graph's own cycle selector (_agent_network.html) reads these
        out['all_cycles'] = [c.to_dict_summary() for c in Layer6Cycle.query.filter_by(
            simulation_id=ctx.sim.id).order_by(Layer6Cycle.cycle_number.desc()).all()]
        out['latest_cycle'] = ({'id': ctx.latest.id, 'number': ctx.latest.cycle_number,
                                'complete': ctx.latest.cycle_completed_at is not None} if ctx.latest else None)
    return out


def gcc_how_columns(ctx: _Ctx) -> list:
    from app.services import gcc_codes
    states = {}
    if ctx.latest:
        try:
            from app.blueprints.layer6.routes import _node_states_for_cycle
            from app.models.layer6 import Layer6ActionQueue, Layer6ExecutionLog, Layer6Momentum
            actions = Layer6ActionQueue.query.filter_by(cycle_id=ctx.latest.id).all()
            logs = Layer6ExecutionLog.query.filter_by(cycle_id=ctx.latest.id).all()
            mom = Layer6Momentum.query.filter_by(simulation_id=ctx.sim.id).order_by(
                Layer6Momentum.snapshot_date.desc()).first()
            states = _node_states_for_cycle(ctx.latest, actions, logs, mom, ctx.config, False)
        except Exception:
            logger.warning('GCC: node states failed', exc_info=True)
    return gcc_codes.how_columns(states)


# ---------------------------------------------------------------------------
# Videos
# ---------------------------------------------------------------------------

SECTIONS = (('Opening', True), ('Wealth Pyramid', False), ('Agents', False), ('Results', False),
            ('Income', False), ('Best Win', False), ('CTA', True))
SECTION_LABELS = {'Wealth Pyramid': 'Your five layers', 'Best Win': 'Best win', 'CTA': 'Call to action'}
FORMATS = (('square', 'LinkedIn post', 'Square 1080×1080'),
           ('landscape', 'Website or bio', 'Landscape 1920×1080'),
           ('vertical', 'Stories', 'Vertical 1080×1920'))


def build_gcc_videos(ctx: _Ctx, run_videos_on: bool) -> dict:
    from app.models.user import User
    text = _text(['gcc_video_intro', 'gcc_video_next_note'])
    s = ctx.settings
    lo, hi = int(s['gcc_overview_min_seconds']), int(s['gcc_overview_max_seconds'])
    user = User.query.get(ctx.user.id)
    trained = bool(user and user.elevenlabs_voice_id)
    paid = bool(user and user.voice_training_paid_at)
    videos = []
    try:
        from app.models.simulation_video import SimulationVideo
        fmt_names = {k: (a, b) for k, a, b in FORMATS}
        for v in SimulationVideo.query.filter_by(simulation_id=ctx.sim.id, user_id=ctx.user.id).order_by(
                SimulationVideo.created_at.desc()).all():
            dur = v.duration_seconds or 0
            name, shape = fmt_names.get(v.format, (v.format.capitalize(), ''))
            videos.append({'id': v.id, 'format': v.format, 'format_name': name, 'shape': shape,
                           'duration': '%d:%02d' % (dur // 60, dur % 60) if dur else '',
                           'off_target': bool(dur) and (dur < lo or dur > hi),
                           'status': v.status, 'embedded': bool(v.embedded_on_bio),
                           'has_video': bool(v.video_path and v.video_path.endswith('.mp4')),
                           'stream_url': '/api/voice/videos/%s/stream' % v.id,
                           'when': _fmt_dt(v.created_at)})
    except Exception:
        logger.warning('GCC: video history failed', exc_info=True)
    replays = []
    if run_videos_on:
        from app.models.layer6 import Layer6Cycle
        recent = Layer6Cycle.query.filter_by(simulation_id=ctx.sim.id).order_by(
            Layer6Cycle.cycle_number.desc()).limit(int(s['gcc_cycles_page_size'])).all()
        vids = _run_videos(ctx.sim.id, [c.id for c in recent])
        for c in recent:
            v = vids.get(c.id)
            if v:
                replays.append({'cycle_id': c.id, 'number': c.cycle_number, 'date': _fmt_date(c.cycle_started_at),
                                'duration': v['duration'], 'ready': v['ready']})
    return {'trained': trained, 'paid': paid, 'videos': videos, 'replays': replays,
            'run_videos_on': run_videos_on, 'target': (lo, hi),
            'sections': [{'value': v, 'label': SECTION_LABELS.get(v, v), 'fixed': fixed} for v, fixed in SECTIONS],
            'formats': [{'value': k, 'name': a, 'shape': b} for k, a, b in FORMATS], 'text': text}
