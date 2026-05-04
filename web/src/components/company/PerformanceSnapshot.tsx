import type { ReportData } from "../../types";

type FinPeriod = ReportData["finHistory"][number];

function fmtYen(v: number | null | undefined): string {
  if (v == null) return "-";
  const abs = Math.abs(v);
  const sign = v < 0 ? "-" : "";
  if (abs >= 1_000_000_000_000) return `${sign}${(abs / 1_000_000_000_000).toFixed(2)}兆`;
  if (abs >= 100_000_000) return `${sign}${Math.round(abs / 100_000_000).toLocaleString()}億`;
  if (abs >= 1_000_000) return `${sign}${Math.round(abs / 1_000_000).toLocaleString()}百万`;
  return v.toLocaleString();
}

function yoyPct(values: (number | null | undefined)[]): number | null {
  const nn = values.filter((v): v is number => v != null);
  if (nn.length < 2) return null;
  const cur = nn[nn.length - 1];
  const prev = nn[nn.length - 2];
  if (!prev || !isFinite(cur / prev)) return null;
  return ((cur - prev) / Math.abs(prev)) * 100;
}

function Sparkline({ values, color, width = 100, height = 28 }: { values: (number | null)[]; color: string; width?: number; height?: number }) {
  const nn = values.filter((v): v is number => v != null);
  if (nn.length < 2) return null;
  const max = Math.max(0, ...nn);
  const min = Math.min(0, ...nn);
  const range = max - min || 1;
  const n = values.length;
  const gap = 2;
  const barW = (width - gap * (n - 1)) / n;
  const zero = height * (max / range);
  return (
    <svg width={width} height={height} style={{ display: "block" }}>
      {min < 0 && <line x1={0} y1={zero} x2={width} y2={zero} stroke="#E5E7EB" strokeWidth={0.5} />}
      {values.map((v, i) => {
        if (v == null) return null;
        const h = Math.abs(v) / range * height;
        const x = i * (barW + gap);
        const y = v >= 0 ? zero - h : zero;
        const isLast = i === values.length - 1;
        return (
          <rect
            key={i}
            x={x} y={y}
            width={barW} height={Math.max(1, h)}
            fill={v < 0 ? "#1A55C8" : color}
            opacity={isLast ? 1 : 0.45}
            rx={1}
          />
        );
      })}
    </svg>
  );
}

type MetricConfig = {
  label: string;
  values: (number | null)[];
  color: string;
  highlight?: boolean;
};

function MetricCell({ metric }: { metric: MetricConfig }) {
  const { label, values, color } = metric;
  const nn = values.filter((v): v is number => v != null);
  const latest = nn.length ? nn[nn.length - 1] : null;
  const yoy = yoyPct(values);
  const yoyColor = yoy == null ? "text-text-muted" : yoy > 0 ? "text-positive" : yoy < 0 ? "text-negative" : "text-text-muted";

  return (
    <div className="flex-1 min-w-0 p-3">
      <div className="text-[10px] text-text-muted font-medium mb-1">{label}</div>
      <div className="font-mono text-[18px] font-bold text-text-primary leading-none truncate">
        {fmtYen(latest)}
      </div>
      <div className="flex items-center justify-between mt-1.5 gap-2">
        <span className={`text-[11px] font-mono font-semibold ${yoyColor}`}>
          {yoy == null ? "-" : `${yoy > 0 ? "+" : ""}${yoy.toFixed(1)}% YoY`}
        </span>
        <Sparkline values={values} color={color} />
      </div>
    </div>
  );
}

type Props = {
  finHistory: FinPeriod[];
  stockReaction: ReportData["stockReaction"];
};

export default function PerformanceSnapshot({ finHistory, stockReaction }: Props) {
  if (!finHistory || finHistory.length === 0) return null;

  const hasOrdinary = finHistory.some(p => p.ordinaryProfit != null);
  const hasPretax = finHistory.some(p => p.pretaxProfit != null);

  const metrics: MetricConfig[] = [
    { label: "売上高", values: finHistory.map(p => p.revenue), color: "#0891B2" },
    ...(hasOrdinary
      ? [{ label: "経常利益", values: finHistory.map(p => p.ordinaryProfit), color: "#E11D48" }]
      : hasPretax
      ? [{ label: "税引前利益", values: finHistory.map(p => p.pretaxProfit), color: "#F59E0B" }]
      : [{ label: "営業利益", values: finHistory.map(p => p.operatingProfit), color: "#DC2626" }]),
    { label: "最終利益", values: finHistory.map(p => p.netIncome), color: "#2563EB" },
  ];

  return (
    <div className="bg-surface border border-border-light rounded overflow-hidden">
      <div className="flex divide-x divide-border-light">
        {metrics.map(m => <MetricCell key={m.label} metric={m} />)}
      </div>

      {stockReaction && (
        <div className="flex items-center gap-4 px-3 py-2 border-t border-border-light bg-[#FAFAF8] text-[11px]">
          <span className="text-[9px] text-text-muted uppercase tracking-wider">株価反応</span>
          <div className="flex gap-4">
            <span>
              <span className="text-text-muted mr-1.5">前日比</span>
              <span className={`font-mono font-semibold ${stockReaction.dayPositive ? "text-positive" : "text-negative"}`}>
                {stockReaction.dayChange}
              </span>
            </span>
            <span>
              <span className="text-text-muted mr-1.5">1ヶ月</span>
              <span className={`font-mono font-semibold ${stockReaction.monthPositive ? "text-positive" : "text-negative"}`}>
                {stockReaction.monthChange}
              </span>
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
