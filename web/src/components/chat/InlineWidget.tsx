/**
 * Widget dispatcher — renders structured tool output (news, disclosures,
 * peer table, P/L history, earnings schedule, sparkline).
 *
 * UX: every widget is collapsed by default. Header pill ("ニュース (5) ▸");
 * click to expand. Body lives below.
 */
import Collapsible from "./Collapsible";

type WidgetProps = {
  kind: string;
  data: Record<string, unknown>;
};

export default function InlineWidget({ kind, data }: WidgetProps) {
  switch (kind) {
    case "news_list":
      return <NewsList rows={(data.rows as NewsRow[]) || []} />;
    case "disclosure_list":
      return <DisclosureList rows={(data.rows as DiscRow[]) || []} />;
    case "peer_table":
      return <PeerTable data={data} />;
    case "pl_table":
      return (
        <PLHistoryTable
          rows={(data.rows as PLRow[]) || []}
          metrics={(data.metrics as string[]) || undefined}
        />
      );
    case "earnings_schedule":
      return <EarningsSchedule rows={(data.rows as SchedRow[]) || []} />;
    case "sparkline":
      return <Sparkline data={data} />;
    default:
      return null;
  }
}

// ─── shell ──────────────────────────────────────────────────────────

function CollapsibleWidget({
  title,
  count,
  rightLabel,
  children,
  defaultOpen = false,
}: {
  title: string;
  count?: number;
  rightLabel?: string;
  children: React.ReactNode;
  defaultOpen?: boolean;
}) {
  return (
    <Collapsible
      defaultOpen={defaultOpen}
      containerClass="my-2 border border-border bg-white"
      buttonClass="px-2 py-1.5 bg-[#FAFAF8] text-[10px] font-mono uppercase tracking-wider text-text-muted hover:bg-[#F0F0EC] hover:text-text-primary transition-colors border-b border-border-light"
      bodyClass=""
      header={
        <>
          <span>{title}</span>
          {typeof count === "number" && (
            <span className="text-text-secondary">({count})</span>
          )}
          {rightLabel && (
            <span className="text-text-secondary normal-case tracking-normal">
              · {rightLabel}
            </span>
          )}
        </>
      }
    >
      {children}
    </Collapsible>
  );
}

// ─── types ──────────────────────────────────────────────────────────

type NewsRow = { id: number; title: string; source: string; date: string; url: string; snippet?: string };
type DiscRow = { id: number; type: string; title: string; date: string; pdf_url?: string | null };
type PLRow = {
  fiscal_year: string; fiscal_period: string;
  revenue: number | null; operating_profit: number | null; net_income: number | null;
  equity_ratio: number | null; eps: number | null;
  dps_annual?: number | null;
  dps_annual_prior?: number | null;
  dps_annual_forecast?: number | null;
  dps_interim?: number | null;
  dps_forecast_from_forecasts?: number | null;
};
type SchedRow = { code: string; name: string; date: string; fiscal_year: string; fiscal_period: string; confirmed: boolean };

// ─── widgets ────────────────────────────────────────────────────────

function NewsList({ rows }: { rows: NewsRow[] }) {
  if (!rows.length) return null;
  return (
    <CollapsibleWidget title="ニュース" count={rows.length}>
      <ul className="divide-y divide-border-light">
        {rows.map(r => (
          <li key={r.id} className="px-2 py-1.5 text-[11px] leading-snug">
            <a href={r.url} target="_blank" rel="noopener" className="text-accent hover:underline">
              <span className="font-mono text-text-muted mr-1">[{r.id}]</span>
              {r.title}
            </a>
            <div className="text-[10px] text-text-muted font-mono mt-0.5">
              {r.date} · {r.source}
            </div>
          </li>
        ))}
      </ul>
    </CollapsibleWidget>
  );
}

