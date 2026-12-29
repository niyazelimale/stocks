#!/usr/bin/env python3
"""
Stocks-n-Trends (@stocksntrends) Weekly Price-Action Analyzer (Zero-dependency Python 3)

Encodes the recurring pure price-action concepts observed from @stocksntrends:
  1. Weekly (multi-timeframe) causal pivot / zig-zag structure (zero look-ahead)
  2. Double-Top Neckline UNSAFE Veto (blocks entry until 2 consecutive weekly closes > top)
  3. Descending Flag Channel geometry (dual Wick vs Body trendlines) + ZZ leg counter
  4. 2-Full-Week Channel Negation breakout confirmation
  5. Lower-channel Reversal Watch zones (Option 1: body vs Option 2: wick)

Usage:
  python3 snt_analyzer.py path/to/SBICARD.json path/to/DLF.json
  python3 snt_analyzer.py --as-of 2026-12-24 --json path/to/*.json
"""

import argparse
import bisect
import datetime as dtmod
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def load_daily_series(path: Path) -> Optional[Tuple[str, List[Dict[str, Any]]]]:
    with path.open() as f:
        payload = json.load(f)
    if isinstance(payload, dict) and "data" in payload:
        sym = str(payload.get("symbol") or path.stem).upper()
        rows = sorted(payload["data"], key=lambda r: r["date"])
        return sym, rows
    if isinstance(payload, list):
        return path.stem.upper(), sorted(payload, key=lambda r: r["date"])
    return None


def resample_weekly(daily_rows: List[Dict[str, Any]], as_of: Optional[str] = None) -> List[Dict[str, Any]]:
    filtered = [r for r in daily_rows if (not as_of or r["date"] <= as_of)]
    if not filtered:
        return []

    buckets: List[Dict[str, Any]] = []
    cur_key = None
    cur: Optional[Dict[str, Any]] = None

    for r in filtered:
        dt = dtmod.date.fromisoformat(r["date"])
        iso = dt.isocalendar()
        key = (iso.year, iso.week)
        o = float(r["open"])
        h = float(r["high"])
        l = float(r["low"])
        c = float(r["close"])
        v = float(r.get("volume", 0) or 0)
        if key != cur_key:
            if cur is not None:
                cur["body_high"] = max(cur["open"], cur["close"])
                cur["body_low"] = min(cur["open"], cur["close"])
                buckets.append(cur)
            cur_key = key
            cur = {
                "week_start_date": r["date"],
                "week_end_date": r["date"],
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": v,
            }
        else:
            cur["week_end_date"] = r["date"]
            if h > cur["high"]:
                cur["high"] = h
            if l < cur["low"]:
                cur["low"] = l
            cur["close"] = c
            cur["volume"] += v

    if cur is not None:
        cur["body_high"] = max(cur["open"], cur["close"])
        cur["body_low"] = min(cur["open"], cur["close"])
        buckets.append(cur)

    return buckets


