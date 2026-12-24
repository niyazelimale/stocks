# `x-cdp-stocks-mcp`

Zero-dependency stdio MCP server (Node.js 22+) that pulls X/Twitter posts through
your **already-running, logged-in Google Chrome** using the Chrome DevTools
Protocol (`chrome://inspect/#remote-debugging`) and decodes stock market calls
using the `@rlnarayanan` playbook.

## Prerequisites
1. Node.js 22+ (uses built-in global `WebSocket` and `fetch`).
2. Google Chrome with remote debugging enabled at `chrome://inspect/#remote-debugging`.
3. Signed in to X in Chrome (this server **never** bypasses login walls or CAPTCHAs;
   it stops and reports `login_required: true` if prompted).

## Exposed Tools
- `check_chrome_status` — Verifies `DevToolsActivePort` and pings `/json/version`.
- `fetch_x_posts` — Opens a temporary tab in Chrome (`mode: "search" | "profile" | "articles"`),
  scrolls, extracts unique tweets, and closes the tab.
- `parse_stock_calls` — Offline parser that extracts action, symbols, entry range,
  stop-loss (closing vs weekly close), target, horizon, implied risk:reward,
  archetypes, and promo-funnel flags.
- `fetch_and_decode_rlnarayanan` — Runs `fetch_x_posts` + `parse_stock_calls` for
  `@rlnarayanan` in one call.

## Antigravity MCP Config (`~/.gemini/config/mcp_config.json`)

```json
{
  "mcpServers": {
    "x-cdp-stocks-mcp": {
      "command": "node",
      "args": [
        "/Users/niyazea/Documents/Work/github/stocks/mcp/x-cdp-stocks-mcp/server.mjs"
      ]
    }
  }
}
```

## Self-Test

```bash
cd /Users/niyazea/Documents/Work/github/stocks/mcp/x-cdp-stocks-mcp
npm test
```
