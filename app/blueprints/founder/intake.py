"""Founder intake (FOUNDER_PLAN.md WP1): start a venture, upload documents,
talk the pitch through.

Pages:  GET  /founder/start                        create-venture form (redirects if you have one)
        GET  /founder/v/<id>/intake                documents + spoken pitch
APIs:   POST /api/founder/ventures                 create the venture
        GET  /api/founder/v/<id>/artifacts         current version per kind (+ history)
        POST /api/founder/v/<id>/artifacts         upload (multipart: file, kind)
        POST /api/founder/v/<id>/pitch/start       begin a fresh pitch conversation
        POST /api/founder/v/<id>/pitch/turn        {text, input_mode}
        POST /api/founder/v/<id>/pitch/confirm     {restatement?} -> pitch_transcript artifact

Every route 404s while the track is off for the user; pitch routes also 404
while founder_pitch is off. Venture routes 404 for an unknown venture and 403
for a non-member.
"""
from __future__ import annotations

from flask import jsonify, redirect, render_template, request, url_for
from flask_login import current_user

from app.blueprints.founder import founder_bp
from app.blueprints.founder.common import founder_required


def _venture(venture_id: str):
    from app.services import founder_ventures
    return founder_ventures.require_member(venture_id, current_user)


def _err(message: str, status: int = 400):
    return jsonify({'ok': False, 'error': message}), status


def _payload() -> dict:
    return request.get_json(silent=True) or request.form.to_dict() or {}


@founder_bp.route('/founder/start')
@founder_required
def start_page():
    """Start a venture. A founder may own several (up to the cap); at the cap
    the page explains it instead of showing the form."""
    from app.services import founder_ventures
    owned = founder_ventures.owned_ventures(current_user.id)
    return render_template('founder/intake.html', venture=None, stages=founder_ventures.STAGES,
                           owned=owned, at_cap=len(owned) >= founder_ventures.MAX_VENTURES_PER_OWNER,
                           max_ventures=founder_ventures.MAX_VENTURES_PER_OWNER)


@founder_bp.route('/api/founder/ventures', methods=['POST'])
@founder_required
def create_venture():
    from app.services import founder_ventures
    d = _payload()
    try:
        v = founder_ventures.create_venture(current_user, d.get('name', ''), d.get('one_liner', ''),
                                            d.get('stage', 'idea'))
    except founder_ventures.VentureError as exc:
        return _err(str(exc))
    return jsonify({'ok': True, 'venture_id': v.id,
                    'url': url_for('founder.intake_page', venture_id=v.id)}), 201


@founder_bp.route('/founder/v/<venture_id>/intake')
@founder_required
def intake_page(venture_id):
    from app.services import founder_evaluation_service as fes
    from app.services import founder_feature, founder_intake_service as fis, founder_pitch_service as fps
    v = _venture(venture_id)
    pitch_on = founder_feature.is_enabled(current_user, founder_feature.PITCH)
    eval_running = v is not None and fes.running_run(v) is not None
    return render_template('founder/intake.html', venture=v, kinds=fis.summary(v), eval_running=eval_running,
                           upload_kinds=[(k, fis.KIND_LABELS[k]) for k in fis.UPLOAD_KINDS],
                           max_mb=fis.max_upload_bytes() // (1024 * 1024), pitch_on=pitch_on,
                           pitch=fps.state(v, current_user) if pitch_on else None,
                           element_labels=fps.ELEMENT_LABELS)


@founder_bp.route('/api/founder/v/<venture_id>/artifacts', methods=['GET'])
@founder_required
def list_artifacts(venture_id):
    from app.services import founder_intake_service as fis
    v = _venture(venture_id)
    return jsonify({'ok': True, 'kinds': fis.summary(v),
                    'history': [a.to_dict() for a in fis.artifacts(v)]})


@founder_bp.route('/api/founder/v/<venture_id>/artifacts', methods=['POST'])
@founder_required
def upload_artifact(venture_id):
    from app.services import founder_intake_service as fis
    v = _venture(venture_id)
    try:
        art = fis.save_upload(v, request.files.get('file'), (request.form.get('kind') or '').strip(), current_user)
    except fis.IntakeError as exc:
        return _err(str(exc), exc.status)
    return jsonify({'ok': True, 'artifact': art.to_dict(),
                    'message': '%s saved as version %d.' % (fis.KIND_LABELS[art.kind], art.version)}), 201


@founder_bp.route('/api/founder/v/<venture_id>/artifacts/<kind>', methods=['DELETE'])
@founder_required
def delete_artifact(venture_id, kind):
    from app.services import founder_intake_service as fis
    v = _venture(venture_id)
    try:
        n = fis.delete_kind(v, kind, current_user)
    except fis.IntakeError as exc:
        return _err(str(exc), exc.status)
    return jsonify({'ok': True, 'kind': kind, 'deleted': n,
                    'message': '%s deleted.' % fis.KIND_LABELS[kind]})


