import MetricChartCard, { type ChartSeries } from "./MetricChartCard";
import type { ReportData } from "../types";

type FinPeriod = ReportData["finHistory"][number];
type Edinet = NonNullable<ReportData["edinet"]>;
type Series = { period: string; value: number; label: string }[];

const COL = {
  revenue: "#0891B2",     // cyan
  margin: "#10B981",      // emerald
  opProfit: "#DC2626",    // red
  ordinary: "#E11D48",    // rose
  pretax: "#F59E0B",      // amber
  netIncome: "#2563EB",   // blue
  eps: "#7C3AED",         // violet
  dps: "#D97706",         // amber-dark
  bps: "#6366F1",         // indigo
  equity: "#10B981",      // emerald
  roe: "#059669",         // emerald-dark
  per: "#8B5CF6",         // violet
  totalAssets: "#0284C7", // sky
  cash: "#0D9488",        // teal
  opCF: "#059669",
  invCF: "#7C3AED",
  finCF: "#EA580C",
  fcf: "#1F2937",
};

// ── EDINET period helpers ─────────────────────────────────
const FALLBACK_LABELS = ["4年前", "3年前", "2年前", "前年", "当期"];
function periodOrder(p: string): number {
  if (p.includes("Prior4")) return 0;
  if (p.includes("Prior3")) return 1;
  if (p.includes("Prior2")) return 2;
  if (p.includes("Prior1")) return 3;
  if (p.includes("Current")) return 4;
  return -1;
}
function align(series: Series | undefined): (number | null)[] {
  if (!series) return [null, null, null, null, null];
  const cons: Record<number, number> = {};
  const noncons: Record<number, number> = {};
  for (const { period, value } of series) {
    const o = periodOrder(period);
    if (o < 0 || o > 4) continue;
    const isNon = period.includes("NonConsolidated");
    const target = isNon ? noncons : cons;
    if (!(o in target)) target[o] = value;
  }
  const merged = { ...noncons, ...cons };
  return [0, 1, 2, 3, 4].map(i => (i in merged ? merged[i] : null));
}
function normalizeRatio(arr: (number | null)[]): (number | null)[] {
  return arr.map(v => v == null ? null : (v < 1 && v > -1 ? v * 100 : v));
}

// ── Helpers ─────────────────────────────────
function hasAny(arr: (number | null)[]): boolean {
  return arr.some(v => v != null);
}

// ── Performance dashboard (P&L focus, for 業績 tab) ─────────────────────────────────
export function PerformanceDashboard({ finHistory }: { finHistory: FinPeriod[] }) {
  if (!finHistory || finHistory.length === 0) return null;

  const periods = finHistory.map(p => p.period);
  const rev = finHistory.map(p => p.revenue);
  const opP = finHistory.map(p => p.operatingProfit);
  const ordP = finHistory.map(p => p.ordinaryProfit);
  const ptP = finHistory.map(p => p.pretaxProfit);
  const ni = finHistory.map(p => p.netIncome);
  const opM = finHistory.map(p => p.opMargin);
  const niM = finHistory.map(p => p.niMargin);
  const eps = finHistory.map(p => p.eps);
  const dps = finHistory.map(p => p.dps);

  // 3-tier profit series: prefer 経常 for JP-GAAP, fall back to 税引前 for IFRS
  const hasOrdinary = hasAny(ordP);
  const hasPretax = hasAny(ptP);
  const middleTier: ChartSeries | null = hasOrdinary
    ? { label: "経常利益", values: ordP, color: COL.ordinary }
    : hasPretax
    ? { label: "税引前利益", values: ptP, color: COL.pretax }
    : null;

  const profitSeries: ChartSeries[] = [
    ...(hasAny(opP) ? [{ label: "営業利益", values: opP, color: COL.opProfit }] : []),
    ...(middleTier ? [middleTier] : []),
    { label: "最終利益", values: ni, color: COL.netIncome },
  ];

  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
      {hasAny(rev) && (
        <MetricChartCard
          title="売上高"
          subtitle="収益トップライン"
          periods={periods}
          series={[{ label: "売上高", values: rev, color: COL.revenue }]}
          format="yen"
          emphasize
        />
      )}

      {profitSeries.length >= 1 && (
        <MetricChartCard
          title="利益 (三段階)"
          subtitle={hasOrdinary ? "営業 → 経常 → 最終" : "営業 → 税引前 → 最終"}
          periods={periods}
          series={profitSeries}
          format="yen"
          emphasize
        />
      )}

      {(hasAny(opM) || hasAny(niM)) && (
        <MetricChartCard
          title="利益率"
          subtitle="営業利益率 / 純利益率 (%)"
          periods={periods}
          series={[
            ...(hasAny(opM) ? [{ label: "営業利益率", values: opM, color: COL.opProfit }] : []),
            ...(hasAny(niM) ? [{ label: "純利益率", values: niM, color: COL.netIncome }] : []),
          ]}
          type="line"
          format="ratio"
        />
      )}

      {hasAny(eps) && (
        <MetricChartCard
          title="EPS"
          subtitle="1株当たり利益"
          periods={periods}
          series={[{ label: "EPS", values: eps, color: COL.eps }]}
          format="num"
          unit="円"
        />
      )}

      {hasAny(dps) && (
        <MetricChartCard
          title="1株配当"
          subtitle="年間配当金"
          periods={periods}
          series={[{ label: "配当", values: dps, color: COL.dps }]}
          format="num"
          unit="円"
        />
      )}
    </div>
  );
}

