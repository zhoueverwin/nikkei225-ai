import { useEffect, useMemo, useState } from "react";
import type { Earning, IRDisclosure, CalendarEntry } from "../types";
import { API, SIGNAL, changeColor, isRecent } from "../utils";

function parseNetIncomeChange(s: string): number | null {
  if (!s) return null;
  const m = s.match(/[-+]?\d+(?:\.\d+)?/);
  if (!m) return null;
  const v = parseFloat(m[0]);
  return isNaN(v) ? null : v;
}

// ---------------------------------------------------------------------------
// HomePage — editorial financial newspaper layout
// Inspired by 四季報オンライン: dense index strip, hero feature, 3-col article
// grid, right rail with 速報 ticker. Executed with a bolder typographic voice.
// ---------------------------------------------------------------------------

type HomePageProps = {
  earnings: Earning[];
  loading: boolean;
  onSelectStock: (code: string) => void;
  onOpenIndex: (symbol: string) => void;
  onNavigate: (tab: "disclosures" | "research" | "calendar" | "heatmap" | "watchlist" | "feed") => void;
};

type Bar = { d: string; o: number; h: number; l: number; c: number };
type MarketIndex = {
  symbol: string;
  name: string;
  label: string;
  kind?: "index" | "fx";
  value: string;
  change: string;
  change_pct: string;
  positive: boolean;
  as_of?: string;
  bars?: Bar[];
  sparkline: number[];
};

type MarketPayload = {
  indices: MarketIndex[];
  updated_at: string;
  stale: boolean;
};

// ---------- atoms ----------

function SectionRule({
  eyebrow,
  title,
  action,
}: {
  eyebrow?: string;
  title: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="flex items-end justify-between gap-3 border-b-2 border-[#1A1A1A] pb-1.5 mb-3">
      <div className="flex items-baseline gap-2">
        <span className="inline-block w-[3px] h-[18px] bg-[#C8102E] translate-y-[3px]" aria-hidden />
        <h2 className="font-display text-[17px] font-semibold tracking-[0.04em] text-[#1A1A1A]">
          {title}
        </h2>
        {eyebrow && (
          <span className="font-mono text-[9px] uppercase tracking-[0.18em] text-text-muted pl-1">
            {eyebrow}
          </span>
        )}
      </div>
      {action && <div className="text-[11px]">{action}</div>}
    </div>
  );
}

