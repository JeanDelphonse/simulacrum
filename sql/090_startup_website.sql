-- Founder Track: the startup's own website on its startup page (Dec 9, 2026).
-- Run once on deploy, after 089. Optional field in the editor's Basics card,
-- shown as a link on /startup/<slug>. New nullable column only.

ALTER TABLE startup_page
    ADD COLUMN website_url VARCHAR(500) NULL COMMENT 'the startup website, http(s) only (sql/090)';
