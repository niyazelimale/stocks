# stocks

Quantitative equity research tools, agent skills, a dual-market (**NSE** | **NASDAQ**) web dashboard with offline-first PWA / Android Capacitor companion app, an X/Twitter Chrome-CDP MCP server, and a PostgreSQL call tracker.

> **Disclaimer:** Everything in this repository is for **educational and quantitative research purposes only**. Nothing here constitutes personalized investment advice, SEBI-registered research, or a solicitation to buy or sell securities. Always do your own fundamental due diligence and manage risk carefully.

---

## Repository Layout

| Path | Description |
|---|---|
| [`docs/STRATEGY-PLAYBOOK.md`](./docs/STRATEGY-PLAYBOOK.md) | **Strategy Verdict & Execution Playbook** — Final comparison across `v2.4`, `@rlnarayanan`, and passive benchmarks, Core + Satellite allocation templates, stop-loss matrix, checklists, and copy-paste CLI workflows. |
| [`app/`](./app/) & [`run.sh`](./run.sh) | **Dual-Market (`NSE | NASDAQ`) Web Dashboard** — Python HTTP/SQLite server (`server.py`), self-calibration engine (`calibrator.py`), prioritized news fetcher (`news_fetcher.py`), React + Vite frontend (`app/web/`), offline-first PWA, and Capacitor Android wrapper (`app/web/android/`). |
| [`scripts/`](./scripts/) | `weekly_orchestrator.py` (unified Engine A + B weekly switcher with `LIQUIDBEES` cash parking), `export_static_site.py` (privacy-safe GitHub Pages JSON snapshot exporter), `build_apk.sh` (Android debug APK builder), and `start_app.sh` launcher wrapper. |
| [`.agents/skills/stocksntrends/`](./.agents/skills/stocksntrends/SKILL.md) | **Stocks-n-Trends (`@stocksntrends`) v1.1 (Engine A)** — Causal weekly price-action analyzer (`snt_analyzer.py`), 10-year walk-forward backtester (`snt_backtest_10y.py`), and proof report. |
| [`.agents/skills/nse-stock-analyzer/`](./.agents/skills/nse-stock-analyzer/SKILL.md) | **NSE Stock Analyzer v2.4 (Engine B)** — Zero-dependency Python CLI scanner (`analyzer.py`), walk-forward & 5-slot portfolio backtester (`backtest.py`), 10-year survivorship-free Point-in-Time `Nifty 100` study (`backtest_10y.py`), and [full backtest report](./.agents/skills/nse-stock-analyzer/references/backtest-report.md). |
| [`.agents/skills/rlnarayanan/`](./.agents/skills/rlnarayanan/SKILL.md) | **RL Narayanan (`@rlnarayanan`) Playbook** — Reverse-engineered swing vs compounder framework, India–EU FTA tariff arbitrage checklist, and oversold-flush scanner (`scanner.py`). |
| [`mcp/x-cdp-stocks-mcp/`](./mcp/x-cdp-stocks-mcp/README.md) | Zero-dependency Node.js 22+ stdio MCP server that reads logged-in X/Twitter posts via your local Chrome DevTools Protocol session and parses stock calls. |
| [`db/`](./db/README.md) | PostgreSQL schema (`calls`, `price_snapshots`, `watchlist_themes`, `v_calls_summary` view) and idempotent seed script for tracking `@rlnarayanan` calls and themes. |

---

## Dual-Market Web Dashboard, News & Android Sync

A local-first **NSE** and **NASDAQ** dashboard pairing Engine A (`stocksntrends v1.1`) and Engine B (`nse-stock-analyzer v2.4 STRICT F7`) with portfolio tracking, candlestick charts, quantitative self-calibration, a prioritized news feed, and offline-capable Android access.

### Quick Launch (`./run.sh`)

