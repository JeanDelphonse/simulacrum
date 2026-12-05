-- Founder Track: the admin investor CSV import accepts any kind text
-- (Dec 4, 2026). Run once on deploy, after 085.
--
-- Kinds are no longer limited to investor | accelerator | grant on import
-- (for example "angel" or "family office"). Several stay comma-joined, so
-- investor_profile.kind and investor_target.kind widen from VARCHAR(40) to
-- VARCHAR(100). Existing values are unchanged.

ALTER TABLE investor_profile
    MODIFY COLUMN kind VARCHAR(100) NOT NULL DEFAULT 'investor'
        COMMENT 'one or more kinds, comma-joined; any text on admin import (sql/086)';

ALTER TABLE investor_target
    MODIFY COLUMN kind VARCHAR(100) NOT NULL DEFAULT 'investor'
        COMMENT 'copied from investor_profile.kind (sql/086)';
