-- Referral partner payouts through Stripe Connect Express
-- (services/partner_payout_service.py). Run once on deploy, after 081.
ALTER TABLE referral_partners ADD COLUMN payouts_enabled TINYINT(1) NOT NULL DEFAULT 0;
