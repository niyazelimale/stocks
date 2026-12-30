# Dual-Market Dashboard, Hosting & Mobile Guide

Operational guide for the **NSE | NASDAQ** Dual-Engine Dashboard (`Engine A: stocksntrends v1.1` + `Engine B: nse-stock-analyzer v2.4 STRICT F7`), covering the **hosted GitHub Pages site**, **local Mac workstation**, **news feed**, **LAN/Tailscale sync**, and **Android APK**.

**Live Hosted Dashboard:** **https://niyazelimale.github.io/stocks/**

> **Do I need to run anything on my MacBook?**
> **No** — for normal daily use, the hosted GitHub Pages site updates automatically every weekday after market close and installs directly as an offline-capable Android PWA over HTTPS.

---

## Mode Comparison

| Feature | Hosted GitHub Pages (Static PWA) | Local Workstation (`./run.sh`) | Android APK + Mac LAN Sync |
|---|---|---|---|
| **URL / App** | https://niyazelimale.github.io/stocks/ | `http://127.0.0.1:8787` | `dist/DualMarketScanner.apk` |
| **MacBook required?** | **No** (fully automated) | Yes | Yes (for sync; cached offline) |
| **OHLC / Scan refresh** | Weekdays `11:30 UTC` (5:00 PM IST) & `21:30 UTC`, plus manual **Run workflow** | On-demand (`Refresh` / `Re-Scan`) | Syncs latest Mac scan |
| **News feed** | Refreshed with each Actions run | Live 20m cache + manual refresh | Cached from Mac |
| **Portfolio storage** | Browser-local IndexedDB (per device) | SQLite (`data/portfolio.db`) | SQLite synced with offline queue |
| **Cross-device sync** | Manual **Export / Import JSON** | Single machine | Automatic over Wi-Fi / Tailscale |
| **Android install** | Chrome / Samsung Internet → **Install App** | Via Tailscale Serve HTTPS | Sideloaded APK (`adb install`) |
| **Calibration edits & CLI tools** | Read-only snapshot | Full control | View-only on phone |

### Trade-Offs of the Hosted Static Site

1. **Per-device browser storage:** Trades and settings logged on GitHub Pages stay in that browser's IndexedDB (phone and laptop do not auto-sync without a backend server). Use **Local Data → Export JSON / Import JSON** to back up or transfer trades between devices and before clearing browser site data.
2. **End-of-day updates (not live intraday):** Scans refresh on the weekday GitHub Actions schedule (`11:30 UTC` after NSE close, `21:30 UTC` after NASDAQ close). Trigger **GitHub → Actions → Deploy Static Dashboard to GitHub Pages → Run workflow** (~1 minute) anytime for an on-demand refresh, or use `./run.sh` locally.
3. **Strategy config & CLI tools stay local:** Permanently changing calibration VIX thresholds in the repo, running custom Python backtests, or using the Chrome-CDP X/Twitter MCP runs on your Mac.

---

## 1. Hosted Website & Android PWA (Zero Mac Setup)

### How Auto-Refresh Works
A GitHub Actions workflow ([`.github/workflows/deploy-pages.yml`](../.github/workflows/deploy-pages.yml)) runs on pushes to `main`, on weekday schedules (`11:30 UTC` and `21:30 UTC`), and on manual `workflow_dispatch`:

1. Caches and refreshes NSE (250 stocks) and NASDAQ-100 OHLC bars via Yahoo Finance.
2. Runs [`scripts/export_static_site.py`](../scripts/export_static_site.py) to execute scans, news fetching, and calibration audits.
3. Builds `app/web` with `VITE_BASE_PATH="/${REPO_NAME}/"` and `VITE_STATIC_MODE=1`.
4. Publishes `app/web/dist/` to GitHub Pages with HTTPS enabled.

Exported files live under `static-data/` (gitignored locally):
- `sync_bundle.json` — NSE & NASDAQ overviews, backtests, calibration snapshots, and news
- `stock/<MARKET>/<SYMBOL>.json` — per-symbol weekly/daily bars and Engine A/B details
- `meta.json` — generation timestamp and scanned symbol counts

> **CI note:** Because this repository uses Git's **`sha256`** object format, the workflow checks out `main` with `git clone --depth 1 --branch main` rather than `actions/checkout@v4` (which fails fetching raw 64-character SHA-256 commit hashes).

### Privacy Guarantee
`scripts/export_static_site.py` points `server.DB_PATH`, `calibrator.DB_PATH`, and scan caches at an **isolated temporary directory** and asserts that `open_trades` and `closed_trades` are empty before writing `sync_bundle.json`. Personal trades in `data/portfolio.db` are **never** read or published.

### Browser-Local Portfolio & Backup
- Buys, sells, trailing-SL edits, and capital settings logged on the hosted site persist in **IndexedDB** (`local_portfolio_v1`) across daily site updates.
- Open positions are automatically re-marked against each day's latest closing prices when a new snapshot loads.
- Open **Local Data** in the top bar to **Export JSON** (`dualmarket-portfolio-YYYY-MM-DD.json`) or **Import JSON** across devices/browsers.

