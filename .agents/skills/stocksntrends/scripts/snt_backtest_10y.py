#!/usr/bin/env python3
"""
10-Year Chronological Forward Backtest for @stocksntrends Weekly Price-Action Rules
(Zero look-ahead bias, cached 247 Nifty LargeMidcap 250 dataset, 2016–2026)

Compares:
  1. Exit / Risk Modes (directly testing "Zero Stop Loss" vs disciplined stops):
       - ZERO_SL_HOLD_26W:   No stop-loss; exit at +30% target or 26-week hold
       - CHANNEL_REENTRY_SL: Exit on weekly close back below negated upper channel (or +30% / 26w)
       - WEEKLY_ATR_TRAIL:   Initial SL = Entry - 2.0*W_ATR, BE at +10%, trail peak - 2.0*W_ATR (52w max)
  2. UNSAFE Double-Top Veto A/B Test (with veto vs without veto)
  3. Sensitivity check (2-ZZ / 2-Wk vs 1-ZZ / 1-Wk)
  4. Market-Cap Bucket breakdown (Nifty 50, Nifty Next 50, Nifty 100, Midcap 150)
  5. Year-by-Year breakdown (2017–2026)
All benchmarked against exact date-matched Nifty 50 returns (15 bps slippage/side).
"""

import argparse
import bisect
import csv
import io
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

sys.path.insert(0, str(Path(__file__).parent))
from snt_analyzer import (
    analyze_weeks,
    calc_weekly_atr,
    detect_raw_pivots,
    filter_alternating_pivots,
    resample_weekly,
)

DEFAULT_DATA_DIR = Path("/Users/niyazea/.gemini/antigravity/brain/a7248dd2-16e1-448e-b74e-39c4d0865458/scratch/yf_10y")


def summarize_trades(label: str, trades: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not trades:
        return {"label": label, "trades": 0}
    n = len(trades)
    rets = [t["stock_ret_pct"] for t in trades]
    n_rets = [t["nifty_ret_pct"] for t in trades]
    alphas = [t["alpha_pct"] for t in trades]
    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r <= 0]
    gw = sum(wins)
    gl = abs(sum(losses))
    pf = round(gw / gl, 2) if gl > 0 else 99.9
    beat = sum(1 for a in alphas if a > 0)

    # Sequential equity curve assuming 10% allocation per trade (chronological by entry_date)
    ordered = sorted(trades, key=lambda x: x["entry_date"])
    eq = 100.0
    peak = 100.0
    max_dd = 0.0
    for t in ordered:
        eq *= 1.0 + (t["stock_ret_pct"] * 0.10) / 100.0
        peak = max(peak, eq)
        max_dd = min(max_dd, (eq / peak - 1.0) * 100.0)

    exits: Dict[str, int] = {}
    for t in trades:
        exits[t["exit_reason"]] = exits.get(t["exit_reason"], 0) + 1

    return {
        "label": label,
        "trades": n,
        "win_rate_pct": round(len(wins) / n * 100.0, 1),
        "avg_ret_pct": round(sum(rets) / n, 2),
        "avg_nifty_pct": round(sum(n_rets) / n, 2),
        "avg_alpha_pct": round(sum(alphas) / n, 2),
        "beat_nifty_pct": round(beat / n * 100.0, 1),
        "profit_factor": pf,
        "avg_hold_wks": round(sum(t["hold_wks"] for t in trades) / n, 1),
        "worst_trade_pct": round(min(rets), 2),
        "best_trade_pct": round(max(rets), 2),
        "max_dd_10pct": round(max_dd, 2),
        "exits": exits,
    }


def fetch_bucket_symbols(url: str) -> set:
    try:
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
        if r.status_code == 200:
            return {row["Symbol"].strip().upper() for row in csv.DictReader(io.StringIO(r.text))}
    except Exception:
        pass
    return set()


