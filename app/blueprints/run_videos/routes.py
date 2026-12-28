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
    return _no_store(make_response(render_template('run_videos/admin.html', settings=rvc.rows(), recent=recent,
                                                   counts=counts)))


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
