"""SDVA admin settings (SIM-PRD-SDVA-001, Admin -> SDVA -> Settings).

Every budget, price, threshold, model choice and policy the Self-Directed
Venture Agent uses comes from here; nothing is hardcoded in the agent. Values
live in platform_settings under keys prefixed sdva_; a key with no row reads
its default. set() validates by type, writes the audit log and commits.

    sdva_config.get('sdva_budget_usd')               -> 10.0
    sdva_config.set('sdva_budget_usd', 15, admin_id)
"""
from __future__ import annotations

import copy
import json
import logging
import re

logger = logging.getLogger(__name__)

PREFIX = 'sdva_'

MODEL_TIERS = ('haiku', 'sonnet', 'opus')
TIERS = ('early_signal', 'validated')               # the minimum tier to publish (assumptions only never publishes)
REFUND_POLICIES = ('none_after_transfer', 'window')
METHODS = ('landing_page', 'organic_post', 'interviews', 'outreach')

DEFAULT_AREAS = ['Sales and revenue operations', 'Finance and accounting', 'Human resources and hiring',
                 'Customer support', 'Marketing', 'Operations and logistics', 'Procurement and suppliers',
                 'Legal and compliance', 'IT and security', 'Product and engineering', 'Healthcare administration',
                 'Education and training']

ON_OFF = ('off', 'on')