```bash
./run.sh                          # Check calibration, build UI if missing, start on 127.0.0.1:8787 & open browser
./run.sh --refresh                # Refresh NSE & NASDAQ OHLC data from Yahoo Finance before starting
./run.sh --status                 # Print calibration status and reminders, then exit
./run.sh --calibrate ALL          # Run quantitative self-calibration (NSE, NASDAQ, or ALL) and exit
./run.sh --port 9000 --no-open    # Custom port without auto-opening a browser tab
```

### Relevant News Feed

`app/news_fetcher.py` fetches, deduplicates, and prioritizes headlines as **`PORTFOLIO` > `SCANNER` > `MACRO`** using Yahoo Finance search and Google News RSS (20-minute disk cache in `data/news_cache_nse.json` / `data/news_cache_nasdaq.json`; 15-minute in-memory per-symbol cache).

- **API:** `GET /api/news?market=NSE|NASDAQ&refresh=0|1` and `GET /api/news/stock/<SYMBOL>?market=NSE|NASDAQ&refresh=0|1`.
- **UI:** Dedicated **News** tab (category pills + headline/ticker search) and a **Latest `<SYMBOL>` News** panel inside **Chart & Analysis**.
- **CLI:** `python3 app/news_fetcher.py --market ALL --force`

### Offline-First PWA & Mac Sync

The frontend caches both markets' overviews, backtests, and news in IndexedDB (`dualmarket_offline_v1`) with a service worker shell (`app/web/public/sw.js`, skipped inside the native Capacitor WebView). When the Mac server is unreachable, the app falls back to the cached snapshot and queues offline trade/settings mutations in `pending_sync_ops` with optimistic UI updates, replaying them idempotently (`applied_sync_ops` table in `data/portfolio.db`) on the next sync.

- **Start LAN sync mode on Mac:**
  ```bash
  ./run.sh --lan
  ```
  Binds `0.0.0.0:8787`, prints Wi-Fi LAN / Tailscale URLs and the persistent 6-digit Sync PIN (stored in SQLite; override initial seed with `SYNC_PIN`). Non-localhost API requests must send `X-Sync-Pin`; localhost requests do not require a PIN.
- **Sync endpoints:** `GET /api/sync/info`, `PUT /api/sync/pin`, `GET /api/sync/bundle`, `POST /api/sync/push`.
- **Standalone Android PWA (HTTPS):** `tailscale serve --bg 8787`, then open the Tailscale HTTPS URL on Android Chrome / Samsung Internet and tap **Install App** / **Add to Home screen**.
- **Security note:** `--lan` serves cleartext HTTP with PIN authentication and is intended only for trusted home Wi-Fi or private Tailscale networks.

### Android APK (`Capacitor`)

```bash
./scripts/build_apk.sh
adb install -r dist/DualMarketScanner.apk
```

Builds the Vite bundle, syncs the Capacitor 9 Android project (`com.dualmarket.scanner`), compiles the debug APK via Gradle, and outputs the gitignored artifact to `dist/DualMarketScanner.apk`.

### GitHub Pages Static Deployment

A GitHub Actions workflow ([`.github/workflows/deploy-pages.yml`](./.github/workflows/deploy-pages.yml)) publishes a static snapshot of the dashboard to GitHub Pages (`https://<username>.github.io/<repo>/`) with daily weekday refreshes after NSE (`11:30 UTC`) and NASDAQ (`21:30 UTC`) closes, plus manual **Run workflow** triggers.

- **One-time setup:** In GitHub go to **Settings → Pages → Build and deployment → Source: GitHub Actions**.
- **Privacy guarantee:** `scripts/export_static_site.py` runs against an isolated temporary SQLite database and scan cache — personal trades in `data/portfolio.db` are never read or published.
- **Browser-local portfolio:** Trades and settings logged on the hosted site stay in that browser's IndexedDB (with **Export JSON / Import JSON** backup inside **Local Data**).
- **HTTPS PWA:** Because GitHub Pages serves over HTTPS, the service worker and **Install App** work directly on Android without Tailscale Serve.
- **Local static preview build:**
  ```bash
  python3 scripts/export_static_site.py --out-dir app/web/public/static-data
  VITE_BASE_PATH=/stocks/ VITE_STATIC_MODE=1 npm --prefix app/web run build
  ```

