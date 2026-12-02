import secrets
from datetime import datetime, timedelta
from flask import request, jsonify, current_app, redirect, url_for
from flask_login import login_user, logout_user, login_required, current_user
import jwt as pyjwt
from app.blueprints.auth import auth_bp
from app.extensions import db, bcrypt, login_manager
from app.models.user import User
from app.models.audit_log import AuditLog
from utils.id_gen import generate_id


@login_manager.user_loader
def load_user(user_id):
    raw = str(user_id or '')
    uid, _sep, tag = raw.partition(':')
    user = User.query.get(uid)
    if user and user.deleted_at:
        return None
    if user:
        from flask import session as flask_session, g
        jti = flask_session.get('jti')
        if getattr(g, '_remember_restore', False):
            # Restored from the remember-me cookie. The cookie must carry a tag
            # that still matches: a password change or "sign out other
            # sessions" since it was issued invalidates it. A good restore gets
            # its own revocable session record, like a fresh sign-in.
            import hmac as _hmac
            g._remember_restore = False
            if not tag or not _hmac.compare_digest(tag, user.remember_tag()):
                return None
            try:
                _, new_jti = _make_jwt(user.id)
                _create_session(user.id, new_jti)
                db.session.commit()
                jti = new_jti
            except Exception:
                db.session.rollback()
        if jti:
            request._session_jti = jti
            from app.models.profile import UserSession
            s = UserSession.query.filter_by(jti=jti).first()
            if s and s.revoked_at:
                return None
            if s and s.is_active:
                s.last_active = datetime.utcnow()
                try:
                    db.session.commit()
                except Exception:
                    db.session.rollback()
    return user


def _mark_remember_restore():
    """Flask-Login restores a session from the remember cookie through this
    method; flag it so load_user can check the cookie's tag."""
    from flask import g
    _orig = login_manager._load_user_from_remember_cookie

    def _wrapped(cookie):
        g._remember_restore = True
        try:
            return _orig(cookie)
        finally:
            g._remember_restore = False
    login_manager._load_user_from_remember_cookie = _wrapped


_mark_remember_restore()


def _make_jwt(user_id: str):
    jti = secrets.token_hex(16)
    payload = {
        'sub': user_id,
        'jti': jti,
        'iat': datetime.utcnow(),
        'exp': datetime.utcnow() + timedelta(days=current_app.config['JWT_EXPIRY_DAYS']),
    }
    token = pyjwt.encode(payload, current_app.config['JWT_SECRET_KEY'], algorithm='HS256')
    return token, jti


def _create_session(user_id: str, jti: str):
    from app.models.profile import UserSession
    session_record = UserSession(
        id=generate_id(),
        user_id=user_id,
        jti=jti,
        user_agent=(request.headers.get('User-Agent') or '')[:500],
        ip_address=request.headers.get('X-Forwarded-For', request.remote_addr or '').split(',')[0].strip()[:45],
        expires_at=datetime.utcnow() + timedelta(days=current_app.config['JWT_EXPIRY_DAYS']),
    )
    db.session.add(session_record)
    from flask import session as flask_session
    flask_session['jti'] = jti


