-- Founder Track: proof-of-concept form suggestions tailored to each venture
-- (Dec 4, 2026). Run once on deploy, after 087.
--
-- The ? suggestions on /founder/v/<id>/proof are written for the venture
-- (its customer, problem, solution and business model) and cached here as
-- {key, tips, at}; they are written again only when the venture's evidence
-- changes. Until then, or if writing fails, the page shows generic suggestions.

ALTER TABLE founder_venture
    ADD COLUMN proof_tips JSON NULL COMMENT 'tailored proof-form suggestions {key, tips, at} (sql/088)';
