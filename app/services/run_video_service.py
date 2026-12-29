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

    # The card's video: never the share cut, which is a separate public copy.
    existing = (RunVideo.query.filter_by(cycle_id=cycle.id, cut=RunVideo.CUT_PRIVATE)
                .order_by(RunVideo.created_at.desc()).first())
    if existing:
        return existing, None
    reason = eligibility(cycle)
    if reason:
        return None, reason

    record, forbidden = collect(sim, cycle)
    lang_code, pack = _language(sim.user_id)
    # With automatic videos on, the first script is always standard-voice (it may
    # render without a click); the member's own voice comes via Remake in my voice.
    voice_mode = (RunVideo.VOICE_MEMBER if record['member']['voice_on'] and not auto_on()
                  else RunVideo.VOICE_STANDARD)
    video = RunVideo(id=generate_pk(), simulation_id=sim.id, cycle_id=cycle.id, user_id=sim.user_id,
                     status=None, voice_mode=voice_mode, photo_used=bool(record['member']['photo']),
                     language=lang_code)
    script, failure = None, None
    try:
        script = build(record, world_record(sim), rvc.all_settings(), _legal, forbidden, voice_mode=voice_mode,
                       lang=pack)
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


def _language(user_id) -> tuple:
    """(code, pack) of the member's video language (English: pack None)."""
    from app.extensions import db
    from app.models.user import User
    from app.services.run_video_lang import user_language
    return user_language(db.session.get(User, user_id) if user_id else None)


def video_status(video) -> dict:
    """What the member can do with the video right now. No source records."""
    from flask import url_for
    from app.models.run_video import RunVideo
    st = video.status
    out = {'status': st, 'voice_mode': video.voice_mode,
           'can_make': st in ('scripted', 'capped', 'failed', 'expired', 'quiet_recap') and rv_enabled(),
           'can_standard': video.voice_mode == RunVideo.VOICE_MEMBER and st not in ('queued', 'rendering')
                           and rv_enabled()}
    if st == RunVideo.STATUS_READY and video.video_path:
        token = link_token(video)
        from app.services import run_video_config as rvc
        out.update(url=url_for('run_videos.stream', token=token),
                   thumb_url=url_for('run_videos.stream', token=token, part='thumb') if video.thumb_path else None,
                   link_minutes=int(rvc.get('rv_link_minutes')),
                   member_voice_note=_legal('rv_member_voice_note') if video.voice_mode == 'member' else None)
    elif st == RunVideo.STATUS_AWAITING_REVIEW:
        script = video.script or {}
        out['review'] = {'note': _legal('rv_voice_review'),
                         'lines': [s['text'] for s in script.get('scenes', []) if s.get('speaker') == 'member']}
    elif st == RunVideo.STATUS_SUPERSEDED and video.voice_mode == RunVideo.VOICE_MEMBER:
        out['message'] = _legal('rv_voice_deleted')
    elif st == RunVideo.STATUS_QUIET_RECAP:
        out['message'] = _legal('rv_quiet_recap')
    # Remake in my voice: a standard-voice video (often an automatic one) for a
    # member who opted in to their own voice. Only when no member version is live.
    out['can_member'] = False
    if (video.voice_mode == RunVideo.VOICE_STANDARD and rv_enabled()
            and st not in ('queued', 'rendering', 'superseded')):
        from app.extensions import db
        from app.models.user import User
        from app.services.run_video_voice import member_voice_ok
        owner = db.session.get(User, video.user_id)
        live = RunVideo.query.filter(RunVideo.cycle_id == video.cycle_id,
                                     RunVideo.cut == RunVideo.CUT_PRIVATE,
                                     RunVideo.voice_mode == RunVideo.VOICE_MEMBER,
                                     RunVideo.status != RunVideo.STATUS_SUPERSEDED).first()
        out['can_member'] = bool(member_voice_ok(owner) and live is None)
    if st == RunVideo.STATUS_READY and share_on():
        out['share'] = share_info(video)
    return out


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
    # A render failure keeps its script (the member can try again); a script
    # that could not be built has none.
    script = video.script
    if not script:
        return {'state': 'unavailable'}
    member = script.get('member') or {}
    scenes = []
    for s in script['scenes']:
        scenes.append({k: s.get(k) for k in ('id', 'kind', 'text', 'caption', 'hud', 'dur', 'lines', 'stats',
                                             'notes', 'note', 'label', 'layer', 'agent', 'line_kind', 'agents')
                       if s.get(k) not in (None, '', [])})
        scenes[-1]['speaker'] = _speaker(s, script)
        if scenes[-1].get('stats'):
            scenes[-1]['stats'] = [{'label': x['label'], 'value': x['value']} for x in s['stats']]
    return {
        'state': video.status,
        'video': video_status(video),
        'cycle_number': script.get('cycle_number'),
        'duration_s': script.get('duration_s'),
        'voice_mode': video.voice_mode,
        'member': {'initials': member.get('initials') or '?',
                   'photo_url': ('/avatars/' + member['avatar_path']) if member.get('avatar_path') else None},
        'scenes': scenes,
    }


