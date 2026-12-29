---
name: stocksntrends
description: >-
  Use this skill when the user wants to analyze NSE stocks using the pure
  price-action framework reverse-engineered from @stocksntrends (Stocks-n-Trends
  / Vikram Satyadev): weekly/monthly descending flag channels, 2-ZZ completion,
  2-full-week channel negation, dual wick-vs-body trendlines, and the
  Double-Top Neckline UNSAFE veto.
---

# Stocks-n-Trends (`@stocksntrends`) Weekly Price-Action Skill — v1.1

Applies the recurring pure price-action concepts observed from
[`https://x.com/stocksntrends`](https://x.com/stocksntrends) (and public
Stocks-n-Trends methodology) using strictly causal weekly OHLC geometry, locked
with **4 empirically validated 10-year guardrails**.

> **Disclaimer:** Educational and quantitative research only — never
> personalized investment advice. This skill was built from `@stocksntrends`'s
> 4 publicly visible Dec 29, 2026 X posts and public site summary (his Telegram
> group `t.me/stocksntrends` requires login).

## 1. Core Rules & v1.1 Guardrails
1. **Weekly Causal Pivots (Zero Look-Ahead):** Resamples daily bars to ISO
   weekly OHLC and detects alternating H/L pivots (`left=2, right=2, >=5%` swing).
2. **Double-Top Neckline `UNSAFE` Veto:** Two peaks within `6%` separated by a
   trough `>=10%` lower that closes below its neckline stay **`UNSAFE`** until
   **2 consecutive weekly closes exceed the top** — even on bounces above the
   neckline.
3. **Guardrail 1 — 40-WMA Regime & Trend Gate (`~200-DMA`):**
   - Requires **`Nifty 50 >= 40-WMA`** (otherwise `SKIP_BEAR_MARKET`) and
     **`Stock >= 40-WMA`** (otherwise `SKIP_BELOW_40WMA`) for breakouts.
4. **Guardrail 2 — Dual Wick + Body Channel Confirmation (Default ON):**
   - Descending flag after `>=20%` pole, `zz_count >= 2`, and **2 consecutive
     full weekly closes above BOTH wick-to-wick AND body-to-body upper
     trendlines** (use `--allow-wick-only` only for research comparison).
5. **Guardrail 3 — 5-Slot Portfolio Cap + 13W Relative Strength Ranking:**
   - **Max 5 concurrent positions** (20% capital/slot, capped by **1.5% risk/trade**,
     **max 1 per sector**). CLI automatically sorts leaders by **13-week RS vs
     Nifty 50** to fill empty slots.
   - Universe preference: prioritize **`Nifty 100`** (`Nifty Next 50` sweet spot);
     fill remaining slots from `Nifty 250` midcaps only when all guardrails pass.
6. **Guardrail 4 — Hard Stop + Trail (`WEEKLY_ATR_TRAIL`, Default):**
   - Initial `ATR_SL`: **`Close - 2.0 × Weekly_ATR(14)`** (never run Zero SL).
   - Move SL to **breakeven (`+0.3%`)** once peak reaches **`+10%`** (`BE(+10%)`).
   - Trail weekly at **`peak - 2.0 × Weekly_ATR(14)`** (max hold `52` weeks).
7. **Reversal Watch (`Option 1: body` / `Option 2: wick`):** Flags
   `REVERSAL_WATCH` when `zz_count >= 2` and price pulls back near the lower
   parallel channel support (without being `UNSAFE` or in a bear market).

## 2. Usage

### Analyze Stocks (Weekly Price-Action Verdicts)
```bash
python3 .agents/skills/stocksntrends/scripts/snt_analyzer.py \
  --nifty NIFTY50.json --capital 500000 --max-slots 5 STOCK1.json STOCK2.json
python3 .agents/skills/stocksntrends/scripts/snt_analyzer.py --json --nifty NIFTY50.json STOCK1.json
python3 .agents/skills/stocksntrends/scripts/snt_analyzer.py --as-of 2026-12-24 --nifty NIFTY50.json STOCK1.json
```

Verdicts (priority order):
- `BREAKOUT_CONFIRMED` — `>=2 ZZ`, `2` full weekly closes above **both** wick & body upper channels, `Nifty >= 40-WMA`, `Stock >= 40-WMA`, not `UNSAFE`.
- `REVERSAL_WATCH` — `>=2 ZZ`, pulling back into lower channel body/wick watch zone.
- `FLAG_FORMING_WAIT` — Active descending channel, `<2 ZZ` or not yet negated for 2 full weeks.
- `SKIP_BELOW_40WMA` — Breakout blocked by Guardrail 1 (stock below its 40-WMA).
- `SKIP_BEAR_MARKET` — Breakout/watch blocked by Guardrail 1 (`Nifty 50` below 40-WMA).
- `UNSAFE_DOUBLE_TOP` — **Hard veto:** do not buy, even on neckline bounces.
- `NEUTRAL` — No active flag or double-top structure.

### Run the 10-Year Walk-Forward Backtest
```bash
python3 .agents/skills/stocksntrends/scripts/snt_backtest_10y.py \
  --data-dir path/to/yf_10y --out-json backtest_summary.json
```

## 3. 10-Year Backtest Highlights (`2017–2026`, 247 Stocks)
See [backtest-report.md](./references/backtest-report.md) for full tables:
- **`UNSAFE` veto A/B proof:** Filtered **1,693** breakdown traps, raised alpha **`+1.53% → +2.04%`**, lifted PF **`1.90 → 1.97`**, and cut sequential Max DD **`-85.33% → -55.48%`**.
- **Guardrail 1 + 2 (`Nifty>40W + Stock>40W + Body&Wick`):** Highest alpha (**`+2.41%`**), **`PF 1.94`**, and 5-slot portfolio simulation jumped from `+16.05% →` **`+17.26%` CAGR** (vs Nifty 50 `+12.16%`) with **`-22.70%` Max DD** and only **`16.3` trades/yr**.
- **Best market-cap bucket (`#3`):** **`Nifty Next 50`** (`64.1%` win, **`+5.23%` avg ret, `+3.58%` alpha, `PF 2.14`, `-21.65%` Max DD**).
- **Honest "Zero Stop Loss" warning:** Higher average return (`+7.03%`, `PF 2.26`), but **worst single trade was `-70.6%`** (vs `-34.0%` with `WEEKLY_ATR_TRAIL`). Always use hard ATR stops.

## 4. Validation Checklist
- Always verify major multi-year Double Top necklines on a **TradingView Monthly/Weekly chart** (short 2–3 year windows can miss older tops like `DLF`).
- Check `CHANNEL_SENSITIVE` flags whenever wick and body channel projections differ.
- Pair `BREAKOUT_CONFIRMED` with `WEEKLY_ATR_TRAIL` and **max 5 concurrent positions** (1.5% max risk per trade, max 1/sector).
- Combine with `nse-stock-analyzer` (`Nifty 100 + F7` oversold dips) via the unified weekly orchestrator [`scripts/weekly_orchestrator.py`](../../../scripts/weekly_orchestrator.py) (`SHARED_SWITCHER` + `LIQUIDBEES` cash parking).
