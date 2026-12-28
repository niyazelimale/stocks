# stocks

Quantitative equity research tools, agent skills, an X/Twitter Chrome-CDP MCP server, and a PostgreSQL call tracker for Indian (**NSE**) equities.

> **Disclaimer:** Everything in this repository is for **educational and quantitative research purposes only**. Nothing here constitutes personalized investment advice, SEBI-registered research, or a solicitation to buy or sell securities. Always do your own fundamental due diligence and manage risk carefully.

---

## Repository Layout

| Path | Description |
|---|---|
| [`.agents/skills/nse-stock-analyzer/`](./.agents/skills/nse-stock-analyzer/SKILL.md) | **NSE Stock Analyzer v2.2** — Zero-dependency Python CLI scanner (`analyzer.py`), walk-forward & 5-slot portfolio backtester (`backtest.py`), 10-year Nifty 50/Next 50/Midcap 150 study (`backtest_10y.py`), and [full backtest report](./.agents/skills/nse-stock-analyzer/references/backtest-report.md). |
| [`.agents/skills/rlnarayanan/`](./.agents/skills/rlnarayanan/SKILL.md) | **RL Narayanan (`@rlnarayanan`) Playbook** — Reverse-engineered swing vs compounder framework, India–EU FTA tariff arbitrage checklist, and oversold-flush scanner (`scanner.py`). |
| [`mcp/x-cdp-stocks-mcp/`](./mcp/x-cdp-stocks-mcp/README.md) | Zero-dependency Node.js 22+ stdio MCP server that reads logged-in X/Twitter posts via your local Chrome DevTools Protocol session and parses stock calls. |
| [`db/`](./db/README.md) | PostgreSQL schema (`calls`, `price_snapshots`, `watchlist_themes`, `v_calls_summary` view) and idempotent seed script for tracking `@rlnarayanan` calls and themes. |

---

## NSE Stock Analyzer v2.2 (Plain-English Guide)

A disciplined, rules-based mean-reversion workflow restricted to **NSE Large-Cap** stocks (**Nifty 50 + Nifty Next 50**). All scripts use **Python 3 standard library only** (zero `pip` dependencies).

### The 5-Gate Workflow

1. **Universe Filter (`Nifty 100` Only)**
   Focus exclusively on liquid **Nifty 50** and **Nifty Next 50** constituents. Midcaps and smallcaps are excluded because their dip-buying edge disappears after realistic Indian delivery costs.
2. **Market Regime Gate (`Nifty 50` + `India VIX`)**
   Determines both position-size scaling and whether `< 200-DMA` stocks are allowed.
3. **Corporate-Action Safety Gate (200-bar window)**
   Always check official corporate actions before acting on raw Bhavcopy data. `analyzer.py` automatically rejects stocks with non-positive closes, single-day drops `<= -20%`, or jumps `>= +50%` over the past 200 trading days (`REJECT_CA_DATA`), and warns on `(-20%, -15%]` drops in the last 63 days (possible 1:5 bonus or demerger).
4. **Technical Gate (`STRICT F7`)**
   Buys only genuinely oversold large-caps (`RSI(14) ∈ [22, 32]` and `>= 3.5%` below 20-DMA) when **either** India VIX signals market-wide panic (`>= 25`) **or** the stock remains in a long-term uptrend (`Close >= 200-DMA`). Extreme crashes (`RSI < 22`) and chasing (`RSI > 50` or `Close > 20-DMA`) are blocked.
5. **Fundamental Veto, Position Caps & Trailing-Stop Exit**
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
- **Portfolio Caps:** Max **5 concurrent positions**, max **1 per sector** (park idle cash in liquid funds).
- **Initial Stop-Loss:** `Entry - 2.0 × ATR(14)` (place a broker GTT order immediately on fill).
- **Breakeven Floor:** Move stop to `Entry × 1.002` (`+0.2%`) once price touches **`+6%`** (`BE(+6%)`).
- **Daily Trail & Time Stop:** Once armed, trail daily at `max(SL, highest_high - 2.0 × ATR(14))`; exit at close after **`60` trading days** if neither stop fires.

---

### Verified 10-Year Backtest Summary (`2017-01-02 → 2026-12-28`)

Run with realistic Indian delivery costs (**`30 bps/side` = `60 bps` round-trip**), `T+1` open entry, entry-day stop checks, gap-down stop fills (`min(SL, open)`), exit slippage on time stops, and `T+1` Nifty 50 open-to-close benchmark alignment.

#### Trade-Level (`STRICT F7 + Trailing Stop`, `99/100` Nifty 100 stocks)

