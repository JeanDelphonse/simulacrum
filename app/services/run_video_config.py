"""Run Videos settings (SIM-PRD-RUNVIDEO-001, RUN_VIDEOS_PLAN.md section 3).

Every weight, cap, length, voice, line template, lifetime and limit the run
videos use comes from here, stored in platform_settings under keys prefixed
rv_. A key with no row reads its default. set() validates before saving and
writes an audit row. Prices never live here (Admin > Pricing).

    run_video_config.get('rv_max_agent_lines')       -> 5
    run_video_config.set('rv_enabled', True, admin_id)
"""
from __future__ import annotations

import copy
import json
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

PREFIX = 'rv_'
PLAN_INCLUSION = ('free', 'priced')


class RunVideoConfigError(ValueError):
    pass


# Member lines (spoken in the member's own AI voice) are counsel strings and live
# in legal_text (rv_member_intro, rv_member_back), not here.
# Agent lines are chosen by what the records show an agent did, so one set of
# templates covers every agent. by_agent overrides a kind for one action_type,
# e.g. {"cold_email_campaign": {"emails": "Step {step} ..."}}. Placeholders are
# filled from the cycle record only; an unknown placeholder renders empty.
DEFAULT_TEMPLATES = {
    'agent': {
        'contacts': 'I found {contacts_added} new contacts{industry_clause} and added them to your CRM.',
        'emails': '{emails_sent_word} emails went out from this step{reply_clause}.',
        'review': 'My {label} draft is ready and waits for your approval.',
        'escalated': 'This one needs your decision before it goes further.',
        'failed': 'This step did not finish this cycle.',
        'running': 'I am still working on this; the results will show in a later cycle.',
        'done': 'My {label} work for this cycle is done.',
        'layer5': 'I prepared planning material for you to review.',
    },
    'by_agent': {},
    'orchestrator': {
        'greeting': 'Hi {first_name}.',
        'fallback_reasoning': 'Here is what I ran for you this cycle.',
        'dispatch': '{dispatched} agents dispatched this cycle',
        'suggest': 'Next cycle, I suggest the {label} agent, because {reason}.',
        'more': 'and {more} more agents worked this cycle',
        'reasoning_hud': "Orchestrator reasoning, from this cycle's record",
    },
    'world': {
        'came_back': 'Came back: {replied} replies, {opened} opened, {bounced} bounced',
        'booking': 'A call is booked for {when}.',
        'booking_clause': ', and a call is booked for {when}',
        'reply_clause': ', and {replies_word} came back with a reply',
        'waiting': 'Waiting for you: {pending} items',
    },
}

