"""Founder-side startup page editor (FOUNDER_PLAN.md WP6).

    GET  /founder/v/<id>/page                  the editor (drafts the page on first visit)
    GET  /founder/v/<id>/page/preview          the page as visitors will see it, any status
    POST /api/founder/v/<id>/page              save fields, traction and slug (JSON)
    POST /api/founder/v/<id>/page/logo         upload a logo (multipart, field "logo")
    POST /api/founder/v/<id>/page/redraft      fill empty sections from the latest evaluation
    POST /api/founder/v/<id>/page/publish      {"action": "request" | "publish" | "unpublish"}
    GET  /api/founder/v/<id>/page/analytics    views over time

The startup page is part of the paid Founder Track: for an unpaid venture the
pages redirect to checkout (the owner) or the report (co-founders) and the
APIs answer 402 with the checkout URL, like the workspace (WP4).
"""
from __future__ import annotations

from flask import abort, jsonify, redirect, render_template, request, url_for
from flask_login import current_user

from app.blueprints.founder import founder_bp
from app.blueprints.founder.common import founder_required, venture_nav


def _checkout_url(v) -> str:
    return url_for('founder.checkout_page', venture_id=v.id)


def _load(venture_id, api: bool = False):
    """(venture, page) for a member of a paid venture. Unpaid: pages redirect
    to checkout (owner) or the report (co-founders); APIs answer 402."""
    from app.services import founder_ventures
    from app.services import startup_page_service as sps
    v = founder_ventures.require_member(venture_id, current_user)
    if not founder_ventures.is_paid(v):
        if api:
            resp = jsonify({'ok': False, 'error': 'The startup page unlocks with the Founder Track.',
                            'checkout_url': _checkout_url(v)})
            resp.status_code = 402
            abort(resp)
        if v.owner_user_id == current_user.id:
            abort(redirect(_checkout_url(v)))
        abort(redirect(url_for('founder.report_page', venture_id=v.id)))
    return v, sps.ensure_page(v, current_user)


def _state(v, page) -> dict:
    from app.extensions import db
    from app.models.user import User
    from app.services import startup_page_service as sps
    holder = sps.publish_holder(v)
    hu = db.session.get(User, holder.user_id) if holder is not None and holder.user_id else None
    req = sps.pending_request(page)
    ru = db.session.get(User, req['user_id']) if req and req.get('user_id') else None
    return {
        'page': page.to_dict(),
        'can_publish': sps.can_publish(page, current_user),
        'holder_name': getattr(hu, 'full_name', None),
        'is_holder': bool(hu is not None and hu.id == current_user.id),
        'missing': sps.missing_for_publish(page),
        'pending_request': ({'by': getattr(ru, 'full_name', 'A co-founder'),
                             'at': req['at'].strftime('%d %b %Y')} if req else None),
        'public': sps.is_public(page),
    }


@founder_bp.route('/founder/v/<venture_id>/page')
@founder_required
def page_editor(venture_id):
    from app.services import startup_page_service as sps
    v, page = _load(venture_id)
    return render_template('founder/page_editor.html', venture=v, page=page, state=_state(v, page),
                           stats=sps.analytics(page), stages=sps.STAGE_LABELS, labels=sps.FIELD_LABELS,
                           supported=sps.supported_fields(v), traction_max=sps.TRACTION_MAX,
                           field_max=sps.FIELD_MAX, nav=venture_nav(v), agent_choices=sps.agent_choices(page),
                           agent_sections=sps.AGENT_SECTION_TITLES, field_tips=_generic_tips(), **_v2_editor(page))


def _generic_tips() -> dict:
    from app.services import founder_proof_tips
    return founder_proof_tips.generic('page')


@founder_bp.route('/api/founder/v/<venture_id>/page/tips')
@founder_required
def page_tips(venture_id):
    """Startup page field suggestions tailored to this venture; {tips: null}
    keeps the editor's generic ones."""
    from app.services import founder_proof_tips
    v, page = _load(venture_id, api=True)
    tips = founder_proof_tips.get(v, generate=False, form='page')
    if tips:
        return jsonify({'ok': True, 'tips': tips})
    # Not written yet (or the evidence changed): write it in the background;
    # the editor checks back and keeps the generic suggestions meanwhile.
    return jsonify({'ok': True, 'tips': None, 'pending': founder_proof_tips.start(v, 'page')})


