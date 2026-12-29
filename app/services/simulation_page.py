"""View-model for the member's simulation page (SIMULATION_PAGE_V2_PLAN.md).

build_simulation_page(sim, user) returns everything the page template needs in
one dict. It reads only stored data: no model call ever happens on page load
(hard rule 6). Wording comes from legal_text (sp_* keys, counsel DRAFT), every
count / scale / rule from sim_page_config (sp_* platform settings).

Agent states, per layer:
  done     - a complete AgentAction exists (alias-resolved)
  on       - in agent_selector.effective_selection (the Manage Agents truth)
  ready    - on and not done; sub-state running / needs_prereq / ready
  off      - not on; `locked` when its prerequisites are neither complete nor on
             (the selector's own rule) or its layer is still locked
"""
from __future__ import annotations

import math
import re

LAYERS = (1, 2, 3, 4, 5)

# The layer icons the current page shows next to each layer card; kept on the
# new tabs and layer panels (user request 2026-12-28).
LAYER_ICONS = {1: '💼', 2: '🎤', 3: '📖', 4: '📈', 5: '🛡️'}

# The two Rate Card figures the "Your numbers" cards show, in order.
NUMBER_FIELDS = (
    ('rate_card', 'billable_hourly_rate', 'rate'),
    ('rate_card', 'projected_annual_income', 'income'),
)

TEXT_KEYS = (
    'sp_numbers_note', 'sp_numbers_empty', 'sp_confidence_empty', 'sp_numbers_header', 'sp_opps_note',
    'sp_agents_approval', 'sp_bulk_confirm', 'sp_bullets_label',
    'sp_next_generating', 'sp_next_review', 'sp_next_review_btn',
    'sp_next_rate_card', 'sp_next_rate_card_btn', 'sp_next_run', 'sp_next_run_btn',
    'sp_next_turn_on', 'sp_next_turn_on_btn', 'sp_next_working', 'sp_next_working_btn',
)

_GENERATING = ('pending', 'processing', 'streaming')
_RUNNING = ('pending', 'in_progress')

_STOPWORDS = frozenset((
    'and', 'the', 'for', 'with', 'your', 'you', 'from', 'into', 'that', 'this',
    'generate', 'create', 'build', 'draft', 'plan', 'page', 'template', 'one',
))
_SPLIT_CHANNELS = re.compile(r'\s*(?:,|;|/|\band\b|\bor\b)\s*', re.I)
_WORD = re.compile(r'[a-z][a-z0-9]+')


# ---------------------------------------------------------------------------
# Small pure helpers (unit-tested directly)
# ---------------------------------------------------------------------------

def _stem(word: str) -> str:
    word = word.lower()
    if len(word) > 4 and word.endswith('ies'):
        return word[:-3] + 'y'
    if len(word) > 3 and word.endswith('s') and not word.endswith('ss'):
        return word[:-1]
    return word


def tokens(text: str) -> set:
    return {_stem(w) for w in _WORD.findall((text or '').lower())
            if len(w) >= 3 and w not in _STOPWORDS}


def split_channels(platform: str) -> list:
    parts = [p.strip(' .') for p in _SPLIT_CHANNELS.split(platform or '')]
    seen, out = set(), []
    for p in parts:
        if p and p.lower() not in seen:
            seen.add(p.lower())
            out.append(p)
    return out


def round_up(value: float, step: int) -> int:
    step = max(1, int(step or 1))
    return int(math.ceil(max(0.0, float(value or 0)) / step) * step)


def opportunity_scale(streams, fixed_max: int, round_to: int) -> int:
    """Bar scale for one layer's opportunities: the admin's fixed maximum when
    set, else the layer's highest monthly high rounded up (D4)."""
    if fixed_max and int(fixed_max) > 0:
        return int(fixed_max)
    top = max((s.est_monthly_high or s.est_monthly_low or 0 for s in streams), default=0)
    return round_up(top, round_to) if top else 0


def sort_opportunities(streams) -> list:
    """Highest monthly high first; rows without a figure last; then by name."""
    return sorted(streams, key=lambda s: (
        s.est_monthly_high is None and s.est_monthly_low is None,
        -(s.est_monthly_high or s.est_monthly_low or 0),
        (s.name or '').lower(),
    ))


def pct(value, scale) -> float:
    if not scale or value is None:
        return 0.0
    return round(max(0.0, min(100.0, float(value) * 100.0 / float(scale))), 1)


