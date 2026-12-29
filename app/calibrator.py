#!/usr/bin/env python3
"""
Built-in Quantitative Self-Calibration & Reminder Engine (Zero-AI, Zero extra deps).

Periodically audits live market regime distributions, sweeps Engine B (STRICT F7)
VIX panic thresholds with anti-overfitting rules, checks rolling 1Y / 3Y edge health
for Engine A (stocksntrends v1.1) and Engine B (nse-stock-analyzer v2.4 F7), and
audits OHLC universe freshness / stale tickers.

Persists calibration audit logs to SQLite (`data/portfolio.db`) and tracks
overdue reminders per market (`NSE` | `NASDAQ`).

CLI usage:
  python3 app/calibrator.py --market ALL --status
  python3 app/calibrator.py --market ALL --run
  python3 app/calibrator.py --market NASDAQ --run --apply
  python3 app/calibrator.py --market ALL --status --quiet-reminders
"""

from __future__ import annotations

import argparse
import bisect
import datetime as dtmod
import json
import math
import sqlite3
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"
DB_PATH = DATA_DIR / "portfolio.db"
NSE_FALLBACK_OHLC_DIR = Path(
    "/Users/niyazea/.gemini/antigravity/brain/a7248dd2-16e1-448e-b74e-39c4d0865458/scratch/yf_10y"
)

sys.path.insert(0, str(REPO_ROOT / ".agents" / "skills" / "stocksntrends" / "scripts"))
sys.path.insert(0, str(REPO_ROOT / ".agents" / "skills" / "nse-stock-analyzer" / "scripts"))

import snt_analyzer  # noqa: E402

DATA_DIR.mkdir(parents=True, exist_ok=True)

_RESERVED_STEMS = {"NIFTY50", "INDIAVIX", "NIFTY_50", "INDIA_VIX", "NDX", "VIX", "USDINR"}

MARKET_CAL_CFG: Dict[str, Dict[str, Any]] = {
    "NSE": {
        "index_file": "NIFTY50.json",
        "vix_file": "INDIAVIX.json",
        "index_label": "Nifty 50",
        "vix_label": "India VIX",
        "cash_etf": "LIQUIDBEES",
        "default_vix_threshold": 25.0,
        "candidates": [20.0, 22.0, 25.0, 28.0, 30.0],
    },
    "NASDAQ": {
        "index_file": "NDX.json",
        "vix_file": "VIX.json",
        "index_label": "NASDAQ-100",
        "vix_label": "CBOE VIX",
        "cash_etf": "SGOV",
        "default_vix_threshold": 32.0,
        "candidates": [25.0, 28.0, 30.0, 32.0, 35.0, 38.0],
    },
}

DEFAULT_INTERVAL_DAYS = 90
SLIPPAGE_SIDE = 0.0015  # 15 bps per side (matches backtest scripts)

_DB_LOCK = threading.Lock()


def norm_market(raw: Optional[str]) -> str:
    m = (raw or "NSE").strip().upper()
    return m if m in MARKET_CAL_CFG else "NSE"


