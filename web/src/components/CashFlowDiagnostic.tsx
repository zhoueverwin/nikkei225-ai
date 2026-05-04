type Props = {
  operatingCF: number | null;
  investingCF: number | null;
  financingCF: number | null;
  fcf: number | null;
  period: string;
};

function fmt(v: number | null): string {
  if (v == null) return "-";
  const abs = Math.abs(v);
  const sign = v < 0 ? "-" : "";
  if (abs >= 1_000_000) return `${sign}${(abs / 1_000_000).toFixed(0)}百万`;
  if (abs >= 100) return `${sign}${Math.round(abs / 100).toLocaleString()}億`;
  return `${sign}${abs.toLocaleString()}`;
}

function classifyPattern(op: number, inv: number, fin: number): { label: string; desc: string; color: string } {
  const sOp = op >= 0 ? "+" : "-";
  const sInv = inv >= 0 ? "+" : "-";
  const sFin = fin >= 0 ? "+" : "-";
  const key = `${sOp}${sInv}${sFin}`;
  const table: Record<string, { label: string; desc: string; color: string }> = {
    "+--": { label: "優良企業型", desc: "本業で稼いだ現金で投資+還元を行う理想形", color: "#059669" },
    "+-+": { label: "成長企業型", desc: "本業黒字+借入で積極投資する成長フェーズ", color: "#0891B2" },
    "++-": { label: "縮小・再編型", desc: "資産売却で現金化+借入返済。事業縮小傾向", color: "#D97706" },
    "+++": { label: "現金蓄積型", desc: "本業黒字+資産売却+借入全て増加。買収準備などの可能性", color: "#0891B2" },
    "---": { label: "衰退型", desc: "本業赤字+投資停止+借入返済。危険信号", color: "#DC2626" },
    "--+": { label: "危機対応型", desc: "本業赤字を借入でカバー。注意必要", color: "#DC2626" },
    "-+-": { label: "リストラ型", desc: "本業赤字を資産売却+債務圧縮で凌ぐ", color: "#D97706" },
    "-++": { label: "救済型", desc: "本業赤字を資産売却+借入で補填。要注意", color: "#DC2626" },
  };
  return table[key] || { label: "-", desc: "", color: "#64748B" };
}

export default function CashFlowDiagnostic({ operatingCF, investingCF, financingCF, fcf, period }: Props) {
  if (operatingCF == null || investingCF == null || financingCF == null) return null;

  const pattern = classifyPattern(operatingCF, investingCF, financingCF);

  return (
    <div className="mb-3 p-3 bg-surface border border-border-light rounded">
      <div className="flex items-center justify-between mb-2">
        <div className="text-[10px] text-text-muted font-medium">キャッシュフロー診断</div>
        <div className="text-[9px] text-text-muted font-mono">{period}</div>
      </div>

      <div className="flex items-center gap-2 mb-3">
        <span
          className="text-[11px] font-bold px-2 py-0.5 rounded"
          style={{ background: `${pattern.color}15`, color: pattern.color }}
        >
          {pattern.label}
        </span>
        <span className="text-[10px] text-text-secondary">{pattern.desc}</span>
      </div>

      {/* 4-column CF summary */}
      <div className="grid grid-cols-4 gap-2">
        <CFCell label="営業CF" value={operatingCF} desired="positive" />
        <CFCell label="投資CF" value={investingCF} desired="negative" />
        <CFCell label="財務CF" value={financingCF} desired="neutral" />
        <CFCell label="FCF" value={fcf} desired="positive" highlight />
      </div>
    </div>
  );
}

function CFCell({
  label, value, desired, highlight,
}: { label: string; value: number | null; desired: "positive" | "negative" | "neutral"; highlight?: boolean }) {
  if (value == null) {
    return (
      <div className={`text-center py-1.5 border ${highlight ? "border-[#1A1A1A]" : "border-border-light"}`}>
        <div className="text-[9px] text-text-muted">{label}</div>
        <div className="text-[12px] font-mono text-text-muted">-</div>
      </div>
    );
  }
  const positive = value >= 0;
  // Color by whether actual matches desired
  let color = "#374151";
  if (desired === "positive") color = positive ? "#059669" : "#DC2626";
  else if (desired === "negative") color = !positive ? "#059669" : "#D97706";
  else color = "#374151";

  return (
    <div className={`text-center py-1.5 border ${highlight ? "border-[#1A1A1A]" : "border-border-light"}`}>
      <div className="text-[9px] text-text-muted">{label}</div>
      <div className="text-[12px] font-mono font-semibold" style={{ color }}>{fmt(value)}</div>
    </div>
  );
}