| Bucket | Trades (10Y) | / Yr | Win % | Avg Ret | Nifty 50 | Alpha | PF | Hold (d) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **`Nifty Next 50`** | 391 | 39 | 47.8% | **+1.56%** | +0.61% | **+0.95%** | **1.48** | 13.6 |
| **`Nifty 50`** | 398 | 40 | 45.7% | **+1.04%** | +0.57% | **+0.47%** | **1.35** | 14.2 |
| **`Nifty 100` (Combined)** | 789 | 79 | 46.8% | **+1.30%** | +0.59% | **+0.71%** | **1.42** | 13.9 |
| *`Midcap 150` (excluded)* | *1,019* | *102* | *46.3%* | *+0.64%* | *+0.65%* | *-0.01%* | *1.20* | *12.2* |

#### Realistic 5-Slot / 1-Per-Sector Portfolio (`Nifty 100`, `₹5,00,000`, `30 bps/side`)

| Strategy / Benchmark | Final (INR) | Total % | CAGR % | Max DD % | Sharpe | Calmar | Avg Deployed |
|---|---:|---:|---:|---:|---:|---:|---:|
| 5-Slot Cash (`0%` idle) | ₹8,37,257 | +67.45% | +5.30% | -23.37% | 0.65 | 0.23 | 32.2% |
| **5-Slot Liquid (`6%` p.a. idle)** | **₹12,32,301** | **+146.40%** | **+9.45%** | **-15.29%** | **1.11** | **0.62** | 32.2% |
| Nifty 50 B&H (`^NSEI` price) | ₹15,49,650 | +209.93% | +12.00% | -38.44% | 0.80 | 0.31 | 100.0% |

> **Key Caveats (read the [full report](./.agents/skills/nse-stock-analyzer/references/backtest-report.md)):**
> - **Lower raw CAGR than Buy-and-Hold:** Idle cash sits uninvested `67.8%` of the time (`avg 2.31 / 5` slots). Its edge is **risk-adjusted** (`-15.29%` vs `-38.44%` Max DD with a 6% liquid fund), not beating Nifty 50 CAGR outright.
> - **Cost sensitivity & breakeven floor:** A `+0.2%` breakeven floor nets `~-0.4%` after `60 bps` round-trip costs, which lowers win rate from `57.5%` (at `15 bps/side`) to `47.1%` (at `30 bps/side`).
> - **Significant survivorship bias:** Backtesting 2026 index constituents omits collapsed historical names (e.g., Yes Bank, DHFL, Zee, Indiabulls HF).
> - **In-sample selection & taxes:** `2017–2022` vs `2023–2026` is a stability check (true OOS starts 2027), and short swings incur **20% STCG** tax vs **12.5% LTCG** on buy-and-hold.

---

### Quick Start

#### 1. Run the Full 10-Year Backtest (auto-fetches & caches NSE CSVs + Yahoo `.NS` data)

```bash
python3 -B .agents/skills/nse-stock-analyzer/scripts/backtest_10y.py \
  --out-json /tmp/backtest_10y_v22.json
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

### `@rlnarayanan` Playbook & Scanner
Codifies the two-speed horizon split (4–8 month swings vs multi-year compounders), tight closing-stop math, India–EU FTA tariff arbitrage checklist, and oversold-flush scanner. See [`.agents/skills/rlnarayanan/SKILL.md`](./.agents/skills/rlnarayanan/SKILL.md).

### `x-cdp-stocks-mcp` (Chrome CDP MCP Server)
Zero-dependency Node.js 22+ stdio MCP server connecting to your signed-in Google Chrome (`chrome://inspect/#remote-debugging`) to extract and decode X/Twitter stock calls without bypassing logins or CAPTCHAs. See [`mcp/x-cdp-stocks-mcp/README.md`](./mcp/x-cdp-stocks-mcp/README.md).

```bash
cd mcp/x-cdp-stocks-mcp && npm test
```

### PostgreSQL Call Tracker (`db/`)
Schema (`calls`, `price_snapshots`, `watchlist_themes`, `v_calls_summary`) and idempotent seed script for tracking `@rlnarayanan` calls and themes locally. See [`db/README.md`](./db/README.md).

---

## Prerequisites

- **NSE Stock Analyzer & Backtests:** Python `3.10+` (zero external dependencies; stdlib only).
- **X CDP MCP Server:** Node.js `22+` and Google Chrome with remote debugging enabled.
- **Call Tracker Database (optional):** PostgreSQL `15+`.