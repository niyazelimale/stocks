-- Idempotent seed data for @rlnarayanan dated forward calls (recap/reply/promo posts excluded).

INSERT INTO calls (
  x_post_id, source_url, handle, symbol, exchange, currency, action, status,
  call_date, last_updated_date, entry_low, entry_high, stop_loss, stop_loss_type,
  target_price_low, target_price_high, target_pct_low, target_pct_high,
  duration_min_months, duration_max_months, duration_raw,
  archetype, has_promo_funnel, notes, raw_text
) VALUES
  -- Latest call: Dec 24, 2026
  (
    '2136030447448780928',
    'https://x.com/rlnarayanan/status/2136030447448780928',
    'rlnarayanan', 'NIFTYBEES', 'NSE', 'INR', 'ACCUMULATE', 'ACCUMULATING',
    '2026-12-24', '2026-12-24', 288.60, 288.60, NULL, 'none',
    NULL, NULL, 25.00, 25.00,
    12.0, 14.0, '12-14 months',
    'core_index', FALSE,
    'Attached Zerodha Kite screenshot at ₹288.60 (-0.61%). Add on any correction.',
    'Buy #Niftybees for 25% upside from here 12 -14 months duration / If any correction comes keep adding.'
  ),

  -- Reliance Industries: Dec 17, 2026
  (
    '2133410652391952764',
    'https://x.com/rlnarayanan/status/2133410652391952764',
    'rlnarayanan', 'RELIANCE', 'NSE', 'INR', 'BUY', 'OPEN',
    '2026-12-17', '2026-12-17', 1240.00, 1245.00, 1221.00, 'closing',
    NULL, NULL, 20.00, NULL,
    6.0, 8.0, '6-8 months',
    'tactical_swing', FALSE,
    'Tight closing stop ₹1,221 vs 20%+ target (~11:1 R:R).',
    'Buy #Reliance / We have always held reliance now as a 6 -8 month target for 20% plus / CMP ₹1240-45 / ₹1221 is closing stop for reliance'
  ),

  -- HCLTech sequence: Dec 3 -> Dec 8 (booked +12%) -> Dec 14 re-buy
  (
    '2128366587203952799',
    'https://x.com/rlnarayanan/status/2128366587203952799',
    'rlnarayanan', 'HCLTECH', 'NSE', 'INR', 'BUY', 'CLOSED',
    '2026-12-03', '2026-12-08', 1384.00, 1384.00, NULL, 'none',
    NULL, NULL, 13.00, 18.00,
    4.0, 6.0, '4-6 months',
    'tactical_swing', FALSE,
    'Entry ₹1,384 referenced in Dec 7 update; booked ~12% (approx ₹160) on Dec 8 in 4 trading days.',
    'Buy HCLTECH for 13-18% upside in 4-6 months time frame'
  ),
  (
    '2130168669376561379',
    'https://x.com/rlnarayanan/status/2130168669376561379',
    'rlnarayanan', 'HCLTECH', 'NSE', 'INR', 'BOOK_PROFIT', 'CLOSED',
    '2026-12-08', '2026-12-08', 1544.00, 1544.00, NULL, 'none',
    NULL, NULL, 12.00, 12.00,
    0.1, 0.2, '4 trading days',
    'tactical_swing', FALSE,
    'Early profit booking after +12% (~₹160) rally from ₹1,384.',
    'A good day to book profits 12% on HCLTech in 4 trading days / Book profit Approx ₹160'
  ),
  (
    '2132376523521102264',
    'https://x.com/rlnarayanan/status/2132376523521102264',
    'rlnarayanan', 'HCLTECH', 'NSE', 'INR', 'RE_BUY', 'OPEN',
    '2026-12-14', '2026-12-14', 1510.00, 1527.00, NULL, 'none',
    NULL, NULL, 22.00, 29.00,
    6.0, 8.0, '6-8 months',
    'tactical_swing', FALSE,
    'Re-entry after booking 12% prior swing. Currently underwater vs entry.',
    'Buy HCLTECH again for 22-29% upside from here / Buying range ₹1510-1527 / We have already booked 12% in this stock / Holding time 6-8 months'
  ),

  -- Adani Power: Dec 8, 2026
  (
    '2130226368474743291',
    'https://x.com/rlnarayanan/status/2130226368474743291',
    'rlnarayanan', 'ADANIPOWER', 'NSE', 'INR', 'BUY', 'OPEN',
    '2026-12-08', '2026-12-08', 184.00, 186.00, NULL, 'none',
    386.00, 386.00, NULL, NULL,
    24.0, 32.0, '24-32 months',
    'structural_compounder', FALSE,
    'Power deficit thesis: ₹15/unit post-sunset electricity.',
    'Buy Adanipower for a target of ₹386 / CMP-184-186 / Holding time 24-32 months'
  ),

  -- Tata Steel: Nov 23, 2026
  (
    '2124790370139800011',
    'https://x.com/rlnarayanan/status/2124790370139800011',
    'rlnarayanan', 'TATASTEEL', 'NSE', 'INR', 'BUY', 'OPEN',
    '2026-11-23', '2026-11-23', 158.00, 163.00, 148.00, 'weekly close',
    280.00, 280.00, NULL, NULL,
    24.0, 24.0, '24 months',
    'structural_compounder', FALSE,
    'Weekly close stop at ₹148 vs ₹280 target (~9.5:1 R:R).',
    'Buy Tata steel at ₹158-163 range / For a target of ₹280 / 24 months hold / Stop at ₹148 on a weekly close'
  ),

  -- Alembic Ltd: SOTP deep value (Oct 21, 2026)
  (
    '2112869229645250809',
    'https://x.com/rlnarayanan/status/2112869229645250809',
    'rlnarayanan', 'ALEMBICLTD', 'NSE', 'INR', 'DEEP_VALUE', 'OPEN',
    '2026-10-21', '2026-11-09', 96.00, 96.00, NULL, 'none',
    159.00, 180.00, NULL, NULL,
    36.0, 48.0, 'to 2030 (conservative)',
    'deep_value_sotp', FALSE,
    'Mcap ₹2,460 Cr vs ~₹4,710 Cr in two listed holdings. Stretch target ₹300-360 with land unlock.',
    'WHY ALEMBIC LTD? ₹2,460 crore market capitalisation. Approximately ₹4,710 crore in just two listed investments.'
  ),

  -- PVR INOX: Dec 18, 2026 profit book (original rec Dec 15, 2025)
  (
    '2133780907488428229',
    'https://x.com/rlnarayanan/status/2133780907488428229',
    'rlnarayanan', 'PVRINOX', 'NSE', 'INR', 'BOOK_PROFIT', 'CLOSED',
    '2025-12-15', '2026-12-18', 1114.65, 1114.65, NULL, 'none',
    1750.00, 1750.00, 57.00, 57.00,
    12.0, 12.0, '12 months',
    'tactical_swing', FALSE,
    'Booked profit at ₹1,750 (+57% in 12 months from Dec 15, 2025 recommendation). Verified Bhavcopy: ₹1,086.60 -> ₹1,712.70 (+57.62%).',
    'PVRINOX / 12 months we have got 57% returns / Hold upto December and we have got ₹1750 today / Book profits'
  )
