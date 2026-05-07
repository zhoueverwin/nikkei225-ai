import { useState, useEffect, useRef, useCallback } from "react";
import type {
  Earning, MarketData, ReportData, ChatMessage, ChatBlock,
  WatchlistItem, IRDisclosure, ResearchReport,
  HeatmapEntry, CalendarEntry, ChatThread,
} from "./types";
import {
  API, loadChat, saveChat, createSSEParser, formatOku,
  parseChatBlock, blocksToText,
} from "./utils";
import Header from "./components/Header";
import NavTabs from "./components/NavTabs";
import AgentTasksToast from "./components/AgentTasksToast";
import { AgentTasksProvider } from "./context/AgentTasksContext";
import MarketBar from "./components/MarketBar";
import IndexDetailPage from "./components/IndexDetailPage";
import { SkeletonReport } from "./components/Skeleton";
import HomePage from "./components/HomePage";
import DisclosuresFeed from "./components/DisclosuresFeed";
import ResearchList from "./components/ResearchList";
import ResearchReportView from "./components/ResearchReportView";
import SectorHeatmap from "./components/SectorHeatmap";
import EarningsCalendar from "./components/EarningsCalendar";
import WatchlistView from "./components/WatchlistView";
import StockPage from "./components/StockPage";
import { AccountPage } from "./components/auth/AccountPage";
import { BillingSuccess } from "./components/billing/BillingSuccess";
import { BillingCancel } from "./components/billing/BillingCancel";
import { VerifyEmailPage } from "./components/auth/VerifyEmailPage";
import { ResetPasswordPage } from "./components/auth/ResetPasswordPage";
import "./App.css";

// Re-export for any external consumers
export { formatOku };

// ---------------------------------------------------------------------------
// URL routing
// ---------------------------------------------------------------------------
type NavState =
  | { view: "stock"; code: string }
  | { view: "research_detail"; id: string }
  | { view: "index"; symbol: string }
  | { view: "account" }
  | { view: "billing_success" }
  | { view: "billing_cancel" }
  | { view: "auth_verify"; token: string }
  | { view: "auth_reset"; token: string }
  | { view: "tab"; tab: "feed" | "disclosures" | "research" | "heatmap" | "calendar" | "watchlist" };

function stateToPath(s: NavState): string {
  if (s.view === "stock") return `/stock/${s.code}`;
  if (s.view === "research_detail") return `/research/${s.id}`;
  if (s.view === "index") return `/index/${encodeURIComponent(s.symbol)}`;
  if (s.view === "account") return "/account";
  if (s.view === "billing_success") return "/billing/success";
  if (s.view === "billing_cancel") return "/billing/cancel";
  if (s.view === "auth_verify") return `/auth/verify?token=${encodeURIComponent(s.token)}`;
  if (s.view === "auth_reset") return `/auth/reset?token=${encodeURIComponent(s.token)}`;
  if (s.tab === "feed") return "/";
  return `/${s.tab}`;
}

function pathToState(path: string, search: string = ""): NavState {
  const parts = path.replace(/^\/|\/$/g, "").split("/");
  if (parts[0] === "stock" && parts[1]) return { view: "stock", code: parts[1] };
  if (parts[0] === "research" && parts[1]) return { view: "research_detail", id: parts[1] };
  if (parts[0] === "index" && parts[1]) return { view: "index", symbol: decodeURIComponent(parts[1]) };
  if (parts[0] === "account") return { view: "account" };
  if (parts[0] === "billing" && parts[1] === "success") return { view: "billing_success" };
  if (parts[0] === "billing" && parts[1] === "cancel") return { view: "billing_cancel" };
  if (parts[0] === "auth" && parts[1] === "verify") {
    const token = new URLSearchParams(search).get("token") || "";
    return { view: "auth_verify", token };
  }
  if (parts[0] === "auth" && parts[1] === "reset") {
    const token = new URLSearchParams(search).get("token") || "";
    return { view: "auth_reset", token };
  }
  if (parts[0] === "disclosures") return { view: "tab", tab: "disclosures" };
  if (parts[0] === "research") return { view: "tab", tab: "research" };
  if (parts[0] === "heatmap") return { view: "tab", tab: "heatmap" };
  if (parts[0] === "calendar") return { view: "tab", tab: "calendar" };
  if (parts[0] === "watchlist") return { view: "tab", tab: "watchlist" };
  return { view: "tab", tab: "feed" };
}

