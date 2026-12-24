#!/usr/bin/env node
/**
 * Stdio MCP Server: x-cdp-stocks-mcp
 * Connects to the user's already-running, logged-in Google Chrome via CDP
 * (chrome://inspect/#remote-debugging) to pull X/Twitter posts and decode
 * stock market calls using the @rlnarayanan playbook.
 */
import readline from "node:readline";
import { checkChromeStatus, fetchXPosts } from "./cdp.mjs";
import { parseStockCalls } from "./parser.mjs";

const SERVER_INFO = {
  name: "x-cdp-stocks-mcp",
  version: "1.0.0",
};

const PROTOCOL_VERSION = "2024-11-05";

const TOOLS = [
  {
    name: "check_chrome_status",
    description:
      "Check whether Google Chrome remote debugging is active (reads DevToolsActivePort and pings /json/version). Use this before fetching X posts.",
    inputSchema: {
      type: "object",
      properties: {},
      additionalProperties: false,
    },
  },
  {
    name: "fetch_x_posts",
    description:
      "Fetch posts from X/Twitter via the user's already-logged-in Chrome browser (CDP). Respects login walls and CAPTCHAs — never bypasses them. Supports live search (best for stock posts), profile timeline, and articles tab.",
    inputSchema: {
      type: "object",
      properties: {
        handle: {
          type: "string",
          description: "X handle without @ (defaults to 'rlnarayanan').",
          default: "rlnarayanan",
        },
        mode: {
          type: "string",
          enum: ["search", "profile", "articles"],
          description:
            "'search' uses live from:<handle> query (default), 'profile' reads main timeline, 'articles' reads the Articles tab.",
          default: "search",
        },
        query: {
          type: "string",
          description:
            "Search keywords used when mode='search'. Defaults to stock/market/investing keywords.",
        },
        scrolls: {
          type: "integer",
          description: "How many scroll steps to perform (0–12, default 4).",
          default: 4,
        },
        maxPosts: {
          type: "integer",
          description: "Maximum number of unique posts to return (1–100, default 30).",
          default: 30,
        },
        waitMs: {
          type: "integer",
          description: "Initial wait after opening tab in milliseconds (1500–15000, default 3500).",
          default: 3500,
        },
      },
      additionalProperties: false,
    },
  },
  {
    name: "parse_stock_calls",
    description:
      "Decode raw X posts into structured stock trade cards (action, symbols, entry range, stop-loss type/price, target price/% upside, horizon, implied risk/reward ratio, archetype, and promo-funnel flags). Pure offline parser.",
    inputSchema: {
      type: "object",
      properties: {
        posts: {
          type: "array",
          description: "Array of post objects ({ text, url?, datetime?, id? }) or raw strings.",
          items: {
            oneOf: [
              { type: "string" },
              {
                type: "object",
                properties: {
                  id: { type: "string" },
                  url: { type: "string" },
                  datetime: { type: "string" },
                  text: { type: "string" },
                },
                required: ["text"],
              },
            ],
          },
        },
      },
      required: ["posts"],
      additionalProperties: false,
    },
  },
  {
    name: "fetch_and_decode_rlnarayanan",
    description:
      "Convenience tool: fetch @rlnarayanan's stock-related posts via the user's logged-in Chrome (CDP) and immediately decode them into structured trade cards with implied risk/reward ratios and promo-funnel flags.",
    inputSchema: {
      type: "object",
      properties: {
        mode: {
          type: "string",
          enum: ["search", "profile", "articles"],
          default: "search",
        },
        query: {
          type: "string",
          description: "Optional custom keyword query for mode='search'.",
        },
        scrolls: {
          type: "integer",
          default: 4,
        },
        maxPosts: {
          type: "integer",
          default: 30,
        },
      },
      additionalProperties: false,
    },
  },
];

function sendMessage(msg) {
  process.stdout.write(`${JSON.stringify(msg)}\n`);
}

function sendResult(id, result) {
  sendMessage({ jsonrpc: "2.0", id, result });
}

function sendError(id, code, message) {
  sendMessage({ jsonrpc: "2.0", id, error: { code, message } });
}

async function handleToolCall(name, args = {}) {
  switch (name) {
    case "check_chrome_status": {
      const result = await checkChromeStatus();
      return {
        content: [{ type: "text", text: JSON.stringify(result, null, 2) }],
      };
    }

    case "fetch_x_posts": {
      const result = await fetchXPosts(args);
      return {
        isError: !result.ok,
        content: [{ type: "text", text: JSON.stringify(result, null, 2) }],
      };
    }

    case "parse_stock_calls": {
      const result = parseStockCalls(args.posts || []);
      return {
        content: [{ type: "text", text: JSON.stringify(result, null, 2) }],
      };
    }

    case "fetch_and_decode_rlnarayanan": {
      const fetched = await fetchXPosts({
        handle: "rlnarayanan",
        mode: args.mode || "search",
        query: args.query,
        scrolls: args.scrolls ?? 4,
        maxPosts: args.maxPosts ?? 30,
      });
      if (!fetched.ok) {
        return {
          isError: true,
          content: [{ type: "text", text: JSON.stringify(fetched, null, 2) }],
        };
      }
      const decoded = parseStockCalls(fetched.posts);
      return {
        content: [
          {
            type: "text",
            text: JSON.stringify(
              {
                source_url: fetched.source_url,
                login_required: fetched.login_required,
                note: fetched.note,
                ...decoded,
              },
              null,
              2
            ),
          },
        ],
      };
    }

    default:
      throw new Error(`Unknown tool: ${name}`);
  }
}

async function handleRequest(req) {
  const { id, method, params } = req;

  if (method === "notifications/initialized" || method === "notifications/cancelled") {
    return;
  }

  if (method === "initialize") {
    sendResult(id, {
      protocolVersion: params?.protocolVersion || PROTOCOL_VERSION,
      capabilities: {
        tools: {},
      },
      serverInfo: SERVER_INFO,
    });
    return;
  }

  if (method === "ping") {
    sendResult(id, {});
    return;
  }

  if (method === "tools/list") {
    sendResult(id, { tools: TOOLS });
    return;
  }

  if (method === "tools/call") {
    try {
      const result = await handleToolCall(params?.name, params?.arguments || {});
      sendResult(id, result);
    } catch (err) {
      sendResult(id, {
        isError: true,
        content: [{ type: "text", text: `Tool error: ${err.message}` }],
      });
    }
    return;
  }

  if (id !== undefined && id !== null) {
    sendError(id, -32601, `Method not found: ${method}`);
  }
}

const rl = readline.createInterface({
  input: process.stdin,
  crlfDelay: Infinity,
});

rl.on("line", (line) => {
  const trimmed = line.trim();
  if (!trimmed) return;
  let req;
  try {
    req = JSON.parse(trimmed);
  } catch (err) {
    sendError(null, -32700, `Parse error: ${err.message}`);
    return;
  }
  handleRequest(req).catch((err) => {
    if (req?.id !== undefined) {
      sendError(req.id, -32603, err.message);
    }
  });
});
