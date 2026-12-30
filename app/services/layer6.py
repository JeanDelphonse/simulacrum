"""
Layer 6 Autonomous Growth Orchestrator service.

Implements:
  - Explore/Exploit phase management
  - Dependency graph (DAG) scheduling via Weighted Shortest Job First
  - Bayesian outcome tracking (beta distribution per income stream)
  - Autonomy boundary enforcement
  - Re-calibration event detection
"""
from __future__ import annotations
import logging
import math
from datetime import datetime, date, timedelta
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Redis lock helpers (FR-ORCH-04)
# ---------------------------------------------------------------------------

def _acquire_cycle_lock(simulation_id: str) -> bool:
    try:
        from flask import current_app
        redis_url = current_app.config.get('REDIS_URL')
        if not redis_url:
            return True  # No Redis — allow cycle, no concurrent protection
        import redis as _redis
        r = _redis.from_url(redis_url)
        result = r.set(f'l6_cycle_lock:{simulation_id}', '1', nx=True, ex=600)
        return bool(result)
    except Exception as exc:
        logger.warning('Redis cycle lock acquire failed: %s', exc)
        return True  # Fail open — don't block cycle on Redis error


def _release_cycle_lock(simulation_id: str) -> None:
    try:
        from flask import current_app
        redis_url = current_app.config.get('REDIS_URL')
        if not redis_url:
            return
        import redis as _redis
        r = _redis.from_url(redis_url)
        r.delete(f'l6_cycle_lock:{simulation_id}')
    except Exception as exc:
        logger.warning('Redis cycle lock release failed: %s', exc)


# ---------------------------------------------------------------------------
# Adaptive dispatch window (FR-ORCH-07)
# ---------------------------------------------------------------------------

CADENCE_MINUTES = {
    'every_12h': 720, 'daily': 1440, 'every_3_days': 4320,
    'every_48h': 2880, 'every_72h': 4320, 'every_168h': 10080, 'weekly': 10080,
}


def _dispatch_window_minutes(cadence: str) -> float:
    interval = CADENCE_MINUTES.get(cadence, 1440)
    return max(interval * 0.8, 360)  # max(80%, 6h)


# ---------------------------------------------------------------------------
# Cold start (FR-ORCH-08, FR-ORCH-09)
# ---------------------------------------------------------------------------

# Load cold-start priors and sequence from config/agents.json (FR-MAP-01).
# Fall back to hardcoded values if the registry is unavailable at import time.
try:
    from app.services.agent_registry import (
        COLD_START_PRIORS as COLD_START_PRIORS,
        COLD_START_SEQUENCE as COLD_START_SEQUENCE,
    )
except Exception:
    COLD_START_PRIORS = {
        'rate_card': 0.80, 'linkedin_optimization': 0.75, 'booking_page': 0.70,
        'cold_email_campaign': 0.65, 'consulting_outreach': 0.60, 'outreach_email': 0.55,
        'role_search': 0.50, 'speaking_proposals': 0.48, 'group_coaching': 0.45,
        'workshop_curriculum': 0.42, 'course_curriculum': 0.40, 'sales_page': 0.38,
        'ebook_outline': 0.35, 'seo_content_calendar': 0.33, 'launch_sequence': 0.30,
        'referral_network': 0.28, 'membership': 0.23, 'affiliate_program': 0.20,
        'newsletter': 0.20, 'video_podcast': 0.18, 'saas_product_spec': 0.18,
        'income_allocation': 0.15, 'projections': 0.15, 'real_estate_strategy': 0.15,
        'tax_optimization': 0.15, 'entity_structure': 0.13,
        'investment_policy': 0.13, 'fund_recommendations': 0.10, 'dca_schedule': 0.05,
    }
    COLD_START_SEQUENCE = [
        'rate_card', 'linkedin_optimization', 'booking_page',
        'cold_email_campaign', 'consulting_outreach',
    ]

# Trust level presets (ENH-09)
TRUST_PRESETS = {
    'full_auto': {
        'email': True, 'email_funnels': True, 'linkedin': True,
        'calendar': True, 'content_publishing': True,
    },
    'balanced': {
        'email': True, 'email_funnels': True, 'linkedin': False,
        'calendar': False, 'content_publishing': False,
    },
    'review_all': {
        'email': False, 'email_funnels': False, 'linkedin': False,
        'calendar': False, 'content_publishing': False,
    },
}


def seed_cold_start_priors(simulation_id: str) -> None:
    from app.extensions import db
    from app.models.bayesian import BayesianPosterior
    for action_type, prior_value in COLD_START_PRIORS.items():
        key = f'yield:{action_type}'
        existing = BayesianPosterior.query.filter_by(
            simulation_id=simulation_id, posterior_key=key
        ).first()
        if not existing:
            db.session.add(BayesianPosterior(
                simulation_id=simulation_id,
                posterior_key=key,
                value=prior_value,
                # Encode the prior as Beta pseudo-counts of strength 4 so later
                # Beta-Binomial updates start from this belief, not from 0.5.
                alpha_count=prior_value * (PRIOR_ALPHA + PRIOR_BETA),
                beta_count=(1.0 - prior_value) * (PRIOR_ALPHA + PRIOR_BETA),
            ))
    try:
        db.session.commit()
    except Exception as exc:
        logger.warning('Cold start prior seeding failed: %s', exc)
        db.session.rollback()


def _is_cold_start(simulation_id: str) -> bool:
    from app.models.layer6 import Layer6Cycle
    return not Layer6Cycle.query.filter_by(simulation_id=simulation_id).first()


# ---------------------------------------------------------------------------
# Phase helpers
# ---------------------------------------------------------------------------

def _months_since(created_at: datetime) -> int:
    now = datetime.utcnow()
    return (now.year - created_at.year) * 12 + (now.month - created_at.month)


EXPLORE_CYCLES = 19
TRANSITION_CYCLES = 3

# The member's Explore/Focus switch (PUT /layer6/phase) stores its choice in
# Layer6Config.explore_phase_end_month: 0 = focus now, 99 = keep exploring. Any
# other value (the column default is 3, never set by a screen) means "no choice
# made": the schedule below applies.
PHASE_FORCE_EXPLOIT = 0
PHASE_FORCE_EXPLORE = 99


def phase_override(config) -> str | None:
    """'exploit' or 'explore' when the member has used the switch, else None."""
    if config is None or config.explore_phase_end_month is None:
        return None
    end = int(config.explore_phase_end_month)
    if end == PHASE_FORCE_EXPLOIT:
        return 'exploit'
    if end >= PHASE_FORCE_EXPLORE:
        return 'explore'
    return None


def determine_phase(simulation_id: str, cycle_number: int, config=None) -> str:
    """The phase for a cycle. The member's switch wins; otherwise explore for
    EXPLORE_CYCLES cycles, shift for TRANSITION_CYCLES, then focus (re-exploring
    if yield drops). Pass config when the caller already has it."""
    if config is None:
        from app.models.layer6 import Layer6Config
        config = Layer6Config.query.filter_by(simulation_id=simulation_id).first()
    forced = phase_override(config)
    if forced:
        return forced
    if cycle_number <= EXPLORE_CYCLES:
        return 'explore'
    if cycle_number <= EXPLORE_CYCLES + TRANSITION_CYCLES:
        return 'transition'
    # Re-explore trigger: trailing-3-cycle yield avg < 50% of peak
    if _should_re_explore(simulation_id):
        return 'explore'
    return 'exploit'


# ---------------------------------------------------------------------------
# Lifecycle phase helpers (SIM-REQ-LIFECYCLE-001)
# ---------------------------------------------------------------------------

def _detect_convergence(simulation_id: str, config) -> bool:
    """FR-LIFE-03/04: True when top-5 agents all have posterior delta < convergence_delta
    for convergence_consecutive consecutive cycles."""
    from app.models.layer6 import Layer6Cycle, CyclePosteriorSnapshot

    consec = int(config.convergence_consecutive)
    delta_threshold = float(config.convergence_delta)

    # Need consec+1 cycles to compute consec deltas
    cycles = Layer6Cycle.query.filter_by(simulation_id=simulation_id).filter(
        Layer6Cycle.cycle_completed_at.isnot(None)
    ).order_by(Layer6Cycle.cycle_number.desc()).limit(consec + 1).all()

    if len(cycles) < consec + 1:
        return False

    # Build {cycle_id: {action_type: posterior_value}}
    cycle_posteriors = {}
    for cyc in cycles:
        snaps = CyclePosteriorSnapshot.query.filter_by(
            simulation_id=simulation_id, cycle_id=cyc.id,
        ).all()
        cycle_posteriors[cyc.id] = {s.action_type: float(s.posterior_value) for s in snaps}

    # Top 5 action types by most recent cycle's posterior
    latest_map = cycle_posteriors.get(cycles[0].id, {})
    if not latest_map:
        return False
    top5 = sorted(latest_map, key=lambda k: latest_map[k], reverse=True)[:5]
    if len(top5) < 5:
        return False

    # Check all consec deltas for all top-5 agents
    ordered_cycles = list(reversed(cycles))  # oldest → newest
    for action_type in top5:
        for i in range(len(ordered_cycles) - 1):
            prev_val = cycle_posteriors.get(ordered_cycles[i].id, {}).get(action_type, 0.0)
            next_val = cycle_posteriors.get(ordered_cycles[i + 1].id, {}).get(action_type, 0.0)
            if abs(next_val - prev_val) >= delta_threshold:
                return False
    return True


def _transition_to_maintenance(simulation_id: str, sim, config, reason: str) -> None:
    """Write lifecycle_phase = 'maintenance', update cadence, log the event."""
    from app.extensions import db
    from app.models.layer6 import Layer6ExecutionLog

    sim.lifecycle_phase = sim.LIFECYCLE_MAINTENANCE
    config.cadence = 'every_168h'  # weekly
    log = Layer6ExecutionLog(
        simulation_id=simulation_id,
        event_type=Layer6ExecutionLog.EVENT_LIFECYCLE_TRANSITION,
        actor=Layer6ExecutionLog.ACTOR_ORCHESTRATOR,
        reasoning=f'Transitioned to Maintenance phase. Reason: {reason}. Cadence set to weekly (168h).',
    )
    db.session.add(log)
    db.session.commit()
    logger.info('Simulation %s transitioned to Maintenance: %s', simulation_id, reason)