@auth_bp.route('/register', methods=['POST'])
def register():
    data = request.get_json()
    if not data or not data.get('email') or not data.get('password') or not data.get('full_name'):
        return jsonify({'error': 'email, password, and full_name are required'}), 400

    # Validate before anything else touches the database. `full_name` is
    # rendered on the public bio page, in outreach emails and in the admin
    # console, so an unchecked name is a content-injection surface with a
    # distribution channel attached — which is how a signup once landed
    # advertising a betting site in its name field.
    #
    # The validators return the cleaned value, so what is stored is exactly
    # what was checked.
    from utils.validators import ValidationError, validate_email, validate_full_name
    try:
        full_name = validate_full_name(data['full_name'])
        email = validate_email(data['email'])
    except ValidationError as exc:
        return jsonify({'error': str(exc)}), 400

    from utils.validators import password_problem
    _pw_err = password_problem(data.get('password'))
    if _pw_err:
        return jsonify({'error': _pw_err}), 400
    from utils import rate_limit as _rl
    if _rl.hit('register:' + _rl.client_ip(), 10, 3600):
        return jsonify({'error': 'Too many sign-ups from here. Please try again later.'}), 429

    # Scripted sign-ups (test suites, bots, agents): timestamp addresses,
    # one name or address template repeated (services/signup_guard.py).
    from app.services import signup_guard as _sg
    try:
        _sg.check(full_name, email, _rl.client_ip())
    except _sg.SignupDeclined as exc:
        return jsonify({'error': str(exc)}), 403

    if User.query.filter_by(email=email).first():
        return jsonify({'error': 'Email already registered'}), 409

    pw_hash = bcrypt.generate_password_hash(
        data['password'], rounds=current_app.config['BCRYPT_LOG_ROUNDS']
    ).decode('utf-8')

    verify_token = secrets.token_urlsafe(32)
    user = User(
        id=generate_id(),
        email=email,
        password_hash=pw_hash,
        full_name=full_name,
        email_verified=False,
        email_verify_token=verify_token,
        email_verify_token_expires=datetime.utcnow() + timedelta(hours=24),
    )
    db.session.add(user)
    db.session.flush()  # write user row before audit_log FK reference
    AuditLog.log('user_registered', user_id=user.id, resource_id=user.id)

    # Referral attribution — check session for referral code
    from flask import session
    ref_code = session.pop('referral_code', None) or data.get('referral_code')
    ref_clicked_at = session.pop('referral_clicked_at', None)
    if ref_code:
        try:
            from app.models.partner import ReferralPartner, ReferralSignup
            partner = ReferralPartner.query.filter_by(
                referral_code=ref_code, status=ReferralPartner.STATUS_ACTIVE,
            ).first()
            if partner:
                clicked_at = datetime.fromisoformat(ref_clicked_at) if ref_clicked_at else datetime.utcnow()
                signup = ReferralSignup(
                    id=generate_id(),
                    partner_id=partner.id,
                    referred_user_id=user.id,
                    referral_code=ref_code,
                    clicked_at=clicked_at,
                    registered_at=datetime.utcnow(),
                )
                db.session.add(signup)
        except Exception:
            pass  # referral attribution failure must never block registration

    # Contact invites from /contacts: this person was invited, now they've joined.
    from app.services import contact_invite_service as _cis
    _cis.mark_joined(user, session.pop(_cis.SESSION_KEY, None))

    # SIM-PRD-ORG-001: email-domain auto-join. If this address matches an org's
    # registered domain, link the new user into that org's population so they
    # can draw from its credit pool. Failure must never block registration.
    try:
        from app.services import org_service
        org = org_service.org_for_email_domain(user.email)
        if org:
            org_service.link_member(org, user.id, user.email, user.full_name,
                                    join_source='domain')
    except Exception:
        pass

    db.session.commit()

    try:
        from app.models.user_event import UserEvent as _UE
        _UE.track(user.id, _UE.SIGNUP, ip_address=request.remote_addr)
    except Exception:
        pass

    # Build verify URL while request context is active (url_for needs it).
    from flask import url_for as _url_for
    _verify_url = _url_for('auth.verify_email', token=verify_token, _external=True)

    # Send in a background thread — SMTP on shared hosting blocks long enough
    # for Passenger to kill the worker before the response is sent.
    import threading
    _app = current_app._get_current_object()
    _email, _name = user.email, user.full_name

    def _send():
        with _app.app_context():
            try:
                from app.services.email_service import send_verification_email
                send_verification_email(_email, _name, _verify_url)
            except Exception as e:
                import logging
                logging.getLogger(__name__).error('send_verification_email failed: %s', e, exc_info=True)
            try:
                from app.services.email_service import send_bcc_signup_notification
                send_bcc_signup_notification(_email, _name)
            except Exception as e:
                import logging
                logging.getLogger(__name__).error('send_bcc_signup_notification failed: %s', e, exc_info=True)

    threading.Thread(target=_send, daemon=True).start()

    return jsonify({
        'message': 'Registration successful. Check your email to verify your account.',
        'user_id': user.id,
    }), 201


