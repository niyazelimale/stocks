# Strategy Verdict & Execution Playbook

An operational handbook consolidating everything tested in this repository across **`nse-stock-analyzer v2.4`**, the reverse-engineered **`@rlnarayanan` Oversold Flush Scanner**, **`@rlnarayanan`'s dated forward calls**, the **34-stock India–EU FTA watchlist**, and **passive Indian benchmarks** (`2017–2026`, survivorship-free Point-in-Time data).

> **Disclaimer:** Everything in this document is for **educational and quantitative research purposes only**. Nothing here constitutes personalized investment advice, SEBI-registered research, tax advice, or a solicitation to buy or sell securities. Verify corporate actions, fundamentals, and live tax rules independently before placing any trade.
>
> **Related Docs:** Live dashboard & hosting guide in [`DASHBOARD-AND-HOSTING.md`](./DASHBOARD-AND-HOSTING.md) · `v2.4` rules, verdict codes & CLI guide in [`NSE-ANALYZER-V24.md`](./NSE-ANALYZER-V24.md).

---

## 1. Executive Verdict & Evidence Summary

Three conclusions stood out consistently across all tests (`30 bps/side` NSE delivery friction, `T+1 open` fills, Indian `Rf = 6%` excess Sharpe, pre-tax unless noted):

1. **Between the two mechanical scanners, `nse-stock-analyzer v2.4` beats `rlnarayanan/scripts/scanner.py` decisively on `Nifty 100` large caps** — adding the 200-DMA / market-regime gate (`SKIP_BULL_KNIFE`) and `2×ATR` trailing stop turned a falling-knife catcher (`+2.48%` to `+2.76%` CAGR, `-37.9%` to `-45.6%` max DD) into a disciplined **`+9.19%` CAGR / `-16.24%` max DD** system.
2. **Against passive benchmarks, *neither* mechanical strategy beats simple Nifty 50 indexing after Indian taxes** (`20%` STCG on short-term swings vs `12.5%` deferred LTCG on buy-and-hold). Over 10 full years without survivorship bias, passive `Nifty 50 TRI~` wins total wealth (`+13.47%` CAGR) and passive `32% N50 TRI~ + 68% Liquid 6%` wins risk-adjusted Sharpe (`0.52`) and Calmar (`0.72`).
3. **Against `@rlnarayanan` as a human discretionary picker, the two tools have *complementary* edges** — his biggest forward gains came from fundamental/catalyst picking outside `Nifty 100` (`PVRINOX +57%`, `ALEMBICLTD` SOTP), while `v2.4`'s edge is **risk control** (blocking chases like `HCLTECH #2` and structural downtrends like `PIIND`).

### 10-Year Survivorship-Free `Nifty 100` Head-to-Head (`2017-01-02 → 2026-12-28`)

`167/172` historical Point-in-Time `Nifty 100` constituents (see [`nifty100-history-2017-2026.csv`](../.agents/skills/nse-stock-analyzer/references/nifty100-history-2017-2026.csv) and [`backtest-report.md`](../.agents/skills/nse-stock-analyzer/references/backtest-report.md)), `₹5,00,000` initial capital, `5 slots / 1 per sector`, `1% risk / 20% cap`, `30 bps/side`, `Rf = 6%`.

