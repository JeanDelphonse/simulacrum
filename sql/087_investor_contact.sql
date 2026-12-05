-- Founder Track: direct contact for an investor directory entry (Dec 4, 2026).
-- Run once on deploy, after 086.
--
-- Admins can record the investor's direct contact on Admin -> Founder Track ->
-- Investors (inline "Add contact", or the CSV columns contact_name,
-- contact_email, contact_phone). Admin-only: not copied to founders' target
-- lists or shown outside the admin page.

ALTER TABLE investor_profile
    ADD COLUMN contact_name VARCHAR(200) NULL COMMENT 'direct contact, admin-only (sql/087)',
    ADD COLUMN contact_email VARCHAR(255) NULL COMMENT 'direct contact, admin-only (sql/087)',
    ADD COLUMN contact_phone VARCHAR(40) NULL COMMENT 'direct contact, admin-only (sql/087)';
