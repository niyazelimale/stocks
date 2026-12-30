import type { MarketId, PendingSyncOp, Settings, SyncBundle, SyncConfig, SyncOpType, Trade } from "./types";

const DB_NAME = "dualmarket_offline_v1";
const STORE_NAME = "kv";
const SYNC_CFG_KEY = "sync_config_v1";
const BUNDLE_KEY = "sync_bundle_v1";
const OPS_KEY = "pending_sync_ops_v1";
const LOCAL_PORTFOLIO_KEY = "local_portfolio_v1";

export const IS_STATIC_BUILD = import.meta.env.VITE_STATIC_MODE === "1";

export interface LocalMarketPortfolio {
  open_trades: Trade[];
  closed_trades: Trade[];
  settings?: Partial<Settings>;
}

export interface LocalPortfolioState {
  nextId: number;
  markets: Record<MarketId, LocalMarketPortfolio>;
}

function emptyLocalPortfolio(): LocalPortfolioState {
  return {
    nextId: 1,
    markets: {
      NSE: { open_trades: [], closed_trades: [] },
      NASDAQ: { open_trades: [], closed_trades: [] },
    },
  };
}

export function isStaticModeActive(): boolean {
  return IS_STATIC_BUILD && !getSyncConfig().serverUrl;
}

export function isNativeCapacitor(): boolean {
  try {
    return Boolean((window as any).Capacitor?.isNativePlatform?.());
  } catch {
    return false;
  }
}

export function getSyncConfig(): SyncConfig {
  try {
    const raw = window.localStorage.getItem(SYNC_CFG_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      return {
        serverUrl: String(parsed.serverUrl || "").trim().replace(/\/+$/, ""),
        pin: String(parsed.pin || "").trim(),
      };
    }
  } catch {
    // ignore storage errors
  }
  return { serverUrl: "", pin: "" };
}

export function setSyncConfig(cfg: SyncConfig): SyncConfig {
  const clean: SyncConfig = {
    serverUrl: String(cfg.serverUrl || "").trim().replace(/\/+$/, ""),
    pin: String(cfg.pin || "").trim(),
  };
  try {
    window.localStorage.setItem(SYNC_CFG_KEY, JSON.stringify(clean));
  } catch {
    // ignore
  }
  return clean;
}

