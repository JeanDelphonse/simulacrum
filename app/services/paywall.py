"""Paywall switches (Admin -> Paywalls).

Two platform settings, on by default:

  paywall_members   Members pay for simulations (1), prospect tier upgrades (2)
                    and voice training (3). Off: all three cost nothing.
  paywall_founder   Founders pay the Founder Track fee (4) and the concierge
                    consultation fee (6). Off: every owned venture counts as
                    paid and concierge cases are accepted without payment.

Investor access (5) and employer billing (7, 8) are not covered: they stay
paid whatever these switches say. Reads fail toward charging (on), so a
settings outage never gives paid features away.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

MEMBERS = 'paywall_members'
FOUNDER = 'paywall_founder'
KEYS = (MEMBERS, FOUNDER)


def _on(key: str) -> bool:
    try:
        from app.models.platform_settings import PlatformSetting
        return (PlatformSetting.get(key) or 'on') != 'off'
    except Exception as exc:
        logger.error('paywall setting %s unreadable, charging as usual: %s', key, exc)
        return True


def members_on() -> bool:
    return _on(MEMBERS)


def founder_on() -> bool:
    return _on(FOUNDER)


def state() -> dict:
    return {MEMBERS: members_on(), FOUNDER: founder_on()}


def set_switch(key: str, on: bool, admin_id: str = None) -> None:
    """Turn a paywall on or off. Audited. Commits."""
    from app.extensions import db
    from app.models.audit_log import AuditLog
    from app.models.platform_settings import PlatformSetting
    if key not in KEYS:
        raise ValueError('Unknown paywall.')
    before = _on(key)
    PlatformSetting.set(key, 'on' if on else 'off', updated_by=admin_id)
    AuditLog.log('paywall_switched', user_id=admin_id, metadata={'paywall': key, 'from': before, 'to': bool(on)})
    db.session.commit()
