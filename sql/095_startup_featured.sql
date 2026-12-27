-- /startups Directory view: startups featured by SimiSI (Dec 27, 2026).
-- Run once on deploy. Two columns on startup_page; nothing is featured at
-- launch (default 0), so the featured row on /startups stays hidden until an
-- admin ticks a startup in Admin > Founder > Ventures.
--
-- Undo (reversible; drops only these two columns):
--   ALTER TABLE startup_page DROP COLUMN directory_feature_order, DROP COLUMN directory_featured;

ALTER TABLE startup_page
    ADD COLUMN directory_featured TINYINT(1) NOT NULL DEFAULT 0
        COMMENT 'featured at the top of /startups Directory, chosen by SimiSI (sql/095)',
    ADD COLUMN directory_feature_order INT NOT NULL DEFAULT 0
        COMMENT 'sort order within the featured row, lowest first (sql/095)';
