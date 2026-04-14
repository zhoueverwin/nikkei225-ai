import { useEffect, useRef, useState } from "react";
import { createChart, ColorType, CrosshairMode, CandlestickData, HistogramData, Time } from "lightweight-charts";

type OHLCVRow = {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number | null;
};

type Timeframe = "1M" | "3M" | "6M" | "1Y";
const TIMEFRAME_DAYS: Record<Timeframe, number> = { "1M": 30, "3M": 90, "6M": 180, "1Y": 365 };

export function CandlestickChart({
  code,
  name,
  data,
}: {
  code: string;
  name: string;
  data: OHLCVRow[];
}) {
  const chartContainerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<ReturnType<typeof createChart> | null>(null);
  const [timeframe, setTimeframe] = useState<Timeframe>("3M");
  const [crosshairData, setCrosshairData] = useState<{
    price: string;
    change: string;
    changePositive: boolean;
    date: string;
  } | null>(null);

  // Filter data by timeframe
  const filteredData = (() => {
    if (!data.length) return [];
    const days = TIMEFRAME_DAYS[timeframe];
    const cutoff = new Date();
    cutoff.setDate(cutoff.getDate() - days);
    const cutoffStr = cutoff.toISOString().split("T")[0];
    return data.filter((d) => d.date >= cutoffStr);
  })();

  // Latest price info
  const latest = filteredData.length ? filteredData[filteredData.length - 1] : null;
  const prevClose = filteredData.length >= 2 ? filteredData[filteredData.length - 2].close : null;
  const priceChange = latest && prevClose ? latest.close - prevClose : 0;
  const priceChangePct = prevClose ? (priceChange / prevClose) * 100 : 0;

  useEffect(() => {
    if (!chartContainerRef.current || !filteredData.length) return;

    // Clear previous chart
    if (chartRef.current) {
      chartRef.current.remove();
      chartRef.current = null;
    }

    const container = chartContainerRef.current;

    const chart = createChart(container, {
      layout: {
        background: { type: ColorType.Solid, color: "transparent" },
        textColor: "#5a5a78",
        fontFamily: "'JetBrains Mono', monospace",
        fontSize: 10,
      },
      grid: {
        vertLines: { color: "#1e1e32" },
        horzLines: { color: "#1e1e32" },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: "#2a2a40", labelBackgroundColor: "#1a1a2e" },
        horzLine: { color: "#2a2a40", labelBackgroundColor: "#1a1a2e" },
      },
      rightPriceScale: {
        borderColor: "#2a2a40",
        scaleMargins: { top: 0.1, bottom: 0.25 },
      },
      timeScale: {
        borderColor: "#2a2a40",
        timeVisible: false,
      },
      width: container.clientWidth,
      height: container.clientHeight,
    });

    chartRef.current = chart;

    // Candlestick series
    const candleSeries = chart.addCandlestickSeries({
      upColor: "#ef4444",        // Japanese: red = up
      downColor: "#3b82f6",      // Japanese: blue = down
      borderUpColor: "#ef4444",
      borderDownColor: "#3b82f6",
      wickUpColor: "#ef4444",
      wickDownColor: "#3b82f6",
    });

    const candleData: CandlestickData<Time>[] = filteredData.map((d) => ({
      time: d.date as Time,
      open: d.open,
      high: d.high,
      low: d.low,
      close: d.close,
    }));

    candleSeries.setData(candleData);

    // Volume series
    const volumeSeries = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "volume",
    });

    chart.priceScale("volume").applyOptions({
      scaleMargins: { top: 0.8, bottom: 0 },
    });

    const volumeData: HistogramData<Time>[] = filteredData
      .filter((d) => d.volume != null)
      .map((d) => ({
        time: d.date as Time,
        value: d.volume!,
        color: d.close >= d.open ? "rgba(239, 68, 68, 0.3)" : "rgba(59, 130, 246, 0.3)",
      }));

    volumeSeries.setData(volumeData);

    // MA overlays
    const ma25Data = calcMA(filteredData, 25);
    const ma75Data = calcMA(filteredData, 75);

    if (ma25Data.length > 0) {
      const ma25Series = chart.addLineSeries({
        color: "#eab308",
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });
      ma25Series.setData(ma25Data);
    }

    if (ma75Data.length > 0) {
      const ma75Series = chart.addLineSeries({
        color: "#06b6d4",
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });
      ma75Series.setData(ma75Data);
    }

    // Crosshair move handler
    chart.subscribeCrosshairMove((param) => {
      if (!param.time || !param.seriesData) {
        setCrosshairData(null);
        return;
      }
      const candle = param.seriesData.get(candleSeries) as CandlestickData<Time> | undefined;
      if (candle) {
        const chg = candle.close - candle.open;
        const chgPct = (chg / candle.open) * 100;
        setCrosshairData({
          price: candle.close.toLocaleString("ja-JP"),
          change: `${chg >= 0 ? "+" : ""}${chg.toFixed(0)} (${chgPct >= 0 ? "+" : ""}${chgPct.toFixed(2)}%)`,
          changePositive: chg >= 0,
          date: param.time as string,
        });
      }
    });

    // Fit content
    chart.timeScale().fitContent();

    // Resize observer
    const resizeObserver = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const { width, height } = entry.contentRect;
        chart.applyOptions({ width, height });
      }
    });
    resizeObserver.observe(container);

    return () => {
      resizeObserver.disconnect();
      chart.remove();
      chartRef.current = null;
    };
  }, [filteredData]);

  return (
    <div className="flex-[3] border-r border-border p-3 flex flex-col">
      {/* Header */}
      <div className="flex items-center justify-between mb-1.5">
        <div className="flex items-center gap-3">
          <span className="text-base font-bold text-text-primary">{name}</span>
          <span className="font-mono text-xs text-text-muted">{code}.T</span>
          {latest && (
            <div className="flex items-baseline gap-2">
              <span className="text-lg font-bold font-mono text-text-primary">
                {(crosshairData?.price ?? latest.close.toLocaleString("ja-JP"))}
              </span>
              <span
                className={`text-xs font-mono font-semibold ${
                  (crosshairData?.changePositive ?? priceChange >= 0)
                    ? "text-positive"
                    : "text-negative"
                }`}
              >
                {crosshairData?.change ??
                  `${priceChange >= 0 ? "+" : ""}${priceChange.toFixed(0)} (${priceChangePct >= 0 ? "+" : ""}${priceChangePct.toFixed(2)}%)`}
              </span>
            </div>
          )}
        </div>
        <div className="flex items-center gap-1">
          {(["1M", "3M", "6M", "1Y"] as Timeframe[]).map((tf) => (
            <button
              key={tf}
              onClick={() => setTimeframe(tf)}
              className={`px-2 py-0.5 text-[10px] rounded transition-colors ${
                timeframe === tf
                  ? "bg-accent/20 text-accent font-bold"
                  : "bg-surface-hover text-text-muted hover:text-text-primary"
              }`}
            >
              {tf}
            </button>
          ))}
          <div className="w-px h-4 bg-border mx-1" />
          <div className="flex items-center gap-2 text-[9px] font-mono">
            <span className="text-neutral">━ MA25</span>
            <span className="text-info">━ MA75</span>
          </div>
        </div>
      </div>

      {/* Chart container */}
      <div ref={chartContainerRef} className="flex-1 rounded-lg overflow-hidden" />

      {/* Crosshair date */}
      {crosshairData?.date && (
        <div className="text-[10px] font-mono text-text-muted mt-1">{crosshairData.date}</div>
      )}
    </div>
  );
}

/* --- Moving Average --- */
function calcMA(data: OHLCVRow[], period: number) {
  const result: { time: Time; value: number }[] = [];
  for (let i = period - 1; i < data.length; i++) {
    let sum = 0;
    for (let j = i - period + 1; j <= i; j++) {
      sum += data[j].close;
    }
    result.push({ time: data[i].date as Time, value: sum / period });
  }
  return result;
}
