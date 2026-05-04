import type { ReportData } from "../../types";

type Props = {
  report: ReportData;
};

function fmtRatio(v: number | null | undefined, decimals = 1): string {
  if (v == null) return "-";
  return `${v.toFixed(decimals)}%`;
}

function Chip({ label, value, valueClass }: { label: string; value: string; valueClass?: string }) {
  return (
    <div className="flex flex-col flex-shrink-0 px-3 py-1.5 border-r border-border-light last:border-r-0 min-w-[80px]">
      <span className="text-[9px] text-text-muted uppercase tracking-wider leading-none">{label}</span>
      <span className={`font-mono text-[13px] font-semibold mt-1 leading-none ${valueClass || "text-text-primary"}`}>
        {value}
      </span>
    </div>
  );
}

export default function QuickStatStrip({ report }: Props) {
  const prices = report.prices || [];
  const latestPrice = prices.length ? prices[prices.length - 1].close : null;
  const hist = report.finHistory || [];
  const latest = hist.length ? hist[hist.length - 1] : null;

  const eps = latest?.eps ?? null;
  const bps = latest?.bps ?? null;
  const dps = latest?.dps ?? null;
  const equityRatio = latest?.equityRatio ?? null;
  const opMargin = latest?.opMargin ?? null;
  const totalAssets = latest?.totalAssets ?? null;

  const per = (latestPrice && eps && eps > 0) ? latestPrice / eps : null;
  const pbr = (latestPrice && bps && bps > 0) ? latestPrice / bps : null;
  const divYield = (dps && latestPrice && latestPrice > 0) ? (dps / latestPrice) * 100 : null;

  // ROE from EDINET if we have it, else derive from finHistory (niMargin × asset turnover × leverage)
  let roe: number | null = null;
  if (report.edinet?.roe && report.edinet.roe.length) {
    const consolidated = report.edinet.roe.filter(r => !r.period.includes("NonConsolidated") && r.period.includes("Current"));
    if (consolidated.length) {
      const v = consolidated[0].value;
      roe = v < 1 && v > -1 ? v * 100 : v;
    }
  }
  if (roe == null && latest?.netIncome && latest?.equity && latest.equity > 0) {
    roe = (latest.netIncome / latest.equity) * 100;
  }

  const employees = report.edinet?.employees ?? null;

  const chips: { label: string; value: string; valueClass?: string }[] = [];
  if (per != null) chips.push({ label: "PER", value: `${per.toFixed(1)}倍` });
  if (pbr != null) chips.push({ label: "PBR", value: `${pbr.toFixed(2)}倍` });
  if (roe != null) chips.push({ label: "ROE", value: fmtRatio(roe), valueClass: roe >= 10 ? "text-positive" : roe < 5 ? "text-negative" : "" });
  if (divYield != null) chips.push({ label: "配当利回り", value: fmtRatio(divYield, 2) });
  if (equityRatio != null) {
    const er = equityRatio;
    chips.push({
      label: "自己資本比率",
      value: fmtRatio(er),
      valueClass: er >= 40 ? "text-positive" : er < 20 ? "text-negative" : "",
    });
  }
  if (opMargin != null) chips.push({ label: "営業利益率", value: fmtRatio(opMargin) });
  if (totalAssets != null) {
    const t = totalAssets;
    const v = t >= 1e12 ? `${(t / 1e12).toFixed(2)}兆` : t >= 1e8 ? `${Math.round(t / 1e8).toLocaleString()}億` : `${Math.round(t).toLocaleString()}`;
    chips.push({ label: "総資産", value: v });
  }
  if (employees != null) chips.push({ label: "従業員数", value: `${employees.toLocaleString()}人` });

  if (chips.length === 0) return null;

  return (
    <div className="flex overflow-x-auto scrollbar-hide bg-surface border border-border-light rounded mb-4">
      {chips.map((c, i) => <Chip key={i} {...c} />)}
    </div>
  );
}