ON CONFLICT (x_post_id) DO UPDATE SET
  last_updated_date = EXCLUDED.last_updated_date,
  status = EXCLUDED.status,
  notes = EXCLUDED.notes,
  raw_text = EXCLUDED.raw_text;

-- Latest NSE price snapshots (2026-12-24 close via nse-bhavcopy)
INSERT INTO price_snapshots (
  symbol, exchange, snapshot_date, open_price, high_price, low_price, close_price, pct_change, volume, source
) VALUES
  ('NIFTYBEES',  'NSE', '2026-12-24', 290.12, 291.98, 288.20,  288.53, -0.64,  6411711, 'nse-bhavcopy'),
  ('RELIANCE',   'NSE', '2026-12-24', 1235.00, 1235.60, 1223.00, 1228.80, -0.50,  8846107, 'nse-bhavcopy'),
  ('HCLTECH',    'NSE', '2026-12-24', 1426.00, 1430.60, 1385.80, 1394.00, -2.18,  1514113, 'nse-bhavcopy'),
  ('ADANIPOWER', 'NSE', '2026-12-24', 190.00, 195.50, 188.59,  191.00,  0.92, 40417575, 'nse-bhavcopy'),
  ('TATASTEEL',  'NSE', '2026-12-24', 159.32, 160.10, 157.76,  158.41, -0.57, 14133897, 'nse-bhavcopy'),
  ('PVRINOX',    'NSE', '2026-12-24', 1696.00, 1707.90, 1608.30, 1617.60, -3.46,   544979, 'nse-bhavcopy'),
  ('ALEMBICLTD', 'NSE', '2026-12-24', 112.69, 113.50, 108.37,  109.11, -3.18,   740337, 'nse-bhavcopy')
ON CONFLICT (symbol, exchange, snapshot_date) DO UPDATE SET
  close_price = EXCLUDED.close_price,
  pct_change = EXCLUDED.pct_change,
  volume = EXCLUDED.volume;