def _apply_lifecycle_config_defaults(cfg) -> None:
    """Read PlatformSetting defaults and write to Layer6Config at creation time (FR-LIFE-12)."""
    from app.models.platform_settings import PlatformSetting
    cfg.active_cycle_limit = int(PlatformSetting.get('lc_active_cycle_limit', 30))
    cfg.maintenance_frequency_hours = int(PlatformSetting.get('lc_maintenance_frequency_hours', 168))
    cfg.convergence_delta = float(PlatformSetting.get('lc_convergence_delta', 0.02))
    cfg.convergence_consecutive = int(PlatformSetting.get('lc_convergence_consecutive', 3))
    cfg.convergence_min_cycles = int(PlatformSetting.get('lc_convergence_min_cycles', 15))
    cfg.maintenance_dispatch_threshold = float(PlatformSetting.get('lc_maintenance_dispatch_threshold', 0.70))


def _check_lifecycle_transitions(simulation_id: str, sim, config, cycle_number: int) -> None:
    """FR-LIFE-02/03/04: evaluate and apply lifecycle phase transitions after a cycle completes."""
    if sim.lifecycle_phase != sim.LIFECYCLE_ACTIVE:
        return  # Already transitioned — nothing to do

    # FR-LIFE-02: cycle limit reached
    if cycle_number >= int(config.active_cycle_limit):
        _transition_to_maintenance(
            simulation_id, sim, config,
            f'Cycle limit reached ({cycle_number}/{config.active_cycle_limit})',
        )
        return

    # FR-LIFE-03/04: convergence detected after minimum cycles
    if cycle_number >= int(config.convergence_min_cycles):
        if _detect_convergence(simulation_id, config):
            # Log convergence detection separately
            from app.extensions import db
            from app.models.layer6 import Layer6ExecutionLog
            conv_log = Layer6ExecutionLog(
                simulation_id=simulation_id,
                event_type=Layer6ExecutionLog.EVENT_CONVERGENCE_DETECTED,
                actor=Layer6ExecutionLog.ACTOR_ORCHESTRATOR,
                reasoning=f'Posterior convergence detected at cycle {cycle_number}.',
            )
            db.session.add(conv_log)
            db.session.commit()
            _transition_to_maintenance(
                simulation_id, sim, config,
                f'Posterior convergence detected at cycle {cycle_number}',
            )


def _should_re_explore(simulation_id: str) -> bool:
    from app.models.layer6 import Layer6Cycle, Layer6Outcome
    cycles = Layer6Cycle.query.filter_by(simulation_id=simulation_id).order_by(
        Layer6Cycle.cycle_number.desc()
    ).all()
    if len(cycles) < 4:
        return False

    def _cycle_yield(cyc):
        outs = Layer6Outcome.query.filter_by(simulation_id=simulation_id).filter(
            Layer6Outcome.created_at >= cyc.cycle_started_at,
            Layer6Outcome.created_at <= (cyc.cycle_completed_at or cyc.cycle_started_at),
        ).all()
        proj = sum(float(o.projected_income or 0) for o in outs) or 1
        actual = sum(float(o.actual_income or 0) for o in outs)
        return actual / proj

    trailing = [_cycle_yield(c) for c in cycles[:3]]
    peak = max(_cycle_yield(c) for c in cycles)
    return (sum(trailing) / 3) < (peak * 0.50)


# ---------------------------------------------------------------------------
# Bayesian scoring (Beta distribution on yield probability)
# ---------------------------------------------------------------------------

PRIOR_ALPHA = 2.0
PRIOR_BETA = 2.0


def _beta_mean(alpha: float, beta: float) -> float:
    return alpha / (alpha + beta)


def _compute_posterior(outcomes: list[dict], prior_mean: float = None) -> tuple[float, float]:
    """Update a Beta prior with observed successes/failures from outcome history.

    prior_mean is the agent's cold_start_prior from agents.json, encoded at the
    same strength (4 pseudo-counts) as the flat Beta(2, 2). Outcomes are only
    recorded per layer, so without it every agent in a layer shared one yield
    estimate and dispatch order within a layer was decided by noise.
    """
    strength = PRIOR_ALPHA + PRIOR_BETA
    if prior_mean is None:
        alpha, beta = PRIOR_ALPHA, PRIOR_BETA
    else:
        prior_mean = min(max(float(prior_mean), 0.01), 0.99)
        alpha, beta = prior_mean * strength, (1.0 - prior_mean) * strength
    for o in outcomes:
        actual = float(o.get('actual_income', 0))
        projected = float(o.get('projected_income', 1) or 1)
        ratio = min(actual / projected, 2.0)  # Cap at 2× to avoid outlier domination
        alpha += ratio
        beta += max(0, 1 - ratio)
    return alpha, beta


PHASE_WEIGHTS = {
    'explore':    {'yield': 0.20, 'noise': 0.40, 'dependency': 0.30, 'layer': 0.10, 'cost': 0.00},
    'transition': {'yield': 0.40, 'noise': 0.15, 'dependency': 0.25, 'layer': 0.10, 'cost': 0.10},
    'exploit':    {'yield': 0.50, 'noise': 0.00, 'dependency': 0.25, 'layer': 0.10, 'cost': 0.15},
}


def score_action(action_type: str, source_layer: int, outcomes_for_layer: list[dict],
                 unblocks_count: int, phase: str, layer_index: int,
                 _noise_seed: float = None, signal_posterior: float = None) -> float:
    """
    Phase-dependent Bayesian priority score for an action.

    signal_posterior: mean of this action's webhook-derived signal posteriors
    (reply/booking/payment rates from integrations). When present it is blended
    into the yield estimate so integration evidence influences dispatch.
    """
    import random as _rnd
    from app.services.agent_registry import get_cold_start_prior
    w = PHASE_WEIGHTS.get(phase, PHASE_WEIGHTS['exploit'])
    alpha, beta = _compute_posterior(outcomes_for_layer, get_cold_start_prior(action_type))
    posterior_mean = _beta_mean(alpha, beta)
    if signal_posterior is not None:
        posterior_mean = 0.7 * posterior_mean + 0.3 * float(signal_posterior)
    dependency_value = min(1.0, math.log1p(unblocks_count) * 0.5)
    layer_weight = 1.0 - (layer_index - 1) / 5.0
    noise = (_noise_seed if _noise_seed is not None else _rnd.random())
    cost_efficiency = 0.5  # neutral until FR-ORCH-20 cost data available
    score = (
        w['yield'] * posterior_mean +
        w['noise'] * noise +
        w['dependency'] * dependency_value +
        w['layer'] * layer_weight +
        w['cost'] * cost_efficiency
    )
    return round(score, 6)


# ---------------------------------------------------------------------------
# Dependency graph
# ---------------------------------------------------------------------------

# Static prerequisite map: action_type -> list of action_types that must complete first.
# This is a simplified DAG; real implementation can be made dynamic from agent_actions data.
# Prerequisite DAG loaded from config/agents.json (FR-MAP-01).
try:
    from app.services.agent_registry import ACTION_PREREQUISITES as ACTION_PREREQUISITES
except Exception:
    ACTION_PREREQUISITES: dict[str, list[str]] = {
        'speaking_proposals': ['consulting_outreach'],
        'sales_page': ['course_curriculum'],
        'launch_sequence': ['sales_page'],
        'lead_magnet_funnel': ['launch_sequence'],
        'newsletter': ['lead_magnet_funnel'],
        'saas_product_spec': ['course_curriculum'],
        'projections': ['income_allocation'],
        'dca_schedule': ['fund_recommendations', 'income_allocation'],
        'estate_planning': ['entity_structure', 'income_allocation'],
    }


def _count_unblocked(action_type: str, completed_types: set[str],
                     all_eligible: list[str]) -> int:
    """Count how many other eligible actions this action's completion would unblock."""
    count = 0
    for other in all_eligible:
        prereqs = ACTION_PREREQUISITES.get(other, [])
        if action_type in prereqs:
            remaining = set(prereqs) - completed_types - {action_type}
            if not remaining:
                count += 1
    return count


# ---------------------------------------------------------------------------
# Integration awareness
# ---------------------------------------------------------------------------

# Which integrations meaningfully boost which action types.
# Apollo already helps automatically via ProspectResearchEngine._has_integration();
# these weights are applied on top of the Bayesian score so the orchestrator
# prefers integration-enabled actions when relevant providers are connected.
INTEGRATION_BOOST: dict[str, dict[str, float]] = {
    'apollo':     {
        'cold_email_campaign': 0.15, 'consulting_outreach': 0.15,
        'referral_network': 0.08,
    },
    # UserIntegration.provider for Cal.com is 'cal' (not 'cal.com').
    'cal':        {
        'booking_page': 0.20, 'consulting_proposal': 0.08,
    },
    'pandadoc':   {
        'consulting_proposal': 0.18, 'agreement_template': 0.18,
    },
    'convertkit': {
        'launch_sequence': 0.18, 'newsletter': 0.15,
        'lead_magnet_funnel': 0.12, 'waitlist_landing_page': 0.10,
    },
}


# Webhook signals keyed by something other than an action_type (Cal.com session
# type, Kajabi product id, ConvertKit form id, ...). Without this map their
# posteriors never reached the agent that produced the asset.
SIGNAL_PREFIX_AGENTS: dict[str, tuple[str, ...]] = {
    'booking_rate':            ('booking_page',),
    'cancellation_rate':       ('booking_page',),
    'meeting_completion_rate': ('booking_page',),
    'course_sales':            ('course_curriculum', 'sales_page'),
    'completion_rate':         ('course_curriculum',),
    'lesson_engagement':       ('course_curriculum',),
    'renewal_rate':            ('membership',),
    'form_conversion_rate':    ('lead_magnet_funnel', 'waitlist_landing_page'),
    'subscriber_growth_rate':  ('newsletter', 'lead_magnet_funnel'),
    'dca_execution_rate':      ('dca_schedule',),
    'position_return':         ('fund_recommendations',),
}

def _get_active_integrations(user_id: str) -> dict:
    """Return {provider: UserIntegration} for all connected (non-expired) integrations."""
    try:
        from app.models.integration import UserIntegration
        rows = UserIntegration.query.filter_by(user_id=user_id).all()
        return {
            r.provider: r for r in rows
            if r.is_connected and not r.is_expired and r.health_status != 'disabled'
        }
    except Exception as exc:
        logger.warning('Could not load integrations for user %s: %s', user_id, exc)
        return {}


def _integration_boost_for_action(action_type: str, active_integrations: dict) -> float:
    """Total score boost from all connected integrations for this action."""
    total = 0.0
    for provider, boosts in INTEGRATION_BOOST.items():
        if provider in active_integrations and action_type in boosts:
            total += boosts[action_type]
    return min(total, 0.30)  # cap so integration alone can't dominate


