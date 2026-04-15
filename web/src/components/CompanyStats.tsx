// Fiscal.ai-inspired company statistics card
// 3-column layout: Profile / Valuation / Growth + Margins row

type Props = {
  code: string;
  name: string;
  sector: string;
  financials: any;
  prices?: { date: string; close: number }[];
  finHistory?: any[];
  edinet?: { employees?: number | null; description?: string } | null;
};

function fmtYen(v: number | null | undefined, unit: number = 1_000_000): string {
  if (v == null) return "-";
  const yen = v * unit;
  if (Math.abs(yen) >= 1_000_000_000_000) return `${(yen / 1_000_000_000_000).toFixed(2)}兆`;
  if (Math.abs(yen) >= 100_000_000) return `${Math.round(yen / 100_000_000).toLocaleString()}億`;
  return `${Math.round(yen / 1_000_000).toLocaleString()}百万`;
}

function fmtPct(v: number | null | undefined, decimals: number = 1): string {
  if (v == null) return "-";
  return `${v.toFixed(decimals)}%`;
}

function fmtNum(v: number | null | undefined): string {
  if (v == null) return "-";
  return v.toLocaleString();
}

function computeCAGR(history: any[], field: "revenue" | "netIncome" | "eps", years: number): number | null {
  if (!history || history.length < years + 1) return null;
  const sorted = [...history].sort((a, b) => (a.period || "").localeCompare(b.period || ""));
  // Get oldest and most recent
  const recent = sorted[sorted.length - 1];
  const old = sorted[Math.max(0, sorted.length - 1 - years)];
  if (!recent || !old) return null;
  const recentVal = recent[field];
  const oldVal = old[field];
  if (!recentVal || !oldVal || oldVal === 0) return null;
  if ((recentVal > 0) !== (oldVal > 0)) return null; // sign change
  const cagr = (Math.pow(Math.abs(recentVal) / Math.abs(oldVal), 1 / years) - 1) * 100;
  return cagr;
}