# ---------------------------------------------------------------------------
# Phase 2: rendering (manual "Make my video"), worker, signed links, sweeps
# ---------------------------------------------------------------------------

class RenderError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def activity_score(record: dict, cfg: dict) -> float:
    """How much happened in a cycle, from its records and the Admin weights."""
    em = record.get('emails') or {}
    return round(float(record.get('dispatched') or 0) * float(cfg['rv_weight_dispatch'])
                 + float(em.get('sent') or 0) * float(cfg['rv_weight_email'])
                 + float(em.get('replied') or 0) * float(cfg['rv_weight_reply'])
                 + float(len(record.get('bookings') or [])) * float(cfg['rv_weight_booking'])
                 + float((record.get('approvals') or {}).get('approved') or 0) * float(cfg['rv_weight_approval']), 3)


def auto_on() -> bool:
    from app.services import run_video_config as rvc
    return bool(rvc.get('rv_enabled') and rvc.get('rv_auto_enabled'))


ACTOR_AUTO = 'auto'


def auto_run(now=None) -> dict:
    """cron_run_videos.py: script each recently finished cycle that has no video
    row yet, then queue a standard-voice video when its activity score reaches
    the threshold (a quiet-cycle recap otherwise). Caps apply as for clicks."""
    from datetime import timedelta
    from app.extensions import db
    from app.models.layer6 import Layer6Cycle
    from app.models.run_video import RunVideo
    from app.models.simulation import Simulation
    from app.models.user import User
    from app.services import run_video_config as rvc
    from app.services.run_video_data import collect
    out = {'scripted': 0, 'queued': 0, 'recap': 0, 'quiet': 0, 'capped': 0, 'refused': 0, 'waiting': 0}
    if not auto_on():
        return out
    now = now or datetime.utcnow()
    since = rvc.enabled_since()
    if since is None:
        return out
    start = max(since, now - timedelta(days=int(rvc.get('rv_auto_lookback_days'))))
    limit = int(rvc.get('rv_auto_max_per_run'))
    has_row = db.session.query(RunVideo.id).filter(RunVideo.cycle_id == Layer6Cycle.id).exists()
    cycles = (Layer6Cycle.query.filter(Layer6Cycle.cycle_completed_at.isnot(None),
                                       Layer6Cycle.cycle_completed_at >= start, ~has_row)
              .order_by(Layer6Cycle.cycle_completed_at).limit(limit * 4).all())
    cfg = rvc.all_settings()
    done = 0
    for cyc in cycles:
        if done >= limit:
            break
        sim = db.session.get(Simulation, cyc.simulation_id)
        user = db.session.get(User, sim.user_id) if sim else None
        if sim is None or user is None or getattr(user, 'deleted_at', None):
            continue
        try:
            video, reason = ensure_script(sim, cyc, actor=ACTOR_AUTO)
            if video is None:                     # still settling: next run
                out['waiting'] += 1
                continue
            done += 1
            if video.status == RunVideo.STATUS_QUIET:
                out['quiet'] += 1
                continue
            if video.status != RunVideo.STATUS_SCRIPTED:
                continue
            out['scripted'] += 1
            record, _ = collect(sim, cyc)
            score = activity_score(record, cfg)
            if score < float(cfg['rv_activity_threshold']):
                transition(video, RunVideo.STATUS_QUIET_RECAP, ACTOR_AUTO, 'quiet_recap',
                           {'score': score, 'threshold': float(cfg['rv_activity_threshold'])})
                db.session.commit()
                out['recap'] += 1
                continue
            try:
                _queue(video, user, ACTOR_AUTO)
                db.session.commit()
            except RenderError as exc:
                db.session.rollback()
                record_refusal(video, ACTOR_AUTO, 'auto', exc)
                out['refused'] += 1
                continue
            out['capped' if video.status == RunVideo.STATUS_CAPPED else 'queued'] += 1
        except Exception:
            db.session.rollback()
            logger.exception('automatic run video failed for cycle %s', cyc.id)
    return out