def _build_integration_user_inputs(action_type: str, active_integrations: dict,
                                   sim) -> dict:
    """
    Inject integration-specific context into user_inputs for orchestrator-dispatched
    actions. Agents inspect these keys to tailor their output or trigger API calls.
    """
    import json as _json
    extras: dict = {}

    # Cal.com — inject booking URL for booking_page and proposal agents
    if 'cal' in active_integrations:
        cal = active_integrations['cal']
        booking_url = ''
        if cal.meta_json:
            try:
                meta = _json.loads(cal.meta_json)
                booking_url = meta.get('booking_url') or meta.get('username', '')
                if booking_url and not booking_url.startswith('http'):
                    booking_url = f'https://cal.com/{booking_url}'
            except Exception:
                pass
        if booking_url:
            extras['booking_url'] = booking_url
            extras['calendar_platform'] = 'cal.com'

    # PandaDoc — signal that document sending is available
    if 'pandadoc' in active_integrations:
        extras['send_via_pandadoc'] = True

    # ConvertKit — signal that list/sequence push is available
    if 'convertkit' in active_integrations:
        extras['push_to_convertkit'] = True

    # Apollo — signal availability (ProspectResearchEngine already checks natively,
    # but agents can use this flag to tailor copy e.g. "will be sent via Apollo")
    if 'apollo' in active_integrations:
        extras['apollo_send_enabled'] = True

    return extras


def build_dispatch_user_inputs(action_type: str, source_layer: int, sim, resume,
                               active_integrations: dict) -> dict:
    """Assemble the user_inputs an orchestrator-dispatched agent runs with.

    Merges the user's saved/derived parameters with live integration extras so
    that values saved on /simulations/<id>/setup actually shape automatic
    orchestrator cycles — matching the manual detail-page run path, which already
    prefills from these same sources.

    The parameters come from PrefillEngine, whose priority chain includes the
    setup-page answers stored in AgentContext (Source 3) as well as Bayesian
    corrections, upstream artifact outputs, and zone/resume heuristics.

    Integration extras take precedence for their own keys because they carry live
    account data (e.g. booking URLs). A PrefillEngine failure degrades gracefully
    to integration inputs only, so dispatch is never blocked.
    """
    from app.services.agent_registry import resolve_alias

    prefill: dict = {}
    try:
        from app.services.prefill_engine import PrefillEngine
        engine = PrefillEngine(
            simulation=sim, resume=resume,
            action_type=resolve_alias(action_type), layer_number=source_layer,
        )
        fields = engine.generate()  # {key: {value, confidence, source, tooltip}}
        prefill = {k: v['value'] for k, v in fields.items() if v.get('value')}
    except Exception as exc:
        logger.warning('Dispatch prefill failed for %s (%s) — integration inputs only',
                       action_type, exc)

    # Context from the event that triggered the agent (e.g. the client who
    # replied) fills inputs the user hasn't set — never overrides them.
    try:
        from app.services.agent_triggers import check_trigger
        fired, event, ctx = check_trigger(sim.id, resolve_alias(action_type))
        if fired and event:
            prefill.setdefault('trigger_event', event)
            for k, v in ctx.items():
                prefill.setdefault(k, v)
    except Exception as exc:
        logger.warning('Trigger context failed for %s (%s)', action_type, exc)

    injected = _build_integration_user_inputs(action_type, active_integrations, sim)
    return {**prefill, **injected}


# Agents that must run EVERY cycle rather than once. Unlike normal agents (which
# drop out of eligibility after their first COMPLETE action), these stay eligible
# and are guaranteed a dispatch slot each cycle once their prerequisites are met.
# consulting_outreach re-queries Apollo/CRM for NEW, not-yet-contacted prospects
# each cycle (it is also in _NO_DEDUP_ACTIONS so it never reuses a prior artifact).
_RECURRING_ACTIONS = frozenset({'consulting_outreach', 'cold_email_campaign'})


def _artifact_is_empty(artifact) -> bool:
    """True if a prospect-list artifact carries no prospects.

    Recurring outreach agents run every cycle and legitimately produce an empty
    prospect list when no new, not-yet-contacted prospects surface; those runs are
    archived so the UI isn't cluttered with bare 0/0/0/0 artifact pages.
    """
    if not artifact:
        return True
    try:
        import json as _json
        data = _json.loads(artifact) if isinstance(artifact, str) else artifact
    except Exception:
        return False
    return isinstance(data, dict) and 'prospects' in data and not data.get('prospects')


def build_eligible_actions(simulation_id: str, config, completed_types: set[str],
                            phase: str, force_rerun: bool = False) -> list[dict[str, Any]]:
    """
    Return all agent action types eligible for dispatch this cycle, with scores.
    Eligibility: prerequisites complete, not blocked, not already queued/running.
    force_rerun=True: skip the completed-type filter so all agents are eligible again.

    Agent selector (SIM-PRD-AGENTSEL-001): if the simulation has a confirmed
    selected_agents set, only agents in that set are scored/dispatched.
    Triggered agents are always eligible regardless of selection.
    """
    from app.services.claude import AGENT_ACTION_TYPES
    from app.services.agent_registry import resolve_alias
    from app.models.layer6 import Layer6ActionQueue
    from app.models.simulation import Simulation

    # Canonicalize every name set so an agent stored under a legacy alias
    # (e.g. 'linkedin_optimize') and its canonical name ('linkedin_optimization')
    # are treated as the same logical agent — otherwise the orchestrator can
    # dispatch the same agent twice under both names.
    blocked = {resolve_alias(a) for a in config.blocked_actions}
    completed_canonical = {resolve_alias(t) for t in completed_types}
    channel_approvals = config.channel_approvals

    # ── Agent selector scope filter ─────────────────────────────────────────
    sim = Simulation.query.get(simulation_id)
    if sim and sim.agent_selection_confirmed_at is not None and sim.selected_agents:
        from app.services.agent_selector import TRIGGERED_AGENT_IDS
        user_selected = {resolve_alias(a) for a in sim.selected_agents} | TRIGGERED_AGENT_IDS
    else:
        user_selected = None  # None = no filter (all agents eligible)

    # Gather action types actively in flight (dispatched only — queued rows from prior
    # cycles that were never selected should remain eligible for re-scoring)
    in_flight = {
        resolve_alias(r.action_type) for r in Layer6ActionQueue.query.filter(
            Layer6ActionQueue.simulation_id == simulation_id,
            Layer6ActionQueue.status == Layer6ActionQueue.STATUS_DISPATCHED,
        ).all()
    }

    eligible = []
    seen: set[str] = set()
    layer_index = 0
    for layer_num, actions in AGENT_ACTION_TYPES.items():
        layer_index += 1
        for action_type, action_def in actions.items():
            canonical = resolve_alias(action_type)
            # AGENT_ACTION_TYPES is keyed by canonical action_type only; this
            # dedup is defensive so each logical agent is considered once even if
            # a legacy alias key ever reappears.
            if canonical in seen:
                continue
            seen.add(canonical)

            # Agent selector scope: skip if not in selected set
            if user_selected is not None and canonical not in user_selected:
                continue

            if canonical in blocked:
                continue
            if canonical in in_flight:
                continue
            # Recurring agents (e.g. consulting_outreach) stay eligible every cycle;
            # normal agents drop out once they have a COMPLETE action.
            if (not force_rerun and canonical in completed_canonical
                    and canonical not in _RECURRING_ACTIONS):
                continue

            # Check prerequisites (always uses real completed_types so order is respected)
            prereqs = ACTION_PREREQUISITES.get(canonical, [])
            if not all(resolve_alias(p) in completed_canonical for p in prereqs):
                continue

            # Event-triggered agents (agents.json triggered_by) wait for their
            # event — a proposal needs a client who replied or booked.
            from app.services.agent_triggers import check_trigger
            if not check_trigger(simulation_id, canonical)[0]:
                continue

            # Recipients are unique per agent across cycles; an agent with no
            # one new left to target sits the cycle out (recipient_ledger).
            from app.services.recipient_ledger import has_unused_recipients
            _has_unused, _why = has_unused_recipients(simulation_id, canonical,
                                                      sim.user_id if sim else None)
            if not _has_unused:
                logger.info('Layer 6: %s left out of cycle for %s — %s',
                            canonical, simulation_id, _why)
                continue

            # Check channel constraints
            required_channel = action_def.get('channel')
            if required_channel and not channel_approvals.get(required_channel, False):
                continue

            eligible.append({
                'action_type': canonical,
                'source_layer': layer_num,
                'layer_index': layer_index,
                'label': action_def.get('label', canonical),
            })

    return eligible


# ---------------------------------------------------------------------------
# Orchestrator cycle
# ---------------------------------------------------------------------------

# A started agent run older than this is dead: with the research time budget no
# single agent takes anywhere near it. A dispatched entry that never started
# gets longer, because it legitimately waits for the agents ahead of it.
STALE_RUNNING_MINUTES = 30
STALE_WAITING_MINUTES = 45
STALE_RUN_MESSAGE = ('Interrupted: the server stopped this run before it finished '
                     '(worker process recycled). It will run again next cycle.')


def recover_stale_dispatches(simulation_id: str, commit: bool = True) -> int:
    """Deal with dispatched entries whose runner died. Returns the number recovered.

    - A run that started and stopped reporting (in progress past STALE_RUNNING_MINUTES):
      its agent run is marked interrupted. When the cron worker is alive the entry goes
      back in the queue once (agent_worker); a second interruption fails it.
    - An entry that never started: with a live worker it waits for the worker, unless it
      has waited past agent_worker_max_wait_hours; without one it fails after
      STALE_WAITING_MINUTES, as before (its thread is gone).

    Called at the start of each cycle, by the worker, and when the GCC loads.
    """
    from app.extensions import db
    from app.models.agent_action import AgentAction
    from app.models.layer6 import Layer6ActionQueue
    from app.services import agent_worker

    now = datetime.utcnow()
    worker_on = agent_worker.is_alive(now)
    oldest_ok = now - agent_worker.max_wait()
    recovered = 0
    for q in Layer6ActionQueue.query.filter(
        Layer6ActionQueue.simulation_id == simulation_id,
        Layer6ActionQueue.status == Layer6ActionQueue.STATUS_DISPATCHED,
    ).all():
        action = AgentAction.query.get(q.agent_action_id) if q.agent_action_id else None
        if action is not None and action.status == AgentAction.STATUS_IN_PROGRESS:
            if not (action.created_at and action.created_at < now - timedelta(minutes=STALE_RUNNING_MINUTES)):
                continue
            action.status = AgentAction.STATUS_FAILED
            action.error_message = STALE_RUN_MESSAGE
            action.completed_at = now
            if worker_on and not _interrupted_before(q, action):
                agent_worker.requeue(q, now)
                logger.warning('Requeued interrupted entry %s (%s, sim=%s)', q.id, q.action_type, simulation_id)
            else:
                q.status = Layer6ActionQueue.STATUS_FAILED
        elif action is None:
            if worker_on:
                dead = q.dispatched_at and q.dispatched_at < oldest_ok
            else:
                dead = q.dispatched_at and q.dispatched_at < now - timedelta(minutes=STALE_WAITING_MINUTES)
            if not dead:
                continue
            q.status = Layer6ActionQueue.STATUS_FAILED
        else:
            continue          # finished; the runner will close the entry
        recovered += 1
        logger.warning('Recovered stale dispatched entry %s (%s, sim=%s)',
                       q.id, q.action_type, simulation_id)
    if recovered and commit:
        db.session.commit()
    return recovered