def _opp_bar(low, high, scale) -> dict:
    """Bar geometry in percent of the scale. A one-sided figure draws from 0
    (or from the low end) so a ceiling still shows; at least 1% wide."""
    lo = pct(low, scale) if low is not None else 0.0
    hi = pct(high, scale) if high is not None else lo
    left = lo if low is not None else 0.0
    return {'low': lo, 'high': hi, 'left': left, 'width': round(max(hi - left, 1.0), 1)}


def match_agents(opp_text: str, layer_agents: list, min_score: float, limit: int) -> list:
    """D5: deterministic keyword match of an opportunity against the layer's
    agents. Score = 0.6 x share of the agent label's words found in the
    opportunity + 0.4 x the strongest expertise_relevance keyword it mentions.
    Returns action_types, best first, at most `limit`."""
    opp = tokens(opp_text)
    if not opp:
        return []
    scored = []
    for agent in layer_agents:
        label = tokens(agent.get('label', ''))
        label_share = (len(label & opp) / len(label)) if label else 0.0
        kw = 0.0
        for key, weight in (agent.get('expertise_relevance') or {}).items():
            if tokens(key.replace('_', ' ')) & opp:
                kw = max(kw, float(weight or 0))
        score = round(0.6 * label_share + 0.4 * kw, 4)
        if score >= min_score:
            scored.append((score, agent['action_type']))
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [at for _, at in scored[:limit]]


def layer_badges(layer_states: dict, unlocked: dict, finished_rule: str) -> dict:
    """D2: 'start' on the lowest unlocked layer not finished, 'next' on the
    unlocked layer after it. Locked layers never get a badge.
    layer_states: {n: {'on': int, 'done_on': int, 'done': int}}"""
    def finished(n):
        st = layer_states.get(n) or {}
        if finished_rule == 'any_done':
            return st.get('done', 0) > 0
        return st.get('on', 0) > 0 and st.get('done_on', 0) >= st.get('on', 0)

    open_layers = [n for n in LAYERS if unlocked.get(n)]
    badges = {n: None for n in LAYERS}
    pending = [n for n in open_layers if not finished(n)]
    if pending:
        start = pending[0]
        badges[start] = 'start'
        later = [n for n in open_layers if n > start]
        if later:
            badges[later[0]] = 'next'
    for n in open_layers:
        if badges[n] is None and finished(n):
            badges[n] = 'finished'
    return badges


def default_layer(requested, badges: dict, unlocked: dict, available: set, rule: str) -> int:
    """D3: ?layer=N when it is a generated layer, else the admin rule."""
    try:
        n = int(requested)
        if n in available:
            return n
    except (TypeError, ValueError):
        pass
    want = {'start': 'start', 'next': 'next'}.get(rule)
    if want:
        for n in LAYERS:
            if badges.get(n) == want and n in available:
                return n
        if want == 'next':
            for n in LAYERS:
                if badges.get(n) == 'start' and n in available:
                    return n
    for n in LAYERS:
        if n in available:
            return n
    return 1


def choose_next_step(*, generating: bool, pending_approvals: int, review_url: str,
                     has_numbers: bool, rate_card_done: bool, ready_by_layer: dict,
                     on_by_layer: dict, unlocked: dict, gcc_url: str) -> dict:
    """D1 priority. Returns {'kind', 'layer', 'n', 'url'}."""
    if generating:
        return {'kind': 'generating', 'layer': None, 'n': 0, 'url': None}
    if pending_approvals:
        return {'kind': 'review', 'layer': None, 'n': pending_approvals, 'url': review_url}
    if not has_numbers and not rate_card_done:
        return {'kind': 'rate_card', 'layer': 1, 'n': 1, 'url': None}
    for n in LAYERS:
        if unlocked.get(n) and ready_by_layer.get(n):
            return {'kind': 'run', 'layer': n, 'n': ready_by_layer[n], 'url': None}
    for n in LAYERS:
        if unlocked.get(n) and not on_by_layer.get(n):
            return {'kind': 'turn_on', 'layer': n, 'n': 0, 'url': None}
    return {'kind': 'working', 'layer': None, 'n': 0, 'url': gcc_url}


# ---------------------------------------------------------------------------
# Data readers
# ---------------------------------------------------------------------------

