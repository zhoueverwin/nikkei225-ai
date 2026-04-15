import { useState, useEffect, useRef, useCallback } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import MarketBar from "./components/MarketBar";
import { SkeletonCard, SkeletonReport } from "./components/Skeleton";
import CandlestickChart from "./components/CandlestickChart";
import FinancialCharts from "./components/FinancialCharts";
import CompanyStats from "./components/CompanyStats";
import CompanyNews from "./components/CompanyNews";
import "./App.css";

const API = "";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------
type MarketData = { indices: { name: string; value: string; change: string; positive: boolean }[]; updated_at: string; stale: boolean };

type SignalLevel = "very_positive" | "positive" | "neutral" | "negative" | "very_negative" | "not_reported";

type Earning = {
  code: string;
  name: string;
  signal: SignalLevel;
  signalScore: number | null;
  netIncomeChange: string;
  metrics: { name: string; value: string; change: string }[];
  summary: string;
  filingDate: string;
  fiscalYear: string;
  fiscalPeriod: string;
};

type StockReaction = {
  latestClose: string;
  latestDate: string;
  dayChange: string;
  dayPositive: boolean;
  monthChange: string;
  monthPositive: boolean;
};

type ReportData = {
  code: string;
  name: string;
  sector: string;
  report: {
    title?: string;
    signal?: string;
    summary?: string;
    metrics?: { name: string; value: string; change: string }[];
    plTable?: { item: string; prev: string; curr: string; change: string; highlight?: boolean }[];
    balanceSheet?: { items: { item: string; prev: string; curr: string; change: string }[] };
    riskFlags?: string[];
  };
  financials: Record<string, unknown> | null;
  prices: { date: string; open: number; high: number; low: number; close: number; volume: number }[];
  stockReaction: StockReaction | null;
  edinet: {
    title: string;
    filingDate: string;
    description: string;
    risks: string;
    revenueHistory: { period: string; value: number; label: string }[];
    profitHistory: { period: string; value: number; label: string }[];
    employees: number | null;
  } | null;
  finHistory: {
    period: string; revenue: number | null; operatingProfit: number | null;
    pretaxProfit: number | null; netIncome: number | null;
    opMargin: number | null; niMargin: number | null;
    eps: number | null; bps: number | null; dps: number | null;
    totalAssets: number | null; equity: number | null; equityRatio: number | null;
  }[];
};

type ChatMessage = { role: "user" | "assistant"; content: string; outOfContext?: boolean };

// ---------------------------------------------------------------------------
// 5-level signal helpers
// ---------------------------------------------------------------------------
const SIGNAL: Record<string, { dot: string; label: string; labelClass: string }> = {
  very_positive: { dot: "bg-positive", label: "強気", labelClass: "text-positive" },
  positive: { dot: "bg-positive/60", label: "やや強気", labelClass: "text-positive" },
  neutral: { dot: "bg-neutral", label: "中立", labelClass: "text-neutral" },
  negative: { dot: "bg-negative/60", label: "やや弱気", labelClass: "text-negative" },
  very_negative: { dot: "bg-negative", label: "弱気", labelClass: "text-negative" },
  not_reported: { dot: "bg-border", label: "未発表", labelClass: "text-text-muted" },
};

export function formatOku(value: string): string {
  // Convert 百万円 display values to 億円 where appropriate
  // Input like "3,736,843" (百万円) → "37,368億円" or "3.74兆円"
  const num = parseFloat(value.replace(/,/g, "").replace(/[^0-9.-]/g, ""));
  if (isNaN(num)) return value;
  if (Math.abs(num) >= 1000000) return `${(num / 1000000).toFixed(2)}兆円`;
  if (Math.abs(num) >= 100) return `${Math.round(num / 100).toLocaleString()}億円`;
  return value;
}

type WatchlistItem = { code: string; name: string; sector: string; signal: string; metrics: { name: string; value: string; change: string }[] };
type IRDisclosure = {
  id: string;
  code: string;
  name: string;
  sector: string;
  type: string;
  typeLabel: string;
  icon: string;
  title: string;
  date: string;
  pdfUrl: string | null;
  subtype?: string;
  subtypeLabel?: string;
  direction?: "positive" | "negative" | "neutral";
  aiSummary?: string;  // populated by lazy load
  loadingSummary?: boolean;
};

type ResearchReport = {
  id: string;
  type: "company" | "industry" | "macro" | "theme";
  code: string | null;
  companyName: string | null;
  sector: string | null;
  title: string;
  summary: string;
  preview: string;
  priceJpy: number;
  publishedAt: string;
  author: string;
  tags: string[];
  coverEmoji: string;
  unlocked: boolean;
  content?: string;
};
type HeatmapEntry = { code: string; name: string; signal: string; signalScore: number | null; filingDate: string | null; metrics: { name: string; value: string; change: string }[] };
type CalendarEntry = { code: string; name: string; sector: string; date: string; fiscalYear: string; fiscalPeriod: string; confirmed: boolean };

function changeColor(change: string) {
  if (change?.startsWith("+")) return "text-positive";
  if (change?.startsWith("-")) return "text-negative";
  return "text-text-secondary";
}

// ---------------------------------------------------------------------------
// sessionStorage helpers
// ---------------------------------------------------------------------------
const CHAT_STORAGE_PREFIX = "n225_chat_";
const MAX_CHAT_MESSAGES = 50;

function loadChat(code: string): ChatMessage[] {
  try {
    const raw = sessionStorage.getItem(CHAT_STORAGE_PREFIX + code);
    return raw ? JSON.parse(raw) : [];
  } catch { return []; }
}

function saveChat(code: string, messages: ChatMessage[]) {
  const trimmed = messages.slice(-MAX_CHAT_MESSAGES);
  try { sessionStorage.setItem(CHAT_STORAGE_PREFIX + code, JSON.stringify(trimmed)); } catch {}
}

// ---------------------------------------------------------------------------
// Buffered SSE parser (handles chunk boundaries)
// ---------------------------------------------------------------------------
function createSSEParser(onEvent: (data: string) => void, onDone: () => void) {
  let buffer = "";
  return {
    feed(chunk: string) {
      buffer += chunk;
      const lines = buffer.split("\n");
      buffer = lines.pop() || ""; // keep incomplete line in buffer
      for (const line of lines) {
        const trimmed = line.trim();
        if (trimmed === "data: [DONE]") { onDone(); return; }
        if (trimmed.startsWith("data: ")) {
          onEvent(trimmed.slice(6));
        }
      }
    },
    flush() {
      if (buffer.trim().startsWith("data: ") && buffer.trim() !== "data: [DONE]") {
        onEvent(buffer.trim().slice(6));
      }
      buffer = "";
    },
  };
}