---

## NSE Stock Analyzer v2.4 (Plain-English Guide)

A disciplined, rules-based mean-reversion workflow restricted to **NSE Large-Cap** stocks (**`Nifty 100` primary**: `Nifty 50` + `Nifty Next 50`; `Nifty 50` optional low-DD variant). All scripts use **Python 3 standard library only** (zero `pip` dependencies).

### The 5-Gate Workflow

1. **Universe Filter (`Nifty 100` Primary)**
   On survivorship-free Point-in-Time historical data (`2017–2026`), **`Nifty 100`** outperformed `Nifty 50` alone (`+9.19%` vs `+8.16%` CAGR, `PF 1.41` vs `1.38`, `Sh(6%) 0.41` vs `0.36`). Use `Nifty 50` alone only if targeting smaller drawdowns (`-11.79%`) with lower return. Midcaps and smallcaps are excluded.
2. **Market Regime Gate (`Nifty 50` + `India VIX`)**
   Determines both position-size scaling and whether `< 200-DMA` stocks are allowed.
3. **Corporate-Action Safety Gate (200-bar window)**
   Always check official corporate actions before acting on raw Bhavcopy data. `analyzer.py` automatically rejects stocks with non-positive closes, single-day drops `<= -20%`, or jumps `>= +50%` over the past 200 trading days (`REJECT_CA_DATA`), and warns on `(-20%, -15%]` drops in the last 63 days (possible 1:5 bonus or demerger).
4. **Technical Gate (`STRICT F7`)**
   Buys only genuinely oversold large-caps (`RSI(14) ∈ [22, 32]` and `>= 3.5%` below 20-DMA) when **either** India VIX signals market-wide panic (`>= 25`) **or** the stock remains in a long-term uptrend (`Close >= 200-DMA`). Extreme crashes (`RSI < 22`) and chasing (`RSI > 50` or `Close > 20-DMA`) are blocked.
5. **Fundamental Veto, Position Caps & Trailing-Stop Exit (`+1.0%` BE)**
   Manually confirm positive PAT/OCF, manageable debt, stable promoter holding, and **no earnings within 3 trading days**. Enter at the next day's open (`T+1`), recalculate stop and share count at actual fill, and manage exits strictly by trailing stop.

### Market Regimes

| Regime | Condition | Size Multiplier | Allows `< 200-DMA`? |
|---|---|---:|---|
| `PANIC_OPPORTUNITY` | `India VIX >= 25` | `1.0×` | **Yes** (market-wide selloff) |
| `BULL_RISK_ON` | `Nifty >= 50 & 200-DMA`, `VIX < 25` | `1.0×` | No (`UPTREND` dips only) |
| `SIDEWAYS_NEUTRAL` | Mixed Nifty DMAs, `VIX < 25` | `0.75×` | No (`UPTREND` dips only) |
| `BEAR_DEFENSIVE` | `Nifty < 50 & 200-DMA`, `VIX < 25` | `0.5×` | No (`UPTREND` dips only) |

### Verdict Codes (`analyzer.py`)

