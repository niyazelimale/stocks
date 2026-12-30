# stocks

Quantitative equity research tools, agent skills, and a dual-market (**NSE** | **NASDAQ**) scanner & portfolio dashboard hosted live on **GitHub Pages** — plus local workstation, offline-first PWA, Android Capacitor APK, Chrome-CDP X/Twitter MCP, and PostgreSQL tracker options.

> **Disclaimer:** Everything in this repository is for **educational and quantitative research purposes only**. Nothing here constitutes personalized investment advice, SEBI-registered research, or a solicitation to buy or sell securities. Always do your own fundamental due diligence and manage risk carefully.

---

## Live Dashboard

**[https://niyazelimale.github.io/stocks/](https://niyazelimale.github.io/stocks/)** — **no MacBook or local setup required.**

GitHub Actions automatically refreshes NSE & NASDAQ scans, charts, news, and calibration snapshots every weekday after market close (`11:30 UTC` / 5:00 PM IST and `21:30 UTC`), and installs on Android as an offline-capable PWA over HTTPS. Your personal `data/portfolio.db` is never read or published; trades logged on the hosted site stay in your browser's IndexedDB with **Local Data → Export / Import JSON** backup.

---

## How to Use (3 Modes at a Glance)

| Mode | Best For | Mac Required? | Details |
|---|---|---:|---|
| **Hosted Website & Android PWA** | Daily scans, charts, news, and single-device portfolio tracking | **No** | End-of-day weekday auto-refresh; per-device IndexedDB storage ([guide](./docs/DASHBOARD-AND-HOSTING.md#1-hosted-website--android-pwa-zero-mac-setup)) |
| **Local Workstation (`./run.sh`)** | Live intraday refreshes, SQLite journal, self-calibration edits, phone LAN sync | Yes | Runs Python + SQLite locally with optional `./run.sh --lan` & Android APK ([guide](./docs/DASHBOARD-AND-HOSTING.md#2-local-workstation-runsh)) |
| **CLI Scanners, Backtests & Skills** | Survivorship-free research, custom baskets, X/Twitter MCP, Postgres tracking | Yes | Zero-dep Python stdlib analyzers + Node 22 MCP ([guide](./docs/NSE-ANALYZER-V24.md)) |

---

## Quick Start

### 1. Hosted Website / Phone PWA (Zero Setup)
Open **[https://niyazelimale.github.io/stocks/](https://niyazelimale.github.io/stocks/)** in any browser. On Android Chrome or Samsung Internet, tap **Install App** (or **Add to Home screen**) to use it like a native offline app. Trigger an off-schedule refresh anytime via **Actions → Deploy Static Dashboard to GitHub Pages → Run workflow**.

### 2. Local Workstation (Live Data & SQLite Journal)
```bash
./run.sh                # Check calibration, build UI if needed, start on 127.0.0.1:8787
./run.sh --refresh      # Pull latest NSE & NASDAQ OHLC data before starting
./run.sh --lan          # Enable Wi-Fi / Tailscale phone sync with 6-digit Sync PIN
```

### 3. CLI 10-Year Backtest & Weekly Orchestrator
```bash
# Survivorship-free 10-year Nifty 100 STRICT F7 study (zero pip dependencies)
python3 -B .agents/skills/nse-stock-analyzer/scripts/backtest_10y.py \
  --out-json /tmp/backtest_10y_v24.json

# X/Twitter Chrome-CDP MCP tests
cd mcp/x-cdp-stocks-mcp && npm test
```

---

## Documentation & Repository Layout

| Path | Description |
|---|---|
| [`docs/DASHBOARD-AND-HOSTING.md`](./docs/DASHBOARD-AND-HOSTING.md) | **Dashboard, Hosting & Mobile Guide** — GitHub Pages auto-refresh, trade-offs, browser-local backup, `./run.sh`, news feed, LAN/Tailscale sync, and Android APK build. |
| [`docs/STRATEGY-PLAYBOOK.md`](./docs/STRATEGY-PLAYBOOK.md) | **Strategy Verdict & Execution Playbook** — Final comparison across `v2.4`, `@rlnarayanan`, and passive benchmarks, Core + Satellite templates, checklists, and CLI workflows. |
| [`docs/NSE-ANALYZER-V24.md`](./docs/NSE-ANALYZER-V24.md) | **NSE Stock Analyzer v2.4 Guide** — 5-gate workflow, market regimes, verdict codes, trailing-stop rules, 10Y Point-in-Time audit, and CLI examples. |
| [`app/`](./app/) & [`run.sh`](./run.sh) | **Dual-Market (`NSE | NASDAQ`) Dashboard** — `server.py`, `calibrator.py`, `news_fetcher.py`, constituent lists, React + Vite UI (`app/web/`), PWA, and Capacitor Android app (`app/web/android/`). |
| [`scripts/`](./scripts/) | `export_static_site.py` (privacy-safe Pages exporter), `weekly_orchestrator.py` (Engine A + B switcher), `build_apk.sh` (Android debug APK), `start_app.sh`. |
| [`.agents/skills/stocksntrends/`](./.agents/skills/stocksntrends/SKILL.md) | **Stocks-n-Trends (`@stocksntrends`) v1.1 (Engine A)** — Causal weekly price-action analyzer, 10Y walk-forward backtester, and proof report. |
| [`.agents/skills/nse-stock-analyzer/`](./.agents/skills/nse-stock-analyzer/SKILL.md) | **NSE Stock Analyzer v2.4 (Engine B)** — `STRICT F7` CLI scanner, backtester, historical `Nifty 100` PIT CSV, and [backtest report](./.agents/skills/nse-stock-analyzer/references/backtest-report.md). |
| [`.agents/skills/rlnarayanan/`](./.agents/skills/rlnarayanan/SKILL.md) | **RL Narayanan (`@rlnarayanan`) Playbook** — Swing vs compounder framework, India–EU FTA checklist, and oversold-flush scanner (`scanner.py`). |
| [`mcp/x-cdp-stocks-mcp/`](./mcp/x-cdp-stocks-mcp/README.md) | Zero-dependency Node.js 22+ stdio MCP server reading logged-in X/Twitter posts via local Chrome DevTools Protocol. |
| [`db/`](./db/README.md) | PostgreSQL schema (`calls`, `price_snapshots`, `watchlist_themes`, `v_calls_summary`) and seed script for tracking `@rlnarayanan` calls. |

---

## Research & Strategy Highlights

- **Best systematic active strategy (`Nifty 100`):** `nse-stock-analyzer v2.4` outperformed the reverse-engineered `RLN Oversold Flush` scanner (`+9.19%` vs `+2.48%–6.51%` CAGR, `-16.24%` vs `-22.2% to -45.6%` max DD over `2017–2026`). See [`docs/NSE-ANALYZER-V24.md`](./docs/NSE-ANALYZER-V24.md).
- **Survivorship bias mattered:** Using `2026` constituents overstated `Nifty 50` by `+2.47%/yr` (`+10.63%` vs `+8.16%` True-PIT).
- **After Indian taxes, passive + active satellite wins:** Hold **70–80%** in low-cost passive index (`NIFTYBEES` / Nifty 50) + liquid/arbitrage funds (`12.5%` LTCG) and keep **20–30%** as an active satellite. See [`docs/STRATEGY-PLAYBOOK.md`](./docs/STRATEGY-PLAYBOOK.md).
- **Engine A + Engine B pairing:** `stocksntrends v1.1` (weekly breakouts with `UNSAFE` double-top veto) and `v2.4 STRICT F7` (oversold dips) combine cleanly via [`scripts/weekly_orchestrator.py`](./scripts/weekly_orchestrator.py).

---

## Prerequisites

- **Hosted Website & Android PWA:** Any modern browser (no local installs required).
- **Local Web Dashboard & News Fetcher:** Python `3.11+` (`datetime.UTC`; stdlib only, optional `requests`) and Node.js `22+`.
- **Standalone CLI Analyzers & Backtests:** Python `3.10+` (stdlib only).
- **Android APK Build (optional):** JDK 21 (`brew install openjdk@21`) and Android SDK (`ANDROID_HOME`).
- **X CDP MCP Server:** Node.js `22+` and Google Chrome with remote debugging enabled.
- **Call Tracker Database (optional):** PostgreSQL `15+`.
