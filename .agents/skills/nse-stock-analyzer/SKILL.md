---
name: nse-stock-analyzer
description: >-
  Use this skill when the user wants a disciplined, multi-gate technical and risk
  analysis of NSE Nifty 100 large-cap stocks using the v2.4 STRICT F7 gate,
  Nifty 50 and India VIX market regime, 200-bar corporate-action safety check,
  2x ATR trailing stop with +1.0% breakeven floor (armed at +6%), fixed 1% risk /
  20% capped position sizing, and survivorship-free Point-in-Time portfolio
  backtesting against Nifty 50 Price, Nifty 50 TRI, and matched-exposure passive
  benchmarks.
---

# NSE Stock Analyzer v2.4 (`Nifty 100` Point-in-Time + `STRICT F7` + `+1.0%` BE)

Use this skill for disciplined, quantitative mean-reversion analysis of **NSE Large-Cap**
equities (**`Nifty 100` primary**: `Nifty 50` + `Nifty Next 50`; `Nifty 50` optional low-DD
variant) using zero-dependency Python 3 scripts:
[analyzer.py](./scripts/analyzer.py), [backtest.py](./scripts/backtest.py), and
[backtest_10y.py](./scripts/backtest_10y.py).

**Survivorship-Free 10-Year Point-in-Time Backtest (`2017-01-02 → 2026-12-28`, `9.98 yrs`, `30 bps/side`, `+1.0%` BE, Indian `Rf = 6%` Sharpe):**
- Uses bundled CC0 historical NSE membership ([nifty100-history-2017-2026.csv](./references/nifty100-history-2017-2026.csv), `167/172` historical `Nifty 100` loaded; `4` merged: `GSKCONS`, `HDFC`, `MINDTREE`, `PEL`, plus `VAML` `<260` bars).
- **5-Slot / 1-Per-Sector Portfolio (`₹5,00,000`, `30 bps/side`):**
  - **`Nifty 100` True-PIT (`Liq 6%`):** **`+140.63%` (`+9.19%` CAGR)** | `-16.24%` Max DD | **`Sh(6%) 0.41`** | Calmar `0.57` | `53.2%` win | `PF 1.41` (`33.2%` avg deployed)
  - **`Nifty 100` True-PIT (`Cash 0%`):** `+65.41%` (`+5.17%` CAGR) | `-22.63%` Max DD | `Sh(6%) -0.03` | Calmar `0.23` | `53.2%` win | `PF 1.40`
  - **`Nifty 50` True-PIT (`Liq 6%`):** `+118.83%` (`+8.16%` CAGR) | `-11.79%` Max DD | `Sh(6%) 0.36` | Calmar `0.69` | `49.4%` win | `PF 1.38` (`24.1%` avg deployed)
  - **`Nifty 100` True-PIT + `NIFTYBEES` Overlay:** `+251.70%` (`+13.42%` CAGR) | `-33.38%` Max DD | `Sh(6%) 0.50` | Calmar `0.40`
  - *Benchmarks:* **`Passive 32% N50 TRI~ + 68% Liq 6%`**: `+123.42%` (`+8.38%` CAGR) | `-11.64%` DD | **`Sh(6%) 0.52`** | Calmar `0.72` • **`Nifty 50 TRI~` (`+1.35%/yr` div)**: `+253.30%` (`+13.47%` CAGR) | `-38.29%` DD | **`Sh(6%) 0.52`** • **`Nifty 50` Price (`^NSEI`)**: `+209.93%` (`+12.00%` CAGR) | `-38.44%` DD | `Sh(6%) 0.44`.
- **Honest Trade-Level Reality (`Nifty 100` True-PIT, `826` trades):** `52.9%` win | `+0.58%` avg ret | `+0.58%` Nifty | **`+0.00%` alpha** | **`PF 1.19`**.

> **Bottom-Line Honesty:** After removing survivorship bias (`2026-Static` inflated `Nifty 50` by **`+2.47%/yr`**!) and using India's `Rf = 6%` Sharpe, **`STRICT F7` is an effective risk-managed mean-reversion overlay** (especially strong in `2023–2026`: `+12.93%` vs `+8.67%` Nifty Price, `-9.55%` DD, `Sh(6%) 0.83`), **NOT a proven alpha machine over passive `Nifty 50 TRI` or `32/68` passive after taxes** (`20%` STCG vs `12.5%` LTCG). Educational and quantitative research only — never personalized investment advice.

## 1. Data Inputs & Prerequisites

- **Primary source:** `nse-bhavcopy` MCP (`get_stock_history`, `get_corporate_actions`) if connected.
- **Fallback (no MCP needed):** Yahoo Finance `.NS` JSON cache created by running [backtest_10y.py](./scripts/backtest_10y.py) (cached in `/tmp/nse_stock_analyzer_yf_cache`) or user-supplied JSON files.
- **Official NSE constituent CSVs (live scans):**
  - Nifty 50: `https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv`
  - Nifty Next 50: `https://www.niftyindices.com/IndexConstituent/ind_niftynext50list.csv`
- **Historical membership (backtests):** [nifty100-history-2017-2026.csv](./references/nifty100-history-2017-2026.csv) (CC0 1.0, exact `50/50/100` cardinality across `2017–2026`).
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