-- India-EU FTA Article Watchlist (Dec 16, 2026)
INSERT INTO watchlist_themes (theme, tier, sector, symbol, source_url, added_date, notes) VALUES
  ('India-EU FTA', 'Tier 1', 'Textiles & Apparel', 'PDSL', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', '~71% EU revenue'),
  ('India-EU FTA', 'Tier 1', 'Textiles & Apparel', 'GOKEX', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', '~33% EU revenue'),
  ('India-EU FTA', 'Tier 1', 'Textiles & Apparel', 'KPRMILL', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', '~24% EU revenue'),
  ('India-EU FTA', 'Tier 1', 'Textiles & Apparel', 'VTL', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', '~23% EU revenue'),
  ('India-EU FTA', 'Tier 1', 'Textiles & Apparel', 'WELSPUNLIV', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', '~21% EU revenue'),
  ('India-EU FTA', 'Tier 1', 'Textiles & Apparel', 'TRIDENT', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', '~19% EU revenue'),
  ('India-EU FTA', 'Tier 1', 'Marine & Seafood', 'APEX', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', '~30% EU revenue'),
  ('India-EU FTA', 'Tier 1', 'Marine & Seafood', 'AVANTIFEED', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', '~17% EU revenue'),
  ('India-EU FTA', 'Tier 1', 'Leather & Footwear', 'SUPERHOUSE', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', 'Direct tariff winner'),
  ('India-EU FTA', 'Tier 1', 'Gems & Jewellery', 'VAIBHAVGBL', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', 'Direct tariff winner'),
  ('India-EU FTA', 'Tier 1', 'Gems & Jewellery', 'GOLDIAM', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', 'Direct tariff winner'),
  ('India-EU FTA', 'Tier 2', 'Auto Components', 'BHARATFORG', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', '~35% EU revenue'),
  ('India-EU FTA', 'Tier 2', 'Auto Components', 'MOTHERSON', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', '~31% EU revenue'),
  ('India-EU FTA', 'Tier 2', 'Auto Components', 'ENDURANCE', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', '~23% EU revenue'),
  ('India-EU FTA', 'Tier 2', 'Auto Components', 'SONACOMS', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', '~22% EU revenue'),
  ('India-EU FTA', 'Tier 2', 'Pharma & CRDMO', 'INDOCO', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', '~49% EU revenue'),
  ('India-EU FTA', 'Tier 2', 'Pharma & CRDMO', 'DIVISLAB', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', '~33% EU revenue'),
  ('India-EU FTA', 'Tier 2', 'Pharma & CRDMO', 'AUROPHARMA', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', '~30% EU revenue'),
  ('India-EU FTA', 'Tier 2', 'Pharma & CRDMO', 'HIKAL', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', '~28% EU revenue'),
  ('India-EU FTA', 'Tier 2', 'Pharma & CRDMO', 'GLAND', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', '~20% EU revenue'),
  ('India-EU FTA', 'Tier 2', 'Speciality Chemicals', 'PIIND', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', 'Antique pick'),
  ('India-EU FTA', 'Tier 2', 'Speciality Chemicals', 'SRF', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', 'Antique pick'),
  ('India-EU FTA', 'Tier 2', 'Speciality Chemicals', 'UPL', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', 'Antique pick'),
  ('India-EU FTA', 'Tier 2', 'Speciality Chemicals', 'RALLIS', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', 'Antique pick'),
  ('India-EU FTA', 'Tier 2', 'Speciality Chemicals', 'SUMICHEM', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', 'Antique pick'),
  ('India-EU FTA', 'Tier 3', 'IT Services', 'HCLTECH', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', '>30% EU revenue'),
  ('India-EU FTA', 'Tier 3', 'IT Services', 'COFORGE', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', '>30% EU revenue'),
  ('India-EU FTA', 'Tier 3', 'IT Services', 'TCS', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', '>30% EU revenue'),
  ('India-EU FTA', 'Tier 3', 'Power & Capex', 'ABB', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', 'Quiet compounder'),
  ('India-EU FTA', 'Tier 3', 'Power & Capex', 'POWERINDIA', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', 'Quiet compounder'),
  ('India-EU FTA', 'Tier 3', 'Power & Capex', 'GVT&D', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', 'Quiet compounder'),
  ('India-EU FTA', 'Tier 3', 'Power & Capex', 'APARINDS', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', 'Quiet compounder'),
  ('India-EU FTA', 'Tier 3', 'Steel (Carbon-tax hedged)', 'JSWSTEEL', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', 'Decarbonising steel'),
  ('India-EU FTA', 'Tier 3', 'Steel (Carbon-tax hedged)', 'JSL', 'https://x.com/rlnarayanan/status/2133243886839718343', '2026-12-16', 'Decarbonising steel')
ON CONFLICT (theme, symbol) DO UPDATE SET
  tier = EXCLUDED.tier,
  sector = EXCLUDED.sector,
  notes = EXCLUDED.notes;
