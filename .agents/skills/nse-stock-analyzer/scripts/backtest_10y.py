#!/usr/bin/env python3
"""
10-Year Chronological Forward Backtest (2016-12-28 -> 2026-12-28)
Nifty LargeMidcap 250 universe via Yahoo Finance (.NS, split/bonus-adjusted OHLC).

Compares 3 exit strategies strictly forward in time (zero look-ahead):
  1. FIXED_TARGET:   SL = 2.0*ATR, Target = max(20-DMA, +8%), RSI>=60 exit, 25d time stop
  2. TRAILING_STOP:  SL = 2.0*ATR -> BE at +6% -> trail highest_high - 2.0*ATR, 60d max
  3. HYBRID_50_50:   50% at Fixed T1 + 50% Trailing (BE once T1 hit), 60d max

Also compares v1 (unfiltered) vs v2 (PANIC VIX>=22 OR UPTREND >=200-DMA) and
breaks down performance YEAR-BY-YEAR (2017-2026) and by MARKET REGIME.
"""
import csv
import datetime as dtmod
import io
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

sys.path.insert(0, "/Users/niyazea/Documents/Work/github/stocks/.agents/skills/nse-stock-analyzer/scripts")
from backtest import summarize

CACHE_DIR = Path("/Users/niyazea/.gemini/antigravity/brain/a7248dd2-16e1-448e-b74e-39c4d0865458/scratch/yf_10y")
CACHE_DIR.mkdir(parents=True, exist_ok=True)
CSV_URL = "https://www.niftyindices.com/IndexConstituent/ind_niftylargemidcap250list.csv"


def fetch_yf_10y(yf_symbol: str, cache_key: str) -> tuple[str, list]:
    cp = CACHE_DIR / f"{cache_key}.json"
    if cp.exists():
        return cache_key, json.loads(cp.read_text())

    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yf_symbol}?range=10y&interval=1d"
    headers = {"User-Agent": "Mozilla/5.0"}
    for attempt in range(3):
        try:
            r = requests.get(url, headers=headers, timeout=20)
            if r.status_code == 200:
                res = r.json()["chart"]["result"][0]
                ts = res.get("timestamp") or []
                q = res["indicators"]["quote"][0]
                adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose") or q["close"]
                rows = []
                for t, o, h, l, c, ac, v in zip(ts, q["open"], q["high"], q["low"], q["close"], adj, q["volume"]):
                    if o is None or h is None or l is None or c is None or ac is None or c <= 0:
                        continue
                    # Adjust OHLC proportionally by adjclose/close for clean split/bonus/dividend continuity
                    ratio = ac / c
                    d_str = dtmod.datetime.fromtimestamp(t, dtmod.UTC).strftime("%Y-%m-%d")
                    rows.append({
                        "date": d_str,
                        "open": o * ratio,
                        "high": h * ratio,
                        "low": l * ratio,
                        "close": ac,
                        "volume": v or 0,
                    })
                if rows:
                    cp.write_text(json.dumps(rows))
                return cache_key, rows
            if r.status_code == 404:
                cp.write_text("[]")
                return cache_key, []
        except Exception:
            time.sleep(0.5 * (attempt + 1))
    return cache_key, []


def precompute_indicators(rows: list):
    n = len(rows)
    closes = [r["close"] for r in rows]
    highs = [r["high"] for r in rows]
    lows = [r["low"] for r in rows]
    opens = [r["open"] for r in rows]

    sma20 = [None] * n
    sma50 = [None] * n
    sma200 = [None] * n
    rsi14 = [None] * n
    atr14 = [None] * n

    s20 = s50 = s200 = 0.0
    for i in range(n):
        c = closes[i]
        s20 += c
        s50 += c
        s200 += c
        if i >= 20: s20 -= closes[i - 20]
        if i >= 50: s50 -= closes[i - 50]
        if i >= 200: s200 -= closes[i - 200]
        if i >= 19: sma20[i] = s20 / 20.0
        if i >= 49: sma50[i] = s50 / 50.0
        if i >= 199: sma200[i] = s200 / 200.0

    if n >= 15:
        gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, 15)]
        losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, 15)]
        ag, al = sum(gains) / 14.0, sum(losses) / 14.0
        rsi14[14] = 100.0 if al == 0 else (100.0 - 100.0 / (1.0 + ag / al))
        for i in range(15, n):
            d = closes[i] - closes[i - 1]
            ag = (ag * 13.0 + max(d, 0.0)) / 14.0
            al = (al * 13.0 + max(-d, 0.0)) / 14.0
            rsi14[i] = 100.0 if al == 0 else (100.0 - 100.0 / (1.0 + ag / al))

    if n >= 15:
        trs = [max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])) for i in range(1, n)]
        atr = sum(trs[:14]) / 14.0
        atr14[14] = atr
        for i in range(15, n):
            atr = (atr * 13.0 + trs[i - 1]) / 14.0
            atr14[i] = atr

    return {"dates": [r["date"] for r in rows], "opens": opens, "highs": highs, "lows": lows, "closes": closes, "sma20": sma20, "sma50": sma50, "sma200": sma200, "rsi14": rsi14, "atr14": atr14}


