-- reset_outreach.sql — put one user's contacts back to "never emailed", so the next
-- Cold Email / Consulting Outreach cycle can email them again.
-- Same rules as the admin "Reset outreach" button (app/services/outreach_reset_service.py).
--
-- BEFORE RUNNING
--   1. Back up the database (cPanel > Backup, or phpMyAdmin > Export).
--   2. Set @email (the user) below. To reset ONE contact only, also set @contact_email;
--      leave it NULL to reset all of the user's contacts.
--   3. Run the whole file in one session (phpMyAdmin SQL tab). It prints the user, the
--      counts and the contacts it would reset, then ends with ROLLBACK, so nothing
--      changes. When the preview looks right, change the last line to COMMIT and run
--      the file again.
--
-- WHAT IT CHANGES, for each contact that may still be emailed
--   contacts          pipeline_stage -> 'prospect', last_contacted_at -> NULL, outreach_count -> 0
--   email_logs        action_id -> NULL. The record of what was sent is KEPT (it is the
--                     evidence if someone asks why they were contacted); it just stops
--                     counting as "this agent already emailed them".
--   agent_recipients  the "already targeted by this agent" claims are deleted
--   action_steps      follow-ups still scheduled (or on hold while paused) are cancelled,
--                     so an old campaign's step 2/3 cannot go out after the reset
--   contact_activities  optional, see the commented block near the end
--
-- NEVER TOUCHED: contacts marked do_not_contact, archived contacts, anyone on the email
-- suppression list (unsubscribed, bounced, complained), and every other user's data.

SET @email := 'user@example.com';   -- <<< the user whose contacts to reset
SET @contact_email := NULL;         -- <<< NULL = all their contacts; or 'dana@acme.example' for one

SET @uid := (SELECT id FROM users WHERE LOWER(email) = LOWER(@email));
SELECT @uid AS user_id, (SELECT full_name FROM users WHERE id = @uid) AS name,
       @contact_email AS only_this_contact;
-- Stop here if user_id is NULL (no such email).

-- Helper tables, created before the transaction (CREATE TABLE commits implicitly in MySQL).
DROP TABLE IF EXISTS zz_reset_contacts;
DROP TABLE IF EXISTS zz_reset_protected;
DROP TABLE IF EXISTS zz_reset_sims;
CREATE TABLE zz_reset_contacts (id CHAR(9) PRIMARY KEY, email_key VARCHAR(255));
CREATE TABLE zz_reset_protected (id CHAR(9) PRIMARY KEY, why VARCHAR(40));
CREATE TABLE zz_reset_sims (id CHAR(9) PRIMARY KEY);

INSERT INTO zz_reset_sims (id) SELECT id FROM simulations WHERE user_id = @uid;

INSERT INTO zz_reset_protected (id, why)
SELECT c.id,
       CASE WHEN c.do_not_contact = 1 THEN 'do not contact'
            WHEN c.is_archived = 1 THEN 'archived'
            ELSE 'suppressed (unsubscribed/bounced)' END
FROM contacts c
WHERE c.user_id = @uid
  AND (@contact_email IS NULL OR LOWER(TRIM(c.email)) = LOWER(TRIM(@contact_email)))
  AND (c.do_not_contact = 1 OR c.is_archived = 1
       OR EXISTS (SELECT 1 FROM email_suppressions s WHERE LOWER(s.email) = LOWER(TRIM(c.email))));

INSERT INTO zz_reset_contacts (id, email_key)
SELECT c.id, LOWER(TRIM(c.email))
FROM contacts c
WHERE c.user_id = @uid
  AND (@contact_email IS NULL OR LOWER(TRIM(c.email)) = LOWER(TRIM(@contact_email)))
  AND c.id NOT IN (SELECT id FROM zz_reset_protected);