| Strategy | Final (INR) | CAGR | Max DD | Sharpe (`6%`) | Calmar | Trades | Win % | PF | Avg Deployed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`Nifty 50 TRI Proxy` (`~+1.35%/yr div`)** | **₹17,66,488** | **+13.47%** | -38.29% | **+0.52** | 0.35 | — | — | — | 100.0% |
| `v2.4 STRICT_F7` + `NIFTYBEES` Overlay | ₹17,58,523 | +13.42% | -33.38% | +0.50 | 0.40 | 374 | 53.2% | 1.46 | 33.2% |
| `Nifty 50 B&H` (`^NSEI` Price) | ₹15,49,650 | +12.00% | -38.44% | +0.44 | 0.31 | — | — | — | 100.0% |
| **`v2.4 STRICT_F7` + `2×ATR` (`Liq 6%`)** | **₹12,03,128** | **+9.19%** | **-16.24%** | +0.41 | 0.57 | 374 | 53.2% | 1.41 | 33.2% |
| **`Passive 32% N50 TRI~ + 68% Liq 6%`** | ₹11,17,111 | +8.38% | **-11.64%** | **+0.52** | **0.72** | — | — | — | 32.0% |
| `RLN Scanner` + `7%` Weekly Stop (`Liq 6%`) | ₹9,38,361 | +6.51% | -22.20% | +0.11 | 0.29 | 205 | 49.3% | 1.32 | 52.7% |
| `v2.4 STRICT_F7` + `2×ATR` (`Cash 0%`) | ₹8,27,072 | +5.17% | -22.63% | -0.03 | 0.23 | 374 | 53.2% | 1.40 | 33.2% |
| `RLN Scanner` (63d fix) + `2×ATR` (`Liq 6%`) | ₹6,56,335 | +2.76% | -37.85% | -0.15 | 0.07 | 716 | 51.1% | 1.16 | 71.0% |
| `RLN Scanner` + `0.75%` Close Stop (`Liq 6%`) | ₹6,38,536 | +2.48% | -45.58% | -0.13 | 0.05 | 535 | 22.4% | 1.09 | 86.6% |

### Recent 1-Year (`2025-12-29 → 2026-12-28`, `₹1,00,000`, `Nifty 50 Price: -2.28%`)

| Strategy | Return (`Liq 6%` / `Cash 0%`) | Max DD (`Liq 6%`) | Trades |
|---|---:|---:|---:|
| **`v2.4 STRICT_F7` + `2×ATR`** | **+2.21% / -2.28%** | **-4.91%** | 34 |
| `RLN Scanner` + `2×ATR` | -4.00% / -5.34% | -13.07% | 74 |
| `RLN Scanner` + `7%` Weekly Stop | -7.58% / -9.57% | -13.58% | 19 |
| `RLN Scanner` + `0.75%` Close Stop | -15.47% / -17.39% | -23.65% | 66 |

### Chronological Reality Check (`v2.4` on True-PIT `Nifty 100`)

- **Unconstrained trade-level (`826` trades):** `52.9%` win rate, `+0.58%` avg return vs `+0.58%` date-matched Nifty 50 (**`+0.00%` alpha**), `PF 1.19`, `13.4` trading days avg hold.
- **`2017–2022` (flat period):** `PF 1.04`, **`-0.27%` avg alpha** — expect multi-year stretches where active swings lag the index.
- **`2023–2026` (strong period):** `PF 1.61`, **`+12.93%` CAGR** (`Liq 6%`) vs `+8.67%` Nifty 50 Price.

### Discretionary Calls & Mid/Small-Cap Watchlist Findings

- **`@rlnarayanan` dated forward calls (`n = 7` stock calls in [`db/seed.sql`](../db/seed.sql), excl. `NIFTYBEES`, marked through `2026-12-28` / `2026-12-24`):**
  - **All 7 calls:** `57.1%` win (`4/7`), `+10.54%` avg stated (`+10.69%` at T+1 open) vs `+0.73%` Nifty (`+9.81%` alpha) — driven heavily by non-`Nifty 100` `PVRINOX` (`+57.00%`, `12m`), `ALEMBICLTD` (`+13.66%` stated / `+19.90%` T+1 open, SOTP), and a 4-day `HCLTECH #1` scalp (`+11.56%`).
  - **6 Oct–Dec 2026 calls (excl. `PVRINOX`):** `50.0%` win (`3/6`), `+2.80%` stated vs `+1.04%` Nifty.
  - **5 `Nifty 100` calls (Nov–Dec 2026):** `40.0%` win (`2/5`), `+0.63%` stated (**`-0.32%` at T+1 open**) vs `-0.91%` Nifty.
  - **Key overlap cases:** `v2.4` blocked his worst open call (`HCLTECH #2`, `-7.59%`, `RSI 59.8`, `+5.75%` vs 20-DMA → `SKIP_CHASE`), and on the one overlap buy (`ALEMBICLTD`, `2026-10-21`, `BUY_SETUP`), `v2.4`'s `2×ATR` trail booked **`+18.46%` by `2026-11-20`**.
  - **Caveat:** `n = 7` (with 6 calls under 10 weeks old) is **not statistically conclusive**. Retrospective multi-bagger recaps in [`watchlist-and-rules.md`](../.agents/skills/rlnarayanan/references/watchlist-and-rules.md) are excluded from forward benchmarks to avoid survivorship/recap bias.