def use_member(sim, cycle, video, user, actor: str):
    """Remake in my voice: a member-voice version of the cycle's video. It waits
    for review (Generate) like any member-voiced video; the standard version
    stays as it is until the member's version replaces it on the card."""
    from app.extensions import db
    from app.models.run_video import RunVideo
    from app.services import run_video_config as rvc
    from app.services.run_video_builder import BuildError, build
    from app.services.run_video_data import collect, world_record
    from app.services.run_video_voice import member_voice_ok
    from utils.id_gen import generate_pk
    if not rv_enabled():
        raise RenderError('off', 'Run videos are switched off.')
    if not member_voice_ok(user):
        raise RenderError('member_voice', 'Your AI voice is not available. Use standard voices instead.')
    mem = RunVideo.query.filter_by(cycle_id=cycle.id, voice_mode=RunVideo.VOICE_MEMBER,
                                   cut=RunVideo.CUT_PRIVATE).first()
    if mem is None or mem.status == RunVideo.STATUS_SUPERSEDED:
        record, forbidden = collect(sim, cycle)
        lang_code, pack = _language(sim.user_id)
        try:
            script = build(record, world_record(sim), rvc.all_settings(), _legal, forbidden,
                           voice_mode=RunVideo.VOICE_MEMBER, lang=pack)
        except BuildError as exc:
            raise RenderError(exc.code, 'A script in your voice could not be made (%s).' % exc.code)
        if mem is None:
            mem = RunVideo(id=generate_pk(), simulation_id=sim.id, cycle_id=cycle.id, user_id=sim.user_id,
                           status=None, voice_mode=RunVideo.VOICE_MEMBER)
            db.session.add(mem)
        mem.photo_used = bool(record['member']['photo'])
        mem.language = lang_code
        mem.script_json = json.dumps(script, sort_keys=True)
        mem.script_hash = script['hash']
        mem.duration_s = script['duration_s']
        mem.error, mem.attempts = None, 0
        transition(mem, RunVideo.STATUS_SCRIPTED, actor, 'scripted', {'hash': script['hash'], 'from': video.id})
    if mem.status in (RunVideo.STATUS_SCRIPTED, RunVideo.STATUS_CAPPED, RunVideo.STATUS_FAILED,
                      RunVideo.STATUS_EXPIRED, RunVideo.STATUS_QUIET_RECAP):
        transition(mem, RunVideo.STATUS_AWAITING_REVIEW, actor, 'review_requested')
    # created_at decides which row the card shows; the member version is now the current one
    mem.created_at = datetime.utcnow()
    db.session.commit()
    return mem


def record_refusal(video, actor: str, action: str, exc) -> None:
    """A member's click was refused (after the rollback). Members see a generic
    message; admins see this reason under Admin > Run Videos > Recent refusals.
    Not a state change: from and to status are the same."""
    from app.extensions import db
    from app.models.run_video import RunVideoEvent
    try:
        db.session.add(RunVideoEvent(run_video_id=video.id, event='refused', from_status=video.status,
                                     to_status=video.status, actor=(actor or ACTOR_SYSTEM)[:20],
                                     detail=json.dumps({'action': (action or '')[:20],
                                                        'code': getattr(exc, 'code', 'error'),
                                                        'reason': str(exc)[:300]}, sort_keys=True)))
        db.session.commit()
    except Exception:
        db.session.rollback()
        logger.warning('could not record run video refusal for %s', video.id, exc_info=True)


def recent_refusals(limit: int = 20) -> list:
    """For the admin page: newest refusals with the reason in plain words."""
    from app.models.run_video import RunVideo, RunVideoEvent
    rows = (RunVideoEvent.query.filter_by(event='refused').order_by(RunVideoEvent.ts.desc()).limit(limit).all())
    vids = {v.id: v for v in RunVideo.query.filter(RunVideo.id.in_({r.run_video_id for r in rows})).all()} if rows else {}
    out = []
    for r in rows:
        try:
            d = json.loads(r.detail or '{}')
        except ValueError:
            d = {}
        v = vids.get(r.run_video_id)
        out.append({'ts': r.ts, 'video_id': r.run_video_id, 'cycle_id': v.cycle_id if v else '',
                    'simulation_id': v.simulation_id if v else '', 'status': r.from_status or '',
                    'action': d.get('action') or '', 'code': d.get('code') or '', 'reason': d.get('reason') or ''})
    return out


_RENDERABLE = ('scripted', 'awaiting_review', 'capped', 'failed', 'expired', 'quiet_recap')
LINK_SALT = 'run-video-link'
FILM_SALT = 'run-video-film'