1. **Universe Filter — `Nifty 100` Primary (`Nifty 50` + `Nifty Next 50`)**
   - On survivorship-free Point-in-Time data, **`Nifty 100`** beats `Nifty 50` alone (`+9.19%` vs `+8.16%` CAGR, `PF 1.41` vs `1.38`, `Sh(6%) 0.41` vs `0.36`). Use `Nifty 50` alone only if targeting lower drawdown (`-11.79%`) with lower return. Drop mid/small caps.

2. **Market Regime Gate (`Nifty 50` + `India VIX`)**
   - `PANIC_OPPORTUNITY` (`VIX >= 25`): **1.0× size** — *only regime allowing `< 200-DMA` oversold bounces.*
   - `BULL_RISK_ON` (`Nifty >= 50 & 200-DMA`, `VIX < 25`): **1.0× size** — *`UPTREND` dips (`>= 200-DMA`) only.*
   - `SIDEWAYS_NEUTRAL` (`VIX < 25`): **0.75× size** — *`UPTREND` dips (`>= 200-DMA`) only.*
   - `BEAR_DEFENSIVE` (`Nifty < 50 & 200-DMA`, `VIX < 25`): **0.5× size** — *`UPTREND` dips (`>= 200-DMA`) only.*
   - All three `VIX < 25` regimes strictly block `< 200-DMA` stocks.

3. **Corporate-Action Safety Gate (200-bar window)**
   - Run `get_corporate_actions(symbol)` (or verify exchange filings) before acting on raw Bhavcopy data.
   - [analyzer.py](./scripts/analyzer.py) auto-rejects non-positive closes, single-day drops `<= -20%`, or jumps `>= +50%` across the full **200-bar** lookback as `REJECT_CA_DATA`, and emits a soft `ca_warning` on drops in `(-20%, -15%]` over the last 63 bars (1:5 bonus / demerger risk).

4. **v2.4 `STRICT F7` Technical Gate ([analyzer.py](./scripts/analyzer.py))**
   ```bash
   python3 -B .agents/skills/nse-stock-analyzer/scripts/analyzer.py \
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

5. **Fundamental Veto + Portfolio Caps + Trailing-Stop Exit (`+1.0%` BE)**
   - Manual check: positive PAT/OCF, manageable D/E, stable promoter holding, no earnings within 3 trading days.
   - **Position sizing cap:** `min(1% risk × regime_mult / (2 × ATR14), 20% capital × regime_mult / Entry)`. Lines hitting the allocation cap are marked `*` in CLI output.
   - **Portfolio cap:** **Max 5 concurrent positions**, **max 1 per NSE industry**, and **max 1 per business group / conglomerate** (e.g., do not stack Adani, Tata, or Bajaj group names simultaneously). **Always park idle cash in liquid/arbitrage funds** (or `NIFTYBEES` if targeting full equity beta).
   - **Trailing-Stop Exit (default):**
     - Recalculate `InitSL`, `BE(+6%)`, `breakeven_floor` (`+1.0%`), and `Qty` from the actual `T+1` open fill price.
     - Initial `SL`: `Entry - 2.0 × ATR(14)` (place broker GTT immediately at entry).
     - Arm **`breakeven_floor` (`+1.0%`)** once price hits **`+6%`** (`breakeven_trigger`). *(Clears `60 bps` round-trip delivery costs at `30 bps/side`.)*
     - Trail `SL` daily at **`max(SL, highest_high - 2.0 × ATR(14))`** (max hold **`60` trading days**).

## 3. Backtesting Commands

```bash
# Ad-hoc trade-level + 5-slot portfolio backtest on local JSON files
python3 -B .agents/skills/nse-stock-analyzer/scripts/backtest.py \
  --nifty NIFTY50.json --vix INDIAVIX.json --slippage-bps 30 STOCK1.json STOCK2.json

# Full reproducible 10-year survivorship-free Point-in-Time study (auto-fetches & caches)
python3 -B .agents/skills/nse-stock-analyzer/scripts/backtest_10y.py --out-json /tmp/backtest_10y_v24.json
```

See [backtest-report.md](./references/backtest-report.md) for all 4 verified v2.4 tables, survivorship-bias quantification, circuit/delisting diagnostics, and limitations.

## 4. Validation Checklist (Before Responding)

- Confirm no `Date mismatch` warnings between stock, Nifty 50, and India VIX quote dates (`<= 3` calendar days apart).
- Confirm `bars >= 200` for every candidate evaluated (do not override `SKIP_INSUFFICIENT_HISTORY`).
- Confirm corporate actions were checked (especially on any `ca_warning` or `REJECT_CA_DATA`).
- Verify fundamental veto items (PAT/OCF, D/E, promoter holding, earnings blackout >= 3 days).
- Verify capped position sizing (`alloc_pct <= 20%`, max 5 open slots, max 1 per NSE industry **and** business group) and cite both `breakeven_trigger` (`+6%`) and `breakeven_floor` (`+1.0%`) to recalculate at actual `T+1` open.
- Include the educational/research-only disclaimer.
