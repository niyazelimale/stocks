#!/usr/bin/env python3
"""
RLN Oversold Flush Scanner (Zero-dependency Python 3)

Scores NSE stocks against the reverse-engineered @rlnarayanan entry fingerprint:
  1. Oversold momentum: RSI(14) <= 35 (bonus <= 32)
  2. Extended below mean: Close <= -5% below 20-DMA
  3. Pullback depth: -10% to -25% below 3-month high
  4. Sharp flush: 5-day return <= -5%
  5. Capitulation volume (bonus): Vol >= 2.0x 20-day average
  6. Anti-chase gate: flags RSI(14) > 50 or Close > 20-DMA as SKIP_CHASE

Usage:
  # Score one or more nse-bhavcopy get_stock_history JSON files:
  python3 scanner.py path/to/RELIANCE.json path/to/HCLTECH.json

  # Filter to a specific date (backtest mode):
  python3 scanner.py --as-of 2026-12-17 path/to/RELIANCE.json

  # Output JSON or save signals into Postgres (rlnarayanan_tracker):
  python3 scanner.py --json path/to/*.json
  python3 scanner.py --save-db path/to/*.json
"""

import argparse
import datetime as dtmod
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _to_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def calc_rsi(closes: List[float], period: int = 14) -> Optional[float]:
    if len(closes) < period + 1:
        return None
    gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, period + 1)]
    losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, period + 1)]
    avg_g = sum(gains) / period
    avg_l = sum(losses) / period
    for i in range(period + 1, len(closes)):
        diff = closes[i] - closes[i - 1]
        avg_g = (avg_g * (period - 1) + max(diff, 0.0)) / period
        avg_l = (avg_l * (period - 1) + max(-diff, 0.0)) / period
    if avg_l == 0:
        return 100.0
    rs = avg_g / avg_l
    return round(100.0 - (100.0 / (1.0 + rs)), 1)


def score_stock(symbol: str, rows: List[Dict[str, Any]], as_of: Optional[str] = None) -> Optional[Dict[str, Any]]:
    dedup: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        dt_val = r.get("date")
        if not isinstance(dt_val, str):
            continue
        dt_str = dt_val.strip()
        if not dt_str:
            continue
        c_val = _to_float(r.get("close"))
        h_val = _to_float(r.get("high"))
        l_val = _to_float(r.get("low"))
        if c_val is None or h_val is None or l_val is None:
            continue
        if c_val <= 0 or h_val <= 0 or l_val <= 0:
            continue
        v_val = _to_float(r.get("volume"))
        dedup[dt_str] = {
            "date": dt_str,
            "close": c_val,
            "high": h_val,
            "low": l_val,
            "volume": v_val if (v_val is not None and v_val >= 0) else 0.0,
        }

    ordered = [dedup[d] for d in sorted(dedup)]
    if as_of:
        ordered = [r for r in ordered if r["date"] <= as_of]
    if len(ordered) < 20:
        return None

    closes = [r["close"] for r in ordered]
    highs = [r["high"] for r in ordered]
    lows = [r["low"] for r in ordered]
    vols = [r["volume"] for r in ordered]

    last = ordered[-1]
    c = closes[-1]
    rsi = calc_rsi(closes, 14)
    sma20 = sum(closes[-20:]) / 20.0
    high_3m = max(highs[-63:])
    if sma20 <= 0 or high_3m <= 0:
        return None
    vs_sma20 = round(((c / sma20) - 1.0) * 100.0, 2)
    ret_5d = round(((c / closes[-6]) - 1.0) * 100.0, 2) if (len(closes) >= 6 and closes[-6] > 0) else None
    dd_3m = round(((c / high_3m) - 1.0) * 100.0, 2)

    avg_vol_20 = sum(vols[-21:-1]) / 20.0 if len(vols) >= 21 else (sum(vols[:-1]) / max(len(vols) - 1, 1))
    vol_ratio = round(vols[-1] / avg_vol_20, 2) if avg_vol_20 > 0 else None

    low_10d = min(lows[-10:]) if len(lows) >= 10 else min(lows)
    sl_largecap = round(low_10d * 0.9925, 2)   # ~0.75% below 10d swing low
    sl_cyclical = round(low_10d * 0.93, 2)     # ~7% below 10d swing low (weekly close)

    score = 0
    reasons: List[str] = []

    anti_chase = (rsi is not None and rsi > 50.0) or (vs_sma20 > 0.0)

    if rsi is not None:
        if rsi <= 32.0:
            score += 35
            reasons.append(f"RSI14 deep oversold ({rsi})")
        elif rsi <= 35.0:
            score += 30
            reasons.append(f"RSI14 oversold ({rsi})")
        elif rsi <= 42.0:
            score += 12
            reasons.append(f"RSI14 cool ({rsi})")

    if vs_sma20 <= -5.0:
        score += 20
        reasons.append(f"{vs_sma20}% below 20-DMA")
    elif vs_sma20 <= -2.0:
        score += 8
        reasons.append(f"{vs_sma20}% below 20-DMA")

    if -25.0 <= dd_3m <= -10.0:
        score += 20
        reasons.append(f"{dd_3m}% off 3M high")
    elif -35.0 <= dd_3m < -25.0:
        score += 10
        reasons.append(f"deep drawdown {dd_3m}% off 3M high (check knife risk)")

    if ret_5d is not None and ret_5d <= -5.0:
        score += 15
        reasons.append(f"sharp 5D flush ({ret_5d}%)")
    elif ret_5d is not None and ret_5d <= -2.5:
        score += 7
        reasons.append(f"5D pullback ({ret_5d}%)")

    if vol_ratio is not None and vol_ratio >= 2.0:
        score += 10
        reasons.append(f"capitulation vol ({vol_ratio}x)")

    score = min(score, 100)

    if anti_chase:
        signal = "SKIP_CHASE"
    elif score >= 65:
        signal = "STRONG_FLUSH"
    elif score >= 40:
        signal = "WATCH_DIP"
    else:
        signal = "NEUTRAL"

    return {
        "symbol": symbol,
        "date": last["date"],
        "close": round(c, 2),
        "rsi14": rsi,
        "sma20": round(sma20, 2),
        "vs_sma20_pct": vs_sma20,
        "ret_5d_pct": ret_5d,
        "dd_3m_pct": dd_3m,
        "vol_ratio_20d": vol_ratio,
        "low_10d": round(low_10d, 2),
        "sl_largecap": sl_largecap,
        "sl_cyclical": sl_cyclical,
        "rln_score": score,
        "signal": signal,
        "reasons": reasons,
    }


