-- Founder Track: an investor directory entry can be several kinds at once
-- (Dec 4, 2026). Run once on deploy, after 084.
--
-- investor_profile.kind and investor_target.kind now hold one or more of
-- investor | accelerator | grant, comma-joined in that order (for example
-- "investor,accelerator"). The longest value, "investor,accelerator,grant", is
-- 26 characters, so both columns widen from VARCHAR(12) to VARCHAR(40).
-- Existing single-kind values are already valid; no data changes.

ALTER TABLE investor_profile
    MODIFY COLUMN kind VARCHAR(40) NOT NULL DEFAULT 'investor'
        COMMENT 'investor | accelerator | grant, comma-joined when several (sql/085)';

ALTER TABLE investor_target
    MODIFY COLUMN kind VARCHAR(40) NOT NULL DEFAULT 'investor'
        COMMENT 'copied from investor_profile.kind (sql/085)';
