type FormatMode = "yen" | "num" | "ratio" | "yen_compact";

export type ChartSeries = {
  label: string;
  values: (number | null)[];
  color: string;
};

export type MetricChartCardProps = {
  title: string;
  subtitle?: string;
  unit?: string;                // e.g. "百万円", "円", "%"
  periods: string[];
  series: ChartSeries[];        // one or more bar series
  lineSeries?: ChartSeries;     // optional overlay line (same axis)
  lineRightAxis?: ChartSeries;  // optional line on right axis (e.g. margin %)
  type?: "bar" | "line" | "area";
  format: FormatMode;
  headline?: "last" | "sum";    // which value to show in the header (default: last of first series)
  emphasize?: boolean;          // visual accent for key metrics
};

const COL = {
  text: "#1F2937",
  muted: "#6B7280",
  mutedLight: "#9CA3AF",
  grid: "#F0F1F3",
  axis: "#E5E7EB",
  positive: "#CC2222",
  negative: "#1A55C8",
  neutral: "#64748B",
};

function fmtCompactYen(v: number | null): string {
  if (v == null) return "-";
  const abs = Math.abs(v);
  const sign = v < 0 ? "-" : "";
  if (abs >= 1_000_000_000_000) return `${sign}${(abs / 1_000_000_000_000).toFixed(2)}兆`;
  if (abs >= 100_000_000) return `${sign}${Math.round(abs / 100_000_000).toLocaleString()}億`;
  if (abs >= 1_000_000) return `${sign}${Math.round(abs / 1_000_000).toLocaleString()}百万`;
  return `${sign}${abs.toLocaleString()}`;
}
function fmtAxisYen(v: number): string {
  const abs = Math.abs(v);
  const sign = v < 0 ? "-" : "";
  if (abs >= 1_000_000_000_000) return `${sign}${(abs / 1_000_000_000_000).toFixed(1)}兆`;
  if (abs >= 100_000_000) return `${sign}${Math.round(abs / 100_000_000).toLocaleString()}億`;
  if (abs >= 1_000_000) return `${sign}${Math.round(abs / 1_000_000).toLocaleString()}M`;
  if (abs >= 1000) return `${sign}${(abs / 1000).toFixed(0)}K`;
  return v.toFixed(0);
}
function fmtNum(v: number | null): string {
  if (v == null) return "-";
  return Math.abs(v) >= 10000 ? Math.round(v).toLocaleString() : v.toFixed(1);
}
function fmtRatio(v: number | null): string {
  return v == null ? "-" : v.toFixed(1) + "%";
}
function fmtValue(v: number | null, mode: FormatMode): string {
  if (mode === "yen" || mode === "yen_compact") return fmtCompactYen(v);
  if (mode === "ratio") return fmtRatio(v);
  return fmtNum(v);
}
function fmtAxis(v: number, mode: FormatMode): string {
  if (mode === "yen" || mode === "yen_compact") return fmtAxisYen(v);
  if (mode === "ratio") return v.toFixed(0) + "%";
  return v >= 1000 ? `${(v / 1000).toFixed(0)}K` : v.toFixed(0);
}

function shortPeriod(p: string): string {
  const m = p.match(/(\d{4})年(\d+)月期\s*(.*)/);
  if (m) return `${m[1].slice(2)}/${m[2]} ${m[3]}`.trim();
  return p.length > 6 ? p.slice(0, 6) : p;
}

function yoyChange(values: (number | null)[]): { pct: number | null; color: string } {
  const nn = values.filter((v): v is number => v != null);
  if (nn.length < 2) return { pct: null, color: COL.neutral };
  const cur = nn[nn.length - 1];
  const prev = nn[nn.length - 2];
  if (prev === 0 || !isFinite(cur / prev)) return { pct: null, color: COL.neutral };
  const pct = ((cur - prev) / Math.abs(prev)) * 100;
  const color = pct > 0 ? COL.positive : pct < 0 ? COL.negative : COL.neutral;
  return { pct, color };
}