def _pending_approvals(sim_id: str, action_ids: list) -> tuple:
    """(count, single_artifact_id_or_None) across the three approval sources."""
    from app.models.layer6 import Layer6ActionQueue
    from app.models.agent_plan import AgentPlan, PlanStep
    from app.models.artifact_exec import ArtifactUnit
    from app.extensions import db

    escalated = Layer6ActionQueue.query.filter_by(
        simulation_id=sim_id, status=Layer6ActionQueue.STATUS_ESCALATED).count()

    steps = db.session.query(PlanStep.id).join(
        AgentPlan, AgentPlan.id == PlanStep.plan_id,
    ).filter(
        AgentPlan.simulation_id == sim_id,
        AgentPlan.status != AgentPlan.STATUS_SUPERSEDED,
        PlanStep.approval_status == PlanStep.APPROVAL_PENDING,
    ).count()

    artifact_counts = {}
    if action_ids:
        rows = db.session.query(ArtifactUnit.artifact_id, db.func.count(ArtifactUnit.id)).filter(
            ArtifactUnit.artifact_id.in_(action_ids),
            ArtifactUnit.kind == ArtifactUnit.KIND_VARIANT,
            ArtifactUnit.status == ArtifactUnit.STATUS_DRAFT,
        ).group_by(ArtifactUnit.artifact_id).all()
        artifact_counts = {aid: int(c) for aid, c in rows}

    total = escalated + steps + sum(artifact_counts.values())
    single = None
    if not escalated and not steps and len(artifact_counts) == 1:
        single = next(iter(artifact_counts))
    return total, single


def _numbers(sim_id: str, pad_pct: int, text: dict) -> dict:
    from app.services import calibration_service as cal
    from app.models.calibration import TIER_LABELS, TIER_ORDER

    enabled = cal.is_enabled()
    runs = cal.runs_for_simulation(sim_id) if enabled else []
    by_key = {(r.agent_key, r.output_field): r for r in runs}

    cards, tiers = [], []
    for agent_key, field, slot in NUMBER_FIELDS:
        run = by_key.get((agent_key, field))
        if run is None:
            cards.append({'slot': slot, 'has_data': False, 'empty_text': text['sp_numbers_empty']})
            continue
        low, mid, high = float(run.cal_low), float(run.cal_mid), float(run.cal_high)
        scale = high * (1 + max(0, int(pad_pct)) / 100.0) if high > 0 else 0
        tiers.append(run.confidence_tier)
        cards.append({
            'slot': slot,
            'has_data': True,
            'label': run.field_label,
            'unit': run.unit,
            'low': cal.format_value(low, run.unit),
            'mid': cal.format_value(mid, run.unit),
            'high': cal.format_value(high, run.unit),
            'bar': {'low': pct(low, scale), 'mid': pct(mid, scale), 'high': pct(high, scale),
                    'width': round(max(pct(high, scale) - pct(low, scale), 1.0), 1)},
            'tier': run.confidence_tier,
            'tier_label': TIER_LABELS.get(run.confidence_tier, run.confidence_tier),
            'sources_url': ('/simulations/{}/artifacts/{}'.format(sim_id, run.action_id)
                            if run.action_id else None),
        })

    confidence = None
    if tiers:
        # Show the weakest tier among the cards: never overstate.
        weakest = min(tiers, key=lambda t: TIER_ORDER.index(t) if t in TIER_ORDER else -1)
        src = next((c['sources_url'] for c in cards if c.get('sources_url')), None)
        confidence = {'tier': weakest, 'label': TIER_LABELS.get(weakest, weakest),
                      'note': text['sp_numbers_note'], 'sources_url': src}
    return {'enabled': enabled, 'has_data': bool(tiers), 'cards': cards, 'confidence': confidence}


def _prospect_tiers(sim) -> dict:
    """The prospect-count choices of the Configure & Run panel, as the old /pyramid endpoint
    gave them (SIM-REQ-PROSPECT-001); prices come from Admin pricing."""
    from app.services.pricing_service import format_price_usd, get_prospect_tier_config
    cfg = get_prospect_tier_config(effective=True)
    current = sim.prospect_tier or 1
    counts = {1: cfg['tier1_count'], 2: cfg['tier2_count'], 3: cfg['tier3_count']}
    prices = {1: 0, 2: cfg['tier2_price_cents'], 3: cfg['tier3_price_cents']}
    options = []
    for t in (1, 2, 3):
        delta = max(0, prices[t] - prices.get(current, 0)) if t > current else 0
        options.append({'tier': t, 'count': counts[t], 'cumulative_price_cents': prices[t],
                        'delta_cents': delta, 'delta_usd': format_price_usd(delta) if delta else None,
                        'is_current': t == current})
    return {'current': current, 'options': options}


