-- SDVA price cleanup (docs/sdva-ventures-claude-code.md Step 3), Dec 20, 2026.
--
-- Since this release every UNSOLD SDVA venture sells at the Admin sale price and
-- SimiSI stake (Admin -> SDVA -> Settings -> Sale: sdva_default_price_cents and
-- sdva_default_stake_pct). The pages, /ventures and checkout already read the
-- settings, so this cleanup only makes the stored sdva_listing rows agree with
-- them (the admin portfolio and audit history read the rows).
--
-- Sold ventures and past orders (sdva_transfer) are never touched.
--
-- STEP 1: DRY RUN. Read-only. Run this first and check the list.
-- setting_price_cents / setting_stake_pct fall back to the code defaults
-- (49900 and 10) when the setting has never been saved.

SELECT sp.name,
       sp.slug,
       l.id                AS listing_id,
       l.status,
       l.visibility,
       l.price_cents       AS current_price_cents,
       COALESCE((SELECT value FROM platform_settings WHERE `key` = 'sdva_default_price_cents'), '49900')
                           AS setting_price_cents,
       l.stake_pct         AS current_stake_pct,
       COALESCE((SELECT value FROM platform_settings WHERE `key` = 'sdva_default_stake_pct'), '10')
                           AS setting_stake_pct
FROM sdva_listing l
JOIN startup_page sp ON sp.id = l.startup_page_id
WHERE l.status <> 'sold'
  AND (l.price_cents <> CAST(COALESCE((SELECT value FROM platform_settings WHERE `key` = 'sdva_default_price_cents'), '49900') AS SIGNED)
       OR ABS(l.stake_pct - CAST(COALESCE((SELECT value FROM platform_settings WHERE `key` = 'sdva_default_stake_pct'), '10') AS DECIMAL(6,2))) > 0.001)
ORDER BY sp.name;

-- STEP 2: ONLY AFTER THE OWNER HAS APPROVED THE DRY RUN. Uncomment and run.
-- Changes unsold listings only (status for_sale or withdrawn); sold rows and
-- sdva_transfer are untouched. MySQL needs the settings read into variables
-- first because the UPDATE cannot select from its own table's join.
--
-- SET @p = CAST(COALESCE((SELECT value FROM platform_settings WHERE `key` = 'sdva_default_price_cents'), '49900') AS SIGNED);
-- SET @s = CAST(COALESCE((SELECT value FROM platform_settings WHERE `key` = 'sdva_default_stake_pct'), '10') AS DECIMAL(6,2));
-- UPDATE sdva_listing
--    SET price_cents = @p, stake_pct = @s, updated_at = UTC_TIMESTAMP()
--  WHERE status <> 'sold'
--    AND (price_cents <> @p OR ABS(stake_pct - @s) > 0.001);