def _interrupted_before(entry, current_action) -> bool:
    """True when this entry already lost a run to an interruption (it was requeued once)."""
    from app.models.agent_action import AgentAction
    q = AgentAction.query.filter(
        AgentAction.simulation_id == entry.simulation_id,
        AgentAction.action_type == entry.action_type,
        AgentAction.error_message == STALE_RUN_MESSAGE,
        AgentAction.id != current_action.id,
    )
    if entry.created_at:
        q = q.filter(AgentAction.created_at >= entry.created_at)
    return q.first() is not None


# Agents whose runs take minutes (prospect research, long multi-email drafts).
# The cycle runs agents one at a time; these go last so quick agents are not
# stuck "waiting" behind them.
def _run_order_key(action_type: str) -> int:
    from app.services.agent_registry import RESEARCH_AGENTS
    return 1 if (action_type in _RECURRING_ACTIONS or action_type in RESEARCH_AGENTS) else 0


def _dispatch_with_celery(dispatch_entries, simulation_id):
    from celery import chain as celery_chain, group as celery_group
    from app.tasks.layer6 import dispatch_layer6_action

    within_bounds = [e for e, ok in dispatch_entries if ok]
    if not within_bounds:
        return

    action_types_in_cycle = {e.action_type for e in within_bounds}

    independent, dependent = [], []
    for entry in within_bounds:
        prereqs = ACTION_PREREQUISITES.get(entry.action_type, [])
        same_cycle_prereqs = [p for p in prereqs if p in action_types_in_cycle]
        if same_cycle_prereqs:
            dependent.append(entry)
        else:
            independent.append(entry)

    ind_sigs = [dispatch_layer6_action.si(e.id) for e in independent]
    dep_sigs = [dispatch_layer6_action.si(e.id) for e in dependent]

    if ind_sigs and dep_sigs:
        celery_chain(celery_group(*ind_sigs), *dep_sigs).delay()
    elif ind_sigs:
        celery_group(*ind_sigs).delay()
    elif dep_sigs:
        celery_chain(*dep_sigs).delay()


def _refresh_yield_posteriors(simulation_id: str, scored: list[dict],
                              outcomes_by_layer: dict[int, list[dict]]) -> None:
    """Write the current outcome-based Beta posterior mean into each scored
    action's yield:* posterior so snapshots, convergence detection, and the
    cycle diff reflect the value the orchestrator actually decides on."""
    from app.extensions import db
    from app.models.bayesian import BayesianPosterior

    from app.services.agent_registry import get_cold_start_prior
    for a in scored:
        alpha, beta = _compute_posterior(outcomes_by_layer.get(a['source_layer'], []),
                                         get_cold_start_prior(a['action_type']))
        mean = _beta_mean(alpha, beta)
        key = f"yield:{a['action_type']}"
        rec = BayesianPosterior.query.filter_by(
            simulation_id=simulation_id, posterior_key=key,
        ).first()
        if rec is None:
            db.session.add(BayesianPosterior(
                simulation_id=simulation_id,
                posterior_key=key,
                value=mean,
                alpha_count=alpha,
                beta_count=beta,
            ))
        else:
            rec.value = mean
            rec.alpha_count = alpha
            rec.beta_count = beta
            rec.updated_at = datetime.utcnow()
    db.session.commit()


def _snapshot_posteriors(simulation_id: str, cycle_id: str) -> None:
    """Snapshot all Bayesian posteriors at this cycle's Score step (FR-DIFF-10)."""
    from app.extensions import db
    from app.models.bayesian import BayesianPosterior
    from app.models.layer6 import CyclePosteriorSnapshot

    posteriors = BayesianPosterior.query.filter_by(simulation_id=simulation_id).all()
    for bp in posteriors:
        # Store the FULL posterior_key. Stripping the metric prefix collapsed
        # 'yield:x', 'reply_rate:x' and 'open_rate:x' onto one action_type,
        # violating the (cycle_id, action_type) unique constraint and making
        # convergence/diff logic compare values from different metrics.
        snap = CyclePosteriorSnapshot(
            simulation_id=simulation_id,
            cycle_id=cycle_id,
            action_type=bp.posterior_key[:100],
            posterior_value=bp.value,
        )
        db.session.add(snap)
    if posteriors:
        db.session.commit()


