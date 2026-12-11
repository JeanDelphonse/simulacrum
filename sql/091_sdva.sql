-- Self-Directed Venture Agent (SIM-PRD-SDVA-001), Dec 11, 2026.
-- Run once on deploy, after 090.
--
-- An admin-run agent finds an idea, drafts its documents, runs the Founder
-- Track evaluation and team, tests the riskiest assumption with an
-- admin-approved real test, gives a verdict from the evidence and, with admin
-- approval, lists the venture on /startups for sale. The venture is a normal
-- founder_venture with owner_user_id NULL and status 'sdva' (so the scheduled
-- founder jobs, which only touch 'active' ventures, leave it alone) until a
-- buyer pays; then ownership moves to the buyer.
--
-- Settings live in platform_settings under sdva_* keys (Admin -> SDVA ->
-- Settings), so there is no settings table.
--
-- sdva_test_event holds the only personal data (landing-page sign-up emails).
-- It is never transferred to a buyer and cron_sdva.py deletes it after the
-- retention period (sdva_retention_days).
--
-- PKs are CHAR(9) uppercase from utils.id_gen.generate_pk().

ALTER TABLE startup_page
    ADD COLUMN origin VARCHAR(8) NOT NULL DEFAULT 'human' COMMENT 'human | sdva (sql/091)';

