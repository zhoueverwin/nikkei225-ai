import { useMemo, useState } from "react";

type PriceData = {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};

type Props = {
  prices: PriceData[];
  height?: number;
  showVolume?: boolean;
  earningsDate?: string;           // highlight this date
  hideTimeframe?: boolean;         // suppress internal timeframe tabs when parent already filters
};

const TIMEFRAMES: { key: string; label: string; days: number }[] = [
  { key: "1M", label: "1ヶ月", days: 30 },
  { key: "3M", label: "3ヶ月", days: 90 },
  { key: "6M", label: "6ヶ月", days: 180 },
  { key: "1Y", label: "1年", days: 365 },
  { key: "MAX", label: "全期間", days: 99999 },
];

// Japanese convention: 赤=陽線 (up), 青=陰線 (down)
const COLOR_UP = "#DC2626";      // 赤 positive
const COLOR_DOWN = "#2563EB";    // 青 negative
const COLOR_DOJI = "#6B7280";    // gray for doji
const COLOR_GRID = "#F0F1F3";
const COLOR_TEXT = "#9CA3AF";
const COLOR_EARNINGS = "#0891B2"; // accent for earnings date marker

export default function CandlestickChart({ prices, height = 220, showVolume = true, earningsDate, hideTimeframe = false }: Props) {
  const [tfKey, setTfKey] = useState("3M");
  // When parent filters data (e.g. IndexDetailPage has its own period tabs),
  // bypass the internal timeframe and use all passed prices directly.
  const tf = hideTimeframe
    ? { key: "ALL", label: "全期間", days: 99999 }
    : (TIMEFRAMES.find(t => t.key === tfKey) || TIMEFRAMES[1]);

  // Compute price summary for header
  const summary = useMemo(() => {
    if (!prices || prices.length === 0) return null;
    const sliced = prices.slice(-Math.min(prices.length, tf.days));
    if (sliced.length < 2) return null;
    const first = sliced[0];
    const last = sliced[sliced.length - 1];
    const change = last.close - first.close;
    const changePct = (change / first.close) * 100;
    return {
      latestClose: last.close,
      latestDate: last.date,
      change,
      changePct,
      high: Math.max(...sliced.map(p => p.high)),
      low: Math.min(...sliced.map(p => p.low)),
    };
  }, [prices, tf.days]);

  const chartData = useMemo(() => {
    if (!prices || prices.length < 2) return null;

    const data = prices.slice(-Math.min(prices.length, tf.days));
    const padding = { top: 12, right: 44, bottom: showVolume ? 48 : 24, left: 56 };
    const chartH = height - padding.top - padding.bottom;
    const volumeH = showVolume ? 32 : 0;
    const candleH = chartH - volumeH;
    const totalW = 600; // viewBox width
    const chartW = totalW - padding.left - padding.right;

    // Price range
    const allHighs = data.map(d => d.high);
    const allLows = data.map(d => d.low);
    const maxPrice = Math.max(...allHighs);
    const minPrice = Math.min(...allLows);
    const priceRange = maxPrice - minPrice || 1;
    const pricePad = priceRange * 0.1; // 10% padding top and bottom

    // Volume range
    const maxVol = Math.max(...data.map(d => d.volume || 0)) || 1;

    // Candle width
    const candleSpacing = chartW / data.length;
    const candleWidth = Math.max(2, Math.min(8, candleSpacing * 0.7));

    // Scale functions — map price to y with padding
    const scaleMin = minPrice - pricePad;
    const scaleMax = maxPrice + pricePad;
    const scaleRange = scaleMax - scaleMin;
    const yPrice = (v: number) => padding.top + candleH * (1 - (v - scaleMin) / scaleRange);
    const yVol = (v: number) => padding.top + candleH + volumeH * (1 - v / maxVol);

    // Smart price label formatting
    function fmtPrice(v: number): string {
      if (v >= 100000) return `${(v / 10000).toFixed(0)}万`;
      if (v >= 10000) return `${(v / 10000).toFixed(1)}万`;
      return Math.round(v).toLocaleString();
    }

    // Price grid lines — use nice round intervals
    const gridLines: { y: number; label: string }[] = [];
    // Pick a nice step: 100, 200, 500, 1000, 2000, 5000, 10000, etc.
    const rawStep = priceRange / 4;
    const magnitude = Math.pow(10, Math.floor(Math.log10(rawStep)));
    const niceSteps = [1, 2, 2.5, 5, 10];
    const niceStep = niceSteps.find(s => s * magnitude >= rawStep)! * magnitude;
    const gridStart = Math.ceil(minPrice / niceStep) * niceStep;
    for (let price = gridStart; price <= maxPrice; price += niceStep) {
      gridLines.push({ y: yPrice(price), label: fmtPrice(price) });
    }

    // Candles
    const candles = data.map((d, i) => {
      const x = padding.left + candleSpacing * (i + 0.5);
      const isUp = d.close >= d.open;
      const isDoji = Math.abs(d.close - d.open) / (d.high - d.low || 1) < 0.1;

      const bodyTop = yPrice(Math.max(d.open, d.close));
      const bodyBottom = yPrice(Math.min(d.open, d.close));
      const bodyHeight = Math.max(1, bodyBottom - bodyTop);

      const color = isDoji ? COLOR_DOJI : isUp ? COLOR_UP : COLOR_DOWN;
      const isEarningsDay = earningsDate && d.date === earningsDate;

      return {
        x,
        wickTop: yPrice(d.high),
        wickBottom: yPrice(d.low),
        bodyTop,
        bodyHeight,
        color,
        isUp,
        isDoji,
        isEarningsDay,
        volume: d.volume,
        volY: yVol(d.volume),
        volH: padding.top + candleH + volumeH - yVol(d.volume),
        date: d.date,
        close: d.close,
        change: i > 0 ? ((d.close - data[i - 1].close) / data[i - 1].close * 100) : 0,
      };
    });

    // Latest price
    const latest = data[data.length - 1];
    const latestY = yPrice(latest.close);

    // Moving average (25-day)
    const ma25: { x: number; y: number }[] = [];
    for (let i = 0; i < data.length; i++) {
      if (i < 24) continue;
      const slice = data.slice(i - 24, i + 1);
      const avg = slice.reduce((sum, d) => sum + d.close, 0) / 25;
      ma25.push({ x: padding.left + candleSpacing * (i + 0.5), y: yPrice(avg) });
    }

    return {
      totalW, padding, candleWidth, candles, gridLines, latestY,
      latest, ma25, candleH, volumeH,
    };
  }, [prices, height, showVolume, earningsDate, tf.days]);

  if (!chartData) {
    return (
      <div className="bg-surface rounded-lg p-4 text-center text-[11px] text-text-muted">
        株価データが不足しています
      </div>
    );
  }

  const { totalW, candleWidth, candles, gridLines, latestY, latest, ma25, padding, candleH, volumeH } = chartData;

  return (
    <div className="bg-bg border border-border-light rounded-lg overflow-hidden">
      {/* Header: price summary + timeframe selector */}
      <div className="px-3 py-2 border-b border-border-light">
        <div className="flex items-center justify-between gap-2 mb-2">
          {summary && (
            <div className="flex items-baseline gap-2">
              <span className="text-base font-semibold font-mono">¥{Math.round(summary.latestClose).toLocaleString()}</span>
              <span className={`text-xs font-mono font-medium ${summary.changePct >= 0 ? "text-positive" : "text-negative"}`}>
                {summary.changePct >= 0 ? "+" : ""}{Math.round(summary.change).toLocaleString()}円 ({summary.changePct >= 0 ? "+" : ""}{summary.changePct.toFixed(1)}%)
              </span>
              <span className="text-[10px] text-text-muted ml-1">{tf.label}</span>
            </div>
          )}
          {/* Timeframe selector — hidden when the parent controls the period */}
          {!hideTimeframe && (
            <div className="flex gap-0.5 bg-surface rounded p-0.5">
              {TIMEFRAMES.map(t => (
                <button
                  key={t.key}
                  onClick={() => setTfKey(t.key)}
                  className={`px-2 py-0.5 text-[10px] font-mono rounded transition-colors duration-100 ${
                    tfKey === t.key ? "bg-bg text-accent shadow-sm font-semibold" : "text-text-muted hover:text-text-secondary"
                  }`}
                >
                  {t.key}
                </button>
              ))}
            </div>
          )}
        </div>
        {summary && (
          <div className="flex items-center gap-3 text-[10px] text-text-muted">
            <span>高値 <span className="font-mono text-text-secondary">¥{Math.round(summary.high).toLocaleString()}</span></span>
            <span>安値 <span className="font-mono text-text-secondary">¥{Math.round(summary.low).toLocaleString()}</span></span>
            <span className="ml-auto flex items-center gap-2">
              <span className="flex items-center gap-1">
                <span className="w-2 h-2 rounded-sm" style={{ background: COLOR_UP }} />陽線
              </span>
              <span className="flex items-center gap-1">
                <span className="w-2 h-2 rounded-sm" style={{ background: COLOR_DOWN }} />陰線
              </span>
              <span className="flex items-center gap-1">
                <span className="w-3 border-t border-dashed" style={{ borderColor: "#F59E0B" }} />25日MA
              </span>
            </span>
          </div>
        )}
      </div>

      <svg viewBox={`0 0 ${totalW} ${height}`} className="w-full" style={{ height }}>
        {/* Grid lines */}
        {gridLines.map((g, i) => (
          <g key={i}>
            <line x1={padding.left} y1={g.y} x2={totalW - padding.right} y2={g.y} stroke={COLOR_GRID} strokeWidth={0.5} />
            <text x={padding.left - 4} y={g.y + 3} textAnchor="end" fill={COLOR_TEXT} fontSize={9} fontFamily="JetBrains Mono, monospace">
              {g.label}
            </text>
          </g>
        ))}

        {/* Volume separator */}
        {showVolume && (
          <line x1={padding.left} y1={padding.top + candleH} x2={totalW - padding.right} y2={padding.top + candleH} stroke={COLOR_GRID} strokeWidth={0.5} />
        )}

        {/* 25-day moving average */}
        {ma25.length > 1 && (
          <polyline
            points={ma25.map(p => `${p.x},${p.y}`).join(" ")}
            fill="none"
            stroke="#F59E0B"
            strokeWidth={1}
            strokeDasharray="3,2"
            opacity={0.7}
          />
        )}

        {/* Candles */}
        {candles.map((c, i) => (
          <g key={i}>
            {/* Earnings date marker */}
            {c.isEarningsDay && (
              <>
                <line x1={c.x} y1={padding.top} x2={c.x} y2={padding.top + candleH + volumeH} stroke={COLOR_EARNINGS} strokeWidth={0.5} strokeDasharray="2,2" opacity={0.5} />
                <text x={c.x} y={padding.top - 2} textAnchor="middle" fill={COLOR_EARNINGS} fontSize={7} fontWeight={600}>決算</text>
              </>
            )}

            {/* Wick (high-low line) */}
            <line x1={c.x} y1={c.wickTop} x2={c.x} y2={c.wickBottom} stroke={c.color} strokeWidth={1} />

            {/* Body */}
            {c.isDoji ? (
              <line x1={c.x - candleWidth / 2} y1={c.bodyTop} x2={c.x + candleWidth / 2} y2={c.bodyTop} stroke={c.color} strokeWidth={1.5} />
            ) : (
              <rect
                x={c.x - candleWidth / 2}
                y={c.bodyTop}
                width={candleWidth}
                height={c.bodyHeight}
                fill={c.isUp ? "transparent" : c.color}
                stroke={c.color}
                strokeWidth={1}
              />
            )}

            {/* Volume bars */}
            {showVolume && c.volume > 0 && (
              <rect
                x={c.x - candleWidth / 2}
                y={c.volY}
                width={candleWidth}
                height={Math.max(0.5, c.volH)}
                fill={c.color}
                opacity={0.3}
              />
            )}
          </g>
        ))}

        {/* Latest price line */}
        <line x1={padding.left} y1={latestY} x2={totalW - padding.right} y2={latestY} stroke={latest.close >= (candles.length > 1 ? candles[candles.length - 2].close || latest.close : latest.close) ? COLOR_UP : COLOR_DOWN} strokeWidth={0.5} strokeDasharray="4,2" opacity={0.6} />
        <text x={totalW - padding.right + 2} y={latestY + 3} fill={COLOR_TEXT} fontSize={9} fontFamily="JetBrains Mono, monospace">
          {Math.round(latest.close).toLocaleString()}
        </text>

        {/* Date labels (first, mid, last) */}
        {[0, Math.floor(candles.length / 2), candles.length - 1].map(idx => {
          const c = candles[idx];
          if (!c) return null;
          const d = c.date.slice(5); // MM-DD
          return (
            <text key={idx} x={c.x} y={height - 2} textAnchor="middle" fill={COLOR_TEXT} fontSize={8} fontFamily="JetBrains Mono, monospace">
              {d}
            </text>
          );
        })}
      </svg>
    </div>
  );
}
