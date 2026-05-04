import { useEffect, useMemo, useState } from "react";
import { API } from "../../utils";

type HistPoint = { years_ago: number; value: number };

type Segment = {
  name: string;
  revenue: number;
  op_profit: number | null;
  margin_pct: number | null;
  revenue_share: number | null;
  profit_share: number | null;
};

type Data = {
  code: string;
  name: string;
  sector?: string;
  description: string;
  revenue_history: HistPoint[];
  profit_history: HistPoint[];
  segments: Segment[];
  has_segment_financials: boolean;
  source?: { title: string; filing_date: string } | null;
  note?: string;
};

// Convert raw yen to 億円, rounded to 1 decimal for readability
function toOku(v: number): number {
  return v / 1e8;
}

function fmtOku(v: number): string {
  const o = toOku(v);
  if (Math.abs(o) >= 10000) return `${(o / 10000).toFixed(2)}兆円`;
  if (Math.abs(o) >= 1) return `${o.toLocaleString(undefined, { maximumFractionDigits: 0 })}億円`;
  return `${o.toFixed(1)}億円`;
}

function pctColor(v: number | null): string {
  if (v == null) return "text-text-muted";
  return v > 0 ? "text-[#CC2222]" : v < 0 ? "text-[#1A55C8]" : "text-text-muted";
}

// --- Segment breakdown chart ------------------------------------------------
// Twin 100%-stacked bars: one for 売上構成 and one for 利益構成. Every segment
// keeps the same color across both bars so the reader's eye tracks how a
// segment's share swells or shrinks between revenue and profit — that is the
// "where does the money come from" story visualized.

// Professional palette, adequate contrast on white, distinguishable for
// colorblindness. Applied positionally so largest-revenue segment gets palette[0].
const SEGMENT_PALETTE = [
  "#4A7BCF", // deep blue
  "#E57E3C", // warm orange
  "#5FA877", // forest green
  "#8E6ECC", // purple
  "#D4A24B", // gold
  "#5AA5B7", // teal
  "#C66B8F", // rose
  "#9CA3AF", // neutral gray — reserved for "その他"
];

function collapseSegments(segments: Segment[], max: number): Segment[] {
  if (segments.length <= max) return segments;
  const head = segments.slice(0, max - 1);
  const tail = segments.slice(max - 1);
  const tailRev = tail.reduce((s, x) => s + (x.revenue || 0), 0);
  const tailOp = tail.reduce((s, x) => (x.op_profit != null ? s + x.op_profit : s), 0);
  const tailRevShare = tail.reduce((s, x) => (x.revenue_share ?? 0) + s, 0);
  const tailProfShare = tail.reduce((s, x) => (x.profit_share ?? 0) + s, 0);
  return [
    ...head,
    {
      name: `その他 (${tail.length}事業)`,
      revenue: tailRev,
      op_profit: tailOp || null,
      margin_pct: tailRev > 0 && tailOp ? (tailOp / tailRev) * 100 : null,
      revenue_share: tailRevShare || null,
      profit_share: tailProfShare || null,
    },
  ];
}