def run_orchestrator_cycle(simulation_id: str, force_rerun: bool = False) -> dict:
    """
    Execute one full orchestrator cycle:
      1. Harvest — refresh outcome data
      2. Score — rank eligible actions
      3. Schedule — dispatch top N within autonomy bounds
      4. Report — write cycle record and execution log

    Returns a summary dict for the API response.
    """
    from app.extensions import db
    from app.models.simulation import Simulation, SimulationLayer, IncomeStream
    from app.models.agent_action import AgentAction
    from app.models.layer6 import (
        Layer6Config, Layer6Cycle, Layer6ActionQueue,
        Layer6Outcome, Layer6ExecutionLog,
    )

    sim = Simulation.query.get(simulation_id)
    if not sim:
        raise ValueError(f'Simulation {simulation_id} not found')

    config = Layer6Config.query.filter_by(simulation_id=simulation_id).first()
    if not config or not config.is_active:
        raise ValueError(f'Layer 6 not configured or inactive for {simulation_id}')

    # Acquire Redis cycle lock — skip if another worker is running this simulation
    if not _acquire_cycle_lock(simulation_id):
        logger.info('Cycle lock held for %s — skipping', simulation_id)
        return {'skipped': True, 'reason': 'cycle_locked'}

    # ── PROCESS SCHEDULED STEPS FIRST (FR-STEP-04) ──
    # Due action_steps are evaluated and executed before scoring new agents.
    try:
        from app.services.action_step_service import process_due_steps
        _step_result = process_due_steps(simulation_id, sim.user_id)
        if _step_result['executed'] or _step_result['skipped']:
            logger.info(
                'Cycle %s step processing: %d executed, %d skipped',
                simulation_id, _step_result['executed'], _step_result['skipped'],
            )
    except Exception as _spe:
        logger.warning('process_due_steps failed for %s: %s', simulation_id, _spe)

    # Recover runs the background thread never finished (worker recycled).
    if recover_stale_dispatches(simulation_id, commit=False):
        db.session.flush()

    # Get cycle number first (needed for determine_phase)
    last_cycle = Layer6Cycle.query.filter_by(simulation_id=simulation_id).order_by(
        Layer6Cycle.cycle_number.desc()
    ).first()
    cycle_number = (last_cycle.cycle_number + 1) if last_cycle else 1

    # Determine phase using cycle-number-based 37% rule
    phase = determine_phase(simulation_id, cycle_number, config)

    # Manual force-rerun dispatches every eligible agent; scheduled cycles cap at 5-8
    n_to_dispatch = 999 if force_rerun else max(5, min(8, config.actions_per_cycle))

    # Create cycle record
    cycle = Layer6Cycle(
        simulation_id=simulation_id,
        cycle_number=cycle_number,
        phase=phase,
        cycle_started_at=datetime.utcnow(),
    )
    db.session.add(cycle)
    db.session.flush()  # Get cycle.id

    # --- HARVEST: collect completed action types ---
    completed_types: set[str] = {
        a.action_type for a in AgentAction.query.filter_by(
            simulation_id=simulation_id,
            status=AgentAction.STATUS_COMPLETE,
        ).all()
    }

    # Load active integrations once — used for scoring boost and user_input injection
    active_integrations = _get_active_integrations(sim.user_id)
    logger.info('Active integrations for %s: %s', simulation_id, list(active_integrations.keys()))

    # --- SCORE: build eligible action list with Bayesian scores ---
    outcomes = Layer6Outcome.query.filter_by(simulation_id=simulation_id).all()
    outcomes_by_layer: dict[int, list[dict]] = {}
    for o in outcomes:
        outcomes_by_layer.setdefault(o.layer_number, []).append(o.to_dict())

    eligible = build_eligible_actions(
        simulation_id, config, completed_types, phase=phase, force_rerun=force_rerun,
    )

    all_eligible_types = [e['action_type'] for e in eligible]

    # FR-INTEG: webhook signal posteriors feed scoring. Collect every posterior
    # with real evidence (update_count > 0, excluding the yield:* keys the
    # scorer itself maintains) and index by the action_type segments of the key
    # (exact segment match — 'reply_rate:cold_email_campaign' → cold_email_campaign).
    from app.models.bayesian import BayesianPosterior
    _signal_map: dict[str, list[float]] = {}
    for _bp in BayesianPosterior.query.filter(
        BayesianPosterior.simulation_id == simulation_id,
        BayesianPosterior.update_count > 0,
        ~BayesianPosterior.posterior_key.like('yield:%'),
    ).all():
        _parts = _bp.posterior_key.split(':')
        _targets = set(_parts[1:]) | set(SIGNAL_PREFIX_AGENTS.get(_parts[0], ()))
        for _seg in _targets:
            _signal_map.setdefault(_seg, []).append(float(_bp.value))

    scored = []
    import hashlib as _hl
    for e in eligible:
        layer_outcomes = outcomes_by_layer.get(e['source_layer'], [])
        unblocks = _count_unblocked(e['action_type'], completed_types, all_eligible_types)
        _seed = int(_hl.md5(f'{e["action_type"]}{cycle_number}'.encode()).hexdigest(), 16) % 10000 / 10000
        _sig_vals = _signal_map.get(e['action_type'])
        priority = score_action(
            action_type=e['action_type'],
            source_layer=e['source_layer'],
            outcomes_for_layer=layer_outcomes,
            unblocks_count=unblocks,
            phase=phase,
            layer_index=e['layer_index'],
            _noise_seed=_seed,
            signal_posterior=(sum(_sig_vals) / len(_sig_vals)) if _sig_vals else None,
        )
        # Apply integration boost on top of Bayesian score
        priority = round(priority + _integration_boost_for_action(
            e['action_type'], active_integrations), 6)
        scored.append({**e, 'priority_score': priority, 'unblocks': unblocks})

    # Capture recurring agents from the FULL scored set before any truncation so
    # they can be guaranteed a dispatch slot below even if they don't rank top-N.
    recurring_scored = [a for a in scored if a['action_type'] in _RECURRING_ACTIONS]

    # Exploration: ensure at least one action per layer represented
    if phase == 'explore':
        scored = _ensure_layer_diversity(scored, n_to_dispatch)
    else:
        scored.sort(key=lambda x: x['priority_score'], reverse=True)
        scored = scored[:n_to_dispatch]

    # FR-LIFE-05: Maintenance phase — only dispatch above threshold
    if sim.lifecycle_phase == sim.LIFECYCLE_MAINTENANCE:
        threshold = float(config.maintenance_dispatch_threshold)
        scored = [a for a in scored if a['priority_score'] >= threshold]

    # Guarantee recurring agents (consulting_outreach) run every cycle: pin any
    # that were dropped by top-N truncation or the maintenance threshold to the
    # front of the dispatch window. They only reach here if eligible this cycle
    # (prerequisites met and within the user's selected-agents set).
    if recurring_scored:
        _present = {a['action_type'] for a in scored}
        _prepend = [a for a in recurring_scored if a['action_type'] not in _present]
        if _prepend:
            scored = _prepend + scored

    dispatched_count = 0
    escalated_count = 0
    dispatch_entries: list[tuple[Layer6ActionQueue, bool]] = []

    # --- SCHEDULE: persist ALL scored actions; dispatch only top N ---
    to_dispatch = {a['action_type'] for a in scored[:n_to_dispatch]}

    for action in scored:
        is_top_n = action['action_type'] in to_dispatch
        is_within_bounds, reason = (
            _check_autonomy_bounds(action['action_type'], config) if is_top_n
            else (False, '')
        )

        entry = Layer6ActionQueue(
            simulation_id=simulation_id,
            cycle_id=cycle.id,
            source_layer=action['source_layer'],
            action_type=action['action_type'],
            priority_score=action['priority_score'],
        )

        if not is_top_n:
            entry.status = Layer6ActionQueue.STATUS_QUEUED  # scored but not selected
        elif is_within_bounds:
            entry.status = Layer6ActionQueue.STATUS_DISPATCHED
            entry.dispatched_at = datetime.utcnow()
            dispatched_count += 1
        else:
            entry.status = Layer6ActionQueue.STATUS_ESCALATED
            entry.escalation_reason = reason
            escalated_count += 1

        db.session.add(entry)
        if is_top_n:
            dispatch_entries.append((entry, is_within_bounds))

    db.session.flush()  # Populate entry IDs

    # Write execution log entries for dispatched / escalated only
    for entry, within_bounds in dispatch_entries:
        event_type = (Layer6ExecutionLog.EVENT_DISPATCHED if within_bounds
                      else Layer6ExecutionLog.EVENT_ESCALATED)
        log = Layer6ExecutionLog(
            simulation_id=simulation_id,
            cycle_id=cycle.id,
            action_id=entry.id,
            event_type=event_type,
            actor=Layer6ExecutionLog.ACTOR_ORCHESTRATOR,
            reasoning=f'Score={entry.priority_score:.4f}, layer={entry.source_layer}',
        )
        db.session.add(log)

    # Generate cycle reasoning summary
    reasoning = _generate_cycle_reasoning(phase, scored[:n_to_dispatch],
                                          dispatched_count, escalated_count)

    # Update cycle record
    cycle.actions_scored = len(scored)
    cycle.actions_dispatched = dispatched_count
    cycle.actions_escalated = escalated_count
    cycle.orchestrator_reasoning = reasoning
    cycle.cycle_completed_at = datetime.utcnow()

    # Generate plain-language user insight (ENH-08)
    try:
        cycle.user_insight = _generate_user_insight(phase, scored[:n_to_dispatch], cycle_number)
    except Exception as _ue:
        logger.warning('User insight generation failed: %s', _ue)

    # Generate actionable to-do steps for the user
    try:
        cycle.cycle_steps = _generate_cycle_steps(phase, scored[:n_to_dispatch], cycle_number)
    except Exception as _se:
        logger.warning('Cycle steps generation failed: %s', _se)

    db.session.commit()

    # Refresh yield:* posteriors from the outcome-based Beta posterior so the
    # snapshot/convergence machinery tracks the actual decision variable each
    # cycle. Without this the seeded cold-start values never change, every
    # delta is 0, and convergence fires spuriously at convergence_min_cycles.
    try:
        _refresh_yield_posteriors(simulation_id, scored, outcomes_by_layer)
    except Exception as _ype:
        logger.warning('Yield posterior refresh failed for cycle %s: %s', cycle.id, _ype)

    # Snapshot Bayesian posteriors for Cycle Diff (FR-DIFF-10)
    try:
        _snapshot_posteriors(simulation_id, cycle.id)
    except Exception as _spe:
        logger.warning('Posterior snapshot failed for cycle %s: %s', cycle.id, _spe)

    # ── PEER CALIBRATION: resolve the blends (PRD-SIM-PEER-001 §4, §7) ──
    # The cycle boundary is the stopping rule. Peer badges update live, but a
    # blended recommendation only resolves here, once per cycle, and only for
    # parameters that have met the minimum-proposal threshold. It recommends
    # and never writes: the owner accepts it or keeps their own.
    try:
        from app.services import peer_service as _peers
        _pb = _peers.resolve_blends_for_cycle(simulation_id, cycle.id)
        if _pb['blends']:
            logger.info('Cycle %s resolved %d peer blend(s) for %s',
                        cycle_number, _pb['blends'], simulation_id)
    except Exception as _pce:
        logger.warning('Peer blend resolution failed for cycle %s: %s',
                       cycle.id, _pce)

    # Fire escalation notifications + emails (best-effort, must not raise)
    try:
        from app.services.notification_service import send_notification as _send_notif
        from app.services.email_service import send_escalation_email as _send_esc_email
        from app.models.user import User as _User
        from flask import request as _req, has_request_context as _hrc
        _base = 'https://simisi.io'
        if _hrc():
            _base = _req.host_url.rstrip('/')
        _user = _User.query.get(sim.user_id)
        for _entry, _within in dispatch_entries:
            if not _within:
                _action_label = _entry.action_type.replace('_', ' ').title()
                _reason = _entry.escalation_reason or 'autonomy boundary exceeded'
                _gcc_url = f'{_base}/simulations/{simulation_id}/gcc'
                _send_notif(
                    user_id=sim.user_id,
                    notification_type='escalation',
                    title=f'{_action_label} needs your approval',
                    body=(
                        f'The orchestrator cannot continue until you approve or reject '
                        f'this action: {_action_label}. Reason: {_reason}.'
                    ),
                    cta_url=_gcc_url,
                    cta_label='Review in GCC →',
                    simulation_id=simulation_id,
                    priority='high',
                )
                if _user and _user.email:
                    _send_esc_email(
                        to_email=_user.email,
                        name=_user.full_name or _user.email,
                        title=f'{_action_label} needs your approval',
                        description=f'Reason: {_reason}.',
                        action_url=_gcc_url,
                        sim_name=sim.name or sim.expertise_zone or 'your simulation',
                    )
    except Exception as _ne:
        logger.warning('Escalation notification failed: %s', _ne)

    # Dispatch actions — skip Celery entirely when no Redis broker is configured
    from flask import current_app as _ca
    _has_redis = bool(_ca.config.get('REDIS_URL'))
    _app_obj = _ca._get_current_object()

    if _has_redis:
        _dispatch_with_celery(dispatch_entries, simulation_id)
    else:
        # No Celery: cron_agents.py (agent_worker) runs the entries from the database,
        # outside the web server, so a Passenger restart can't take them with it.
        # Without a live worker, hand_off runs them in a background thread as before.
        entries_to_run = [entry.id for entry, within_bounds in sorted(
            dispatch_entries, key=lambda e: _run_order_key(e[0].action_type)) if within_bounds]
        from app.services import agent_worker
        agent_worker.hand_off(entries_to_run, _app_obj)

    # Check for re-calibration trigger
    try:
        _check_recalibration(simulation_id, config)
    except Exception as _rce:
        logger.warning('_check_recalibration failed for %s: %s', simulation_id, _rce)

    # Release Redis cycle lock and seed cold start priors on first cycle
    _release_cycle_lock(simulation_id)
    if cycle_number == 1:
        try:
            seed_cold_start_priors(simulation_id)
        except Exception as exc:
            logger.warning('Cold start prior seeding failed: %s', exc)

    # Lifecycle transition checks (SIM-REQ-LIFECYCLE-001)
    try:
        _check_lifecycle_transitions(simulation_id, sim, config, cycle_number)
    except Exception as _lce:
        logger.warning('Lifecycle transition check failed for %s: %s', simulation_id, _lce)

    # Cycle report email (best-effort — must not raise)
    try:
        _send_cycle_report(sim, config, cycle, dispatch_entries)
    except Exception as _cre:
        logger.warning('Cycle report email failed for %s: %s', simulation_id, _cre)

    return cycle.to_dict()


def _send_cycle_report(sim, config, cycle, dispatch_entries: list) -> None:
    """Build and send the end-of-cycle report email to the simulation owner."""
    from app.models.user import User
    from app.services.email_service import send_cycle_report_email

    user = User.query.get(sim.user_id)
    if not user or not user.email:
        return

    sim_name = sim.name or sim.expertise_zone or 'your simulation'
    gcc_url = f'https://simisi.io/simulations/{sim.id}/gcc'

    dispatched = []
    escalated = []
    for entry, within_bounds in dispatch_entries:
        label = entry.action_type.replace('_', ' ').title()
        if within_bounds:
            dispatched.append({'action_type': entry.action_type, 'label': label})
        else:
            escalated.append({
                'action_type': entry.action_type,
                'label': label,
                'reason': entry.escalation_reason or 'Autonomy boundary exceeded',
            })

    cadence_minutes = CADENCE_MINUTES.get(config.cadence, 1440)
    next_cycle_dt = datetime.utcnow() + timedelta(minutes=cadence_minutes)
    next_cycle_str = next_cycle_dt.strftime('%B %d, %Y at %H:%M UTC')

    send_cycle_report_email(
        to_email=user.email,
        name=user.full_name or user.email,
        sim_name=sim_name,
        sim_id=sim.id,
        cycle_number=cycle.cycle_number,
        phase=cycle.phase,
        actions_scored=cycle.actions_scored or 0,
        dispatched=dispatched,
        escalated=escalated,
        user_insight=cycle.user_insight or '',
        cycle_steps=cycle.cycle_steps,
        next_cycle_at=next_cycle_str,
        gcc_url=gcc_url,
    )


