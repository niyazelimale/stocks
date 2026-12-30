import type { PendingSyncOp, SyncBundle, SyncConfig, Trade } from "./types";

const DB_NAME = "dualmarket_offline_v1";
const STORE_NAME = "kv";
const SYNC_CFG_KEY = "sync_config_v1";
const BUNDLE_KEY = "sync_bundle_v1";
const OPS_KEY = "pending_sync_ops_v1";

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
