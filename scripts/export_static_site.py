#!/usr/bin/env python3
"""
Privacy-safe static snapshot exporter for GitHub Pages deployment.

Runs the Dual-Market (NSE | NASDAQ) scanner, optional OHLC refresh, optional
self-calibration audit, and news fetcher against an ISOLATED temporary SQLite
database so personal trades in `data/portfolio.db` are NEVER read or published.

Outputs compact JSON into `--out-dir` (default: `app/web/public/static-data`):
  - sync_bundle.json             Full NSE + NASDAQ overviews, backtests, news (empty portfolio)
  - stock/<MARKET>/<SYMBOL>.json Chart bars + Engine A/B detail per scanned symbol
  - meta.json                    Generation timestamp and scanned symbol counts

Usage:
  python3 scripts/export_static_site.py --out-dir app/web/public/static-data
  python3 scripts/export_static_site.py --refresh --with-calibration --out-dir app/web/public/static-data
  python3 scripts/export_static_site.py --skip-news --out-dir app/web/public/static-data
"""

from __future__ import annotations

import argparse
import datetime as dtmod
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "app"))

import calibrator  # noqa: E402
import news_fetcher  # noqa: E402
import server  # noqa: E402


def _write_json(path: Path, data: Any) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    path.write_text(raw, encoding="utf-8")
    return len(raw.encode("utf-8"))


def _empty_news(market: str) -> Dict[str, Any]:
    return {
        "ok": True,
        "market": market,
        "fetched_at": "",
        "counts": {"total": 0, "portfolio": 0, "scanner": 0, "macro": 0},
        "portfolio_symbols": [],
        "scanner_symbols": [],
        "items": [],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Export privacy-safe static site snapshot for GitHub Pages")
    ap.add_argument(
        "--out-dir",
        default=str(REPO_ROOT / "app" / "web" / "public" / "static-data"),
        help="Output directory for exported static JSON files",
    )
    ap.add_argument("--refresh", action="store_true", help="Refresh NSE & NASDAQ OHLC data from Yahoo Finance first")
    ap.add_argument("--with-calibration", action="store_true", help="Run calibration audit for both markets")
    ap.add_argument("--skip-news", action="store_true", help="Skip live news fetching (offline mode)")
    args = ap.parse_args()

    out_dir = Path(args.out_dir).resolve()
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    total_bytes = 0
    markets_meta: Dict[str, Dict[str, Any]] = {}

    with tempfile.TemporaryDirectory(prefix="stocks_static_export_") as tmp:
        tmp_path = Path(tmp)
        isolated_db = tmp_path / "portfolio.db"

        # Isolate SQLite DB and scan caches so personal data is never touched or leaked.
        server.DB_PATH = isolated_db
        calibrator.DB_PATH = isolated_db
        server.MARKETS["NSE"]["scan_cache"] = tmp_path / "latest_scan_nse.json"
        server.MARKETS["NASDAQ"]["scan_cache"] = tmp_path / "latest_scan_nasdaq.json"
        server.init_db()

        if args.refresh:
            for m in ("NSE", "NASDAQ"):
                print(f"[{m}] Refreshing OHLC data from Yahoo Finance...")
                res = server.refresh_ohlc_data(m)
                print(
                    f"[{m}] Refresh done: {res.get('stocks_updated', 0)}/{res.get('stocks_total', 0)} "
                    f"(idx={res.get('index_updated')}, vix={res.get('vix_updated')}, fx={res.get('fx_updated')}, "
                    f"{res.get('elapsed_sec', 0)}s)"
                )

        if args.with_calibration:
            for m in ("NSE", "NASDAQ"):
                try:
                    print(f"[{m}] Running calibration audit...")
                    cal_res = calibrator.run_calibration(m)
                    print(f"[{m}] Calibration status: ok={cal_res.get('ok')} health={cal_res.get('health_status')}")
                except Exception as exc:
                    print(f"[{m}] Calibration skipped due to error: {exc}", file=sys.stderr)

        news_by_market: Dict[str, Dict[str, Any]] = {}
        for m in ("NSE", "NASDAQ"):
            print(f"[{m}] Running full scan...")
            scan = server.run_full_scan(market=m, force=True)
            if not scan.get("ok"):
                raise RuntimeError(f"{m} scan failed: {scan.get('error')}")
            print(
                f"[{m}] Scanned {scan['counts']['scanned']} stocks "
                f"(as_of={scan['as_of_date']}, A={scan['counts']['engine_a_breakouts']}, "
                f"B={scan['counts']['engine_b_f7_setups']})"
            )

            if args.skip_news:
                news_by_market[m] = _empty_news(m)
            else:
                try:
                    print(f"[{m}] Fetching market news...")
                    # Use isolated cache path inside temp dir to avoid mutating local data/news_cache_*.json
                    orig_data_dir = news_fetcher.DATA_DIR
                    news_fetcher.DATA_DIR = tmp_path
                    try:
                        news_by_market[m] = server.build_market_news(m, force=True)
                    finally:
                        news_fetcher.DATA_DIR = orig_data_dir
                    print(f"[{m}] News fetched: {news_by_market[m].get('counts', {}).get('total', 0)} headlines")
                except Exception as exc:
                    print(f"[{m}] News fetch skipped due to error: {exc}", file=sys.stderr)
                    news_by_market[m] = _empty_news(m)

        bundle = server.build_sync_bundle(include_news=False)
        bundle["static_mode"] = True
        for m in ("NSE", "NASDAQ"):
            bundle["markets"][m]["news"] = news_by_market[m]
            ov = bundle["markets"][m]["overview"]
            # Defensive assertion: never publish personal trade data.
            if ov["open_trades"] or ov["closed_trades"]:
                raise RuntimeError(f"Privacy guard triggered: non-empty trades detected for {m}!")

        total_bytes += _write_json(out_dir / "sync_bundle.json", bundle)

        for m in ("NSE", "NASDAQ"):
            ov = bundle["markets"][m]["overview"]
            scanned = ov["scan"]["all_scanned"]
            exported_count = 0
            for row in scanned:
                sym = str(row["symbol"]).strip().upper()
                detail = server.get_stock_detail(m, sym)
                if detail.get("ok"):
                    total_bytes += _write_json(out_dir / "stock" / m / f"{sym}.json", detail)
                    exported_count += 1
            markets_meta[m] = {
                "as_of_date": ov["scan"]["as_of_date"],
                "scanned": exported_count,
            }
            print(f"[{m}] Exported {exported_count} stock detail JSON files")

    meta = {
        "generated_at": dtmod.datetime.now(dtmod.UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "static_mode": True,
        "markets": markets_meta,
    }
    total_bytes += _write_json(out_dir / "meta.json", meta)

    size_mb = total_bytes / (1024 * 1024)
    print(f"Static export complete: {out_dir} ({size_mb:.2f} MB total)")


if __name__ == "__main__":
    main()
