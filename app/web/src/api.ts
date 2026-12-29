import type {
  BacktestResponse,
  CalibrationReport,
  CalibrationStatus,
  MarketId,
  OverviewResponse,
  Settings,
  StockDetailResponse,
} from "./types";

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  const data = await res.json();
  if (!res.ok || data?.ok === false) {
    throw new Error(data?.error || `HTTP ${res.status}`);
  }
  return data as T;
}

export const api = {
  overview: (market: MarketId) => req<OverviewResponse>(`/api/overview?market=${market}`),
  scan: (market: MarketId, refresh = false) =>
    req<{ ok: boolean; market: MarketId; refresh?: Record<string, any>; scan: OverviewResponse["scan"] }>(
      `/api/scan?market=${market}`,
      {
        method: "POST",
        body: JSON.stringify({ market, refresh }),
      }
    ),
  stockDetail: (market: MarketId, symbol: string) =>
    req<StockDetailResponse>(`/api/stock/${encodeURIComponent(symbol)}?market=${market}`),
  backtests: (market: MarketId) => req<BacktestResponse>(`/api/backtests?market=${market}`),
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
  calibration: (market: MarketId) => req<CalibrationStatus>(`/api/calibration?market=${market}`),
  runCalibration: (market: MarketId, refresh = false) =>
    req<{ ok: boolean; market: MarketId; refresh?: Record<string, any> | null; report: CalibrationReport; status: CalibrationStatus }>(
      `/api/calibration/run?market=${market}`,
      {
        method: "POST",
        body: JSON.stringify({ market, refresh }),
      }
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
      }
    ),
  snoozeCalibration: (market: MarketId, days = 14) =>
    req<{ ok: boolean; market: MarketId; snoozed_until: string; status: CalibrationStatus }>(
      `/api/calibration/snooze?market=${market}`,
      {
        method: "POST",
        body: JSON.stringify({ market, days }),
      }
    ),
};
