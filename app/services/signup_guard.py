"""Decline sign-ups that look scripted (test suites, bots, AI agents).

Domain blocklists can't keep up: the same tester switched from Mailosaur to
euploading.com within a day. These rules look at the shape of a sign-up
instead, and only decline on high-precision signals:

  timestamp_address  the email's local part carries a current Unix timestamp
                     (10-digit seconds or 13-digit milliseconds), e.g.
                     recheck1796176811437@... A script made that, not a person.
  repeated_name      the same full name already signed up 2+ times in 24 hours
                     (a script reusing its fixture, e.g. "Riley Recheck").
  repeated_pattern   the same address template (letters before the digits, same
                     domain) already signed up 2+ times in 24 hours on a domain
                     that isn't a large mail provider (recheck…@euploading.com).

A burst of sign-ups from one domain is only logged (domain_burst): a company
inviting a cohort produces exactly that legitimately.

Declines are logged to audit_logs as 'signup_declined' (rule, email domain,
hashed IP; never the full address). Settings (platform_settings):
  signup_guard_enabled          'true' (default) | 'false'
  signup_guard_name_limit       prior sign-ups with one name per 24h (default 2)
  signup_guard_pattern_limit    prior sign-ups per template per 24h (default 2)
  signup_guard_domain_burst     sign-ups per domain per hour to log (default 8)
"""
from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

# Large providers: many unrelated people share them, so a template or a burst
# there means nothing on its own.
MAJOR_PROVIDERS = frozenset((
    'gmail.com', 'googlemail.com', 'outlook.com', 'hotmail.com', 'live.com', 'msn.com',
    'yahoo.com', 'ymail.com', 'icloud.com', 'me.com', 'mac.com', 'aol.com', 'proton.me',
    'protonmail.com', 'gmx.com', 'gmx.net', 'zoho.com', 'yandex.com', 'mail.com', 'fastmail.com',
    'hey.com', 'comcast.net', 'att.net', 'verizon.net', 'sbcglobal.net',
))

DECLINE_MESSAGE = ("We couldn't create your account right now. If you're signing up for "
                   "yourself, email simi@simisi.io and we'll get you set up.")

_DIGITS = re.compile(r'\d+')


class SignupDeclined(Exception):
    """A sign-up the guard refused. str() is safe to show the visitor."""

    def __init__(self, rule: str):
        super().__init__(DECLINE_MESSAGE)
        self.rule = rule


def _setting(key: str, default):
    try:
        from app.models.platform_settings import PlatformSetting
        raw = PlatformSetting.get(key)
    except Exception:
        return default
    if raw in (None, ''):
        return default
    if isinstance(default, bool):
        return str(raw).strip().lower() not in ('false', '0', 'off', 'no')
    try:
        return max(1, int(raw))         # a limit of 0 would decline every sign-up
    except (TypeError, ValueError):
        return default


def has_timestamp(local: str, now: datetime | None = None) -> bool:
    """True if a digit run in the local part is a current Unix timestamp:
    10 digits in seconds or 13 in milliseconds, within the last year (or a
    day ahead). Phone numbers and birth years don't fit that window."""
    now = now or datetime.utcnow()
    lo = (now - timedelta(days=366) - datetime(1970, 1, 1)).total_seconds()
    hi = (now + timedelta(days=1) - datetime(1970, 1, 1)).total_seconds()
    for run in _DIGITS.findall(local or ''):
        if len(run) == 13 and lo <= int(run) / 1000.0 <= hi:
            return True
        if len(run) == 10 and lo <= int(run) <= hi:
            return True
    return False


def template_of(local: str) -> str:
    """The address with its digits removed: recheck1796176811437 -> recheck."""
    return _DIGITS.sub('', local or '').strip('._-+').lower()


def _ip_hash(ip: str) -> str:
    return hashlib.sha256(('signup-guard:' + (ip or '')).encode()).hexdigest()[:16]


def _log(action: str, rule: str, domain: str, ip: str, extra: dict | None = None) -> None:
    try:
        from app.extensions import db
        from app.models.audit_log import AuditLog
        meta = {'rule': rule, 'email_domain': domain, 'ip_hash': _ip_hash(ip)}
        meta.update(extra or {})
        AuditLog.log(action, metadata=meta)
        db.session.commit()
    except Exception:
        logger.warning('signup guard: could not log %s', action, exc_info=True)


def check(full_name: str, email: str, ip: str = '') -> None:
    """Raise SignupDeclined for a scripted-looking sign-up; otherwise return.
    Call after the name and email have been validated and normalised."""
    if not _setting('signup_guard_enabled', True):
        return
    from app.models.user import User
    local, _, domain = (email or '').lower().partition('@')
    now = datetime.utcnow()
    day_ago, hour_ago = now - timedelta(hours=24), now - timedelta(hours=1)

    rule = None
    if has_timestamp(local, now):
        rule = 'timestamp_address'
    if not rule and full_name:
        same_name = User.query.filter(User.created_at >= day_ago,
                                      User.full_name.ilike(full_name.strip())).count()
        if same_name >= _setting('signup_guard_name_limit', 2):
            rule = 'repeated_name'
    if not rule and domain not in MAJOR_PROVIDERS:
        tpl = template_of(local)
        if tpl and tpl != local.strip('._-+'):           # the address varies only by digits
            recent = User.query.filter(User.created_at >= day_ago,
                                       User.email.like('%@' + domain)).with_entities(User.email).all()
            same_tpl = sum(1 for (e,) in recent if template_of(e.split('@')[0]) == tpl)
            if same_tpl >= _setting('signup_guard_pattern_limit', 2):
                rule = 'repeated_pattern'
    if rule:
        _log('signup_declined', rule, domain, ip)
        logger.info('signup declined: %s (%s)', rule, domain)
        raise SignupDeclined(rule)

    if domain not in MAJOR_PROVIDERS:
        burst = User.query.filter(User.created_at >= hour_ago, User.email.like('%@' + domain)).count()
        if burst + 1 >= _setting('signup_guard_domain_burst', 8):
            _log('signup_domain_burst', 'domain_burst', domain, ip, {'signups_last_hour': burst + 1})


def recent_declines(limit: int = 100) -> list:
    """Latest declined sign-ups, newest first, for the admin view."""
    from app.models.audit_log import AuditLog
    rows = AuditLog.query.filter(AuditLog.action.in_(('signup_declined', 'signup_domain_burst'))) \
        .order_by(AuditLog.created_at.desc()).limit(limit).all()
    out = []
    for r in rows:
        meta = getattr(r, 'extra', None) or {}
        out.append({'at': r.created_at, 'action': r.action, 'rule': meta.get('rule'),
                    'email_domain': meta.get('email_domain'), 'ip_hash': meta.get('ip_hash'),
                    'signups_last_hour': meta.get('signups_last_hour')})
    return out
