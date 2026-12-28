#!/usr/bin/env python3
"""
NSE Stock Analyzer v2.4 (Zero-dependency Python 3)

Disciplined multi-gate scanner for NSE Large-Cap equities (Nifty 100 primary; Nifty 50 low-DD option)
using STRICT F7 mean-reversion entries and ATR trailing-stop risk management.

Hard Gates (in order):
  1. Corporate-Action Safety (200-bar window):
       - Hard reject (REJECT_CA_DATA) on close <= 0, single-day drop <= -20%,
         or single-day jump >= +50% (unadjusted splits/bonuses/corrupt ticks).
       - Soft warning (ca_warning) on drops in (-20%, -15%] within last 63 bars.
  2. Anti-Chase Gate:
       - Reject RSI(14) > 50 or Close > 20-DMA (SKIP_CHASE).
  3. Structural / Market Regime Gate (Nifty 50 + India VIX):
       - ALLOW when India VIX >= 25 (PANIC_OPPORTUNITY = market-wide panic bounce)
       - ALLOW when Close >= 200-DMA (UPTREND dip)
       - REJECT BULL_RISK_ON + DOWNTREND (SKIP_BULL_KNIFE)
       - REJECT < 200 bars history when VIX < 25 (SKIP_INSUFFICIENT_HISTORY)
       - REJECT < 200-DMA when VIX < 25 (SKIP_DOWNTREND)
  4. STRICT F7 Oversold Mean-Reversion Entry:
       - Block RSI(14) < 22 as SKIP_EXTREME_CRASH (knife-catch risk)
       - HIGH_CONVICTION: RSI(14) in [22, 32], <= -3.5% vs 20-DMA, VIX >= 25 AND >= 200-DMA
       - BUY_SETUP:       RSI(14) in [22, 32], <= -3.5% vs 20-DMA, VIX >= 25 OR  >= 200-DMA
       - WATCH_EARLY:     RSI(14) in (32, 38], <= -2.5% vs 20-DMA (in eligible regime/trend)
  5. Risk, Position Sizing & Trailing-Stop Exit Plan:
       - Initial Stop-Loss: Entry - 2.0 * ATR(14)
       - Breakeven floor (+1.0%) armed once price hits +6% (clears 60 bps RT costs)
       - Daily trailing stop: max(SL, highest_high - 2.0 * ATR(14)), max hold 60 trading days
       - Position size: min(1% risk * mult / (2 * ATR), 20% alloc cap * mult / Entry)
       - Regime multipliers: PANIC 1.0x, BULL 1.0x, SIDEWAYS 0.75x, BEAR 0.5x

Usage:
  python3 analyzer.py --nifty NIFTY50.json --vix INDIAVIX.json --capital 500000 STOCK1.json STOCK2.json
  python3 analyzer.py --json --nifty NIFTY50.json --vix INDIAVIX.json --max-alloc-pct 20 RELIANCE.json
"""

import argparse
import datetime as dtmod
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_ISO_PREFIX_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")
_DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d-%b-%Y", "%Y/%m/%d")
_STALE_GAP_DAYS = 3


