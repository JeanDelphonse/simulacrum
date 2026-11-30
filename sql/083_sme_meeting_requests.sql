-- SME Meeting Requests (PRD-SIM-SME-003)
-- SMEs can send meeting request emails to assigned users to schedule 15-20 minute meetings.
-- Users receive emails and in-app notifications with optional calendar/scheduling links.
-- Run once on deploy, after 082_partner_payouts.sql

-- Add scheduling_url column to simi_smes if the SME has a Calendly/Cal.com link
ALTER TABLE simi_smes ADD COLUMN scheduling_url VARCHAR(500) NULL;

CREATE TABLE sme_meeting_requests (
    id              VARCHAR(9) PRIMARY KEY,
    sme_id          VARCHAR(9) NOT NULL,
    user_id         VARCHAR(9) NOT NULL,
    subject         VARCHAR(500) NOT NULL,
    message_text    TEXT NOT NULL,
    scheduling_url  VARCHAR(500) NULL,  -- Calendly / Cal.com link included in email
    status          VARCHAR(20) NOT NULL DEFAULT 'sent',  -- sent, scheduled, declined, expired
    scheduled_at    DATETIME NULL,
    response_at     DATETIME NULL,
    response_notes  TEXT NULL,
    created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    FOREIGN KEY (sme_id) REFERENCES simi_smes(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    INDEX idx_sme_id (sme_id),
    INDEX idx_user_id (user_id),
    INDEX idx_status (status),
    INDEX idx_created_at (created_at)
);

-- Track when meetings were actually scheduled (after user confirms)
CREATE TABLE sme_scheduled_meetings (
    id              VARCHAR(9) PRIMARY KEY,
    request_id      VARCHAR(9) NOT NULL,
    sme_id          VARCHAR(9) NOT NULL,
    user_id         VARCHAR(9) NOT NULL,
    scheduled_time  DATETIME NOT NULL,
    confirmed_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    notes           TEXT NULL,
    cancelled_at    DATETIME NULL,
    created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (request_id) REFERENCES sme_meeting_requests(id) ON DELETE CASCADE,
    FOREIGN KEY (sme_id) REFERENCES simi_smes(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    INDEX idx_sme_id (sme_id),
    INDEX idx_user_id (user_id),
    INDEX idx_scheduled_time (scheduled_time),
    UNIQUE KEY uq_request_id (request_id)
);