# key -> (type, default, extra, label, help).
# Types: float, int, choice, str, json, date, optfloat (blank allowed), time (HH:MM), tz (IANA zone).
_SPEC = {
    # Budget
    'sdva_budget_usd': ('float', 10.0, (0.1, 1000.0), 'Budget per idea (USD)',
                        'Hard cap on model token cost for one idea, all steps and pivots included.'),
    'sdva_warn_pct': ('int', 80, (1, 100), 'Budget warning at (%)',
                      'A warning is logged once spending reaches this share of the budget.'),
    'sdva_max_concurrent': ('int', 1, (1, 20), 'Maximum concurrent runs',
                            'Runs executing at the same time (running or paused).'),
    # Model routing per role
    'sdva_model_scan': ('choice', 'haiku', MODEL_TIERS, 'Model: scanning and summarising',
                        'Discovery scan, human roles, page fields.'),
    'sdva_model_draft': ('choice', 'sonnet', MODEL_TIERS, 'Model: drafting', 'Artifacts and test design.'),
    'sdva_model_evaluate': ('choice', 'sonnet', MODEL_TIERS, 'Model: evaluation',
                            'Assumption ranking and the five forces. The Founder Track evaluation uses its own model.'),
    'sdva_model_verdict': ('choice', 'sonnet', MODEL_TIERS, 'Model: verdict explanation',
                           'Explains the verdict. The verdict itself comes from the locked rule and the evidence.'),
    # Prices (USD per million tokens) used for the pre-call estimate and the cost log
    'sdva_price_haiku_in': ('float', 1.0, (0.0, 1000.0), 'Haiku input $/Mtok', ''),
    'sdva_price_haiku_out': ('float', 5.0, (0.0, 1000.0), 'Haiku output $/Mtok', ''),
    'sdva_price_sonnet_in': ('float', 3.0, (0.0, 1000.0), 'Sonnet input $/Mtok', ''),
    'sdva_price_sonnet_out': ('float', 15.0, (0.0, 1000.0), 'Sonnet output $/Mtok', ''),
    'sdva_price_opus_in': ('float', 5.0, (0.0, 1000.0), 'Opus input $/Mtok', ''),
    'sdva_price_opus_out': ('float', 25.0, (0.0, 1000.0), 'Opus output $/Mtok', ''),
    'sdva_price_web_search': ('float', 0.01, (0.0, 10.0), 'Web search $ per search',
                              'Used for the daily picks research cost.'),
    'sdva_chars_per_token': ('float', 3.5, (1.0, 10.0), 'Characters per token (estimate)',
                             'Used to estimate input tokens before a call.'),
    # Discovery
    'sdva_areas': ('json', DEFAULT_AREAS, None, 'Functional areas',
                   'One per line. SDVA picks from these when no area is given.'),
    'sdva_locations': ('json', [], 'optional', 'Markets (locations)',
                       'One per line, broadest first, levels separated by ">": a country or region, then a '
                       'state or province, then a city. Examples: "Canada", "United States > Texas > Austin", '
                       '"Europe > Germany", "Nigeria > Lagos > Ikeja". SDVA looks for ventures that serve '
                       'customers there. Leave empty to look anywhere.'),
    'sdva_location_pct': ('int', 100, (0, 100), 'Market focus share (%)',
                          'Chance a run targets one of the markets above instead of anywhere. '
                          'Ignored when no markets are listed.'),
    'sdva_explore_pct': ('int', 70, (0, 100), 'Explore share (%)',
                         'Chance of trying a new area (or market) instead of the best-performing one.'),
    'sdva_discovery_candidates': ('int', 10, (3, 30), 'Ideas looked at per discovery',
                                  'The first 37% set the bar; SDVA takes the first later idea that beats it.'),
    'sdva_similarity_pct': ('int', 50, (10, 100), 'Similar-idea threshold (%)',
                            'An idea this similar to an earlier one is skipped.'),
    'sdva_artifact_max_words': ('int', 900, (150, 4000), 'Artifact length cap (words)', ''),
    # Tests and kill rules
    'sdva_methods': ('json', list(METHODS), None, 'Allowed test methods',
                     'Cheapest first: landing_page, organic_post, interviews, outreach.'),
    'sdva_min_sample': ('int', 50, (5, 100000), 'Minimum sample per test',
                        'A test cannot be judged on fewer responses.'),
    'sdva_landing_days': ('int', 14, (1, 120), 'Landing page test window (days)',
                          'The test closes after this many days even if the sample is short.'),
    'sdva_max_pivots': ('int', 2, (0, 10), 'Maximum pivots per idea', ''),
    'sdva_top_assumptions': ('int', 3, (1, 10), 'Top-ranked assumptions',
                             'How many of the riskiest assumptions the Validated tier needs.'),
    # Evidence tiers
    'sdva_min_publish_tier': ('choice', 'early_signal', TIERS, 'Minimum tier to publish', ''),
    'sdva_early_signal_sample': ('int', 50, (1, 100000), 'Early signal: sample size',
                                 'Responses behind the passed riskiest assumption.'),
    'sdva_validated_sample': ('int', 100, (1, 100000), 'Validated: sample size per assumption', ''),
    # Sale
    'sdva_default_price_cents': ('int', 49900, (50, 100000000), 'SDVA sale price (cents)',
                                 'What every unsold SDVA venture sells for, on /ventures, venture pages and '
                                 'checkout. Sold ventures keep the price that was paid.'),
    'sdva_default_stake_pct': ('float', 10.0, (0.0, 100.0), 'SimiSI retained stake (%)',
                               'The equity SimiSI keeps in every unsold venture; the buyer owns the rest.'),
    'sdva_checkout_hold_minutes': ('int', 35, (31, 1440), 'Checkout hold (minutes)',
                                   'While one buyer is at checkout nobody else can start one. Stripe needs '
                                   'more than 30 minutes.'),
    'sdva_refund_policy': ('choice', 'none_after_transfer', REFUND_POLICIES, 'Refund policy', ''),
    'sdva_refund_days': ('int', 0, (0, 365), 'Refund window (days)', 'Used when the policy is "window".'),
    'sdva_incorporated_on': ('date', '', None, 'SimiSI incorporated on',
                             'Sales stay closed until this and the counsel sign-off are set.'),
    'sdva_counsel_signoff_at': ('date', '', None, 'Counsel sign-off (sale terms)', ''),
    'sdva_stake_instrument': ('str', '', 200, 'Default stake instrument',
                              'As chosen by counsel, for example common stock at incorporation.'),
    # Daily picks (/ventures)
    'sdva_picks_per_day': ('int', 5, (1, 50), 'Picks per day', 'Ventures shown under "Today\'s five".'),
    'sdva_picks_run_at': ('time', '21:00', None, 'Daily run time (HH:MM)',
                          'Local time in the zone below. Each run picks the next day\'s ventures.'),
    'sdva_picks_tz': ('tz', 'America/Los_Angeles', None, 'Time zone', 'An IANA zone, for example America/Los_Angeles.'),
    'sdva_picks_max_source_months': ('int', 12, (1, 120), 'Maximum source age (months)',
                                     'Older market facts are not shown and not accepted from research.'),
    'sdva_picks_max_usd': ('optfloat', '', (0.01, 1000.0), 'Maximum AI spend per daily run (USD)',
                           'Leave blank to keep the daily job switched off.'),
    'sdva_picks_publish_unreviewed': ('choice', 'off', ON_OFF, 'Publish market facts without review',
                                      'Off: a fact shows on /ventures only after an admin approves it.'),
    'sdva_picks_model': ('choice', 'sonnet', MODEL_TIERS, 'Model: market research', 'Runs web search and checks the source.'),
    # Personal data
    'sdva_retention_days': ('int', 90, (1, 3650), 'Personal data retention (days)',
                            'Landing-page sign-up emails are deleted after this.'),
}

