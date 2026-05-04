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

// ── Card 2: Foreign Investor Flows ──
function ForeignFlowsCard({ data }: { data: FlowsData | null }) {
  if (!data) return <div className="py-6 text-center text-[11px] text-text-muted">読み込み中...</div>;
  if (!data.weeks?.length) return <div className="py-6 text-center text-[11px] text-text-muted">フローデータなし</div>;

  const reversed = [...data.weeks].reverse();  // oldest → newest
  const values = reversed.map(w => w.flows.foreign).filter((v): v is number => v != null);
  if (!values.length) return <div className="py-6 text-center text-[11px] text-text-muted">海外投資家データなし</div>;

  const absMax = Math.max(...values.map(Math.abs));
  const latest = reversed[reversed.length - 1];
  const latestForeign = latest?.flows?.foreign ?? null;

  // Trend summary: consecutive weeks of same direction
  let streak = 0;
  let streakDir: "buy" | "sell" | null = null;
  for (let i = reversed.length - 1; i >= 0; i--) {
    const v = reversed[i].flows.foreign;
    if (v == null) break;
    const dir = v > 0 ? "buy" : v < 0 ? "sell" : null;
    if (dir == null) break;
    if (streakDir == null) { streakDir = dir; streak = 1; }
    else if (streakDir === dir) streak++;
    else break;
  }
  const trendLabel = streakDir === "buy"
    ? `${streak}週連続 買い越し`
    : streakDir === "sell"
    ? `${streak}週連続 売り越し`
    : "混在";

  return (
    <div className="bg-surface border border-border-light rounded p-3">
      <div className="flex items-center gap-1.5 mb-3">
        <span className="text-[11px]">🌏</span>
        <h3 className="text-[11px] font-semibold">海外投資家フロー (週次)</h3>
        <InfoTip text="JPXが毎週木曜に公表する「投資部門別売買状況」のうち、海外投資家（法人＋個人）の週次ネット売買額。日本株売買代金の約6割を占めるため、日経225の方向性を左右する最重要需給指標です。" />
        <span className="text-[9px] text-text-muted ml-auto">JPX 投資部門別売買状況</span>
      </div>

      {/* Latest-week big number */}
      <div className="mb-3">
        <div className="text-[10px] text-text-muted mb-0.5 inline-flex items-center">
          最新週の海外投資家 差引き
          <InfoTip text="買い金額から売り金額を引いたネット値。＋（赤・買い越し）＝海外勢が日本株を買い増している、−（青・売り越し）＝資金流出。数週連続の同方向は明確なトレンドを示します。" />
        </div>
        <div className="flex items-baseline gap-2">
          <span className={`font-mono text-[22px] font-bold leading-none ${pctClr(latestForeign)}`}>
            {fmtOku(latestForeign)}
          </span>
          <span className={`text-[10px] font-semibold ${streakDir === "buy" ? "text-positive" : streakDir === "sell" ? "text-negative" : "text-text-muted"}`}>
            {trendLabel}
          </span>
        </div>
        <div className="text-[8px] text-text-muted font-mono mt-0.5">{latest?.week || ""}</div>
      </div>

      {/* Bar chart of last 8 weeks */}
      <div>
        <div className="text-[9px] text-text-muted mb-1">直近 {reversed.length} 週の推移</div>
        <div className="flex items-end gap-0.5 h-[60px]">
          {reversed.map((w, i) => {
            const v = w.flows.foreign;
            if (v == null) return <div key={i} className="flex-1 bg-[#F5F5F3] rounded-sm" />;
            const h = (Math.abs(v) / absMax) * 52;
            const color = v > 0 ? "#CC2222" : "#1A55C8";
            return (
              <div key={i} className="flex-1 flex flex-col items-center justify-end relative group" title={`${w.week}: ${fmtOku(v)}`}>
                {v > 0 ? (
                  <div style={{ height: h, background: color }} className="w-full rounded-sm" />
                ) : (
                  <div style={{ height: h, background: color, marginTop: "auto" }} className="w-full rounded-sm" />
                )}
              </div>
            );
          })}
        </div>
        <div className="flex justify-between text-[8px] text-text-muted font-mono mt-1">
          <span>{reversed[0]?.week.match(/\d+\/\d+/)?.[0] || ""}</span>
          <span>{reversed[reversed.length - 1]?.week.match(/\d+\/\d+/)?.[0] || ""}</span>
        </div>
      </div>
    </div>
  );
}

// ── Main component ──
export default function MarketIntelligence() {
  const [breadth, setBreadth] = useState<BreadthData | null>(null);
  const [flows, setFlows] = useState<FlowsData | null>(null);

  useEffect(() => {
    let cancelled = false;
    const sym = encodeURIComponent("^N225");
    fetch(`${API}/api/index/${sym}/breadth`).then(r => r.ok ? r.json() : null).catch(() => null)
      .then(d => { if (!cancelled) setBreadth(d); });
    fetch(`${API}/api/index/${sym}/flows`).then(r => r.ok ? r.json() : null).catch(() => null)
      .then(d => { if (!cancelled) setFlows(d); });
    return () => { cancelled = true; };
  }, []);

  return (
    <div className="mb-4">
      <div className="flex items-center gap-2 mb-3 border-b-2 border-[#1A1A1A] pb-1.5">
        <span className="text-[13px]">📡</span>
        <h2 className="text-[13px] font-semibold">マーケット・インテリジェンス</h2>
        <span className="text-[9px] text-text-muted">市場幅 · 海外フロー</span>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <MarketBreadthCard data={breadth} />
        <ForeignFlowsCard data={flows} />
      </div>
    </div>
  );
}
