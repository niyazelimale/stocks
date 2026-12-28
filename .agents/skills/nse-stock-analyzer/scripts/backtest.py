#!/usr/bin/env python3
"""
Walk-Forward Backtester for NSE Stock Analyzer (Zero look-ahead bias)

Rules tested bar-by-bar:
  - Entry: Signal on day T close -> enter at day T+1 OPEN
  - Exit (whichever hits first):
      1. Stop-loss hit on intraday LOW (fills at stop_loss)
      2. Target 1 hit on intraday HIGH (max(20-DMA at entry, entry*1.08)) or RSI(14) >= 60 on close
      3. Time stop after max_hold trading days (default 30) at close
  - Benchmarks EVERY trade against the EXACT date-matched Nifty 50 return.
  - Compares 3 rule tiers side-by-side:
      A. Raw Oversold (score >= 45, no regime/trend gate)
      B. Anti-Chase + Strict Oversold (score >= 55, not SKIP_CHASE)
      C. Filtered (score >= 55, UPTREND / above 200-DMA, non-BEAR regime)
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).parent))
from analyzer import analyze_stock, assess_regime, calc_rsi, load_series


def simulate_trades(
    symbol: str,
    rows: List[Dict[str, Any]],
    nifty_rows: List[Dict[str, Any]],
    vix_rows: Optional[List[Dict[str, Any]]],
    min_score: int = 55,
    require_uptrend: bool = False,
    block_bear: bool = False,
    max_hold: int = 30,
    warmup: int = 60,
    cooldown: int = 5,
    slippage_bps: float = 15.0,
) -> List[Dict[str, Any]]:
    nifty_map = {r["date"]: float(r["close"]) for r in nifty_rows}

    def nearest_nifty(dt: str) -> Optional[float]:
        if dt in nifty_map:
            return nifty_map[dt]
        priors = [d for d in sorted(nifty_map) if d <= dt]
        return nifty_map[priors[-1]] if priors else None

    trades: List[Dict[str, Any]] = []
    i = warmup
    while i < len(rows) - 2:
        dt = rows[i]["date"]
        regime = assess_regime(nifty_rows, vix_rows, as_of=dt)
        if block_bear and regime["regime"] in ("BEAR_DEFENSIVE", "HIGH_VOL_CAUTION"):
            i += 1
            continue

        snap = analyze_stock(symbol, rows[: i + 1], regime)
        if not snap or snap["ca_flag"] or snap["verdict"] == "SKIP_CHASE":
            i += 1
            continue
        if snap["score"] < min_score:
            i += 1
            continue
        if require_uptrend and snap["trend"] != "UPTREND":
            i += 1
            continue

        # Enter at next day's OPEN (zero look-ahead)
        entry_bar = rows[i + 1]
        entry_dt = entry_bar["date"]
        entry_px = float(entry_bar["open"]) * (1.0 + slippage_bps / 10000.0)
        stop_px = snap["stop_loss"]
        target_px = snap["target_1_mean"]

        if stop_px >= entry_px:
            i += 1
            continue

        exit_idx = min(i + 1 + max_hold, len(rows) - 1)
        exit_px = float(rows[exit_idx]["close"])
        exit_reason = "TIME_STOP"

        for j in range(i + 2, min(i + 2 + max_hold, len(rows))):
            bar = rows[j]
            lo = float(bar["low"])
            hi = float(bar["high"])
            cl = float(bar["close"])
            if lo <= stop_px:
                exit_idx = j
                exit_px = stop_px * (1.0 - slippage_bps / 10000.0)
                exit_reason = "STOP_LOSS"
                break
            if hi >= target_px:
                exit_idx = j
                exit_px = target_px * (1.0 - slippage_bps / 10000.0)
                exit_reason = "TARGET_1"
                break
            rsi_now = calc_rsi([float(x["close"]) for x in rows[: j + 1]], 14)
            if rsi_now is not None and rsi_now >= 60.0:
                exit_idx = j
                exit_px = cl * (1.0 - slippage_bps / 10000.0)
                exit_reason = "RSI60_EXIT"
                break

        exit_dt = rows[exit_idx]["date"]
        stock_ret = (exit_px / entry_px - 1.0) * 100.0
        n_en = nearest_nifty(entry_dt)
        n_ex = nearest_nifty(exit_dt)
        nifty_ret = ((n_ex / n_en - 1.0) * 100.0) if (n_en and n_ex) else 0.0
        trades.append({
            "symbol": symbol,
            "entry_date": entry_dt,
            "exit_date": exit_dt,
            "hold_days": exit_idx - (i + 1),
            "entry_px": round(entry_px, 2),
            "exit_px": round(exit_px, 2),
            "stop_px": round(stop_px, 2),
            "target_px": round(target_px, 2),
            "score": snap["score"],
            "trend": snap["trend"],
            "regime": regime["regime"],
            "exit_reason": exit_reason,
            "stock_ret_pct": round(stock_ret, 2),
            "nifty_ret_pct": round(nifty_ret, 2),
            "alpha_pct": round(stock_ret - nifty_ret, 2),
        })
        i = exit_idx + cooldown

    return trades


def summarize(label: str, trades: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not trades:
        return {"label": label, "trades": 0}
    n = len(trades)
    rets = [t["stock_ret_pct"] for t in trades]
    n_rets = [t["nifty_ret_pct"] for t in trades]
    alphas = [t["alpha_pct"] for t in trades]
    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r <= 0]
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    pf = round(gross_win / gross_loss, 2) if gross_loss > 0 else 99.9
    beat_nifty = sum(1 for a in alphas if a > 0)

    # Sequential equity curve drawdown (equal 10% position per trade for intuition)
    eq = 100.0
    peak = 100.0
    max_dd = 0.0
    for r in rets:
        eq *= (1.0 + (r * 0.10) / 100.0)
        peak = max(peak, eq)
        dd = (eq / peak - 1.0) * 100.0
        max_dd = min(max_dd, dd)

    return {
        "label": label,
        "trades": n,
        "win_rate_pct": round(len(wins) / n * 100.0, 1),
        "avg_ret_pct": round(sum(rets) / n, 2),
        "avg_nifty_pct": round(sum(n_rets) / n, 2),
        "avg_alpha_pct": round(sum(alphas) / n, 2),
        "beat_nifty_pct": round(beat_nifty / n * 100.0, 1),
        "profit_factor": pf,
        "avg_hold_days": round(sum(t["hold_days"] for t in trades) / n, 1),
        "max_dd_10pct_alloc": round(max_dd, 2),
        "exit_breakdown": {
            k: sum(1 for t in trades if t["exit_reason"] == k)
            for k in ("TARGET_1", "RSI60_EXIT", "STOP_LOSS", "TIME_STOP")
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Walk-forward backtest vs Nifty 50")
    parser.add_argument("files", nargs="+", help="Stock history JSON files")
    parser.add_argument("--nifty", required=True, help="Nifty 50 JSON file")
    parser.add_argument("--vix", default=None, help="India VIX JSON file")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args()

    nifty_rows = load_series(Path(args.nifty))[1]
    vix_rows = load_series(Path(args.vix))[1] if args.vix else None
    stocks = [load_series(Path(p)) for p in args.files]
    stocks = [s for s in stocks if s is not None]

    tiers = [
        ("A_RAW_OVERSOLD (score>=45)", 45, False, False),
        ("B_STRICT_OVERSOLD (score>=55)", 55, False, False),
        ("C_FILTERED (score>=55+UPTREND+NON_BEAR)", 55, True, True),
    ]

    all_summaries = []
    tier_trades = {}
    for label, min_s, req_up, blk_bear in tiers:
        tr_list: List[Dict[str, Any]] = []
        for sym, rows in stocks:
            tr_list.extend(
                simulate_trades(
                    sym, rows, nifty_rows, vix_rows,
                    min_score=min_s, require_uptrend=req_up, block_bear=blk_bear,
                )
            )
        all_summaries.append(summarize(label, tr_list))
        tier_trades[label] = tr_list

    if args.json:
        print(json.dumps({"summaries": all_summaries, "trades": tier_trades}, indent=2))
        return

    print(f"Backtested {len(stocks)} stocks: {', '.join(s[0] for s in stocks)} (15 bps slippage/side, T+1 open entry)\n")
    hdr = f"{'Tier':<42} {'N':>3} {'Win%':>6} {'AvgRet':>7} {'Nifty%':>7} {'Alpha':>7} {'Beat%':>6} {'PF':>5} {'Hold':>5} {'MaxDD*':>7}"
    print(hdr)
    print("-" * len(hdr))
    for s in all_summaries:
        if s["trades"] == 0:
            print(f"{s['label']:<42}   0")
            continue
        print(
            f"{s['label']:<42} {s['trades']:>3d} {s['win_rate_pct']:>5.1f}% "
            f"{s['avg_ret_pct']:>+6.2f}% {s['avg_nifty_pct']:>+6.2f}% "
            f"{s['avg_alpha_pct']:>+6.2f}% {s['beat_nifty_pct']:>5.1f}% "
            f"{s['profit_factor']:>5.2f} {s['avg_hold_days']:>5.1f} {s['max_dd_10pct_alloc']:>6.2f}%"
        )
    print("\n*MaxDD assuming 10% capital per trade. Exit breakdown for Tier B & C:")
    for s in all_summaries[1:]:
        if s["trades"] > 0:
            print(f"  {s['label']}: {s['exit_breakdown']}")


if __name__ == "__main__":
    main()
