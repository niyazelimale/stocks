#!/usr/bin/env python3
"""
10-Year Survivorship-Free Point-in-Time Backtest — NSE Stock Analyzer v2.4
(Zero-dependency Python 3)

Uses bundled CC0 historical NSE index membership intervals (2017-2026) for
Nifty 50, Nifty Next 50, and Nifty 100, plus Yahoo Finance (.NS) adjusted OHLC
with 2015-11-01 warmup (IST timestamps) and complete NSE industry mappings.

Produces 4 reproducible tables (default: 30 bps/side, +1.0% BE floor, Rf=6% Sharpe):
  1. Survivorship-Bias Audit: True-PIT vs 2017-Frozen vs 2026-Static (N50 & N100)
  2. Market-Cap Buckets (Trade-Level, True-PIT Nifty 50/Next 50/100 + 2026 Midcap 150 ref)
  3. Honest Benchmark Comparison (True-PIT 5-Slot vs Matched 32/68 Passive, N50 Price/TRI~, NIFTYBEES Overlay)
  4. Chronological Stability (2017-2022 vs 2023-2026) & Year-by-Year (Nifty 100 True-PIT)

Usage:
  python3 -B backtest_10y.py
  python3 -B backtest_10y.py --out-json /tmp/backtest_10y_v24.json --slippage-bps 30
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
    simulate_passive_mix,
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
HIST_FALLBACK_URL = (
    "https://raw.githubusercontent.com/aditya-jha/nse-historical-membership/"
    "main/index_history/data/index_membership_history.csv"
)
BUNDLED_HIST_CSV = Path(__file__).resolve().parent.parent / "references" / "nifty100-history-2017-2026.csv"

# Exact NSE industries for the 16 historical Nifty 100 names absent from 2026 LM250 CSVs
HISTORICAL_SECTORS: Dict[str, str] = {
    "ACC": "Construction Materials",
    "AWL": "Fast Moving Consumer Goods",
    "BANDHANBNK": "Financial Services",
    "CASTROLIND": "Oil Gas & Consumable Fuels",
    "EMAMILTD": "Fast Moving Consumer Goods",
    "GLAND": "Healthcare",
    "GSKCONS": "Fast Moving Consumer Goods",
    "HDFC": "Financial Services",
    "IGL": "Oil Gas & Consumable Fuels",
    "MINDTREE": "Information Technology",
    "NIACL": "Financial Services",
    "PEL": "Financial Services",
    "PGHH": "Fast Moving Consumer Goods",
    "SAMMAANCAP": "Financial Services",
    "SUNTV": "Media Entertainment & Publication",
    "ZEEL": "Media Entertainment & Publication",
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
    if cp.exists() and cp.stat().st_size > 0:
        text: Optional[str] = cp.read_text(encoding="utf-8-sig")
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


def load_membership_history(cache_dir: Path) -> List[Dict[str, str]]:
    text: Optional[str] = None
    if BUNDLED_HIST_CSV.exists() and BUNDLED_HIST_CSV.stat().st_size > 0:
        text = BUNDLED_HIST_CSV.read_text(encoding="utf-8-sig")
    else:
        cp = cache_dir / "csv_hist_membership.csv"
        if cp.exists() and cp.stat().st_size > 0:
            text = cp.read_text(encoding="utf-8-sig")
        else:
            text = _http_get_text(HIST_FALLBACK_URL)
            if text:
                cp.write_text(text, encoding="utf-8")
    if not text:
        return []
    keep = {"Nifty 50", "Nifty Next 50", "Nifty 100"}
    out: List[Dict[str, str]] = []
    for r in csv.DictReader(io.StringIO(text)):
        idx_name = (r.get("index_name") or "").strip()
        sym = (r.get("symbol") or "").strip().upper()
        vf = (r.get("valid_from") or "").strip()
        vt = (r.get("valid_to") or "").strip()
        if idx_name not in keep or not sym:
            continue
        if vt and vt < "2017-01-01":
            continue
        out.append({"index_name": idx_name, "symbol": sym, "valid_from": vf, "valid_to": vt})
    return out


def _build_intervals(hist_rows: List[Dict[str, str]], idx_name: str) -> Dict[str, List[Tuple[str, str]]]:
    iv: Dict[str, List[Tuple[str, str]]] = {}
    for r in hist_rows:
        if r["index_name"] == idx_name:
            iv.setdefault(r["symbol"], []).append((r["valid_from"] or "1900-01-01", r["valid_to"] or "9999-12-31"))
    return iv


def _active_on(hist_rows: List[Dict[str, str]], idx_name: str, dt: str) -> List[str]:
    return sorted({
        r["symbol"]
        for r in hist_rows
        if r["index_name"] == idx_name
        and (not r["valid_from"] or r["valid_from"] <= dt)
        and (not r["valid_to"] or r["valid_to"] >= dt)
    })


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
    hdr = f"{'Strategy / Bucket':<32} {'N':>5} {'/Yr':>5} {'Win%':>6} {'AvgRet':>7} {'Nifty%':>7} {'Alpha':>7} {'Beat%':>6} {'PF':>5} {'Hold':>5} {'SeqDD*':>7}"
    print(hdr)
    print("-" * len(hdr))
    for label, s, years in rows:
        if s["trades"] == 0:
            print(f"{label:<32}     0")
            continue
        per_yr = f"{s['trades'] / years:>5.0f}" if years and years > 0 else "  N/A"
        print(
            f"{label:<32} {s['trades']:>5d} {per_yr} {s['win_rate_pct']:>5.1f}% "
            f"{s['avg_ret_pct']:>+6.2f}% {s['avg_nifty_pct']:>+6.2f}% "
            f"{s['avg_alpha_pct']:>+6.2f}% {s['beat_nifty_pct']:>5.1f}% "
            f"{s['profit_factor']:>5.2f} {s['avg_hold_days']:>5.1f} {s['seq_dd_10pct_alloc']:>6.2f}%"
        )
    print("*SeqDD: chronological exit-sorted proxy assuming equal 10% per trade.")


def _print_portfolio_table(title: str, items: List[Dict[str, Any]]) -> None:
    print(f"\n=== {title} ===")
    hdr = (
        f"{'Portfolio / Benchmark':<34} {'Final(INR)':>11} {'Total%':>8} {'CAGR%':>7} "
        f"{'MaxDD%':>8} {'Sh(6%)':>6} {'Calmar':>6} {'Trades':>6} {'Win%':>6} {'PF':>5} {'Depl%':>6}"
    )
    print(hdr)
    print("-" * len(hdr))
    for it in items:
        trades_str = f"{it['executed_trades']:>6d}" if "executed_trades" in it else "   B&H"
        win_str = f"{it['win_rate_pct']:>5.1f}%" if "win_rate_pct" in it else "   N/A"
        pf_str = f"{it['profit_factor']:>5.2f}" if "profit_factor" in it else "  N/A"
        depl_str = f"{it['avg_deployed_pct']:>5.1f}%" if "avg_deployed_pct" in it else "100.0%"
        print(
            f"{it['label']:<34} {it['final_equity']:>11,.0f} {it['total_return_pct']:>+7.2f}% "
            f"{it['cagr_pct']:>+6.2f}% {it['max_dd_pct']:>7.2f}% {it['sharpe']:>6.2f} "
            f"{it['calmar']:>6.2f} {trades_str} {win_str} {pf_str} {depl_str}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="10-year survivorship-free PIT backtest for NSE Stock Analyzer v2.4")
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

    print("Loading Point-in-Time historical NSE membership & 2026 constituent CSVs...")
    hist_rows = load_membership_history(cache_dir)
    if not hist_rows:
        print("Error: failed to load historical Nifty 100 membership CSV.", file=sys.stderr)
        sys.exit(1)

    iv_n50 = _build_intervals(hist_rows, "Nifty 50")
    iv_nx50 = _build_intervals(hist_rows, "Nifty Next 50")
    iv_n100 = _build_intervals(hist_rows, "Nifty 100")
    n50_2017 = set(_active_on(hist_rows, "Nifty 50", active_dates[0]))
    n100_2017 = set(_active_on(hist_rows, "Nifty 100", active_dates[0]))
    n50_2026_pit = set(_active_on(hist_rows, "Nifty 50", end_date))
    n100_2026_pit = set(_active_on(hist_rows, "Nifty 100", end_date))

    c_n50 = fetch_constituents("NIFTY_50", CSV_URLS["NIFTY_50"], cache_dir)
    c_nx50 = fetch_constituents("NIFTY_NEXT_50", CSV_URLS["NIFTY_NEXT_50"], cache_dir)
    c_lm250 = fetch_constituents("LARGEMIDCAP_250", CSV_URLS["LARGEMIDCAP_250"], cache_dir)
    if not c_n50 or not c_nx50 or not c_lm250:
        print("Error: failed to fetch NSE constituent CSV lists.", file=sys.stderr)
        sys.exit(1)

    lm250_2026_syms = {x["symbol"] for x in c_lm250}
    n50_2026_csv = {x["symbol"] for x in c_n50}
    nx50_2026_csv = {x["symbol"] for x in c_nx50}
    n100_2026_csv = n50_2026_csv | nx50_2026_csv
    mid150_2026_syms = lm250_2026_syms - n100_2026_csv

    sector_map: Dict[str, str] = dict(HISTORICAL_SECTORS)
    for lst in (c_lm250, c_nx50, c_n50):
        for item in lst:
            sector_map[item["symbol"]] = item["industry"]

    all_hist_n100_syms = set(iv_n100.keys())
    all_syms = sorted(all_hist_n100_syms | lm250_2026_syms | n100_2026_csv)
    print(
        f"Universe: Historical N100 (2017-2026)={len(all_hist_n100_syms)} "
        f"(2017-01 N50={len(n50_2017)}, N100={len(n100_2017)}; 2026-12 N50={len(n50_2026_pit)}, N100={len(n100_2026_pit)}), "
        f"2026 Midcap150={len(mid150_2026_syms)}, Total fetch={len(all_syms)}"
    )

    universe: Dict[str, Dict[str, Any]] = {}
    missing_hist_n100: List[str] = []
    done = 0
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(fetch_yf_history, f"{sym}.NS", sym, cache_dir, period1, period2) for sym in all_syms]
        for fut in as_completed(futs):
            sym, rows = fut.result()
            done += 1
            if len(rows) >= 260:
                universe[sym] = precompute_indicators(rows)
            elif sym in all_hist_n100_syms:
                missing_hist_n100.append(sym)
            if done % 50 == 0 or done == len(all_syms):
                print(f"  Fetched {done}/{len(all_syms)} ({len(universe)} valid >=260 bars) in {time.time() - t0:.1f}s")

    missing_hist_n100.sort()
    hist_n100_loaded = {s: universe[s] for s in sorted(all_hist_n100_syms) if s in universe}
    hist_n50_loaded = {s: universe[s] for s in sorted(iv_n50.keys()) if s in universe}
    hist_nx50_loaded = {s: universe[s] for s in sorted(iv_nx50.keys()) if s in universe}
    n50_2017_loaded = {s: universe[s] for s in sorted(n50_2017) if s in universe}
    n100_2017_loaded = {s: universe[s] for s in sorted(n100_2017) if s in universe}
    n50_2026_loaded = {s: universe[s] for s in sorted(n50_2026_pit) if s in universe}
    n100_2026_loaded = {s: universe[s] for s in sorted(n100_2026_pit) if s in universe}
    mid150_2026_loaded = {s: universe[s] for s in sorted(mid150_2026_syms) if s in universe}

    print(
        f"\nLoaded historical N100: {len(hist_n100_loaded)}/{len(all_hist_n100_syms)} "
        f"(excluded/merged: {missing_hist_n100})"
    )
    print(f"Active window: {active_dates[0]} -> {active_dates[-1]} ({window_years:.2f} yrs) | Friction: {args.slippage_bps:.0f} bps/side | BE: +1.0% @ +6% | Rf=6%")

    def run_port(sub_uni, label, idle_rate=0.06, idle_mode="FIXED_RATE", iv_map=None, s_dt=None, e_dt=None):
        return simulate_portfolio(
            sub_uni, sector_map, regime_info,
            mode="STRICT_F7", exit_mode="TRAILING",
            initial_capital=args.capital, max_slots=5, max_per_sector=1,
            risk_pct=1.0, max_alloc_pct=20.0, slippage_bps=args.slippage_bps,
            be_trigger_pct=6.0, be_floor_pct=1.0,
            idle_annual_rate=idle_rate, idle_mode=idle_mode, etf_switch_bps=10.0,
            rf_annual=0.06, block_locked_circuit=True,
            membership_intervals=iv_map,
            start_date=s_dt or active_dates[0], end_date=e_dt or active_dates[-1],
            label=label,
        )

    # Table 1: Survivorship-Bias Audit (5-Slot / 1-Per-Sector, Liquid 6% & Cash 0%)
    t1_liq = [
        run_port(hist_n100_loaded, "N100 True-PIT (Liq 6%)", 0.06, iv_map=iv_n100),
        run_port(n100_2017_loaded, "N100 2017-Frozen (Liq 6%)", 0.06, iv_map=None),
        run_port(n100_2026_loaded, "N100 2026-Static (Liq 6%)", 0.06, iv_map=None),
        run_port(hist_n50_loaded, "N50  True-PIT (Liq 6%)", 0.06, iv_map=iv_n50),
        run_port(n50_2017_loaded, "N50  2017-Frozen (Liq 6%)", 0.06, iv_map=None),
        run_port(n50_2026_loaded, "N50  2026-Static (Liq 6%)", 0.06, iv_map=None),
    ]
    t1_cash = [
        run_port(hist_n100_loaded, "N100 True-PIT (Cash 0%)", 0.0, iv_map=iv_n100),
        run_port(n100_2017_loaded, "N100 2017-Frozen (Cash 0%)", 0.0, iv_map=None),
        run_port(n100_2026_loaded, "N100 2026-Static (Cash 0%)", 0.0, iv_map=None),
        run_port(hist_n50_loaded, "N50  True-PIT (Cash 0%)", 0.0, iv_map=iv_n50),
        run_port(n50_2017_loaded, "N50  2017-Frozen (Cash 0%)", 0.0, iv_map=None),
        run_port(n50_2026_loaded, "N50  2026-Static (Cash 0%)", 0.0, iv_map=None),
    ]
    _print_portfolio_table(
        f"TABLE 1A: Survivorship-Bias Audit — Liquid 6% ({args.slippage_bps:.0f}bps, +1.0% BE, Rf=6%)",
        t1_liq,
    )
    _print_portfolio_table(
        f"TABLE 1B: Survivorship-Bias Audit — Cash 0% ({args.slippage_bps:.0f}bps, +1.0% BE, Rf=6%)",
        t1_cash,
    )

    # Table 2: Trade-Level Market-Cap Buckets (True-PIT N50/Next50/N100 + 2026 Midcap150 ref)
    def run_bucket(sub_uni, label, iv_map, s_dt, e_dt):
        tr_all: List[Dict[str, Any]] = []
        for sym, ind in sub_uni.items():
            tr_all.extend(
                simulate_symbol_trades(
                    sym, ind, regime_info,
                    mode="STRICT_F7", exit_mode="TRAILING",
                    slippage_bps=args.slippage_bps,
                    be_trigger_pct=6.0, be_floor_pct=1.0,
                    block_locked_circuit=True,
                    membership_intervals=iv_map,
                    start_date=s_dt, end_date=e_dt,
                )
            )
        return summarize(label, tr_all), tr_all

    t2_specs = [
        ("Nifty Next 50 (True-PIT)", hist_nx50_loaded, iv_nx50),
        ("Nifty 50 (True-PIT)", hist_n50_loaded, iv_n50),
        ("Nifty 100 (True-PIT)", hist_n100_loaded, iv_n100),
        ("Midcap 150 (2026 biased ref)", mid150_2026_loaded, None),
    ]
    t2_rows = []
    t2_json = {}
    n100_pit_trades: List[Dict[str, Any]] = []
    for label, sub_uni, iv_map in t2_specs:
        s, tr = run_bucket(sub_uni, label, iv_map, active_dates[0], active_dates[-1])
        t2_rows.append((label, s, window_years))
        t2_json[label] = s
        if label == "Nifty 100 (True-PIT)":
            n100_pit_trades = tr
    _print_trade_table(
        f"TABLE 2: Trade-Level Buckets (STRICT_F7 + Trailing, +1.0% BE, {args.slippage_bps:.0f} bps/side)",
        t2_rows,
    )

    # Table 3: Honest Benchmark Comparison (True-PIT 5-Slot vs Matched 32/68, N50 Price/TRI~, NIFTYBEES Overlay)
    p_n100_cash = t1_cash[0]
    p_n100_liq = t1_liq[0]
    p_n50_liq = t1_liq[3]
    p_n100_overlay = run_port(hist_n100_loaded, "N100 True-PIT + NIFTYBEES", 0.0, idle_mode="NIFTY_OVERLAY", iv_map=iv_n100)
    p_mix_32 = simulate_passive_mix(
        active_dates, regime_info["nifty_close_map"], eq_weight=0.32,
        initial_capital=args.capital, div_annual_yield=0.0135, liq_annual_rate=0.06,
        rf_annual=0.06, label="Passive 32% N50 TRI~ + 68% Liq",
    )
    nifty_closes_active = [regime_info["nifty_close_map"][d] for d in active_dates]
    nifty_stats = compute_curve_stats(active_dates, nifty_closes_active, rf_annual=0.06)
    nifty_price_bench = {
        "label": "Nifty 50 B&H (^NSEI Price)",
        "final_equity": round(args.capital * (1.0 + nifty_stats["total_return_pct"] / 100.0), 2),
        **nifty_stats,
    }
    nifty_tri_bench = simulate_passive_mix(
        active_dates, regime_info["nifty_close_map"], eq_weight=1.0,
        initial_capital=args.capital, div_annual_yield=0.0135, liq_annual_rate=0.0,
        rf_annual=0.06, label="Nifty 50 TRI Proxy (~+1.35%/yr)",
    )
    t3_items = [p_n100_cash, p_n100_liq, p_n50_liq, p_n100_overlay, p_mix_32, nifty_price_bench, nifty_tri_bench]
    _print_portfolio_table(
        f"TABLE 3: Honest Benchmark Comparison (INR {args.capital:,.0f}, {args.slippage_bps:.0f}bps, Rf=6% Sharpe)",
        t3_items,
    )
    print(
        f"  N100 True-PIT diagnostics: avg slots={p_n100_liq['avg_slots_used']:.2f}/5 | "
        f"skipped(slot/sec/ckt)={p_n100_liq['skipped_slot_cap']}/{p_n100_liq['skipped_sector_cap']}/{p_n100_liq['skipped_circuit']} | "
        f"delayed_exits={p_n100_liq['circuit_delayed_exits']} | delisted_exits={p_n100_liq['delisted_exits']}"
    )

    # Table 4: Chronological Stability (2017-2022 vs 2023-2026) & Year-by-Year (Nifty 100 True-PIT)
    s_early, _ = run_bucket(hist_n100_loaded, f"N100 PIT ({active_dates[0][:4]}-{split_prev[:4]})", iv_n100, active_dates[0], split_prev)
    s_late, _ = run_bucket(hist_n100_loaded, f"N100 PIT ({args.split_date[:4]}-{active_dates[-1][:4]})", iv_n100, args.split_date, active_dates[-1])
    _print_trade_table(
        "TABLE 4A: Chronological Stability (Nifty 100 True-PIT, Trade-Level)",
        [(s_early["label"], s_early, p1_years), (s_late["label"], s_late, p2_years)],
    )

    p_early = run_port(hist_n100_loaded, f"N100 PIT Liq6 ({active_dates[0][:4]}-{split_prev[:4]})", 0.06, iv_map=iv_n100, s_dt=active_dates[0], e_dt=split_prev)
    p_late = run_port(hist_n100_loaded, f"N100 PIT Liq6 ({args.split_date[:4]}-{active_dates[-1][:4]})", 0.06, iv_map=iv_n100, s_dt=args.split_date, e_dt=active_dates[-1])
    d_early = [d for d in active_dates if d <= split_prev]
    d_late = [d for d in active_dates if d >= args.split_date]
    n_early_s = compute_curve_stats(d_early, [regime_info["nifty_close_map"][d] for d in d_early], rf_annual=0.06)
    n_late_s = compute_curve_stats(d_late, [regime_info["nifty_close_map"][d] for d in d_late], rf_annual=0.06)
    _print_portfolio_table(
        "TABLE 4B: Chronological Stability (N100 True-PIT Liq 6% vs Nifty 50 Price)",
        [
            p_early,
            {"label": f"Nifty 50 Price ({active_dates[0][:4]}-{split_prev[:4]})", "final_equity": round(args.capital * (1.0 + n_early_s["total_return_pct"] / 100.0), 2), **n_early_s},
            p_late,
            {"label": f"Nifty 50 Price ({args.split_date[:4]}-{active_dates[-1][:4]})", "final_equity": round(args.capital * (1.0 + n_late_s["total_return_pct"] / 100.0), 2), **n_late_s},
        ],
    )

    print("\n=== TABLE 4C: Year-by-Year (Nifty 100 True-PIT + 5-Slot Portfolios vs Nifty 50 Price) ===")
    yr_hdr = f"{'Year':<6} {'N':>4} {'Win%':>6} {'AvgRet':>7} {'NiftyT':>7} {'Alpha':>7} {'PF':>5} | {'P(0%)':>7} {'P(6%)':>7} {'Ovly':>7} {'N50 B&H':>8}"
    print(yr_hdr)
    print("-" * len(yr_hdr))
    tr_by_yr = _trade_year_stats(n100_pit_trades)
    all_yrs = sorted(set(tr_by_yr.keys()) | set(nifty_stats["yearly_returns"].keys()))
    for yr in all_yrs:
        ty = tr_by_yr.get(yr)
        p0 = p_n100_cash["yearly_returns"].get(yr, 0.0)
        p6 = p_n100_liq["yearly_returns"].get(yr, 0.0)
        pov = p_n100_overlay["yearly_returns"].get(yr, 0.0)
        nb = nifty_stats["yearly_returns"].get(yr, 0.0)
        if ty:
            print(
                f"{yr:<6} {ty['trades']:>4d} {ty['win_rate_pct']:>5.1f}% {ty['avg_ret_pct']:>+6.2f}% "
                f"{ty['avg_nifty_pct']:>+6.2f}% {ty['avg_alpha_pct']:>+6.2f}% {ty['profit_factor']:>5.2f} | "
                f"{p0:>+6.2f}% {p6:>+6.2f}% {pov:>+6.2f}% {nb:>+7.2f}%"
            )
        else:
            print(f"{yr:<6}    0    N/A     N/A     N/A     N/A   N/A | {p0:>+6.2f}% {p6:>+6.2f}% {pov:>+6.2f}% {nb:>+7.2f}%")

    if args.out_json:
        payload = {
            "meta": {
                "version": "v2.4",
                "start_date": active_dates[0],
                "end_date": active_dates[-1],
                "window_years": round(window_years, 2),
                "split_date": args.split_date,
                "slippage_bps_per_side": args.slippage_bps,
                "be_trigger_pct": 6.0,
                "be_floor_pct": 1.0,
                "rf_annual": 0.06,
                "capital_inr": args.capital,
                "loaded_counts": {
                    "hist_nifty_100": f"{len(hist_n100_loaded)}/{len(all_hist_n100_syms)}",
                    "hist_nifty_50": f"{len(hist_n50_loaded)}/{len(iv_n50)}",
                    "hist_nifty_next_50": f"{len(hist_nx50_loaded)}/{len(iv_nx50)}",
                    "nifty_100_2017_frozen": f"{len(n100_2017_loaded)}/{len(n100_2017)}",
                    "nifty_50_2017_frozen": f"{len(n50_2017_loaded)}/{len(n50_2017)}",
                    "midcap_150_2026_ref": f"{len(mid150_2026_loaded)}/{len(mid150_2026_syms)}",
                },
                "missing_hist_nifty_100": missing_hist_n100,
                "bundled_hist_csv": str(BUNDLED_HIST_CSV),
            },
            "table1_survivorship_audit": {
                "liquid_6pct": t1_liq,
                "cash_0pct": t1_cash,
            },
            "table2_pit_buckets": t2_json,
            "table3_benchmarks": t3_items,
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
