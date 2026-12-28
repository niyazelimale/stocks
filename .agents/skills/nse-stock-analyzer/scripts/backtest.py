#!/usr/bin/env python3
"""
Shared v2.4 Walk-Forward & Chronological Portfolio Backtester (Zero-dependency Python 3)

Execution rules (conservative, zero look-ahead):
  - Signal on day T close -> enter at day T+1 OPEN * (1 + slippage)
  - Blocks entries on locked NSE circuit bars (high == low and |move| >= 4%)
  - Exit loop begins on entry day (T+1) with stop-loss checked FIRST
  - Defers stop-loss / time-stop exits on locked lower-circuit bars until unlocked
  - Gap-down stop fills at min(stop_px, open_px) * (1 - slippage)
  - Exit slippage applied on ALL exits including TIME_STOP & DELISTED_OR_HALTED
  - Nifty 50 benchmark aligned from T+1 OPEN to exit-date CLOSE
  - Default friction: 30 bps/side (60 bps round-trip; covers NSE STT + charges + slip)
  - Default breakeven floor: +1.0% armed at +6.0% (clears 60 bps round-trip cost)
  - Indian excess Sharpe computed using Rf = 6.0% (liquid fund / T-bill rate)

Supports point-in-time dynamic index membership intervals, delisting/halt exits
(>= 5 consecutive missed trading days), and NIFTYBEES idle-cash overlay mode.

Usage:
  python3 backtest.py --nifty NIFTY50.json --vix INDIAVIX.json STOCK1.json STOCK2.json
  python3 backtest.py --nifty NIFTY50.json --vix INDIAVIX.json --slippage-bps 30 --json *.json
"""

import argparse
import bisect
import datetime as dtmod
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from analyzer import load_series

_DEFAULT_RF_ANNUAL = 0.06
_LOCKED_CIRCUIT_PCT = 0.04
_DELIST_MISS_LIMIT = 5


def _is_locked_circuit(h: float, l: float, ref_px: float, prev_c: float) -> bool:
    return h == l and prev_c > 0 and abs(ref_px / prev_c - 1.0) >= _LOCKED_CIRCUIT_PCT


def _is_locked_down(h: float, l: float, c: float, prev_c: float) -> bool:
    return h == l and prev_c > 0 and c <= prev_c * (1.0 - _LOCKED_CIRCUIT_PCT)


def _is_member(
    sym: str,
    dt: str,
    membership_intervals: Optional[Dict[str, List[Tuple[str, str]]]],
) -> bool:
    if membership_intervals is None:
        return True
    for vf, vt in membership_intervals.get(sym, ()):
        if vf <= dt <= vt:
            return True
    return False


