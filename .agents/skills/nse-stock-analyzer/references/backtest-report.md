# NSE Stock Analyzer v2.2 — Reproducible 10-Year Backtest Report

**Window:** `2017-01-02 → 2026-12-28` (`9.98` years, `2015-11-02` warmup for full 200-DMA history)
**Data:** Yahoo Finance `.NS` split/bonus/dividend-adjusted daily OHLC (`IST` timestamps) + official NSE index constituent CSVs
**Loaded Universe:** `Nifty 50` **`50/50`** | `Nifty Next 50` **`49/50`** (`VAML` `< 260` bars) | `Nifty 100` **`99/100`** | `Midcap 150` **`147/149`** (`ICICIAMC`, `MEESHO` `< 260` bars) | `LargeMidcap 250` **`246/249`**
**Default Friction:** **`30 bps/side`** (`60 bps` round-trip — covers Indian delivery STT `20 bps` RT + exchange/SEBI/stamp/DP charges + realistic open slippage)

## Reproduction Command

```bash
python3 -B .agents/skills/nse-stock-analyzer/scripts/backtest_10y.py \
  --slippage-bps 30 --start-date 2017-01-01 --split-date 2023-01-01 --capital 500000 \
  --out-json /tmp/backtest_10y_v22.json
```

---

## Table 1 — Strategy Evolution (`LargeMidcap 250`, `2017–2026`, `30 bps/side`)

| Strategy | Trades (N) | / Yr | Win % | Avg Ret | Nifty 50 | Alpha | Beat Nifty % | PF | Hold (d) | Seq DD* |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `V1_ALL_FIXED` (baseline) | 9,350 | 936 | 46.6% | +0.06% | +0.57% | -0.51% | 43.8% | 1.02 | 11.1 | -98.49% |
| `V2_PANIC22_OR_UP_TRAILING` | 4,972 | 498 | 47.7% | +0.95% | +0.90% | +0.05% | 42.5% | 1.30 | 14.4 | -95.40% |
| `V2_2_STRICT_F7_FIXED` | 1,757 | 176 | 48.8% | +0.60% | +0.71% | -0.11% | 47.2% | 1.15 | 11.5 | -89.13% |
| **`V2_2_STRICT_F7_TRAILING`** | **1,808** | **181** | **46.5%** | **+0.93%** | +0.63% | **+0.30%** | 45.7% | **1.29** | 12.9 | **-82.34%** |

*\*`Seq DD` is computed chronologically (sorted by `exit_date`, `entry_date`, `symbol`) assuming an uncapped sequential 10% allocation per trade — it measures stacked cluster risk across all signals, NOT the 5-slot capped portfolio drawdown (see Table 3).*

---

## Table 2 — Market-Cap Buckets (`STRICT F7 + Trailing Stop`, `30 bps/side`)

| Bucket | Trades (N) | / Yr | Win % | Avg Ret | Nifty 50 | Alpha | Beat Nifty % | PF | Hold (d) | Seq DD* |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`Nifty Next 50` (Sweet Spot)** | **391** | **39** | **47.8%** | **+1.56%** | +0.61% | **+0.95%** | **46.3%** | **1.48** | 13.6 | **-30.95%** |
| **`Nifty 50` (Core)** | **398** | **40** | **45.7%** | **+1.04%** | +0.57% | **+0.47%** | 46.0% | **1.35** | 14.2 | -35.11% |
| **`Nifty 100` (Combined)** | **789** | **79** | **46.8%** | **+1.30%** | +0.59% | **+0.71%** | 46.1% | **1.42** | 13.9 | -55.18% |
| `Midcap 150` | 1,019 | 102 | 46.3% | +0.64% | +0.65% | -0.01% | 45.3% | 1.20 | 12.2 | -62.97% |

**Exit breakdown (`Nifty 100`, 789 trades):** `TRAIL_STOP` 458 (`58.0%`), `STOP_LOSS` 324 (`41.1%`), `TIME_STOP` 7 (`0.9%`).
*(Why `Win%` is `46.8%` even though `58.0%` reached `+6%` to arm trailing stops: the breakeven floor is set at `+0.2%`, which sits **below** the `0.60%` round-trip cost at `30 bps/side`. Trades that arm at `+6%` and pull back to the `+0.2%` floor exit as small net losses around `-0.4%`. Notice in Table 3 that at `15 bps/side`, win rate jumps from `47.1%` to `57.5%`!)*

---

## Table 3 — Realistic 5-Slot / 1-Per-Sector Portfolio (`Nifty 100`, `₹5,00,000`)

