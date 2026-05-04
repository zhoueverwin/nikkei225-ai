import { useMemo, useState, useEffect } from "react";
import type { ResearchReport } from "../types";
import { TYPE_LABEL } from "../utils";

type TypeKey = "all" | "company" | "industry" | "macro" | "theme";
type SortKey = "newest" | "price_asc" | "price_desc";
type AccessKey = "all" | "unlocked" | "locked";

const TYPE_ORDER: TypeKey[] = ["all", "company", "industry", "macro", "theme"];
const TYPE_COLORS: Record<string, string> = {
  company:  "#CC2222",
  industry: "#0891B2",
  macro:    "#8B5CF6",
  theme:    "#D97706",
};

function shortDate(iso: string): string {
  if (!iso || iso.length < 10) return iso || "";
  return `${iso.slice(2, 4)}/${iso.slice(5, 7)}/${iso.slice(8, 10)}`;
}

function daysAgo(iso: string): number {
  if (!iso) return 9999;
  const d = new Date(iso);
  return Math.round((Date.now() - d.getTime()) / 86400000);
}

function freshnessLabel(days: number): { label: string; cls: string } | null {
  if (days < 0) return null;
  if (days <= 1) return { label: "新着", cls: "bg-[#CC2222] text-white" };
  if (days <= 7) return { label: `${days}日前`, cls: "bg-[#FDEAEA] text-[#CC2222]" };
  if (days <= 30) return { label: `${Math.ceil(days / 7)}週前`, cls: "bg-surface text-text-muted" };
  return null;
}

