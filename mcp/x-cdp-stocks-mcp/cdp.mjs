import fs from "node:fs";
import os from "node:os";
import path from "node:path";

/**
 * Resolve Chrome's DevToolsActivePort file path across platforms.
 * Users can override via CHROME_DEVTOOLS_PORT_FILE env var.
 */
export function getDevToolsActivePortPath() {
  if (process.env.CHROME_DEVTOOLS_PORT_FILE) {
    return process.env.CHROME_DEVTOOLS_PORT_FILE;
  }

  const home = os.homedir();
  switch (process.platform) {
    case "darwin":
      return path.join(home, "Library", "Application Support", "Google", "Chrome", "DevToolsActivePort");
    case "win32": {
      const localAppData = process.env.LOCALAPPDATA || path.join(home, "AppData", "Local");
      return path.join(localAppData, "Google", "Chrome", "User Data", "DevToolsActivePort");
    }
    default:
      return path.join(home, ".config", "google-chrome", "DevToolsActivePort");
  }
}

/**
 * Read port and browser WebSocket path from DevToolsActivePort.
 */
export function readDevToolsActivePort() {
  const filePath = getDevToolsActivePortPath();
  if (!fs.existsSync(filePath)) {
    return {
      ok: false,
      filePath,
      error:
        "DevToolsActivePort not found. Open Chrome, navigate to chrome://inspect/#remote-debugging, enable remote debugging, and make sure you are signed into X.",
    };
  }

  const raw = fs.readFileSync(filePath, "utf8").trim();
  const lines = raw.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  if (lines.length < 1 || !/^\d+$/.test(lines[0])) {
    return {
      ok: false,
      filePath,
      error: `Invalid DevToolsActivePort contents at ${filePath}. Restart Chrome remote debugging.`,
    };
  }

  const port = Number(lines[0]);
  const wsPath = lines[1] || "";
  return {
    ok: true,
    filePath,
    port,
    httpUrl: `http://127.0.0.1:${port}`,
    browserWsUrl: wsPath ? `ws://127.0.0.1:${port}${wsPath}` : null,
  };
}

/**
 * Check whether Chrome's CDP HTTP endpoint is reachable.
 */
export async function checkChromeStatus() {
  const info = readDevToolsActivePort();
  if (!info.ok) {
    return {
      connected: false,
      ...info,
    };
  }

  try {
    const res = await fetch(`${info.httpUrl}/json/version`, {
      signal: AbortSignal.timeout(4000),
    });
    if (!res.ok) {
      return {
        connected: false,
        filePath: info.filePath,
        port: info.port,
        error: `CDP /json/version returned HTTP ${res.status}.`,
      };
    }
    const version = await res.json();
    return {
      connected: true,
      filePath: info.filePath,
      port: info.port,
      browser: version.Browser,
      protocolVersion: version["Protocol-Version"],
      webSocketDebuggerUrl: version.webSocketDebuggerUrl || info.browserWsUrl,
    };
  } catch (err) {
    return {
      connected: false,
      filePath: info.filePath,
      port: info.port,
      error: `Failed to reach Chrome CDP at ${info.httpUrl}: ${err.message}. Ensure Chrome is running and remote debugging is enabled.`,
    };
  }
}

/**
 * Minimal CDP WebSocket client using Node's built-in global WebSocket.
 */
export class CdpClient {
  constructor(wsUrl) {
    this.wsUrl = wsUrl;
    this.ws = null;
    this.nextId = 1;
    this.pending = new Map();
  }

  async connect(timeoutMs = 10000) {
    return new Promise((resolve, reject) => {
      const ws = new WebSocket(this.wsUrl);
      this.ws = ws;

      const timer = setTimeout(() => {
        ws.close();
        reject(new Error(`Timed out connecting to CDP WebSocket (${this.wsUrl})`));
      }, timeoutMs);

      ws.addEventListener("open", () => {
        clearTimeout(timer);
        resolve();
      });

      ws.addEventListener("error", (err) => {
        clearTimeout(timer);
        reject(new Error(`CDP WebSocket error: ${err?.message || "connection failed"}`));
      });

      ws.addEventListener("message", (event) => {
        let msg;
        try {
          msg = JSON.parse(String(event.data));
        } catch {
          return;
        }
        if (msg.id && this.pending.has(msg.id)) {
          const entry = this.pending.get(msg.id);
          this.pending.delete(msg.id);
          clearTimeout(entry.timer);
          if (msg.error) {
            entry.reject(new Error(`CDP error (${msg.error.code}): ${msg.error.message}`));
          } else {
            entry.resolve(msg.result);
          }
        }
      });

      ws.addEventListener("close", () => {
        for (const [id, entry] of this.pending.entries()) {
          clearTimeout(entry.timer);
          entry.reject(new Error("CDP WebSocket closed before response"));
          this.pending.delete(id);
        }
      });
    });
  }

  send(method, params = {}, timeoutMs = 20000) {
    return new Promise((resolve, reject) => {
      if (!this.ws || this.ws.readyState !== WebSocket.OPEN) {
        reject(new Error("CDP WebSocket is not open"));
        return;
      }
      const id = this.nextId++;
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`CDP command timed out: ${method}`));
      }, timeoutMs);
      this.pending.set(id, { resolve, reject, timer });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  close() {
    if (this.ws) {
      try {
        this.ws.close();
      } catch {
        // ignore close error
      }
      this.ws = null;
    }
  }
}

const DEFAULT_QUERY =
  "stock OR stocks OR market OR nifty OR invest OR compounding OR valuation OR sector";

