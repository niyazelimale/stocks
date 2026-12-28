#!/usr/bin/env python3
"""
10-Year Chronological Forward Backtest — NSE Stock Analyzer v2.2 (Zero-dependency Python 3)

Fetches split/bonus/dividend-adjusted daily OHLC from Yahoo Finance (.NS) with
2015-11-01 warmup (IST timestamps) so the full 2017-2026 window has 200-DMA history,
and official NSE index constituent CSVs (Nifty 50, Nifty Next 50, LargeMidcap 250).

Produces 4 reproducible tables (default friction: 30 bps/side = 60 bps round-trip):
  1. Strategy Evolution on LargeMidcap 250 (2017-2026)
  2. Market-Cap Buckets under STRICT F7 Trailing Stop (2017-2026)
  3. Realistic 5-Slot / 1-Per-Sector Portfolio Simulation on Nifty 100 vs Nifty 50 B&H
  4. Chronological Stability (2017-2022 vs 2023-2026) & Year-by-Year Breakdown

Usage:
  python3 backtest_10y.py
  python3 backtest_10y.py --out-json /tmp/backtest_10y_v22.json --slippage-bps 30
"""

import argparse
import csv
import datetime as dtmod
import io
import json
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from zoneinfo import ZoneInfo

    IST = ZoneInfo("Asia/Kolkata")
except Exception:
    IST = dtmod.timezone(dtmod.timedelta(hours=5, minutes=30))

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backtest import (
    build_regime_series,
    compute_curve_stats,
    precompute_indicators,
    simulate_portfolio,
    simulate_symbol_trades,
    summarize,
)

HEADERS = {"User-Agent": "Mozilla/5.0"}
CSV_URLS = {
    "NIFTY_50": "https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv",
    "NIFTY_NEXT_50": "https://www.niftyindices.com/IndexConstituent/ind_niftynext50list.csv",
    "LARGEMIDCAP_250": "https://www.niftyindices.com/IndexConstituent/ind_niftylargemidcap250list.csv",
}


def _http_get_text(url: str, timeout: int = 20, retries: int = 3) -> Optional[str]:
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status == 200:
                    return resp.read().decode("utf-8-sig", errors="replace")
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return ""
            time.sleep(0.6 * (attempt + 1))
        except Exception:
            time.sleep(0.6 * (attempt + 1))
    return None


def fetch_constituents(key: str, url: str, cache_dir: Path) -> List[Dict[str, str]]:
    cp = cache_dir / f"csv_{key}.csv"
    text: Optional[str] = None
    if cp.exists() and cp.stat().st_size > 0:
        text = cp.read_text(encoding="utf-8-sig")
    else:
        text = _http_get_text(url)
        if text:
            cp.write_text(text, encoding="utf-8")
    if not text:
        return []
    out: List[Dict[str, str]] = []
    for row in csv.DictReader(io.StringIO(text)):
        series = (row.get("Series") or "EQ").strip().upper()
        sym = (row.get("Symbol") or "").strip().upper()
        if not sym or series != "EQ":
            continue
        out.append({
            "symbol": sym,
            "industry": (row.get("Industry") or "UNKNOWN").strip(),
            "company": (row.get("Company Name") or sym).strip(),
        })
    return out


