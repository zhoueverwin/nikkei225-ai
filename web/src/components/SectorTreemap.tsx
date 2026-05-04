import { useEffect, useMemo, useState, useRef } from "react";
import { createPortal } from "react-dom";
import { API } from "../utils";

type Company = {
  code: string;
  name: string;
  sector: string;
  signal: string;
  size: number;
  latest_close: number;
  pct_1d: number | null;
  pct_1w: number | null;
  pct_1m: number | null;
  has_upcoming_earnings: boolean;
  surprise_pct: number | null;
  sparkline: number[];
};

type TreemapData = { companies: Company[]; updated_at: string };
type ColorMode = "price" | "signal" | "surprise";
type Period = "1d" | "1w" | "1m";

const COLOR_MODES: { key: ColorMode; label: string; hint: string }[] = [
  { key: "price",    label: "株価変動",      hint: "日次 / 週次 / 月次 の騰落率" },
  { key: "signal",   label: "AI判定",       hint: "直近決算のAI総合判定" },
  { key: "surprise", label: "決算サプライズ",  hint: "純利益YoY ±20%超" },
];
const PERIODS: { key: Period; label: string }[] = [
  { key: "1d", label: "本日" }, { key: "1w", label: "1週" }, { key: "1m", label: "1ヶ月" },
];

// Short labels (kabutan/shikiho-style abbreviations) for narrow treemap cells.
// Japanese investors recognize these immediately — same convention as 株探.
const SECTOR_SHORT: Record<string, string> = {
  "水産・農林業": "水産",
  "鉱業": "鉱業",
  "建設業": "建設",
  "食料品": "食料",
  "繊維製品": "繊維",
  "パルプ・紙": "パルプ",
  "化学": "化学",
  "医薬品": "医薬",
  "石油・石炭製品": "石油",
  "ゴム製品": "ゴム",
  "ガラス・土石製品": "ガラス",
  "鉄鋼": "鉄鋼",
  "非鉄金属": "非鉄",
  "金属製品": "金属",
  "機械": "機械",
  "電気機器": "電機",
  "輸送用機器": "輸送",
  "精密機器": "精密",
  "その他製品": "他製品",
  "電気・ガス業": "電ガス",
  "陸運業": "陸運",
  "海運業": "海運",
  "空運業": "空運",
  "倉庫・運輸関連業": "倉庫",
  "情報・通信業": "情通",
  "卸売業": "卸売",
  "小売業": "小売",
  "銀行業": "銀行",
  "証券・商品先物取引業": "証券",
  "保険業": "保険",
  "その他金融業": "他金融",
  "不動産業": "不動産",
  "サービス業": "サビス",
};
function sectorShort(full: string): string {
  return SECTOR_SHORT[full] || full.slice(0, 3);
}