// ---------------------------------------------------------------------------
// App
// ---------------------------------------------------------------------------
export default function App() {
  const [earnings, setEarnings] = useState<Earning[]>([]);
  const [feedLoading, setFeedLoading] = useState(true);
  const [feedError, setFeedError] = useState(false);
  const [marketData, setMarketData] = useState<MarketData | null>(null);
  const [marketLoading, setMarketLoading] = useState(true);
  const [selectedCode, setSelectedCode] = useState<string | null>(null);
  const [report, setReport] = useState<ReportData | null>(null);
  const [reportLoading, setReportLoading] = useState(false);
  const [reportError, setReportError] = useState(false);
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([]);
  const [chatInput, setChatInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<{ code: string; name: string }[]>([]);
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchIndex, setSearchIndex] = useState(-1);
  const [view, setView] = useState<"feed" | "disclosures" | "research" | "heatmap" | "calendar" | "watchlist">("feed");
  const [researchReports, setResearchReports] = useState<ResearchReport[]>([]);
  const [selectedReportId, setSelectedReportId] = useState<string | null>(null);
  const [disclosures, setDisclosures] = useState<IRDisclosure[]>([]);
  const [disclosureFilter, setDisclosureFilter] = useState<string>("all");
  const [watchlist, setWatchlist] = useState<WatchlistItem[]>([]);
  const [heatmapData, setHeatmapData] = useState<Record<string, HeatmapEntry[]>>({});
  const [calendarData, setCalendarData] = useState<CalendarEntry[]>([]);
  const chatEndRef = useRef<HTMLDivElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const companyHeaderRef = useRef<HTMLHeadingElement>(null);

  // ---------------------------------------------------------------------
  // URL routing: sync state to browser history so back button works
  // ---------------------------------------------------------------------
  type NavState =
    | { view: "stock"; code: string }
    | { view: "research_detail"; id: string }
    | { view: "tab"; tab: "feed" | "disclosures" | "research" | "heatmap" | "calendar" | "watchlist" };

  function stateToPath(s: NavState): string {
    if (s.view === "stock") return `/stock/${s.code}`;
    if (s.view === "research_detail") return `/research/${s.id}`;
    if (s.tab === "feed") return "/";
    return `/${s.tab}`;
  }

  function pathToState(path: string): NavState {
    const parts = path.replace(/^\/|\/$/g, "").split("/");
    if (parts[0] === "stock" && parts[1]) return { view: "stock", code: parts[1] };
    if (parts[0] === "research" && parts[1]) return { view: "research_detail", id: parts[1] };
    if (parts[0] === "disclosures") return { view: "tab", tab: "disclosures" };
    if (parts[0] === "research") return { view: "tab", tab: "research" };
    if (parts[0] === "heatmap") return { view: "tab", tab: "heatmap" };
    if (parts[0] === "calendar") return { view: "tab", tab: "calendar" };
    if (parts[0] === "watchlist") return { view: "tab", tab: "watchlist" };
    return { view: "tab", tab: "feed" };
  }

  function applyNavState(s: NavState) {
    if (s.view === "stock") {
      setSelectedCode(s.code);
      setSelectedReportId(null);
    } else if (s.view === "research_detail") {
      setView("research");
      setSelectedReportId(s.id);
      setSelectedCode(null);
    } else {
      setView(s.tab);
      setSelectedCode(null);
      setSelectedReportId(null);
      // Load tab-specific data
      if (s.tab === "heatmap") {
        fetch(`${API}/api/heatmap?filter=all`).then(r => r.json()).then(d => setHeatmapData(d.sectors || {})).catch(() => {});
      } else if (s.tab === "calendar") {
        fetch(`${API}/api/calendar?month=${new Date().toISOString().slice(0, 7)}`).then(r => r.json()).then(d => setCalendarData(Array.isArray(d) ? d : [])).catch(() => {});
      } else if (s.tab === "research") {
        fetch(`${API}/api/premium`).then(r => r.json()).then(d => setResearchReports(Array.isArray(d) ? d : [])).catch(() => {});
      } else if (s.tab === "disclosures") {
        fetch(`${API}/api/disclosures?limit=100`).then(r => r.json()).then(d => setDisclosures(Array.isArray(d) ? d : [])).catch(() => {});
      }
    }
  }

  function navigate(s: NavState) {
    const path = stateToPath(s);
    if (window.location.pathname !== path) {
      window.history.pushState(s, "", path);
    }
    applyNavState(s);
  }

  // Initial load: apply URL to state
  useEffect(() => {
    const initial = pathToState(window.location.pathname);
    applyNavState(initial);
    // Replace history entry with proper state so back/forward works
    window.history.replaceState(initial, "", stateToPath(initial));

    // Listen to back/forward button
    const onPop = (e: PopStateEvent) => {
      const s: NavState = e.state || pathToState(window.location.pathname);
      applyNavState(s);
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Fetch earnings + market on mount
  useEffect(() => {
    fetch(`${API}/api/earnings`)
      .then((r) => r.json())
      .then((data) => { setEarnings(data); setFeedLoading(false); })
      .catch(() => { setFeedLoading(false); setFeedError(true); });

    fetch(`${API}/api/market`)
      .then((r) => r.json())
      .then((data) => { setMarketData(data); setMarketLoading(false); })
      .catch(() => setMarketLoading(false));

    fetch(`${API}/api/watchlist`).then(r => r.json()).then(d => setWatchlist(Array.isArray(d) ? d : [])).catch(() => {});
  }, []);

  const refreshWatchlist = useCallback(() => {
    fetch(`${API}/api/watchlist`).then(r => r.json()).then(d => setWatchlist(Array.isArray(d) ? d : [])).catch(() => {});
  }, []);

  const toggleWatchlist = useCallback(async (code: string) => {
    const inList = watchlist.some(w => w.code === code);
    if (inList) {
      await fetch(`${API}/api/watchlist/${code}`, { method: "DELETE" });
    } else {
      await fetch(`${API}/api/watchlist`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code }) });
    }
    refreshWatchlist();
  }, [watchlist, refreshWatchlist]);


  // Fetch report when stock selected
  useEffect(() => {
    if (!selectedCode) return;
    setReport(null);
    setReportLoading(true);
    setReportError(false);
    // Restore chat from sessionStorage
    setChatMessages(loadChat(selectedCode));
    fetch(`${API}/api/report/${selectedCode}`)
      .then((r) => { if (!r.ok) throw new Error(); return r.json(); })
      .then((data) => { setReport(data); setReportLoading(false); })
      .catch(() => { setReportLoading(false); setReportError(true); });
  }, [selectedCode]);

  // Focus company header when report loads
  useEffect(() => {
    if (report && companyHeaderRef.current) {
      companyHeaderRef.current.focus();
    }
  }, [report]);

  // Search with debounce
  useEffect(() => {
    if (searchQuery.length < 1) { setSearchResults([]); setSearchOpen(false); return; }
    const t = setTimeout(() => {
      fetch(`${API}/api/search?q=${encodeURIComponent(searchQuery)}`)
        .then((r) => r.json())
        .then((data) => {
          const arr = Array.isArray(data) ? data : [];
          setSearchResults(arr);
          setSearchOpen(arr.length > 0);
        })
        .catch(() => { setSearchResults([]); setSearchOpen(false); });
    }, 200);
    return () => clearTimeout(t);
  }, [searchQuery]);

  // Auto-scroll chat
  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chatMessages]);

  // Persist chat to sessionStorage
  useEffect(() => {
    if (selectedCode && chatMessages.length > 0) {
      saveChat(selectedCode, chatMessages);
    }
  }, [chatMessages, selectedCode]);

  // Send chat message
  const sendChat = useCallback(async (overrideMessage?: string) => {
    const msg = overrideMessage || chatInput.trim();
    if (!msg || !selectedCode || streaming) return;
    const userMsg: ChatMessage = { role: "user", content: msg };
    const newHistory = [...chatMessages, userMsg];
    setChatMessages(newHistory);
    setChatInput("");
    setStreaming(true);

    try {
      const res = await fetch(`${API}/api/chat/${selectedCode}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: msg, history: chatMessages }),
      });

      if (res.status === 429) {
        setChatMessages([...newHistory, { role: "assistant", content: "本日の利用上限に達しました（20回/時間）。しばらくお待ちください。" }]);
        setStreaming(false);
        return;
      }

      const reader = res.body?.getReader();
      const decoder = new TextDecoder();
      let assistantText = "";
      let contextBoundary = false;

      setChatMessages([...newHistory, { role: "assistant", content: "" }]);

      const parser = createSSEParser(
        (data) => {
          try {
            const parsed = JSON.parse(data);
            if (parsed.type === "context_note") {
              contextBoundary = true;
              return;
            }
            assistantText += parsed.text;
            setChatMessages((prev) => [
              ...prev.slice(0, -1),
              { role: "assistant", content: assistantText },
            ]);
          } catch {}
        },
        () => {} // onDone
      );

      while (reader) {
        const { done, value } = await reader.read();
        if (done) break;
        parser.feed(decoder.decode(value));
      }
      parser.flush();

      // Mark old messages as out of context if truncation happened
      if (contextBoundary) {
        setChatMessages((prev) => {
          const boundary = prev.length - 2; // before the latest Q&A pair
          return prev.map((m, i) => i < boundary - 10 ? { ...m, outOfContext: true } : m);
        });
      }
    } catch {
      setChatMessages((prev) => [
        ...prev,
        { role: "assistant", content: "ネットワークエラー。接続を確認してください。" },
      ]);
    }
    setStreaming(false);
  }, [chatInput, selectedCode, streaming, chatMessages]);

  // Search keyboard navigation
  function handleSearchKeyDown(e: React.KeyboardEvent) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setSearchIndex((i) => Math.min(i + 1, searchResults.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setSearchIndex((i) => Math.max(i - 1, -1));
    } else if (e.key === "Enter" && searchIndex >= 0 && searchResults[searchIndex]) {
      e.preventDefault();
      selectStock(searchResults[searchIndex].code);
    } else if (e.key === "Escape") {
      setSearchOpen(false);
      setSearchQuery("");
    }
  }

  function selectStock(code: string) {
    navigate({ view: "stock", code });
    setSearchQuery("");
    setSearchResults([]);
    setSearchOpen(false);
    setSearchIndex(-1);
  }

  return (
    <div className="min-h-screen bg-bg font-sans text-text-primary">
      {/* Header */}
      <header className="sticky top-0 z-50 bg-bg border-b border-border px-4 h-12 flex items-center gap-3">
        <button onClick={() => navigate({ view: "tab", tab: "feed" })} className="flex items-center gap-2 hover:opacity-80 focus-visible:ring-2 focus-visible:ring-accent rounded" aria-label="ホームに戻る">
          <span className="text-accent font-bold text-base">N225</span>
          <span className="text-[10px] font-semibold text-text-muted hidden sm:inline">AI アナリスト</span>
        </button>

        <div className="flex-1 max-w-md mx-auto relative">
          <input
            ref={searchInputRef}
            type="search"
            role="combobox"
            aria-expanded={searchOpen}
            aria-controls="search-results"
            aria-activedescendant={searchIndex >= 0 ? `search-${searchIndex}` : undefined}
            aria-label="銘柄コード・企業名で検索"
            placeholder="銘柄コード・企業名で検索..."
            value={searchQuery}
            onChange={(e) => { setSearchQuery(e.target.value); setSearchIndex(-1); }}
            onKeyDown={handleSearchKeyDown}
            onFocus={() => searchResults.length > 0 && setSearchOpen(true)}
            className="w-full px-3 py-1.5 text-xs bg-surface border border-border rounded-md focus:outline-none focus:border-accent focus-visible:ring-2 focus-visible:ring-accent placeholder:text-text-muted"
          />
          {searchOpen && searchResults.length > 0 && (
            <div id="search-results" role="listbox" className="absolute top-full left-0 right-0 mt-1 bg-bg border border-border rounded-lg shadow-lg overflow-hidden z-50">
              {searchResults.map((s, i) => (
                <button
                  key={s.code}
                  id={`search-${i}`}
                  role="option"
                  aria-selected={i === searchIndex}
                  onMouseDown={(e) => { e.preventDefault(); selectStock(s.code); }}
                  className={`w-full text-left px-3 py-2 text-xs flex items-center gap-2 min-h-[44px] ${i === searchIndex ? "bg-surface" : "hover:bg-surface-hover"}`}
                >
                  <span className="font-mono text-text-muted text-[10px]">{s.code}</span>
                  <span>{s.name}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      </header>

      {/* Market Bar */}
      <MarketBar data={marketData} loading={marketLoading} />

      {/* Nav tabs (when not viewing a stock) */}
      {!selectedCode && (
        <div className="flex border-b border-border-light text-[11px]">
          {[
            { key: "feed" as const, label: "決算速報" },
            { key: "disclosures" as const, label: "適時開示" },
            { key: "research" as const, label: "AI研究レポート" },
            { key: "heatmap" as const, label: "ヒートマップ" },
            { key: "calendar" as const, label: "カレンダー" },
            { key: "watchlist" as const, label: `ウォッチ(${watchlist.length})` },
          ].map(({ key, label }) => (
            <button
              key={key}
              onClick={() => navigate({ view: "tab", tab: key })}
              className={`px-4 py-2 font-medium min-h-[44px] transition-colors duration-100 focus-visible:ring-2 focus-visible:ring-accent ${
                view === key ? "text-accent border-b-2 border-accent" : "text-text-muted hover:text-text-secondary"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      )}

      {/* Main */}
      {selectedCode ? (
        reportLoading ? (
          <SkeletonReport />
        ) : reportError ? (
          <div className="max-w-3xl mx-auto px-4 py-20 text-center">
            <p className="text-sm text-text-secondary mb-3">レポートの生成に失敗しました。</p>
            <button onClick={() => { setReportError(false); setReportLoading(true); fetch(`${API}/api/report/${selectedCode}`).then(r => r.json()).then(setReport).catch(() => setReportError(true)).finally(() => setReportLoading(false)); }} className="px-4 py-2 bg-accent text-white text-xs font-medium rounded focus-visible:ring-2 focus-visible:ring-accent">再読み込み</button>
          </div>
        ) : report ? (
          <StockPage
            report={report}
            chatMessages={chatMessages}
            setChatMessages={setChatMessages}
            chatInput={chatInput}
            setChatInput={setChatInput}
            sendChat={sendChat}
            streaming={streaming}
            setStreaming={setStreaming}
            chatEndRef={chatEndRef}
            companyHeaderRef={companyHeaderRef}
            onBack={() => window.history.back()}
            isWatched={watchlist.some(w => w.code === selectedCode)}
            onToggleWatch={() => selectedCode && toggleWatchlist(selectedCode)}
          />
        ) : null
      ) : view === "disclosures" ? (
        <DisclosuresView
          disclosures={disclosures}
          filter={disclosureFilter}
          setFilter={(f) => {
            setDisclosureFilter(f);
            const url = f === "all"
              ? `${API}/api/disclosures?limit=100`
              : `${API}/api/disclosures?type=${f}&limit=100`;
            fetch(url).then(r => r.json()).then(d => setDisclosures(Array.isArray(d) ? d : [])).catch(() => {});
          }}
          onSelect={selectStock}
        />
      ) : view === "research" ? (
        selectedReportId ? (
          <ResearchReportView
            reportId={selectedReportId}
            onBack={() => window.history.back()}
            onUnlocked={() => fetch(`${API}/api/premium`).then(r => r.json()).then(d => setResearchReports(Array.isArray(d) ? d : []))}
          />
        ) : (
          <ResearchList
            reports={researchReports}
            onSelect={(id) => navigate({ view: "research_detail", id })}
            onSelectStock={selectStock}
          />
        )
      ) : view === "heatmap" ? (
        <SectorHeatmap data={heatmapData} onSelect={selectStock} />
      ) : view === "calendar" ? (
        <EarningsCalendar data={calendarData} onSelect={selectStock} />
      ) : view === "watchlist" ? (
        <WatchlistView items={watchlist} onSelect={selectStock} onRemove={(code) => toggleWatchlist(code)} />
      ) : (
        <EarningsFeed
          earnings={earnings}
          loading={feedLoading}
          error={feedError}
          onSelect={selectStock}
          onRetry={() => { setFeedError(false); setFeedLoading(true); fetch(`${API}/api/earnings`).then(r => r.json()).then(setEarnings).catch(() => setFeedError(true)).finally(() => setFeedLoading(false)); }}
        />
      )}

      {/* Footer */}
      <footer className="text-center text-[10px] text-text-muted py-4 border-t border-border-light leading-relaxed" role="contentinfo">
        データ出典: TDnet / EDINET / Yahoo Finance | AI分析: Claude Sonnet<br />
        本サービスは投資助言・投資勧誘を目的とするものではありません。
      </footer>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Earnings Feed
// ---------------------------------------------------------------------------
function EarningsFeed({
  earnings, loading, error, onSelect, onRetry,
}: {
  earnings: Earning[];
  loading: boolean;
  error: boolean;
  onSelect: (code: string) => void;
  onRetry: () => void;
}) {
  return (
    <main className="max-w-3xl mx-auto px-4 py-4" role="main" aria-label="決算速報フィード">
      <h1 className="text-lg font-semibold mb-0.5">決算速報フィード</h1>
      <p className="text-[11px] text-text-muted mb-4">最新の決算短信をAIが即時分析</p>

      {/* Loading */}
      {loading && (
        <div>{[1, 2, 3].map((i) => <SkeletonCard key={i} />)}</div>
      )}

      {/* Error */}
      {error && !loading && (
        <div className="text-center py-16">
          <p className="text-sm text-text-secondary mb-3">データの取得に失敗しました。</p>
          <button onClick={onRetry} className="px-4 py-2 bg-accent text-white text-xs font-medium rounded focus-visible:ring-2 focus-visible:ring-accent">再読み込み</button>
        </div>
      )}

      {/* Empty (cold-start) */}
      {!loading && !error && earnings.length === 0 && (
        <div className="text-center py-16">
          <p className="text-sm text-text-secondary mb-1">本日の決算発表はまだありません。</p>
          <p className="text-[11px] text-text-muted mb-4">決算短信をAIが即時分析。質問もできます。</p>
          <p className="text-[11px] text-text-muted">次の決算発表は翌営業日15:00頃です。</p>
        </div>
      )}

      {/* Cards */}
      {!loading && !error && earnings.length > 0 && (
        <div className="space-y-2" role="list">
          {earnings.map((e) => {
            const sig = SIGNAL[e.signal];
            const isSurprise = e.netIncomeChange && (
              parseFloat(e.netIncomeChange) > 20 || parseFloat(e.netIncomeChange) < -20
            );
            return (
              <button
                key={`${e.code}-${e.filingDate}`}
                onClick={() => onSelect(e.code)}
                role="listitem"
                className="w-full text-left bg-bg border border-border rounded-lg p-3 hover:border-accent/50 hover:shadow-sm transition-[border-color,box-shadow] duration-100 focus-visible:ring-2 focus-visible:ring-accent"
              >
                <div className="flex items-center gap-1.5 mb-1.5">
                  <div className={`w-2 h-2 rounded-full ${sig.dot}`} aria-hidden="true" />
                  <span className={`text-[10px] font-medium ${sig.labelClass}`}>{sig.label}</span>
                  <span className="font-mono text-[10px] text-text-muted">{e.code}</span>
                  <span className="text-[13px] font-medium">{e.name}</span>
                  {isSurprise && e.netIncomeChange && (
                    <span className={`text-[9px] font-semibold font-mono px-1.5 py-0.5 rounded ${
                      parseFloat(e.netIncomeChange) > 0 ? "bg-red-50 text-positive" : "bg-blue-50 text-negative"
                    }`}>
                      {e.netIncomeChange.startsWith("+") || e.netIncomeChange.startsWith("-") ? e.netIncomeChange : `+${e.netIncomeChange}`}
                    </span>
                  )}
                  <span className="ml-auto text-[10px] text-text-muted font-mono">{e.filingDate}</span>
                </div>

                {e.metrics.length > 0 && (
                  <div className="flex gap-5 mb-1.5 flex-wrap">
                    {e.metrics.map((m) => (
                      <div key={m.name} className="min-w-0">
                        <div className="text-[10px] text-text-muted font-medium">{m.name}</div>
                        <div className="text-[13px] font-bold font-mono">{m.value}</div>
                        <div className={`text-[11px] font-mono font-medium ${changeColor(m.change)}`}>{m.change}</div>
                      </div>
                    ))}
                  </div>
                )}

                {e.summary && (
                  <p className="text-[11px] text-text-secondary leading-snug line-clamp-2">{e.summary}</p>
                )}
              </button>
            );
          })}
        </div>
      )}
    </main>
  );
}

// ---------------------------------------------------------------------------
// Stock Page — Report + Chat side by side (desktop) / tabs (mobile)
// ---------------------------------------------------------------------------
function StockPage({
  report, chatMessages, setChatMessages, chatInput, setChatInput, sendChat, streaming, setStreaming, chatEndRef, companyHeaderRef, onBack, isWatched, onToggleWatch,
}: {
  report: ReportData;
  chatMessages: ChatMessage[];
  setChatMessages: React.Dispatch<React.SetStateAction<ChatMessage[]>>;
  chatInput: string;
  setChatInput: (v: string) => void;
  sendChat: (overrideMessage?: string) => void;
  streaming: boolean;
  setStreaming: (v: boolean) => void;
  chatEndRef: React.RefObject<HTMLDivElement | null>;
  companyHeaderRef: React.RefObject<HTMLHeadingElement | null>;
  onBack: () => void;
  isWatched: boolean;
  onToggleWatch: () => void;
}) {
  const rd = report.report;
  const sig = SIGNAL[(rd.signal as keyof typeof SIGNAL) || "neutral"];
  const [activeTab, setActiveTab] = useState<"report" | "chat">("chat");

  // Generate full comprehensive report
  const generateFullReport = useCallback(async (code: string) => {
    if (streaming) return;
    const userMsg: ChatMessage = { role: "user", content: "📊 総合レポートを生成（決算データ+株価+最新ニュース）" };
    setChatMessages(prev => [...prev, userMsg]);
    setStreaming(true);

    try {
      const res = await fetch(`${API}/api/report/${code}/full`, { method: "POST" });
      if (!res.ok) {
        setChatMessages(prev => [...prev, { role: "assistant", content: "レポート生成に失敗しました。しばらくしてから再度お試しください。" }]);
        setStreaming(false);
        return;
      }

      const reader = res.body?.getReader();
      const decoder = new TextDecoder();
      let text = "";
      setChatMessages(prev => [...prev, { role: "assistant", content: "" }]);

      const parser = createSSEParser(
        (data) => {
          try {
            const parsed = JSON.parse(data);
            text += parsed.text || "";
            setChatMessages(prev => [
              ...prev.slice(0, -1),
              { role: "assistant", content: text },
            ]);
          } catch {}
        },
        () => {},
      );

      while (reader) {
        const { done, value } = await reader.read();
        if (done) break;
        parser.feed(decoder.decode(value));
      }
      parser.flush();
    } catch {
      setChatMessages(prev => [...prev, { role: "assistant", content: "ネットワークエラー。接続を確認してください。" }]);
    }
    setStreaming(false);
  }, [streaming, setChatMessages, setStreaming]);

  return (
    <>
      {/* Mobile tab bar */}
      <div className="flex lg:hidden border-b border-border">
        <button
          onClick={() => setActiveTab("report")}
          className={`flex-1 py-2.5 text-xs font-medium text-center min-h-[44px] transition-colors duration-100 focus-visible:ring-2 focus-visible:ring-accent ${
            activeTab === "report" ? "text-accent border-b-2 border-accent" : "text-text-muted"
          }`}
        >
          レポート
        </button>
        <button
          onClick={() => setActiveTab("chat")}
          className={`flex-1 py-2.5 text-xs font-medium text-center min-h-[44px] transition-colors duration-100 focus-visible:ring-2 focus-visible:ring-accent ${
            activeTab === "chat" ? "text-accent border-b-2 border-accent" : "text-text-muted"
          }`}
        >
          チャット
        </button>
      </div>

      <div className="flex flex-col lg:flex-row" style={{ height: "calc(100vh - 48px - 36px - 40px)" }}>
        {/* Report panel */}
        <div className={`flex-1 overflow-y-auto p-4 lg:p-6 border-r border-border-light ${activeTab !== "report" ? "hidden lg:block" : ""}`}>
          <button onClick={onBack} className="text-[11px] text-accent hover:underline mb-3 focus-visible:ring-2 focus-visible:ring-accent rounded">
            ← 決算速報フィードに戻る
          </button>

          {/* Header */}
          <div className="mb-3">
            <div className="flex items-center gap-2 mb-0.5">
              <div className={`w-2.5 h-2.5 rounded-full ${sig.dot}`} aria-hidden="true" />
              <span className={`text-[10px] font-medium ${sig.labelClass}`}>{sig.label}</span>
              <span className="font-mono text-xs text-text-muted">{report.code}</span>
              <h2 ref={companyHeaderRef} tabIndex={-1} className="text-base font-semibold outline-none">{report.name}</h2>
              <span className="text-[11px] text-text-muted">{report.sector}</span>
            </div>
            <button onClick={onToggleWatch} className="ml-auto text-lg focus-visible:ring-2 focus-visible:ring-accent rounded px-1" title={isWatched ? "ウォッチリストから削除" : "ウォッチリストに追加"}>
              {isWatched ? "★" : "☆"}
            </button>
            {rd.title && <p className="text-[11px] text-text-secondary">{rd.title}</p>}
          </div>

          {/* Company Statistics (Fiscal.ai-style overview card) */}
          <CompanyStats
            code={report.code}
            name={report.name}
            sector={report.sector}
            financials={report.financials}
            prices={report.prices}
            finHistory={report.finHistory}
            edinet={report.edinet}
          />

          {/* Section 1: Metrics */}
          {rd.metrics && rd.metrics.length > 0 && (
            <div className="flex gap-5 mb-3 pb-3 border-b border-border-light flex-wrap">
              {rd.metrics.map((m) => (
                <div key={m.name}>
                  <div className="text-[10px] text-text-muted uppercase tracking-wider font-medium">{m.name}</div>
                  <div className="text-base font-bold font-mono">{m.value}</div>
                  <div className={`text-xs font-mono font-medium ${changeColor(m.change)}`}>{m.change}</div>
                </div>
              ))}
            </div>
          )}

          {/* Section 2: Summary */}
          {rd.summary && (
            <div className="bg-surface rounded-lg p-3 mb-3 border border-border-light">
              <div className="text-[10px] text-accent font-medium uppercase tracking-wider mb-1">AI分析サマリー</div>
              <p className="text-xs text-text-secondary leading-relaxed">{rd.summary}</p>
            </div>
          )}

          {/* Section 3: P&L Table */}
          {rd.plTable && rd.plTable.length > 0 && (
            <div className="mb-3">
              <div className="text-[10px] text-text-muted font-medium uppercase tracking-wider mb-1.5">損益計算書</div>
              <table className="w-full text-xs">
                <thead>
                  <tr className="text-[10px] text-text-muted border-b border-border">
                    <th className="text-left py-1 px-1.5">項目</th>
                    <th className="text-right py-1 px-1.5">前年同期</th>
                    <th className="text-right py-1 px-1.5">当期</th>
                    <th className="text-right py-1 px-1.5">変化率</th>
                  </tr>
                </thead>
                <tbody>
                  {rd.plTable.map((row, i) => (
                    <tr key={i} className={`border-b border-border-light ${row.highlight ? "bg-surface font-semibold" : ""}`}>
                      <td className="py-1 px-1.5 text-[11px]">{row.item}</td>
                      <td className="py-1 px-1.5 text-right font-mono text-[11px] text-text-muted">{row.prev}</td>
                      <td className="py-1 px-1.5 text-right font-mono text-[11px]">{row.curr}</td>
                      <td className={`py-1 px-1.5 text-right font-mono text-[11px] font-medium ${changeColor(row.change)}`}>{row.change}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {/* Balance Sheet */}
          {rd.balanceSheet && rd.balanceSheet.items.length > 0 && (
            <div className="mb-3">
              <div className="text-[10px] text-text-muted font-medium uppercase tracking-wider mb-1.5">財政状態</div>
              <table className="w-full text-xs">
                <thead>
                  <tr className="text-[10px] text-text-muted border-b border-border">
                    <th className="text-left py-1 px-1.5">項目</th>
                    <th className="text-right py-1 px-1.5">前期末</th>
                    <th className="text-right py-1 px-1.5">当期末</th>
                    <th className="text-right py-1 px-1.5">変化</th>
                  </tr>
                </thead>
                <tbody>
                  {rd.balanceSheet.items.map((row, i) => (
                    <tr key={i} className="border-b border-border-light">
                      <td className="py-1 px-1.5 text-[11px]">{row.item}</td>
                      <td className="py-1 px-1.5 text-right font-mono text-[11px] text-text-muted">{row.prev}</td>
                      <td className="py-1 px-1.5 text-right font-mono text-[11px]">{row.curr}</td>
                      <td className={`py-1 px-1.5 text-right font-mono text-[11px] font-medium ${changeColor(row.change)}`}>{row.change}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {/* Section 4: Risk Flags */}
          {rd.riskFlags && rd.riskFlags.length > 0 && (
            <div className="mb-3">
              <div className="text-[10px] text-text-muted font-medium uppercase tracking-wider mb-1.5">リスクフラグ</div>
              {rd.riskFlags.map((flag, i) => (
                <div key={i} className="flex items-start gap-1.5 py-1 text-[11px] text-text-secondary leading-snug">
                  <span className="text-amber-500 flex-shrink-0 mt-px">!</span>
                  <span>{flag}</span>
                </div>
              ))}
            </div>
          )}

          {/* Section 5: Stock Reaction */}
          {report.stockReaction && (
            <div className="mb-3">
              <div className="text-[10px] text-text-muted font-medium uppercase tracking-wider mb-1.5">株価反応</div>
              <div className="flex gap-4">
                <div>
                  <div className="text-[10px] text-text-muted">終値</div>
                  <div className="font-mono text-sm font-medium">{report.stockReaction.latestClose}円</div>
                </div>
                <div>
                  <div className="text-[10px] text-text-muted">前日比</div>
                  <div className={`font-mono text-sm font-medium ${report.stockReaction.dayPositive ? "text-positive" : "text-negative"}`}>
                    {report.stockReaction.dayChange}
                  </div>
                </div>
                <div>
                  <div className="text-[10px] text-text-muted">1ヶ月</div>
                  <div className={`font-mono text-sm font-medium ${report.stockReaction.monthPositive ? "text-positive" : "text-negative"}`}>
                    {report.stockReaction.monthChange}
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Candlestick Chart */}
          {report.prices && report.prices.length > 5 && (
            <div className="mb-3">
              <CandlestickChart
                prices={report.prices}
                height={220}
                showVolume={true}
              />
            </div>
          )}

          {/* Financial History Charts */}
          {report.finHistory && report.finHistory.length > 0 && (
            <div className="mb-3">
              <FinancialCharts data={report.finHistory} />
            </div>
          )}

          {/* EDINET 有価証券報告書 */}
          {report.edinet && (
            <EdinetSection data={report.edinet} />
          )}

          {/* Latest News */}
          <CompanyNews code={report.code} />
        </div>

        {/* Chat panel */}
        <aside className={`w-full lg:w-96 flex flex-col bg-surface border-t lg:border-t-0 ${activeTab !== "chat" ? "hidden lg:flex" : "flex"}`} aria-label="AIチャット">
          <div className="px-3 py-2 border-b border-border">
            <span className="text-xs font-semibold text-text-primary">AIアナリストに質問</span>
            <p className="text-[10px] text-text-muted mt-0.5">{report.name}の財務データを基に回答します</p>
          </div>

          {/* Messages */}
          <div className="flex-1 overflow-y-auto px-3 py-2 space-y-2" role="log" aria-live="polite">
            {chatMessages.length === 0 && (
              <div className="text-center py-6">
                <p className="text-xs text-text-secondary mb-2">
                  {report.name}の決算短信を分析済みです。何でも聞いてください。
                </p>
                <p className="text-[10px] text-text-muted mb-3">質問の例:</p>
                <div className="space-y-1.5">
                  {[
                    "自己資本比率の推移はどうですか？",
                    "リスク要因を詳しく教えて",
                    "前年同期比で一番変わった点は？",
                  ].map((q) => (
                    <button
                      key={q}
                      onClick={() => sendChat(q)}
                      className="w-full text-left text-[11px] text-accent bg-accent-light px-3 py-2 rounded-md hover:bg-accent/10 min-h-[44px] flex items-center focus-visible:ring-2 focus-visible:ring-accent"
                    >
                      {q}
                    </button>
                  ))}
                  <button
                    onClick={() => generateFullReport(report.code)}
                    className="w-full text-left text-[11px] text-white bg-accent px-3 py-2.5 rounded-md hover:bg-accent/90 min-h-[44px] flex items-center gap-1.5 font-medium focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    <span>{'📊'}</span> 総合レポートを生成（決算+株価+ニュース）
                  </button>
                </div>
              </div>
            )}

            {chatMessages.map((msg, i) => (
              <div key={i} className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}>
                <div
                  className={`max-w-[85%] px-3 py-2 rounded-xl text-[13px] leading-relaxed ${
                    msg.role === "user"
                      ? "bg-accent text-white rounded-br-sm"
                      : "bg-bg border border-border rounded-bl-sm"
                  } ${msg.outOfContext ? "opacity-50" : ""}`}
                  title={msg.outOfContext ? "AIはこのメッセージを参照できません" : undefined}
                >
                  {msg.role === "assistant" ? (
                    msg.content === "" && streaming ? (
                      <TypingIndicator />
                    ) : (
                      <div className="prose-sm">
                        <ReactMarkdown
                          remarkPlugins={[remarkGfm]}
                          components={{
                            table: ({ children }) => <table className="w-full text-[11px] my-2 border-collapse">{children}</table>,
                            td: ({ children }) => <td className="px-1.5 py-1 border-b border-border-light font-mono text-[11px]">{children}</td>,
                            th: ({ children }) => <th className="px-1.5 py-1 border-b border-border text-left text-[10px] text-text-muted">{children}</th>,
                            strong: ({ children }) => <strong className="font-semibold text-text-primary">{children}</strong>,
                            h3: ({ children }) => <h3 className="font-semibold text-text-primary mt-2 mb-1 text-xs">{children}</h3>,
                          }}
                        >
                          {msg.content}
                        </ReactMarkdown>
                      </div>
                    )
                  ) : (
                    <p className="whitespace-pre-wrap">{msg.content}</p>
                  )}
                </div>
              </div>
            ))}
            <div ref={chatEndRef} />
          </div>

          {/* Input */}
          <div className="px-3 py-2 border-t border-border">
            <div className="flex gap-2 items-end">
              <textarea
                value={chatInput}
                onChange={(e) => setChatInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && (e.shiftKey || e.metaKey)) {
                    e.preventDefault();
                    sendChat();
                  }
                }}
                placeholder={streaming ? "AI回答中..." : "質問を入力... (Shift+Enterで送信)"}
                disabled={streaming}
                rows={1}
                onInput={(e) => {
                  const t = e.currentTarget;
                  t.style.height = "auto";
                  t.style.height = Math.min(t.scrollHeight, 96) + "px";
                }}
                aria-label="AIアナリストへの質問"
                className="flex-1 px-3 py-2 text-xs bg-bg border border-border rounded-md focus:outline-none focus:border-accent focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-50 resize-none leading-relaxed"
                style={{ minHeight: 36 }}
              />
              <button
                onClick={() => sendChat()}
                disabled={streaming || !chatInput.trim()}
                className="px-4 py-2 bg-accent text-white text-xs font-medium rounded-md hover:bg-accent/90 disabled:opacity-50 min-h-[44px] focus-visible:ring-2 focus-visible:ring-accent flex-shrink-0"
              >
                送信
              </button>
            </div>
            <div className="text-[9px] text-text-muted mt-1">Shift+Enter で送信 / Enter で改行</div>
          </div>
        </aside>
      </div>
    </>
  );
}

// ---------------------------------------------------------------------------
// Typing Indicator (3 pulsing dots)
// ---------------------------------------------------------------------------
function TypingIndicator() {
  return (
    <div className="flex gap-1 py-1">
      <span className="w-1.5 h-1.5 bg-text-muted rounded-full animate-bounce" style={{ animationDelay: "0ms" }} />
      <span className="w-1.5 h-1.5 bg-text-muted rounded-full animate-bounce" style={{ animationDelay: "150ms" }} />
      <span className="w-1.5 h-1.5 bg-text-muted rounded-full animate-bounce" style={{ animationDelay: "300ms" }} />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Sector Heatmap
// ---------------------------------------------------------------------------
const SIGNAL_COLORS: Record<string, string> = {
  very_positive: "bg-positive text-white",
  positive: "bg-positive/30 text-positive",
  neutral: "bg-surface text-text-secondary",
  negative: "bg-negative/30 text-negative",
  very_negative: "bg-negative text-white",
  not_reported: "bg-border-light text-text-muted",
};

function SectorHeatmap({ data: rawData, onSelect }: { data: Record<string, HeatmapEntry[]>; onSelect: (code: string) => void }) {
  const data = rawData && typeof rawData === "object" ? rawData : {};
  const [hoverStock, setHoverStock] = useState<HeatmapEntry | null>(null);

  if (Object.keys(data).length === 0) {
    return (
      <main className="max-w-5xl mx-auto px-4 py-8 text-center">
        <p className="text-sm text-text-muted">ヒートマップデータを読み込み中...</p>
      </main>
    );
  }

  return (
    <main className="max-w-5xl mx-auto px-4 py-4">
      <h1 className="text-lg font-semibold mb-1">セクター決算ヒートマップ</h1>
      <p className="text-[11px] text-text-muted mb-4">日経225銘柄のAIシグナルをセクター別に表示</p>

      {/* Hover tooltip */}
      {hoverStock && (
        <div className="fixed top-20 right-4 bg-bg border border-border rounded-lg shadow-lg p-3 z-50 w-64">
          <div className="flex items-center gap-1.5 mb-1">
            <span className="font-mono text-[10px] text-text-muted">{hoverStock.code}</span>
            <span className="text-xs font-medium">{hoverStock.name}</span>
          </div>
          {hoverStock.metrics.slice(0, 3).map(m => (
            <div key={m.name} className="flex justify-between text-[11px]">
              <span className="text-text-muted">{m.name}</span>
              <span className={`font-mono ${changeColor(m.change)}`}>{m.value} ({m.change})</span>
            </div>
          ))}
        </div>
      )}

      {/* Sectors grid */}
      <div className="space-y-4">
        {Object.entries(data).map(([sector, stocks]) => (
          <div key={sector}>
            <h2 className="text-xs font-medium text-text-secondary mb-1.5">{sector} ({stocks.length})</h2>
            <div className="flex flex-wrap gap-1">
              {stocks.map(s => {
                const sig = s.signal || "not_reported";
                const colorClass = SIGNAL_COLORS[sig] || SIGNAL_COLORS.not_reported;
                return (
                  <button
                    key={s.code}
                    onClick={() => onSelect(s.code)}
                    onMouseEnter={() => setHoverStock(s)}
                    onMouseLeave={() => setHoverStock(null)}
                    className={`px-2 py-1.5 rounded text-[10px] font-mono font-medium min-w-[52px] text-center transition-transform duration-100 hover:scale-105 focus-visible:ring-2 focus-visible:ring-accent ${colorClass}`}
                    title={`${s.name} (${s.code})`}
                  >
                    {s.code}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </div>

      {/* Legend */}
      <div className="flex gap-3 mt-6 text-[10px] items-center">
        <span className="text-text-muted">シグナル:</span>
        {(["very_positive", "positive", "neutral", "negative", "very_negative", "not_reported"] as const).map(sig => (
          <span key={sig} className={`px-2 py-0.5 rounded ${SIGNAL_COLORS[sig]}`}>
            {SIGNAL[sig].label}
          </span>
        ))}
      </div>
    </main>
  );
}

// ---------------------------------------------------------------------------
// Earnings Calendar
// ---------------------------------------------------------------------------
function EarningsCalendar({ data, onSelect }: { data: CalendarEntry[]; onSelect: (code: string) => void }) {
  // Group by date
  const items = Array.isArray(data) ? data : [];
  const byDate: Record<string, CalendarEntry[]> = {};
  for (const e of items) {
    byDate[e.date] = byDate[e.date] || [];
    byDate[e.date].push(e);
  }

  return (
    <main className="max-w-3xl mx-auto px-4 py-4">
      <h1 className="text-lg font-semibold mb-1">決算発表カレンダー</h1>
      <p className="text-[11px] text-text-muted mb-4">今月の決算発表予定</p>

      {items.length === 0 ? (
        <div className="text-center py-16">
          <p className="text-sm text-text-muted">今月の決算発表予定はありません。</p>
        </div>
      ) : (
        <div className="space-y-4">
          {Object.entries(byDate).sort(([a], [b]) => a.localeCompare(b)).map(([date, entries]) => {
            const d = new Date(date);
            const dayStr = `${d.getMonth() + 1}/${d.getDate()} (${["日", "月", "火", "水", "木", "金", "土"][d.getDay()]})`;
            const isToday = new Date().toISOString().slice(0, 10) === date;

            return (
              <div key={date}>
                <h2 className={`text-xs font-medium mb-1.5 ${isToday ? "text-accent font-semibold" : "text-text-secondary"}`}>
                  {dayStr} {isToday && "— 今日"}
                </h2>
                <div className="space-y-1">
                  {entries.map(e => (
                    <button
                      key={e.code}
                      onClick={() => onSelect(e.code)}
                      className="w-full text-left flex items-center gap-2 px-3 py-2 rounded-md border border-border-light hover:border-accent/50 transition-colors duration-100 focus-visible:ring-2 focus-visible:ring-accent"
                    >
                      <span className="font-mono text-[10px] text-text-muted w-10">{e.code}</span>
                      <span className="text-xs font-medium flex-1">{e.name}</span>
                      <span className="text-[10px] text-text-muted">{e.sector}</span>
                      {e.confirmed && <span className="text-[9px] text-accent bg-accent-light px-1.5 py-0.5 rounded">確定</span>}
                    </button>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </main>
  );
}

// ---------------------------------------------------------------------------
// Watchlist View
// ---------------------------------------------------------------------------
// ---------------------------------------------------------------------------
// IR Disclosures Feed (適時開示)
// ---------------------------------------------------------------------------
const DISCLOSURE_FILTERS: { key: string; label: string; icon: string }[] = [
  { key: "all", label: "すべて", icon: "📋" },
  { key: "forecast_revision", label: "業績修正", icon: "📈" },
  { key: "buyback", label: "自社株買い", icon: "💰" },
  { key: "dividend_change", label: "配当修正", icon: "💵" },
  { key: "ma", label: "M&A", icon: "🤝" },
  { key: "equity_issuance", label: "増資", icon: "📉" },
  { key: "stock_split", label: "株式分割", icon: "✂️" },
  { key: "ir_event", label: "IR資料", icon: "🎤" },
];

function DisclosuresView({ disclosures, filter, setFilter, onSelect }: {
  disclosures: IRDisclosure[];
  filter: string;
  setFilter: (f: string) => void;
  onSelect: (code: string) => void;
}) {
  type SummaryState = {
    summary?: string;
    keyPoints?: string[];
    impact?: "positive" | "negative" | "neutral";
    context?: string;
    loading?: boolean;
    paywalled?: boolean;
    error?: string;
  };
  const [summaries, setSummaries] = useState<Record<string, SummaryState>>({});
  const [quota, setQuota] = useState<{ used: number; limit: number; remaining: number } | null>(null);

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

  // Group by date
  const items = Array.isArray(disclosures) ? disclosures : [];
  const byDate: Record<string, IRDisclosure[]> = {};
  for (const d of items) {
    byDate[d.date] = byDate[d.date] || [];
    byDate[d.date].push(d);
  }
  const dates = Object.keys(byDate).sort((a, b) => b.localeCompare(a));

  return (
    <main className="max-w-4xl mx-auto px-4 py-4">
      <div className="mb-3 flex items-start justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold mb-1">適時開示フィード</h1>
          <p className="text-[11px] text-text-muted">業績修正・自社株買い・M&A・配当変更などのIR開示情報</p>
        </div>
        {quota && (
          <div className="text-right">
            <div className="text-[10px] text-text-muted">本日のAI分析</div>
            <div className="text-[12px] font-mono font-medium">
              <span className={quota.remaining > 0 ? "text-accent" : "text-amber-600"}>
                {quota.used}
              </span>
              <span className="text-text-muted"> / {quota.limit}</span>
            </div>
            {quota.remaining === 0 && (
              <div className="text-[9px] text-amber-600 mt-0.5">プレミアムで無制限</div>
            )}
          </div>
        )}
      </div>

      {/* Filter pills */}
      <div className="flex gap-1 mb-4 flex-wrap overflow-x-auto">
        {DISCLOSURE_FILTERS.map(f => (
          <button
            key={f.key}
            onClick={() => setFilter(f.key)}
            className={`px-3 py-1.5 text-[11px] rounded-md whitespace-nowrap transition-colors duration-100 focus-visible:ring-2 focus-visible:ring-accent flex items-center gap-1 ${
              filter === f.key ? "bg-accent text-white" : "bg-surface text-text-secondary hover:bg-surface-hover"
            }`}
          >
            <span>{f.icon}</span>{f.label}
          </button>
        ))}
      </div>

      {items.length === 0 ? (
        <div className="text-center py-16">
          <p className="text-sm text-text-muted">該当する開示情報はありません</p>
        </div>
      ) : (
        <div className="space-y-4">
          {dates.map(date => {
            const d = new Date(date);
            const dayStr = `${d.getMonth() + 1}/${d.getDate()} (${["日", "月", "火", "水", "木", "金", "土"][d.getDay()]})`;
            return (
              <div key={date}>
                <h2 className="text-xs font-medium text-text-secondary mb-1.5 sticky top-0 bg-bg py-1">
                  {date.slice(0, 4)}/{dayStr}
                </h2>
                <div className="space-y-1">
                  {byDate[date].map(item => {
                    const dirColor = item.direction === "positive"
                      ? "bg-red-50 text-positive"
                      : item.direction === "negative"
                      ? "bg-blue-50 text-negative"
                      : "bg-gray-50 text-text-secondary";
                    const sumState = summaries[item.id];

                    return (
                      <div key={item.id} className="border border-border-light rounded-md hover:border-accent/50 transition-colors duration-100">
                        <div className="flex items-start gap-2 px-3 py-2">
                          <span className="text-sm flex-shrink-0 mt-0.5" aria-hidden="true">{item.icon}</span>
                          <div className="flex-1 min-w-0">
                            <div className="flex items-center gap-1.5 mb-0.5 flex-wrap">
                              <span className="text-[9px] text-accent bg-accent-light px-1.5 py-0.5 rounded font-medium flex-shrink-0">
                                {item.typeLabel}
                              </span>
                              {item.subtypeLabel && (
                                <span className={`text-[9px] px-1.5 py-0.5 rounded font-semibold flex-shrink-0 ${dirColor}`}>
                                  {item.subtypeLabel}
                                </span>
                              )}
                              <button
                                onClick={(e) => { e.stopPropagation(); onSelect(item.code); }}
                                className="font-mono text-[10px] text-text-muted flex-shrink-0 hover:text-accent hover:underline"
                              >
                                {item.code}
                              </button>
                              <span className="text-[11px] font-medium truncate">{item.name}</span>
                              <span className="text-[10px] text-text-muted ml-auto flex-shrink-0">{item.sector}</span>
                            </div>
                            <p className="text-[11px] text-text-secondary leading-snug line-clamp-2">{item.title}</p>

                            {/* AI Summary - rich */}
                            {sumState?.summary && (
                              <div className="mt-2 p-2.5 bg-gradient-to-br from-accent-light to-accent-light/30 border border-accent/30 rounded-md">
                                <div className="flex items-center gap-1.5 mb-1.5">
                                  <span className="text-[9px] font-bold text-accent tracking-wider">✨ AI分析</span>
                                  {sumState.impact === "positive" && <span className="text-[8px] bg-positive text-white px-1 py-0.5 rounded">ポジティブ</span>}
                                  {sumState.impact === "negative" && <span className="text-[8px] bg-negative text-white px-1 py-0.5 rounded">ネガティブ</span>}
                                  {sumState.impact === "neutral" && <span className="text-[8px] bg-neutral text-white px-1 py-0.5 rounded">中立</span>}
                                </div>
                                <p className="text-[12px] text-text-primary leading-relaxed font-medium mb-1.5">
                                  {sumState.summary}
                                </p>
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
                                    📊 {sumState.context}
                                  </p>
                                )}
                              </div>
                            )}

                            {/* Paywall message */}
                            {sumState?.paywalled && (
                              <div className="mt-2 p-2.5 bg-amber-50 border border-amber-200 rounded-md">
                                <div className="flex items-center gap-1 mb-1">
                                  <span className="text-[10px]">🔒</span>
                                  <span className="text-[10px] font-semibold text-amber-700">プレミアム機能</span>
                                </div>
                                <p className="text-[11px] text-amber-900 leading-snug mb-2">{sumState.error}</p>
                                <button
                                  onClick={() => alert("プレミアム購入機能は近日公開予定です")}
                                  className="text-[10px] px-2.5 py-1 bg-accent text-white rounded font-medium hover:bg-accent/90"
                                >
                                  ¥980/月でアップグレード
                                </button>
                              </div>
                            )}
                          </div>
                          <div className="flex flex-col gap-1 flex-shrink-0">
                            {!sumState?.summary && !sumState?.paywalled && (
                              <button
                                onClick={() => loadSummary(item.id)}
                                disabled={sumState?.loading}
                                className="text-[10px] px-2 py-1 bg-gradient-to-r from-accent to-cyan-600 text-white rounded font-medium hover:from-accent-hover hover:to-cyan-700 disabled:opacity-50 focus-visible:ring-2 focus-visible:ring-accent flex items-center gap-1"
                                title={`AI分析を生成 (残り${quota?.remaining ?? "?"}/${quota?.limit ?? 3}回)`}
                              >
                                {sumState?.loading ? "..." : (
                                  <>
                                    <span>✨</span><span>AI分析</span>
                                  </>
                                )}
                              </button>
                            )}
                            {item.pdfUrl && (
                              <a href={item.pdfUrl} target="_blank" rel="noopener"
                                 className="text-[10px] text-accent text-center hover:underline">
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
      )}
    </main>
  );
}

// ---------------------------------------------------------------------------
// AI Research Reports (Premium)
// ---------------------------------------------------------------------------
const TYPE_LABEL: Record<string, string> = {
  company: "個別銘柄",
  industry: "業界研究",
  macro: "マクロ・テーマ",
  theme: "投資テーマ",
};

function ResearchList({ reports, onSelect }: {
  reports: ResearchReport[];
  onSelect: (id: string) => void;
  onSelectStock: (code: string) => void;
}) {
  const [filter, setFilter] = useState<string>("all");
  const filtered = filter === "all" ? reports : reports.filter(r => r.type === filter);

  return (
    <main className="max-w-4xl mx-auto px-4 py-4">
      <div className="mb-4">
        <h1 className="text-lg font-semibold mb-1">AI研究レポート</h1>
        <p className="text-[11px] text-text-muted">プロのアナリスト水準の分析を、AIが日本株専門で提供。1レポート ¥1,480〜</p>
      </div>

      {/* Type filter */}
      <div className="flex gap-1 mb-4 flex-wrap">
        {(["all", "company", "industry", "macro", "theme"] as const).map(k => (
          <button
            key={k}
            onClick={() => setFilter(k)}
            className={`px-3 py-1 text-[11px] rounded-md transition-colors duration-100 focus-visible:ring-2 focus-visible:ring-accent ${
              filter === k ? "bg-accent text-white" : "bg-surface text-text-secondary hover:bg-surface-hover"
            }`}
          >
            {k === "all" ? "すべて" : TYPE_LABEL[k]}
          </button>
        ))}
      </div>

      {filtered.length === 0 ? (
        <div className="text-center py-16">
          <p className="text-sm text-text-muted">該当するレポートはありません</p>
        </div>
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {filtered.map(r => (
            <button
              key={r.id}
              onClick={() => onSelect(r.id)}
              className="text-left bg-bg border border-border rounded-lg p-4 hover:border-accent transition-colors duration-100 focus-visible:ring-2 focus-visible:ring-accent"
            >
              <div className="flex items-start gap-3 mb-2">
                <div className="text-2xl flex-shrink-0">{r.coverEmoji}</div>
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 mb-1">
                    <span className="text-[9px] text-accent bg-accent-light px-1.5 py-0.5 rounded font-medium">
                      {TYPE_LABEL[r.type] || r.type}
                    </span>
                    {r.code && <span className="font-mono text-[10px] text-text-muted">{r.code}</span>}
                    {r.companyName && <span className="text-[10px] text-text-secondary truncate">{r.companyName}</span>}
                    {r.sector && r.type === "industry" && <span className="text-[10px] text-text-secondary">{r.sector}</span>}
                  </div>
                  <h3 className="text-xs font-semibold leading-snug line-clamp-2">{r.title}</h3>
                </div>
                {r.unlocked ? (
                  <span className="text-[9px] text-success bg-green-50 px-1.5 py-0.5 rounded font-medium flex-shrink-0">読了可</span>
                ) : (
                  <span className="text-[9px] text-text-muted bg-surface px-1.5 py-0.5 rounded font-medium flex-shrink-0">🔒</span>
                )}
              </div>

              {r.preview && (
                <p className="text-[11px] text-text-secondary leading-relaxed line-clamp-3 mb-2 pl-9">{r.preview}</p>
              )}

              <div className="flex items-center gap-3 pl-9 pt-1 border-t border-border-light">
                <span className="text-[10px] text-text-muted">{r.author}</span>
                <span className="text-[10px] text-text-muted font-mono">{r.publishedAt.slice(0, 10)}</span>
                <span className="ml-auto text-xs font-semibold text-accent">¥{r.priceJpy.toLocaleString()}</span>
              </div>

              {r.tags.length > 0 && (
                <div className="flex gap-1 mt-2 pl-9 flex-wrap">
                  {r.tags.slice(0, 4).map(t => (
                    <span key={t} className="text-[9px] text-text-muted bg-surface px-1.5 py-0.5 rounded">#{t}</span>
                  ))}
                </div>
              )}
            </button>
          ))}
        </div>
      )}
    </main>
  );
}

function ResearchReportView({ reportId, onBack, onUnlocked }: {
  reportId: string;
  onBack: () => void;
  onUnlocked: () => void;
}) {
  const [report, setReport] = useState<ResearchReport | null>(null);
  const [unlocking, setUnlocking] = useState(false);

  useEffect(() => {
    fetch(`${API}/api/premium/${reportId}`)
      .then(r => r.json())
      .then(setReport)
      .catch(() => setReport(null));
  }, [reportId]);

  async function unlock() {
    if (!report) return;
    setUnlocking(true);
    try {
      const res = await fetch(`${API}/api/premium/${reportId}/unlock`, { method: "POST" });
      if (res.ok) {
        // Refetch with content
        const updated = await fetch(`${API}/api/premium/${reportId}`).then(r => r.json());
        setReport(updated);
        onUnlocked();
      }
    } catch {}
    setUnlocking(false);
  }

  if (!report) {
    return (
      <main className="max-w-3xl mx-auto px-4 py-8 text-center">
        <p className="text-sm text-text-muted">読み込み中...</p>
      </main>
    );
  }

  return (
    <main className="max-w-3xl mx-auto px-4 py-4">
      <button onClick={onBack} className="text-[11px] text-accent hover:underline mb-3 focus-visible:ring-2 focus-visible:ring-accent rounded">
        ← AI研究レポート一覧に戻る
      </button>

      {/* Header */}
      <div className="mb-4 pb-4 border-b border-border-light">
        <div className="flex items-start gap-3 mb-2">
          <div className="text-3xl">{report.coverEmoji}</div>
          <div className="flex-1">
            <div className="flex items-center gap-2 mb-1">
              <span className="text-[10px] text-accent bg-accent-light px-2 py-0.5 rounded font-medium">
                {TYPE_LABEL[report.type] || report.type}
              </span>
              {report.code && <span className="font-mono text-[11px] text-text-muted">{report.code}</span>}
              {report.companyName && <span className="text-[11px] text-text-secondary">{report.companyName}</span>}
              {report.sector && report.type === "industry" && <span className="text-[11px] text-text-secondary">{report.sector}</span>}
            </div>
            <h1 className="text-base font-semibold leading-snug">{report.title}</h1>
          </div>
        </div>
        <div className="flex items-center gap-3 text-[11px] text-text-muted mt-3">
          <span>📝 {report.author}</span>
          <span className="font-mono">{report.publishedAt.slice(0, 10)}</span>
          {report.tags.map(t => (
            <span key={t} className="bg-surface px-1.5 py-0.5 rounded">#{t}</span>
          ))}
        </div>
      </div>

      {/* Content or paywall */}
      {report.unlocked && report.content ? (
        <article className="prose-sm max-w-none">
          <ReactMarkdown
            remarkPlugins={[remarkGfm]}
            components={{
              h1: ({ children }) => <h1 className="text-base font-bold mt-4 mb-2">{children}</h1>,
              h2: ({ children }) => <h2 className="text-sm font-semibold mt-4 mb-2 text-accent">{children}</h2>,
              h3: ({ children }) => <h3 className="text-xs font-semibold mt-3 mb-1">{children}</h3>,
              p: ({ children }) => <p className="text-[13px] text-text-secondary leading-relaxed mb-3">{children}</p>,
              li: ({ children }) => <li className="text-[13px] text-text-secondary leading-relaxed mb-1">{children}</li>,
              strong: ({ children }) => <strong className="font-semibold text-text-primary">{children}</strong>,
              table: ({ children }) => <table className="w-full text-[12px] my-3 border-collapse border border-border-light">{children}</table>,
              td: ({ children }) => <td className="px-2 py-1 border border-border-light">{children}</td>,
              th: ({ children }) => <th className="px-2 py-1 border border-border-light bg-surface text-left text-[11px]">{children}</th>,
              hr: () => <hr className="my-4 border-border-light" />,
            }}
          >
            {report.content}
          </ReactMarkdown>
        </article>
      ) : (
        <>
          {/* Preview */}
          {report.preview && (
            <div className="mb-6">
              <p className="text-[13px] text-text-secondary leading-relaxed">{report.preview}</p>
              <div className="h-12 bg-gradient-to-b from-transparent to-bg -mt-12 relative pointer-events-none" />
            </div>
          )}

          {/* Paywall */}
          <div className="bg-surface border border-border rounded-lg p-6 text-center">
            <div className="text-2xl mb-2">🔒</div>
            <h3 className="text-sm font-semibold mb-1">続きを読むにはレポートを購入してください</h3>
            <p className="text-[11px] text-text-muted mb-4 leading-relaxed">
              AI分析による詳細レポート全文（章立て・データ表・結論を含む）<br />
              一度購入すると、いつでも閲覧できます
            </p>
            <button
              onClick={unlock}
              disabled={unlocking}
              className="px-6 py-2.5 bg-accent text-white text-sm font-medium rounded-md hover:bg-accent/90 disabled:opacity-50 focus-visible:ring-2 focus-visible:ring-accent"
            >
              {unlocking ? "処理中..." : `¥${report.priceJpy.toLocaleString()} で購入`}
            </button>
            <p className="text-[10px] text-text-muted mt-3">※ 現在テスト環境のため、決済はモック処理されます</p>
          </div>
        </>
      )}
    </main>
  );
}

// ---------------------------------------------------------------------------
// EDINET 有価証券報告書 Section
// ---------------------------------------------------------------------------
function EdinetSection({ data }: { data: NonNullable<ReportData["edinet"]> }) {
  const [expanded, setExpanded] = useState<"desc" | "risks" | null>(null);

  function fmtYen(v: number): string {
    if (Math.abs(v) >= 1_000_000_000_000) return `${(v / 1_000_000_000_000).toFixed(2)}兆円`;
    if (Math.abs(v) >= 100_000_000) return `${Math.round(v / 100_000_000).toLocaleString()}億円`;
    if (Math.abs(v) >= 1_000_000) return `${Math.round(v / 1_000_000).toLocaleString()}百万円`;
    return `${v.toLocaleString()}円`;
  }

  // Deduplicate and get unique periods for revenue history
  const revByPeriod = new Map<string, number>();
  for (const r of data.revenueHistory) {
    revByPeriod.set(r.period, r.value);
  }
  const revEntries = [...revByPeriod.entries()].sort((a, b) => a[0].localeCompare(b[0]));

  const profitByPeriod = new Map<string, number>();
  for (const p of data.profitHistory) {
    profitByPeriod.set(p.period, p.value);
  }
  const profitEntries = [...profitByPeriod.entries()].sort((a, b) => a[0].localeCompare(b[0]));

  return (
    <div className="mb-3 bg-bg border border-border-light rounded-lg overflow-hidden">
      <div className="px-3 py-2 bg-surface border-b border-border-light flex items-center justify-between">
        <div>
          <span className="text-[10px] text-accent font-medium uppercase tracking-wider">有価証券報告書 (EDINET)</span>
          <span className="text-[10px] text-text-muted ml-2">{data.filingDate}</span>
        </div>
      </div>

      <div className="p-3 space-y-3">
        {/* Multi-year Revenue */}
        {revEntries.length > 0 && (
          <div>
            <div className="text-[10px] text-text-muted font-medium uppercase tracking-wider mb-1">売上高推移</div>
            <div className="flex gap-1 overflow-x-auto">
              {revEntries.map(([period, value]) => {
                const label = period.replace("Duration", "").replace("Prior", "前").replace("Current", "当期");
                const short = label.length > 6 ? label.slice(0, 6) : label;
                return (
                  <div key={period} className="text-center min-w-[60px] px-1 py-1 bg-surface rounded">
                    <div className="font-mono text-[11px] font-medium">{fmtYen(value)}</div>
                    <div className="text-[8px] text-text-muted">{short}</div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* Multi-year Profit */}
        {profitEntries.length > 0 && (
          <div>
            <div className="text-[10px] text-text-muted font-medium uppercase tracking-wider mb-1">利益推移</div>
            <div className="flex gap-1 overflow-x-auto">
              {profitEntries.slice(-5).map(([period, value]) => {
                const short = period.replace("Duration", "").replace("Prior", "前").replace("Current", "当期").slice(0, 6);
                return (
                  <div key={period} className={`text-center min-w-[60px] px-1 py-1 rounded ${value >= 0 ? "bg-surface" : "bg-red-50"}`}>
                    <div className={`font-mono text-[11px] font-medium ${value < 0 ? "text-negative" : ""}`}>{fmtYen(value)}</div>
                    <div className="text-[8px] text-text-muted">{short}</div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* Employees */}
        {data.employees && (
          <div className="text-[11px] text-text-secondary">
            従業員数: <span className="font-mono font-medium">{data.employees.toLocaleString()}人</span>（連結）
          </div>
        )}

        {/* Business Description (collapsible) */}
        {data.description && (
          <div>
            <button
              onClick={() => setExpanded(expanded === "desc" ? null : "desc")}
              className="text-[10px] text-accent font-medium uppercase tracking-wider flex items-center gap-1 hover:underline"
            >
              事業内容 {expanded === "desc" ? "▼" : "▶"}
            </button>
            {expanded === "desc" && (
              <p className="text-[11px] text-text-secondary leading-relaxed mt-1 whitespace-pre-line">
                {data.description}
              </p>
            )}
          </div>
        )}

        {/* Risk Factors (collapsible) */}
        {data.risks && (
          <div>
            <button
              onClick={() => setExpanded(expanded === "risks" ? null : "risks")}
              className="text-[10px] text-accent font-medium uppercase tracking-wider flex items-center gap-1 hover:underline"
            >
              事業等のリスク {expanded === "risks" ? "▼" : "▶"}
            </button>
            {expanded === "risks" && (
              <p className="text-[11px] text-text-secondary leading-relaxed mt-1 whitespace-pre-line max-h-48 overflow-y-auto">
                {data.risks}
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

function WatchlistView({ items: rawItems, onSelect, onRemove }: { items: WatchlistItem[]; onSelect: (code: string) => void; onRemove: (code: string) => void }) {
  const items = Array.isArray(rawItems) ? rawItems : [];
  return (
    <main className="max-w-3xl mx-auto px-4 py-4">
      <h1 className="text-lg font-semibold mb-1">ウォッチリスト</h1>
      <p className="text-[11px] text-text-muted mb-4">最大5銘柄（無料プラン）</p>

      {items.length === 0 ? (
        <div className="text-center py-16">
          <p className="text-sm text-text-secondary mb-1">ウォッチリストは空です。</p>
          <p className="text-[11px] text-text-muted">決算速報フィードから銘柄を追加してください。</p>
        </div>
      ) : (
        <div className="space-y-2">
          {items.map(w => {
            const sig = SIGNAL[w.signal] || SIGNAL.neutral;
            return (
              <div key={w.code} className="flex items-center gap-2 px-3 py-2.5 border border-border rounded-lg">
                <div className={`w-2 h-2 rounded-full ${sig.dot}`} />
                <button onClick={() => onSelect(w.code)} className="flex-1 text-left focus-visible:ring-2 focus-visible:ring-accent rounded">
                  <div className="flex items-center gap-1.5">
                    <span className="font-mono text-[10px] text-text-muted">{w.code}</span>
                    <span className="text-xs font-medium">{w.name}</span>
                    <span className="text-[10px] text-text-muted">{w.sector}</span>
                  </div>
                  {w.metrics.length > 0 && (
                    <div className="flex gap-4 mt-1">
                      {w.metrics.slice(0, 3).map(m => (
                        <span key={m.name} className="text-[10px] text-text-muted">
                          {m.name}: <span className={`font-mono ${changeColor(m.change)}`}>{m.change}</span>
                        </span>
                      ))}
                    </div>
                  )}
                </button>
                <button onClick={() => onRemove(w.code)} className="text-text-muted hover:text-negative text-sm px-2 py-1 focus-visible:ring-2 focus-visible:ring-accent rounded" title="削除">
                  ✕
                </button>
              </div>
            );
          })}
        </div>
      )}
    </main>
  );
}