@auth_bp.route('/verify/<token>', methods=['GET'])
def verify_email(token):
    from flask import render_template
    user = User.query.filter_by(email_verify_token=token).first()
    if not user:
        return render_template('auth/verify_email.html', status='invalid'), 400
    if user.email_verify_token_expires and user.email_verify_token_expires < datetime.utcnow():
        return render_template('auth/verify_email.html', status='expired', user_email=user.email), 400
    user.email_verified = True
    user.email_verify_token = None
    user.email_verify_token_expires = None
    db.session.commit()
    try:
        from app.models.user_event import UserEvent as _UE
        _UE.track(user.id, _UE.EMAIL_VERIFIED)
    except Exception:
        pass
    return render_template('auth/verify_email.html', status='success')


@auth_bp.route('/verify/resend', methods=['POST'])
def resend_verification():
    """Resend a verification email (needed when old token has expired)."""
    from utils import rate_limit as _rl
    if _rl.hit('resend:ip:' + _rl.client_ip(), 10, 3600):
        return jsonify({'message': 'If that email is registered and unverified, a new link has been sent'}), 200
    data = request.get_json()
    if not data or not data.get('email'):
        return jsonify({'error': 'email is required'}), 400
    user = User.query.filter_by(email=data['email'].lower()).first()
    if user and not user.email_verified:
        token = secrets.token_urlsafe(32)
        user.email_verify_token = token
        user.email_verify_token_expires = datetime.utcnow() + timedelta(hours=24)
        db.session.commit()
        try:
            from flask import url_for as _url_for
            from app.services.email_service import send_verification_email
            _verify_url = _url_for('auth.verify_email', token=token, _external=True)
            send_verification_email(user.email, user.full_name, _verify_url)
        except Exception:
            pass
    # Always 200 to avoid email enumeration
    return jsonify({'message': 'If that email is registered and unverified, a new link has been sent'}), 200


@auth_bp.route('/login', methods=['POST'])
def login():
    data = request.get_json()
    if not data or not data.get('email') or not data.get('password'):
        return jsonify({'error': 'email and password are required'}), 400

    from utils import rate_limit as _rl
    _email_key = str(data.get('email') or '').strip().lower()[:255]
    if _rl.hit('login:ip:' + _rl.client_ip(), 30, 900) or _rl.hit('login:em:' + _email_key, 10, 900):
        return jsonify({'error': 'Too many sign-in attempts. Wait 15 minutes and try again.'}), 429

    user = User.query.filter_by(email=data['email'].lower()).first()
    if not user or not user.password_hash:
        return jsonify({'error': 'Invalid email or password'}), 401
    if not bcrypt.check_password_hash(user.password_hash, data['password']):
        return jsonify({'error': 'Invalid email or password'}), 401
    if not user.email_verified:
        return jsonify({'error': 'Please verify your email before logging in'}), 403

    login_user(user, remember=True)
    token, jti = _make_jwt(user.id)
    _create_session(user.id, jti)
    user.last_login_at = datetime.utcnow()
    user.retention_warned_at = None  # reset warning on sign-in (FR-TOS-13)
    AuditLog.log('user_login', user_id=user.id)
    db.session.commit()
    try:
        from app.models.user_event import UserEvent as _UE
        _UE.track(user.id, _UE.LOGIN, ip_address=request.remote_addr)
    except Exception:
        pass

    needs_onboarding = user.onboarding_completed_at is None
    return jsonify({
        'token': token,
        'user': {
            'id': user.id,
            'email': user.email,
            'full_name': user.full_name,
            'is_admin': user.is_admin,
            'simulation_count': user.simulation_count,
            'total_spend_cents': user.total_spend,
            'needs_onboarding': needs_onboarding,
            'onboarding_step': user.onboarding_step or 1,
        },
    }), 200


