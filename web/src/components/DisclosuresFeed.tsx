import { useMemo, useState, useEffect } from "react";
import type { IRDisclosure } from "../types";
import { API } from "../utils";

const WEEKDAY = ["日", "月", "火", "水", "木", "金", "土"];
const WEEKDAY_CLASS: Record<number, string> = { 0: "text-[#CC2222]", 6: "text-[#2563EB]" };

type FilterKey = "all" | "forecast_revision" | "buyback" | "dividend_change" | "ma" | "equity_issuance" | "stock_split" | "ir_event";
type DirectionKey = "all" | "positive" | "negative" | "neutral";

const TYPE_FILTERS: { key: FilterKey; label: string }[] = [
  { key: "all",                label: "すべて" },
  { key: "forecast_revision",  label: "業績修正" },
  { key: "buyback",            label: "自社株買い" },
  { key: "dividend_change",    label: "配当修正" },
  { key: "ma",                 label: "M&A" },
  { key: "equity_issuance",    label: "増資" },
  { key: "stock_split",        label: "株式分割" },
  { key: "ir_event",           label: "IR資料" },
];

const DIR_FILTERS: { key: DirectionKey; label: string; cls: string }[] = [
  { key: "all",      label: "全影響",  cls: "" },
  { key: "positive", label: "ポジ",    cls: "bg-[#FDEAEA] text-[#CC2222]" },
  { key: "negative", label: "ネガ",    cls: "bg-[#E8EEF8] text-[#1A55C8]" },
  { key: "neutral",  label: "中立",    cls: "bg-[#F5F5F3] text-text-secondary" },
];

type SummaryState = {
  summary?: string;
  keyPoints?: string[];
  impact?: "positive" | "negative" | "neutral";
  context?: string;
  loading?: boolean;
  paywalled?: boolean;
  error?: string;
};

function shortName(name: string): string {
  const s = name.replace(/ホールディングス$/, "HD").replace(/株式会社|㈱/g, "").replace(/グループ本社$/, "G");
  return s.length <= 14 ? s : s.slice(0, 14) + "…";
}

