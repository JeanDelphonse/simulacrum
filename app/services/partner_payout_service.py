"""Referral partner payouts through Stripe Connect (Express accounts).

A partner sets up payouts once: SimiSI creates an Express connected account
and sends the partner to Stripe's hosted onboarding, where Stripe collects the
identity and bank details (SimiSI never sees them). Stripe reports back through
the return URL and the Connect webhook (account.updated); payouts_enabled
mirrors the account's state.

Paying out stays an admin action. pay_out() moves the partner's pending
commissions to their connected account with one Stripe transfer from the
platform balance; Stripe then pays the partner's bank on the account's own
schedule. Commissions are marked paid only after the transfer succeeds, a
payout already in flight blocks a second one, and the transfer carries an
idempotency key so a retried request can't pay twice.

Requires Connect to be enabled on the platform's Stripe account.
"""
from __future__ import annotations

import logging
from datetime import datetime

from flask import current_app

from app.extensions import db

logger = logging.getLogger(__name__)


class PayoutError(Exception):
    """A user-facing reason a payout or setup step can't go ahead."""


def _stripe():
    import stripe
    stripe.api_key = current_app.config['STRIPE_SECRET_KEY']
    return stripe


def _threshold() -> float:
    from app.models.platform_settings import PlatformSetting
    try:
        return float(PlatformSetting.get('min_payout_threshold', '25.00'))
    except (TypeError, ValueError):
        return 25.0


def _ready(account) -> bool:
    caps = account.get('capabilities') or {}
    return bool(account.get('payouts_enabled')) and caps.get('transfers') == 'active'


def onboarding_url(partner, return_url: str, refresh_url: str) -> str:
    """Create the partner's Express account if needed; return a one-time
    Stripe onboarding link."""
    stripe = _stripe()
    try:
        if not partner.stripe_connect_id:
            profile = {'name': (partner.business_name or partner.full_name)[:100]}
            if partner.website_url and partner.website_url.startswith(('http://', 'https://')):
                profile['url'] = partner.website_url[:200]
            acct = stripe.Account.create(
                type='express',
                email=partner.email,
                capabilities={'transfers': {'requested': True}},
                business_profile=profile,
                metadata={'simisi_partner_id': partner.id},
            )
            partner.stripe_connect_id = acct['id']
            partner.payouts_enabled = False
            db.session.commit()
        link = stripe.AccountLink.create(account=partner.stripe_connect_id, type='account_onboarding',
                                         return_url=return_url, refresh_url=refresh_url)
        return link['url']
    except PayoutError:
        raise
    except Exception as exc:
        db.session.rollback()
        logger.error('partner %s: payout onboarding failed: %s', partner.id, exc)
        raise PayoutError('Payout setup is unavailable right now. Please try again shortly.')


def refresh(partner) -> bool:
    """Re-read the connected account from Stripe; returns payouts_enabled."""
    if not partner.stripe_connect_id:
        return False
    try:
        acct = _stripe().Account.retrieve(partner.stripe_connect_id)
    except Exception as exc:
        logger.warning('partner %s: account refresh failed: %s', partner.id, exc)
        return bool(partner.payouts_enabled)
    ready = _ready(acct)
    if bool(partner.payouts_enabled) != ready:
        partner.payouts_enabled = ready
        db.session.commit()
    return ready


def sync_account(account: dict) -> bool:
    """Connect webhook account.updated: update the matching partner, if any."""
    from app.models.partner import ReferralPartner
    acct_id = (account or {}).get('id')
    if not acct_id:
        return False
    partner = ReferralPartner.query.filter_by(stripe_connect_id=acct_id).first()
    if not partner:
        return False
    partner.payouts_enabled = _ready(account)
    db.session.commit()
    return True