def _month_start(now=None):
    now = now or datetime.utcnow()
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def member_month_count(user_id: str) -> int:
    """Renders a member started this calendar month (UTC)."""
    from app.extensions import db
    from app.models.run_video import RunVideo, RunVideoEvent
    return (db.session.query(db.func.count(RunVideoEvent.id))
            .join(RunVideo, RunVideo.id == RunVideoEvent.run_video_id)
            .filter(RunVideo.user_id == user_id, RunVideoEvent.event == 'queued',
                    RunVideoEvent.ts >= _month_start()).scalar() or 0)


def platform_month_usd() -> float:
    """Estimated voice + render spend on videos created this calendar month."""
    from app.extensions import db
    from app.models.run_video import RunVideo
    v = (db.session.query(db.func.coalesce(db.func.sum(RunVideo.voice_cost_usd + RunVideo.render_cost_usd), 0))
         .filter(RunVideo.created_at >= _month_start()).scalar())
    return float(v or 0)


def _cap_reason(video) -> str | None:
    from app.services import run_video_config as rvc
    if member_month_count(video.user_id) >= int(rvc.get('rv_cap_per_member_month')):
        return 'member'
    cap = float(rvc.get('rv_cap_platform_month_usd'))
    if cap <= 0 or platform_month_usd() >= cap:
        return 'platform'
    return None


def _queue(video, user, actor: str) -> None:
    from app.models.run_video import RunVideo
    from app.services.run_video_voice import VoiceError, assign_voices
    try:
        assign_voices(video.script, user)
    except VoiceError as exc:
        raise RenderError(exc.code, str(exc))
    cap = _cap_reason(video)
    if cap:
        transition(video, RunVideo.STATUS_CAPPED, actor, 'capped', {'cap': cap})
        return
    video.error = None
    video.attempts = 0
    transition(video, RunVideo.STATUS_QUEUED, actor, 'queued')


def request_render(video, user, actor: str) -> None:
    """The member clicked Make my video. A member-voiced script stops for review first."""
    from app.extensions import db
    from app.models.run_video import RunVideo
    if not rv_enabled():
        raise RenderError('off', 'Run videos are switched off.')
    if video.status not in _RENDERABLE or not video.script:
        raise RenderError('state', 'This video cannot be made right now.')
    if video.voice_mode == RunVideo.VOICE_MEMBER and video.status != RunVideo.STATUS_AWAITING_REVIEW:
        transition(video, RunVideo.STATUS_AWAITING_REVIEW, actor, 'review_requested')
    else:
        _queue(video, user, actor)
    db.session.commit()


def generate(video, user, actor: str) -> None:
    """The member read the lines in their own voice and clicked Generate."""
    from app.extensions import db
    from app.models.run_video import RunVideo
    from app.services.run_video_voice import member_voice_ok
    if video.voice_mode != RunVideo.VOICE_MEMBER or video.status != RunVideo.STATUS_AWAITING_REVIEW:
        raise RenderError('state', 'There is nothing waiting for your review.')
    if not member_voice_ok(user):
        raise RenderError('member_voice', 'Your AI voice is not available. Use standard voices instead.')
    _queue(video, user, actor)
    db.session.commit()


def use_standard(sim, cycle, video, user, actor: str):
    """Make the cycle's video in standard voices instead (new row); the member
    version is superseded. Returns the standard video."""
    from app.extensions import db
    from app.models.run_video import RunVideo
    from app.services import run_video_config as rvc
    from app.services.run_video_builder import BuildError, build
    from app.services.run_video_data import collect, world_record
    from utils.id_gen import generate_pk
    std = RunVideo.query.filter_by(cycle_id=cycle.id, voice_mode=RunVideo.VOICE_STANDARD,
                                   cut=RunVideo.CUT_PRIVATE).first()
    if std is None:
        record, forbidden = collect(sim, cycle)
        lang_code, pack = _language(sim.user_id)
        try:
            script = build(record, world_record(sim), rvc.all_settings(), _legal, forbidden,
                           voice_mode=RunVideo.VOICE_STANDARD, lang=pack)
        except BuildError as exc:
            raise RenderError(exc.code, 'A standard-voice script could not be made (%s).' % exc.code)
        std = RunVideo(id=generate_pk(), simulation_id=sim.id, cycle_id=cycle.id, user_id=sim.user_id, status=None,
                       voice_mode=RunVideo.VOICE_STANDARD, photo_used=bool(record['member']['photo']),
                       language=lang_code, script_json=json.dumps(script, sort_keys=True), script_hash=script['hash'],
                       duration_s=script['duration_s'])
        db.session.add(std)
        transition(std, RunVideo.STATUS_SCRIPTED, actor, 'scripted', {'hash': script['hash'], 'from': video.id})
    if video is not None and video.id != std.id and video.status not in (RunVideo.STATUS_SUPERSEDED,):
        _delete_files(video)
        transition(video, RunVideo.STATUS_SUPERSEDED, actor, 'superseded', {'by': std.id})
    # created_at decides which row the card shows; the standard row is now the current one
    std.created_at = datetime.utcnow()
    db.session.flush()
    if std.status in _RENDERABLE:
        _queue(std, user, actor)
    db.session.commit()
    return std