def main() -> None:
    parser = argparse.ArgumentParser(description="10Y walk-forward backtest for stocksntrends skill")
    parser.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR), help="Directory of cached 10Y JSONs")
    parser.add_argument("--out-json", default="", help="Optional path to save full JSON summary")
    args = parser.parse_args()

    t0 = time.time()
    data_dir = Path(args.data_dir)
    if not data_dir.exists():
        print(f"ERROR: data directory not found: {data_dir}", file=sys.stderr)
        sys.exit(1)

    nifty_daily = json.loads((data_dir / "NIFTY50.json").read_text())
    nifty_dates = [r["date"] for r in nifty_daily]
    nifty_map = {r["date"]: float(r["close"]) for r in nifty_daily}

    def nearest_nifty(dt: str) -> Optional[float]:
        if dt in nifty_map:
            return nifty_map[dt]
        idx = bisect.bisect_right(nifty_dates, dt) - 1
        return nifty_map[nifty_dates[idx]] if idx >= 0 else None

    print("Loading & resampling daily OHLC to weekly bars + precomputing causal pivots...")
    universe: Dict[str, Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]] = {}
    for p in sorted(data_dir.glob("*.json")):
        if p.stem in ("NIFTY50", "INDIAVIX"):
            continue
        rows = json.loads(p.read_text())
        if isinstance(rows, dict):
            rows = rows.get("data", [])
        if len(rows) < 260:
            continue
        weeks = resample_weekly(rows)
        if len(weeks) < 52:
            continue
        # Detect all raw pivots once; at week t, we strictly filter to idx <= t - 2 (ZERO look-ahead!)
        raw = detect_raw_pivots(weeks, left=2, right=2, max_idx=len(weeks) - 1)
        universe[p.stem] = (weeks, raw)

    print(f"Loaded {len(universe)} valid stocks (>=52 weekly bars) in {time.time()-t0:.1f}s\n")

    def run_sim(
        exit_mode: str = "WEEKLY_ATR_TRAIL",
        use_unsafe_veto: bool = True,
        min_zz: int = 2,
        negation_weeks: int = 2,
        strict_body_wick: bool = False,
        slippage_bps: float = 15.0,
        cooldown_wks: int = 4,
    ) -> List[Dict[str, Any]]:
        slip = slippage_bps / 10000.0
        trades: List[Dict[str, Any]] = []

        for sym, (weeks, raw_all) in universe.items():
            n = len(weeks)
            t = 30
            while t < n - 2:
                # Strictly causal slice: pivot at idx p is only known once t >= p + 2
                visible_raw = [pv for pv in raw_all if pv["idx"] <= t - 2]
                if len(visible_raw) < 3:
                    t += 1
                    continue
                pivots = filter_alternating_pivots(visible_raw, min_swing_pct=5.0)
                res = analyze_weeks(
                    sym,
                    weeks,
                    t=t,
                    min_zz_req=min_zz,
                    negation_weeks=negation_weeks,
                    strict_body_wick=strict_body_wick,
                    use_unsafe_veto=use_unsafe_veto,
                    pivots_precomputed=pivots,
                )
                if not res or res["verdict"] != "BREAKOUT_CONFIRMED":
                    t += 1
                    continue

                ep = weeks[t + 1]["open"] * (1.0 + slip)
                ed = weeks[t + 1]["week_start_date"]
                if ep <= 0:
                    t += 1
                    continue

                neg_upper = res["upper_ch_wick"]
                w_atr = calc_weekly_atr(weeks, t, period=14)

                if exit_mode == "ZERO_SL_HOLD_26W":
                    max_hold = 26
                    last_j = min(t + 1 + max_hold, n - 1)
                    ex_idx = last_j
                    ex_px = weeks[last_j]["close"] * (1.0 - slip)
                    reason = "TIME_26W"
                    tgt = ep * 1.30
                    for j in range(t + 2, last_j + 1):
                        if weeks[j]["high"] >= tgt:
                            ex_idx = j
                            ex_px = tgt * (1.0 - slip)
                            reason = "TARGET_30%"
                            break
                elif exit_mode == "CHANNEL_REENTRY_SL":
                    max_hold = 26
                    last_j = min(t + 1 + max_hold, n - 1)
                    ex_idx = last_j
                    ex_px = weeks[last_j]["close"] * (1.0 - slip)
                    reason = "TIME_26W"
                    tgt = ep * 1.30
                    for j in range(t + 2, last_j + 1):
                        if weeks[j]["close"] < neg_upper:
                            ex_idx = j
                            ex_px = weeks[j]["close"] * (1.0 - slip)
                            reason = "CH_REENTRY_SL"
                            break
                        if weeks[j]["high"] >= tgt:
                            ex_idx = j
                            ex_px = tgt * (1.0 - slip)
                            reason = "TARGET_30%"
                            break
                else:  # WEEKLY_ATR_TRAIL
                    max_hold = 52
                    last_j = min(t + 1 + max_hold, n - 1)
                    ex_idx = last_j
                    ex_px = weeks[last_j]["close"] * (1.0 - slip)
                    reason = "TIME_52W"
                    sl = ep - 2.0 * w_atr
                    peak = weeks[t + 1]["high"]
                    armed = False
                    for j in range(t + 2, last_j + 1):
                        if weeks[j]["low"] <= sl:
                            ex_idx = j
                            ex_px = sl * (1.0 - slip)
                            reason = "TRAIL_STOP" if armed else "STOP_LOSS"
                            break
                        if weeks[j]["high"] > peak:
                            peak = weeks[j]["high"]
                        if not armed and peak >= ep * 1.10:
                            armed = True
                            sl = max(sl, ep * 1.003)
                        if armed:
                            cur_atr = calc_weekly_atr(weeks, j, period=14)
                            sl = max(sl, peak - 2.0 * cur_atr)

                xd = weeks[ex_idx]["week_end_date"]
                sr = (ex_px / ep - 1.0) * 100.0
                n1, n2 = nearest_nifty(ed), nearest_nifty(xd)
                nr = ((n2 / n1 - 1.0) * 100.0) if (n1 and n2) else 0.0
                trades.append({
                    "symbol": sym,
                    "year": ed[:4],
                    "entry_date": ed,
                    "exit_date": xd,
                    "hold_wks": ex_idx - (t + 1),
                    "exit_reason": reason,
                    "stock_ret_pct": round(sr, 2),
                    "nifty_ret_pct": round(nr, 2),
                    "alpha_pct": round(sr - nr, 2),
                    "unsafe_flag": res["unsafe"],
                    "channel_sensitive": res["channel_sensitive"],
                })
                t = ex_idx + cooldown_wks

        return trades

    t_bt = time.time()
    configs = [
        ("1. ZERO_SL_HOLD_26W (2ZZ,2Wk,+Veto)",     dict(exit_mode="ZERO_SL_HOLD_26W",   use_unsafe_veto=True,  min_zz=2, negation_weeks=2)),
        ("2. CH_REENTRY_SL (2ZZ,2Wk,+Veto)",        dict(exit_mode="CHANNEL_REENTRY_SL", use_unsafe_veto=True,  min_zz=2, negation_weeks=2)),
        ("3. WEEKLY_ATR_TRAIL (2ZZ,2Wk,+Veto)",     dict(exit_mode="WEEKLY_ATR_TRAIL",   use_unsafe_veto=True,  min_zz=2, negation_weeks=2)),
        ("4. NO_VETO_CONTROL (ATR_TRAIL,2ZZ,2Wk)",  dict(exit_mode="WEEKLY_ATR_TRAIL",   use_unsafe_veto=False, min_zz=2, negation_weeks=2)),
        ("5. STRICT_BODY+WICK (ATR_TRAIL,2ZZ,2Wk)", dict(exit_mode="WEEKLY_ATR_TRAIL",   use_unsafe_veto=True,  min_zz=2, negation_weeks=2, strict_body_wick=True)),
        ("6. SENS_1ZZ_1WK (ATR_TRAIL,+Veto)",       dict(exit_mode="WEEKLY_ATR_TRAIL",   use_unsafe_veto=True,  min_zz=1, negation_weeks=1)),
        ("7. SENS_2ZZ_1WK (ATR_TRAIL,+Veto)",       dict(exit_mode="WEEKLY_ATR_TRAIL",   use_unsafe_veto=True,  min_zz=2, negation_weeks=1)),
    ]

    hdr = f"{'Config':<42} {'N':>4} {'Win%':>6} {'AvgRet':>7} {'Nifty%':>7} {'Alpha':>7} {'Beat%':>6} {'PF':>5} {'Wk':>4} {'Worst':>7} {'MaxDD*':>7}"
    print("=== 10-YEAR EXIT MODE, VETO A/B & SENSITIVITY COMPARISON ===")
    print(hdr)
    print("-" * len(hdr))
    summaries = {}
    main_trades: List[Dict[str, Any]] = []
    for label, kw in configs:
        tr = run_sim(**kw)
        s = summarize_trades(label, tr)
        summaries[label] = s
        if label.startswith("3. WEEKLY_ATR_TRAIL"):
            main_trades = tr
        if s["trades"] == 0:
            print(f"{label:<42}    0")
            continue
        print(
            f"{label:<42} {s['trades']:>4d} {s['win_rate_pct']:>5.1f}% "
            f"{s['avg_ret_pct']:>+6.2f}% {s['avg_nifty_pct']:>+6.2f}% "
            f"{s['avg_alpha_pct']:>+6.2f}% {s['beat_nifty_pct']:>5.1f}% "
            f"{s['profit_factor']:>5.2f} {s['avg_hold_wks']:>4.1f} "
            f"{s['worst_trade_pct']:>+6.1f}% {s['max_dd_10pct']:>6.2f}%"
        )

    print(f"\nCompleted in {time.time()-t_bt:.1f}s")
    print("\nExits for #1 (ZERO_SL):", summaries["1. ZERO_SL_HOLD_26W (2ZZ,2Wk,+Veto)"].get("exits"))
    print("Exits for #2 (CH_REENTRY):", summaries["2. CH_REENTRY_SL (2ZZ,2Wk,+Veto)"].get("exits"))
    print("Exits for #3 (ATR_TRAIL):", summaries["3. WEEKLY_ATR_TRAIL (2ZZ,2Wk,+Veto)"].get("exits"))

    # Also test market-cap buckets for the main #3 trades
    n50 = fetch_bucket_symbols("https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv")
    n100 = fetch_bucket_symbols("https://www.niftyindices.com/IndexConstituent/ind_nifty100list.csv")
    m150 = fetch_bucket_symbols("https://www.niftyindices.com/IndexConstituent/ind_niftymidcap150list.csv")
    nn50 = n100 - n50

    bucket_summaries = {}
    if n100:
        print("\n=== MARKET-CAP BUCKETS (#3 WEEKLY_ATR_TRAIL, 2ZZ, 2Wk, +Veto) ===")
        print(f"{'Bucket':<20} {'N':>4} {'Win%':>6} {'AvgRet':>7} {'Nifty%':>7} {'Alpha':>7} {'PF':>5} {'MaxDD*':>7}")
        for blbl, bsyms in [("Nifty 50", n50), ("Nifty Next 50", nn50), ("Nifty 100", n100), ("Midcap 150", m150)]:
            sub = [x for x in main_trades if x["symbol"] in bsyms]
            bs = summarize_trades(blbl, sub)
            bucket_summaries[blbl] = bs
            if bs["trades"] == 0:
                print(f"{blbl:<20}    0")
            else:
                print(
                    f"{blbl:<20} {bs['trades']:>4d} {bs['win_rate_pct']:>5.1f}% "
                    f"{bs['avg_ret_pct']:>+6.2f}% {bs['avg_nifty_pct']:>+6.2f}% "
                    f"{bs['avg_alpha_pct']:>+6.2f}% {bs['profit_factor']:>5.2f} {bs['max_dd_10pct']:>6.2f}%"
                )

    print("\n=== YEAR-BY-YEAR (#3 WEEKLY_ATR_TRAIL, 2ZZ, 2Wk, +Veto) ===")
    yr_summaries = {}
    print(f"{'Year':<6} {'N':>4} {'Win%':>6} {'AvgRet':>7} {'Nifty%':>7} {'Alpha':>7} {'PF':>5}")
    for yr in sorted(set(x["year"] for x in main_trades)):
        sub = [x for x in main_trades if x["year"] == yr]
        ys = summarize_trades(yr, sub)
        yr_summaries[yr] = ys
        print(
            f"{yr:<6} {ys['trades']:>4d} {ys['win_rate_pct']:>5.1f}% "
            f"{ys['avg_ret_pct']:>+6.2f}% {ys['avg_nifty_pct']:>+6.2f}% "
            f"{ys['avg_alpha_pct']:>+6.2f}% {ys['profit_factor']:>5.2f}"
        )

    if args.out_json:
        Path(args.out_json).write_text(
            json.dumps(
                {
                    "stocks_tested": len(universe),
                    "configs": summaries,
                    "buckets": bucket_summaries,
                    "year_by_year": yr_summaries,
                    "main_trades_sample": main_trades[:20],
                },
                indent=2,
            )
        )
        print(f"\nSaved JSON summary to {args.out_json}")


if __name__ == "__main__":
    main()