def fetch_yf_history(
    yf_symbol: str,
    cache_key: str,
    cache_dir: Path,
    period1: int,
    period2: int,
) -> Tuple[str, List[Dict[str, Any]]]:
    cp = cache_dir / f"{cache_key}.json"
    if cp.exists():
        try:
            payload = json.loads(cp.read_text(encoding="utf-8"))
            if isinstance(payload, dict) and isinstance(payload.get("data"), list):
                return cache_key, payload["data"]
            if isinstance(payload, list):
                return cache_key, payload
        except json.JSONDecodeError:
            pass

    quoted = urllib.parse.quote(yf_symbol, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quoted}?period1={period1}&period2={period2}&interval=1d"
    raw = _http_get_text(url)
    if raw is None:
        return cache_key, []
    if raw == "":
        cp.write_text(json.dumps({"symbol": cache_key, "data": []}), encoding="utf-8")
        return cache_key, []

    try:
        parsed = json.loads(raw)
        result_list = parsed.get("chart", {}).get("result") or []
        if not result_list:
            return cache_key, []
        res = result_list[0]
        ts = res.get("timestamp") or []
        q = res["indicators"]["quote"][0]
        adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose") or q["close"]
    except (KeyError, IndexError, TypeError, json.JSONDecodeError):
        return cache_key, []

    dedup: Dict[str, Dict[str, Any]] = {}
    for t, o, h, l, c, ac, v in zip(ts, q["open"], q["high"], q["low"], q["close"], adj, q["volume"]):
        if o is None or h is None or l is None or c is None or ac is None:
            continue
        if o <= 0 or h <= 0 or l <= 0 or c <= 0 or ac <= 0:
            continue
        ratio = ac / c
        d_str = dtmod.datetime.fromtimestamp(t, IST).strftime("%Y-%m-%d")
        dedup[d_str] = {
            "date": d_str,
            "open": round(o * ratio, 4),
            "high": round(h * ratio, 4),
            "low": round(l * ratio, 4),
            "close": round(ac, 4),
            "volume": int(v or 0),
        }

    rows = [dedup[d] for d in sorted(dedup)]
    cp.write_text(json.dumps({"symbol": cache_key, "data": rows}), encoding="utf-8")
    return cache_key, rows


def _prev_day(iso_date: str) -> str:
    return (dtmod.date.fromisoformat(iso_date) - dtmod.timedelta(days=1)).isoformat()