def main():
    t0 = time.time()
    print("Fetching ^NSEI and ^INDIAVIX (10y)...")
    _, nifty_rows = fetch_yf_10y("^NSEI", "NIFTY50")
    _, vix_rows = fetch_yf_10y("^INDIAVIX", "INDIAVIX")
    print(f"  NIFTY50: {len(nifty_rows)} bars ({nifty_rows[0]['date']} -> {nifty_rows[-1]['date']})")
    print(f"  INDIAVIX: {len(vix_rows)} bars")

    n_ind = precompute_indicators(nifty_rows)
    nifty_map = {d: c for d, c in zip(n_ind["dates"], n_ind["closes"])}
    vix_map = {r["date"]: r["close"] for r in vix_rows}
    nifty_dates = n_ind["dates"]

    regime_by_date = {}
    for i, d in enumerate(nifty_dates):
        vx = vix_map.get(d)
        c, s50, s200 = n_ind["closes"][i], n_ind["sma50"][i], n_ind["sma200"][i]
        if vx is not None and vx >= 22.0:
            regime_by_date[d] = "HIGH_VOL_CAUTION"
        elif s200 is not None and s50 is not None and c < s200 and c < s50:
            regime_by_date[d] = "BEAR_DEFENSIVE"
        elif s200 is not None and s50 is not None and c >= s200 and c >= s50:
            regime_by_date[d] = "BULL_RISK_ON"
        else:
            regime_by_date[d] = "SIDEWAYS_NEUTRAL"

    def nearest_nifty(dt: str):
        if dt in nifty_map:
            return nifty_map[dt]
        # binary-ish linear from end for speed via bisect
        import bisect
        idx = bisect.bisect_right(nifty_dates, dt) - 1
        return nifty_map[nifty_dates[idx]] if idx >= 0 else None

    r = requests.get(CSV_URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
    items = list(csv.DictReader(io.StringIO(r.text)))
    print(f"Fetching 10y OHLC for {len(items)} Nifty LargeMidcap 250 stocks...")

    universe = {}
    done = 0
    with ThreadPoolExecutor(max_workers=10) as ex:
        futs = [ex.submit(fetch_yf_10y, f"{it['Symbol'].strip().upper()}.NS", it["Symbol"].strip().upper()) for it in items]
        for fut in as_completed(futs):
            sym, rows = fut.result()
            done += 1
            if len(rows) >= 260:
                universe[sym] = precompute_indicators(rows)
            if done % 50 == 0 or done == len(items):
                print(f"  Fetched {done}/{len(items)} ({len(universe)} valid >=1y) in {time.time()-t0:.1f}s")

    def backtest(exit_mode="FIXED", mode="V2_PANIC_OR_UPTREND", weekly=False, slippage_bps=15.0):
        trades = []
        slip = slippage_bps / 10000.0
        for sym, ind in universe.items():
            dates = ind["dates"]
            opens, highs, lows, closes = ind["opens"], ind["highs"], ind["lows"], ind["closes"]
            sma20, sma200, rsi14, atr14 = ind["sma20"], ind["sma200"], ind["rsi14"], ind["atr14"]
            n = len(dates)
            i = 200  # strict forward start after 200-DMA warmup
            while i < n - 2:
                dt = dates[i]
                if weekly and dtmod.date.fromisoformat(dt).weekday() != 4:
                    i += 1
                    continue
                c = closes[i]
                s20, s200, r14, atr = sma20[i], sma200[i], rsi14[i], atr14[i]
                if s20 is None or s200 is None or r14 is None or atr is None or s20 <= 0:
                    i += 1
                    continue
                vs20 = (c / s20 - 1.0) * 100.0
                if not (22.0 <= r14 <= 38.0 and vs20 <= -3.5):
                    i += 1
                    continue
                reg = regime_by_date.get(dt, "SIDEWAYS_NEUTRAL")
                is_up = c >= s200
                is_panic = reg == "HIGH_VOL_CAUTION"
                if mode == "V2_PANIC_OR_UPTREND" and not (is_panic or is_up):
                    i += 1
                    continue
                if mode == "V2_PANIC_ONLY" and not is_panic:
                    i += 1
                    continue
                if mode == "V2_UPTREND_ONLY" and not is_up:
                    i += 1
                    continue

                ep = opens[i + 1] * (1.0 + slip)
                ed = dates[i + 1]
                init_sl = ep - 2.0 * atr
                t1 = max(s20, ep * 1.08)
                if init_sl >= ep:
                    i += 1
                    continue

                max_hold = 25 if exit_mode == "FIXED" else 60
                last_j = min(i + 1 + max_hold, n - 1)
                ex_idx = last_j
                ex_px = closes[last_j] * (1.0 - slip)
                reason = "TIME_STOP"

                if exit_mode == "FIXED":
                    for j in range(i + 2, last_j + 1):
                        if lows[j] <= init_sl:
                            ex_idx, ex_px, reason = j, init_sl * (1.0 - slip), "STOP_LOSS"
                            break
                        if highs[j] >= t1:
                            ex_idx, ex_px, reason = j, t1 * (1.0 - slip), "TARGET_1"
                            break
                        if rsi14[j] is not None and rsi14[j] >= 60.0:
                            ex_idx, ex_px, reason = j, closes[j] * (1.0 - slip), "RSI60_EXIT"
                            break
                    sr = (ex_px / ep - 1.0) * 100.0
                elif exit_mode == "TRAILING":
                    sl = init_sl
                    peak = highs[i + 1]
                    armed = False
                    for j in range(i + 2, last_j + 1):
                        if lows[j] <= sl:
                            ex_idx, ex_px = j, sl * (1.0 - slip)
                            reason = "TRAIL_STOP" if armed else "STOP_LOSS"
                            break
                        if highs[j] > peak:
                            peak = highs[j]
                        if not armed and peak >= ep * 1.06:
                            armed = True
                            sl = max(sl, ep * 1.002)  # breakeven + buffer
                        if armed:
                            cur_atr = atr14[j] or atr
                            sl = max(sl, peak - 2.0 * cur_atr)
                    sr = (ex_px / ep - 1.0) * 100.0
                else:  # HYBRID 50% fixed T1 + 50% trailing
                    half1_ret = None
                    half2_ret = None
                    sl = init_sl
                    peak = highs[i + 1]
                    t1_hit = False
                    for j in range(i + 2, last_j + 1):
                        if lows[j] <= sl:
                            px = sl * (1.0 - slip)
                            if not t1_hit:
                                half1_ret = half2_ret = (px / ep - 1.0) * 100.0
                                reason = "STOP_LOSS"
                            else:
                                half2_ret = (px / ep - 1.0) * 100.0
                                reason = "HYBRID_T1_TRAIL"
                            ex_idx = j
                            break
                        if highs[j] > peak:
                            peak = highs[j]
                        if not t1_hit and highs[j] >= t1:
                            t1_hit = True
                            half1_ret = ((t1 * (1.0 - slip)) / ep - 1.0) * 100.0
                            sl = max(sl, ep * 1.002)
                        if t1_hit:
                            cur_atr = atr14[j] or atr
                            sl = max(sl, peak - 2.0 * cur_atr)
                    if half2_ret is None:
                        px = closes[last_j] * (1.0 - slip)
                        r_end = (px / ep - 1.0) * 100.0
                        if half1_ret is None:
                            half1_ret = r_end
                        half2_ret = r_end
                        reason = "HYBRID_TIME" if t1_hit else "TIME_STOP"
                    sr = 0.5 * half1_ret + 0.5 * half2_ret

                xd = dates[ex_idx]
                n1, n2 = nearest_nifty(ed), nearest_nifty(xd)
                nr = ((n2 / n1 - 1.0) * 100.0) if (n1 and n2) else 0.0
                trades.append({
                    "symbol": sym, "year": ed[:4], "entry_date": ed, "exit_date": xd,
                    "hold_days": ex_idx - (i + 1), "regime": reg, "is_up": is_up,
                    "exit_reason": reason, "stock_ret_pct": round(sr, 2),
                    "nifty_ret_pct": round(nr, 2), "alpha_pct": round(sr - nr, 2),
                })
                i = ex_idx + 5
        return trades

    t_bt = time.time()
    print(f"\nRunning 10-year chronological forward backtest on {len(universe)} stocks...")
    combos = [
        ("V1_ALL_FIXED (baseline)",       dict(exit_mode="FIXED",    mode="V1_ALL")),
        ("V1_ALL_TRAILING",               dict(exit_mode="TRAILING", mode="V1_ALL")),
        ("V2_PANIC_OR_UP_FIXED",          dict(exit_mode="FIXED",    mode="V2_PANIC_OR_UPTREND")),
        ("V2_PANIC_OR_UP_TRAILING",       dict(exit_mode="TRAILING", mode="V2_PANIC_OR_UPTREND")),
        ("V2_PANIC_OR_UP_HYBRID_50_50",   dict(exit_mode="HYBRID",   mode="V2_PANIC_OR_UPTREND")),
        ("V2_PANIC_ONLY_HYBRID",          dict(exit_mode="HYBRID",   mode="V2_PANIC_ONLY")),
        ("V2_UPTREND_ONLY_HYBRID",        dict(exit_mode="HYBRID",   mode="V2_UPTREND_ONLY")),
        ("V2_WEEKLY_HYBRID_50_50",        dict(exit_mode="HYBRID",   mode="V2_PANIC_OR_UPTREND", weekly=True)),
    ]

    hdr = f"{'Strategy':<30} {'N':>5} {'Win%':>6} {'AvgRet':>7} {'Nifty%':>7} {'Alpha':>7} {'Beat%':>6} {'PF':>5} {'Hold':>5} {'MaxDD*':>7}"
    print(hdr)
    print("-" * len(hdr))
    saved = {}
    for label, kw in combos:
        tr = backtest(**kw)
        s = summarize(label, tr)
        saved[label] = {"summary": s, "count": len(tr)}
        print(f"{label:<30} {s['trades']:>5d} {s['win_rate_pct']:>5.1f}% {s['avg_ret_pct']:>+6.2f}% {s['avg_nifty_pct']:>+6.2f}% {s['avg_alpha_pct']:>+6.2f}% {s['beat_nifty_pct']:>5.1f}% {s['profit_factor']:>5.2f} {s['avg_hold_days']:>5.1f} {s['max_dd_10pct_alloc']:>6.2f}%")
        if label == "V2_PANIC_OR_UP_HYBRID_50_50":
            hybrid_trades = tr

    print(f"\nCompleted in {time.time()-t_bt:.1f}s")
    print("\nYEAR-BY-YEAR (V2_PANIC_OR_UP_HYBRID_50_50):")
    print(f"{'Year':<6} {'N':>5} {'Win%':>6} {'AvgRet':>7} {'Nifty%':>7} {'Alpha':>7} {'PF':>5}")
    for yr in sorted(set(t["year"] for t in hybrid_trades)):
        sub = [t for t in hybrid_trades if t["year"] == yr]
        gw = sum(t["stock_ret_pct"] for t in sub if t["stock_ret_pct"] > 0)
        gl = abs(sum(t["stock_ret_pct"] for t in sub if t["stock_ret_pct"] <= 0))
        pf = round(gw / gl, 2) if gl > 0 else 99.9
        print(f"{yr:<6} {len(sub):>5d} {sum(1 for t in sub if t['stock_ret_pct']>0)/len(sub)*100:>5.1f}% {sum(t['stock_ret_pct'] for t in sub)/len(sub):>+6.2f}% {sum(t['nifty_ret_pct'] for t in sub)/len(sub):>+6.2f}% {sum(t['alpha_pct'] for t in sub)/len(sub):>+6.2f}% {pf:>5.2f}")

    out_path = CACHE_DIR.parent / "backtest_10y_summary.json"
    out_path.write_text(json.dumps(saved, indent=2))
    print(f"\nSaved summary to {out_path}")


if __name__ == "__main__":
    main()
