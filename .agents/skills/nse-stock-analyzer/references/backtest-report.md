# NSE Stock Analyzer v2.4 — Survivorship-Free 10-Year Point-in-Time Backtest Report

**Version Change (`v2.3 → v2.4`):** Eliminated survivorship bias by backtesting against bundled CC0 **Point-in-Time NSE index membership intervals (`2017–2026`)**, added complete historical NSE industry mappings, fixed Day-0 idle-cash accounting, switched primary Sharpe to **India's `Rf = 6.0%`** excess return, added **locked-circuit** and **delisting/halt** execution guards, added **`NIFTYBEES` overlay**, **`Nifty 50 TRI` proxy**, and **`32/68` matched-exposure passive** benchmarks, and restored **`Nifty 100`** as the recommended primary universe.

**Window:** `2017-01-02 → 2026-12-28` (`9.98` years, `2015-11-02` warmup for full 200-DMA history)
**Membership History:** [`nifty100-history-2017-2026.csv`](./nifty100-history-2017-2026.csv) (exact `50 / 50 / 100` cardinality across `2017–2026`, sourced from CC0 `aditya-jha/nse-historical-membership`)
**OHLC Data:** Yahoo Finance `.NS` split/bonus/dividend-adjusted daily OHLC (`IST` timestamps)
**Coverage:** `167 / 172` historical `Nifty 100` symbols (`4` merged/unavailable on Yahoo: `GSKCONS`, `HDFC`, `MINDTREE`, `PEL`; `1` `< 260` bars: `VAML`)
**Default Friction:** **`30 bps/side`** (`60 bps` round-trip) | **Breakeven Floor:** **`+1.0%` armed at `+6.0%`** | **Sharpe `Rf`:** **`6.0%` p.a.**

## Reproduction Command

```bash
python3 -B .agents/skills/nse-stock-analyzer/scripts/backtest_10y.py \
  --slippage-bps 30 --start-date 2017-01-01 --split-date 2023-01-01 --capital 500000 \
  --out-json /tmp/backtest_10y_v24.json
```

---

## Table 1 — Survivorship-Bias Audit (`5-Slot / 1-Per-Sector`, `₹5,00,000`, `30 bps/side`)

