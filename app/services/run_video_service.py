"""Run Videos state machine (RUN_VIDEOS_PLAN.md section 3). Phase 1: storyboards.

Every status change goes through transition(), which writes a RunVideoEvent.
Phase 1 creates a row when the owner first opens a finished cycle's card:

    (cycle finished after launch and settled)
      no dispatched agents ──▶ quiet
      script builds          ──▶ scripted   (storyboard shown)
      a guard fails          ──▶ failed     (error code only, no script kept)
"""
from __future__ import annotations

import json
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

ACTOR_SYSTEM = 'system'


def transition(video, to_status: str, actor: str, event: str, detail: dict | None = None) -> None:
    """Change status and write the event row. The caller commits."""
    from app.extensions import db
    from app.models.run_video import RunVideo, RunVideoEvent
    if to_status not in RunVideo.STATUSES:
        raise ValueError('unknown run video status %r' % to_status)
    db.session.add(RunVideoEvent(run_video_id=video.id, event=event, from_status=video.status or None,
                                 to_status=to_status, actor=(actor or ACTOR_SYSTEM)[:20],
                                 detail=json.dumps(detail, sort_keys=True) if detail else None))
    video.status = to_status
    video.updated_at = datetime.utcnow()


def _legal(key, **values):
    from app.services import legal_text
    return legal_text.get(key, **values)


def eligibility(cycle, now=None) -> str | None:
    """None when the cycle can have a storyboard, else why not:
    'off' | 'before_launch' | 'running' | 'settling'."""
    from app.models.layer6 import Layer6ActionQueue
    from app.services import run_video_config as rvc
    from app.services.run_video_data import settled
    if not rvc.get('rv_enabled'):
        return 'off'
    if not cycle.cycle_completed_at:
        return 'running'
    since = rvc.enabled_since()
    if since is None or cycle.cycle_completed_at < since:
        return 'before_launch'
    queue = Layer6ActionQueue.query.filter_by(cycle_id=cycle.id).all()
    if not settled(cycle, queue, int(rvc.get('rv_settle_minutes')), now=now):
        return 'settling'
    return None


def ensure_script(sim, cycle, actor: str = ACTOR_SYSTEM):
    """The cycle's RunVideo row, creating and scripting it on first call.
    Returns (video, reason): video is None when the cycle is not eligible."""
    from app.extensions import db
    from app.models.run_video import RunVideo
    from app.services import run_video_config as rvc
    from app.services.run_video_builder import BuildError, build
    from app.services.run_video_data import collect, world_record
    from utils.id_gen import generate_pk

    existing = (RunVideo.query.filter_by(cycle_id=cycle.id)
                .order_by(RunVideo.created_at.desc()).first())
    if existing:
        return existing, None
    reason = eligibility(cycle)
    if reason:
        return None, reason

    record, forbidden = collect(sim, cycle)
    voice_mode = RunVideo.VOICE_MEMBER if record['member']['voice_on'] else RunVideo.VOICE_STANDARD
    video = RunVideo(id=generate_pk(), simulation_id=sim.id, cycle_id=cycle.id, user_id=sim.user_id,
                     status=None, voice_mode=voice_mode, photo_used=bool(record['member']['photo']))
    script, failure = None, None
    try:
        script = build(record, world_record(sim), rvc.all_settings(), _legal, forbidden, voice_mode=voice_mode)
    except BuildError as exc:
        failure = exc
    # Added only now, with its status set by transition(), so no autoflush
    # during the build can insert a row without a status.
    db.session.add(video)
    if failure is not None:
        exc = failure
        if exc.code == 'quiet':
            transition(video, RunVideo.STATUS_QUIET, actor, 'quiet_cycle')
        else:
            video.error = exc.code
            transition(video, RunVideo.STATUS_FAILED, actor, 'build_failed', {'code': exc.code})
            logger.warning('run video script refused for cycle %s: %s', cycle.id, exc.code)
    else:
        video.script_json = json.dumps(script, sort_keys=True)
        video.script_hash = script['hash']
        video.duration_s = script['duration_s']
        transition(video, RunVideo.STATUS_SCRIPTED, actor, 'scripted',
                   {'hash': script['hash'], 'scenes': len(script['scenes'])})
    db.session.commit()
    return video, None


def _speaker(scene, script) -> str:
    sp = scene.get('speaker') or ''
    if sp == 'orchestrator':
        return 'Orchestrator'
    if sp == 'member':
        name = (script.get('member') or {}).get('first_name') or 'You'
        return '%s (your AI voice)' % name
    if sp.startswith('agent:'):
        return scene.get('label') or sp[6:].replace('_', ' ').title()
    return ''


def storyboard_payload(video, reason: str | None = None) -> dict:
    """What the cycle card shows. Never includes source records."""
    from app.models.run_video import RunVideo
    if video is None:
        return {'state': reason or 'off'}
    if video.status == RunVideo.STATUS_QUIET:
        return {'state': 'quiet', 'message': _legal('rv_quiet_cycle')}
    script = video.script if video.status not in (RunVideo.STATUS_FAILED,) else None
    if not script:
        return {'state': 'unavailable'}
    member = script.get('member') or {}
    scenes = []
    for s in script['scenes']:
        scenes.append({k: s.get(k) for k in ('id', 'kind', 'text', 'caption', 'hud', 'dur', 'lines', 'stats',
                                             'notes', 'note', 'label', 'layer', 'agent', 'line_kind')
                       if s.get(k) not in (None, '', [])})
        scenes[-1]['speaker'] = _speaker(s, script)
        if scenes[-1].get('stats'):
            scenes[-1]['stats'] = [{'label': x['label'], 'value': x['value']} for x in s['stats']]
    return {
        'state': video.status,
        'cycle_number': script.get('cycle_number'),
        'duration_s': script.get('duration_s'),
        'voice_mode': video.voice_mode,
        'member': {'initials': member.get('initials') or '?',
                   'photo_url': ('/avatars/' + member['avatar_path']) if member.get('avatar_path') else None},
        'scenes': scenes,
    }