# Share cut (Phase 4) ------------------------------------------------------------

def share_on() -> bool:
    from app.services import run_video_config as rvc
    return bool(rvc.get('rv_enabled') and rvc.get('rv_share_enabled'))


def share_row(cycle_id: str):
    from app.models.run_video import RunVideo
    return RunVideo.query.filter_by(cycle_id=cycle_id, cut=RunVideo.CUT_SHARE).first()


def share_live(video, now=None) -> bool:
    """A share row anyone with its link can watch right now."""
    from app.models.run_video import RunVideo
    now = now or datetime.utcnow()
    return bool(video is not None and video.cut == RunVideo.CUT_SHARE and video.status == RunVideo.STATUS_READY
                and video.video_path and video.share_token and video.share_revoked_at is None
                and video.share_expires_at and video.share_expires_at > now and share_on())


def share_url(video) -> str:
    from flask import url_for
    return url_for('run_videos.shared', token=video.share_token, _external=True)


def share_info(video) -> dict:
    """For a ready private video's card: the share explanation and the share
    copy's state. Never exposes anything but the link and its expiry."""
    from app.models.run_video import RunVideo
    from app.services import run_video_config as rvc
    days = int(rvc.get('rv_share_days'))
    out = {'explain': _legal('rv_share_explain', days=days), 'days': days, 'state': 'none'}
    sh = share_row(video.cycle_id)
    if sh is None or sh.status == RunVideo.STATUS_SUPERSEDED:
        return out
    if share_live(sh):
        out.update(state='live', url=share_url(sh), expires_at=sh.share_expires_at.strftime('%Y-%m-%d %H:%M UTC'))
    elif sh.status in (RunVideo.STATUS_QUEUED, RunVideo.STATUS_RENDERING, RunVideo.STATUS_SCRIPTED):
        out['state'] = 'preparing'
    elif sh.status == RunVideo.STATUS_CAPPED:
        out['state'] = 'capped'
    elif sh.status == RunVideo.STATUS_FAILED:
        out['state'] = 'failed'
    return out                     # expired: 'none' (the member can share again)


def share(sim, cycle, video, user, actor: str):
    """The member clicked Share on a ready video: script the redacted cut
    (standard voices, no photo, no reasoning, Layer 5, replies or bookings) and
    queue it. The public link is minted when the render is ready. Sharing
    again after a revoke or expiry makes a new copy with a new link."""
    from app.extensions import db
    from app.models.run_video import RunVideo
    from app.services import run_video_config as rvc
    from app.services.run_video_builder import BuildError, build
    from app.services.run_video_data import collect, world_record
    from utils.id_gen import generate_pk
    if not share_on():
        raise RenderError('share_off', 'Sharing is switched off.')
    if video is None or video.cut != RunVideo.CUT_PRIVATE or video.status != RunVideo.STATUS_READY:
        raise RenderError('state', 'Only a finished video can be shared.')
    sh = share_row(cycle.id)
    if sh is not None and (share_live(sh) or sh.status in (RunVideo.STATUS_QUEUED, RunVideo.STATUS_RENDERING)):
        return sh
    record, forbidden = collect(sim, cycle)
    lang_code, pack = _language(sim.user_id)
    try:
        script = build(record, world_record(sim), rvc.all_settings(), _legal, forbidden,
                       voice_mode=RunVideo.VOICE_STANDARD, lang=pack, cut=RunVideo.CUT_SHARE)
    except BuildError as exc:
        raise RenderError(exc.code, str(exc) if exc.code.startswith('share_') else
                          'A shareable version could not be made (%s).' % exc.code)
    if sh is None:
        sh = RunVideo(id=generate_pk(), simulation_id=sim.id, cycle_id=cycle.id, user_id=sim.user_id, status=None,
                      voice_mode=RunVideo.VOICE_STANDARD, cut=RunVideo.CUT_SHARE)
        db.session.add(sh)
    else:
        _delete_files(sh)
    sh.language = lang_code
    sh.photo_used = False
    sh.script_json = json.dumps(script, sort_keys=True)
    sh.script_hash = script['hash']
    sh.duration_s = script['duration_s']
    sh.error, sh.attempts = None, 0
    sh.share_token = sh.share_expires_at = sh.share_revoked_at = None
    sh.ready_at = sh.expires_at = None
    transition(sh, RunVideo.STATUS_SCRIPTED, actor, 'share_scripted', {'hash': script['hash'], 'from': video.id})
    db.session.flush()
    _queue(sh, user, actor)
    db.session.commit()
    return sh