def precompute_indicators(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Precompute O(N) indicators matching analyzer.py v2.4 conventions."""
    n = len(rows)
    dates = [r["date"] for r in rows]
    opens = [float(r["open"]) for r in rows]
    highs = [float(r["high"]) for r in rows]
    lows = [float(r["low"]) for r in rows]
    closes = [float(r["close"]) for r in rows]
    volumes = [float(r.get("volume", 0.0) or 0.0) for r in rows]
    date_to_idx = {d: idx for idx, d in enumerate(dates)}

    sma20: List[Optional[float]] = [None] * n
    sma50: List[Optional[float]] = [None] * n
    sma200: List[Optional[float]] = [None] * n
    vol_avg20: List[Optional[float]] = [None] * n
    rsi14: List[Optional[float]] = [None] * n
    atr14: List[Optional[float]] = [None] * n

    s20 = s50 = s200 = sv20 = 0.0
    for i in range(n):
        c = closes[i]
        s20 += c
        s50 += c
        s200 += c
        if i >= 20:
            s20 -= closes[i - 20]
        if i >= 50:
            s50 -= closes[i - 50]
        if i >= 200:
            s200 -= closes[i - 200]
        if i >= 19:
            sma20[i] = s20 / 20.0
        if i >= 49:
            sma50[i] = s50 / 50.0
        if i >= 199:
            sma200[i] = s200 / 200.0

        # avg_vol_20 at bar i uses prior 20 bars [i-20 .. i-1], matching analyzer.py
        if i >= 20:
            vol_avg20[i] = sv20 / 20.0
        elif i > 0:
            vol_avg20[i] = sv20 / i
        sv20 += volumes[i]
        if i >= 20:
            sv20 -= volumes[i - 20]

    # Wilder RSI(14), rounded to 1 decimal to match analyzer.py boundary checks
    if n >= 15:
        gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, 15)]
        losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, 15)]
        ag = sum(gains) / 14.0
        al = sum(losses) / 14.0
        rsi14[14] = 100.0 if al == 0 else round(100.0 - 100.0 / (1.0 + ag / al), 1)
        for i in range(15, n):
            diff = closes[i] - closes[i - 1]
            ag = (ag * 13.0 + max(diff, 0.0)) / 14.0
            al = (al * 13.0 + max(-diff, 0.0)) / 14.0
            rsi14[i] = 100.0 if al == 0 else round(100.0 - 100.0 / (1.0 + ag / al), 1)

    # Wilder ATR(14), rounded to 2 decimals to match analyzer.py
    if n >= 15:
        trs = [
            max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
            for i in range(1, n)
        ]
        atr = sum(trs[:14]) / 14.0
        atr14[14] = round(atr, 2)
        for i in range(15, n):
            atr = (atr * 13.0 + trs[i - 1]) / 14.0
            atr14[i] = round(atr, 2)

    # Rolling 200-bar corporate-action distortion flag matching analyzer.py
    bad_close_pref = [0] * (n + 1)
    bad_move_pref = [0] * (n + 1)
    for i in range(n):
        bc = 1 if closes[i] <= 0 else 0
        bm = 0
        if i > 0:
            if closes[i] <= 0 or closes[i - 1] <= 0:
                bm = 1
            else:
                pct = (closes[i] / closes[i - 1] - 1.0) * 100.0
                if pct <= -20.0 or pct >= 50.0:
                    bm = 1
        bad_close_pref[i + 1] = bad_close_pref[i] + bc
        bad_move_pref[i + 1] = bad_move_pref[i] + bm

    ca_flag_200: List[bool] = [False] * n
    for i in range(n):
        start_200 = max(0, i - 199)
        m_start = max(1, start_200)
        has_bc = (bad_close_pref[i + 1] - bad_close_pref[start_200]) > 0
        has_bm = (bad_move_pref[i + 1] - bad_move_pref[m_start]) > 0 if i >= m_start else False
        ca_flag_200[i] = has_bc or has_bm

    return {
        "dates": dates,
        "opens": opens,
        "highs": highs,
        "lows": lows,
        "closes": closes,
        "volumes": volumes,
        "date_to_idx": date_to_idx,
        "sma20": sma20,
        "sma50": sma50,
        "sma200": sma200,
        "vol_avg20": vol_avg20,
        "rsi14": rsi14,
        "atr14": atr14,
        "ca_flag_200": ca_flag_200,
    }


def nearest_value(dates: List[str], val_map: Dict[str, float], dt: str) -> Optional[float]:
    if dt in val_map:
        return val_map[dt]
    idx = bisect.bisect_right(dates, dt) - 1
    return val_map[dates[idx]] if idx >= 0 else None


def build_regime_series(
    nifty_rows: List[Dict[str, Any]],
    vix_rows: Optional[List[Dict[str, Any]]],
    vix_panic_threshold: float = 25.0,
) -> Dict[str, Any]:
    n_ind = precompute_indicators(nifty_rows)
    nifty_dates = n_ind["dates"]
    nifty_open_map = {d: o for d, o in zip(nifty_dates, n_ind["opens"])}
    nifty_close_map = {d: c for d, c in zip(nifty_dates, n_ind["closes"])}

    vix_dates: List[str] = []
    vix_raw_map: Dict[str, float] = {}
    if vix_rows:
        for r in vix_rows:
            vix_dates.append(r["date"])
            vix_raw_map[r["date"]] = float(r["close"])

    regime_by_date: Dict[str, str] = {}
    mult_by_date: Dict[str, float] = {}
    vix_by_date: Dict[str, Optional[float]] = {}

    for i, d in enumerate(nifty_dates):
        vx = nearest_value(vix_dates, vix_raw_map, d) if vix_dates else None
        vix_by_date[d] = vx
        c = n_ind["closes"][i]
        s50 = n_ind["sma50"][i]
        s200 = n_ind["sma200"][i]

        if vx is not None and vx >= vix_panic_threshold:
            regime_by_date[d] = "PANIC_OPPORTUNITY"
            mult_by_date[d] = 1.0
        elif s200 is not None and s50 is not None and c < s200 and c < s50:
            regime_by_date[d] = "BEAR_DEFENSIVE"
            mult_by_date[d] = 0.5
        elif s200 is not None and s50 is not None and c >= s200 and c >= s50:
            regime_by_date[d] = "BULL_RISK_ON"
            mult_by_date[d] = 1.0
        else:
            regime_by_date[d] = "SIDEWAYS_NEUTRAL"
            mult_by_date[d] = 0.75

    return {
        "nifty_dates": nifty_dates,
        "nifty_open_map": nifty_open_map,
        "nifty_close_map": nifty_close_map,
        "regime_by_date": regime_by_date,
        "mult_by_date": mult_by_date,
        "vix_by_date": vix_by_date,
    }


def evaluate_signal(
    ind: Dict[str, Any],
    i: int,
    reg_name: str,
    vix_val: Optional[float],
    mode: str = "STRICT_F7",
) -> Optional[Dict[str, Any]]:
    if ind["ca_flag_200"][i]:
        return None
    c = ind["closes"][i]
    s20 = ind["sma20"][i]
    s200 = ind["sma200"][i]
    r14 = ind["rsi14"][i]
    atr = ind["atr14"][i]
    if c <= 0 or s20 is None or s20 <= 0 or r14 is None or atr is None or atr <= 0:
        return None

    vs20 = round(((c / s20) - 1.0) * 100.0, 2)
    anti_chase = r14 > 50.0 or vs20 > 0.0
    if anti_chase:
        return None

    is_panic_25 = reg_name == "PANIC_OPPORTUNITY"
    is_panic_22 = vix_val is not None and vix_val >= 22.0
    is_uptrend = s200 is not None and c >= s200
    is_downtrend = s200 is not None and c < s200

    if mode == "V1_UNFILTERED":
        if s200 is None:
            return None
        if not (22.0 <= r14 <= 38.0 and vs20 <= -3.5):
            return None
        oversold_hit = 22.0 <= r14 <= 32.0
        is_panic_score = is_panic_25
    elif mode == "V2_PANIC22_OR_UP":
        if s200 is None:
            return None
        if not (22.0 <= r14 <= 38.0 and vs20 <= -3.5):
            return None
        if not (is_panic_22 or is_uptrend):
            return None
        oversold_hit = 22.0 <= r14 <= 32.0
        is_panic_score = is_panic_22
    elif mode in ("STRICT_F7", "V2_2_STRICT_F7"):
        if reg_name == "BULL_RISK_ON" and is_downtrend:
            return None
        if s200 is None and not is_panic_25:
            return None
        if not (is_panic_25 or is_uptrend):
            return None
        if not (22.0 <= r14 <= 32.0 and vs20 <= -3.5):
            return None
        oversold_hit = True
        is_panic_score = is_panic_25
    else:
        raise ValueError(f"Unknown signal mode: {mode}")

    va20 = ind["vol_avg20"][i]
    vol_ratio = round(ind["volumes"][i] / va20, 2) if (va20 and va20 > 0) else 1.0
    score = 0
    if is_panic_score:
        score += 35
    if is_uptrend:
        score += 30
    if oversold_hit:
        score += 25
    if vol_ratio >= 1.5:
        score += 10
    score = min(score, 100)

    return {
        "score": score,
        "atr": atr,
        "sma20": s20,
        "is_uptrend": is_uptrend,
        "is_panic": is_panic_score,
        "regime": reg_name,
    }


def simulate_symbol_trades(
    symbol: str,
    ind: Dict[str, Any],
    regime_info: Dict[str, Any],
    mode: str = "STRICT_F7",
    exit_mode: str = "TRAILING",
    weekly: bool = False,
    slippage_bps: float = 30.0,
    be_trigger_pct: float = 6.0,
    be_floor_pct: float = 1.0,
    block_locked_circuit: bool = True,
    membership_intervals: Optional[Dict[str, List[Tuple[str, str]]]] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    cooldown: int = 5,
    max_hold_fixed: int = 25,
    max_hold_trail: int = 60,
) -> List[Dict[str, Any]]:
    dates = ind["dates"]
    opens = ind["opens"]
    highs = ind["highs"]
    lows = ind["lows"]
    closes = ind["closes"]
    rsi14 = ind["rsi14"]
    atr14 = ind["atr14"]
    n = len(dates)

    nifty_dates = regime_info["nifty_dates"]
    nifty_open_map = regime_info["nifty_open_map"]
    nifty_close_map = regime_info["nifty_close_map"]
    regime_by_date = regime_info["regime_by_date"]
    vix_by_date = regime_info["vix_by_date"]

    slip = slippage_bps / 10000.0
    be_trig_mult = 1.0 + be_trigger_pct / 100.0
    be_floor_mult = 1.0 + be_floor_pct / 100.0

    trades: List[Dict[str, Any]] = []
    i = 199  # first bar where 200-DMA is available

    while i < n - 2:
        dt = dates[i]
        if start_date and dt < start_date:
            i += 1
            continue
        if end_date and dates[i + 1] > end_date:
            break
        if weekly and dtmod.date.fromisoformat(dt).weekday() != 4:
            i += 1
            continue
        if not _is_member(symbol, dt, membership_intervals):
            i += 1
            continue

        reg_name = regime_by_date.get(dt, "SIDEWAYS_NEUTRAL")
        vx = vix_by_date.get(dt)
        sig = evaluate_signal(ind, i, reg_name, vx, mode=mode)
        if not sig:
            i += 1
            continue

        # Block entry on locked NSE circuit bar (cannot fill)
        if block_locked_circuit and _is_locked_circuit(highs[i + 1], lows[i + 1], opens[i + 1], closes[i]):
            i += 1
            continue

        # Enter at T+1 OPEN with slippage
        ep = opens[i + 1] * (1.0 + slip)
        ed = dates[i + 1]
        atr_i = sig["atr"]
        init_sl = ep - 2.0 * atr_i
        t1 = max(sig["sma20"], ep * 1.08)

        if ep <= 0 or init_sl <= 0 or init_sl >= ep:
            i += 1
            continue

        max_hold = max_hold_fixed if exit_mode == "FIXED" else max_hold_trail
        last_j = min(i + 1 + max_hold, n - 1)
        max_end_j = n - 1
        if end_date:
            while last_j > i + 1 and dates[last_j] > end_date:
                last_j -= 1
            while max_end_j > last_j and dates[max_end_j] > end_date:
                max_end_j -= 1

        ex_idx = last_j
        ex_px = closes[last_j] * (1.0 - slip)
        reason = "TIME_STOP"

        if exit_mode == "FIXED":
            j = i + 1
            exited = False
            while j <= max_end_j:
                locked_down = block_locked_circuit and j > 0 and _is_locked_down(highs[j], lows[j], closes[j], closes[j - 1])
                if not locked_down and lows[j] <= init_sl:
                    fill = min(init_sl, opens[j])
                    ex_idx, ex_px, reason = j, fill * (1.0 - slip), "STOP_LOSS"
                    exited = True
                    break
                if highs[j] >= t1 and not locked_down:
                    ex_idx, ex_px, reason = j, t1 * (1.0 - slip), "TARGET_1"
                    exited = True
                    break
                if rsi14[j] is not None and rsi14[j] >= 60.0 and not locked_down:
                    ex_idx, ex_px, reason = j, closes[j] * (1.0 - slip), "RSI60_EXIT"
                    exited = True
                    break
                if j >= last_j and not locked_down:
                    ex_idx, ex_px, reason = j, closes[j] * (1.0 - slip), "TIME_STOP"
                    exited = True
                    break
                j += 1
            if not exited:
                ex_idx, ex_px, reason = max_end_j, closes[max_end_j] * (1.0 - slip), "TIME_STOP"
            sr = (ex_px / ep - 1.0) * 100.0
        elif exit_mode == "TRAILING":
            sl = init_sl
            peak = ep
            armed = False
            j = i + 1
            exited = False
            while j <= max_end_j:
                locked_down = block_locked_circuit and j > 0 and _is_locked_down(highs[j], lows[j], closes[j], closes[j - 1])
                if lows[j] <= sl and not locked_down:
                    fill = min(sl, opens[j])
                    ex_idx = j
                    ex_px = fill * (1.0 - slip)
                    reason = "TRAIL_STOP" if armed else "STOP_LOSS"
                    exited = True
                    break
                if not locked_down:
                    if highs[j] > peak:
                        peak = highs[j]
                    if not armed and peak >= ep * be_trig_mult:
                        armed = True
                        sl = max(sl, ep * be_floor_mult)
                    if armed:
                        cur_atr = atr14[j] if (atr14[j] and atr14[j] > 0) else atr_i
                        sl = max(sl, peak - 2.0 * cur_atr)
                if j >= last_j and not locked_down:
                    ex_idx, ex_px, reason = j, closes[j] * (1.0 - slip), "TIME_STOP"
                    exited = True
                    break
                j += 1
            if not exited:
                ex_idx, ex_px, reason = max_end_j, closes[max_end_j] * (1.0 - slip), "TIME_STOP"
            sr = (ex_px / ep - 1.0) * 100.0
        elif exit_mode == "HYBRID":
            half1_ret: Optional[float] = None
            half2_ret: Optional[float] = None
            sl = init_sl
            peak = ep
            t1_hit = False
            j = i + 1
            while j <= max_end_j:
                locked_down = block_locked_circuit and j > 0 and _is_locked_down(highs[j], lows[j], closes[j], closes[j - 1])
                if lows[j] <= sl and not locked_down:
                    fill = min(sl, opens[j])
                    px = fill * (1.0 - slip)
                    if not t1_hit:
                        half1_ret = half2_ret = (px / ep - 1.0) * 100.0
                        reason = "STOP_LOSS"
                    else:
                        half2_ret = (px / ep - 1.0) * 100.0
                        reason = "HYBRID_T1_TRAIL"
                    ex_idx = j
                    ex_px = px
                    break
                if not locked_down:
                    if highs[j] > peak:
                        peak = highs[j]
                    if not t1_hit and highs[j] >= t1:
                        t1_hit = True
                        half1_ret = ((t1 * (1.0 - slip)) / ep - 1.0) * 100.0
                        sl = max(sl, ep * be_floor_mult)
                    if t1_hit:
                        cur_atr = atr14[j] if (atr14[j] and atr14[j] > 0) else atr_i
                        sl = max(sl, peak - 2.0 * cur_atr)
                if j >= last_j and not locked_down:
                    ex_idx = j
                    break
                j += 1
            if half2_ret is None:
                ex_idx = min(ex_idx, max_end_j)
                px = closes[ex_idx] * (1.0 - slip)
                r_end = (px / ep - 1.0) * 100.0
                if half1_ret is None:
                    half1_ret = r_end
                half2_ret = r_end
                ex_px = px
                reason = "HYBRID_TIME" if t1_hit else "TIME_STOP"
            sr = 0.5 * half1_ret + 0.5 * half2_ret
        else:
            raise ValueError(f"Unknown exit mode: {exit_mode}")

        xd = dates[ex_idx]
        # Align Nifty 50 benchmark to T+1 OPEN -> exit-date CLOSE
        n_en = nearest_value(nifty_dates, nifty_open_map, ed)
        n_ex = nearest_value(nifty_dates, nifty_close_map, xd)
        nr = ((n_ex / n_en - 1.0) * 100.0) if (n_en and n_ex) else 0.0

        trades.append({
            "symbol": symbol,
            "year": ed[:4],
            "entry_date": ed,
            "exit_date": xd,
            "hold_days": ex_idx - (i + 1),
            "entry_px": round(ep, 2),
            "exit_px": round(ex_px, 2),
            "stop_px": round(init_sl, 2),
            "score": sig["score"],
            "is_uptrend": sig["is_uptrend"],
            "regime": reg_name,
            "exit_reason": reason,
            "stock_ret_pct": round(sr, 2),
            "nifty_ret_pct": round(nr, 2),
            "alpha_pct": round(sr - nr, 2),
        })
        i = ex_idx + cooldown

    return trades


def summarize(label: str, trades: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not trades:
        return {"label": label, "trades": 0}
    ordered = sorted(trades, key=lambda t: (t["exit_date"], t["entry_date"], t["symbol"]))
    n = len(ordered)
    rets = [t["stock_ret_pct"] for t in ordered]
    n_rets = [t["nifty_ret_pct"] for t in ordered]
    alphas = [t["alpha_pct"] for t in ordered]
    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r <= 0]
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    pf = round(gross_win / gross_loss, 2) if gross_loss > 0 else 99.9
    beat_nifty = sum(1 for a in alphas if a > 0)

    # Chronological sequential proxy drawdown (equal 10% position per trade)
    eq = 100.0
    peak = 100.0
    seq_dd = 0.0
    for r in rets:
        eq *= 1.0 + (r * 0.10) / 100.0
        peak = max(peak, eq)
        seq_dd = min(seq_dd, (eq / peak - 1.0) * 100.0)

    return {
        "label": label,
        "trades": n,
        "win_rate_pct": round(len(wins) / n * 100.0, 1),
        "avg_ret_pct": round(sum(rets) / n, 2),
        "avg_nifty_pct": round(sum(n_rets) / n, 2),
        "avg_alpha_pct": round(sum(alphas) / n, 2),
        "beat_nifty_pct": round(beat_nifty / n * 100.0, 1),
        "profit_factor": pf,
        "avg_hold_days": round(sum(t["hold_days"] for t in ordered) / n, 1),
        "seq_dd_10pct_alloc": round(seq_dd, 2),
        "exit_breakdown": {
            k: sum(1 for t in ordered if t["exit_reason"] == k)
            for k in (
                "TARGET_1",
                "RSI60_EXIT",
                "STOP_LOSS",
                "TRAIL_STOP",
                "TIME_STOP",
                "DELISTED_OR_HALTED",
                "HYBRID_T1_TRAIL",
                "HYBRID_TIME",
            )
            if any(t["exit_reason"] == k for t in ordered)
        },
    }


def compute_curve_stats(
    dates: List[str],
    values: List[float],
    initial_value: Optional[float] = None,
    rf_annual: float = _DEFAULT_RF_ANNUAL,
) -> Dict[str, Any]:
    if len(dates) < 2 or len(values) < 2:
        return {
            "total_return_pct": 0.0,
            "cagr_pct": 0.0,
            "max_dd_pct": 0.0,
            "ann_vol_pct": 0.0,
            "sharpe": 0.0,
            "sharpe_rf0": 0.0,
            "calmar": 0.0,
            "yearly_returns": {},
        }
    base = float(initial_value) if initial_value is not None else float(values[0])
    if base <= 0:
        return {
            "total_return_pct": 0.0,
            "cagr_pct": 0.0,
            "max_dd_pct": 0.0,
            "ann_vol_pct": 0.0,
            "sharpe": 0.0,
            "sharpe_rf0": 0.0,
            "calmar": 0.0,
            "yearly_returns": {},
        }

    total_ret = (values[-1] / base - 1.0) * 100.0
    days = (dtmod.date.fromisoformat(dates[-1]) - dtmod.date.fromisoformat(dates[0])).days
    years = max(days / 365.25, 1e-6)
    cagr = ((values[-1] / base) ** (1.0 / years) - 1.0) * 100.0 if values[-1] > 0 else -100.0

    peak = base
    max_dd = 0.0
    daily_rets: List[float] = []
    if abs(values[0] - base) > 1e-9:
        daily_rets.append(values[0] / base - 1.0)
    for i, v in enumerate(values):
        peak = max(peak, v)
        if peak > 0:
            max_dd = min(max_dd, (v / peak - 1.0) * 100.0)
        if i > 0 and values[i - 1] > 0:
            daily_rets.append(v / values[i - 1] - 1.0)

    if len(daily_rets) >= 2:
        mean_r = sum(daily_rets) / len(daily_rets)
        var = sum((r - mean_r) ** 2 for r in daily_rets) / (len(daily_rets) - 1)
        std_r = math.sqrt(var)
        ann_vol = std_r * math.sqrt(252.0) * 100.0
        sharpe_rf0 = (mean_r / std_r) * math.sqrt(252.0) if std_r > 1e-8 else 0.0

        daily_rf = (1.0 + rf_annual) ** (1.0 / 252.0) - 1.0
        ex = [r - daily_rf for r in daily_rets]
        mean_ex = sum(ex) / len(ex)
        var_ex = sum((x - mean_ex) ** 2 for x in ex) / (len(ex) - 1)
        std_ex = math.sqrt(var_ex)
        sharpe = (mean_ex / std_ex) * math.sqrt(252.0) if std_ex > 1e-8 else 0.0
    else:
        ann_vol = 0.0
        sharpe_rf0 = 0.0
        sharpe = 0.0

    calmar = (cagr / abs(max_dd)) if max_dd < 0 else 0.0

    yearly: Dict[str, float] = {}
    prev_yr_end = base
    cur_yr = dates[0][:4]
    last_val = base
    for d, v in zip(dates, values):
        yr = d[:4]
        if yr != cur_yr:
            if prev_yr_end > 0:
                yearly[cur_yr] = round((last_val / prev_yr_end - 1.0) * 100.0, 2)
            prev_yr_end = last_val
            cur_yr = yr
        last_val = v
    if prev_yr_end > 0:
        yearly[cur_yr] = round((last_val / prev_yr_end - 1.0) * 100.0, 2)

    return {
        "total_return_pct": round(total_ret, 2),
        "cagr_pct": round(cagr, 2),
        "max_dd_pct": round(max_dd, 2),
        "ann_vol_pct": round(ann_vol, 2),
        "sharpe": round(sharpe, 2),
        "sharpe_rf0": round(sharpe_rf0, 2),
        "calmar": round(calmar, 2),
        "yearly_returns": yearly,
    }


def simulate_passive_mix(
    dates: List[str],
    nifty_close_map: Dict[str, float],
    eq_weight: float,
    initial_capital: float = 500000.0,
    div_annual_yield: float = 0.0,
    liq_annual_rate: float = 0.06,
    rf_annual: float = _DEFAULT_RF_ANNUAL,
    label: str = "PASSIVE_MIX",
) -> Dict[str, Any]:
    """Annually rebalanced passive benchmark combining Nifty 50 (+div proxy) and liquid fund."""
    if not dates:
        return {"label": label, "final_equity": round(initial_capital, 2)}
    daily_liq = (1.0 + liq_annual_rate) ** (1.0 / 252.0) - 1.0 if liq_annual_rate > 0 else 0.0
    daily_div = (1.0 + div_annual_yield) ** (1.0 / 252.0) - 1.0 if div_annual_yield > 0 else 0.0

    eq_amt = initial_capital * eq_weight
    liq_amt = initial_capital * (1.0 - eq_weight)
    values = [initial_capital]
    cur_yr = dates[0][:4]
    prev_nc = nifty_close_map[dates[0]]

    for i in range(1, len(dates)):
        d = dates[i]
        nc = nifty_close_map[d]
        if prev_nc > 0:
            eq_amt *= (nc / prev_nc) * (1.0 + daily_div)
        prev_nc = nc
        liq_amt *= 1.0 + daily_liq
        tot = eq_amt + liq_amt
        if d[:4] != cur_yr:
            eq_amt = tot * eq_weight
            liq_amt = tot * (1.0 - eq_weight)
            cur_yr = d[:4]
        values.append(tot)

    stats = compute_curve_stats(dates, values, initial_value=initial_capital, rf_annual=rf_annual)
    return {
        "label": label,
        "initial_capital": round(initial_capital, 2),
        "final_equity": round(values[-1], 2),
        "avg_deployed_pct": round(eq_weight * 100.0, 1),
        **stats,
    }


def simulate_portfolio(
    universe: Dict[str, Dict[str, Any]],
    sector_map: Dict[str, str],
    regime_info: Dict[str, Any],
    mode: str = "STRICT_F7",
    exit_mode: str = "TRAILING",
    initial_capital: float = 500000.0,
    max_slots: int = 5,
    max_per_sector: int = 1,
    risk_pct: float = 1.0,
    max_alloc_pct: float = 20.0,
    slippage_bps: float = 30.0,
    be_trigger_pct: float = 6.0,
    be_floor_pct: float = 1.0,
    idle_annual_rate: float = 0.0,
    idle_mode: str = "FIXED_RATE",
    etf_switch_bps: float = 10.0,
    rf_annual: float = _DEFAULT_RF_ANNUAL,
    block_locked_circuit: bool = True,
    membership_intervals: Optional[Dict[str, List[Tuple[str, str]]]] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    cooldown: int = 5,
    max_hold_fixed: int = 25,
    max_hold_trail: int = 60,
    label: str = "PORTFOLIO",
) -> Dict[str, Any]:
    """Chronological day-by-day mark-to-market portfolio simulation."""
    nifty_dates = regime_info["nifty_dates"]
    nifty_close_map = regime_info["nifty_close_map"]
    regime_by_date = regime_info["regime_by_date"]
    mult_by_date = regime_info["mult_by_date"]
    vix_by_date = regime_info["vix_by_date"]

    trading_dates = [
        d for d in nifty_dates
        if (not start_date or d >= start_date) and (not end_date or d <= end_date)
    ]
    if not trading_dates:
        return {"label": label, "executed_trades": 0}

    slip = slippage_bps / 10000.0
    etf_slip = (etf_switch_bps / 10000.0) if idle_mode == "NIFTY_OVERLAY" else 0.0
    be_trig_mult = 1.0 + be_trigger_pct / 100.0
    be_floor_mult = 1.0 + be_floor_pct / 100.0
    max_hold = max_hold_fixed if exit_mode == "FIXED" else max_hold_trail
    daily_idle = (1.0 + idle_annual_rate) ** (1.0 / 252.0) - 1.0 if idle_annual_rate > 0 else 0.0

    cash = float(initial_capital)
    open_positions: Dict[str, Dict[str, Any]] = {}
    cooldown_until_idx: Dict[str, int] = {}
    pending_entries: List[Dict[str, Any]] = []
    closed_trades: List[Dict[str, Any]] = []

    skipped_slot_cap = 0
    skipped_sector_cap = 0
    skipped_circuit = 0
    circuit_delayed_exits = 0
    delisted_exits = 0
    eq_dates: List[str] = []
    eq_values: List[float] = []
    deployed_sum = 0.0
    slots_sum = 0

    symbols_sorted = sorted(universe.keys())

    for day_i, d in enumerate(trading_dates):
        # 1. Idle cash yield / Nifty ETF overlay (ONLY for day_i > 0 — fixes Day-0 bug!)
        if day_i > 0 and cash > 0:
            if idle_mode == "NIFTY_OVERLAY":
                prev_nc = nifty_close_map[trading_dates[day_i - 1]]
                cur_nc = nifty_close_map[d]
                if prev_nc > 0:
                    cash *= cur_nc / prev_nc
            elif daily_idle > 0:
                cash *= 1.0 + daily_idle

        # 2. Execute previous-day close signals at today's OPEN
        if pending_entries:
            mtm_pos = 0.0
            for sym, pos in open_positions.items():
                ind_s = universe[sym]
                idx_s = ind_s["date_to_idx"].get(d)
                px_s = ind_s["opens"][idx_s] if idx_s is not None else pos["last_close"]
                mtm_pos += pos["qty"] * px_s
            equity_open = cash + mtm_pos

            sector_counts: Dict[str, int] = {}
            for pos in open_positions.values():
                sec = pos["sector"]
                sector_counts[sec] = sector_counts.get(sec, 0) + 1

            for sig in pending_entries:
                sym = sig["symbol"]
                if sym in open_positions:
                    continue
                ind_s = universe[sym]
                idx_s = ind_s["date_to_idx"].get(d)
                if idx_s is None:
                    continue
                if len(open_positions) >= max_slots:
                    skipped_slot_cap += 1
                    continue
                sec = sector_map.get(sym, f"UNKNOWN_{sym}")
                if max_per_sector > 0 and sector_counts.get(sec, 0) >= max_per_sector:
                    skipped_sector_cap += 1
                    continue

                o_raw = ind_s["opens"][idx_s]
                h_raw = ind_s["highs"][idx_s]
                l_raw = ind_s["lows"][idx_s]
                if block_locked_circuit and _is_locked_circuit(h_raw, l_raw, o_raw, sig["prev_close"]):
                    skipped_circuit += 1
                    continue

                ep = o_raw * (1.0 + slip)
                if ep <= 0:
                    continue
                init_sl = ep - 2.0 * sig["atr"]
                if init_sl <= 0 or init_sl >= ep:
                    continue

                mult = sig["mult"]
                risk_per_share = ep - init_sl
                qty_risk = int((equity_open * (risk_pct / 100.0) * mult) // risk_per_share)
                qty_alloc = int((equity_open * (max_alloc_pct / 100.0) * mult) // ep)
                avail_cash = cash * (1.0 - etf_slip) if etf_slip > 0 else cash
                qty_cash = int(avail_cash // ep)
                qty = min(qty_risk, qty_alloc, qty_cash)
                if qty <= 0:
                    continue

                cash_debit = (qty * ep) / (1.0 - etf_slip) if etf_slip > 0 else (qty * ep)
                cash -= cash_debit
                open_positions[sym] = {
                    "symbol": sym,
                    "sector": sec,
                    "qty": qty,
                    "entry_px": ep,
                    "entry_date": d,
                    "sl": init_sl,
                    "t1": max(sig["sma20"], ep * 1.08),
                    "peak": ep,
                    "armed": False,
                    "atr_entry": sig["atr"],
                    "bars_held": 0,
                    "missing_bars": 0,
                    "last_close": o_raw,
                    "regime": sig["regime"],
                }
                sector_counts[sec] = sector_counts.get(sec, 0) + 1
            pending_entries = []

        # 3. Manage ALL open positions on day d (including positions entered at today's open)
        for sym in list(open_positions.keys()):
            pos = open_positions[sym]
            ind_s = universe[sym]
            idx_s = ind_s["date_to_idx"].get(d)
            if idx_s is None:
                pos["missing_bars"] += 1
                if pos["missing_bars"] >= _DELIST_MISS_LIMIT:
                    ex_px = pos["last_close"] * (1.0 - slip)
                    proceeds = pos["qty"] * ex_px
                    cost = pos["qty"] * pos["entry_px"]
                    cash += proceeds * (1.0 - etf_slip) if etf_slip > 0 else proceeds
                    closed_trades.append({
                        "symbol": sym,
                        "sector": pos["sector"],
                        "year": pos["entry_date"][:4],
                        "entry_date": pos["entry_date"],
                        "exit_date": d,
                        "hold_days": pos["bars_held"],
                        "qty": pos["qty"],
                        "entry_px": round(pos["entry_px"], 2),
                        "exit_px": round(ex_px, 2),
                        "pnl_inr": round(proceeds - cost, 2),
                        "stock_ret_pct": round((ex_px / pos["entry_px"] - 1.0) * 100.0, 2),
                        "regime": pos["regime"],
                        "exit_reason": "DELISTED_OR_HALTED",
                    })
                    del open_positions[sym]
                    delisted_exits += 1
                continue

            pos["missing_bars"] = 0
            o_px = ind_s["opens"][idx_s]
            h_px = ind_s["highs"][idx_s]
            l_px = ind_s["lows"][idx_s]
            c_px = ind_s["closes"][idx_s]
            prev_c_bar = ind_s["closes"][idx_s - 1] if idx_s > 0 else pos["last_close"]
            locked_down = block_locked_circuit and _is_locked_down(h_px, l_px, c_px, prev_c_bar)
            pos["last_close"] = c_px

            ex_px: Optional[float] = None
            reason: Optional[str] = None

            if exit_mode == "TRAILING":
                if l_px <= pos["sl"]:
                    if locked_down:
                        circuit_delayed_exits += 1
                    else:
                        ex_px = min(pos["sl"], o_px) * (1.0 - slip)
                        reason = "TRAIL_STOP" if pos["armed"] else "STOP_LOSS"
                else:
                    if not locked_down:
                        if h_px > pos["peak"]:
                            pos["peak"] = h_px
                        if not pos["armed"] and pos["peak"] >= pos["entry_px"] * be_trig_mult:
                            pos["armed"] = True
                            pos["sl"] = max(pos["sl"], pos["entry_px"] * be_floor_mult)
                        if pos["armed"]:
                            cur_atr = ind_s["atr14"][idx_s]
                            atr_use = cur_atr if (cur_atr and cur_atr > 0) else pos["atr_entry"]
                            pos["sl"] = max(pos["sl"], pos["peak"] - 2.0 * atr_use)
                    if pos["bars_held"] >= max_hold:
                        if locked_down:
                            circuit_delayed_exits += 1
                        else:
                            ex_px = c_px * (1.0 - slip)
                            reason = "TIME_STOP"
            elif exit_mode == "FIXED":
                if l_px <= pos["sl"]:
                    if locked_down:
                        circuit_delayed_exits += 1
                    else:
                        ex_px = min(pos["sl"], o_px) * (1.0 - slip)
                        reason = "STOP_LOSS"
                elif h_px >= pos["t1"] and not locked_down:
                    ex_px = pos["t1"] * (1.0 - slip)
                    reason = "TARGET_1"
                elif ind_s["rsi14"][idx_s] is not None and ind_s["rsi14"][idx_s] >= 60.0 and not locked_down:
                    ex_px = c_px * (1.0 - slip)
                    reason = "RSI60_EXIT"
                elif pos["bars_held"] >= max_hold:
                    if locked_down:
                        circuit_delayed_exits += 1
                    else:
                        ex_px = c_px * (1.0 - slip)
                        reason = "TIME_STOP"
            else:
                raise ValueError(f"Unsupported portfolio exit_mode: {exit_mode}")

            if ex_px is not None and reason is not None:
                proceeds = pos["qty"] * ex_px
                cost = pos["qty"] * pos["entry_px"]
                cash += proceeds * (1.0 - etf_slip) if etf_slip > 0 else proceeds
                ret_pct = (ex_px / pos["entry_px"] - 1.0) * 100.0
                closed_trades.append({
                    "symbol": sym,
                    "sector": pos["sector"],
                    "year": pos["entry_date"][:4],
                    "entry_date": pos["entry_date"],
                    "exit_date": d,
                    "hold_days": pos["bars_held"],
                    "qty": pos["qty"],
                    "entry_px": round(pos["entry_px"], 2),
                    "exit_px": round(ex_px, 2),
                    "pnl_inr": round(proceeds - cost, 2),
                    "stock_ret_pct": round(ret_pct, 2),
                    "regime": pos["regime"],
                    "exit_reason": reason,
                })
                del open_positions[sym]
                cooldown_until_idx[sym] = day_i + cooldown
            else:
                pos["bars_held"] += 1

        # 4. Daily close mark-to-market equity
        pos_val = sum(pos["qty"] * pos["last_close"] for pos in open_positions.values())
        eq_d = cash + pos_val
        eq_dates.append(d)
        eq_values.append(eq_d)
        if eq_d > 0:
            deployed_sum += pos_val / eq_d
        slots_sum += len(open_positions)

        # 5. Scan EOD close signals for T+1 execution (skip on last day)
        if day_i < len(trading_dates) - 1:
            reg_name = regime_by_date.get(d, "SIDEWAYS_NEUTRAL")
            mult = mult_by_date.get(d, 0.75)
            vx = vix_by_date.get(d)
            day_sigs: List[Dict[str, Any]] = []
            for sym in symbols_sorted:
                if sym in open_positions:
                    continue
                if day_i < cooldown_until_idx.get(sym, -1):
                    continue
                if not _is_member(sym, d, membership_intervals):
                    continue
                ind_s = universe[sym]
                idx_s = ind_s["date_to_idx"].get(d)
                if idx_s is None or idx_s < 199:
                    continue
                sig = evaluate_signal(ind_s, idx_s, reg_name, vx, mode=mode)
                if sig:
                    day_sigs.append({
                        "symbol": sym,
                        "score": sig["score"],
                        "atr": sig["atr"],
                        "sma20": sig["sma20"],
                        "prev_close": ind_s["closes"][idx_s],
                        "mult": mult,
                        "regime": reg_name,
                    })
            if day_sigs:
                day_sigs.sort(key=lambda x: (-x["score"], x["symbol"]))
                pending_entries = day_sigs

    # Close any still-open positions at final mark for clean trade reconciliation
    if open_positions and eq_dates:
        final_dt = eq_dates[-1]
        for sym in list(open_positions.keys()):
            pos = open_positions.pop(sym)
            ex_px = pos["last_close"] * (1.0 - slip)
            proceeds = pos["qty"] * ex_px
            cost = pos["qty"] * pos["entry_px"]
            cash += proceeds * (1.0 - etf_slip) if etf_slip > 0 else proceeds
            closed_trades.append({
                "symbol": sym,
                "sector": pos["sector"],
                "year": pos["entry_date"][:4],
                "entry_date": pos["entry_date"],
                "exit_date": final_dt,
                "hold_days": pos["bars_held"],
                "qty": pos["qty"],
                "entry_px": round(pos["entry_px"], 2),
                "exit_px": round(ex_px, 2),
                "pnl_inr": round(proceeds - cost, 2),
                "stock_ret_pct": round((ex_px / pos["entry_px"] - 1.0) * 100.0, 2),
                "regime": pos["regime"],
                "exit_reason": "EOD_MARK",
            })
        eq_values[-1] = cash

    curve_stats = compute_curve_stats(eq_dates, eq_values, initial_value=initial_capital, rf_annual=rf_annual)
    n_tr = len(closed_trades)
    wins = [t["pnl_inr"] for t in closed_trades if t["pnl_inr"] > 0]
    losses = [t["pnl_inr"] for t in closed_trades if t["pnl_inr"] <= 0]
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    pf = round(gross_win / gross_loss, 2) if gross_loss > 0 else (99.9 if gross_win > 0 else 0.0)
    win_rate = round(len(wins) / n_tr * 100.0, 1) if n_tr > 0 else 0.0
    avg_ret = round(sum(t["stock_ret_pct"] for t in closed_trades) / n_tr, 2) if n_tr > 0 else 0.0

    return {
        "label": label,
        "initial_capital": round(initial_capital, 2),
        "final_equity": round(eq_values[-1], 2) if eq_values else round(initial_capital, 2),
        "total_return_pct": curve_stats["total_return_pct"],
        "cagr_pct": curve_stats["cagr_pct"],
        "max_dd_pct": curve_stats["max_dd_pct"],
        "ann_vol_pct": curve_stats["ann_vol_pct"],
        "sharpe": curve_stats["sharpe"],
        "sharpe_rf0": curve_stats["sharpe_rf0"],
        "calmar": curve_stats["calmar"],
        "executed_trades": n_tr,
        "win_rate_pct": win_rate,
        "avg_ret_pct": avg_ret,
        "profit_factor": pf,
        "avg_deployed_pct": round((deployed_sum / len(eq_dates)) * 100.0, 1) if eq_dates else 0.0,
        "avg_slots_used": round(slots_sum / len(eq_dates), 2) if eq_dates else 0.0,
        "skipped_slot_cap": skipped_slot_cap,
        "skipped_sector_cap": skipped_sector_cap,
        "skipped_circuit": skipped_circuit,
        "circuit_delayed_exits": circuit_delayed_exits,
        "delisted_exits": delisted_exits,
        "yearly_returns": curve_stats["yearly_returns"],
        "start_date": eq_dates[0] if eq_dates else None,
        "end_date": eq_dates[-1] if eq_dates else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="NSE Stock Analyzer v2.4 Walk-Forward & Portfolio Backtester")
    parser.add_argument("files", nargs="+", help="Stock history JSON files")
    parser.add_argument("--nifty", required=True, help="Nifty 50 JSON file")
    parser.add_argument("--vix", default=None, help="India VIX JSON file")
    parser.add_argument("--slippage-bps", type=float, default=30.0, help="One-way slippage+costs in bps (default 30)")
    parser.add_argument("--capital", type=float, default=500000.0, help="Portfolio capital in INR (default 500000)")
    parser.add_argument("--max-slots", type=int, default=5, help="Max concurrent positions (default 5)")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args()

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

    regime_info = build_regime_series(nifty_rows, vix_rows, vix_panic_threshold=25.0)

    universe: Dict[str, Dict[str, Any]] = {}
    sector_map: Dict[str, str] = {}
    for p in args.files:
        loaded = load_series(Path(p))
        if not loaded:
            print(f"Skipping invalid file: {p}", file=sys.stderr)
            continue
        sym, rows = loaded
        if len(rows) < 205:
            print(f"Skipping {sym}: only {len(rows)} bars (< 205 needed for 200-DMA)", file=sys.stderr)
            continue
        universe[sym] = precompute_indicators(rows)
        sector_map[sym] = f"SYM_{sym}"  # no sector CSV in ad-hoc CLI mode

    if not universe:
        print("Error: no valid stock series with >= 205 bars loaded.", file=sys.stderr)
        sys.exit(1)

    tiers: List[Tuple[str, str, str]] = [
        ("V1_UNFILTERED_FIXED", "V1_UNFILTERED", "FIXED"),
        ("V2_4_STRICT_F7_FIXED", "STRICT_F7", "FIXED"),
        ("V2_4_STRICT_F7_TRAILING", "STRICT_F7", "TRAILING"),
    ]

    all_summaries = []
    tier_trades = {}
    for label, mode, exit_mode in tiers:
        tr_list: List[Dict[str, Any]] = []
        for sym, ind in universe.items():
            tr_list.extend(
                simulate_symbol_trades(
                    sym, ind, regime_info,
                    mode=mode, exit_mode=exit_mode, slippage_bps=args.slippage_bps,
                )
            )
        all_summaries.append(summarize(label, tr_list))
        tier_trades[label] = tr_list

    all_dates = [d for ind in universe.values() for d in ind["dates"]]
    port_start = min(ind["dates"][199] for ind in universe.values())
    port_end = max(all_dates)
    portfolio = simulate_portfolio(
        universe, sector_map, regime_info,
        mode="STRICT_F7",
        exit_mode="TRAILING",
        initial_capital=args.capital,
        max_slots=args.max_slots,
        max_per_sector=0,  # sector metadata not passed via CLI
        slippage_bps=args.slippage_bps,
        start_date=port_start,
        end_date=port_end,
        label=f"PORTFOLIO_{args.max_slots}SLOTS_V2_4",
    )

    if args.json:
        print(json.dumps({"summaries": all_summaries, "portfolio": portfolio, "trades": tier_trades}, indent=2))
        return

    print(
        f"Backtested {len(universe)} stocks ({', '.join(sorted(universe))}) | "
        f"{args.slippage_bps:.0f} bps/side | +1.0% BE | T+1 open entry | Nifty T+1 open->exit close\n"
    )
    hdr = f"{'Tier':<28} {'N':>4} {'Win%':>6} {'AvgRet':>7} {'Nifty%':>7} {'Alpha':>7} {'Beat%':>6} {'PF':>5} {'Hold':>5} {'SeqDD*':>7}"
    print(hdr)
    print("-" * len(hdr))
    for s in all_summaries:
        if s["trades"] == 0:
            print(f"{s['label']:<28}    0")
            continue
        print(
            f"{s['label']:<28} {s['trades']:>4d} {s['win_rate_pct']:>5.1f}% "
            f"{s['avg_ret_pct']:>+6.2f}% {s['avg_nifty_pct']:>+6.2f}% "
            f"{s['avg_alpha_pct']:>+6.2f}% {s['beat_nifty_pct']:>5.1f}% "
            f"{s['profit_factor']:>5.2f} {s['avg_hold_days']:>5.1f} {s['seq_dd_10pct_alloc']:>6.2f}%"
        )
    print("\n*SeqDD: chronological exit-sorted proxy assuming 10% per trade. Exit breakdown:")
    for s in all_summaries:
        if s["trades"] > 0:
            print(f"  {s['label']}: {s['exit_breakdown']}")

    print(
        f"\n{portfolio['label']} (INR {portfolio['initial_capital']:,.0f}, no sector cap): "
        f"Final INR {portfolio['final_equity']:,.0f} ({portfolio['total_return_pct']:+.2f}%, "
        f"CAGR {portfolio['cagr_pct']:+.2f}%) | MaxDD {portfolio['max_dd_pct']:.2f}% | "
        f"Sh(6%) {portfolio['sharpe']:.2f} | Trades {portfolio['executed_trades']} "
        f"(Win {portfolio['win_rate_pct']:.1f}%, PF {portfolio['profit_factor']:.2f}) | "
        f"Avg Deployed {portfolio['avg_deployed_pct']:.1f}%"
    )


if __name__ == "__main__":
    main()