| Verdict | Meaning |
|---|---|
| `HIGH_CONVICTION` | `RSI ∈ [22, 32]`, `<= -3.5%` vs 20-DMA, **`VIX >= 25` AND `>= 200-DMA`** |
| `BUY_SETUP` | `RSI ∈ [22, 32]`, `<= -3.5%` vs 20-DMA, **`VIX >= 25` OR `>= 200-DMA`** |
| `WATCH_EARLY` | `RSI ∈ (32, 38]` and `<= -2.5%` vs 20-DMA in an eligible regime/trend |
| `SKIP_EXTREME_CRASH` | `RSI < 22` — blocked as severe falling-knife risk |
| `SKIP_BULL_KNIFE` | `< 200-DMA` while Nifty is in `BULL_RISK_ON` |
| `SKIP_DOWNTREND` | `< 200-DMA` when `VIX < 25` |
| `SKIP_INSUFFICIENT_HISTORY` | `< 200` trading days available and `VIX < 25` |
| `SKIP_CHASE` | `RSI > 50` or `Close > 20-DMA` |
| `REJECT_CA_DATA` | Unadjusted split/bonus/reverse-split anomaly or non-positive close in last 200 bars |
| `NO_TRADE` | Does not meet setup thresholds |

### Risk, Position Sizing & Trailing-Stop Rules

- **Position Sizing:** `Qty = floor(min(1% risk × mult / (2 × ATR14), 20% capital × mult / Entry))` (lines hitting the 20% cap are marked `*` in CLI output).
- **Portfolio Caps:** Max **5 concurrent positions**, max **1 per NSE industry**, and **max 1 per business group / conglomerate** (e.g., Adani, Tata, Bajaj). Park idle cash in liquid/arbitrage funds (or `NIFTYBEES` if targeting full equity exposure).
- **Initial Stop-Loss:** `Entry - 2.0 × ATR(14)` (place a broker GTT order immediately on fill).
- **Breakeven Floor (`+1.0%`):** Move stop to `breakeven_floor` (`Entry × 1.010`, **`+1.0%`**) once price touches **`+6%`** (`BE(+6%)`) — clears `60 bps` round-trip delivery costs at `30 bps/side`.
- **Daily Trail & Time Stop:** Once armed, trail daily at `max(SL, highest_high - 2.0 × ATR(14))`; exit at close after **`60` trading days** if neither stop fires.

---

### Survivorship-Free 10-Year Backtest (`2017-01-02 → 2026-12-28`, `v2.4`)

Uses bundled CC0 historical NSE membership ([`nifty100-history-2017-2026.csv`](./.agents/skills/nse-stock-analyzer/references/nifty100-history-2017-2026.csv), `167/172` historical `Nifty 100` loaded), **`30 bps/side`** Indian delivery friction, locked-circuit entry/exit guards, delisting forced exits, **`+1.0%` breakeven floor**, and **Indian `Rf = 6%` excess Sharpe**.

#### Honest Benchmark Comparison (`₹5,00,000`, `30 bps/side`, Pre-Tax)

| Strategy / Benchmark | Final (INR) | Total % | CAGR % | Max DD % | Sh(6%) | Calmar | Win % | PF | Avg Deployed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`N100 True-PIT` (`Liq 6%`)** | **₹12,03,128** | **+140.63%** | **+9.19%** | -16.24% | 0.41 | 0.57 | 53.2% | 1.41 | 33.2% |
| `N100 True-PIT` (`Cash 0%`) | ₹8,27,072 | +65.41% | +5.17% | -22.63% | -0.03 | 0.23 | 53.2% | 1.40 | 33.2% |
| `N50 True-PIT` (`Liq 6%`) | ₹10,94,163 | +118.83% | +8.16% | -11.79% | 0.36 | 0.69 | 49.4% | 1.38 | 24.1% |
| `N100 True-PIT` + `NIFTYBEES` | ₹17,58,523 | +251.70% | +13.42% | -33.38% | 0.50 | 0.40 | 53.2% | 1.46 | 33.2% |
| **`Passive 32% N50 TRI~ + 68% Liq`** | ₹11,17,111 | +123.42% | +8.38% | **-11.64%** | **0.52** | **0.72** | N/A | N/A | 32.0% |
| `Nifty 50 B&H` (`^NSEI` Price) | ₹15,49,650 | +209.93% | +12.00% | -38.44% | 0.44 | 0.31 | N/A | N/A | 100.0% |
| **`Nifty 50 TRI Proxy` (`~+1.35%/yr`)** | **₹17,66,488** | **+253.30%** | **+13.47%** | -38.29% | **0.52** | 0.35 | N/A | N/A | 100.0% |

