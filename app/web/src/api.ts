import {
  applyOptimisticOpToBundle,
  enqueueOp,
  getPendingOps,
  getSyncConfig,
  isStaticModeActive,
  loadBundle,
  loadLocalPortfolio,
  makeClientOpId,
  mergeLocalPortfolioIntoBundle,
  mutateLocalPortfolio,
  removeAppliedOps,
  saveBundle,
} from "./offlineStore";
import type {
  BacktestResponse,
  CalibrationReport,
  CalibrationStatus,
  MarketId,
  MarketNewsResponse,
  OverviewResponse,
  PendingSyncOp,
  Settings,
  StockDetailResponse,
  SymbolNewsResponse,
  SyncBundle,
  SyncInfoResponse,
} from "./types";

function resolveUrl(path: string): string {
  const { serverUrl } = getSyncConfig();
  return serverUrl ? `${serverUrl}${path}` : path;
}

function staticDataUrl(rel: string): string {
  return `${import.meta.env.BASE_URL}static-data/${rel}`;
}

let _staticRawBundle: SyncBundle | null = null;

async function fetchStaticBundle(forceNetwork = false): Promise<{ bundle: SyncBundle; offline: boolean }> {
  const local = await loadLocalPortfolio();
  if (!forceNetwork && _staticRawBundle) {
    const merged = mergeLocalPortfolioIntoBundle(_staticRawBundle, local);
    return { bundle: merged, offline: false };
  }
  try {
    const res = await fetch(staticDataUrl("sync_bundle.json"), { cache: "no-cache" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const raw = (await res.json()) as SyncBundle;
    _staticRawBundle = raw;
    const merged = mergeLocalPortfolioIntoBundle(raw, local);
    await saveBundle(merged);
    return { bundle: merged, offline: false };
  } catch (err) {
    const cached = await loadBundle();
    if (cached) {
      return { bundle: mergeLocalPortfolioIntoBundle(cached, local), offline: true };
    }
    throw err;
  }
}

async function refreshCachedStaticBundle(): Promise<void> {
  if (!_staticRawBundle) return;
  const local = await loadLocalPortfolio();
  await saveBundle(mergeLocalPortfolioIntoBundle(_staticRawBundle, local));
}

function isNetworkFailure(err: unknown): boolean {
  if (!err) return false;
  if (err instanceof TypeError) return true;
  const msg = String((err as any).message || "").toLowerCase();
  return (
    msg.includes("failed to fetch") ||
    msg.includes("network") ||
    msg.includes("abort") ||
    msg.includes("timeout") ||
    msg.includes("load failed")
  );
}

async function req<T>(path: string, init?: RequestInit, timeoutMs = 10000): Promise<T> {
  const { pin } = getSyncConfig();
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
      ...((init?.headers as Record<string, string>) || {}),
    };
    if (pin) {
      headers["X-Sync-Pin"] = pin;
    }
    const res = await fetch(resolveUrl(path), {
      ...init,
      headers,
      signal: controller.signal,
    });
    const data = await res.json();
    if (!res.ok || data?.ok === false) {
      throw new Error(data?.error || `HTTP ${res.status}`);
    }
    return data as T;
  } finally {
    window.clearTimeout(timer);
  }
}