def unshare(cycle_id: str, actor: str) -> bool:
    """Turn the share link off now: the file is deleted and the link 404s."""
    from app.extensions import db
    from app.models.run_video import RunVideo
    sh = share_row(cycle_id)
    if sh is None or sh.status == RunVideo.STATUS_SUPERSEDED:
        return False
    _delete_files(sh)
    sh.share_revoked_at = datetime.utcnow()
    sh.share_token = None
    transition(sh, RunVideo.STATUS_SUPERSEDED, actor, 'share_revoked')
    db.session.commit()
    return True


def rv_enabled() -> bool:
    from app.services import run_video_config as rvc
    return bool(rvc.get('rv_enabled'))


# Signed links ---------------------------------------------------------------

def _serializer(salt: str):
    from flask import current_app
    from itsdangerous import URLSafeTimedSerializer
    return URLSafeTimedSerializer(current_app.config['SECRET_KEY'], salt=salt)


def link_token(video) -> str:
    return _serializer(LINK_SALT).dumps({'v': video.id, 'u': video.user_id})


def read_link(token: str):
    """(video_id, user_id) or None when the link is bad or expired."""
    from itsdangerous import BadSignature
    from app.services import run_video_config as rvc
    try:
        data = _serializer(LINK_SALT).loads(token, max_age=int(rvc.get('rv_link_minutes')) * 60)
    except BadSignature:            # includes SignatureExpired
        return None
    return data.get('v'), data.get('u')


def film_token(video) -> str:
    return _serializer(FILM_SALT).dumps({'v': video.id})


def read_film_token(token: str, video_id: str) -> bool:
    from itsdangerous import BadSignature
    from app.services import run_video_config as rvc
    try:
        data = _serializer(FILM_SALT).loads(token, max_age=int(rvc.get('rv_render_timeout_minutes')) * 60 * 2)
    except BadSignature:
        return False
    return data.get('v') == video_id


# Files -----------------------------------------------------------------------

def _video_dir() -> str:
    import os
    from flask import current_app
    return os.path.join(current_app.config['UPLOAD_FOLDER'], 'run_videos')


def video_file(video, part: str = 'video') -> str:
    import os
    return os.path.join(_video_dir(), video.user_id, '%s.%s' % (video.id, 'jpg' if part == 'thumb' else 'mp4'))


def _delete_files(video) -> None:
    import os
    for part in ('video', 'thumb'):
        path = video_file(video, part)
        try:
            if os.path.exists(path):
                os.remove(path)
        except OSError:
            logger.warning('could not delete run video file %s (%s)', video.id, part)
    video.video_path = video.thumb_path = None


# Worker ----------------------------------------------------------------------

def claim(actor: str = 'worker'):
    """The oldest queued video, now rendering (atomic), or None."""
    from app.extensions import db
    from app.models.run_video import RunVideo, RunVideoEvent
    sweep()
    for cand in (RunVideo.query.filter_by(status=RunVideo.STATUS_QUEUED)
                 .order_by(RunVideo.updated_at, RunVideo.id).limit(5).all()):
        now = datetime.utcnow()
        n = (RunVideo.query.filter_by(id=cand.id, status=RunVideo.STATUS_QUEUED)
             .update({'status': RunVideo.STATUS_RENDERING, 'attempts': RunVideo.attempts + 1, 'updated_at': now},
                     synchronize_session=False))
        if n == 1:
            db.session.add(RunVideoEvent(run_video_id=cand.id, event='claimed', from_status='queued',
                                         to_status='rendering', actor=actor[:20]))
            db.session.commit()
            db.session.refresh(cand)
            return cand
        db.session.rollback()
    return None


def timeline(script: dict, clips: list) -> dict:
    """Scene start times from the recorded clip lengths (spoken scenes) and the
    fixed scene lengths (silent scenes)."""
    from app.services import run_video_config as rvc
    pad = float(rvc.get('rv_scene_pad_seconds'))
    by_scene = {c['scene_id']: c for c in clips}
    t, scenes, audio = 0.0, [], []
    for s in script['scenes']:
        dur = float(s['dur'])
        clip = by_scene.get(s['id'])
        if clip:
            dur = clip['duration_ms'] / 1000.0 + pad
            audio.append({'clip_id': clip['clip_id'], 'start': round(t + 0.15, 3)})
        row = dict(s)
        row.pop('source_refs', None)
        row.update(start=round(t, 3), dur=round(dur, 3))
        scenes.append(row)
        t += dur
    return {'scenes': scenes, 'audio': audio, 'duration': round(t, 3)}


