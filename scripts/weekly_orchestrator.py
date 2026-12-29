#!/usr/bin/env python3
"""
Unified Weekly Orchestrator: SHARED_SWITCHER + LIQUIDBEES (Zero-dependency Python 3)

Pairs both workspace skills in a single 5-slot shared portfolio:
  - Engine A: stocksntrends v1.1 (weekly descending flag breakouts + 40-WMA + strict Body&Wick)
  - Engine B: nse-stock-analyzer v2.1 (F7 oversold panic/uptrend dips + daily ATR trail)

Routing Policy (10-year 2017-2026 tested):
  - State 1 (Nifty >= 40-WMA AND VIX < 25): Run Engine A only (priority for empty slots).
  - State 2 (VIX >= 25 OR Nifty < 40-WMA):  Pause Engine A; run Engine B (with global
                                            UNSAFE_DOUBLE_TOP cross-veto from Engine A).
  - All unused slots stay parked in LIQUIDBEES (~6% APR liquid yield).

Usage:
  python3 scripts/weekly_orchestrator.py --data-dir path/to/ohlc_dir --capital 500000
  python3 scripts/weekly_orchestrator.py --data-dir path/to/ohlc_dir --open-positions RELIANCE,DLF
  python3 scripts/weekly_orchestrator.py --data-dir path/to/ohlc_dir --as-of 2020-03-27 --json
"""

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / ".agents" / "skills" / "stocksntrends" / "scripts"))
sys.path.insert(0, str(REPO_ROOT / ".agents" / "skills" / "nse-stock-analyzer" / "scripts"))

import analyzer as f7_analyzer  # noqa: E402
import snt_analyzer  # noqa: E402


def load_symbol_filter(path_str: Optional[str]) -> Optional[Set[str]]:
    if not path_str:
        return None
    p = Path(path_str)
    if not p.exists():
        print(f"WARNING: --nifty100-file not found ({p}); using full --data-dir.", file=sys.stderr)
        return None
    text = p.read_text().strip()
    if not text:
        return None
    # Support CSV with 'Symbol' column or plain newline/comma list
    if "," in text.splitlines()[0] and "symbol" in text.splitlines()[0].lower():
        rows = list(csv.DictReader(text.splitlines()))
        return {str(r.get("Symbol") or r.get("symbol") or "").strip().upper() for r in rows if (r.get("Symbol") or r.get("symbol"))}
    syms = set()
    for line in text.splitlines():
        for tok in line.replace(",", " ").split():
            if tok.strip():
                syms.add(tok.strip().upper())
    return syms or None