### Installing as an Android PWA (No APK / No Tailscale)
1. Open **https://niyazelimale.github.io/stocks/** in Chrome or Samsung Internet on Android.
2. Tap **Install App** in the dashboard top bar (or browser menu → **Add to Home screen**).
3. Because GitHub Pages serves over HTTPS, the service worker (`app/web/public/sw.js`) caches the app shell for offline use and serves `static-data/` network-first so daily updates appear immediately.

### Local Static Preview Build
```bash
python3 scripts/export_static_site.py --out-dir app/web/public/static-data
VITE_BASE_PATH=/stocks/ VITE_STATIC_MODE=1 npm --prefix app/web run build
```
*(Delete `app/web/public/static-data` afterward so snapshots are not bundled into local `./run.sh` or Android APK builds.)*

---

## 2. Local Workstation (`./run.sh`)

Run the full Python HTTP + SQLite backend locally when you want live intraday refreshes, a persistent server-side journal (`data/portfolio.db`), or calibration changes.

```bash
./run.sh                          # Check calibration, build UI if missing, start on 127.0.0.1:8787 & open browser
./run.sh --refresh                # Refresh NSE & NASDAQ OHLC data from Yahoo Finance before starting
./run.sh --status                 # Print calibration status and reminders, then exit
./run.sh --calibrate ALL          # Run quantitative self-calibration (NSE, NASDAQ, or ALL) and exit
./run.sh --port 9000 --no-open    # Custom port without auto-opening a browser tab
./run.sh --lan                    # Bind 0.0.0.0:8787 for Android phone sync (prints LAN/Tailscale URL & PIN)
```

| Market | Currency | Index / Regime Gate | Cash ETF | Default Universe |
|---|---|---|---|---|
| **NSE** | INR (`₹`) | Nifty 50 (40-WMA) / India VIX ≥ `25` | `LIQUIDBEES` | 250 stocks (`app/nse_constituents.json`) |
| **NASDAQ** | USD (`$`) | NASDAQ-100 (40-WMA) / CBOE VIX ≥ `32` | `SGOV` | 100 stocks (`app/nasdaq100_constituents.json`) |

Quantitative self-calibration (`app/calibrator.py`) audits regime distributions, rolling 1Y/3Y profit factors (`WATCH` < `1.25`, `DRIFT_WARNING` < `1.00`), VIX panic threshold sweeps, and stale OHLC tickers, storing history in SQLite.

---

## 3. Relevant News Feed (`app/news_fetcher.py`)

Fetches, deduplicates, and prioritizes headlines as **`PORTFOLIO` > `SCANNER` > `MACRO`** using Yahoo Finance search and Google News RSS:
- **Caching:** 20-minute disk cache (`data/news_cache_nse.json`, `data/news_cache_nasdaq.json`); 15-minute in-memory per-symbol cache.
- **API:** `GET /api/news?market=NSE|NASDAQ&refresh=0|1` and `GET /api/news/stock/<SYMBOL>?market=NSE|NASDAQ&refresh=0|1`.
- **UI:** Dedicated **News** tab (category pills + search) and a **Latest `<SYMBOL>` News** panel inside **Chart & Analysis**.
- **CLI:** `python3 app/news_fetcher.py --market ALL --force`

---

## 4. Mac LAN / Tailscale Sync & Android Capacitor APK

Use this mode if you want automatic offline-queued sync between your phone and your Mac's `data/portfolio.db`:

1. Start the server in LAN mode on your Mac:
   ```bash
   ./run.sh --lan
   ```
   Binds `0.0.0.0:8787` and prints Wi-Fi LAN / Tailscale URLs plus a persistent 6-digit **Sync PIN** (stored in SQLite; override initial seed with `SYNC_PIN`). Non-localhost requests must pass `X-Sync-Pin`; localhost needs no PIN.
2. Offline trade/settings edits queue in IndexedDB (`pending_sync_ops`) with optimistic UI updates and replay idempotently (`applied_sync_ops`) via:
   - `GET /api/sync/info`
   - `PUT /api/sync/pin`
   - `GET /api/sync/bundle`
   - `POST /api/sync/push`
3. **Standalone HTTPS PWA via Tailscale (optional):** `tailscale serve --bg 8787`
4. **Build & install the Capacitor 9 Android APK (`com.dualmarket.scanner`):**
   ```bash
   ./scripts/build_apk.sh
   adb install -r dist/DualMarketScanner.apk
   ```
   Outputs the gitignored debug APK to `dist/DualMarketScanner.apk` (requires JDK 21 and Android SDK).

> **Security note:** `./run.sh --lan` serves cleartext HTTP protected by a 6-digit PIN and is intended **only** for trusted home Wi-Fi or private Tailscale networks.