@auth_bp.route('/logout', methods=['POST'])
@login_required
def logout():
    AuditLog.log('user_logout', user_id=current_user.id)
    db.session.commit()
    logout_user()
    return jsonify({'message': 'Logged out successfully'}), 200


MIN_PASSWORD_LENGTH = 8


def find_reset_user(token):
    """The active user holding this unexpired reset token, or None."""
    if not token:
        return None
    user = User.query.filter_by(password_reset_token=token).first()
    if (not user or user.deleted_at or not user.password_reset_expires
            or user.password_reset_expires < datetime.utcnow()):
        return None
    return user


@auth_bp.route('/reset-password', methods=['POST'])
def reset_password_request():
    data = request.get_json(silent=True)
    email = ((data or {}).get('email') or '').strip().lower()
    if not email:
        return jsonify({'error': 'email is required'}), 400

    from utils import rate_limit as _rl
    if _rl.hit('reset:ip:' + _rl.client_ip(), 10, 3600) or _rl.hit('reset:em:' + email[:255], 3, 3600):
        return jsonify({'message': 'If that email is registered, a reset link has been sent'}), 200

    user = User.query.filter_by(email=email).first()
    # Deactivated accounts get no link; the response is identical either way.
    if user and not user.deleted_at:
        token = secrets.token_urlsafe(32)
        user.password_reset_token = token
        user.password_reset_expires = datetime.utcnow() + timedelta(hours=24)
        db.session.commit()
        try:
            from app.services.email_service import send_password_reset_email
            send_password_reset_email(user.email, user.full_name, token)
        except Exception:
            current_app.logger.exception('Password reset email failed for user %s', user.id)

    # Always return 200 to prevent email enumeration
    return jsonify({'message': 'If that email is registered, a reset link has been sent'}), 200


@auth_bp.route('/reset-password/<token>', methods=['GET'])
def reset_password_link(token):
    """Reset emails sent before the page existed link here. A browser opening
    that link sends GET to this POST-only API, which answered 405 Method Not
    Allowed — so forward it to the page that collects the new password."""
    return redirect(url_for('pages.reset_password_page', token=token))


@auth_bp.route('/reset-password/<token>', methods=['POST'])
def reset_password_confirm(token):
    data = request.get_json(silent=True)
    password = (data or {}).get('password') or ''
    if not password:
        return jsonify({'error': 'New password is required'}), 400
    if len(password) < MIN_PASSWORD_LENGTH:
        return jsonify({'error': 'Password must be at least %d characters' % MIN_PASSWORD_LENGTH}), 400

    from utils.validators import password_problem
    _pw_err = password_problem(password)
    if _pw_err:
        return jsonify({'error': _pw_err}), 400

    user = find_reset_user(token)
    if not user:
        return jsonify({'error': 'This reset link is invalid or has expired. Request a new one.'}), 400
    # A reset signs out every existing session (the reason for a reset is
    # often that someone else has the password).
    from app.models.profile import UserSession
    UserSession.query.filter_by(user_id=user.id, revoked_at=None).update(
        {'revoked_at': datetime.utcnow()}, synchronize_session=False)

    user.password_hash = bcrypt.generate_password_hash(
        password, rounds=current_app.config['BCRYPT_LOG_ROUNDS']
    ).decode('utf-8')
    user.password_reset_token = None
    user.password_reset_expires = None
    # Following the emailed link proves the user controls the address, so an
    # unverified account isn't left locked out of sign-in after a reset.
    user.email_verified = True
    AuditLog.log('user_password_reset', user_id=user.id)
    db.session.commit()
    return jsonify({'message': 'Password reset successfully'}), 200