// ── Color helpers (Japanese convention: 赤=up, 青=down) ──────────────────────
// Finviz/TradingView-style discrete 7-bucket scale. Gray = zero band.
// Thresholds scale by period since weekly/monthly moves are naturally larger.
const PRICE_BUCKETS: Record<Period, number[]> = {
  "1d": [-3, -2, -1, 1, 2, 3],
  "1w": [-7.5, -5, -2.5, 2.5, 5, 7.5],
  "1m": [-15, -10, -5, 5, 10, 15],
};
const PRICE_COLORS = [
  "#0B3A8A", // ≤ -t3  深青
  "#2B63C5", // -t3 ~ -t2
  "#7A9BE0", // -t2 ~ -t1
  "#C8C8C6", // -t1 ~ +t1  ゼロ帯 (gray)
  "#E97979", // +t1 ~ +t2
  "#CC2222", // +t2 ~ +t3
  "#8B1E1E", // ≥ +t3  深赤
];
function priceColor(pct: number | null, period: Period): string {
  if (pct == null) return "#8A8A8A";
  const t = PRICE_BUCKETS[period];
  if (pct <= t[0]) return PRICE_COLORS[0];
  if (pct <= t[1]) return PRICE_COLORS[1];
  if (pct <= t[2]) return PRICE_COLORS[2];
  if (pct <  t[3]) return PRICE_COLORS[3];
  if (pct <  t[4]) return PRICE_COLORS[4];
  if (pct <  t[5]) return PRICE_COLORS[5];
  return PRICE_COLORS[6];
}
function signalColor(s: string): string {
  return s === "very_positive" ? "#CC2222" :
         s === "positive" ? "#F5B7B7" :
         s === "neutral" ? "#E5E5E3" :
         s === "negative" ? "#B7C9F0" :
         s === "very_negative" ? "#1A55C8" : "#F5F5F3";
}
function surpriseColor(pct: number | null): string {
  if (pct == null) return "#F5F5F3";
  if (pct >= 50) return "#CC2222";
  if (pct >= 20) return "#F5B7B7";
  if (pct <= -50) return "#1A55C8";
  if (pct <= -20) return "#B7C9F0";
  return "#F5F5F3";
}
function cellBg(c: Company, mode: ColorMode, period: Period): string {
  if (mode === "signal") return signalColor(c.signal);
  if (mode === "surprise") return surpriseColor(c.surprise_pct);
  return priceColor(period === "1d" ? c.pct_1d : period === "1w" ? c.pct_1w : c.pct_1m, period);
}
function cellValue(c: Company, mode: ColorMode, period: Period): string {
  if (mode === "signal") {
    const map: Record<string, string> = {
      very_positive: "強気", positive: "やや強気", neutral: "中立",
      negative: "やや弱気", very_negative: "弱気", not_reported: "未発表",
    };
    return map[c.signal] || "—";
  }
  if (mode === "surprise") {
    if (c.surprise_pct == null) return "—";
    return `${c.surprise_pct > 0 ? "+" : ""}${c.surprise_pct.toFixed(0)}%`;
  }
  const pct = period === "1d" ? c.pct_1d : period === "1w" ? c.pct_1w : c.pct_1m;
  return pct == null ? "—" : `${pct > 0 ? "+" : ""}${pct.toFixed(2)}%`;
}
function shortName(name: string): string {
  return name.replace(/ホールディングス$/, "HD").replace(/株式会社|㈱/g, "").replace(/グループ本社$/, "G");
}
function textColorFor(bg: string): string {
  let r = 0, g = 0, b = 0;
  const m = bg.match(/rgb\((\d+),\s*(\d+),\s*(\d+)\)/);
  if (m) { [r, g, b] = [+m[1], +m[2], +m[3]]; }
  else if (bg.startsWith("#")) {
    const h = bg.slice(1);
    r = parseInt(h.slice(0, 2), 16); g = parseInt(h.slice(2, 4), 16); b = parseInt(h.slice(4, 6), 16);
  }
  return (0.299 * r + 0.587 * g + 0.114 * b) > 160 ? "#1A1A1A" : "#FFFFFF";
}

// ── Squarified treemap algorithm (Bruls, Huijsen, van Wijk 2000) ─────────────
// Produces tiles whose aspect ratios are close to 1 (square-ish), not thin strips.

type Rect = { x: number; y: number; w: number; h: number };
type LayoutItem<T> = { item: T; rect: Rect };

function worstAspect(row: number[], w: number): number {
  // w is the length of the side we lay the row along
  const sum = row.reduce((a, b) => a + b, 0);
  const maxV = Math.max(...row);
  const minV = Math.min(...row);
  const s2 = sum * sum;
  const w2 = w * w;
  return Math.max((w2 * maxV) / s2, s2 / (w2 * minV));
}

function layoutRow(row: number[], rect: Rect, alongShortSide: boolean): { rects: Rect[]; remaining: Rect } {
  const sum = row.reduce((a, b) => a + b, 0);
  const rects: Rect[] = [];
  if (alongShortSide) {
    // Row laid out horizontally along the bottom (or top) of the rect
    const rowH = sum / rect.w;
    let x = rect.x;
    for (const v of row) {
      const w = (v / sum) * rect.w;
      rects.push({ x, y: rect.y, w, h: rowH });
      x += w;
    }
    return { rects, remaining: { x: rect.x, y: rect.y + rowH, w: rect.w, h: rect.h - rowH } };
  }
  // Row laid out vertically along the left (or right) of the rect
  const rowW = sum / rect.h;
  let y = rect.y;
  for (const v of row) {
    const h = (v / sum) * rect.h;
    rects.push({ x: rect.x, y, w: rowW, h });
    y += h;
  }
  return { rects, remaining: { x: rect.x + rowW, y: rect.y, w: rect.w - rowW, h: rect.h } };
}

