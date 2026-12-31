"""Simulation page settings (SIMULATION_PAGE_V2_PLAN.md section 4).

Every count, scale, rule and label of the member's simulation page that a
business person might change, stored in platform_settings under keys prefixed
sp_. A key with no row reads its default; set() validates and writes an audit
row. Wording counsel reviews lives in legal_text (sp_* keys), not here.

    sim_page_config.get('sp_recommended_n')          -> 3
    sim_page_config.all_settings()                   -> {key: value}  (one query)
"""
from __future__ import annotations

import copy
import json
import logging

logger = logging.getLogger(__name__)

PREFIX = 'sp_'


class SimPageConfigError(ValueError):
    pass


DEFAULT_TAGLINES = {
    '1': '1:1 Time-for-Money',
    '2': 'One to Many',
    '3': 'Built once, sold repeatedly',
    '4': 'Systems That Scale',
    '5': 'Planning what to do with what you earn',
}

# key -> (type, default, extra, label, help)
_SPEC = {
    'sp_recommended_n': ('int', 3, (1, 10), 'Recommended agents per layer',
                         'How many agents "Turn on the N recommended" turns on. A lower number is easier to '
                         'weigh; the full list stays below it.'),
    'sp_default_layer': ('choice', 'start', ('start', 'next', 'first'), 'Layer shown first',
                         'Which layer opens when the link names none: the "Start here" layer, the "Next" layer, '
                         'or always Layer 1.'),
    'sp_badge_finished_rule': ('choice', 'all_on_done', ('all_on_done', 'any_done'), 'When a layer counts as finished',
                               'all_on_done: at least one agent is on and every agent that is on is done. '
                               'any_done: at least one agent is done. Decides the Start here / Next badges.'),
    'sp_opp_scale_max_usd': ('int', 0, (0, 10_000_000), 'Opportunity bar maximum ($ a month)',
                             'The right end of every opportunity bar. 0 = automatic: the largest high end in the '
                             'layer, rounded up.'),
    'sp_opp_scale_round_usd': ('int', 1000, (1, 1_000_000), 'Round the automatic maximum up to ($)',
                               'The step the automatic opportunity bar maximum is rounded up to.'),
    'sp_number_scale_pad_pct': ('int', 25, (0, 100), 'Number cards: space after the high end (%)',
                                'The rate and income bars run from 0 to the high end plus this percentage.'),
    'sp_bullets_count': ('int', 3, (1, 5), 'Bullets per layer',
                         'How many "Why this layer fits you" bullets are asked for and shown.'),
    'sp_layer_taglines': ('json_taglines', DEFAULT_TAGLINES, None, 'Layer taglines',
                          'The small line above each layer headline, e.g. "LAYER 2 · ONE TO MANY". JSON object '
                          'of layer number: text.'),
    'sp_next_step_enabled': ('bool', True, None, 'Show "Your next step"',
                             'The navy card with one suggested action.'),
    'sp_agent_match_min': ('float', 0.25, (0.0, 1.0), 'Opportunity to agent match threshold',
                           '"Build this with agents" marks the agents whose keywords match the opportunity at '
                           'least this well (0 to 1). With no match, the layer\'s recommended agents are used.'),
    # Manage agents page, /simulations/<id>/setup (MANAGE_AGENTS_V2_PLAN.md)
    'ma_default_layer': ('choice', 'first_empty', ('first_empty', 'first'), 'Manage agents: layer shown first',
                         'Which layer opens when the link names none: the first unlocked layer with nothing '
                         'picked (else Layer 1), or always Layer 1.'),
    'ma_show_ai_picks': ('bool', True, None, 'Manage agents: show "Use the AI picks"',
                         'Offer the stored AI picks as a starting point. Hidden anyway when a simulation has '
                         'no AI picks.'),
    'ma_launch_needs_details': ('bool', True, None, 'Manage agents: launch waits for missing details',
                                '"Save and launch" stops while a picked agent has a required detail that '
                                'nothing can fill in (not saved, not guessable from the resume). Off: launch '
                                'goes ahead and the agent runs with what it has, as before.'),
    'ma_param_max_chars': ('int', 2000, (100, 20000), 'Manage agents: longest parameter answer (characters)',
                           'Answers longer than this are refused with a message under the field.'),
    # Growth Command Center v2 (GCC_V2_PLAN.md section 9)
    'gcc_needs_inline': ('int', 5, (0, 50), 'GCC: items shown under "Needs you"',
                         'How many waiting items Today lists inline, newest first. The rest are one click away.'),
    'gcc_cycle_gap_days': ('int', 7, (1, 365), 'GCC: days without a cycle that count as a gap',
                           'Activity shows a "No cycles for ..." divider when two cycles are further apart than this.'),
    'gcc_cycles_page_size': ('int', 10, (1, 100), 'GCC: cycles per page in Activity',
                             'How many cycles Activity shows before "Load more".'),
    'gcc_suggest_snooze_days': ('int', 14, (0, 365), 'GCC: days "Not now" hides a suggestion',
                                'After the member presses Not now, that agent is not suggested again for this many days.'),
    'gcc_overview_min_seconds': ('int', 60, (10, 600), 'GCC: shortest expected video overview (seconds)',
                                 'Overviews shorter than this are flagged in the history.'),
    'gcc_overview_max_seconds': ('int', 90, (10, 1200), 'GCC: longest expected video overview (seconds)',
                                 'Overviews longer than this are flagged in the history.'),
    'gcc_autosave_ms': ('int', 800, (200, 5000), 'GCC: autosave delay for leading signals (ms)',
                        'How long after the last keystroke a leading signal saves.'),
    'gcc_last_cycle_items': ('int', 6, (1, 50), 'GCC: completed actions listed for the last cycle',
                             'How many of the last cycle\'s completed actions Today lists.'),
    'gcc_step_body_max_chars': ('int', 20000, (500, 100000), 'GCC: longest message a member can write in a scheduled email',
                                'The editor for an upcoming email in Activity refuses a message longer than this.'),
    'gcc_run_poll_seconds': ('int', 5, (2, 120), 'GCC: how often running agents refresh (seconds)',
                             'While an agent is starting, running or waiting its turn, the GCC checks its status '
                             'this often and updates it in place. Nothing is checked when no agent is running.'),
    'dash_show_all_after': ('int', 5, (1, 100), 'Dashboard: simulations listed before "Show all"',
                            'Your simulations shows this many rows; the rest open with "Show all N". '
                            'The Complete and Pending filters always list every match.'),
    'dash_pickup_rule': ('choice', 'latest_cycle', ('latest_cycle', 'latest_created'),
                         'Dashboard: which simulation "Pick up where you left off" shows',
                         'latest_cycle: the complete simulation with the most recent cycle (on a tie or with no '
                         'cycles, the newest one). latest_created: always the newest complete simulation.'),
    'home_setup_minutes': ('int', 3, (1, 60), 'Home page: minutes to get a plan ("about N minutes")',
                           'Shown in the hero and closing note lines on the home page.'),
    'home_walkthrough_minutes': ('int', 3, (1, 60), 'Home page: length of the walkthrough video (minutes)',
                                 'Shown in "Watch the N-minute walkthrough". Change it when the video changes.'),
    'agent_worker_budget_seconds': ('int', 600, (60, 3300), 'Agent worker: how long one run keeps starting agents (seconds)',
                                    'cron_agents.py runs every minute. After this long it starts no new agent and '
                                    'leaves the rest to the next run (the agent already running always finishes).'),
    'agent_worker_alive_seconds': ('int', 300, (90, 3600), 'Agent worker: counts as running if seen within (seconds)',
                                   'If cron_agents.py has not checked in for this long, cycles fall back to running '
                                   'agents inside the web server, as before, so nothing waits on a missing cron.'),
    'agent_worker_max_wait_hours': ('int', 24, (1, 168), 'Agent worker: oldest waiting agent it will still start (hours)',
                                    'An agent that has waited longer than this is marked "never started" instead of '
                                    'being run late (for example after the worker was down for days).'),
}

