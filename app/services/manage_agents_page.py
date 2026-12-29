"""Manage agents page view-model, /simulations/<id>/setup (MANAGE_AGENTS_V2_PLAN.md).

build_setup_page() reads stored data only: the agent registry, the simulation's
stored relevance scores and descriptions, its saved picks, completed agents and
saved parameters. It never calls a model.

The same module holds the server-side rules the save endpoints apply, so the
page and the server cannot disagree:

    selection_problems(sim, submitted)   -> agents a save may not add (locked)
    missing_details(sim, picks)          -> picked agents with a required detail
                                            nothing can fill in
    start_from(sim, source, template)    -> the stored AI picks or a template,
                                            cut to what can be picked now
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# Verbs the registry labels start with; the page shows the noun ("Rate Card &
# Capability One-Pager"), as the previous page did.
_LABEL_VERBS = ('Generate ', 'Create ', 'Design ', 'Execute ', 'Build ', 'Research & Submit ', 'Write ')

LAYERS = (1, 2, 3, 4, 5)


def display_name(label: str) -> str:
    out = label or ''
    for verb in _LABEL_VERBS:
        out = out.replace(verb, '')
    return out.strip()


def layer_name(n: int) -> str:
    """'Digital Products' from 'L3 · Digital Products'."""
    from app.services.agent_selector import LAYER_NAMES
    return LAYER_NAMES.get(n, '').split('·')[-1].strip()


# ---------------------------------------------------------------------------
# Shared reads
# ---------------------------------------------------------------------------

def _completed_types(sim_id: str) -> set:
    from app.models.agent_action import AgentAction
    from app.services.agent_registry import resolve_alias
    rows = (AgentAction.query
            .filter_by(simulation_id=sim_id, status=AgentAction.STATUS_COMPLETE)
            .with_entities(AgentAction.action_type).all())
    return {resolve_alias(r.action_type) for r in rows}


def _stored_params(sim_id: str) -> dict:
    """{layer: {key: value}} in one query; layer 0 values apply to every layer
    (AgentContext.get_for_layer's rule)."""
    from app.models.agent_context import AgentContext
    rows = AgentContext.query.filter_by(simulation_id=sim_id).all()
    shared = {r.context_key: r.context_value for r in rows if r.layer_number == 0}
    out = {}
    for n in LAYERS:
        ctx = dict(shared)
        ctx.update({r.context_key: r.context_value for r in rows if r.layer_number == n})
        out[n] = ctx
    return out


class _Guesser:
    """Whether the prefill engine's own rules (expertise zone, resume, platform
    defaults) give a field a value. Those rules read no database rows, so one
    engine answers for every agent."""

    def __init__(self, sim):
        from app.models.resume import Resume
        from app.services.prefill_engine import PrefillEngine
        resume = Resume.query.get(sim.resume_id) if sim.resume_id else None
        self._engine = PrefillEngine(sim, resume, 'rate_card', 1)
        self._memo = {}

    def has_value(self, key: str) -> bool:
        if key not in self._memo:
            try:
                self._memo[key] = bool(self._engine._from_field_rules(key).value)
            except Exception as exc:                      # a broken rule is "no guess"
                logger.debug('prefill rule for %s failed: %s', key, exc)
                self._memo[key] = False
        return self._memo[key]


def _context(sim):
    from app.services.agent_registry import get_all_agents, resolve_alias
    from app.services.agent_selector import _get_layer_unlock_status
    agents = get_all_agents()
    completed = _completed_types(sim.id)
    unlocked = _get_layer_unlock_status(sim, completed)
    by_key = {a['action_type']: a for a in agents}
    return agents, by_key, completed, unlocked, resolve_alias


def saved_picks(sim) -> set | None:
    """The member's saved picks, or None when nothing was ever saved."""
    from app.services.agent_registry import resolve_alias
    saved = sim.selected_agents
    if not saved:
        return None
    return {resolve_alias(a) for a in saved}


def _always_on() -> set:
    from app.services.agent_selector import ROOT_AGENT_ID, TRIGGERED_AGENT_IDS
    return {ROOT_AGENT_ID} | set(TRIGGERED_AGENT_IDS)


def _prereqs(agent: dict) -> list:
    from app.services.agent_registry import ACTION_PREREQUISITES
    return list(ACTION_PREREQUISITES.get(agent['action_type'], agent.get('prerequisites') or []))


def _is_open(agent: dict, picks: set, completed: set, unlocked: dict, by_key: dict) -> bool:
    """Can this agent be picked alongside `picks`? Its layer is unlocked and each
    prerequisite has run or is picked too (the rule the previous page used)."""
    from app.services.agent_selector import TRIGGERED_AGENT_IDS
    if not unlocked.get(agent['layer'], True):
        return False
    if agent['action_type'] in TRIGGERED_AGENT_IDS:
        return True
    return all(p in completed or p in picks for p in _prereqs(agent))


# ---------------------------------------------------------------------------
# Server rules (used by the save endpoints)
# ---------------------------------------------------------------------------

def selection_problems(sim, submitted) -> list:
    """Agents a save may not add: in a locked layer, or missing a prerequisite
    that has neither run nor been submitted with it. Agents already in the
    member's selection are left alone (saved data is never dropped by a save)."""
    from app.services.agent_selector import effective_selection
    agents, by_key, completed, unlocked, resolve_alias = _context(sim)
    picks = {resolve_alias(a) for a in submitted if isinstance(a, str)}
    saved = saved_picks(sim)
    before = saved if saved is not None else effective_selection(sim, agents_flat=agents)
    out = []
    for key in sorted(picks - before - _always_on()):
        agent = by_key.get(key)
        if agent and not _is_open(agent, picks, completed, unlocked, by_key):
            out.append({'action_type': key, 'name': display_name(agent['label']),
                        'reason': lock_reason(agent, picks, completed, unlocked, by_key)})
    return out


def problems_message(problems) -> str:
    """One plain sentence for a refused save."""
    parts = ['%s (%s)' % (p['name'], p['reason']) if p.get('reason') else p['name'] for p in problems]
    return "These can't be turned on yet: %s." % '; '.join(parts)


def lock_reason(agent, picks, completed, unlocked, by_key) -> str:
    from app.services.agent_selector import LAYER_LOCK_CONDITIONS
    n = agent['layer']
    if not unlocked.get(n, True):
        return LAYER_LOCK_CONDITIONS.get(n) or 'Layer %d is locked' % n
    missing = [p for p in _prereqs(agent) if p not in completed and p not in picks]
    names = [display_name(by_key[p]['label']) if p in by_key else p for p in missing]
    return 'Needs ' + ' and '.join(names) if names else ''


def _required_missing(agent, ctx: dict, guesser) -> list:
    out = []
    for f in agent.get('prompt_form', []):
        if f.get('required') and not str(ctx.get(f['key']) or '').strip() and not guesser.has_value(f['key']):
            out.append(f['key'])
    return out


def missing_details(sim, picks=None) -> list:
    """Picked agents in unlocked layers with a required detail that is not saved
    and that the prefill rules cannot fill. Event-triggered agents are skipped:
    the event (the client who replied) supplies their details."""
    from app.services.agent_selector import TRIGGERED_AGENT_IDS
    agents, by_key, completed, unlocked, resolve_alias = _context(sim)
    if picks is None:
        picks = saved_picks(sim) or set()
    picks = {resolve_alias(a) for a in picks}
    params = _stored_params(sim.id)
    guesser = _Guesser(sim)
    out = []
    for agent in agents:
        key = agent['action_type']
        if key not in picks or key in TRIGGERED_AGENT_IDS or not unlocked.get(agent['layer'], True):
            continue
        missing = _required_missing(agent, params[agent['layer']], guesser)
        if missing:
            out.append({'action_type': key, 'name': display_name(agent['label']), 'fields': missing})
    return out


def start_from(sim, source: str, template: str | None = None) -> list | None:
    """The stored AI picks or a template's agents, cut to what can be picked now
    (unlocked layers, prerequisites satisfiable inside the set), plus the agents
    that are always on. None when the source has nothing to offer."""
    from app.services.agent_selector import _PERSONA_DEFAULTS
    agents, by_key, completed, unlocked, resolve_alias = _context(sim)
    if source == 'ai':
        scores = sim.agent_relevance_scores or {}
        wanted = {k for k, v in scores.items() if isinstance(v, dict) and v.get('recommended')}
    elif source == 'template':
        if template not in _PERSONA_DEFAULTS:
            return None
        wanted = set(_PERSONA_DEFAULTS[template])
    else:
        return None
    wanted = {resolve_alias(a) for a in wanted if resolve_alias(a) in by_key}
    if not wanted:
        return None
    picks = set(wanted)
    while True:                                   # drop what can't be picked, until stable
        keep = {a for a in picks if _is_open(by_key[a], picks, completed, unlocked, by_key)}
        if keep == picks:
            break
        picks = keep
    picks |= _always_on()
    order = {a['action_type']: i for i, a in enumerate(agents)}
    return sorted(picks, key=lambda a: order.get(a, 999))


# ---------------------------------------------------------------------------
# View-model
# ---------------------------------------------------------------------------

def build_setup_page(sim_id: str, user) -> dict | None:
    """Everything the Manage agents template needs, as plain data. None when the
    simulation is not this user's."""
    from app.models.simulation import Simulation
    from app.services import legal_text, sim_page_config
    from app.services.simulation_page import LAYER_ICONS       # same icons as /simulations/<id>
    from app.services.agent_selector import (
        LAYER_DESCRIPTIONS, LAYER_LOCK_CONDITIONS, ROOT_AGENT_ID, TRIGGERED_AGENT_IDS,
        _PERSONA_DEFAULTS, calculate_agent_relevance, effective_selection, expertise_zone_names,
        render_description,
    )

    sim = Simulation.query.filter_by(id=sim_id, user_id=user.id).first()
    if sim is None:
        return None
    cfg = sim_page_config.all_settings()
    agents, by_key, completed, unlocked, resolve_alias = _context(sim)

    # Relevance scores: stored; computed (pure keyword scoring, no model) and
    # stored on first view, as the previous page did.
    scores = sim.agent_relevance_scores
    if not scores:
        scores = calculate_agent_relevance(expertise_zone_names(sim), agents)
        sim.agent_relevance_scores = scores
        try:
            from app.extensions import db
            db.session.commit()
        except Exception as exc:
            logger.warning('could not store relevance scores for %s: %s', sim.id, exc)
            from app.extensions import db
            db.session.rollback()
    descriptions = sim.agent_personalized_descriptions or {}

    saved = saved_picks(sim)
    picks = (saved | _always_on()) if saved is not None else effective_selection(sim, scores=scores,
                                                                                 agents_flat=agents)
    params = _stored_params(sim.id)
    guesser = _Guesser(sim)

    rows = []
    for idx, agent in enumerate(agents):
        key = agent['action_type']
        n = agent['layer']
        triggered = key in TRIGGERED_AGENT_IDS
        recommended = bool((scores.get(key) or {}).get('recommended'))
        ctx = params[n]
        fields = []
        for f in agent.get('prompt_form', []):
            value = ctx.get(f['key'])
            fields.append({
                'key': f['key'], 'label': f.get('label', f['key']), 'type': f.get('type', 'text'),
                'options': [str(o) for o in (f.get('options') or [])],
                'required': bool(f.get('required')),
                'value': '' if value is None else str(value),
                'guessable': guesser.has_value(f['key']),
            })
        prereqs = _prereqs(agent)
        rows.append({
            'key': key, 'layer': n, 'index': idx,
            'name': display_name(agent['label']),
            'description': descriptions.get(key) or render_description(
                agent.get('description_template') or agent.get('description', ''), sim.expertise_zone or ''),
            'recommended': recommended, 'root': key == ROOT_AGENT_ID, 'triggered': triggered,
            'picked': key in picks,
            'prereqs': prereqs,
            'prereq_names': {p: display_name(by_key[p]['label']) for p in prereqs if p in by_key},
            'fields': fields,
            'missing': [] if triggered else _required_missing(agent, ctx, guesser),
            'open': _is_open(agent, picks, completed, unlocked, by_key),
        })

    for r in rows:
        r['lock_reason'] = '' if r['open'] else lock_reason(by_key[r['key']], picks, completed, unlocked, by_key)

    # Row order: picked, then recommended, then other available, then locked;
    # ties keep the registry order.
    def rank(r):
        if r['picked']:
            return 0
        if not r['open']:
            return 3
        return 1 if r['recommended'] else 2

    layers = []
    for n in LAYERS:
        mine = [r for r in rows if r['layer'] == n]
        choosable = sorted([r for r in mine if not r['triggered']], key=lambda r: (rank(r), r['index']))
        layers.append({
            'n': n, 'name': layer_name(n), 'icon': LAYER_ICONS.get(n, ''),
            'description': LAYER_DESCRIPTIONS.get(n, ''),
            'unlocked': bool(unlocked.get(n, True)), 'lock_text': LAYER_LOCK_CONDITIONS.get(n, ''),
            'rows': choosable if unlocked.get(n, True) else [],
            'auto_rows': [r for r in mine if r['triggered']] if unlocked.get(n, True) else [],
            'total': len(choosable),
        })

    counts = page_counts(layers)
    if cfg['ma_default_layer'] == 'first_empty':
        empty = [l['n'] for l in layers if l['unlocked'] and counts['layers'][l['n']]['picked'] == 0]
        default_layer = empty[0] if empty else 1
    else:
        default_layer = 1

    ai_available = bool(cfg['ma_show_ai_picks'] and any(
        isinstance(v, dict) and v.get('recommended') for v in (scores or {}).values()))

    text = legal_text.bodies(['ma_intro', 'ma_ai_picks_btn', 'ma_start_note', 'ma_start_note_one', 'ma_auto_label', 'ma_auto_help',
                              'ma_needs_note_one', 'ma_needs_note_many', 'ma_settings_note', 'ma_launch_note'])

    state = {
        'sim_id': sim.id,
        'confirmed': sim.agent_selection_confirmed_at is not None,
        'picks': sorted(picks & {r['key'] for r in rows}),
        'completed': sorted(completed),
        'block_launch': bool(cfg['ma_launch_needs_details']),
        'default_layer': default_layer,
        'layers': [{'n': l['n'], 'name': l['name'], 'unlocked': l['unlocked'], 'lock_text': l['lock_text']}
                   for l in layers],
        'agents': {r['key']: {
            'layer': r['layer'], 'name': r['name'], 'root': r['root'], 'triggered': r['triggered'],
            'recommended': r['recommended'], 'prereqs': r['prereqs'],
            'required': [{'key': f['key'], 'guessable': f['guessable']} for f in r['fields'] if f['required']],
        } for r in rows},
        'text': {'needs_one': legal_text.render(text['ma_needs_note_one']),
                 'needs_many': text['ma_needs_note_many'],
                 'settings': legal_text.render(text['ma_settings_note'])},
    }
    return {
        'sim': sim,
        'role': (sim.name or '').upper(),
        'layers': layers,
        'counts': counts,
        'default_layer': default_layer,
        'ai_available': ai_available,
        'templates': list(_PERSONA_DEFAULTS),
        'text': {k: legal_text.render(v) for k, v in text.items()},
        'state': state,
    }


def page_counts(layers) -> dict:
    """The counts the server renders before the script takes over. The script
    computes the same numbers from the same state (manage_agents.js counts())."""
    per = {}
    total = needs = 0
    with_picks = 0
    for l in layers:
        picked = [r for r in l['rows'] if r['picked']]
        need = [r for r in picked if r['missing']]
        per[l['n']] = {'picked': len(picked), 'needs': len(need), 'total': l['total'],
                       'locked': sum(1 for r in l['rows'] if not r['picked'] and not r['open']),
                       'available': sum(1 for r in l['rows'] if not r['picked'] and r['open'])}
        total += len(picked)
        needs += len(need)
        with_picks += 1 if picked else 0
    empty = [l['n'] for l in layers if l['unlocked'] and per[l['n']]['picked'] == 0]
    return {'layers': per, 'picked': total, 'needs': needs, 'layers_with_picks': with_picks,
            'empty_layers': empty}