# Agents that should NEVER be deduplicated — they query live prospect/contact data
# each cycle, so identical inputs still produce meaningfully different output.
from app.services.agent_registry import RESEARCH_AGENTS as _RESEARCH_AGENTS  # noqa: E402
_NO_DEDUP_ACTIONS = frozenset({'consulting_outreach'}) | _RESEARCH_AGENTS


def _find_reusable_artifact(simulation_id: str, action_type: str, injected_inputs: dict):
    """
    Return (artifact_text, prior_AgentAction) if a completed prior run exists for this
    simulation + action_type with identical user_inputs, so we can skip the API call.
    Return (None, None) if no reusable artifact is found.
    """
    import json as _json
    if action_type in _NO_DEDUP_ACTIONS:
        return None, None
    from app.models.agent_action import AgentAction
    prior = (
        AgentAction.query
        .filter_by(simulation_id=simulation_id, action_type=action_type,
                   status=AgentAction.STATUS_COMPLETE)
        .filter(AgentAction.artifact.isnot(None))
        .order_by(AgentAction.completed_at.desc())
        .first()
    )
    if not prior:
        return None, None
    if _json.dumps(prior.user_inputs, sort_keys=True) != _json.dumps(injected_inputs or {}, sort_keys=True):
        return None, None
    return prior.artifact, prior


def _execute_action_sync(entry) -> None:
    """Execute a dispatched layer6 action synchronously — no Celery or Redis required."""
    from datetime import datetime as _dt
    from app.extensions import db
    from app.models.layer6 import Layer6ActionQueue, Layer6ExecutionLog
    from app.models.agent_action import AgentAction
    from app.models.simulation import Simulation
    from app.models.resume import Resume
    from app.services.claude import execute_agent_action

    # COMPLIANCE_PLAN B5: no Layer 5 agent is dispatched while the switch is off.
    from app.services import l5_feature as _l5
    if _l5.blocks(entry.source_layer):
        entry.status = Layer6ActionQueue.STATUS_REJECTED
        db.session.commit()
        logger.info('Layer 5 switched off: skipped %s for sim=%s', entry.action_type, entry.simulation_id)
        return

    sim = Simulation.query.get(entry.simulation_id)
    resume = Resume.query.get(sim.resume_id) if sim and sim.resume_id else None
    parsed_text = resume.parsed_text if resume else ''

    # Cache scalars now — session.remove() below detaches sim, making attribute
    # access on it raise DetachedInstanceError in all post-completion code.
    _sim_user_id = sim.user_id if sim else None

    agent_action = AgentAction(
        simulation_id=entry.simulation_id,
        layer_number=entry.source_layer,
        action_type=entry.action_type,
        status=AgentAction.STATUS_IN_PROGRESS,
    )
    db.session.add(agent_action)
    db.session.flush()
    # Claim the entry atomically: the cron worker (agent_worker), the fallback thread
    # and a member's click can all reach the same entry; only the first one runs it.
    claimed = db.session.execute(
        db.text('UPDATE layer6_action_queue SET agent_action_id = :aid '
                'WHERE id = :eid AND agent_action_id IS NULL AND status = :st'),
        {'aid': agent_action.id, 'eid': entry.id, 'st': Layer6ActionQueue.STATUS_DISPATCHED},
    ).rowcount
    if not claimed:
        db.session.rollback()          # drops the unused AgentAction too
        logger.info('Layer 6: entry %s already taken by another runner, skipped', entry.id)
        return
    db.session.commit()

    from utils.model_router import get_tier
    _active_integrations = _get_active_integrations(_sim_user_id) if sim else {}
    # Merge saved setup-page parameters (via PrefillEngine → AgentContext) with live
    # integration extras so automatic cycles honour /setup edits.
    _injected_inputs = build_dispatch_user_inputs(
        entry.action_type, entry.source_layer, sim, resume, _active_integrations,
    )
    # Record the resolved inputs on the action so reuse-matching and the Journey
    # tab reflect what the agent actually ran with.
    agent_action.user_inputs = _injected_inputs
    db.session.commit()
    try:
        _reuse_artifact, _prior_action = _find_reusable_artifact(
            entry.simulation_id, entry.action_type, _injected_inputs
        )
        if _reuse_artifact is not None:
            artifact = _reuse_artifact
            _prior_action._archived_artifact = _prior_action.artifact
            _prior_action.archived_at = _dt.utcnow()
            _prior_action.artifact = None
            db.session.commit()
            logger.info('Artifact reuse: %s sim=%s (skipped API call)', entry.action_type, entry.simulation_id)
        else:
            result = execute_agent_action(
                action_type=entry.action_type,
                layer_number=entry.source_layer,
                expertise_zone=sim.expertise_zone if sim else '',
                parsed_text=parsed_text,
                user_inputs=_injected_inputs,
                user_id=sim.user_id if sim else None,
                simulation_id=entry.simulation_id,
                dispatch_source='orchestrator',
                action_id=agent_action.id,
            )
            # The Claude API call above can take 5-10 min. MySQL drops idle connections
            # (wait_timeout ~300s). Dispose the pool AND release the session so the next
            # write gets a completely fresh connection — engine.dispose() alone is not
            # enough because the session still holds a reference to the dead connection.
            _aa_id = agent_action.id
            _entry_id = entry.id
            try:
                db.session.remove()
                db.engine.dispose()
            except Exception:
                pass
            agent_action = AgentAction.query.get(_aa_id)
            entry = Layer6ActionQueue.query.get(_entry_id)
            if agent_action is None or entry is None:
                logger.error('Re-query after pool reset failed for entry %s', _entry_id)
                return
            artifact = result if isinstance(result, str) else str(result)
        agent_action.artifact = artifact
        agent_action.status = AgentAction.STATUS_COMPLETE
        agent_action.completed_at = _dt.utcnow()
        # Archive empty recurring runs (e.g. consulting_outreach found no new,
        # not-yet-contacted prospects this cycle) so they don't surface as bare
        # 0/0/0/0 artifact pages. The execution log below still records the run.
        if entry.action_type in _RECURRING_ACTIONS and _artifact_is_empty(artifact):
            agent_action.archived_at = _dt.utcnow()
            logger.info('Layer 6: archived empty recurring artifact for %s (sim=%s)',
                        entry.action_type, entry.simulation_id)
        # SIM-PRD-CONNECT-001: mark 'connect to activate' if a needed one-tap
        # integration isn't connected (the artifact is still fully generated).
        from app.services.integration_activation import evaluate_activation_state
        evaluate_activation_state(agent_action, _sim_user_id)
        entry.status = Layer6ActionQueue.STATUS_COMPLETE
        entry.completed_at = _dt.utcnow()
        entry.outcome_summary = artifact[:500] if artifact else ''
        db.session.add(Layer6ExecutionLog(
            simulation_id=entry.simulation_id,
            cycle_id=entry.cycle_id,
            action_id=entry.id,
            event_type=Layer6ExecutionLog.EVENT_COMPLETED,
            actor=Layer6ExecutionLog.ACTOR_ORCHESTRATOR,
            reasoning='Action completed successfully.',
            model_tier=get_tier(entry.action_type).value,
        ))

        # Determine version number (count existing versions + 1)
        from app.models.artifact import ArtifactVersion
        from utils.id_gen import generate_id

        prior_count = ArtifactVersion.query.filter_by(action_id=agent_action.id).count()
        new_version_number = prior_count + 1

        # Demote any previous current version
        if prior_count:
            ArtifactVersion.query.filter_by(
                action_id=agent_action.id, is_current=True,
            ).update({'is_current': False})

        _reuse_tag = ' (reused)' if _reuse_artifact is not None else ''
        version_label = f'v{new_version_number} — {_dt.utcnow().strftime("%b %d %Y")}{_reuse_tag}'

        av = ArtifactVersion(
            id=generate_id(),
            action_id=agent_action.id,
            simulation_id=entry.simulation_id,
            layer_number=entry.source_layer,
            action_type=entry.action_type,
            version_number=new_version_number,
            version_label=version_label,
            content=artifact,
            file_type='text',
            is_current=True,
            created_by='user',
        )
        av.prefill_inputs = _injected_inputs
        db.session.add(av)
        db.session.commit()

        # SIM-PRD-CAL-001 — attribute the calibration runs written inside
        # execute_agent_action to the version they produced.
        try:
            from app.services.calibration_service import stamp_version
            stamp_version(agent_action.id, new_version_number)
        except Exception:
            pass

        # Update upstream_action_id on matching ArtifactDependency rows so staleness works
        try:
            from app.models.artifact import ArtifactDependency
            from app.services.prefill_engine import seed_artifact_dependencies
            seed_artifact_dependencies(agent_action.simulation_id)  # idempotent
            deps = ArtifactDependency.query.filter_by(
                simulation_id=agent_action.simulation_id,
                upstream_action_type=agent_action.action_type,
                upstream_action_id=None,
            ).all()
            for dep in deps:
                dep.upstream_action_id = agent_action.id
                dep.upstream_version_used = new_version_number
            if deps:
                db.session.commit()
        except Exception as e:
            logger.debug('_link_upstream_dependencies sync failed: %s', e)

        # Propagate staleness to downstream dependencies
        try:
            from app.services.prefill_engine import propagate_staleness
            propagate_staleness(entry.simulation_id, agent_action.id, new_version_number)
        except Exception as e:
            logger.debug('propagate_staleness sync failed: %s', e)

        logger.info('Layer 6 sync action %s (%s) completed', entry.id, entry.action_type)

        # Post-completion: dispatch outreach emails based on trust level
        if entry.action_type in ('outreach_email', 'consulting_outreach'):
            try:
                from app.tasks.agent import _dispatch_outreach_emails
                _dispatch_outreach_emails(agent_action.id, entry.simulation_id, _sim_user_id)
            except Exception as _de:
                logger.warning('outreach_email post-send dispatch failed: %s', _de)

        if entry.action_type == 'cold_email_campaign':
            try:
                from app.tasks.agent import _dispatch_cold_email_campaign
                _dispatch_cold_email_campaign(agent_action.id, entry.simulation_id, _sim_user_id)
            except Exception as _de:
                logger.warning('cold_email_campaign post-send dispatch failed: %s', _de)

        # Create scheduled action steps for multi-step agents (SIM-PRD-STEPS-001 A.3)
        # Skip for reused artifacts — steps already exist from the prior run.
        if _reuse_artifact is None:
            try:
                from app.services.action_step_service import create_steps_from_artifact, AGENT_STEP_CONFIG
                if entry.action_type in AGENT_STEP_CONFIG:
                    _n = create_steps_from_artifact(
                        agent_action_id=agent_action.id,
                        simulation_id=entry.simulation_id,
                        action_type=entry.action_type,
                        artifact_json=artifact,
                        parent_action_id=entry.id,
                    )
                    if _n:
                        logger.info('Created %d action steps for %s (sync)', _n, entry.action_type)
            except Exception as _ste:
                logger.warning('create_steps_from_artifact (sync) failed for %s: %s', entry.action_type, _ste)

        # Deploy artifact to integration chain (FR-WIRE-01)
        # Skip for reused artifacts — same content already deployed from the prior run.
        if _reuse_artifact is None:
            try:
                from app.services.wire_service import deploy_to_integration
                deploy_to_integration(
                    user_id=_sim_user_id or '',
                    simulation_id=entry.simulation_id,
                    action_id=agent_action.id,
                    action_type=entry.action_type,
                    artifact=artifact,
                    layer_number=entry.source_layer,
                )
            except Exception as _we:
                logger.warning('wire deploy failed for %s: %s', entry.action_type, _we)

        # Notify user of agent completion (best-effort)
        try:
            from app.services.notification_service import send_notification as _sn
            from flask import request as _req2, has_request_context as _hrc2
            _base2 = _req2.host_url.rstrip('/') if _hrc2() else ''
            _label2 = entry.action_type.replace('_', ' ').title()
            _sn(
                user_id=_sim_user_id,
                notification_type='agent_complete',
                title=f'Your {_label2} agent completed',
                body=f'{_label2} is ready. {(artifact or "")[:120]}',
                cta_url=f'{_base2}/simulations/{entry.simulation_id}/layer6',
                cta_label='View in GCC →',
                simulation_id=entry.simulation_id,
            )
        except Exception as _ne2:
            logger.warning('Agent complete notification failed: %s', _ne2)

    except Exception as exc:
        try:
            db.engine.dispose()
        except Exception:
            pass
        agent_action.status = AgentAction.STATUS_FAILED
        agent_action.error_message = str(exc)
        entry.status = Layer6ActionQueue.STATUS_FAILED
        db.session.commit()
        logger.exception('Layer 6 sync action %s failed: %s', entry.id, exc)


