import { useMemo, useState } from "react";
import type { CalendarEntry } from "../types";

const WEEKDAY = ["日", "月", "火", "水", "木", "金", "土"];
const WEEKDAY_CLASS: Record<number, string> = {
  0: "text-[#CC2222]",  // Sunday — red
  6: "text-[#2563EB]",  // Saturday — blue
};

type DateFilter =
  | { kind: "all" }
  | { kind: "today" }
  | { kind: "thisWeek" }
  | { kind: "nextWeek" }
  | { kind: "date"; date: string };

const DATE_FILTERS: { key: DateFilter["kind"]; label: string }[] = [
  { key: "all",      label: "すべて" },
  { key: "today",    label: "今日" },
  { key: "thisWeek", label: "今週" },
  { key: "nextWeek", label: "来週" },
];

function isoDate(d: Date): string {
  // Use LOCAL date components — avoid toISOString() which converts to UTC and
  // shifts the date by 1 in positive-offset zones like JST (+09:00).
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function daysBetween(a: Date, b: Date): number {
  const ms = a.setHours(0, 0, 0, 0) - b.setHours(0, 0, 0, 0);
  return Math.round(ms / 86400000);
}

function shortName(name: string): string {
  const s = name.replace(/ホールディングス$/, "HD").replace(/株式会社|㈱/g, "").replace(/グループ本社$/, "G");
  return s.length <= 10 ? s : s.slice(0, 10) + "…";
}

// Build a calendar month grid — 6 weeks × 7 days — leading/trailing cells belong to adjacent months
function buildMonthGrid(year: number, month0: number): { date: string; inMonth: boolean }[] {
  const first = new Date(year, month0, 1);
  // Japanese-calendar convention starts Sunday as column 0
  const startOffset = first.getDay();
  const cells: { date: string; inMonth: boolean }[] = [];
  const gridStart = new Date(year, month0, 1 - startOffset);
  for (let i = 0; i < 42; i++) {
    const d = new Date(gridStart);
    d.setDate(gridStart.getDate() + i);
    cells.push({
      date: isoDate(d),
      inMonth: d.getMonth() === month0,
    });
  }
  return cells;
}

// Map count → background color (赤 = positive Japanese sentiment; denser = busier)
function heatColor(count: number): { bg: string; fg: string } {
  if (count === 0) return { bg: "transparent", fg: "#1A1A1A" };
  if (count >= 15)   return { bg: "#CC2222", fg: "#FFFFFF" };
  if (count >= 10)   return { bg: "#E85555", fg: "#FFFFFF" };
  if (count >= 5)    return { bg: "#FDEAEA", fg: "#CC2222" };
  return                    { bg: "#FFF5F5", fg: "#CC2222" };
}

function MonthGrid({
  items, year, month0, today, selectedDate, isDateInScope, onPickDate, onPrev, onNext, onThisMonth, canPrev, canNext,
}: {
  items: CalendarEntry[];
  year: number;
  month0: number;
  today: string;
  selectedDate: string | null;
  isDateInScope: (date: string) => boolean;
  onPickDate: (date: string) => void;
  onPrev: () => void;
  onNext: () => void;
  onThisMonth: () => void;
  canPrev: boolean;
  canNext: boolean;
}) {
  // Group items by ISO date for this month
  const byDate: Record<string, CalendarEntry[]> = {};
  for (const e of items) (byDate[e.date] ||= []).push(e);

  const cells = buildMonthGrid(year, month0);
  const todayMonth = new Date(today).getMonth();
  const todayYear = new Date(today).getFullYear();
  const isThisMonth = year === todayYear && month0 === todayMonth;

  return (
    <div className="bg-surface border border-border-light rounded overflow-hidden">
      {/* Month header */}
      <div className="flex items-center justify-between px-3 py-2 bg-[#FAFAF8] border-b border-border-light">
        <div className="flex items-center gap-2">
          <button
            onClick={onPrev}
            disabled={!canPrev}
            className="text-[11px] px-2 py-0.5 rounded hover:bg-surface-hover text-text-secondary disabled:opacity-30 disabled:cursor-not-allowed"
            aria-label="前の月"
          >
            ‹
          </button>
          <span className="font-semibold text-[13px]">{year}年{month0 + 1}月</span>
          <button
            onClick={onNext}
            disabled={!canNext}
            className="text-[11px] px-2 py-0.5 rounded hover:bg-surface-hover text-text-secondary disabled:opacity-30 disabled:cursor-not-allowed"
            aria-label="次の月"
          >
            ›
          </button>
          {!isThisMonth && (
            <button
              onClick={onThisMonth}
              className="text-[10px] px-2 py-0.5 ml-2 rounded bg-accent-light text-accent hover:underline"
            >
              今月へ
            </button>
          )}
        </div>
        <div className="text-[9px] text-text-muted">
          <span className="inline-block w-2.5 h-2.5 bg-[#FFF5F5] mr-1 align-middle"></span>少
          <span className="inline-block w-2.5 h-2.5 bg-[#FDEAEA] mr-1 ml-2 align-middle"></span>中
          <span className="inline-block w-2.5 h-2.5 bg-[#E85555] mr-1 ml-2 align-middle"></span>多
          <span className="inline-block w-2.5 h-2.5 bg-[#CC2222] mr-1 ml-2 align-middle"></span>決算集中
        </div>
      </div>

      {/* Weekday headers */}
      <div className="grid grid-cols-7 border-b border-border-light">
        {WEEKDAY.map((w, i) => (
          <div
            key={w}
            className={`text-center text-[10px] font-semibold py-1.5 ${WEEKDAY_CLASS[i] || "text-text-secondary"}`}
          >
            {w}
          </div>
        ))}
      </div>

      {/* Day cells — 6 rows × 7 cols */}
      <div className="grid grid-cols-7" style={{ gridAutoRows: "minmax(78px, auto)" }}>
        {cells.map(({ date, inMonth }, idx) => {
          const entries = byDate[date] || [];
          const count = entries.length;
          const d = new Date(date);
          const dayNum = d.getDate();
          const wk = d.getDay();
          const isToday = date === today;
          const isSelected = date === selectedDate;
          const inScope = inMonth && isDateInScope(date);
          const heat = heatColor(count);
          const clickable = count > 0;
          const wkClass = WEEKDAY_CLASS[wk] || "";
          const dimmed = !inMonth || !inScope;

          return (
            <button
              key={date + idx}
              onClick={() => clickable && onPickDate(date)}
              disabled={!clickable}
              className={`relative border-r border-b border-border-light p-1.5 text-left transition-all ${
                !inMonth ? "bg-[#FAFAF8] opacity-40" : !inScope ? "opacity-30" : ""
              } ${clickable ? "hover:ring-2 hover:ring-[#1A1A1A] hover:ring-inset hover:z-10 cursor-pointer" : "cursor-default"} ${
                isSelected ? "ring-2 ring-[#CC2222] ring-inset z-10" : isToday ? "ring-2 ring-[#1A1A1A] ring-inset" : ""
              }`}
              style={{ background: inMonth ? heat.bg : undefined }}
              title={dimmed && count > 0 ? `${date}: ${count}社 (クリックで絞り込み)` : undefined}
            >
              {/* Date header row */}
              <div className="flex items-start justify-between mb-0.5">
                <span
                  className={`font-mono text-[11px] font-semibold ${isToday ? "bg-[#1A1A1A] text-white px-1 rounded" : ""}`}
                  style={{ color: isToday ? undefined : (count >= 10 ? heat.fg : (inMonth ? (wkClass ? undefined : "#1A1A1A") : "#8A8A8A")) }}
                >
                  <span className={isToday ? "" : wkClass}>{dayNum}</span>
                </span>
                {count > 0 && (
                  <span
                    className="font-mono text-[9px] font-bold px-1 rounded"
                    style={{
                      background: count >= 10 ? "rgba(255,255,255,0.85)" : "rgba(204,34,34,0.15)",
                      color: count >= 10 ? heat.bg : "#CC2222",
                    }}
                  >
                    {count}社
                  </span>
                )}
              </div>

              {/* Top 3 company codes (only for in-month cells with data) */}
              {inMonth && count > 0 && (
                <div className="space-y-0.5">
                  {entries.slice(0, 3).map(e => (
                    <div
                      key={e.code}
                      className="font-mono text-[9.5px] leading-tight truncate"
                      style={{ color: count >= 10 ? "rgba(255,255,255,0.92)" : "#1A1A1A" }}
                      title={e.name}
                    >
                      <span className="opacity-70">{e.code}</span> {shortName(e.name).slice(0, 6)}
                    </div>
                  ))}
                  {count > 3 && (
                    <div
                      className="font-mono text-[8.5px] italic"
                      style={{ color: count >= 10 ? "rgba(255,255,255,0.75)" : "#8A8A8A" }}
                    >
                      +{count - 3}社
                    </div>
                  )}
                </div>
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
}

function formatPeriod(fp: string): string {
  // "Full Year" → "通期"
  if (fp === "Full Year") return "通期";
  if (fp === "Q1") return "Q1";
  if (fp === "Q2") return "Q2";
  if (fp === "Q3") return "Q3";
  return fp || "-";
}

// Month-summary strip — one bar per month with totals; click to jump grid
function MonthSummaryBar({
  byMonth, active, onPick,
}: {
  byMonth: { year: number; month0: number; count: number }[];
  active: { year: number; month0: number };
  onPick: (year: number, month0: number) => void;
}) {
  if (byMonth.length === 0) return null;
  const max = Math.max(...byMonth.map(m => m.count));
  return (
    <div className="flex gap-1">
      {byMonth.map(({ year, month0, count }) => {
        const isActive = year === active.year && month0 === active.month0;
        const fillPct = (count / max) * 100;
        return (
          <button
            key={`${year}-${month0}`}
            onClick={() => onPick(year, month0)}
            className={`relative flex-1 flex flex-col items-center justify-end px-2 py-2 min-w-[60px] rounded overflow-hidden transition-all ${
              isActive
                ? "bg-[#1A1A1A] text-white"
                : "bg-surface border border-border-light hover:border-[#1A1A1A] text-text-secondary"
            }`}
          >
            {/* Background bar fill */}
            {!isActive && (
              <div
                className="absolute bottom-0 left-0 right-0 bg-[#FDEAEA] -z-0"
                style={{ height: `${fillPct}%` }}
              />
            )}
            <div className="relative z-10 text-center">
              <div className="text-[10px] font-medium">{year}/{month0 + 1}</div>
              <div className={`font-mono font-bold text-[14px] leading-none mt-0.5 ${isActive ? "" : "text-[#CC2222]"}`}>
                {count}
                <span className="text-[9px] font-sans font-medium ml-0.5">社</span>
              </div>
            </div>
          </button>
        );
      })}
    </div>
  );
}

export default function EarningsCalendar({ data, onSelect }: { data: CalendarEntry[]; onSelect: (code: string) => void }) {
  const items = Array.isArray(data) ? data : [];
  const [dateFilter, setDateFilter] = useState<DateFilter>({ kind: "all" });
  const [confirmedOnly, setConfirmedOnly] = useState(false);
  const [query, setQuery] = useState("");
  const [activeSector, setActiveSector] = useState<string | null>(null);
  const todayStr = isoDate(new Date());
  const today = new Date(todayStr);
  const [viewMonth, setViewMonth] = useState<{ year: number; month0: number }>({
    year: today.getFullYear(), month0: today.getMonth(),
  });

  // Week boundaries (Monday-start; Japan uses Mon-Fri weekdays)
  const weekStart = new Date(today);
  weekStart.setDate(weekStart.getDate() - ((today.getDay() + 6) % 7));
  const weekEnd = new Date(weekStart);
  weekEnd.setDate(weekEnd.getDate() + 6);
  const nextWeekStart = new Date(weekEnd);
  nextWeekStart.setDate(nextWeekStart.getDate() + 1);
  const nextWeekEnd = new Date(nextWeekStart);
  nextWeekEnd.setDate(nextWeekEnd.getDate() + 6);

  // Single predicate — also used by the grid to dim out-of-scope cells
  const isDateInScope = (dateStr: string) => {
    if (dateFilter.kind === "all") return true;
    if (dateFilter.kind === "today") return dateStr === todayStr;
    if (dateFilter.kind === "date") return dateStr === dateFilter.date;
    const d = new Date(dateStr);
    if (dateFilter.kind === "thisWeek") return d >= weekStart && d <= weekEnd;
    if (dateFilter.kind === "nextWeek") return d >= nextWeekStart && d <= nextWeekEnd;
    return true;
  };

  // Apply filters
  const filtered = useMemo(() => {
    return items.filter(e => {
      if (!isDateInScope(e.date)) return false;
      if (confirmedOnly && !e.confirmed) return false;
      if (activeSector && e.sector !== activeSector) return false;
      if (query) {
        const q = query.toLowerCase();
        if (!e.code.toLowerCase().includes(q) && !e.name.toLowerCase().includes(q)) return false;
      }
      return true;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [items, dateFilter, confirmedOnly, query, activeSector, todayStr]);

  // Group by date
  const grouped = useMemo(() => {
    const map: Record<string, CalendarEntry[]> = {};
    for (const e of filtered) (map[e.date] ||= []).push(e);
    return Object.entries(map).sort(([a], [b]) => a.localeCompare(b));
  }, [filtered]);

  // Monthly totals for the cross-month summary bar
  const byMonth = useMemo(() => {
    const map = new Map<string, { year: number; month0: number; count: number }>();
    for (const e of items) {
      const d = new Date(e.date);
      const key = `${d.getFullYear()}-${d.getMonth()}`;
      const cur = map.get(key);
      if (cur) cur.count++;
      else map.set(key, { year: d.getFullYear(), month0: d.getMonth(), count: 1 });
    }
    return Array.from(map.values()).sort((a, b) => a.year - b.year || a.month0 - b.month0);
  }, [items]);

  // Summary metrics
  const todayCount = items.filter(e => e.date === todayStr).length;
  const thisWeekCount = items.filter(e => { const d = new Date(e.date); return d >= weekStart && d <= weekEnd; }).length;
  const nextWeekCount = items.filter(e => { const d = new Date(e.date); return d >= nextWeekStart && d <= nextWeekEnd; }).length;
  const distinctCompanyCount = new Set(items.map(e => e.code)).size;

  // Sector list for filter
  const allSectors = useMemo(() => {
    const set = new Set<string>();
    for (const e of items) if (e.sector) set.add(e.sector);
    return Array.from(set).sort();
  }, [items]);

  // Month navigation bounds — determine from available data
  const monthsWithData = useMemo(() => {
    const set = new Set<string>();
    for (const e of items) {
      const d = new Date(e.date);
      set.add(`${d.getFullYear()}-${d.getMonth()}`);
    }
    return set;
  }, [items]);
  const canPrev = (() => {
    const prev = new Date(viewMonth.year, viewMonth.month0 - 1, 1);
    return monthsWithData.has(`${prev.getFullYear()}-${prev.getMonth()}`);
  })();
  const canNext = (() => {
    const next = new Date(viewMonth.year, viewMonth.month0 + 1, 1);
    return monthsWithData.has(`${next.getFullYear()}-${next.getMonth()}`);
  })();


  return (
    <main className="max-w-5xl mx-auto px-4 py-4">
      {/* Title + subtitle */}
      <div className="mb-4">
        <h1 className="text-[17px] font-bold font-display leading-tight">
          <span className="brand-mark" />決算発表カレンダー
        </h1>
        <p className="text-[11px] text-text-secondary mt-1 leading-relaxed">
          日経225構成銘柄の決算発表日程。
          <span className="inline-block px-1.5 bg-[#FDEAEA] text-[#CC2222] font-semibold mx-0.5 rounded-sm">★</span>
          は決算集中日（10社以上）、
          <span className="inline-block px-1.5 bg-[#E5E5E3] text-[#1A1A1A] font-semibold mx-0.5 rounded-sm">本日</span>
          マーカーで今日の発表がすぐわかります。行をクリックで銘柄詳細へ。
        </p>
        <p className="text-[9px] text-text-muted font-mono mt-1">本日: {todayStr} ({WEEKDAY[today.getDay()]})</p>
      </div>

      {/* Summary row: quick stats + month-summary tabs */}
      <div className="mb-4 bg-surface border border-border-light rounded p-3">
        <div className="flex gap-4 flex-wrap mb-3">
          <StatCell label="今日"     value={todayCount}     unit="社" highlight={todayCount > 0} onClick={() => setDateFilter({ kind: "today" })} />
          <StatCell label="今週"     value={thisWeekCount}  unit="社" onClick={() => setDateFilter({ kind: "thisWeek" })} />
          <StatCell label="来週"     value={nextWeekCount}  unit="社" onClick={() => setDateFilter({ kind: "nextWeek" })} />
          <StatCell label="銘柄数"   value={distinctCompanyCount} unit="社" subLabel="/ 225社中" />
        </div>
        <div>
          <div className="text-[10px] text-text-muted font-medium mb-1.5">月別発表数（クリックで移動）</div>
          <MonthSummaryBar
            byMonth={byMonth}
            active={viewMonth}
            onPick={(y, m) => setViewMonth({ year: y, month0: m })}
          />
        </div>
      </div>

      {/* Monthly calendar grid */}
      <div className="mb-4">
        <MonthGrid
          items={items}
          year={viewMonth.year}
          month0={viewMonth.month0}
          today={todayStr}
          selectedDate={dateFilter.kind === "date" ? dateFilter.date : null}
          isDateInScope={isDateInScope}
          onPickDate={(date) => setDateFilter({ kind: "date", date })}
          onPrev={() => {
            const d = new Date(viewMonth.year, viewMonth.month0 - 1, 1);
            setViewMonth({ year: d.getFullYear(), month0: d.getMonth() });
          }}
          onNext={() => {
            const d = new Date(viewMonth.year, viewMonth.month0 + 1, 1);
            setViewMonth({ year: d.getFullYear(), month0: d.getMonth() });
          }}
          onThisMonth={() => setViewMonth({ year: today.getFullYear(), month0: today.getMonth() })}
          canPrev={canPrev}
          canNext={canNext}
        />
      </div>

      {/* Filter bar */}
      <div className="mb-3 flex items-center gap-2 flex-wrap sticky top-0 z-10 bg-bg/95 backdrop-blur -mx-4 px-4 py-2 border-b border-border-light">
        <div className="flex gap-1">
          {DATE_FILTERS.map(f => (
            <button
              key={f.key}
              onClick={() => setDateFilter({ kind: f.key } as DateFilter)}
              className={`text-[11px] px-2.5 py-1 rounded transition-colors ${
                dateFilter.kind === f.key
                  ? "bg-[#1A1A1A] text-white font-semibold"
                  : "bg-surface border border-border-light text-text-secondary hover:bg-surface-hover"
              }`}
            >
              {f.label}
            </button>
          ))}
          {/* Active single-date chip (appears when user clicks a grid cell) */}
          {dateFilter.kind === "date" && (
            <button
              onClick={() => setDateFilter({ kind: "all" })}
              className="text-[11px] px-2 py-1 rounded bg-[#CC2222] text-white font-semibold inline-flex items-center gap-1"
              title="この絞り込みを解除"
            >
              <span>{(() => {
                const d = new Date(dateFilter.date);
                return `${d.getMonth() + 1}/${d.getDate()} (${WEEKDAY[d.getDay()]})のみ`;
              })()}</span>
              <span className="opacity-80">✕</span>
            </button>
          )}
        </div>

        {/* 確定のみ toggle — now an orthogonal checkbox */}
        <label className={`text-[11px] inline-flex items-center gap-1 px-2 py-1 rounded border cursor-pointer ${
          confirmedOnly ? "border-[#1A1A1A] bg-[#FAFAF8]" : "border-border-light text-text-secondary"
        }`}>
          <input
            type="checkbox"
            checked={confirmedOnly}
            onChange={e => setConfirmedOnly(e.target.checked)}
            className="w-3 h-3"
          />
          確定のみ
        </label>

        <select
          value={activeSector ?? ""}
          onChange={(e) => setActiveSector(e.target.value || null)}
          className="text-[11px] px-2 py-1 border border-border rounded bg-surface focus:outline-none focus:border-accent"
        >
          <option value="">全セクター</option>
          {allSectors.map(s => <option key={s} value={s}>{s}</option>)}
        </select>
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="コードまたは銘柄名で検索..."
          className="text-[11px] px-2.5 py-1 border border-border rounded flex-1 min-w-[140px] max-w-[240px] focus:outline-none focus:border-accent"
        />
        <span className="text-[10px] text-text-muted font-mono ml-auto">
          {filtered.length}/{items.length} 件
        </span>
      </div>

      {/* Grouped by date */}
      {grouped.length === 0 ? (
        <div className="py-16 text-center text-[13px] text-text-muted">
          該当する発表予定はありません
        </div>
      ) : (
        <div className="space-y-3">
          {grouped.map(([date, entries]) => {
            const d = new Date(date);
            const wkIdx = d.getDay();
            const wk = WEEKDAY[wkIdx];
            const isToday = date === todayStr;
            const isPast = date < todayStr;
            const isBusy = entries.length >= 10;
            const daysFromToday = daysBetween(new Date(date), new Date(todayStr));
            const relLabel = daysFromToday === 0 ? "本日" : daysFromToday === 1 ? "明日" : daysFromToday === -1 ? "昨日" : daysFromToday > 0 ? `${daysFromToday}日後` : `${Math.abs(daysFromToday)}日前`;

            return (
              <section key={date} className={isPast ? "opacity-60" : ""}>
                <header className={`flex items-center gap-2 px-3 py-2 rounded-t ${isToday ? "bg-[#1A1A1A] text-white" : "bg-[#FAFAF8] border border-border-light"}`}>
                  <span className={`font-mono text-[13px] font-bold ${isToday ? "" : WEEKDAY_CLASS[wkIdx] || ""}`}>
                    {d.getMonth() + 1}/{d.getDate()}
                  </span>
                  <span className={`text-[11px] font-medium ${isToday ? "" : WEEKDAY_CLASS[wkIdx] || "text-text-secondary"}`}>
                    ({wk})
                  </span>
                  <span className={`text-[9px] px-1.5 py-0.5 rounded font-semibold ${isToday ? "bg-white text-[#1A1A1A]" : "bg-accent-light text-accent"}`}>
                    {relLabel}
                  </span>
                  <span className={`text-[10px] ${isToday ? "text-white/70" : "text-text-muted"}`}>
                    {entries.length}社
                  </span>
                  {isBusy && (
                    <span className={`text-[9px] px-1.5 py-0.5 rounded font-bold ${isToday ? "bg-[#CC2222] text-white" : "bg-[#FDEAEA] text-[#CC2222]"}`}>
                      ★ 決算集中日
                    </span>
                  )}
                </header>
                <div className="border border-t-0 border-border-light rounded-b overflow-hidden">
                  <table className="w-full">
                    <tbody>
                      {entries.map((e, i) => (
                        <tr
                          key={e.code + e.date}
                          onClick={() => onSelect(e.code)}
                          className={`cursor-pointer text-[11px] hover:bg-[#FAFAF8] ${i > 0 ? "border-t border-border-light" : ""}`}
                        >
                          <td className="font-mono text-[10px] text-text-muted px-3 py-2 w-[56px]">{e.code}</td>
                          <td className="py-2 pr-2 font-sans font-medium truncate max-w-[240px]">{shortName(e.name)}</td>
                          <td className="py-2 pr-2 text-text-secondary font-sans text-[10px] whitespace-nowrap">{e.sector}</td>
                          <td className="py-2 pr-2 text-[10px] whitespace-nowrap">
                            <span className="inline-block px-1.5 py-0.5 bg-[#F5F5F3] rounded font-mono">{formatPeriod(e.fiscalPeriod)}</span>
                          </td>
                          <td className="py-2 pr-3 text-[10px] whitespace-nowrap text-right">
                            {e.confirmed ? (
                              <span className="inline-flex items-center gap-1 text-text-muted">
                                <span className="w-1 h-1 rounded-full bg-[#059669]" />確定
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-1 text-text-muted">
                                <span className="w-1 h-1 rounded-full bg-[#D97706]" />予定
                              </span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
            );
          })}
        </div>
      )}
    </main>
  );
}

function StatCell({
  label, value, unit, subLabel, highlight, onClick,
}: {
  label: string;
  value: number;
  unit?: string;
  subLabel?: string;
  highlight?: boolean;
  onClick?: () => void;
}) {
  const cls = highlight
    ? "border-[#CC2222]/30 bg-[#FDEAEA]"
    : "border-border-light bg-surface";
  const valCls = highlight ? "text-[#CC2222]" : "text-text-primary";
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
      {subLabel && (
        <span className="text-[9px] text-text-muted font-mono mt-0.5 leading-none">{subLabel}</span>
      )}
    </button>
  );
}