// Shikiho-style mini candlestick chart with 5/25-day MA, right price axis, bottom date axis.
function CandleChart({ bars }: { bars: Bar[] }) {
  if (!bars || bars.length < 2) return null;
  const W = 220, H = 96;
  const padR = 34, padB = 14, padT = 4, padL = 2;
  const plotW = W - padR - padL;
  const plotH = H - padB - padT;

  const highs = bars.map(b => b.h);
  const lows = bars.map(b => b.l);
  const hi = Math.max(...highs);
  const lo = Math.min(...lows);
  const pad = (hi - lo) * 0.08 || hi * 0.01;
  const max = hi + pad;
  const min = lo - pad;
  const range = max - min || 1;

  const y = (v: number) => padT + (1 - (v - min) / range) * plotH;
  const bw = plotW / bars.length;
  const cw = Math.max(2, Math.min(bw * 0.62, 6));

  // 5 & 25 period simple moving averages (on closes)
  const sma = (period: number) => {
    const out: (number | null)[] = [];
    for (let i = 0; i < bars.length; i++) {
      if (i < period - 1) { out.push(null); continue; }
      let s = 0;
      for (let j = i - period + 1; j <= i; j++) s += bars[j].c;
      out.push(s / period);
    }
    return out;
  };
  const ma25 = sma(25);

  const maPath = (vals: (number | null)[]) => {
    let d = "";
    let started = false;
    vals.forEach((v, i) => {
      if (v == null) return;
      const cx = padL + i * bw + bw / 2;
      const cy = y(v);
      d += (started ? "L" : "M") + cx.toFixed(1) + "," + cy.toFixed(1) + " ";
      started = true;
    });
    return d.trim();
  };

  // 3 y-ticks
  const yTicks = [min + range * 0.15, (min + max) / 2, max - range * 0.15];
  const fmt = (v: number) => {
    if (v >= 10000) return Math.round(v).toLocaleString();
    if (v >= 1000) return v.toFixed(0);
    if (v >= 100) return v.toFixed(1);
    return v.toFixed(2);
  };

  const firstDate = bars[0].d.slice(5).replace("-", "/");
  const lastDate = bars[bars.length - 1].d.slice(5).replace("-", "/");

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-full" preserveAspectRatio="none">
      {/* y grid */}
      {yTicks.map((v, i) => (
        <line key={i} x1={padL} x2={padL + plotW} y1={y(v)} y2={y(v)} stroke="#EEEEEA" strokeWidth="0.6" />
      ))}
      {/* 25-day MA — single subtle line, drawn behind candles */}
      <path d={maPath(ma25)} fill="none" stroke="#C8A24A" strokeWidth="0.9" opacity="0.7" />
      {/* candles — Shikiho convention: 陽線 hollow red, 陰線 solid blue */}
      {bars.map((b, i) => {
        const cx = padL + i * bw + bw / 2;
        const up = b.c >= b.o;
        const color = up ? "#C8102E" : "#1A55C8";
        const yo = y(b.o), yc = y(b.c);
        const top = Math.min(yo, yc);
        const bodyH = Math.max(1, Math.abs(yc - yo));
        return (
          <g key={i}>
            <line
              x1={cx}
              x2={cx}
              y1={y(b.h)}
              y2={y(b.l)}
              stroke={color}
              strokeWidth="1"
              shapeRendering="crispEdges"
            />
            <rect
              x={cx - cw / 2}
              y={top}
              width={cw}
              height={bodyH}
              fill={up ? "#FFFFFF" : color}
              stroke={color}
              strokeWidth="1"
              shapeRendering="crispEdges"
            />
          </g>
        );
      })}
      {/* y-axis labels (right) */}
      {yTicks.map((v, i) => (
        <text
          key={`t${i}`}
          x={W - 2}
          y={y(v) + 3}
          textAnchor="end"
          fontSize="8"
          fontFamily="ui-monospace, SFMono-Regular, Menlo, monospace"
          fill="#9A9A9A"
        >
          {fmt(v)}
        </text>
      ))}
      {/* x-axis labels */}
      <text x={padL + 2} y={H - 3} fontSize="8" fontFamily="ui-monospace, SFMono-Regular, Menlo, monospace" fill="#9A9A9A">{firstDate}</text>
      <text x={padL + plotW - 2} y={H - 3} textAnchor="end" fontSize="8" fontFamily="ui-monospace, SFMono-Regular, Menlo, monospace" fill="#9A9A9A">{lastDate}</text>
    </svg>
  );
}

// ---------- market strip ----------

function IndexCardShikiho({
  idx,
  onClick,
}: {
  idx: MarketIndex;
  onClick: () => void;
}) {
  const color = idx.positive ? "text-positive" : "text-negative";
  return (
    <button
      onClick={onClick}
      className="group relative text-left bg-white rounded-[10px] shadow-[0_1px_2px_rgba(16,24,40,0.06),0_1px_3px_rgba(16,24,40,0.04)] hover:shadow-[0_4px_12px_rgba(16,24,40,0.08)] hover:-translate-y-[1px] transition-all duration-200 p-4 flex items-stretch gap-3 overflow-hidden"
    >
      <div className="min-w-0 flex-shrink-0 flex flex-col justify-between" style={{ width: "38%" }}>
        <div>
          <div className="text-[13px] font-bold tracking-wide text-[#1A1A1A] truncate">{idx.name}</div>
          <div className={`font-mono text-[18px] font-bold tabular-nums mt-2 ${color} leading-none`}>
            {idx.value}<span className="text-[11px] font-normal ml-0.5 text-text-secondary">円</span>
          </div>
          <div className={`font-mono text-[12px] font-bold tabular-nums mt-1 ${color}`}>
            {idx.change}
          </div>
          <div className={`font-mono text-[10px] tabular-nums mt-0.5 ${color} opacity-75`}>
            {idx.change_pct}
          </div>
        </div>
        <div className="font-mono text-[9px] text-text-muted mt-2">{idx.as_of || ""}</div>
      </div>
      <div className="flex-1 min-w-0 self-center">
        <div className="w-full h-[96px]">
          {idx.bars && idx.bars.length > 1 ? (
            <CandleChart bars={idx.bars} />
          ) : (
            <div className="w-full h-full bg-[#FAFAF8] rounded" />
          )}
        </div>
      </div>
    </button>
  );
}

