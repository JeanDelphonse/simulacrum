"""Run Videos routes. Phase 1: the storyboard and the admin settings."""
from __future__ import annotations

import logging

from flask import abort, jsonify, make_response, render_template, request
from flask_login import current_user, login_required

from app.blueprints.run_videos import run_videos_bp
from app.extensions import db

logger = logging.getLogger(__name__)


def _no_store(resp):
    resp.headers['Cache-Control'] = 'private, no-store'
    return resp


def _owned_cycle(sim_id, cycle_id):
    """The simulation and cycle when the signed-in member owns them. Advisors,
    partners and HR get 403: videos are private to the owner."""
    from app.models.layer6 import Layer6Cycle
    from app.models.simulation import Simulation
    sim = db.session.get(Simulation, sim_id)
    if not sim:
        abort(404)
    if sim.user_id != current_user.id:
        abort(403)
    cycle = Layer6Cycle.query.filter_by(id=cycle_id, simulation_id=sim_id).first()
    if not cycle:
        abort(404)
    return sim, cycle


@run_videos_bp.route('/api/simulations/<sim_id>/cycles/<cycle_id>/run-video', methods=['GET'])
@login_required
def storyboard(sim_id, cycle_id):
    from app.services import run_video_service as svc
    sim, cycle = _owned_cycle(sim_id, cycle_id)
    try:
        video, reason = svc.ensure_script(sim, cycle, actor=current_user.id)
    except Exception:
        db.session.rollback()
        logger.exception('run video storyboard failed for cycle %s', cycle_id)
        return _no_store(jsonify({'state': 'unavailable'}))
    return _no_store(jsonify(svc.storyboard_payload(video, reason)))


def _admin():
    if not current_user.is_authenticated or not getattr(current_user, 'is_admin', False):
        abort(403)


@run_videos_bp.route('/admin/run-videos')
@login_required
def admin_page():
    _admin()
    from app.models.run_video import RunVideo
    from app.services import run_video_config as rvc
    recent = RunVideo.query.order_by(RunVideo.created_at.desc()).limit(50).all()
    counts = dict(db.session.query(RunVideo.status, db.func.count(RunVideo.id)).group_by(RunVideo.status).all())
    import os
    from flask import current_app
    setup = {
        'worker_token': bool(current_app.config.get('RUN_VIDEO_WORKER_TOKEN') or os.environ.get('RUN_VIDEO_WORKER_TOKEN')),
        'elevenlabs_key': bool(current_app.config.get('ELEVENLABS_API_KEY') or os.environ.get('ELEVENLABS_API_KEY')),
        'voices': bool(rvc.get('rv_voice_orchestrator') and rvc.get('rv_voices_agents')),
        'cap': float(rvc.get('rv_cap_platform_month_usd')) > 0,
        'started': bool(rvc.get('rv_enabled') and rvc.enabled_since()),
    }
    from app.services import run_video_service as svc
    return _no_store(make_response(render_template('run_videos/admin.html', settings=rvc.rows(), recent=recent,
                                                   counts=counts, setup=setup, refusals=svc.recent_refusals())))


@run_videos_bp.route('/api/admin/run-videos/settings', methods=['GET', 'PUT'])
@login_required
def admin_settings():
    _admin()
    from app.services import run_video_config as rvc
    if request.method == 'PUT':
        data = (request.get_json(silent=True) or {}).get('settings')
        if not isinstance(data, dict) or not data:
            return jsonify({'error': 'Send a settings object'}), 400
        errors = {}
        # rv_enabled last, so a first switch-on stamps rv_enabled_since after any edit to it
        for key in sorted(data, key=lambda k: k == 'rv_enabled'):
            # The launch stamp is set by the server; a blank value (a stale or
            # double-submitted form) must never wipe it. It can still be moved.
            if key == 'rv_enabled_since' and not str(data[key] or '').strip():
                continue
            try:
                if key in rvc.DEFAULTS and rvc.get(key) == rvc._validate(key, data[key]):
                    continue
                rvc.set(key, data[key], current_user.id)
            except (rvc.RunVideoConfigError, KeyError) as exc:
                errors[key] = str(exc)
        if errors:
            return jsonify({'error': '; '.join(errors.values()), 'errors': errors,
                            'settings': rvc.rows()}), 400
    return _no_store(jsonify({'settings': rvc.rows()}))