def get_ohlc_dir(market: str) -> Path:
    m = norm_market(market)
    if m == "NASDAQ":
        d = DATA_DIR / "ohlc" / "nasdaq"
        d.mkdir(parents=True, exist_ok=True)
        return d
    d_nse = DATA_DIR / "ohlc" / "nse"
    if d_nse.exists() and len(list(d_nse.glob("*.json"))) >= 10:
        return d_nse
    d_legacy = DATA_DIR / "ohlc"
    if d_legacy.exists() and (d_legacy / "NIFTY50.json").exists():
        return d_legacy
    return NSE_FALLBACK_OHLC_DIR


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def init_calibration_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS market_settings (
          market TEXT NOT NULL,
          key TEXT NOT NULL,
          value TEXT NOT NULL,
          PRIMARY KEY (market, key)
        );
        CREATE TABLE IF NOT EXISTS calibration_runs (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          market TEXT NOT NULL,
          run_at TEXT NOT NULL,
          applied INTEGER NOT NULL DEFAULT 0,
          prev_vix_threshold REAL NOT NULL,
          recommended_vix_threshold REAL NOT NULL,
          applied_vix_threshold REAL,
          health_status TEXT NOT NULL,
          stale_count INTEGER NOT NULL DEFAULT 0,
          summary_json TEXT NOT NULL
        );
        """
    )
    for m, cfg in MARKET_CAL_CFG.items():
        defaults = {
            "vix_panic_threshold": str(cfg["default_vix_threshold"]),
            "calibration_interval_days": str(DEFAULT_INTERVAL_DAYS),
            "calibration_snoozed_until": "",
        }
        for k, v in defaults.items():
            conn.execute(
                "INSERT OR IGNORE INTO market_settings (market, key, value) VALUES (?, ?, ?)",
                (m, k, v),
            )
    conn.commit()


def _ensure_db() -> sqlite3.Connection:
    conn = _connect()
    init_calibration_tables(conn)
    return conn


def _read_cal_settings(conn: sqlite3.Connection, market: str) -> Dict[str, Any]:
    cfg = MARKET_CAL_CFG[market]
    rows = conn.execute(
        "SELECT key, value FROM market_settings WHERE market=? AND key IN ('vix_panic_threshold', 'calibration_interval_days', 'calibration_snoozed_until', 'cash_apr_pct')",
        (market,),
    ).fetchall()
    raw = {r["key"]: r["value"] for r in rows}
    try:
        vix_th = float(raw.get("vix_panic_threshold") or cfg["default_vix_threshold"])
    except ValueError:
        vix_th = float(cfg["default_vix_threshold"])
    try:
        interval = int(float(raw.get("calibration_interval_days") or DEFAULT_INTERVAL_DAYS))
    except ValueError:
        interval = DEFAULT_INTERVAL_DAYS
    interval = max(7, min(365, interval))
    snoozed_until = str(raw.get("calibration_snoozed_until") or "").strip()
    return {
        "vix_panic_threshold": vix_th,
        "calibration_interval_days": interval,
        "calibration_snoozed_until": snoozed_until,
        "cash_apr_pct": raw.get("cash_apr_pct"),
    }


def _percentile(sorted_vals: List[float], q: float) -> Optional[float]:
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 2)
    pos = (len(sorted_vals) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return round(sorted_vals[lo], 2)
    frac = pos - lo
    return round(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac, 2)


def _compute_trade_stats(trades: List[Tuple[str, float]]) -> Dict[str, Any]:
    """trades: list of (entry_date, return_decimal)."""
    if not trades:
        return {
            "trades": 0,
            "win_pct": 0.0,
            "avg_ret_pct": 0.0,
            "pf": 0.0,
            "max_dd_pct": 0.0,
        }
    ordered = sorted(trades, key=lambda x: x[0])
    rets = [r for _, r in ordered]
    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r < 0]
    win_pct = (len(wins) / len(rets)) * 100.0
    avg_ret_pct = (sum(rets) / len(rets)) * 100.0
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    pf = (gross_win / gross_loss) if gross_loss > 1e-12 else (99.0 if gross_win > 0 else 0.0)

    # Sequential equity curve (10% per trade weight, matches backtest_nasdaq100_10y.py)
    eq = 100.0
    peak = 100.0
    max_dd = 0.0
    for r in rets:
        eq *= max(0.05, 1.0 + r * 0.10)
        if eq > peak:
            peak = eq
        dd = (eq / peak) - 1.0
        if dd < max_dd:
            max_dd = dd

    return {
        "trades": len(rets),
        "win_pct": round(win_pct, 1),
        "avg_ret_pct": round(avg_ret_pct, 2),
        "pf": round(min(pf, 99.0), 2),
        "max_dd_pct": round(max_dd * 100.0, 2),
    }


def _precompute_stock_daily(rows: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    n = len(rows)
    if n < 60:
        return None

    dates: List[str] = []
    opens: List[float] = []
    highs: List[float] = []
    lows: List[float] = []
    closes: List[float] = []
    for r in rows:
        dates.append(str(r["date"]))
        opens.append(float(r["open"]))
        highs.append(float(r["high"]))
        lows.append(float(r["low"]))
        closes.append(float(r["close"]))

    # Wilder RSI(14) matching analyzer.py
    rsi14: List[Optional[float]] = [None] * n
    if n >= 15:
        gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, 15)]
        losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, 15)]
        avg_g = sum(gains) / 14.0
        avg_l = sum(losses) / 14.0
        rsi14[14] = 100.0 if avg_l == 0 else (100.0 - 100.0 / (1.0 + avg_g / avg_l))
        for i in range(15, n):
            diff = closes[i] - closes[i - 1]
            avg_g = (avg_g * 13.0 + max(diff, 0.0)) / 14.0
            avg_l = (avg_l * 13.0 + max(-diff, 0.0)) / 14.0
            rsi14[i] = 100.0 if avg_l == 0 else (100.0 - 100.0 / (1.0 + avg_g / avg_l))

    # Wilder ATR(14) matching analyzer.py
    atr14: List[Optional[float]] = [None] * n
    if n >= 15:
        trs = [0.0] * n
        for i in range(1, n):
            pc = closes[i - 1]
            trs[i] = max(highs[i] - lows[i], abs(highs[i] - pc), abs(lows[i] - pc))
        atr = sum(trs[1:15]) / 14.0
        atr14[14] = atr
        for i in range(15, n):
            atr = (atr * 13.0 + trs[i]) / 14.0
            atr14[i] = atr

    # Prefix sums for fast SMA20 and SMA200
    psum = [0.0] * (n + 1)
    for i in range(n):
        psum[i + 1] = psum[i] + closes[i]
    sma20: List[Optional[float]] = [None] * n
    sma200: List[Optional[float]] = [None] * n
    for i in range(n):
        if i >= 19:
            sma20[i] = (psum[i + 1] - psum[i - 19]) / 20.0
        if i >= 199:
            sma200[i] = (psum[i + 1] - psum[i - 199]) / 200.0

    # Corporate-action distortion check in trailing 200-bar window (matches analyzer.py)
    bad_bar = [0] * n
    for i in range(n):
        if closes[i] <= 0:
            bad_bar[i] = 1
        elif i >= 1:
            if closes[i - 1] <= 0:
                bad_bar[i] = 1
            else:
                pct = (closes[i] / closes[i - 1] - 1.0) * 100.0
                if pct <= -20.0 or pct >= 50.0:
                    bad_bar[i] = 1
    bad_psum = [0] * (n + 1)
    for i in range(n):
        bad_psum[i + 1] = bad_psum[i] + bad_bar[i]
    ca_bad_200 = [False] * n
    for i in range(n):
        start = max(0, i - 199)
        if (bad_psum[i + 1] - bad_psum[start]) > 0:
            ca_bad_200[i] = True

    return {
        "n": n,
        "dates": dates,
        "opens": opens,
        "highs": highs,
        "lows": lows,
        "closes": closes,
        "rsi14": rsi14,
        "atr14": atr14,
        "sma20": sma20,
        "sma200": sma200,
        "ca_bad_200": ca_bad_200,
    }


def _simulate_f7_for_threshold(
    stocks: List[Dict[str, Any]],
    vix_dates: List[str],
    vix_map: Dict[str, float],
    threshold: float,
) -> List[Tuple[str, float]]:
    """
    Returns list of (entry_date, net_return_decimal) across all stocks.
    Matches sim_paired_10y.py & backtest_nasdaq100_10y.py:
      - Next-bar open entry with 15 bps slippage/side
      - Initial SL = entry - 2.0 * ATR(14)
      - Breakeven floor (+0.2% net over slip-adjusted entry) armed at +6%
      - Trailing stop (peak - 2.0 * ATR(14)) activates ONLY after armed
      - Max hold 60 trading days
    """
    def _vix_on(dt: str) -> Optional[float]:
        if dt in vix_map:
            return vix_map[dt]
        if not vix_dates:
            return None
        idx = bisect.bisect_right(vix_dates, dt) - 1
        return vix_map[vix_dates[idx]] if idx >= 0 else None

    trades: List[Tuple[str, float]] = []
    for st in stocks:
        n = st["n"]
        dates = st["dates"]
        opens = st["opens"]
        highs = st["highs"]
        lows = st["lows"]
        closes = st["closes"]
        rsi14 = st["rsi14"]
        atr14 = st["atr14"]
        sma20 = st["sma20"]
        sma200 = st["sma200"]
        ca_bad = st["ca_bad_200"]

        i = 200
        while i < n - 2:
            if ca_bad[i]:
                i += 1
                continue
            r = rsi14[i]
            s20 = sma20[i]
            s200 = sma200[i]
            c = closes[i]
            if r is None or s20 is None or s200 is None or s20 <= 0 or c <= 0:
                i += 1
                continue
            if r < 22.0 or r > 32.0:
                i += 1
                continue
            vs_20 = (c / s20 - 1.0) * 100.0
            if vs_20 > -3.5:
                i += 1
                continue

            vix_val = _vix_on(dates[i])
            panic_ok = vix_val is not None and vix_val >= threshold
            uptrend_ok = c >= s200
            if not (panic_ok or uptrend_ok):
                i += 1
                continue

            atr_val = atr14[i] if (atr14[i] is not None and atr14[i] > 0) else (c * 0.02)
            ep = opens[i + 1] * (1.0 + SLIPPAGE_SIDE)
            if ep <= 0:
                i += 1
                continue
            sl = ep - 2.0 * atr_val
            if sl >= ep:
                i += 1
                continue

            peak = highs[i + 1]
            armed = False
            limit = min(i + 1 + 60, n - 1)
            exit_idx = limit
            exit_px = closes[limit] * (1.0 - SLIPPAGE_SIDE)

            j = i + 2
            while j <= limit:
                if lows[j] <= sl:
                    exit_idx = j
                    exit_px = sl * (1.0 - SLIPPAGE_SIDE)
                    break
                if highs[j] > peak:
                    peak = highs[j]
                if not armed and peak >= ep * 1.06:
                    armed = True
                    sl = max(sl, ep * 1.002)
                if armed:
                    cur_atr = atr14[j] if (atr14[j] is not None and atr14[j] > 0) else atr_val
                    sl = max(sl, peak - 2.0 * cur_atr)
                j += 1

            ret = (exit_px / ep) - 1.0
            trades.append((dates[i + 1], ret))
            i = exit_idx + 1

    return trades


def _simulate_engine_a_rolling(
    stock_series: List[Tuple[str, List[Dict[str, Any]]]],
    index_weeks: List[Dict[str, Any]],
    cutoff_3y_str: str,
) -> List[Tuple[str, float]]:
    """
    Fast rolling 3Y health check for Engine A (stocksntrends v1.1).
    Matches sim_paired_10y.py:
      - Pre-filters weeks where index < 40-WMA or stock < 40-WMA
      - Next-week open entry with 15 bps slippage/side
      - Initial SL = entry - 2.0 * W_ATR(14)
      - BE floor (+0.3%) armed at +10%; trail activates ONLY after armed
      - Max hold 52 weeks, 4-week cooldown after exit
    """
    if not index_weeks:
        return []

    idx_dates = [w["week_end_date"] for w in index_weeks]
    idx_closes = [w["close"] for w in index_weeks]
    idx_above_40w: List[bool] = [True] * len(index_weeks)
    psum_idx = [0.0] * (len(index_weeks) + 1)
    for k, val in enumerate(idx_closes):
        psum_idx[k + 1] = psum_idx[k] + val
        if k >= 39:
            sma40 = (psum_idx[k + 1] - psum_idx[k - 39]) / 40.0
            idx_above_40w[k] = val >= sma40

    trades: List[Tuple[str, float]] = []

    for sym, daily_rows in stock_series:
        weeks = snt_analyzer.resample_weekly(daily_rows)
        nw = len(weeks)
        if nw < 52:
            continue

        w_closes = [w["close"] for w in weeks]
        w_highs = [w["high"] for w in weeks]
        w_lows = [w["low"] for w in weeks]
        w_dates = [w["week_end_date"] for w in weeks]
        psum = [0.0] * (nw + 1)
        for k, val in enumerate(w_closes):
            psum[k + 1] = psum[k] + val

        raw_all = snt_analyzer.detect_raw_pivots(weeks, 2, 2, nw - 1)
        start_w = max(40, nw - 160)
        wi = start_w
        while wi < nw - 2:
            dt = w_dates[wi]
            if dt < cutoff_3y_str:
                wi += 1
                continue
            # Fast Guardrail 1 pre-filter: stock >= 40-WMA
            s_sma40 = (psum[wi + 1] - psum[wi - 39]) / 40.0
            if w_closes[wi] < s_sma40:
                wi += 1
                continue
            # Fast Guardrail 1 pre-filter: index >= 40-WMA
            ni = bisect.bisect_right(idx_dates, dt) - 1
            if ni < 39 or not idx_above_40w[ni]:
                wi += 1
                continue
            vis = [pv for pv in raw_all if pv["idx"] <= wi - 2]
            if len(vis) < 3:
                wi += 1
                continue
            pivs = snt_analyzer.filter_alternating_pivots(vis, 5.0)

            res = snt_analyzer.analyze_weeks(
                sym,
                weeks,
                t=wi,
                min_zz_req=2,
                negation_weeks=2,
                strict_body_wick=True,
                use_unsafe_veto=True,
                require_40wma=True,
                nifty_weeks=index_weeks,
                pivots_precomputed=pivs,
            )
            if not res or res.get("verdict") != "BREAKOUT_CONFIRMED":
                wi += 1
                continue

            ep = weeks[wi + 1]["open"] * (1.0 + SLIPPAGE_SIDE)
            if ep <= 0:
                wi += 1
                continue
            w_atr = snt_analyzer.calc_weekly_atr(weeks, wi, period=14)
            sl = ep - 2.0 * w_atr
            peak = w_highs[wi + 1]
            armed = False

            limit = min(wi + 1 + 52, nw - 1)
            exit_idx = limit
            exit_px = w_closes[limit] * (1.0 - SLIPPAGE_SIDE)
            wj = wi + 2
            while wj <= limit:
                if w_lows[wj] <= sl:
                    exit_idx = wj
                    exit_px = sl * (1.0 - SLIPPAGE_SIDE)
                    break
                if w_highs[wj] > peak:
                    peak = w_highs[wj]
                if not armed and peak >= ep * 1.10:
                    armed = True
                    sl = max(sl, ep * 1.003)
                if armed:
                    sl = max(sl, peak - 2.0 * snt_analyzer.calc_weekly_atr(weeks, wj, period=14))
                wj += 1

            ret = (exit_px / ep) - 1.0
            trades.append((weeks[wi + 1]["week_start_date"], ret))
            wi = exit_idx + 4

    return trades


def _history_row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "market": row["market"],
        "run_at": row["run_at"],
        "applied": bool(row["applied"]),
        "prev_vix_threshold": row["prev_vix_threshold"],
        "recommended_vix_threshold": row["recommended_vix_threshold"],
        "applied_vix_threshold": row["applied_vix_threshold"],
        "health_status": row["health_status"],
        "stale_count": row["stale_count"],
    }


def _build_status_locked(conn: sqlite3.Connection, market: str) -> Dict[str, Any]:
    m = norm_market(market)
    settings = _read_cal_settings(conn, m)
    interval = settings["calibration_interval_days"]
    snoozed_until = settings["calibration_snoozed_until"]

    rows = conn.execute(
        "SELECT * FROM calibration_runs WHERE market=? ORDER BY id DESC LIMIT 5",
        (m,),
    ).fetchall()
    applied_row = conn.execute(
        "SELECT * FROM calibration_runs WHERE market=? AND applied=1 ORDER BY id DESC LIMIT 1",
        (m,),
    ).fetchone()

    ref_row = applied_row or (rows[0] if rows else None)
    latest_row = rows[0] if rows else None

    today = dtmod.date.today()
    is_snoozed = False
    if snoozed_until:
        try:
            is_snoozed = dtmod.date.fromisoformat(snoozed_until) >= today
        except ValueError:
            is_snoozed = False

    if ref_row is not None:
        last_calibrated_at = ref_row["run_at"]
        try:
            ref_date = dtmod.date.fromisoformat(str(last_calibrated_at)[:10])
        except ValueError:
            ref_date = today
        days_since: Optional[int] = max(0, (today - ref_date).days)
        days_until_due = interval - days_since
        next_due_date = (ref_date + dtmod.timedelta(days=interval)).isoformat()
        is_due = days_since >= interval
        is_due_soon = (not is_due) and (days_until_due <= 14)
    else:
        last_calibrated_at = None
        days_since = None
        days_until_due = 0
        next_due_date = today.isoformat()
        is_due = True
        is_due_soon = False

    reminder_active = (is_due or is_due_soon) and not is_snoozed

    latest_report: Optional[Dict[str, Any]] = None
    health_status = "PENDING"
    if latest_row is not None:
        health_status = str(latest_row["health_status"])
        try:
            latest_report = json.loads(latest_row["summary_json"])
        except Exception:
            latest_report = None

    return {
        "market": m,
        "active_vix_threshold": settings["vix_panic_threshold"],
        "interval_days": interval,
        "last_calibrated_at": last_calibrated_at,
        "days_since": days_since,
        "days_until_due": days_until_due,
        "next_due_date": next_due_date,
        "is_due": is_due,
        "is_due_soon": is_due_soon,
        "is_snoozed": is_snoozed,
        "snoozed_until": snoozed_until,
        "reminder_active": reminder_active,
        "health_status": health_status,
        "latest_report": latest_report,
        "history": [_history_row_to_dict(r) for r in rows],
    }


def get_calibration_status(market: str) -> Dict[str, Any]:
    m = norm_market(market)
    with _DB_LOCK:
        conn = _ensure_db()
        try:
            return _build_status_locked(conn, m)
        finally:
            conn.close()


def run_calibration(market: str) -> Dict[str, Any]:
    m = norm_market(market)
    cfg = MARKET_CAL_CFG[m]
    t0 = time.time()

    with _DB_LOCK:
        conn = _ensure_db()
        try:
            settings = _read_cal_settings(conn, m)
        finally:
            conn.close()

    current_vix_th = float(settings["vix_panic_threshold"])
    ohlc_dir = get_ohlc_dir(m)
    index_path = ohlc_dir / cfg["index_file"]
    vix_path = ohlc_dir / cfg["vix_file"]

    if not index_path.exists():
        return {"ok": False, "error": f"{cfg['index_file']} not found in {ohlc_dir}"}

    idx_loaded = snt_analyzer.load_daily_series(index_path)
    index_daily = idx_loaded[1] if idx_loaded else []
    if not index_daily:
        return {"ok": False, "error": f"Empty index data in {index_path}"}

    vix_daily = snt_analyzer.load_daily_series(vix_path)[1] if vix_path.exists() else []
    vix_map = {str(r["date"]): float(r["close"]) for r in vix_daily if r.get("close") is not None}
    vix_dates = sorted(vix_map.keys())
    vix_vals_all = sorted(vix_map.values())
    vix_vals_5y = sorted(
        [float(r["close"]) for r in vix_daily[-1260:] if r.get("close") is not None]
    )
    current_vix = round(float(vix_daily[-1]["close"]), 2) if vix_daily else None

    vix_dist = {
        "current": current_vix,
        "p50_5y": _percentile(vix_vals_5y, 0.50),
        "p75_5y": _percentile(vix_vals_5y, 0.75),
        "p90_5y": _percentile(vix_vals_5y, 0.90),
        "p95_5y": _percentile(vix_vals_5y, 0.95),
        "max_5y": round(vix_vals_5y[-1], 2) if vix_vals_5y else None,
        "p50_all": _percentile(vix_vals_all, 0.50),
        "p75_all": _percentile(vix_vals_all, 0.75),
        "p90_all": _percentile(vix_vals_all, 0.90),
        "p95_all": _percentile(vix_vals_all, 0.95),
        "max_all": round(vix_vals_all[-1], 2) if vix_vals_all else None,
        "bars_all": len(vix_vals_all),
        "bars_5y": len(vix_vals_5y),
    }

    index_latest_date_str = str(index_daily[-1]["date"])
    index_latest_dt = dtmod.date.fromisoformat(index_latest_date_str)
    today = dtmod.date.today()
    index_age_days = max(0, (today - index_latest_dt).days)
    cutoff_1y = (index_latest_dt - dtmod.timedelta(days=365)).isoformat()
    cutoff_3y = (index_latest_dt - dtmod.timedelta(days=365 * 3)).isoformat()

    stock_files = [
        p for p in sorted(ohlc_dir.glob("*.json")) if p.stem.upper() not in _RESERVED_STEMS
    ]

    daily_precomp: List[Dict[str, Any]] = []
    stock_series_for_a: List[Tuple[str, List[Dict[str, Any]]]] = []
    stale_symbols: List[Dict[str, Any]] = []

    for p in stock_files:
        loaded = snt_analyzer.load_daily_series(p)
        if not loaded or not loaded[1]:
            continue
        sym, rows = loaded
        last_dt_str = str(rows[-1]["date"])
        try:
            lag_days = (index_latest_dt - dtmod.date.fromisoformat(last_dt_str)).days
        except ValueError:
            lag_days = 999
        if lag_days > 14:
            stale_symbols.append({"symbol": sym, "last_date": last_dt_str, "lag_days": lag_days})
        pre = _precompute_stock_daily(rows)
        if pre is not None:
            daily_precomp.append(pre)
        stock_series_for_a.append((sym, rows))

    stale_symbols.sort(key=lambda x: -x["lag_days"])
    stale_symbols_capped = stale_symbols[:20]

    # B. Engine B (STRICT F7) VIX Threshold Sweep
    candidates = sorted(set(float(x) for x in cfg["candidates"]) | {round(current_vix_th, 1)})
    sweep_rows: List[Dict[str, Any]] = []
    trades_by_th: Dict[float, List[Tuple[str, float]]] = {}

    for th in candidates:
        t_list = _simulate_f7_for_threshold(daily_precomp, vix_dates, vix_map, th)
        trades_by_th[th] = t_list
        st = _compute_trade_stats(t_list)
        sweep_rows.append({
            "threshold": th,
            **st,
            "is_current": abs(th - current_vix_th) < 1e-6,
            "is_recommended": False,
        })

    # Anti-overfitting recommendation rule
    p75_5y = vix_dist["p75_5y"] or 0.0
    min_panic_floor = max(18.0, p75_5y)
    eligible = [
        r for r in sweep_rows if r["trades"] >= 25 and r["threshold"] >= min_panic_floor
    ]
    current_row = next((r for r in sweep_rows if r["is_current"]), None)
    current_pf = current_row["pf"] if current_row else 0.0
    current_trades = current_row["trades"] if current_row else 0

    recommended_vix_th = current_vix_th
    change_recommended = False
    if eligible:
        def _score(r: Dict[str, Any]) -> float:
            return r["pf"] * min(1.0, (r["trades"] / 50.0) ** 0.5)

        best_row = max(eligible, key=_score)
        if abs(best_row["threshold"] - current_vix_th) >= 1e-6:
            if current_trades < 15 or (best_row["pf"] - current_pf) >= 0.10:
                recommended_vix_th = float(best_row["threshold"])
                change_recommended = True

    for r in sweep_rows:
        r["is_recommended"] = abs(r["threshold"] - recommended_vix_th) < 1e-6

    # Engine B rolling health using current threshold
    cur_b_trades = trades_by_th.get(round(current_vix_th, 1)) or _simulate_f7_for_threshold(
        daily_precomp, vix_dates, vix_map, current_vix_th
    )
    rolling_b_1y = _compute_trade_stats([x for x in cur_b_trades if x[0] >= cutoff_1y])
    rolling_b_3y = _compute_trade_stats([x for x in cur_b_trades if x[0] >= cutoff_3y])
    rolling_b_full = _compute_trade_stats(cur_b_trades)

    # C. Engine A (stocksntrends v1.1) Rolling Edge Health (1Y & 3Y)
    index_weeks = snt_analyzer.resample_weekly(index_daily)
    a_trades_3y = _simulate_engine_a_rolling(stock_series_for_a, index_weeks, cutoff_3y)
    rolling_a_1y = _compute_trade_stats([x for x in a_trades_3y if x[0] >= cutoff_1y])
    rolling_a_3y = _compute_trade_stats(a_trades_3y)

    # E. Health Verdict & Notes
    notes: List[str] = []
    if (
        (rolling_a_3y["trades"] >= 15 and rolling_a_3y["pf"] < 1.0)
        or (rolling_b_3y["trades"] >= 15 and rolling_b_3y["pf"] < 1.0)
        or index_age_days > 14
    ):
        health_status = "DRIFT_WARNING"
    elif (
        (rolling_a_3y["trades"] >= 10 and rolling_a_3y["pf"] < 1.25)
        or (rolling_b_3y["trades"] >= 10 and rolling_b_3y["pf"] < 1.25)
        or len(stale_symbols) >= 5
        or change_recommended
    ):
        health_status = "WATCH"
    else:
        health_status = "HEALTHY"

    if index_age_days > 14:
        notes.append(
            f"Index data ({cfg['index_label']}) is {index_age_days} days old (last bar {index_latest_date_str}). Run Refresh + Calibrate."
        )
    else:
        notes.append(
            f"Index data ({cfg['index_label']}) is fresh ({index_latest_date_str}, {index_age_days}d old)."
        )

    if len(stale_symbols) > 0:
        notes.append(
            f"{len(stale_symbols)} ticker(s) lag >14 days behind {index_latest_date_str} (possible delisting/merger/rename)."
        )

    if change_recommended:
        best_r = next((r for r in sweep_rows if r["is_recommended"]), None)
        if best_r:
            notes.append(
                f"Recommend updating {cfg['vix_label']} panic threshold from {current_vix_th:g} to {recommended_vix_th:g} "
                f"(PF {current_pf:.2f} -> {best_r['pf']:.2f}, {best_r['trades']} trades; clears +0.10 PF anti-overfit gate)."
            )
    else:
        notes.append(
            f"Current {cfg['vix_label']} panic threshold ({current_vix_th:g}) remains optimal under the +0.10 PF anti-overfit stability rule."
        )

    if rolling_a_3y["trades"] >= 10:
        notes.append(
            f"Engine A 3Y rolling: {rolling_a_3y['trades']} trades, PF {rolling_a_3y['pf']:.2f}, Win {rolling_a_3y['win_pct']}%, Avg {rolling_a_3y['avg_ret_pct']:+.2f}%."
        )
    if rolling_b_3y["trades"] >= 10:
        notes.append(
            f"Engine B 3Y rolling: {rolling_b_3y['trades']} trades, PF {rolling_b_3y['pf']:.2f}, Win {rolling_b_3y['win_pct']}%, Avg {rolling_b_3y['avg_ret_pct']:+.2f}%."
        )

    notes.append(
        f"Reminder: verify your {cfg['cash_etf']} idle-cash APR in {m} Settings (currently {settings.get('cash_apr_pct') or 'default'}%) whenever interest rates shift."
    )

    run_at = dtmod.datetime.now().isoformat(timespec="seconds")
    elapsed_sec = round(time.time() - t0, 2)

    report: Dict[str, Any] = {
        "market": m,
        "run_at": run_at,
        "elapsed_sec": elapsed_sec,
        "health_status": health_status,
        "prev_vix_threshold": current_vix_th,
        "recommended_vix_threshold": recommended_vix_th,
        "change_recommended": change_recommended,
        "vix_label": cfg["vix_label"],
        "index_label": cfg["index_label"],
        "cash_etf": cfg["cash_etf"],
        "vix_distribution": vix_dist,
        "vix_sweep": sweep_rows,
        "rolling_health": [
            {"engine": "Engine A (stocksntrends)", "window": "1Y", **rolling_a_1y},
            {"engine": "Engine A (stocksntrends)", "window": "3Y", **rolling_a_3y},
            {"engine": f"Engine B (F7 · VIX≥{current_vix_th:g})", "window": "1Y", **rolling_b_1y},
            {"engine": f"Engine B (F7 · VIX≥{current_vix_th:g})", "window": "3Y", **rolling_b_3y},
            {"engine": f"Engine B (F7 · VIX≥{current_vix_th:g})", "window": "FULL", **rolling_b_full},
        ],
        "freshness": {
            "index_latest_date": index_latest_date_str,
            "index_age_days": index_age_days,
            "total_stocks": len(stock_series_for_a),
            "stale_count": len(stale_symbols),
            "stale_symbols": stale_symbols_capped,
        },
        "notes": notes,
    }

    with _DB_LOCK:
        conn = _ensure_db()
        try:
            conn.execute(
                """
                INSERT INTO calibration_runs (
                  market, run_at, applied, prev_vix_threshold, recommended_vix_threshold,
                  applied_vix_threshold, health_status, stale_count, summary_json
                ) VALUES (?, ?, 0, ?, ?, NULL, ?, ?, ?)
                """,
                (
                    m,
                    run_at,
                    current_vix_th,
                    recommended_vix_th,
                    health_status,
                    len(stale_symbols),
                    json.dumps(report),
                ),
            )
            conn.commit()
            status = _build_status_locked(conn, m)
        finally:
            conn.close()

    return {"ok": True, "market": m, "report": report, "status": status}


def apply_calibration(
    market: str,
    vix_threshold: Optional[float] = None,
    mark_reviewed_only: bool = False,
) -> Dict[str, Any]:
    m = norm_market(market)
    with _DB_LOCK:
        conn = _ensure_db()
        try:
            settings = _read_cal_settings(conn, m)
            final_th = float(settings["vix_panic_threshold"])
            changed = False

            if not mark_reviewed_only and vix_threshold is not None and float(vix_threshold) > 0:
                new_th = round(float(vix_threshold), 1)
                if abs(new_th - final_th) >= 1e-6:
                    changed = True
                final_th = new_th
                conn.execute(
                    "INSERT INTO market_settings (market, key, value) VALUES (?, 'vix_panic_threshold', ?) "
                    "ON CONFLICT(market, key) DO UPDATE SET value = excluded.value",
                    (m, str(final_th)),
                )

            latest = conn.execute(
                "SELECT id FROM calibration_runs WHERE market=? ORDER BY id DESC LIMIT 1",
                (m,),
            ).fetchone()
            now_iso = dtmod.datetime.now().isoformat(timespec="seconds")
            if latest:
                conn.execute(
                    "UPDATE calibration_runs SET applied=1, applied_vix_threshold=? WHERE id=?",
                    (final_th, latest["id"]),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO calibration_runs (
                      market, run_at, applied, prev_vix_threshold, recommended_vix_threshold,
                      applied_vix_threshold, health_status, stale_count, summary_json
                    ) VALUES (?, ?, 1, ?, ?, ?, 'HEALTHY', 0, '{}')
                    """,
                    (m, now_iso, final_th, final_th, final_th),
                )

            conn.execute(
                "INSERT INTO market_settings (market, key, value) VALUES (?, 'calibration_snoozed_until', '') "
                "ON CONFLICT(market, key) DO UPDATE SET value = ''",
                (m,),
            )
            conn.commit()
            status = _build_status_locked(conn, m)
        finally:
            conn.close()

    return {"ok": True, "market": m, "threshold_changed": changed, "applied_vix_threshold": final_th, "status": status}


