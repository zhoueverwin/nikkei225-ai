import { useEffect, useState } from "react";
import { API } from "../utils";

type BreadthData = {
  advance_decline: { advances: number; declines: number; unchanged: number; ratio_25d: number | null; ratio_25d_signal: string | null };
  new_highs_lows: { new_highs_52w: number; new_lows_52w: number };
  top10_contribution: { top10_cap_share_pct: number | null; top10_share_of_move_pct: number | null };
  universe_size: number;
};

type FlowsData = {
  weeks: { week: string; flows: { individual: number | null; corporate: number | null; trust_bank: number | null; investment_trust: number | null; foreign: number | null } }[];
  latest?: { week: string; flows: { individual: number | null; foreign: number | null } };
};

// ── Tooltip (hover-reveal info icon) ──
function InfoTip({ text, align = "left" }: { text: string; align?: "left" | "right" }) {
  const positionClass = align === "right" ? "right-0" : "left-0";
  return (
    <span className="relative group inline-flex items-center ml-1 align-middle">
      <span className="w-3 h-3 rounded-full bg-text-muted/20 text-text-secondary text-[8px] font-bold flex items-center justify-center hover:bg-text-muted/40 transition-colors">?</span>
      <span className={`absolute bottom-full ${positionClass} mb-1 w-60 bg-[#1A1A1A] text-white text-[10px] leading-relaxed rounded px-2.5 py-2 opacity-0 group-hover:opacity-100 pointer-events-none transition-opacity z-50 shadow-xl whitespace-normal`}>
        {text}
      </span>
    </span>
  );
}

// ── Helpers ──
function fmtOku(v: number | null): string {
  if (v == null) return "—";
  const abs = Math.abs(v);
  const sign = v > 0 ? "+" : v < 0 ? "−" : "";
  if (abs >= 10000) return `${sign}${(abs / 10000).toFixed(1)}兆円`;
  return `${sign}${abs.toLocaleString()}億円`;
}
function pctClr(v: number | null): string {
  if (v == null) return "text-text-muted";
  return v > 0 ? "text-positive" : v < 0 ? "text-negative" : "text-text-muted";
}