def _member_artifact(venture_id, artifact_id):
    """A document of a venture the user belongs to, or 404."""
    from flask import abort
    from app.extensions import db
    from app.models.founder import VentureArtifact
    v = _venture(venture_id)
    a = db.session.get(VentureArtifact, artifact_id)
    if a is None or a.venture_id != v.id:
        abort(404)
    return v, a


def _original_ok(a) -> bool:
    """Members may open the original of a self-serve upload. Concierge uploads
    are encrypted and their originals stay admin-only (attachments, audited)."""
    return bool(a.file_path) and not getattr(a, 'encrypted', False)


def _is_pdf(a, data: bytes) -> bool:
    return (a.filename or '').lower().endswith('.pdf') and data[:1024].find(b'%PDF-') >= 0


@founder_bp.route('/api/founder/v/<venture_id>/artifacts/<artifact_id>/preview', methods=['GET'])
@founder_required
def preview_artifact(venture_id, artifact_id):
    """What the intake page's Preview dialog shows: the PDF itself when there is
    one, otherwise the text SimiSI extracted (the text the evaluation reads)."""
    from app.services import founder_intake_service as fis
    v, a = _member_artifact(venture_id, artifact_id)
    try:
        text = fis.artifact_text(a)
    except fis.IntakeError as exc:
        return _err(str(exc), exc.status)
    pdf = False
    if _original_ok(a):
        try:
            pdf = _is_pdf(a, fis.artifact_file_bytes(a))
        except fis.IntakeError:
            pdf = False
    file_url = url_for('founder.artifact_file', venture_id=v.id, artifact_id=a.id) if _original_ok(a) else None
    return jsonify({'ok': True, 'label': fis.KIND_LABELS.get(a.kind, a.kind), 'version': a.version,
                    'filename': a.filename, 'created_at': a.to_dict()['created_at'], 'text': text,
                    'pdf_url': file_url if pdf else None,
                    'download_url': (file_url + '?download=1') if file_url else None})


@founder_bp.route('/founder/v/<venture_id>/documents/<artifact_id>')
@founder_required
def artifact_file(venture_id, artifact_id):
    """The original upload, for venture members. A real PDF opens inline (the
    Preview dialog frames it); anything else, or ?download=1, downloads."""
    import io
    from flask import abort, send_file
    from app.services import founder_intake_service as fis
    v, a = _member_artifact(venture_id, artifact_id)
    if not _original_ok(a):
        abort(404)
    try:
        data = fis.artifact_file_bytes(a)
    except fis.IntakeError:
        abort(404)
    pdf = _is_pdf(a, data)
    inline = pdf and request.args.get('download') != '1'
    name = a.filename or ('%s_v%d.%s' % (a.kind, a.version, 'pdf' if pdf else 'docx'))
    mime = 'application/pdf' if pdf else (
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
        if name.lower().endswith('.docx') else 'application/octet-stream')
    resp = send_file(io.BytesIO(data), mimetype=mime, as_attachment=not inline, download_name=name, max_age=0)
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    resp.headers['Cache-Control'] = 'no-store, private'
    resp.headers['X-Frame-Options'] = 'SAMEORIGIN'
    if not inline:
        resp.headers['Content-Security-Policy'] = "default-src 'none'; sandbox"
    return resp


def _pitch_call(venture_id, fn):
    from app.services import founder_pitch_service as fps
    from app.services import founder_intake_service as fis
    v = _venture(venture_id)
    try:
        return fn(fps, v)
    except fps.PitchError as exc:
        return _err(str(exc), 409)
    except fis.IntakeError as exc:
        return _err(str(exc), exc.status)


@founder_bp.route('/api/founder/v/<venture_id>/pitch/start', methods=['POST'])
@founder_required(key='founder_pitch')
def pitch_start(venture_id):
    return _pitch_call(venture_id, lambda fps, v: jsonify({'ok': True, 'turn': fps.start(v, current_user)}))


@founder_bp.route('/api/founder/v/<venture_id>/pitch/turn', methods=['POST'])
@founder_required(key='founder_pitch')
def pitch_turn(venture_id):
    d = _payload()
    mode = d.get('input_mode') if d.get('input_mode') in ('voice', 'typed') else 'typed'
    return _pitch_call(venture_id, lambda fps, v: jsonify({'ok': True,
                                                           'turn': fps.turn(v, current_user, d.get('text', ''), mode)}))


@founder_bp.route('/api/founder/v/<venture_id>/pitch/confirm', methods=['POST'])
@founder_required(key='founder_pitch')
def pitch_confirm(venture_id):
    d = _payload()

    def _do(fps, v):
        art = fps.confirm(v, current_user, d.get('restatement'))
        return jsonify({'ok': True, 'artifact': art.to_dict(),
                        'message': 'Pitch saved as transcript version %d.' % art.version}), 201
    return _pitch_call(venture_id, _do)
