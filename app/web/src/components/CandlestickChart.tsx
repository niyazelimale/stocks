import { useEffect, useRef } from "react";
import { createChart, LineStyle } from "lightweight-charts";
import type { ChartBar, Trade } from "../types";

interface Props {
  bars: ChartBar[];
  timeframe: "weekly" | "daily";
  engineA: Record<string, any> | null;
  engineB: Record<string, any> | null;
  openTrade?: Trade | null;
}

export default function CandlestickChart({ bars, timeframe, engineA, engineB, openTrade }: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || bars.length === 0) return;

    const isLight = window.matchMedia("(prefers-color-scheme: light)").matches;
    const chart = createChart(el, {
      width: el.clientWidth,
      height: 430,
      layout: {
        background: { color: isLight ? "#f8fafc" : "#0e1522" },
        textColor: isLight ? "#334155" : "#a3b3cc",
      },
      grid: {
        vertLines: { color: isLight ? "#e2e8f0" : "#1c273b" },
        horzLines: { color: isLight ? "#e2e8f0" : "#1c273b" },
      },
      rightPriceScale: { borderColor: isLight ? "#cbd5e1" : "#26344a" },
      timeScale: { borderColor: isLight ? "#cbd5e1" : "#26344a" },
    });

    const candleSeries = chart.addCandlestickSeries({
      upColor: "#10b981",
      downColor: "#ef4444",
      borderUpColor: "#10b981",
      borderDownColor: "#ef4444",
      wickUpColor: "#10b981",
      wickDownColor: "#ef4444",
    });

    candleSeries.setData(
      bars.map((b) => ({
        time: b.time,
        open: b.open,
        high: b.high,
        low: b.low,
        close: b.close,
      }))
    );

    if (timeframe === "weekly") {
      const sma40Data = bars
        .filter((b) => b.sma40 !== null && b.sma40 !== undefined)
        .map((b) => ({ time: b.time, value: b.sma40 as number }));
      if (sma40Data.length > 0) {
        const s40 = chart.addLineSeries({
          color: "#60a5fa",
          lineWidth: 2,
          title: "40-WMA",
        });
        s40.setData(sma40Data);
      }
      if (engineA?.upper_ch_wick) {
        candleSeries.createPriceLine({
          price: Number(engineA.upper_ch_wick),
          color: "#f59e0b",
          lineWidth: 1,
          lineStyle: LineStyle.Dashed,
          title: "Upper Ch (Wick)",
        });
      }
      if (engineA?.upper_ch_body && engineA.upper_ch_body !== engineA.upper_ch_wick) {
        candleSeries.createPriceLine({
          price: Number(engineA.upper_ch_body),
          color: "#fbbf24",
          lineWidth: 1,
          lineStyle: LineStyle.Dotted,
          title: "Upper Ch (Body)",
        });
      }
      if (engineA?.dt_neckline) {
        candleSeries.createPriceLine({
          price: Number(engineA.dt_neckline),
          color: "#ef4444",
          lineWidth: 2,
          lineStyle: LineStyle.Dashed,
          title: "DT Neckline (UNSAFE)",
        });
      }
      if (engineA?.atr_sl) {
        candleSeries.createPriceLine({
          price: Number(engineA.atr_sl),
          color: "#f87171",
          lineWidth: 1,
          lineStyle: LineStyle.Solid,
          title: "A: ATR SL",
        });
      }
      if (engineA?.be_trigger) {
        candleSeries.createPriceLine({
          price: Number(engineA.be_trigger),
          color: "#34d399",
          lineWidth: 1,
          lineStyle: LineStyle.Dotted,
          title: "A: BE (+10%)",
        });
      }
    } else {
      const sma20Data = bars
        .filter((b) => b.sma20 !== null && b.sma20 !== undefined)
        .map((b) => ({ time: b.time, value: b.sma20 as number }));
      if (sma20Data.length > 0) {
        chart.addLineSeries({ color: "#fbbf24", lineWidth: 1, title: "20-DMA" }).setData(sma20Data);
      }
      const sma200Data = bars
        .filter((b) => b.sma200 !== null && b.sma200 !== undefined)
        .map((b) => ({ time: b.time, value: b.sma200 as number }));
      if (sma200Data.length > 0) {
        chart.addLineSeries({ color: "#60a5fa", lineWidth: 2, title: "200-DMA" }).setData(sma200Data);
      }
      if (engineB?.stop_loss) {
        candleSeries.createPriceLine({
          price: Number(engineB.stop_loss),
          color: "#f87171",
          lineWidth: 1,
          lineStyle: LineStyle.Solid,
          title: "B: 2x ATR SL",
        });
      }
      if (engineB?.target_1_mean) {
        candleSeries.createPriceLine({
          price: Number(engineB.target_1_mean),
          color: "#34d399",
          lineWidth: 1,
          lineStyle: LineStyle.Dashed,
          title: "B: T1 (20D/+8%)",
        });
      }
    }

    if (openTrade) {
      candleSeries.createPriceLine({
        price: Number(openTrade.entry_price),
        color: "#a78bfa",
        lineWidth: 2,
        lineStyle: LineStyle.Solid,
        title: `My Entry (${openTrade.qty})`,
      });
      if (openTrade.current_sl) {
        candleSeries.createPriceLine({
          price: Number(openTrade.current_sl),
          color: "#fb7185",
          lineWidth: 2,
          lineStyle: LineStyle.Dotted,
          title: "My Active SL",
        });
      }
    }

    chart.timeScale().fitContent();

    const ro = new ResizeObserver(() => {
      if (el.clientWidth > 0) {
        chart.applyOptions({ width: el.clientWidth });
      }
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      chart.remove();
    };
  }, [bars, timeframe, engineA, engineB, openTrade]);

  return <div ref={containerRef} className="chart-box" />;
}