function buildTargetUrl({ handle, mode, query }) {
  const cleanHandle = String(handle || "rlnarayanan").replace(/^@/, "").trim();
  if (mode === "profile") {
    return `https://x.com/${encodeURIComponent(cleanHandle)}`;
  }
  if (mode === "articles") {
    return `https://x.com/${encodeURIComponent(cleanHandle)}/articles`;
  }
  const q = `from:${cleanHandle} (${query || DEFAULT_QUERY})`;
  return `https://x.com/search?q=${encodeURIComponent(q)}&src=typed_query&f=live`;
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * Fetch X posts using the user's already-running, logged-in Chrome via CDP.
 * Explicitly stops and reports login_required if X displays a login wall or CAPTCHA.
 */
export async function fetchXPosts({
  handle = "rlnarayanan",
  mode = "search",
  query = DEFAULT_QUERY,
  scrolls = 4,
  maxPosts = 30,
  waitMs = 3500,
} = {}) {
  const status = await checkChromeStatus();
  if (!status.connected) {
    return {
      ok: false,
      login_required: false,
      error: status.error,
      setup_hint: "Open chrome://inspect/#remote-debugging in Chrome and enable remote debugging.",
    };
  }

  const targetUrl = buildTargetUrl({ handle, mode, query });
  const cappedScrolls = Math.max(0, Math.min(Number(scrolls) || 0, 12));
  const cappedMax = Math.max(1, Math.min(Number(maxPosts) || 30, 100));
  const initialWait = Math.max(1500, Math.min(Number(waitMs) || 3500, 15000));

  let createdTargetId = null;
  let client = null;
  const baseHttp = `http://127.0.0.1:${status.port}`;

  try {
    // Open a dedicated tab so we never disturb the user's active tab.
    const createRes = await fetch(
      `${baseHttp}/json/new?${encodeURIComponent(targetUrl)}`,
      { method: "PUT", signal: AbortSignal.timeout(8000) }
    );
    if (!createRes.ok) {
      throw new Error(`CDP /json/new failed with HTTP ${createRes.status}`);
    }
    const target = await createRes.json();
    createdTargetId = target.id;

    if (!target.webSocketDebuggerUrl) {
      throw new Error("Chrome did not return webSocketDebuggerUrl for new tab");
    }

    client = new CdpClient(target.webSocketDebuggerUrl);
    await client.connect();
    await client.send("Page.enable");
    await client.send("Runtime.enable");

    await sleep(initialWait);

    const collected = new Map();
    let loginRequired = false;
    let finalUrl = targetUrl;

    const extractExpr = `(() => {
      const href = location.href;
      const bodyText = document.body ? document.body.innerText : "";
      const loginWall =
        href.includes("/i/jf/onboarding") ||
        href.includes("/login") ||
        /Sign in to X|Log in to X|Continue to X/i.test(bodyText.slice(0, 1500)) ||
        /verify you are human|captcha|arkose/i.test(bodyText.slice(0, 1500));

      const articles = Array.from(document.querySelectorAll('article[data-testid="tweet"]'));
      const posts = articles.map((el) => {
        const timeEl = el.querySelector("time");
        const statusLink = el.querySelector('a[href*="/status/"]');
        const textEl = el.querySelector('div[data-testid="tweetText"]');
        const hasMedia = Boolean(
          el.querySelector('[data-testid="tweetPhoto"], [data-testid="videoPlayer"], video')
        );
        const relHref = statusLink ? statusLink.getAttribute("href") : "";
        const fullUrl = relHref
          ? (relHref.startsWith("http") ? relHref : "https://x.com" + relHref)
          : "";
        const idMatch = fullUrl.match(/status\\/(\\d+)/);
        return {
          id: idMatch ? idMatch[1] : "",
          url: fullUrl,
          datetime: timeEl ? timeEl.getAttribute("datetime") : "",
          display_time: timeEl ? timeEl.textContent : "",
          text: textEl ? textEl.innerText.trim() : "",
          has_media: hasMedia,
        };
      }).filter((p) => p.text || p.url);

      return { href, loginWall, posts };
    })()`;

    for (let i = 0; i <= cappedScrolls; i++) {
      const evalRes = await client.send("Runtime.evaluate", {
        expression: extractExpr,
        returnByValue: true,
      });

      const snapshot = evalRes?.result?.value;
      if (snapshot) {
        finalUrl = snapshot.href || finalUrl;
        for (const p of snapshot.posts || []) {
          const key = p.id || p.url || p.text.slice(0, 80);
          if (key && !collected.has(key)) {
            collected.set(key, p);
          }
        }
        if (snapshot.loginWall && collected.size <= 4) {
          loginRequired = true;
          break;
        }
      }

      if (collected.size >= cappedMax || i === cappedScrolls) {
        break;
      }

      await client.send("Runtime.evaluate", {
        expression: "window.scrollBy(0, Math.floor(window.innerHeight * 2.2));",
      });
      await sleep(1800);
    }

    const posts = Array.from(collected.values()).slice(0, cappedMax);

    return {
      ok: true,
      handle: String(handle).replace(/^@/, ""),
      mode,
      source_url: targetUrl,
      final_url: finalUrl,
      login_required: loginRequired,
      count: posts.length,
      posts,
      ...(loginRequired
        ? {
            note: "X displayed a login/verification wall. Please sign into X in Google Chrome manually and re-run this tool. No bypass was attempted.",
          }
        : {}),
    };
  } catch (err) {
    return {
      ok: false,
      login_required: false,
      source_url: targetUrl,
      error: err.message,
    };
  } finally {
    if (client) client.close();
    if (createdTargetId) {
      try {
        await fetch(`${baseHttp}/json/close/${createdTargetId}`, {
          signal: AbortSignal.timeout(3000),
        });
      } catch {
        // ignore tab close error
      }
    }
  }
}