DEFAULTS = {k: v[1] for k, v in _SPEC.items()}
_TRUE = ('1', 'true', 'yes', 'on')


def _validate(key: str, value):
    if key not in _SPEC:
        raise SimPageConfigError('Unknown simulation page setting: %s' % key)
    kind, _default, extra, label = _SPEC[key][:4]
    if kind == 'bool':
        if isinstance(value, bool):
            return value
        v = str(value if value is not None else '').strip().lower()
        if v in _TRUE:
            return True
        if v in ('0', 'false', 'no', 'off', ''):
            return False
        raise SimPageConfigError('%s must be on or off.' % label)
    if kind in ('int', 'float'):
        if isinstance(value, bool):
            raise SimPageConfigError('%s must be a number.' % label)
        try:
            n = int(str(value).strip()) if kind == 'int' else float(str(value).strip())
        except (TypeError, ValueError):
            raise SimPageConfigError('%s must be a %s.' % (label, 'whole number' if kind == 'int' else 'number'))
        lo, hi = extra
        if n < lo or n > hi:
            raise SimPageConfigError('%s must be between %s and %s.' % (label, lo, hi))
        return n
    if kind == 'choice':
        v = str(value or '').strip()
        if v not in extra:
            raise SimPageConfigError('%s must be one of: %s.' % (label, ', '.join(extra)))
        return v
    if kind == 'json_taglines':
        try:
            data = json.loads(value) if isinstance(value, str) else value
        except ValueError:
            raise SimPageConfigError('%s must be JSON.' % label)
        if not isinstance(data, dict):
            raise SimPageConfigError('%s must be a JSON object of layer number: text.' % label)
        out = dict(DEFAULT_TAGLINES)
        for k, v in data.items():
            if str(k) not in DEFAULT_TAGLINES:
                raise SimPageConfigError('%s: layers are 1 to 5 (got %s).' % (label, k))
            if not isinstance(v, str) or not v.strip() or len(v.strip()) > 80:
                raise SimPageConfigError('%s: layer %s needs text of up to 80 characters.' % (label, k))
            out[str(k)] = v.strip()
        from app.services.compliance_filter import banned_phrases
        hits = banned_phrases(' \n'.join(out.values()))
        if hits:
            raise SimPageConfigError('%s use banned earnings phrases: %s.' % (label, ', '.join(hits)))
        return out
    raise SimPageConfigError('Unsupported setting type for %s.' % key)


