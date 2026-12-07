import os
import secrets
import logging
from datetime import datetime, timedelta
from flask import request, jsonify, current_app

logger = logging.getLogger(__name__)
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename
from app.blueprints.resumes import resumes_bp
from app.extensions import db
from app.models.resume import Resume
from app.models.resume_consent import ResumeConsent
from app.models.audit_log import AuditLog
from app.models.platform_settings import PlatformSetting
from app.services.resume_parser import parse_resume, allowed_file
from app.services.claude import extract_expertise_zones, normalize_linkedin_text
from app.services.linkedin import get_auth_url, exchange_code_for_token, crawl_profile, encrypt_token, get_user_info
from utils.id_gen import generate_id


def _maybe_classify_and_assign_sme(user_id):
    """SIM-PRD-SME-001 — normalize the user's expertise into canonical zones and
    auto-match an SME. Best-effort: swallow all errors so it never blocks the
    resume flow (rolls back its own partial work on failure)."""
    try:
        from app.models.profile import UserProfile
        from app.services import sme_service
        profile = UserProfile.query.filter_by(user_id=user_id).first()
        if not profile:
            return
        prev_sme_id = profile.sme_id
        sme_service.run_classification_and_assignment(profile, force=False)
        # SIM-PRD-SME-002 §5 — notify the user when newly matched with an SME.
        if profile.sme_id and profile.sme_id != prev_sme_id:
            from app.models.sme import SimiSME
            from app.services import sme_console_service
            sme = SimiSME.query.get(profile.sme_id)
            if sme:
                sme_console_service.notify_assignment(profile, sme)
    except Exception as exc:
        db.session.rollback()
        logger.warning('SME classify/assign skipped for %s: %s', user_id, exc)


def _get_current_versions():
    return (
        PlatformSetting.get('tos_version', '1.0'),
        PlatformSetting.get('privacy_policy_version', '1.0'),
    )


def _reconsent_months():
    try:
        return int(PlatformSetting.get('consent_reconsent_months', '12'))
    except (TypeError, ValueError):
        return 12


def _consent_required(user_id: str) -> tuple[bool, str]:
    """Return (needs_consent, reason). reason is one of: 'no_consent', 'tos_updated', 'expired'."""
    tos_ver, pp_ver = _get_current_versions()
    latest = ResumeConsent.query.filter_by(
        user_id=user_id,
    ).order_by(ResumeConsent.created_at.desc()).first()

    if not latest:
        return True, 'no_consent'
    if latest.tos_version != tos_ver or latest.privacy_version != pp_ver:
        return True, 'tos_updated'
    cutoff = datetime.utcnow() - timedelta(days=_reconsent_months() * 30)
    if latest.created_at < cutoff:
        return True, 'expired'
    return False, ''


@resumes_bp.route('', methods=['GET'])
@login_required
def list_resumes():
    resumes = Resume.query.filter_by(user_id=current_user.id).order_by(Resume.created_at.desc()).all()
    return jsonify([{
        'id': r.id,
        'label': r.label,
        'source': r.source,
        'file_type': r.file_type,
        'has_expertise_zones': r.expertise_zones is not None,
        'created_at': r.created_at.isoformat(),
    } for r in resumes]), 200


@resumes_bp.route('/consent-status', methods=['GET'])
@login_required
def consent_status():
    """Check whether the current user needs to complete the consent gate before uploading."""
    needed, reason = _consent_required(current_user.id)
    tos_ver, pp_ver = _get_current_versions()
    return jsonify({
        'consent_required': needed,
        'reason': reason,
        'tos_version': tos_ver,
        'privacy_version': pp_ver,
    }), 200