- **34-stock India–EU FTA watchlist (relative A/B only — *heavy hindsight/selection bias*):**
  - *Warning:* Backtesting a static December 2026 thematic list over `2017–2026` selects winners that survived into 2026 (plus 5 post-2017 IPOs). Treat results strictly as a **relative A/B test** on volatile mid/small-cap exporters, **not** as a forward forecast.
  - **10Y 5-slot (`₹5,00,000`, `Liq 6%` / `Cash 0%`):** `v2.4` stayed ultra-defensive (`-10.23%` DD, only `11.6%` deployed, `+5.35%` / `+0.15%` CAGR, `PF 1.04`), while **`RLN Scanner + 7% Weekly-Close Stop`** captured more of the volatile swings (`+9.56%` / `+6.41%` CAGR, `-20.98%` DD, `49.1%` deployed, `PF 1.36`). Both `RLN + 2×ATR` (`-0.38%` / `-3.20%`, `-42.17%` DD) and `RLN + 0.75% Tight Close Stop` (`+3.66%` / `+2.12%`, `23.0%` win, `-45.17%` DD) failed badly.
  - **1Y (`2025-12-29 → 2026-12-28`, `₹1,00,000`, `Liq 6%` / `Cash 0%`):** `v2.4` led decisively at **`+7.98%` / `+2.49%`** (`-2.86%` DD, `5.3%` deployed, `PF 1.85`), vs `RLN + Weekly Stop` (`-0.40%` / `-3.38%`), `RLN + 2×ATR` (`-7.41%` / `-9.70%`), and `RLN + Close Stop` (`-12.68%` / `-13.98%`).

---

## 2. Recommended Core + Satellite Architecture

Instead of picking one monolithic rule set, split capital by what each approach actually proved:

- **Core (`70–80%`):** Low-cost passive index (`NIFTYBEES` / Nifty 50 + Nifty Next 50 index fund) + Liquid/Arbitrage fund buffer sized to your drawdown comfort. Maximizes compounding and **defers tax at `12.5%` LTCG** instead of paying `20%` STCG on constant churn.
- **Active Satellite (`20–30%`):** Use [`rlnarayanan`](../.agents/skills/rlnarayanan/SKILL.md) frameworks for **what to research** (SOTP discounts, India–EU FTA tariff beneficiaries, turnarounds), and enforce [`nse-stock-analyzer v2.4`](../.agents/skills/nse-stock-analyzer/SKILL.md) as your **risk, sizing, and anti-chase gate** (`SKIP_CHASE`, `SKIP_BULL_KNIFE`, `REJECT_CA_DATA`, `1%` risk / `20%` cap, max `5` slots / `1` per sector / `1` per business group).

### Three Practical Allocation Templates

| Profile | Passive Equity Core | Liquid / Arbitrage Buffer | Active Satellite | Typical Max DD Band |
|---|---:|---:|---:|---|
| **Low-Drawdown / Conservative** | `30–40%` (Nifty 50 index) | `50–60%` | `0–10%` (`v2.4` `Nifty 100` only) | `~10–15%` |
| **Balanced Core + Satellite *(Recommended)*** | `50–60%` (Nifty 50 / broad index) | `15–25%` *(also funds active dips)* | `20–30%` (combined `v2.4` + thesis ideas) | `~18–25%` |
| **High-Conviction Active** | `NIFTYBEES` idle-cash overlay (100% equity beta) | Minimal (`<5%`) | Active `v2.4` + weekly-stop cyclicals | `~33–40%` *(must tolerate full equity bears)* |

---

## 3. What to Follow vs. What to Avoid

