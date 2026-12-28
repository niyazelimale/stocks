---
name: nse-stock-analyzer
description: >-
  Use this skill when the user wants a disciplined, multi-gate technical and risk
  analysis of NSE Nifty 100 large-cap stocks using the v2.2 F7 gate, Nifty 50 and
  India VIX market regime, 200-bar corporate-action safety check, 2x ATR trailing
  stop with +6% breakeven floor, fixed 1% risk / 20% capped position sizing, and
  chronological portfolio backtesting against Nifty 50.
---

# NSE Stock Analyzer v2.2 (`Nifty 100` + `STRICT F7` + Trailing Stop)

Use this skill for disciplined, quantitative mean-reversion analysis of **NSE Large-Cap**
equities (`Nifty 50` + `Nifty Next 50`) using zero-dependency Python 3 scripts:
[analyzer.py](./scripts/analyzer.py), [backtest.py](./scripts/backtest.py), and
[backtest_10y.py](./scripts/backtest_10y.py).

**Verified 10-Year Backtest (`2017-01-02 → 2026-12-28`, `9.98 yrs`, `30 bps/side` costs):**
- **Trade-Level (`STRICT F7` + Trailing Stop, `T+1` open entry, gap-down fills):**
  - **`Nifty Next 50`:** `391` (`39/yr`) | `47.8%` win | **`+1.56%` avg ret** | **`+0.95%` alpha** | **`PF 1.48`** | `-30.95%` SeqDD
  - **`Nifty 50`:** `398` (`40/yr`) | `45.7%` win | **`+1.04%` avg ret** | **`+0.47%` alpha** | **`PF 1.35`** | `-35.11%` SeqDD
  - **`Nifty 100`:** `789` (`79/yr`) | `46.8%` win | **`+1.30%` avg ret** | **`+0.71%` alpha** | **`PF 1.42`** | `-55.18%` SeqDD
  - *vs `Midcap 150`: `+0.64%` avg ret, `-0.01%` alpha, `PF 1.20`.*
- **Realistic 5-Slot / 1-Per-Sector Portfolio (`Nifty 100`, `₹5,00,000`, `30 bps/side`):**
  - **Pure Cash (`0%` idle):** `+67.45%` (`+5.30%` CAGR) | `-23.37%` Max DD | Sharpe `0.65` | `32.2%` avg deployed
  - **Liquid Fund (`6%` p.a. idle):** `+146.40%` (`+9.45%` CAGR) | **`-15.29%` Max DD** | **Sharpe `1.11`** | **Calmar `0.62`**
  - *vs `Nifty 50` B&H (`^NSEI` price): `+209.93%` (`+12.00%` CAGR) | `-38.44%` Max DD | Sharpe `0.80` | Calmar `0.31`.*

> **Honest Limitations:** Current (2026) index constituents introduce **significant survivorship bias**
> for dip-buying strategies (collapsed historical names like Yes Bank, DHFL, Zee, and Indiabulls HF are absent).
> Parameters were selected on historical data (`2017–2022` vs `2023–2026` is a stability check, not true OOS),
> and live delivery equity incurs ~20% STCG tax on short swings. Educational and research use only — never
> personalized investment advice.

## 1. Data Inputs & Prerequisites

- **Primary source:** `nse-bhavcopy` MCP (`get_stock_history`, `get_corporate_actions`) if connected.
- **Fallback (no MCP needed):** Yahoo Finance `.NS` JSON cache created by running [backtest_10y.py](./scripts/backtest_10y.py) (cached in `/tmp/nse_stock_analyzer_yf_cache`) or user-supplied JSON files.
- **Official NSE constituent CSVs:**
  - Nifty 50: `https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv`
  - Nifty Next 50: `https://www.niftyindices.com/IndexConstituent/ind_niftynext50list.csv`
- **Minimum history:** **`>= 200` trading days** per stock and Nifty 50 for the 200-DMA gate (`analyzer.py` never silently falls back to 50-DMA).
- **Accepted JSON schema** (keys are case-insensitive; dates normalized from `YYYY-MM-DD`, `DD-MM-YYYY`, `DD-MMM-YYYY`, or `YYYY/MM/DD`; duplicates deduplicated keeping latest row):
  ```json
  {
    "symbol": "RELIANCE",
    "data": [
      {"date": "2026-12-28", "open": 1225.0, "high": 1234.5, "low": 1218.0, "close": 1229.3, "volume": 8450000}
    ]
  }
  ```
  A bare JSON array of row objects is also accepted (symbol inferred from filename).

## 2. Mandatory 5-Gate Workflow

1. **Universe Filter — `Nifty 100` Only**
   - Restrict scans to **`Nifty 50` + `Nifty Next 50`** (drop mid/small caps).

2. **Market Regime Gate (`Nifty 50` + `India VIX`)**
   - `PANIC_OPPORTUNITY` (`VIX >= 25`): **1.0× size** — *only regime allowing `< 200-DMA` oversold bounces.*
   - `BULL_RISK_ON` (`Nifty >= 50 & 200-DMA`, `VIX < 25`): **1.0× size** — *`UPTREND` dips (`>= 200-DMA`) only.*
   - `SIDEWAYS_NEUTRAL` (`VIX < 25`): **0.75× size** — *`UPTREND` dips (`>= 200-DMA`) only.*
   - `BEAR_DEFENSIVE` (`Nifty < 50 & 200-DMA`, `VIX < 25`): **0.5× size** — *`UPTREND` dips (`>= 200-DMA`) only.*
   - All three `VIX < 25` regimes strictly block `< 200-DMA` stocks.