def _typed(key: str, raw):
    if raw in (None, ''):
        return copy.deepcopy(DEFAULTS[key])
    try:
        return _validate(key, raw)
    except SimPageConfigError as exc:
        logger.error('simulation page setting %s holds a bad value, using default: %s', key, exc)
        return copy.deepcopy(DEFAULTS[key])


def get(key: str):
    """The typed value for key, or its default. Never raises for a known key."""
    if key not in _SPEC:
        raise KeyError(key)
    try:
        from app.models.platform_settings import PlatformSetting
        raw = PlatformSetting.get(key, None)
    except Exception as exc:
        logger.error('simulation page setting %s unreadable, using default: %s', key, exc)
        raw = None
    return _typed(key, raw)


def all_settings() -> dict:
    """Every setting, typed, in one query."""
    rows = {}
    try:
        from app.models.platform_settings import PlatformSetting
        rows = {r.key: r.value for r in
                PlatformSetting.query.filter(PlatformSetting.key.in_(list(_SPEC))).all()}
    except Exception as exc:
        logger.error('simulation page settings unreadable, using defaults: %s', exc)
    return {k: _typed(k, rows.get(k)) for k in _SPEC}


def set(key: str, value, admin_id: str | None):     # noqa: A001 (same interface as run_video_config)
    clean = _validate(key, value)
    from app.models.audit_log import AuditLog
    from app.models.platform_settings import PlatformSetting
    stored = json.dumps(clean) if isinstance(clean, (dict, list)) else (
        '1' if clean is True else '0' if clean is False else str(clean))
    AuditLog.log('sim_page_setting', user_id=admin_id, metadata={'key': key, 'value': stored[:500]})
    PlatformSetting.set(key, stored, updated_by=admin_id)    # commits
    return clean


def rows() -> list:
    """For the admin page: one dict per setting, in declaration order."""
    values = all_settings()
    out = []
    for key, (kind, default, extra, label, help_text) in _SPEC.items():
        value = values[key]
        out.append({'key': key, 'type': kind, 'value': value, 'default': default, 'label': label,
                    'help': help_text, 'choices': list(extra) if kind == 'choice' else None,
                    'range': list(extra) if kind in ('int', 'float') else None,
                    'json': json.dumps(value, indent=2, ensure_ascii=False) if kind.startswith('json') else None})
    return out