function FxDualCard({
  pairs,
  onClick,
}: {
  pairs: MarketIndex[];
  onClick: (symbol: string) => void;
}) {
  return (
    <div className="bg-white rounded-[10px] shadow-[0_1px_2px_rgba(16,24,40,0.06),0_1px_3px_rgba(16,24,40,0.04)] divide-y divide-border-light overflow-hidden">
      {pairs.map(p => {
        const color = p.positive ? "text-positive" : "text-negative";
        const arrow = p.positive ? "高" : "安";
        return (
          <button
            key={p.symbol}
            onClick={() => onClick(p.symbol)}
            className="w-full text-left px-3 py-2.5 flex items-center justify-between gap-2 hover:bg-[#FAFAF8] transition-colors"
          >
            <div className="min-w-0">
              <div className="text-[12px] font-bold text-[#1A1A1A] truncate">{p.name}</div>
              <div className="font-mono text-[9px] text-text-muted mt-0.5">{p.as_of || ""}</div>
            </div>
            <div className="text-right">
              <div className={`font-mono text-[15px] font-bold tabular-nums ${color} leading-none`}>
                {p.value}<span className="text-[10px] font-normal ml-0.5 text-text-secondary">円</span>
              </div>
              <div className={`font-mono text-[10px] tabular-nums mt-1 ${color}`}>
                {p.change}{arrow}
              </div>
            </div>
          </button>
        );
      })}
    </div>
  );
}

function IndexStrip({
  data,
  onOpenIndex,
}: {
  data: MarketPayload | null;
  onOpenIndex: (symbol: string) => void;
}) {
  if (!data?.indices?.length) {
    return (
      <div className="max-w-[1280px] mx-auto px-4 py-4 grid grid-cols-1 md:grid-cols-[1fr_1fr_1fr_minmax(180px,0.7fr)] gap-3">
        {[0, 1, 2, 3].map(i => (
          <div key={i} className="h-[128px] animate-pulse bg-white rounded-[10px] shadow-[0_1px_2px_rgba(16,24,40,0.06)]" />
        ))}
      </div>
    );
  }
  const indices = data.indices.filter(i => (i.kind || "index") === "index");
  const fx = data.indices.filter(i => i.kind === "fx");

  return (
    <section
      className="max-w-[1280px] mx-auto px-4 py-4 grid grid-cols-1 md:grid-cols-3 lg:grid-cols-[1fr_1fr_1fr_minmax(200px,0.75fr)] gap-3"
      role="complementary"
      aria-label="主要指数"
    >
      {indices.slice(0, 3).map(idx => (
        <IndexCardShikiho key={idx.symbol} idx={idx} onClick={() => onOpenIndex(idx.symbol)} />
      ))}
      {fx.length > 0 && <FxDualCard pairs={fx} onClick={onOpenIndex} />}
    </section>
  );
}

// ---------- signal pill (editorial tag) ----------

function SignalTag({ signal }: { signal: string }) {
  const cfg = SIGNAL[signal] || SIGNAL.not_reported;
  const bg = signal === "very_positive" ? "bg-[#CC2222] text-white"
    : signal === "positive" ? "bg-[#FDEAEA] text-[#CC2222]"
    : signal === "negative" ? "bg-[#E8EEF8] text-[#1A55C8]"
    : signal === "very_negative" ? "bg-[#1A55C8] text-white"
    : "bg-[#F0F0EE] text-text-secondary";
  return (
    <span className={`inline-block px-1.5 py-[1px] text-[9px] font-bold tracking-wider ${bg}`}>
      {cfg.label}
    </span>
  );
}

// ---------- hero feature card ----------