def timed(video, user) -> dict:
    """The clip-timed timeline of a video whose narration is all recorded."""
    from app.models.run_video import RunVideoClip
    from app.services.run_video_lang import voice_model_for
    from app.services.run_video_voice import assign_voices, lines
    script = video.script
    model = voice_model_for(getattr(video, 'language', None))
    clips = []
    for line in lines(script, assign_voices(script, user), model):
        q = RunVideoClip.query.filter_by(voice_id=line['voice_id'], text_hash=line['text_hash'])
        q = q.filter_by(owner_user_id=video.user_id) if line['voice_mode'] == 'member' else \
            q.filter(RunVideoClip.owner_user_id.is_(None))
        clip = q.first()
        if clip is None:
            raise RenderError('clips', 'Narration is not recorded yet.')
        clips.append({'scene_id': line['scene_id'], 'clip_id': clip.id, 'duration_ms': clip.duration_ms})
    return timeline(script, clips)


def job(video, user) -> dict:
    """Everything the worker needs once every clip is recorded."""
    from flask import url_for
    from app.services import run_video_config as rvc
    tl = timed(video, user)
    height = int(rvc.get('rv_video_height'))
    return {
        'id': video.id,
        'film_url': url_for('run_videos.film', video_id=video.id, t=film_token(video)),
        'clip_url': url_for('run_videos.worker_clip', video_id=video.id, clip_id='CLIPID'),
        'audio': tl['audio'],
        'duration': tl['duration'],
        'fps': int(rvc.get('rv_fps')),
        'width': height * 16 // 9,
        'height': height,
        'music': bool(rvc.get('rv_music_enabled')),
    }


def complete(video, mp4: bytes, thumb: bytes | None, duration_s: float, render_seconds: float, actor='worker'):
    import os
    from datetime import timedelta
    from app.extensions import db
    from app.models.run_video import RunVideo
    from app.services import run_video_config as rvc
    if video.status != RunVideo.STATUS_RENDERING:
        raise RenderError('state', 'This video is not rendering.')
    if len(mp4) < 64 or mp4[4:8] != b'ftyp':
        raise RenderError('bad_file', 'The upload is not an MP4 file.')
    path = video_file(video)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as fh:
        fh.write(mp4)
    video.video_path = path
    if thumb and thumb[:3] == b'\xff\xd8\xff':
        with open(video_file(video, 'thumb'), 'wb') as fh:
            fh.write(thumb)
        video.thumb_path = video_file(video, 'thumb')
    video.duration_s = round(float(duration_s), 2)
    video.render_seconds = round(float(render_seconds), 2)
    video.render_cost_usd = round(float(duration_s) / 60.0 * float(rvc.get('rv_render_usd_per_min')), 4)
    now = datetime.utcnow()
    video.ready_at = now
    video.expires_at = now + timedelta(days=int(rvc.get('rv_retention_days')))
    if video.cut == RunVideo.CUT_SHARE:
        # The public link lives as long as the file: rv_share_days from now.
        import secrets
        video.share_token = secrets.token_urlsafe(24)
        video.share_expires_at = video.expires_at = now + timedelta(days=int(rvc.get('rv_share_days')))
        video.share_revoked_at = None
    video.error = None
    transition(video, RunVideo.STATUS_READY, actor, 'ready',
               {'duration_s': video.duration_s, 'render_seconds': video.render_seconds})
    db.session.commit()
    notify_ready(video)


def cycle_link(video) -> str:
    """The member's cycle card (never the video file: links to the file expire)."""
    from urllib.parse import quote
    return '/simulations/%s/gcc?tab=activity&cycle=%s' % (quote(video.simulation_id), quote(video.cycle_id))


def notify_ready(video) -> None:
    """In-app notice (and email, by the member's preferences) that a video is ready."""
    from app.models.layer6 import Layer6Cycle
    from app.services import run_video_config as rvc
    if not rvc.get('rv_notify_ready'):
        return
    try:
        from app.extensions import db
        from app.services.notification_service import send_notification
        cyc = db.session.get(Layer6Cycle, video.cycle_id)
        n = (video.script or {}).get('cycle_number') or (cyc.cycle_number if cyc else '')
        if video.cut == 'share':
            title = _legal('rv_share_ready_title', n=n)
            body = _legal('rv_share_ready_notice', n=n, days=int(rvc.get('rv_share_days')))
            label = 'Get the link'
        else:
            title, body, label = _legal('rv_ready_title', n=n), _legal('rv_ready_notice', n=n), 'Watch it'
        send_notification(video.user_id, 'run_video_ready', title, body, cta_url=cycle_link(video),
                          cta_label=label, simulation_id=video.simulation_id)
    except Exception:
        logger.warning('run video ready notice failed for %s', video.id, exc_info=True)