3. **Corporate-Action Safety Gate (200-bar window)**
   - Run `get_corporate_actions(symbol)` (or verify exchange filings) before acting on raw Bhavcopy data.
   - [analyzer.py](./scripts/analyzer.py) auto-rejects non-positive closes, single-day drops `<= -20%`, or jumps `>= +50%` across the full **200-bar** lookback as `REJECT_CA_DATA`, and emits a soft `ca_warning` on drops in `(-20%, -15%]` over the last 63 bars (1:5 bonus / demerger risk).

4. **v2.2 `STRICT F7` Technical Gate ([analyzer.py](./scripts/analyzer.py))**
   ```bash
   python3 .agents/skills/nse-stock-analyzer/scripts/analyzer.py \
     --nifty NIFTY50.json --vix INDIAVIX.json \
     --capital 500000 --risk-pct 1.0 --max-alloc-pct 20.0 \
     STOCK1.json STOCK2.json
   ```
   All 10 hard verdict codes (evaluated top-to-bottom):
   - `REJECT_CA_DATA` — 200-bar corporate-action distortion or non-positive close.
   - `SKIP_CHASE` — `RSI(14) > 50` or `Close > 20-DMA`.
   - `SKIP_BULL_KNIFE` — `< 200-DMA` during `BULL_RISK_ON`.
   - `SKIP_INSUFFICIENT_HISTORY` — `< 200` bars when `VIX < 25`.
   - `SKIP_DOWNTREND` — `< 200-DMA` when `VIX < 25`.
   - `SKIP_EXTREME_CRASH` — `RSI(14) < 22` (severe falling-knife risk).
   - `HIGH_CONVICTION` — `RSI(14) ∈ [22, 32]`, `<= -3.5%` vs 20-DMA, **`VIX >= 25` AND `>= 200-DMA`**.
   - `BUY_SETUP` — `RSI(14) ∈ [22, 32]`, `<= -3.5%` vs 20-DMA, **`VIX >= 25` OR `>= 200-DMA`**.
   - `WATCH_EARLY` — `RSI(14) ∈ (32, 38]` and `<= -2.5%` vs 20-DMA (eligible regime/trend).
   - `NO_TRADE` — Otherwise does not meet entry criteria.

5. **Fundamental Veto + Portfolio Caps + Trailing-Stop Exit**
   - Manual check: positive PAT/OCF, manageable D/E, stable promoter holding, no earnings within 3 trading days.
   - **Position sizing cap:** `min(1% risk × regime_mult / (2 × ATR14), 20% capital × regime_mult / Entry)`. Lines hitting the allocation cap are marked `*` in CLI output.
   - **Portfolio cap:** **Max 5 concurrent positions** (max 1 per sector; park idle cash in liquid funds / arbitrage funds).
   - **Trailing-Stop Exit (default):**
     - Recalculate `InitSL`, `BE(+6%)`, and `Qty` from the actual `T+1` open fill price.
     - Initial `SL`: `Entry - 2.0 × ATR(14)` (place broker GTT immediately at entry).
     - Arm **breakeven floor (`+0.2%`)** once price hits **`+6%`** (`breakeven_trigger`). *(Note: at `60 bps` round-trip costs, a `+0.2%` floor nets `~-0.4%`, reducing win rate vs gross.)*
     - Trail `SL` daily at **`max(SL, highest_high - 2.0 × ATR(14))`** (max hold **`60` trading days**).

## 3. Backtesting Commands

```bash
# Ad-hoc trade-level + 5-slot portfolio backtest on local JSON files
python3 .agents/skills/nse-stock-analyzer/scripts/backtest.py \
  --nifty NIFTY50.json --vix INDIAVIX.json --slippage-bps 30 STOCK1.json STOCK2.json

# Full reproducible 10-year Nifty 50 / Next 50 / Midcap 150 study (auto-fetches & caches)
python3 .agents/skills/nse-stock-analyzer/scripts/backtest_10y.py --out-json /tmp/backtest_10y_v22.json
```

See [backtest-report.md](./references/backtest-report.md) for all 4 verified tables, methodology fixes, exit breakdowns, and out-of-sample cautions.

## 4. Validation Checklist (Before Responding)

- Confirm no `Date mismatch` warnings between stock, Nifty 50, and India VIX quote dates (`<= 3` calendar days apart).
- Confirm `bars >= 200` for every candidate evaluated (do not override `SKIP_INSUFFICIENT_HISTORY`).
- Confirm corporate actions were checked (especially on any `ca_warning` or `REJECT_CA_DATA`).
- Verify fundamental veto items (PAT/OCF, D/E, promoter holding, earnings blackout >= 3 days).
- Verify capped position sizing (`alloc_pct <= 20%`, max 5 open slots, max 1 per sector) and remind the user to recalculate stop/qty at actual `T+1` open.
- Include the educational/research-only disclaimer.