# key -> (type, default, extra, label, help). Types: bool, int, float, choice,
# str, json_list, json_templates, json_packs, datetime.
_SPEC = {
    # On / off and modes
    'rv_enabled': ('bool', False, None, 'Run videos on',
                   'Show a storyboard of each finished cycle on its cycle card. Only cycles that finish after this '
                   'is turned on get one.'),
    'rv_enabled_since': ('datetime', '', None, 'Turned on at (UTC)',
                         'Set automatically the first time Run videos is turned on. Cycles that finished before '
                         'this moment never get a video. Clear it only to move the start later.'),
    'rv_auto_enabled': ('bool', False, None, 'Make videos automatically',
                        'cron_run_videos.py queues a standard-voice video for each finished cycle at or above the '
                        'activity threshold, without the member clicking. Caps still apply.'),
    'rv_auto_max_per_run': ('int', 25, (1, 1000), 'Most cycles per automatic run',
                            'How many finished cycles one cron run scripts and queues at most; the rest wait for the '
                            'next run.'),
    'rv_auto_lookback_days': ('int', 3, (1, 60), 'Look back (days)',
                              'Automatic videos are made only for cycles that finished within this many days (and '
                              'after "Turned on at").'),
    'rv_share_enabled': ('bool', False, None, 'Members can share a cut',
                         'A "Share" button on a ready video makes a shorter public cut: standard voices only, no '
                         'reasoning, replies, bookings, Layer 5 or photo. Anyone with its link can watch it until it '
                         'expires or the member turns it off. Wording is DRAFT for counsel (S1-S3).'),
    'rv_share_days': ('int', 7, (1, 90), 'Share links last (days)',
                      'A shared cut\'s public link stops working after this; the member can share again.'),
    'rv_language_packs': ('json_packs', {}, None, 'Language packs',
                          'JSON object of language code: pack. Download the English pack, translate every text value '
                          '(keep each {placeholder}), and paste it here under its code, e.g. {"es": {...}}. A '
                          'language is offered to members only when its pack is complete.'),
    'rv_notify_ready': ('bool', True, None, 'Tell members when a video is ready',
                        'In-app notification, and email if their notification preferences allow it.'),
    'rv_plan_inclusion': ('choice', 'free', PLAN_INCLUSION, 'Plan inclusion',
                          'free while the members paywall is off. Any price goes in Admin > Pricing, never here.'),
    # Activity score (automatic videos)
    'rv_weight_dispatch': ('float', 1.0, (0, 100), 'Weight: agent dispatched', 'Points per dispatched agent.'),
    'rv_weight_email': ('float', 0.5, (0, 100), 'Weight: email sent', 'Points per email sent.'),
    'rv_weight_reply': ('float', 2.0, (0, 100), 'Weight: reply', 'Points per reply.'),
    'rv_weight_booking': ('float', 3.0, (0, 100), 'Weight: booking', 'Points per booked call.'),
    'rv_weight_approval': ('float', 1.0, (0, 100), 'Weight: approval', 'Points per draft the member approved.'),
    'rv_activity_threshold': ('float', 2.0, (0, 10000), 'Activity threshold',
                              'With automatic videos on, a cycle scoring below this keeps its storyboard as a '
                              'quiet-cycle recap and gets no automatic video (the member can still make one).'),
    # Caps
    'rv_cap_per_member_month': ('int', 8, (0, 1000), 'Videos per member per month',
                                'Renders stop for that member once reached. 0 = no videos.'),
    'rv_cap_platform_month_usd': ('float', 0.0, (0, 1000000), 'Platform monthly cost cap (USD)',
                                  'Estimated spend on voices and rendering across all members. Renders stop when '
                                  'reached. 0 = no renders until set.'),
    'rv_max_seconds': ('int', 90, (20, 600), 'Longest video (seconds)',
                       'Scenes past this length are dropped, lowest-priority agent lines first.'),
    'rv_max_agent_lines': ('int', 5, (1, 30), 'Most agent lines', 'Dispatched agents beyond this are summarised.'),
    'rv_max_reasoning_chars': ('int', 320, (60, 2000), 'Longest reasoning line (characters)',
                               'The orchestrator\'s reasoning is cut to its first two sentences, and to this length.'),
    'rv_max_member_lines': ('int', 3, (0, 10), 'Most member lines',
                            'Lines spoken in the member\'s own AI voice, when they opted in.'),
    # Pacing (the storyboard and the duration estimate)
    'rv_chars_per_second': ('float', 15.0, (5, 40), 'Narration speed (characters per second)',
                            'Used to estimate scene and video length before any audio exists.'),
    'rv_scene_pad_seconds': ('float', 0.6, (0, 5), 'Pause after each line (seconds)', ''),
    'rv_silent_scene_seconds': ('float', 3.4, (1, 15), 'Silent scene length (seconds)',
                                'Title, dispatch and results scenes with no narration.'),
    'rv_end_card_seconds': ('float', 6.0, (2, 20), 'End card length (seconds)', ''),
    # Voices and wording
    'rv_voice_orchestrator': ('str', '', 200, 'Orchestrator voice id', 'One ElevenLabs voice id (Load voices lists them). Speaks the opening and the suggestion.'),
    'rv_voices_agents': ('json_list', [], None, 'Agent voice ids',
                         'JSON list of ElevenLabs voice ids, assigned to agents in turn, e.g. ["id1", "id2"].'),
    'rv_voice_model': ('str', 'eleven_multilingual_v2', 100, 'Voice model', 'ElevenLabs model id.'),
    'rv_line_templates': ('json_templates', DEFAULT_TEMPLATES, None, 'Line templates',
                          'JSON. Every spoken and on-screen line. Placeholders come from the cycle\'s records '
                          'only. A line that names a contact, or uses a banned earnings phrase, stops the build.'),
    # Timing and limits
    'rv_settle_minutes': ('int', 30, (0, 10080), 'Settle time (minutes)',
                          'Wait this long after a cycle finishes, or until all its agents are done, before '
                          'writing its script.'),
    'rv_link_minutes': ('int', 60, (5, 10080), 'Video link lifetime (minutes)', 'How long a player link works; reopening the cycle gives a new one.'),
    'rv_retention_days': ('int', 90, (1, 3650), 'Keep videos for (days)', 'Then the files are deleted.'),
    'rv_max_retries': ('int', 2, (0, 10), 'Render retries', 'Failed renders go back in the queue this many times, then show as failed.'),
    # Rendering (the worker reads these from each job)
    'rv_fps': ('int', 24, (12, 30), 'Frames per second', 'Higher is smoother and slower to render.'),
    'rv_video_height': ('choice', '720', ('720', '1080'), 'Video height (pixels)', '16:9; 720 keeps files small.'),
    'rv_music_enabled': ('bool', True, None, 'Music bed', 'A quiet synthesized track under the voices.'),
    'rv_render_timeout_minutes': ('int', 30, (5, 240), 'Render timeout (minutes)',
                                  'A render still running after this is retried, up to the retry limit.'),
    'rv_clip_batch': ('int', 4, (1, 20), 'Voice lines per worker request',
                      'How many new narration lines SimiSI records per request from the worker.'),
    # Cost estimate inputs (estimates only; providers bill separately)
    'rv_voice_usd_per_1k_chars': ('float', 0.0, (0, 1000), 'Voice cost per 1,000 characters (USD)',
                                  'From your ElevenLabs plan, for the estimate in Observability.'),
    'rv_render_usd_per_min': ('float', 0.0, (0, 1000), 'Render cost per video minute (USD)',
                              'From your render host, for the estimate in Observability.'),
}