def _ensure_layer_diversity(scored: list[dict], n: int) -> list[dict]:
    """During exploration: pick at least one action per layer, fill remainder by score."""
    by_layer: dict[int, list[dict]] = {}
    for s in scored:
        by_layer.setdefault(s['source_layer'], []).append(s)

    selected: list[dict] = []
    # Pick best-scored action from each layer
    for layer_actions in by_layer.values():
        layer_actions.sort(key=lambda x: x['priority_score'], reverse=True)
        selected.append(layer_actions[0])

    selected.sort(key=lambda x: x['priority_score'], reverse=True)
    if len(selected) >= n:
        return selected[:n]

    # Fill remaining slots from the full pool by score
    used = {s['action_type'] for s in selected}
    remainder = [s for s in sorted(scored, key=lambda x: x['priority_score'], reverse=True)
                 if s['action_type'] not in used]
    selected.extend(remainder[:n - len(selected)])
    return selected


def _check_autonomy_bounds(action_type: str, config) -> tuple[bool, str]:
    """
    Return (is_within_bounds, escalation_reason).
    Actions that touch external channels or spending beyond approved limits are escalated.
    """
    # The channel comes from `autonomy_channel` in config/agents.json. The old
    # hand-kept map used legacy names (launch_email_sequence, youtube_podcast_strategy,
    # ...), so those agents dispatched without the user's channel approval.
    # cold_email_campaign has no channel here: it generates drafts only, and its
    # sends are gated at send time (post-completion hook and process_due_steps).
    from app.services.agent_registry import get_autonomy_channel, resolve_alias
    action_type = resolve_alias(action_type)
    required_channel = get_autonomy_channel(action_type)
    if required_channel:
        approvals = config.channel_approvals
        if not approvals.get(required_channel, False):
            return False, f'Channel "{required_channel}" not approved in autonomy boundary settings'

    if action_type in {resolve_alias(a) for a in config.blocked_actions}:
        return False, 'Action type is in the blocked list'

    return True, ''


def _generate_cycle_reasoning(phase: str, top_actions: list[dict],
                               dispatched: int, escalated: int) -> str:
    """Generate a plain-language summary of the cycle's decision logic."""
    if not top_actions:
        return (f'Phase: {phase}. No eligible actions found this cycle — '
                'all prerequisites are pending or actions are blocked.')

    action_names = ', '.join(a['action_type'].replace('_', ' ') for a in top_actions[:3])
    return (
        f'Phase: {phase.upper()}. '
        f'Top actions selected: {action_names}. '
        f'Dispatched {dispatched} action(s), escalated {escalated} for approval. '
        f'Scoring weighted by Bayesian yield posterior and dependency unblocking value.'
    )


def _generate_user_insight(phase: str, top_actions: list[dict], cycle_number: int) -> str:
    """Plain-language narration of what the AI prioritised this cycle (ENH-08)."""
    if not top_actions:
        return ''
    try:
        import anthropic
        from flask import current_app
        client = anthropic.Anthropic(api_key=current_app.config['CLAUDE_API_KEY'])
        action_names = ', '.join(a['action_type'].replace('_', ' ') for a in top_actions[:3])
        prompt = (
            f"Cycle {cycle_number}, Phase: {phase.upper()}. "
            f"Top actions I selected: {action_names}.\n\n"
            "In 1-2 sentences of warm, plain English, tell the user what you prioritised "
            "and why it matters for their wealth-building journey. Speak as 'I' (the AI). "
            "Start with the action. Do not use words like Bayesian, posterior, or technical terms."
        )
        resp = client.messages.create(
            model='claude-haiku-4-5-20251001',
            max_tokens=120,
            messages=[{'role': 'user', 'content': prompt}],
        )
        return resp.content[0].text.strip()
    except Exception as exc:
        logger.warning('_generate_user_insight failed: %s', exc)
        return ''


def _generate_cycle_steps(phase: str, top_actions: list[dict], cycle_number: int) -> str:
    """
    Generate 3-5 specific, actionable to-do steps the user can do today
    based on what the orchestrator prioritised this cycle.
    Returns a JSON array string, or '' on failure.
    """
    if not top_actions:
        return ''
    try:
        import anthropic
        import json as _json
        from flask import current_app
        client = anthropic.Anthropic(api_key=current_app.config['CLAUDE_API_KEY'])
        action_names = ', '.join(a['action_type'].replace('_', ' ') for a in top_actions[:4])
        prompt = (
            f"The AI Growth Orchestrator just ran Cycle {cycle_number} (Phase: {phase.upper()}) "
            f"and prioritised these actions: {action_names}.\n\n"
            "Write 3–5 specific, concrete steps this person can do TODAY to support and "
            "accelerate these actions. Each step should be a short imperative sentence "
            "(e.g. 'Review and personalise your 3 outreach emails before sending'). "
            "Steps must be immediately actionable — no vague advice. "
            "Return ONLY a JSON array of strings, no commentary, no markdown fences.\n"
            'Example: ["Step one here", "Step two here", "Step three here"]'
        )
        resp = client.messages.create(
            model='claude-haiku-4-5-20251001',
            max_tokens=300,
            messages=[{'role': 'user', 'content': prompt}],
        )
        raw = resp.content[0].text.strip()
        # Validate it's a JSON array before storing
        parsed = _json.loads(raw)
        if isinstance(parsed, list) and parsed:
            return _json.dumps(parsed, ensure_ascii=False)
        return ''
    except Exception as exc:
        logger.warning('_generate_cycle_steps failed: %s', exc)
        return ''


def _check_recalibration(simulation_id: str, config) -> None:
    """
    Trigger a Re-Calibration Event if actual income < 60% of projected
    for two consecutive months.
    """
    from app.models.layer6 import Layer6Outcome, Layer6ExecutionLog
    from app.extensions import db

    now = datetime.utcnow()
    months_to_check = [
        (now - timedelta(days=30)).strftime('%Y-%m'),
        (now - timedelta(days=60)).strftime('%Y-%m'),
    ]

    underperforming = 0
    for month in months_to_check:
        outcomes = Layer6Outcome.query.filter_by(
            simulation_id=simulation_id, reporting_month=month
        ).all()
        if not outcomes:
            continue
        total_actual = sum(float(o.actual_income or 0) for o in outcomes)
        total_projected = sum(float(o.projected_income or 0) for o in outcomes) or 1
        if total_actual < 0.6 * total_projected:
            underperforming += 1

    if underperforming >= 2:
        log = Layer6ExecutionLog(
            simulation_id=simulation_id,
            event_type=Layer6ExecutionLog.EVENT_RECALIBRATED,
            actor=Layer6ExecutionLog.ACTOR_ORCHESTRATOR,
            reasoning=(
                'Actual income below 60% of projected for two consecutive months. '
                'Re-calibration triggered: priority scores reset from updated posteriors.'
            ),
        )
        db.session.add(log)
        db.session.commit()
        logger.info('Layer 6 re-calibration triggered for simulation %s', simulation_id)


# ---------------------------------------------------------------------------
# Dashboard assembly
# ---------------------------------------------------------------------------

