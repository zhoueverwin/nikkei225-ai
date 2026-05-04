import { useMemo, useState, useEffect } from "react";
import type { Earning } from "../types";
import { SIGNAL, changeColor, isRecent } from "../utils";
import { SkeletonCard } from "./Skeleton";

const WEEKDAY = ["日", "月", "火", "水", "木", "金", "土"];
const WEEKDAY_CLASS: Record<number, string> = { 0: "text-[#CC2222]", 6: "text-[#2563EB]" };

type SignalFilter = "all" | "bullish" | "bearish" | "new" | "surprise";
const SIGNAL_ORDER = ["very_positive", "positive", "neutral", "negative", "very_negative", "not_reported"] as const;
const BULL_SIGNALS = new Set(["very_positive", "positive"]);
const BEAR_SIGNALS = new Set(["very_negative", "negative"]);

const FILTERS: { key: SignalFilter; label: string }[] = [
  { key: "all",      label: "すべて" },
  { key: "new",      label: "NEW" },
  { key: "bullish",  label: "強気のみ" },
  { key: "bearish",  label: "弱気のみ" },
  { key: "surprise", label: "サプライズ" },
];

type SortKey = "time" | "surprise" | "code";

function isoDate(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function parseNetIncomeChange(s: string): number | null {
  if (!s) return null;
  const m = s.match(/[-+]?\d+(?:\.\d+)?/);
  if (!m) return null;
  const v = parseFloat(m[0]);
  return isNaN(v) ? null : v;
}

function shortName(name: string): string {
  const s = name.replace(/ホールディングス$/, "HD").replace(/株式会社|㈱/g, "").replace(/グループ本社$/, "G");
  return s.length <= 16 ? s : s.slice(0, 16) + "…";
}

function timeBucket(filingDate: string, todayStr: string): string {
  if (filingDate === todayStr) return "今日";
  const d = new Date(filingDate);
  const today = new Date(todayStr);
  const diff = Math.round((today.getTime() - d.getTime()) / 86400000);
  if (diff === 1) return "昨日";
  if (diff <= 7) return "今週";
  if (diff <= 30) return "今月";
  return "それ以前";
}
const BUCKET_ORDER = ["今日", "昨日", "今週", "今月", "それ以前"];

function DistributionBar({ counts, height = 8 }: { counts: Record<string, number>; height?: number }) {
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  if (total === 0) return null;
  const colors: Record<string, string> = {
    very_positive: "#CC2222", positive: "#FDEAEA", neutral: "#E5E5E3",
    negative: "#E8EEF8", very_negative: "#1A55C8", not_reported: "#F5F5F3",
  };
  return (
    <div className="flex w-full overflow-hidden rounded-sm" style={{ height }}>
      {SIGNAL_ORDER.map(sig => {
        const c = counts[sig] || 0;
        if (c === 0) return null;
        return (
          <div
            key={sig}
            style={{ width: `${(c / total) * 100}%`, background: colors[sig] }}
            title={`${SIGNAL[sig].label}: ${c}社`}
          />
        );
      })}
    </div>
  );
}

export default function EarningsFeed({
  earnings, loading, error, onSelect, onRetry,
}: {
  earnings: Earning[];
  loading: boolean;
  error: boolean;
  onSelect: (code: string) => void;
  onRetry: () => void;
}) {
  const [filter, setFilter] = useState<SignalFilter>("all");
  const [sort, setSort] = useState<SortKey>("time");
  const [query, setQuery] = useState("");
  const [visibleCount, setVisibleCount] = useState(30);
  const todayStr = isoDate(new Date());

  // Reset pagination when filter/sort/query changes
  useEffect(() => { setVisibleCount(30); }, [filter, sort, query]);

  // Signal distribution
  const signalCounts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const e of earnings) c[e.signal] = (c[e.signal] || 0) + 1;
    return c;
  }, [earnings]);

  // Top movers (biggest +/- net income YoY)
  const topMovers = useMemo(() => {
    const withScore = earnings.map(e => ({ e, score: parseNetIncomeChange(e.netIncomeChange) }))
      .filter(x => x.score != null) as { e: Earning; score: number }[];
    withScore.sort((a, b) => b.score - a.score);
    return {
      topBull: withScore[0] || null,
      topBear: withScore[withScore.length - 1] || null,
      newToday: earnings.filter(e => isRecent(e.filingDate)).length,
    };
  }, [earnings]);

  // Apply filter + search + sort
  const filtered = useMemo(() => {
    const arr = earnings.filter(e => {
      if (filter === "bullish" && !BULL_SIGNALS.has(e.signal)) return false;
      if (filter === "bearish" && !BEAR_SIGNALS.has(e.signal)) return false;
      if (filter === "new" && !isRecent(e.filingDate)) return false;
      if (filter === "surprise") {
        const s = parseNetIncomeChange(e.netIncomeChange);
        if (s == null || Math.abs(s) < 20) return false;
      }
      if (query) {
        const q = query.toLowerCase();
        if (!e.code.toLowerCase().includes(q) && !e.name.toLowerCase().includes(q)) return false;
      }
      return true;
    });
    if (sort === "surprise") {
      arr.sort((a, b) => Math.abs(parseNetIncomeChange(b.netIncomeChange) ?? 0) - Math.abs(parseNetIncomeChange(a.netIncomeChange) ?? 0));
    } else if (sort === "code") {
      arr.sort((a, b) => a.code.localeCompare(b.code));
    }
    // default = time: preserves API order (newest first)
    return arr;
  }, [earnings, filter, query, sort]);

  // Paginate — slice the filtered array, then group if needed
  const visible = filtered.slice(0, visibleCount);
  const hasMore = filtered.length > visibleCount;
  const remaining = filtered.length - visibleCount;

  // Group into time buckets (only when sort=time)
  const grouped = useMemo(() => {
    if (sort !== "time") return null;
    const map: Record<string, Earning[]> = {};
    for (const e of visible) {
      const bucket = timeBucket(e.filingDate, todayStr);
      (map[bucket] ||= []).push(e);
    }
    return BUCKET_ORDER.filter(b => map[b]?.length).map(b => [b, map[b]] as [string, Earning[]]);
  }, [visible, sort, todayStr]);

  return (
    <main className="max-w-4xl mx-auto px-4 py-4" role="main" aria-label="決算速報フィード">
      {/* Hero */}
      <div className="mb-4">
        <h1 className="text-[17px] font-bold font-display leading-tight">
          <span className="brand-mark" />決算速報
        </h1>
        <p className="text-[11px] text-text-secondary mt-1 leading-relaxed">
          日経225企業の決算発表をAIがリアルタイム自動分析。
          <span className="inline-block px-1.5 bg-[#FDEAEA] text-[#CC2222] font-semibold mx-0.5 rounded-sm">赤</span>
          が業績好調、
          <span className="inline-block px-1.5 bg-[#E8EEF8] text-[#1A55C8] font-semibold mx-0.5 rounded-sm">青</span>
          が業績悪化。±20%超の純利益YoYは
          <span className="inline-block px-1.5 text-[10px] font-semibold bg-[#FFF5E6] text-[#B45309] mx-0.5 rounded-sm">サプライズ</span>
          として強調。
        </p>
      </div>

      {loading && <div>{[1, 2, 3].map(i => <SkeletonCard key={i} />)}</div>}

      {error && !loading && (
        <div className="text-center py-16">
          <p className="text-[13px] text-text-secondary mb-3">データの取得に失敗しました</p>
          <button onClick={onRetry} className="px-4 py-2 bg-accent text-white text-xs font-medium rounded">再読み込み</button>
        </div>
      )}

      {!loading && !error && earnings.length === 0 && (
        <div className="text-center py-16">
          <p className="text-[13px] text-text-secondary">本日の決算発表はまだありません</p>
          <p className="text-[11px] text-text-muted mt-1">次の決算発表は翌営業日15:00頃です</p>
        </div>
      )}

      {!loading && !error && earnings.length > 0 && (
        <>
          {/* Summary dashboard */}
          <div className="mb-4 bg-surface border border-border-light rounded p-3">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div>
                <div className="text-[10px] text-text-muted font-medium mb-1.5">センチメント分布（直近分）</div>
                <DistributionBar counts={signalCounts} height={14} />
                <div className="flex justify-between text-[9px] text-text-muted mt-1 font-mono">
                  <span>強気 {(signalCounts.very_positive || 0) + (signalCounts.positive || 0)}社</span>
                  <span>中立 {signalCounts.neutral || 0}社</span>
                  <span>弱気 {(signalCounts.very_negative || 0) + (signalCounts.negative || 0)}社</span>
                  <span className="text-[#CC2222] font-semibold">NEW {topMovers.newToday}社</span>
                </div>
              </div>
              <div className="border-l border-border-light pl-3 space-y-1.5">
                {topMovers.topBull && topMovers.topBull.score > 0 && (
                  <div className="flex items-start gap-2">
                    <span className="inline-block w-1.5 h-1.5 rounded-full bg-[#CC2222] mt-1.5" />
                    <div className="text-[11px] min-w-0">
                      <span className="text-text-muted text-[9px]">最大サプライズ（上）　</span>
                      <button onClick={() => onSelect(topMovers.topBull!.e.code)} className="font-mono text-text-primary hover:text-accent">
                        {topMovers.topBull.e.code} {shortName(topMovers.topBull.e.name)}
                      </button>
                      <span className="text-positive font-mono ml-1 font-semibold">
                        {topMovers.topBull.score > 0 ? "+" : ""}{topMovers.topBull.score.toFixed(1)}%
                      </span>
                    </div>
                  </div>
                )}
                {topMovers.topBear && topMovers.topBear.score < 0 && (
                  <div className="flex items-start gap-2">
                    <span className="inline-block w-1.5 h-1.5 rounded-full bg-[#1A55C8] mt-1.5" />
                    <div className="text-[11px] min-w-0">
                      <span className="text-text-muted text-[9px]">最大サプライズ（下）　</span>
                      <button onClick={() => onSelect(topMovers.topBear!.e.code)} className="font-mono text-text-primary hover:text-accent">
                        {topMovers.topBear.e.code} {shortName(topMovers.topBear.e.name)}
                      </button>
                      <span className="text-negative font-mono ml-1 font-semibold">
                        {topMovers.topBear.score.toFixed(1)}%
                      </span>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* Sticky filter bar */}
          <div className="mb-3 flex items-center gap-2 flex-wrap sticky top-0 z-10 bg-bg/95 backdrop-blur -mx-4 px-4 py-2 border-b border-border-light">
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
            <select
              value={sort}
              onChange={(e) => setSort(e.target.value as SortKey)}
              className="text-[11px] px-2 py-1 border border-border rounded bg-surface focus:outline-none focus:border-accent"
              title="並び順"
            >
              <option value="time">時刻順</option>
              <option value="surprise">サプライズ度順</option>
              <option value="code">コード順</option>
            </select>
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="コードまたは銘柄名で検索..."
              className="text-[11px] px-2.5 py-1 border border-border rounded flex-1 min-w-[140px] max-w-[240px] focus:outline-none focus:border-accent"
            />
            <span className="text-[10px] text-text-muted font-mono ml-auto">
              {filtered.length}/{earnings.length} 件
            </span>
          </div>

          {filtered.length === 0 && (
            <div className="py-12 text-center text-[13px] text-text-muted">該当する決算はありません</div>
          )}

          {/* Rendered list (grouped by time when sort=time, flat otherwise) */}
          {grouped ? (
            <div className="space-y-4">
              {grouped.map(([bucket, list]) => (
                <section key={bucket}>
                  <header className="flex items-center gap-2 mb-1.5 border-b-2 border-[#1A1A1A] pb-1">
                    <h2 className="text-[12px] font-semibold">{bucket}</h2>
                    <span className="text-[10px] text-text-muted font-mono">{list.length}社</span>
                  </header>
                  <div>{list.map(renderEarningRow)}</div>
                </section>
              ))}
            </div>
          ) : (
            <div>{visible.map(renderEarningRow)}</div>
          )}

          {/* "Load more" button */}
          {hasMore && (
            <div className="flex justify-center mt-4 mb-2">
              <button
                onClick={() => setVisibleCount(c => c + 30)}
                className="text-[12px] px-5 py-2 bg-surface border border-border rounded-sm font-medium text-text-secondary hover:bg-surface-hover hover:border-[#1A1A1A] transition-colors"
              >
                もっと読む <span className="text-text-muted font-mono">+{Math.min(30, remaining)}件</span>
              </button>
            </div>
          )}
          {!hasMore && filtered.length > 30 && (
            <div className="text-center mt-4 text-[10px] text-text-muted">全{filtered.length}件を表示しました</div>
          )}
        </>
      )}
    </main>
  );

  function renderEarningRow(e: Earning) {
    const sig = SIGNAL[e.signal];
    const score = parseNetIncomeChange(e.netIncomeChange);
    const isSurprise = score != null && Math.abs(score) >= 20;
    const filingD = new Date(e.filingDate);
    const wk = filingD.getDay();
    const mmdd = `${filingD.getMonth() + 1}/${filingD.getDate()}`;
    const sigColor = e.signal.includes("positive") ? "bg-[#FDEAEA] text-[#CC2222]" :
                     e.signal.includes("negative") ? "bg-[#E8EEF8] text-[#1A55C8]" :
                     "bg-[#F5F5F3] text-text-secondary";
    return (
      <button
        key={`${e.code}-${e.filingDate}`}
        onClick={() => onSelect(e.code)}
        role="listitem"
        className="w-full text-left py-3 px-2 border-b border-border-light hover:bg-surface-hover rounded-sm transition-colors"
      >
        <div className="flex items-baseline gap-2 mb-1 flex-wrap">
          {isRecent(e.filingDate) && (
            <span className="text-[8px] font-bold text-white bg-[#CC2222] px-1 py-0.5 rounded-sm tracking-wider">NEW</span>
          )}
          <span className={`text-[9px] font-bold px-1.5 py-0.5 rounded-sm ${sigColor}`}>{sig.label}</span>
          <span className="font-mono text-[11px] text-text-muted">{e.code}</span>
          <span className="text-[13px] font-semibold">{e.name}</span>
          {isSurprise && (
            <span className={`text-[9px] font-bold font-mono px-1.5 py-0.5 rounded-sm ${
              score > 0 ? "bg-[#FFF5E6] text-[#B45309]" : "bg-[#FFF5E6] text-[#B45309]"
            }`}>
              ⚡サプライズ {score > 0 ? "+" : ""}{score.toFixed(1)}%
            </span>
          )}
          <span className="ml-auto text-[10px] text-text-muted font-mono whitespace-nowrap">
            <span className={WEEKDAY_CLASS[wk] || ""}>{mmdd}({WEEKDAY[wk]})</span>
          </span>
        </div>
        {e.metrics.length > 0 && (
          <div className="flex gap-3 text-[11px] mb-1 flex-wrap">
            {e.metrics.map(m => (
              <span key={m.name} className="inline-flex items-center gap-1">
                <span className="text-text-muted">{m.name}</span>
                <span className="font-mono font-medium">{m.value}</span>
                <span className={`font-mono ${changeColor(m.change)}`}>{m.change}</span>
              </span>
            ))}
          </div>
        )}
        {e.summary && (
          <p className="text-[11px] text-text-secondary leading-snug line-clamp-2">{e.summary}</p>
        )}
      </button>
    );
  }
}
