#!/usr/bin/env python3
"""
Local-first full-stack API & static server for Dual-Market (NSE | NASDAQ)
Dual-Engine Scanner & Portfolio.
Zero third-party server dependencies (stdlib ThreadingHTTPServer + sqlite3).

Markets supported:
  - NSE    (INR, Nifty 50 / India VIX >= 25, LIQUIDBEES cash ETF)
  - NASDAQ (USD, NASDAQ-100 / CBOE VIX >= 32, SGOV cash ETF)

Engines integrated per market:
  - Engine A: stocksntrends v1.1 (weekly flag breakouts, 40-WMA, strict Body+Wick, UNSAFE veto)
  - Engine B: nse-stock-analyzer v2.4 (F7 oversold panic/uptrend dips, daily ATR trail)

SQLite portfolio & trade journal: data/portfolio.db (isolated per market via `market` column)
Scan caches: data/latest_scan_nse.json, data/latest_scan_nasdaq.json
"""

from __future__ import annotations

import datetime as dtmod
import json
import mimetypes
import os
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse
import urllib.request

try:
    import requests
except ImportError:
    requests = None

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"
NSE_FALLBACK_OHLC_DIR = Path(
    "/Users/niyazea/.gemini/antigravity/brain/a7248dd2-16e1-448e-b74e-39c4d0865458/scratch/yf_10y"
)
NASDAQ_CONSTITUENTS_FILE = REPO_ROOT / "app" / "nasdaq100_constituents.json"
NSE_CONSTITUENTS_FILE = REPO_ROOT / "app" / "nse_constituents.json"
NASDAQ_BACKTEST_PATH = DATA_DIR / "nasdaq_backtest_10y.json"
NASDAQ_BACKTEST_REF_PATH = REPO_ROOT / "app" / "nasdaq_backtest_10y.json"
DB_PATH = DATA_DIR / "portfolio.db"
WEB_DIST_DIR = REPO_ROOT / "app" / "web" / "dist"

mimetypes.add_type("application/manifest+json", ".webmanifest")

sys.path.insert(0, str(REPO_ROOT / "app"))
sys.path.insert(0, str(REPO_ROOT / ".agents" / "skills" / "stocksntrends" / "scripts"))
sys.path.insert(0, str(REPO_ROOT / ".agents" / "skills" / "nse-stock-analyzer" / "scripts"))

import analyzer as f7_analyzer  # noqa: E402
import calibrator  # noqa: E402
import news_fetcher  # noqa: E402
import snt_analyzer  # noqa: E402

DATA_DIR.mkdir(parents=True, exist_ok=True)

MARKETS: Dict[str, Dict[str, Any]] = {
    "NSE": {
        "id": "NSE",
        "label": "NSE India",
        "currency": "INR",
        "currency_symbol": "₹",
        "locale": "en-IN",
        "index_file": "NIFTY50.json",
        "index_yf": "^NSEI",
        "index_label": "Nifty 50",
        "vix_file": "INDIAVIX.json",
        "vix_yf": "^INDIAVIX",
        "vix_label": "India VIX",
        "vix_panic_threshold": 25.0,
        "cash_etf": "LIQUIDBEES",
        "yf_suffix": ".NS",
        "default_capital": "500000",
        "default_cash_apr": "6.0",
        "universe": "NIFTY250",
        "scan_cache": DATA_DIR / "latest_scan_nse.json",
    },
    "NASDAQ": {
        "id": "NASDAQ",
        "label": "NASDAQ-100",
        "currency": "USD",
        "currency_symbol": "$",
        "locale": "en-US",
        "index_file": "NDX.json",
        "index_yf": "^NDX",
        "index_label": "NASDAQ-100",
        "vix_file": "VIX.json",
        "vix_yf": "^VIX",
        "vix_label": "CBOE VIX",
        "vix_panic_threshold": 32.0,
        "cash_etf": "SGOV",
        "yf_suffix": "",
        "default_capital": "10000",
        "default_cash_apr": "4.5",
        "universe": "NASDAQ100",
        "scan_cache": DATA_DIR / "latest_scan_nasdaq.json",
    },
}

_RESERVED_STEMS = {"NIFTY50", "INDIAVIX", "NIFTY_50", "INDIA_VIX", "NDX", "VIX", "USDINR"}

_SCAN_LOCK = threading.Lock()
_SCAN_CACHE: Dict[str, Optional[Dict[str, Any]]] = {"NSE": None, "NASDAQ": None}
_DB_LOCK = threading.Lock()

NSE_BACKTEST_STATIC_DATA: Dict[str, Any] = {
    "market": "NSE",
    "generated_from": "2016-12-28 to 2026-12-28 (247 Nifty LargeMidcap 250 stocks, zero look-ahead, 15 bps slippage/side)",
    "nifty_buy_and_hold": {"total_pct": 215.04, "cagr_pct": 12.16, "period": "2016-12-28 → 2026-12-28"},
    "paired_portfolios_0_cash": [
        {"architecture": "A_ONLY (stocksntrends v1.1)", "trades_yr": 14.4, "ab_split": "144 / 0", "deployed_pct": 72.3, "total_pct": 349.1, "cagr_pct": 16.23, "max_dd_pct": -22.70},
        {"architecture": "B_ONLY (nse-stock-analyzer F7)", "trades_yr": 55.7, "ab_split": "0 / 556", "deployed_pct": 62.5, "total_pct": 104.3, "cagr_pct": 7.42, "max_dd_pct": -42.03},
        {"architecture": "SHARED_SWITCHER (Recommended)", "trades_yr": 36.5, "ab_split": "127 / 238", "deployed_pct": 84.0, "total_pct": 338.8, "cagr_pct": 15.96, "max_dd_pct": -22.31},
        {"architecture": "SLEEVE_3_2 (60/40 fixed)", "trades_yr": 32.3, "ab_split": "85 / 238", "deployed_pct": 71.3, "total_pct": 162.4, "cagr_pct": 10.14, "max_dd_pct": -32.24},
    ],
    "paired_portfolios_liquidbees": [
        {"architecture": "A_ONLY + LIQUIDBEES (6%)", "trades_yr": 14.4, "ab_split": "144 / 0", "deployed_pct": 72.3, "total_pct": 430.2, "cagr_pct": 18.18, "max_dd_pct": -21.97},
        {"architecture": "B_ONLY + LIQUIDBEES (6%)", "trades_yr": 55.7, "ab_split": "0 / 556", "deployed_pct": 62.5, "total_pct": 155.8, "cagr_pct": 9.86, "max_dd_pct": -38.79},
        {"architecture": "SHARED_SWITCHER + LIQUIDBEES (6%)", "trades_yr": 36.5, "ab_split": "127 / 238", "deployed_pct": 84.0, "total_pct": 383.0, "cagr_pct": 17.08, "max_dd_pct": -21.74},
        {"architecture": "SLEEVE_3_2 + LIQUIDBEES (6%)", "trades_yr": 32.3, "ab_split": "85 / 238", "deployed_pct": 71.3, "total_pct": 211.6, "cagr_pct": 12.05, "max_dd_pct": -31.56},
    ],
    "unsafe_veto_ab": [
        {"config": "ZERO_SL_HOLD_26W (+Veto)", "trades": 1370, "win_pct": 62.2, "avg_ret_pct": 7.03, "nifty_pct": 3.95, "alpha_pct": 3.08, "pf": 2.26, "worst_pct": -70.6, "max_dd_pct": -54.73},
        {"config": "CH_REENTRY_SL (+Veto)", "trades": 1652, "win_pct": 45.0, "avg_ret_pct": 4.63, "nifty_pct": 2.48, "alpha_pct": 2.15, "pf": 1.87, "worst_pct": -65.4, "max_dd_pct": -58.88},
        {"config": "WEEKLY_ATR_TRAIL (+Veto)", "trades": 1763, "win_pct": 64.0, "avg_ret_pct": 4.43, "nifty_pct": 2.38, "alpha_pct": 2.04, "pf": 1.97, "worst_pct": -34.0, "max_dd_pct": -55.48},
        {"config": "NO_VETO_CONTROL (no veto)", "trades": 3456, "win_pct": 64.6, "avg_ret_pct": 4.16, "nifty_pct": 2.63, "alpha_pct": 1.53, "pf": 1.90, "worst_pct": -42.0, "max_dd_pct": -85.33},
        {"config": "STRICT_BODY+WICK (+Veto)", "trades": 1701, "win_pct": 63.8, "avg_ret_pct": 4.53, "nifty_pct": 2.39, "alpha_pct": 2.14, "pf": 1.99, "worst_pct": -34.0, "max_dd_pct": -54.86},
    ],
    "market_cap_buckets_snt": [
        {"bucket": "Nifty Next 50", "trades": 370, "win_pct": 64.1, "avg_ret_pct": 5.23, "nifty_pct": 1.65, "alpha_pct": 3.58, "pf": 2.14, "max_dd_pct": -21.65},
        {"bucket": "Nifty 50", "trades": 405, "win_pct": 61.0, "avg_ret_pct": 3.52, "nifty_pct": 2.48, "alpha_pct": 1.04, "pf": 1.86, "max_dd_pct": -25.84},
        {"bucket": "Nifty 100 (Large)", "trades": 775, "win_pct": 62.5, "avg_ret_pct": 4.34, "nifty_pct": 2.09, "alpha_pct": 2.25, "pf": 2.00, "max_dd_pct": -40.35},
        {"bucket": "Midcap 150", "trades": 988, "win_pct": 65.2, "avg_ret_pct": 4.49, "nifty_pct": 2.61, "alpha_pct": 1.88, "pf": 1.94, "max_dd_pct": -38.38},
    ],
    "market_cap_buckets_f7": [
        {"bucket": "Nifty Next 50", "trades": 376, "win_pct": 62.2, "avg_ret_pct": 2.09, "nifty_pct": 0.66, "alpha_pct": 1.44, "pf": 1.74, "max_dd_pct": -6.16},
        {"bucket": "Nifty 50", "trades": 394, "win_pct": 60.2, "avg_ret_pct": 1.65, "nifty_pct": 0.36, "alpha_pct": 1.29, "pf": 1.63, "max_dd_pct": -8.63},
        {"bucket": "Nifty 100 (Large)", "trades": 770, "win_pct": 61.2, "avg_ret_pct": 1.87, "nifty_pct": 0.51, "alpha_pct": 1.36, "pf": 1.69, "max_dd_pct": -9.17},
        {"bucket": "Midcap 150", "trades": 983, "win_pct": 63.9, "avg_ret_pct": 1.30, "nifty_pct": 0.17, "alpha_pct": 1.14, "pf": 1.45, "max_dd_pct": -11.64},
    ],
    "year_by_year_snt": [
        {"year": "2017", "trades": 99, "win_pct": 68.7, "avg_ret_pct": 4.01, "nifty_pct": 2.14, "alpha_pct": 1.86, "pf": 2.04},
        {"year": "2018", "trades": 165, "win_pct": 53.3, "avg_ret_pct": -0.90, "nifty_pct": 1.46, "alpha_pct": -2.36, "pf": 0.85},
        {"year": "2019", "trades": 116, "win_pct": 64.7, "avg_ret_pct": 3.79, "nifty_pct": 0.26, "alpha_pct": 3.52, "pf": 1.88},
        {"year": "2020", "trades": 168, "win_pct": 75.6, "avg_ret_pct": 9.70, "nifty_pct": 9.26, "alpha_pct": 0.44, "pf": 3.69},
        {"year": "2021", "trades": 230, "win_pct": 73.0, "avg_ret_pct": 7.98, "nifty_pct": 4.62, "alpha_pct": 3.36, "pf": 3.23},
        {"year": "2022", "trades": 215, "win_pct": 58.1, "avg_ret_pct": 0.97, "nifty_pct": -1.04, "alpha_pct": 2.01, "pf": 1.16},
        {"year": "2023", "trades": 198, "win_pct": 82.3, "avg_ret_pct": 15.96, "nifty_pct": 6.61, "alpha_pct": 9.35, "pf": 9.44},
        {"year": "2024", "trades": 257, "win_pct": 54.1, "avg_ret_pct": -0.79, "nifty_pct": 0.28, "alpha_pct": -1.06, "pf": 0.86},
        {"year": "2025", "trades": 173, "win_pct": 59.0, "avg_ret_pct": 2.79, "nifty_pct": 0.56, "alpha_pct": 2.23, "pf": 1.56},
        {"year": "2026", "trades": 142, "win_pct": 51.4, "avg_ret_pct": 0.01, "nifty_pct": -1.09, "alpha_pct": 1.10, "pf": 1.00},
    ],
    "correlation_note": "Monthly realized P&L correlation between Engine A and Engine B on NSE is +0.102 (only 49 / 1,384 overlapping symbol-months).",
}