-- ── Preview ─────────────────────────────────────────────────────────────────
SELECT
  (SELECT COUNT(*) FROM zz_reset_contacts) AS contacts_in_scope,
  (SELECT COUNT(*) FROM contacts c JOIN zz_reset_contacts z ON z.id = c.id
     WHERE c.pipeline_stage <> 'prospect' OR c.last_contacted_at IS NOT NULL OR c.outreach_count > 0)
     AS contacts_to_reset,
  (SELECT COUNT(*) FROM zz_reset_protected) AS contacts_protected_not_touched,
  (SELECT COUNT(*) FROM email_logs e JOIN zz_reset_contacts z ON z.id = e.contact_id
     WHERE e.action_id IS NOT NULL) AS emails_to_detach,
  (SELECT COUNT(*) FROM agent_recipients r
     WHERE r.simulation_id IN (SELECT id FROM zz_reset_sims)
       AND (@contact_email IS NULL
            OR r.contact_id IN (SELECT id FROM zz_reset_contacts)
            OR r.recipient_key IN (SELECT email_key FROM zz_reset_contacts))) AS claims_to_clear,
  (SELECT COUNT(*) FROM action_steps a
     WHERE a.simulation_id IN (SELECT id FROM zz_reset_sims)
       AND a.status IN ('scheduled', 'suspended')
       AND (@contact_email IS NULL
            OR a.condition_ref IN (SELECT id FROM zz_reset_contacts)
            OR EXISTS (SELECT 1 FROM zz_reset_contacts z
                       WHERE a.payload LIKE CONCAT('%"contact_id": "', z.id, '"%')))) AS steps_to_cancel;

-- The contacts it would reset (first 200)
SELECT c.id, c.first_name, c.last_name, c.email, c.company_name, c.pipeline_stage,
       c.outreach_count, c.last_contacted_at
FROM contacts c JOIN zz_reset_contacts z ON z.id = c.id
WHERE c.pipeline_stage <> 'prospect' OR c.last_contacted_at IS NOT NULL OR c.outreach_count > 0
ORDER BY c.last_contacted_at DESC
LIMIT 200;

-- The contacts left alone, and why
SELECT c.first_name, c.last_name, c.email, p.why
FROM zz_reset_protected p JOIN contacts c ON c.id = p.id;

-- ── The reset ───────────────────────────────────────────────────────────────
START TRANSACTION;

UPDATE contacts c JOIN zz_reset_contacts z ON z.id = c.id
SET c.pipeline_stage = 'prospect', c.last_contacted_at = NULL, c.outreach_count = 0
WHERE c.pipeline_stage <> 'prospect' OR c.last_contacted_at IS NOT NULL OR c.outreach_count > 0;

UPDATE email_logs e JOIN zz_reset_contacts z ON z.id = e.contact_id
SET e.action_id = NULL
WHERE e.action_id IS NOT NULL;

DELETE FROM agent_recipients
WHERE simulation_id IN (SELECT id FROM zz_reset_sims)
  AND (@contact_email IS NULL
       OR contact_id IN (SELECT id FROM zz_reset_contacts)
       OR recipient_key IN (SELECT email_key FROM zz_reset_contacts));

UPDATE action_steps a
SET a.status = 'cancelled', a.skipped_at = UTC_TIMESTAMP(),
    a.skip_reason = 'Cancelled by admin outreach reset'
WHERE a.simulation_id IN (SELECT id FROM zz_reset_sims)
  AND a.status IN ('scheduled', 'suspended')
  AND (@contact_email IS NULL
       OR a.condition_ref IN (SELECT id FROM zz_reset_contacts)
       OR EXISTS (SELECT 1 FROM zz_reset_contacts z
                  WHERE a.payload LIKE CONCAT('%"contact_id": "', z.id, '"%')));

-- Optional: also remove the outreach entries from each contact's timeline.
-- DELETE ca FROM contact_activities ca JOIN zz_reset_contacts z ON z.id = ca.contact_id
-- WHERE ca.activity_type IN ('outreach_sent', 'email_sent', 'email_replied');

-- Audit trail, as the admin button records it
INSERT INTO audit_logs (id, user_id, action, resource_id, metadata, created_at)
VALUES (SUBSTRING(REPLACE(UUID(), '-', ''), 1, 9), NULL, 'admin_outreach_reset', @uid,
        CONCAT('{"source": "sql/tools/reset_outreach.sql", "only_contact": ',
               IF(@contact_email IS NULL, 'null', CONCAT('"', @contact_email, '"')), '}'),
        UTC_TIMESTAMP());

ROLLBACK;   -- <<< change to COMMIT after checking the preview

DROP TABLE IF EXISTS zz_reset_contacts;
DROP TABLE IF EXISTS zz_reset_protected;
DROP TABLE IF EXISTS zz_reset_sims;