# ---------------------------------------------------------------------------
# Phase 2: make a video, stream it, the worker, voice opt-in, admin extras
# ---------------------------------------------------------------------------

@run_videos_bp.route('/api/simulations/<sim_id>/cycles/<cycle_id>/run-video', methods=['POST'])
@login_required
def make_video(sim_id, cycle_id):
    """action: make (Make my video) | generate (approve member-voice lines) | standard | member (Remake in my voice)."""
    from app.models.user import User
    from app.services import run_video_service as svc
    sim, cycle = _owned_cycle(sim_id, cycle_id)
    action = ((request.get_json(silent=True) or {}).get('action') or 'make').strip()
    user = db.session.get(User, current_user.id)
    video, reason = svc.ensure_script(sim, cycle, actor=current_user.id)
    if video is None:
        return jsonify({'error': 'This cycle has no video yet.', 'state': reason}), 409
    try:
        if action == 'make':
            svc.request_render(video, user, current_user.id)
        elif action == 'generate':
            svc.generate(video, user, current_user.id)
        elif action == 'standard':
            video = svc.use_standard(sim, cycle, video, user, current_user.id)
        elif action == 'member':
            video = svc.use_member(sim, cycle, video, user, current_user.id)
        else:
            return jsonify({'error': 'Unknown action'}), 400
    except svc.RenderError as exc:
        db.session.rollback()
        svc.record_refusal(video, current_user.id, action, exc)
        msg = str(exc) if exc.code in ('state', 'member_voice', 'off') else \
            'Videos are not available right now. Please try again later.'
        if exc.code not in ('state', 'member_voice', 'off'):
            logger.warning('run video render refused (%s) for video %s', exc.code, video.id)
        return jsonify({'error': msg, 'code': exc.code}), 409
    return _no_store(jsonify(svc.storyboard_payload(video)))


@run_videos_bp.route('/rv/<token>')
@login_required
def stream(token):
    """The video file. A signed, expiring link AND the owner's session; anyone else gets 403."""
    from flask import send_file
    from app.models.run_video import RunVideo
    from app.services import run_video_service as svc
    data = svc.read_link(token)
    if not data:
        abort(403)
    video_id, user_id = data
    video = db.session.get(RunVideo, video_id)
    if not video or user_id != current_user.id or video.user_id != current_user.id:
        abort(403)
    if video.status != RunVideo.STATUS_READY:
        abort(404)
    part = 'thumb' if request.args.get('part') == 'thumb' else 'video'
    path = svc.video_file(video, part)
    import os
    if not os.path.exists(path):
        abort(404)
    resp = send_file(path, mimetype='image/jpeg' if part == 'thumb' else 'video/mp4', conditional=True,
                     max_age=0)
    resp.headers['Cache-Control'] = 'private, no-store'
    resp.headers['X-Robots-Tag'] = 'noindex'
    resp.headers['Referrer-Policy'] = 'no-referrer'
    return resp