def norm_market(raw: Optional[str]) -> str:
    m = (raw or "NSE").strip().upper()
    return m if m in MARKETS else "NSE"


def market_meta_public(market: str) -> Dict[str, Any]:
    m = norm_market(market)
    cfg = MARKETS[m]
    settings = read_settings(m)
    return {
        "id": cfg["id"],
        "label": cfg["label"],
        "currency": cfg["currency"],
        "currency_symbol": cfg["currency_symbol"],
        "locale": cfg["locale"],
        "index_label": cfg["index_label"],
        "vix_label": cfg["vix_label"],
        "vix_panic_threshold": settings["vix_panic_threshold"],
        "cash_etf": cfg["cash_etf"],
        "universe": cfg["universe"],
    }


def get_ohlc_dir(market: str) -> Path:
    m = norm_market(market)
    if m == "NASDAQ":
        d = DATA_DIR / "ohlc" / "nasdaq"
        d.mkdir(parents=True, exist_ok=True)
        return d
    # NSE checks data/ohlc/nse -> data/ohlc -> scratch/yf_10y
    d_nse = DATA_DIR / "ohlc" / "nse"
    if d_nse.exists() and len(list(d_nse.glob("*.json"))) >= 10:
        return d_nse
    d_legacy = DATA_DIR / "ohlc"
    if d_legacy.exists() and (d_legacy / "NIFTY50.json").exists():
        return d_legacy
    return NSE_FALLBACK_OHLC_DIR


def get_usdinr_rate() -> float:
    fx_path = DATA_DIR / "ohlc" / "nasdaq" / "USDINR.json"
    if fx_path.exists():
        try:
            rows = json.loads(fx_path.read_text())
            if isinstance(rows, list) and rows:
                return round(float(rows[-1]["close"]), 4)
        except Exception:
            pass
    return 93.5


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def _default_settings_for(market: str) -> Dict[str, str]:
    cfg = MARKETS[market]
    return {
        "capital_inr": cfg["default_capital"],  # kept as `capital_inr` alias for backwards compat in legacy JSON; mirrors `capital`
        "capital": cfg["default_capital"],
        "max_slots": "5",
        "risk_pct_a": "1.5",
        "risk_pct_b": "1.0",
        "universe": cfg["universe"],
        "cash_apr_pct": cfg["default_cash_apr"],
        "vix_panic_threshold": str(cfg["vix_panic_threshold"]),
        "calibration_interval_days": "90",
        "calibration_snoozed_until": "",
    }


