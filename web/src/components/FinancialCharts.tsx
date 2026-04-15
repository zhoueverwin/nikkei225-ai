import { useState } from "react";

type FinPeriod = {
  period: string;
  revenue: number | null;
  operatingProfit: number | null;
  pretaxProfit: number | null;
  netIncome: number | null;
  opMargin: number | null;
  niMargin: number | null;
  eps: number | null;
  bps: number | null;
  dps: number | null;
  totalAssets: number | null;
  equity: number | null;
  equityRatio: number | null;
};

type Props = { data: FinPeriod[] };

const TABS = [
  { key: "revenue", label: "売上高＆収益性" },
  { key: "profit", label: "利益" },
  { key: "eps", label: "EPS" },
  { key: "bps", label: "BPS＆自己資本" },
  { key: "dividend", label: "配当" },
] as const;

type TabKey = (typeof TABS)[number]["key"];

// Colors
const C = {
  revenue: "#0891B2",    // accent cyan
  opProfit: "#DC2626",   // red
  pretax: "#F59E0B",     // amber
  netIncome: "#2563EB",  // blue
  margin: "#10B981",     // green (line)
  eps: "#0891B2",
  bps: "#6366F1",        // indigo
  equity: "#10B981",
  dps: "#DC2626",
  grid: "#F0F1F3",
  text: "#9CA3AF",
  label: "#6B7280",
};

function formatM(v: number | null): string {
  if (v == null) return "-";
  if (Math.abs(v) >= 1000000) return `${(v / 1000000).toFixed(1)}兆`;
  if (Math.abs(v) >= 10000) return `${Math.round(v / 100).toLocaleString()}億`;
  if (Math.abs(v) >= 100) return `${Math.round(v).toLocaleString()}`;
  return v.toFixed(0);
}

function shortPeriod(p: string): string {
  // "2026年3月期 Q2" → "26/3 Q2"
  const m = p.match(/(\d{4})年(\d+)月期\s*(.*)/);
  if (m) return `${m[1].slice(2)}/${m[2]} ${m[3]}`.trim();
  return p.slice(0, 8);
}

// ---------------------------------------------------------------------------
// Generic bar+line chart SVG
// ---------------------------------------------------------------------------
type BarSeries = { values: (number | null)[]; color: string; label: string };
type LineSeries = { values: (number | null)[]; color: string; label: string; unit: string };