export default function CompanyStats({ name, sector, financials, prices, finHistory, edinet }: Props) {
  const fd = financials || {};
  const pl = fd.pl || {};
  const bs = fd.bs || {};
  const ps = fd.per_share || {};

  const revenue = pl.revenue?.current;
  const opProfit = pl.operating_profit?.current;
  const netIncome = pl.net_income?.current;
  const equity = bs.equity?.current;
  const equityRatio = bs.equity_ratio?.current;
  const eps = ps.eps?.current;
  const bps = ps.bps?.current;

  // Latest stock price
  const latestPrice = prices && prices.length > 0 ? prices[prices.length - 1].close : null;

  // Margins
  const opMargin = (revenue && opProfit) ? (opProfit / revenue) * 100 : null;
  const niMargin = (revenue && netIncome) ? (netIncome / revenue) * 100 : null;

  // Valuation (TTM-ish)
  const per = (latestPrice && eps && eps > 0) ? latestPrice / eps : null;
  const pbr = (latestPrice && bps && bps > 0) ? latestPrice / bps : null;
  const roe = (netIncome && equity && equity > 0) ? (netIncome / equity) * 100 * 2 : null; // *2 because Q2 is half-year

  // Growth (CAGR from history)
  const rev3yr = computeCAGR(finHistory || [], "revenue", 3);
  const ni3yr = computeCAGR(finHistory || [], "netIncome", 3);
  const eps3yr = computeCAGR(finHistory || [], "eps", 3);

  return (
    <div className="bg-bg border border-border-light rounded-lg overflow-hidden mb-3">
      <div className="px-3 py-2 bg-surface border-b border-border-light">
        <span className="text-[10px] text-accent font-medium uppercase tracking-wider">企業概要</span>
      </div>

      {/* Description (if available from EDINET) */}
      {edinet?.description && (
        <div className="px-3 py-2 border-b border-border-light">
          <p className="text-[11px] text-text-secondary leading-relaxed line-clamp-3">
            {edinet.description.replace(/^\d+【.+?】/, "").trim()}
          </p>
        </div>
      )}

      {/* 3-column stats grid */}
      <div className="grid grid-cols-1 sm:grid-cols-3 divide-y sm:divide-y-0 sm:divide-x divide-border-light">
        {/* Profile column */}
        <div className="p-3">
          <div className="text-[10px] font-semibold text-text-muted uppercase tracking-wider mb-2">プロフィール</div>
          <dl className="space-y-1.5">
            {[
              ["企業名", name],
              ["セクター", sector],
              ["時価総額", "-"],  // not computed yet
              ["売上高", fmtYen(revenue) + "円"],
              ["従業員数", edinet?.employees ? `${edinet.employees.toLocaleString()}人` : "-"],
            ].map(([k, v]) => (
              <div key={k} className="flex justify-between text-[11px]">
                <dt className="text-text-muted">{k}</dt>
                <dd className="font-mono text-right truncate ml-2">{v}</dd>
              </div>
            ))}
          </dl>
        </div>

        {/* Valuation column */}
        <div className="p-3">
          <div className="text-[10px] font-semibold text-text-muted uppercase tracking-wider mb-2">バリュエーション</div>
          <dl className="space-y-1.5">
            {[
              ["PER", per ? `${per.toFixed(1)}倍` : "-"],
              ["PBR", pbr ? `${pbr.toFixed(2)}倍` : "-"],
              ["ROE", fmtPct(roe)],
              ["EPS", eps ? `${fmtNum(Math.round(eps))}円` : "-"],
              ["BPS", bps ? `${fmtNum(Math.round(bps))}円` : "-"],
            ].map(([k, v]) => (
              <div key={k} className="flex justify-between text-[11px]">
                <dt className="text-text-muted">{k}</dt>
                <dd className="font-mono text-right">{v}</dd>
              </div>
            ))}
          </dl>
        </div>

        {/* Growth column */}
        <div className="p-3">
          <div className="text-[10px] font-semibold text-text-muted uppercase tracking-wider mb-2">成長率 (CAGR)</div>
          <dl className="space-y-1.5">
            {[
              ["売上高 3年", fmtPct(rev3yr)],
              ["最終利益 3年", fmtPct(ni3yr)],
              ["EPS 3年", fmtPct(eps3yr)],
              ["売上高 YoY", pl.revenue?.yoy_pct != null ? fmtPct(pl.revenue.yoy_pct) : "-"],
              ["最終利益 YoY", pl.net_income?.yoy_pct != null ? fmtPct(pl.net_income.yoy_pct) : "-"],
            ].map(([k, v]) => {
              const numVal = typeof v === "string" && v.includes("%") ? parseFloat(v) : null;
              const colorClass = numVal != null && numVal > 0 ? "text-positive" : numVal != null && numVal < 0 ? "text-negative" : "";
              return (
                <div key={k} className="flex justify-between text-[11px]">
                  <dt className="text-text-muted">{k}</dt>
                  <dd className={`font-mono text-right ${colorClass}`}>{v}</dd>
                </div>
              );
            })}
          </dl>
        </div>
      </div>

      {/* Margins row */}
      <div className="px-3 py-2 border-t border-border-light bg-surface/50">
        <div className="flex flex-wrap gap-x-6 gap-y-1 text-[11px]">
          <span className="text-[10px] font-semibold text-text-muted uppercase tracking-wider mr-2 self-center">マージン</span>
          {[
            ["営業利益率", opMargin],
            ["最終利益率", niMargin],
            ["自己資本比率", equityRatio],
          ].map(([k, v]) => (
            <span key={k as string} className="flex gap-1.5">
              <span className="text-text-muted">{k}</span>
              <span className="font-mono font-medium">{v != null ? fmtPct(v as number) : "-"}</span>
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}