def calc_weekly_atr(weeks: List[Dict[str, Any]], end_idx: int, period: int = 14) -> float:
    start = max(1, end_idx - period * 3)
    if end_idx - start < 1:
        return max(weeks[end_idx]["close"] * 0.05, 0.01)
    trs: List[float] = []
    for i in range(start, end_idx + 1):
        h = weeks[i]["high"]
        l = weeks[i]["low"]
        pc = weeks[i - 1]["close"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    if len(trs) < period:
        return sum(trs) / len(trs)
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr


def detect_raw_pivots(
    weeks: List[Dict[str, Any]],
    left: int = 2,
    right: int = 2,
    max_idx: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """
    Strictly causal pivot detection:
    When max_idx == t, only pivots at index p <= t - right are returned (zero look-ahead).
    """
    n = len(weeks)
    end = n - 1 if max_idx is None else min(max_idx, n - 1)
    last_p = end - right
    if last_p < left:
        return []

    raw: List[Dict[str, Any]] = []
    for p in range(left, last_p + 1):
        w_hi = max(weeks[k]["high"] for k in range(p - left, p + right + 1))
        w_lo = min(weeks[k]["low"] for k in range(p - left, p + right + 1))
        is_hi = weeks[p]["high"] == w_hi and all(
            weeks[k]["high"] < weeks[p]["high"] for k in range(p + 1, p + right + 1)
        )
        is_lo = weeks[p]["low"] == w_lo and all(
            weeks[k]["low"] > weeks[p]["low"] for k in range(p + 1, p + right + 1)
        )
        if is_hi:
            raw.append({
                "idx": p,
                "date": weeks[p]["week_end_date"],
                "kind": "H",
                "price": weeks[p]["high"],
                "body_price": weeks[p]["body_high"],
            })
        if is_lo:
            raw.append({
                "idx": p,
                "date": weeks[p]["week_end_date"],
                "kind": "L",
                "price": weeks[p]["low"],
                "body_price": weeks[p]["body_low"],
            })
    return raw


def filter_alternating_pivots(raw_pivots: List[Dict[str, Any]], min_swing_pct: float = 5.0) -> List[Dict[str, Any]]:
    """Filter raw pivots into alternating H/L swings meeting minimum % move."""
    pivots: List[Dict[str, Any]] = []
    for pv in raw_pivots:
        if not pivots:
            pivots.append(pv)
            continue
        last = pivots[-1]
        if pv["kind"] == last["kind"]:
            if pv["kind"] == "H" and pv["price"] >= last["price"]:
                pivots[-1] = pv
            elif pv["kind"] == "L" and pv["price"] <= last["price"]:
                pivots[-1] = pv
        else:
            swing_pct = abs(pv["price"] - last["price"]) / max(last["price"], 1e-9) * 100.0
            if swing_pct >= min_swing_pct:
                pivots.append(pv)
    return pivots


def detect_weekly_pivots(
    weeks: List[Dict[str, Any]],
    left: int = 2,
    right: int = 2,
    min_swing_pct: float = 5.0,
    max_idx: Optional[int] = None,
) -> List[Dict[str, Any]]:
    return filter_alternating_pivots(detect_raw_pivots(weeks, left, right, max_idx), min_swing_pct)


def detect_double_top_unsafe(
    weeks: List[Dict[str, Any]],
    pivots: List[Dict[str, Any]],
    t: int,
    lookback_weeks: int = 104,
    peak_tol_pct: float = 6.0,
    min_depth_pct: float = 10.0,
) -> Dict[str, Any]:
    """
    Double-Top Neckline UNSAFE veto:
    - Two peaks H1, H2 within `peak_tol_pct` separated by trough L_neck at least `min_depth_pct` lower.
    - Breakdown confirmed by at least one weekly close < L_neck * 0.99 after H2.
    - Stays UNSAFE until 2 consecutive weekly closes > max(H1, H2).
    """
    min_idx = max(0, t - lookback_weeks)
    win_pivs = [p for p in pivots if min_idx <= p["idx"] <= t]
    highs = [p for p in win_pivs if p["kind"] == "H"]

    best: Optional[Dict[str, Any]] = None
    for i in range(len(highs) - 1, -1, -1):
        h2 = highs[i]
        for j in range(i - 1, -1, -1):
            h1 = highs[j]
            if h2["idx"] - h1["idx"] < 4:
                continue
            top_hi = max(h1["price"], h2["price"])
            if abs(h2["price"] - h1["price"]) / max(top_hi, 1e-9) * 100.0 > peak_tol_pct:
                continue
            inter_lows = [p for p in win_pivs if p["kind"] == "L" and h1["idx"] < p["idx"] < h2["idx"]]
            if not inter_lows:
                continue
            neck = min(inter_lows, key=lambda x: x["price"])
            depth_pct = (top_hi - neck["price"]) / max(top_hi, 1e-9) * 100.0
            if depth_pct < min_depth_pct:
                continue

            # Confirm breakdown below neckline after H2
            broke_down = any(weeks[k]["close"] < neck["price"] * 0.99 for k in range(h2["idx"] + 1, t + 1))
            if not broke_down:
                continue

            # Check if top has been negated by 2 consecutive weekly closes > top_hi
            negated = False
            consec = 0
            for k in range(h2["idx"] + 1, t + 1):
                if weeks[k]["close"] > top_hi:
                    consec += 1
                    if consec >= 2:
                        negated = True
                        break
                else:
                    consec = 0
            if negated:
                continue

            c = weeks[t]["close"]
            retesting_neck = (0.95 * neck["price"]) <= c <= (1.05 * neck["price"])
            above_neck_bounce = c > neck["price"] * 1.05
            candidate = {
                "unsafe": True,
                "h1_date": h1["date"],
                "h1_price": round(h1["price"], 2),
                "h2_date": h2["date"],
                "h2_price": round(h2["price"], 2),
                "neckline_price": round(neck["price"], 2),
                "top_resistance": round(top_hi, 2),
                "depth_pct": round(depth_pct, 1),
                "retesting_neckline": retesting_neck,
                "above_neckline_bounce": above_neck_bounce,
            }
            if best is None or h2["idx"] > best["_h2_idx"]:
                candidate["_h2_idx"] = h2["idx"]
                best = candidate
            break  # most recent valid H1 for this H2

    if best:
        best.pop("_h2_idx", None)
        return best
    return {"unsafe": False}


def _line_val(idx1: int, y1: float, idx2: int, y2: float, x: int) -> float:
    slope = (y2 - y1) / max(idx2 - idx1, 1)
    return y1 + slope * (x - idx1)


def analyze_flag_channel(
    weeks: List[Dict[str, Any]],
    pivots: List[Dict[str, Any]],
    t: int,
    min_pole_pct: float = 20.0,
    min_zz_req: int = 2,
    negation_weeks: int = 2,
    strict_body_wick: bool = True,
) -> Dict[str, Any]:
    """
    Detect a descending Flag channel after a prior flagpole rally (>= min_pole_pct):
    - Projects dual upper trendlines (wick-to-wick and body-to-body)
    - Projects parallel lower channel support from the deepest intervening swing low
    - Counts Zig-Zag legs inside the flag (zz_count = len(flag_pivots) // 2)
    - Checks consecutive full-week closes above upper channel (negation_weeks)
    """
    if t < 6:
        return {"has_flag": False}

    min_start = max(0, t - 78)
    win_pivs = [p for p in pivots if min_start <= p["idx"] <= t]
    highs = [p for p in win_pivs if p["kind"] == "H"]
    if len(highs) < 2:
        return {"has_flag": False}

    # Find the most recent valid flagpole high H_start with a descending follow-on peak H_next
    chosen = None
    for i in range(len(highs) - 1, 0, -1):
        h_next = highs[i]
        # Walk backward to find highest pole peak before h_next (within 65 weeks)
        candidates_h1 = [
            h for h in highs[:i]
            if h["idx"] < h_next["idx"] - 2
            and h["price"] > h_next["price"]
            and (t - h["idx"]) <= 65
        ]
        if not candidates_h1:
            continue
        h_start = max(candidates_h1, key=lambda x: x["price"])

        # Check prior flagpole rally >= min_pole_pct within 12–65 weeks before h_start
        pole_lookback_start = max(0, h_start["idx"] - 65)
        pole_low = min(weeks[k]["low"] for k in range(pole_lookback_start, h_start["idx"] + 1))
        pole_gain_pct = (h_start["price"] - pole_low) / max(pole_low, 1e-9) * 100.0
        if pole_gain_pct < min_pole_pct:
            continue

        # Also check that descending structure hasn't collapsed way below the pole start
        flag_pivots = [p for p in win_pivs if p["idx"] >= h_start["idx"]]
        inter_lows = [p for p in flag_pivots if p["kind"] == "L" and p["idx"] <= h_next["idx"]]
        if not inter_lows:
            inter_lows = [p for p in flag_pivots if p["kind"] == "L"]
        if not inter_lows:
            continue

        chosen = (h_start, h_next, flag_pivots, inter_lows, pole_gain_pct)
        break

    if chosen is None:
        return {"has_flag": False}

    h_start, h_next, flag_pivots, inter_lows, pole_gain_pct = chosen

    # Guard against nonsensical steeply crashing slopes or flat/rising lines
    slope_wick = (h_next["price"] - h_start["price"]) / max(h_next["idx"] - h_start["idx"], 1)
    if slope_wick >= 0:
        return {"has_flag": False}

    # Lower parallel line anchored at deepest swing low giving minimum vertical offset below upper line
    anchor_low_wick = min(
        inter_lows,
        key=lambda lo: lo["price"] - _line_val(h_start["idx"], h_start["price"], h_next["idx"], h_next["price"], lo["idx"]),
    )
    anchor_low_body = min(
        inter_lows,
        key=lambda lo: lo["body_price"] - _line_val(h_start["idx"], h_start["body_price"], h_next["idx"], h_next["body_price"], lo["idx"]),
    )

    offset_wick = anchor_low_wick["price"] - _line_val(h_start["idx"], h_start["price"], h_next["idx"], h_next["price"], anchor_low_wick["idx"])
    offset_body = anchor_low_body["body_price"] - _line_val(h_start["idx"], h_start["body_price"], h_next["idx"], h_next["body_price"], anchor_low_body["idx"])

    upper_wick_t = _line_val(h_start["idx"], h_start["price"], h_next["idx"], h_next["price"], t)
    upper_body_t = _line_val(h_start["idx"], h_start["body_price"], h_next["idx"], h_next["body_price"], t)
    lower_wick_t = upper_wick_t + offset_wick
    lower_body_t = upper_body_t + offset_body

    # Clamp against negative projected trendlines on very long flags
    if upper_wick_t <= 0 or upper_body_t <= 0:
        return {"has_flag": False}

    # Check if breakout happened recently (don't keep flagging a stock 20 weeks after breakout)
    # Require that within the last `negation_weeks + 2` bars, at least one close was <= upper_wick
    recent_start = max(h_next["idx"], t - (negation_weeks + 2))
    recently_inside = any(
        weeks[k]["close"] <= _line_val(h_start["idx"], h_start["price"], h_next["idx"], h_next["price"], k)
        for k in range(recent_start, t + 1)
    )
    # Also check if already >25% above upper channel (extended past breakout entry)
    c = weeks[t]["close"]
    extended_above = c > upper_wick_t * 1.25

    # Count ZZ legs inside the flag (using pivots through t, plus check current swing leg if beyond h_next)
    zz_count = len(flag_pivots) // 2

    # N-full-week channel negation checks
    def is_negated(y1: float, y2: float) -> bool:
        if t < negation_weeks - 1:
            return False
        return all(
            weeks[k]["close"] > _line_val(h_start["idx"], y1, h_next["idx"], y2, k)
            for k in range(t - negation_weeks + 1, t + 1)
        )

    negated_wick = is_negated(h_start["price"], h_next["price"])
    negated_body = is_negated(h_start["body_price"], h_next["body_price"])
    channel_sensitive = negated_wick != negated_body

    if strict_body_wick:
        breakout_cleared = negated_wick and negated_body
    else:
        breakout_cleared = negated_wick

    # Check Reversal Watch near lower channel support (Option 1: body, Option 2: wick)
    near_body_support = lower_body_t > 0 and (lower_body_t * 0.94 <= c <= lower_body_t * 1.08)
    near_wick_support = lower_wick_t > 0 and (lower_wick_t * 0.94 <= c <= lower_wick_t * 1.08)
    reversal_watch = (zz_count >= min_zz_req) and (near_body_support or near_wick_support) and not breakout_cleared

    return {
        "has_flag": True,
        "flag_start_date": h_start["date"],
        "flag_start_price": round(h_start["price"], 2),
        "flag_h2_date": h_next["date"],
        "flag_h2_price": round(h_next["price"], 2),
        "pole_gain_pct": round(pole_gain_pct, 1),
        "zz_count": zz_count,
        "upper_ch_wick": round(upper_wick_t, 2),
        "upper_ch_body": round(upper_body_t, 2),
        "lower_ch_body": round(max(lower_body_t, 0.0), 2),
        "lower_ch_wick": round(max(lower_wick_t, 0.0), 2),
        "negated_wick": negated_wick,
        "negated_body": negated_body,
        "channel_sensitive": channel_sensitive,
        "breakout_cleared": breakout_cleared,
        "recently_inside": recently_inside,
        "extended_above": extended_above,
        "reversal_watch": reversal_watch,
    }


def assess_nifty_weekly_regime(
    nifty_weeks: Optional[List[Dict[str, Any]]],
    as_of_date: str,
) -> Dict[str, Any]:
    if not nifty_weeks:
        return {
            "nifty_above_40w": None,
            "nifty_close": None,
            "nifty_sma40": None,
            "nifty_13w_ret_pct": None,
            "nifty_week_end": None,
        }
    n_dates = [w["week_end_date"] for w in nifty_weeks]
    ni = bisect.bisect_right(n_dates, as_of_date) - 1
    if ni < 0:
        return {
            "nifty_above_40w": None,
            "nifty_close": None,
            "nifty_sma40": None,
            "nifty_13w_ret_pct": None,
            "nifty_week_end": None,
        }
    nc = nifty_weeks[ni]["close"]
    n_sma40 = (
        sum(nifty_weeks[k]["close"] for k in range(ni - 39, ni + 1)) / 40.0
        if ni >= 39
        else None
    )
    n_above_40w = (nc >= n_sma40) if n_sma40 is not None else None
    n_13w = (
        ((nc / nifty_weeks[ni - 13]["close"]) - 1.0) * 100.0
        if ni >= 13 and nifty_weeks[ni - 13]["close"] > 0
        else None
    )
    return {
        "nifty_above_40w": n_above_40w,
        "nifty_close": round(nc, 2),
        "nifty_sma40": round(n_sma40, 2) if n_sma40 is not None else None,
        "nifty_13w_ret_pct": round(n_13w, 2) if n_13w is not None else None,
        "nifty_week_end": nifty_weeks[ni]["week_end_date"],
    }


def analyze_weeks(
    symbol: str,
    weeks: List[Dict[str, Any]],
    t: Optional[int] = None,
    min_zz_req: int = 2,
    negation_weeks: int = 2,
    strict_body_wick: bool = True,
    use_unsafe_veto: bool = True,
    require_40wma: bool = True,
    nifty_weeks: Optional[List[Dict[str, Any]]] = None,
    capital: float = 500000.0,
    max_slots: int = 5,
    risk_pct: float = 1.5,
    pivots_precomputed: Optional[List[Dict[str, Any]]] = None,
) -> Optional[Dict[str, Any]]:
    if not weeks or len(weeks) < 12:
        return None
    idx = len(weeks) - 1 if t is None else t
    if idx < 11:
        return None

    pivots = (
        pivots_precomputed
        if pivots_precomputed is not None
        else detect_weekly_pivots(weeks, left=2, right=2, min_swing_pct=5.0, max_idx=idx)
    )
    dt_info = detect_double_top_unsafe(weeks, pivots, idx)
    flag_info = analyze_flag_channel(
        weeks,
        pivots,
        idx,
        min_pole_pct=20.0,
        min_zz_req=min_zz_req,
        negation_weeks=negation_weeks,
        strict_body_wick=strict_body_wick,
    )

    c = weeks[idx]["close"]
    week_end = weeks[idx]["week_end_date"]
    w_atr = calc_weekly_atr(weeks, idx, period=14)

    # Guardrail 1: Market Regime (Nifty >= 40-WMA) + Stock Trend (>= 40-WMA)
    stock_sma40 = (
        sum(weeks[k]["close"] for k in range(idx - 39, idx + 1)) / 40.0
        if idx >= 39
        else None
    )
    stock_above_40w = (stock_sma40 is None) or (c >= stock_sma40)
    nifty_ctx = assess_nifty_weekly_regime(nifty_weeks, week_end)
    nifty_above_40w = nifty_ctx["nifty_above_40w"]

    # Guardrail 3: 13-week Relative Strength ranking + 5-slot risk-capped sizing
    ret_13w_pct = (
        ((c / weeks[idx - 13]["close"]) - 1.0) * 100.0
        if idx >= 13 and weeks[idx - 13]["close"] > 0
        else None
    )
    if ret_13w_pct is not None and nifty_ctx["nifty_13w_ret_pct"] is not None:
        rs_13w_vs_nifty = round(ret_13w_pct - nifty_ctx["nifty_13w_ret_pct"], 2)
    else:
        rs_13w_vs_nifty = round(ret_13w_pct, 2) if ret_13w_pct is not None else None

    # Guardrail 4: WEEKLY_ATR_TRAIL default stop/breakeven/trail plan
    atr_sl = round(max(c - 2.0 * w_atr, 0.01), 2)
    be_trigger = round(c * 1.10, 2)
    trail_rule = "peak - 2.0*W_ATR (max 52w)"

    slot_capital = capital / max(max_slots, 1)
    qty_slot = int(slot_capital // max(c, 0.01))
    risk_per_share = max(c - atr_sl, 0.01)
    qty_risk = int((capital * (risk_pct / 100.0)) // risk_per_share)
    suggested_qty = min(qty_slot, qty_risk)

    invalidation_sl = None
    notes: List[str] = []

    if dt_info["unsafe"]:
        notes.append(
            f"DT top {dt_info['top_resistance']} neck {dt_info['neckline_price']} "
            + ("(retesting neckline)" if dt_info["retesting_neckline"] else "(above neck bounce - still unsafe)" if dt_info["above_neckline_bounce"] else "(below neckline)")
        )

    if flag_info["has_flag"]:
        notes.append(
            f"Flag pole +{flag_info['pole_gain_pct']}%, {flag_info['zz_count']} ZZ, "
            f"Upper(W/B) {flag_info['upper_ch_wick']}/{flag_info['upper_ch_body']}"
        )
        if flag_info["channel_sensitive"]:
            notes.append("CHANNEL_SENSITIVE (wick vs body differ)")
        if flag_info["breakout_cleared"]:
            invalidation_sl = flag_info["upper_ch_wick"]
        elif flag_info["lower_ch_wick"] > 0:
            invalidation_sl = flag_info["lower_ch_wick"]

    if stock_sma40 is not None:
        notes.append(f"40WMA {stock_sma40:.1f} ({'ABOVE' if stock_above_40w else 'BELOW'})")

    # Verdict priority order (v1.1 with Guardrails 1 & 2)
    is_breakout_signal = (
        flag_info["has_flag"]
        and flag_info["zz_count"] >= min_zz_req
        and flag_info["breakout_cleared"]
        and not flag_info["extended_above"]
    )
    if use_unsafe_veto and dt_info["unsafe"]:
        verdict = "UNSAFE_DOUBLE_TOP"
    elif require_40wma and nifty_above_40w is False and is_breakout_signal:
        verdict = "SKIP_BEAR_MARKET"
    elif require_40wma and not stock_above_40w and is_breakout_signal:
        verdict = "SKIP_BELOW_40WMA"
    elif is_breakout_signal:
        verdict = "BREAKOUT_CONFIRMED"
    elif require_40wma and nifty_above_40w is False and flag_info["has_flag"] and flag_info["reversal_watch"]:
        verdict = "SKIP_BEAR_MARKET"
    elif flag_info["has_flag"] and flag_info["reversal_watch"]:
        verdict = "REVERSAL_WATCH"
    elif flag_info["has_flag"]:
        verdict = "FLAG_FORMING_WAIT"
    else:
        verdict = "NEUTRAL"

    return {
        "symbol": symbol,
        "week_end_date": week_end,
        "weeks_available": idx + 1,
        "close": round(c, 2),
        "weekly_atr14": round(w_atr, 2),
        "stock_sma40": round(stock_sma40, 2) if stock_sma40 is not None else None,
        "stock_above_40w": stock_above_40w,
        "nifty_above_40w": nifty_above_40w,
        "ret_13w_pct": round(ret_13w_pct, 2) if ret_13w_pct is not None else None,
        "rs_13w_vs_nifty": rs_13w_vs_nifty,
        "verdict": verdict,
        "zz_count": flag_info.get("zz_count", 0) if flag_info["has_flag"] else 0,
        "unsafe": dt_info["unsafe"],
        "dt_neckline": dt_info.get("neckline_price"),
        "dt_top": dt_info.get("top_resistance"),
        "upper_ch_wick": flag_info.get("upper_ch_wick"),
        "upper_ch_body": flag_info.get("upper_ch_body"),
        "lower_ch_body": flag_info.get("lower_ch_body"),
        "lower_ch_wick": flag_info.get("lower_ch_wick"),
        "channel_sensitive": flag_info.get("channel_sensitive", False),
        "strict_body_wick": strict_body_wick,
        "invalidation_sl": round(invalidation_sl, 2) if invalidation_sl is not None else atr_sl,
        "atr_sl": atr_sl,
        "be_trigger": be_trigger,
        "trail_rule": trail_rule,
        "suggested_qty": suggested_qty,
        "flag_info": flag_info,
        "double_top_info": dt_info,
        "notes": "; ".join(notes),
    }


def print_table(results: List[Dict[str, Any]], nifty_ctx: Optional[Dict[str, Any]] = None) -> None:
    if not results:
        print("No valid stocks with >= 12 weekly bars.")
        return
    if nifty_ctx and nifty_ctx.get("nifty_close") is not None:
        status = "RISK_ON (>=40W)" if nifty_ctx["nifty_above_40w"] else "BEAR (<40W - BREAKOUTS GATED)" if nifty_ctx["nifty_above_40w"] is False else "WARMUP"
        sma_s = f"{nifty_ctx['nifty_sma40']:.2f}" if nifty_ctx.get("nifty_sma40") is not None else "n/a"
        print(
            f"NIFTY REGIME: {status} | Nifty50={nifty_ctx['nifty_close']:.2f} "
            f"(40WMA={sma_s}) | WeekEnd={nifty_ctx['nifty_week_end']} | "
            f"TrailRule=peak - 2.0*W_ATR (max 52w)"
        )
        print()
    hdr = (
        f"{'Symbol':<11} {'WeekEnd':<11} {'Close':>8} {'Verdict':<19} {'ZZ':>2} "
        f"{'Unsf':<4} {'RS13W':>7} {'Upper(W/B)':>16} {'ATR_SL':>8} {'BE(+10%)':>8} {'Qty':>5}  Notes"
    )
    print(hdr)
    print("-" * len(hdr))
    order = {
        "BREAKOUT_CONFIRMED": 0,
        "REVERSAL_WATCH": 1,
        "FLAG_FORMING_WAIT": 2,
        "SKIP_BELOW_40WMA": 3,
        "SKIP_BEAR_MARKET": 4,
        "UNSAFE_DOUBLE_TOP": 5,
        "NEUTRAL": 6,
    }
    for r in sorted(
        results,
        key=lambda x: (order.get(x["verdict"], 9), -(x["rs_13w_vs_nifty"] if x["rs_13w_vs_nifty"] is not None else -999.0), x["symbol"]),
    ):
        up_s = f"{r['upper_ch_wick']:.1f}/{r['upper_ch_body']:.1f}" if r["upper_ch_wick"] else "-"
        rs_s = f"{r['rs_13w_vs_nifty']:+.1f}%" if r["rs_13w_vs_nifty"] is not None else "-"
        print(
            f"{r['symbol']:<11} {r['week_end_date']:<11} {r['close']:>8.2f} {r['verdict']:<19} "
            f"{r['zz_count']:>2d} {('YES' if r['unsafe'] else 'no'):<4} {rs_s:>7} "
            f"{up_s:>16} {r['atr_sl']:>8.2f} {r['be_trigger']:>8.2f} {r['suggested_qty']:>5d}  {r['notes']}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Stocks-n-Trends v1.1 Weekly Price-Action Analyzer")
    parser.add_argument("files", nargs="+", help="Daily OHLC JSON files")
    parser.add_argument("--nifty", default=None, help="Nifty 50 daily OHLC JSON file for 40-WMA regime gate & 13W RS")
    parser.add_argument("--as-of", default=None, help="Analyze up to YYYY-MM-DD")
    parser.add_argument("--min-zz", type=int, default=2, help="Minimum ZZ legs inside flag (default 2)")
    parser.add_argument("--negation-weeks", type=int, default=2, help="Consecutive weekly closes above channel (default 2)")
    parser.add_argument("--allow-wick-only", action="store_true", help="Relax Guardrail 2 (default requires BOTH wick AND body negated)")
    parser.add_argument("--no-40wma-gate", action="store_true", help="Disable Guardrail 1 (40-WMA regime/trend gate)")
    parser.add_argument("--capital", type=float, default=500000.0, help="Portfolio capital in INR (default 500000)")
    parser.add_argument("--max-slots", type=int, default=5, help="Max concurrent portfolio positions (default 5)")
    parser.add_argument("--risk-pct", type=float, default=1.5, help="Max risk %% per trade (default 1.5)")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args()

    nifty_weeks = None
    if args.nifty:
        n_loaded = load_daily_series(Path(args.nifty))
        if n_loaded:
            nifty_weeks = resample_weekly(n_loaded[1], as_of=args.as_of)

    results: List[Dict[str, Any]] = []
    for fpath in args.files:
        loaded = load_daily_series(Path(fpath))
        if not loaded:
            print(f"Skipping invalid file: {fpath}", file=sys.stderr)
            continue
        sym, rows = loaded
        weeks = resample_weekly(rows, as_of=args.as_of)
        res = analyze_weeks(
            sym,
            weeks,
            min_zz_req=args.min_zz,
            negation_weeks=args.negation_weeks,
            strict_body_wick=not args.allow_wick_only,
            require_40wma=not args.no_40wma_gate,
            nifty_weeks=nifty_weeks,
            capital=args.capital,
            max_slots=args.max_slots,
            risk_pct=args.risk_pct,
        )
        if res:
            results.append(res)
        else:
            print(f"Skipping {sym}: insufficient weekly history ({len(weeks)} weeks < 12)", file=sys.stderr)

    latest_date = max((r["week_end_date"] for r in results), default="")
    nifty_ctx = assess_nifty_weekly_regime(nifty_weeks, latest_date) if (nifty_weeks and latest_date) else None

    if args.json:
        print(json.dumps({"nifty_regime": nifty_ctx, "results": results}, indent=2))
    else:
        print_table(results, nifty_ctx=nifty_ctx)


if __name__ == "__main__":
    main()
