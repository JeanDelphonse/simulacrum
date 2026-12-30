"""Founder Track switches (FOUNDER_PLAN.md section 2).

The gate copies guide_service.mode()/is_enabled(): a FeatureFlag row holds the
global mode (off | allowlist | on) and UserFeatureOverride rows allow or block
single members. Admins pass unless the mode is off. Every read fails closed.

Keys:
  founder_track     the whole track. Default off: every founder route 404s.
  founder_pitch     the spoken pitch. Default on (matters only when the track is on).
  founder_investor  Phase 3. Default off. Refuses to leave off until an admin has
                    recorded the counsel sign-off date (fnd_counsel_signoff_at).
  founder_concierge Admin permission for concierge onboarding (/admin/ventures).
                    Unlike the others it is a strict per-admin allowlist: only
                    admins with an 'allowed' override pass, never members, and
                    the mode is off or allowlist (never on). Independent of
                    founder_track, so ventures can be onboarded before launch.
  founder_startup_v2 The redesigned /startup/<slug> page (sql/089). Default off:
                    the page renders exactly as before. A page uses the new
                    layout while the switch is on, or (allowlist) when one of
                    its venture's active members is enabled. See page_v2().
"""
from __future__ import annotations

import logging
from datetime import datetime

logger = logging.getLogger(__name__)

TRACK = 'founder_track'
PITCH = 'founder_pitch'
INVESTOR = 'founder_investor'
CONCIERGE = 'founder_concierge'
STARTUP_V2 = 'founder_startup_v2'

DEFAULT_MODES = {TRACK: 'off', PITCH: 'on', INVESTOR: 'off', CONCIERGE: 'allowlist', STARTUP_V2: 'off'}
MODES = ('off', 'allowlist', 'on')
STATES = ('follow_global', 'allowed', 'blocked')


class FounderError(Exception):
    pass


def _check_key(key: str) -> None:
    if key not in DEFAULT_MODES:
        raise FounderError('Unknown Founder Track switch: %s' % key)


def _request_modes():
    """Per-request {key: mode}: the nav, the dashboard and the gates read the
    same switch several times per page. Outside a request nothing is cached."""
    try:
        from flask import has_request_context, request
        if not has_request_context():
            return None
        cache = getattr(request, '_founder_modes', None)
        if cache is None:
            cache = {}
            setattr(request, '_founder_modes', cache)
        return cache
    except Exception:
        return None


def mode(key: str = TRACK) -> str:
    """off | allowlist | on. Fails closed (off) when the flag can't be read."""
    _check_key(key)
    cache = _request_modes()
    if cache is not None and key in cache:
        return cache[key]
    try:
        from app.models.mail_crm import FeatureFlag
        row = FeatureFlag.query.filter_by(feature_key=key).first()
        value = row.mode if row and row.mode in MODES else DEFAULT_MODES[key]
        if cache is not None:
            cache[key] = value
        return value
    except Exception as exc:
        logger.error('founder gate %s unreadable, treating as off: %s', key, exc)
        return 'off'


def is_enabled(user, key: str = TRACK) -> bool:
    """True when this user may use the feature. Sub-switches (pitch, investor)
    also need the track itself to be enabled for the user."""
    if user is None or not getattr(user, 'is_authenticated', False):
        return False
    if key == CONCIERGE:
        return _concierge_allowed(user)
    try:
        if key != TRACK and not is_enabled(user, TRACK):
            return False
        m = mode(key)
        if m == 'off':
            return False
        if key == INVESTOR:
            from app.services import founder_config
            if not founder_config.counsel_signed_off():
                return False
        if getattr(user, 'is_admin', False):
            return True
        from app.models.mail_crm import UserFeatureOverride
        row = UserFeatureOverride.query.filter_by(user_id=user.id, feature_key=key).first()
        state = row.state if row else 'follow_global'
        if state == 'blocked':
            return False
        return m == 'on' or state == 'allowed'
    except Exception as exc:
        logger.error('founder gate %s failed closed for %s: %s', key, getattr(user, 'id', '?'), exc)
        return False


