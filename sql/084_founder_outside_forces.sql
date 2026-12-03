-- Founder Track: outside forces (SIM-PRD-FND-001, "Outside forces", Dec 2, 2026).
-- Run once on deploy, after 083.
--
-- Four agents cover the forces outside the startup: Competitor Watch (replaces
-- Competitor Scan, same key fnd_competitor_scan), Environment Watch, Supplier and
-- Vendor, and Regulatory Scan. Each item they find is kept here, matched across
-- runs by item_key, and cites a public source and its date (or the venture
-- document it came from). Competitor Watch, Environment Watch and Regulatory Scan
-- re-run on Admin -> Founder Track -> Watch cadence (fnd_watch_cadence, default
-- monthly); a material change raises a finding.
--
-- competitor          Competitor Watch: rivals, substitutes, the do-nothing option
-- vendor_dependency   Supplier and Vendor: critical dependencies and their risk
-- regulatory_item     Regulatory Scan: laws, licenses, permits, taxes, data rules, grants
-- environment_signal  Environment Watch: outside trends tied to stated assumptions
-- startup_page        + competition, why_now (Story tab) and story_suggestions
--                     (agent text the founder may use; never shown until saved)
--
-- PKs are CHAR(9) uppercase from utils.id_gen.generate_pk().

ALTER TABLE startup_page
    ADD COLUMN competition TEXT NULL COMMENT 'Story tab: Competition (sql/084)',
    ADD COLUMN why_now TEXT NULL COMMENT 'Story tab: Why now (sql/084)',
    ADD COLUMN story_suggestions JSON NULL
        COMMENT 'agent-suggested Story text the founder may use; not public (sql/084)';

CREATE TABLE competitor (
    id             CHAR(9)       PRIMARY KEY,
    venture_id     VARCHAR(9)    NOT NULL,
    item_key       VARCHAR(160)  NOT NULL,
    name           VARCHAR(200)  NOT NULL,
    kind           VARCHAR(12)   NOT NULL DEFAULT 'direct' COMMENT 'direct | substitute | do_nothing',
    summary        TEXT          NULL,
    stronger_at    TEXT          NULL,
    source_url     VARCHAR(500)  NULL,
    source_title   VARCHAR(300)  NULL,
    source_date    VARCHAR(40)   NULL,
    source_ref     VARCHAR(60)   NULL,
    status         VARCHAR(8)    NOT NULL DEFAULT 'active' COMMENT 'active | gone',
    output_id      VARCHAR(9)    NULL,
    first_seen_at  DATETIME      NOT NULL,
    last_seen_at   DATETIME      NOT NULL,
    UNIQUE KEY uq_competitor_item (venture_id, item_key),
    KEY ix_competitor_venture_id (venture_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE vendor_dependency (
    id             CHAR(9)       PRIMARY KEY,
    venture_id     VARCHAR(9)    NOT NULL,
    item_key       VARCHAR(160)  NOT NULL,
    name           VARCHAR(200)  NOT NULL,
    category       VARCHAR(14)   NOT NULL DEFAULT 'other' COMMENT 'cloud | api | platform | manufacturer | payments | other',
    used_for       TEXT          NULL,
    risk           VARCHAR(14)   NOT NULL DEFAULT 'low' COMMENT 'low | single_source | repricing | both',
    backup         TEXT          NULL,
    source_url     VARCHAR(500)  NULL,
    source_title   VARCHAR(300)  NULL,
    source_date    VARCHAR(40)   NULL,
    source_ref     VARCHAR(60)   NULL,
    status         VARCHAR(8)    NOT NULL DEFAULT 'active',
    output_id      VARCHAR(9)    NULL,
    first_seen_at  DATETIME      NOT NULL,
    last_seen_at   DATETIME      NOT NULL,
    UNIQUE KEY uq_vendor_dependency_item (venture_id, item_key),
    KEY ix_vendor_dependency_venture_id (venture_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE regulatory_item (
    id                CHAR(9)       PRIMARY KEY,
    venture_id        VARCHAR(9)    NOT NULL,
    item_key          VARCHAR(160)  NOT NULL,
    title             VARCHAR(300)  NOT NULL,
    kind              VARCHAR(10)   NOT NULL DEFAULT 'other' COMMENT 'law | license | permit | tax | data | grant | other',
    jurisdiction      VARCHAR(120)  NULL,
    requirement       TEXT          NULL,
    counsel_question  TEXT          NULL,
    source_url        VARCHAR(500)  NULL,
    source_title      VARCHAR(300)  NULL,
    source_date       VARCHAR(40)   NULL,
    source_ref        VARCHAR(60)   NULL,
    status            VARCHAR(8)    NOT NULL DEFAULT 'active',
    output_id         VARCHAR(9)    NULL,
    first_seen_at     DATETIME      NOT NULL,
    last_seen_at      DATETIME      NOT NULL,
    UNIQUE KEY uq_regulatory_item_item (venture_id, item_key),
    KEY ix_regulatory_item_venture_id (venture_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE environment_signal (
    id             CHAR(9)       PRIMARY KEY,
    venture_id     VARCHAR(9)    NOT NULL,
    item_key       VARCHAR(160)  NOT NULL,
    signal_text    VARCHAR(300)  NOT NULL,
    category       VARCHAR(12)   NOT NULL DEFAULT 'economic' COMMENT 'economic | technology | social | political | trade | climate',
    direction      VARCHAR(9)    NOT NULL DEFAULT 'tailwind' COMMENT 'tailwind | headwind',
    assumption     TEXT          NULL,
    materiality    VARCHAR(6)    NOT NULL DEFAULT 'low' COMMENT 'low | medium | high',
    source_url     VARCHAR(500)  NULL,
    source_title   VARCHAR(300)  NULL,
    source_date    VARCHAR(40)   NULL,
    source_ref     VARCHAR(60)   NULL,
    status         VARCHAR(8)    NOT NULL DEFAULT 'active',
    output_id      VARCHAR(9)    NULL,
    first_seen_at  DATETIME      NOT NULL,
    last_seen_at   DATETIME      NOT NULL,
    UNIQUE KEY uq_environment_signal_item (venture_id, item_key),
    KEY ix_environment_signal_venture_id (venture_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
