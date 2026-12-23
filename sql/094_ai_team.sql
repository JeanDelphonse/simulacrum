-- AI team (simisi-admin-ai-team/ai-team-claude-code.md), Dec 23, 2026.
-- Run once on deploy, after 093. Additive: no existing table changes.
--
-- Six tables for the six AI employees at /admin/ai-team, all prefixed ai_team_.
-- They mirror ai_team/models.py column for column. Long text is MEDIUMTEXT.
--
-- ai_team_runs       one job: who asked, status, cost, tokens, summary, error
-- ai_team_events     the activity log of a run, in order
-- ai_team_drafts     work waiting for an admin's approval (or filed reports)
-- ai_team_records    registers the admins keep, the daily topic, and the run-once
--                    claims for approved emails and articles (kind 'action_log')
-- ai_team_settings   model, prices, caps, switches: all set in AI team -> Settings
-- ai_team_schedules  per-task schedule; every schedule starts switched off
--
-- PKs are CHAR(9) uppercase from utils.id_gen.generate_pk(). No prices, model
-- names or caps are stored here; the Settings page starts them blank.
-- The work loop runs from cron: see cron_ai_team.py for the cron line.

CREATE TABLE ai_team_runs (
    id              CHAR(9)        PRIMARY KEY,
    agent           VARCHAR(60)    NOT NULL,
    task            VARCHAR(60)    NOT NULL,
    brief           MEDIUMTEXT     NOT NULL,
    status          VARCHAR(20)    NOT NULL DEFAULT 'queued' COMMENT 'queued | running | needs_review | done | failed | stopped',
    requested_by    VARCHAR(120)   NOT NULL COMMENT 'admin name, or schedule',
    slot            VARCHAR(120)   NULL COMMENT 'agent/task/date: one scheduled run per task per day',
    stop_requested  TINYINT(1)     NOT NULL DEFAULT 0,
    created_at      DATETIME       NOT NULL,
    started_at      DATETIME       NULL,
    heartbeat_at    DATETIME       NULL,
    finished_at     DATETIME       NULL,
    cost_usd        DECIMAL(12,6)  NOT NULL DEFAULT 0,
    tokens_in       INT            NOT NULL DEFAULT 0,
    tokens_out      INT            NOT NULL DEFAULT 0,
    searches        INT            NOT NULL DEFAULT 0,
    summary         MEDIUMTEXT     NULL,
    error           TEXT           NULL,
    UNIQUE KEY uq_ai_team_runs_slot (slot),
    KEY ix_ai_team_runs_agent (agent),
    KEY ix_ai_team_runs_status (status),
    KEY ix_ai_team_runs_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE ai_team_events (
    id              CHAR(9)        PRIMARY KEY,
    run_id          CHAR(9)        NOT NULL,
    seq             INT            NOT NULL,
    kind            VARCHAR(20)    NOT NULL COMMENT 'note | tool | result | error',
    text            MEDIUMTEXT     NOT NULL,
    created_at      DATETIME       NOT NULL,
    UNIQUE KEY uq_ai_team_events_run_seq (run_id, seq),
    KEY ix_ai_team_events_run (run_id),
    CONSTRAINT fk_ai_team_events_run FOREIGN KEY (run_id) REFERENCES ai_team_runs (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE ai_team_drafts (
    id              CHAR(9)        PRIMARY KEY,
    run_id          CHAR(9)        NOT NULL,
    kind            VARCHAR(20)    NOT NULL,
    title           VARCHAR(255)   NOT NULL,
    recipient       VARCHAR(255)   NULL,
    content         MEDIUMTEXT     NOT NULL,
    version         INT            NOT NULL DEFAULT 1,
    check_text      TEXT           NOT NULL,
    check_failed    TINYINT(1)     NOT NULL DEFAULT 0,
    status          VARCHAR(20)    NOT NULL DEFAULT 'pending' COMMENT 'filed | pending | working | approved | rejected | action_failed',
    decided_by      VARCHAR(120)   NULL,
    decided_at      DATETIME       NULL,
    decision_note   TEXT           NULL,
    created_at      DATETIME       NOT NULL,
    KEY ix_ai_team_drafts_run (run_id),
    KEY ix_ai_team_drafts_status (status),
    CONSTRAINT fk_ai_team_drafts_run FOREIGN KEY (run_id) REFERENCES ai_team_runs (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE ai_team_records (
    id              CHAR(9)        PRIMARY KEY,
    kind            VARCHAR(30)    NOT NULL,
    rkey            VARCHAR(120)   NOT NULL,
    data            JSON           NOT NULL,
    updated_by      VARCHAR(120)   NOT NULL,
    updated_at      DATETIME       NOT NULL,
    UNIQUE KEY uq_ai_team_records_kind_rkey (kind, rkey),
    KEY ix_ai_team_records_kind (kind)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE ai_team_settings (
    id              CHAR(9)        PRIMARY KEY,
    name            VARCHAR(60)    NOT NULL,
    value           VARCHAR(255)   NOT NULL DEFAULT '',
    UNIQUE KEY uq_ai_team_settings_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE ai_team_schedules (
    id              CHAR(9)        PRIMARY KEY,
    agent           VARCHAR(60)    NOT NULL,
    task            VARCHAR(60)    NOT NULL,
    days            VARCHAR(20)    NOT NULL DEFAULT '0' COMMENT '0=Mon ... 6=Sun, comma separated',
    at              VARCHAR(5)     NOT NULL DEFAULT '08:10' COMMENT 'HH:MM in the AI team time zone',
    active          TINYINT(1)     NOT NULL DEFAULT 0,
    UNIQUE KEY uq_ai_team_schedules_agent_task (agent, task)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Check after running (expect MEDIUMTEXT for brief, summary, text, content and the
-- unique keys listed above):
--   SELECT table_name, column_name, column_type FROM information_schema.columns
--    WHERE table_schema = DATABASE() AND table_name LIKE 'ai\_team\_%' AND data_type LIKE '%text';
--   SELECT table_name, index_name, non_unique FROM information_schema.statistics
--    WHERE table_schema = DATABASE() AND table_name LIKE 'ai\_team\_%' AND non_unique = 0;