DEFAULTS = {k: v[1] for k, v in _SPEC.items()}
GROUPS = (
    ('Budget', ('sdva_budget_usd', 'sdva_warn_pct', 'sdva_max_concurrent')),
    ('Models', ('sdva_model_scan', 'sdva_model_draft', 'sdva_model_evaluate', 'sdva_model_verdict',
                'sdva_price_haiku_in', 'sdva_price_haiku_out', 'sdva_price_sonnet_in', 'sdva_price_sonnet_out',
                'sdva_price_opus_in', 'sdva_price_opus_out', 'sdva_price_web_search', 'sdva_chars_per_token')),
    ('Discovery', ('sdva_areas', 'sdva_locations', 'sdva_location_pct', 'sdva_explore_pct', 'sdva_discovery_candidates', 'sdva_similarity_pct',
                   'sdva_artifact_max_words')),
    ('Tests and kill rules', ('sdva_methods', 'sdva_min_sample', 'sdva_landing_days', 'sdva_max_pivots',
                              'sdva_top_assumptions')),
    ('Evidence tiers', ('sdva_min_publish_tier', 'sdva_early_signal_sample', 'sdva_validated_sample')),
    ('Sale', ('sdva_default_price_cents', 'sdva_default_stake_pct', 'sdva_checkout_hold_minutes',
              'sdva_refund_policy', 'sdva_refund_days',
              'sdva_incorporated_on', 'sdva_counsel_signoff_at', 'sdva_stake_instrument')),
    ('Daily picks (/ventures)', ('sdva_picks_per_day', 'sdva_picks_run_at', 'sdva_picks_tz',
                                 'sdva_picks_max_source_months', 'sdva_picks_max_usd',
                                 'sdva_picks_publish_unreviewed', 'sdva_picks_model')),
    ('Personal data', ('sdva_retention_days',)),
)

_DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
_TIME_RE = re.compile(r'^([01]?\d|2[0-3]):([0-5]\d)$')
LOCATION_SEP = '>'
LOCATION_MAX_LEVELS = 4
ANYWHERE = 'Anywhere'


def normalize_location(text) -> str:
    """'united states >texas> Austin ' -> 'united states > texas > Austin'. Raises SdvaConfigError."""
    raw = re.sub(r'\s+', ' ', str(text or '')).strip()
    if not raw:
        return ''
    if raw.lower() == ANYWHERE.lower():
        return ANYWHERE
    parts = [p.strip() for p in raw.split(LOCATION_SEP)]
    if any(not p for p in parts):
        raise SdvaConfigError('"%s": a level between ">" is empty.' % raw[:80])
    if len(parts) > LOCATION_MAX_LEVELS:
        raise SdvaConfigError('"%s": use at most %d levels (region or country > state or province > '
                              'city).' % (raw[:80], LOCATION_MAX_LEVELS))
    if any(len(p) > 60 for p in parts):
        raise SdvaConfigError('"%s": each level is at most 60 characters.' % raw[:80])
    return (' %s ' % LOCATION_SEP).join(parts)


def location_label(loc) -> str:
    """'United States > Texas > Austin' -> 'Austin, Texas, United States' (narrowest first)."""
    parts = [p.strip() for p in str(loc or '').split(LOCATION_SEP) if p.strip()]
    return ', '.join(reversed(parts))


class SdvaConfigError(ValueError):
    pass


def _raw(key: str):
    try:
        from app.models.platform_settings import PlatformSetting
        return PlatformSetting.get(key, None)
    except Exception as exc:
        logger.error('sdva setting %s unreadable, using default: %s', key, exc)
        return None