Day-by-day chronological mark-to-market simulation enforcing `max 5` open positions, `max 1` per NSE `Industry`, `1%` risk + `20%` capital cap × regime multiplier, and signals ranked by `(-score, symbol)`. Sharpe uses `Rf = 0%`.

| Portfolio / Benchmark | Final (INR) | Total % | CAGR % | Max DD % | Sharpe | Calmar | Trades | Win % | PF | Avg Depl % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `N100 5-Slot Cash 0% (30 bps)` | 8,37,257 | +67.45% | +5.30% | -23.37% | 0.65 | 0.23 | 382 | 47.1% | 1.40 | 32.2% |
| **`N100 5-Slot Liquid 6% (30 bps)`** | **12,32,301** | **+146.40%** | **+9.45%** | **-15.29%** | **1.11** | **0.62** | 382 | 47.1% | 1.41 | 32.2% |
| `N100 5-Slot Cash 0% (15 bps)*` | 9,33,673 | +86.73% | +6.45% | -21.05% | 0.79 | 0.31 | 372 | 57.5% | 1.53 | 32.2% |
| `Nifty 50 B&H (^NSEI price)` | 15,49,650 | +209.93% | +12.00% | -38.44% | 0.80 | 0.31 | B&H | N/A | N/A | 100.0% |

- *Sensitivity note: `15 bps/side` is optimistic for NSE delivery equity (STT alone is `20 bps` RT); shown only to illustrate cost sensitivity.*
- **Capital utilization (`30 bps/side`):** Average **`2.31 / 5` slots** occupied (`32.2%` deployed; **`67.8%` idle cash**). Skipped signals: **`980`** (5-slot cap), **`258`** (1-per-sector cap).
- **Key takeaway:** On raw CAGR, **Nifty 50 Buy-and-Hold wins** (`+12.00%` vs `+9.45%` even with 6% idle liquid yield). On **risk-adjusted return**, parking the `67.8%` idle cash in a 6% liquid fund cut Max DD by **`60%`** (`-15.29%` vs `-38.44%`), lifted Sharpe (`1.11` vs `0.80`), and doubled Calmar (`0.62` vs `0.31`).

---

## Table 4 — Chronological Stability & Year-by-Year Breakdown

### 4A. Trade-Level Split (`Nifty 100 STRICT F7 Trailing`, `30 bps/side`)

| Period | Trades (N) | / Yr | Win % | Avg Ret | Nifty 50 | Alpha | Beat Nifty % | PF | Hold (d) | Seq DD* |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `2017–2022` | 532 | 89 | 46.2% | +0.93% | +0.48% | +0.45% | 47.0% | 1.28 | 11.8 | -55.18% |
| `2023–2026` | 259 | 65 | 48.3% | +2.05% | +0.88% | +1.17% | 44.8% | 1.76 | 17.4 | -18.50% |

### 4B. 5-Slot Cash Portfolio Split (`0%` idle, `30 bps/side`) vs Nifty 50

| Portfolio / Benchmark | Final (INR) | Total % | CAGR % | Max DD % | Sharpe | Calmar | Trades | Win % | PF | Avg Depl % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `5-Slot Cash (2017–2022)` | 6,41,030 | +28.21% | +4.23% | -23.37% | 0.51 | 0.18 | 247 | 48.2% | 1.32 | 27.2% |
| `Nifty 50 (2017–2022)` | 11,06,750 | +121.35% | +14.18% | -38.44% | 0.84 | 0.37 | B&H | N/A | N/A | 100.0% |
| `5-Slot Cash (2023–2026)` | 6,54,495 | +30.90% | +6.99% | -12.20% | 0.90 | 0.57 | 137 | 45.3% | 1.51 | 39.1% |
| `Nifty 50 (2023–2026)` | 6,96,550 | +39.31% | +8.67% | -15.77% | 0.73 | 0.55 | B&H | N/A | N/A | 100.0% |

### 4C. Year-by-Year (`Nifty 100 STRICT F7 Trailing` + 5-Slot Portfolio vs Nifty 50)