function HeroFeature({
  earnings,
  onSelectStock,
  onNavigate,
}: {
  earnings: Earning[];
  onSelectStock: (code: string) => void;
  onNavigate: HomePageProps["onNavigate"];
}) {
  const today = new Date();
  const weekdays = ["日", "月", "火", "水", "木", "金", "土"];
  const days = Array.from({ length: 5 }, (_, i) => {
    const d = new Date(today);
    const monday = d.getDate() - ((d.getDay() + 6) % 7);
    d.setDate(monday + i);
    return d;
  });
  const counts = useMemo(() => {
    const map = new Map<string, number>();
    for (const e of earnings) {
      if (!e.filingDate) continue;
      map.set(e.filingDate, (map.get(e.filingDate) || 0) + 1);
    }
    return map;
  }, [earnings]);

  const featured = earnings.find(e => e.signal === "very_positive") || earnings[0];

  return (
    <article className="relative bg-white border border-[#1A1A1A] overflow-hidden">
      {/* Stripe texture corner */}
      <div className="absolute top-0 right-0 w-[140px] h-[140px] opacity-[0.04] pointer-events-none" aria-hidden>
        <svg viewBox="0 0 140 140" className="w-full h-full">
          <defs>
            <pattern id="hero-stripes" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <line x1="0" y1="0" x2="0" y2="8" stroke="#1A1A1A" strokeWidth="3" />
            </pattern>
          </defs>
          <rect width="140" height="140" fill="url(#hero-stripes)" />
        </svg>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-[minmax(0,260px)_1fr]">
        {/* Calendar visualization */}
        <div className="bg-[#1A1A2E] text-white p-5 relative">
          <div className="text-[10px] uppercase tracking-[0.2em] text-white/50 font-mono">This Week</div>
          <div className="font-display text-[26px] font-bold leading-[1.1] mt-1">
            決算<br/>発表<span className="text-[#C8102E]">.</span>
          </div>
          <div className="text-[11px] text-white/60 mt-1 mb-3">今週のスケジュール</div>

          <div className="grid grid-cols-5 gap-[2px] mt-4">
            {days.map((d, i) => {
              const iso = d.toISOString().slice(0, 10);
              const n = counts.get(iso) || 0;
              const isToday = iso === today.toISOString().slice(0, 10);
              return (
                <div
                  key={i}
                  className={`relative aspect-square flex flex-col items-center justify-center border ${isToday ? "border-[#C8102E] bg-[#C8102E]/10" : "border-white/15"}`}
                >
                  <div className="text-[8px] text-white/40 font-mono">{weekdays[d.getDay()]}</div>
                  <div className="text-[14px] font-bold tabular-nums leading-none">{d.getDate()}</div>
                  {n > 0 && (
                    <div className="text-[8px] font-mono text-[#C8102E] font-bold mt-0.5">{n}社</div>
                  )}
                </div>
              );
            })}
          </div>

          <button
            onClick={() => onNavigate("calendar")}
            className="mt-4 inline-flex items-center gap-1.5 text-[11px] font-medium text-white/90 hover:text-white border-b border-white/30 hover:border-white pb-0.5"
          >
            カレンダー全体を見る <span aria-hidden>→</span>
          </button>
        </div>

        {/* Featured earning */}
        <div className="p-5 md:p-6">
          <div className="flex items-center gap-2 mb-3">
            <span className="text-[10px] font-mono uppercase tracking-[0.15em] text-[#C8102E] font-bold">Top Story</span>
            <span className="h-[1px] flex-1 bg-border" />
            <span className="text-[10px] text-text-muted font-mono">{featured?.filingDate || ""}</span>
          </div>

          {featured ? (
            <button
              onClick={() => onSelectStock(featured.code)}
              className="text-left group w-full"
            >
              <div className="flex items-center gap-2 mb-2">
                <SignalTag signal={featured.signal} />
                <span className="text-[10px] font-mono text-text-muted">{featured.code}</span>
                {isRecent(featured.filingDate) && (
                  <span className="text-[9px] font-bold px-1 py-[1px] bg-[#C8102E] text-white">NEW</span>
                )}
              </div>
              <h3 className="font-display text-[22px] md:text-[26px] font-bold leading-tight tracking-tight group-hover:text-[#C8102E] transition-colors">
                {featured.name}
              </h3>
              <p className="text-[13px] text-text-secondary leading-relaxed mt-2 line-clamp-3">
                {featured.summary || "決算短信を受領。前年同期と比較した利益動向を速報。"}
              </p>

              <div className="grid grid-cols-3 gap-0 mt-4 border-t border-border">
                {featured.metrics?.slice(0, 3).map((m, i) => (
                  <div key={i} className={`py-2.5 pr-3 ${i !== 0 ? "pl-3 border-l border-border" : ""}`}>
                    <div className="text-[9px] uppercase tracking-[0.12em] text-text-muted">{m.name}</div>
                    <div className="font-mono text-[14px] font-bold tabular-nums mt-0.5">{m.value}</div>
                    <div className={`font-mono text-[10px] tabular-nums mt-0.5 ${changeColor(m.change)}`}>{m.change}</div>
                  </div>
                ))}
              </div>
            </button>
          ) : (
            <div className="h-[220px] animate-pulse bg-[#F5F5F3]" />
          )}
        </div>
      </div>
    </article>
  );
}