def _validate(key: str, value):
    if key not in _SPEC:
        raise SdvaConfigError('Unknown setting %s.' % key)
    kind, _default, extra, label, _help = _SPEC[key]
    if kind in ('int', 'float'):
        try:
            v = float(str(value).strip()) if kind == 'float' else int(float(str(value).strip()))
        except (TypeError, ValueError):
            raise SdvaConfigError('%s must be a number.' % label)
        if v != v:                      # NaN
            raise SdvaConfigError('%s must be a number.' % label)
        lo, hi = extra
        if v < lo or v > hi:
            raise SdvaConfigError('%s must be between %s and %s.' % (label, lo, hi))
        return v
    if kind == 'choice':
        v = str(value or '').strip()
        if v not in extra:
            raise SdvaConfigError('%s must be one of: %s.' % (label, ', '.join(extra)))
        return v
    if kind == 'date':
        v = str(value or '').strip()
        if v and not _DATE_RE.match(v):
            raise SdvaConfigError('%s must be a date (YYYY-MM-DD) or empty.' % label)
        return v
    if kind == 'str':
        return str(value or '').strip()[:extra]
    if kind == 'optfloat':
        raw = str(value if value is not None else '').strip()
        if not raw:
            return ''
        try:
            v = float(raw)
        except ValueError:
            raise SdvaConfigError('%s must be a number or blank.' % label)
        lo, hi = extra
        if v != v or v < lo or v > hi:
            raise SdvaConfigError('%s must be between %s and %s, or blank.' % (label, lo, hi))
        return v
    if kind == 'time':
        m = _TIME_RE.match(str(value or '').strip())
        if not m:
            raise SdvaConfigError('%s must be a time such as 21:00.' % label)
        return '%02d:%s' % (int(m.group(1)), m.group(2))
    if kind == 'tz':
        v = str(value or '').strip()
        try:
            from zoneinfo import ZoneInfo
            ZoneInfo(v)
        except Exception:
            raise SdvaConfigError('%s must be a time zone such as America/Los_Angeles.' % label)
        return v
    if kind == 'json':
        v = value
        if isinstance(v, str):
            s = v.strip()
            try:
                v = json.loads(s) if s.startswith('[') else [ln.strip() for ln in s.splitlines() if ln.strip()]
            except ValueError:
                raise SdvaConfigError('%s is not valid.' % label)
        if extra == 'optional' and isinstance(v, list) and not v:
            return []
        if not isinstance(v, list) or not v or not all(isinstance(x, str) and x.strip() for x in v):
            raise SdvaConfigError('%s needs at least one entry.' % label)
        if key == 'sdva_locations':
            out = []
            for x in v:
                loc = normalize_location(x)
                if loc == ANYWHERE:
                    raise SdvaConfigError('Leave Markets empty to look anywhere; do not list "Anywhere".')
                if loc.lower() not in [o.lower() for o in out]:
                    out.append(loc)
            return out[:100]
        v = [x.strip()[:120] for x in v][:50]
        if key == 'sdva_methods':
            bad = [x for x in v if x not in METHODS]
            if bad:
                raise SdvaConfigError('Unknown test method: %s.' % ', '.join(bad))
        return v
    raise SdvaConfigError('Unsupported setting type.')


def get(key: str):
    """The typed value for key, or its default. Never raises for a known key."""
    if key not in _SPEC:
        raise KeyError(key)
    raw = _raw(key)
    if raw in (None, ''):
        return copy.deepcopy(DEFAULTS[key])
    try:
        return _validate(key, raw)
    except SdvaConfigError as exc:
        logger.error('sdva setting %s holds a bad value (%r), using default: %s', key, raw, exc)
        return copy.deepcopy(DEFAULTS[key])


def set(key: str, value, admin_id: str):     # noqa: A001 (same interface as founder_config)
    """Validate and save. Returns the clean value. Raises SdvaConfigError."""
    clean = _validate(key, value)
    if key == 'sdva_early_signal_sample' and clean > get('sdva_validated_sample'):
        raise SdvaConfigError('The Early signal sample cannot be larger than the Validated sample.')
    if key == 'sdva_validated_sample' and clean < get('sdva_early_signal_sample'):
        raise SdvaConfigError('The Validated sample cannot be smaller than the Early signal sample.')
    from app.models.audit_log import AuditLog
    from app.models.platform_settings import PlatformSetting
    stored = json.dumps(clean) if isinstance(clean, (dict, list)) else str(clean)
    AuditLog.log('sdva_setting', user_id=admin_id, metadata={'key': key, 'value': stored[:500]})
    PlatformSetting.set(key, stored, updated_by=admin_id)    # commits
    return clean


def all_settings() -> dict:
    return {k: get(k) for k in _SPEC}


def spec_rows() -> list:
    """[{group, rows: [{key, label, help, type, value, choices}]}] for the settings tab."""
    values = all_settings()
    out = []
    for title, keys in GROUPS:
        rows = []
        for k in keys:
            kind, _d, extra, label, help_ = _SPEC[k]
            v = values[k]
            rows.append({'key': k, 'label': label, 'help': help_, 'type': kind,
                         'value': '\n'.join(v) if kind == 'json' else v,
                         'choices': list(extra) if kind == 'choice' else None})
        out.append({'group': title, 'rows': rows})
    return out


def sales_open() -> bool:
    """Sales need SimiSI's incorporation date and counsel sign-off (PRD, Sale)."""
    return bool(get('sdva_incorporated_on')) and bool(get('sdva_counsel_signoff_at'))


def price_per_mtok(tier: str) -> tuple:
    tier = tier if tier in MODEL_TIERS else 'sonnet'
    return float(get('sdva_price_%s_in' % tier)), float(get('sdva_price_%s_out' % tier))