function DisclosureList({ rows }: { rows: DiscRow[] }) {
  if (!rows.length) return null;
  return (
    <CollapsibleWidget title="適時開示" count={rows.length}>
      <ul className="divide-y divide-border-light">
        {rows.map(r => (
          <li key={r.id} className="px-2 py-1.5 text-[11px] leading-snug">
            <div className="flex items-baseline gap-1.5">
              <span className="font-mono text-text-muted flex-shrink-0">[{r.id}]</span>
              <span className="font-mono text-[9px] uppercase text-text-muted flex-shrink-0">
                {r.type}
              </span>
              <span className="font-mono text-[10px] text-text-muted flex-shrink-0">{r.date}</span>
            </div>
            <div className="mt-0.5">
              {r.pdf_url ? (
                <a href={r.pdf_url} target="_blank" rel="noopener" className="text-accent hover:underline">
                  {r.title}
                </a>
              ) : (
                <span>{r.title}</span>
              )}
            </div>
          </li>
        ))}
      </ul>
    </CollapsibleWidget>
  );
}

function PeerTable({ data }: { data: Record<string, unknown> }) {
  const rows = (data.rows as Array<{
    code: string; name: string; value: number | null;
    yoy_pct: number | null; is_self: boolean;
  }>) || [];
  const metric = data.metric as string;
  const sector = data.sector as string;
  const isMonetary = data.is_monetary as boolean;
  if (!rows.length) return null;
  return (
    <CollapsibleWidget title={`ピア比較: ${metric}`} count={rows.length} rightLabel={sector}>
      <table className="w-full text-[11px]">
        <thead className="bg-[#FAFAF8] border-b border-border-light text-text-muted">
          <tr>
            <th className="text-left px-2 py-1 font-mono font-normal">コード</th>
            <th className="text-left px-2 py-1 font-mono font-normal">企業</th>
            <th className="text-right px-2 py-1 font-mono font-normal">値</th>
            <th className="text-right px-2 py-1 font-mono font-normal">YoY</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(r => (
            <tr key={r.code} className={r.is_self ? "bg-accent-light" : ""}>
              <td className="px-2 py-1 font-mono">{r.is_self ? "★" : " "} {r.code}</td>
              <td className="px-2 py-1">{r.name}</td>
              <td className="px-2 py-1 text-right font-mono">
                {formatValue(r.value, isMonetary)}
              </td>
              <td className={
                "px-2 py-1 text-right font-mono " +
                (typeof r.yoy_pct === "number"
                  ? r.yoy_pct > 0 ? "text-positive" : r.yoy_pct < 0 ? "text-negative" : ""
                  : "text-text-muted")
              }>
                {typeof r.yoy_pct === "number" ? `${r.yoy_pct >= 0 ? "+" : ""}${r.yoy_pct.toFixed(1)}%` : "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </CollapsibleWidget>
  );
}

const ALL_METRICS = ["revenue", "operating_profit", "net_income", "eps", "dps", "equity_ratio"] as const;
type MetricKey = typeof ALL_METRICS[number];

const METRIC_LABELS: Record<MetricKey, string> = {
  revenue: "売上",
  operating_profit: "営益",
  net_income: "純益",
  eps: "EPS",
  dps: "配当",
  equity_ratio: "自己資本",
};

function PLHistoryTable({ rows, metrics }: { rows: PLRow[]; metrics?: string[] }) {
  if (!rows.length) return null;
  let visible: MetricKey[] = metrics && metrics.length
    ? ALL_METRICS.filter(m => metrics.includes(m))
    : [...ALL_METRICS];
  visible = visible.filter(m => rows.some(r => hasMetric(r, m)));
  if (!visible.length) return null;

  return (
    <CollapsibleWidget title="財務履歴" count={rows.length} rightLabel="期">
      <div className="overflow-x-auto">
        <table className="w-full text-[11px]">
          <thead className="bg-[#FAFAF8] border-b border-border-light text-text-muted">
            <tr>
              <th className="text-left px-2 py-1 font-mono font-normal">期</th>
              {visible.map(m => (
                <th key={m} className="text-right px-2 py-1 font-mono font-normal">
                  {METRIC_LABELS[m]}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i} className="border-t border-border-light">
                <td className="px-2 py-1 font-mono">{r.fiscal_year}{r.fiscal_period}</td>
                {visible.map(m => (
                  <td key={m} className="px-2 py-1 text-right font-mono">
                    {renderMetric(r, m)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </CollapsibleWidget>
  );
}

function hasMetric(r: PLRow, m: MetricKey): boolean {
  if (m === "dps") {
    return r.dps_annual != null || r.dps_annual_forecast != null
      || r.dps_forecast_from_forecasts != null || r.dps_interim != null;
  }
  if (m === "eps") return r.eps != null;
  if (m === "equity_ratio") return r.equity_ratio != null;
  return r[m] != null;
}

function renderMetric(r: PLRow, m: MetricKey): React.ReactNode {
  switch (m) {
    case "revenue": return formatValue(r.revenue, true);
    case "operating_profit": return formatValue(r.operating_profit, true);
    case "net_income": return formatValue(r.net_income, true);
    case "eps": return r.eps != null ? `${r.eps}円` : "—";
    case "equity_ratio": return r.equity_ratio != null ? `${r.equity_ratio}%` : "—";
    case "dps": return formatDps(r);
  }
}

function formatDps(r: PLRow): React.ReactNode {
  if (r.dps_annual != null) return <span>{r.dps_annual}円</span>;
  const fcst = r.dps_annual_forecast ?? r.dps_forecast_from_forecasts;
  if (fcst != null) return (
    <span>{fcst}円<span className="text-[9px] text-text-muted ml-0.5">予</span></span>
  );
  if (r.dps_interim != null) return (
    <span>{r.dps_interim}円<span className="text-[9px] text-text-muted ml-0.5">中間</span></span>
  );
  return <>—</>;
}

function EarningsSchedule({ rows }: { rows: SchedRow[] }) {
  if (!rows.length) return null;
  return (
    <CollapsibleWidget title="決算予定" count={rows.length}>
      <ul className="divide-y divide-border-light text-[11px]">
        {rows.map((r, i) => (
          <li key={i} className="px-2 py-1.5 flex items-baseline gap-2">
            <span className="font-mono text-text-muted">{r.date}</span>
            <span className="font-mono text-text-secondary">{r.code}</span>
            <span className="flex-1">{r.name}</span>
            <span className="font-mono text-[10px] text-text-muted">
              {r.fiscal_year || ""}{r.fiscal_period || ""} · {r.confirmed ? "確定" : "見込"}
            </span>
          </li>
        ))}
      </ul>
    </CollapsibleWidget>
  );
}

function Sparkline({ data }: { data: Record<string, unknown> }) {
  const prices = (data.prices as Array<{ date: string; close: number }>) || [];
  const period = data.period as string;
  if (!prices.length) return null;
  const closes = prices.map(p => p.close);
  const min = Math.min(...closes), max = Math.max(...closes);
  const range = max - min || 1;
  const W = 280, H = 54;
  const pts = prices.map((p, i) => {
    const x = (i / (prices.length - 1)) * W;
    const y = H - ((p.close - min) / range) * H;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(" ");
  const first = prices[0], last = prices[prices.length - 1];
  const up = last.close >= first.close;
  const changePct = ((last.close - first.close) / first.close * 100).toFixed(1);
  return (
    <CollapsibleWidget
      title={`株価 ${period}`}
      rightLabel={`${last.close.toLocaleString()}円 (${changePct}%)`}
    >
      <div className="px-2 py-1.5">
        <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-[54px]" preserveAspectRatio="none">
          <polyline points={pts} fill="none" stroke={up ? "#CC2222" : "#1A55C8"} strokeWidth={1} />
        </svg>
        <div className="flex justify-between text-[9px] font-mono text-text-muted mt-0.5">
          <span>{first.date}</span>
          <span>高 {Math.round(max).toLocaleString()} / 安 {Math.round(min).toLocaleString()}</span>
          <span>{last.date}</span>
        </div>
      </div>
    </CollapsibleWidget>
  );
}

// ─── helpers ────────────────────────────────────────────────────────

function formatValue(v: number | null, isMonetary: boolean): string {
  if (v === null || v === undefined) return "—";
  if (!isMonetary) return typeof v === "number" ? String(v) : "—";
  const oku = v / 100;
  if (Math.abs(oku) >= 10000) return `${(oku / 10000).toFixed(1)}兆円`;
  return `${Math.round(oku).toLocaleString()}億円`;
}