// ---------- article card ----------

function ArticleCard({
  e,
  onSelectStock,
  accent,
}: {
  e: Earning;
  onSelectStock: (code: string) => void;
  accent?: boolean;
}) {
  const spark = e.sparkline && e.sparkline.length >= 2 ? e.sparkline : null;
  const sparkUp = spark ? spark[spark.length - 1] >= spark[0] : null;
  const lineColor = sparkUp === true ? "#C8102E" : sparkUp === false ? "#1A55C8" : "#9A9A9A";
  const thumbBg = sparkUp === true ? "bg-[#FDEAEA]"
    : sparkUp === false ? "bg-[#E8EEF8]"
    : "bg-[#F5F5F3]";

  const sparkPath = (() => {
    if (!spark) return { line: "", fill: "", last: null as null | { x: number; y: number; v: number } };
    const W = 200, H = 72, padT = 10, padB = 14, padX = 4;
    const min = Math.min(...spark);
    const max = Math.max(...spark);
    const range = max - min || max * 0.01 || 1;
    const step = (W - padX * 2) / (spark.length - 1);
    const y = (v: number) => padT + (1 - (v - min) / range) * (H - padT - padB);
    const pts = spark.map((v, i) => ({ x: padX + i * step, y: y(v), v }));
    const line = pts.map((p, i) => (i === 0 ? "M" : "L") + p.x.toFixed(1) + "," + p.y.toFixed(1)).join(" ");
    const fill = line + ` L${pts[pts.length - 1].x.toFixed(1)},${H - padB} L${pts[0].x.toFixed(1)},${H - padB} Z`;
    return { line, fill, last: pts[pts.length - 1] };
  })();

  const score = parseNetIncomeChange(e.netIncomeChange);
  const isSurprise = score != null && Math.abs(score) >= 20;

  return (
    <button
      onClick={() => onSelectStock(e.code)}
      className="group text-left bg-white border border-border hover:border-[#1A1A1A] hover:shadow-sm transition-all focus-visible:border-[#1A1A1A] relative w-full"
    >
      {/* Compact sparkline thumbnail */}
      <div className={`relative ${thumbBg} h-[72px] overflow-hidden`}>
        {spark ? (
          <svg viewBox="0 0 200 72" className="absolute inset-0 w-full h-full" preserveAspectRatio="none">
            <path d={sparkPath.fill} fill={lineColor} opacity="0.12" />
            <path d={sparkPath.line} fill="none" stroke={lineColor} strokeWidth="1.5" strokeLinejoin="round" strokeLinecap="round" />
            {sparkPath.last && <circle cx={sparkPath.last.x} cy={sparkPath.last.y} r="2" fill={lineColor} />}
          </svg>
        ) : (
          <div className="absolute inset-0 flex items-center justify-center text-[9px] text-text-muted">データなし</div>
        )}
        {/* Signal badge top-left */}
        <div className="absolute top-1.5 left-1.5"><SignalTag signal={e.signal} /></div>
        {/* Code + price bottom row */}
        <div className="absolute bottom-1 left-1.5 right-1.5 flex items-end justify-between">
          <span className="font-mono text-[9px] text-text-muted bg-white/75 px-1 rounded-sm">{e.code}</span>
          {spark && (
            <span className="font-mono text-[9px] tabular-nums text-text-secondary bg-white/75 px-1 rounded-sm">
              ¥{Math.round(spark[spark.length - 1]).toLocaleString()}
            </span>
          )}
        </div>
        {isRecent(e.filingDate) && (
          <span className="absolute top-1.5 right-1.5 text-[8px] font-bold px-1 py-px bg-[#C8102E] text-white rounded-sm">NEW</span>
        )}
      </div>

      {/* Body — tight */}
      <div className="px-2.5 py-2">
        {/* Company name + YoY on same line */}
        <div className="flex items-baseline justify-between gap-1 mb-1">
          <h3 className="text-[12px] font-bold leading-tight truncate group-hover:text-[#C8102E] transition-colors flex-1 min-w-0">
            {e.name}
          </h3>
          <span className={`font-mono text-[11px] font-bold tabular-nums shrink-0 ${changeColor(e.netIncomeChange)}`}>
            {e.netIncomeChange || "—"}
          </span>
        </div>
        {/* Summary or metric — single line */}
        <p className="text-[10px] text-text-muted leading-snug line-clamp-1">
          {e.summary
            ? e.summary
            : e.netIncomeChange
            ? `純利益 ${e.netIncomeChange}`
            : "決算短信を受領"}
        </p>
        {/* Date + surprise tag */}
        <div className="flex items-center justify-between mt-1.5">
          <span className="font-mono text-[9px] text-text-muted">{e.filingDate.slice(5).replace("-", "/")}</span>
          {isSurprise && (
            <span className="text-[8px] font-bold px-1 py-px bg-[#FFF5E6] text-[#B45309] rounded-sm">
              ⚡ {score! > 0 ? "+" : ""}{score!.toFixed(0)}%
            </span>
          )}
        </div>
      </div>
      {accent && <span className="absolute left-0 top-0 bottom-0 w-[3px] bg-[#C8102E]" aria-hidden />}
    </button>
  );
}