export default function ResearchList({ reports, onSelect }: {
  reports: ResearchReport[];
  onSelect: (id: string) => void;
  onSelectStock: (code: string) => void;
}) {
  const [typeFilter, setTypeFilter] = useState<TypeKey>("all");
  const [accessFilter, setAccessFilter] = useState<AccessKey>("all");
  const [sort, setSort] = useState<SortKey>("newest");
  const [query, setQuery] = useState("");
  const [visibleCount, setVisibleCount] = useState(20);
  useEffect(() => { setVisibleCount(20); }, [typeFilter, accessFilter, sort, query]);

  // Counts per type for chip badges
  const typeCounts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const r of reports) c[r.type] = (c[r.type] || 0) + 1;
    return c;
  }, [reports]);

  const unlockedCount = reports.filter(r => r.unlocked).length;

  // Most recent
  const latest = useMemo(() => {
    return [...reports].sort((a, b) => b.publishedAt.localeCompare(a.publishedAt))[0];
  }, [reports]);

  // Apply filters + sort
  const filtered = useMemo(() => {
    const arr = reports.filter(r => {
      if (typeFilter !== "all" && r.type !== typeFilter) return false;
      if (accessFilter === "unlocked" && !r.unlocked) return false;
      if (accessFilter === "locked" && r.unlocked) return false;
      if (query) {
        const q = query.toLowerCase();
        const hay = [r.title, r.companyName, r.sector, r.preview, r.summary, r.code].filter(Boolean).join(" ").toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    if (sort === "newest") {
      arr.sort((a, b) => b.publishedAt.localeCompare(a.publishedAt));
    } else if (sort === "price_asc") {
      arr.sort((a, b) => a.priceJpy - b.priceJpy);
    } else if (sort === "price_desc") {
      arr.sort((a, b) => b.priceJpy - a.priceJpy);
    }
    return arr;
  }, [reports, typeFilter, accessFilter, sort, query]);

  return (
    <main className="max-w-5xl mx-auto px-4 py-4">
      {/* Hero */}
      <div className="mb-4">
        <h1 className="text-[17px] font-bold font-display leading-tight">
          <span className="brand-mark" />AI研究レポート
        </h1>
        <p className="text-[11px] text-text-secondary mt-1 leading-relaxed">
          プロのアナリスト水準の分析を、AIが日本株専門で提供。企業・業界・マクロ・テーマの4カテゴリで
          <span className="inline-block px-1.5 bg-[#CC2222]/10 text-[#CC2222] font-semibold mx-0.5 rounded-sm">新着</span>
          から
          <span className="inline-block px-1.5 bg-surface border border-border-light text-text-muted font-semibold mx-0.5 rounded-sm">過去作</span>
          まで。
        </p>
      </div>

      {reports.length > 0 && (
        <>
          {/* Summary dashboard */}
          <div className="mb-4 bg-surface border border-border-light rounded p-3">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {/* Stats */}
              <div className="flex gap-2 flex-wrap">
                <StatCell label="総レポート数" value={reports.length} unit="件" />
                <StatCell
                  label="購入済"
                  value={unlockedCount}
                  unit="件"
                  highlight={unlockedCount > 0}
                  onClick={unlockedCount > 0 ? () => setAccessFilter("unlocked") : undefined}
                />
                <StatCell
                  label="未購入"
                  value={reports.length - unlockedCount}
                  unit="件"
                  onClick={() => setAccessFilter("locked")}
                />
              </div>
              {/* Latest report callout */}
              {latest && (
                <div className="border-l border-border-light pl-3">
                  <div className="text-[9px] text-text-muted uppercase tracking-wider mb-1">最新レポート</div>
                  <button
                    onClick={() => onSelect(latest.id)}
                    className="block w-full text-left hover:bg-surface-hover rounded p-1.5 -m-1.5"
                  >
                    <div className="flex items-center gap-1.5 mb-1">
                      <span
                        className="text-[9px] font-bold px-1.5 py-0.5 rounded-sm text-white"
                        style={{ background: TYPE_COLORS[latest.type] || "#8A8A8A" }}
                      >
                        {TYPE_LABEL[latest.type] || latest.type}
                      </span>
                      <span className="text-[9px] text-text-muted font-mono">{shortDate(latest.publishedAt)}</span>
                      {daysAgo(latest.publishedAt) <= 1 && (
                        <span className="text-[8px] bg-[#CC2222] text-white px-1 py-0.5 rounded-sm font-bold">NEW</span>
                      )}
                    </div>
                    <div className="text-[12px] font-semibold leading-snug line-clamp-2">{latest.title}</div>
                  </button>
                </div>
              )}
            </div>
          </div>

          {/* Sticky filter bar */}
          <div className="mb-3 sticky top-0 z-10 bg-bg/95 backdrop-blur -mx-4 px-4 py-2 border-b border-border-light space-y-1.5">
            <div className="flex items-center gap-2 flex-wrap">
              <div className="flex gap-1">
                {TYPE_ORDER.map(k => (
                  <button
                    key={k}
                    onClick={() => setTypeFilter(k)}
                    className={`text-[11px] px-2.5 py-1 rounded transition-colors inline-flex items-center gap-1 ${
                      typeFilter === k
                        ? "bg-[#1A1A1A] text-white font-semibold"
                        : "bg-surface border border-border-light text-text-secondary hover:bg-surface-hover"
                    }`}
                  >
                    <span>{k === "all" ? "すべて" : TYPE_LABEL[k]}</span>
                    {k !== "all" && typeCounts[k] > 0 && (
                      <span className={`text-[9px] font-mono ${typeFilter === k ? "text-white/80" : "text-text-muted"}`}>
                        {typeCounts[k]}
                      </span>
                    )}
                  </button>
                ))}
              </div>
            </div>
            <div className="flex items-center gap-2 flex-wrap">
              <div className="flex gap-1">
                {(["all", "unlocked", "locked"] as AccessKey[]).map(k => (
                  <button
                    key={k}
                    onClick={() => setAccessFilter(k)}
                    className={`text-[10px] px-2 py-0.5 rounded transition-colors ${
                      accessFilter === k
                        ? "bg-[#1A1A1A] text-white font-semibold"
                        : "bg-surface border border-border-light text-text-secondary hover:bg-surface-hover"
                    }`}
                  >
                    {k === "all" ? "全て" : k === "unlocked" ? "購入済のみ" : "未購入のみ"}
                  </button>
                ))}
              </div>
              <select
                value={sort}
                onChange={(e) => setSort(e.target.value as SortKey)}
                className="text-[11px] px-2 py-1 border border-border rounded bg-surface focus:outline-none focus:border-accent"
              >
                <option value="newest">新着順</option>
                <option value="price_asc">価格が低い順</option>
                <option value="price_desc">価格が高い順</option>
              </select>
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="タイトル・銘柄・セクターで検索..."
                className="text-[11px] px-2.5 py-1 border border-border rounded flex-1 min-w-[140px] max-w-[260px] focus:outline-none focus:border-accent"
              />
              <span className="text-[10px] text-text-muted font-mono ml-auto">
                {filtered.length}/{reports.length} 件
              </span>
            </div>
          </div>
        </>
      )}

      {reports.length === 0 ? (
        <div className="text-center py-16">
          <p className="text-[13px] text-text-muted">レポートはまだありません</p>
          <p className="text-[10px] text-text-muted mt-1">新しいレポートが発行されるとここに表示されます</p>
        </div>
      ) : filtered.length === 0 ? (
        <div className="py-12 text-center text-[13px] text-text-muted">該当するレポートはありません</div>
      ) : (
        <>
        <div className="grid gap-3 md:grid-cols-2">
          {filtered.slice(0, visibleCount).map(r => {
            const days = daysAgo(r.publishedAt);
            const fresh = freshnessLabel(days);
            const typeColor = TYPE_COLORS[r.type] || "#8A8A8A";
            return (
              <button
                key={r.id}
                onClick={() => onSelect(r.id)}
                className="text-left bg-surface border border-border-light rounded p-3 hover:border-[#1A1A1A] hover:shadow-sm transition-all group"
              >
                {/* Header row: type + cover emoji + freshness */}
                <div className="flex items-start justify-between gap-2 mb-2">
                  <div className="flex items-center gap-2 min-w-0">
                    {r.coverEmoji && <span className="text-[18px] leading-none flex-shrink-0">{r.coverEmoji}</span>}
                    <span
                      className="text-[9px] font-bold px-1.5 py-0.5 rounded-sm text-white flex-shrink-0"
                      style={{ background: typeColor }}
                    >
                      {TYPE_LABEL[r.type] || r.type}
                    </span>
                    {fresh && (
                      <span className={`text-[9px] px-1.5 py-0.5 rounded-sm font-semibold flex-shrink-0 ${fresh.cls}`}>
                        {fresh.label}
                      </span>
                    )}
                  </div>
                  <span className={`text-[9px] px-1.5 py-0.5 font-semibold rounded-sm flex-shrink-0 ${
                    r.unlocked ? "bg-[#ECFDF5] text-[#059669] border border-[#059669]/20" : "bg-surface text-text-muted border border-border-light"
                  }`}>
                    {r.unlocked ? "✓ 読了可" : "🔒 未購入"}
                  </span>
                </div>

                {/* Code + company (if applicable) */}
                {(r.code || r.companyName) && (
                  <div className="flex items-center gap-1.5 mb-1.5 text-[10px]">
                    {r.code && <span className="font-mono text-text-muted">{r.code}</span>}
                    {r.companyName && <span className="text-text-secondary truncate">{r.companyName}</span>}
                    {r.sector && <span className="text-text-muted ml-auto flex-shrink-0">{r.sector}</span>}
                  </div>
                )}

                {/* Title */}
                <h3 className="text-[13px] font-bold leading-snug mb-2 group-hover:text-accent transition-colors">{r.title}</h3>

                {/* Preview */}
                {r.preview && <p className="text-[11px] text-text-secondary leading-snug line-clamp-3 mb-2">{r.preview}</p>}

                {/* Tags */}
                {r.tags && r.tags.length > 0 && (
                  <div className="flex gap-1 flex-wrap mb-2">
                    {r.tags.slice(0, 3).map(t => (
                      <span key={t} className="text-[9px] px-1.5 py-0.5 bg-surface border border-border-light rounded text-text-muted">
                        #{t}
                      </span>
                    ))}
                  </div>
                )}

                {/* Footer: author + date + price */}
                <div className="flex items-center justify-between text-[10px] pt-2 border-t border-border-light">
                  <div className="flex items-center gap-2 text-text-muted min-w-0">
                    <span className="truncate">{r.author}</span>
                    <span className="font-mono flex-shrink-0">{shortDate(r.publishedAt)}</span>
                  </div>
                  <span className={`font-bold flex-shrink-0 ${r.unlocked ? "text-[#059669]" : "text-accent"}`}>
                    {r.unlocked ? "購入済" : `¥${r.priceJpy.toLocaleString()}`}
                  </span>
                </div>
              </button>
            );
          })}
        </div>

        {/* Load more */}
        {filtered.length > visibleCount && (
          <div className="flex justify-center mt-4 mb-2">
            <button
              onClick={() => setVisibleCount(c => c + 20)}
              className="text-[12px] px-5 py-2 bg-surface border border-border rounded-sm font-medium text-text-secondary hover:bg-surface-hover hover:border-[#1A1A1A] transition-colors"
            >
              もっと読む <span className="text-text-muted font-mono">+{Math.min(20, filtered.length - visibleCount)}件</span>
            </button>
          </div>
        )}
        {filtered.length <= visibleCount && filtered.length > 20 && (
          <div className="text-center mt-4 text-[10px] text-text-muted">全{filtered.length}件を表示しました</div>
        )}
        </>
      )}
    </main>
  );
}

function StatCell({
  label, value, unit, highlight, onClick,
}: {
  label: string;
  value: number;
  unit?: string;
  highlight?: boolean;
  onClick?: () => void;
}) {
  const cls = highlight
    ? "border-[#059669]/30 bg-[#ECFDF5]"
    : "border-border-light bg-surface";
  const valCls = highlight ? "text-[#059669]" : "text-text-primary";
  return (
    <button
      onClick={onClick}
      className={`flex flex-col items-start px-3 py-2 border rounded min-w-[72px] transition-all ${cls} ${onClick ? "hover:scale-[1.02] hover:shadow-sm cursor-pointer" : "cursor-default"}`}
      disabled={!onClick}
    >
      <span className="text-[9px] text-text-muted uppercase tracking-wider">{label}</span>
      <span className={`font-mono text-[18px] font-bold leading-none mt-1 ${valCls}`}>
        {value}
        {unit && <span className="text-[10px] font-sans font-medium ml-0.5">{unit}</span>}
      </span>
    </button>
  );
}