@run_videos_bp.route('/run-videos/film/<video_id>')
def film(video_id):
    """The board the worker films, frame by frame. Only with a film token from a job."""
    import base64
    import os
    from flask import current_app
    from app.models.run_video import RunVideo
    from app.services import run_video_service as svc
    video = db.session.get(RunVideo, video_id)
    if not video or not svc.read_film_token(request.args.get('t', ''), video_id) \
            or video.status != RunVideo.STATUS_RENDERING:
        abort(403)
    from app.models.user import User
    user = db.session.get(User, video.user_id)
    try:
        payload = svc.job(video, user)
        tl = svc.timed(video, user)
    except svc.RenderError:
        abort(409)
    script = video.script
    photo = None
    av = (script.get('member') or {}).get('avatar_path')
    if av and video.photo_used:
        path = os.path.normpath(os.path.join(current_app.config['UPLOAD_FOLDER'], av))
        root = os.path.normpath(current_app.config['UPLOAD_FOLDER'])
        if path.startswith(root) and os.path.exists(path) and path.lower().endswith(('.png', '.jpg', '.jpeg', '.webp')):
            ext = path.rsplit('.', 1)[1].lower().replace('jpg', 'jpeg')
            with open(path, 'rb') as fh:
                photo = 'data:image/%s;base64,%s' % (ext, base64.b64encode(fh.read()).decode('ascii'))
    film_data = {
        'scenes': tl['scenes'], 'duration': tl['duration'], 'voice_mode': video.voice_mode,
        'member': {'first_name': (script.get('member') or {}).get('first_name') or '',
                   'initials': (script.get('member') or {}).get('initials') or '?', 'photo': photo},
        'header': _film_header(script),
        'industry': script.get('industry') or '',
        'footer': _legal_text('rv_footer'),
        'width': payload['width'], 'height': payload['height'],
    }
    resp = make_response(render_template('run_videos/film.html', film=film_data))
    resp.headers['Cache-Control'] = 'private, no-store'
    resp.headers['X-Robots-Tag'] = 'noindex'
    return resp


def _legal_text(key, **values) -> str:
    from app.services import legal_text
    return legal_text.get(key, **values)


def _film_header(script) -> str:
    from app.services import legal_text
    first = (script.get('member') or {}).get('first_name') or ''
    who = "%s's engine" % first if first else 'Your engine'
    return 'Cycle %s · %s · %s' % (script.get('cycle_number'), who, legal_text.get('rv_private_label').rstrip('.'))


# Worker API (Authorization: Bearer RUN_VIDEO_WORKER_TOKEN, a cPanel env var) ---

def _worker():
    import hmac
    import os
    from flask import current_app
    expected = current_app.config.get('RUN_VIDEO_WORKER_TOKEN') or os.environ.get('RUN_VIDEO_WORKER_TOKEN', '')
    if not expected:
        abort(503)
    got = (request.headers.get('Authorization') or '')
    if not got.startswith('Bearer ') or not hmac.compare_digest(got[7:].strip(), expected):
        abort(401)


def _rendering(video_id):
    from app.models.run_video import RunVideo
    video = db.session.get(RunVideo, video_id)
    if not video or video.status != RunVideo.STATUS_RENDERING:
        abort(409)
    from app.models.user import User
    return video, db.session.get(User, video.user_id)


@run_videos_bp.route('/api/run-videos/worker/claim', methods=['POST'])
def worker_claim():
    _worker()
    from app.services import run_video_service as svc
    video = svc.claim()
    return jsonify({'id': video.id if video else None})


@run_videos_bp.route('/api/run-videos/worker/<video_id>/clips', methods=['POST'])
def worker_clips(video_id):
    """Record missing narration (a few lines per call). The worker repeats until pending is 0."""
    _worker()
    from app.services import run_video_config as rvc
    from app.services import run_video_service as svc
    from app.services.run_video_voice import VoiceError, synthesize
    video, user = _rendering(video_id)
    try:
        out = synthesize(video, user, int(rvc.get('rv_clip_batch')))
    except VoiceError as exc:
        db.session.rollback()
        svc.fail(video, exc.code)
        return jsonify({'error': exc.code}), 409
    return jsonify({'pending': out['pending'], 'recorded': out['recorded']})


@run_videos_bp.route('/api/run-videos/worker/<video_id>/job', methods=['GET'])
def worker_job(video_id):
    _worker()
    from app.services import run_video_service as svc
    video, user = _rendering(video_id)
    try:
        return jsonify(svc.job(video, user))
    except svc.RenderError as exc:
        return jsonify({'error': exc.code}), 409


