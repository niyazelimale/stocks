export type MarketId = "NSE" | "NASDAQ";

export interface MarketMeta {
  id: MarketId;
  label: string;
  currency: "INR" | "USD";
  currency_symbol: string;
  locale: string;
  index_label: string;
  vix_label: string;
  vix_panic_threshold: number;
  cash_etf: string;
  universe: string;
}

export interface CalibrationAlert {
  market: MarketId;
  is_due: boolean;
  is_due_soon: boolean;
  is_snoozed: boolean;
  reminder_active: boolean;
  days_until_due: number;
  next_due_date: string;
  health_status: string;
  active_vix_threshold: number;
}

export interface GlobalSummary {
  usdinr_rate: number;
  nse_total_inr: number;
  nse_open_slots: number;
  nse_max_slots: number;
  nasdaq_total_usd: number;
  nasdaq_open_slots: number;
  nasdaq_max_slots: number;
  total_capital_inr: number;
  total_capital_usd: number;
  combined_value_inr: number;
  combined_value_usd: number;
  combined_unrealized_inr: number;
  combined_realized_inr: number;
  combined_cash_inr: number;
  total_open_slots: number;
  total_max_slots: number;
  calibration_alerts?: CalibrationAlert[];
}

export interface Settings {
  market?: MarketId;
  capital: number;
  capital_inr: number;
  max_slots: number;
  risk_pct_a: number;
  risk_pct_b: number;
  universe: string;
  cash_apr_pct: number;
  vix_panic_threshold?: number;
  calibration_interval_days?: number;
}

export interface CalibrationSweepRow {
  threshold: number;
  trades: number;
  win_pct: number;
  avg_ret_pct: number;
  pf: number;
  max_dd_pct: number;
  is_current: boolean;
  is_recommended: boolean;
}

export interface CalibrationRollingRow {
  engine: string;
  window: string;
  trades: number;
  win_pct: number;
  avg_ret_pct: number;
  pf: number;
  max_dd_pct: number;
}

export interface CalibrationReport {
  market: MarketId;
  run_at: string;
  elapsed_sec: number;
  health_status: "HEALTHY" | "WATCH" | "DRIFT_WARNING" | string;
  prev_vix_threshold: number;
  recommended_vix_threshold: number;
  change_recommended: boolean;
  vix_label: string;
  index_label: string;
  cash_etf: string;
  vix_distribution: {
    current: number | null;
    p50_5y: number | null;
    p75_5y: number | null;
    p90_5y: number | null;
    p95_5y: number | null;
    max_5y: number | null;
    p50_all: number | null;
    p75_all: number | null;
    p90_all: number | null;
    p95_all: number | null;
    max_all: number | null;
    bars_all: number;
    bars_5y: number;
  };
  vix_sweep: CalibrationSweepRow[];
  rolling_health: CalibrationRollingRow[];
  freshness: {
    index_latest_date: string;
    index_age_days: number;
    total_stocks: number;
    stale_count: number;
    stale_symbols: Array<{ symbol: string; last_date: string; lag_days: number }>;
  };
  notes: string[];
}

export interface CalibrationHistoryRow {
  id: number;
  market: MarketId;
  run_at: string;
  applied: boolean;
  prev_vix_threshold: number;
  recommended_vix_threshold: number;
  applied_vix_threshold: number | null;
  health_status: string;
  stale_count: number;
}

export interface CalibrationStatus {
  ok?: boolean;
  market: MarketId;
  active_vix_threshold: number;
  interval_days: number;
  last_calibrated_at: string | null;
  days_since: number | null;
  days_until_due: number;
  next_due_date: string;
  is_due: boolean;
  is_due_soon: boolean;
  is_snoozed: boolean;
  snoozed_until: string;
  reminder_active: boolean;
  health_status: string;
  latest_report: CalibrationReport | null;
  history: CalibrationHistoryRow[];
}

export interface RegimeInfo {
  state: "STATE_1_NORMAL_OR_BULL" | "STATE_2_PANIC_OR_BEAR";
  active_engine: "A" | "B";
  active_engine_label: string;
  index_label?: string;
  vix_label?: string;
  vix_panic_threshold?: number;
  nifty_close: number | null;
  nifty_sma40: number | null;
  nifty_above_40w: boolean;
  india_vix: number | null;
  f7_regime: string | null;
  size_multiplier: number | null;
}

export interface ScannedStock {
  symbol: string;
  date: string;
  close: number;
  day_pct: number;
  unsafe_double_top: boolean;
  engine_a_verdict: string;
  engine_a_zz: number;
  engine_a_rs13w: number | null;
  engine_a_40wma: number | null;
  engine_a_above_40w: boolean | null;
  engine_a_upper_wick: number | null;
  engine_a_upper_body: number | null;
  engine_a_sl: number | null;
  engine_a_be: number | null;
  engine_a_qty: number;
  engine_a_notes: string;
  engine_b_verdict: string;
  engine_b_raw_verdict: string;
  engine_b_cross_vetoed: boolean;
  engine_b_score: number;
  engine_b_rsi14: number | null;
  engine_b_vs20d: number | null;
  engine_b_sl: number | null;
  engine_b_t1: number | null;
  engine_b_be: number;
  engine_b_qty: number;
}