def load_series(path: Path) -> Optional[tuple[str, List[Dict[str, Any]]]]:
    try:
        with path.open(encoding="utf-8") as f:
            payload = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Error reading {path}: {exc}", file=sys.stderr)
        return None
    if isinstance(payload, dict) and "data" in payload:
        sym = str(payload.get("symbol") or path.stem).upper()
        return sym, payload["data"]
    if isinstance(payload, list):
        return path.stem.upper(), payload
    return None


def print_table(results: List[Dict[str, Any]]) -> None:
    if not results:
        print("No valid stock histories provided.")
        return
    header = (
        f"{'Symbol':<12} {'Date':<11} {'Close':>8} {'RSI14':>6} "
        f"{'vs20DMA':>8} {'5D%':>7} {'3M_DD%':>7} {'VolX':>6} {'Score':>5} {'Signal':<13} {'SL_LC':>8}"
    )
    print(header)
    print("-" * len(header))
    for r in sorted(results, key=lambda x: x["rln_score"], reverse=True):
        rsi_s = f"{r['rsi14']:>6.1f}" if r["rsi14"] is not None else f"{'N/A':>6}"
        ret5_s = f"{r['ret_5d_pct']:>6.1f}%" if r["ret_5d_pct"] is not None else f"{'N/A':>7}"
        vol_s = f"{r['vol_ratio_20d']:>5.2f}x" if r["vol_ratio_20d"] is not None else f"{'N/A':>6}"
        print(
            f"{r['symbol']:<12} {r['date']:<11} {r['close']:>8.2f} "
            f"{rsi_s} "
            f"{r['vs_sma20_pct']:>7.1f}% "
            f"{ret5_s} "
            f"{r['dd_3m_pct']:>6.1f}% "
            f"{vol_s} "
            f"{r['rln_score']:>5d} {r['signal']:<13} {r['sl_largecap']:>8.2f}"
        )


def _sql_text(val: Any) -> str:
    text = str(val)
    if "\x00" in text:
        raise ValueError("NUL byte not permitted in SQL string value")
    return "'" + text.replace("'", "''") + "'"


def _sql_date(val: Any) -> str:
    text = str(val)
    if not _DATE_RE.match(text):
        raise ValueError(f"Invalid SQL date format (expected YYYY-MM-DD): {text!r}")
    dtmod.date.fromisoformat(text)
    return f"'{text}'"


def _sql_num(val: Any) -> str:
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        raise ValueError(f"Boolean value not permitted for numeric column: {val!r}")
    num = float(val)
    if not math.isfinite(num):
        raise ValueError(f"Non-finite numeric value not permitted in SQL: {val!r}")
    if isinstance(val, int):
        return str(val)
    return f"{num}"