def normalize_date(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    m = _ISO_PREFIX_RE.match(s)
    if m:
        iso = m.group(1)
        try:
            dtmod.date.fromisoformat(iso)
            return iso
        except ValueError:
            return None
    for fmt in _DATE_FORMATS:
        try:
            return dtmod.datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _date_gap_days(d1: Optional[str], d2: Optional[str]) -> Optional[int]:
    if not d1 or not d2:
        return None
    try:
        return abs((dtmod.date.fromisoformat(d1) - dtmod.date.fromisoformat(d2)).days)
    except ValueError:
        return None


def _to_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        f = float(val)
        return f if f == f else None  # guard NaN
    s = str(val).strip().replace(",", "")
    if not s:
        return None
    try:
        f = float(s)
        return f if f == f else None
    except ValueError:
        return None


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


def calc_atr(rows: List[Dict[str, Any]], period: int = 14) -> Optional[float]:
    if len(rows) < period + 1:
        return None
    trs: List[float] = []
    for i in range(1, len(rows)):
        h = float(rows[i]["high"])
        l = float(rows[i]["low"])
        prev_c = float(rows[i - 1]["close"])
        trs.append(max(h - l, abs(h - prev_c), abs(l - prev_c)))
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return round(atr, 2)


def _normalize_row(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    lower = {str(k).strip().lower(): v for k, v in raw.items()}
    dt = normalize_date(lower.get("date") if "date" in lower else lower.get("timestamp"))
    if not dt:
        return None
    o = _to_float(lower.get("open"))
    h = _to_float(lower.get("high"))
    l = _to_float(lower.get("low"))
    c = _to_float(lower.get("close"))
    if o is None or h is None or l is None or c is None:
        return None
    vol_raw = lower.get("volume") if "volume" in lower else lower.get("tottrdqty")
    v = _to_float(vol_raw)
    return {
        "date": dt,
        "open": o,
        "high": h,
        "low": l,
        "close": c,
        "volume": v if v is not None else 0.0,
    }


def load_series(path: Path) -> Optional[Tuple[str, List[Dict[str, Any]]]]:
    try:
        with path.open(encoding="utf-8") as f:
            payload = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Error reading {path}: {exc}", file=sys.stderr)
        return None

    if isinstance(payload, dict) and isinstance(payload.get("data"), list):
        sym = str(payload.get("symbol") or path.stem).strip().upper()
        raw_rows = payload["data"]
    elif isinstance(payload, list):
        sym = path.stem.strip().upper()
        raw_rows = payload
    else:
        return None

    dedup: Dict[str, Dict[str, Any]] = {}
    for item in raw_rows:
        norm = _normalize_row(item)
        if norm is not None:
            dedup[norm["date"]] = norm  # keep latest entry for duplicate date

    if not dedup:
        return None
    rows = [dedup[d] for d in sorted(dedup)]
    return sym, rows


def assess_regime(
    nifty_rows: Optional[List[Dict[str, Any]]],
    vix_rows: Optional[List[Dict[str, Any]]],
    as_of: Optional[str] = None,
) -> Dict[str, Any]:
    vix_close: Optional[float] = None
    vix_date: Optional[str] = None
    if vix_rows:
        v_sub = [r for r in vix_rows if not as_of or r["date"] <= as_of]
        if v_sub:
            vix_close = float(v_sub[-1]["close"])
            vix_date = v_sub[-1]["date"]

    if not nifty_rows:
        return {
            "regime": "UNKNOWN",
            "size_multiplier": 0.75,
            "vix": vix_close,
            "nifty": None,
            "as_of_date": None,
            "vix_date": vix_date,
            "sma200_available": False,
            "notes": ["No Nifty 50 data supplied"],
            "warnings": ["No Nifty 50 data supplied; regime classification unavailable"],
        }

    n_sub = [r for r in nifty_rows if not as_of or r["date"] <= as_of]
    if len(n_sub) < 50:
        last_dt = n_sub[-1]["date"] if n_sub else None
        msg = f"Insufficient Nifty 50 history ({len(n_sub)} bars; need >= 50, ideally >= 200)"
        return {
            "regime": "UNKNOWN",
            "size_multiplier": 0.75,
            "vix": vix_close,
            "nifty": float(n_sub[-1]["close"]) if n_sub else None,
            "as_of_date": last_dt,
            "vix_date": vix_date,
            "sma200_available": False,
            "notes": [msg],
            "warnings": [msg],
        }

    closes = [float(r["close"]) for r in n_sub]
    c = closes[-1]
    nifty_date = n_sub[-1]["date"]
    sma50 = sum(closes[-50:]) / 50.0
    sma200 = sum(closes[-200:]) / 200.0 if len(closes) >= 200 else None
    sma200_available = sma200 is not None

    notes: List[str] = [
        f"Nifty50={c:.2f} [{nifty_date}] (50DMA={sma50:.2f}"
        + (f", 200DMA={sma200:.2f})" if sma200 is not None else ", 200DMA=N/A)")
    ]
    warnings: List[str] = []

    if not sma200_available:
        w = f"Nifty 50 has only {len(n_sub)} bars (<200); 200-DMA unavailable, defaulting to SIDEWAYS_NEUTRAL unless VIX>=25"
        notes.append(w)
        warnings.append(w)

    if vix_close is not None:
        notes.append(f"IndiaVIX={vix_close:.2f} [{vix_date}]")
        gap = _date_gap_days(nifty_date, vix_date)
        if gap is not None and gap > _STALE_GAP_DAYS:
            w = f"Date mismatch: Nifty 50 ({nifty_date}) vs India VIX ({vix_date}) differ by {gap} days"
            notes.append(w)
            warnings.append(w)

    # v2.4 sizing (True Point-in-Time Nifty 100 + STRICT F7 + Trailing Stop)
    if vix_close is not None and vix_close >= 25.0:
        reg, mult = "PANIC_OPPORTUNITY", 1.0
    elif sma200 is not None and c < sma200 and c < sma50:
        reg, mult = "BEAR_DEFENSIVE", 0.5
    elif sma200 is not None and c >= sma200 and c >= sma50:
        reg, mult = "BULL_RISK_ON", 1.0
    else:
        reg, mult = "SIDEWAYS_NEUTRAL", 0.75

    return {
        "regime": reg,
        "size_multiplier": mult,
        "vix": vix_close,
        "nifty": round(c, 2),
        "as_of_date": nifty_date,
        "vix_date": vix_date,
        "sma200_available": sma200_available,
        "notes": notes,
        "warnings": warnings,
    }


def analyze_stock(
    symbol: str,
    rows: List[Dict[str, Any]],
    regime: Dict[str, Any],
    capital: float = 500000.0,
    risk_pct: float = 1.0,
    max_alloc_pct: float = 20.0,
    be_trigger_pct: float = 6.0,
    be_floor_pct: float = 1.0,
    as_of: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    sub = [r for r in rows if not as_of or r["date"] <= as_of]
    if len(sub) < 25:
        return None

    closes = [float(r["close"]) for r in sub]
    highs = [float(r["high"]) for r in sub]
    vols = [float(r.get("volume", 0) or 0) for r in sub]

    c = closes[-1]
    if c <= 0:
        return None
    dt = sub[-1]["date"]
    rsi = calc_rsi(closes, 14)
    atr_raw = calc_atr(sub, 14)
    atr = atr_raw if (atr_raw is not None and atr_raw > 0) else (c * 0.02)
    sma20 = sum(closes[-20:]) / 20.0
    sma50 = sum(closes[-50:]) / 50.0 if len(closes) >= 50 else None
    sma200 = sum(closes[-200:]) / 200.0 if len(closes) >= 200 else None

    vs_sma20 = round(((c / sma20) - 1.0) * 100.0, 2) if sma20 > 0 else 0.0
    ret_5d = round(((c / closes[-6]) - 1.0) * 100.0, 2) if (len(closes) >= 6 and closes[-6] > 0) else 0.0
    high_3m = max(highs[-63:] if len(highs) >= 63 else highs)
    dd_3m = round(((c / high_3m) - 1.0) * 100.0, 2) if high_3m > 0 else 0.0

    avg_vol_20 = (
        sum(vols[-21:-1]) / 20.0
        if len(vols) >= 21
        else (sum(vols[:-1]) / max(len(vols) - 1, 1))
    )
    vol_ratio = round(vols[-1] / avg_vol_20, 2) if avg_vol_20 > 0 else 1.0

    # Gate 1: Corporate-action distortion check (200-bar window matching 200-DMA)
    ca_flag = False
    ca_date: Optional[str] = None
    ca_reason: Optional[str] = None
    start_200 = max(0, len(closes) - 200)
    if closes[start_200] <= 0:
        ca_flag = True
        ca_date = sub[start_200]["date"]
        ca_reason = "non-positive close price"
    else:
        for i in range(max(1, start_200), len(closes)):
            if closes[i] <= 0 or closes[i - 1] <= 0:
                ca_flag = True
                ca_date = sub[i]["date"]
                ca_reason = "non-positive close price"
                break
            pct_chg = (closes[i] / closes[i - 1] - 1.0) * 100.0
            if pct_chg <= -20.0:
                ca_flag = True
                ca_date = sub[i]["date"]
                ca_reason = f"single-day drop {pct_chg:.1f}% (<= -20%)"
                break
            if pct_chg >= 50.0:
                ca_flag = True
                ca_date = sub[i]["date"]
                ca_reason = f"single-day jump {pct_chg:+.1f}% (>= +50%)"
                break

    # Soft CA warning for 1:5 bonus / demerger drops in (-20%, -15%] over last 63 bars
    ca_warning: Optional[str] = None
    for i in range(max(1, len(closes) - 63), len(closes)):
        if closes[i - 1] > 0:
            pct_chg = (closes[i] / closes[i - 1] - 1.0) * 100.0
            if -20.0 < pct_chg <= -15.0:
                ca_warning = f"single-day drop {pct_chg:.1f}% on {sub[i]['date']} (verify bonus/demerger)"
                break

    # Structural trend via 200-DMA ONLY (no silent 50-DMA fallback)
    if sma200 is not None:
        trend = "UPTREND" if c >= sma200 else "DOWNTREND"
    else:
        trend = "INSUFFICIENT_HISTORY"

    reg_name = regime.get("regime", "UNKNOWN")
    is_panic = reg_name == "PANIC_OPPORTUNITY"
    is_uptrend = trend == "UPTREND"
    anti_chase = (rsi is not None and rsi > 50.0) or (vs_sma20 > 0.0)
    oversold_zone = (rsi is not None and 22.0 <= rsi <= 32.0) and (vs_sma20 <= -3.5)

    # Risk & Exit Plan (v2.4: 2.0x ATR initial SL, BE armed at +be_trigger_pct -> +be_floor_pct, trail peak - 2.0x ATR, 60d max)
    stop_loss = round(max(c - 2.0 * atr, 0.01), 2)
    breakeven_trigger = round(c * (1.0 + be_trigger_pct / 100.0), 2)
    breakeven_floor = round(c * (1.0 + be_floor_pct / 100.0), 2)
    target_1 = round(max(sma20, c * 1.08), 2)
    target_2 = round(c * 1.15, 2)
    risk_per_share = max(c - stop_loss, 0.01)

    size_mult = float(regime.get("size_multiplier", 1.0))
    max_risk_inr = capital * (risk_pct / 100.0) * size_mult
    max_pos_inr = capital * (max_alloc_pct / 100.0) * size_mult
    qty_by_risk = int(max_risk_inr // risk_per_share)
    qty_by_alloc = int(max_pos_inr // c) if c > 0 else 0
    qty = max(0, min(qty_by_risk, qty_by_alloc))
    position_value_inr = round(qty * c, 2)
    alloc_pct = round((position_value_inr / capital) * 100.0, 1) if capital > 0 else 0.0
    effective_risk_inr = round(qty * risk_per_share, 2)
    sizing_cap_hit = qty_by_alloc < qty_by_risk
    rr_t1 = round((target_1 - c) / risk_per_share, 2)

    # Quality Score (0-100) for ranking valid setups
    score = 0
    reasons: List[str] = []
    if is_panic:
        score += 35
        reasons.append("market-wide panic (VIX>=25)")
    if is_uptrend:
        score += 30
        reasons.append("above 200-DMA (uptrend dip)")
    elif trend == "INSUFFICIENT_HISTORY":
        reasons.append(f"insufficient history for 200-DMA ({len(sub)} bars)")
    if oversold_zone:
        score += 25
        reasons.append(f"RSI14={rsi} in [22,32], {vs_sma20}% vs 20-DMA")
    if vol_ratio >= 1.5:
        score += 10
        reasons.append(f"volume spike ({vol_ratio}x)")
    if ca_reason:
        reasons.append(f"CA reject on {ca_date}: {ca_reason}")
    if ca_warning:
        reasons.append(f"CA warning: {ca_warning}")
    score = min(score, 100)

    # v2.4 Hard Verdict Ladder (10 branches)
    if ca_flag:
        verdict = "REJECT_CA_DATA"
    elif anti_chase:
        verdict = "SKIP_CHASE"
    elif reg_name == "BULL_RISK_ON" and trend == "DOWNTREND":
        verdict = "SKIP_BULL_KNIFE"
    elif trend == "INSUFFICIENT_HISTORY" and not is_panic:
        verdict = "SKIP_INSUFFICIENT_HISTORY"
    elif not (is_panic or is_uptrend):
        verdict = "SKIP_DOWNTREND"
    elif rsi is not None and rsi < 22.0:
        verdict = "SKIP_EXTREME_CRASH"
        reasons.append(f"RSI14={rsi} < 22 (extreme crash risk)")
    elif oversold_zone and is_panic and is_uptrend:
        verdict = "HIGH_CONVICTION"
    elif oversold_zone and (is_panic or is_uptrend):
        verdict = "BUY_SETUP"
    elif rsi is not None and 32.0 < rsi <= 38.0 and vs_sma20 <= -2.5:
        verdict = "WATCH_EARLY"
    else:
        verdict = "NO_TRADE"

    return {
        "symbol": symbol,
        "date": dt,
        "bars": len(sub),
        "close": round(c, 2),
        "rsi14": rsi,
        "atr14": round(atr, 2),
        "sma20": round(sma20, 2),
        "vs_sma20_pct": vs_sma20,
        "sma50": round(sma50, 2) if sma50 is not None else None,
        "sma200": round(sma200, 2) if sma200 is not None else None,
        "trend": trend,
        "ret_5d_pct": ret_5d,
        "dd_3m_pct": dd_3m,
        "vol_ratio_20d": vol_ratio,
        "ca_flag": ca_flag,
        "ca_date": ca_date,
        "ca_reason": ca_reason,
        "ca_warning": ca_warning,
        "regime": reg_name,
        "score": score,
        "verdict": verdict,
        "stop_loss": stop_loss,
        "breakeven_trigger": breakeven_trigger,
        "breakeven_floor": breakeven_floor,
        "target_1_mean": target_1,
        "target_2_swing": target_2,
        "rr_t1": rr_t1,
        "max_hold_days": 60,
        "suggested_qty": qty,
        "position_value_inr": position_value_inr,
        "alloc_pct": alloc_pct,
        "max_risk_inr": round(max_risk_inr, 2),
        "effective_risk_inr": effective_risk_inr,
        "sizing_cap_hit": sizing_cap_hit,
        "reasons": reasons,
    }


def _collect_alignment_warnings(
    regime: Dict[str, Any],
    results: List[Dict[str, Any]],
) -> List[str]:
    warnings = list(regime.get("warnings") or [])
    nifty_dt = regime.get("as_of_date")
    vix_dt = regime.get("vix_date")
    for r in results:
        s_dt = r["date"]
        gap_n = _date_gap_days(s_dt, nifty_dt)
        if gap_n is not None and gap_n > _STALE_GAP_DAYS:
            warnings.append(
                f"Date mismatch: {r['symbol']} ({s_dt}) vs Nifty 50 ({nifty_dt}) differ by {gap_n} days"
            )
        gap_v = _date_gap_days(s_dt, vix_dt)
        if gap_v is not None and gap_v > _STALE_GAP_DAYS:
            warnings.append(
                f"Date mismatch: {r['symbol']} ({s_dt}) vs India VIX ({vix_dt}) differ by {gap_v} days"
            )
    return warnings


def print_report(
    regime: Dict[str, Any],
    results: List[Dict[str, Any]],
    warnings: Optional[List[str]] = None,
) -> None:
    print(f"MARKET REGIME: {regime['regime']} (size mult: {regime['size_multiplier']}x) | {' | '.join(regime['notes'])}")
    if warnings:
        for w in warnings:
            print(f"WARNING: {w}")
    print()
    hdr = (
        f"{'Symbol':<12} {'Date':<11} {'Close':>8} {'RSI':>5} {'vs20D':>7} "
        f"{'Trend':<20} {'Score':>5} {'Verdict':<25} {'InitSL':>8} {'BE(+6%)':>8} "
        f"{'ATR14':>7} {'Qty':>5} {'Alloc%':>7}"
    )
    print(hdr)
    print("-" * len(hdr))
    rank = {"HIGH_CONVICTION": 3, "BUY_SETUP": 2, "WATCH_EARLY": 1}
    for r in sorted(results, key=lambda x: (rank.get(x["verdict"], 0), x["score"], x["symbol"]), reverse=True):
        rsi_str = f"{r['rsi14']:>5.1f}" if r["rsi14"] is not None else "  N/A"
        cap_mark = "*" if r["sizing_cap_hit"] else " "
        print(
            f"{r['symbol']:<12} {r['date']:<11} {r['close']:>8.2f} "
            f"{rsi_str} {r['vs_sma20_pct']:>6.1f}% "
            f"{r['trend']:<20} {r['score']:>5d} {r['verdict']:<25} "
            f"{r['stop_loss']:>8.2f} {r['breakeven_trigger']:>8.2f} "
            f"{r['atr14']:>7.2f} {r['suggested_qty']:>5d} {r['alloc_pct']:>5.1f}%{cap_mark}"
        )
    print()
    print(
        "Note: InitSL, BE(+6%), and Qty are EOD estimates; recalculate on actual T+1 open fill. "
        "Trail daily at max(SL, highest_high - 2.0*ATR14) once +6% arms the +1.0% breakeven_floor "
        "(max hold 60 trading days; cap 5 slots, max 1 per sector & business group). "
        "'*' = capped by --max-alloc-pct."
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="NSE Stock Analyzer v2.4 (Nifty 100 STRICT F7 + Trailing Stop, +1.0% BE)"
    )
    parser.add_argument("files", nargs="+", help="Stock history JSON files")
    parser.add_argument("--nifty", default=None, help="Nifty 50 history JSON file")
    parser.add_argument("--vix", default=None, help="India VIX history JSON file")
    parser.add_argument("--capital", type=float, default=500000.0, help="Portfolio capital in INR (default 500000)")
    parser.add_argument("--risk-pct", type=float, default=1.0, help="Max risk %% per trade (default 1.0)")
    parser.add_argument(
        "--max-alloc-pct",
        type=float,
        default=20.0,
        help="Max portfolio allocation %% per position (default 20.0)",
    )
    parser.add_argument("--as-of", default=None, help="Backtest date cutoff YYYY-MM-DD")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args()

    nifty_rows: Optional[List[Dict[str, Any]]] = None
    if args.nifty:
        loaded_n = load_series(Path(args.nifty))
        if not loaded_n:
            print(f"Error: invalid or empty Nifty 50 file: {args.nifty}", file=sys.stderr)
            sys.exit(1)
        nifty_rows = loaded_n[1]

    vix_rows: Optional[List[Dict[str, Any]]] = None
    if args.vix:
        loaded_v = load_series(Path(args.vix))
        if not loaded_v:
            print(f"Error: invalid or empty India VIX file: {args.vix}", file=sys.stderr)
            sys.exit(1)
        vix_rows = loaded_v[1]

    regime = assess_regime(nifty_rows, vix_rows, as_of=args.as_of)

    results: List[Dict[str, Any]] = []
    for fpath in args.files:
        loaded = load_series(Path(fpath))
        if not loaded:
            print(f"Skipping invalid file: {fpath}", file=sys.stderr)
            continue
        sym, rows = loaded
        res = analyze_stock(
            sym,
            rows,
            regime,
            capital=args.capital,
            risk_pct=args.risk_pct,
            max_alloc_pct=args.max_alloc_pct,
            as_of=args.as_of,
        )
        if res:
            results.append(res)

    warnings = _collect_alignment_warnings(regime, results)
    if args.json:
        print(json.dumps({"regime": regime, "warnings": warnings, "results": results}, indent=2))
    else:
        print_report(regime, results, warnings=warnings)


if __name__ == "__main__":
    main()