function squarify<T>(items: T[], values: number[], rect: Rect): LayoutItem<T>[] {
  if (items.length === 0) return [];
  // Scale values so Σ = rect area
  const total = values.reduce((a, b) => a + b, 0);
  if (total <= 0) return items.map(it => ({ item: it, rect: { x: 0, y: 0, w: 0, h: 0 } }));
  const area = rect.w * rect.h;
  const scale = area / total;
  const scaled = values.map(v => v * scale);

  // Pair items with scaled values, sort desc
  const pairs = items.map((it, i) => ({ it, v: scaled[i] })).sort((a, b) => b.v - a.v);

  const result: LayoutItem<T>[] = [];
  let current: Rect = { ...rect };
  let queue = pairs.slice();

  while (queue.length > 0) {
    const alongShort = current.w <= current.h;
    const shortSide = alongShort ? current.w : current.h;
    const row: { it: T; v: number }[] = [];
    const values: number[] = [];
    // Greedily grow the row while aspect improves
    while (queue.length > 0) {
      const next = queue[0];
      const trial = [...values, next.v];
      const currentRatio = values.length === 0 ? Infinity : worstAspect(values, shortSide);
      const nextRatio = worstAspect(trial, shortSide);
      if (nextRatio <= currentRatio) {
        row.push(next);
        values.push(next.v);
        queue.shift();
      } else {
        break;
      }
    }
    if (row.length === 0) break;  // safety
    const { rects, remaining } = layoutRow(values, current, alongShort);
    for (let i = 0; i < row.length; i++) result.push({ item: row[i].it, rect: rects[i] });
    current = remaining;
    if (current.w < 0.5 || current.h < 0.5) break;
  }
  return result;
}