def fail(video, code: str, actor='worker') -> None:
    """A failed render goes back in the queue until the retry limit."""
    from app.extensions import db
    from app.models.run_video import RunVideo
    from app.services import run_video_config as rvc
    code = (code or 'error')[:60]
    video.error = code
    if int(video.attempts or 0) <= int(rvc.get('rv_max_retries')):
        transition(video, RunVideo.STATUS_QUEUED, actor, 'retry', {'code': code, 'attempt': video.attempts})
    else:
        transition(video, RunVideo.STATUS_FAILED, actor, 'render_failed', {'code': code})
    db.session.commit()


def sweep(now=None) -> dict:
    """Expire old videos, retry stuck renders, delete files with no row."""
    import os
    from datetime import timedelta
    from app.extensions import db
    from app.models.run_video import RunVideo
    from app.services import run_video_config as rvc
    now = now or datetime.utcnow()
    out = {'expired': 0, 'stuck': 0, 'orphans': 0}
    for v in RunVideo.query.filter(RunVideo.status == RunVideo.STATUS_READY, RunVideo.expires_at < now).all():
        _delete_files(v)
        transition(v, RunVideo.STATUS_EXPIRED, ACTOR_SYSTEM, 'expired')
        out['expired'] += 1
    stale = now - timedelta(minutes=int(rvc.get('rv_render_timeout_minutes')))
    for v in RunVideo.query.filter(RunVideo.status == RunVideo.STATUS_RENDERING, RunVideo.updated_at < stale).all():
        fail(v, 'timeout', ACTOR_SYSTEM)
        out['stuck'] += 1
    db.session.commit()
    root = _video_dir()
    if os.path.isdir(root):
        live = {vid for (vid,) in db.session.query(RunVideo.id).filter(RunVideo.video_path.isnot(None)).all()}
        for user_dir in os.listdir(root):
            d = os.path.join(root, user_dir)
            if not os.path.isdir(d):
                continue
            for name in os.listdir(d):
                if name.split('.', 1)[0] not in live:
                    try:
                        os.remove(os.path.join(d, name))
                        out['orphans'] += 1
                    except OSError:
                        pass
    return out


def on_voice_deleted(user) -> int:
    """The member deleted their AI voice: no member narration from now on.
    Member-voiced videos and their files are removed (superseded); the member
    can re-make them in standard voices."""
    from app.extensions import db
    from app.models.run_video import RunVideo
    from app.services.run_video_voice import delete_member_clips
    n = 0
    for v in RunVideo.query.filter(RunVideo.user_id == user.id, RunVideo.voice_mode == RunVideo.VOICE_MEMBER,
                                   RunVideo.status != RunVideo.STATUS_SUPERSEDED).all():
        _delete_files(v)
        transition(v, RunVideo.STATUS_SUPERSEDED, user.id, 'voice_deleted')
        n += 1
    user.run_video_voice_opt_in_at = None
    db.session.commit()
    delete_member_clips(user.id)
    return n


def month_costs() -> dict:
    """For Observability: this month's videos and estimated spend."""
    from app.extensions import db
    from app.models.run_video import RunVideo
    q = db.session.query(
        db.func.count(RunVideo.id), db.func.coalesce(db.func.sum(RunVideo.chars_used), 0),
        db.func.coalesce(db.func.sum(RunVideo.voice_cost_usd), 0),
        db.func.coalesce(db.func.sum(RunVideo.render_cost_usd), 0),
        db.func.coalesce(db.func.sum(RunVideo.render_seconds), 0),
    ).filter(RunVideo.created_at >= _month_start())
    n, chars, voice, render, secs = q.one()
    ready = RunVideo.query.filter(RunVideo.created_at >= _month_start(),
                                  RunVideo.status == RunVideo.STATUS_READY).count()
    return {'videos': int(n), 'ready': int(ready), 'chars': int(chars), 'voice_usd': round(float(voice), 2),
            'render_usd': round(float(render), 2), 'render_minutes': round(float(secs) / 60.0, 1),
            'total_usd': round(float(voice) + float(render), 2)}
