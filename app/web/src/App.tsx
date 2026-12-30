import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api";
import CandlestickChart from "./components/CandlestickChart";
import { BuyModal, type BuyModalPrefill, SellModal, SettingsModal, SyncModal } from "./components/Modals";
import { getPendingOps, isStaticModeActive, loadBundle } from "./offlineStore";
import type {
  BacktestResponse,
  CalibrationStatus,
  MarketId,
  MarketNewsResponse,
  NewsItem,
  OverviewResponse,
  ScannedStock,
  StockDetailResponse,
  Trade,
} from "./types";

type TabId = "scanner" | "portfolio" | "chart" | "news" | "backtests" | "calibration";
type NewsFilter = "ALL" | "PORTFOLIO" | "SCANNER" | "MACRO";
type ScanView = "recommended" | "engine_a" | "engine_b" | "all";
type SortDir = "ascending" | "descending";

function fmtRelativeTime(tsSec: number): string {
  if (!tsSec) return "";
  const diff = Math.max(0, Math.floor(Date.now() / 1000 - tsSec));
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  return `${Math.floor(diff / 86400)}d ago`;
}

function newsBadgeClass(cat: string) {
  if (cat === "PORTFOLIO") return "badge badge-green";
  if (cat === "SCANNER") return "badge badge-blue";
  if (cat === "MACRO") return "badge badge-amber";
  return "badge";
}

const fmtMoney = (n: number | null | undefined, currency: "INR" | "USD" = "INR", digits = 0) =>
  n === null || n === undefined
    ? "—"
    : new Intl.NumberFormat(currency === "USD" ? "en-US" : "en-IN", {
        style: "currency",
        currency,
        maximumFractionDigits: digits,
        minimumFractionDigits: digits,
      }).format(n);

const fmtPct = (n: number | null | undefined) =>
  n === null || n === undefined ? "—" : `${n >= 0 ? "+" : ""}${n.toFixed(2)}%`;

function verdictBadgeClass(v: string) {
  if (v === "BREAKOUT_CONFIRMED" || v === "HIGH_CONVICTION" || v === "BUY_SETUP") return "badge badge-green";
  if (v === "UNSAFE_DOUBLE_TOP" || v === "VETOED_UNSAFE" || v === "STOP_HIT" || v === "SKIP_BULL_KNIFE")
    return "badge badge-red";
  if (v === "REVERSAL_WATCH" || v === "WATCH_EARLY" || v === "FLAG_FORMING_WAIT") return "badge badge-amber";
  return "badge";
}

function getInitialMarket(): MarketId {
  try {
    const saved = window.localStorage.getItem("active_market");
    if (saved === "NASDAQ" || saved === "NSE") return saved;
  } catch {
    // ignore storage errors
  }
  return "NSE";
}