export interface ScanPayload {
  ok: boolean;
  market?: MarketId;
  generated_at: string;
  elapsed_sec: number;
  ohlc_dir: string;
  as_of_date: string;
  regime: RegimeInfo;
  counts: {
    scanned: number;
    engine_a_breakouts: number;
    engine_b_f7_setups: number;
    unsafe_double_tops: number;
    cross_vetoed_unsafe: number;
  };
  engine_a_candidates: ScannedStock[];
  engine_b_candidates: ScannedStock[];
  all_scanned: ScannedStock[];
}

export interface Trade {
  id: number;
  market?: MarketId;
  symbol: string;
  engine: "A" | "B" | "MANUAL";
  status: "OPEN" | "CLOSED";
  entry_date: string;
  entry_price: number;
  qty: number;
  initial_sl: number | null;
  current_sl: number | null;
  be_trigger: number | null;
  peak_price: number | null;
  exit_date: string | null;
  exit_price: number | null;
  exit_reason: string | null;
  notes: string | null;
  created_at: string;
  latest_close?: number;
  latest_date?: string;
  invested_inr?: number;
  market_value_inr?: number;
  unrealized_pnl_inr?: number;
  unrealized_pnl_pct?: number;
  computed_peak?: number;
  be_armed?: boolean;
  suggested_trail_sl?: number;
  trail_upgrade_available?: boolean;
  stop_hit?: boolean;
  atr_used?: number | null;
  realized_pnl_inr?: number;
  realized_pnl_pct?: number;
}

export interface KPIs {
  market?: MarketId;
  currency?: "INR" | "USD";
  cash_etf?: string;
  capital_inr: number;
  slot_capital_inr: number;
  max_slots: number;
  open_slots: number;
  free_slots: number;
  invested_inr: number;
  market_value_inr: number;
  unrealized_pnl_inr: number;
  unrealized_pnl_pct: number;
  realized_pnl_inr: number;
  closed_count: number;
  win_rate_pct: number;
  liquidbees_inr: number;
  est_annual_liquid_inr: number;
}

export interface OverviewResponse {
  ok: boolean;
  market: MarketId;
  market_meta: MarketMeta;
  settings: Settings;
  kpis: KPIs;
  open_trades: Trade[];
  closed_trades: Trade[];
  scan: ScanPayload;
  calibration?: CalibrationStatus;
  global_summary: GlobalSummary;
}

export interface ChartBar {
  time: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  sma40?: number | null;
  sma20?: number | null;
  sma200?: number | null;
}

export interface StockDetailResponse {
  ok: boolean;
  market?: MarketId;
  symbol: string;
  latest_date: string;
  latest_close: number;
  weekly_bars: ChartBar[];
  daily_bars: ChartBar[];
  engine_a: Record<string, any> | null;
  engine_b: Record<string, any> | null;
  trades: Trade[];
}

export interface BacktestResponse {
  ok: boolean;
  market?: MarketId;
  generated_from: string;
  correlation_note: string;
  nifty_buy_and_hold: { total_pct: number; cagr_pct: number; period: string };
  paired_portfolios_0_cash: Array<Record<string, any>>;
  paired_portfolios_liquidbees: Array<Record<string, any>>;
  unsafe_veto_ab: Array<Record<string, any>>;
  engine_b_vix_sensitivity?: Array<Record<string, any>>;
  market_cap_buckets_snt: Array<Record<string, any>>;
  market_cap_buckets_f7: Array<Record<string, any>>;
  year_by_year_snt: Array<Record<string, any>>;
}

export interface NewsItem {
  id: string;
  category: "PORTFOLIO" | "SCANNER" | "MACRO" | "STOCK" | string;
  symbol: string | null;
  title: string;
  publisher: string;
  link: string;
  published_ts: number;
  published_at: string;
}

export interface MarketNewsResponse {
  ok: boolean;
  market: MarketId;
  fetched_at: string;
  counts: {
    total: number;
    portfolio: number;
    scanner: number;
    macro: number;
  };
  portfolio_symbols: string[];
  scanner_symbols: string[];
  items: NewsItem[];
}

export interface SymbolNewsResponse {
  ok: boolean;
  market: MarketId;
  symbol: string;
  fetched_at: string;
  items: NewsItem[];
}

export interface SyncInfoResponse {
  ok: boolean;
  port: number;
  host: string;
  is_lan_mode: boolean;
  lan_ip: string | null;
  lan_url: string | null;
  tailscale_ip: string | null;
  tailscale_url: string | null;
  sync_pin: string;
}

export interface SyncBundle {
  ok: boolean;
  synced_at: string;
  global_summary: GlobalSummary;
  markets: {
    NSE: {
      overview: OverviewResponse;
      backtests: BacktestResponse;
      news?: MarketNewsResponse;
    };
    NASDAQ: {
      overview: OverviewResponse;
      backtests: BacktestResponse;
      news?: MarketNewsResponse;
    };
  };
}

export type SyncOpType =
  | "CREATE_TRADE"
  | "SELL_TRADE"
  | "PATCH_TRADE"
  | "DELETE_TRADE"
  | "UPDATE_SETTINGS";

export interface PendingSyncOp {
  client_op_id: string;
  type: SyncOpType;
  market: MarketId;
  payload: Record<string, any>;
  queued_at: string;
  summary: string;
}

export interface SyncConfig {
  serverUrl: string;
  pin: string;
}