# ---------------------------------------------------------------------------
# The view-model
# ---------------------------------------------------------------------------

def build_simulation_page(sim, user, requested_layer=None, can_edit: bool = None) -> dict:
    from app.models.agent_action import AgentAction
    from app.services import agent_selector, legal_text, layer_summary, sim_page_config
    from app.services.agent_registry import (
        ACTION_PREREQUISITES, get_all_agents, resolve_alias)

    cfg = sim_page_config.all_settings()
    raw_text = legal_text.bodies(TEXT_KEYS)
    text = {k: legal_text.render(v) for k, v in raw_text.items()}

    is_owner = bool(user) and sim.user_id == getattr(user, 'id', None)
    can_edit = is_owner if can_edit is None else bool(can_edit)

    agents_flat = get_all_agents()
    agent_by_type = {a['action_type']: a for a in agents_flat}
    scores = agent_selector.relevance_scores(sim, agents_flat)
    selection = agent_selector.effective_selection(sim, scores=scores, agents_flat=agents_flat)
    descriptions = sim.agent_personalized_descriptions or {}

    actions = AgentAction.query.filter_by(simulation_id=sim.id).order_by(
        AgentAction.created_at.asc()).all()
    done = {resolve_alias(a.action_type) for a in actions if a.status == AgentAction.STATUS_COMPLETE}
    running = {resolve_alias(a.action_type) for a in actions if a.status in _RUNNING}
    latest = {}
    for a in actions:  # ascending, so the last one wins
        latest[resolve_alias(a.action_type)] = a

    unlocked = agent_selector._get_layer_unlock_status(sim, done)
    layer_rows = {l.layer_number: l for l in sim.layers}
    generating = sim.status in _GENERATING

    # ---- per-layer agent states --------------------------------------------
    rec_n = int(cfg['sp_recommended_n'])
    states, on_by_layer, ready_by_layer = {}, {}, {}
    sidebars = {}
    for n in LAYERS:
        layer_agents = [a for a in agents_flat if a.get('layer') == n]
        rows = []
        for agent in layer_agents:
            at = agent['action_type']
            prereqs = ACTION_PREREQUISITES.get(at, [])
            is_on = at in selection
            is_done = at in done
            is_root = at == agent_selector.ROOT_AGENT_ID
            is_triggered = at in agent_selector.TRIGGERED_AGENT_IDS
            prereqs_met = all(p in done for p in prereqs)
            prereqs_on = all(p in selection for p in prereqs)
            agent_locked = not prereqs_met and not prereqs_on and not is_triggered
            layer_locked = not unlocked.get(n, True)
            locked = (agent_locked or layer_locked) and not is_on

            if is_done:
                state = 'done'
            elif is_on:
                state = 'ready'
            else:
                state = 'off'
            if at in running:
                run_state = 'running'
            elif is_on and not prereqs_met:
                run_state = 'needs_prereq'
            elif is_on:
                run_state = 'ready'
            else:
                run_state = None

            lock_text = None
            if locked:
                if layer_locked:
                    lock_text = agent_selector.LAYER_LOCK_CONDITIONS.get(n)
                else:
                    missing = [p for p in prereqs if p not in done and p not in selection]
                    names = [agent_by_type.get(p, {}).get('label', p) for p in missing]
                    lock_text = 'Unlocks after {} is on'.format(' and '.join(names)) if names else None

            last = latest.get(at)
            info = scores.get(at, {})
            rows.append({
                'action_type': at,
                'label': agent.get('label', at),
                'description': descriptions.get(at, agent.get('description', '')),
                'state': state,
                'run_state': run_state,
                'is_on': is_on,
                'is_done': is_done,
                'always_on': is_root or is_triggered,
                'triggered': is_triggered,
                'locked': locked,
                'lock_text': lock_text,
                'score': float(info.get('score', 0.0) or 0.0),
                'recommended': False,  # set below
                'prompt_form': agent.get('prompt_form', []),
                'last_inputs': (last.user_inputs or {}) if last else {},
                'artifact_id': last.id if (last and last.status == AgentAction.STATUS_COMPLETE) else None,
                'missing_prereqs': [p for p in prereqs if p not in done],
                'missing_labels': [agent_by_type.get(p, {}).get('label', p) for p in prereqs if p not in done],
                'artifact_url': ('/simulations/{}/artifacts/{}'.format(sim.id, last.id)
                                 if (last and last.status == AgentAction.STATUS_COMPLETE) else None),
            })

        # Recommended: on the selector's list, in this layer, not on, not locked;
        # best score first, capped at N.
        candidates = sorted(
            (r for r in rows if not r['is_on'] and not r['locked']
             and scores.get(r['action_type'], {}).get('recommended')),
            key=lambda r: (-r['score'], r['label']))
        rec_ids = [r['action_type'] for r in candidates[:rec_n]]
        for r in rows:
            r['recommended'] = r['action_type'] in rec_ids

        order = {'rec': 0, 'on': 1, 'open': 2, 'locked': 3}

        def group(r):
            if r['recommended']:
                return 'rec'
            if r['is_on']:
                return 'on'
            return 'locked' if r['locked'] else 'open'
        rows.sort(key=lambda r: (order[group(r)], r['label'].lower()))

        on = [r for r in rows if r['is_on']]
        # Badges ignore event-triggered agents: they run when their event fires,
        # so they must not keep a layer "unfinished" forever.
        on_core = [r for r in on if not r['triggered']]
        states[n] = {
            'on': len(on),
            'done_on': sum(1 for r in on if r['is_done']),
            'done': sum(1 for r in rows if r['is_done']),
            'on_core': len(on_core),
            'done_on_core': sum(1 for r in on_core if r['is_done']),
        }
        on_by_layer[n] = len(on)
        # Event-triggered agents run when their event fires, not on a click.
        ready_by_layer[n] = sum(1 for r in on if not r['is_done'] and not r['triggered']
                                and r['run_state'] == 'ready')
        sidebars[n] = {
            'agents': rows,
            'on': len(on),
            'total': len(rows),
            'recommended_ids': rec_ids,
            'bulk_confirm': legal_text.render(raw_text['sp_bulk_confirm'], n=len(rec_ids)),
            'approval_note': text['sp_agents_approval'],
        }

    # ---- tabs, badges, default layer ---------------------------------------
    badges = layer_badges({k: {'on': v['on_core'], 'done_on': v['done_on_core'], 'done': v['done']}
                           for k, v in states.items()}, unlocked, cfg['sp_badge_finished_rule'])
    available = set(layer_rows) or set(LAYERS)
    active = default_layer(requested_layer, badges, unlocked, available, cfg['sp_default_layer'])
    taglines = cfg['sp_layer_taglines']

    tabs = []
    for n in LAYERS:
        st = states[n]
        tabs.append({
            'layer': n,
            'name': agent_selector.LAYER_NAMES.get(n, 'Layer {}'.format(n)),
            'short_name': agent_selector.LAYER_NAMES.get(n, '').split('·')[-1].strip(),
            'tagline': taglines.get(str(n), ''),
            'icon': LAYER_ICONS.get(n, ''),
            'badge': badges.get(n),
            'locked': not unlocked.get(n, True),
            'lock_text': agent_selector.LAYER_LOCK_CONDITIONS.get(n) if not unlocked.get(n, True) else None,
            'generated': n in layer_rows,
            # done + waiting (on, not done) + off (not on, not done) = total
            'counts': {'done': st['done'], 'waiting': st['on'] - st['done_on'],
                       'off': sidebars[n]['total'] - st['on'] - (st['done'] - st['done_on']),
                       'on': st['on'], 'total': sidebars[n]['total'],
                       'ready_to_run': ready_by_layer[n]},
            'active': n == active,
        })

    # ---- layer panels ------------------------------------------------------
    match_min = float(cfg['sp_agent_match_min'])
    panels = []
    for n in LAYERS:
        row = layer_rows.get(n)
        tab = tabs[n - 1]
        if row is None:
            panels.append({'layer': n, 'generated': False, 'tab': tab, 'sidebar': sidebars[n]})
            continue
        summary = row.analysis or {}
        if not summary.get('bullets'):
            summary = layer_summary.from_narrative(row.ai_narrative, int(cfg['sp_bullets_count'])) or {}
        streams = list(row.income_streams)
        scale = opportunity_scale(streams, cfg['sp_opp_scale_max_usd'], cfg['sp_opp_scale_round_usd'])
        layer_agents = [a for a in agents_flat if a.get('layer') == n]
        opps = []
        for s in sort_opportunities(streams):
            fmt = [p for p in (
                (s.automation_level or '').replace('_', ' ').capitalize() or None,
                'Launch in {} weeks'.format(s.launch_timeline_weeks) if s.launch_timeline_weeks else None,
            ) if p]
            matched = match_agents(' '.join(filter(None, (s.name, s.description, s.platform))),
                                   layer_agents, match_min, rec_n)
            opps.append({
                'id': s.id,
                'name': s.name,
                'description': s.description,
                'channels': split_channels(s.platform),
                'low': s.est_monthly_low,
                'high': s.est_monthly_high,
                'bar': _opp_bar(s.est_monthly_low, s.est_monthly_high, scale),
                'reasoning': s.ai_reasoning,
                'evidence': s.deliverable_refs or [],
                'format': ' · '.join(fmt),
                'agents': matched or list(sidebars[n]['recommended_ids']),
                'agents_matched': bool(matched),
            })
        priority = row.priority_score or 0
        panels.append({
            'layer': n,
            'generated': True,
            'tab': tab,
            'short_name': tab['short_name'],
            'eyebrow': tab['tagline'],
            'icon': tab['icon'],
            'headline': summary.get('headline') or tab['short_name'],
            'bullets': summary.get('bullets') or [],
            'bullets_source': summary.get('source'),
            'narrative': row.ai_narrative,
            'priority': 'high' if priority >= 0.7 else 'medium',
            'opportunities': opps,
            'opp_scale': scale,
            'opp_note': legal_text.render(raw_text['sp_opps_note'], scale='${:,}'.format(scale)),
            'sidebar': sidebars[n],
        })

    # ---- numbers + next step -----------------------------------------------
    numbers = _numbers(sim.id, cfg['sp_number_scale_pad_pct'], text)
    numbers['header_note'] = text['sp_numbers_header']

    next_step = None
    if can_edit and cfg['sp_next_step_enabled']:
        count, single = _pending_approvals(sim.id, [a.id for a in actions])
        review_url = ('/simulations/{}/artifacts/{}'.format(sim.id, single) if single
                      else '/simulations/{}/gcc?tab=today#needs-you'.format(sim.id))
        step = choose_next_step(
            generating=generating, pending_approvals=count, review_url=review_url,
            has_numbers=numbers['has_data'], rate_card_done=agent_selector.ROOT_AGENT_ID in done,
            ready_by_layer=ready_by_layer, on_by_layer=on_by_layer, unlocked=unlocked,
            gcc_url='/simulations/{}/gcc'.format(sim.id))
        kind = step['kind']
        vals = {'n': step['n'], 'layer': step['layer']}
        step['text'] = legal_text.render(raw_text['sp_next_' + kind], **vals)
        btn_key = 'sp_next_{}_btn'.format(kind)
        step['button'] = legal_text.render(raw_text[btn_key], **vals) if btn_key in raw_text else None
        next_step = step

    # ---- what the browser needs: the slide-over agents, the selection the
    # switches write back through PUT /agents, and the prospect tiers ---------
    from app.services import integration_registry
    from app.services.agent_registry import CONTACT_AGENTS
    agents_js = {}
    any_running = False
    for n in LAYERS:
        for r in sidebars[n]['agents']:
            meta = agent_by_type.get(r['action_type'], {})
            agents_js[r['action_type']] = {
                'action_type': r['action_type'],
                'label': r['label'],
                'description': r['description'],
                'layer': n,
                'state': r['state'],
                'run_state': r['run_state'],
                'prompt_form': r['prompt_form'],
                'last_inputs': r['last_inputs'] if can_edit else {},
                'artifact_id': r['artifact_id'],
                'contact': r['action_type'] in CONTACT_AGENTS,
                'integrations': [integration_registry.display_name(k) for k in meta.get('integrations', [])],
            }
            any_running = any_running or r['run_state'] == 'running'

    prospect = None
    if can_edit:
        prospect = _prospect_tiers(sim)

    return {
        'sim': {
            'id': sim.id,
            'name': sim.name,
            'status': sim.status,
            'expertise_zone': sim.expertise_zone,
            'created_at': sim.created_at,
            'generating': generating,
            'complete': sim.status == 'complete',
            'confirmed': sim.agent_selection_confirmed_at is not None,
            'prospect_tier': sim.prospect_tier or 1,
        },
        'is_owner': is_owner,
        'can_edit': can_edit,
        'selection': sorted(selection),
        'agents_js': agents_js,
        'any_running': any_running,
        'prospect': prospect,
        'settings': cfg,
        'text': text,
        'numbers': numbers,
        'next_step': next_step,
        'tabs': tabs,
        'active_layer': active,
        'layers': panels,
    }
