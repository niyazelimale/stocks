import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { parsePost, parseStockCalls } from "./parser.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

// 1. Parser unit tests against real @rlnarayanan post shapes
{
  const rel = parsePost({
    id: "2133410652391952764",
    url: "https://x.com/rlnarayanan/status/2133410652391952764",
    text: "Buy #Reliance / We have always held reliance now as a 6 -8 month target for 20% plus / CMP ₹1240-45 / ₹1221 is closing stop for reliance",
  });
  assert.equal(rel.action, "BUY");
  assert.ok(rel.symbols.includes("RELIANCE"));
  assert.deepEqual(rel.entry, { low: 1240, high: 1245, mid: 1242.5 });
  assert.deepEqual(rel.stop_loss, { price: 1221, type: "closing" });
  assert.ok(rel.risk_reward && rel.risk_reward.ratio > 10, `Expected high R:R, got ${JSON.stringify(rel.risk_reward)}`);
  assert.ok(rel.archetypes.includes("tactical_swing"));
}

{
  const tata = parsePost({
    text: "Buy Tata steel at ₹158-163 range / For a target of ₹280 / 24 months hold / Stop at ₹148 on a weekly close",
  });
  assert.equal(tata.action, "BUY");
  assert.ok(tata.symbols.includes("TATASTEEL"));
  assert.deepEqual(tata.entry, { low: 158, high: 163, mid: 160.5 });
  assert.deepEqual(tata.stop_loss, { price: 148, type: "weekly close" });
  assert.deepEqual(tata.target, { kind: "price", low: 280, high: 280, mid: 280 });
  assert.ok(tata.archetypes.includes("structural_compounder"));
  assert.ok(tata.risk_reward && tata.risk_reward.ratio > 9);
}

{
  const hcl = parsePost({
    text: "Buy HCLTECH again for 22-29% upside from here / Buying range ₹1510-1527 / Holding time 6-8 months",
  });
  assert.equal(hcl.action, "RE_BUY");
  assert.ok(hcl.symbols.includes("HCLTECH"));
  assert.deepEqual(hcl.entry, { low: 1510, high: 1527, mid: 1518.5 });
  assert.deepEqual(hcl.target, { kind: "percent", low_pct: 22, high_pct: 29, mid_pct: 25.5 });
}

{
  const pvr = parsePost({
    text: "PVRINOX / 12 months we have got 57% returns / Book profits",
  });
  assert.equal(pvr.action, "BOOK_PROFIT");
  assert.ok(pvr.symbols.includes("PVRINOX"));
}

{
  const nse = parsePost({
    text: "#NSE buy call / A ₹10 lakh investment is worth over ₹14 lakhs in about 76 days ... Do write to investmentz@gmail.com",
  });
  assert.equal(nse.has_promo_funnel, true);
  assert.ok(nse.symbols.includes("NSE"));
}

{
  const summary = parseStockCalls([
    { text: "Buy Adanipower for a target of ₹386 / CMP-184-186 / Holding time 24-32 months" },
    { text: "Pure philosophical quote with no stocks" },
  ]);
  assert.equal(summary.total_posts, 2);
  assert.equal(summary.actionable_calls, 1);
}

console.log("Parser tests passed.");

// 2. Stdio MCP JSON-RPC protocol smoke test
function runMcpSmokeTest() {
  return new Promise((resolve, reject) => {
    const child = spawn(process.execPath, [path.join(__dirname, "server.mjs")], {
      stdio: ["pipe", "pipe", "pipe"],
    });

    const responses = new Map();
    let buffer = "";
    let stderr = "";

    child.stderr.on("data", (d) => {
      stderr += d.toString();
    });

    child.stdout.on("data", (d) => {
      buffer += d.toString();
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        const msg = JSON.parse(line);
        responses.set(msg.id, msg);
        if (responses.has(1) && responses.has(2) && responses.has(3)) {
          child.kill();
          try {
            assert.equal(responses.get(1).result.serverInfo.name, "x-cdp-stocks-mcp");
            const tools = responses.get(2).result.tools.map((t) => t.name);
            assert.deepEqual(tools, [
              "check_chrome_status",
              "fetch_x_posts",
              "parse_stock_calls",
              "fetch_and_decode_rlnarayanan",
            ]);
            const parsed = JSON.parse(responses.get(3).result.content[0].text);
            assert.equal(parsed.actionable_calls, 1);
            assert.equal(parsed.calls[0].symbols[0], "ADANIPOWER");
            resolve();
          } catch (err) {
            reject(err);
          }
        }
      }
    });

    child.on("error", reject);
    child.on("exit", (code) => {
      if (!responses.has(3)) {
        reject(new Error(`MCP server exited early (code=${code}): ${stderr}`));
      }
    });

    child.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: 1, method: "initialize", params: {} }) + "\n");
    child.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: 2, method: "tools/list", params: {} }) + "\n");
    child.stdin.write(
      JSON.stringify({
        jsonrpc: "2.0",
        id: 3,
        method: "tools/call",
        params: {
          name: "parse_stock_calls",
          arguments: {
            posts: [
              { text: "Buy Adanipower for a target of ₹386 / CMP-184-186 / Holding time 24-32 months" },
            ],
          },
        },
      }) + "\n"
    );
  });
}

await runMcpSmokeTest();
console.log("MCP stdio protocol smoke test passed.");