// ── Card 1: Market Breadth ──
function MarketBreadthCard({ data }: { data: BreadthData | null }) {
  if (!data) return <div className="py-6 text-center text-[11px] text-text-muted">読み込み中...</div>;

  const ad = data.advance_decline;
  const nh = data.new_highs_lows;
  const t10 = data.top10_contribution;
  const ratioSignalColor =
    ad.ratio_25d == null ? "" :
    ad.ratio_25d >= 120 ? "text-positive" :
    ad.ratio_25d <= 80 ? "text-negative" : "text-text-secondary";
  const ratio = ad.ratio_25d || 0;
  // Gauge position: 70-130 range mapped to 0-100
  const gaugePos = Math.max(0, Math.min(100, ((ratio - 70) / 60) * 100));
  const adTotal = ad.advances + ad.declines + ad.unchanged;
  const advPct = (ad.advances / adTotal) * 100;
  const decPct = (ad.declines / adTotal) * 100;

  return (
    <div className="bg-surface border border-border-light rounded p-3">
      <div className="flex items-center gap-1.5 mb-3">
        <span className="text-[11px]">📊</span>
        <h3 className="text-[11px] font-semibold">市場幅 (Market Breadth)</h3>
        <InfoTip text="指数の値動きが「幅広く」参加しているか、一部の大型株に偏っているかを測る指標群。出来高とは別物で、225銘柄のうち何社が動いたかに注目します。" />
      </div>

      {/* 騰落レシオ gauge */}
      <div className="mb-3">
        <div className="flex items-baseline justify-between mb-1">
          <span className="text-[10px] text-text-muted inline-flex items-center">
            騰落レシオ (25日)
            <InfoTip text="過去25営業日の「値上がり銘柄数合計÷値下がり銘柄数合計×100」。120以上は買われすぎ（過熱）、80以下は売られすぎ（割安反転候補）の目安。日本の短期需給指標として広く使われます。" />
          </span>
          <span className={`text-[9px] font-semibold ${ratioSignalColor}`}>{ad.ratio_25d_signal || "—"}</span>
        </div>
        <div className="flex items-baseline gap-2 mb-1.5">
          <span className={`font-mono text-[22px] font-bold leading-none ${ratioSignalColor}`}>
            {ad.ratio_25d != null ? ad.ratio_25d.toFixed(1) : "—"}
          </span>
        </div>
        {/* Gauge */}
        <div className="relative h-3 bg-gradient-to-r from-[#1A55C8] via-[#E5E5E3] to-[#CC2222] rounded-sm overflow-hidden">
          {/* Tick markers */}
          <div className="absolute top-0 bottom-0 w-px bg-white/50" style={{ left: "16.7%" }} />
          <div className="absolute top-0 bottom-0 w-px bg-white/50" style={{ left: "50%" }} />
          <div className="absolute top-0 bottom-0 w-px bg-white/50" style={{ left: "83.3%" }} />
          {/* Current position indicator */}
          <div
            className="absolute top-0 bottom-0 w-0.5 bg-[#1A1A1A]"
            style={{ left: `calc(${gaugePos}% - 1px)` }}
          />
        </div>
        <div className="flex justify-between text-[8px] text-text-muted font-mono mt-0.5">
          <span>70 売られすぎ</span><span>100</span><span>130 過熱</span>
        </div>
      </div>

      {/* Today's A/D */}
      <div className="mb-3">
        <div className="text-[10px] text-text-muted mb-1 inline-flex items-center">
          本日の値上がり / 値下がり
          <InfoTip text="225銘柄のうち、本日上昇した社数と下落した社数。例えば180社上昇・45社下落なら全面高、120社上昇・105社下落なら一部銘柄だけが指数を動かしている可能性。" />
        </div>
        <div className="flex h-4 rounded-sm overflow-hidden">
          <div style={{ width: `${advPct}%`, background: "#CC2222" }} className="flex items-center justify-center text-[9px] text-white font-bold">
            {advPct > 12 && `${ad.advances}`}
          </div>
          {ad.unchanged > 0 && (
            <div style={{ width: `${(ad.unchanged / adTotal) * 100}%`, background: "#E5E5E3" }} />
          )}
          <div style={{ width: `${decPct}%`, background: "#1A55C8" }} className="flex items-center justify-center text-[9px] text-white font-bold">
            {decPct > 12 && `${ad.declines}`}
          </div>
        </div>
        <div className="flex justify-between text-[9px] font-mono mt-0.5">
          <span className="text-[#CC2222]">{ad.advances}社 上昇</span>
          <span className="text-text-muted">変わらず {ad.unchanged}</span>
          <span className="text-[#1A55C8]">{ad.declines}社 下落</span>
        </div>
      </div>

      {/* New highs/lows + Top-10 concentration */}
      <div className="grid grid-cols-2 gap-2 text-[10px]">
        <div className="border border-border-light rounded p-2">
          <div className="text-text-muted text-[9px] mb-0.5 inline-flex items-center">
            52週 新高値 / 新安値
            <InfoTip text="過去52週（約1年）の最高値・最安値を本日更新した銘柄数。新高値が多い＝上昇トレンドが健全、新安値が多い＝下降圧力や相場の分配局面を示唆します。" />
          </div>
          <div className="flex items-baseline gap-2">
            <span className="font-mono font-bold text-[15px] text-[#CC2222]">{nh.new_highs_52w}</span>
            <span className="text-text-muted">/</span>
            <span className="font-mono font-bold text-[15px] text-[#1A55C8]">{nh.new_lows_52w}</span>
          </div>
        </div>
        <div className="border border-border-light rounded p-2">
          <div className="text-text-muted text-[9px] mb-0.5 inline-flex items-center">
            Top-10 寄与度
            <InfoTip text="時価総額上位10銘柄が本日の指数変動に占める寄与率。例えば指数+1%のうち80%が上位10社由来なら「狭い（narrow）」相場で持続性が弱い可能性。50%前後なら幅広い参加の健全な動き。" align="right" />
          </div>
          <div className="font-mono font-bold text-[15px]">
            {t10.top10_share_of_move_pct != null ? `${t10.top10_share_of_move_pct > 0 ? "+" : ""}${t10.top10_share_of_move_pct.toFixed(1)}%` : "—"}
          </div>
          <div className="text-[8px] text-text-muted mt-0.5">時価総額比 {t10.top10_cap_share_pct}%</div>
        </div>
      </div>
    </div>
  );
}