def main() -> None:
    parser = argparse.ArgumentParser(description="Unified Weekly Orchestrator (SHARED_SWITCHER + LIQUIDBEES)")
    parser.add_argument("--data-dir", required=True, help="Directory of daily OHLC JSON files (with NIFTY50.json & INDIAVIX.json)")
    parser.add_argument("--nifty", default=None, help="Optional override path for Nifty 50 JSON")
    parser.add_argument("--vix", default=None, help="Optional override path for India VIX JSON")
    parser.add_argument("--capital", type=float, default=500000.0, help="Total portfolio capital in INR (default 500000)")
    parser.add_argument("--max-slots", type=int, default=5, help="Max concurrent portfolio positions (default 5)")
    parser.add_argument("--open-positions", default="", help="Comma-separated currently held NSE symbols (e.g. RELIANCE,DLF)")
    parser.add_argument("--nifty100-file", default=None, help="Optional CSV/txt list restricting Engine B panic picks to Nifty 100")
    parser.add_argument("--as-of", default=None, help="Cutoff date YYYY-MM-DD (backtest/replay mode)")
    parser.add_argument("--json", action="store_true", help="Output JSON instead of formatted report")
    args = parser.parse_args()

    data_dir = Path(args.data_dir)
    if not data_dir.exists():
        print(f"ERROR: --data-dir not found: {data_dir}", file=sys.stderr)
        sys.exit(1)

    nifty_path = Path(args.nifty) if args.nifty else (data_dir / "NIFTY50.json")
    vix_path = Path(args.vix) if args.vix else (data_dir / "INDIAVIX.json")
    if not nifty_path.exists():
        print(f"ERROR: Nifty 50 JSON not found: {nifty_path}", file=sys.stderr)
        sys.exit(1)

    nifty_daily = snt_analyzer.load_daily_series(nifty_path)[1]
    vix_daily = snt_analyzer.load_daily_series(vix_path)[1] if vix_path.exists() else None
    nifty_weeks = snt_analyzer.resample_weekly(nifty_daily, as_of=args.as_of)

    if not nifty_weeks:
        print("ERROR: No Nifty 50 bars available up to --as-of.", file=sys.stderr)
        sys.exit(1)

    as_of_date = args.as_of or nifty_daily[-1]["date"]
    nifty_w_ctx = snt_analyzer.assess_nifty_weekly_regime(nifty_weeks, as_of_date)
    f7_regime = f7_analyzer.assess_regime(nifty_daily, vix_daily, as_of=as_of_date)

    vix_val = f7_regime.get("vix")
    nifty_above_40w = bool(nifty_w_ctx["nifty_above_40w"]) if nifty_w_ctx["nifty_above_40w"] is not None else True
    is_panic_or_bear = (vix_val is not None and vix_val >= 25.0) or (not nifty_above_40w)

    if is_panic_or_bear:
        state = "STATE_2_PANIC_OR_BEAR"
        active_engine = "Engine B (nse-stock-analyzer v2.1 F7)"
    else:
        state = "STATE_1_NORMAL_OR_BULL"
        active_engine = "Engine A (stocksntrends v1.1)"

    held: Set[str] = {s.strip().upper() for s in args.open_positions.split(",") if s.strip()}
    free_slots = max(0, args.max_slots - len(held))
    slot_capital = args.capital / max(args.max_slots, 1)
    n100_filter = load_symbol_filter(args.nifty100_file)

    stock_files = [
        p for p in sorted(data_dir.glob("*.json"))
        if p.stem.upper() not in ("NIFTY50", "INDIAVIX", "NIFTY_50", "INDIA_VIX")
    ]

    candidates: List[Dict[str, Any]] = []
    cross_vetoed: List[str] = []
    scanned = 0

    for fpath in stock_files:
        loaded = snt_analyzer.load_daily_series(fpath)
        if not loaded:
            continue
        sym, rows = loaded
        if sym in held:
            continue
        sub_rows = [r for r in rows if not args.as_of or r["date"] <= args.as_of]
        if len(sub_rows) < 60:
            continue
        scanned += 1

        if not is_panic_or_bear:
            # State 1: Engine A (stocksntrends v1.1)
            weeks = snt_analyzer.resample_weekly(sub_rows)
            res = snt_analyzer.analyze_weeks(
                sym,
                weeks,
                min_zz_req=2,
                negation_weeks=2,
                strict_body_wick=True,
                use_unsafe_veto=True,
                require_40wma=True,
                nifty_weeks=nifty_weeks,
                capital=args.capital,
                max_slots=args.max_slots,
                risk_pct=1.5,
            )
            if res and res["verdict"] == "BREAKOUT_CONFIRMED":
                candidates.append({
                    "engine": "A",
                    "symbol": sym,
                    "date": res["week_end_date"],
                    "close": res["close"],
                    "verdict": res["verdict"],
                    "rank_metric": res["rs_13w_vs_nifty"] if res["rs_13w_vs_nifty"] is not None else -999.0,
                    "rank_label": f"RS13W {res['rs_13w_vs_nifty']:+.1f}%" if res["rs_13w_vs_nifty"] is not None else "RS13W n/a",
                    "sl": res["atr_sl"],
                    "be_or_t1": f"BE {res['be_trigger']:.2f} (+10%)",
                    "trail_rule": res["trail_rule"],
                    "qty": res["suggested_qty"],
                    "alloc_inr": round(res["suggested_qty"] * res["close"], 0),
                })
        else:
            # State 2: Engine B (nse-stock-analyzer v2.1 F7) + global UNSAFE_DOUBLE_TOP cross-veto
            if n100_filter is not None and sym not in n100_filter:
                continue
            res_b = f7_analyzer.analyze_stock(
                sym,
                sub_rows,
                f7_regime,
                capital=args.capital,
                risk_pct=1.0,
            )
            if not res_b or res_b["verdict"] not in ("HIGH_CONVICTION", "BUY_SETUP"):
                continue

            # Global cross-veto using Engine A's Double-Top Neckline detector
            weeks = snt_analyzer.resample_weekly(sub_rows)
            res_a = snt_analyzer.analyze_weeks(
                sym, weeks, use_unsafe_veto=True, require_40wma=False
            )
            if res_a and res_a["unsafe"]:
                cross_vetoed.append(sym)
                continue

            qty_slot = int(slot_capital // max(res_b["close"], 0.01))
            qty = min(qty_slot, res_b["suggested_qty"]) if res_b["suggested_qty"] > 0 else qty_slot
            candidates.append({
                "engine": "B",
                "symbol": sym,
                "date": res_b["date"],
                "close": res_b["close"],
                "verdict": res_b["verdict"],
                "rank_metric": res_b["score"] * 100.0 + (100.0 - (res_b["rsi14"] or 50.0)),
                "rank_label": f"Score {res_b['score']} / RSI {res_b['rsi14']}",
                "sl": res_b["stop_loss"],
                "be_or_t1": f"T1 {res_b['target_1_mean']:.2f}",
                "trail_rule": "BE at +6%, trail peak - 2.0*ATR (max 60d)",
                "qty": qty,
                "alloc_inr": round(qty * res_b["close"], 0),
            })

    candidates.sort(key=lambda x: -x["rank_metric"])
    recommended = candidates[:free_slots]
    unused_slots = max(0, free_slots - len(recommended))
    liquidbees_inr = round(unused_slots * slot_capital, 0)

    payload = {
        "as_of": as_of_date,
        "state": state,
        "active_engine": active_engine,
        "nifty_close": nifty_w_ctx["nifty_close"],
        "nifty_sma40": nifty_w_ctx["nifty_sma40"],
        "nifty_above_40w": nifty_above_40w,
        "india_vix": vix_val,
        "universe_scanned": scanned,
        "nifty100_restricted": n100_filter is not None,
        "capital_inr": args.capital,
        "max_slots": args.max_slots,
        "open_positions": sorted(held),
        "free_slots": free_slots,
        "total_candidates": len(candidates),
        "cross_vetoed_unsafe": cross_vetoed,
        "recommended": recommended,
        "unused_slots_to_liquidbees": unused_slots,
        "liquidbees_alloc_inr": liquidbees_inr,
    }

    if args.json:
        print(json.dumps(payload, indent=2))
        return

    print("=" * 96)
    print(f"WEEKLY ORCHESTRATOR ({state}) | As Of: {as_of_date}")
    print(
        f"Nifty50={nifty_w_ctx['nifty_close']} (40WMA={nifty_w_ctx['nifty_sma40']}, "
        f"{'ABOVE' if nifty_above_40w else 'BELOW'}) | IndiaVIX={vix_val if vix_val is not None else 'n/a'} | "
        f"Active: {active_engine}"
    )
    print(
        f"Capital=₹{args.capital:,.0f} | MaxSlots={args.max_slots} (₹{slot_capital:,.0f}/slot) | "
        f"Open={len(held)} ({', '.join(sorted(held)) or 'none'}) | FreeSlots={free_slots}"
    )
    if is_panic_or_bear and n100_filter is None:
        print("NOTE: --nifty100-file not provided; Engine B scanned full --data-dir (prefer Nifty 100 list in live use).")
    print("=" * 96)

    print(f"\nScanned {scanned} stocks | Qualified candidates: {len(candidates)} | Cross-vetoed UNSAFE: {len(cross_vetoed)}")
    if cross_vetoed:
        print(f"  Vetoed (UNSAFE_DOUBLE_TOP): {', '.join(cross_vetoed[:15])}{' ...' if len(cross_vetoed) > 15 else ''}")

    if recommended:
        print(f"\nRECOMMENDED NEW ENTRIES (up to {free_slots} free slots; max 1 per sector):")
        hdr = f"{'Sym':<12} {'Eng':<3} {'Close':>8} {'Verdict':<19} {'Rank':<20} {'SL':>8} {'BE/T1':<18} {'Qty':>5}  Trail Rule"
        print(hdr)
        print("-" * len(hdr))
        for r in recommended:
            print(
                f"{r['symbol']:<12} {r['engine']:<3} {r['close']:>8.2f} {r['verdict']:<19} "
                f"{r['rank_label']:<20} {r['sl']:>8.2f} {r['be_or_t1']:<18} {r['qty']:>5d}  {r['trail_rule']}"
            )
    else:
        print("\nNo new entries recommended this week (either 0 free slots or 0 qualified setups).")

    print(f"\nCASH ALLOCATION -> Park {unused_slots} unused slot(s) (~₹{liquidbees_inr:,.0f}) in LIQUIDBEES / liquid fund.")
    if len(candidates) > free_slots:
        extras = ", ".join(f"{c['symbol']} ({c['rank_label']})" for c in candidates[free_slots:free_slots + 5])
        print(f"Bench / next in line: {extras}")


if __name__ == "__main__":
    main()