def build_upsert_sql(results: List[Dict[str, Any]]) -> str:
    ddl = """SET standard_conforming_strings = on;
BEGIN;

CREATE TABLE IF NOT EXISTS scanner_signals (
  id            BIGSERIAL PRIMARY KEY,
  symbol        TEXT NOT NULL,
  signal_date   DATE NOT NULL,
  close_price   NUMERIC(14, 2) NOT NULL,
  rsi14         NUMERIC(6, 2),
  vs_sma20_pct  NUMERIC(8, 2),
  ret_5d_pct    NUMERIC(8, 2),
  dd_3m_pct     NUMERIC(8, 2),
  vol_ratio_20d NUMERIC(10, 2),
  sl_largecap   NUMERIC(14, 2),
  sl_cyclical   NUMERIC(14, 2),
  rln_score     INTEGER NOT NULL,
  signal        TEXT NOT NULL,
  reasons       TEXT,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (symbol, signal_date)
);
"""
    parts = [ddl]
    for r in results:
        reasons_sql = _sql_text("; ".join(str(x) for x in r["reasons"]))
        parts.append(
            f"""INSERT INTO scanner_signals (
  symbol, signal_date, close_price, rsi14, vs_sma20_pct, ret_5d_pct,
  dd_3m_pct, vol_ratio_20d, sl_largecap, sl_cyclical, rln_score, signal, reasons
) VALUES (
  {_sql_text(r['symbol'])}, {_sql_date(r['date'])}, {_sql_num(r['close'])},
  {_sql_num(r['rsi14'])}, {_sql_num(r['vs_sma20_pct'])}, {_sql_num(r['ret_5d_pct'])},
  {_sql_num(r['dd_3m_pct'])}, {_sql_num(r['vol_ratio_20d'])},
  {_sql_num(r['sl_largecap'])}, {_sql_num(r['sl_cyclical'])}, {_sql_num(int(r['rln_score']))},
  {_sql_text(r['signal'])}, {reasons_sql}
)
ON CONFLICT (symbol, signal_date) DO UPDATE SET
  close_price = EXCLUDED.close_price,
  rsi14 = EXCLUDED.rsi14,
  vs_sma20_pct = EXCLUDED.vs_sma20_pct,
  ret_5d_pct = EXCLUDED.ret_5d_pct,
  dd_3m_pct = EXCLUDED.dd_3m_pct,
  vol_ratio_20d = EXCLUDED.vol_ratio_20d,
  sl_largecap = EXCLUDED.sl_largecap,
  sl_cyclical = EXCLUDED.sl_cyclical,
  rln_score = EXCLUDED.rln_score,
  signal = EXCLUDED.signal,
  reasons = EXCLUDED.reasons;
"""
        )
    parts.append("COMMIT;\n")
    return "\n".join(parts)


def save_to_postgres(results: List[Dict[str, Any]], db_name: str) -> None:
    psql = shutil.which("psql")
    if not psql:
        homebrew_psql = "/opt/homebrew/opt/postgresql@17/bin/psql"
        if Path(homebrew_psql).exists():
            psql = homebrew_psql
    if not psql:
        raise FileNotFoundError(
            "PostgreSQL client 'psql' not found. Install psql or add it to PATH."
        )

    sql = build_upsert_sql(results)
    subprocess.run(
        [psql, "-v", "ON_ERROR_STOP=1", "-d", db_name],
        input=sql,
        text=True,
        check=True,
        stdout=subprocess.DEVNULL,
    )
    print(f"Saved {len(results)} signal(s) to PostgreSQL database '{db_name}'.")


def main() -> None:
    parser = argparse.ArgumentParser(description="RLN Oversold Flush Technical Scanner")
    parser.add_argument("files", nargs="+", help="JSON files from nse-bhavcopy get_stock_history")
    parser.add_argument("--as-of", default=None, help="Filter history up to YYYY-MM-DD (backtest mode)")
    parser.add_argument("--json", action="store_true", help="Output JSON instead of table")
    parser.add_argument("--save-db", action="store_true", help="Upsert signals into PostgreSQL scanner_signals")
    parser.add_argument("--db-name", default="rlnarayanan_tracker", help="PostgreSQL database name")
    args = parser.parse_args()

    results: List[Dict[str, Any]] = []
    for fpath in args.files:
        loaded = load_series(Path(fpath))
        if not loaded:
            print(f"Skipping unrecognized file: {fpath}", file=sys.stderr)
            continue
        sym, rows = loaded
        scored = score_stock(sym, rows, as_of=args.as_of)
        if scored:
            results.append(scored)

    if args.save_db and results:
        save_to_postgres(results, args.db_name)

    if args.json:
        print(json.dumps(results, indent=2))
    else:
        print_table(results)


if __name__ == "__main__":
    main()