def _trade_year_stats(trades: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    by_yr: Dict[str, Dict[str, Any]] = {}
    for yr in sorted({t["year"] for t in trades}):
        sub = [t for t in trades if t["year"] == yr]
        gw = sum(t["stock_ret_pct"] for t in sub if t["stock_ret_pct"] > 0)
        gl = abs(sum(t["stock_ret_pct"] for t in sub if t["stock_ret_pct"] <= 0))
        pf = round(gw / gl, 2) if gl > 0 else 99.9
        by_yr[yr] = {
            "trades": len(sub),
            "win_rate_pct": round(sum(1 for t in sub if t["stock_ret_pct"] > 0) / len(sub) * 100.0, 1),
            "avg_ret_pct": round(sum(t["stock_ret_pct"] for t in sub) / len(sub), 2),
            "avg_nifty_pct": round(sum(t["nifty_ret_pct"] for t in sub) / len(sub), 2),
            "avg_alpha_pct": round(sum(t["alpha_pct"] for t in sub) / len(sub), 2),
            "profit_factor": pf,
        }
    return by_yr


def _print_trade_table(title: str, rows: List[Tuple[str, Dict[str, Any], Optional[float]]]) -> None:
    print(f"\n=== {title} ===")
    hdr = f"{'Strategy / Bucket':<28} {'N':>5} {'/Yr':>5} {'Win%':>6} {'AvgRet':>7} {'Nifty%':>7} {'Alpha':>7} {'Beat%':>6} {'PF':>5} {'Hold':>5} {'SeqDD*':>7}"
    print(hdr)
    print("-" * len(hdr))
    for label, s, years in rows:
        if s["trades"] == 0:
            print(f"{label:<28}     0")
            continue
        per_yr = f"{s['trades'] / years:>5.0f}" if years and years > 0 else "  N/A"
        print(
            f"{label:<28} {s['trades']:>5d} {per_yr} {s['win_rate_pct']:>5.1f}% "
            f"{s['avg_ret_pct']:>+6.2f}% {s['avg_nifty_pct']:>+6.2f}% "
            f"{s['avg_alpha_pct']:>+6.2f}% {s['beat_nifty_pct']:>5.1f}% "
            f"{s['profit_factor']:>5.2f} {s['avg_hold_days']:>5.1f} {s['seq_dd_10pct_alloc']:>6.2f}%"
        )
    print("*SeqDD: chronological exit-sorted proxy assuming equal 10% per trade.")


def _print_portfolio_table(title: str, items: List[Dict[str, Any]]) -> None:
    print(f"\n=== {title} ===")
    hdr = (
        f"{'Portfolio / Benchmark':<32} {'Final(INR)':>11} {'Total%':>8} {'CAGR%':>7} "
        f"{'MaxDD%':>8} {'Sharpe':>6} {'Calmar':>6} {'Trades':>6} {'Win%':>6} {'PF':>5} {'Depl%':>6} {'SkipS':>5}"
    )
    print(hdr)
    print("-" * len(hdr))
    for it in items:
        trades_str = f"{it['executed_trades']:>6d}" if "executed_trades" in it else "   B&H"
        win_str = f"{it['win_rate_pct']:>5.1f}%" if "win_rate_pct" in it else "   N/A"
        pf_str = f"{it['profit_factor']:>5.2f}" if "profit_factor" in it else "  N/A"
        depl_str = f"{it['avg_deployed_pct']:>5.1f}%" if "avg_deployed_pct" in it else "100.0%"
        skip_str = f"{it['skipped_slot_cap']:>5d}" if "skipped_slot_cap" in it else "  N/A"
        print(
            f"{it['label']:<32} {it['final_equity']:>11,.0f} {it['total_return_pct']:>+7.2f}% "
            f"{it['cagr_pct']:>+6.2f}% {it['max_dd_pct']:>7.2f}% {it['sharpe']:>6.2f} "
            f"{it['calmar']:>6.2f} {trades_str} {win_str} {pf_str} {depl_str} {skip_str}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="10-year reproducible backtest for NSE Stock Analyzer v2.2")
    parser.add_argument(
        "--cache-dir",
        default=str(Path(tempfile.gettempdir()) / "nse_stock_analyzer_yf_cache"),
        help="Directory for cached Yahoo Finance JSON and NSE CSV files",
    )
    parser.add_argument("--out-json", default=None, help="Optional path to write structured JSON results")
    parser.add_argument("--slippage-bps", type=float, default=30.0, help="One-way costs+slippage in bps (default 30)")
    parser.add_argument("--start-date", default="2017-01-01", help="Backtest start date YYYY-MM-DD")
    parser.add_argument("--split-date", default="2023-01-01", help="Stability split date YYYY-MM-DD")
    parser.add_argument("--capital", type=float, default=500000.0, help="Initial portfolio capital in INR")
    parser.add_argument("--workers", type=int, default=10, help="Parallel download workers (default 10)")
    args = parser.parse_args()

    cache_dir = Path(args.cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    period1 = int(dtmod.datetime(2015, 11, 1, tzinfo=IST).timestamp())
    period2 = int(dtmod.datetime.now(IST).timestamp())
    t0 = time.time()

    print(f"Cache dir: {cache_dir}")
    print("Fetching ^NSEI and ^INDIAVIX (2015-11 warmup -> latest, IST)...")
    _, nifty_rows = fetch_yf_history("^NSEI", "NIFTY50", cache_dir, period1, period2)
    _, vix_rows = fetch_yf_history("^INDIAVIX", "INDIAVIX", cache_dir, period1, period2)

    if len(nifty_rows) < 250:
        print(f"Error: failed to fetch sufficient ^NSEI history ({len(nifty_rows)} bars).", file=sys.stderr)
        sys.exit(1)
    if len(vix_rows) < 250:
        print(f"Error: failed to fetch sufficient ^INDIAVIX history ({len(vix_rows)} bars).", file=sys.stderr)
        sys.exit(1)

    print(f"  NIFTY50:  {len(nifty_rows)} bars ({nifty_rows[0]['date']} -> {nifty_rows[-1]['date']})")
    print(f"  INDIAVIX: {len(vix_rows)} bars ({vix_rows[0]['date']} -> {vix_rows[-1]['date']})")

    regime_info = build_regime_series(nifty_rows, vix_rows, vix_panic_threshold=25.0)
    end_date = nifty_rows[-1]["date"]
    active_dates = [d for d in regime_info["nifty_dates"] if args.start_date <= d <= end_date]
    if len(active_dates) < 250:
        print(f"Error: insufficient active window dates ({len(active_dates)}).", file=sys.stderr)
        sys.exit(1)
    window_years = (dtmod.date.fromisoformat(active_dates[-1]) - dtmod.date.fromisoformat(active_dates[0])).days / 365.25
    split_prev = _prev_day(args.split_date)
    p1_years = max((dtmod.date.fromisoformat(split_prev) - dtmod.date.fromisoformat(active_dates[0])).days / 365.25, 0.1)
    p2_years = max((dtmod.date.fromisoformat(active_dates[-1]) - dtmod.date.fromisoformat(args.split_date)).days / 365.25, 0.1)

    print("Fetching official NSE constituent CSVs...")
    c_n50 = fetch_constituents("NIFTY_50", CSV_URLS["NIFTY_50"], cache_dir)
    c_nx50 = fetch_constituents("NIFTY_NEXT_50", CSV_URLS["NIFTY_NEXT_50"], cache_dir)
    c_lm250 = fetch_constituents("LARGEMIDCAP_250", CSV_URLS["LARGEMIDCAP_250"], cache_dir)
    if not c_n50 or not c_nx50 or not c_lm250:
        print("Error: failed to fetch NSE constituent CSV lists.", file=sys.stderr)
        sys.exit(1)

    n50_syms = {x["symbol"] for x in c_n50}
    nx50_syms = {x["symbol"] for x in c_nx50}
    n100_syms = n50_syms | nx50_syms
    lm250_syms = {x["symbol"] for x in c_lm250}
    mid150_syms = lm250_syms - n100_syms
    all_syms = sorted(lm250_syms | n100_syms)

    sector_map: Dict[str, str] = {}
    for lst in (c_lm250, c_nx50, c_n50):
        for item in lst:
            sector_map[item["symbol"]] = item["industry"]

    print(
        f"Constituents (EQ): Nifty 50={len(n50_syms)}, Next 50={len(nx50_syms)}, "
        f"Nifty 100={len(n100_syms)}, Midcap 150={len(mid150_syms)}, Total={len(all_syms)}"
    )

    universe: Dict[str, Dict[str, Any]] = {}
    done = 0
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(fetch_yf_history, f"{sym}.NS", sym, cache_dir, period1, period2) for sym in all_syms]
        for fut in as_completed(futs):
            sym, rows = fut.result()
            done += 1
            if len(rows) >= 260:
                universe[sym] = precompute_indicators(rows)
            if done % 50 == 0 or done == len(all_syms):
                print(f"  Fetched {done}/{len(all_syms)} ({len(universe)} valid >=260 bars) in {time.time() - t0:.1f}s")

    n50_loaded = {s: universe[s] for s in sorted(n50_syms) if s in universe}
    nx50_loaded = {s: universe[s] for s in sorted(nx50_syms) if s in universe}
    n100_loaded = {s: universe[s] for s in sorted(n100_syms) if s in universe}
    mid150_loaded = {s: universe[s] for s in sorted(mid150_syms) if s in universe}
    lm250_loaded = {s: universe[s] for s in sorted(lm250_syms) if s in universe}

    print(
        f"\nLoaded: Nifty 50={len(n50_loaded)}/{len(n50_syms)}, "
        f"Next 50={len(nx50_loaded)}/{len(nx50_syms)}, "
        f"Midcap 150={len(mid150_loaded)}/{len(mid150_syms)}, "
        f"LM250={len(lm250_loaded)}/{len(lm250_syms)}"
    )
    print(f"Active window: {active_dates[0]} -> {active_dates[-1]} ({window_years:.2f} yrs) | Friction: {args.slippage_bps:.0f} bps/side")

    def run_bucket(
        sub_uni: Dict[str, Dict[str, Any]],
        label: str,
        mode: str,
        exit_mode: str,
        slip_bps: float,
        s_dt: str,
        e_dt: str,
    ) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        tr_all: List[Dict[str, Any]] = []
        for sym, ind in sub_uni.items():
            tr_all.extend(
                simulate_symbol_trades(
                    sym, ind, regime_info,
                    mode=mode, exit_mode=exit_mode, slippage_bps=slip_bps,
                    start_date=s_dt, end_date=e_dt,
                )
            )
        return summarize(label, tr_all), tr_all

    # Table 1: Strategy Evolution on LargeMidcap 250
    t1_specs = [
        ("V1_ALL_FIXED", "V1_UNFILTERED", "FIXED"),
        ("V2_PANIC22_OR_UP_TRAILING", "V2_PANIC22_OR_UP", "TRAILING"),
        ("V2_2_STRICT_F7_FIXED", "V2_2_STRICT_F7", "FIXED"),
        ("V2_2_STRICT_F7_TRAILING", "V2_2_STRICT_F7", "TRAILING"),
    ]
    t1_rows = []
    t1_json = {}
    for label, mode, ex_m in t1_specs:
        s, _ = run_bucket(lm250_loaded, label, mode, ex_m, args.slippage_bps, active_dates[0], active_dates[-1])
        t1_rows.append((label, s, window_years))
        t1_json[label] = s
    _print_trade_table(
        f"TABLE 1: Strategy Evolution (LargeMidcap 250, {active_dates[0][:4]}-{active_dates[-1][:4]}, {args.slippage_bps:.0f} bps/side)",
        t1_rows,
    )

    # Table 2: Market-Cap Buckets (V2_2_STRICT_F7_TRAILING)
    t2_specs = [
        ("Nifty Next 50", nx50_loaded),
        ("Nifty 50", n50_loaded),
        ("Nifty 100 (Combined)", n100_loaded),
        ("Midcap 150", mid150_loaded),
    ]
    t2_rows = []
    t2_json = {}
    n100_trades: List[Dict[str, Any]] = []
    for label, sub_uni in t2_specs:
        s, tr = run_bucket(
            sub_uni, label, "V2_2_STRICT_F7", "TRAILING", args.slippage_bps, active_dates[0], active_dates[-1]
        )
        t2_rows.append((label, s, window_years))
        t2_json[label] = s
        if label == "Nifty 100 (Combined)":
            n100_trades = tr
    _print_trade_table(
        f"TABLE 2: Market-Cap Buckets (STRICT F7 + Trailing Stop, {args.slippage_bps:.0f} bps/side)",
        t2_rows,
    )

    # Table 3: Realistic 5-Slot / 1-Per-Sector Portfolio Simulation (Nifty 100)
    port_cash_30 = simulate_portfolio(
        n100_loaded, sector_map, regime_info,
        mode="V2_2_STRICT_F7", exit_mode="TRAILING",
        initial_capital=args.capital, max_slots=5, max_per_sector=1,
        risk_pct=1.0, max_alloc_pct=20.0, slippage_bps=args.slippage_bps,
        idle_annual_rate=0.0, start_date=active_dates[0], end_date=active_dates[-1],
        label=f"N100 5-Slot Cash 0% ({args.slippage_bps:.0f}bps)",
    )
    port_liq_30 = simulate_portfolio(
        n100_loaded, sector_map, regime_info,
        mode="V2_2_STRICT_F7", exit_mode="TRAILING",
        initial_capital=args.capital, max_slots=5, max_per_sector=1,
        risk_pct=1.0, max_alloc_pct=20.0, slippage_bps=args.slippage_bps,
        idle_annual_rate=0.06, start_date=active_dates[0], end_date=active_dates[-1],
        label=f"N100 5-Slot Liq 6% ({args.slippage_bps:.0f}bps)",
    )
    port_cash_15 = simulate_portfolio(
        n100_loaded, sector_map, regime_info,
        mode="V2_2_STRICT_F7", exit_mode="TRAILING",
        initial_capital=args.capital, max_slots=5, max_per_sector=1,
        risk_pct=1.0, max_alloc_pct=20.0, slippage_bps=15.0,
        idle_annual_rate=0.0, start_date=active_dates[0], end_date=active_dates[-1],
        label="N100 5-Slot Cash 0% (15bps)",
    )
    nifty_closes_active = [regime_info["nifty_close_map"][d] for d in active_dates]
    nifty_stats = compute_curve_stats(active_dates, nifty_closes_active)
    nifty_bench = {
        "label": "Nifty 50 B&H (^NSEI price)",
        "final_equity": round(args.capital * (1.0 + nifty_stats["total_return_pct"] / 100.0), 2),
        **nifty_stats,
    }
    _print_portfolio_table(
        f"TABLE 3: 5-Slot / 1-Per-Sector Portfolio (Nifty 100, INR {args.capital:,.0f}, Rf=0% Sharpe)",
        [port_cash_30, port_liq_30, port_cash_15, nifty_bench],
    )
    print(
        f"  Avg slots used (Cash {args.slippage_bps:.0f}bps): {port_cash_30['avg_slots_used']:.2f} / 5 | "
        f"Skipped (sector cap): {port_cash_30['skipped_sector_cap']} | "
        f"Skipped (slot cap): {port_cash_30['skipped_slot_cap']}"
    )

    # Table 4: Chronological Stability (2017-2022 vs 2023-2026) & Year-by-Year
    s_early, _ = run_bucket(
        n100_loaded, f"N100 F7 ({active_dates[0][:4]}-{split_prev[:4]})",
        "V2_2_STRICT_F7", "TRAILING", args.slippage_bps, active_dates[0], split_prev,
    )
    s_late, _ = run_bucket(
        n100_loaded, f"N100 F7 ({args.split_date[:4]}-{active_dates[-1][:4]})",
        "V2_2_STRICT_F7", "TRAILING", args.slippage_bps, args.split_date, active_dates[-1],
    )
    _print_trade_table(
        "TABLE 4A: Chronological Stability (Nifty 100 STRICT F7 Trailing, Trade-Level)",
        [(s_early["label"], s_early, p1_years), (s_late["label"], s_late, p2_years)],
    )

    p_early = simulate_portfolio(
        n100_loaded, sector_map, regime_info,
        mode="V2_2_STRICT_F7", exit_mode="TRAILING",
        initial_capital=args.capital, max_slots=5, max_per_sector=1,
        risk_pct=1.0, max_alloc_pct=20.0, slippage_bps=args.slippage_bps,
        idle_annual_rate=0.0, start_date=active_dates[0], end_date=split_prev,
        label=f"5-Slot Cash ({active_dates[0][:4]}-{split_prev[:4]})",
    )
    p_late = simulate_portfolio(
        n100_loaded, sector_map, regime_info,
        mode="V2_2_STRICT_F7", exit_mode="TRAILING",
        initial_capital=args.capital, max_slots=5, max_per_sector=1,
        risk_pct=1.0, max_alloc_pct=20.0, slippage_bps=args.slippage_bps,
        idle_annual_rate=0.0, start_date=args.split_date, end_date=active_dates[-1],
        label=f"5-Slot Cash ({args.split_date[:4]}-{active_dates[-1][:4]})",
    )
    d_early = [d for d in active_dates if d <= split_prev]
    d_late = [d for d in active_dates if d >= args.split_date]
    n_early_s = compute_curve_stats(d_early, [regime_info["nifty_close_map"][d] for d in d_early])
    n_late_s = compute_curve_stats(d_late, [regime_info["nifty_close_map"][d] for d in d_late])
    _print_portfolio_table(
        "TABLE 4B: Chronological Stability (5-Slot Cash 0% vs Nifty 50 B&H)",
        [
            p_early,
            {"label": f"Nifty 50 ({active_dates[0][:4]}-{split_prev[:4]})", "final_equity": round(args.capital * (1.0 + n_early_s["total_return_pct"] / 100.0), 2), **n_early_s},
            p_late,
            {"label": f"Nifty 50 ({args.split_date[:4]}-{active_dates[-1][:4]})", "final_equity": round(args.capital * (1.0 + n_late_s["total_return_pct"] / 100.0), 2), **n_late_s},
        ],
    )

    print("\n=== TABLE 4C: Year-by-Year (Nifty 100 STRICT F7 Trailing + 5-Slot Portfolio vs Nifty 50) ===")
    yr_hdr = f"{'Year':<6} {'N':>4} {'Win%':>6} {'AvgRet':>7} {'NiftyT':>7} {'Alpha':>7} {'PF':>5} | {'P(0%)':>7} {'P(6%)':>7} {'N50 B&H':>8}"
    print(yr_hdr)
    print("-" * len(yr_hdr))
    tr_by_yr = _trade_year_stats(n100_trades)
    all_yrs = sorted(set(tr_by_yr.keys()) | set(nifty_stats["yearly_returns"].keys()))
    for yr in all_yrs:
        ty = tr_by_yr.get(yr)
        p0 = port_cash_30["yearly_returns"].get(yr, 0.0)
        p6 = port_liq_30["yearly_returns"].get(yr, 0.0)
        nb = nifty_stats["yearly_returns"].get(yr, 0.0)
        if ty:
            print(
                f"{yr:<6} {ty['trades']:>4d} {ty['win_rate_pct']:>5.1f}% {ty['avg_ret_pct']:>+6.2f}% "
                f"{ty['avg_nifty_pct']:>+6.2f}% {ty['avg_alpha_pct']:>+6.2f}% {ty['profit_factor']:>5.2f} | "
                f"{p0:>+6.2f}% {p6:>+6.2f}% {nb:>+7.2f}%"
            )
        else:
            print(f"{yr:<6}    0    N/A     N/A     N/A     N/A   N/A | {p0:>+6.2f}% {p6:>+6.2f}% {nb:>+7.2f}%")

    if args.out_json:
        payload = {
            "meta": {
                "start_date": active_dates[0],
                "end_date": active_dates[-1],
                "window_years": round(window_years, 2),
                "split_date": args.split_date,
                "slippage_bps_per_side": args.slippage_bps,
                "capital_inr": args.capital,
                "loaded_counts": {
                    "nifty_50": f"{len(n50_loaded)}/{len(n50_syms)}",
                    "nifty_next_50": f"{len(nx50_loaded)}/{len(nx50_syms)}",
                    "nifty_100": f"{len(n100_loaded)}/{len(n100_syms)}",
                    "midcap_150": f"{len(mid150_loaded)}/{len(mid150_syms)}",
                    "largemidcap_250": f"{len(lm250_loaded)}/{len(lm250_syms)}",
                },
            },
            "table1_evolution": t1_json,
            "table2_buckets": t2_json,
            "table3_portfolio": {
                "cash_30bps": port_cash_30,
                "liquid_6pct_30bps": port_liq_30,
                "cash_15bps": port_cash_15,
                "nifty50_bh": nifty_bench,
            },
            "table4_stability": {
                "trade_early": s_early,
                "trade_late": s_late,
                "port_early": p_early,
                "port_late": p_late,
                "nifty_early": n_early_s,
                "nifty_late": n_late_s,
                "year_by_year_trades": tr_by_yr,
            },
        }
        out_p = Path(args.out_json)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"\nSaved structured JSON report to {out_p}")

    print(f"\nTotal runtime: {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