function StackedBar({
  segments,
  colors,
  shareKey,
  label,
  total,
}: {
  segments: Segment[];
  colors: string[];
  shareKey: "revenue_share" | "profit_share";
  label: string;
  total: number;
}) {
  const totalLabel = label === "利益構成"
    ? `営業利益 計 ${fmtOku(total)}`
    : `売上 計 ${fmtOku(total)}`;
  return (
    <div>
      <div className="flex items-baseline justify-between mb-1">
        <div className="text-[11px] font-semibold text-text-secondary">{label}</div>
        <div className="text-[9px] font-mono text-text-muted">{totalLabel}</div>
      </div>
      <div className="flex h-7 rounded overflow-hidden border border-border-light">
        {segments.map((s, i) => {
          const share = s[shareKey] ?? 0;
          if (share <= 0) return null;
          const isName = s.name.startsWith("その他") ? colors.length - 1 : i;
          const color = colors[i % colors.length];
          // Actually use the fixed slot: "その他" always gets gray at the end
          const fill = s.name.startsWith("その他") ? SEGMENT_PALETTE[SEGMENT_PALETTE.length - 1] : color;
          const showInline = share >= 8; // large enough to put text inside the chunk
          return (
            <div
              key={`${label}-${s.name}`}
              className="flex items-center justify-center h-full relative group"
              style={{ width: `${share}%`, background: fill }}
              title={`${s.name}: ${share.toFixed(1)}%`}
            >
              {showInline && (
                <span className="text-[10px] font-semibold text-white px-1 truncate" style={{ maxWidth: "95%" }}>
                  {share.toFixed(0)}%
                </span>
              )}
              {/* Silence unused-var warning */}
              <span hidden>{isName}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function SegmentLegend({
  segments,
  colors,
}: {
  segments: Segment[];
  colors: string[];
}) {
  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-x-4 gap-y-1 mt-3 text-[10px]">
      {segments.map((s, i) => {
        const color = s.name.startsWith("その他")
          ? SEGMENT_PALETTE[SEGMENT_PALETTE.length - 1]
          : colors[i % colors.length];
        const rev = s.revenue_share ?? 0;
        const prof = s.profit_share ?? 0;
        const delta = s.profit_share != null ? prof - rev : null;
        const overEarner = delta != null && delta > 3;
        const underEarner = delta != null && delta < -3;
        return (
          <div key={s.name} className="flex items-center gap-2 py-1 border-b border-border-light/60">
            <span className="inline-block w-3 h-3 rounded-sm flex-shrink-0" style={{ background: color }} />
            <span className="truncate flex-1 font-semibold text-text-primary">{s.name}</span>
            <span className="font-mono text-text-muted flex-shrink-0 text-[10px]">
              {rev.toFixed(0)}% → {s.profit_share != null ? `${prof.toFixed(0)}%` : "—"}
            </span>
            {overEarner && (
              <span className="text-[9px] bg-[#FFEED6] text-[#8A4500] px-1 rounded flex-shrink-0" title={`利益比が売上比を +${delta!.toFixed(1)}pp 上回る`}>
                利益エンジン
              </span>
            )}
            {underEarner && (
              <span className="text-[9px] bg-[#E3EAF8] text-[#1A55C8] px-1 rounded flex-shrink-0" title={`利益比が売上比を ${delta!.toFixed(1)}pp 下回る`}>
                薄利
              </span>
            )}
          </div>
        );
      })}
    </div>
  );
}

function SegmentDualBars({ segments }: { segments: Segment[] }) {
  const display = collapseSegments(segments, 7);
  const totalRev = display.reduce((s, x) => s + (x.revenue || 0), 0);
  const totalOp = display.reduce((s, x) => s + (x.op_profit ?? 0), 0);

  return (
    <div className="space-y-4">
      <StackedBar segments={display} colors={SEGMENT_PALETTE} shareKey="revenue_share" label="売上構成" total={totalRev} />
      <StackedBar segments={display} colors={SEGMENT_PALETTE} shareKey="profit_share" label="利益構成" total={totalOp} />
      <SegmentLegend segments={display} colors={SEGMENT_PALETTE} />
    </div>
  );
}

// Detail table — one row per segment with revenue / op profit / margin / shares
function SegmentTable({ segments }: { segments: Segment[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[11px]">
        <thead>
          <tr className="border-b-2 border-text-primary">
            <th className="text-left py-1.5 px-2 font-semibold">セグメント</th>
            <th className="text-right py-1.5 px-2 font-semibold">売上</th>
            <th className="text-right py-1.5 px-2 font-semibold">営業利益</th>
            <th className="text-right py-1.5 px-2 font-semibold">利益率</th>
            <th className="text-right py-1.5 px-2 font-semibold">売上構成比</th>
            <th className="text-right py-1.5 px-2 font-semibold">利益構成比</th>
          </tr>
        </thead>
        <tbody>
          {segments.map((s) => (
            <tr key={s.name} className="border-b border-border-light">
              <td className="py-1.5 px-2 text-text-primary">{s.name}</td>
              <td className="py-1.5 px-2 text-right font-mono">{fmtOku(s.revenue)}</td>
              <td className="py-1.5 px-2 text-right font-mono">
                {s.op_profit != null ? fmtOku(s.op_profit) : "—"}
              </td>
              <td className="py-1.5 px-2 text-right font-mono">
                {s.margin_pct != null
                  ? `${s.margin_pct.toFixed(1)}%`
                  : "—"}
              </td>
              <td className="py-1.5 px-2 text-right font-mono text-text-muted">
                {s.revenue_share != null ? `${s.revenue_share.toFixed(1)}%` : "—"}
              </td>
              <td className="py-1.5 px-2 text-right font-mono font-semibold text-text-primary">
                {s.profit_share != null ? `${s.profit_share.toFixed(1)}%` : "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function DualLineChart({
  revenue,
  profit,
}: {
  revenue: HistPoint[];
  profit: HistPoint[];
}) {
  // Canvas-free inline SVG. Shows revenue (bars) + profit (line) on same axis,
  // normalized against max revenue so both are visible regardless of scale gap.
  // padT is large enough to hold the top-row axis unit labels without colliding
  // with the max-value tick text that sits just above the top gridline.
  const W = 560;
  const H = 240;
  const padL = 58;
  const padR = 58;
  const padT = 40;
  const padB = 36;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const n = revenue.length;
  if (n < 2) return null;

  const maxRev = Math.max(...revenue.map(p => p.value), 1);
  const maxProf = Math.max(...profit.map(p => p.value), 1);
  const minProf = Math.min(...profit.map(p => p.value), 0);
  // Independent axes: bars use revenue scale on the left, line uses profit scale on the right
  const revScale = (v: number) => padT + plotH - (v / maxRev) * plotH;
  const profRange = Math.max(maxProf - Math.min(0, minProf), 1);
  const profBaselineY = padT + plotH - ((-Math.min(0, minProf)) / profRange) * plotH;
  const profScale = (v: number) => profBaselineY - (v / profRange) * plotH;

  const barW = (plotW / n) * 0.55;
  const xAt = (i: number) => padL + (i + 0.5) * (plotW / n);

  const profitPts = profit.map((p, i) => `${xAt(i).toFixed(1)},${profScale(p.value).toFixed(1)}`).join(" ");

  const yearLabels = revenue.map(p => {
    if (p.years_ago === 0) return "最新期";
    return `${p.years_ago}期前`;
  });

  // Gridlines at 0%, 50%, 100% of revenue scale
  const gridY = [0.25, 0.5, 0.75, 1.0].map(t => padT + plotH - t * plotH);

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" style={{ maxWidth: W }} role="img" aria-label="売上・営業利益 5年推移">
      {/* Grid */}
      {gridY.map((y, i) => (
        <line key={i} x1={padL} x2={W - padR} y1={y} y2={y} stroke="#F0F1F3" strokeWidth={0.5} />
      ))}
      {/* Revenue bars */}
      {revenue.map((p, i) => {
        const h = Math.max(1, padT + plotH - revScale(p.value));
        return (
          <rect
            key={`rev-${i}`}
            x={xAt(i) - barW / 2}
            y={revScale(p.value)}
            width={barW}
            height={h}
            fill="#E5EAF4"
            stroke="#B7C9F0"
            strokeWidth={0.5}
          >
            <title>{`${yearLabels[i]}: 売上 ${fmtOku(p.value)}`}</title>
          </rect>
        );
      })}
      {/* Profit line */}
      <polyline
        points={profitPts}
        fill="none"
        stroke="#CC2222"
        strokeWidth={2}
        strokeLinejoin="round"
        strokeLinecap="round"
      />
      {/* Profit points */}
      {profit.map((p, i) => (
        <circle key={`prof-${i}`} cx={xAt(i)} cy={profScale(p.value)} r={3.5} fill="#CC2222">
          <title>{`${yearLabels[i]}: 営業/純利益 ${fmtOku(p.value)}`}</title>
        </circle>
      ))}
      {/* X labels */}
      {yearLabels.map((lbl, i) => (
        <text
          key={`x-${i}`}
          x={xAt(i)}
          y={H - padB + 16}
          textAnchor="middle"
          fontSize="10"
          fill="#6B7280"
        >
          {lbl}
        </text>
      ))}
      {/* Axis UNIT labels — top row, above the plot, no collision with tick text */}
      <text x={4} y={14} textAnchor="start" fontSize="10" fill="#6B7280" fontWeight="600">売上 (億円)</text>
      <text x={W - 4} y={14} textAnchor="end" fontSize="10" fill="#CC2222" fontWeight="600">利益 (億円)</text>

      {/* Y-LEFT tick values (revenue scale) — max just above top gridline, 0 below bottom */}
      <text x={padL - 6} y={padT - 4} textAnchor="end" fontSize="9" fill="#6B7280">
        {Math.round(toOku(maxRev)).toLocaleString()}
      </text>
      <text x={padL - 6} y={padT + plotH + 4} textAnchor="end" fontSize="9" fill="#6B7280">0</text>

      {/* Y-RIGHT tick values (profit scale) — max at top, min (if negative) at bottom */}
      <text x={W - padR + 6} y={padT - 4} textAnchor="start" fontSize="9" fill="#CC2222">
        {Math.round(toOku(maxProf)).toLocaleString()}
      </text>
      {minProf < 0 && (
        <text x={W - padR + 6} y={profScale(minProf) + 3} textAnchor="start" fontSize="9" fill="#1A55C8">
          {Math.round(toOku(minProf)).toLocaleString()}
        </text>
      )}
    </svg>
  );
}

export default function BusinessOverview({ code }: { code: string }) {
  const [data, setData] = useState<Data | null>(null);
  const [loading, setLoading] = useState(true);
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    fetch(`${API}/api/company/${code}/business-overview`)
      .then(r => r.ok ? r.json() : null)
      .catch(() => null)
      .then(d => { if (!cancelled) { setData(d); setLoading(false); } });
    return () => { cancelled = true; };
  }, [code]);

  // 5-year CAGR + YoY — pure-computed, no extra API round-trip
  const metrics = useMemo(() => {
    if (!data || !data.revenue_history.length) return null;
    const rev = data.revenue_history;
    const prof = data.profit_history;
    const revLatest = rev[rev.length - 1]?.value || 0;
    const revOldest = rev[0]?.value || 0;
    const years = rev.length - 1;
    const revCagr = revOldest > 0 && years > 0
      ? (Math.pow(revLatest / revOldest, 1 / years) - 1) * 100
      : null;
    const revYoy = rev.length >= 2 && rev[rev.length - 2].value > 0
      ? (revLatest / rev[rev.length - 2].value - 1) * 100
      : null;
    const profLatest = prof.length ? prof[prof.length - 1].value : null;
    const profYoy = prof.length >= 2 && prof[prof.length - 2].value !== 0
      ? (profLatest! / prof[prof.length - 2].value - 1) * 100
      : null;
    const marginLatest = profLatest != null && revLatest > 0
      ? (profLatest / revLatest) * 100
      : null;
    return { revLatest, revCagr, revYoy, profLatest, profYoy, marginLatest };
  }, [data]);

  if (loading) return (
    <div className="bg-surface border border-border-light rounded p-4 text-[11px] text-text-muted">読み込み中...</div>
  );
  if (!data) return null;

  const hasCharts = data.revenue_history.length >= 2;
  const desc = data.description || "";
  const isLong = desc.length > 360;
  const shown = !isLong || expanded ? desc : desc.slice(0, 360).trimEnd() + "…";

  return (
    <div className="bg-surface border border-border-light rounded p-4 space-y-4">
      {/* KPI strip */}
      {metrics && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-[10px]">
          <div className="bg-white border border-border-light rounded px-2.5 py-1.5">
            <div className="text-text-muted text-[9px] uppercase tracking-wider">最新期 売上</div>
            <div className="font-mono font-bold text-[13px] text-text-primary">{fmtOku(metrics.revLatest)}</div>
            <div className={`font-mono text-[9px] ${pctColor(metrics.revYoy)}`}>
              YoY {metrics.revYoy == null ? "—" : `${metrics.revYoy > 0 ? "+" : ""}${metrics.revYoy.toFixed(1)}%`}
            </div>
          </div>
          <div className="bg-white border border-border-light rounded px-2.5 py-1.5">
            <div className="text-text-muted text-[9px] uppercase tracking-wider">最新期 利益</div>
            <div className="font-mono font-bold text-[13px] text-text-primary">{metrics.profLatest != null ? fmtOku(metrics.profLatest) : "—"}</div>
            <div className={`font-mono text-[9px] ${pctColor(metrics.profYoy)}`}>
              YoY {metrics.profYoy == null ? "—" : `${metrics.profYoy > 0 ? "+" : ""}${metrics.profYoy.toFixed(1)}%`}
            </div>
          </div>
          <div className="bg-white border border-border-light rounded px-2.5 py-1.5">
            <div className="text-text-muted text-[9px] uppercase tracking-wider">利益率</div>
            <div className="font-mono font-bold text-[13px] text-text-primary">{metrics.marginLatest == null ? "—" : `${metrics.marginLatest.toFixed(1)}%`}</div>
            <div className="text-[9px] text-text-muted">直近期</div>
          </div>
          <div className="bg-white border border-border-light rounded px-2.5 py-1.5">
            <div className="text-text-muted text-[9px] uppercase tracking-wider">売上 CAGR</div>
            <div className={`font-mono font-bold text-[13px] ${pctColor(metrics.revCagr)}`}>
              {metrics.revCagr == null ? "—" : `${metrics.revCagr > 0 ? "+" : ""}${metrics.revCagr.toFixed(1)}%`}
            </div>
            <div className="text-[9px] text-text-muted">過去{data.revenue_history.length - 1}年 年率</div>
          </div>
        </div>
      )}

      {/* Description */}
      {desc && (
        <div>
          <div className="text-[10px] text-text-muted uppercase tracking-wider mb-1 font-semibold">事業内容</div>
          <p className="text-[12px] leading-relaxed text-text-primary whitespace-pre-wrap">{shown}</p>
          {isLong && (
            <button
              onClick={() => setExpanded(v => !v)}
              className="mt-1 text-[10px] text-accent hover:underline"
            >
              {expanded ? "閉じる" : "続きを読む"}
            </button>
          )}
        </div>
      )}

      {/* 5-year trend chart */}
      {hasCharts && (
        <div>
          <div className="flex items-baseline justify-between mb-1">
            <div className="text-[10px] text-text-muted uppercase tracking-wider font-semibold">5年推移 — 売上 vs 利益</div>
            <div className="flex items-center gap-3 text-[9px] text-text-muted">
              <span className="inline-flex items-center gap-1"><span className="inline-block w-2 h-2" style={{ background: "#E5EAF4", border: "1px solid #B7C9F0" }} />売上</span>
              <span className="inline-flex items-center gap-1"><span className="inline-block w-2 h-px" style={{ background: "#CC2222", height: 2 }} />利益</span>
            </div>
          </div>
          <DualLineChart revenue={data.revenue_history} profit={data.profit_history} />
        </div>
      )}

      {/* Segment breakdown — twin stacked bars + detail table */}
      {data.has_segment_financials && data.segments.length > 0 && (
        <div className="space-y-4 border-t border-border-light pt-4">
          <div>
            <div className="text-[10px] text-text-muted uppercase tracking-wider font-semibold">事業セグメント構成</div>
            <div className="text-[9px] text-text-muted mt-0.5">
              上が売上構成、下が利益構成。同じ色が同じ事業。利益バーで太くなる事業が利益エンジン、細くなる事業は薄利。
            </div>
          </div>
          <SegmentDualBars segments={data.segments} />
          <div className="pt-3">
            <SegmentTable segments={data.segments} />
          </div>
        </div>
      )}

      {/* Segment placeholder — shown only when XBRL has no segment disclosure */}
      {!data.has_segment_financials && (
        <div className="bg-[#F5F5F3] border border-border-light rounded px-3 py-2 text-[10px] text-text-secondary">
          <span className="font-semibold">セグメント情報</span>：この会社の有報にはセグメント別の売上・利益が十分に開示されていないため、表示できません（単一セグメント報告、またはXBRLのセグメントテーブル未対応）。
        </div>
      )}

      {/* Source footer */}
      {data.source?.title && (
        <div className="text-[9px] text-text-muted font-mono text-right">
          出典: {data.source.title} · 提出日 {data.source.filing_date}
        </div>
      )}
    </div>
  );
}
