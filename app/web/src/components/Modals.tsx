import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import {
  exportLocalPortfolioJson,
  getSyncConfig,
  importLocalPortfolioJson,
  IS_STATIC_BUILD,
  isStaticModeActive,
  setSyncConfig,
} from "../offlineStore";
import type { MarketId, MarketMeta, Settings, SyncInfoResponse, Trade } from "../types";

function attachBackdropDismissFallback(dialog: HTMLDialogElement | null) {
  if (!dialog) return () => {};
  if ("closedBy" in HTMLDialogElement.prototype) return () => {};
  let pressedOutside = false;
  const outside = (e: PointerEvent) => {
    const r = dialog.getBoundingClientRect();
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  };
  const onDown = (e: PointerEvent) => {
    pressedOutside = outside(e);
  };
  const onUp = (e: PointerEvent) => {
    if (pressedOutside && outside(e)) dialog.close();
  };
  dialog.addEventListener("pointerdown", onDown);
  dialog.addEventListener("pointerup", onUp);
  return () => {
    dialog.removeEventListener("pointerdown", onDown);
    dialog.removeEventListener("pointerup", onUp);
  };
}

export interface BuyModalPrefill {
  symbol?: string;
  engine?: "A" | "B" | "MANUAL";
  entry_price?: number;
  qty?: number;
  initial_sl?: number | null;
  be_trigger?: number | null;
  notes?: string;
}