> **What the Survivorship-Free Audit Revealed (read the [full report](./.agents/skills/nse-stock-analyzer/references/backtest-report.md)):**
> - **2026 lists overstated returns badly:** Using today's `2026` constituents inflated `Nifty 50` by **`+2.47%/yr`** (`+10.63%` vs `+8.16%` True-PIT; `PF 1.66` vs `1.38`) and flipped the winner from `Nifty 50` back to **`Nifty 100`**.
> - **Unconstrained trade-level alpha is `0.00%`:** Across all `826` historical `Nifty 100` trades, average return was `+0.58%` vs `+0.58%` Nifty (`PF 1.19`). `2017–2022` was flat (`PF 1.04`, `-0.27%` alpha), while `2023–2026` drove most gains (`PF 1.61`, `+12.93%` vs `+8.67%` Nifty Price).
> - **Simple passive still edges it on risk-adjusted Sharpe & taxes:** With India's `Rf = 6%` (instead of `0%`), passive **`32% N50 TRI~ + 68% Liq`** (`Sh 0.52`, `-11.64%` DD) and **`Nifty 50 TRI~`** (`Sh 0.52`, `+13.47%` CAGR) both match or beat active `STRICT F7` **before taxes** — and short swings pay **20% STCG** vs **12.5% LTCG** on buy-and-hold.
> - **Remaining data limits:** 4 merged symbols (`GSKCONS`, `HDFC`, `MINDTREE`, `PEL`) are missing on Yahoo Finance, and true out-of-sample begins forward from **2027**.

### Strategy Verdict & Recommended Playbook

- **Best systematic active strategy (`Nifty 100`):** **`nse-stock-analyzer v2.4`** clearly outperforms the reverse-engineered `RLN Oversold Flush` scanner (`+9.19%` vs `+2.48%–6.51%` CAGR, `-16.24%` vs `-22.2% to -45.6%` max DD over 10 years, and `+2.21%` vs `-4.0% to -15.5%` in 2026).
- **Best overall after Indian taxes:** **Core + Satellite** — hold **70–80%** in low-cost passive index (`NIFTYBEES` / Nifty 50) + liquid/arbitrage funds (`12.5%` deferred LTCG), and keep **20–30%** as an active satellite using `@rlnarayanan` frameworks for *what to research* and `v2.4` for *anti-chase, sizing, and risk control*.
- **Stop-loss rule by stock type:** Use `v2.4`'s **`2×ATR` trail (`+1.0%` BE @ `+6%`)** on `Nifty 100` swings, and RLN's **`7%` weekly-close stop** on volatile mid/small-cap cyclicals (never the `0.75%` tight closing stop, which stops out `~78–79%` of trades).

Read the full operational guide, allocation templates, daily/weekly checklists, and copy-paste CLI workflows in **[`docs/STRATEGY-PLAYBOOK.md`](./docs/STRATEGY-PLAYBOOK.md)**.

---

### Quick Start

#### 1. Run the Full 10-Year Backtest (auto-fetches & caches NSE CSVs + Yahoo `.NS` data)

```bash
python3 -B .agents/skills/nse-stock-analyzer/scripts/backtest_10y.py \
  --out-json /tmp/backtest_10y_v24.json
```

#### 2. Scan Individual Stocks (using cached or custom JSON files)

```bash
CACHE=/tmp/nse_stock_analyzer_yf_cache
python3 -B .agents/skills/nse-stock-analyzer/scripts/analyzer.py \
  --nifty "$CACHE/NIFTY50.json" \
  --vix "$CACHE/INDIAVIX.json" \
  --capital 500000 --risk-pct 1.0 --max-alloc-pct 20.0 \
  "$CACHE/RELIANCE.json" "$CACHE/HDFCBANK.json" "$CACHE/TCS.json"
```