CREATE TABLE sdva_run (
    id              CHAR(9)        PRIMARY KEY,
    venture_id      VARCHAR(9)     NULL,
    status          VARCHAR(20)    NOT NULL DEFAULT 'running'
                    COMMENT 'running | paused | awaiting_approval | testing | killed | incomplete | published | cancelled',
    step            VARCHAR(20)    NOT NULL DEFAULT 'discover'
                    COMMENT 'discover | draft | evaluate | assumptions | team | kill_rules | test | verdict | publish | done',
    cycle           INT            NOT NULL DEFAULT 1,
    area_requested  VARCHAR(120)   NULL,
    area            VARCHAR(120)   NULL,
    area_mode       VARCHAR(10)    NULL COMMENT 'chosen | explore | exploit',
    idea_title      VARCHAR(200)   NULL,
    idea_summary    TEXT           NULL,
    idea_customer   TEXT           NULL,
    idea_problem    TEXT           NULL,
    discovery       JSON           NULL,
    forces          JSON           NULL,
    human_roles     JSON           NULL,
    budget_usd      DECIMAL(12,6)  NOT NULL DEFAULT 10,
    spent_usd       DECIMAL(12,6)  NOT NULL DEFAULT 0,
    warned_at       DATETIME       NULL,
    verdict         VARCHAR(12)    NULL COMMENT 'kill | pivot | persevere | incomplete',
    verdict_reason  TEXT           NULL,
    evidence_tier   VARCHAR(16)    NOT NULL DEFAULT 'assumptions',
    error           TEXT           NULL,
    started_by      VARCHAR(9)     NULL,
    worker_token    VARCHAR(32)    NULL,
    heartbeat_at    DATETIME       NULL,
    paused_at       DATETIME       NULL,
    finished_at     DATETIME       NULL,
    created_at      DATETIME       NOT NULL,
    updated_at      DATETIME       NOT NULL,
    KEY ix_sdva_run_status (status),
    KEY ix_sdva_run_venture_id (venture_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE sdva_step_log (
    id              CHAR(9)        PRIMARY KEY,
    sdva_run_id     VARCHAR(9)     NOT NULL,
    seq             INT            NOT NULL,
    step            VARCHAR(20)    NULL,
    kind            VARCHAR(12)    NOT NULL
                    COMMENT 'status | step_start | step_done | model_call | artifact | gate | decision | override | warning | error | evidence | budget',
    model           VARCHAR(60)    NULL,
    tokens_in       INT            NULL,
    tokens_out      INT            NULL,
    cost_usd        DECIMAL(12,6)  NULL,
    summary         TEXT           NULL,
    data            JSON           NULL,
    actor_user_id   VARCHAR(9)     NULL,
    obs_run_id      VARCHAR(9)     NULL,
    created_at      DATETIME       NOT NULL,
    UNIQUE KEY uq_sdva_step_log_seq (sdva_run_id, seq),
    KEY ix_sdva_step_log_sdva_run_id (sdva_run_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE sdva_assumption (
    id              CHAR(9)        PRIMARY KEY,
    sdva_run_id     VARCHAR(9)     NOT NULL,
    cycle           INT            NOT NULL DEFAULT 1,
    category        VARCHAR(14)    NOT NULL COMMENT 'desirability | viability | feasibility',
    statement       TEXT           NOT NULL,
    importance      INT            NOT NULL DEFAULT 3,
    uncertainty     INT            NOT NULL DEFAULT 3,
    risk_rank       INT            NOT NULL DEFAULT 1,
    is_wtp          TINYINT(1)     NOT NULL DEFAULT 0 COMMENT 'willingness to pay',
    methods         JSON           NULL,
    status          VARCHAR(12)    NOT NULL DEFAULT 'untested'
                    COMMENT 'untested | testing | passed | failed | inconclusive',
    alpha           FLOAT          NOT NULL DEFAULT 1,
    beta            FLOAT          NOT NULL DEFAULT 1,
    created_at      DATETIME       NOT NULL,
    KEY ix_sdva_assumption_sdva_run_id (sdva_run_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE sdva_kill_rule (
    id               CHAR(9)        PRIMARY KEY,
    sdva_run_id      VARCHAR(9)     NOT NULL,
    assumption_id    VARCHAR(9)     NOT NULL,
    cycle            INT            NOT NULL DEFAULT 1,
    method           VARCHAR(14)    NOT NULL COMMENT 'landing_page | organic_post | interviews | outreach',
    metric           VARCHAR(200)   NOT NULL,
    min_sample       INT            NOT NULL,
    kill_below_pct   FLOAT          NOT NULL,
    persevere_at_pct FLOAT          NOT NULL,
    test_content     JSON           NULL,
    public_token     VARCHAR(40)    NULL,
    status           VARCHAR(10)    NOT NULL DEFAULT 'draft' COMMENT 'draft | locked | evaluated | void',
    locked_at        DATETIME       NULL,
    test_started_at  DATETIME       NULL,
    test_closed_at   DATETIME       NULL,
    created_at       DATETIME       NOT NULL,
    UNIQUE KEY uq_sdva_kill_rule_public_token (public_token),
    KEY ix_sdva_kill_rule_sdva_run_id (sdva_run_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Append-only: the app never updates or deletes a row. A correction is a new
-- row whose supersedes_id names the row it replaces.
CREATE TABLE sdva_evidence (
    id              CHAR(9)        PRIMARY KEY,
    sdva_run_id     VARCHAR(9)     NOT NULL,
    assumption_id   VARCHAR(9)     NOT NULL,
    kill_rule_id    VARCHAR(9)     NULL,
    method          VARCHAR(14)    NOT NULL,
    sample_size     INT            NOT NULL,
    successes       INT            NOT NULL DEFAULT 0,
    result          TEXT           NOT NULL,
    source          VARCHAR(500)   NOT NULL,
    observed_on     DATE           NOT NULL,
    gathered_by     VARCHAR(6)     NOT NULL COMMENT 'sdva | admin',
    recorded_by     VARCHAR(9)     NULL,
    supersedes_id   VARCHAR(9)     NULL,
    created_at      DATETIME       NOT NULL,
    KEY ix_sdva_evidence_sdva_run_id (sdva_run_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE sdva_approval (
    id              CHAR(9)        PRIMARY KEY,
    sdva_run_id     VARCHAR(9)     NOT NULL,
    kind            VARCHAR(14)    NOT NULL COMMENT 'landing_page | organic_post | interviews | outreach | publish',
    kill_rule_id    VARCHAR(9)     NULL,
    payload         JSON           NULL,
    status          VARCHAR(10)    NOT NULL DEFAULT 'pending' COMMENT 'pending | approved | rejected | void',
    decided_by      VARCHAR(9)     NULL,
    decided_at      DATETIME       NULL,
    note            TEXT           NULL,
    created_at      DATETIME       NOT NULL,
    KEY ix_sdva_approval_sdva_run_id (sdva_run_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE sdva_listing (
    id              CHAR(9)        PRIMARY KEY,
    sdva_run_id     VARCHAR(9)     NOT NULL,
    venture_id      VARCHAR(9)     NOT NULL,
    startup_page_id VARCHAR(9)     NOT NULL,
    visibility      VARCHAR(8)     NOT NULL DEFAULT 'listed' COMMENT 'listed | unlisted',
    status          VARCHAR(10)    NOT NULL DEFAULT 'for_sale' COMMENT 'for_sale | sold | withdrawn',
    evidence_tier   VARCHAR(16)    NOT NULL,
    price_cents     INT            NOT NULL,
    stake_pct       FLOAT          NOT NULL,
    listed_at       DATETIME       NULL,
    sold_at         DATETIME       NULL,
    created_at      DATETIME       NOT NULL,
    updated_at      DATETIME       NOT NULL,
    UNIQUE KEY uq_sdva_listing_sdva_run_id (sdva_run_id),
    UNIQUE KEY uq_sdva_listing_venture_id (venture_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE sdva_transfer (
    id                   CHAR(9)        PRIMARY KEY,
    listing_id           VARCHAR(9)     NOT NULL,
    venture_id           VARCHAR(9)     NOT NULL,
    buyer_user_id        VARCHAR(9)     NOT NULL,
    agreement_version    VARCHAR(60)    NOT NULL,
    accepted_at          DATETIME       NOT NULL,
    amount_cents         INT            NOT NULL,
    stake_pct            FLOAT          NOT NULL,
    stripe_checkout_id   VARCHAR(255)   NULL,
    stripe_payment_id    VARCHAR(255)   NULL,
    status               VARCHAR(16)    NOT NULL DEFAULT 'accepted' COMMENT 'accepted | transferred | payment_problem',
    transferred_at       DATETIME       NULL,
    stake_instrument     VARCHAR(200)   NULL,
    stake_issued_at      DATETIME       NULL,
    incorporation_status VARCHAR(14)    NOT NULL DEFAULT 'pending' COMMENT 'pending | incorporated',
    note                 TEXT           NULL,
    created_at           DATETIME       NOT NULL,
    updated_at           DATETIME       NOT NULL,
    KEY ix_sdva_transfer_listing_id (listing_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE sdva_test_event (
    id              CHAR(9)        PRIMARY KEY,
    sdva_run_id     VARCHAR(9)     NOT NULL,
    kill_rule_id    VARCHAR(9)     NOT NULL,
    kind            VARCHAR(8)     NOT NULL COMMENT 'visit | signup',
    visitor_hash    VARCHAR(64)    NULL,
    email           VARCHAR(255)   NULL COMMENT 'sign-ups only; deleted after sdva_retention_days',
    created_at      DATETIME       NOT NULL,
    KEY ix_sdva_test_event_rule (kill_rule_id, kind)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