// ---------- right rail: 速報 ticker ----------

function BreakingNewsRail({
  disclosures,
  onSelectStock,
  onNavigate,
}: {
  disclosures: IRDisclosure[];
  onSelectStock: (code: string) => void;
  onNavigate: HomePageProps["onNavigate"];
}) {
  return (
    <aside className="space-y-6">
      <section>
        <SectionRule
          title="速報"
          eyebrow="BREAKING"
          action={
            <button onClick={() => onNavigate("disclosures")} className="text-text-muted hover:text-[#C8102E] border-b border-dotted border-text-muted hover:border-[#C8102E]">
              すべて →
            </button>
          }
        />
        <ol className="divide-y divide-border-light">
          {disclosures.slice(0, 10).map((d, i) => {
            const dirColor = d.direction === "positive" ? "bg-[#CC2222]"
              : d.direction === "negative" ? "bg-[#1A55C8]"
              : "bg-[#AAA]";
            return (
              <li key={d.id || i} className="group">
                <button
                  onClick={() => onSelectStock(d.code)}
                  className="w-full text-left py-2.5 flex gap-2.5 hover:bg-[#FAFAF8] -mx-1 px-1 transition-colors"
                >
                  <div className="flex-shrink-0 flex flex-col items-center pt-1">
                    <span className={`w-[6px] h-[6px] rounded-full ${dirColor}`} />
                    {i < disclosures.slice(0, 10).length - 1 && (
                      <span className="w-[1px] flex-1 bg-border-light mt-1" />
                    )}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5 mb-0.5">
                      <span className="font-mono text-[9px] text-text-muted tabular-nums">
                        {(d.date || "").slice(5).replace("-", "/")}
                      </span>
                      <span className="font-mono text-[9px] text-[#C8102E] font-bold">{d.code}</span>
                      {d.typeLabel && (
                        <span className="text-[9px] text-text-muted truncate">{d.typeLabel}</span>
                      )}
                    </div>
                    <p className="text-[12px] leading-snug text-text-primary line-clamp-2 group-hover:text-[#C8102E]">
                      {d.title}
                    </p>
                  </div>
                </button>
              </li>
            );
          })}
          {disclosures.length === 0 && (
            <li className="py-6 text-center text-[11px] text-text-muted">読み込み中…</li>
          )}
        </ol>
      </section>

      <section>
        <SectionRule title="AI注目銘柄" eyebrow="AI PICKS" />
        <div className="space-y-2.5">
          <button
            onClick={() => onNavigate("research")}
            className="block w-full text-left p-3 bg-gradient-to-br from-[#1A1A2E] to-[#2A1A4E] text-white hover:scale-[1.01] transition-transform"
          >
            <div className="flex items-center gap-1.5 mb-1">
              <span className="text-[9px] uppercase tracking-[0.2em] text-[#C8102E] font-mono font-bold">Premium</span>
              <span className="h-[1px] flex-1 bg-white/15" />
              <span className="text-[9px] text-white/50 font-mono">AI RESEARCH</span>
            </div>
            <h4 className="font-display text-[15px] font-bold leading-tight mt-1">
              四半期ハイライト：<br/>AI判定ポジティブ銘柄
            </h4>
            <p className="text-[10px] text-white/60 mt-1.5">
              Claude Sonnetによる225銘柄のレーティング
            </p>
          </button>
          <button
            onClick={() => onNavigate("heatmap")}
            className="block w-full text-left p-3 border border-[#1A1A1A] hover:bg-[#FAFAF8] transition-colors"
          >
            <div className="text-[9px] uppercase tracking-[0.2em] text-text-muted font-mono font-bold">HEATMAP</div>
            <h4 className="font-display text-[14px] font-bold leading-tight mt-1">
              業種別AI判定ヒートマップ
            </h4>
            <p className="text-[10px] text-text-secondary mt-1">33業種 × 225銘柄の温度感</p>
          </button>
          <button
            onClick={() => onNavigate("watchlist")}
            className="block w-full text-left p-3 border border-border hover:border-[#1A1A1A] transition-colors"
          >
            <div className="text-[9px] uppercase tracking-[0.2em] text-text-muted font-mono font-bold">Watchlist</div>
            <h4 className="font-display text-[14px] font-bold leading-tight mt-1">
              マイ・ウォッチリスト
            </h4>
          </button>
        </div>
      </section>
    </aside>
  );
}