DEFAULTS = {k: v[1] for k, v in _SPEC.items()}
_TRUE = ('1', 'true', 'yes', 'on')


def _raw(key: str):
    try:
        from app.models.platform_settings import PlatformSetting
        return PlatformSetting.get(key, None)
    except Exception as exc:
        logger.error('run video setting %s unreadable, using default: %s', key, exc)
        return None


def _merge_templates(data: dict) -> dict:
    """Fill any missing template group or kind from the defaults."""
    out = copy.deepcopy(DEFAULT_TEMPLATES)
    for group, rows in data.items():
        if group not in out:
            raise RunVideoConfigError('Unknown template group: %s.' % group)
        if not isinstance(rows, dict):
            raise RunVideoConfigError('Template group %s must be an object.' % group)
        if group == 'by_agent':
            for action_type, kinds in rows.items():
                if not isinstance(kinds, dict):
                    raise RunVideoConfigError('by_agent.%s must be an object of kind: line.' % action_type)
                bad = [k for k in kinds if k not in DEFAULT_TEMPLATES['agent']]
                if bad:
                    raise RunVideoConfigError('Unknown kinds for %s: %s.' % (action_type, ', '.join(bad)))
                for v in kinds.values():
                    if not isinstance(v, str) or not v.strip():
                        raise RunVideoConfigError('Every template line must be non-empty text.')
                out['by_agent'][str(action_type)] = dict(kinds)
            continue
        for kind, line in rows.items():
            if kind not in DEFAULT_TEMPLATES[group]:
                raise RunVideoConfigError('Unknown template %s.%s.' % (group, kind))
            if not isinstance(line, str) or not line.strip():
                raise RunVideoConfigError('Template %s.%s must be non-empty text.' % (group, kind))
            out[group][kind] = line.strip()
    _check_banned(out)
    return out


def _check_banned(templates: dict) -> None:
    from app.services.compliance_filter import banned_phrases
    text = json.dumps(templates)
    hits = banned_phrases(text)
    if hits:
        raise RunVideoConfigError('Templates use banned earnings phrases: %s.' % ', '.join(hits))