export default function App() {
  const [market, setMarket] = useState<MarketId>(getInitialMarket);
  const [tab, setTab] = useState<TabId>("scanner");
  const [overview, setOverview] = useState<OverviewResponse | null>(null);
  const [backtests, setBacktests] = useState<BacktestResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [scanning, setScanning] = useState(false);
  const [calibrating, setCalibrating] = useState(false);
  const [calibration, setCalibration] = useState<CalibrationStatus | null>(null);
  const [news, setNews] = useState<MarketNewsResponse | null>(null);
  const [newsLoading, setNewsLoading] = useState(false);
  const [newsFilter, setNewsFilter] = useState<NewsFilter>("ALL");
  const [newsSearch, setNewsSearch] = useState("");
  const [stockNews, setStockNews] = useState<NewsItem[]>([]);
  const [stockNewsLoading, setStockNewsLoading] = useState(false);
  const [isOffline, setIsOffline] = useState(false);
  const [lastSyncedAt, setLastSyncedAt] = useState<string | null>(null);
  const [pendingCount, setPendingCount] = useState(0);
  const [syncOpen, setSyncOpen] = useState(false);
  const [staticMode, setStaticMode] = useState<boolean>(() => isStaticModeActive());
  const [installPrompt, setInstallPrompt] = useState<any>(null);
  const [isStandalone, setIsStandalone] = useState(
    () => typeof window !== "undefined" && window.matchMedia?.("(display-mode: standalone)").matches
  );
  const [autoSyncedOnce, setAutoSyncedOnce] = useState(false);
  const [toast, setToast] = useState<{ msg: string; isError?: boolean } | null>(null);
  const [sortStatus, setSortStatus] = useState("");

  // Scanner controls
  const [scanView, setScanView] = useState<ScanView>("recommended");
  const [search, setSearch] = useState("");
  const [sortCol, setSortCol] = useState<keyof ScannedStock>("engine_a_rs13w");
  const [sortDir, setSortDir] = useState<SortDir>("descending");

  // Chart tab
  const [chartSymbol, setChartSymbol] = useState("RELIANCE");
  const [chartSearch, setChartSearch] = useState("RELIANCE");
  const [timeframe, setTimeframe] = useState<"weekly" | "daily">("weekly");
  const [detail, setDetail] = useState<StockDetailResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);

  // Modals
  const [buyOpen, setBuyOpen] = useState(false);
  const [buyPrefill, setBuyPrefill] = useState<BuyModalPrefill | null>(null);
  const [sellTradeTarget, setSellTradeTarget] = useState<Trade | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);

  const notify = useCallback((msg: string, isError = false) => {
    setToast({ msg, isError });
    window.setTimeout(() => setToast(null), 3500);
  }, []);

  const refreshSyncMeta = useCallback(async () => {
    const ops = await getPendingOps();
    setPendingCount(ops.length);
    const b = await loadBundle();
    if (b?.synced_at) setLastSyncedAt(b.synced_at);
  }, []);

  const loadOverview = useCallback(
    async (targetMarket: MarketId) => {
      try {
        const res = await api.overviewWithFallback(targetMarket);
        setOverview(res.data);
        setIsOffline(res.offline);
        if (res.syncedAt) setLastSyncedAt(res.syncedAt);
        if (res.data.calibration) setCalibration(res.data.calibration);
      } catch (err: any) {
        setIsOffline(true);
        notify(err.message || `Failed to load ${targetMarket} overview (no offline cache yet)`, true);
      } finally {
        setLoading(false);
        refreshSyncMeta();
      }
    },
    [notify, refreshSyncMeta]
  );

  const loadNews = useCallback(
    async (targetMarket: MarketId, refresh = false) => {
      setNewsLoading(true);
      try {
        const res = await api.newsWithFallback(targetMarket, refresh);
        setNews(res.data);
        if (refresh) {
          notify(`[${targetMarket}] Fetched ${res.data.counts.total} headlines`);
        }
      } catch (err: any) {
        notify(err.message || `Failed to load ${targetMarket} news`, true);
      } finally {
        setNewsLoading(false);
      }
    },
    [notify]
  );

  const loadDetail = useCallback(
    async (targetMarket: MarketId, sym: string) => {
      const clean = sym.trim().toUpperCase();
      if (!clean) return;
      setDetailLoading(true);
      setStockNewsLoading(true);
      setStockNews([]);
      try {
        const data = await api.stockDetail(targetMarket, clean);
        setDetail(data);
        setChartSymbol(clean);
        setChartSearch(clean);
      } catch (err: any) {
        notify(err.message || `Failed to load ${clean}`, true);
      } finally {
        setDetailLoading(false);
      }
      api
        .stockNews(targetMarket, clean, false)
        .then((res) => setStockNews(res.items || []))
        .catch(() => setStockNews([]))
        .finally(() => setStockNewsLoading(false));
    },
    [notify]
  );

  const handleSyncNow = useCallback(async () => {
    const res = await api.syncWithMac();
    setIsOffline(false);
    setLastSyncedAt(res.syncedAt);
    const mData = res.bundle.markets[market];
    if (mData?.overview) {
      setOverview(mData.overview);
      if (mData.overview.calibration) setCalibration(mData.overview.calibration);
    }
    if (mData?.backtests) setBacktests(mData.backtests);
    if (mData?.news) setNews(mData.news);
    await refreshSyncMeta();
    notify(
      res.appliedCount > 0
        ? `Synced with Mac · pushed ${res.appliedCount} offline change(s)${res.failedCount ? `, ${res.failedCount} failed` : ""}`
        : `Synced with Mac (${res.syncedAt.slice(11, 19)})`
    );
  }, [market, notify, refreshSyncMeta]);

  const switchMarket = (next: MarketId) => {
    if (next === market) return;
    setMarket(next);
    try {
      window.localStorage.setItem("active_market", next);
    } catch {
      // ignore
    }
    setSearch("");
    setDetail(null);
    setBacktests(null);
    setCalibration(null);
    setNews(null);
    setNewsSearch("");
    setStockNews([]);
    setLoading(true);
    setChartSymbol(next === "NASDAQ" ? "NVDA" : "RELIANCE");
    setChartSearch(next === "NASDAQ" ? "NVDA" : "RELIANCE");
  };

  useEffect(() => {
    loadOverview(market);
  }, [market, loadOverview]);

  useEffect(() => {
    refreshSyncMeta();
  }, [refreshSyncMeta]);

  // Capture browser PWA install prompt (Chrome / Samsung Internet)
  useEffect(() => {
    const onBeforeInstall = (e: Event) => {
      e.preventDefault();
      setInstallPrompt(e);
    };
    const onInstalled = () => {
      setInstallPrompt(null);
      setIsStandalone(true);
    };
    window.addEventListener("beforeinstallprompt", onBeforeInstall);
    window.addEventListener("appinstalled", onInstalled);
    return () => {
      window.removeEventListener("beforeinstallprompt", onBeforeInstall);
      window.removeEventListener("appinstalled", onInstalled);
    };
  }, []);

  // Quietly cache full NSE + NASDAQ + Backtests + News bundle once per session when online
  useEffect(() => {
    if (staticMode || !overview || isOffline || autoSyncedOnce) return;
    setAutoSyncedOnce(true);
    api
      .syncWithMac()
      .then((res) => {
        setLastSyncedAt(res.syncedAt);
        refreshSyncMeta();
      })
      .catch(() => {
        // Silent background pre-cache failure is fine
      });
  }, [staticMode, overview, isOffline, autoSyncedOnce, refreshSyncMeta]);

  useEffect(() => {
    if (tab === "backtests" && (!backtests || backtests.market !== market)) {
      api
        .backtestsWithFallback(market)
        .then((res) => setBacktests(res.data))
        .catch((err: any) => notify(err.message || "Failed to load backtests", true));
    }
    if (tab === "news" && (!news || news.market !== market)) {
      loadNews(market, false);
    }
    if (tab === "calibration" && (!calibration || calibration.market !== market)) {
      api
        .calibration(market)
        .then(setCalibration)
        .catch((err: any) => notify(err.message || "Failed to load calibration status", true));
    }
    if (tab === "chart" && (!detail || detail.market !== market)) {
      const seed =
        overview?.scan.engine_a_candidates[0]?.symbol ||
        overview?.open_trades[0]?.symbol ||
        (market === "NASDAQ" ? "NVDA" : "RELIANCE");
      loadDetail(market, seed);
    }
  }, [tab, market, backtests, calibration, news, detail, overview, loadDetail, loadNews, notify]);

  const openChartFor = (sym: string) => {
    setTab("chart");
    loadDetail(market, sym);
  };

  const openBuyForStock = (row: ScannedStock, eng: "A" | "B") => {
    setBuyPrefill({
      symbol: row.symbol,
      engine: eng,
      entry_price: row.close,
      qty: eng === "A" ? Math.max(1, row.engine_a_qty) : Math.max(1, row.engine_b_qty),
      initial_sl: eng === "A" ? row.engine_a_sl : row.engine_b_sl,
      be_trigger: eng === "A" ? row.engine_a_be : row.engine_b_be,
      notes: eng === "A" ? `RS13W ${row.engine_a_rs13w ?? "n/a"}%` : `Score ${row.engine_b_score}, RSI ${row.engine_b_rsi14}`,
    });
    setBuyOpen(true);
  };

  const handleScan = async (refresh: boolean) => {
    setScanning(true);
    try {
      const res = await api.scan(market, refresh);
      await loadOverview(market);
      notify(
        refresh
          ? `[${market}] Refreshed ${res.refresh?.stocks_updated ?? 0} stocks & re-scanned (${res.scan.elapsed_sec}s)`
          : `[${market}] Re-scanned ${res.scan.counts.scanned} stocks in ${res.scan.elapsed_sec}s`
      );
    } catch (err: any) {
      notify(err.message || "Scan failed", true);
    } finally {
      setScanning(false);
    }
  };

  const handleRunCalibration = async (refresh: boolean, targetMarket: MarketId = market) => {
    setCalibrating(true);
    try {
      const res = await api.runCalibration(targetMarket, refresh);
      if (targetMarket === market) {
        setCalibration(res.status);
      }
      await loadOverview(market);
      notify(
        `[${targetMarket}] Calibration complete (${res.report.elapsed_sec}s) · Health: ${res.report.health_status}`
      );
    } catch (err: any) {
      notify(err.message || "Calibration failed", true);
    } finally {
      setCalibrating(false);
    }
  };

  const handleApplyCalibration = async (vixThreshold?: number, markReviewedOnly = false) => {
    setCalibrating(true);
    try {
      const res = await api.applyCalibration(market, {
        vix_threshold: vixThreshold,
        mark_reviewed_only: markReviewedOnly,
      });
      setCalibration(res.status);
      await loadOverview(market);
      notify(
        markReviewedOnly
          ? `[${market}] Marked reviewed (VIX ≥ ${res.applied_vix_threshold}). Reminder reset.`
          : `[${market}] Applied VIX ≥ ${res.applied_vix_threshold} & re-scanned.`
      );
    } catch (err: any) {
      notify(err.message || "Failed to apply calibration", true);
    } finally {
      setCalibrating(false);
    }
  };

  const handleSnoozeCalibration = async (targetMarket: MarketId, days = 14) => {
    try {
      const res = await api.snoozeCalibration(targetMarket, days);
      if (targetMarket === market) {
        setCalibration(res.status);
      }
      await loadOverview(market);
      notify(`[${targetMarket}] Calibration reminder snoozed until ${res.snoozed_until}`);
    } catch (err: any) {
      notify(err.message || "Failed to snooze reminder", true);
    }
  };

  const openSyms = useMemo(
    () => new Set((overview?.open_trades || []).map((t) => t.symbol.toUpperCase())),
    [overview]
  );

  const scannerRows = useMemo(() => {
    if (!overview) return [];
    const { scan, kpis } = overview;
    let base: ScannedStock[] = [];
    if (scanView === "recommended") {
      const activePool = scan.regime.active_engine === "A" ? scan.engine_a_candidates : scan.engine_b_candidates;
      base = activePool.filter((r) => !openSyms.has(r.symbol)).slice(0, Math.max(kpis.free_slots, 10));
    } else if (scanView === "engine_a") {
      base = scan.engine_a_candidates;
    } else if (scanView === "engine_b") {
      base = scan.engine_b_candidates;
    } else {
      base = scan.all_scanned;
    }
    const q = search.trim().toUpperCase();
    const filtered = q ? base.filter((r) => r.symbol.includes(q)) : base;
    const factor = sortDir === "ascending" ? 1 : -1;
    const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });
    return [...filtered].sort((a, b) => {
      const av = a[sortCol];
      const bv = b[sortCol];
      if (typeof av === "number" || typeof bv === "number") {
        const an = av === null || av === undefined ? -1e12 : Number(av);
        const bn = bv === null || bv === undefined ? -1e12 : Number(bv);
        return factor * (an - bn);
      }
      return factor * collator.compare(String(av ?? ""), String(bv ?? ""));
    });
  }, [overview, scanView, search, sortCol, sortDir, openSyms]);

  const filteredNews = useMemo(() => {
    const items = news?.items || [];
    const q = newsSearch.trim().toUpperCase();
    return items.filter((it) => {
      if (newsFilter !== "ALL" && it.category !== newsFilter) return false;
      if (q && !it.title.toUpperCase().includes(q) && !(it.symbol || "").toUpperCase().includes(q) && !it.publisher.toUpperCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [news, newsFilter, newsSearch]);

  const handleSort = (col: keyof ScannedStock, label: string) => {
    const nextDir: SortDir = sortCol === col && sortDir === "descending" ? "ascending" : "descending";
    setSortCol(col);
    setSortDir(nextDir);
    setSortStatus(`Sorted by ${label}, ${nextDir}, ${scannerRows.length} rows`);
  };

  const renderSortTh = (col: keyof ScannedStock, label: string) => (
    <th scope="col" aria-sort={sortCol === col ? sortDir : undefined}>
      <button type="button" aria-description="Sortable" onClick={() => handleSort(col, label)}>
        {label}
      </button>
    </th>
  );

  if (loading && !overview) {
    return (
      <main className="app-shell">
        <p className="muted">Loading {market} Dual-Engine Scanner & Portfolio...</p>
      </main>
    );
  }

  const meta = overview?.market_meta;
  const currency: "INR" | "USD" = meta?.currency || (market === "NASDAQ" ? "USD" : "INR");
  const symPrefix = meta?.currency_symbol || (market === "NASDAQ" ? "$" : "₹");
  const cashEtf = meta?.cash_etf || (market === "NASDAQ" ? "SGOV" : "LIQUIDBEES");
  const indexLabel = meta?.index_label || (market === "NASDAQ" ? "NASDAQ-100" : "Nifty 50");
  const vixLabel = meta?.vix_label || (market === "NASDAQ" ? "CBOE VIX" : "India VIX");
  const g = overview?.global_summary;

  const regime = overview?.scan.regime;
  const kpis = overview?.kpis;
  const counts = overview?.scan.counts;
  const activeEngine = regime?.active_engine || "A";
  const allSymbols = (overview?.scan.all_scanned || []).map((s) => s.symbol);
  const calAlerts = (g?.calibration_alerts || []).filter(
    (a) => a.reminder_active || a.health_status === "DRIFT_WARNING"
  );
  const calStatus = calibration?.market === market ? calibration : overview?.calibration || null;
  const calReport = calStatus?.latest_report || null;
  const calBadgeClass =
    calStatus?.health_status === "DRIFT_WARNING"
      ? "badge badge-red"
      : calStatus?.health_status === "WATCH" || calStatus?.is_due || calStatus?.is_due_soon
      ? "badge badge-amber"
      : calStatus?.health_status === "HEALTHY"
      ? "badge badge-green"
      : "badge";
  const calTabLabel =
    calStatus?.health_status === "DRIFT_WARNING"
      ? "DRIFT"
      : calStatus?.is_due
      ? "DUE"
      : calStatus?.is_due_soon
      ? "SOON"
      : calStatus?.health_status === "HEALTHY"
      ? "OK"
      : null;

  return (
    <main className="app-shell">
      <div role="status" className="sr-only">
        {sortStatus}
      </div>

      {/* Topbar with Market Switcher */}
      <header className="topbar">
        <div className="brand">
          <h1>Dual-Market Scanner & Portfolio</h1>
          <p>
            {staticMode ? (
              <>Static snapshot (GitHub Pages) · Browser-local portfolio · Daily auto-refresh</>
            ) : (
              <>
                Local workstation · Engine A (<code>stocksntrends v1.1</code>) + Engine B (<code>nse-stock-analyzer v2.4 F7</code>) + SQLite journal
              </>
            )}
          </p>
        </div>
        <div className="topbar-actions">
          <div className="market-switch" role="group" aria-label="Switch market">
            <button
              type="button"
              className="market-pill"
              aria-pressed={market === "NSE"}
              onClick={() => switchMarket("NSE")}
            >
              NSE · INR
            </button>
            <button
              type="button"
              className="market-pill"
              aria-pressed={market === "NASDAQ"}
              onClick={() => switchMarket("NASDAQ")}
            >
              NASDAQ · USD
            </button>
          </div>
          <button
            type="button"
            className="btn"
            onClick={() => {
              setBuyPrefill({ engine: activeEngine });
              setBuyOpen(true);
            }}
          >
            + Log Buy
          </button>
          {installPrompt && !isStandalone && (
            <button
              type="button"
              className="btn btn-success"
              onClick={async () => {
                try {
                  await installPrompt.prompt();
                  const choice = await installPrompt.userChoice;
                  if (choice?.outcome === "accepted") {
                    setInstallPrompt(null);
                    setIsStandalone(true);
                    notify("DualMarket installed to your Home screen / App Drawer");
                  }
                } catch {
                  // ignore cancelled prompt
                }
              }}
            >
              Install App
            </button>
          )}
          <button type="button" className="btn" onClick={() => setSyncOpen(true)}>
            {staticMode ? "Local Data" : isOffline ? "Offline · Sync" : pendingCount > 0 ? `Sync (${pendingCount})` : "Sync"}
          </button>
          <button type="button" className="btn" onClick={() => setSettingsOpen(true)}>
            Settings
          </button>
          {!staticMode && (
            <>
              <button type="button" className="btn" disabled={scanning} onClick={() => handleScan(false)}>
                {scanning ? "Scanning..." : "Re-Scan"}
              </button>
              <button type="button" className="btn btn-primary" disabled={scanning} onClick={() => handleScan(true)}>
                {scanning ? "Refreshing..." : `Refresh ${market}`}
              </button>
            </>
          )}
        </div>
      </header>

      {/* Offline Status Banner */}
      {isOffline && (
        <section className="offline-banner" role="status" aria-live="polite">
          <span>
            <strong>Offline mode</strong> · Showing cached snapshot
            {lastSyncedAt ? ` from ${lastSyncedAt.replace("T", " ").slice(0, 16)}` : ""}
            {pendingCount > 0 ? ` · ${pendingCount} change(s) queued to sync` : ""}
          </span>
          <button type="button" className="btn btn-sm btn-primary" onClick={() => setSyncOpen(true)}>
            Retry / Sync
          </button>
        </section>
      )}

      {/* Compact Global Combined Summary Strip */}
      {g && (
        <section className="global-strip" aria-label="Global combined summary">
          <div className="global-strip-group">
            <span className="badge badge-blue">GLOBAL</span>
            <span className="global-item">
              NSE: <strong>{fmtMoney(g.nse_total_inr, "INR")}</strong> ({g.nse_open_slots}/{g.nse_max_slots})
            </span>
            <span className="global-item">
              NASDAQ: <strong>{fmtMoney(g.nasdaq_total_usd, "USD")}</strong> ({g.nasdaq_open_slots}/{g.nasdaq_max_slots})
            </span>
            <span className="global-item">
              Combined:{" "}
              <strong>
                {fmtMoney(g.combined_value_inr, "INR")} ({fmtMoney(g.combined_value_usd, "USD")})
              </strong>
            </span>
          </div>
          <div className="global-strip-group">
            <span className="global-item">
              Unrealized:{" "}
              <strong className={g.combined_unrealized_inr >= 0 ? "pos" : "neg"}>
                {fmtMoney(g.combined_unrealized_inr, "INR")}
              </strong>
            </span>
            <span className="global-item">
              Realized:{" "}
              <strong className={g.combined_realized_inr >= 0 ? "pos" : "neg"}>
                {fmtMoney(g.combined_realized_inr, "INR")}
              </strong>
            </span>
            <span className="global-item">
              USD/INR: <strong>{g.usdinr_rate.toFixed(2)}</strong>
            </span>
          </div>
        </section>
      )}

      {/* Calibration Reminder Banner */}
      {calAlerts.length > 0 && (
        <section
          className={`reminder-banner ${
            calAlerts.some((a) => a.health_status === "DRIFT_WARNING") ? "severity-red" : ""
          }`}
          role="region"
          aria-label="Calibration reminder"
        >
          <div style={{ display: "flex", alignItems: "center", gap: "0.55rem", flexWrap: "wrap" }}>
            <span
              className={
                calAlerts.some((a) => a.health_status === "DRIFT_WARNING") ? "badge badge-red" : "badge badge-amber"
              }
            >
              CALIBRATION
            </span>
            <span>
              {calAlerts
                .map((a) => {
                  if (a.health_status === "DRIFT_WARNING") return `${a.market}: DRIFT WARNING`;
                  if (a.is_due) {
                    return a.days_until_due < 0
                      ? `${a.market}: overdue by ${Math.abs(a.days_until_due)}d`
                      : `${a.market}: calibration due`;
                  }
                  return `${a.market}: due in ${a.days_until_due}d (${a.next_due_date})`;
                })
                .join(" · ")}
            </span>
          </div>
          <div className="reminder-actions">
            {!staticMode && (
              <button
                type="button"
                className="btn btn-sm btn-primary"
                disabled={calibrating}
                onClick={() => {
                  setTab("calibration");
                  handleRunCalibration(false, market);
                }}
              >
                {calibrating ? "Calibrating..." : "Run Calibration Now"}
              </button>
            )}
            <button type="button" className="btn btn-sm" onClick={() => setTab("calibration")}>
              Open Calibration Tab
            </button>
            {!staticMode && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => handleSnoozeCalibration(calAlerts[0].market, 14)}
              >
                Snooze 14d
              </button>
            )}
          </div>
        </section>
      )}

      {/* Regime Banner */}
      {regime && (
        <section className={`regime-banner ${activeEngine === "A" ? "state-bull" : "state-panic"}`}>
          <div style={{ display: "flex", alignItems: "center", gap: "0.6rem", flexWrap: "wrap" }}>
            <span className={activeEngine === "A" ? "badge badge-green" : "badge badge-amber"}>
              {market} · {regime.state === "STATE_1_NORMAL_OR_BULL" ? "STATE 1 · RISK ON" : "STATE 2 · PANIC / BEAR"}
            </span>
            <strong>{regime.active_engine_label}</strong>
          </div>
          <div className="regime-stats">
            <span>
              {indexLabel}: <strong>{regime.nifty_close?.toFixed(2) ?? "—"}</strong>{" "}
              <small className="muted">(40WMA {regime.nifty_sma40?.toFixed(2) ?? "—"})</small>
            </span>
            <span>
              {vixLabel}: <strong>{regime.india_vix?.toFixed(2) ?? "—"}</strong>{" "}
              <small className="muted">(panic ≥ {regime.vix_panic_threshold ?? 25})</small>
            </span>
            <span>
              As of: <strong>{overview?.scan.as_of_date}</strong>
            </span>
          </div>
        </section>
      )}

      {/* Tabs */}
      <nav className="tabs" role="tablist" aria-label="Dashboard sections">
        <button type="button" role="tab" aria-selected={tab === "scanner"} className="tab-btn" onClick={() => setTab("scanner")}>
          {market} Scanner
        </button>
        <button type="button" role="tab" aria-selected={tab === "portfolio"} className="tab-btn" onClick={() => setTab("portfolio")}>
          {market} Portfolio ({kpis?.open_slots ?? 0}/{kpis?.max_slots ?? 5})
        </button>
        <button type="button" role="tab" aria-selected={tab === "chart"} className="tab-btn" onClick={() => setTab("chart")}>
          Chart & Analysis
        </button>
        <button type="button" role="tab" aria-selected={tab === "news"} className="tab-btn" onClick={() => setTab("news")}>
          News{news?.counts.total ? ` (${news.counts.total})` : ""}
        </button>
        <button type="button" role="tab" aria-selected={tab === "backtests"} className="tab-btn" onClick={() => setTab("backtests")}>
          {market} 10Y Backtest
        </button>
        <button type="button" role="tab" aria-selected={tab === "calibration"} className="tab-btn" onClick={() => setTab("calibration")}>
          Calibration
          {calTabLabel && <span className={`${calBadgeClass} tab-pill`}>{calTabLabel}</span>}
        </button>
      </nav>

      {/* TAB 1: WEEKLY SCANNER */}
      {tab === "scanner" && overview && kpis && counts && (
        <>
          <section className="kpi-grid">
            <div className="kpi-card">
              <div className="kpi-label">{market} Capital</div>
              <div className="kpi-value">{fmtMoney(kpis.capital_inr, currency)}</div>
              <div className="kpi-sub">
                {fmtMoney(kpis.slot_capital_inr, currency)} per slot ({kpis.max_slots} max)
              </div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Slots Open / Free</div>
              <div className="kpi-value">
                {kpis.open_slots} / {kpis.free_slots}
              </div>
              <div className="kpi-sub">Invested {fmtMoney(kpis.invested_inr, currency)}</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">{cashEtf} Allocation</div>
              <div className="kpi-value">{fmtMoney(kpis.liquidbees_inr, currency)}</div>
              <div className="kpi-sub">
                Est. {fmtMoney(kpis.est_annual_liquid_inr, currency)}/yr @ {overview.settings.cash_apr_pct}%
              </div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Qualified Setups</div>
              <div className="kpi-value">
                {counts.engine_a_breakouts} A · {counts.engine_b_f7_setups} B
              </div>
              <div className="kpi-sub">
                {counts.scanned} scanned · {counts.unsafe_double_tops} UNSAFE vetoed
              </div>
            </div>
          </section>

          <section className="panel">
            <div className="panel-header">
              <h2>
                {market} Scanner Results ({scannerRows.length})
              </h2>
              <div className="toolbar">
                <select value={scanView} onChange={(e) => setScanView(e.target.value as ScanView)} aria-label="Filter view">
                  <option value="recommended">Recommended (Active Engine {activeEngine})</option>
                  <option value="engine_a">Engine A: Flag Breakouts ({counts.engine_a_breakouts})</option>
                  <option value="engine_b">Engine B: F7 Dips ({counts.engine_b_f7_setups})</option>
                  <option value="all">All Scanned ({counts.scanned})</option>
                </select>
                <input
                  type="search"
                  placeholder="Search symbol..."
                  aria-label="Search symbol"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </div>
            </div>

            <div tabIndex={0} role="region" aria-label="Weekly scanner results" className="table-wrapper">
              <table>
                <caption>
                  {activeEngine === "A"
                    ? `State 1 active: Engine A (stocksntrends v1.1) ranked by 13W RS vs ${indexLabel}. Click a symbol for chart & dual analysis.`
                    : `State 2 active: Engine B (F7 Dip, ${vixLabel} ≥ ${regime?.vix_panic_threshold}) with global UNSAFE Double-Top cross-veto.`}
                </caption>
                <thead>
                  <tr>
                    {renderSortTh("symbol", "Symbol")}
                    {renderSortTh("close", "Close")}
                    {renderSortTh("day_pct", "Day %")}
                    {renderSortTh("engine_a_verdict", "Engine A")}
                    {renderSortTh("engine_a_rs13w", "RS13W")}
                    {renderSortTh("engine_a_sl", "A: SL")}
                    {renderSortTh("engine_b_verdict", "Engine B")}
                    {renderSortTh("engine_b_rsi14", "RSI14")}
                    {renderSortTh("engine_b_score", "Score")}
                    <th scope="col">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {scannerRows.length === 0 ? (
                    <tr>
                      <td colSpan={10} className="muted" style={{ textAlign: "center", padding: "1.5rem" }}>
                        No stocks match the current filter. Try switching to “All Scanned”.
                      </td>
                    </tr>
                  ) : (
                    scannerRows.map((r) => (
                      <tr key={r.symbol}>
                        <th scope="row">
                          <button type="button" className="sym-link" onClick={() => openChartFor(r.symbol)}>
                            {r.symbol}
                          </button>
                        </th>
                        <td className="num">{fmtMoney(r.close, currency, 2)}</td>
                        <td className={`num ${r.day_pct >= 0 ? "pos" : "neg"}`}>{fmtPct(r.day_pct)}</td>
                        <td>
                          <span className={verdictBadgeClass(r.engine_a_verdict)}>{r.engine_a_verdict}</span>
                        </td>
                        <td className={`num ${(r.engine_a_rs13w ?? 0) >= 0 ? "pos" : "neg"}`}>
                          {r.engine_a_rs13w !== null ? fmtPct(r.engine_a_rs13w) : "—"}
                        </td>
                        <td className="num">{r.engine_a_sl ? fmtMoney(r.engine_a_sl, currency, 2) : "—"}</td>
                        <td>
                          <span className={verdictBadgeClass(r.engine_b_verdict)}>{r.engine_b_verdict}</span>
                        </td>
                        <td className="num">{r.engine_b_rsi14 !== null ? r.engine_b_rsi14.toFixed(1) : "—"}</td>
                        <td className="num">{r.engine_b_score}</td>
                        <td>
                          <div className="actions-cell">
                            <button type="button" className="btn btn-sm" onClick={() => openChartFor(r.symbol)}>
                              Chart
                            </button>
                            <button
                              type="button"
                              className="btn btn-sm btn-primary"
                              onClick={() => openBuyForStock(r, activeEngine)}
                            >
                              + Buy
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}

      {/* TAB 2: MY PORTFOLIO */}
      {tab === "portfolio" && overview && kpis && (
        <>
          <section className="kpi-grid">
            <div className="kpi-card">
              <div className="kpi-label">Invested ({market})</div>
              <div className="kpi-value">{fmtMoney(kpis.invested_inr, currency)}</div>
              <div className="kpi-sub">
                {kpis.open_slots} of {kpis.max_slots} slots used
              </div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Market Value</div>
              <div className="kpi-value">{fmtMoney(kpis.market_value_inr, currency)}</div>
              <div className="kpi-sub">Free slots: {kpis.free_slots}</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Unrealized P&L</div>
              <div className={`kpi-value ${kpis.unrealized_pnl_inr >= 0 ? "pos" : "neg"}`}>
                {fmtMoney(kpis.unrealized_pnl_inr, currency)}
              </div>
              <div className={`kpi-sub ${kpis.unrealized_pnl_pct >= 0 ? "pos" : "neg"}`}>
                {fmtPct(kpis.unrealized_pnl_pct)}
              </div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Realized P&L</div>
              <div className={`kpi-value ${kpis.realized_pnl_inr >= 0 ? "pos" : "neg"}`}>
                {fmtMoney(kpis.realized_pnl_inr, currency)}
              </div>
              <div className="kpi-sub">
                {kpis.closed_count} closed · {kpis.win_rate_pct}% win rate
              </div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">{cashEtf} Cash</div>
              <div className="kpi-value">{fmtMoney(kpis.liquidbees_inr, currency)}</div>
              <div className="kpi-sub">Est. {fmtMoney(kpis.est_annual_liquid_inr, currency)}/yr</div>
            </div>
          </section>

          <section className="panel">
            <div className="panel-header">
              <h2>
                {market} Open Positions ({overview.open_trades.length})
              </h2>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => {
                  setBuyPrefill({ engine: activeEngine });
                  setBuyOpen(true);
                }}
              >
                + Manual {market} Buy
              </button>
            </div>
            <div tabIndex={0} role="region" aria-label="Open positions" className="table-wrapper">
              <table>
                <caption>Auto-computes trailing stop from latest OHLC (Engine A: BE +10%, peak−2×W_ATR; Engine B: BE +6%, peak−2×D_ATR).</caption>
                <thead>
                  <tr>
                    <th scope="col">Symbol</th>
                    <th scope="col">Eng</th>
                    <th scope="col">Entry Dt</th>
                    <th scope="col">Qty</th>
                    <th scope="col">Entry</th>
                    <th scope="col">Latest</th>
                    <th scope="col">P&L</th>
                    <th scope="col">Current SL</th>
                    <th scope="col">Suggested SL</th>
                    <th scope="col">Status</th>
                    <th scope="col">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {overview.open_trades.length === 0 ? (
                    <tr>
                      <td colSpan={11} className="muted" style={{ textAlign: "center", padding: "1.5rem" }}>
                        No open {market} positions logged yet. Click “+ Manual {market} Buy” or buy from the Scanner tab.
                      </td>
                    </tr>
                  ) : (
                    overview.open_trades.map((tr) => (
                      <tr key={tr.id}>
                        <th scope="row">
                          <button type="button" className="sym-link" onClick={() => openChartFor(tr.symbol)}>
                            {tr.symbol}
                          </button>
                        </th>
                        <td>
                          <span className="badge badge-blue">{tr.engine}</span>
                        </td>
                        <td className="num">{tr.entry_date}</td>
                        <td className="num">{tr.qty}</td>
                        <td className="num">{fmtMoney(tr.entry_price, currency, 2)}</td>
                        <td className="num">{fmtMoney(tr.latest_close, currency, 2)}</td>
                        <td className={`num ${(tr.unrealized_pnl_inr ?? 0) >= 0 ? "pos" : "neg"}`}>
                          {fmtMoney(tr.unrealized_pnl_inr, currency)} ({fmtPct(tr.unrealized_pnl_pct)})
                        </td>
                        <td className="num">{tr.current_sl ? fmtMoney(tr.current_sl, currency, 2) : "—"}</td>
                        <td className="num">{tr.suggested_trail_sl ? fmtMoney(tr.suggested_trail_sl, currency, 2) : "—"}</td>
                        <td>
                          {tr.stop_hit ? (
                            <span className="badge badge-red">STOP HIT</span>
                          ) : tr.be_armed ? (
                            <span className="badge badge-green">BE ARMED</span>
                          ) : tr.trail_upgrade_available ? (
                            <span className="badge badge-amber">RAISE SL</span>
                          ) : (
                            <span className="badge">ACTIVE</span>
                          )}
                        </td>
                        <td>
                          <div className="actions-cell">
                            {tr.trail_upgrade_available && tr.suggested_trail_sl && (
                              <button
                                type="button"
                                className="btn btn-sm btn-success"
                                onClick={async () => {
                                  const res = await api.patchTradeOfflineAware(market, tr.id, {
                                    current_sl: tr.suggested_trail_sl,
                                    peak_price: tr.computed_peak,
                                  });
                                  await loadOverview(market);
                                  notify(
                                    res.queued
                                      ? `Queued offline SL update for ${tr.symbol}`
                                      : `Updated ${tr.symbol} SL to ${symPrefix}${tr.suggested_trail_sl}`
                                  );
                                }}
                              >
                                Update SL
                              </button>
                            )}
                            <button type="button" className="btn btn-sm" onClick={() => setSellTradeTarget(tr)}>
                              Sell
                            </button>
                            <button
                              type="button"
                              className="btn btn-sm btn-danger"
                              onClick={async () => {
                                if (!window.confirm(`Delete ${tr.symbol} trade?`)) return;
                                const res = await api.deleteTradeOfflineAware(market, tr.id);
                                await loadOverview(market);
                                notify(res.queued ? `Queued offline delete for ${tr.symbol}` : `Deleted ${tr.symbol}`);
                              }}
                            >
                              Delete
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>

          <section className="panel">
            <div className="panel-header">
              <h2>
                {market} Closed Trade Journal ({overview.closed_trades.length})
              </h2>
            </div>
            <div tabIndex={0} role="region" aria-label="Closed trades" className="table-wrapper">
              <table>
                <caption>Historical exits persisted locally in data/portfolio.db (isolated to {market})</caption>
                <thead>
                  <tr>
                    <th scope="col">Symbol</th>
                    <th scope="col">Eng</th>
                    <th scope="col">Entry Dt</th>
                    <th scope="col">Exit Dt</th>
                    <th scope="col">Qty</th>
                    <th scope="col">Entry</th>
                    <th scope="col">Exit</th>
                    <th scope="col">Realized P&L</th>
                    <th scope="col">Reason</th>
                    <th scope="col">Notes</th>
                    <th scope="col">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {overview.closed_trades.length === 0 ? (
                    <tr>
                      <td colSpan={11} className="muted" style={{ textAlign: "center", padding: "1.2rem" }}>
                        No closed {market} trades yet.
                      </td>
                    </tr>
                  ) : (
                    overview.closed_trades.map((tr) => (
                      <tr key={tr.id}>
                        <th scope="row">{tr.symbol}</th>
                        <td>{tr.engine}</td>
                        <td className="num">{tr.entry_date}</td>
                        <td className="num">{tr.exit_date}</td>
                        <td className="num">{tr.qty}</td>
                        <td className="num">{fmtMoney(tr.entry_price, currency, 2)}</td>
                        <td className="num">{fmtMoney(tr.exit_price, currency, 2)}</td>
                        <td className={`num ${(tr.realized_pnl_inr ?? 0) >= 0 ? "pos" : "neg"}`}>
                          {fmtMoney(tr.realized_pnl_inr, currency)} ({fmtPct(tr.realized_pnl_pct)})
                        </td>
                        <td>
                          <span className="badge">{tr.exit_reason}</span>
                        </td>
                        <td className="muted">{tr.notes || "—"}</td>
                        <td>
                          <button
                            type="button"
                            className="btn btn-sm btn-danger"
                            onClick={async () => {
                              if (!window.confirm(`Delete closed ${tr.symbol} record?`)) return;
                              const res = await api.deleteTradeOfflineAware(market, tr.id);
                              await loadOverview(market);
                              notify(res.queued ? `Queued offline delete for ${tr.symbol}` : `Deleted ${tr.symbol}`);
                            }}
                          >
                            Delete
                          </button>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}

      {/* TAB 3: CHART & DEEP DIVE */}
      {tab === "chart" && (
        <>
          <section className="panel">
            <div className="panel-header">
              <h2>
                [{market}] {chartSymbol} — {timeframe === "weekly" ? "Weekly (Engine A)" : "Daily (Engine B)"}
              </h2>
              <div className="toolbar">
                <form
                  style={{ display: "flex", gap: "0.4rem" }}
                  onSubmit={(e) => {
                    e.preventDefault();
                    loadDetail(market, chartSearch);
                  }}
                >
                  <input
                    list="market-symbols"
                    value={chartSearch}
                    onChange={(e) => setChartSearch(e.target.value.toUpperCase())}
                    placeholder="Ticker..."
                    aria-label="Chart ticker"
                  />
                  <datalist id="market-symbols">
                    {allSymbols.map((s) => (
                      <option key={s} value={s} />
                    ))}
                  </datalist>
                  <button type="submit" className="btn">
                    Load
                  </button>
                </form>
                <button
                  type="button"
                  className={`btn ${timeframe === "weekly" ? "btn-primary" : ""}`}
                  onClick={() => setTimeframe("weekly")}
                >
                  Weekly
                </button>
                <button
                  type="button"
                  className={`btn ${timeframe === "daily" ? "btn-primary" : ""}`}
                  onClick={() => setTimeframe("daily")}
                >
                  Daily
                </button>
                {detail && (
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() => {
                      const eng = activeEngine;
                      setBuyPrefill({
                        symbol: detail.symbol,
                        engine: eng,
                        entry_price: detail.latest_close,
                        qty: eng === "A" ? detail.engine_a?.suggested_qty || 1 : detail.engine_b?.suggested_qty || 1,
                        initial_sl: eng === "A" ? detail.engine_a?.atr_sl : detail.engine_b?.stop_loss,
                        be_trigger: eng === "A" ? detail.engine_a?.be_trigger : detail.latest_close * 1.06,
                      });
                      setBuyOpen(true);
                    }}
                  >
                    + Buy {detail.symbol}
                  </button>
                )}
              </div>
            </div>

            {detailLoading && <p className="muted">Loading chart...</p>}
            {!detailLoading && detail && (
              <>
                <CandlestickChart
                  bars={timeframe === "weekly" ? detail.weekly_bars : detail.daily_bars}
                  timeframe={timeframe}
                  engineA={detail.engine_a}
                  engineB={detail.engine_b}
                  openTrade={detail.trades.find((t) => t.status === "OPEN") || null}
                />
                <div className="chart-legend">
                  <span>
                    As of {detail.latest_date} · Close {fmtMoney(detail.latest_close, currency, 2)}
                  </span>
                  <span>Blue line: {timeframe === "weekly" ? "40-WMA" : "200-DMA"}</span>
                  <span>Amber dashed: {timeframe === "weekly" ? "Upper Flag Channel (Wick/Body)" : "20-DMA"}</span>
                  <span>Red dashed: Double-Top Neckline (UNSAFE) / Stop-Loss</span>
                </div>
              </>
            )}
          </section>

          {detail && (
            <section className="two-col">
              <div className="panel">
                <div className="panel-header">
                  <h2>Engine A — stocksntrends v1.1</h2>
                  <span className={verdictBadgeClass(detail.engine_a?.verdict || "")}>
                    {detail.engine_a?.verdict || "NO DATA"}
                  </span>
                </div>
                <dl className="kv-grid">
                  <dt>Double-Top UNSAFE</dt>
                  <dd className={detail.engine_a?.unsafe ? "neg" : "pos"}>{detail.engine_a?.unsafe ? "YES (Vetoed)" : "No"}</dd>
                  <dt>DT Neckline / Top</dt>
                  <dd>
                    {detail.engine_a?.dt_neckline
                      ? `${fmtMoney(detail.engine_a.dt_neckline, currency, 2)} / ${fmtMoney(detail.engine_a.dt_top, currency, 2)}`
                      : "—"}
                  </dd>
                  <dt>Flag ZZ Count</dt>
                  <dd>{detail.engine_a?.zz_count ?? 0}</dd>
                  <dt>Upper Channel (Wick / Body)</dt>
                  <dd>
                    {detail.engine_a?.upper_ch_wick
                      ? `${fmtMoney(detail.engine_a.upper_ch_wick, currency, 1)} / ${fmtMoney(detail.engine_a.upper_ch_body, currency, 1)}`
                      : "—"}
                  </dd>
                  <dt>40-WMA</dt>
                  <dd>
                    {detail.engine_a?.stock_sma40
                      ? `${fmtMoney(detail.engine_a.stock_sma40, currency, 2)} (${detail.engine_a.stock_above_40w ? "ABOVE" : "BELOW"})`
                      : "—"}
                  </dd>
                  <dt>RS 13W vs {indexLabel}</dt>
                  <dd>
                    {detail.engine_a?.rs_13w_vs_nifty !== null && detail.engine_a?.rs_13w_vs_nifty !== undefined
                      ? fmtPct(detail.engine_a.rs_13w_vs_nifty)
                      : "—"}
                  </dd>
                  <dt>Initial SL (2× W_ATR)</dt>
                  <dd>{fmtMoney(detail.engine_a?.atr_sl, currency, 2)}</dd>
                  <dt>Breakeven Trigger (+10%)</dt>
                  <dd>{fmtMoney(detail.engine_a?.be_trigger, currency, 2)}</dd>
                  <dt>Suggested Qty</dt>
                  <dd>{detail.engine_a?.suggested_qty ?? 0}</dd>
                </dl>
              </div>

              <div className="panel">
                <div className="panel-header">
                  <h2>Engine B — F7 Oversold Dip</h2>
                  <span className={verdictBadgeClass(detail.engine_b?.verdict || "")}>
                    {detail.engine_b?.verdict || "NO DATA"}
                  </span>
                </div>
                <dl className="kv-grid">
                  <dt>Score</dt>
                  <dd>{detail.engine_b?.score ?? "—"}</dd>
                  <dt>RSI (14)</dt>
                  <dd>{detail.engine_b?.rsi14 ?? "—"}</dd>
                  <dt>vs 20-DMA</dt>
                  <dd>{detail.engine_b?.vs_sma20_pct !== undefined ? fmtPct(detail.engine_b.vs_sma20_pct) : "—"}</dd>
                  <dt>200-DMA Trend</dt>
                  <dd>{detail.engine_b?.trend ?? "—"}</dd>
                  <dt>3M Drawdown</dt>
                  <dd>{detail.engine_b?.dd_3m_pct !== undefined ? fmtPct(detail.engine_b.dd_3m_pct) : "—"}</dd>
                  <dt>Initial SL (2× D_ATR)</dt>
                  <dd>{fmtMoney(detail.engine_b?.stop_loss, currency, 2)}</dd>
                  <dt>Target 1 (20-DMA / +8%)</dt>
                  <dd>{fmtMoney(detail.engine_b?.target_1_mean, currency, 2)}</dd>
                  <dt>R:R (to T1)</dt>
                  <dd>{detail.engine_b?.rr_t1 ?? "—"}</dd>
                  <dt>Suggested Qty</dt>
                  <dd>{detail.engine_b?.suggested_qty ?? 0}</dd>
                </dl>
              </div>
            </section>
          )}
          {detail && (
            <section className="panel">
              <div className="panel-header">
                <h2>Latest {chartSymbol} News</h2>
                {!staticMode && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={stockNewsLoading}
                    onClick={() => {
                      setStockNewsLoading(true);
                      api
                        .stockNews(market, chartSymbol, true)
                        .then((res) => setStockNews(res.items || []))
                        .catch(() => setStockNews([]))
                        .finally(() => setStockNewsLoading(false));
                    }}
                  >
                    {stockNewsLoading ? "Loading..." : "Refresh"}
                  </button>
                )}
              </div>
              {stockNewsLoading && stockNews.length === 0 ? (
                <p className="muted" style={{ margin: 0 }}>Fetching latest headlines for {chartSymbol}...</p>
              ) : stockNews.length === 0 ? (
                <p className="muted" style={{ margin: 0 }}>No recent headlines available (or offline).</p>
              ) : (
                <div className="news-list">
                  {stockNews.map((it) => (
                    <article key={it.id} className="news-card">
                      <div className="news-card-meta">
                        <span>{it.publisher}</span>
                        <span>·</span>
                        <span>{fmtRelativeTime(it.published_ts)}</span>
                      </div>
                      <a className="news-card-title" href={it.link} target="_blank" rel="noopener noreferrer">
                        {it.title}
                      </a>
                    </article>
                  ))}
                </div>
              )}
            </section>
          )}
        </>
      )}

      {/* TAB: NEWS FEED */}
      {tab === "news" && (
        <section className="panel">
          <div className="panel-header">
            <div>
              <h2>{market} Relevant News Feed</h2>
              <p className="muted" style={{ margin: "0.15rem 0 0", fontSize: "0.78rem" }}>
                Priority: Open Portfolio ({news?.counts.portfolio ?? 0}) · Scanner ({news?.counts.scanner ?? 0}) · Macro ({news?.counts.macro ?? 0})
                {news?.fetched_at ? ` · Updated ${news.fetched_at.replace("T", " ").slice(0, 16)}` : ""}
              </p>
            </div>
            <div className="toolbar">
              <div className="news-filter-pills" role="group" aria-label="Filter news category">
                {(["ALL", "PORTFOLIO", "SCANNER", "MACRO"] as NewsFilter[]).map((f) => (
                  <button
                    key={f}
                    type="button"
                    className={`btn btn-sm ${newsFilter === f ? "btn-primary" : ""}`}
                    onClick={() => setNewsFilter(f)}
                  >
                    {f === "ALL" ? "All" : f === "PORTFOLIO" ? "Portfolio" : f === "SCANNER" ? "Scanner" : "Macro"}
                  </button>
                ))}
              </div>
              <input
                type="search"
                placeholder="Filter headlines..."
                aria-label="Filter news headlines"
                value={newsSearch}
                onChange={(e) => setNewsSearch(e.target.value)}
              />
              <button
                type="button"
                className="btn btn-primary"
                disabled={newsLoading}
                onClick={() => loadNews(market, true)}
              >
                {newsLoading ? "Refreshing..." : "Refresh News"}
              </button>
            </div>
          </div>

          {newsLoading && !news ? (
            <p className="muted">Fetching relevant {market} headlines...</p>
          ) : filteredNews.length === 0 ? (
            <p className="muted">No headlines match this filter yet. Tap “Refresh News” when online.</p>
          ) : (
            <div className="news-list">
              {filteredNews.map((it) => (
                <article key={it.id} className="news-card">
                  <div className="news-card-meta">
                    <span className={newsBadgeClass(it.category)}>{it.category}</span>
                    {it.symbol && (
                      <button type="button" className="badge sym-link" onClick={() => openChartFor(it.symbol!)}>
                        {it.symbol}
                      </button>
                    )}
                    <span>{it.publisher}</span>
                    <span>·</span>
                    <span>{fmtRelativeTime(it.published_ts)}</span>
                  </div>
                  <a className="news-card-title" href={it.link} target="_blank" rel="noopener noreferrer">
                    {it.title}
                  </a>
                </article>
              ))}
            </div>
          )}
        </section>
      )}

      {/* TAB 4: 10Y BACKTEST PROOF */}
      {tab === "backtests" && (
        <>
          {!backtests ? (
            <p className="muted">Loading {market} 10-year backtest metrics...</p>
          ) : (
            <>
              <section className="panel">
                <div className="panel-header">
                  <h2>
                    {market} 10-Year Paired Portfolio Comparison (5 Slots @ 20% Each)
                  </h2>
                  <span className="badge badge-blue">
                    {indexLabel} B&H: +{backtests.nifty_buy_and_hold.total_pct}% ({backtests.nifty_buy_and_hold.cagr_pct}% CAGR)
                  </span>
                </div>
                <p className="muted" style={{ marginTop: 0, fontSize: "0.82rem" }}>
                  {backtests.generated_from}. {backtests.correlation_note}
                </p>
                <div tabIndex={0} role="region" aria-label="Paired portfolio comparison" className="table-wrapper">
                  <table>
                    <caption>With {cashEtf} yield parked on idle cash</caption>
                    <thead>
                      <tr>
                        <th scope="col">Architecture</th>
                        <th scope="col">Trades/Yr</th>
                        <th scope="col">A / B Split</th>
                        <th scope="col">Deployed %</th>
                        <th scope="col">Total %</th>
                        <th scope="col">CAGR %</th>
                        <th scope="col">Max DD %</th>
                      </tr>
                    </thead>
                    <tbody>
                      {backtests.paired_portfolios_liquidbees.map((row) => (
                        <tr key={row.architecture}>
                          <th scope="row">{row.architecture}</th>
                          <td className="num">{row.trades_yr}</td>
                          <td className="num">{row.ab_split}</td>
                          <td className="num">{row.deployed_pct}%</td>
                          <td className="num pos">+{row.total_pct}%</td>
                          <td className="num pos">+{row.cagr_pct}%</td>
                          <td className="num neg">{row.max_dd_pct}%</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>

              <section className="two-col">
                <div className="panel">
                  <div className="panel-header">
                    <h2>stocksntrends Exit Modes & UNSAFE Veto A/B</h2>
                  </div>
                  <div tabIndex={0} role="region" aria-label="UNSAFE veto test" className="table-wrapper">
                    <table>
                      <thead>
                        <tr>
                          <th scope="col">Config</th>
                          <th scope="col">N</th>
                          <th scope="col">Win%</th>
                          <th scope="col">AvgRet</th>
                          <th scope="col">Alpha</th>
                          <th scope="col">PF</th>
                          <th scope="col">Worst</th>
                          <th scope="col">SeqDD</th>
                        </tr>
                      </thead>
                      <tbody>
                        {backtests.unsafe_veto_ab.map((r) => (
                          <tr key={r.config}>
                            <th scope="row">{r.config}</th>
                            <td className="num">{r.trades}</td>
                            <td className="num">{r.win_pct}%</td>
                            <td className={`num ${r.avg_ret_pct >= 0 ? "pos" : "neg"}`}>{fmtPct(r.avg_ret_pct)}</td>
                            <td className={`num ${r.alpha_pct >= 0 ? "pos" : "neg"}`}>{fmtPct(r.alpha_pct)}</td>
                            <td className="num">{r.pf}</td>
                            <td className="num neg">{r.worst_pct}%</td>
                            <td className="num neg">{r.max_dd_pct}%</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>

                <div className="panel">
                  <div className="panel-header">
                    <h2>Year-by-Year (Engine A)</h2>
                  </div>
                  <div tabIndex={0} role="region" aria-label="Year by year results" className="table-wrapper">
                    <table>
                      <thead>
                        <tr>
                          <th scope="col">Year</th>
                          <th scope="col">N</th>
                          <th scope="col">Win%</th>
                          <th scope="col">AvgRet</th>
                          <th scope="col">{indexLabel}</th>
                          <th scope="col">Alpha</th>
                          <th scope="col">PF</th>
                        </tr>
                      </thead>
                      <tbody>
                        {backtests.year_by_year_snt.map((r) => (
                          <tr key={r.year}>
                            <th scope="row">{r.year}</th>
                            <td className="num">{r.trades}</td>
                            <td className="num">{r.win_pct}%</td>
                            <td className={`num ${r.avg_ret_pct >= 0 ? "pos" : "neg"}`}>{fmtPct(r.avg_ret_pct)}</td>
                            <td className={`num ${r.nifty_pct >= 0 ? "pos" : "neg"}`}>{fmtPct(r.nifty_pct)}</td>
                            <td className={`num ${r.alpha_pct >= 0 ? "pos" : "neg"}`}>{fmtPct(r.alpha_pct)}</td>
                            <td className="num">{r.pf}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </section>

              <section className="two-col">
                {backtests.market_cap_buckets_snt.length > 0 && (
                  <div className="panel">
                    <div className="panel-header">
                      <h2>Market-Cap Buckets — Engine A</h2>
                    </div>
                    <div tabIndex={0} role="region" aria-label="Engine A buckets" className="table-wrapper">
                      <table>
                        <thead>
                          <tr>
                            <th scope="col">Bucket</th>
                            <th scope="col">N</th>
                            <th scope="col">Win%</th>
                            <th scope="col">AvgRet</th>
                            <th scope="col">Alpha</th>
                            <th scope="col">PF</th>
                            <th scope="col">MaxDD</th>
                          </tr>
                        </thead>
                        <tbody>
                          {backtests.market_cap_buckets_snt.map((r) => (
                            <tr key={r.bucket}>
                              <th scope="row">{r.bucket}</th>
                              <td className="num">{r.trades}</td>
                              <td className="num">{r.win_pct}%</td>
                              <td className="num pos">+{r.avg_ret_pct}%</td>
                              <td className="num pos">+{r.alpha_pct}%</td>
                              <td className="num">{r.pf}</td>
                              <td className="num neg">{r.max_dd_pct}%</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                <div className="panel">
                  <div className="panel-header">
                    <h2>{market === "NASDAQ" ? "Engine B (F7) — CBOE VIX Threshold Sensitivity" : "Market-Cap Buckets — Engine B (F7)"}</h2>
                  </div>
                  <div tabIndex={0} role="region" aria-label="Engine B breakdown" className="table-wrapper">
                    <table>
                      <thead>
                        <tr>
                          <th scope="col">{market === "NASDAQ" ? "Threshold" : "Bucket"}</th>
                          <th scope="col">N</th>
                          <th scope="col">Win%</th>
                          <th scope="col">AvgRet</th>
                          <th scope="col">Alpha</th>
                          <th scope="col">PF</th>
                          <th scope="col">MaxDD</th>
                        </tr>
                      </thead>
                      <tbody>
                        {backtests.market_cap_buckets_f7.map((r) => (
                          <tr key={r.bucket || r.config}>
                            <th scope="row">{r.bucket || r.config}</th>
                            <td className="num">{r.trades}</td>
                            <td className="num">{r.win_pct}%</td>
                            <td className="num pos">+{r.avg_ret_pct}%</td>
                            <td className="num pos">+{r.alpha_pct}%</td>
                            <td className="num">{r.pf}</td>
                            <td className="num neg">{r.max_dd_pct}%</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </section>
            </>
          )}
        </>
      )}

      {/* TAB 5: SELF-CALIBRATION & REMINDERS */}
      {tab === "calibration" && (
        <>
          <section className="panel">
            <div className="panel-header">
              <div style={{ display: "flex", alignItems: "center", gap: "0.6rem", flexWrap: "wrap" }}>
                <h2>{market} Strategy Self-Calibration</h2>
                <span className={calBadgeClass}>{calStatus?.health_status || "PENDING"}</span>
              </div>
              <div className="toolbar">
                {staticMode ? (
                  <span className="muted" style={{ fontSize: "0.78rem" }}>
                    Read-only snapshot · refreshed daily via GitHub Actions
                  </span>
                ) : (
                  <>
                    <button
                      type="button"
                      className="btn"
                      disabled={calibrating}
                      onClick={() => handleRunCalibration(false, market)}
                    >
                      {calibrating ? "Running..." : "Run Calibration"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={calibrating}
                      onClick={() => handleRunCalibration(true, market)}
                    >
                      {calibrating ? "Refreshing..." : "Refresh + Calibrate"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-success"
                      disabled={
                        calibrating ||
                        !calReport ||
                        Math.abs(calReport.recommended_vix_threshold - (calStatus?.active_vix_threshold ?? 0)) < 1e-6
                      }
                      onClick={() =>
                        calReport && handleApplyCalibration(calReport.recommended_vix_threshold, false)
                      }
                    >
                      {calReport
                        ? `Apply Recommended (VIX ≥ ${calReport.recommended_vix_threshold})`
                        : "Apply Recommended"}
                    </button>
                    <button
                      type="button"
                      className="btn"
                      disabled={calibrating}
                      onClick={() => handleApplyCalibration(undefined, true)}
                    >
                      Keep Current & Mark Reviewed
                    </button>
                  </>
                )}
              </div>
            </div>

            <div className="kpi-grid" style={{ marginBottom: 0 }}>
              <div className="kpi-card">
                <div className="kpi-label">Last Calibrated</div>
                <div className="kpi-value" style={{ fontSize: "1.05rem" }}>
                  {calStatus?.last_calibrated_at ? calStatus.last_calibrated_at.slice(0, 10) : "Never"}
                </div>
                <div className="kpi-sub">
                  {calStatus?.days_since !== null && calStatus?.days_since !== undefined
                    ? `${calStatus.days_since} day(s) ago`
                    : "Run first calibration"}
                </div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">Next Due Date</div>
                <div className="kpi-value" style={{ fontSize: "1.05rem" }}>
                  {calStatus?.next_due_date || "—"}
                </div>
                <div className="kpi-sub">
                  {calStatus?.is_due
                    ? `OVERDUE · Interval ${calStatus.interval_days}d`
                    : `${calStatus?.days_until_due ?? 0}d left · Interval ${calStatus?.interval_days ?? 90}d`}
                </div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">Active {vixLabel} Panic</div>
                <div className="kpi-value">≥ {calStatus?.active_vix_threshold ?? "—"}</div>
                <div className="kpi-sub">
                  {calReport
                    ? calReport.change_recommended
                      ? `Recommended: ≥ ${calReport.recommended_vix_threshold}`
                      : `Matches optimal (≥ ${calReport.recommended_vix_threshold})`
                    : "Run check to sweep thresholds"}
                </div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">Universe Freshness</div>
                <div className="kpi-value" style={{ fontSize: "1.05rem" }}>
                  {calReport ? `${calReport.freshness.index_latest_date}` : "—"}
                </div>
                <div className="kpi-sub">
                  {calReport
                    ? `${calReport.freshness.index_age_days}d old · ${calReport.freshness.stale_count} stale / ${calReport.freshness.total_stocks}`
                    : "Audit runs on calibration"}
                </div>
              </div>
            </div>
          </section>

          {!calReport ? (
            <section className="panel">
              <p className="muted" style={{ margin: 0 }}>
                No calibration report saved for {market} yet. Click <strong>Run Calibration</strong> (~3s on cached data) or{" "}
                <strong>Refresh + Calibrate</strong> to pull fresh Yahoo Finance bars first.
              </p>
            </section>
          ) : (
            <>
              <section className="panel">
                <div className="panel-header">
                  <h2>Key Findings & Notes</h2>
                  <span className="muted" style={{ fontSize: "0.78rem" }}>
                    Last run: {calReport.run_at.replace("T", " ")} ({calReport.elapsed_sec}s)
                  </span>
                </div>
                <ul className="notes-list">
                  {calReport.notes.map((n, i) => (
                    <li key={i}>{n}</li>
                  ))}
                </ul>
              </section>

              <section className="two-col">
                <div className="panel">
                  <div className="panel-header">
                    <h2>{calReport.vix_label} Distribution & Threshold Sweep</h2>
                    <span className="badge badge-blue">Live: {calReport.vix_distribution.current ?? "—"}</span>
                  </div>
                  <p className="muted" style={{ marginTop: 0, fontSize: "0.78rem" }}>
                    5Y percentiles: p50 <strong>{calReport.vix_distribution.p50_5y ?? "—"}</strong> · p75{" "}
                    <strong>{calReport.vix_distribution.p75_5y ?? "—"}</strong> · p90{" "}
                    <strong>{calReport.vix_distribution.p90_5y ?? "—"}</strong> · p95{" "}
                    <strong>{calReport.vix_distribution.p95_5y ?? "—"}</strong> · max{" "}
                    <strong>{calReport.vix_distribution.max_5y ?? "—"}</strong>
                  </p>
                  <div tabIndex={0} role="region" aria-label="VIX threshold sweep" className="table-wrapper">
                    <table>
                      <thead>
                        <tr>
                          <th scope="col">VIX ≥</th>
                          <th scope="col">Trades</th>
                          <th scope="col">Win%</th>
                          <th scope="col">AvgRet</th>
                          <th scope="col">PF</th>
                          <th scope="col">MaxDD</th>
                          <th scope="col">Flag</th>
                        </tr>
                      </thead>
                      <tbody>
                        {calReport.vix_sweep.map((r) => (
                          <tr key={r.threshold}>
                            <th scope="row">{r.threshold}</th>
                            <td className="num">{r.trades}</td>
                            <td className="num">{r.win_pct}%</td>
                            <td className={`num ${r.avg_ret_pct >= 0 ? "pos" : "neg"}`}>{fmtPct(r.avg_ret_pct)}</td>
                            <td className="num">{r.pf.toFixed(2)}</td>
                            <td className="num neg">{r.max_dd_pct}%</td>
                            <td>
                              {r.is_current && <span className="badge badge-blue">ACTIVE</span>}{" "}
                              {r.is_recommended && <span className="badge badge-green">REC</span>}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>

                <div className="panel">
                  <div className="panel-header">
                    <h2>Rolling Edge Health (Zero-AI Audit)</h2>
                  </div>
                  <p className="muted" style={{ marginTop: 0, fontSize: "0.78rem" }}>
                    Flags <code>WATCH</code> if 3Y Profit Factor drops below 1.25 and <code>DRIFT_WARNING</code> below 1.00.
                  </p>
                  <div tabIndex={0} role="region" aria-label="Rolling edge health" className="table-wrapper">
                    <table>
                      <thead>
                        <tr>
                          <th scope="col">Engine</th>
                          <th scope="col">Window</th>
                          <th scope="col">Trades</th>
                          <th scope="col">Win%</th>
                          <th scope="col">AvgRet</th>
                          <th scope="col">PF</th>
                          <th scope="col">MaxDD</th>
                        </tr>
                      </thead>
                      <tbody>
                        {calReport.rolling_health.map((rh) => (
                          <tr key={`${rh.engine}-${rh.window}`}>
                            <th scope="row">{rh.engine}</th>
                            <td>{rh.window}</td>
                            <td className="num">{rh.trades}</td>
                            <td className="num">{rh.win_pct}%</td>
                            <td className={`num ${rh.avg_ret_pct >= 0 ? "pos" : "neg"}`}>{fmtPct(rh.avg_ret_pct)}</td>
                            <td className={`num ${rh.pf >= 1.25 ? "pos" : rh.pf < 1.0 && rh.trades >= 10 ? "neg" : ""}`}>
                              {rh.pf.toFixed(2)}
                            </td>
                            <td className="num neg">{rh.max_dd_pct}%</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </section>

              <section className="two-col">
                <div className="panel">
                  <div className="panel-header">
                    <h2>Data & Universe Freshness</h2>
                    <span className={calReport.freshness.stale_count >= 5 ? "badge badge-amber" : "badge badge-green"}>
                      {calReport.freshness.stale_count} stale
                    </span>
                  </div>
                  {calReport.freshness.stale_symbols.length === 0 ? (
                    <p className="muted" style={{ margin: 0, fontSize: "0.84rem" }}>
                      All {calReport.freshness.total_stocks} tickers are within 14 calendar days of{" "}
                      <strong>{calReport.freshness.index_latest_date}</strong>. Remember to review{" "}
                      <strong>{calReport.cash_etf}</strong> idle-cash APR in Settings periodically.
                    </p>
                  ) : (
                    <div tabIndex={0} role="region" aria-label="Stale tickers" className="table-wrapper">
                      <table>
                        <thead>
                          <tr>
                            <th scope="col">Symbol</th>
                            <th scope="col">Last Bar</th>
                            <th scope="col">Lag (days)</th>
                          </tr>
                        </thead>
                        <tbody>
                          {calReport.freshness.stale_symbols.map((s) => (
                            <tr key={s.symbol}>
                              <th scope="row">{s.symbol}</th>
                              <td className="num">{s.last_date}</td>
                              <td className="num neg">{s.lag_days}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>

                <div className="panel">
                  <div className="panel-header">
                    <h2>Calibration Audit History</h2>
                  </div>
                  <div tabIndex={0} role="region" aria-label="Calibration history" className="table-wrapper">
                    <table>
                      <thead>
                        <tr>
                          <th scope="col">Date</th>
                          <th scope="col">Health</th>
                          <th scope="col">Prev → Rec / Applied</th>
                          <th scope="col">Stale</th>
                          <th scope="col">Status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(calStatus?.history || []).map((h) => (
                          <tr key={h.id}>
                            <th scope="row">{h.run_at.slice(0, 10)}</th>
                            <td>
                              <span
                                className={
                                  h.health_status === "DRIFT_WARNING"
                                    ? "badge badge-red"
                                    : h.health_status === "WATCH"
                                    ? "badge badge-amber"
                                    : "badge badge-green"
                                }
                              >
                                {h.health_status}
                              </span>
                            </td>
                            <td className="num">
                              {h.prev_vix_threshold} → {h.recommended_vix_threshold}
                              {h.applied_vix_threshold !== null ? ` (app: ${h.applied_vix_threshold})` : ""}
                            </td>
                            <td className="num">{h.stale_count}</td>
                            <td>
                              {h.applied ? (
                                <span className="badge badge-green">REVIEWED</span>
                              ) : (
                                <span className="badge">DRAFT</span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </section>
            </>
          )}
        </>
      )}

      {/* Modals */}
      <BuyModal
        open={buyOpen}
        market={market}
        marketMeta={meta}
        prefill={buyPrefill}
        onClose={() => setBuyOpen(false)}
        onSubmit={async (payload) => {
          const res = await api.createTradeOfflineAware(payload);
          await loadOverview(market);
          notify(
            res.queued
              ? `[${market}] Queued offline buy: ${payload.qty} × ${payload.symbol}`
              : `[${market}] Logged buy: ${payload.qty} × ${payload.symbol}`
          );
        }}
      />

      <SellModal
        trade={sellTradeTarget}
        currencySymbol={symPrefix}
        onClose={() => setSellTradeTarget(null)}
        onSubmit={async (id, payload) => {
          const res = await api.sellTradeOfflineAware(market, id, payload);
          await loadOverview(market);
          notify(
            res.queued
              ? `[${market}] Queued offline exit for ${sellTradeTarget?.symbol}`
              : `[${market}] Recorded exit for ${sellTradeTarget?.symbol}`
          );
        }}
      />

      <SettingsModal
        open={settingsOpen}
        market={market}
        marketMeta={meta}
        settings={overview?.settings || null}
        onClose={() => setSettingsOpen(false)}
        onSubmit={async (payload) => {
          const res = await api.updateSettingsOfflineAware(market, payload);
          await loadOverview(market);
          notify(
            res.queued ? `[${market}] Settings queued offline` : `[${market}] Portfolio settings saved`
          );
        }}
      />

      <SyncModal
        open={syncOpen}
        isOffline={isOffline}
        lastSyncedAt={lastSyncedAt}
        pendingCount={pendingCount}
        onClose={() => setSyncOpen(false)}
        onSyncNow={handleSyncNow}
        onConfigSaved={() => {
          setStaticMode(isStaticModeActive());
          loadOverview(market);
        }}
      />

      {toast && <div className={`toast ${toast.isError ? "error" : ""}`}>{toast.msg}</div>}
    </main>
  );
}