// ---------- ticker (scrolling marquee) ----------

function TickerBar({ data }: { data: MarketPayload | null }) {
  if (!data?.indices?.length) return null;
  const items = [...data.indices, ...data.indices];
  return (
    <div className="border-b border-border-light bg-[#FAFAF8] overflow-hidden">
      <div className="flex items-center gap-2 h-7 text-[11px] whitespace-nowrap">
        <span className="flex-shrink-0 px-3 h-full flex items-center bg-[#1A1A1A] text-white font-mono text-[10px] uppercase tracking-[0.2em] font-bold">
          Live
        </span>
        <div className="flex-1 overflow-hidden relative">
          <div className="flex gap-6 animate-marquee" style={{ animationDuration: "50s" }}>
            {items.map((idx, i) => (
              <div key={i} className="flex items-center gap-1.5 flex-shrink-0">
                <span className="text-text-muted font-medium">{idx.label || idx.name}</span>
                <span className="font-mono tabular-nums">{idx.value}</span>
                <span className={`font-mono tabular-nums ${idx.positive ? "text-positive" : "text-negative"}`}>
                  {idx.change}
                </span>
              </div>
            ))}
          </div>
        </div>
        <span className="flex-shrink-0 px-2 text-[9px] text-text-muted font-mono">
          {data.updated_at}
        </span>
      </div>
    </div>
  );
}

// ---------- main ----------

