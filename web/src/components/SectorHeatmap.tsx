import { useState, useMemo, useEffect } from "react";
import type { HeatmapEntry } from "../types";
import { SIGNAL, HEATMAP_COLORS, changeColor } from "../utils";

type FilterKey = "all" | "bullish" | "bearish" | "reported" | "unreported";

const FILTERS: { key: FilterKey; label: string }[] = [
  { key: "all",        label: "全銘柄" },
  { key: "bullish",    label: "強気のみ" },
  { key: "bearish",    label: "弱気のみ" },
  { key: "reported",   label: "発表済のみ" },
  { key: "unreported", label: "未発表のみ" },
];

// Short-name renderer — grabs first distinguishing 2-4 characters for display
function shortName(name: string): string {
  if (!name) return "";
  // Strip common suffixes
  const stripped = name
    .replace(/ホールディングス$/, "HD")
    .replace(/グループ本社$/, "G")
    .replace(/株式会社|㈱/g, "")
    .replace(/\s+/g, "");
  // Limit length by rendering width
  if (stripped.length <= 6) return stripped;
  return stripped.slice(0, 5) + "…";
}

// Signal ordering (strongest bull → strongest bear → unreported)
const SIGNAL_ORDER = ["very_positive", "positive", "neutral", "negative", "very_negative", "not_reported"] as const;
const BULL_SIGNALS = new Set(["very_positive", "positive"]);
const BEAR_SIGNALS = new Set(["very_negative", "negative"]);

function HeatmapCell({
  entry, onSelect, onHover,
}: {
  entry: HeatmapEntry;
  onSelect: (code: string) => void;
  onHover: (e: HeatmapEntry | null, x: number, y: number) => void;
}) {
  const colorClass = HEATMAP_COLORS[entry.signal] || HEATMAP_COLORS.not_reported;
  const sigMeta = SIGNAL[entry.signal as keyof typeof SIGNAL];
  const niChange = entry.metrics.find(m => m.name.includes("最終利益") || (m.name.includes("利益") && !m.name.includes("税")))?.change || "";

  return (
    <button
      onClick={() => onSelect(entry.code)}
      onMouseEnter={(e) => onHover(entry, e.clientX, e.clientY)}
      onMouseMove={(e) => onHover(entry, e.clientX, e.clientY)}
      onMouseLeave={() => onHover(null, 0, 0)}
      className={`relative flex flex-col items-start justify-between px-1.5 py-1 text-left transition-all duration-100 hover:ring-2 hover:ring-[#1A1A1A] hover:ring-offset-1 hover:z-10 ${colorClass}`}
      style={{ minHeight: 44 }}
      title={`${entry.name} (${entry.code}) — ${sigMeta?.label || ""}`}
    >
      <div className="flex items-center justify-between w-full gap-1">
        <span className="font-mono text-[9px] opacity-80 leading-none">{entry.code}</span>
        {niChange && (
          <span className="font-mono text-[8.5px] font-semibold leading-none truncate">
            {niChange}
          </span>
        )}
      </div>
      <span className="text-[10.5px] font-medium leading-tight truncate w-full" style={{ letterSpacing: "0.01em" }}>
        {shortName(entry.name)}
      </span>
    </button>
  );
}

// Mini stacked distribution bar — reused at top + per sector
function DistributionBar({ counts, showLabels = false, height = 8 }: {
  counts: Record<string, number>;
  showLabels?: boolean;
  height?: number;
}) {
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  if (total === 0) return null;
  const orderedColors: Record<string, string> = {
    very_positive: "#CC2222",
    positive:      "#FDEAEA",
    neutral:       "#E5E5E3",
    negative:      "#E8EEF8",
    very_negative: "#1A55C8",
    not_reported:  "#F5F5F3",
  };
  return (
    <div>
      <div className="flex w-full overflow-hidden rounded-sm" style={{ height }}>
        {SIGNAL_ORDER.map(sig => {
          const c = counts[sig] || 0;
          if (c === 0) return null;
          const pct = (c / total) * 100;
          return (
            <div
              key={sig}
              style={{ width: `${pct}%`, background: orderedColors[sig] }}
              title={`${SIGNAL[sig].label}: ${c}社 (${pct.toFixed(1)}%)`}
            />
          );
        })}
      </div>
      {showLabels && (
        <div className="flex justify-between text-[9px] text-text-muted mt-1 font-mono">
          <span>強気 {(counts.very_positive || 0) + (counts.positive || 0)}社</span>
          <span>中立 {counts.neutral || 0}社</span>
          <span>弱気 {(counts.very_negative || 0) + (counts.negative || 0)}社</span>
          <span>未発表 {counts.not_reported || 0}社</span>
        </div>
      )}
    </div>
  );
}