def _v2_editor(page) -> dict:
    """The redesign's editor data, only while the page uses it (sql/089)."""
    from app.services import founder_feature
    if not founder_feature.page_v2(page):
        return {'v2_on': False}
    from app.services import founder_config as fc
    from app.services import startup_page_v2_service as v2s
    return {'v2_on': True, 'v2_edit': v2s.editor_data(page), 'v2_checks': v2s.checks(page),
            'v2_options': v2s.highlight_options(page), 'v2_kpi_labels': v2s.KPI_LABELS,
            'v2_cfg': {'pitch_max': fc.get('fnd_spv2_pitch_max'), 'why_now_max': fc.get('fnd_spv2_why_now_max'),
                       'highlights_max': fc.get('fnd_spv2_highlights_max'), 'kpi_max': fc.get('fnd_spv2_kpi_max'),
                       'traction_min': fc.get('fnd_spv2_traction_min_months'),
                       'plan_months': fc.get('fnd_spv2_plan_months'),
                       'min_assumptions': fc.get('fnd_spv2_min_assumptions'),
                       'plan_visibility': fc.get('fnd_spv2_plan_visibility')}}


@founder_bp.route('/founder/v/<venture_id>/page/preview')
@founder_required
def page_preview(venture_id):
    from app.blueprints.startup.routes import render_page
    from app.services import startup_page_service as sps
    v, page = _load(venture_id)
    ctx = sps.public_context(page)
    ctx['editor_url'] = url_for('founder.page_editor', venture_id=v.id)
    resp, status = render_page(page, ctx, preview=True)
    return resp, status


@founder_bp.route('/api/founder/v/<venture_id>/page', methods=['POST'])
@founder_required
def page_save(venture_id):
    from app.extensions import db
    from app.services import startup_page_service as sps
    v, page = _load(venture_id, api=True)
    data = request.get_json(silent=True) or {}
    try:
        changes = sps.update(page, data, current_user, commit=False)
        if 'slug' in data and (data.get('slug') or '').strip().lower() != page.slug:
            sps.set_slug(page, data.get('slug'), current_user, commit=False)
            changes.append('slug')
        db.session.commit()
    except sps.PageError as exc:
        db.session.rollback()
        return jsonify({'error': str(exc)}), 400
    msg = 'Saved.' if changes else 'No changes to save.'
    if page.name_check != 'clear':
        msg += ' ' + sps.name_check_message(page)
    return jsonify(dict(_state(v, page), changes=changes, message=msg))


@founder_bp.route('/api/founder/v/<venture_id>/page/v2', methods=['POST'])
@founder_required
def page_v2_save(venture_id):
    """Save the redesigned page's sections (sql/089). 404 while the page
    doesn't use the redesign."""
    from app.services import founder_feature
    from app.services import startup_page_v2_service as v2s
    v, page = _load(venture_id, api=True)
    if not founder_feature.page_v2(page):
        abort(404)
    try:
        changed = v2s.save(page, request.get_json(silent=True) or {}, current_user)
    except v2s.V2Error as exc:
        from app.extensions import db
        db.session.rollback()
        return jsonify({'error': str(exc)}), 400
    checks = v2s.checks(page)
    open_n = len([c for c in checks if not c['confirmed']])
    return jsonify({'ok': True, 'changed': changed, 'checks': checks,
                    'message': 'Saved.' + (' %d thing%s to check before publishing.' % (open_n, '' if open_n == 1 else 's')
                                           if open_n else '')})


@founder_bp.route('/api/founder/v/<venture_id>/page/v2/confirm', methods=['POST'])
@founder_required
def page_v2_confirm(venture_id):
    """The founder confirms a consistency mismatch is right as it stands."""
    from app.services import founder_feature
    from app.services import startup_page_v2_service as v2s
    v, page = _load(venture_id, api=True)
    if not founder_feature.page_v2(page):
        abort(404)
    key = str((request.get_json(silent=True) or {}).get('key') or '')
    if not v2s.confirm_check(page, key):
        return jsonify({'error': 'That check no longer applies. Reload the page.'}), 400
    return jsonify({'ok': True})