### Do (Non-Negotiable Rules)
- **Respect `SKIP_CHASE` (`RSI(14) > 50` or `Close > 20-DMA`).** Even strong traders give back gains chasing post-rally re-entries (`HCLTECH #2`).
- **Respect `SKIP_BULL_KNIFE` (`< 200-DMA` when Nifty is `BULL_RISK_ON`).** A stock plunging while the index is healthy is usually an idiosyncratic problem, not a broad panic dip.
- **Run the 200-bar corporate-action check before trusting raw prices.** Always cross-check `REJECT_CA_DATA` or sharp single-day gap warnings (`(-20%, -15%]`) against official NSE announcements.
- **Apply the manual earnings veto.** Do not enter a tactical swing within **3 trading days** of quarterly results.
- **Enter at `T+1 open` and recalculate risk at actual fill price.** Place the broker GTT stop-loss immediately after execution — never rely on watching intraday screens.
- **Park idle cash in liquid/arbitrage funds (`~6%`).** Because `v2.4` averages only `~33%` equity deployment on `Nifty 100`, earning `~6%` on idle cash is the difference between `+9.19%` CAGR and `+5.17%` CAGR.
- **Audit social-media ideas for bias & commercial funnels.** Separate verified dated forward calls from retrospective recaps, and flag promotional funnels (`investmentz@gmail.com`, `#ProjectProsperity2047`, `#ProjectWealth`).

### Don't (Verified Failure Modes)
- **Do not run raw `RLN Scanner` without a 200-DMA / regime gate** on large caps (`+2.76%` CAGR, `-37.85%` max DD over 10 years).
- **Do not use the `0.75%` tight large-cap closing stop mechanically** (`low_10d * 0.9925`). On oversold flushes, it stopped out **~78–79%** of trades (`2,859/3,629` trade-level; `22.4%` win rate in 5-slot portfolio; `-45.58%` 10Y DD).
- **Do not hold tactical swings with no stop-loss** (`HCLTECH #2` example) — decide your invalidation level *before* buying.
- **Do not chase unverified multi-bagger recaps** or assume a 7-call sample guarantees repeatable alpha.
- **Do not stack correlated bets** — enforce max **1 position per NSE industry** and max **1 per conglomerate / business group** (e.g., Adani, Tata, Bajaj, Reliance/Jio).
- **Do not ignore tax drag.** Every `<12`-month swing gain pays **20% STCG** (plus `~60 bps` round-trip delivery charges & slippage); factor that into any comparison against `12.5%` LTCG index funds.

---

## 4. Stop-Loss & Exit Playbook (Matched to Stock Type)

| Bucket | Entry Gate | Initial Stop-Loss | Trailing / Exit Rule | Typical Hold | Expected Tax |
|---|---|---|---|---|---|
| **`Nifty 100` Tactical Swing** | `v2.4` `BUY_SETUP` / `HIGH_CONVICTION` (`STRICT F7`) | `Entry - 2.0 × ATR(14)` (broker GTT) | Arm **`+1.0%` BE floor** at `+6%`; daily trail `max(SL, peak_high - 2.0 × ATR14)`; **`60`-trading-day** time stop | `~2–3 weeks` (`13.4d` avg) | STCG (`20%`) |
| **Mid/Small-Cap Cyclical / Thematic** *(e.g., India–EU FTA)* | Fundamental thesis (4-question Tariff Arbitrage Test) + `RLN` oversold zone (`STRONG_FLUSH` / `WATCH_DIP`); skip severe collapses (`PIIND`-style `-46%` 3M DD) | **`7%` below 10-day low** (`sl_cyclical`) on **Friday weekly close** *(exit Monday open if breached; ignore intraday wicks)* | `+20%` swing target (or scale out); **`120`-trading-day** review / time stop | `~2–4 months` (`42–53d` avg) | STCG (`20%`) unless held `>12m` |
| **Deep-Value SOTP / Multi-Year Compounder** *(e.g., `ALEMBICLTD`)* | Balance-sheet / asset-discount thesis + clean governance; optional `v2.4` anti-chase entry timing | Thesis-invalidation stop (balance sheet, promoter/governance red flag, or structural breakdown) | Review quarterly; optional **100%-recycling rule** (trim/re-enter lower after 100% rally) | `12–48+ months` | LTCG (`12.5%`) |
| **Core Index ETF / Fund** *(e.g., `NIFTYBEES`)* | Scheduled SIP or broad pullback accumulation | None (portfolio-level allocation sizing instead) | Annual rebalance back to target Core % | Multi-year | Deferred LTCG (`12.5%`) |