| Year | Trades (N) | Win % | Avg Ret | Nifty Trade | Alpha | PF | Port Cash (0%) | Port Liq (6%) | Nifty 50 B&H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **2017** | 43 | 69.8% | +4.51% | +2.37% | +2.14% | 3.47 | +13.52% | +18.09% | +28.75% |
| **2018** | 43 | 25.6% | **-2.69%** | -1.02% | -1.67% | **0.37** | **-13.15%** | **-9.03%** | +3.15% |
| **2019** | 66 | 53.0% | +1.84% | +1.13% | +0.71% | 1.77 | -2.16% | +2.39% | +12.02% |
| **2020** | 194 | 33.0% | -0.44% | -0.43% | -0.01% | 0.90 | +8.25% | +13.04% | +14.90% |
| **2021** | 75 | 65.3% | +4.41% | +1.66% | +2.75% | 3.45 | +23.38% | +27.61% | +24.12% |
| **2022** | 111 | 50.5% | +0.41% | +0.58% | -0.17% | 1.15 | -0.25% | +3.96% | +4.33% |
| **2023** | 56 | 57.1% | +4.65% | +2.00% | +2.65% | 3.17 | +12.27% | +15.16% | +20.03% |
| **2024** | 77 | 46.8% | +1.04% | +0.21% | +0.83% | 1.37 | +13.74% | +16.94% | +8.80% |
| **2025** | 39 | 48.7% | +0.66% | +0.43% | +0.23% | 1.25 | +3.26% | +7.83% | +10.51% |
| **2026** | 85 | 43.5% | +1.98% | +0.98% | +1.00% | 1.67 | -1.17% | +2.88% | -2.98% |

*Portfolio with 6% liquid yield was positive in **9/10 years** (only 2018 negative at `-9.03%`). Pure-cash portfolio was positive in **6/10 years**.*

---

## Methodology Fixes & Honest Limitations

### Execution & Statistical Fixes Applied in v2.2 (vs v2.1)
1. **Chronological portfolio & drawdown accounting:** Replaced ticker-grouped unsorted DD (which severely understated crash-week losses like `-9.17%`) with chronologically exit-sorted `SeqDD` AND a true day-by-day mark-to-market 5-slot / 1-per-sector portfolio simulator (`-23.37%` cash / `-15.29%` liquid Max DD).
2. **Entry-day stop checks:** Exit simulation now starts on entry day **`T+1`** checking `low <= SL` **before** crediting `high` to trailing peak.
3. **Gap-down stop fills:** Stops fill at `min(SL, open) × (1 - slip)` rather than assuming exact stop price fills on overnight gaps.
4. **Full slippage & `T+1` Nifty open alignment:** Applied exit slippage to `TIME_STOP` exits, raised default friction from `15` to **`30 bps/side`**, and aligned Nifty 50 benchmark entry to **`T+1` OPEN** (matching stock entry) instead of `T+1` close.
5. **Full 10-year window & IST timestamps:** Added `2015-11` warmup so `2017–2026` runs `9.98` full active years with `Asia/Kolkata` dates.
6. **Hardened live scanner parity:** Enforced the `20%` position allocation cap, `200`-bar corporate-action check, strict `200-DMA` requirement (no silent `50-DMA` fallback), `SKIP_EXTREME_CRASH` (`RSI < 22`), and date-alignment warnings.

### Honest Limitations (Read Before Deploying Capital)
- **Significant survivorship bias:** Backtesting **2026** index constituents across `2017–2026` excludes companies that plunged and fell out of Nifty 50 / Nifty Next 50 (e.g., **Yes Bank, DHFL, Zee Entertainment, Indiabulls Housing Finance**). For a **mean-reversion dip-buying** strategy, survivorship bias is **significant, not mild**, because fallen stocks are precisely where oversold bounces fail catastrophically. Real-world forward returns and drawdowns should be expected to be worse than backtested figures unless fundamental vetoes reliably filter deteriorating names.
- **In-sample parameter selection:** Thresholds (`RSI ∈ [22, 32]`, `VIX >= 25`, `BE +6%`, `Nifty 100` universe) were chosen after examining historical data. Table 4 (`2017–2022` vs `2023–2026`) is a **stability check**, not a true out-of-sample test. True out-of-sample validation begins forward from **2027**.
- **Dividend & index-return asymmetry:** Individual stock bars use Yahoo Finance dividend-adjusted `adjclose`, whereas `^NSEI` is a **price-return** index (excludes ~1.2–1.5% annual Nifty 50 dividend yield).
- **Tax drag:** ~14-day mean-reversion swings incur **20% STCG** tax in India (and liquid funds are taxed at slab rate), whereas Nifty 50 buy-and-hold held > 1 year incurs **12.5% LTCG** (with ₹1.25L annual exemption).
- **Event clustering:** Panic trades cluster sharply in macro selloffs (e.g., `194` Nifty 100 trades in 2020 alone). Always respect the **5-slot / 1-per-sector cap**.