Add `--json` for machine-readable output or `--as-of YYYY-MM-DD` to inspect a historical snapshot.

#### 3. Backtest a Custom Basket of Stocks

```bash
CACHE=/tmp/nse_stock_analyzer_yf_cache
python3 -B .agents/skills/nse-stock-analyzer/scripts/backtest.py \
  --nifty "$CACHE/NIFTY50.json" \
  --vix "$CACHE/INDIAVIX.json" \
  --slippage-bps 30 \
  "$CACHE/RELIANCE.json" "$CACHE/HDFCBANK.json" "$CACHE/TCS.json"
```

#### Input JSON Format

Keys are case-insensitive; dates support `YYYY-MM-DD`, `DD-MM-YYYY`, `DD-MMM-YYYY`, and `YYYY/MM/DD`. Provide at least **200 trading days** per stock and Nifty 50.

```json
{
  "symbol": "RELIANCE",
  "data": [
    {
      "date": "2026-12-28",
      "open": 1225.0,
      "high": 1234.5,
      "low": 1218.0,
      "close": 1229.3,
      "volume": 8450000
    }
  ]
}
```

---

## Other Components

### `@stocksntrends` v1.1 & Weekly Orchestrator
Engine A causal weekly price-action framework (`snt_analyzer.py`, `snt_backtest_10y.py`) enforcing 40-WMA regime/trend gates, dual wick + body descending-channel breakouts, Double-Top Neckline `UNSAFE` vetoes, 13-week RS ranking across 5 slots, and `WEEKLY_ATR_TRAIL` stops. Combined with Engine B (`v2.4 F7`) and `LIQUIDBEES` cash parking via [`scripts/weekly_orchestrator.py`](./scripts/weekly_orchestrator.py). See [`.agents/skills/stocksntrends/SKILL.md`](./.agents/skills/stocksntrends/SKILL.md).

### `@rlnarayanan` Playbook & Scanner
Codifies the two-speed horizon split (4–8 month swings vs multi-year compounders), tight closing-stop math, India–EU FTA tariff arbitrage checklist, and oversold-flush scanner (`scanner.py` uses a fixed `63`-bar rolling 3M high, row validation, and portable transactional PostgreSQL upserts via `psql` on `PATH`; India–EU FTA NSE tickers corrected to `PDSL`, `BHARATFORG`, and `GVT&D`). See [`.agents/skills/rlnarayanan/SKILL.md`](./.agents/skills/rlnarayanan/SKILL.md).

### `x-cdp-stocks-mcp` (Chrome CDP MCP Server)
Zero-dependency Node.js 22+ stdio MCP server connecting to your signed-in Google Chrome (`chrome://inspect/#remote-debugging`) to extract and decode X/Twitter stock calls without bypassing logins or CAPTCHAs. See [`mcp/x-cdp-stocks-mcp/README.md`](./mcp/x-cdp-stocks-mcp/README.md).

```bash
cd mcp/x-cdp-stocks-mcp && npm test
```

### PostgreSQL Call Tracker (`db/`)
Schema (`calls`, `price_snapshots`, `watchlist_themes`, `v_calls_summary`) and idempotent seed script for tracking `@rlnarayanan` calls and themes locally. See [`db/README.md`](./db/README.md).

---

## Prerequisites

- **Dual-Market Web Dashboard & News Fetcher:** Python `3.11+` (uses `datetime.UTC`; stdlib only, optional `requests`) and Node.js `22+`.
- **Standalone CLI Analyzers & Backtests:** Python `3.10+` (zero external dependencies; stdlib only).
- **Android APK Build (optional):** JDK 21 (`brew install openjdk@21`) and Android SDK (`ANDROID_HOME`).
- **X CDP MCP Server:** Node.js `22+` and Google Chrome with remote debugging enabled.
- **Call Tracker Database (optional):** PostgreSQL `15+`.