def _validate(key: str, value):
    if key not in _SPEC:
        raise RunVideoConfigError('Unknown Run Videos setting: %s' % key)
    kind, _default, extra, label = _SPEC[key][:4]
    if kind == 'bool':
        if isinstance(value, bool):
            return value
        v = str(value if value is not None else '').strip().lower()
        if v in _TRUE:
            return True
        if v in ('0', 'false', 'no', 'off', ''):
            return False
        raise RunVideoConfigError('%s must be on or off.' % label)
    if kind in ('int', 'float'):
        if isinstance(value, bool):
            raise RunVideoConfigError('%s must be a number.' % label)
        try:
            n = int(str(value).strip()) if kind == 'int' else float(str(value).strip())
        except (TypeError, ValueError):
            raise RunVideoConfigError('%s must be a %s.' % (label, 'whole number' if kind == 'int' else 'number'))
        lo, hi = extra
        if n < lo or n > hi:
            raise RunVideoConfigError('%s must be between %s and %s.' % (label, lo, hi))
        return n
    if kind == 'choice':
        v = str(value or '').strip()
        if v not in extra:
            raise RunVideoConfigError('%s must be one of: %s.' % (label, ', '.join(extra)))
        return v
    if kind == 'str':
        v = str(value or '').strip()
        if len(v) > extra:
            raise RunVideoConfigError('%s is too long.' % label)
        return v
    if kind == 'datetime':
        v = str(value or '').strip()
        if not v:
            return ''
        try:
            datetime.fromisoformat(v)
        except ValueError:
            raise RunVideoConfigError('%s must be a date and time (YYYY-MM-DDTHH:MM:SS).' % label)
        return v
    try:
        data = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        raise RunVideoConfigError('%s must be JSON.' % label)
    if kind == 'json_list':
        if not isinstance(data, list) or not all(isinstance(x, str) and x.strip() for x in data):
            raise RunVideoConfigError('%s must be a JSON list of voice ids.' % label)
        return [x.strip() for x in data]
    if kind == 'json_templates':
        if not isinstance(data, dict):
            raise RunVideoConfigError('%s must be a JSON object.' % label)
        return _merge_templates(data)
    if kind == 'json_packs':
        from app.services.run_video_lang import PackError, validate_packs
        try:
            return validate_packs(data)
        except PackError as exc:
            raise RunVideoConfigError(str(exc))
    raise RunVideoConfigError('Unsupported setting type for %s.' % key)


def get(key: str):
    """The typed value for key, or its default. Never raises for a known key."""
    if key not in _SPEC:
        raise KeyError(key)
    raw = _raw(key)
    if raw in (None, ''):
        return copy.deepcopy(DEFAULTS[key])
    try:
        return _validate(key, raw)
    except RunVideoConfigError as exc:
        logger.error('run video setting %s holds a bad value, using default: %s', key, exc)
        return copy.deepcopy(DEFAULTS[key])


def set(key: str, value, admin_id: str | None):     # noqa: A001 (same interface as founder_config)
    """Validate and save. Returns the clean value. Raises RunVideoConfigError.

    Turning rv_enabled on for the first time stamps rv_enabled_since, so only
    cycles that finish after launch qualify (RUN_VIDEOS_PLAN Q4)."""
    clean = _validate(key, value)
    from app.models.audit_log import AuditLog
    from app.models.platform_settings import PlatformSetting
    stored = json.dumps(clean) if isinstance(clean, (dict, list)) else ('1' if clean is True else '0' if clean is False else str(clean))
    AuditLog.log('run_video_setting', user_id=admin_id, metadata={'key': key, 'value': stored[:500]})
    PlatformSetting.set(key, stored, updated_by=admin_id)    # commits
    if key == 'rv_enabled' and clean and not get('rv_enabled_since'):
        since = datetime.utcnow().replace(microsecond=0).isoformat()
        PlatformSetting.set('rv_enabled_since', since, updated_by=admin_id)
    return clean


def all_settings() -> dict:
    return {k: get(k) for k in _SPEC}


def rows() -> list:
    """For the admin page: one dict per setting, in declaration order."""
    out = []
    for key, (kind, default, extra, label, help_text) in _SPEC.items():
        value = get(key)
        out.append({'key': key, 'type': kind, 'value': value, 'default': default, 'label': label,
                    'help': help_text, 'choices': list(extra) if kind == 'choice' else None,
                    'range': list(extra) if kind in ('int', 'float') else None,
                    'json': json.dumps(value, indent=2, ensure_ascii=False) if kind.startswith('json') else None})
    return out


def enabled_since():
    """The launch moment as a datetime, or None."""
    v = get('rv_enabled_since')
    if not v:
        return None
    try:
        return datetime.fromisoformat(v)
    except ValueError:
        return None


def templates() -> dict:
    return get('rv_line_templates')
