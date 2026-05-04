type Props = {
  totalAssets: number | null;
  equity: number | null;
  equityRatio: number | null;
};

function fmt(v: number): string {
  if (Math.abs(v) >= 1_000_000_000_000) return `${(v / 1_000_000_000_000).toFixed(2)}兆円`;
  if (Math.abs(v) >= 100_000_000) return `${Math.round(v / 100_000_000).toLocaleString()}億円`;
  if (Math.abs(v) >= 1_000_000) return `${Math.round(v / 1_000_000).toLocaleString()}百万円`;
  return `${v.toLocaleString()}円`;
}

export default function BalanceSheetVisual({ totalAssets, equity, equityRatio }: Props) {
  if (!totalAssets) return null;

  // Derive equity from ratio if not directly given
  let eq = equity;
  if (!eq && equityRatio && equityRatio > 0) {
    const r = equityRatio > 1 ? equityRatio / 100 : equityRatio;
    eq = totalAssets * r;
  }
  if (!eq) return null;

  const debt = Math.max(0, totalAssets - eq);
  const eqPct = (eq / totalAssets) * 100;
  const debtPct = 100 - eqPct;

  // Gauge color for equity ratio: strong (>40%) green, moderate (20-40%) amber, weak (<20%) red
  const gaugeColor = eqPct >= 40 ? "#059669" : eqPct >= 20 ? "#D97706" : "#DC2626";
  const gaugeLabel = eqPct >= 40 ? "健全" : eqPct >= 20 ? "標準" : "要注意";

  return (
    <div className="mb-3 p-3 bg-surface border border-border-light rounded">
      <div className="text-[10px] text-text-muted font-medium mb-2">バランスシート構成</div>

      {/* Horizontal stacked bar: equity | debt = total assets */}
      <div className="flex h-8 w-full overflow-hidden rounded-sm text-[10px] font-mono text-white">
        <div
          style={{ width: `${eqPct}%`, background: "#059669" }}
          className="flex items-center justify-center px-1 overflow-hidden whitespace-nowrap"
          title={`自己資本 ${fmt(eq)}`}
        >
          {eqPct >= 18 ? `自己資本 ${eqPct.toFixed(1)}%` : ""}
        </div>
        <div
          style={{ width: `${debtPct}%`, background: "#64748B" }}
          className="flex items-center justify-center px-1 overflow-hidden whitespace-nowrap"
          title={`負債 ${fmt(debt)}`}
        >
          {debtPct >= 18 ? `負債 ${debtPct.toFixed(1)}%` : ""}
        </div>
      </div>

      {/* Scale labels */}
      <div className="flex justify-between text-[9px] text-text-muted mt-1 font-mono">
        <span>0</span>
        <span>総資産 {fmt(totalAssets)}</span>
      </div>

      {/* Three metric boxes */}
      <div className="grid grid-cols-3 gap-2 mt-3">
        <div className="text-center py-1 border border-border-light">
          <div className="text-[9px] text-text-muted">自己資本</div>
          <div className="text-[13px] font-mono font-semibold" style={{ color: "#059669" }}>{fmt(eq)}</div>
        </div>
        <div className="text-center py-1 border border-border-light">
          <div className="text-[9px] text-text-muted">負債</div>
          <div className="text-[13px] font-mono font-semibold text-text-secondary">{fmt(debt)}</div>
        </div>
        <div className="text-center py-1 border border-border-light">
          <div className="text-[9px] text-text-muted">自己資本比率</div>
          <div className="text-[13px] font-mono font-semibold" style={{ color: gaugeColor }}>
            {eqPct.toFixed(1)}% <span className="text-[9px] font-sans">({gaugeLabel})</span>
          </div>
        </div>
      </div>
    </div>
  );
}