export const api = {
  overview: (market: MarketId) => req<OverviewResponse>(`/api/overview?market=${market}`),
  scan: (market: MarketId, refresh = false) =>
    req<{ ok: boolean; market: MarketId; refresh?: Record<string, any>; scan: OverviewResponse["scan"] }>(
      `/api/scan?market=${market}`,
      {
        method: "POST",
        body: JSON.stringify({ market, refresh }),
      },
      refresh ? 60000 : 25000
    ),
  stockDetail: async (market: MarketId, symbol: string): Promise<StockDetailResponse> => {
    if (isStaticModeActive()) {
      const sym = symbol.trim().toUpperCase();
      const res = await fetch(staticDataUrl(`stock/${market}/${encodeURIComponent(sym)}.json`), {
        cache: "no-cache",
      });
      if (!res.ok) throw new Error(`Static chart data not available for ${sym} (${market})`);
      const data = (await res.json()) as StockDetailResponse;
      const local = await loadLocalPortfolio();
      const bucket = local.markets[market];
      const trades = [...(bucket?.open_trades || []), ...(bucket?.closed_trades || [])]
        .filter((t) => t.symbol.toUpperCase() === sym)
        .sort((a, b) => b.id - a.id);
      return { ...data, trades };
    }
    return req<StockDetailResponse>(`/api/stock/${encodeURIComponent(symbol)}?market=${market}`);
  },
  backtests: (market: MarketId) => req<BacktestResponse>(`/api/backtests?market=${market}`),
  news: (market: MarketId, refresh = false) =>
    req<MarketNewsResponse>(`/api/news?market=${market}&refresh=${refresh ? "1" : "0"}`, undefined, 25000),
  stockNews: async (market: MarketId, symbol: string, refresh = false): Promise<SymbolNewsResponse> => {
    if (isStaticModeActive()) {
      const sym = symbol.trim().toUpperCase();
      const { bundle } = await fetchStaticBundle(false);
      const marketNews = bundle.markets[market]?.news;
      const items = (marketNews?.items || []).filter((it) => (it.symbol || "").toUpperCase() === sym);
      return {
        ok: true,
        market,
        symbol: sym,
        fetched_at: marketNews?.fetched_at || "",
        items,
      };
    }
    return req<SymbolNewsResponse>(
      `/api/news/stock/${encodeURIComponent(symbol)}?market=${market}&refresh=${refresh ? "1" : "0"}`,
      undefined,
      15000
    );
  },
  createTrade: (payload: {
    market: MarketId;
    symbol: string;
    engine: "A" | "B" | "MANUAL";
    entry_date: string;
    entry_price: number;
    qty: number;
    initial_sl?: number | null;
    be_trigger?: number | null;
    notes?: string;
  }) => req("/api/trades", { method: "POST", body: JSON.stringify(payload) }),
  sellTrade: (
    id: number,
    payload: { exit_price: number; exit_date: string; sell_qty: number; exit_reason: string; notes?: string }
  ) => req(`/api/trades/${id}/sell`, { method: "POST", body: JSON.stringify(payload) }),
  patchTrade: (id: number, payload: { current_sl?: number; peak_price?: number; notes?: string }) =>
    req(`/api/trades/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteTrade: (id: number) => req(`/api/trades/${id}`, { method: "DELETE" }),
  updateSettings: (market: MarketId, payload: Partial<Settings>) =>
    req<{ ok: boolean; settings: Settings }>(`/api/settings?market=${market}`, {
      method: "PUT",
      body: JSON.stringify({ market, ...payload }),
    }),
  calibration: async (market: MarketId): Promise<CalibrationStatus> => {
    if (isStaticModeActive()) {
      const { bundle } = await fetchStaticBundle(false);
      const cal = bundle.markets[market]?.overview?.calibration;
      if (cal) return cal;
      throw new Error(`No calibration snapshot found for ${market}`);
    }
    return req<CalibrationStatus>(`/api/calibration?market=${market}`);
  },
  runCalibration: (market: MarketId, refresh = false) =>
    req<{ ok: boolean; market: MarketId; refresh?: Record<string, any> | null; report: CalibrationReport; status: CalibrationStatus }>(
      `/api/calibration/run?market=${market}`,
      {
        method: "POST",
        body: JSON.stringify({ market, refresh }),
      },
      refresh ? 90000 : 45000
    ),
  applyCalibration: (
    market: MarketId,
    payload: { vix_threshold?: number; mark_reviewed_only?: boolean }
  ) =>
    req<{ ok: boolean; market: MarketId; threshold_changed: boolean; applied_vix_threshold: number; status: CalibrationStatus; settings: Settings }>(
      `/api/calibration/apply?market=${market}`,
      {
        method: "POST",
        body: JSON.stringify({ market, ...payload }),
      },
      25000
    ),
  snoozeCalibration: (market: MarketId, days = 14) =>
    req<{ ok: boolean; market: MarketId; snoozed_until: string; status: CalibrationStatus }>(
      `/api/calibration/snooze?market=${market}`,
      {
        method: "POST",
        body: JSON.stringify({ market, days }),
      }
    ),
  syncInfo: () => req<SyncInfoResponse>("/api/sync/info"),
  updateSyncPin: (sync_pin: string) =>
    req<{ ok: boolean; sync_pin: string }>("/api/sync/pin", {
      method: "PUT",
      body: JSON.stringify({ sync_pin }),
    }),
  syncBundle: () => req<SyncBundle>("/api/sync/bundle", undefined, 20000),
  syncPush: (ops: PendingSyncOp[]) =>
    req<{ ok: boolean; applied_ids: string[]; failed: Array<{ client_op_id: string; error: string }>; bundle: SyncBundle }>(
      "/api/sync/push",
      {
        method: "POST",
        body: JSON.stringify({ ops }),
      },
      25000
    ),

  async syncWithMac(): Promise<{
    syncedAt: string;
    appliedCount: number;
    failedCount: number;
    bundle: SyncBundle;
  }> {
    const ops = await getPendingOps();
    if (ops.length > 0) {
      const res = await this.syncPush(ops);
      await removeAppliedOps(res.applied_ids || []);
      await saveBundle(res.bundle);
      return {
        syncedAt: res.bundle.synced_at,
        appliedCount: (res.applied_ids || []).length,
        failedCount: (res.failed || []).length,
        bundle: res.bundle,
      };
    }
    const bundle = await this.syncBundle();
    await saveBundle(bundle);
    return {
      syncedAt: bundle.synced_at,
      appliedCount: 0,
      failedCount: 0,
      bundle,
    };
  },

  async overviewWithFallback(market: MarketId): Promise<{ data: OverviewResponse; offline: boolean; syncedAt?: string }> {
    if (isStaticModeActive()) {
      const { bundle, offline } = await fetchStaticBundle(false);
      const hit = bundle.markets?.[market]?.overview;
      if (!hit) throw new Error(`No static snapshot found for ${market}`);
      return { data: hit, offline, syncedAt: bundle.synced_at };
    }
    try {
      const data = await this.overview(market);
      const cached = await loadBundle();
      if (cached) {
        cached.markets[market] = { ...cached.markets[market], overview: data };
        cached.global_summary = data.global_summary;
        cached.synced_at = new Date().toISOString();
        await saveBundle(cached);
      }
      return { data, offline: false };
    } catch (err) {
      if (isNetworkFailure(err)) {
        const cached = await loadBundle();
        const hit = cached?.markets?.[market]?.overview;
        if (hit) {
          return { data: hit, offline: true, syncedAt: cached?.synced_at };
        }
      }
      throw err;
    }
  },

  async backtestsWithFallback(market: MarketId): Promise<{ data: BacktestResponse; offline: boolean }> {
    if (isStaticModeActive()) {
      const { bundle, offline } = await fetchStaticBundle(false);
      const hit = bundle.markets?.[market]?.backtests;
      if (!hit) throw new Error(`No static backtest snapshot found for ${market}`);
      return { data: hit, offline };
    }
    try {
      const data = await this.backtests(market);
      return { data, offline: false };
    } catch (err) {
      if (isNetworkFailure(err)) {
        const cached = await loadBundle();
        const hit = cached?.markets?.[market]?.backtests;
        if (hit) return { data: hit, offline: true };
      }
      throw err;
    }
  },

  async newsWithFallback(
    market: MarketId,
    refresh = false
  ): Promise<{ data: MarketNewsResponse; offline: boolean }> {
    if (isStaticModeActive()) {
      const { bundle, offline } = await fetchStaticBundle(refresh);
      const hit = bundle.markets?.[market]?.news;
      if (hit) return { data: hit, offline };
      return {
        data: {
          ok: true,
          market,
          fetched_at: "",
          counts: { total: 0, portfolio: 0, scanner: 0, macro: 0 },
          portfolio_symbols: [],
          scanner_symbols: [],
          items: [],
        },
        offline,
      };
    }
    try {
      const data = await this.news(market, refresh);
      const cached = await loadBundle();
      if (cached) {
        cached.markets[market] = { ...cached.markets[market], news: data };
        await saveBundle(cached);
      }
      return { data, offline: false };
    } catch (err) {
      if (isNetworkFailure(err) && !refresh) {
        const cached = await loadBundle();
        const hit = cached?.markets?.[market]?.news;
        if (hit) return { data: hit, offline: true };
      }
      throw err;
    }
  },

  async createTradeOfflineAware(payload: {
    market: MarketId;
    symbol: string;
    engine: "A" | "B" | "MANUAL";
    entry_date: string;
    entry_price: number;
    qty: number;
    initial_sl?: number | null;
    be_trigger?: number | null;
    notes?: string;
  }): Promise<{ queued: boolean; pendingCount: number }> {
    if (isStaticModeActive()) {
      await mutateLocalPortfolio("CREATE_TRADE", payload.market, payload);
      await refreshCachedStaticBundle();
      return { queued: false, pendingCount: 0 };
    }
    try {
      await this.createTrade(payload);
      return { queued: false, pendingCount: (await getPendingOps()).length };
    } catch (err) {
      if (!isNetworkFailure(err)) throw err;
      const op: PendingSyncOp = {
        client_op_id: makeClientOpId(),
        type: "CREATE_TRADE",
        market: payload.market,
        payload,
        queued_at: new Date().toISOString(),
        summary: `BUY ${payload.qty} × ${payload.symbol}`,
      };
      const queue = await enqueueOp(op);
      const cached = await loadBundle();
      if (cached) {
        await saveBundle(applyOptimisticOpToBundle(cached, op));
      }
      return { queued: true, pendingCount: queue.length };
    }
  },

  async sellTradeOfflineAware(
    market: MarketId,
    id: number,
    payload: { exit_price: number; exit_date: string; sell_qty: number; exit_reason: string; notes?: string }
  ): Promise<{ queued: boolean; pendingCount: number }> {
    if (isStaticModeActive()) {
      await mutateLocalPortfolio("SELL_TRADE", market, { trade_id: id, ...payload });
      await refreshCachedStaticBundle();
      return { queued: false, pendingCount: 0 };
    }
    try {
      await this.sellTrade(id, payload);
      return { queued: false, pendingCount: (await getPendingOps()).length };
    } catch (err) {
      if (!isNetworkFailure(err)) throw err;
      const op: PendingSyncOp = {
        client_op_id: makeClientOpId(),
        type: "SELL_TRADE",
        market,
        payload: { trade_id: id, ...payload },
        queued_at: new Date().toISOString(),
        summary: `SELL #${id} (${payload.sell_qty})`,
      };
      const queue = await enqueueOp(op);
      const cached = await loadBundle();
      if (cached) {
        await saveBundle(applyOptimisticOpToBundle(cached, op));
      }
      return { queued: true, pendingCount: queue.length };
    }
  },

  async patchTradeOfflineAware(
    market: MarketId,
    id: number,
    payload: { current_sl?: number; peak_price?: number; notes?: string }
  ): Promise<{ queued: boolean; pendingCount: number }> {
    if (isStaticModeActive()) {
      await mutateLocalPortfolio("PATCH_TRADE", market, { trade_id: id, ...payload });
      await refreshCachedStaticBundle();
      return { queued: false, pendingCount: 0 };
    }
    try {
      await this.patchTrade(id, payload);
      return { queued: false, pendingCount: (await getPendingOps()).length };
    } catch (err) {
      if (!isNetworkFailure(err)) throw err;
      const op: PendingSyncOp = {
        client_op_id: makeClientOpId(),
        type: "PATCH_TRADE",
        market,
        payload: { trade_id: id, ...payload },
        queued_at: new Date().toISOString(),
        summary: `UPDATE SL #${id}`,
      };
      const queue = await enqueueOp(op);
      const cached = await loadBundle();
      if (cached) {
        await saveBundle(applyOptimisticOpToBundle(cached, op));
      }
      return { queued: true, pendingCount: queue.length };
    }
  },

  async deleteTradeOfflineAware(
    market: MarketId,
    id: number
  ): Promise<{ queued: boolean; pendingCount: number }> {
    if (isStaticModeActive()) {
      await mutateLocalPortfolio("DELETE_TRADE", market, { trade_id: id });
      await refreshCachedStaticBundle();
      return { queued: false, pendingCount: 0 };
    }
    try {
      await this.deleteTrade(id);
      return { queued: false, pendingCount: (await getPendingOps()).length };
    } catch (err) {
      if (!isNetworkFailure(err)) throw err;
      const op: PendingSyncOp = {
        client_op_id: makeClientOpId(),
        type: "DELETE_TRADE",
        market,
        payload: { trade_id: id },
        queued_at: new Date().toISOString(),
        summary: `DELETE #${id}`,
      };
      const queue = await enqueueOp(op);
      const cached = await loadBundle();
      if (cached) {
        await saveBundle(applyOptimisticOpToBundle(cached, op));
      }
      return { queued: true, pendingCount: queue.length };
    }
  },

  async updateSettingsOfflineAware(
    market: MarketId,
    payload: Partial<Settings>
  ): Promise<{ queued: boolean; pendingCount: number }> {
    if (isStaticModeActive()) {
      await mutateLocalPortfolio("UPDATE_SETTINGS", market, payload);
      await refreshCachedStaticBundle();
      return { queued: false, pendingCount: 0 };
    }
    try {
      await this.updateSettings(market, payload);
      return { queued: false, pendingCount: (await getPendingOps()).length };
    } catch (err) {
      if (!isNetworkFailure(err)) throw err;
      const op: PendingSyncOp = {
        client_op_id: makeClientOpId(),
        type: "UPDATE_SETTINGS",
        market,
        payload,
        queued_at: new Date().toISOString(),
        summary: `SETTINGS (${market})`,
      };
      const queue = await enqueueOp(op);
      const cached = await loadBundle();
      if (cached) {
        await saveBundle(applyOptimisticOpToBundle(cached, op));
      }
      return { queued: true, pendingCount: queue.length };
    }
  },
};