// ── Card 2: Investor Flows (all types) ──
type InvestorKey = "foreign" | "individual" | "trust_bank" | "investment_trust" | "corporate";

const INVESTOR_TYPES: { key: InvestorKey; label: string; short: string; color: string; tip: string }[] = [
  { key: "foreign",           label: "海外投資家",  short: "海外", color: "#CC2222", tip: "外国法人＋外国個人。売買代金の約60%を占める最重要プレーヤー。" },
  { key: "individual",        label: "個人投資家",  short: "個人", color: "#F59E0B", tip: "国内の個人投資家。短期売買が多く、海外の逆張りになりやすい。" },
  { key: "trust_bank",        label: "信託銀行",    short: "信託", color: "#8B5CF6", tip: "年金・投資信託の受託機関。GPIFリバランスの窓口。" },
  { key: "investment_trust",  label: "投資信託",    short: "投信", color: "#06B6D4", tip: "国内の投資信託（ファンド）。国内機関投資家の代表指標。" },
  { key: "corporate",         label: "事業法人",    short: "事法", color: "#6B7280", tip: "上場企業の自社株買い・持ち合い解消が主体。" },
];

function streak(reversed: FlowsData["weeks"], key: InvestorKey): { count: number; dir: "buy" | "sell" | null } {
  let count = 0; let dir: "buy" | "sell" | null = null;
  for (let i = reversed.length - 1; i >= 0; i--) {
    const v = reversed[i].flows[key];
    if (v == null) break;
    const d = v > 0 ? "buy" : v < 0 ? "sell" : null;
    if (d == null) break;
    if (dir == null) { dir = d; count = 1; }
    else if (dir === d) count++;
    else break;
  }
  return { count, dir };
}