// Color legend — sticky, always visible while scrolling
function StickyLegend() {
  return (
    <div className="sticky top-0 z-20 -mx-4 px-4 py-2 bg-bg/95 backdrop-blur border-b border-border-light">
      <div className="flex items-center gap-2 flex-wrap text-[10px]">
        <span className="text-text-muted font-medium whitespace-nowrap">シグナル凡例:</span>
        {SIGNAL_ORDER.map(sig => (
          <span
            key={sig}
            className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded-sm ${HEATMAP_COLORS[sig]}`}
          >
            {SIGNAL[sig].label}
          </span>
        ))}
        <span className="text-text-muted ml-auto hidden md:inline">赤=業績好調 / 青=業績悪化</span>
      </div>
    </div>
  );
}

// Follow-cursor tooltip
function HoverTooltip({ entry, x, y }: { entry: HeatmapEntry | null; x: number; y: number }) {
  if (!entry) return null;
  const sigMeta = SIGNAL[entry.signal as keyof typeof SIGNAL];
  // Position tooltip to the right of cursor unless near right edge
  const flipLeft = x > window.innerWidth - 280;
  const style: React.CSSProperties = {
    position: "fixed",
    top: Math.min(y + 12, window.innerHeight - 180),
    left: flipLeft ? x - 252 : x + 12,
    zIndex: 50,
    width: 240,
    pointerEvents: "none",
  };
  return (
    <div style={style} className="bg-white border border-border shadow-xl p-2.5 rounded">
      <div className="flex items-center justify-between gap-2 mb-1.5 border-b border-border-light pb-1">
        <div className="min-w-0">
          <div className="flex items-center gap-1 mb-0.5">
            <span className={`w-1.5 h-1.5 rounded-full`} style={{ background:
              entry.signal === "very_positive" ? "#CC2222" :
              entry.signal === "positive" ? "#CC2222" :
              entry.signal === "negative" ? "#1A55C8" :
              entry.signal === "very_negative" ? "#1A55C8" : "#8A8A8A"
            }} />
            <span className="font-mono text-[10px] text-text-muted">{entry.code}</span>
            <span className={`text-[9px] px-1 py-0.5 rounded ${sigMeta?.labelClass || ""}`}>
              {sigMeta?.label || "-"}
            </span>
          </div>
          <div className="text-[11px] font-semibold truncate">{entry.name}</div>
        </div>
      </div>
      {entry.metrics.slice(0, 3).map(m => (
        <div key={m.name} className="flex justify-between text-[10.5px] py-0.5">
          <span className="text-text-muted">{m.name}</span>
          <span className="font-mono font-medium">
            <span>{m.value}</span>
            <span className={`ml-1.5 ${changeColor(m.change)}`}>({m.change})</span>
          </span>
        </div>
      ))}
      {entry.filingDate && (
        <div className="text-[9px] text-text-muted font-mono mt-1 pt-1 border-t border-border-light">
          決算発表日: {entry.filingDate}
        </div>
      )}
      <div className="text-[9px] text-text-muted mt-0.5">クリックで詳細へ</div>
    </div>
  );
}

type Props = { data: Record<string, HeatmapEntry[]>; onSelect: (code: string) => void };

export default function SectorHeatmap({ data: rawData, onSelect }: Props) {
  const data = rawData && typeof rawData === "object" ? rawData : {};
  const [filter, setFilter] = useState<FilterKey>("all");
  const [query, setQuery] = useState("");
  const [hover, setHover] = useState<{ entry: HeatmapEntry | null; x: number; y: number }>({ entry: null, x: 0, y: 0 });
  const [isScrolled, setIsScrolled] = useState(false);

  // Track scroll for styling
  useEffect(() => {
    const handler = () => setIsScrolled(window.scrollY > 100);
    window.addEventListener("scroll", handler, { passive: true });
    return () => window.removeEventListener("scroll", handler);
  }, []);

  // Global counts for summary
  const allEntries = useMemo(() => Object.values(data).flat(), [data]);
  const totalCounts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const e of allEntries) c[e.signal] = (c[e.signal] || 0) + 1;
    return c;
  }, [allEntries]);

  // Top movers
  const topMovers = useMemo(() => {
    const scored = allEntries
      .filter(e => e.signalScore != null)
      .sort((a, b) => (b.signalScore ?? 0) - (a.signalScore ?? 0));
    return {
      topBull: scored[0] || null,
      topBear: scored[scored.length - 1] || null,
    };
  }, [allEntries]);

  // Apply filter + search
  const filtered = useMemo(() => {
    const passes = (e: HeatmapEntry) => {
      if (filter === "bullish" && !BULL_SIGNALS.has(e.signal)) return false;
      if (filter === "bearish" && !BEAR_SIGNALS.has(e.signal)) return false;
      if (filter === "reported" && e.signal === "not_reported") return false;
      if (filter === "unreported" && e.signal !== "not_reported") return false;
      if (query) {
        const q = query.toLowerCase();
        if (!e.code.toLowerCase().includes(q) && !e.name.toLowerCase().includes(q)) return false;
      }
      return true;
    };
    const out: Record<string, HeatmapEntry[]> = {};
    for (const [sector, stocks] of Object.entries(data)) {
      const kept = stocks.filter(passes);
      // Stable sort within sector: signal strength (bull → bear → unreported)
      const orderIdx = (s: string) => SIGNAL_ORDER.indexOf(s as typeof SIGNAL_ORDER[number]);
      kept.sort((a, b) => orderIdx(a.signal) - orderIdx(b.signal));
      if (kept.length > 0) out[sector] = kept;
    }
    return out;
  }, [data, filter, query]);

  const filteredCount = Object.values(filtered).reduce((a, b) => a + b.length, 0);

  if (Object.keys(data).length === 0) {
    return (
      <main className="max-w-6xl mx-auto px-4 py-8 text-center">
        <p className="text-[13px] text-text-muted">ヒートマップデータを読み込み中...</p>
      </main>
    );
  }

  return (
    <main className="max-w-6xl mx-auto px-4 py-4">
      {/* ── Title + subtitle ── */}
      <div className="mb-4">
        <h1 className="text-[17px] font-bold font-display leading-tight">
          <span className="brand-mark" />セクター決算ヒートマップ
        </h1>
        <p className="text-[11px] text-text-secondary mt-1 leading-relaxed">
          直近の決算発表をAIが自動評価。
          <span className="inline-block px-1.5 bg-[#FDEAEA] text-[#CC2222] font-semibold mx-0.5 rounded-sm">赤</span>
          が業績好調、
          <span className="inline-block px-1.5 bg-[#E8EEF8] text-[#1A55C8] font-semibold mx-0.5 rounded-sm">青</span>
          が業績悪化を示します（日本市場慣習）。セルをクリックで詳細へ。
        </p>
      </div>

      {/* ── Summary row: counts + distribution bar + top movers ── */}
      <div className="mb-4 bg-surface border border-border-light rounded p-3">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {/* Left: distribution */}
          <div>
            <div className="text-[10px] text-text-muted font-medium mb-1.5">センチメント分布（日経225）</div>
            <DistributionBar counts={totalCounts} showLabels height={14} />
            <div className="text-[9px] text-text-muted font-mono mt-1.5">対象 {allEntries.length}社 / 発表済 {allEntries.length - (totalCounts.not_reported || 0)}社</div>
          </div>

          {/* Right: top movers */}
          <div className="border-l border-border-light pl-3 space-y-1.5">
            {topMovers.topBull && topMovers.topBull.signalScore != null && topMovers.topBull.signalScore > 0 && (
              <div className="flex items-start gap-2">
                <span className="inline-block w-1.5 h-1.5 rounded-full bg-[#CC2222] mt-1.5 flex-shrink-0" />
                <div className="text-[11px] min-w-0">
                  <span className="text-text-muted text-[9px]">最強気　</span>
                  <button
                    onClick={() => onSelect(topMovers.topBull!.code)}
                    className="font-mono text-text-primary hover:text-accent"
                  >
                    {topMovers.topBull.code} {shortName(topMovers.topBull.name)}
                  </button>
                  <span className="text-positive font-mono ml-1">+{topMovers.topBull.signalScore}</span>
                </div>
              </div>
            )}
            {topMovers.topBear && topMovers.topBear.signalScore != null && topMovers.topBear.signalScore < 0 && (
              <div className="flex items-start gap-2">
                <span className="inline-block w-1.5 h-1.5 rounded-full bg-[#1A55C8] mt-1.5 flex-shrink-0" />
                <div className="text-[11px] min-w-0">
                  <span className="text-text-muted text-[9px]">最弱気　</span>
                  <button
                    onClick={() => onSelect(topMovers.topBear!.code)}
                    className="font-mono text-text-primary hover:text-accent"
                  >
                    {topMovers.topBear.code} {shortName(topMovers.topBear.name)}
                  </button>
                  <span className="text-negative font-mono ml-1">{topMovers.topBear.signalScore}</span>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* ── Filter + search bar ── */}
      <div className={`mb-3 flex items-center gap-2 flex-wrap transition-all ${isScrolled ? "sticky top-10 z-10 bg-bg/95 backdrop-blur -mx-4 px-4 py-2 border-b border-border-light" : ""}`}>
        <div className="flex gap-1">
          {FILTERS.map(f => (
            <button
              key={f.key}
              onClick={() => setFilter(f.key)}
              className={`text-[11px] px-2.5 py-1 rounded transition-colors ${
                filter === f.key
                  ? "bg-[#1A1A1A] text-white font-semibold"
                  : "bg-surface border border-border-light text-text-secondary hover:bg-surface-hover"
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="コードまたは銘柄名で検索..."
          className="text-[11px] px-2.5 py-1 border border-border rounded flex-1 min-w-[140px] max-w-[240px] focus:outline-none focus:border-accent"
        />
        <span className="text-[10px] text-text-muted font-mono ml-auto">
          {filteredCount}/{allEntries.length} 社表示
        </span>
      </div>

      {/* ── Sticky color legend ── */}
      <StickyLegend />

      {/* ── Sector sections ── */}
      <div className="space-y-4 mt-3">
        {Object.entries(filtered).map(([sector, stocks]) => {
          const sectorCounts: Record<string, number> = {};
          for (const s of stocks) sectorCounts[s.signal] = (sectorCounts[s.signal] || 0) + 1;
          return (
            <section key={sector}>
              <div className="flex items-center gap-3 mb-1.5 border-b-2 border-[#1A1A1A] pb-1">
                <h2 className="text-[12px] font-semibold whitespace-nowrap">{sector}</h2>
                <span className="text-[10px] text-text-muted font-mono">{stocks.length}社</span>
                <div className="flex-1 max-w-[200px]">
                  <DistributionBar counts={sectorCounts} height={4} />
                </div>
              </div>
              <div
                className="grid gap-1"
                style={{ gridTemplateColumns: "repeat(auto-fill, minmax(98px, 1fr))" }}
              >
                {stocks.map(s => (
                  <HeatmapCell
                    key={s.code}
                    entry={s}
                    onSelect={onSelect}
                    onHover={(e, x, y) => setHover({ entry: e, x, y })}
                  />
                ))}
              </div>
            </section>
          );
        })}
      </div>

      {filteredCount === 0 && (
        <div className="py-12 text-center text-[13px] text-text-muted">
          該当する銘柄はありません
        </div>
      )}

      {/* ── Follow-cursor tooltip ── */}
      <HoverTooltip entry={hover.entry} x={hover.x} y={hover.y} />
    </main>
  );
}
