-- Simulation page v2 (SIMULATION_PAGE_V2_PLAN.md, Dec 29, 2026): stored layer
-- summary for the "Why this layer fits you" bullets and the layer headline.
-- Run once on deploy, after 097.
--
-- Additive: one nullable column. Filled when a layer is generated or refined,
-- and once for existing layers by backfill_analysis_bullets.py. A page view
-- never writes it (and never calls a model); with no value, the page falls
-- back to the first sentences of ai_narrative.
--
-- Undo (reversible; drops only this column):
--   ALTER TABLE simulation_layers DROP COLUMN analysis_bullets;

ALTER TABLE simulation_layers
    ADD COLUMN analysis_bullets TEXT NULL COMMENT 'JSON {"headline": str, "bullets": [str], "source": "model|narrative"}';
