-- PostgreSQL schema for tracking @rlnarayanan stock calls, price snapshots, and themes.

CREATE TABLE IF NOT EXISTS calls (
  id                  BIGSERIAL PRIMARY KEY,
  x_post_id           TEXT UNIQUE,
  source_url          TEXT,
  handle              TEXT NOT NULL DEFAULT 'rlnarayanan',
  symbol              TEXT NOT NULL,
  exchange            TEXT NOT NULL DEFAULT 'NSE',
  currency            TEXT NOT NULL DEFAULT 'INR',
  action              TEXT NOT NULL CHECK (
                        action IN (
                          'BUY', 'RE_BUY', 'BOOK_PROFIT', 'EXIT',
                          'HOLD_LONG', 'ACCUMULATE', 'SHORT',
                          'DEEP_VALUE', 'MENTION'
                        )
                      ),
  status              TEXT NOT NULL DEFAULT 'OPEN' CHECK (
                        status IN ('OPEN', 'CLOSED', 'ACCUMULATING', 'WATCHLIST')
                      ),
  call_date           DATE NOT NULL,
  last_updated_date   DATE,
  entry_low           NUMERIC(14, 2),
  entry_high          NUMERIC(14, 2),
  entry_mid           NUMERIC(14, 2) GENERATED ALWAYS AS (
                        CASE
                          WHEN entry_low IS NOT NULL AND entry_high IS NOT NULL
                            THEN ROUND((entry_low + entry_high) / 2.0, 2)
                          ELSE COALESCE(entry_low, entry_high)
                        END
                      ) STORED,
  stop_loss           NUMERIC(14, 2),
  stop_loss_type      TEXT,
  target_price_low    NUMERIC(14, 2),
  target_price_high   NUMERIC(14, 2),
  target_pct_low      NUMERIC(8, 2),
  target_pct_high     NUMERIC(8, 2),
  duration_min_months NUMERIC(6, 1),
  duration_max_months NUMERIC(6, 1),
  duration_raw        TEXT,
  archetype           TEXT,
  has_promo_funnel    BOOLEAN NOT NULL DEFAULT FALSE,
  notes               TEXT,
  raw_text            TEXT,
  created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_calls_symbol ON calls (symbol);
CREATE INDEX IF NOT EXISTS idx_calls_call_date ON calls (call_date DESC);
CREATE INDEX IF NOT EXISTS idx_calls_status ON calls (status);

CREATE TABLE IF NOT EXISTS price_snapshots (
  id            BIGSERIAL PRIMARY KEY,
  symbol        TEXT NOT NULL,
  exchange      TEXT NOT NULL DEFAULT 'NSE',
  snapshot_date DATE NOT NULL,
  open_price    NUMERIC(14, 2),
  high_price    NUMERIC(14, 2),
  low_price     NUMERIC(14, 2),
  close_price   NUMERIC(14, 2) NOT NULL,
  pct_change    NUMERIC(8, 2),
  volume        BIGINT,
  source        TEXT NOT NULL DEFAULT 'nse-bhavcopy',
  created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (symbol, exchange, snapshot_date)
);

CREATE INDEX IF NOT EXISTS idx_price_snapshots_symbol_date
  ON price_snapshots (symbol, exchange, snapshot_date DESC);

CREATE TABLE IF NOT EXISTS watchlist_themes (
  id         BIGSERIAL PRIMARY KEY,
  theme      TEXT NOT NULL,
  tier       TEXT,
  sector     TEXT,
  symbol     TEXT NOT NULL,
  source_url TEXT,
  added_date DATE,
  notes      TEXT,
  UNIQUE (theme, symbol)
);

CREATE OR REPLACE VIEW v_calls_summary AS
WITH latest_prices AS (
  SELECT DISTINCT ON (symbol, exchange)
    symbol,
    exchange,
    snapshot_date,
    close_price,
    pct_change
  FROM price_snapshots
  ORDER BY symbol, exchange, snapshot_date DESC
),
enriched AS (
  SELECT
    c.id,
    c.symbol,
    c.exchange,
    c.currency,
    c.action,
    c.status,
    c.call_date,
    c.entry_low,
    c.entry_high,
    c.entry_mid,
    c.stop_loss,
    c.stop_loss_type,
    COALESCE(
      c.target_price_low,
      CASE
        WHEN c.entry_mid IS NOT NULL AND c.target_pct_low IS NOT NULL
          THEN ROUND(c.entry_mid * (1.0 + c.target_pct_low / 100.0), 2)
      END
    ) AS implied_target_low,
    COALESCE(
      c.target_price_high,
      CASE
        WHEN c.entry_mid IS NOT NULL AND c.target_pct_high IS NOT NULL
          THEN ROUND(c.entry_mid * (1.0 + c.target_pct_high / 100.0), 2)
      END
    ) AS implied_target_high,
    c.target_pct_low,
    c.target_pct_high,
    c.duration_min_months,
    c.duration_max_months,
    c.duration_raw,
    c.archetype,
    c.has_promo_funnel,
    lp.close_price AS latest_close,
    lp.snapshot_date AS latest_price_date,
    lp.pct_change AS latest_day_pct,
    c.source_url,
    c.notes
  FROM calls c
  LEFT JOIN latest_prices lp
    ON lp.symbol = c.symbol
   AND lp.exchange = c.exchange
)
SELECT
  e.*,
  CASE
    WHEN e.entry_mid IS NOT NULL AND e.latest_close IS NOT NULL AND e.entry_mid > 0
      THEN ROUND(((e.latest_close - e.entry_mid) / e.entry_mid) * 100.0, 2)
  END AS return_pct,
  CASE
    WHEN e.implied_target_low IS NOT NULL AND e.latest_close IS NOT NULL AND e.latest_close > 0
      THEN ROUND(((e.implied_target_low - e.latest_close) / e.latest_close) * 100.0, 2)
  END AS upside_remaining_pct,
  CASE
    WHEN e.entry_mid IS NOT NULL AND e.stop_loss IS NOT NULL AND e.entry_mid > e.stop_loss
      THEN ROUND(((e.entry_mid - e.stop_loss) / e.entry_mid) * 100.0, 2)
  END AS risk_pct,
  CASE
    WHEN e.entry_mid IS NOT NULL AND e.implied_target_low IS NOT NULL AND e.entry_mid > 0
      THEN ROUND(((e.implied_target_low - e.entry_mid) / e.entry_mid) * 100.0, 2)
  END AS reward_pct,
  CASE
    WHEN e.entry_mid IS NOT NULL
     AND e.stop_loss IS NOT NULL
     AND e.implied_target_low IS NOT NULL
     AND e.entry_mid > e.stop_loss
      THEN ROUND(
        ((e.implied_target_low - e.entry_mid) / (e.entry_mid - e.stop_loss)),
        2
      )
  END AS risk_reward_ratio,
  CASE
    WHEN e.status = 'CLOSED' THEN 'CLOSED'
    WHEN e.entry_mid IS NULL OR e.latest_close IS NULL THEN 'TRACKING'
    WHEN e.stop_loss IS NOT NULL AND e.latest_close <= e.stop_loss * 1.02 THEN 'NEAR_OR_BELOW_STOP'
    WHEN e.latest_close >= e.entry_mid THEN 'PROFIT'
    ELSE 'UNDERWATER'
  END AS position_state,
  (CURRENT_DATE - e.call_date) AS days_since_call
FROM enriched e;