def _concierge_allowed(user) -> bool:
    """An admin with an explicit 'allowed' override, while the mode isn't off."""
    try:
        if not getattr(user, 'is_admin', False) or mode(CONCIERGE) == 'off':
            return False
        from app.models.mail_crm import UserFeatureOverride
        row = UserFeatureOverride.query.filter_by(user_id=user.id, feature_key=CONCIERGE).first()
        return bool(row is not None and row.state == 'allowed')
    except Exception as exc:
        logger.error('concierge permission failed closed for %s: %s', getattr(user, 'id', '?'), exc)
        return False


def page_v2(page) -> bool:
    """Whether this startup page renders the redesign. Page-level, so every
    visitor of a page sees the same layout: on = every page; allowlist = pages
    whose venture has an active member enabled for founder_startup_v2 (admins
    pass); off = none. Fails closed."""
    try:
        m = mode(STARTUP_V2)
        if m == 'off' or page is None:
            return False
        if m == 'on':
            return True
        from app.models.founder import VentureMember
        from app.models.user import User
        for row in VentureMember.query.filter_by(venture_id=page.venture_id, status='active').all():
            u = User.query.get(row.user_id) if row.user_id else None
            if u is not None and _v2_user(u):
                return True
        return False
    except Exception as exc:
        logger.error('startup page v2 switch failed closed for %s: %s', getattr(page, 'id', '?'), exc)
        return False


def _v2_user(user) -> bool:
    """is_enabled() for founder_startup_v2 without the session check (members
    are looked up, not signed in)."""
    if getattr(user, 'is_admin', False):
        return True
    from app.models.mail_crm import UserFeatureOverride
    row = UserFeatureOverride.query.filter_by(user_id=user.id, feature_key=STARTUP_V2).first()
    state = row.state if row else 'follow_global'
    return state != 'blocked' and (mode(STARTUP_V2) == 'on' or state == 'allowed')


def public_pages_enabled() -> bool:
    """Public /startup/<slug> pages render only while the track is not off."""
    return mode(TRACK) != 'off'


def set_mode(key: str, mode: str = None, admin_id: str = None, *, new_mode: str = None) -> None:
    """set_mode(key, mode, admin_id) per FOUNDER_PLAN section 5; new_mode= is
    accepted as an alias."""
    from app.extensions import db
    from app.models.audit_log import AuditLog
    from app.models.mail_crm import FeatureFlag
    _check_key(key)
    new_mode = mode if mode is not None else new_mode
    if new_mode not in MODES:
        raise FounderError('Unknown mode.')
    if key == CONCIERGE and new_mode == 'on':
        raise FounderError('Concierge onboarding is a per-admin permission: choose Allowlisted and allow admins by email.')
    if key == INVESTOR and new_mode != 'off':
        from app.services import founder_config
        if not founder_config.counsel_signed_off():
            raise FounderError('Investor connection stays off until the counsel sign-off date is recorded.')
    row = FeatureFlag.query.filter_by(feature_key=key).first()
    if row is None:
        row = FeatureFlag(feature_key=key, mode=new_mode)
        db.session.add(row)
    row.mode, row.updated_by, row.updated_at = new_mode, admin_id, datetime.utcnow()
    AuditLog.log('founder_mode', user_id=admin_id, metadata={'key': key, 'mode': new_mode})
    db.session.commit()
    cache = _request_modes()
    if cache is not None:
        cache.pop(key, None)


def set_user_access(user_ids: list, state: str, admin_id: str, key: str = TRACK) -> int:
    from app.extensions import db
    from app.models.mail_crm import UserFeatureOverride
    _check_key(key)
    if state not in STATES:
        raise FounderError('Unknown state.')
    n = 0
    for uid in dict.fromkeys(user_ids or []):
        row = UserFeatureOverride.query.filter_by(user_id=uid, feature_key=key).first()
        if row is None:
            row = UserFeatureOverride(user_id=uid, feature_key=key)
            db.session.add(row)
        row.state, row.set_by, row.set_at, row.reason = state, admin_id, datetime.utcnow(), 'Founder Track'
        n += 1
    db.session.commit()
    return n