@resumes_bp.route('/upload', methods=['POST'])
@login_required
def upload_resume():
    # FR-TOS-01: reject if consent fields are missing or don't match current versions
    tos_ver, pp_ver = _get_current_versions()
    checkbox_1 = request.form.get('checkbox_1', '').lower() == 'true'
    checkbox_2 = request.form.get('checkbox_2', '').lower() == 'true'
    submitted_tos = request.form.get('tos_version', '')
    submitted_pp  = request.form.get('privacy_version', '')

    if not checkbox_1 or not checkbox_2:
        return jsonify({'error': 'Both consent checkboxes are required', 'consent_required': True}), 400
    if submitted_tos != tos_ver or submitted_pp != pp_ver:
        return jsonify({'error': 'ToS version mismatch — please refresh and re-consent', 'consent_required': True}), 400

    if 'file' not in request.files:
        return jsonify({'error': 'No file provided'}), 400

    file = request.files['file']
    if not file.filename:
        return jsonify({'error': 'No file selected'}), 400

    if not allowed_file(file.filename, current_app.config['ALLOWED_EXTENSIONS']):
        return jsonify({'error': 'Only PDF and DOCX files are accepted'}), 400

    # The resume ceiling stays 5 MB; the global MAX_CONTENT_LENGTH is now 20 MB
    # for Founder Track pitch decks.
    from app.services.careers_service import MAX_RESUME_BYTES, upload_size
    if upload_size(file) > MAX_RESUME_BYTES:
        return jsonify({'error': 'File must be 5 MB or smaller'}), 413

    # FR-TOS-04: write consent record BEFORE touching the file
    ip = request.headers.get('X-Forwarded-For', request.remote_addr or '').split(',')[0].strip()[:45]
    ua = (request.headers.get('User-Agent') or '')[:500]
    consent = ResumeConsent(
        id=generate_id(),
        user_id=current_user.id,
        tos_version=tos_ver,
        privacy_version=pp_ver,
        checkbox_1=True,
        checkbox_2=True,
        ip_address=ip,
        user_agent=ua,
        consent_method='modal_v1',
    )
    db.session.add(consent)
    db.session.flush()  # get consent.id before file write

    filename = secure_filename(file.filename)
    ext = filename.rsplit('.', 1)[1].lower()
    unique_filename = f"{generate_id()}_{filename}"
    upload_folder = current_app.config['UPLOAD_FOLDER']
    os.makedirs(upload_folder, exist_ok=True)
    file_path = os.path.join(upload_folder, unique_filename)
    file.save(file_path)

    # PRD-SIM-OBS-001 — the free tier's first step, and the one where people
    # silently drop out. Recorded as an L0 run so the console shows the parse
    # failure rate, not just what happens after someone pays.
    from app.services import observability_service as _obs
    _first = not Resume.query.filter_by(user_id=current_user.id).first()
    try:
        with _obs.free_tier_run('resume_parse', current_user.id,
                                {'file_type': ext, 'first_resume': _first}):
            parsed_text = parse_resume(file_path, ext)
            _obs.record_decision('Parsed %s resume — %d characters'
                                 % (ext, len(parsed_text or '')),
                                 first_resume=_first)
    except Exception as e:
        os.remove(file_path)
        db.session.rollback()
        return jsonify({'error': f'Failed to parse file: {str(e)}'}), 422

    # A file that parses but yields almost no text — typically a scanned image
    # PDF — is not a resume to the rest of the platform. Refuse it here, where
    # the user can still fix it, instead of saving an empty "resume" that later
    # lets a bio be written from nothing.
    from app.services import bio_readiness
    assessment = bio_readiness.assess_resume_text(parsed_text)
    if assessment['unreadable']:
        os.remove(file_path)
        db.session.rollback()
        return jsonify({
            'error': ('We could read almost no text from this file — it may be a scanned '
                      'image. Please upload a text-based PDF or Word document (export it '
                      'from Word or Google Docs rather than scanning it).'),
            'unreadable': True,
        }), 422

    label = request.form.get('label', filename)
    resume = Resume(
        id=generate_id(),
        user_id=current_user.id,
        consent_id=consent.id,
        label=label,
        file_path=file_path,
        file_type=ext,
        source='upload',
        parsed_text=parsed_text,
    )
    db.session.add(resume)
    AuditLog.log('resume_uploaded', user_id=current_user.id, resource_id=resume.id)
    db.session.commit()

    return jsonify({
        'id': resume.id,
        'label': resume.label,
        'parsed_text_preview': parsed_text[:500],
        'message': 'Resume uploaded and parsed successfully',
        # Accepted either way (simulations can use a thin resume), but say up
        # front whether it can support a published bio and why not.
        'bio_ready': assessment['sufficient'],
        'bio_warnings': assessment['reasons'],
    }), 201


