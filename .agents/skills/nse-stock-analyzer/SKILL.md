---
name: nse-stock-analyzer
description: >-
  Use this skill when the user wants a rigorous, backtested, multi-gate technical
  and risk analysis of NSE stocks (entry scoring, market regime via Nifty 50 and
  India VIX, corporate-action distortion check, ATR-based stop-loss, 20-DMA/RSI-60
  exit plan, fixed 1% risk position sizing, and walk-forward backtest against
  Nifty 50).
---

# NSE Stock Analyzer v2.1 (`Nifty 100` + `F7` + Trailing Stop)

Use this skill for disciplined, survivorship-aware analysis of **NSE Large-Cap**
equities (`Nifty 50` + `Nifty Next 50`) using `nse-bhavcopy` data and the
bundled zero-dependency Python scripts.

**10-Year Backtest Proof (`2017–2026`, `STRICT F7` + Trailing Stop):**
- **`Nifty Next 50` (Sweet Spot):** `38/yr` | **`62.2%` win** | **`+2.09%` avg ret** | **`+1.44%` alpha** | **`PF 1.74`** | **`-6.16%` max DD**
- **`Nifty 50` (Safest Core):** `39/yr` | **`60.2%` win** | **`+1.65%` avg ret** | **`+1.29%` alpha** | **`PF 1.63`** | **`-8.63%` max DD**
- **`Nifty 100` (Combined):** `77/yr` | **`61.2%` win** | **`+1.87%` avg ret** | **`+1.36%` alpha** | **`PF 1.69`** | **`-9.17%` max DD**
- *vs `Midcap 150`: lower return (`+1.30%`), lower PF (`1.45`), higher DD (`-11.64%`).*

> **Disclaimer:** Educational and quantitative research only — never personalized
> investment advice. Cap concurrent positions at **max 5 slots** (max 1 per sector)
> and park idle cash in liquid funds / `NIFTYBEES`.

## 1. Mandatory 5-Gate Workflow

1. **Universe Filter — `Nifty 100` Only**
   - Restrict scans to **`Nifty 50` + `Nifty Next 50`** (drop mid/small caps).

2. **Market Regime Gate (`Nifty 50` + `India VIX`)**
   - `PANIC_OPPORTUNITY` (`VIX >= 25`): **1.0× size** *(highest-edge regime)*
   - `BULL_RISK_ON` (`Nifty >= 50 & 200-DMA`): **1.0× size** *only for `UPTREND` dips (`>= 200-DMA`)*
   - `SIDEWAYS_NEUTRAL`: **0.75× size**
   - `BEAR_DEFENSIVE`: **0.5× size**

3. **Corporate-Action Safety Gate**
   - Run `get_corporate_actions(symbol)` before acting on raw Bhavcopy data.
   - `analyzer.py` auto-rejects single-day drops `<= -20%` as `REJECT_CA_DATA`.

4. **v2.1 `F7` Technical Gate (`analyzer.py`)**
   ```bash
   python3 .agents/skills/nse-stock-analyzer/scripts/analyzer.py \
     --nifty NIFTY50.json --vix INDIAVIX.json --capital 500000 STOCK1.json STOCK2.json
   ```
   Hard verdict rules:
   - `HIGH_CONVICTION` — `RSI(14) ∈ [22, 32]`, `<= -3.5%` vs 20-DMA, **AND** `VIX >= 25` **AND** `>= 200-DMA`
   - `BUY_SETUP` — `RSI(14) ∈ [22, 32]`, `<= -3.5%` vs 20-DMA, **AND** (`VIX >= 25` **OR** `>= 200-DMA`)
   - `SKIP_BULL_KNIFE` — **Blocked:** lone crash (`< 200-DMA`) during `BULL_RISK_ON`
   - `SKIP_DOWNTREND` — **Blocked:** `< 200-DMA` when `VIX < 25`
   - `SKIP_CHASE` — **Blocked:** `RSI(14) > 50` or `Close > 20-DMA`

5. **Fundamental Veto + Portfolio Caps + Trailing-Stop Exit**
   - Manual check: positive PAT/OCF, manageable D/E, stable promoter holding, no earnings within 3 days.
   - **Portfolio cap:** **Max 5 concurrent positions** (20% capital / 1% risk each; max 1 per sector → ~2–4 trades/month in practice).
   - **Trailing Stop Exit (default):**
     - Initial `SL`: `Entry - 2.0 × ATR(14)` (broker GTT immediately at entry).
     - Move `SL` to **breakeven (`+0.2%`)** once price hits **`+6%`** (`breakeven_trigger`).
     - Trail `SL` daily at **`highest_high - 2.0 × ATR(14)`** (max hold `60` trading days).

## 2. Empirical Proof
See [backtest-report.md](./references/backtest-report.md) for the full 249-stock
`v1 vs v2` comparison and out-of-sample cautions.
