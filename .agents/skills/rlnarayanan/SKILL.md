---
name: rlnarayanan
description: >-
  Use this skill when the user asks to analyze, decode, track, or reverse-engineer
  stock market suggestions, posts, articles, or watchlists from @rlnarayanan
  ("Riseyourself" RL Narayanan) on X/Twitter, or apply his investing playbook
  (two-speed swing vs compounder split, tight closing-stop R:R, SOTP deep value,
  India–EU FTA Tariff Arbitrage Test) to NSE stocks.
---

# RL Narayanan (`@rlnarayanan`) Stock Playbook

Use this skill to fetch, decode, evaluate, and cross-check stock market posts and
frameworks from **“Riseyourself” RL Narayanan** (`https://x.com/rlnarayanan`) against
live NSE market data.

> **Disclaimer:** Educational and research analysis only — never present outputs as
> personalized investment advice.

## 1. Data Collection Workflow (Chrome CDP Method)

X blocks full timeline scrolling and `/articles` behind a login wall when
unauthenticated. Use the companion MCP server [`x-cdp-stocks-mcp`](../../../mcp/x-cdp-stocks-mcp/README.md)
(or Chrome DevTools via the user's signed-in Chrome session):

1. Verify Chrome remote debugging is active using `check_chrome_status`.
   - If unavailable, instruct the user to open `chrome://inspect/#remote-debugging`
     in Google Chrome and enable remote debugging, and stay logged into X.
2. Fetch posts via `fetch_x_posts` (or `fetch_and_decode_rlnarayanan`):
   - **Live stock search (default, highest signal):**
     `mode: "search"`, `handle: "rlnarayanan"`,
     `query: "stock OR stocks OR market OR nifty OR invest OR compounding OR valuation OR sector"`
   - **Articles tab:** `mode: "articles"`, `handle: "rlnarayanan"`
   - **Profile tab:** `mode: "profile"`, `handle: "rlnarayanan"`
     *(Note: during Margazhi/December his top posts are daily Tamil Thiruppavai
     devotional videos — always use `mode: "search"` or scroll deeper.)*
3. If the tool reports `login_required: true`, **stop and ask the user to log in to X**
   in Chrome. Never attempt to bypass logins, paywalls, or CAPTCHAs.
4. Decode raw posts with `parse_stock_calls` to extract action, symbols, entry range,
   stop-loss (closing vs weekly closing), target, horizon, implied risk/reward, and
   archetype.
5. Cross-check every NSE symbol against live/latest market data (e.g., `nse-bhavcopy`
   `get_bulk_quote` or `nse-cm-market` `cm_get_stock_quote`) to compare his stated
   CMP/entry against current price, distance to stop-loss, and remaining upside.

## 2. The Reverse-Engineered Playbook

Apply these 4 rules when decoding or scoring a post from `@rlnarayanan`:

### A. Two-Speed Horizon Split
- **Tactical Swings (4–8 months, +13% to +29%):** Liquid Nifty large caps
  (`RELIANCE`, `HCLTECH`, `PVRINOX`). Expect early profit-booking if the move
  happens quickly (e.g., booking +12% in 4 trading days on `HCLTECH`, then re-entering
  on pullbacks).
- **Structural Compounders (24–32+ months to multi-year):** Cyclical turnarounds and
  policy plays (`ADANIPOWER`, `TATASTEEL`, `ZYDUSLIFE`, PSU banks). On multi-baggers,
  look for his **100%-recycling rule**: book profits on every 100% move and re-buy
  lower.

### B. Asymmetric Tight-Stop Math
Explicit swing setups anchor near support with **closing or weekly-closing stops**
(ignoring intraday wicks):
- Calculate:
  - `risk_pct = (entry_mid - stop_loss) / entry_mid * 100`
  - `reward_pct = (target - entry_mid) / entry_mid * 100`
  - `risk_reward = reward_pct / risk_pct`
- Flag setups where current price is **within ~2% of his closing stop** or **>5%
  underwater** from his stated entry.

### C. Idea-Generation Archetypes
Classify every thesis into one of these buckets:
1. **Deep Value / Holding-Company SOTP:** Market cap trading at a wide discount to
   listed investments + land (benchmark example: `ALEMBICLTD`).
2. **Policy, Macro & Bottleneck Arbitrage:** Apply his 4-question
   **Tariff Arbitrage Test** from the India–EU FTA article:
   - Is EU/export revenue **>20%**?
   - Does it have **spare capacity**?
   - Can it **hold margins** (pricing power vs buyer pushback)?
   - Is the **balance sheet clean** (working capital for order surges)?
   Also check power peak-deficit, banking foreign capital inflows, and copper proxy
   plays.
3. **Contrarian Large-Cap Dip Buying:** Beaten-down leaders with clean promoter
   governance. He explicitly warns against low-promoter penny stocks (*"mouse trap"*).
4. **Core Allocation Template (`#NiftyETF`):** ~40% Large Cap / ~30% Mid Cap /
   ~30% Small Cap.

### D. Signal vs Noise Audit (Always Include)
Whenever summarizing `@rlnarayanan`'s posts for the user, explicitly call out:
- **Drawdowns & missed entries** alongside celebrated multi-bagger recaps (avoid
  survivorship/recap bias).
- **Commercial/lead-gen funnels:** flag posts directing readers to
  `investmentz@gmail.com` or branded programs (`#ProjectProsperity2047`,
  `#ProjectWealth`), especially for unlisted pre-IPO references (`#NSE`).
- **Exact post dates and URLs** so the user can verify every claim.

## 3. RLN Oversold Flush Technical Scanner

Backtesting `@rlnarayanan`'s dated NSE calls showed his entries cluster in an
**oversold mean-reversion / capitulation** zone (`RSI(14) 18–33`, `-6% to -9%`
below 20-DMA, `-11% to -18%` off 3-month highs, sharp 5-day flush, and heavy
volume on cyclicals). The only outlier (`HCLTECH #2`, RSI 59.8, +5.8% above
20-DMA) is his worst open call.

Run the bundled scanner [scanner.py](./scripts/scanner.py) against
`nse-bhavcopy` `get_stock_history` JSON files (or backtest with `--as-of`):

```bash
python3 .agents/skills/rlnarayanan/scripts/scanner.py path/to/*.json
python3 .agents/skills/rlnarayanan/scripts/scanner.py --as-of 2026-12-17 path/to/RELIANCE.json
python3 .agents/skills/rlnarayanan/scripts/scanner.py --save-db path/to/*.json
```

Scoring (`0–100`):
- `RSI(14) <= 35` (+30; `<= 32` +35)
- `Close <= -5%` below 20-DMA (+20)
- Drawdown `-10% to -25%` off 3-month high (+20)
- `5-day return <= -5%` (+15)
- `Volume >= 2.0×` 20-day avg (+10 capitulation bonus)
- **Anti-chase gate:** `RSI(14) > 50` or `Close > 20-DMA` → `SKIP_CHASE`

Suggested stop templates computed per stock:
- **Large cap:** ~0.75% below 10-day swing low (closing stop)
- **Cyclical:** ~7% below 10-day swing low (weekly-close stop)

## 4. Reference Baseline
See [watchlist-and-rules.md](./references/watchlist-and-rules.md) for the Dec 2026
decoded call snapshot, India–EU FTA tiered watchlist, and banking thesis context.

## 5. Validation
After running this workflow, verify that:
- Every extracted stock call cites its exact X post URL and date (or marks it
  unverified).
- Every NSE price/return check reports the quote date from the market data tool.
- Active calls clearly separate **profit/target**, **flat/near stop**, and
  **underwater** statuses.
- Exclude retrospective recap/reply posts from forward win-rate benchmarks.