def init_db() -> None:
    with _DB_LOCK:
        conn = get_db()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                  key TEXT PRIMARY KEY,
                  value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS market_settings (
                  market TEXT NOT NULL,
                  key TEXT NOT NULL,
                  value TEXT NOT NULL,
                  PRIMARY KEY (market, key)
                );
                CREATE TABLE IF NOT EXISTS trades (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  market TEXT NOT NULL DEFAULT 'NSE',
                  symbol TEXT NOT NULL,
                  engine TEXT NOT NULL DEFAULT 'A',
                  status TEXT NOT NULL DEFAULT 'OPEN',
                  entry_date TEXT NOT NULL,
                  entry_price REAL NOT NULL,
                  qty INTEGER NOT NULL,
                  initial_sl REAL,
                  current_sl REAL,
                  be_trigger REAL,
                  peak_price REAL,
                  exit_date TEXT,
                  exit_price REAL,
                  exit_reason TEXT,
                  notes TEXT,
                  created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS applied_sync_ops (
                  client_op_id TEXT PRIMARY KEY,
                  market TEXT NOT NULL,
                  op_type TEXT NOT NULL,
                  applied_at TEXT NOT NULL
                );
                """
            )
            # Safe migration for pre-existing trades table without `market` column
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(trades)").fetchall()}
            if "market" not in cols:
                conn.execute("ALTER TABLE trades ADD COLUMN market TEXT NOT NULL DEFAULT 'NSE'")

            # Seed persistent Sync PIN (6-digit numeric) if missing
            pin_row = conn.execute("SELECT value FROM settings WHERE key='sync_pin'").fetchone()
            if not pin_row:
                default_pin = os.environ.get("SYNC_PIN", "").strip() or str(secrets.randbelow(900000) + 100000)
                conn.execute("INSERT INTO settings (key, value) VALUES ('sync_pin', ?)", (default_pin,))

            # Migrate legacy settings table into market_settings('NSE', ...)
            legacy = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings").fetchall()}
            for m in ("NSE", "NASDAQ"):
                defaults = _default_settings_for(m)
                for k, v in defaults.items():
                    seed_val = v
                    if m == "NSE":
                        if k == "capital" and "capital_inr" in legacy:
                            seed_val = legacy["capital_inr"]
                        elif k in legacy:
                            seed_val = legacy[k]
                    conn.execute(
                        "INSERT OR IGNORE INTO market_settings (market, key, value) VALUES (?, ?, ?)",
                        (m, k, seed_val),
                    )
            calibrator.init_calibration_tables(conn)
            conn.commit()
        finally:
            conn.close()


def read_settings(market: str) -> Dict[str, Any]:
    m = norm_market(market)
    with _DB_LOCK:
        conn = get_db()
        try:
            rows = conn.execute("SELECT key, value FROM market_settings WHERE market=?", (m,)).fetchall()
            raw = {**_default_settings_for(m), **{r["key"]: r["value"] for r in rows}}
        finally:
            conn.close()
    cap = float(raw.get("capital") or raw.get("capital_inr") or MARKETS[m]["default_capital"])
    vix_th = float(raw.get("vix_panic_threshold") or MARKETS[m]["vix_panic_threshold"])
    try:
        cal_interval = int(float(raw.get("calibration_interval_days") or 90))
    except ValueError:
        cal_interval = 90
    cal_interval = max(7, min(365, cal_interval))
    return {
        "market": m,
        "capital": cap,
        "capital_inr": cap,
        "max_slots": int(float(raw["max_slots"])),
        "risk_pct_a": float(raw["risk_pct_a"]),
        "risk_pct_b": float(raw["risk_pct_b"]),
        "universe": raw["universe"],
        "cash_apr_pct": float(raw["cash_apr_pct"]),
        "vix_panic_threshold": vix_th,
        "calibration_interval_days": cal_interval,
    }


def write_settings(market: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    m = norm_market(market)
    allowed = {
        "capital",
        "capital_inr",
        "max_slots",
        "risk_pct_a",
        "risk_pct_b",
        "universe",
        "cash_apr_pct",
        "vix_panic_threshold",
        "calibration_interval_days",
    }
    prev_settings = read_settings(m)
    vix_changed = False
    with _DB_LOCK:
        conn = get_db()
        try:
            for k, v in payload.items():
                if k in allowed and v is not None:
                    if k in ("capital", "capital_inr"):
                        conn.execute(
                            "INSERT INTO market_settings (market, key, value) VALUES (?, 'capital', ?) ON CONFLICT(market, key) DO UPDATE SET value = excluded.value",
                            (m, str(v)),
                        )
                        conn.execute(
                            "INSERT INTO market_settings (market, key, value) VALUES (?, 'capital_inr', ?) ON CONFLICT(market, key) DO UPDATE SET value = excluded.value",
                            (m, str(v)),
                        )
                    elif k == "calibration_interval_days":
                        clamped = max(7, min(365, int(float(v))))
                        conn.execute(
                            "INSERT INTO market_settings (market, key, value) VALUES (?, ?, ?) ON CONFLICT(market, key) DO UPDATE SET value = excluded.value",
                            (m, k, str(clamped)),
                        )
                    elif k == "vix_panic_threshold":
                        new_vix = round(float(v), 1)
                        if abs(new_vix - prev_settings["vix_panic_threshold"]) >= 1e-6:
                            vix_changed = True
                        conn.execute(
                            "INSERT INTO market_settings (market, key, value) VALUES (?, ?, ?) ON CONFLICT(market, key) DO UPDATE SET value = excluded.value",
                            (m, k, str(new_vix)),
                        )
                    else:
                        conn.execute(
                            "INSERT INTO market_settings (market, key, value) VALUES (?, ?, ?) ON CONFLICT(market, key) DO UPDATE SET value = excluded.value",
                            (m, k, str(v)),
                        )
            conn.commit()
        finally:
            conn.close()
    if vix_changed:
        with _SCAN_LOCK:
            _SCAN_CACHE[m] = None
    return read_settings(m)


def _load_symbol_rows(market: str, symbol: str) -> List[Dict[str, Any]]:
    m = norm_market(market)
    sym = symbol.strip().upper()
    if m == "NASDAQ":
        search_dirs = (DATA_DIR / "ohlc" / "nasdaq",)
    else:
        search_dirs = (DATA_DIR / "ohlc" / "nse", DATA_DIR / "ohlc", NSE_FALLBACK_OHLC_DIR)
    for base in search_dirs:
        p = base / f"{sym}.json"
        if p.exists():
            loaded = snt_analyzer.load_daily_series(p)
            if loaded and loaded[1]:
                return loaded[1]
    return []


def _fetch_yf_symbol(yf_sym: str, out_path: Path, range_str: str = "10y") -> bool:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yf_sym}?range={range_str}&interval=1d"
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        if requests is not None:
            r = requests.get(url, headers=headers, timeout=15)
            if r.status_code != 200:
                return False
            body = r.json()
        else:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=15) as resp:
                if getattr(resp, "status", 200) != 200:
                    return False
                body = json.loads(resp.read().decode("utf-8", errors="replace"))
        data = body.get("chart", {}).get("result")
        if not data:
            return False
        res = data[0]
        ts = res.get("timestamp") or []
        q = res["indicators"]["quote"][0]
        adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose") or q["close"]
        rows = []
        for t, o, h, l, c, ac, v in zip(ts, q["open"], q["high"], q["low"], q["close"], adj, q["volume"]):
            if o is None or h is None or l is None or c is None or ac is None or c <= 0:
                continue
            ratio = ac / c
            rows.append({
                "date": dtmod.datetime.fromtimestamp(t, dtmod.UTC).strftime("%Y-%m-%d"),
                "open": round(o * ratio, 4),
                "high": round(h * ratio, 4),
                "low": round(l * ratio, 4),
                "close": round(ac, 4),
                "volume": int(v or 0),
            })
        if rows:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(rows))
            return True
    except Exception:
        return False
    return False


def refresh_ohlc_data(market: str) -> Dict[str, Any]:
    m = norm_market(market)
    cfg = MARKETS[m]

    target_dir = DATA_DIR / "ohlc" / m.lower()
    target_dir.mkdir(parents=True, exist_ok=True)

    if m == "NASDAQ" and NASDAQ_CONSTITUENTS_FILE.exists():
        symbols = [str(s).strip().upper() for s in json.loads(NASDAQ_CONSTITUENTS_FILE.read_text())]
    else:
        src = get_ohlc_dir(m)
        symbols = sorted(p.stem.upper() for p in src.glob("*.json") if p.stem.upper() not in _RESERVED_STEMS)
        if len(symbols) < 10 and NSE_CONSTITUENTS_FILE.exists():
            symbols = [str(s).strip().upper() for s in json.loads(NSE_CONSTITUENTS_FILE.read_text())]

    with _DB_LOCK:
        conn = get_db()
        try:
            open_syms = [
                r["symbol"].upper()
                for r in conn.execute("SELECT DISTINCT symbol FROM trades WHERE status='OPEN' AND market=?", (m,)).fetchall()
            ]
        finally:
            conn.close()
    for s in open_syms:
        if s not in symbols:
            symbols.append(s)

    t0 = time.time()
    ok_idx = _fetch_yf_symbol(cfg["index_yf"], target_dir / Path(cfg["index_file"]).name, "10y")
    ok_vix = _fetch_yf_symbol(cfg["vix_yf"], target_dir / Path(cfg["vix_file"]).name, "10y")
    ok_fx = _fetch_yf_symbol("USDINR=X", DATA_DIR / "ohlc" / "nasdaq" / "USDINR.json", "10y")

    updated = 0
    suffix = cfg["yf_suffix"]
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(_fetch_yf_symbol, f"{s}{suffix}", target_dir / f"{s}.json", "10y") for s in symbols]
        for fut in as_completed(futs):
            if fut.result():
                updated += 1

    return {
        "ok": True,
        "market": m,
        "index_updated": ok_idx,
        "vix_updated": ok_vix,
        "fx_updated": ok_fx,
        "stocks_updated": updated,
        "stocks_total": len(symbols),
        "elapsed_sec": round(time.time() - t0, 1),
        "ohlc_dir": str(target_dir),
    }


def _assess_market_f7_regime(
    market: str,
    index_daily: List[Dict[str, Any]],
    vix_daily: Optional[List[Dict[str, Any]]],
    vix_threshold: Optional[float] = None,
) -> Dict[str, Any]:
    reg = f7_analyzer.assess_regime(index_daily, vix_daily)
    vix_val = reg.get("vix")
    thresh = float(vix_threshold if vix_threshold is not None else read_settings(market)["vix_panic_threshold"])
    # Respect market-specific dynamic VIX panic threshold (default: India VIX >= 25, CBOE VIX >= 32)
    if vix_val is not None and vix_val >= thresh:
        reg["regime"] = "PANIC_OPPORTUNITY"
        reg["size_multiplier"] = 1.0
    elif reg.get("regime") == "PANIC_OPPORTUNITY" and (vix_val is None or vix_val < thresh):
        # Lower panic label if below this market's calibrated threshold
        closes = [float(r["close"]) for r in index_daily]
        if len(closes) >= 200:
            sma50 = sum(closes[-50:]) / 50.0
            sma200 = sum(closes[-200:]) / 200.0
            c = closes[-1]
            if c < sma200 and c < sma50:
                reg["regime"] = "BEAR_DEFENSIVE"
                reg["size_multiplier"] = 0.5
            elif c >= sma200 and c >= sma50:
                reg["regime"] = "BULL_RISK_ON"
                reg["size_multiplier"] = 1.0
            else:
                reg["regime"] = "SIDEWAYS_NEUTRAL"
                reg["size_multiplier"] = 0.75
    return reg


def _safe_f7_analyze(
    sym: str,
    rows: List[Dict[str, Any]],
    f7_regime: Dict[str, Any],
    capital: float,
    risk_pct_b: float,
) -> Optional[Dict[str, Any]]:
    try:
        return f7_analyzer.analyze_stock(sym, rows, f7_regime, capital=capital, risk_pct=risk_pct_b)
    except Exception:
        return None


def _compute_stock_snapshot(
    sym: str,
    rows: List[Dict[str, Any]],
    index_weeks: List[Dict[str, Any]],
    f7_regime: Dict[str, Any],
    settings: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    if len(rows) < 60:
        return None

    weeks = snt_analyzer.resample_weekly(rows)
    res_a = snt_analyzer.analyze_weeks(
        sym,
        weeks,
        min_zz_req=2,
        negation_weeks=2,
        strict_body_wick=True,
        use_unsafe_veto=True,
        require_40wma=True,
        nifty_weeks=index_weeks,
        capital=settings["capital"],
        max_slots=settings["max_slots"],
        risk_pct=settings["risk_pct_a"],
    )
    res_b = _safe_f7_analyze(sym, rows, f7_regime, settings["capital"], settings["risk_pct_b"])
    if not res_a and not res_b:
        return None

    latest_bar = rows[-1]
    prev_close = float(rows[-2]["close"]) if len(rows) >= 2 else float(latest_bar["close"])
    close = float(latest_bar["close"])
    day_pct = round(((close / prev_close) - 1.0) * 100.0, 2) if prev_close > 0 else 0.0

    unsafe_dt = bool(res_a["unsafe"]) if res_a else False
    eng_b_verdict = res_b["verdict"] if res_b else "NO_DATA"
    eng_b_cross_vetoed = unsafe_dt and eng_b_verdict in ("HIGH_CONVICTION", "BUY_SETUP")

    return {
        "symbol": sym,
        "date": latest_bar["date"],
        "close": round(close, 2),
        "day_pct": day_pct,
        "unsafe_double_top": unsafe_dt,
        "engine_a_verdict": res_a["verdict"] if res_a else "INSUFFICIENT",
        "engine_a_zz": res_a["zz_count"] if res_a else 0,
        "engine_a_rs13w": res_a["rs_13w_vs_nifty"] if res_a else None,
        "engine_a_40wma": res_a["stock_sma40"] if res_a else None,
        "engine_a_above_40w": res_a["stock_above_40w"] if res_a else None,
        "engine_a_upper_wick": res_a["upper_ch_wick"] if res_a else None,
        "engine_a_upper_body": res_a["upper_ch_body"] if res_a else None,
        "engine_a_sl": res_a["atr_sl"] if res_a else None,
        "engine_a_be": res_a["be_trigger"] if res_a else None,
        "engine_a_qty": res_a["suggested_qty"] if res_a else 0,
        "engine_a_notes": res_a["notes"] if res_a else "",
        "engine_b_verdict": "VETOED_UNSAFE" if eng_b_cross_vetoed else eng_b_verdict,
        "engine_b_raw_verdict": eng_b_verdict,
        "engine_b_cross_vetoed": eng_b_cross_vetoed,
        "engine_b_score": res_b.get("score") if res_b else 0,
        "engine_b_rsi14": res_b.get("rsi14") if res_b else None,
        "engine_b_vs20d": res_b.get("vs_sma20_pct") if res_b else None,
        "engine_b_sl": res_b.get("stop_loss") if res_b else None,
        "engine_b_t1": res_b.get("target_1_mean") if res_b else None,
        "engine_b_be": round(close * 1.06, 2),
        "engine_b_qty": res_b.get("suggested_qty") if res_b else 0,
    }


def run_full_scan(market: str = "NSE", force: bool = False) -> Dict[str, Any]:
    m = norm_market(market)
    cfg = MARKETS[m]
    cache_path: Path = cfg["scan_cache"]

    with _SCAN_LOCK:
        if not force and _SCAN_CACHE.get(m) is not None:
            return _SCAN_CACHE[m]  # type: ignore[return-value]
        if not force and cache_path.exists():
            try:
                loaded = json.loads(cache_path.read_text())
                _SCAN_CACHE[m] = loaded
                return loaded
            except Exception:
                pass

        t0 = time.time()
        settings = read_settings(m)
        ohlc_dir = get_ohlc_dir(m)
        index_path = ohlc_dir / cfg["index_file"]
        vix_path = ohlc_dir / cfg["vix_file"]

        index_daily = snt_analyzer.load_daily_series(index_path)[1] if index_path.exists() else []
        vix_daily = snt_analyzer.load_daily_series(vix_path)[1] if vix_path.exists() else None
        if not index_daily:
            return {"ok": False, "error": f"{cfg['index_file']} not found in {ohlc_dir}"}

        as_of_date = index_daily[-1]["date"]
        index_weeks = snt_analyzer.resample_weekly(index_daily)
        index_w_ctx = snt_analyzer.assess_nifty_weekly_regime(index_weeks, as_of_date)
        vix_thresh = float(settings["vix_panic_threshold"])
        f7_regime = _assess_market_f7_regime(m, index_daily, vix_daily, vix_threshold=vix_thresh)
        vix_val = f7_regime.get("vix")
        index_above_40w = bool(index_w_ctx["nifty_above_40w"]) if index_w_ctx["nifty_above_40w"] is not None else True
        is_panic_or_bear = (vix_val is not None and vix_val >= vix_thresh) or (not index_above_40w)

        stock_files = [
            p for p in sorted(ohlc_dir.glob("*.json")) if p.stem.upper() not in _RESERVED_STEMS
        ]

        scanned_rows: List[Dict[str, Any]] = []
        for p in stock_files:
            loaded = snt_analyzer.load_daily_series(p)
            if not loaded:
                continue
            sym, rows = loaded
            snap = _compute_stock_snapshot(sym, rows, index_weeks, f7_regime, settings)
            if snap:
                scanned_rows.append(snap)

        eng_a_hits = sorted(
            [r for r in scanned_rows if r["engine_a_verdict"] == "BREAKOUT_CONFIRMED"],
            key=lambda x: -(x["engine_a_rs13w"] if x["engine_a_rs13w"] is not None else -999.0),
        )
        eng_b_hits = sorted(
            [r for r in scanned_rows if r["engine_b_verdict"] in ("HIGH_CONVICTION", "BUY_SETUP")],
            key=lambda x: -(x["engine_b_score"] * 100.0 + (100.0 - (x["engine_b_rsi14"] or 50.0))),
        )
        unsafe_count = sum(1 for r in scanned_rows if r["unsafe_double_top"])
        cross_vetoed_count = sum(1 for r in scanned_rows if r["engine_b_cross_vetoed"])

        payload = {
            "ok": True,
            "market": m,
            "generated_at": dtmod.datetime.now().isoformat(timespec="seconds"),
            "elapsed_sec": round(time.time() - t0, 2),
            "ohlc_dir": str(ohlc_dir),
            "as_of_date": as_of_date,
            "regime": {
                "state": "STATE_2_PANIC_OR_BEAR" if is_panic_or_bear else "STATE_1_NORMAL_OR_BULL",
                "active_engine": "B" if is_panic_or_bear else "A",
                "active_engine_label": (
                    f"Engine B (F7 Dip · {cfg['vix_label']} >= {int(vix_thresh)})"
                    if is_panic_or_bear
                    else "Engine A (stocksntrends v1.1)"
                ),
                "index_label": cfg["index_label"],
                "vix_label": cfg["vix_label"],
                "vix_panic_threshold": vix_thresh,
                "nifty_close": index_w_ctx["nifty_close"],
                "nifty_sma40": index_w_ctx["nifty_sma40"],
                "nifty_above_40w": index_above_40w,
                "india_vix": round(float(vix_val), 2) if vix_val is not None else None,
                "f7_regime": f7_regime.get("regime"),
                "size_multiplier": f7_regime.get("size_multiplier"),
            },
            "counts": {
                "scanned": len(scanned_rows),
                "engine_a_breakouts": len(eng_a_hits),
                "engine_b_f7_setups": len(eng_b_hits),
                "unsafe_double_tops": unsafe_count,
                "cross_vetoed_unsafe": cross_vetoed_count,
            },
            "engine_a_candidates": eng_a_hits,
            "engine_b_candidates": eng_b_hits,
            "all_scanned": scanned_rows,
        }
        cache_path.write_text(json.dumps(payload))
        _SCAN_CACHE[m] = payload
        return payload


def enrich_trades(market: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    m = norm_market(market)
    settings = read_settings(m)
    with _DB_LOCK:
        conn = get_db()
        try:
            open_rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM trades WHERE status='OPEN' AND market=? ORDER BY entry_date DESC, id DESC", (m,)
                ).fetchall()
            ]
            closed_rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM trades WHERE status='CLOSED' AND market=? ORDER BY exit_date DESC, id DESC", (m,)
                ).fetchall()
            ]
        finally:
            conn.close()

    open_enriched: List[Dict[str, Any]] = []
    invested = 0.0
    market_val = 0.0
    unrealized_total = 0.0

    for tr in open_rows:
        sym = tr["symbol"].upper()
        entry_px = float(tr["entry_price"])
        qty = int(tr["qty"])
        engine = tr["engine"].upper()
        rows = _load_symbol_rows(m, sym)

        latest_close = entry_px
        latest_date = tr["entry_date"]
        computed_peak = max(float(tr["peak_price"] or entry_px), entry_px)
        suggested_sl = float(tr["current_sl"] or tr["initial_sl"] or entry_px * 0.9)
        atr_val = None
        be_armed = False

        if rows:
            latest_close = float(rows[-1]["close"])
            latest_date = rows[-1]["date"]
            since_entry = [r for r in rows if r["date"] >= tr["entry_date"]]
            if since_entry:
                computed_peak = max(computed_peak, max(float(r["high"]) for r in since_entry))

            if engine == "A":
                weeks = snt_analyzer.resample_weekly(rows)
                if len(weeks) >= 3:
                    atr_val = snt_analyzer.calc_weekly_atr(weeks, len(weeks) - 1, 14)
                be_thresh = entry_px * 1.10
                if computed_peak >= be_thresh:
                    be_armed = True
                    suggested_sl = max(suggested_sl, entry_px * 1.003)
                if atr_val is not None:
                    suggested_sl = max(suggested_sl, computed_peak - 2.0 * atr_val)
                be_trigger = float(tr["be_trigger"] or round(be_thresh, 2))
            else:
                atr_val = f7_analyzer.calc_atr(rows, 14)
                be_thresh = entry_px * 1.06
                if computed_peak >= be_thresh:
                    be_armed = True
                    suggested_sl = max(suggested_sl, entry_px * 1.002)
                if atr_val is not None:
                    suggested_sl = max(suggested_sl, computed_peak - 2.0 * atr_val)
                be_trigger = float(tr["be_trigger"] or round(be_thresh, 2))
        else:
            be_trigger = float(tr["be_trigger"] or round(entry_px * (1.10 if engine == "A" else 1.06), 2))

        pos_invested = entry_px * qty
        pos_val = latest_close * qty
        pos_pnl = pos_val - pos_invested
        pos_pnl_pct = ((latest_close / entry_px) - 1.0) * 100.0 if entry_px > 0 else 0.0
        cur_sl = float(tr["current_sl"]) if tr["current_sl"] is not None else None
        suggested_sl = round(suggested_sl, 2)
        stop_hit = cur_sl is not None and latest_close <= cur_sl
        trail_upgrade = cur_sl is None or (suggested_sl > cur_sl * 1.005)

        invested += pos_invested
        market_val += pos_val
        unrealized_total += pos_pnl

        open_enriched.append({
            **tr,
            "latest_close": round(latest_close, 2),
            "latest_date": latest_date,
            "invested_inr": round(pos_invested, 2),
            "market_value_inr": round(pos_val, 2),
            "unrealized_pnl_inr": round(pos_pnl, 2),
            "unrealized_pnl_pct": round(pos_pnl_pct, 2),
            "computed_peak": round(computed_peak, 2),
            "be_trigger": round(be_trigger, 2),
            "be_armed": be_armed,
            "suggested_trail_sl": suggested_sl,
            "trail_upgrade_available": trail_upgrade,
            "stop_hit": stop_hit,
            "atr_used": round(atr_val, 2) if atr_val is not None else None,
        })

    realized_total = 0.0
    wins = 0
    closed_enriched: List[Dict[str, Any]] = []
    for tr in closed_rows:
        entry_px = float(tr["entry_price"])
        exit_px = float(tr["exit_price"] or entry_px)
        qty = int(tr["qty"])
        pnl = (exit_px - entry_px) * qty
        pnl_pct = ((exit_px / entry_px) - 1.0) * 100.0 if entry_px > 0 else 0.0
        realized_total += pnl
        if pnl > 0:
            wins += 1
        closed_enriched.append({
            **tr,
            "realized_pnl_inr": round(pnl, 2),
            "realized_pnl_pct": round(pnl_pct, 2),
        })

    cap = settings["capital"]
    max_slots = settings["max_slots"]
    free_slots = max(0, max_slots - len(open_enriched))
    slot_cap = cap / max(max_slots, 1)
    cash_parked = max(0.0, cap - invested)

    kpis = {
        "market": m,
        "currency": MARKETS[m]["currency"],
        "cash_etf": MARKETS[m]["cash_etf"],
        "capital_inr": round(cap, 2),
        "slot_capital_inr": round(slot_cap, 2),
        "max_slots": max_slots,
        "open_slots": len(open_enriched),
        "free_slots": free_slots,
        "invested_inr": round(invested, 2),
        "market_value_inr": round(market_val, 2),
        "unrealized_pnl_inr": round(unrealized_total, 2),
        "unrealized_pnl_pct": round((unrealized_total / invested) * 100.0, 2) if invested > 0 else 0.0,
        "realized_pnl_inr": round(realized_total, 2),
        "closed_count": len(closed_enriched),
        "win_rate_pct": round((wins / len(closed_enriched)) * 100.0, 1) if closed_enriched else 0.0,
        "liquidbees_inr": round(cash_parked, 2),
        "est_annual_liquid_inr": round(cash_parked * (settings["cash_apr_pct"] / 100.0), 2),
    }
    return open_enriched, closed_enriched, kpis


def compute_global_summary() -> Dict[str, Any]:
    fx = get_usdinr_rate()
    _, _, nse_kpis = enrich_trades("NSE")
    _, _, us_kpis = enrich_trades("NASDAQ")

    nse_total_inr = nse_kpis["market_value_inr"] + nse_kpis["liquidbees_inr"]
    us_total_usd = us_kpis["market_value_inr"] + us_kpis["liquidbees_inr"]
    combined_value_inr = nse_total_inr + us_total_usd * fx
    combined_capital_inr = nse_kpis["capital_inr"] + us_kpis["capital_inr"] * fx
    combined_unrealized_inr = nse_kpis["unrealized_pnl_inr"] + us_kpis["unrealized_pnl_inr"] * fx
    combined_realized_inr = nse_kpis["realized_pnl_inr"] + us_kpis["realized_pnl_inr"] * fx
    combined_cash_inr = nse_kpis["liquidbees_inr"] + us_kpis["liquidbees_inr"] * fx

    calibration_alerts = []
    for cm in ("NSE", "NASDAQ"):
        cs = calibrator.get_calibration_status(cm)
        calibration_alerts.append({
            "market": cm,
            "is_due": cs["is_due"],
            "is_due_soon": cs["is_due_soon"],
            "is_snoozed": cs["is_snoozed"],
            "reminder_active": cs["reminder_active"],
            "days_until_due": cs["days_until_due"],
            "next_due_date": cs["next_due_date"],
            "health_status": cs["health_status"],
            "active_vix_threshold": cs["active_vix_threshold"],
        })

    return {
        "usdinr_rate": fx,
        "nse_total_inr": round(nse_total_inr, 2),
        "nse_open_slots": nse_kpis["open_slots"],
        "nse_max_slots": nse_kpis["max_slots"],
        "nasdaq_total_usd": round(us_total_usd, 2),
        "nasdaq_open_slots": us_kpis["open_slots"],
        "nasdaq_max_slots": us_kpis["max_slots"],
        "total_capital_inr": round(combined_capital_inr, 2),
        "total_capital_usd": round(combined_capital_inr / fx, 2) if fx > 0 else 0.0,
        "combined_value_inr": round(combined_value_inr, 2),
        "combined_value_usd": round(combined_value_inr / fx, 2) if fx > 0 else 0.0,
        "combined_unrealized_inr": round(combined_unrealized_inr, 2),
        "combined_realized_inr": round(combined_realized_inr, 2),
        "combined_cash_inr": round(combined_cash_inr, 2),
        "total_open_slots": nse_kpis["open_slots"] + us_kpis["open_slots"],
        "total_max_slots": nse_kpis["max_slots"] + us_kpis["max_slots"],
        "calibration_alerts": calibration_alerts,
    }


def get_stock_detail(market: str, symbol: str) -> Dict[str, Any]:
    m = norm_market(market)
    cfg = MARKETS[m]
    sym = symbol.strip().upper()
    rows = _load_symbol_rows(m, sym)
    if not rows:
        return {"ok": False, "error": f"No {m} OHLC data found for {sym}"}

    ohlc_dir = get_ohlc_dir(m)
    index_path = ohlc_dir / cfg["index_file"]
    vix_path = ohlc_dir / cfg["vix_file"]
    index_daily = snt_analyzer.load_daily_series(index_path)[1] if index_path.exists() else []
    vix_daily = snt_analyzer.load_daily_series(vix_path)[1] if vix_path.exists() else None
    index_weeks = snt_analyzer.resample_weekly(index_daily) if index_daily else []
    f7_regime = _assess_market_f7_regime(m, index_daily, vix_daily) if index_daily else {"regime": "UNKNOWN", "size_multiplier": 1.0}
    settings = read_settings(m)

    weeks = snt_analyzer.resample_weekly(rows)
    res_a = snt_analyzer.analyze_weeks(
        sym,
        weeks,
        min_zz_req=2,
        negation_weeks=2,
        strict_body_wick=True,
        use_unsafe_veto=True,
        require_40wma=True,
        nifty_weeks=index_weeks,
        capital=settings["capital"],
        max_slots=settings["max_slots"],
        risk_pct=settings["risk_pct_a"],
    )
    res_b = _safe_f7_analyze(sym, rows, f7_regime, settings["capital"], settings["risk_pct_b"])

    w_closes = [w["close"] for w in weeks]
    weekly_bars = [
        {
            "time": w["week_end_date"],
            "open": round(w["open"], 2),
            "high": round(w["high"], 2),
            "low": round(w["low"], 2),
            "close": round(w["close"], 2),
            "volume": int(w["volume"]),
            "sma40": round(sum(w_closes[i - 39 : i + 1]) / 40.0, 2) if i >= 39 else None,
        }
        for i, w in enumerate(weeks)
    ]

    d_closes = [float(r["close"]) for r in rows]
    daily_bars = [
        {
            "time": r["date"],
            "open": round(float(r["open"]), 2),
            "high": round(float(r["high"]), 2),
            "low": round(float(r["low"]), 2),
            "close": round(float(r["close"]), 2),
            "volume": int(r.get("volume", 0) or 0),
            "sma20": round(sum(d_closes[i - 19 : i + 1]) / 20.0, 2) if i >= 19 else None,
            "sma200": round(sum(d_closes[i - 199 : i + 1]) / 200.0, 2) if i >= 199 else None,
        }
        for i, r in enumerate(rows)
    ]

    with _DB_LOCK:
        conn = get_db()
        try:
            sym_trades = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM trades WHERE UPPER(symbol)=? AND market=? ORDER BY id DESC", (sym, m)
                ).fetchall()
            ]
        finally:
            conn.close()

    return {
        "ok": True,
        "market": m,
        "symbol": sym,
        "latest_date": rows[-1]["date"],
        "latest_close": round(float(rows[-1]["close"]), 2),
        "weekly_bars": weekly_bars[-160:],
        "daily_bars": daily_bars[-260:],
        "engine_a": res_a,
        "engine_b": res_b,
        "trades": sym_trades,
    }


def create_trade(payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    m = norm_market(payload.get("market"))
    sym = str(payload.get("symbol") or "").strip().upper()
    if not sym:
        return 400, {"ok": False, "error": "symbol is required"}
    try:
        entry_price = float(payload["entry_price"])
        qty = int(payload["qty"])
    except (KeyError, TypeError, ValueError):
        return 400, {"ok": False, "error": "entry_price and qty must be valid numbers"}
    if entry_price <= 0 or qty <= 0:
        return 400, {"ok": False, "error": "entry_price and qty must be > 0"}

    engine = str(payload.get("engine") or "A").strip().upper()
    if engine not in ("A", "B", "MANUAL"):
        engine = "MANUAL"
    entry_date = str(payload.get("entry_date") or dtmod.date.today().isoformat()).strip()
    notes = str(payload.get("notes") or "").strip()

    initial_sl = payload.get("initial_sl")
    be_trigger = payload.get("be_trigger")

    if initial_sl is None or initial_sl == "" or be_trigger is None or be_trigger == "":
        rows = _load_symbol_rows(m, sym)
        if rows:
            if engine == "A":
                weeks = snt_analyzer.resample_weekly(rows)
                atr_w = snt_analyzer.calc_weekly_atr(weeks, len(weeks) - 1, 14) if len(weeks) >= 3 else entry_price * 0.05
                if initial_sl in (None, ""):
                    initial_sl = round(max(entry_price - 2.0 * atr_w, 0.01), 2)
                if be_trigger in (None, ""):
                    be_trigger = round(entry_price * 1.10, 2)
            else:
                atr_d = f7_analyzer.calc_atr(rows, 14) or entry_price * 0.025
                if initial_sl in (None, ""):
                    initial_sl = round(max(entry_price - 2.0 * atr_d, 0.01), 2)
                if be_trigger in (None, ""):
                    be_trigger = round(entry_price * 1.06, 2)
        else:
            if initial_sl in (None, ""):
                initial_sl = round(entry_price * 0.90, 2)
            if be_trigger in (None, ""):
                be_trigger = round(entry_price * (1.10 if engine == "A" else 1.06), 2)

    sl_val = float(initial_sl)
    be_val = float(be_trigger)
    now = dtmod.datetime.now().isoformat(timespec="seconds")

    with _DB_LOCK:
        conn = get_db()
        try:
            cur = conn.execute(
                """
                INSERT INTO trades (
                  market, symbol, engine, status, entry_date, entry_price, qty,
                  initial_sl, current_sl, be_trigger, peak_price, notes, created_at
                ) VALUES (?, ?, ?, 'OPEN', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (m, sym, engine, entry_date, entry_price, qty, sl_val, sl_val, be_val, entry_price, notes, now),
            )
            conn.commit()
            trade_id = cur.lastrowid
            row = dict(conn.execute("SELECT * FROM trades WHERE id=?", (trade_id,)).fetchone())
        finally:
            conn.close()
    return 201, {"ok": True, "trade": row}


def sell_trade(trade_id: int, payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    try:
        exit_price = float(payload["exit_price"])
    except (KeyError, TypeError, ValueError):
        return 400, {"ok": False, "error": "exit_price is required"}
    if exit_price <= 0:
        return 400, {"ok": False, "error": "exit_price must be > 0"}

    exit_date = str(payload.get("exit_date") or dtmod.date.today().isoformat()).strip()
    exit_reason = str(payload.get("exit_reason") or "MANUAL_EXIT").strip()
    notes = payload.get("notes")

    with _DB_LOCK:
        conn = get_db()
        try:
            row = conn.execute("SELECT * FROM trades WHERE id=?", (trade_id,)).fetchone()
            if not row:
                return 404, {"ok": False, "error": "Trade not found"}
            tr = dict(row)
            if tr["status"] != "OPEN":
                return 400, {"ok": False, "error": "Trade is already closed"}

            cur_qty = int(tr["qty"])
            sell_qty = int(payload.get("sell_qty") or cur_qty)
            if sell_qty <= 0 or sell_qty > cur_qty:
                return 400, {"ok": False, "error": f"sell_qty must be between 1 and {cur_qty}"}

            merged_notes = str(notes).strip() if notes is not None else (tr["notes"] or "")
            if sell_qty < cur_qty:
                remaining = cur_qty - sell_qty
                conn.execute("UPDATE trades SET qty=? WHERE id=?", (remaining, trade_id))
                now = dtmod.datetime.now().isoformat(timespec="seconds")
                cur = conn.execute(
                    """
                    INSERT INTO trades (
                      market, symbol, engine, status, entry_date, entry_price, qty,
                      initial_sl, current_sl, be_trigger, peak_price,
                      exit_date, exit_price, exit_reason, notes, created_at
                    ) VALUES (?, ?, ?, 'CLOSED', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        tr["market"], tr["symbol"], tr["engine"], tr["entry_date"], tr["entry_price"], sell_qty,
                        tr["initial_sl"], tr["current_sl"], tr["be_trigger"], tr["peak_price"],
                        exit_date, exit_price, exit_reason, merged_notes or f"Partial exit ({sell_qty}/{cur_qty})", now,
                    ),
                )
                closed_id = cur.lastrowid
                conn.commit()
                closed_row = dict(conn.execute("SELECT * FROM trades WHERE id=?", (closed_id,)).fetchone())
                return 200, {"ok": True, "partial": True, "remaining_qty": remaining, "closed_trade": closed_row}
            else:
                conn.execute(
                    """
                    UPDATE trades
                    SET status='CLOSED', exit_date=?, exit_price=?, exit_reason=?, notes=?
                    WHERE id=?
                    """,
                    (exit_date, exit_price, exit_reason, merged_notes, trade_id),
                )
                conn.commit()
                closed_row = dict(conn.execute("SELECT * FROM trades WHERE id=?", (trade_id,)).fetchone())
                return 200, {"ok": True, "partial": False, "closed_trade": closed_row}
        finally:
            conn.close()


def patch_trade(trade_id: int, payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    updates: List[str] = []
    params: List[Any] = []
    for field in ("current_sl", "peak_price", "notes", "be_trigger"):
        if field in payload and payload[field] is not None:
            updates.append(f"{field}=?")
            params.append(float(payload[field]) if field != "notes" else str(payload[field]))
    if not updates:
        return 400, {"ok": False, "error": "No valid fields to update"}
    params.append(trade_id)

    with _DB_LOCK:
        conn = get_db()
        try:
            res = conn.execute(f"UPDATE trades SET {', '.join(updates)} WHERE id=?", params)
            conn.commit()
            if res.rowcount == 0:
                return 404, {"ok": False, "error": "Trade not found"}
            row = dict(conn.execute("SELECT * FROM trades WHERE id=?", (trade_id,)).fetchone())
            return 200, {"ok": True, "trade": row}
        finally:
            conn.close()


def delete_trade(trade_id: int) -> Tuple[int, Dict[str, Any]]:
    with _DB_LOCK:
        conn = get_db()
        try:
            res = conn.execute("DELETE FROM trades WHERE id=?", (trade_id,))
            conn.commit()
            if res.rowcount == 0:
                return 404, {"ok": False, "error": "Trade not found"}
            return 200, {"ok": True, "deleted_id": trade_id}
        finally:
            conn.close()


def get_backtests(market: str) -> Dict[str, Any]:
    m = norm_market(market)
    if m == "NASDAQ":
        for bt_path in (NASDAQ_BACKTEST_PATH, NASDAQ_BACKTEST_REF_PATH):
            if bt_path.exists():
                try:
                    data = json.loads(bt_path.read_text())
                    return {"ok": True, **data}
                except Exception as exc:
                    return {"ok": False, "error": f"Failed to read NASDAQ backtest JSON: {exc}"}
    return {"ok": True, **NSE_BACKTEST_STATIC_DATA}


def get_sync_pin() -> str:
    with _DB_LOCK:
        conn = get_db()
        try:
            row = conn.execute("SELECT value FROM settings WHERE key='sync_pin'").fetchone()
            return str(row["value"]) if row else ""
        finally:
            conn.close()


def set_sync_pin(pin: str) -> str:
    clean = re.sub(r"\s+", "", str(pin or ""))[:16]
    with _DB_LOCK:
        conn = get_db()
        try:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES ('sync_pin', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (clean,),
            )
            conn.commit()
        finally:
            conn.close()
    return clean


def detect_lan_ips() -> Dict[str, Optional[str]]:
    lan_ip: Optional[str] = None
    tailscale_ip: Optional[str] = None
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            lan_ip = ip
    except Exception:
        pass
    if not lan_ip:
        try:
            _, _, addrs = socket.gethostbyname_ex(socket.gethostname())
            for a in addrs:
                if a and not a.startswith("127.") and not a.startswith("169.254."):
                    if a.startswith("100."):
                        tailscale_ip = a
                    elif not lan_ip:
                        lan_ip = a
        except Exception:
            pass
    try:
        out = subprocess.check_output(["ifconfig"], text=True, stderr=subprocess.DEVNULL, timeout=2)
        for m in re.finditer(r"inet\s+(100\.\d+\.\d+\.\d+)\s", out):
            tailscale_ip = m.group(1)
            break
    except Exception:
        pass
    return {"lan_ip": lan_ip, "tailscale_ip": tailscale_ip}


def _scanner_news_symbols(scan: Dict[str, Any]) -> List[str]:
    syms: List[str] = []
    for key in ("engine_a_candidates", "engine_b_candidates"):
        for r in (scan.get(key) or []):
            s = str(r.get("symbol") or "").upper()
            if s and s not in syms:
                syms.append(s)
    if len(syms) < 6:
        near = [
            r for r in (scan.get("all_scanned") or [])
            if r.get("engine_a_verdict") in ("SKIP_BEAR_MARKET", "FLAG_FORMING_WAIT")
        ]
        near.sort(key=lambda x: -(x.get("engine_a_rs13w") if x.get("engine_a_rs13w") is not None else -999.0))
        for r in near:
            s = str(r.get("symbol") or "").upper()
            if s and s not in syms:
                syms.append(s)
            if len(syms) >= 8:
                break
    return syms[:8]


def build_market_news(market: str, force: bool = False, cache_only: bool = False) -> Dict[str, Any]:
    m = norm_market(market)
    if cache_only and not force:
        cached = news_fetcher.load_cached_market_news(m)
        if cached:
            return cached
        return {
            "ok": True,
            "market": m,
            "fetched_at": "",
            "counts": {"total": 0, "portfolio": 0, "scanner": 0, "macro": 0},
            "portfolio_symbols": [],
            "scanner_symbols": [],
            "items": [],
        }
    with _DB_LOCK:
        conn = get_db()
        try:
            port_syms = [
                str(r["symbol"]).upper()
                for r in conn.execute("SELECT DISTINCT symbol FROM trades WHERE status='OPEN' AND market=?", (m,)).fetchall()
            ]
        finally:
            conn.close()
    scan = run_full_scan(market=m, force=False)
    scan_syms = _scanner_news_symbols(scan)
    return news_fetcher.get_market_news(m, port_syms, scan_syms, force=force)


def build_sync_bundle(include_news: bool = True) -> Dict[str, Any]:
    global_summary = compute_global_summary()
    markets_payload: Dict[str, Any] = {}
    for m in ("NSE", "NASDAQ"):
        settings = read_settings(m)
        scan = run_full_scan(market=m, force=False)
        open_tr, closed_tr, kpis = enrich_trades(m)
        overview = {
            "ok": True,
            "market": m,
            "market_meta": market_meta_public(m),
            "settings": settings,
            "kpis": kpis,
            "open_trades": open_tr,
            "closed_trades": closed_tr,
            "scan": scan,
            "calibration": calibrator.get_calibration_status(m),
            "global_summary": global_summary,
        }
        entry: Dict[str, Any] = {
            "overview": overview,
            "backtests": get_backtests(m),
        }
        if include_news:
            entry["news"] = build_market_news(m, force=False, cache_only=True)
        markets_payload[m] = entry
    return {
        "ok": True,
        "synced_at": dtmod.datetime.now().isoformat(timespec="seconds"),
        "global_summary": global_summary,
        "markets": markets_payload,
    }


def apply_sync_ops(ops: List[Dict[str, Any]]) -> Dict[str, Any]:
    applied_ids: List[str] = []
    failed: List[Dict[str, Any]] = []
    now_iso = dtmod.datetime.now().isoformat(timespec="seconds")

    for op in ops:
        op_id = str(op.get("client_op_id") or "").strip()
        op_type = str(op.get("type") or "").strip().upper()
        market = norm_market(op.get("market"))
        payload = op.get("payload") or {}
        if not op_id or not op_type:
            failed.append({"client_op_id": op_id, "error": "Missing client_op_id or type"})
            continue

        with _DB_LOCK:
            conn = get_db()
            try:
                seen = conn.execute("SELECT 1 FROM applied_sync_ops WHERE client_op_id=?", (op_id,)).fetchone()
            finally:
                conn.close()
        if seen:
            applied_ids.append(op_id)
            continue

        try:
            code = 400
            res: Dict[str, Any] = {"ok": False, "error": f"Unknown op type: {op_type}"}
            if op_type == "CREATE_TRADE":
                payload = {**payload, "market": market}
                code, res = create_trade(payload)
            elif op_type == "SELL_TRADE":
                tid = int(payload.get("trade_id") or payload.get("id"))
                code, res = sell_trade(tid, payload)
            elif op_type == "PATCH_TRADE":
                tid = int(payload.get("trade_id") or payload.get("id"))
                code, res = patch_trade(tid, payload)
            elif op_type == "DELETE_TRADE":
                tid = int(payload.get("trade_id") or payload.get("id"))
                code, res = delete_trade(tid)
            elif op_type == "UPDATE_SETTINGS":
                updated = write_settings(market, payload)
                code, res = 200, {"ok": True, "settings": updated}

            if 200 <= code < 300 and res.get("ok", True):
                with _DB_LOCK:
                    conn = get_db()
                    try:
                        conn.execute(
                            "INSERT OR IGNORE INTO applied_sync_ops (client_op_id, market, op_type, applied_at) VALUES (?, ?, ?, ?)",
                            (op_id, market, op_type, now_iso),
                        )
                        conn.commit()
                    finally:
                        conn.close()
                applied_ids.append(op_id)
            else:
                failed.append({"client_op_id": op_id, "error": res.get("error", f"HTTP {code}")})
        except Exception as exc:
            failed.append({"client_op_id": op_id, "error": str(exc)})

    return {
        "ok": True,
        "applied_ids": applied_ids,
        "failed": failed,
        "bundle": build_sync_bundle(include_news=True),
    }


class AppHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stdout.write(f"[{dtmod.datetime.now().strftime('%H:%M:%S')}] {fmt % args}\n")

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Sync-Pin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS")

    def _send_json(self, code: int, payload: Any) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self._send_cors_headers()
        self.end_headers()
        self.wfile.write(raw)

    def _is_localhost(self) -> bool:
        addr = self.client_address[0] if self.client_address else ""
        return addr in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

    def _check_auth(self, path: str) -> bool:
        if not path.startswith("/api/") or path == "/api/health":
            return True
        if self._is_localhost():
            return True
        pin = get_sync_pin()
        if not pin:
            return True
        supplied = str(self.headers.get("X-Sync-Pin") or "").strip()
        if supplied and secrets.compare_digest(supplied, pin):
            return True
        self._send_json(401, {"ok": False, "error": "Invalid or missing Sync PIN"})
        return False

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._send_cors_headers()
        self.end_headers()

    def _read_json(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def _market_from_qs(self, qs: Dict[str, List[str]]) -> str:
        return norm_market((qs.get("market") or ["NSE"])[0])

    def _serve_static(self, path: str) -> None:
        if not WEB_DIST_DIR.exists():
            self._send_json(503, {"ok": False, "error": "Frontend build missing. Run `cd app/web && npm run build`."})
            return
        rel = path.lstrip("/") or "index.html"
        target = (WEB_DIST_DIR / rel).resolve()
        if not str(target).startswith(str(WEB_DIST_DIR.resolve())) or not target.is_file():
            target = WEB_DIST_DIR / "index.html"
        mime, _ = mimetypes.guess_type(str(target))
        if target.suffix == ".webmanifest":
            mime = "application/manifest+json"
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", f"{mime or 'application/octet-stream'}")
        self.send_header("Content-Length", str(len(data)))
        if target.name in ("sw.js", "manifest.webmanifest"):
            self.send_header("Cache-Control", "no-cache")
        if target.name == "sw.js":
            self.send_header("Service-Worker-Allowed", "/")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        qs = parse_qs(parsed.query)
        market = self._market_from_qs(qs)

        if not self._check_auth(path):
            return

        if path == "/api/health":
            self._send_json(200, {
                "ok": True,
                "markets": list(MARKETS.keys()),
                "nse_ohlc": str(get_ohlc_dir("NSE")),
                "nasdaq_ohlc": str(get_ohlc_dir("NASDAQ")),
                "usdinr_rate": get_usdinr_rate(),
                "db": str(DB_PATH),
                "pin_required": (not self._is_localhost()) and bool(get_sync_pin()),
            })
            return

        if path == "/api/news":
            refresh = (qs.get("refresh") or ["0"])[0] in ("1", "true", "yes")
            self._send_json(200, build_market_news(market, force=refresh))
            return

        if path.startswith("/api/news/stock/"):
            sym = path[len("/api/news/stock/") :].strip("/")
            refresh = (qs.get("refresh") or ["0"])[0] in ("1", "true", "yes")
            self._send_json(200, news_fetcher.get_symbol_news(market, sym, force=refresh))
            return

        if path == "/api/sync/info":
            ips = detect_lan_ips()
            port = int(os.environ.get("PORT", "8787"))
            host = os.environ.get("HOST", "127.0.0.1")
            lan_ip = ips["lan_ip"]
            ts_ip = ips["tailscale_ip"]
            self._send_json(200, {
                "ok": True,
                "port": port,
                "host": host,
                "is_lan_mode": host == "0.0.0.0",
                "lan_ip": lan_ip,
                "lan_url": f"http://{lan_ip}:{port}" if lan_ip else None,
                "tailscale_ip": ts_ip,
                "tailscale_url": f"http://{ts_ip}:{port}" if ts_ip else None,
                "sync_pin": get_sync_pin(),
            })
            return

        if path == "/api/sync/bundle":
            self._send_json(200, build_sync_bundle(include_news=True))
            return

        if path == "/api/overview":
            settings = read_settings(market)
            scan = run_full_scan(market=market, force=False)
            open_tr, closed_tr, kpis = enrich_trades(market)
            self._send_json(200, {
                "ok": True,
                "market": market,
                "market_meta": market_meta_public(market),
                "settings": settings,
                "kpis": kpis,
                "open_trades": open_tr,
                "closed_trades": closed_tr,
                "scan": scan,
                "calibration": calibrator.get_calibration_status(market),
                "global_summary": compute_global_summary(),
            })
            return

        if path == "/api/calibration":
            self._send_json(200, {"ok": True, **calibrator.get_calibration_status(market)})
            return

        if path.startswith("/api/stock/"):
            sym = path[len("/api/stock/") :].strip("/")
            detail = get_stock_detail(market, sym)
            self._send_json(200 if detail.get("ok") else 404, detail)
            return

        if path == "/api/backtests":
            res = get_backtests(market)
            self._send_json(200 if res.get("ok") else 404, res)
            return

        if path.startswith("/api/"):
            self._send_json(404, {"ok": False, "error": f"Unknown API endpoint: {path}"})
            return

        self._serve_static(path)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        if not self._check_auth(path):
            return
        qs = parse_qs(parsed.query)
        try:
            body = self._read_json()
        except Exception as exc:
            self._send_json(400, {"ok": False, "error": f"Invalid JSON: {exc}"})
            return
        market = norm_market(body.get("market") or (qs.get("market") or ["NSE"])[0])

        if path == "/api/sync/push":
            ops = body.get("ops") or []
            if not isinstance(ops, list):
                self._send_json(400, {"ok": False, "error": "'ops' must be a list"})
                return
            self._send_json(200, apply_sync_ops(ops))
            return

        if path == "/api/scan":
            refresh_info = refresh_ohlc_data(market) if body.get("refresh") else None
            scan = run_full_scan(market=market, force=True)
            self._send_json(200, {"ok": True, "market": market, "refresh": refresh_info, "scan": scan})
            return

        if path == "/api/calibration/run":
            refresh_info = refresh_ohlc_data(market) if body.get("refresh") else None
            cal_res = calibrator.run_calibration(market)
            code = 200 if cal_res.get("ok") else 500
            self._send_json(code, {**cal_res, "refresh": refresh_info})
            return

        if path == "/api/calibration/apply":
            vix_th = body.get("vix_threshold")
            mark_only = bool(body.get("mark_reviewed_only", False))
            res = calibrator.apply_calibration(
                market,
                vix_threshold=float(vix_th) if vix_th is not None else None,
                mark_reviewed_only=mark_only,
            )
            if res.get("threshold_changed"):
                with _SCAN_LOCK:
                    _SCAN_CACHE[market] = None
                run_full_scan(market=market, force=True)
            self._send_json(200, {**res, "settings": read_settings(market)})
            return

        if path == "/api/calibration/snooze":
            days = int(body.get("days", 14))
            res = calibrator.snooze_calibration(market, days=days)
            self._send_json(200, res)
            return

        if path == "/api/trades":
            body["market"] = market
            code, payload = create_trade(body)
            self._send_json(code, payload)
            return

        if path.startswith("/api/trades/") and path.endswith("/sell"):
            parts = path.strip("/").split("/")
            if len(parts) == 4 and parts[2].isdigit():
                code, payload = sell_trade(int(parts[2]), body)
                self._send_json(code, payload)
                return

        self._send_json(404, {"ok": False, "error": f"Unknown POST endpoint: {path}"})

    def do_PATCH(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        if not self._check_auth(path):
            return
        parts = path.strip("/").split("/")
        if len(parts) == 3 and parts[0] == "api" and parts[1] == "trades" and parts[2].isdigit():
            try:
                body = self._read_json()
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": f"Invalid JSON: {exc}"})
                return
            code, payload = patch_trade(int(parts[2]), body)
            self._send_json(code, payload)
            return
        self._send_json(404, {"ok": False, "error": f"Unknown PATCH endpoint: {path}"})

    def do_PUT(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        if not self._check_auth(path):
            return
        qs = parse_qs(parsed.query)
        if path == "/api/sync/pin":
            try:
                body = self._read_json()
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": f"Invalid JSON: {exc}"})
                return
            pin = set_sync_pin(str(body.get("sync_pin") or body.get("pin") or ""))
            self._send_json(200, {"ok": True, "sync_pin": pin})
            return
        if path == "/api/settings":
            try:
                body = self._read_json()
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": f"Invalid JSON: {exc}"})
                return
            market = norm_market(body.get("market") or (qs.get("market") or ["NSE"])[0])
            updated = write_settings(market, body)
            self._send_json(200, {"ok": True, "market": market, "settings": updated})
            return
        self._send_json(404, {"ok": False, "error": f"Unknown PUT endpoint: {path}"})

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        if not self._check_auth(path):
            return
        parts = path.strip("/").split("/")
        if len(parts) == 3 and parts[0] == "api" and parts[1] == "trades" and parts[2].isdigit():
            code, payload = delete_trade(int(parts[2]))
            self._send_json(code, payload)
            return
        self._send_json(404, {"ok": False, "error": f"Unknown DELETE endpoint: {path}"})


def main() -> None:
    init_db()
    if "--refresh-only" in sys.argv:
        for m in ("NSE", "NASDAQ"):
            res = refresh_ohlc_data(m)
            print(
                f"[{m}] Refreshed {res.get('stocks_updated', 0)}/{res.get('stocks_total', 0)} stocks "
                f"(idx={res.get('index_updated')}, vix={res.get('vix_updated')}, {res.get('elapsed_sec')}s)"
            )
        return
    if "--print-lan-info" in sys.argv:
        ips = detect_lan_ips()
        port = int(os.environ.get("PORT", "8787"))
        print(f"LAN URL:       http://{ips['lan_ip']}:{port}" if ips["lan_ip"] else "LAN URL:       (unavailable)")
        if ips["tailscale_ip"]:
            print(f"Tailscale URL: http://{ips['tailscale_ip']}:{port}")
        print(f"Sync PIN:      {get_sync_pin()}")
        return
    port = int(os.environ.get("PORT", "8787"))
    host = os.environ.get("HOST", "127.0.0.1")
    server = ThreadingHTTPServer((host, port), AppHandler)
    print(f"Dual-Market (NSE | NASDAQ) Scanner & Portfolio running at http://{host}:{port}")
    if host == "0.0.0.0":
        ips = detect_lan_ips()
        if ips["lan_ip"]:
            print(f"Phone LAN URL: http://{ips['lan_ip']}:{port}")
        if ips["tailscale_ip"]:
            print(f"Tailscale URL: http://{ips['tailscale_ip']}:{port}")
        print(f"Sync PIN:      {get_sync_pin()}")
    print(f"NSE OHLC:    {get_ohlc_dir('NSE')}")
    print(f"NASDAQ OHLC: {get_ohlc_dir('NASDAQ')}")
    print(f"USD/INR FX:  {get_usdinr_rate()}")
    print(f"SQLite DB:   {DB_PATH}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        server.server_close()


if __name__ == "__main__":
    main()