function ComboChart({
  periods, bars, lines, yLabel, yFormat,
}: {
  periods: string[];
  bars: BarSeries[];
  lines?: LineSeries[];
  yLabel: string;
  yFormat?: (v: number) => string;
}) {
  const W = 560, H = 200;
  const pad = { top: 16, right: lines?.length ? 48 : 12, bottom: 36, left: 56 };
  const cw = W - pad.left - pad.right;
  const ch = H - pad.top - pad.bottom;
  const n = periods.length;
  if (n === 0) return <p className="text-[11px] text-text-muted text-center py-4">データなし</p>;

  const fmt = yFormat || formatM;

  // Bar values range
  const allBarVals = bars.flatMap(s => s.values).filter((v): v is number => v != null);
  const barMax = Math.max(0, ...allBarVals);
  const barMin = Math.min(0, ...allBarVals);
  const barRange = barMax - barMin || 1;

  // Line values range (separate Y axis on right)
  const allLineVals = (lines || []).flatMap(s => s.values).filter((v): v is number => v != null);
  const lineMax = allLineVals.length ? Math.max(...allLineVals) : 0;
  const lineMin = allLineVals.length ? Math.min(...allLineVals) : 0;
  const lineRange = lineMax - lineMin || 1;
  const linePad = lineRange * 0.15;

  // Scales
  const groupW = cw / n;
  const barW = Math.min(groupW * 0.7 / bars.length, 28);
  const barGap = 2;
  const yBar = (v: number) => pad.top + ch * (1 - (v - barMin) / barRange);
  const yLine = (v: number) => pad.top + ch * (1 - (v - lineMin + linePad) / (lineRange + linePad * 2));
  const zero = yBar(0);

  // Grid
  const gridCount = 4;
  const gridStep = barRange / gridCount;

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" style={{ height: H }}>
      {/* Y axis label */}
      <text x={4} y={pad.top - 4} fill={C.text} fontSize={8}>{yLabel}</text>

      {/* Grid lines */}
      {Array.from({ length: gridCount + 1 }, (_, i) => {
        const val = barMin + gridStep * i;
        const y = yBar(val);
        return (
          <g key={i}>
            <line x1={pad.left} y1={y} x2={W - pad.right} y2={y} stroke={C.grid} strokeWidth={0.5} />
            <text x={pad.left - 4} y={y + 3} textAnchor="end" fill={C.text} fontSize={8} fontFamily="JetBrains Mono, monospace">
              {fmt(val)}
            </text>
          </g>
        );
      })}

      {/* Zero line if needed */}
      {barMin < 0 && (
        <line x1={pad.left} y1={zero} x2={W - pad.right} y2={zero} stroke={C.label} strokeWidth={0.5} />
      )}

      {/* Bars */}
      {bars.map((series, si) =>
        series.values.map((v, pi) => {
          if (v == null) return null;
          const groupX = pad.left + groupW * pi;
          const barsTotal = bars.length;
          const totalBarW = barsTotal * barW + (barsTotal - 1) * barGap;
          const x = groupX + (groupW - totalBarW) / 2 + si * (barW + barGap);
          const barTop = v >= 0 ? yBar(v) : zero;
          const barH = Math.abs(yBar(v) - zero);
          return (
            <rect key={`${si}-${pi}`} x={x} y={barTop} width={barW} height={Math.max(0.5, barH)}
              fill={series.color} opacity={0.85} rx={1} />
          );
        })
      )}

      {/* Bar value labels on top */}
      {bars.length === 1 && bars[0].values.map((v, pi) => {
        if (v == null) return null;
        const groupX = pad.left + groupW * pi;
        const y = yBar(v) - 3;
        return (
          <text key={pi} x={groupX + groupW / 2} y={y} textAnchor="middle" fill={C.label} fontSize={7} fontFamily="JetBrains Mono, monospace">
            {fmt(v)}
          </text>
        );
      })}

      {/* Lines (right Y axis) */}
      {lines?.map((series, li) => {
        const points = series.values.map((v, pi) => {
          if (v == null) return null;
          const x = pad.left + groupW * (pi + 0.5);
          return { x, y: yLine(v), v };
        }).filter(Boolean) as { x: number; y: number; v: number }[];

        return (
          <g key={`line-${li}`}>
            <polyline
              points={points.map(p => `${p.x},${p.y}`).join(" ")}
              fill="none" stroke={series.color} strokeWidth={1.5}
            />
            {points.map((p, i) => (
              <g key={i}>
                <circle cx={p.x} cy={p.y} r={2.5} fill="white" stroke={series.color} strokeWidth={1.5} />
                <text x={p.x} y={p.y - 6} textAnchor="middle" fill={series.color} fontSize={7} fontFamily="JetBrains Mono, monospace">
                  {p.v.toFixed(1)}{series.unit}
                </text>
              </g>
            ))}
          </g>
        );
      })}

      {/* Right Y axis label for lines */}
      {lines && lines.length > 0 && (
        <text x={W - 4} y={pad.top - 4} textAnchor="end" fill={lines[0].color} fontSize={8}>%</text>
      )}

      {/* Period labels */}
      {periods.map((p, i) => (
        <text key={i} x={pad.left + groupW * (i + 0.5)} y={H - 4} textAnchor="middle" fill={C.text} fontSize={7.5} fontFamily="JetBrains Mono, monospace">
          {shortPeriod(p)}
        </text>
      ))}
    </svg>
  );
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------
export default function FinancialCharts({ data }: Props) {
  const [tab, setTab] = useState<TabKey>("revenue");
  if (!data || data.length === 0) return null;

  const periods = data.map(d => d.period);

  return (
    <div className="bg-bg border border-border-light rounded-lg overflow-hidden">
      {/* Tab bar */}
      <div className="flex border-b border-border-light overflow-x-auto">
        {TABS.map(t => (
          <button
            key={t.key}
            onClick={() => setTab(t.key)}
            className={`px-3 py-1.5 text-[10px] font-medium whitespace-nowrap transition-colors duration-100 ${
              tab === t.key ? "text-accent border-b-2 border-accent" : "text-text-muted hover:text-text-secondary"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div className="px-2 py-1">
        {tab === "revenue" && (
          <>
            <div className="flex gap-3 px-2 py-1 text-[9px]">
              <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-sm" style={{ background: C.revenue }} />売上高(百万円)</span>
              <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full" style={{ background: C.margin }} />営業利益率(%)</span>
            </div>
            <ComboChart
              periods={periods}
              bars={[{ values: data.map(d => d.revenue), color: C.revenue, label: "売上高" }]}
              lines={[{ values: data.map(d => d.opMargin), color: C.margin, label: "営業利益率", unit: "%" }]}
              yLabel="百万円"
            />
          </>
        )}

        {tab === "profit" && (
          <>
            <div className="flex gap-3 px-2 py-1 text-[9px]">
              <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-sm" style={{ background: C.opProfit }} />営業利益</span>
              <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-sm" style={{ background: C.pretax }} />税引前利益</span>
              <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-sm" style={{ background: C.netIncome }} />最終利益</span>
            </div>
            <ComboChart
              periods={periods}
              bars={[
                { values: data.map(d => d.operatingProfit), color: C.opProfit, label: "営業利益" },
                { values: data.map(d => d.pretaxProfit), color: C.pretax, label: "税引前利益" },
                { values: data.map(d => d.netIncome), color: C.netIncome, label: "最終利益" },
              ]}
              yLabel="百万円"
            />
          </>
        )}

        {tab === "eps" && (
          <>
            <div className="flex gap-3 px-2 py-1 text-[9px]">
              <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-sm" style={{ background: C.eps }} />EPS(円)</span>
            </div>
            <ComboChart
              periods={periods}
              bars={[{ values: data.map(d => d.eps), color: C.eps, label: "EPS" }]}
              yLabel="円"
              yFormat={(v) => v >= 1000 ? `${(v/1000).toFixed(1)}K` : v.toFixed(0)}
            />
          </>
        )}

        {tab === "bps" && (
          <>
            <div className="flex gap-3 px-2 py-1 text-[9px]">
              <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-sm" style={{ background: C.bps }} />BPS(円)</span>
              <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full" style={{ background: C.equity }} />自己資本比率(%)</span>
            </div>
            <ComboChart
              periods={periods}
              bars={[{ values: data.map(d => d.bps), color: C.bps, label: "BPS" }]}
              lines={[{ values: data.map(d => d.equityRatio), color: C.equity, label: "自己資本比率", unit: "%" }]}
              yLabel="円"
              yFormat={(v) => v >= 1000 ? `${(v/1000).toFixed(1)}K` : v.toFixed(0)}
            />
          </>
        )}

        {tab === "dividend" && (
          <>
            <div className="flex gap-3 px-2 py-1 text-[9px]">
              <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-sm" style={{ background: C.dps }} />配当(円)</span>
            </div>
            <ComboChart
              periods={periods}
              bars={[{ values: data.map(d => d.dps), color: C.dps, label: "配当" }]}
              yLabel="円/株"
              yFormat={(v) => v.toFixed(0)}
            />
          </>
        )}
      </div>
    </div>
  );
}
