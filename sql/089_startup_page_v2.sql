-- Founder Track: startup investor page redesign (docs/startup-page-redesign-prompt.md,
-- Dec 6, 2026). Run once on deploy, after 088. New tables only: no existing
-- column changes.
--
-- The redesign renders behind the founder_startup_v2 switch (Admin -> Founder
-- Track -> Overview; off by default, allowlist per founder). With it off,
-- /startup/<slug> renders exactly as before and these tables are not read.
--
-- startup_page_v2     one row per startup page: why-now line, sectors, highlights,
--                     KPI choices, business model, how-it-works steps, market
--                     sizing (TAM/SAM/SOM), comparison table, projection
--                     assumptions, milestone, confirmed consistency checks.
-- startup_page_month  monthly revenue and customers, actual (founder-reported)
--                     or projected (is_projection = 1).
-- Money is whole US cents. PKs are CHAR(9) from utils.id_gen.generate_pk().

CREATE TABLE startup_page_v2 (
    id                CHAR(9)       PRIMARY KEY,
    startup_page_id   VARCHAR(9)    NOT NULL,
    why_now_line      VARCHAR(240)  NULL,
    sectors           JSON          NULL,
    highlights        JSON          NULL,
    kpi_keys          JSON          NULL,
    bm_line           VARCHAR(300)  NULL,
    bm_metrics        JSON          NULL,
    how_steps         JSON          NULL,
    market            JSON          NULL,
    topdown           JSON          NULL,
    comparison        JSON          NULL,
    assumptions       JSON          NULL,
    milestone         JSON          NULL,
    consistency_ack   JSON          NULL,
    created_at        DATETIME      NOT NULL,
    updated_at        DATETIME      NOT NULL,
    UNIQUE KEY uq_startup_page_v2_page (startup_page_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE startup_page_month (
    id                CHAR(9)       PRIMARY KEY,
    startup_page_id   VARCHAR(9)    NOT NULL,
    month             DATE          NOT NULL COMMENT 'first day of the month',
    revenue_cents     BIGINT        NULL,
    customers         INT           NULL,
    is_projection     TINYINT(1)    NOT NULL DEFAULT 0,
    created_at        DATETIME      NOT NULL,
    UNIQUE KEY uq_startup_page_month (startup_page_id, month, is_projection),
    KEY ix_startup_page_month_startup_page_id (startup_page_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