@resumes_bp.route('/linkedin', methods=['GET'])
@login_required
def linkedin_oauth_start():
    # FR-TOS-01: Consent check — LinkedIn import also requires consent
    # consent_given=1 means the user just completed the consent modal client-side
    consent_given = request.args.get('consent_given') == '1'
    needed, reason = _consent_required(current_user.id)
    if needed and not consent_given:
        tos_ver, pp_ver = _get_current_versions()
        return jsonify({
            'consent_required': True,
            'reason': reason,
            'tos_version': tos_ver,
            'privacy_version': pp_ver,
        }), 200

    state = secrets.token_urlsafe(16)
    from flask import session
    session['linkedin_oauth_state'] = state
    if consent_given:
        # Mark session so callback knows to write a consent record
        session['linkedin_consent_given'] = True
    auth_url = get_auth_url(state)
    return jsonify({'auth_url': auth_url}), 200


@resumes_bp.route('/linkedin/callback', methods=['GET'])
@login_required
def linkedin_oauth_callback():
    from flask import session, redirect, url_for, flash
    code  = request.args.get('code')
    state = request.args.get('state')
    error = request.args.get('error')

    if error or not code:
        return redirect(url_for('pages.resumes_view') + '?linkedin_error=cancelled')

    expected_state = session.pop('linkedin_oauth_state', None)
    if not expected_state or state != expected_state:
        return redirect(url_for('pages.resumes_view') + '?linkedin_error=invalid_state')

    try:
        token_data = exchange_code_for_token(code)
        access_token = token_data.get('access_token')
        if not access_token:
            raise ValueError('No access token returned')

        raw_profile = crawl_profile(access_token)
        normalized_text = normalize_linkedin_text(raw_profile, current_user.id)

        # Record consent for LinkedIn import when user went through consent modal
        from flask import session as flask_session
        tos_ver, pp_ver = _get_current_versions()
        ip = request.headers.get('X-Forwarded-For', request.remote_addr or '').split(',')[0].strip()[:45]
        ua = (request.headers.get('User-Agent') or '')[:500]
        consent_method = 'linkedin_oauth'
        if flask_session.pop('linkedin_consent_given', False):
            consent_method = 'modal_linkedin'
        consent = ResumeConsent(
            id=generate_id(),
            user_id=current_user.id,
            tos_version=tos_ver,
            privacy_version=pp_ver,
            checkbox_1=True,
            checkbox_2=True,
            ip_address=ip,
            user_agent=ua,
            consent_method=consent_method,
        )
        db.session.add(consent)
        db.session.flush()

        resume = Resume(
            id=generate_id(),
            user_id=current_user.id,
            consent_id=consent.id,
            label='LinkedIn Profile',
            source='linkedin',
            parsed_text=normalized_text,
            linkedin_access_token_enc=encrypt_token(access_token),
        )
        db.session.add(resume)
        AuditLog.log('linkedin_imported', user_id=current_user.id, resource_id=resume.id)

        # Upsert UserIntegration so the user can post to LinkedIn from artifacts
        profile_info = get_user_info(access_token)
        from app.models.integration import UserIntegration
        from app.services.token_crypto import encrypt_token as _tc_encrypt
        li_int = UserIntegration.query.filter_by(
            user_id=current_user.id, provider='linkedin'
        ).first()
        if not li_int:
            li_int = UserIntegration(
                id=generate_id(), user_id=current_user.id, provider='linkedin'
            )
            db.session.add(li_int)
        li_int.access_token_enc = _tc_encrypt(access_token)
        li_int.provider_account_id = profile_info.get('sub', '')
        li_int.connected_at = datetime.utcnow()

        db.session.commit()

        # SIM-PRD-CONNECT-001 (FR-CON-04): activate artifacts waiting on LinkedIn.
        try:
            from app.services.integration_activation import activate_pending_connections
            activate_pending_connections(current_user.id, 'linkedin')
        except Exception:
            pass

        return redirect(url_for('pages.resume_detail', resume_id=resume.id))
    except Exception as e:
        logger.error('LinkedIn import failed: %s', e)
        return redirect(url_for('pages.resumes_view') + '?linkedin_error=import_failed')