function openDb(): Promise<IDBDatabase | null> {
  return new Promise((resolve) => {
    if (typeof indexedDB === "undefined") {
      resolve(null);
      return;
    }
    try {
      const req = indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains(STORE_NAME)) {
          db.createObjectStore(STORE_NAME);
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
}

async function kvGet<T>(key: string): Promise<T | null> {
  const db = await openDb();
  if (db) {
    return new Promise((resolve) => {
      try {
        const tx = db.transaction(STORE_NAME, "readonly");
        const store = tx.objectStore(STORE_NAME);
        const req = store.get(key);
        req.onsuccess = () => resolve((req.result as T) ?? null);
        req.onerror = () => resolve(null);
      } catch {
        resolve(null);
      }
    });
  }
  try {
    const raw = window.localStorage.getItem(`idb_fb_${key}`);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

async function kvSet<T>(key: string, value: T): Promise<void> {
  const db = await openDb();
  if (db) {
    await new Promise<void>((resolve) => {
      try {
        const tx = db.transaction(STORE_NAME, "readwrite");
        tx.objectStore(STORE_NAME).put(value, key);
        tx.oncomplete = () => resolve();
        tx.onerror = () => resolve();
      } catch {
        resolve();
      }
    });
    return;
  }
  try {
    window.localStorage.setItem(`idb_fb_${key}`, JSON.stringify(value));
  } catch {
    // ignore quota errors
  }
}

export async function saveBundle(bundle: SyncBundle): Promise<void> {
  await kvSet(BUNDLE_KEY, bundle);
}

export async function loadBundle(): Promise<SyncBundle | null> {
  return kvGet<SyncBundle>(BUNDLE_KEY);
}

export async function getPendingOps(): Promise<PendingSyncOp[]> {
  return (await kvGet<PendingSyncOp[]>(OPS_KEY)) || [];
}

export async function enqueueOp(op: PendingSyncOp): Promise<PendingSyncOp[]> {
  const existing = await getPendingOps();
  const next = [...existing, op];
  await kvSet(OPS_KEY, next);
  return next;
}
export async function removeAppliedOps(appliedIds: string[]): Promise<PendingSyncOp[]> {
  if (!appliedIds.length) return getPendingOps();
  const idSet = new Set(appliedIds);
  const existing = await getPendingOps();
  const next = existing.filter((op) => !idSet.has(op.client_op_id));
  await kvSet(OPS_KEY, next);
  return next;
}
export async function clearPendingOps(): Promise<void> {
  await kvSet(OPS_KEY, []);
}

export function makeClientOpId(): string {
  return `op_${Date.now()}_${Math.random().toString(36).slice(2, 9)}`;
}

function recomputeMarketKpis(ov: SyncBundle["markets"]["NSE"]["overview"]) {
  const invested = ov.open_trades.reduce((acc, t) => acc + t.entry_price * t.qty, 0);
  const mv = ov.open_trades.reduce((acc, t) => acc + (t.latest_close ?? t.entry_price) * t.qty, 0);
  const unreal = mv - invested;
  const realized = ov.closed_trades.reduce(
    (acc, t) => acc + ((t.exit_price ?? t.entry_price) - t.entry_price) * t.qty,
    0
  );
  const wins = ov.closed_trades.filter((t) => (t.exit_price ?? t.entry_price) > t.entry_price).length;
  const cap = ov.settings.capital ?? ov.settings.capital_inr;
  const maxSlots = ov.settings.max_slots;
  const cash = Math.max(0, cap - invested);
  ov.kpis = {
    ...ov.kpis,
    capital_inr: Math.round(cap * 100) / 100,
    slot_capital_inr: Math.round((cap / Math.max(1, maxSlots)) * 100) / 100,
    max_slots: maxSlots,
    open_slots: ov.open_trades.length,
    free_slots: Math.max(0, maxSlots - ov.open_trades.length),
    invested_inr: Math.round(invested * 100) / 100,
    market_value_inr: Math.round(mv * 100) / 100,
    unrealized_pnl_inr: Math.round(unreal * 100) / 100,
    unrealized_pnl_pct: invested > 0 ? Math.round((unreal / invested) * 10000) / 100 : 0,
    realized_pnl_inr: Math.round(realized * 100) / 100,
    closed_count: ov.closed_trades.length,
    win_rate_pct: ov.closed_trades.length > 0 ? Math.round((wins / ov.closed_trades.length) * 1000) / 10 : 0,
    liquidbees_inr: Math.round(cash * 100) / 100,
    est_annual_liquid_inr: Math.round(cash * (ov.settings.cash_apr_pct / 100) * 100) / 100,
  };
}

export function applyOptimisticOpToBundle(bundle: SyncBundle, op: PendingSyncOp): SyncBundle {
  const next: SyncBundle = JSON.parse(JSON.stringify(bundle));
  const m = op.market;
  const ov = next.markets[m]?.overview;
  if (!ov) return next;
  const p = op.payload || {};

  if (op.type === "CREATE_TRADE") {
    const tempId = -Math.floor(Date.now() % 1_000_000_000);
    const entryPx = Number(p.entry_price || 0);
    const qty = Number(p.qty || 1);
    const tr: Trade = {
      id: tempId,
      market: m,
      symbol: String(p.symbol || "").toUpperCase(),
      engine: (p.engine || "A") as "A" | "B" | "MANUAL",
      status: "OPEN",
      entry_date: String(p.entry_date || new Date().toISOString().slice(0, 10)),
      entry_price: entryPx,
      qty,
      initial_sl: p.initial_sl ?? null,
      current_sl: p.initial_sl ?? null,
      be_trigger: p.be_trigger ?? null,
      peak_price: entryPx,
      exit_date: null,
      exit_price: null,
      exit_reason: null,
      notes: `${p.notes || ""} [Pending sync]`.trim(),
      created_at: op.queued_at,
      latest_close: entryPx,
      invested_inr: entryPx * qty,
      market_value_inr: entryPx * qty,
      unrealized_pnl_inr: 0,
      unrealized_pnl_pct: 0,
    };
    ov.open_trades.unshift(tr);
    recomputeMarketKpis(ov);
  } else if (op.type === "SELL_TRADE") {
    const tid = Number(p.trade_id ?? p.id);
    const idx = ov.open_trades.findIndex((t) => t.id === tid);
    if (idx >= 0) {
      const tr = ov.open_trades[idx];
      const sellQty = Math.min(tr.qty, Number(p.sell_qty || tr.qty));
      const exitPx = Number(p.exit_price || tr.entry_price);
      const closed: Trade = {
        ...tr,
        qty: sellQty,
        status: "CLOSED",
        exit_date: String(p.exit_date || new Date().toISOString().slice(0, 10)),
        exit_price: exitPx,
        exit_reason: String(p.exit_reason || "MANUAL_EXIT"),
        realized_pnl_inr: (exitPx - tr.entry_price) * sellQty,
        realized_pnl_pct: tr.entry_price > 0 ? ((exitPx / tr.entry_price) - 1) * 100 : 0,
        notes: `${p.notes ?? tr.notes ?? ""} [Pending sync]`.trim(),
      };
      if (sellQty < tr.qty) {
        tr.qty -= sellQty;
      } else {
        ov.open_trades.splice(idx, 1);
      }
      ov.closed_trades.unshift(closed);
      recomputeMarketKpis(ov);
    }
  } else if (op.type === "PATCH_TRADE") {
    const tid = Number(p.trade_id ?? p.id);
    const tr = ov.open_trades.find((t) => t.id === tid);
    if (tr) {
      if (p.current_sl !== undefined) tr.current_sl = Number(p.current_sl);
      if (p.peak_price !== undefined) tr.peak_price = Number(p.peak_price);
      if (p.notes !== undefined) tr.notes = String(p.notes);
    }
  } else if (op.type === "DELETE_TRADE") {
    const tid = Number(p.trade_id ?? p.id);
    ov.open_trades = ov.open_trades.filter((t) => t.id !== tid);
    ov.closed_trades = ov.closed_trades.filter((t) => t.id !== tid);
    recomputeMarketKpis(ov);
  } else if (op.type === "UPDATE_SETTINGS") {
    ov.settings = { ...ov.settings, ...p };
    recomputeMarketKpis(ov);
  }

  return next;
}

export async function loadLocalPortfolio(): Promise<LocalPortfolioState> {
  const saved = await kvGet<LocalPortfolioState>(LOCAL_PORTFOLIO_KEY);
  if (!saved || typeof saved !== "object" || !saved.markets) {
    return emptyLocalPortfolio();
  }
  return {
    nextId: Number.isFinite(saved.nextId) && saved.nextId >= 1 ? Math.floor(saved.nextId) : 1,
    markets: {
      NSE: {
        open_trades: Array.isArray(saved.markets.NSE?.open_trades) ? saved.markets.NSE.open_trades : [],
        closed_trades: Array.isArray(saved.markets.NSE?.closed_trades) ? saved.markets.NSE.closed_trades : [],
        settings: saved.markets.NSE?.settings,
      },
      NASDAQ: {
        open_trades: Array.isArray(saved.markets.NASDAQ?.open_trades) ? saved.markets.NASDAQ.open_trades : [],
        closed_trades: Array.isArray(saved.markets.NASDAQ?.closed_trades) ? saved.markets.NASDAQ.closed_trades : [],
        settings: saved.markets.NASDAQ?.settings,
      },
    },
  };
}

export async function saveLocalPortfolio(state: LocalPortfolioState): Promise<void> {
  await kvSet(LOCAL_PORTFOLIO_KEY, state);
}

export async function mutateLocalPortfolio(
  type: SyncOpType,
  market: MarketId,
  payload: Record<string, any>
): Promise<LocalPortfolioState> {
  const state = await loadLocalPortfolio();
  const bucket = state.markets[market];
  const nowIso = new Date().toISOString().slice(0, 19);

  if (type === "CREATE_TRADE") {
    const id = state.nextId++;
    const entryPx = Number(payload.entry_price);
    const qty = Number(payload.qty);
    const engine = (String(payload.engine || "A").toUpperCase() === "B"
      ? "B"
      : String(payload.engine || "A").toUpperCase() === "MANUAL"
      ? "MANUAL"
      : "A") as "A" | "B" | "MANUAL";
    const initSl =
      payload.initial_sl !== undefined && payload.initial_sl !== null && payload.initial_sl !== ""
        ? Number(payload.initial_sl)
        : Math.round(entryPx * 0.9 * 100) / 100;
    const beTrig =
      payload.be_trigger !== undefined && payload.be_trigger !== null && payload.be_trigger !== ""
        ? Number(payload.be_trigger)
        : Math.round(entryPx * (engine === "A" ? 1.1 : 1.06) * 100) / 100;
    const tr: Trade = {
      id,
      market,
      symbol: String(payload.symbol || "").trim().toUpperCase(),
      engine,
      status: "OPEN",
      entry_date: String(payload.entry_date || nowIso.slice(0, 10)),
      entry_price: entryPx,
      qty,
      initial_sl: initSl,
      current_sl: initSl,
      be_trigger: beTrig,
      peak_price: entryPx,
      exit_date: null,
      exit_price: null,
      exit_reason: null,
      notes: String(payload.notes || "").trim(),
      created_at: nowIso,
      latest_close: entryPx,
      invested_inr: Math.round(entryPx * qty * 100) / 100,
      market_value_inr: Math.round(entryPx * qty * 100) / 100,
      unrealized_pnl_inr: 0,
      unrealized_pnl_pct: 0,
    };
    bucket.open_trades.unshift(tr);
  } else if (type === "SELL_TRADE") {
    const tid = Number(payload.trade_id ?? payload.id);
    const idx = bucket.open_trades.findIndex((t) => t.id === tid);
    if (idx < 0) throw new Error("Trade not found in browser-local portfolio");
    const tr = bucket.open_trades[idx];
    const sellQty = Math.min(tr.qty, Math.max(1, Number(payload.sell_qty || tr.qty)));
    const exitPx = Number(payload.exit_price);
    if (!Number.isFinite(exitPx) || exitPx <= 0) throw new Error("exit_price must be > 0");
    const closed: Trade = {
      ...tr,
      id: sellQty < tr.qty ? state.nextId++ : tr.id,
      qty: sellQty,
      status: "CLOSED",
      exit_date: String(payload.exit_date || nowIso.slice(0, 10)),
      exit_price: exitPx,
      exit_reason: String(payload.exit_reason || "MANUAL_EXIT"),
      notes: payload.notes !== undefined ? String(payload.notes).trim() : tr.notes,
      realized_pnl_inr: Math.round((exitPx - tr.entry_price) * sellQty * 100) / 100,
      realized_pnl_pct:
        tr.entry_price > 0 ? Math.round(((exitPx / tr.entry_price) - 1) * 10000) / 100 : 0,
    };
    if (sellQty < tr.qty) {
      tr.qty -= sellQty;
    } else {
      bucket.open_trades.splice(idx, 1);
    }
    bucket.closed_trades.unshift(closed);
  } else if (type === "PATCH_TRADE") {
    const tid = Number(payload.trade_id ?? payload.id);
    const tr = bucket.open_trades.find((t) => t.id === tid);
    if (!tr) throw new Error("Trade not found in browser-local portfolio");
    if (payload.current_sl !== undefined) tr.current_sl = Number(payload.current_sl);
    if (payload.peak_price !== undefined) tr.peak_price = Number(payload.peak_price);
    if (payload.notes !== undefined) tr.notes = String(payload.notes);
  } else if (type === "DELETE_TRADE") {
    const tid = Number(payload.trade_id ?? payload.id);
    bucket.open_trades = bucket.open_trades.filter((t) => t.id !== tid);
    bucket.closed_trades = bucket.closed_trades.filter((t) => t.id !== tid);
  } else if (type === "UPDATE_SETTINGS") {
    const cap =
      payload.capital !== undefined
        ? Number(payload.capital)
        : payload.capital_inr !== undefined
        ? Number(payload.capital_inr)
        : undefined;
    bucket.settings = {
      ...(bucket.settings || {}),
      ...payload,
      ...(cap !== undefined && Number.isFinite(cap) ? { capital: cap, capital_inr: cap } : {}),
    };
  }

  await saveLocalPortfolio(state);
  return state;
}

export function mergeLocalPortfolioIntoBundle(
  bundle: SyncBundle,
  local: LocalPortfolioState
): SyncBundle {
  const next: SyncBundle = JSON.parse(JSON.stringify(bundle));
  const fx = Number(next.global_summary?.usdinr_rate || 93.5);

  for (const m of ["NSE", "NASDAQ"] as MarketId[]) {
    const ov = next.markets[m]?.overview;
    if (!ov) continue;
    const bucket = local.markets[m] || { open_trades: [], closed_trades: [] };

    if (bucket.settings) {
      ov.settings = { ...ov.settings, ...bucket.settings };
      if (bucket.settings.capital !== undefined) {
        ov.settings.capital_inr = bucket.settings.capital;
      } else if (bucket.settings.capital_inr !== undefined) {
        ov.settings.capital = bucket.settings.capital_inr;
      }
    }

    const scanBySym = new Map<string, { close: number; date: string }>();
    for (const s of ov.scan?.all_scanned || []) {
      scanBySym.set(s.symbol.toUpperCase(), { close: s.close, date: s.date });
    }

    ov.open_trades = (bucket.open_trades || []).map((raw) => {
      const tr: Trade = { ...raw };
      const hit = scanBySym.get(tr.symbol.toUpperCase());
      const latestClose = hit ? hit.close : (tr.latest_close ?? tr.entry_price);
      const latestDate = hit ? hit.date : (tr.latest_date ?? tr.entry_date);
      const invested = tr.entry_price * tr.qty;
      const mv = latestClose * tr.qty;
      const unreal = mv - invested;
      const peak = Math.max(tr.peak_price ?? tr.entry_price, tr.entry_price, latestClose);
      const curSl = tr.current_sl ?? null;
      return {
        ...tr,
        latest_close: Math.round(latestClose * 100) / 100,
        latest_date: latestDate,
        invested_inr: Math.round(invested * 100) / 100,
        market_value_inr: Math.round(mv * 100) / 100,
        unrealized_pnl_inr: Math.round(unreal * 100) / 100,
        unrealized_pnl_pct: invested > 0 ? Math.round((unreal / invested) * 10000) / 100 : 0,
        computed_peak: Math.round(peak * 100) / 100,
        stop_hit: curSl !== null && latestClose <= curSl,
        be_armed: tr.be_trigger !== null && peak >= tr.be_trigger,
      };
    });

    ov.closed_trades = (bucket.closed_trades || []).map((raw) => {
      const exitPx = raw.exit_price ?? raw.entry_price;
      const pnl = (exitPx - raw.entry_price) * raw.qty;
      return {
        ...raw,
        realized_pnl_inr: Math.round(pnl * 100) / 100,
        realized_pnl_pct:
          raw.entry_price > 0 ? Math.round(((exitPx / raw.entry_price) - 1) * 10000) / 100 : 0,
      };
    });

    recomputeMarketKpis(ov);
  }

  const nseK = next.markets.NSE.overview.kpis;
  const usK = next.markets.NASDAQ.overview.kpis;
  const nseTotalInr = nseK.market_value_inr + nseK.liquidbees_inr;
  const usTotalUsd = usK.market_value_inr + usK.liquidbees_inr;
  const combinedValueInr = nseTotalInr + usTotalUsd * fx;
  const combinedCapInr = nseK.capital_inr + usK.capital_inr * fx;

  const updatedGlobal = {
    ...next.global_summary,
    usdinr_rate: fx,
    nse_total_inr: Math.round(nseTotalInr * 100) / 100,
    nse_open_slots: nseK.open_slots,
    nse_max_slots: nseK.max_slots,
    nasdaq_total_usd: Math.round(usTotalUsd * 100) / 100,
    nasdaq_open_slots: usK.open_slots,
    nasdaq_max_slots: usK.max_slots,
    total_capital_inr: Math.round(combinedCapInr * 100) / 100,
    total_capital_usd: fx > 0 ? Math.round((combinedCapInr / fx) * 100) / 100 : 0,
    combined_value_inr: Math.round(combinedValueInr * 100) / 100,
    combined_value_usd: fx > 0 ? Math.round((combinedValueInr / fx) * 100) / 100 : 0,
    combined_unrealized_inr: Math.round((nseK.unrealized_pnl_inr + usK.unrealized_pnl_inr * fx) * 100) / 100,
    combined_realized_inr: Math.round((nseK.realized_pnl_inr + usK.realized_pnl_inr * fx) * 100) / 100,
    combined_cash_inr: Math.round((nseK.liquidbees_inr + usK.liquidbees_inr * fx) * 100) / 100,
    total_open_slots: nseK.open_slots + usK.open_slots,
    total_max_slots: nseK.max_slots + usK.max_slots,
  };

  next.global_summary = updatedGlobal;
  next.markets.NSE.overview.global_summary = updatedGlobal;
  next.markets.NASDAQ.overview.global_summary = updatedGlobal;
  return next;
}

export async function exportLocalPortfolioJson(): Promise<string> {
  const state = await loadLocalPortfolio();
  return JSON.stringify(
    {
      format: "dualmarket-local-portfolio-v1",
      exported_at: new Date().toISOString(),
      data: state,
    },
    null,
    2
  );
}

export async function importLocalPortfolioJson(raw: string): Promise<LocalPortfolioState> {
  const parsed = JSON.parse(raw);
  const candidate = parsed?.data && parsed?.format ? parsed.data : parsed;
  if (!candidate || typeof candidate !== "object" || !candidate.markets) {
    throw new Error("Invalid portfolio backup JSON format.");
  }
  const clean: LocalPortfolioState = {
    nextId: Number.isFinite(candidate.nextId) && candidate.nextId >= 1 ? Math.floor(candidate.nextId) : 1,
    markets: {
      NSE: {
        open_trades: Array.isArray(candidate.markets.NSE?.open_trades) ? candidate.markets.NSE.open_trades : [],
        closed_trades: Array.isArray(candidate.markets.NSE?.closed_trades) ? candidate.markets.NSE.closed_trades : [],
        settings: candidate.markets.NSE?.settings,
      },
      NASDAQ: {
        open_trades: Array.isArray(candidate.markets.NASDAQ?.open_trades) ? candidate.markets.NASDAQ.open_trades : [],
        closed_trades: Array.isArray(candidate.markets.NASDAQ?.closed_trades) ? candidate.markets.NASDAQ.closed_trades : [],
        settings: candidate.markets.NASDAQ?.settings,
      },
    },
  };
  await saveLocalPortfolio(clean);
  return clean;
}