def snooze_calibration(market: str, days: int = 14) -> Dict[str, Any]:
    m = norm_market(market)
    safe_days = max(0, min(90, int(days)))
    until = "" if safe_days == 0 else (dtmod.date.today() + dtmod.timedelta(days=safe_days)).isoformat()
    with _DB_LOCK:
        conn = _ensure_db()
        try:
            conn.execute(
                "INSERT INTO market_settings (market, key, value) VALUES (?, 'calibration_snoozed_until', ?) "
                "ON CONFLICT(market, key) DO UPDATE SET value = excluded.value",
                (m, until),
            )
            conn.commit()
            status = _build_status_locked(conn, m)
        finally:
            conn.close()
    return {"ok": True, "market": m, "snoozed_until": until, "status": status}


def _print_status_cli(markets: List[str], quiet_reminders: bool = False) -> None:
    alerts_printed = False
    for m in markets:
        st = get_calibration_status(m)
        if quiet_reminders and not (st["reminder_active"] or st["health_status"] == "DRIFT_WARNING"):
            continue
        alerts_printed = True
        due_msg = (
            "NEVER CALIBRATED (due now)"
            if st["days_since"] is None
            else (
                f"OVERDUE by {abs(st['days_until_due'])}d"
                if st["is_due"]
                else f"next due {st['next_due_date']} ({st['days_until_due']}d left)"
            )
        )
        if st["is_snoozed"]:
            due_msg += f" [snoozed until {st['snoozed_until']}]"
        prefix = "!" if (st["reminder_active"] or st["health_status"] == "DRIFT_WARNING") else "•"
        print(
            f"  {prefix} {m:6s} | Health: {st['health_status']:13s} | "
            f"VIX >= {st['active_vix_threshold']:g} | {due_msg}"
        )
    if quiet_reminders and alerts_printed:
        print("  -> Run `./run.sh --calibrate ALL` or use the Calibration tab in the dashboard.")