export default function HomePage({
  earnings,
  loading,
  onSelectStock,
  onOpenIndex,
  onNavigate,
}: HomePageProps) {
  const [market, setMarket] = useState<MarketPayload | null>(null);
  const [disclosures, setDisclosures] = useState<IRDisclosure[]>([]);
  const [calendar, setCalendar] = useState<CalendarEntry[]>([]);
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    fetch(`${API}/api/market`).then(r => r.json()).then(setMarket).catch(() => {});
    fetch(`${API}/api/disclosures?limit=20`).then(r => r.json()).then(d => setDisclosures(Array.isArray(d) ? d : [])).catch(() => {});
    fetch(`${API}/api/calendar`).then(r => r.json()).then(d => setCalendar(Array.isArray(d) ? d : [])).catch(() => {});
  }, []);

  const sorted = useMemo(
    () => [...earnings].sort((a, b) => (b.filingDate || "").localeCompare(a.filingDate || "")),
    [earnings]
  );
  const grid = expanded ? sorted : sorted.slice(0, 9);
  const more = expanded ? [] : sorted.slice(9, 15);

  // upcoming earnings from calendar (next 5)
  const upcoming = useMemo(() => {
    const today = new Date().toISOString().slice(0, 10);
    return calendar
      .filter(c => c.date >= today)
      .sort((a, b) => a.date.localeCompare(b.date))
      .slice(0, 5);
  }, [calendar]);

  return (
    <div className="bg-[#FAFAF8] animate-page-in">
      <TickerBar data={market} />
      <IndexStrip data={market} onOpenIndex={onOpenIndex} />

      <div className="max-w-[1280px] mx-auto px-4 py-6 grid grid-cols-1 lg:grid-cols-[1fr_320px] gap-8">
        {/* Main column */}
        <div className="min-w-0 space-y-8">
          {/* Hero */}
          <section aria-labelledby="hero-title">
            <h2 id="hero-title" className="sr-only">今週のハイライト</h2>
            {loading && sorted.length === 0 ? (
              <div className="h-[320px] border border-border-light bg-white animate-pulse" />
            ) : (
              <HeroFeature earnings={sorted} onSelectStock={onSelectStock} onNavigate={onNavigate} />
            )}
          </section>

          {/* Upcoming earnings horizontal strip */}
          {upcoming.length > 0 && (
            <section>
              <SectionRule
                title="今週の決算発表"
                eyebrow="UPCOMING"
                action={
                  <button onClick={() => onNavigate("calendar")} className="text-text-muted hover:text-[#C8102E] border-b border-dotted border-text-muted hover:border-[#C8102E]">
                    全スケジュール →
                  </button>
                }
              />
              <div className="grid grid-cols-2 md:grid-cols-5 gap-0 border-y border-[#1A1A1A] bg-white">
                {upcoming.map((c) => {
                  const d = new Date(c.date);
                  return (
                    <button
                      key={c.code + c.date}
                      onClick={() => onSelectStock(c.code)}
                      className="group text-left px-3 py-3 border-r border-border-light last:border-r-0 hover:bg-[#FAFAF8] transition-colors"
                    >
                      <div className="flex items-baseline gap-1.5">
                        <span className="font-mono text-[22px] font-bold tabular-nums leading-none">{d.getDate()}</span>
                        <span className="text-[10px] text-text-muted">
                          {String(d.getMonth() + 1)}月 · {["日","月","火","水","木","金","土"][d.getDay()]}
                        </span>
                      </div>
                      <div className="text-[11px] font-bold mt-2 line-clamp-1 group-hover:text-[#C8102E]">
                        {c.name}
                      </div>
                      <div className="text-[9px] text-text-muted font-mono mt-0.5">
                        {c.code} · {c.sector}
                      </div>
                    </button>
                  );
                })}
              </div>
            </section>
          )}

          {/* Article grid */}
          <section>
            <SectionRule
              title="決算速報"
              eyebrow="EARNINGS FLASH"
              action={
                sorted.length > 9 ? (
                  <button
                    onClick={() => setExpanded(v => !v)}
                    className="text-text-muted hover:text-[#C8102E] border-b border-dotted border-text-muted hover:border-[#C8102E]"
                  >
                    {expanded ? "折りたたむ ↑" : `一覧で見る (${sorted.length}) →`}
                  </button>
                ) : null
              }
            />
            {loading && grid.length === 0 ? (
              <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-2">
                {[...Array(10)].map((_, i) => (
                  <div key={i} className="h-[152px] bg-white border border-border-light animate-pulse" />
                ))}
              </div>
            ) : (
              <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-2">
                {grid.map((e, i) => (
                  <div key={e.code} className="animate-card-in" style={{ animationDelay: `${i * 40}ms` }}>
                    <ArticleCard e={e} onSelectStock={onSelectStock} accent={i === 0} />
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* More — compact list */}
          {more.length > 0 && (
            <section>
              <SectionRule title="その他の決算" eyebrow="MORE" />
              <ul className="divide-y divide-border-light bg-white border border-border">
                {more.map(e => (
                  <li key={e.code}>
                    <button
                      onClick={() => onSelectStock(e.code)}
                      className="w-full text-left px-3 py-2.5 flex items-center gap-3 hover:bg-[#FAFAF8] transition-colors"
                    >
                      <SignalTag signal={e.signal} />
                      <span className="font-mono text-[10px] text-text-muted tabular-nums w-[44px]">{e.code}</span>
                      <span className="flex-1 min-w-0 text-[12px] font-medium truncate">{e.name}</span>
                      <span className={`font-mono text-[11px] font-bold tabular-nums ${changeColor(e.netIncomeChange)}`}>
                        {e.netIncomeChange || "—"}
                      </span>
                      <span className="font-mono text-[10px] text-text-muted tabular-nums hidden sm:inline">{e.filingDate}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>

        {/* Right rail */}
        <BreakingNewsRail
          disclosures={disclosures}
          onSelectStock={onSelectStock}
          onNavigate={onNavigate}
        />
      </div>
    </div>
  );
}
