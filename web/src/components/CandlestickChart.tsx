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
  earningsDate?: string;
  hideTimeframe?: boolean;
};

const TIMEFRAMES: { key: string; label: string; days: number }[] = [
  { key: "1M", label: "1ヶ月", days: 30 },
  { key: "3M", label: "3ヶ月", days: 90 },
  { key: "6M", label: "6ヶ月", days: 180 },
  { key: "1Y", label: "1年", days: 365 },
  { key: "MAX", label: "全期間", days: 99999 },
];

const COLOR_UP = "#DC2626";
const COLOR_DOWN = "#2563EB";
const COLOR_DOJI = "#6B7280";
const COLOR_GRID = "#F0F1F3";
const COLOR_TEXT = "#9CA3AF";
const COLOR_EARNINGS = "#0891B2";

// Aggregate daily bars into weekly or monthly OHLCV candles
function aggregateBars(data: PriceData[], by: "week" | "month"): PriceData[] {
  if (data.length === 0) return [];
  const buckets = new Map<string, PriceData[]>();
  for (const d of data) {
    const dt = new Date(d.date);
    let key: string;
    if (by === "month") {
      key = `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}`;
    } else {
      // ISO week: Monday of the week
      const day = dt.getDay() || 7; // Mon=1 … Sun=7
      const mon = new Date(dt);
      mon.setDate(dt.getDate() - day + 1);
      key = mon.toISOString().slice(0, 10);
    }
    if (!buckets.has(key)) buckets.set(key, []);
    buckets.get(key)!.push(d);
  }
  return Array.from(buckets.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([key, bars]) => ({
      date: bars[0].date,
      open: bars[0].open,
      high: Math.max(...bars.map(b => b.high)),
      low: Math.min(...bars.map(b => b.low)),
      close: bars[bars.length - 1].close,
      volume: bars.reduce((s, b) => s + (b.volume || 0), 0),
    }));
}

function fmtPrice(v: number): string {
  if (v >= 100000) return `${(v / 10000).toFixed(0)}万`;
  if (v >= 10000) return `${(v / 10000).toFixed(1)}万`;
  return Math.round(v).toLocaleString();
}

// Generate smart time-axis ticks at calendar boundaries
function buildTimeTicks(
  data: PriceData[],
  candles: { x: number; date: string }[],
  granularity: "day" | "week" | "month"
): { x: number; label: string }[] {
  if (candles.length < 2) return [];
  const ticks: { x: number; label: string }[] = [];
  const seen = new Set<string>();

  for (let i = 0; i < candles.length; i++) {
    const d = new Date(candles[i].date);
    const y = d.getFullYear();
    const m = d.getMonth() + 1;

    let tickKey: string;
    let label: string;

    if (granularity === "month") {
      // tick at year boundaries
      tickKey = `${y}`;
      label = `${y}年`;
    } else if (granularity === "week") {
      // tick at each month boundary
      tickKey = `${y}-${m}`;
      label = m === 1 ? `${y}年${m}月` : `${m}月`;
    } else {
      // tick at week/month boundaries for short spans
      // show roughly every 7 days
      const dayOfMonth = d.getDate();
      if (dayOfMonth <= 7) {
        tickKey = `${y}-${m}`;
        label = m === 1 ? `${y}/${m}` : `${m}月`;
      } else {
        continue;
      }
    }

    if (!seen.has(tickKey)) {
      seen.add(tickKey);
      ticks.push({ x: candles[i].x, label });
    }
  }

  // Always include first and last if not enough ticks
  if (ticks.length < 2) {
    return [
      { x: candles[0].x, label: candles[0].date.slice(5).replace("-", "/") },
      { x: candles[Math.floor(candles.length / 2)].x, label: candles[Math.floor(candles.length / 2)].date.slice(5).replace("-", "/") },
      { x: candles[candles.length - 1].x, label: candles[candles.length - 1].date.slice(5).replace("-", "/") },
    ];
  }

  return ticks;
}

