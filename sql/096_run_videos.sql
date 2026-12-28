-- Run Videos, "Your Cycle, Replayed" (SIM-PRD-RUNVIDEO-001), Phase 1 (Dec 28, 2026).
-- Run once on deploy. Additive only: three new tables and one nullable column
-- on users. Nothing existing changes. Run Videos stays off until an admin turns
-- it on in Admin > Run Videos (rv_enabled); only cycles that finish after that
-- moment get a storyboard.
--
-- New primary keys are CHAR(9) from generate_pk(). Columns that point at older
-- tables are VARCHAR(9) to match those tables' keys. The cascades mean that
-- deleting a simulation, or an admin deleting a cycle, removes its videos.
--
-- Undo (reversible; drops only what this file adds):
--   DROP TABLE IF EXISTS run_video_events;
--   DROP TABLE IF EXISTS run_video_clips;
--   DROP TABLE IF EXISTS run_videos;
--   ALTER TABLE users DROP COLUMN run_video_voice_opt_in_at;

CREATE TABLE run_videos (
    id               CHAR(9)        NOT NULL PRIMARY KEY,
    simulation_id    VARCHAR(9)     NOT NULL,
    cycle_id         VARCHAR(9)     NOT NULL,
    user_id          VARCHAR(9)     NOT NULL COMMENT 'the simulation owner; the only viewer',
    status           VARCHAR(20)    NOT NULL COMMENT 'quiet | quiet_recap | scripted | awaiting_review | queued | capped | rendering | ready | expired | failed | superseded',
    script_json      MEDIUMTEXT     NULL,
    script_hash      CHAR(64)       NULL COMMENT 'sha256 of the canonical script',
    voice_mode       VARCHAR(10)    NOT NULL DEFAULT 'standard' COMMENT 'standard | member',
    photo_used       TINYINT(1)     NOT NULL DEFAULT 0,
    duration_s       DECIMAL(7,2)   NULL,
    video_path       VARCHAR(500)   NULL,
    thumb_path       VARCHAR(500)   NULL,
    chars_used       INT            NOT NULL DEFAULT 0,
    voice_cost_usd   DECIMAL(10,4)  NOT NULL DEFAULT 0,
    render_seconds   DECIMAL(10,2)  NOT NULL DEFAULT 0,
    render_cost_usd  DECIMAL(10,4)  NOT NULL DEFAULT 0,
    attempts         INT            NOT NULL DEFAULT 0,
    error            VARCHAR(500)   NULL,
    created_at       DATETIME       NOT NULL,
    updated_at       DATETIME       NOT NULL,
    ready_at         DATETIME       NULL,
    expires_at       DATETIME       NULL,
    UNIQUE KEY uq_run_videos_cycle_voice (cycle_id, voice_mode),
    KEY ix_run_videos_sim (simulation_id),
    KEY ix_run_videos_user (user_id),
    KEY ix_run_videos_status (status),
    CONSTRAINT fk_run_videos_sim FOREIGN KEY (simulation_id) REFERENCES simulations (id) ON DELETE CASCADE,
    CONSTRAINT fk_run_videos_cycle FOREIGN KEY (cycle_id) REFERENCES layer6_cycles (id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE run_video_events (
    id               CHAR(9)        NOT NULL PRIMARY KEY,
    run_video_id     CHAR(9)        NOT NULL,
    event            VARCHAR(40)    NOT NULL,
    from_status      VARCHAR(20)    NULL,
    to_status        VARCHAR(20)    NULL,
    actor            VARCHAR(20)    NOT NULL COMMENT 'a user id, system or worker',
    detail           TEXT           NULL COMMENT 'JSON',
    ts               DATETIME       NOT NULL,
    KEY ix_run_video_events_video (run_video_id),
    CONSTRAINT fk_run_video_events_video FOREIGN KEY (run_video_id) REFERENCES run_videos (id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE run_video_clips (
    id               CHAR(9)        NOT NULL PRIMARY KEY,
    voice_id         VARCHAR(64)    NOT NULL,
    voice_mode       VARCHAR(10)    NOT NULL COMMENT 'standard | member',
    owner_user_id    VARCHAR(9)     NULL COMMENT 'set only for a member voice; never reused for anyone else',
    text_hash        CHAR(64)       NOT NULL,
    chars            INT            NOT NULL DEFAULT 0,
    duration_ms      INT            NOT NULL DEFAULT 0,
    path             VARCHAR(500)   NOT NULL,
    created_at       DATETIME       NOT NULL,
    UNIQUE KEY uq_run_video_clips_voice_text (voice_id, text_hash),
    KEY ix_run_video_clips_owner (owner_user_id)
) ENGINE=InnoDB;

ALTER TABLE users
    ADD COLUMN run_video_voice_opt_in_at DATETIME NULL
        COMMENT 'member turned on "Use my voice in cycle videos" (sql/096)';