// ── Main component ───────────────────────────────────────────────────────────
export default function SectorTreemap({ onSelect }: { onSelect: (code: string) => void }) {
  const [data, setData] = useState<TreemapData | null>(null);
  const [loading, setLoading] = useState(true);
  const [colorMode, setColorMode] = useState<ColorMode>("price");
  const [period, setPeriod] = useState<Period>("1d");
  const [hover, setHover] = useState<{ c: Company | null; x: number; y: number }>({ c: null, x: 0, y: 0 });
  const [fullscreen, setFullscreen] = useState(false);

  // Responsive container sizing
  const containerRef = useRef<HTMLDivElement>(null);
  const [containerWidth, setContainerWidth] = useState(960);
  useEffect(() => {
    if (!containerRef.current) return;
    const obs = new ResizeObserver(entries => {
      for (const e of entries) setContainerWidth(Math.max(400, Math.floor(e.contentRect.width)));
    });
    obs.observe(containerRef.current);
    return () => obs.disconnect();
  }, []);

  // Fullscreen: ESC to exit, lock body scroll, track viewport height
  const [viewportH, setViewportH] = useState(() => typeof window !== "undefined" ? window.innerHeight : 900);
  useEffect(() => {
    const onResize = () => setViewportH(window.innerHeight);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  useEffect(() => {
    if (!fullscreen) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setFullscreen(false); };
    window.addEventListener("keydown", onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { window.removeEventListener("keydown", onKey); document.body.style.overflow = prev; };
  }, [fullscreen]);

  useEffect(() => {
    let cancelled = false;
    fetch(`${API}/api/market/treemap`)
      .then(r => r.ok ? r.json() : null).catch(() => null)
      .then(d => { if (!cancelled) { setData(d); setLoading(false); } });
    return () => { cancelled = true; };
  }, []);

  // Layout calculation
  const layout = useMemo(() => {
    if (!data) return { sectors: [], cells: [] as LayoutItem<Company>[] };
    const byCompany = (c: Company) => Math.max(c.size, 1);

    // Group by sector
    const grouped: Record<string, Company[]> = {};
    for (const c of data.companies) (grouped[c.sector] ||= []).push(c);

    // Overall canvas
    const W = containerWidth;
    const H = fullscreen ? Math.max(400, viewportH - 220) : Math.max(700, Math.min(1100, Math.round(W * 0.70)));
    const sectorLabelH = 18;

    // Level 1: squarify sectors
    const sectorItems = Object.entries(grouped).map(([sector, companies]) => ({ sector, companies }));
    const sectorValues = sectorItems.map(s => s.companies.reduce((sum, c) => sum + byCompany(c), 0));
    const sectorLayout = squarify(sectorItems, sectorValues, { x: 0, y: 0, w: W, h: H });

    // Level 2: squarify companies inside each sector rect
    const cells: (LayoutItem<Company> & { sector: string })[] = [];
    const sectors: { sector: string; rect: Rect; count: number }[] = [];
    for (const { item, rect } of sectorLayout) {
      sectors.push({ sector: item.sector, rect, count: item.companies.length });
      const inner: Rect = {
        x: rect.x + 1,
        y: rect.y + sectorLabelH + 1,
        w: Math.max(0, rect.w - 2),
        h: Math.max(0, rect.h - sectorLabelH - 2),
      };
      if (inner.w > 2 && inner.h > 2) {
        const values = item.companies.map(byCompany);
        const companyLayout = squarify(item.companies, values, inner);
        for (const cell of companyLayout) {
          cells.push({ ...cell, sector: item.sector });
        }
      }
    }
    return { sectors, cells };
  }, [data, containerWidth, fullscreen, viewportH]);

  const commentary = useMemo(() => {
    if (!data) return "";
    const metric = (c: Company) => period === "1d" ? c.pct_1d : period === "1w" ? c.pct_1w : c.pct_1m;
    const withPct = data.companies.filter(c => metric(c) != null);
    const up = withPct.filter(c => (metric(c) || 0) > 0).length;
    const down = withPct.filter(c => (metric(c) || 0) < 0).length;
    const secPerf: Record<string, { total: number; n: number }> = {};
    for (const c of withPct) {
      const s = secPerf[c.sector] ||= { total: 0, n: 0 };
      s.total += (metric(c) || 0); s.n++;
    }
    const arr = Object.entries(secPerf).map(([s, v]) => ({ sector: s, avg: v.total / v.n }));
    arr.sort((a, b) => b.avg - a.avg);
    const top = arr[0], bot = arr[arr.length - 1];
    const periodLabel = PERIODS.find(p => p.key === period)?.label || period;
    return `${periodLabel}は ${up}社が上昇・${down}社が下落。${top?.sector}が牽引（平均 ${top?.avg.toFixed(2)}%）、${bot?.sector}が軟調（${bot?.avg.toFixed(2)}%）。`;
  }, [data, period]);

  if (loading) return <div className="py-16 text-center text-[13px] text-text-muted">ヒートマップを読み込み中...</div>;
  if (!data?.companies?.length) return <div className="py-16 text-center text-[13px] text-text-muted">データなし</div>;

  const body = (
    <div className={fullscreen ? "fixed inset-0 z-[9999] bg-white px-3 pt-2 pb-2 overflow-hidden flex flex-col" : "flex flex-col"}>
      {/* Controls */}
      <div className="mb-2 space-y-2">
        <div className="flex items-center gap-3 flex-wrap">
          <div className="flex items-center gap-1">
            <span className="text-[9px] text-text-muted uppercase tracking-wider mr-1">色</span>
            {COLOR_MODES.map(m => (
              <button
                key={m.key} onClick={() => setColorMode(m.key)} title={m.hint}
                className={`text-[11px] px-2.5 py-1 rounded transition-colors ${
                  colorMode === m.key ? "bg-[#1A1A1A] text-white font-semibold"
                  : "bg-surface border border-border-light text-text-secondary hover:bg-surface-hover"}`}
              >{m.label}</button>
            ))}
          </div>
          {colorMode === "price" && (
            <div className="flex items-center gap-1">
              <span className="text-[9px] text-text-muted uppercase tracking-wider mr-1">期間</span>
              {PERIODS.map(p => (
                <button key={p.key} onClick={() => setPeriod(p.key)}
                  className={`text-[11px] px-2.5 py-1 rounded transition-colors ${
                    period === p.key ? "bg-[#1A1A1A] text-white font-semibold"
                    : "bg-surface border border-border-light text-text-secondary hover:bg-surface-hover"}`}
                >{p.label}</button>
              ))}
            </div>
          )}
          <div className="flex items-center gap-2 ml-auto">
            <div className="flex items-center gap-1 text-[9px] text-text-muted">
              <span className="uppercase tracking-wider">サイズ</span>
              <span>時価総額</span>
            </div>
            <button
              onClick={() => setFullscreen(v => !v)}
              title={fullscreen ? "全画面を終了 (Esc)" : "全画面表示"}
              className="w-7 h-7 rounded border border-border-light bg-surface hover:bg-surface-hover flex items-center justify-center text-text-secondary transition-colors"
            >
              {fullscreen ? (
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M8 3v5H3M16 3v5h5M8 21v-5H3M16 21v-5h5"/>
                </svg>
              ) : (
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M3 8V3h5M21 8V3h-5M3 16v5h5M21 16v5h-5"/>
                </svg>
              )}
            </button>
          </div>
        </div>

        {/* Color bar legend + badge reference (price mode only) */}
        {colorMode === "price" && (() => {
          const t = PRICE_BUCKETS[period];
          const tickLabels = [`${t[0]}%`, `${t[1]}%`, `${t[2]}%`, `0%`, `+${t[3]}%`, `+${t[4]}%`, `+${t[5]}%`];
          return (
            <div className="flex items-start gap-4 flex-wrap">
              <div className="max-w-[520px] flex-1 min-w-[280px]">
                <div className="flex items-center text-[9px] font-mono text-text-muted mb-0.5">
                  {tickLabels.map((l, i) => (
                    <div key={i} className="flex-1 text-center">{l}</div>
                  ))}
                </div>
                <div className="flex items-center h-2.5 rounded-sm overflow-hidden">
                  {PRICE_COLORS.map((bg, i) => (
                    <div key={i} className="flex-1 h-full" style={{ background: bg }} />
                  ))}
                </div>
              </div>
              <div className="flex items-center gap-2.5 text-[10px] text-text-secondary">
                <span className="inline-flex items-center gap-1">
                  <span className="w-3.5 h-3.5 rounded-full bg-[#CC2222] text-white text-[8px] font-bold flex items-center justify-center">✓</span>
                  AI強気
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="w-3.5 h-3.5 rounded-full bg-[#1A55C8] text-white text-[8px] font-bold flex items-center justify-center">✗</span>
                  AI弱気
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="text-[11px]">📅</span>今週決算
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="text-[11px]">⚡</span>YoYサプライズ±20%超
                </span>
              </div>
            </div>
          );
        })()}

        {/* AI-summary */}
        {colorMode === "price" && (
          <div className="text-[11px] text-text-secondary bg-accent-light border-l-2 border-accent pl-2 py-1.5 rounded-r">
            <span className="text-[9px] font-bold text-accent uppercase tracking-wider mr-1">AI要約</span>{commentary}
          </div>
        )}
      </div>

      {/* Treemap */}
      <div ref={containerRef} className="relative w-full" style={{ height: (fullscreen ? Math.max(400, viewportH - 220) : Math.max(700, Math.min(1100, Math.round(containerWidth * 0.70)))) }}>
        {/* Sector labels — adaptive rendering based on available width:
            ≥120px → full name + count
            60-120px → full name only
            35-60px → abbreviation (kabutan-style, "電機" / "非鉄" / "情通")
            <35px  → single-char marker, hover reveals full name
            Native title tooltip always shows the complete "{sector} (N社)". */}
        {layout.sectors.map(s => {
          const tooltipText = `${s.sector} (${s.count}社)`;
          const full = s.sector;
          const abbr = sectorShort(s.sector);
          const w = s.rect.w;
          const h = s.rect.h;
          // Font size scales with width
          const labelH = w < 35 ? 12 : w < 60 ? 14 : 18;
          const fontSize = w < 35 ? 9 : w < 60 ? 9 : 10;
          // Text to display
          const text =
            w >= 120 ? full :
            w >= 60 ? full :
            w >= 35 ? abbr : abbr.charAt(0);
          const showCount = w >= 120 && h >= 24;
          return (
            <div
              key={s.sector}
              title={tooltipText}
              className="absolute bg-[#1A1A1A] text-white font-semibold flex items-center overflow-hidden hover:bg-[#333333] transition-colors justify-between px-1.5"
              style={{
                left: s.rect.x,
                top: s.rect.y,
                width: w,
                height: Math.min(labelH, Math.max(10, h - 2)),
                fontSize: `${fontSize}px`,
                pointerEvents: "auto",
              }}
            >
              <span className="truncate flex-1">{text}</span>
              {showCount && (
                <span className="font-mono opacity-75 text-[9px] ml-1 flex-shrink-0">{s.count}社</span>
              )}
            </div>
          );
        })}

        {/* Company cells */}
        {layout.cells.map(({ item: c, rect }) => (
          <Cell key={c.code} c={c} rect={rect}
            colorMode={colorMode} period={period}
            onHover={(comp, x, y) => setHover({ c: comp, x, y })}
            onClick={onSelect}
          />
        ))}
      </div>

      <div className="mt-2 text-[9px] text-text-muted text-right font-mono">
        最終更新 {data.updated_at} · N=225
      </div>

      <HoverCard company={hover.c} x={hover.x} y={hover.y} />
    </div>
  );

  // In fullscreen, portal to document.body so parent stacking contexts
  // (transforms, filters, etc.) can't trap the fixed overlay.
  return fullscreen ? createPortal(body, document.body) : body;
}

// ── Individual cell — sized smarter (badges only when big enough) ────────────
function Cell({
  c, rect, colorMode, period, onHover, onClick,
}: {
  c: Company; rect: Rect; colorMode: ColorMode; period: Period;
  onHover: (c: Company | null, x: number, y: number) => void;
  onClick: (code: string) => void;
}) {
  if (rect.w < 2 || rect.h < 2) return null;
  const bg = cellBg(c, colorMode, period);
  const fg = textColorFor(bg);
  const value = cellValue(c, colorMode, period);

  // Progressive disclosure by cell size
  const showName = rect.w >= 52 && rect.h >= 42;
  const showValue = rect.w >= 40 && rect.h >= 28;
  const showCode = rect.w >= 30 && rect.h >= 22;
  const showBadges = rect.w >= 60 && rect.h >= 40;

  return (
    <button
      onClick={() => onClick(c.code)}
      onMouseEnter={(e) => onHover(c, e.clientX, e.clientY)}
      onMouseMove={(e) => onHover(c, e.clientX, e.clientY)}
      onMouseLeave={() => onHover(null, 0, 0)}
      className="absolute flex flex-col items-center justify-center overflow-hidden hover:ring-2 hover:ring-[#1A1A1A] hover:z-10 transition-all"
      style={{
        left: rect.x + 0.5, top: rect.y + 0.5,
        width: Math.max(1, rect.w - 1), height: Math.max(1, rect.h - 1),
        background: bg, color: fg,
        border: "1px solid rgba(0,0,0,0.1)",
      }}
    >
      {showBadges && (
        <>
          <div className="absolute top-0.5 left-0.5 flex gap-0.5">
            {c.has_upcoming_earnings && (
              <span className="text-[9px] leading-none bg-white/90 text-[#CC2222] px-1 py-0.5 rounded-sm" title="今週決算発表予定">📅</span>
            )}
            {c.surprise_pct != null && Math.abs(c.surprise_pct) >= 20 && (
              <span className="text-[9px] leading-none bg-[#FFF5E6] text-[#B45309] px-1 py-0.5 rounded-sm font-bold" title="YoYサプライズ">⚡</span>
            )}
          </div>
          <div className="absolute top-0.5 right-0.5">
            {c.signal === "very_positive" || c.signal === "positive" ? (
              <span className="text-[9px] w-3 h-3 rounded-full flex items-center justify-center bg-white/85 text-[#CC2222]" title="AI: 強気">✓</span>
            ) : c.signal === "very_negative" || c.signal === "negative" ? (
              <span className="text-[9px] w-3 h-3 rounded-full flex items-center justify-center bg-white/85 text-[#1A55C8]" title="AI: 弱気">✗</span>
            ) : null}
          </div>
        </>
      )}
      {showCode && <span className="font-mono text-[10px] font-bold leading-none">{c.code}</span>}
      {showValue && <span className="font-mono text-[11px] font-bold leading-tight mt-0.5 truncate max-w-full px-1">{value}</span>}
      {showName && (
        <span className="text-[9px] leading-none mt-0.5 opacity-80 truncate max-w-full px-1">
          {shortName(c.name).slice(0, Math.max(4, Math.floor(rect.w / 8)))}
        </span>
      )}
    </button>
  );
}

// ── Hover card ──
function HoverCard({ company, x, y }: { company: Company | null; x: number; y: number }) {
  if (!company) return null;
  const flipLeft = x > window.innerWidth - 280;
  const style: React.CSSProperties = {
    position: "fixed",
    top: Math.min(y + 12, window.innerHeight - 220),
    left: flipLeft ? x - 260 : x + 12,
    zIndex: 50, width: 248, pointerEvents: "none",
  };
  const pctClr = (v: number | null) => v == null ? "text-text-muted" : v > 0 ? "text-positive" : v < 0 ? "text-negative" : "text-text-muted";
  const pctStr = (v: number | null) => v == null ? "—" : (v > 0 ? "+" : "") + v.toFixed(2) + "%";
  const spk = company.sparkline || [];
  const renderSpark = () => {
    if (spk.length < 2) return null;
    const min = Math.min(...spk), max = Math.max(...spk), rng = max - min || 1;
    const w = 220, h = 36;
    const step = w / (spk.length - 1);
    const pts = spk.map((v, i) => `${(i * step).toFixed(1)},${(h - ((v - min) / rng) * h).toFixed(1)}`).join(" ");
    const color = spk[spk.length - 1] >= spk[0] ? "#CC2222" : "#1A55C8";
    return (<svg viewBox={`0 0 ${w} ${h}`} width={w} height={h}><polyline points={pts} fill="none" stroke={color} strokeWidth={1.5} /></svg>);
  };
  const signalLabel = company.signal === "very_positive" ? "強気" : company.signal === "positive" ? "やや強気" :
    company.signal === "neutral" ? "中立" : company.signal === "negative" ? "やや弱気" :
    company.signal === "very_negative" ? "弱気" : null;

  return (
    <div style={style} className="bg-white border border-border shadow-xl rounded p-3">
      <div className="flex items-baseline gap-1.5 mb-1">
        <span className="font-mono text-[10px] text-text-muted">{company.code}</span>
        <span className="text-[12px] font-semibold truncate flex-1">{company.name}</span>
      </div>
      <div className="text-[10px] text-text-muted mb-2">{company.sector}</div>
      <div className="mb-2">{renderSpark()}</div>
      <div className="grid grid-cols-3 gap-1 text-[10px] mb-2">
        {[["本日", company.pct_1d], ["1週", company.pct_1w], ["1ヶ月", company.pct_1m]].map(([lbl, v]) => (
          <div key={lbl as string} className="border border-border-light rounded px-1.5 py-1">
            <div className="text-text-muted text-[8.5px]">{lbl as string}</div>
            <div className={`font-mono font-semibold ${pctClr(v as number | null)}`}>{pctStr(v as number | null)}</div>
          </div>
        ))}
      </div>
      <div className="flex flex-wrap gap-1">
        <span className="text-[9px] px-1.5 py-0.5 rounded bg-surface text-text-secondary font-mono">¥{company.latest_close.toLocaleString()}</span>
        {signalLabel && (
          <span className={`text-[9px] px-1.5 py-0.5 rounded font-semibold ${
            company.signal.includes("positive") ? "bg-[#FDEAEA] text-[#CC2222]" :
            company.signal.includes("negative") ? "bg-[#E8EEF8] text-[#1A55C8]" : "bg-[#F5F5F3] text-text-secondary"}`}>
            AI: {signalLabel}
          </span>
        )}
        {company.has_upcoming_earnings && (
          <span className="text-[9px] px-1.5 py-0.5 rounded bg-accent-light text-accent font-semibold">📅 今週決算</span>
        )}
        {company.surprise_pct != null && Math.abs(company.surprise_pct) >= 20 && (
          <span className="text-[9px] px-1.5 py-0.5 rounded bg-[#FFF5E6] text-[#B45309] font-semibold">
            ⚡ {company.surprise_pct > 0 ? "+" : ""}{company.surprise_pct.toFixed(0)}%
          </span>
        )}
      </div>
      <div className="text-[8.5px] text-text-muted mt-2">クリックで詳細へ</div>
    </div>
  );
}