def build_dashboard(simulation_id: str) -> dict:
    """
    Assemble all three Growth Command Center zones in one call.
    Returns: { numbers, actions, momentum }
    """
    from app.models.simulation import Simulation, SimulationLayer, IncomeStream
    from app.models.layer6 import (
        Layer6Config, Layer6Cycle, Layer6ActionQueue,
        Layer6Outcome, Layer6Momentum, Layer6ExecutionLog,
    )

    sim = Simulation.query.get(simulation_id)
    if not sim:
        return {}

    config = Layer6Config.query.filter_by(simulation_id=simulation_id).first()

    # --- NUMBERS zone ---
    layers = SimulationLayer.query.filter_by(simulation_id=simulation_id).order_by(
        SimulationLayer.layer_number
    ).all()

    outcomes = Layer6Outcome.query.filter_by(simulation_id=simulation_id).all()
    actual_by_layer: dict[int, float] = {}
    projected_by_layer: dict[int, float] = {}
    for o in outcomes:
        actual_by_layer[o.layer_number] = actual_by_layer.get(o.layer_number, 0) + float(o.actual_income)
        projected_by_layer[o.layer_number] = projected_by_layer.get(o.layer_number, 0) + float(o.projected_income)

    from app.models.agent_action import AgentAction
    completed_by_layer: dict[int, int] = {}
    for a in AgentAction.query.filter_by(
        simulation_id=simulation_id, status=AgentAction.STATUS_COMPLETE
    ).all():
        completed_by_layer[a.layer_number] = completed_by_layer.get(a.layer_number, 0) + 1

    layer_metrics = []
    for layer in layers:
        actual = actual_by_layer.get(layer.layer_number, 0)
        projected = projected_by_layer.get(layer.layer_number, 0)
        layer_metrics.append({
            'layer_number': layer.layer_number,
            'layer_name': layer.layer_name,
            'actual_income': actual,
            'projected_income': projected,
            'variance': actual - projected,
            'variance_pct': round((actual - projected) / projected * 100, 1) if projected else 0,
            'completed_count': completed_by_layer.get(layer.layer_number, 0),
        })

    total_actual = sum(m['actual_income'] for m in layer_metrics)
    total_projected = sum(m['projected_income'] for m in layer_metrics)

    # ROI ratio (ENH-06): revenue captured ÷ simulation cost
    roi_ratio = 0.0
    if sim.amount_charged_cents and sim.amount_charged_cents > 0:
        roi_ratio = round(total_actual / (sim.amount_charged_cents / 100), 1)

    numbers = {
        'layers': layer_metrics,
        'total_actual': total_actual,
        'total_projected': total_projected,
        'total_variance': total_actual - total_projected,
        'roi_ratio': roi_ratio,
        'simulation_cost_usd': (sim.amount_charged_cents or 0) / 100,
    }

    # --- ACTIONS zone ---
    recent_queue = Layer6ActionQueue.query.filter_by(simulation_id=simulation_id).order_by(
        Layer6ActionQueue.created_at.desc()
    ).limit(50).all()

    escalations = Layer6ActionQueue.query.filter_by(
        simulation_id=simulation_id,
        status=Layer6ActionQueue.STATUS_ESCALATED,
    ).all()

    last_cycle = Layer6Cycle.query.filter_by(simulation_id=simulation_id).order_by(
        Layer6Cycle.cycle_number.desc()
    ).first()

    actions = {
        'recent_log': [q.to_dict() for q in recent_queue],
        'escalations': [q.to_dict() for q in escalations],
        'last_cycle': last_cycle.to_dict() if last_cycle else None,
        'config': config.to_dict() if config else None,
    }

    # --- MOMENTUM zone ---
    latest_snapshot = Layer6Momentum.query.filter_by(simulation_id=simulation_id).order_by(
        Layer6Momentum.snapshot_date.desc()
    ).first()

    momentum = latest_snapshot.to_dict() if latest_snapshot else {}

    return {
        'numbers': numbers,
        'actions': actions,
        'momentum': momentum,
    }


# ---------------------------------------------------------------------------
# Journey data — mirrors get_journey() API logic, called server-side for
# the advisor GCC view to avoid the _get_sim_or_404 advisor check round-trip.
# ---------------------------------------------------------------------------

_LAYER_STEPS = {
    1: [('cold_email_campaign','Cold email'),('consulting_outreach','Outreach'),
        ('rate_card','Rate card'),('role_search','Role search'),
        ('linkedin_optimization','LinkedIn opt.'),('booking_page','Booking page'),
        ('consulting_proposal','Proposal'),('sow','SOW'),('agreement','Agreement'),
        ('referral_network','Referral net.'),('negotiation_script','Negotiation')],
    2: [('speaker_proposals','Speaking prop.'),('speaker_fee_rider','Speaker fee'),
        ('group_coaching_program','Group coaching'),('corporate_training_pitch','Corp. training'),
        ('workshop_curriculum','Workshop'),('waitlist_landing_page','Waitlist page'),
        ('alumni_reactivation','Alumni reactiv.'),('roi_calculator','ROI calculator')],
    3: [('course_curriculum','Course curric.'),('competitor_research','Competitor res.'),
        ('product_sales_page','Sales page'),('ebook_gumroad','E-book'),
        ('ab_test_plan','A/B test plan'),('membership_structure','Membership'),
        ('launch_email_sequence','Launch sequence'),('affiliate_program','Affiliate prog.'),
        ('testimonial_system','Testimonials'),('lapsed_buyer_winback','Lapsed buyer')],
    4: [('seo_content_calendar','SEO calendar'),('lead_magnet_funnel','Lead magnet'),
        ('newsletter_monetization','Newsletter'),('saas_product_spec','SaaS spec'),
        ('ip_licensing','IP licensing'),('affiliate_partnerships','Affiliate part.'),
        ('youtube_podcast_strategy','YouTube/pod.'),('community_flywheel','Community'),
        ('programmatic_ads','Prog. ads'),('winback_campaign','Win-back')],
    5: [('income_allocation','Income alloc.'),('compound_growth_model','Projections'),
        ('fund_recommendations','Fund recs.'),('ips','IPS'),('real_estate','Real estate'),
        ('tax_optimization','Tax optim.'),('entity_structure','Entity struct.'),
        ('dca_schedule','DCA schedule'),('insurance','Insurance'),
        ('estate_planning','Estate plan.')],
}

_LAYER_BLOCKERS = {
    2: 'consulting_outreach',
    3: 'group_coaching_program',
    4: 'product_sales_page',
    5: 'lead_magnet_funnel',
}

_UNLOCK_NOTES = {
    2: 'Activates once your Layer 1 consulting outreach is complete.',
    3: 'Activates once your Layer 2 group coaching program is complete.',
    4: 'Activates once your Layer 3 course curriculum and sales page are in place.',
    5: 'Activates once your Layer 4 lead magnet funnel is in place.',
}


def build_journey_data(simulation_id: str) -> dict:
    """Build per-layer journey step data for the GCC Journey tab.
    Mirrors get_journey() in layer6/routes.py — used server-side for advisor view."""
    from app.models.layer6 import Layer6Config, Layer6Cycle, Layer6ActionQueue
    from app.models.agent_action import AgentAction
    from app.models.simulation import Simulation
    from datetime import datetime as _dt, timedelta

    _sim = Simulation.query.get(simulation_id)
    _unlock_all = _sim.unlock_all_layers if _sim else False

    completed_by_type: dict = {}
    for a in AgentAction.query.filter_by(
        simulation_id=simulation_id, status=AgentAction.STATUS_COMPLETE,
    ).order_by(AgentAction.completed_at.asc()).all():
        completed_by_type[a.action_type] = a
    completed_types = set(completed_by_type)

    queued_by_type: dict = {}
    for q in Layer6ActionQueue.query.filter(
        Layer6ActionQueue.simulation_id == simulation_id,
        Layer6ActionQueue.status.in_([
            Layer6ActionQueue.STATUS_QUEUED,
            Layer6ActionQueue.STATUS_DISPATCHED,
        ])
    ).order_by(Layer6ActionQueue.created_at.asc()).all():
        queued_by_type[q.action_type] = q

    escalated_by_layer: dict = {}
    for e in Layer6ActionQueue.query.filter_by(
        simulation_id=simulation_id, status=Layer6ActionQueue.STATUS_ESCALATED,
    ).all():
        escalated_by_layer.setdefault(e.source_layer, []).append(e)

    config = Layer6Config.query.filter_by(simulation_id=simulation_id).first()
    last_cycle = Layer6Cycle.query.filter_by(simulation_id=simulation_id).order_by(
        Layer6Cycle.cycle_started_at.desc()
    ).first()
    cadence_map = {'daily': 1, 'every_3_days': 3, 'weekly': 7}
    eta_text = 'next cycle'
    if config and last_cycle:
        days = cadence_map.get(config.cadence, 1)
        next_run = last_cycle.cycle_started_at + timedelta(days=days)
        delta = next_run - _dt.utcnow()
        if delta.total_seconds() > 0:
            hours = delta.total_seconds() / 3600
            eta_text = f'in {int(hours)} hrs' if hours < 48 else f'in {int(hours / 24)} days'

    result = {}
    for layer_num, seq in _LAYER_STEPS.items():
        total = len(seq)
        blocker = _LAYER_BLOCKERS.get(layer_num)
        is_blocked = bool(blocker and blocker not in completed_types) and not _unlock_all
        steps = []
        for i, (atype, label) in enumerate(seq):
            artifact_fields = []
            artifact_version = None
            if atype in completed_types:
                status = 'complete'
                a = completed_by_type[atype]
                action_id = a.id
                raw = a.user_inputs or {}
                artifact_fields = [[k.replace('_', ' ').title(), str(v)[:80]]
                                   for k, v in list(raw.items())[:4] if v]
                artifact_version = 1
            elif atype in queued_by_type:
                q = queued_by_type[atype]
                status = 'running' if q.status == Layer6ActionQueue.STATUS_DISPATCHED else 'queued'
                action_id = q.agent_action_id
            else:
                status = 'pending'
                action_id = None
            steps.append({'seq': i + 1, 'type': atype, 'label': label,
                          'status': status, 'action_id': action_id,
                          'artifact_fields': artifact_fields,
                          'artifact_version': artifact_version})

        completed_count = sum(1 for s in steps if s['status'] == 'complete')
        layer_esc = escalated_by_layer.get(layer_num, [])
        suggested = None
        if not is_blocked:
            if layer_esc:
                suggested = {'state': 'escalated',
                             'label': f'{len(layer_esc)} actions need your approval',
                             'type': None, 'action_id': None}
            elif completed_count >= total:
                suggested = {'state': 'all_complete',
                             'label': 'All actions complete for this layer',
                             'type': None, 'action_id': None}
            else:
                for s in steps:
                    if s['status'] in ('queued', 'pending'):
                        prefix = '▶ Suggested first action' if completed_count == 0 else '▶ Suggested action'
                        suggested = {'state': 'queued',
                                     'label': f"{prefix}: {s['label']}",
                                     'type': s['type'], 'action_id': s['action_id']}
                        break

        latest_artifact = None
        for s in reversed(steps):
            if s['status'] == 'complete':
                a = completed_by_type[s['type']]
                raw = a.user_inputs or {}
                latest_artifact = {
                    'action_type': s['type'], 'label': s['label'], 'version': 1,
                    'fields': {k.replace('_', ' ').title(): str(v)[:80]
                               for k, v in list(raw.items())[:4] if v},
                }
                break

        result[str(layer_num)] = {
            'is_blocked': is_blocked,
            'unlock_note': _UNLOCK_NOTES.get(layer_num, '') if is_blocked else '',
            'total': total,
            'completed_count': completed_count,
            'steps': steps,
            'suggested': suggested,
            'latest_artifact': latest_artifact,
            'next_run_eta': eta_text,
            'escalated': len(layer_esc),
        }
    return result