// Week-start date (Monday-anchored) for grouping
function weekStart(dateStr: string): string {
  const d = new Date(dateStr);
  const diff = (d.getDay() + 6) % 7;
  d.setDate(d.getDate() - diff);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function formatWeekHeader(ws: string, todayStr: string): { label: string; rel: string } {
  const d = new Date(ws);
  const end = new Date(d);
  end.setDate(end.getDate() + 6);
  const label = `${d.getMonth() + 1}/${d.getDate()} - ${end.getMonth() + 1}/${end.getDate()}`;
  const today = new Date(todayStr);
  const todayWS = weekStart(todayStr);
  const diffWeeks = Math.round((new Date(todayWS).getTime() - d.getTime()) / (86400000 * 7));
  const rel = diffWeeks === 0 ? "今週" : diffWeeks === 1 ? "先週" : diffWeeks === 2 ? "先々週" : `${diffWeeks}週前`;
  return { label, rel };
}

function isoDate(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

export default function DisclosuresFeed({ disclosures, filter, setFilter, onSelect }: {
  disclosures: IRDisclosure[];
  filter: string;
  setFilter: (f: string) => void;
  onSelect: (code: string) => void;
}) {
  const [summaries, setSummaries] = useState<Record<string, SummaryState>>({});
  const [quota, setQuota] = useState<{ used: number; limit: number; remaining: number } | null>(null);
  const [dirFilter, setDirFilter] = useState<DirectionKey>("all");
  const [query, setQuery] = useState("");
  const [visibleCount, setVisibleCount] = useState(25);
  const todayStr = isoDate(new Date());

  useEffect(() => { setVisibleCount(25); }, [filter, dirFilter, query]);

  async function loadSummary(id: string) {
    if (summaries[id]?.summary || summaries[id]?.loading) return;
    setSummaries(s => ({ ...s, [id]: { loading: true } }));
    try {
      const res = await fetch(`${API}/api/disclosures/${id}/summarize`, { method: "POST" });
      const data = await res.json();
      if (res.status === 402) {
        setSummaries(s => ({ ...s, [id]: { paywalled: true, error: data.error } }));
        if (data.quota) setQuota(data.quota);
      } else {
        setSummaries(s => ({ ...s, [id]: {
          summary: data.summary,
          keyPoints: data.keyPoints || [],
          impact: data.impact,
          context: data.context,
        }}));
        if (data.quota) setQuota(data.quota);
      }
    } catch {
      setSummaries(s => ({ ...s, [id]: { error: "要約生成エラー" } }));
    }
  }

  const items = Array.isArray(disclosures) ? disclosures : [];

  // Counts per type + direction
  const typeCounts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const d of items) c[d.type] = (c[d.type] || 0) + 1;
    return c;
  }, [items]);
  const dirCounts = useMemo(() => {
    const c: Record<string, number> = { positive: 0, negative: 0, neutral: 0 };
    for (const d of items) c[d.direction || "neutral"] = (c[d.direction || "neutral"] || 0) + 1;
    return c;
  }, [items]);

  // Top positive / negative impact callouts (for the summary)
  const topImpact = useMemo(() => {
    const pos = items.find(d => d.direction === "positive");
    const neg = items.find(d => d.direction === "negative");
    return { pos, neg };
  }, [items]);

  // Filter
  const filtered = useMemo(() => {
    return items.filter(d => {
      if (dirFilter !== "all" && (d.direction || "neutral") !== dirFilter) return false;
      if (query) {
        const q = query.toLowerCase();
        if (!d.code.toLowerCase().includes(q) && !d.name.toLowerCase().includes(q) && !d.title.toLowerCase().includes(q)) return false;
      }
      return true;
    });
  }, [items, dirFilter, query]);

  // Paginate — slice before grouping
  const visible = filtered.slice(0, visibleCount);
  const hasMore = filtered.length > visibleCount;
  const remaining = filtered.length - visibleCount;

  // Group by week → then by date within week
  const grouped = useMemo(() => {
    const byWeek: Record<string, Record<string, IRDisclosure[]>> = {};
    for (const d of visible) {
      const ws = weekStart(d.date);
      (byWeek[ws] ||= {});
      (byWeek[ws][d.date] ||= []).push(d);
    }
    return Object.entries(byWeek)
      .sort(([a], [b]) => b.localeCompare(a))
      .map(([ws, byDate]) => ({
        weekStart: ws,
        dates: Object.entries(byDate).sort(([a], [b]) => b.localeCompare(a)),
      }));
  }, [visible]);

  return (
    <main className="max-w-4xl mx-auto px-4 py-4">
      {/* Hero */}
      <div className="mb-4 flex items-start justify-between gap-3">
        <div className="flex-1 min-w-0">
          <h1 className="text-[17px] font-bold font-display leading-tight">
            <span className="brand-mark" />適時開示フィード
          </h1>
          <p className="text-[11px] text-text-secondary mt-1 leading-relaxed">
            上場企業の重要開示をリアルタイム配信・AIによる影響分析付き。業績修正・自社株買い・M&A・配当など、市場を動かす情報を
            <span className="inline-block px-1.5 bg-[#FDEAEA] text-[#CC2222] font-semibold mx-0.5 rounded-sm">ポジ</span>
            /
            <span className="inline-block px-1.5 bg-[#E8EEF8] text-[#1A55C8] font-semibold mx-0.5 rounded-sm">ネガ</span>
            で色分け表示します。
          </p>
        </div>
        {quota && (
          <div className="flex-shrink-0 text-right bg-surface border border-border-light rounded px-3 py-2">
            <div className="text-[9px] text-text-muted uppercase tracking-wider">本日のAI分析</div>
            <div className="font-mono text-[14px] font-bold mt-0.5">
              <span className={quota.remaining > 0 ? "text-accent" : "text-amber-600"}>{quota.used}</span>
              <span className="text-text-muted text-[10px]"> / {quota.limit}</span>
            </div>
            <div className="w-24 h-1 bg-border-light rounded mt-1 overflow-hidden">
              <div
                className={quota.remaining > 0 ? "bg-accent h-full" : "bg-amber-500 h-full"}
                style={{ width: `${(quota.used / quota.limit) * 100}%` }}
              />
            </div>
          </div>
        )}
      </div>

      {/* Summary dashboard */}
      {items.length > 0 && (
        <div className="mb-4 bg-surface border border-border-light rounded p-3">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div>
              <div className="text-[10px] text-text-muted font-medium mb-1.5">影響方向の分布</div>
              <div className="flex w-full overflow-hidden rounded-sm" style={{ height: 14 }}>
                {dirCounts.positive > 0 && <div style={{ width: `${(dirCounts.positive / items.length) * 100}%`, background: "#CC2222" }} />}
                {dirCounts.neutral > 0 && <div style={{ width: `${(dirCounts.neutral / items.length) * 100}%`, background: "#E5E5E3" }} />}
                {dirCounts.negative > 0 && <div style={{ width: `${(dirCounts.negative / items.length) * 100}%`, background: "#1A55C8" }} />}
              </div>
              <div className="flex justify-between text-[9px] text-text-muted mt-1 font-mono">
                <span className="text-[#CC2222] font-semibold">ポジ {dirCounts.positive}件</span>
                <span>中立 {dirCounts.neutral}件</span>
                <span className="text-[#1A55C8] font-semibold">ネガ {dirCounts.negative}件</span>
              </div>
            </div>
            <div className="border-l border-border-light pl-3 space-y-1.5">
              {topImpact.pos && (
                <div className="flex items-start gap-2">
                  <span className="inline-block w-1.5 h-1.5 rounded-full bg-[#CC2222] mt-1.5" />
                  <div className="text-[11px] min-w-0">
                    <span className="text-text-muted text-[9px]">最新ポジ　</span>
                    <button onClick={() => onSelect(topImpact.pos!.code)} className="font-mono text-text-primary hover:text-accent">
                      {topImpact.pos.code} {shortName(topImpact.pos.name)}
                    </button>
                    <span className="text-text-muted text-[9px] ml-1">{topImpact.pos.subtypeLabel || topImpact.pos.typeLabel}</span>
                  </div>
                </div>
              )}
              {topImpact.neg && (
                <div className="flex items-start gap-2">
                  <span className="inline-block w-1.5 h-1.5 rounded-full bg-[#1A55C8] mt-1.5" />
                  <div className="text-[11px] min-w-0">
                    <span className="text-text-muted text-[9px]">最新ネガ　</span>
                    <button onClick={() => onSelect(topImpact.neg!.code)} className="font-mono text-text-primary hover:text-accent">
                      {topImpact.neg.code} {shortName(topImpact.neg.name)}
                    </button>
                    <span className="text-text-muted text-[9px] ml-1">{topImpact.neg.subtypeLabel || topImpact.neg.typeLabel}</span>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Sticky filter bar */}
      <div className="mb-3 sticky top-0 z-10 bg-bg/95 backdrop-blur -mx-4 px-4 py-2 border-b border-border-light">
        <div className="flex items-center gap-2 flex-wrap mb-2">
          <div className="flex gap-1 flex-wrap">
            {TYPE_FILTERS.map(f => (
              <button
                key={f.key}
                onClick={() => setFilter(f.key)}
                className={`text-[11px] px-2.5 py-1 rounded transition-colors inline-flex items-center gap-1 ${
                  filter === f.key
                    ? "bg-[#1A1A1A] text-white font-semibold"
                    : "bg-surface border border-border-light text-text-secondary hover:bg-surface-hover"
                }`}
              >
                <span>{f.label}</span>
                {f.key !== "all" && typeCounts[f.key] > 0 && (
                  <span className={`text-[9px] font-mono ${filter === f.key ? "text-white/80" : "text-text-muted"}`}>
                    {typeCounts[f.key]}
                  </span>
                )}
              </button>
            ))}
          </div>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <div className="flex gap-1">
            {DIR_FILTERS.map(f => (
              <button
                key={f.key}
                onClick={() => setDirFilter(f.key)}
                className={`text-[10px] px-2 py-0.5 rounded transition-colors ${
                  dirFilter === f.key
                    ? "bg-[#1A1A1A] text-white font-semibold"
                    : `${f.cls || "bg-surface text-text-secondary"} border border-border-light hover:opacity-80`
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
            placeholder="コード・銘柄名・タイトルで検索..."
            className="text-[11px] px-2.5 py-1 border border-border rounded flex-1 min-w-[140px] max-w-[260px] focus:outline-none focus:border-accent"
          />
          <span className="text-[10px] text-text-muted font-mono ml-auto">
            {filtered.length}/{items.length} 件
          </span>
        </div>
      </div>

      {items.length === 0 ? (
        <div className="text-center py-16">
          <p className="text-[13px] text-text-muted">該当する開示情報はありません</p>
        </div>
      ) : filtered.length === 0 ? (
        <div className="py-12 text-center text-[13px] text-text-muted">フィルタに一致する開示はありません</div>
      ) : (
        <>
        <div className="space-y-5">
          {grouped.map(({ weekStart: ws, dates }) => {
            const { label, rel } = formatWeekHeader(ws, todayStr);
            return (
              <section key={ws}>
                <header className="flex items-center gap-2 mb-2 border-b-2 border-[#1A1A1A] pb-1">
                  <h2 className="text-[12px] font-semibold">{label}</h2>
                  <span className="text-[9px] px-1.5 py-0.5 rounded bg-accent-light text-accent font-semibold">{rel}</span>
                  <span className="text-[10px] text-text-muted font-mono">
                    {dates.reduce((a, [, list]) => a + list.length, 0)}件
                  </span>
                </header>
                <div className="space-y-3">
                  {dates.map(([date, list]) => {
                    const d = new Date(date);
                    const wk = d.getDay();
                    return (
                      <div key={date}>
                        <div className={`text-[10px] font-mono mb-1 ${WEEKDAY_CLASS[wk] || "text-text-muted"}`}>
                          {d.getMonth() + 1}/{d.getDate()}({WEEKDAY[wk]})
                        </div>
                        <div className="divide-y divide-border-light">
                          {list.map(item => {
                            const dirColor = item.direction === "positive"
                              ? "bg-[#FDEAEA] text-[#CC2222]"
                              : item.direction === "negative"
                              ? "bg-[#E8EEF8] text-[#1A55C8]"
                              : "bg-[#F5F5F3] text-text-secondary";
                            const sumState = summaries[item.id];
                            return (
                              <div key={item.id} className="py-2 hover:bg-surface-hover px-1 rounded-sm">
                                <div className="flex items-start gap-2">
                                  <div className="flex-1 min-w-0">
                                    <div className="flex items-center gap-1.5 mb-1 flex-wrap">
                                      <span className="text-[9px] text-accent bg-accent-light px-1 py-0.5 font-medium rounded-sm flex-shrink-0">
                                        {item.typeLabel}
                                      </span>
                                      {item.subtypeLabel && (
                                        <span className={`text-[9px] px-1 py-0.5 font-semibold rounded-sm flex-shrink-0 ${dirColor}`}>
                                          {item.subtypeLabel}
                                        </span>
                                      )}
                                      <button
                                        onClick={e => { e.stopPropagation(); onSelect(item.code); }}
                                        className="font-mono text-[10px] text-text-muted hover:text-accent hover:underline flex-shrink-0"
                                      >
                                        {item.code}
                                      </button>
                                      <span className="text-[11px] font-medium truncate">{item.name}</span>
                                      <span className="text-[10px] text-text-muted ml-auto flex-shrink-0">{item.sector}</span>
                                    </div>
                                    <p className="text-[11px] text-text-secondary leading-snug line-clamp-2">{item.title}</p>

                                    {sumState?.summary && (
                                      <div className="mt-2 p-2.5 bg-accent-light border-l-2 border-accent rounded-r">
                                        <div className="flex items-center gap-1.5 mb-1.5">
                                          <span className="text-[9px] font-bold text-accent tracking-wider">AI分析</span>
                                          {sumState.impact === "positive" && <span className="text-[8px] bg-[#CC2222] text-white px-1 py-0.5 rounded-sm">ポジティブ</span>}
                                          {sumState.impact === "negative" && <span className="text-[8px] bg-[#1A55C8] text-white px-1 py-0.5 rounded-sm">ネガティブ</span>}
                                          {sumState.impact === "neutral" && <span className="text-[8px] bg-neutral text-white px-1 py-0.5 rounded-sm">中立</span>}
                                        </div>
                                        <p className="text-[12px] text-text-primary leading-relaxed font-medium mb-1.5">{sumState.summary}</p>
                                        {sumState.keyPoints && sumState.keyPoints.length > 0 && (
                                          <ul className="space-y-0.5 mb-1.5">
                                            {sumState.keyPoints.map((kp, i) => (
                                              <li key={i} className="text-[11px] text-text-secondary leading-snug flex gap-1">
                                                <span className="text-accent flex-shrink-0">▸</span>
                                                <span>{kp}</span>
                                              </li>
                                            ))}
                                          </ul>
                                        )}
                                        {sumState.context && (
                                          <p className="text-[10px] text-text-muted italic leading-snug border-t border-accent/20 pt-1.5 mt-1.5">
                                            {sumState.context}
                                          </p>
                                        )}
                                      </div>
                                    )}

                                    {sumState?.paywalled && (
                                      <div className="mt-2 p-2.5 bg-amber-50 border-l-2 border-amber-400 rounded-r">
                                        <span className="text-[10px] font-semibold text-amber-700">プレミアム機能</span>
                                        <p className="text-[11px] text-amber-900 leading-snug">{sumState.error}</p>
                                      </div>
                                    )}
                                  </div>
                                  <div className="flex flex-col gap-1 flex-shrink-0">
                                    {!sumState?.summary && !sumState?.paywalled && (
                                      <button
                                        onClick={() => loadSummary(item.id)}
                                        disabled={sumState?.loading}
                                        className="text-[10px] px-2 py-1 bg-accent text-white font-medium rounded hover:bg-accent/90 disabled:opacity-50"
                                      >
                                        {sumState?.loading ? "..." : "AI分析"}
                                      </button>
                                    )}
                                    {item.pdfUrl && (
                                      <a href={item.pdfUrl} target="_blank" rel="noopener"
                                         className="text-[10px] text-accent text-center hover:underline px-1 py-0.5 border border-border-light rounded">
                                        PDF
                                      </a>
                                    )}
                                  </div>
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </section>
            );
          })}
        </div>

        {/* Load more */}
        {hasMore && (
          <div className="flex justify-center mt-4 mb-2">
            <button
              onClick={() => setVisibleCount(c => c + 25)}
              className="text-[12px] px-5 py-2 bg-surface border border-border rounded-sm font-medium text-text-secondary hover:bg-surface-hover hover:border-[#1A1A1A] transition-colors"
            >
              もっと読む <span className="text-text-muted font-mono">+{Math.min(25, remaining)}件</span>
            </button>
          </div>
        )}
        {!hasMore && filtered.length > 25 && (
          <div className="text-center mt-4 text-[10px] text-text-muted">全{filtered.length}件を表示しました</div>
        )}
        </>
      )}
    </main>
  );
}