@auth_bp.route('/google', methods=['GET'])
def google_oauth_start():
    """Redirect browser to Google's OAuth consent screen."""
    import urllib.parse
    state = secrets.token_urlsafe(16)
    from flask import session
    session['google_oauth_state'] = state
    params = {
        'client_id': current_app.config['GOOGLE_CLIENT_ID'],
        'redirect_uri': current_app.config['GOOGLE_REDIRECT_URI'],
        'response_type': 'code',
        'scope': 'openid email profile',
        'state': state,
        'access_type': 'online',
        'prompt': 'select_account',
    }
    auth_url = 'https://accounts.google.com/o/oauth2/v2/auth?' + urllib.parse.urlencode(params)
    return jsonify({'auth_url': auth_url}), 200


@auth_bp.route('/google/callback', methods=['GET'])
def google_oauth_callback():
    """Exchange Google code for tokens, then log in or register the user."""
    import requests as http
    from flask import session, redirect, url_for

    error = request.args.get('error')
    if error:
        return jsonify({'error': f'Google OAuth error: {error}'}), 400

    code = request.args.get('code')
    state = request.args.get('state')
    if not code:
        return jsonify({'error': 'No authorization code received'}), 400
    if state != session.pop('google_oauth_state', None):
        return jsonify({'error': 'Invalid OAuth state'}), 400

    # Exchange code for tokens
    try:
        token_resp = http.post('https://oauth2.googleapis.com/token', data={
            'code': code,
            'client_id': current_app.config['GOOGLE_CLIENT_ID'],
            'client_secret': current_app.config['GOOGLE_CLIENT_SECRET'],
            'redirect_uri': current_app.config['GOOGLE_REDIRECT_URI'],
            'grant_type': 'authorization_code',
        }, timeout=10)
        token_resp.raise_for_status()
        access_token = token_resp.json().get('access_token')
    except Exception as e:
        return jsonify({'error': f'Token exchange failed: {str(e)}'}), 500

    # Fetch user profile
    try:
        profile_resp = http.get(
            'https://www.googleapis.com/oauth2/v3/userinfo',
            headers={'Authorization': f'Bearer {access_token}'},
            timeout=10,
        )
        profile_resp.raise_for_status()
        profile = profile_resp.json()
    except Exception as e:
        return jsonify({'error': f'Failed to fetch Google profile: {str(e)}'}), 500

    google_id = profile.get('sub')
    email = profile.get('email', '').lower()
    full_name = profile.get('name', email)

    if not google_id or not email:
        return jsonify({'error': 'Incomplete profile from Google'}), 400
    if profile.get('email_verified') is not True:
        return jsonify({'error': 'Google has not verified this email address.'}), 400

    # Find existing account by google_id or email
    user = User.query.filter_by(google_id=google_id).first()
    if not user:
        user = User.query.filter_by(email=email).first()
        if user:
            if not user.email_verified:
                # Someone registered this address with a password but never
                # proved they own it. The Google sign-in proves the real owner,
                # so that password (and any pending tokens) must not survive:
                # otherwise whoever registered first keeps a way in.
                user.password_hash = None
                for _attr in ('email_verify_token', 'email_verify_token_expires', 'password_reset_token',
                              'password_reset_expires', 'pending_email', 'pending_email_token',
                              'pending_email_token_expires', 'recovery_token', 'recovery_token_expires'):
                    if hasattr(user, _attr):
                        setattr(user, _attr, None)
                AuditLog.log('google_link_cleared_unverified_password', user_id=user.id)
            user.google_id = google_id
            user.email_verified = True  # Google-authenticated = verified
        else:
            user = User(
                id=generate_id(),
                email=email,
                full_name=full_name,
                google_id=google_id,
                email_verified=True,  # Google-authenticated = verified
            )
            db.session.add(user)
            db.session.flush()  # write user row before audit_log FK reference
            AuditLog.log('user_registered', user_id=user.id, resource_id=user.id)
            from flask import session as _session
            from app.services import contact_invite_service as _cis
            _cis.mark_joined(user, _session.pop(_cis.SESSION_KEY, None))

    login_user(user, remember=True)
    _, jti = _make_jwt(user.id)
    _create_session(user.id, jti)
    AuditLog.log('user_login_google', user_id=user.id)
    db.session.commit()

    return redirect(url_for('pages.dashboard'))