@run_videos_bp.route('/api/run-videos/worker/<video_id>/clip/<clip_id>', methods=['GET'])
def worker_clip(video_id, clip_id):
    """One narration clip of a video being rendered (only clips of that video)."""
    _worker()
    from flask import send_file
    from app.models.run_video import RunVideoClip
    from app.services import run_video_service as svc
    video, user = _rendering(video_id)
    try:
        ids = {a['clip_id'] for a in svc.job(video, user)['audio']}
    except svc.RenderError:
        abort(409)
    clip = db.session.get(RunVideoClip, clip_id)
    if not clip or clip.id not in ids:
        abort(404)
    return send_file(clip.path, mimetype='audio/mpeg')


@run_videos_bp.route('/api/run-videos/worker/<video_id>/upload', methods=['POST'])
def worker_upload(video_id):
    _worker()
    from app.services import run_video_service as svc
    video, _user = _rendering(video_id)
    f = request.files.get('video')
    if not f:
        return jsonify({'error': 'no_file'}), 400
    thumb = request.files.get('thumb')
    try:
        svc.complete(video, f.read(), thumb.read() if thumb else None,
                     float(request.form.get('duration_s') or 0), float(request.form.get('render_seconds') or 0))
    except (svc.RenderError, ValueError) as exc:
        db.session.rollback()
        return jsonify({'error': getattr(exc, 'code', 'bad_request')}), 400
    return jsonify({'ok': True})


@run_videos_bp.route('/api/run-videos/worker/<video_id>/fail', methods=['POST'])
def worker_fail(video_id):
    _worker()
    from app.services import run_video_service as svc
    video, _user = _rendering(video_id)
    code = str((request.get_json(silent=True) or {}).get('code') or 'worker_error')
    import re
    svc.fail(video, re.sub(r'[^a-z0-9_.-]', '', code.lower())[:60] or 'worker_error')
    return jsonify({'ok': True})


# Member voice opt-in (Settings > Voice) ---------------------------------------

@run_videos_bp.route('/api/run-videos/voice-opt-in', methods=['POST'])
@login_required
def voice_opt_in():
    from datetime import datetime
    from app.models.audit_log import AuditLog
    from app.models.user import User
    user = db.session.get(User, current_user.id)
    on = bool((request.get_json(silent=True) or {}).get('on'))
    if on and not (user.elevenlabs_voice_id and user.voice_consent_accepted_at):
        return jsonify({'error': 'Train your AI voice first.'}), 409
    user.run_video_voice_opt_in_at = datetime.utcnow() if on else None
    AuditLog.log('run_video_voice_opt_in', user_id=user.id, metadata={'on': on})
    db.session.commit()
    return jsonify({'on': bool(user.run_video_voice_opt_in_at)})


# Admin extras ----------------------------------------------------------------

@run_videos_bp.route('/api/admin/run-videos/voices', methods=['GET'])
@login_required
def admin_voices():
    """The ElevenLabs voices on the account, to pick orchestrator and agent voices."""
    _admin()
    import os
    import requests
    from flask import current_app
    key = current_app.config.get('ELEVENLABS_API_KEY') or os.environ.get('ELEVENLABS_API_KEY', '')
    if not key:
        return jsonify({'error': 'ELEVENLABS_API_KEY is not set in the app environment.'}), 409
    try:
        r = requests.get('https://api.elevenlabs.io/v1/voices', headers={'xi-api-key': key}, timeout=20)
        r.raise_for_status()
        voices = r.json().get('voices') or []
    except Exception:
        logger.warning('ElevenLabs voice list failed', exc_info=True)
        return jsonify({'error': 'Could not reach ElevenLabs.'}), 502
    # Cloned member voices are never offered here.
    out = [{'id': v.get('voice_id'), 'name': v.get('name'), 'category': v.get('category')}
           for v in voices if v.get('category') in ('premade', 'professional', 'generated')]
    return _no_store(jsonify({'voices': out}))


@run_videos_bp.route('/api/admin/run-videos/costs', methods=['GET'])
@login_required
def admin_costs():
    _admin()
    from app.services import run_video_config as rvc
    from app.services import run_video_service as svc
    out = svc.month_costs()
    out['cap_usd'] = float(rvc.get('rv_cap_platform_month_usd'))
    return _no_store(jsonify(out))