def dashboard_url(partner) -> str:
    """A login link to the partner's Stripe Express dashboard."""
    if not partner.stripe_connect_id:
        raise PayoutError('Set up payouts first.')
    try:
        return _stripe().Account.create_login_link(partner.stripe_connect_id)['url']
    except Exception as exc:
        logger.warning('partner %s: login link failed: %s', partner.id, exc)
        raise PayoutError('Stripe is unavailable right now. Please try again shortly.')


def pay_out(partner, admin_id: str | None = None):
    """Transfer every pending commission to the partner. Returns the payout."""
    from app.models.audit_log import AuditLog
    from app.models.partner import Commission, PartnerPayout
    from utils.id_gen import generate_id

    if not partner.stripe_connect_id:
        raise PayoutError('This partner has not set up payouts yet.')
    if not refresh(partner):
        raise PayoutError('This partner\'s Stripe account is not ready for payouts yet.')
    if PartnerPayout.query.filter_by(partner_id=partner.id, status=PartnerPayout.STATUS_PROCESSING).first():
        raise PayoutError('A payout for this partner is already in progress.')

    pending = Commission.query.filter_by(partner_id=partner.id, status=Commission.STATUS_PENDING).all()
    if not pending:
        raise PayoutError('No pending commissions.')
    total = round(sum(float(c.commission_amount) for c in pending), 2)
    if total < _threshold():
        raise PayoutError('Pending commissions are below the minimum payout.')

    payout = PartnerPayout(id=generate_id(), partner_id=partner.id, payout_amount=total,
                           status=PartnerPayout.STATUS_PROCESSING)
    payout.commission_ids = [c.id for c in pending]
    db.session.add(payout)
    db.session.commit()                 # the in-flight marker, before any money moves

    try:
        transfer = _stripe().Transfer.create(
            amount=int(round(total * 100)), currency='usd', destination=partner.stripe_connect_id,
            transfer_group='partner_payout_%s' % payout.id,
            metadata={'simisi_partner_id': partner.id, 'simisi_payout_id': payout.id},
            idempotency_key='simisi-partner-payout-%s' % payout.id,
        )
    except Exception as exc:
        payout.status = PartnerPayout.STATUS_FAILED
        payout.completed_at = datetime.utcnow()
        AuditLog.log('partner_payout_failed', user_id=admin_id, resource_id=partner.id,
                     metadata={'payout_id': payout.id, 'amount': total, 'error': str(exc)[:300]})
        db.session.commit()
        logger.error('partner %s: transfer failed: %s', partner.id, exc)
        raise PayoutError('Stripe refused the transfer: %s' % (getattr(exc, 'user_message', None) or str(exc))[:200])

    now = datetime.utcnow()
    payout.stripe_payout_id = transfer['id']
    payout.status = PartnerPayout.STATUS_COMPLETED
    payout.completed_at = now
    for c in pending:
        c.status = Commission.STATUS_PAID
        c.paid_at = now
        c.stripe_transfer_id = transfer['id']
    AuditLog.log('partner_payout_sent', user_id=admin_id, resource_id=partner.id,
                 metadata={'payout_id': payout.id, 'amount': total, 'transfer': transfer['id'],
                           'commission_count': len(pending)})
    db.session.commit()
    return payout


# ── linking applications to accounts ────────────────────────────────────────

def link_orphan_applications(user) -> int:
    """Attach applications sent while signed out (user_id NULL) to this
    account when the email matches and the account's email is verified.
    An already-approved application also makes the account a partner."""
    from app.models.partner import ReferralPartner
    if not user or not getattr(user, 'email', None) or not getattr(user, 'email_verified', False):
        return 0
    email = user.email.strip().lower()
    rows = ReferralPartner.query.filter(ReferralPartner.user_id.is_(None),
                                        db.func.lower(ReferralPartner.email) == email).all()
    for p in rows:
        p.user_id = user.id
        if p.status == ReferralPartner.STATUS_ACTIVE:
            user.is_partner = True
    if rows:
        db.session.commit()
    return len(rows)