export default function MetricChartCard(props: MetricChartCardProps) {
  const {
    title, subtitle, unit, periods, series, lineSeries, lineRightAxis,
    type = "bar", format, emphasize,
  } = props;

  // Compute chart dimensions
  const W = 320;
  const H = 170;
  const pad = { top: 22, right: lineRightAxis ? 44 : 14, bottom: 30, left: 48 };
  const cw = W - pad.left - pad.right;
  const ch = H - pad.top - pad.bottom;

  // Gather all values (bars + shared-axis line)
  const barVals = series.flatMap(s => s.values).filter((v): v is number => v != null);
  const lineVals = (lineSeries?.values || []).filter((v): v is number => v != null);
  const allAxisVals = [...barVals, ...lineVals];
  if (allAxisVals.length === 0) {
    return (
      <div className={`bg-surface border ${emphasize ? "border-border" : "border-border-light"} rounded p-3`}>
        <div className="text-[11px] font-medium text-text-secondary mb-1">{title}</div>
        <div className="h-[120px] flex items-center justify-center text-[10px] text-text-muted">データなし</div>
      </div>
    );
  }
  const vMax = Math.max(0, ...allAxisVals);
  const vMin = Math.min(0, ...allAxisVals);
  const range = vMax - vMin || Math.abs(vMax) || 1;

  // Right axis for ratio overlay
  const rightVals = (lineRightAxis?.values || []).filter((v): v is number => v != null);
  const rMax = rightVals.length ? Math.max(...rightVals) : 0;
  const rMin = rightVals.length ? Math.min(0, ...rightVals) : 0;
  const rRange = (rMax - rMin) || 1;
  const rPad = rRange * 0.15;

  const n = periods.length;
  const groupW = cw / n;
  const yBar = (v: number) => pad.top + ch * (1 - (v - vMin) / range);
  const yLine = yBar;
  const yRight = (v: number) => pad.top + ch * (1 - (v - rMin + rPad) / (rRange + rPad * 2));
  const zero = yBar(0);

  // Bar width per series
  const barsPerGroup = series.length;
  const barW = Math.min((groupW * 0.72) / barsPerGroup, 32);
  const barGap = 2;

  // Grid lines
  const gridCount = 3;
  const gridStep = range / gridCount;

  // Latest value + YoY (uses first series)
  const firstSeries = series[0];
  const firstVals = firstSeries.values;
  const { pct, color: yoyColor } = yoyChange(firstVals);
  const latest = firstVals.filter((v): v is number => v != null).slice(-1)[0];

  return (
    <div className={`bg-surface border ${emphasize ? "border-[#1A1A1A]/20" : "border-border-light"} rounded p-3`}>
      {/* Header: title + latest value + YoY badge */}
      <div className="flex items-start justify-between mb-1 gap-2">
        <div className="min-w-0">
          <div className={`text-[11px] ${emphasize ? "font-semibold text-text-primary" : "font-medium text-text-secondary"}`}>
            {title}
          </div>
          {subtitle && <div className="text-[9px] text-text-muted mt-0.5">{subtitle}</div>}
        </div>
        <div className="text-right flex-shrink-0">
          <div className={`font-mono text-[15px] leading-none ${emphasize ? "font-bold text-text-primary" : "font-semibold text-text-primary"}`}>
            {latest == null ? "-" : fmtValue(latest, format)}
            {unit && <span className="text-[9px] text-text-muted ml-0.5">{unit}</span>}
          </div>
          {pct != null && (
            <div className="text-[10px] font-mono font-semibold mt-0.5" style={{ color: yoyColor }}>
              YoY {pct > 0 ? "+" : ""}{pct.toFixed(1)}%
            </div>
          )}
        </div>
      </div>

      {/* Legend for multi-series */}
      {series.length > 1 && (
        <div className="flex gap-2 mb-1 text-[8.5px]">
          {series.map(s => (
            <span key={s.label} className="flex items-center gap-1">
              <span className="w-2 h-2 rounded-sm" style={{ background: s.color }} />
              <span className="text-text-muted">{s.label}</span>
            </span>
          ))}
          {lineRightAxis && (
            <span className="flex items-center gap-1">
              <span className="w-2 h-2 rounded-full" style={{ background: lineRightAxis.color }} />
              <span className="text-text-muted">{lineRightAxis.label}</span>
            </span>
          )}
        </div>
      )}

      {/* SVG chart */}
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" style={{ maxHeight: H }}>
        {/* Grid */}
        {Array.from({ length: gridCount + 1 }, (_, i) => {
          const val = vMin + gridStep * i;
          const y = yBar(val);
          return (
            <g key={i}>
              <line x1={pad.left} y1={y} x2={W - pad.right} y2={y} stroke={COL.grid} strokeWidth={0.5} strokeDasharray={i === 0 || i === gridCount ? "" : "2 2"} />
              <text x={pad.left - 4} y={y + 3} textAnchor="end" fill={COL.mutedLight} fontSize={8} fontFamily="JetBrains Mono, monospace">
                {fmtAxis(val, format)}
              </text>
            </g>
          );
        })}

        {/* Zero line if mixed-sign */}
        {vMin < 0 && (
          <line x1={pad.left} y1={zero} x2={W - pad.right} y2={zero} stroke={COL.muted} strokeWidth={0.7} />
        )}

        {/* Area fill (only for type=area, single series) */}
        {type === "area" && series.length === 1 && (() => {
          const pts = firstVals.map((v, i) => {
            if (v == null) return null;
            const x = pad.left + groupW * (i + 0.5);
            return { x, y: yLine(v), v };
          }).filter(Boolean) as { x: number; y: number }[];
          if (pts.length < 2) return null;
          const path = `M ${pts[0].x} ${zero} L ${pts.map(p => `${p.x} ${p.y}`).join(" L ")} L ${pts[pts.length - 1].x} ${zero} Z`;
          return <path d={path} fill={firstSeries.color} opacity={0.18} />;
        })()}

        {/* Bars */}
        {type !== "line" && type !== "area" && series.map((s, si) =>
          s.values.map((v, pi) => {
            if (v == null) return null;
            const groupX = pad.left + groupW * pi;
            const totalBarW = barsPerGroup * barW + (barsPerGroup - 1) * barGap;
            const x = groupX + (groupW - totalBarW) / 2 + si * (barW + barGap);
            const barTop = v >= 0 ? yBar(v) : zero;
            const barH = Math.abs(yBar(v) - zero);
            return (
              <rect key={`${si}-${pi}`} x={x} y={barTop} width={barW} height={Math.max(0.8, barH)}
                fill={s.color} opacity={0.9} rx={1.5} />
            );
          })
        )}

        {/* Bar value labels (only for single-series bar charts) */}
        {type !== "line" && type !== "area" && series.length === 1 && firstVals.map((v, pi) => {
          if (v == null) return null;
          const groupX = pad.left + groupW * pi;
          const y = v >= 0 ? yBar(v) - 4 : yBar(v) + 10;
          return (
            <text key={pi} x={groupX + groupW / 2} y={y} textAnchor="middle" fill={COL.text} fontSize={8.5} fontWeight={600} fontFamily="JetBrains Mono, monospace">
              {fmtValue(v, format)}
            </text>
          );
        })}

        {/* Line or area stroke */}
        {(type === "line" || type === "area") && series.length === 1 && (() => {
          const pts = firstVals.map((v, i) => {
            if (v == null) return null;
            const x = pad.left + groupW * (i + 0.5);
            return { x, y: yLine(v), v };
          }).filter(Boolean) as { x: number; y: number; v: number }[];
          return (
            <g>
              <polyline points={pts.map(p => `${p.x},${p.y}`).join(" ")} fill="none" stroke={firstSeries.color} strokeWidth={2} />
              {pts.map((p, i) => (
                <g key={i}>
                  <circle cx={p.x} cy={p.y} r={3} fill="white" stroke={firstSeries.color} strokeWidth={1.8} />
                  <text x={p.x} y={p.y - 8} textAnchor="middle" fill={firstSeries.color} fontSize={8.5} fontWeight={600} fontFamily="JetBrains Mono, monospace">
                    {fmtValue(p.v, format)}
                  </text>
                </g>
              ))}
            </g>
          );
        })()}

        {/* Overlay line (right axis, ratio) */}
        {lineRightAxis && (() => {
          const pts = lineRightAxis.values.map((v, i) => {
            if (v == null) return null;
            const x = pad.left + groupW * (i + 0.5);
            return { x, y: yRight(v), v };
          }).filter(Boolean) as { x: number; y: number; v: number }[];
          return (
            <g>
              <polyline points={pts.map(p => `${p.x},${p.y}`).join(" ")} fill="none" stroke={lineRightAxis.color} strokeWidth={1.5} />
              {pts.map((p, i) => (
                <g key={i}>
                  <circle cx={p.x} cy={p.y} r={2.5} fill="white" stroke={lineRightAxis.color} strokeWidth={1.5} />
                  <text x={p.x} y={p.y - 6} textAnchor="middle" fill={lineRightAxis.color} fontSize={8} fontWeight={600} fontFamily="JetBrains Mono, monospace">
                    {p.v.toFixed(1)}%
                  </text>
                </g>
              ))}
              {/* Right axis label */}
              <text x={W - 4} y={pad.top - 4} textAnchor="end" fill={lineRightAxis.color} fontSize={8}>%</text>
            </g>
          );
        })()}

        {/* Period labels */}
        {periods.map((p, i) => (
          <text key={i} x={pad.left + groupW * (i + 0.5)} y={H - 6} textAnchor="middle" fill={COL.muted} fontSize={8.5} fontFamily="JetBrains Mono, monospace">
            {shortPeriod(p)}
          </text>
        ))}
      </svg>
    </div>
  );
}