---

## 5. Step-by-Step Execution Routine

### Daily Routine (~10 min, after 3:45 PM IST close)
1. **Refresh EOD OHLCV data** into your local cache JSONs (or run `backtest_10y.py` / Bhavcopy MCP export).
2. **Manage open `Nifty 100` swing positions first:**
   - Has intraday/closing high touched **`+6%`** from actual fill? → Move GTT stop to at least **`Entry × 1.010`** (`+1.0%` BE floor).
   - Once armed, recompute **`max(current_SL, highest_high - 2.0 × ATR14)`** and raise GTT stop (never lower it).
   - Has a position hit **`60` trading days** without stopping out? → Queue exit at close.
3. **Run [`analyzer.py`](../.agents/skills/nse-stock-analyzer/scripts/analyzer.py)** on your `Nifty 100` universe with `--nifty` and `--vix` to note the current regime and any `BUY_SETUP` / `HIGH_CONVICTION` signals.

### Pre-Entry 6-Point Checklist (Before Placing Any `T+1 Open` Order)
- [ ] **Verdict check:** `BUY_SETUP` or `HIGH_CONVICTION` (not `SKIP_CHASE`, `SKIP_BULL_KNIFE`, `SKIP_EXTREME_CRASH`, or `SKIP_DOWNTREND`).
- [ ] **Data / CA check:** No `REJECT_CA_DATA`; verified no unadjusted split/bonus/demerger in the last 200 bars.
- [ ] **Fundamental & earnings veto:** Positive PAT/OCF, manageable debt, stable promoter holding, **≥ 3 trading days** away from earnings.
- [ ] **Portfolio caps:** `< 5` open positions, **0** open positions in the same NSE industry, **0** open positions in the same business group/conglomerate.
- [ ] **Fill-adjusted sizing:** Once filled near `T+1 open`, calculate `Qty = floor(min(capital × risk% × mult / (2 × ATR14), capital × max_alloc% × mult / Entry))` (capped at `20% × mult`, where `mult` = `1.0` Bull/Panic, `0.75` Sideways, `0.5` Bear).
- [ ] **Broker GTT stop placed:** Set `Entry - 2.0 × ATR14` immediately upon fill confirmation.

### Weekly Routine (Weekend, ~20 min)
1. **Check Friday weekly closes** on any mid/small-cap cyclical holdings against their **`7%` weekly-close stop** (`sl_cyclical`). Queue Monday open exits only if the weekly close breached the stop.
2. **Run [`scanner.py`](../.agents/skills/rlnarayanan/scripts/scanner.py) + [`analyzer.py`](../.agents/skills/nse-stock-analyzer/scripts/analyzer.py) side-by-side** on thematic watchlists (such as the 34-stock India–EU FTA list using corrected NSE tickers `PDSL`, `BHARATFORG`, `GVT&D`).
3. **Screen new fundamental / X ideas** with the 4-question **Tariff Arbitrage Test** (EU/export rev `>20%`, spare capacity, margin pricing power, clean balance sheet) and log verified calls + source URLs into [`db/`](../db/README.md) or a spreadsheet.

### Monthly / Quarterly Routine (~15 min)
1. **Rebalance passive core** toward target equity / liquid-fund split (and avoid churning small deviations to save tax).
2. **Update `Nifty 100` universe** after semi-annual NSE index reconstitutions (**March / September**).
3. **Audit live performance** — track actual fill slippage (vs `30 bps/side` assumption), win rate, realized P&L, and estimated STCG tax drag against your backtest baseline.

---