def _print_report_cli(report: Dict[str, Any]) -> None:
    print(f"\n=== {report['market']} Calibration Report ({report['elapsed_sec']}s) ===")
    print(f"Health: {report['health_status']} | Index: {report['freshness']['index_latest_date']} ({report['freshness']['index_age_days']}d old) | Stale tickers: {report['freshness']['stale_count']}/{report['freshness']['total_stocks']}")
    vd = report["vix_distribution"]
    print(
        f"{report['vix_label']}: live {vd['current']} | 5Y p50={vd['p50_5y']} p75={vd['p75_5y']} p90={vd['p90_5y']} p95={vd['p95_5y']} max={vd['max_5y']}"
    )
    print(f"\nEngine B (F7) VIX Threshold Sweep (prev={report['prev_vix_threshold']:g}, rec={report['recommended_vix_threshold']:g}):")
    print("  Thresh | Trades | Win%  | AvgRet  |   PF |  MaxDD | Flag")
    for r in report["vix_sweep"]:
        flags = []
        if r["is_current"]:
            flags.append("ACTIVE")
        if r["is_recommended"]:
            flags.append("REC")
        print(
            f"  {r['threshold']:6.1f} | {r['trades']:6d} | {r['win_pct']:5.1f} | {r['avg_ret_pct']:+6.2f}% | {r['pf']:4.2f} | {r['max_dd_pct']:6.2f}% | {','.join(flags)}"
        )
    print("\nRolling Edge Health:")
    for rh in report["rolling_health"]:
        print(
            f"  {rh['engine']:28s} {rh['window']:4s} | N={rh['trades']:4d} | Win={rh['win_pct']:5.1f}% | Avg={rh['avg_ret_pct']:+6.2f}% | PF={rh['pf']:4.2f} | DD={rh['max_dd_pct']:6.2f}%"
        )
    print("\nNotes:")
    for n in report["notes"]:
        print(f"  - {n}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Dual-Market Calibration & Reminder Engine")
    ap.add_argument("--market", choices=["NSE", "NASDAQ", "ALL"], default="ALL")
    ap.add_argument("--status", action="store_true", help="Print calibration status & reminders")
    ap.add_argument("--run", action="store_true", help="Run calibration sweep & rolling health check")
    ap.add_argument("--apply", action="store_true", help="Apply recommended threshold after --run")
    ap.add_argument("--mark-reviewed", action="store_true", help="Mark latest run as reviewed without changing threshold")
    ap.add_argument("--quiet-reminders", action="store_true", help="Only print markets with active reminders or drift warnings")
    args = ap.parse_args()

    markets = ["NSE", "NASDAQ"] if args.market == "ALL" else [args.market]

    if args.run:
        for m in markets:
            res = run_calibration(m)
            if not res.get("ok"):
                print(f"[{m}] Calibration error: {res.get('error')}", file=sys.stderr)
                continue
            rep = res["report"]
            _print_report_cli(rep)
            if args.apply:
                ap_res = apply_calibration(m, vix_threshold=rep["recommended_vix_threshold"], mark_reviewed_only=False)
                print(f"  -> Applied VIX >= {ap_res['applied_vix_threshold']:g} (reminder reset).")
            elif args.mark_reviewed:
                ap_res = apply_calibration(m, mark_reviewed_only=True)
                print(f"  -> Kept VIX >= {ap_res['applied_vix_threshold']:g} and marked reviewed (reminder reset).")
        return

    if args.mark_reviewed and not args.run:
        for m in markets:
            ap_res = apply_calibration(m, mark_reviewed_only=True)
            print(f"[{m}] Marked reviewed (VIX >= {ap_res['applied_vix_threshold']:g}, reminder reset).")
        return

    _print_status_cli(markets, quiet_reminders=args.quiet_reminders)


if __name__ == "__main__":
    main()