Comparing **`True-PIT`** (dynamic membership on each historical trading day), **`2017-Frozen`** (10-year-old `2017-01-02` constituent list), and **`2026-Static`** (today's winners — survivorship-biased).

### 1A. Liquid Fund (`6%` p.a. on idle cash)

| Universe / Cohort | Final (INR) | Total % | CAGR % | Max DD % | Sh(6%) | Calmar | Trades | Win % | PF | Avg Depl % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`N100 True-PIT (Liq 6%)`** | **12,03,128** | **+140.63%** | **+9.19%** | **-16.24%** | **0.41** | **0.57** | 374 | 53.2% | **1.41** | 33.2% |
| `N100 2017-Frozen (Liq 6%)` | 11,25,124 | +125.02% | +8.46% | -20.27% | 0.34 | 0.42 | 360 | 53.1% | 1.38 | 32.3% |
| `N100 2026-Static (Liq 6%)` | 12,68,578 | +153.72% | +9.77% | -15.04% | 0.47 | 0.65 | 381 | 56.2% | 1.43 | 32.1% |
| **`N50 True-PIT (Liq 6%)`** | 10,94,163 | +118.83% | +8.16% | -11.79% | 0.36 | 0.69 | 243 | 49.4% | 1.38 | 24.1% |
| `N50 2017-Frozen (Liq 6%)` | 11,44,973 | +128.99% | +8.65% | -15.15% | 0.43 | 0.57 | 238 | 50.4% | 1.46 | 21.9% |
| `N50 2026-Static (Liq 6%)` | 13,71,318 | +174.26% | +10.63% | -13.19% | 0.66 | 0.81 | 249 | 55.8% | 1.66 | 22.8% |

### 1B. Pure Cash (`0%` on idle cash)

| Universe / Cohort | Final (INR) | Total % | CAGR % | Max DD % | Sh(6%) | Calmar | Trades | Win % | PF | Avg Depl % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`N100 True-PIT (Cash 0%)`** | **8,27,072** | **+65.41%** | **+5.17%** | -22.63% | **-0.03** | 0.23 | 374 | 53.2% | **1.40** | 33.2% |
| `N100 2017-Frozen (Cash 0%)` | 7,70,781 | +54.16% | +4.43% | -26.49% | -0.12 | 0.17 | 360 | 53.1% | 1.36 | 32.3% |
| `N100 2026-Static (Cash 0%)` | 8,60,128 | +72.03% | +5.58% | -23.22% | 0.01 | 0.24 | 381 | 56.2% | 1.42 | 32.0% |
| `N50 True-PIT (Cash 0%)` | 7,12,038 | +42.41% | +3.60% | -18.40% | -0.29 | 0.20 | 243 | 49.4% | 1.38 | 24.1% |
| `N50 2017-Frozen (Cash 0%)` | 7,36,385 | +47.28% | +3.95% | -19.76% | -0.24 | 0.20 | 238 | 50.4% | 1.45 | 21.9% |
| `N50 2026-Static (Cash 0%)` | 8,83,379 | +76.68% | +5.87% | -15.98% | 0.04 | 0.37 | 249 | 55.8% | 1.67 | 22.8% |

> **Major Reversal Caught:** `2026-Static` inflated **`Nifty 50` by `+2.47%/yr`** (`+10.63%` vs `+8.16%` True-PIT; `PF 1.66` vs `1.38`; `Win 55.8%` vs `49.4%`) and **`Nifty 100` by `+0.58%/yr`**. On real historical membership, **`Nifty 100` beats `Nifty 50`** (`+9.19%` vs `+8.16%` CAGR, `PF 1.41` vs `1.38`, `Sh(6%) 0.41` vs `0.36`).

---

## Table 2 — Trade-Level Market-Cap Buckets (`STRICT_F7` + Trailing, `+1.0%` BE, `30 bps/side`)

| Bucket | Trades (N) | / Yr | Win % | Avg Ret | Nifty 50 | Alpha | Beat Nifty % | PF | Hold (d) | Seq DD* |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `Nifty Next 50 (True-PIT)` | 418 | 42 | 54.8% | +0.60% | +0.44% | +0.16% | 44.7% | 1.19 | 12.5 | -36.31% |
| `Nifty 50 (True-PIT)` | 409 | 41 | 51.1% | +0.57% | +0.69% | -0.11% | 42.5% | 1.19 | 14.4 | -32.64% |
| **`Nifty 100 (True-PIT)`** | **826** | **83** | **52.9%** | **+0.58%** | **+0.58%** | **+0.00%** | **43.5%** | **1.19** | 13.4 | -56.99% |
| *`Midcap 150 (2026 biased ref)`* | *1,017* | *102* | *59.1%* | *+0.57%* | *+0.62%* | *-0.05%* | *45.5%* | *1.18* | *11.9* | *-62.19%* |

*\*`Seq DD` is chronologically exit-sorted assuming uncapped equal 10% per trade (cluster risk proxy, not the 5-slot portfolio DD).*

**Crucial finding:** Unconstrained across all `826` historical `Nifty 100` signals, **trade-level alpha is `+0.00%`** (`PF 1.19` across all three buckets!).

---

## Table 3 — Honest Benchmark Comparison (`₹5,00,000`, `30 bps/side`, Indian `Rf = 6%` Sharpe)

| Portfolio / Benchmark | Final (INR) | Total % | CAGR % | Max DD % | Sh(6%) | Calmar | Trades | Win % | PF | Avg Depl % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `N100 True-PIT (Cash 0%)` | 8,27,072 | +65.41% | +5.17% | -22.63% | -0.03 | 0.23 | 374 | 53.2% | 1.40 | 33.2% |
| `N100 True-PIT (Liq 6%)` | 12,03,128 | +140.63% | +9.19% | -16.24% | 0.41 | 0.57 | 374 | 53.2% | 1.41 | 33.2% |
| `N50 True-PIT (Liq 6%)` | 10,94,163 | +118.83% | +8.16% | -11.79% | 0.36 | 0.69 | 243 | 49.4% | 1.38 | 24.1% |
| `N100 True-PIT + NIFTYBEES` | 17,58,523 | +251.70% | +13.42% | -33.38% | 0.50 | 0.40 | 374 | 53.2% | 1.46 | 33.2% |
| **`Passive 32% N50 TRI~ + 68% Liq`** | **11,17,111** | **+123.42%** | **+8.38%** | **-11.64%** | **0.52** | **0.72** | B&H | N/A | N/A | 32.0% |
| `Nifty 50 B&H (^NSEI Price)` | 15,49,650 | +209.93% | +12.00% | -38.44% | 0.44 | 0.31 | B&H | N/A | N/A | 100.0% |
| **`Nifty 50 TRI Proxy (~+1.35%/yr)`** | **17,66,488** | **+253.30%** | **+13.47%** | -38.29% | **0.52** | 0.35 | B&H | N/A | N/A | 100.0% |

**`N100 True-PIT` diagnostics:** avg slots **`2.29 / 5`** | skipped (slot / sector / locked-circuit) = `1,073 / 265 / 2` | `circuit_delayed_exits = 0` | `delisted_exits = 0`.

**Honest Verdict vs Benchmarks (Pre-Tax):**
- **vs `Nifty 50 TRI` (`+13.47%` CAGR, `Sh(6%) 0.52`):** Even with idle cash parked in `NIFTYBEES` (10 bps switch cost), the strategy slightly trails (`+13.42%`, `Sh(6%) 0.50`), though it trimmed Max DD (`-33.38%` vs `-38.29%`).
- **vs Matched-Exposure `32% N50 TRI~ + 68% Liq 6%` (`+8.38%` CAGR, `Sh(6%) 0.52`, `-11.64%` DD):** `N100 True-PIT (Liq 6%)` earned `+0.81%/yr` more (`+9.19%`) pre-tax, **but** with wider drawdown (`-16.24%` vs `-11.64%`), lower Sharpe (`0.41` vs `0.52`), and lower Calmar (`0.57` vs `0.72`).
- **After Tax:** ~13-day active swings incur **20% STCG** tax in India vs **12.5% LTCG** (+ ₹1.25L annual exemption) on passive buy-and-hold.

---

## Table 4 — Chronological Stability & Year-by-Year (`Nifty 100 True-PIT`)

### 4A. Trade-Level Split (`Nifty 100 True-PIT`, `30 bps/side`)

| Period | Trades (N) | / Yr | Win % | Avg Ret | Nifty 50 | Alpha | Beat Nifty % | PF | Hold (d) | Seq DD* |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `2017–2022` | 577 | 96 | 54.8% | +0.14% | +0.41% | **-0.27%** | 44.4% | **1.04** | 11.4 | -56.99% |
| **`2023–2026`** | **251** | **63** | **49.4%** | **+1.66%** | +1.01% | **+0.64%** | 42.2% | **1.61** | 17.2 | -24.67% |

### 4B. 5-Slot Liquid (`6%`) Portfolio Split vs Nifty 50 Price

| Portfolio / Benchmark | Final (INR) | Total % | CAGR % | Max DD % | Sh(6%) | Calmar | Trades | Win % | PF | Avg Depl % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `N100 PIT Liq6 (2017–2022)` | 7,29,909 | +45.98% | +6.52% | -16.24% | 0.11 | 0.40 | 242 | 55.8% | 1.17 | 29.0% |
| `Nifty 50 Price (2017–2022)` | 11,06,750 | +121.35% | +14.18% | -38.44% | 0.52 | 0.37 | B&H | N/A | N/A | 100.0% |
| **`N100 PIT Liq6 (2023–2026)`** | **8,11,863** | **+62.37%** | **+12.93%** | **-9.55%** | **0.83** | **1.35** | 134 | 47.0% | **1.63** | 39.7% |
| `Nifty 50 Price (2023–2026)` | 6,96,550 | +39.31% | +8.67% | -15.77% | 0.27 | 0.55 | B&H | N/A | N/A | 100.0% |

### 4C. Year-by-Year (`Nifty 100 True-PIT` + 5-Slot Portfolios vs Nifty 50 Price)

| Year | Trades (N) | Win % | Avg Ret | Nifty Trade | Alpha | PF | P(0%) | P(6%) | Overlay | N50 B&H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **2017** | 56 | 60.7% | +2.13% | +1.81% | +0.31% | 1.93 | +8.23% | +11.81% | +23.99% | +28.75% |
| **2018** | 41 | 43.9% | -1.33% | -1.16% | -0.17% | 0.63 | -9.26% | -5.13% | -1.67% | +3.15% |
| **2019** | 70 | 48.6% | -0.47% | +0.73% | -1.20% | 0.85 | -4.45% | -0.37% | +6.50% | +12.02% |
| **2020** | 200 | 48.0% | -0.82% | -0.53% | -0.29% | 0.81 | +4.71% | +9.34% | +29.34% | +14.90% |
| **2021** | 85 | 69.4% | +2.42% | +1.35% | +1.07% | 2.30 | +17.72% | +22.02% | +32.56% | +24.12% |
| **2022** | 125 | 58.4% | -0.13% | +0.86% | -0.99% | 0.96 | -0.38% | +3.76% | +1.01% | +4.33% |
| **2023** | 48 | 56.2% | +4.84% | +2.15% | +2.69% | 3.17 | +20.66% | +23.91% | +30.60% | +20.03% |
| **2024** | 82 | 50.0% | +0.98% | +0.53% | +0.45% | 1.34 | +19.98% | +22.85% | +19.27% | +8.80% |
| **2025** | 32 | 50.0% | +0.03% | +0.49% | -0.46% | 1.01 | +2.01% | +6.55% | +10.06% | +10.51% |
| **2026** | 87 | 44.8% | +1.23% | +1.06% | +0.17% | 1.42 | -2.80% | +1.41% | -8.77% | -2.98% |

*`N100 True-PIT (Liq 6%)` was positive in **8/10 years** (negative in 2018 `-5.13%` and 2019 `-0.37%`), while pure-cash `P(0%)` was positive in **6/10 years**.*

---

## Flaws Discovered & Rectified in v2.4

1. **Survivorship-bias reversal:** Static `2026` constituents inflated `Nifty 50` by **`+2.47%/yr`** and falsely suggested `Nifty 50` beat `Nifty 100`. Point-in-Time historical membership reversed the ranking back to **`Nifty 100`**.
2. **Day-0 idle-cash accounting bug:** Idle yield previously accrued on `day_i == 0` before recording equity, causing `final_equity / initial_capital` to disagree with `total_return_pct`. Fixed by accruing idle return only for `day_i > 0` and anchoring `compute_curve_stats` to `initial_capital`.
3. **Misleading `Rf = 0%` Sharpe ratio:** Reporting Sharpe with `Rf = 0%` made 77%-cash portfolios earning 6% liquid interest look falsely extraordinary (`1.48`). Switched primary Sharpe to **India's `Rf = 6.0%`** (`sharpe_rf0` retained in JSON for reference).
4. **Zombie-position / delisting lock:** Missing-bar positions previously stayed open forever. Added forced `DELISTED_OR_HALTED` exit after `>= 5` consecutive missed NSE trading days.
5. **Locked NSE circuit fills:** Blocked entries on locked circuit bars (`high == low` and `|move| >= 4%`) and deferred stop-loss/time-stop exits on locked lower-circuit bars until unlocked (`2` historical entries blocked in `N100 True-PIT`).
6. **Missing historical sectors & conglomerate clustering:** Bundled exact NSE industries for all 16 historical Nifty 100 names absent from 2026 CSVs (`ACC`, `AWL`, `BANDHANBNK`, `CASTROLIND`, `EMAMILTD`, `GLAND`, `GSKCONS`, `HDFC`, `IGL`, `MINDTREE`, `NIACL`, `PEL`, `PGHH`, `SAMMAANCAP`, `SUNTV`, `ZEEL`) and added a **max 1 per business group / conglomerate** guardrail to [SKILL.md](../SKILL.md).
7. **Remaining Yahoo `.NS` & data caveats:** `4` merged historical names (`GSKCONS`, `HDFC`, `MINDTREE`, `PEL`) are unavailable on Yahoo Finance; Yahoo contains occasional unadjusted demergers/splits (e.g., `TMPV 2025-10-14 -40%`, `VEDL 2026-04-30 -65%`, `TRENT 2026-01-01 -33%`, `CONCOR 2025-01-01 -21%` — none were held across open trades in `N100 True-PIT`); `2023–2026` outperformed strongly (`PF 1.61`), whereas `2017–2022` was flat (`PF 1.04`, `-0.27%` alpha), reminding us that **regime dependence and in-sample parameter selection** remain real risks. True out-of-sample begins forward from **2027**.