// ---------------------------------------------------------------------------
// App
// ---------------------------------------------------------------------------
export default function App() {
  const [earnings, setEarnings] = useState<Earning[]>([]);
  const [feedLoading, setFeedLoading] = useState(true);
  const [marketData, setMarketData] = useState<MarketData | null>(null);
  const [marketLoading, setMarketLoading] = useState(true);
  const [selectedCode, setSelectedCode] = useState<string | null>(null);
  const [selectedIndex, setSelectedIndex] = useState<string | null>(null);
  const [report, setReport] = useState<ReportData | null>(null);
  const [reportLoading, setReportLoading] = useState(false);
  const [reportError, setReportError] = useState(false);
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([]);
  const [chatInput, setChatInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [currentThreadId, setCurrentThreadId] = useState<string | null>(null);
  const [view, setView] = useState<"feed" | "disclosures" | "research" | "heatmap" | "calendar" | "watchlist">("feed");
  const [researchReports, setResearchReports] = useState<ResearchReport[]>([]);
  const [selectedReportId, setSelectedReportId] = useState<string | null>(null);
  const [disclosures, setDisclosures] = useState<IRDisclosure[]>([]);
  const [disclosureFilter, setDisclosureFilter] = useState<string>("all");
  const [watchlist, setWatchlist] = useState<WatchlistItem[]>([]);
  const [heatmapData, setHeatmapData] = useState<Record<string, HeatmapEntry[]>>({});
  const [calendarData, setCalendarData] = useState<CalendarEntry[]>([]);
  const chatEndRef = useRef<HTMLDivElement>(null);
  const companyHeaderRef = useRef<HTMLHeadingElement>(null);

  // -------------------------------------------------------------------
  // Navigation
  // -------------------------------------------------------------------
  function applyNavState(s: NavState) {
    if (s.view === "stock") {
      setSelectedCode(s.code);
      setSelectedReportId(null);
      setSelectedIndex(null);
    } else if (s.view === "research_detail") {
      setView("research");
      setSelectedReportId(s.id);
      setSelectedCode(null);
      setSelectedIndex(null);
    } else if (s.view === "index") {
      setSelectedIndex(s.symbol);
      setSelectedCode(null);
      setSelectedReportId(null);
    } else if (s.view === "tab") {
      setView(s.tab);
      setSelectedCode(null);
      setSelectedReportId(null);
      setSelectedIndex(null);
      if (s.tab === "heatmap") fetch(`${API}/api/heatmap?filter=all`).then(r => r.json()).then(d => setHeatmapData(d.sectors || {})).catch(() => {});
      else if (s.tab === "calendar") fetch(`${API}/api/calendar`).then(r => r.json()).then(d => setCalendarData(Array.isArray(d) ? d : [])).catch(() => {});
      else if (s.tab === "research") fetch(`${API}/api/premium`).then(r => r.json()).then(d => setResearchReports(Array.isArray(d) ? d : [])).catch(() => {});
      else if (s.tab === "disclosures") fetch(`${API}/api/disclosures?limit=300`).then(r => r.json()).then(d => setDisclosures(Array.isArray(d) ? d : [])).catch(() => {});
    }
  }

  function navigate(s: NavState) {
    const path = stateToPath(s);
    const curPath = window.location.pathname + window.location.search;
    if (curPath !== path) window.history.pushState(s, "", path);
    if (["account", "billing_success", "billing_cancel", "auth_verify", "auth_reset"].includes(s.view)) {
      setMetaView(s);
    } else {
      setMetaView(null);
      applyNavState(s);
    }
  }

  const [metaView, setMetaView] = useState<NavState | null>(null);

  // Initial load + popstate
  useEffect(() => {
    const initial = pathToState(window.location.pathname, window.location.search);
    if (["account", "billing_success", "billing_cancel", "auth_verify", "auth_reset"].includes(initial.view)) {
      setMetaView(initial);
    } else {
      applyNavState(initial);
      setMetaView(null);
    }
    window.history.replaceState(initial, "", stateToPath(initial));
    const onPop = () => {
      const s: NavState = pathToState(window.location.pathname, window.location.search);
      if (["account", "billing_success", "billing_cancel", "auth_verify", "auth_reset"].includes(s.view)) {
        setMetaView(s);
      } else {
        setMetaView(null);
        applyNavState(s);
      }
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // -------------------------------------------------------------------
  // Data fetching
  // -------------------------------------------------------------------
  useEffect(() => {
    fetch(`${API}/api/earnings`).then(r => r.json()).then(d => { setEarnings(d); setFeedLoading(false); }).catch(() => { setFeedLoading(false); });
    fetch(`${API}/api/market`).then(r => r.json()).then(d => { setMarketData(d); setMarketLoading(false); }).catch(() => setMarketLoading(false));
    fetch(`${API}/api/watchlist`).then(r => r.json()).then(d => setWatchlist(Array.isArray(d) ? d : [])).catch(() => {});
  }, []);

  const refreshWatchlist = useCallback(() => {
    fetch(`${API}/api/watchlist`).then(r => r.json()).then(d => setWatchlist(Array.isArray(d) ? d : [])).catch(() => {});
  }, []);

  const toggleWatchlist = useCallback(async (code: string) => {
    const inList = watchlist.some(w => w.code === code);
    if (inList) await fetch(`${API}/api/watchlist/${code}`, { method: "DELETE" });
    else await fetch(`${API}/api/watchlist`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code }) });
    refreshWatchlist();
  }, [watchlist, refreshWatchlist]);

  // Fetch report when stock selected
  useEffect(() => {
    if (!selectedCode) return;
    setReport(null);
    setReportLoading(true);
    setReportError(false);

    // Server-side thread is the source of truth; sessionStorage is a transient
    // cache used only when the server hasn't answered yet.
    setChatMessages(loadChat(selectedCode));
    setCurrentThreadId(null);

    // Pull the most recent open thread for this ticker; if it exists, load
    // its messages. If not, leave chatMessages empty — a thread will be
    // created lazily on first send.
    fetch(`${API}/api/chat/threads?code=${selectedCode}&limit=1`, { credentials: "include" })
      .then(r => r.ok ? r.json() : [])
      .then((threads: ChatThread[]) => {
        const t = Array.isArray(threads) && threads.length ? threads[0] : null;
        if (!t) {
          setChatMessages([]);
          return;
        }
        setCurrentThreadId(t.id);
        return fetch(`${API}/api/chat/threads/${t.id}/messages?limit=50`, { credentials: "include" })
          .then(r => r.ok ? r.json() : null)
          .then((data: { messages: Array<{
            id: string; role: string; content: string; blocks: ChatBlock[];
            created_at: string;
          }> } | null) => {
            if (!data) { setChatMessages([]); return; }
            setChatMessages(
              data.messages.map(m => ({
                id: m.id,
                role: m.role as ChatMessage["role"],
                content: m.content || "",
                blocks: m.blocks || [],
                createdAt: m.created_at,
              }))
            );
          });
      })
      .catch(() => { setChatMessages([]); });

    fetch(`${API}/api/report/${selectedCode}`)
      .then(r => { if (!r.ok) throw new Error(); return r.json(); })
      .then(d => { setReport(d); setReportLoading(false); })
      .catch(() => { setReportLoading(false); setReportError(true); });
  }, [selectedCode]);

  useEffect(() => {
    if (report && companyHeaderRef.current) companyHeaderRef.current.focus();
  }, [report]);

  // Chat auto-scroll + persistence
  useEffect(() => { chatEndRef.current?.scrollIntoView({ behavior: "smooth" }); }, [chatMessages]);
  useEffect(() => {
    if (selectedCode && chatMessages.length > 0) saveChat(selectedCode, chatMessages);
  }, [chatMessages, selectedCode]);

  // -------------------------------------------------------------------
  // Chat
  // -------------------------------------------------------------------
  const sendChat = useCallback(async (overrideMessage?: string) => {
    const msg = overrideMessage || chatInput.trim();
    if (!msg || !selectedCode || streaming) return;

    // Optimistic append: user bubble first, then a pending assistant shell we
    // fill with typed blocks as they arrive.
    const userMsg: ChatMessage = { role: "user", content: msg };
    const pendingAssistant: ChatMessage = { role: "assistant", content: "", blocks: [] };
    setChatMessages(prev => [...prev, userMsg, pendingAssistant]);
    setChatInput("");
    setStreaming(true);

    try {
      // Ensure a thread exists before posting messages. We do this lazily so
      // anon users don't accumulate empty threads in the DB just for page loads.
      let threadId = currentThreadId;
      if (!threadId) {
        const tr = await fetch(`${API}/api/chat/threads`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "include",
          body: JSON.stringify({ code: selectedCode }),
        });
        if (!tr.ok) {
          setChatMessages(prev => {
            const copy = prev.slice(0, -1);
            copy.push({ role: "assistant", content: "チャットセッションの作成に失敗しました。" });
            return copy;
          });
          setStreaming(false);
          return;
        }
        const t = await tr.json();
        threadId = t.id;
        setCurrentThreadId(threadId);
      }

      const res = await fetch(`${API}/api/chat/threads/${threadId}/messages`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ message: msg }),
      });

      if (res.status === 429) {
        const detail = await res.json().catch(() => null);
        const message = detail?.detail?.message || "本日の利用回数上限に達しました。";
        setChatMessages(prev => {
          const copy = prev.slice(0, -1);
          copy.push({
            role: "assistant",
            content: message,
            blocks: [{ type: "error", text: message }],
          });
          return copy;
        });
        setStreaming(false);
        return;
      }
      if (res.status === 402) {
        const msg402 = "この機能はサブスクリプション限定です。";
        setChatMessages(prev => {
          const copy = prev.slice(0, -1);
          copy.push({ role: "assistant", content: msg402, blocks: [{ type: "error", text: msg402 }] });
          return copy;
        });
        setStreaming(false);
        return;
      }
      if (!res.ok) {
        setChatMessages(prev => {
          const copy = prev.slice(0, -1);
          copy.push({ role: "assistant", content: "エラーが発生しました。" });
          return copy;
        });
        setStreaming(false);
        return;
      }

      // Stream typed SSE.
      const reader = res.body?.getReader();
      const decoder = new TextDecoder();
      let blocks: ChatBlock[] = [];

      const applyBlock = (block: ChatBlock) => {
        if (block.type === "status") {
          // Replace previous statuses — only latest matters.
          blocks = [...blocks.filter(b => b.type !== "status"), block];
        } else if (block.type === "text") {
          // Merge consecutive text blocks into a rolling tail.
          const tail = blocks[blocks.length - 1];
          if (tail && tail.type === "text") {
            blocks = [...blocks.slice(0, -1), { type: "text", text: tail.text + block.text }];
          } else {
            blocks = [...blocks, block];
          }
        } else {
          blocks = [...blocks, block];
        }
        const nextText = blocksToText(blocks);
        setChatMessages(prev => {
          const copy = prev.slice(0, -1);
          copy.push({ role: "assistant", content: nextText, blocks });
          return copy;
        });
      };

      const parser = createSSEParser(
        (data) => {
          const block = parseChatBlock(data);
          if (block) applyBlock(block);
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
      setChatMessages(prev => {
        const copy = prev.slice(0, -1);
        copy.push({ role: "assistant", content: "ネットワークエラー。接続を確認してください。" });
        return copy;
      });
    }
    setStreaming(false);
  }, [chatInput, selectedCode, streaming, currentThreadId]);

  function selectStock(code: string) {
    navigate({ view: "stock", code });
  }

  // -------------------------------------------------------------------
  // Render
  // -------------------------------------------------------------------
  const goHome = () => navigate({ view: "tab", tab: "feed" });

  return (
    <AgentTasksProvider onNavigateStock={selectStock}>
    <div className="min-h-screen bg-bg font-sans text-text-primary">
      <Header onSelectStock={selectStock} onHomeClick={goHome} />
      <AgentTasksToast />

      {metaView?.view === "account" && <AccountPage onBack={goHome} />}
      {metaView?.view === "billing_success" && <BillingSuccess onHome={goHome} />}
      {metaView?.view === "billing_cancel" && <BillingCancel onHome={goHome} />}
      {metaView?.view === "auth_verify" && <VerifyEmailPage token={metaView.token} onHome={goHome} />}
      {metaView?.view === "auth_reset" && <ResetPasswordPage token={metaView.token} onHome={goHome} />}
      {metaView ? null : (<>


      {!selectedCode && (
        <NavTabs
          view={view}
          onNavigate={tab => navigate({ view: "tab", tab })}
          onSelectIndex={sym => navigate({ view: "index", symbol: sym })}
          watchlistCount={watchlist.length}
          selectedIndex={selectedIndex || null}
        />
      )}

      {/* Market overview — HomePage owns its index strip; thin bar everywhere else */}
      {!selectedCode && !selectedIndex && view === "feed" ? null : (
        <MarketBar data={marketData} loading={marketLoading} />
      )}

      {/* Main content */}
      {selectedIndex ? (
        <IndexDetailPage
          symbol={selectedIndex}
          onBack={() => navigate({ view: "tab", tab: "feed" })}
          onSelectStock={selectStock}
          onSelectTab={(tab) => navigate({ view: "tab", tab })}
        />
      ) : selectedCode ? (
        reportLoading ? (
          <SkeletonReport />
        ) : reportError ? (
          <div className="max-w-3xl mx-auto px-4 py-20 text-center">
            <p className="text-[13px] text-text-secondary mb-3">レポートの生成に失敗しました</p>
            <button
              onClick={() => {
                setReportError(false);
                setReportLoading(true);
                fetch(`${API}/api/report/${selectedCode}`).then(r => r.json()).then(setReport).catch(() => setReportError(true)).finally(() => setReportLoading(false));
              }}
              className="px-4 py-2 bg-accent text-white text-xs font-medium"
            >
              再読み込み
            </button>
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
        <DisclosuresFeed
          disclosures={disclosures}
          filter={disclosureFilter}
          setFilter={f => {
            setDisclosureFilter(f);
            const url = f === "all" ? `${API}/api/disclosures?limit=300` : `${API}/api/disclosures?type=${f}&limit=100`;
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
            onSelect={id => navigate({ view: "research_detail", id })}
            onSelectStock={selectStock}
          />
        )
      ) : view === "heatmap" ? (
        <SectorHeatmap data={heatmapData} onSelect={selectStock} />
      ) : view === "calendar" ? (
        <EarningsCalendar data={calendarData} onSelect={selectStock} />
      ) : view === "watchlist" ? (
        <WatchlistView items={watchlist} onSelect={selectStock} onRemove={code => toggleWatchlist(code)} />
      ) : (
        <HomePage
          earnings={earnings}
          loading={feedLoading}
          onSelectStock={selectStock}
          onOpenIndex={(symbol) => navigate({ view: "index", symbol })}
          onNavigate={tab => navigate({ view: "tab", tab })}
        />
      )}
      </>)}

      {/* Footer */}
      <footer className="border-t-2 border-[#1A1A1A] mt-8 px-4 py-3" role="contentinfo">
        <div className="max-w-5xl mx-auto flex flex-wrap justify-between gap-2 text-[10px] text-text-muted">
          <span>データ出典: TDnet / EDINET / Yahoo Finance</span>
          <span>AI分析: Claude Sonnet</span>
        </div>
        <p className="max-w-5xl mx-auto text-[9px] text-text-muted mt-1">
          本サービスは投資助言・投資勧誘を目的とするものではありません。
        </p>
      </footer>
    </div>
    </AgentTasksProvider>
  );
}