export default function CandlestickChart({
  prices,
  height = 220,
  showVolume = true,
  earningsDate,
  hideTimeframe = false,
}: Props) {
  const [tfKey, setTfKey] = useState("3M");
  const tf = hideTimeframe
    ? { key: "ALL", label: "全期間", days: 99999 }
    : (TIMEFRAMES.find(t => t.key === tfKey) || TIMEFRAMES[1]);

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
      change,
      changePct,
      high: Math.max(...sliced.map(p => p.high)),
      low: Math.min(...sliced.map(p => p.low)),
    };
  }, [prices, tf.days]);

  const chartData = useMemo(() => {
    if (!prices || prices.length < 2) return null;

    const raw = prices.slice(-Math.min(prices.length, tf.days));

    // Decide aggregation based on bar count to prevent overlap
    // Target: keep rendered bars between 40 and 150 for readability
    let data: PriceData[];
    let granularity: "day" | "week" | "month";

    if (raw.length > 300) {
      data = aggregateBars(raw, "month");
      granularity = "month";
    } else if (raw.length > 120) {
      data = aggregateBars(raw, "week");
      granularity = "week";
    } else {
      data = raw;
      granularity = "day";
    }

    const padding = { top: 12, right: 48, bottom: showVolume ? 52 : 28, left: 60 };
    const chartH = height - padding.top - padding.bottom;
    const volumeH = showVolume ? 32 : 0;
    const candleH = chartH - volumeH;
    const totalW = 600;
    const chartW = totalW - padding.left - padding.right;

    const allHighs = data.map(d => d.high);
    const allLows = data.map(d => d.low);
    const maxPrice = Math.max(...allHighs);
    const minPrice = Math.min(...allLows);
    const priceRange = maxPrice - minPrice || 1;
    const pricePad = priceRange * 0.08;

    const maxVol = Math.max(...data.map(d => d.volume || 0)) || 1;

    const candleSpacing = chartW / data.length;
    // Candle width: fill most of the spacing, minimum 1.5px, max 12px
    const candleWidth = Math.max(1.5, Math.min(12, candleSpacing * 0.75));

    const scaleMin = minPrice - pricePad;
    const scaleMax = maxPrice + pricePad;
    const scaleRange = scaleMax - scaleMin;
    const yPrice = (v: number) => padding.top + candleH * (1 - (v - scaleMin) / scaleRange);
    const yVol = (v: number) => padding.top + candleH + volumeH * (1 - v / maxVol);

    // Price grid lines
    const gridLines: { y: number; label: string }[] = [];
    const rawStep = priceRange / 4;
    const magnitude = Math.pow(10, Math.floor(Math.log10(rawStep)));
    const niceStep = [1, 2, 2.5, 5, 10].find(s => s * magnitude >= rawStep)! * magnitude;
    const gridStart = Math.ceil(minPrice / niceStep) * niceStep;
    for (let price = gridStart; price <= maxPrice; price += niceStep) {
      gridLines.push({ y: yPrice(price), label: fmtPrice(price) });
    }

    const candles = data.map((d, i) => {
      const x = padding.left + candleSpacing * (i + 0.5);
      const isUp = d.close >= d.open;
      const isDoji = Math.abs(d.close - d.open) / ((d.high - d.low) || 1) < 0.1;
      const bodyTop = yPrice(Math.max(d.open, d.close));
      const bodyBottom = yPrice(Math.min(d.open, d.close));
      const bodyHeight = Math.max(1, bodyBottom - bodyTop);
      const color = isDoji ? COLOR_DOJI : isUp ? COLOR_UP : COLOR_DOWN;
      return {
        x,
        wickTop: yPrice(d.high),
        wickBottom: yPrice(d.low),
        bodyTop,
        bodyHeight,
        color,
        isUp,
        isDoji,
        isEarningsDay: earningsDate && d.date === earningsDate,
        volume: d.volume,
        volY: yVol(d.volume),
        volH: padding.top + candleH + volumeH - yVol(d.volume),
        date: d.date,
        close: d.close,
      };
    });

    const latest = data[data.length - 1];
    const latestY = yPrice(latest.close);
    const prevClose = data.length > 1 ? data[data.length - 2].close : latest.close;

    // MA25
    const ma25: { x: number; y: number }[] = [];
    for (let i = 24; i < data.length; i++) {
      const avg = data.slice(i - 24, i + 1).reduce((s, d) => s + d.close, 0) / 25;
      ma25.push({ x: padding.left + candleSpacing * (i + 0.5), y: yPrice(avg) });
    }

    const timeTicks = buildTimeTicks(data, candles, granularity);

    // Aggregation label for header
    const aggLabel = granularity === "month" ? "(月足)" : granularity === "week" ? "(週足)" : "";

    return {
      totalW, padding, candleWidth, candles, gridLines, latestY,
      latest, prevClose, ma25, candleH, volumeH, timeTicks, aggLabel,
    };
  }, [prices, height, showVolume, earningsDate, tf.days]);

  if (!chartData) {
    return (
      <div className="bg-surface rounded-lg p-4 text-center text-[11px] text-text-muted">
        株価データが不足しています
      </div>
    );
  }

  const {
    totalW, candleWidth, candles, gridLines, latestY, latest, prevClose,
    ma25, padding, candleH, volumeH, timeTicks, aggLabel,
  } = chartData;

  const latestColor = latest.close >= prevClose ? COLOR_UP : COLOR_DOWN;

  return (
    <div className="bg-bg border border-border-light rounded-lg overflow-hidden">
      <div className="px-3 py-2 border-b border-border-light">
        <div className="flex items-center justify-between gap-2 mb-1.5">
          {summary && (
            <div className="flex items-baseline gap-2 flex-wrap">
              <span className="text-base font-semibold font-mono">
                ¥{Math.round(summary.latestClose).toLocaleString()}
              </span>
              <span className={`text-xs font-mono font-medium ${summary.changePct >= 0 ? "text-positive" : "text-negative"}`}>
                {summary.changePct >= 0 ? "+" : ""}{Math.round(summary.change).toLocaleString()}円
                ({summary.changePct >= 0 ? "+" : ""}{summary.changePct.toFixed(1)}%)
              </span>
              <span className="text-[10px] text-text-muted">{tf.label}{aggLabel && <span className="ml-1 opacity-60">{aggLabel}</span>}</span>
            </div>
          )}
          {!hideTimeframe && (
            <div className="flex gap-0.5 bg-surface rounded p-0.5 shrink-0">
              {TIMEFRAMES.map(t => (
                <button
                  key={t.key}
                  onClick={() => setTfKey(t.key)}
                  className={`px-2 py-0.5 text-[10px] font-mono rounded transition-colors duration-100 ${
                    tfKey === t.key
                      ? "bg-bg text-accent shadow-sm font-semibold"
                      : "text-text-muted hover:text-text-secondary"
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
            <span className="ml-auto flex items-center gap-2.5">
              <span className="flex items-center gap-1">
                <span className="w-2 h-2 rounded-sm" style={{ background: COLOR_UP }} />陽線
              </span>
              <span className="flex items-center gap-1">
                <span className="w-2 h-2 rounded-sm" style={{ background: COLOR_DOWN }} />陰線
              </span>
              <span className="flex items-center gap-1">
                <span className="w-3 border-t border-dashed" style={{ borderColor: "#F59E0B" }} />MA25
              </span>
            </span>
          </div>
        )}
      </div>

      <svg viewBox={`0 0 ${totalW} ${height}`} className="w-full" style={{ height }}>
        {/* Price grid */}
        {gridLines.map((g, i) => (
          <g key={i}>
            <line x1={padding.left} y1={g.y} x2={totalW - padding.right} y2={g.y}
              stroke={COLOR_GRID} strokeWidth={0.5} />
            <text x={padding.left - 4} y={g.y + 3} textAnchor="end"
              fill={COLOR_TEXT} fontSize={9} fontFamily="monospace">
              {g.label}
            </text>
          </g>
        ))}

        {/* Volume separator */}
        {showVolume && (
          <line x1={padding.left} y1={padding.top + candleH}
            x2={totalW - padding.right} y2={padding.top + candleH}
            stroke={COLOR_GRID} strokeWidth={0.5} />
        )}

        {/* MA25 */}
        {ma25.length > 1 && (
          <polyline
            points={ma25.map(p => `${p.x},${p.y}`).join(" ")}
            fill="none" stroke="#F59E0B" strokeWidth={1}
            strokeDasharray="3,2" opacity={0.75}
          />
        )}

        {/* Candles */}
        {candles.map((c, i) => (
          <g key={i}>
            {c.isEarningsDay && (
              <>
                <line x1={c.x} y1={padding.top} x2={c.x}
                  y2={padding.top + candleH + volumeH}
                  stroke={COLOR_EARNINGS} strokeWidth={0.5}
                  strokeDasharray="2,2" opacity={0.5} />
                <text x={c.x} y={padding.top - 2} textAnchor="middle"
                  fill={COLOR_EARNINGS} fontSize={7} fontWeight={600}>決算</text>
              </>
            )}
            {/* Wick */}
            <line x1={c.x} y1={c.wickTop} x2={c.x} y2={c.wickBottom}
              stroke={c.color} strokeWidth={Math.max(0.5, candleWidth * 0.15)} />
            {/* Body */}
            {c.isDoji ? (
              <line x1={c.x - candleWidth / 2} y1={c.bodyTop}
                x2={c.x + candleWidth / 2} y2={c.bodyTop}
                stroke={c.color} strokeWidth={1.5} />
            ) : (
              <rect
                x={c.x - candleWidth / 2}
                y={c.bodyTop}
                width={candleWidth}
                height={c.bodyHeight}
                fill={c.isUp ? "transparent" : c.color}
                stroke={c.color}
                strokeWidth={Math.max(0.5, Math.min(1, candleWidth * 0.15))}
              />
            )}
            {/* Volume */}
            {showVolume && c.volume > 0 && (
              <rect
                x={c.x - candleWidth / 2}
                y={c.volY}
                width={candleWidth}
                height={Math.max(0.5, c.volH)}
                fill={c.color}
                opacity={0.25}
              />
            )}
          </g>
        ))}

        {/* Latest price dashed line */}
        <line x1={padding.left} y1={latestY} x2={totalW - padding.right} y2={latestY}
          stroke={latestColor} strokeWidth={0.5} strokeDasharray="4,2" opacity={0.6} />
        <text x={totalW - padding.right + 2} y={latestY + 3}
          fill={latestColor} fontSize={9} fontFamily="monospace" fontWeight={600}>
          {Math.round(latest.close).toLocaleString()}
        </text>

        {/* Smart time-axis ticks */}
        {timeTicks.map((tick, i) => (
          <g key={i}>
            <line x1={tick.x} y1={height - padding.bottom + 2}
              x2={tick.x} y2={height - padding.bottom + 5}
              stroke={COLOR_TEXT} strokeWidth={0.5} />
            <text x={tick.x} y={height - 2} textAnchor="middle"
              fill={COLOR_TEXT} fontSize={8} fontFamily="monospace">
              {tick.label}
            </text>
          </g>
        ))}
      </svg>
    </div>
  );
}