function ForeignFlowsCard({ data }: { data: FlowsData | null }) {
  const [activeKey, setActiveKey] = useState<InvestorKey>("foreign");

  if (!data) return <div className="py-6 text-center text-[11px] text-text-muted">読み込み中...</div>;
  if (!data.weeks?.length) return <div className="py-6 text-center text-[11px] text-text-muted">フローデータなし</div>;

  const reversed = [...data.weeks].reverse();
  const latest = reversed[reversed.length - 1];
  const active = INVESTOR_TYPES.find(t => t.key === activeKey)!;

  const values = reversed.map(w => w.flows[activeKey]).filter((v): v is number => v != null);
  const absMax = Math.max(...values.map(Math.abs), 1);
  const latestVal = latest?.flows?.[activeKey] ?? null;
  const { count: streakCount, dir: streakDir } = streak(reversed, activeKey);
  const trendLabel = streakDir === "buy" ? `${streakCount}週連続 買い越し` : streakDir === "sell" ? `${streakCount}週連続 売り越し` : "方向性なし";

  // Latest week summary row (all types)
  const latestWeekLabel = latest?.week?.match(/\d+\/\d+\s*-\s*\d+\/\d+/)?.[0] || latest?.week?.match(/\d+\/\d+/)?.[0] || "";

  return (
    <div className="bg-surface border border-border-light rounded p-3">
      <div className="flex items-center gap-1.5 mb-2">
        <span className="text-[11px]">📊</span>
        <h3 className="text-[11px] font-semibold">投資部門別フロー (週次)</h3>
        <InfoTip text="JPXが毎週公表する「投資部門別売買状況」。買い金額−売り金額のネット値（億円）。＋赤＝買い越し、−青＝売り越し。" />
        <span className="text-[9px] text-text-muted ml-auto">JPX</span>
      </div>

      {/* Investor type tabs */}
      <div className="flex gap-0.5 mb-3 flex-wrap">
        {INVESTOR_TYPES.map(t => (
          <button
            key={t.key}
            onClick={() => setActiveKey(t.key)}
            title={t.tip}
            className={`px-2 py-0.5 rounded text-[9px] font-bold transition-colors ${
              activeKey === t.key
                ? "text-white"
                : "bg-surface-dim text-text-muted hover:text-text-secondary"
            }`}
            style={activeKey === t.key ? { background: t.color } : {}}
          >
            {t.short}
          </button>
        ))}
      </div>

      {/* Latest big number */}
      <div className="mb-2">
        <div className="text-[9px] text-text-muted mb-0.5">{active.label} — 最新週ネット</div>
        <div className="flex items-baseline gap-2">
          <span className="font-mono text-[20px] font-bold leading-none" style={{ color: latestVal == null ? "#9CA3AF" : latestVal >= 0 ? "#CC2222" : "#2563EB" }}>
            {fmtOku(latestVal)}
          </span>
          <span className="text-[9px] font-semibold" style={{ color: streakDir === "buy" ? "#CC2222" : streakDir === "sell" ? "#2563EB" : "#9CA3AF" }}>
            {trendLabel}
          </span>
        </div>
        <div className="text-[8px] text-text-muted font-mono mt-0.5">{latest?.week || ""}</div>
      </div>

      {/* Bar chart */}
      <div className="mb-3">
        <div className="text-[9px] text-text-muted mb-1">直近 {reversed.length} 週の推移</div>
        <div className="flex items-center gap-0.5 h-[56px]">
          {reversed.map((w, i) => {
            const v = w.flows[activeKey];
            if (v == null) return <div key={i} className="flex-1 bg-[#F5F5F3] rounded-sm h-1 self-center" />;
            const h = Math.max(2, (Math.abs(v) / absMax) * 48);
            const color = v > 0 ? active.color : "#2563EB";
            const title = `${w.week.match(/\d+\/\d+/)?.[0] || ""}: ${fmtOku(v)}`;
            return (
              <div key={i} className="flex-1 flex flex-col items-center justify-center h-full relative group" title={title}>
                {v > 0
                  ? <div style={{ height: h, background: color, marginTop: "auto" }} className="w-full rounded-sm" />
                  : <div style={{ height: h, background: color, marginBottom: "auto" }} className="w-full rounded-sm" />
                }
              </div>
            );
          })}
        </div>
        <div className="flex justify-between text-[8px] text-text-muted font-mono mt-0.5">
          <span>{reversed[0]?.week.match(/\d+\/\d+/)?.[0] || ""}</span>
          <span>{reversed[reversed.length - 1]?.week.match(/\d+\/\d+/)?.[0] || ""}</span>
        </div>
      </div>

      {/* Latest week: all types summary */}
      <div className="border-t border-border-light pt-2">
        <div className="text-[9px] text-text-muted mb-1.5">最新週 全部門比較 {latestWeekLabel && <span className="font-mono">({latestWeekLabel})</span>}</div>
        <div className="space-y-1">
          {INVESTOR_TYPES.map(t => {
            const v = latest?.flows?.[t.key] ?? null;
            const pct = v != null ? Math.abs(v) / Math.max(...INVESTOR_TYPES.map(x => Math.abs(latest?.flows?.[x.key] ?? 0)), 1) : 0;
            return (
              <div key={t.key} className="flex items-center gap-2">
                <span className="text-[9px] w-12 shrink-0" style={{ color: t.color }}>{t.short}</span>
                <div className="flex-1 h-3 bg-surface-dim rounded-sm overflow-hidden relative">
                  {v != null && (
                    <div
                      className="absolute top-0 h-full rounded-sm"
                      style={{
                        width: `${pct * 100}%`,
                        background: v >= 0 ? t.color : "#2563EB",
                        opacity: 0.8,
                        [v >= 0 ? "left" : "right"]: 0,
                      }}
                    />
                  )}
                </div>
                <span className="font-mono text-[9px] w-16 text-right shrink-0" style={{ color: v == null ? "#9CA3AF" : v >= 0 ? "#CC2222" : "#2563EB" }}>
                  {fmtOku(v)}
                </span>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

// ── Card 3: GPIF Portfolio ──
type GpifAsset = { aum_oku: number; aum_trillion: number; actual_pct: number; target_pct: number; deviation_pct: number };
type GpifData = {
  latest: {
    as_of: string;
    total_aum_trillion: number;
    quarterly_return_pct: number | null;
    assets: Record<string, GpifAsset>;
  };
  history: Array<{ as_of: string; assets: Record<string, GpifAsset>; quarterly_return_pct: number | null }>;
};

const GPIF_ASSETS: { key: string; label: string; short: string; color: string }[] = [
  { key: "国内株式", label: "国内株式", short: "国内株", color: "#CC2222" },
  { key: "外国株式", label: "外国株式", short: "外国株", color: "#F59E0B" },
  { key: "国内債券", label: "国内債券", short: "国内債", color: "#2563EB" },
  { key: "外国債券", label: "外国債券", short: "外国債", color: "#8B5CF6" },
];

function GpifCard({ data }: { data: GpifData | null }) {
  if (!data) return <div className="py-6 text-center text-[11px] text-text-muted">読み込み中...</div>;

  const { latest, history } = data;
  const domStock = latest.assets["国内株式"];
  const devSignal = domStock
    ? domStock.deviation_pct > 1.5 ? { label: "売り圧力", color: "#2563EB" }
      : domStock.deviation_pct < -1.5 ? { label: "買い圧力", color: "#CC2222" }
      : { label: "中立", color: "#6B7280" }
    : null;

  return (
    <div className="bg-surface border border-border-light rounded p-3">
      <div className="flex items-center gap-1.5 mb-2">
        <span className="text-[11px]">🏛</span>
        <h3 className="text-[11px] font-semibold">GPIF ポートフォリオ</h3>
        <InfoTip text="年金積立金管理運用独立行政法人（GPIF）の運用資産配分。約295兆円の資産を4資産各25%の基本ポートフォリオで運用。国内株式が25%を大幅に下回ると買い圧力、上回ると売り圧力が発生します。" />
        <span className="text-[9px] text-text-muted ml-auto">{latest.as_of} 末現在</span>
      </div>

      {/* AUM + return summary */}
      <div className="flex items-center gap-4 mb-3">
        <div>
          <div className="text-[9px] text-text-muted">運用資産額</div>
          <div className="font-mono text-[16px] font-bold">{latest.total_aum_trillion?.toFixed(1)}兆円</div>
        </div>
        {latest.quarterly_return_pct != null && (
          <div>
            <div className="text-[9px] text-text-muted">当期収益率</div>
            <div className={`font-mono text-[14px] font-bold ${latest.quarterly_return_pct >= 0 ? "text-positive" : "text-negative"}`}>
              {latest.quarterly_return_pct >= 0 ? "+" : ""}{latest.quarterly_return_pct}%
            </div>
          </div>
        )}
        {devSignal && domStock && (
          <div className="ml-auto text-right">
            <div className="text-[9px] text-text-muted">国内株式シグナル</div>
            <div className="text-[11px] font-bold" style={{ color: devSignal.color }}>{devSignal.label}</div>
            <div className="text-[8px] text-text-muted font-mono">
              {domStock.actual_pct}% (目標{domStock.target_pct}%, {domStock.deviation_pct >= 0 ? "+" : ""}{domStock.deviation_pct}%)
            </div>
          </div>
        )}
      </div>

      {/* Allocation bars: actual vs target */}
      <div className="space-y-1.5 mb-3">
        {GPIF_ASSETS.map(a => {
          const asset = latest.assets[a.key];
          if (!asset) return null;
          const dev = asset.deviation_pct;
          return (
            <div key={a.key}>
              <div className="flex items-center justify-between mb-0.5">
                <span className="text-[9px] font-medium" style={{ color: a.color }}>{a.short}</span>
                <div className="flex items-center gap-2 text-[9px] font-mono">
                  <span className="text-text-secondary">{asset.actual_pct}%</span>
                  <span className="text-text-muted">目標{asset.target_pct}%</span>
                  <span style={{ color: dev > 0 ? "#2563EB" : dev < 0 ? "#CC2222" : "#6B7280" }}>
                    {dev >= 0 ? "+" : ""}{dev}%
                  </span>
                </div>
              </div>
              <div className="relative h-3 bg-surface-dim rounded-sm overflow-hidden">
                {/* target line */}
                <div className="absolute top-0 bottom-0 w-px bg-[#1A1A1A]/30 z-10" style={{ left: `${asset.target_pct}%` }} />
                {/* actual bar */}
                <div className="h-full rounded-sm" style={{ width: `${asset.actual_pct}%`, background: a.color, opacity: 0.7 }} />
              </div>
            </div>
          );
        })}
      </div>

      {/* Historical 国内株式 allocation trend */}
      {history.length > 1 && (
        <div className="border-t border-border-light pt-2">
          <div className="text-[9px] text-text-muted mb-1">国内株式 配分推移 (過去 {history.length} 四半期)</div>
          <div className="flex items-end gap-0.5 h-[36px]">
            {history.map((h, i) => {
              const pct = h.assets["国内株式"]?.actual_pct ?? null;
              if (pct == null) return <div key={i} className="flex-1 bg-surface-dim rounded-sm" />;
              const barH = ((pct - 20) / 10) * 32; // scale 20-30% range
              const dev = pct - 25;
              const color = dev > 1 ? "#2563EB" : dev < -1 ? "#CC2222" : "#6B7280";
              return (
                <div key={i} className="flex-1 flex flex-col justify-end" title={`${h.as_of}: ${pct}%`}>
                  <div style={{ height: Math.max(2, barH), background: color, opacity: 0.7 }} className="w-full rounded-sm" />
                </div>
              );
            })}
          </div>
          <div className="flex justify-between text-[8px] text-text-muted font-mono mt-0.5">
            <span>{history[0]?.as_of}</span>
            <span>25%目標</span>
            <span>{history[history.length - 1]?.as_of}</span>
          </div>
        </div>
      )}
    </div>
  );
}

// ── Main component ──
export default function MarketIntelligence() {
  const [breadth, setBreadth] = useState<BreadthData | null>(null);
  const [flows, setFlows] = useState<FlowsData | null>(null);
  const [gpif, setGpif] = useState<GpifData | null>(null);

  useEffect(() => {
    let cancelled = false;
    const sym = encodeURIComponent("^N225");
    fetch(`${API}/api/index/${sym}/breadth`).then(r => r.ok ? r.json() : null).catch(() => null)
      .then(d => { if (!cancelled) setBreadth(d); });
    fetch(`${API}/api/index/${sym}/flows`).then(r => r.ok ? r.json() : null).catch(() => null)
      .then(d => { if (!cancelled) setFlows(d); });
    fetch(`${API}/api/market/gpif`).then(r => r.ok ? r.json() : null).catch(() => null)
      .then(d => { if (!cancelled) setGpif(d); });
    return () => { cancelled = true; };
  }, []);

  return (
    <div className="mb-4">
      <div className="flex items-center gap-2 mb-3 border-b-2 border-[#1A1A1A] pb-1.5">
        <span className="text-[13px]">📡</span>
        <h2 className="text-[13px] font-semibold">マーケット・インテリジェンス</h2>
        <span className="text-[9px] text-text-muted">市場幅 · 需給フロー · GPIF</span>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
        <MarketBreadthCard data={breadth} />
        <ForeignFlowsCard data={flows} />
        <GpifCard data={gpif} />
      </div>
    </div>
  );
}