export function BuyModal({
  open,
  market,
  marketMeta,
  prefill,
  onClose,
  onSubmit,
}: {
  open: boolean;
  market: MarketId;
  marketMeta?: MarketMeta | null;
  prefill: BuyModalPrefill | null;
  onClose: () => void;
  onSubmit: (payload: {
    market: MarketId;
    symbol: string;
    engine: "A" | "B" | "MANUAL";
    entry_date: string;
    entry_price: number;
    qty: number;
    initial_sl?: number | null;
    be_trigger?: number | null;
    notes?: string;
  }) => Promise<void>;
}) {
  const symPrefix = marketMeta?.currency_symbol || (market === "NASDAQ" ? "$" : "₹");
  const ref = useRef<HTMLDialogElement | null>(null);
  const [symbol, setSymbol] = useState("");
  const [engine, setEngine] = useState<"A" | "B" | "MANUAL">("A");
  const [entryDate, setEntryDate] = useState(new Date().toISOString().slice(0, 10));
  const [entryPrice, setEntryPrice] = useState("");
  const [qty, setQty] = useState("1");
  const [sl, setSl] = useState("");
  const [be, setBe] = useState("");
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open) {
      setSymbol(prefill?.symbol || "");
      setEngine(prefill?.engine || "A");
      setEntryDate(new Date().toISOString().slice(0, 10));
      setEntryPrice(prefill?.entry_price ? String(prefill.entry_price) : "");
      setQty(prefill?.qty && prefill.qty > 0 ? String(prefill.qty) : "1");
      setSl(prefill?.initial_sl ? String(prefill.initial_sl) : "");
      setBe(prefill?.be_trigger ? String(prefill.be_trigger) : "");
      setNotes(prefill?.notes || "");
      if (!d.open) d.showModal();
    } else if (d.open) {
      d.close();
    }
    return attachBackdropDismissFallback(d);
  }, [open, prefill]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await onSubmit({
        market,
        symbol: symbol.trim().toUpperCase(),
        engine,
        entry_date: entryDate,
        entry_price: Number(entryPrice),
        qty: Number(qty),
        initial_sl: sl ? Number(sl) : null,
        be_trigger: be ? Number(be) : null,
        notes,
      });
      onClose();
    } finally {
      setBusy(false);
    }
  };

  return (
    <dialog
      ref={ref}
      aria-labelledby="buy-dialog-title"
      {...({ closedby: "any" } as Record<string, string>)}
      onClose={() => {
        if (ref.current) ref.current.returnValue = "";
        onClose();
      }}
    >
      <h1 id="buy-dialog-title">Log {market} Buy Position</h1>
      <form className="form-grid" onSubmit={handleSubmit}>
        <div className="form-row-2">
          <div className="field">
            <label htmlFor="buy-sym">{market} Symbol</label>
            <input
              id="buy-sym"
              autoFocus
              required
              value={symbol}
              onChange={(e) => setSymbol(e.target.value.toUpperCase())}
              placeholder={market === "NASDAQ" ? "NVDA" : "RELIANCE"}
            />
          </div>
          <div className="field">
            <label htmlFor="buy-eng">Engine</label>
            <select
              id="buy-eng"
              value={engine}
              onChange={(e) => setEngine(e.target.value as "A" | "B" | "MANUAL")}
            >
              <option value="A">Engine A (stocksntrends)</option>
              <option value="B">Engine B (F7 Dip)</option>
              <option value="MANUAL">Manual / Discretionary</option>
            </select>
          </div>
        </div>
        <div className="form-row-2">
          <div className="field">
            <label htmlFor="buy-date">Entry Date</label>
            <input id="buy-date" type="date" required value={entryDate} onChange={(e) => setEntryDate(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="buy-qty">Quantity</label>
            <input id="buy-qty" type="number" min="1" step="1" required value={qty} onChange={(e) => setQty(e.target.value)} />
          </div>
        </div>
        <div className="form-row-2">
          <div className="field">
            <label htmlFor="buy-px">Entry Price ({symPrefix})</label>
            <input
              id="buy-px"
              type="number"
              min="0.01"
              step="0.01"
              required
              value={entryPrice}
              onChange={(e) => setEntryPrice(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="buy-sl">Initial SL (optional)</label>
            <input
              id="buy-sl"
              type="number"
              min="0.01"
              step="0.01"
              placeholder="Auto 2x ATR"
              value={sl}
              onChange={(e) => setSl(e.target.value)}
            />
          </div>
        </div>
        <div className="field">
          <label htmlFor="buy-be">Breakeven Trigger (optional)</label>
          <input
            id="buy-be"
            type="number"
            min="0.01"
            step="0.01"
            placeholder="Auto +10% (A) / +6% (B)"
            value={be}
            onChange={(e) => setBe(e.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="buy-notes">Notes</label>
          <input id="buy-notes" value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Sector, conviction, GTT ref..." />
        </div>
        <div className="dialog-actions">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {busy ? "Saving..." : "Save Buy"}
          </button>
        </div>
      </form>
    </dialog>
  );
}

export function SellModal({
  trade,
  currencySymbol = "₹",
  onClose,
  onSubmit,
}: {
  trade: Trade | null;
  currencySymbol?: string;
  onClose: () => void;
  onSubmit: (
    id: number,
    payload: { exit_price: number; exit_date: string; sell_qty: number; exit_reason: string; notes?: string }
  ) => Promise<void>;
}) {
  const ref = useRef<HTMLDialogElement | null>(null);
  const [exitPrice, setExitPrice] = useState("");
  const [exitDate, setExitDate] = useState(new Date().toISOString().slice(0, 10));
  const [sellQty, setSellQty] = useState("");
  const [reason, setReason] = useState("TRAIL_STOP");
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (trade) {
      setExitPrice(String(trade.latest_close ?? trade.entry_price));
      setExitDate(new Date().toISOString().slice(0, 10));
      setSellQty(String(trade.qty));
      setReason("TRAIL_STOP");
      setNotes(trade.notes || "");
      if (!d.open) d.showModal();
    } else if (d.open) {
      d.close();
    }
    return attachBackdropDismissFallback(d);
  }, [trade]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!trade) return;
    setBusy(true);
    try {
      await onSubmit(trade.id, {
        exit_price: Number(exitPrice),
        exit_date: exitDate,
        sell_qty: Number(sellQty),
        exit_reason: reason,
        notes,
      });
      onClose();
    } finally {
      setBusy(false);
    }
  };

  return (
    <dialog
      ref={ref}
      aria-labelledby="sell-dialog-title"
      {...({ closedby: "any" } as Record<string, string>)}
      onClose={() => {
        if (ref.current) ref.current.returnValue = "";
        onClose();
      }}
    >
      <h1 id="sell-dialog-title">Record Sell / Exit — {trade?.symbol}</h1>
      <form className="form-grid" onSubmit={handleSubmit}>
        <div className="form-row-2">
          <div className="field">
            <label htmlFor="sell-px">Exit Price ({currencySymbol})</label>
            <input
              id="sell-px"
              autoFocus
              type="number"
              min="0.01"
              step="0.01"
              required
              value={exitPrice}
              onChange={(e) => setExitPrice(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="sell-qty">Sell Qty (max {trade?.qty})</label>
            <input
              id="sell-qty"
              type="number"
              min="1"
              max={trade?.qty || 1}
              step="1"
              required
              value={sellQty}
              onChange={(e) => setSellQty(e.target.value)}
            />
          </div>
        </div>
        <div className="form-row-2">
          <div className="field">
            <label htmlFor="sell-date">Exit Date</label>
            <input id="sell-date" type="date" required value={exitDate} onChange={(e) => setExitDate(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="sell-reason">Exit Reason</label>
            <select id="sell-reason" value={reason} onChange={(e) => setReason(e.target.value)}>
              <option value="TRAIL_STOP">Trailing Stop</option>
              <option value="STOP_LOSS">Initial Stop-Loss</option>
              <option value="TARGET_HIT">Target Hit</option>
              <option value="TIME_STOP">Time Stop</option>
              <option value="MANUAL_EXIT">Manual Exit</option>
            </select>
          </div>
        </div>
        <div className="field">
          <label htmlFor="sell-notes">Notes</label>
          <input id="sell-notes" value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
        <div className="dialog-actions">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {busy ? "Saving..." : "Confirm Sell"}
          </button>
        </div>
      </form>
    </dialog>
  );
}

export function SettingsModal({
  open,
  market,
  marketMeta,
  settings,
  onClose,
  onSubmit,
}: {
  open: boolean;
  market: MarketId;
  marketMeta?: MarketMeta | null;
  settings: Settings | null;
  onClose: () => void;
  onSubmit: (payload: Partial<Settings>) => Promise<void>;
}) {
  const symPrefix = marketMeta?.currency_symbol || (market === "NASDAQ" ? "$" : "₹");
  const cashEtf = marketMeta?.cash_etf || (market === "NASDAQ" ? "SGOV" : "LIQUIDBEES");
  const ref = useRef<HTMLDialogElement | null>(null);
  const [capital, setCapital] = useState(market === "NASDAQ" ? "10000" : "500000");
  const [maxSlots, setMaxSlots] = useState("5");
  const [riskA, setRiskA] = useState("1.5");
  const [riskB, setRiskB] = useState("1.0");
  const [cashApr, setCashApr] = useState("6.0");
  const [vixThreshold, setVixThreshold] = useState(market === "NASDAQ" ? "32" : "25");
  const [calInterval, setCalInterval] = useState("90");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && settings) {
      setCapital(String(settings.capital ?? settings.capital_inr));
      setMaxSlots(String(settings.max_slots));
      setRiskA(String(settings.risk_pct_a));
      setRiskB(String(settings.risk_pct_b));
      setCashApr(String(settings.cash_apr_pct));
      setVixThreshold(String(settings.vix_panic_threshold ?? marketMeta?.vix_panic_threshold ?? (market === "NASDAQ" ? 32 : 25)));
      setCalInterval(String(settings.calibration_interval_days ?? 90));
      if (!d.open) d.showModal();
    } else if (d.open) {
      d.close();
    }
    return attachBackdropDismissFallback(d);
  }, [open, settings, market, marketMeta]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await onSubmit({
        capital: Number(capital),
        capital_inr: Number(capital),
        max_slots: Number(maxSlots),
        risk_pct_a: Number(riskA),
        risk_pct_b: Number(riskB),
        cash_apr_pct: Number(cashApr),
        vix_panic_threshold: Number(vixThreshold),
        calibration_interval_days: Number(calInterval),
      });
      onClose();
    } finally {
      setBusy(false);
    }
  };

  return (
    <dialog
      ref={ref}
      aria-labelledby="settings-dialog-title"
      {...({ closedby: "any" } as Record<string, string>)}
      onClose={() => {
        if (ref.current) ref.current.returnValue = "";
        onClose();
      }}
    >
      <h1 id="settings-dialog-title">{market} Portfolio Settings</h1>
      <form className="form-grid" onSubmit={handleSubmit}>
        <div className="form-row-2">
          <div className="field">
            <label htmlFor="set-cap">Total Capital ({symPrefix})</label>
            <input id="set-cap" autoFocus type="number" min="500" step="100" required value={capital} onChange={(e) => setCapital(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="set-slots">Max Concurrent Slots</label>
            <input id="set-slots" type="number" min="1" max="20" step="1" required value={maxSlots} onChange={(e) => setMaxSlots(e.target.value)} />
          </div>
        </div>
        <div className="form-row-2">
          <div className="field">
            <label htmlFor="set-ra">Engine A Risk % / Trade</label>
            <input id="set-ra" type="number" min="0.25" max="5" step="0.25" required value={riskA} onChange={(e) => setRiskA(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="set-rb">Engine B Risk % / Trade</label>
            <input id="set-rb" type="number" min="0.25" max="5" step="0.25" required value={riskB} onChange={(e) => setRiskB(e.target.value)} />
          </div>
        </div>
        <div className="field">
          <label htmlFor="set-apr">{cashEtf} Idle Cash APR (%)</label>
          <input id="set-apr" type="number" min="0" max="12" step="0.1" required value={cashApr} onChange={(e) => setCashApr(e.target.value)} />
        </div>
        <div className="form-row-2">
          <div className="field">
            <label htmlFor="set-vix">{marketMeta?.vix_label || "VIX"} Panic Threshold</label>
            <input
              id="set-vix"
              type="number"
              min="10"
              max="60"
              step="0.5"
              required
              value={vixThreshold}
              onChange={(e) => setVixThreshold(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="set-cal-int">Calibration Reminder</label>
            <select id="set-cal-int" value={calInterval} onChange={(e) => setCalInterval(e.target.value)}>
              <option value="30">30 days (Monthly)</option>
              <option value="60">60 days</option>
              <option value="90">90 days (Quarterly · Rec.)</option>
              <option value="180">180 days (Semi-Annual)</option>
            </select>
          </div>
        </div>
        <div className="dialog-actions">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {busy ? "Saving..." : "Save Settings"}
          </button>
        </div>
      </form>
    </dialog>
  );
}

export function SyncModal({
  open,
  isOffline,
  lastSyncedAt,
  pendingCount,
  onClose,
  onSyncNow,
  onConfigSaved,
}: {
  open: boolean;
  isOffline: boolean;
  lastSyncedAt: string | null;
  pendingCount: number;
  onClose: () => void;
  onSyncNow: () => Promise<void>;
  onConfigSaved: () => void;
}) {
  const ref = useRef<HTMLDialogElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [serverUrl, setServerUrl] = useState("");
  const [pin, setPin] = useState("");
  const [macPin, setMacPin] = useState("");
  const [syncInfo, setSyncInfo] = useState<SyncInfoResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [pinBusy, setPinBusy] = useState(false);
  const [msg, setMsg] = useState("");

  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open) {
      const cfg = getSyncConfig();
      setServerUrl(cfg.serverUrl);
      setPin(cfg.pin);
      setMsg("");
      if (!isStaticModeActive()) {
        api
          .syncInfo()
          .then((info) => {
            setSyncInfo(info);
            setMacPin(info.sync_pin);
          })
          .catch(() => {
            setSyncInfo(null);
          });
      } else {
        setSyncInfo(null);
      }
      if (!d.open) d.showModal();
    } else if (d.open) {
      d.close();
    }
    return attachBackdropDismissFallback(d);
  }, [open]);

  const handleSave = (e: React.FormEvent) => {
    e.preventDefault();
    setSyncConfig({ serverUrl, pin });
    onConfigSaved();
    setMsg("Connection settings saved.");
  };

  const handleSync = async () => {
    setSyncConfig({ serverUrl, pin });
    setBusy(true);
    setMsg("");
    try {
      await onSyncNow();
      setMsg("Sync complete.");
      api
        .syncInfo()
        .then((info) => {
          setSyncInfo(info);
          setMacPin(info.sync_pin);
        })
        .catch(() => {});
    } catch (err: any) {
      setMsg(err?.message || "Sync failed — check URL, PIN, and Wi-Fi/Tailscale.");
    } finally {
      setBusy(false);
    }
  };

  const handleUpdateMacPin = async () => {
    if (!macPin.trim()) return;
    setPinBusy(true);
    try {
      const res = await api.updateSyncPin(macPin.trim());
      setMacPin(res.sync_pin);
      if (syncInfo) setSyncInfo({ ...syncInfo, sync_pin: res.sync_pin });
      setMsg("Mac Sync PIN updated.");
    } catch (err: any) {
      setMsg(err?.message || "Failed to update Mac PIN.");
    } finally {
      setPinBusy(false);
    }
  };

  const copyText = (val: string, label: string) => {
    navigator.clipboard?.writeText(val).then(
      () => setMsg(`Copied ${label}.`),
      () => setMsg(`Copy failed — select manually: ${val}`)
    );
  };

  const handleExportLocal = async () => {
    try {
      const json = await exportLocalPortfolioJson();
      const blob = new Blob([json], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `dualmarket-portfolio-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      setMsg("Exported browser-local portfolio backup.");
    } catch (err: any) {
      setMsg(err?.message || "Failed to export backup.");
    }
  };

  const handleImportLocal = async (file: File | null) => {
    if (!file) return;
    try {
      const text = await file.text();
      await importLocalPortfolioJson(text);
      onConfigSaved();
      setMsg("Imported browser-local portfolio backup.");
    } catch (err: any) {
      setMsg(err?.message || "Invalid backup JSON file.");
    }
  };

  return (
    <dialog
      ref={ref}
      aria-labelledby="sync-dialog-title"
      {...({ closedby: "any" } as Record<string, string>)}
      onClose={() => {
        if (ref.current) ref.current.returnValue = "";
        onClose();
      }}
    >
      <h1 id="sync-dialog-title">{IS_STATIC_BUILD ? "Local Portfolio Backup & Server Sync" : "Offline Cache & Mac Sync"}</h1>
      <div className="sync-status-grid">
        <div className="sync-stat">
          <span className="muted">Mode</span>
          <strong className={isOffline ? "neg" : "pos"}>
            {isStaticModeActive() ? "Static (GitHub Pages)" : isOffline ? "Offline (cached)" : "Online"}
          </strong>
        </div>
        <div className="sync-stat">
          <span className="muted">Pending Queue</span>
          <strong className={pendingCount > 0 ? "pos" : ""}>{pendingCount} op(s)</strong>
        </div>
        <div className="sync-stat" style={{ gridColumn: "1 / -1" }}>
          <span className="muted">Snapshot / Last Synced</span>
          <strong>{lastSyncedAt ? lastSyncedAt.replace("T", " ").slice(0, 19) : "Not synced yet"}</strong>
        </div>
      </div>

      {IS_STATIC_BUILD && (
        <div className="sync-info-box">
          <div style={{ fontWeight: 600, marginBottom: "0.25rem" }}>Browser-Local Portfolio Backup</div>
          <p className="muted" style={{ margin: "0 0 0.55rem", fontSize: "0.78rem", lineHeight: 1.4 }}>
            Trades and settings logged on the static site are saved only in this browser&apos;s IndexedDB (never sent to
            GitHub). Export a JSON backup to move them between devices.
          </p>
          <div className="toolbar">
            <button type="button" className="btn btn-sm btn-primary" onClick={handleExportLocal}>
              Export JSON
            </button>
            <button type="button" className="btn btn-sm" onClick={() => fileInputRef.current?.click()}>
              Import JSON
            </button>
            <input
              ref={fileInputRef}
              type="file"
              accept="application/json"
              style={{ display: "none" }}
              onChange={(e) => {
                const f = e.target.files?.[0] || null;
                void handleImportLocal(f);
                e.currentTarget.value = "";
              }}
            />
          </div>
        </div>
      )}

      <form className="form-grid" onSubmit={handleSave} style={{ marginTop: "0.75rem" }}>
        <div className="field">
          <label htmlFor="sync-url">Mac Server URL (leave blank on Mac browser)</label>
          <input
            id="sync-url"
            value={serverUrl}
            onChange={(e) => setServerUrl(e.target.value)}
            placeholder="http://192.168.1.5:8787 or Tailscale IP"
          />
        </div>
        <div className="field">
          <label htmlFor="sync-pin">Sync PIN (required from phone)</label>
          <input
            id="sync-pin"
            value={pin}
            onChange={(e) => setPin(e.target.value)}
            placeholder="6-digit PIN shown by ./run.sh --lan"
          />
        </div>
        <div className="toolbar" style={{ justifyContent: "space-between" }}>
          <button type="submit" className="btn">
            Save Connection
          </button>
          <button type="button" className="btn btn-primary" disabled={busy} onClick={handleSync}>
            {busy ? "Syncing..." : "Sync with Mac Now"}
          </button>
        </div>
      </form>

      {syncInfo && (
        <div className="sync-info-box">
          <div className="muted" style={{ fontSize: "0.76rem", marginBottom: "0.45rem" }}>
            Run <code>./run.sh --lan</code> on your Mac, then enter on your Android app:
          </div>
          {syncInfo.lan_url && (
            <div className="sync-info-row">
              <span>
                Wi-Fi LAN: <code>{syncInfo.lan_url}</code>
              </span>
              <button type="button" className="btn btn-sm" onClick={() => copyText(syncInfo.lan_url!, "LAN URL")}>
                Copy
              </button>
            </div>
          )}
          {syncInfo.tailscale_url && (
            <div className="sync-info-row">
              <span>
                Tailscale: <code>{syncInfo.tailscale_url}</code>
              </span>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => copyText(syncInfo.tailscale_url!, "Tailscale URL")}
              >
                Copy
              </button>
            </div>
          )}
          <div className="sync-info-row" style={{ marginTop: "0.4rem" }}>
            <input
              aria-label="Mac Sync PIN"
              style={{ flex: 1, minWidth: 0 }}
              value={macPin}
              onChange={(e) => setMacPin(e.target.value)}
            />
            <button type="button" className="btn btn-sm" onClick={() => copyText(macPin, "PIN")}>
              Copy
            </button>
            <button type="button" className="btn btn-sm" disabled={pinBusy} onClick={handleUpdateMacPin}>
              {pinBusy ? "..." : "Set PIN"}
            </button>
          </div>
        </div>
      )}

      {msg && (
        <p className="muted" style={{ margin: "0.65rem 0 0", fontSize: "0.82rem" }}>
          {msg}
        </p>
      )}

      <p className="muted" style={{ margin: "0.75rem 0 0", fontSize: "0.76rem", lineHeight: 1.4 }}>
        For offline standalone PWA install on Android Chrome / Samsung Internet, serve over HTTPS via Tailscale Serve (
        <code>tailscale serve --bg 8787</code>) and tap <strong>Install App</strong> / <strong>Add to Home screen</strong>.
      </p>

      <div className="dialog-actions">
        <button type="button" className="btn" onClick={onClose}>
          Close
        </button>
      </div>
    </dialog>
  );
}
