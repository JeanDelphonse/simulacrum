-- SDVA buyers page and daily five (docs/sdva-ventures-claude-code.md), Dec 20, 2026.
-- Run once on deploy, after 092. Additive: no existing table changes.
--
-- sdva_pick_run     one row per pick date: the daily job's claim, status and AI cost.
-- sdva_daily_pick   the day's randomly picked SDVA ventures for /ventures, each with at
--                   most one sourced market fact (shown only when approved, or when
--                   "Publish market facts without review" is on).
--
-- PKs are CHAR(9) uppercase from utils.id_gen.generate_pk(). Settings (picks per
-- day, run time, time zone, source age, spend cap, review switch, checkout hold)
-- live in platform_settings under sdva_*; defaults in app/services/sdva_config.py.
-- The daily job also needs the cron line in cron_sdva_picks.py.

CREATE TABLE sdva_pick_run (
    id              CHAR(9)        PRIMARY KEY,
    pick_date       DATE           NOT NULL COMMENT 'date in the configured time zone',
    status          VARCHAR(12)    NOT NULL DEFAULT 'picking' COMMENT 'picking | researching | done | failed',
    spent_usd       FLOAT          NOT NULL DEFAULT 0,
    budget_usd      FLOAT          NULL COMMENT 'the spend cap when the run started',
    obs_run_id      VARCHAR(64)    NULL COMMENT 'agent_runs.id in /admin/observability',
    error           TEXT           NULL,
    started_at      DATETIME       NOT NULL,
    finished_at     DATETIME       NULL,
    UNIQUE KEY uq_sdva_pick_run_date (pick_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE sdva_daily_pick (
    id              CHAR(9)        PRIMARY KEY,
    pick_date       DATE           NOT NULL,
    position        INT            NOT NULL COMMENT '1 to the configured picks per day',
    venture_id      CHAR(9)        NOT NULL,
    best_run_by     VARCHAR(300)   NULL,
    stat            VARCHAR(120)   NULL COMMENT 'short headline figure',
    why             VARCHAR(500)   NULL COMMENT 'one sentence explaining the figure',
    source_name     VARCHAR(200)   NULL,
    source_url      VARCHAR(1000)  NULL,
    source_date     DATE           NULL,
    hard_part       TEXT           NULL COMMENT 'strongest reason it could fail',
    status          VARCHAR(10)    NOT NULL DEFAULT 'draft' COMMENT 'draft | approved | rejected | no_data | failed',
    researched_at   DATETIME       NULL,
    cost_usd        FLOAT          NOT NULL DEFAULT 0,
    note            VARCHAR(500)   NULL COMMENT 'why no data, or the reviewer note',
    reviewed_by     VARCHAR(9)     NULL,
    reviewed_at     DATETIME       NULL,
    created_at      DATETIME       NOT NULL,
    UNIQUE KEY uq_sdva_daily_pick_position (pick_date, position),
    UNIQUE KEY uq_sdva_daily_pick_venture (pick_date, venture_id),
    KEY ix_sdva_daily_pick_pick_date (pick_date),
    KEY ix_sdva_daily_pick_venture_id (venture_id),
    FOREIGN KEY (venture_id) REFERENCES founder_venture(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