@founder_bp.route('/api/founder/v/<venture_id>/page/suggestion/dismiss', methods=['POST'])
@founder_required
def page_suggestion_dismiss(venture_id):
    """Close an agent's Story suggestion (Competition or Why now) unused."""
    from app.services import startup_page_service as sps
    v, page = _load(venture_id, api=True)
    field = str((request.get_json(silent=True) or {}).get('field') or '')
    if field not in ('competition', 'why_now'):
        return jsonify({'error': 'Unknown section.'}), 400
    sps.dismiss_suggestion(page, field)
    return jsonify({'ok': True})


@founder_bp.route('/api/founder/v/<venture_id>/page/agent-content', methods=['POST'])
@founder_required
def page_agent_content(venture_id):
    """Show an agent's latest output on the page: {agent_key, audience: none |
    investor | public}. The publishing-decision holder decides."""
    from app.extensions import db
    from app.services import startup_page_service as sps
    v, page = _load(venture_id, api=True)
    data = request.get_json(silent=True) or {}
    key = data.get('agent_key') if isinstance(data.get('agent_key'), str) else ''
    audience = data.get('audience') if isinstance(data.get('audience'), str) else ''
    try:
        sel = sps.set_agent_content(page, current_user, key, audience)
    except sps.PageError as exc:
        db.session.rollback()
        return jsonify({'error': str(exc)}), 400
    msg = {'none': 'No longer shown on the page.', 'investor': 'Shown to investors in the investor view.',
           'public': 'Shown on the public page and to investors.'}[audience]
    return jsonify({'ok': True, 'selection': sel, 'message': msg})


@founder_bp.route('/api/founder/v/<venture_id>/page/logo', methods=['POST'])
@founder_required
def page_logo_upload(venture_id):
    from app.services import startup_page_service as sps
    v, page = _load(venture_id, api=True)
    try:
        sps.save_logo(page, request.files.get('logo'), current_user)
    except sps.PageError as exc:
        return jsonify({'error': str(exc)}), 400
    return jsonify(dict(_state(v, page), message='Logo saved.'))


@founder_bp.route('/api/founder/v/<venture_id>/page/redraft', methods=['POST'])
@founder_required
def page_redraft(venture_id):
    from app.services import startup_page_service as sps
    v, page = _load(venture_id, api=True)
    filled = sps.refresh_from_evaluation(page, current_user)
    msg = ('Filled %s from the evaluation.' % ', '.join(sps.FIELD_LABELS[f].lower() for f in filled)) if filled \
        else 'Nothing to fill: the empty sections have no cited passage in the latest evaluation.'
    return jsonify(dict(_state(v, page), filled=filled, message=msg))


@founder_bp.route('/api/founder/v/<venture_id>/page/publish', methods=['POST'])
@founder_required
def page_publish(venture_id):
    from app.services import startup_page_service as sps
    v, page = _load(venture_id, api=True)
    action = (request.get_json(silent=True) or {}).get('action')
    try:
        if action == 'request':
            out = sps.request_publish(page, current_user)
            msg = out['message']
        elif action == 'publish':
            sps.publish(page, current_user)
            msg = 'The page is live.'
        elif action == 'unpublish':
            sps.unpublish(page, current_user)
            msg = 'The page is offline. Visitors now get "not found".'
        else:
            return jsonify({'error': 'Unknown action.'}), 400
    except sps.PageError as exc:
        return jsonify(dict(_state(v, page), error=str(exc))), 403
    return jsonify(dict(_state(v, page), message=msg))


@founder_bp.route('/api/founder/v/<venture_id>/page/analytics')
@founder_required
def page_analytics(venture_id):
    from app.services import startup_page_service as sps
    v, page = _load(venture_id, api=True)
    try:
        days = int(request.args.get('days', 30))
    except ValueError:
        days = 30
    return jsonify(sps.analytics(page, days))
