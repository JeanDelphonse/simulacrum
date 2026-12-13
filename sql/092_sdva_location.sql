-- SDVA markets (SIM-PRD-SDVA-001), Dec 13, 2026.
-- Run once on deploy, after 091.
--
-- SDVA can look for ventures in a market: a country or region, a state or
-- province, a city (Admin -> SDVA -> Settings -> Discovery -> Markets, stored
-- in platform_settings as sdva_locations / sdva_location_pct, so no settings
-- table). Each run records the market it was asked for and the one it used.
-- NULL location = anywhere (every run before this migration).

ALTER TABLE sdva_run
    ADD COLUMN location_requested VARCHAR(250) NULL COMMENT 'admin-typed market; Anywhere = none (sql/092)',
    ADD COLUMN location           VARCHAR(250) NULL COMMENT 'Country > State or province > City; NULL = anywhere',
    ADD COLUMN location_mode      VARCHAR(10)  NULL COMMENT 'chosen | explore | exploit | anywhere';