// ── Financial position dashboard (BS + CF focus, for 財務 tab) ─────────────────────────────────
export function FinancialPositionDashboard({
  finHistory, edinet,
}: { finHistory: FinPeriod[]; edinet: Edinet | null }) {
  const hasFin = finHistory && finHistory.length > 0;
  const edPeriods = edinet?.periods && edinet.periods.length === 5 ? edinet.periods : FALLBACK_LABELS;
  const periods = hasFin ? finHistory.map(p => p.period) : edPeriods;

  // From finHistory
  const totalAssets = hasFin ? finHistory.map(p => p.totalAssets) : [null, null, null, null, null];
  const equityRatio = hasFin ? finHistory.map(p => p.equityRatio) : [null, null, null, null, null];
  const bps = hasFin ? finHistory.map(p => p.bps) : [null, null, null, null, null];
  const opCF = hasFin ? finHistory.map(p => p.operatingCF) : [null, null, null, null, null];
  const invCF = hasFin ? finHistory.map(p => p.investingCF) : [null, null, null, null, null];
  const finCF = hasFin ? finHistory.map(p => p.financingCF) : [null, null, null, null, null];
  const fcf = hasFin ? finHistory.map(p => p.fcf) : [null, null, null, null, null];

  // From EDINET — ROE/PER/cash (annual only, not in finHistory)
  const roe = edinet ? normalizeRatio(align(edinet.roe)) : [null, null, null, null, null];
  const per = edinet ? align(edinet.per) : [null, null, null, null, null];
  const cash = edinet ? align(edinet.cashAndEquivalents) : [null, null, null, null, null];
  const netAssets = edinet ? align(edinet.netAssets) : [null, null, null, null, null];

  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
      {/* CF grouped bars with FCF line (on same axis) */}
      {hasAny(opCF) && (
        <MetricChartCard
          title="キャッシュフロー"
          subtitle="営業 / 投資 / 財務CF + FCF"
          periods={periods}
          series={[
            { label: "営業CF", values: opCF, color: COL.opCF },
            { label: "投資CF", values: invCF, color: COL.invCF },
            { label: "財務CF", values: finCF, color: COL.finCF },
          ]}
          format="yen"
          emphasize
        />
      )}

      {hasAny(fcf) && (
        <MetricChartCard
          title="FCF (フリーCF)"
          subtitle="営業CF + 投資CF"
          periods={periods}
          series={[{ label: "FCF", values: fcf, color: COL.fcf }]}
          format="yen"
        />
      )}

      {hasAny(totalAssets) && (
        <MetricChartCard
          title="総資産"
          subtitle="規模の推移"
          periods={periods}
          series={[{ label: "総資産", values: totalAssets, color: COL.totalAssets }]}
          format="yen"
        />
      )}

      {hasAny(netAssets) && (
        <MetricChartCard
          title="純資産"
          subtitle="株主資本の規模"
          periods={edPeriods}
          series={[{ label: "純資産", values: netAssets, color: COL.equity }]}
          format="yen"
        />
      )}

      {hasAny(equityRatio) && (
        <MetricChartCard
          title="自己資本比率"
          subtitle="財務健全性 (%)"
          periods={periods}
          series={[{ label: "自己資本比率", values: equityRatio, color: COL.equity }]}
          type="area"
          format="ratio"
          emphasize
        />
      )}

      {hasAny(roe) && (
        <MetricChartCard
          title="ROE"
          subtitle="株主資本利益率"
          periods={edPeriods}
          series={[{ label: "ROE", values: roe, color: COL.roe }]}
          type="area"
          format="ratio"
          emphasize
        />
      )}

      {hasAny(bps) && (
        <MetricChartCard
          title="BPS"
          subtitle="1株当たり純資産"
          periods={periods}
          series={[{ label: "BPS", values: bps, color: COL.bps }]}
          format="num"
          unit="円"
        />
      )}

      {hasAny(cash) && (
        <MetricChartCard
          title="現金及び現金同等物"
          subtitle="期末残高"
          periods={edPeriods}
          series={[{ label: "現金", values: cash, color: COL.cash }]}
          format="yen"
        />
      )}

      {hasAny(per) && (
        <MetricChartCard
          title="PER"
          subtitle="株価収益率 (倍)"
          periods={edPeriods}
          series={[{ label: "PER", values: per, color: COL.per }]}
          type="line"
          format="num"
          unit="倍"
        />
      )}
    </div>
  );
}