@resumes_bp.route('/linkedin/disconnect', methods=['POST'])
@login_required
def linkedin_disconnect():
    resume = Resume.query.filter_by(
        user_id=current_user.id, source='linkedin'
    ).order_by(Resume.created_at.desc()).first()
    if not resume:
        return jsonify({'error': 'No LinkedIn profile connected'}), 404
    db.session.delete(resume)
    AuditLog.log('linkedin_disconnected', user_id=current_user.id)
    db.session.commit()
    return jsonify({'ok': True}), 200


@resumes_bp.route('/<resume_id>', methods=['GET'])
@login_required
def get_resume(resume_id):
    resume = Resume.query.filter_by(id=resume_id, user_id=current_user.id).first_or_404()
    return jsonify({
        'id': resume.id,
        'label': resume.label,
        'source': resume.source,
        'file_type': resume.file_type,
        'parsed_text': resume.parsed_text,
        'expertise_zones': resume.expertise_zones,
        'created_at': resume.created_at.isoformat(),
    }), 200


@resumes_bp.route('/<resume_id>', methods=['PUT'])
@login_required
def update_resume(resume_id):
    resume = Resume.query.filter_by(id=resume_id, user_id=current_user.id).first_or_404()
    data = request.get_json()
    if 'parsed_text' in data:
        resume.parsed_text = data['parsed_text']
        resume.expertise_zones = None  # Invalidate cache
    if 'label' in data:
        resume.label = data['label']
    db.session.commit()
    return jsonify({'message': 'Resume updated', 'id': resume.id}), 200


@resumes_bp.route('/<resume_id>/extract-zones', methods=['POST'])
@login_required
def extract_zones(resume_id):
    resume = Resume.query.filter_by(id=resume_id, user_id=current_user.id).first_or_404()
    if not resume.parsed_text:
        return jsonify({'error': 'No parsed text available'}), 400

    try:
        zones = extract_expertise_zones(resume.parsed_text, current_user.id,
                                        resume_id=resume.id)
        resume.expertise_zones = zones
        db.session.commit()
        # SIM-PRD-SME-001 FR-SME-04: normalize free-form zones into canonical
        # categories and auto-match an SME. Best-effort — never block extraction.
        _maybe_classify_and_assign_sme(current_user.id)
        return jsonify({'expertise_zones': zones}), 200
    except Exception as e:
        return jsonify({'error': f'Zone extraction failed: {str(e)}'}), 500


@resumes_bp.route('/<resume_id>/linkedin-sync', methods=['POST'])
@login_required
def linkedin_sync(resume_id):
    resume = Resume.query.filter_by(id=resume_id, user_id=current_user.id, source='linkedin').first_or_404()
    if not resume.linkedin_access_token_enc:
        return jsonify({'error': 'No LinkedIn token stored. Please re-authorize LinkedIn.'}), 400

    from app.services.linkedin import decrypt_token
    try:
        access_token = decrypt_token(resume.linkedin_access_token_enc)
        raw_profile = crawl_profile(access_token)
        normalized_text = normalize_linkedin_text(raw_profile, current_user.id)
        resume.parsed_text = normalized_text
        resume.expertise_zones = None  # Invalidate cache
        db.session.commit()
        return jsonify({'message': 'LinkedIn profile re-synced successfully'}), 200
    except Exception as e:
        return jsonify({'error': f'LinkedIn sync failed: {str(e)}'}), 500


@resumes_bp.route('/<resume_id>', methods=['DELETE'])
@login_required
def delete_resume(resume_id):
    resume = Resume.query.filter_by(id=resume_id, user_id=current_user.id).first_or_404()
    # A member always keeps at least one career source: the last one can only
    # be replaced (upload another first), not deleted.
    if Resume.query.filter_by(user_id=current_user.id).count() <= 1:
        return jsonify({'error': 'You need at least one career source. Upload or import another one first, '
                                 'then delete this one.'}), 409

    # FR-TOS-09: mark consent withdrawn but never delete the consent record
    if resume.consent_id:
        consent = ResumeConsent.query.get(resume.consent_id)
        if consent and not consent.withdrawn_at:
            consent.withdrawn_at = datetime.utcnow()

    if resume.file_path and os.path.exists(resume.file_path):
        os.remove(resume.file_path)
    AuditLog.log('resume_deleted', user_id=current_user.id, resource_id=resume_id)
    db.session.delete(resume)
    db.session.commit()
    return jsonify({'message': 'Resume deleted'}), 200