## 6. Copy-Paste CLI Workflow Recipes

All scripts run with **Python 3 standard library only** (`python3 -B` avoids writing `__pycache__` folders).

### 1. Refresh Cached NSE Data & Run 10-Year Benchmark
```bash
python3 -B .agents/skills/nse-stock-analyzer/scripts/backtest_10y.py \
  --out-json /tmp/backtest_10y_v24.json \
  --slippage-bps 30
```

### 2. Daily `Nifty 100` / Large-Cap Scan (`v2.4`)
```bash
CACHE=/tmp/nse_stock_analyzer_yf_cache
python3 -B .agents/skills/nse-stock-analyzer/scripts/analyzer.py \
  --nifty "$CACHE/NIFTY50.json" \
  --vix "$CACHE/INDIAVIX.json" \
  --capital 500000 --risk-pct 1.0 --max-alloc-pct 20.0 \
  "$CACHE/RELIANCE.json" "$CACHE/HDFCBANK.json" "$CACHE/TCS.json"
```
*(Append `--json` for structured output or `--as-of YYYY-MM-DD` to inspect a historical snapshot.)*

### 3. Side-by-Side Thematic / Watchlist Scan (`RLN Scanner` + `v2.4` Gate)
```bash
CACHE=/tmp/nse_stock_analyzer_yf_cache

# Step A: Spot oversold flushes & weekly cyclical stops (63-bar rolling 3M high)
python3 -B .agents/skills/rlnarayanan/scripts/scanner.py \
  "$CACHE/PDSL.json" "$CACHE/BHARATFORG.json" "$CACHE/GVT&D.json" \
  "$CACHE/VTL.json" "$CACHE/UPL.json" "$CACHE/SRF.json" "$CACHE/PIIND.json"

# Optional: Save signals to PostgreSQL (uses psql on PATH, transactional upsert)
python3 -B .agents/skills/rlnarayanan/scripts/scanner.py --save-db --db-name rlnarayanan_tracker \
  "$CACHE/VTL.json" "$CACHE/UPL.json" "$CACHE/SRF.json"

# Step B: Cross-check through v2.4 regime, 200-DMA, and CA-distortion gates
python3 -B .agents/skills/nse-stock-analyzer/scripts/analyzer.py \
  --nifty "$CACHE/NIFTY50.json" \
  --vix "$CACHE/INDIAVIX.json" \
  --capital 500000 \
  "$CACHE/PDSL.json" "$CACHE/BHARATFORG.json" "$CACHE/GVT&D.json" \
  "$CACHE/VTL.json" "$CACHE/UPL.json" "$CACHE/SRF.json" "$CACHE/PIIND.json"
```

### 4. Backtest a Custom Basket (`30 bps/side`)
```bash
CACHE=/tmp/nse_stock_analyzer_yf_cache
python3 -B .agents/skills/nse-stock-analyzer/scripts/backtest.py \
  --nifty "$CACHE/NIFTY50.json" \
  --vix "$CACHE/INDIAVIX.json" \
  --slippage-bps 30 --capital 500000 --max-slots 5 \
  "$CACHE/RELIANCE.json" "$CACHE/HDFCBANK.json" "$CACHE/TCS.json"
```

---

## 7. Rollout & Discipline Guardrails

- **Start small / paper-trade for 1–3 months** (or use micro sizing) to confirm your workflow, broker GTT execution, and real slippage vs the `30 bps/side` model before allocating full satellite capital.
- **Set explicit review triggers** instead of overriding stops emotionally:
  - Pause new active entries and review if the active satellite hits **`-18%` peak-to-trough DD** (exceeds the 10-year `Nifty 100` `v2.4` historical max DD of `-16.24%`).
  - Re-evaluate execution friction if live round-trip cost + slippage consistently exceeds **`80 bps`**.
- **True out-of-sample begins in 2027:** Historical thresholds were studied on `2017–2026` data (`4` merged symbols — `GSKCONS`, `HDFC`, `MINDTREE`, `PEL` — are unavailable on Yahoo Finance). Keep logging forward results cleanly to evaluate real-world edge over time.
