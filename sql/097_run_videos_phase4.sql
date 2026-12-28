-- Run Videos Phase 4 (SIM-PRD-RUNVIDEO-001, Dec 28, 2026): share cuts, the
-- member's photo choice, and video languages. Run once on deploy, after 096.
--
-- Additive: new nullable/defaulted columns only, plus one unique key widened so
-- a cycle can have a shareable cut beside its private video. The new key is
-- added BEFORE the old one is dropped, so the cycle foreign key always keeps an
-- index (MySQL refuses to drop the only index a foreign key uses).
--
-- Undo (only if no share cuts exist yet):
--   ALTER TABLE run_videos ADD UNIQUE KEY uq_run_videos_cycle_voice (cycle_id, voice_mode);
--   ALTER TABLE run_videos DROP INDEX uq_run_videos_cycle_voice_cut, DROP INDEX uq_run_videos_share_token,
--     DROP COLUMN cut, DROP COLUMN language, DROP COLUMN share_token, DROP COLUMN share_expires_at,
--     DROP COLUMN share_revoked_at;
--   ALTER TABLE users DROP COLUMN run_video_photo, DROP COLUMN run_video_language;

ALTER TABLE run_videos
    ADD COLUMN cut              VARCHAR(10)  NOT NULL DEFAULT 'private' COMMENT 'private | share',
    ADD COLUMN language         VARCHAR(10)  NOT NULL DEFAULT 'en' COMMENT 'en or an Admin language pack code',
    ADD COLUMN share_token      VARCHAR(64)  NULL COMMENT 'public link token (share cuts only)',
    ADD COLUMN share_expires_at DATETIME     NULL,
    ADD COLUMN share_revoked_at DATETIME     NULL,
    ADD UNIQUE KEY uq_run_videos_share_token (share_token),
    ADD UNIQUE KEY uq_run_videos_cycle_voice_cut (cycle_id, voice_mode, cut);

ALTER TABLE run_videos DROP INDEX uq_run_videos_cycle_voice;

ALTER TABLE users
    ADD COLUMN run_video_photo    VARCHAR(10) NULL COMMENT 'profile | bio | initials (NULL = profile)',
    ADD COLUMN run_video_language VARCHAR(10) NULL COMMENT 'NULL = English';
