import { useState, useEffect, useRef } from "react";
import "./App.css";

const API = "";

// Simple markdown to HTML converter for chat messages
function renderMarkdown(text: string): string {
  return text
    // Headers
    .replace(/^## (.+)$/gm, '<h3 class="font-bold text-text-primary mt-3 mb-1">$1</h3>')
    // Bold
    .replace(/\*\*(.+?)\*\*/g, '<strong class="font-semibold text-text-primary">$1</strong>')
    // Tables
    .replace(/^\|(.+)\|$/gm, (match) => {
      const cells = match.split("|").filter(Boolean).map((c) => c.trim());
      return `<tr>${cells.map((c) => `<td class="px-2 py-1 border-b border-border-light font-mono text-xs">${c}</td>`).join("")}</tr>`;
    })
    .replace(/(<tr>.*<\/tr>\n?)+/g, (match) => `<table class="w-full text-sm my-2 border-collapse">${match}</table>`)
    // Separator line (|---|---|)
    .replace(/<tr>(<td[^>]*>-+<\/td>)+<\/tr>/g, "")
    // Newlines
    .replace(/\n/g, "<br/>");
}

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------
type Earning = {
  code: string;
  name: string;
  signal: "positive" | "negative" | "neutral";
  netIncomeChange: string;
  metrics: { name: string; value: string; change: string }[];
  summary: string;
  filingDate: string;
  fiscalYear: string;
  fiscalPeriod: string;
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
  };
  financials: Record<string, unknown> | null;
};

type ChatMessage = { role: "user" | "assistant"; content: string };

// ---------------------------------------------------------------------------
// Signal helpers
// ---------------------------------------------------------------------------
const SIGNAL = {
  positive: { dot: "bg-positive", label: "ポジティブ", icon: "🔴" },
  negative: { dot: "bg-negative", label: "ネガティブ", icon: "🔵" },
  neutral: { dot: "bg-neutral", label: "ニュートラル", icon: "⚪" },
};

function changeColor(change: string) {
  if (change?.startsWith("+")) return "text-positive";
  if (change?.startsWith("-")) return "text-negative";
  return "text-text-secondary";
}

// ---------------------------------------------------------------------------
// App
// ---------------------------------------------------------------------------
export default function App() {
  const [earnings, setEarnings] = useState<Earning[]>([]);
  const [selectedCode, setSelectedCode] = useState<string | null>(null);
  const [report, setReport] = useState<ReportData | null>(null);
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([]);
  const [chatInput, setChatInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<{ code: string; name: string }[]>([]);
  const chatEndRef = useRef<HTMLDivElement>(null);

  // Fetch earnings on mount
  useEffect(() => {
    fetch(`${API}/api/earnings`)
      .then((r) => r.json())
      .then(setEarnings)
      .catch(console.error);
  }, []);

  // Fetch report when stock selected
  useEffect(() => {
    if (!selectedCode) return;
    setReport(null);
    setChatMessages([]);
    fetch(`${API}/api/report/${selectedCode}`)
      .then((r) => r.json())
      .then(setReport)
      .catch(console.error);
  }, [selectedCode]);

  // Search
  useEffect(() => {
    if (searchQuery.length < 1) {
      setSearchResults([]);
      return;
    }
    const t = setTimeout(() => {
      fetch(`${API}/api/search?q=${encodeURIComponent(searchQuery)}`)
        .then((r) => r.json())
        .then(setSearchResults)
        .catch(console.error);
    }, 200);
    return () => clearTimeout(t);
  }, [searchQuery]);

  // Auto-scroll chat
  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chatMessages]);

  // Send chat message
  async function sendChat() {
    if (!chatInput.trim() || !selectedCode || streaming) return;
    const userMsg: ChatMessage = { role: "user", content: chatInput };
    const newHistory = [...chatMessages, userMsg];
    setChatMessages(newHistory);
    setChatInput("");
    setStreaming(true);

    try {
      const res = await fetch(`${API}/api/chat/${selectedCode}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: chatInput, history: chatMessages }),
      });

      const reader = res.body?.getReader();
      const decoder = new TextDecoder();
      let assistantText = "";

      setChatMessages([...newHistory, { role: "assistant", content: "" }]);

      while (reader) {
        const { done, value } = await reader.read();
        if (done) break;
        const chunk = decoder.decode(value);
        for (const line of chunk.split("\n")) {
          if (line.startsWith("data: ") && line !== "data: [DONE]") {
            try {
              const data = JSON.parse(line.slice(6));
              assistantText += data.text;
              setChatMessages((prev) => [
                ...prev.slice(0, -1),
                { role: "assistant", content: assistantText },
              ]);
            } catch {}
          }
        }
      }
    } catch (e) {
      setChatMessages((prev) => [
        ...prev,
        { role: "assistant", content: "エラーが発生しました。もう一度お試しください。" },
      ]);
    }
    setStreaming(false);
  }

  return (
    <div className="min-h-screen bg-bg font-sans text-text-primary">
      {/* Header */}
      <header className="sticky top-0 z-50 bg-bg border-b border-border px-4 h-12 flex items-center gap-4">
        <button onClick={() => setSelectedCode(null)} className="flex items-center gap-2 hover:opacity-80">
          <span className="text-accent font-bold text-lg">N225</span>
          <span className="text-xs font-semibold text-text-secondary hidden sm:inline">AI アナリスト</span>
        </button>

        {/* Search */}
        <div className="flex-1 max-w-md mx-auto relative">
          <input
            type="text"
            placeholder="銘柄コード・企業名で検索..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full px-3 py-1.5 text-sm bg-surface border border-border rounded-lg focus:outline-none focus:border-accent placeholder:text-text-muted"
          />
          {searchResults.length > 0 && (
            <div className="absolute top-full left-0 right-0 mt-1 bg-bg border border-border rounded-lg shadow-lg overflow-hidden z-50">
              {searchResults.map((s) => (
                <button
                  key={s.code}
                  onClick={() => { setSelectedCode(s.code); setSearchQuery(""); setSearchResults([]); }}
                  className="w-full text-left px-3 py-2 text-sm hover:bg-surface-hover flex items-center gap-2"
                >
                  <span className="font-mono text-text-muted text-xs">{s.code}</span>
                  <span>{s.name}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      </header>

      {/* Main */}
      {selectedCode && report ? (
        <StockPage report={report} chatMessages={chatMessages} chatInput={chatInput}
          setChatInput={setChatInput} sendChat={sendChat} streaming={streaming}
          chatEndRef={chatEndRef} onBack={() => setSelectedCode(null)} />
      ) : (
        <EarningsFeed earnings={earnings} onSelect={setSelectedCode} />
      )}

      {/* Footer */}
      <footer className="text-center text-[10px] text-text-muted py-4 border-t border-border-light">
        データ出典: TDnet / EDINET / Yahoo Finance | AI: Claude Sonnet |
        本サービスは投資助言ではありません
      </footer>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Earnings Feed
// ---------------------------------------------------------------------------
function EarningsFeed({ earnings, onSelect }: { earnings: Earning[]; onSelect: (code: string) => void }) {
  return (
    <main className="max-w-3xl mx-auto px-4 py-6">
      <h1 className="text-lg font-bold mb-1">決算速報フィード</h1>
      <p className="text-xs text-text-muted mb-6">最新の決算短信をAIが即時分析</p>

      {earnings.length === 0 && (
        <div className="text-center py-20 text-text-muted text-sm">
          決算データを読み込み中...
        </div>
      )}

      <div className="space-y-3">
        {earnings.map((e) => {
          const sig = SIGNAL[e.signal];
          return (
            <button
              key={`${e.code}-${e.filingDate}`}
              onClick={() => onSelect(e.code)}
              className="w-full text-left bg-bg border border-border rounded-xl p-4 hover:border-accent/50 hover:shadow-sm transition-all"
            >
              {/* Top row */}
              <div className="flex items-center gap-2 mb-2">
                <div className={`w-2.5 h-2.5 rounded-full ${sig.dot}`} />
                <span className="font-mono text-xs text-text-muted">{e.code}</span>
                <span className="text-sm font-semibold">{e.name}</span>
                <span className="ml-auto text-xs text-text-muted">{e.filingDate}</span>
              </div>

              {/* Metrics row */}
              {e.metrics.length > 0 && (
                <div className="flex gap-6 mb-2">
                  {e.metrics.map((m) => (
                    <div key={m.name} className="min-w-0">
                      <div className="text-[10px] text-text-muted">{m.name}</div>
                      <div className="text-sm font-bold font-mono">{m.value}</div>
                      <div className={`text-xs font-mono font-semibold ${changeColor(m.change)}`}>
                        {m.change}
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {/* Summary */}
              {e.summary && (
                <p className="text-xs text-text-secondary leading-relaxed line-clamp-2">
                  {e.summary}
                </p>
              )}
            </button>
          );
        })}
      </div>
    </main>
  );
}

// ---------------------------------------------------------------------------
// Stock Page — Report + Chat side by side
// ---------------------------------------------------------------------------
function StockPage({
  report, chatMessages, chatInput, setChatInput, sendChat, streaming, chatEndRef, onBack,
}: {
  report: ReportData;
  chatMessages: ChatMessage[];
  chatInput: string;
  setChatInput: (v: string) => void;
  sendChat: () => void;
  streaming: boolean;
  chatEndRef: React.RefObject<HTMLDivElement | null>;
  onBack: () => void;
}) {
  const rd = report.report;
  const sig = SIGNAL[(rd.signal as keyof typeof SIGNAL) || "neutral"];

  return (
    <main className="flex flex-col lg:flex-row" style={{ height: "calc(100vh - 48px - 40px)" }}>
      {/* Left — Report */}
      <div className="flex-1 overflow-y-auto p-4 lg:p-6 border-r border-border-light">
        {/* Breadcrumb */}
        <button onClick={onBack} className="text-xs text-accent hover:underline mb-4">
          ← 決算速報フィードに戻る
        </button>

        {/* Header */}
        <div className="mb-4">
          <div className="flex items-center gap-2 mb-1">
            <div className={`w-3 h-3 rounded-full ${sig.dot}`} />
            <span className="font-mono text-sm text-text-muted">{report.code}</span>
            <span className="text-lg font-bold">{report.name}</span>
            <span className="text-xs text-text-muted">{report.sector}</span>
          </div>
          {rd.title && <p className="text-xs text-text-secondary">{rd.title}</p>}
        </div>

        {/* Metrics */}
        {rd.metrics && rd.metrics.length > 0 && (
          <div className="flex gap-6 mb-4 pb-4 border-b border-border-light">
            {rd.metrics.map((m) => (
              <div key={m.name}>
                <div className="text-[10px] text-text-muted uppercase tracking-wider">{m.name}</div>
                <div className="text-lg font-bold font-mono">{m.value}</div>
                <div className={`text-sm font-mono font-semibold ${changeColor(m.change)}`}>{m.change}</div>
              </div>
            ))}
          </div>
        )}

        {/* Summary */}
        {rd.summary && (
          <div className="bg-surface rounded-lg p-4 mb-4 border border-border-light">
            <div className="text-[10px] text-accent font-bold uppercase tracking-wider mb-1">AI分析サマリー</div>
            <p className="text-sm text-text-secondary leading-relaxed">{rd.summary}</p>
          </div>
        )}

        {/* P&L Table */}
        {rd.plTable && rd.plTable.length > 0 && (
          <div className="mb-4">
            <div className="text-[10px] text-text-muted font-bold uppercase tracking-wider mb-2">損益計算書</div>
            <table className="w-full text-sm">
              <thead>
                <tr className="text-[10px] text-text-muted border-b border-border">
                  <th className="text-left py-2">項目</th>
                  <th className="text-right py-2">前年同期</th>
                  <th className="text-right py-2">当期</th>
                  <th className="text-right py-2">変化率</th>
                </tr>
              </thead>
              <tbody>
                {rd.plTable.map((row, i) => (
                  <tr key={i} className={`border-b border-border-light ${row.highlight ? "bg-surface font-semibold" : ""}`}>
                    <td className="py-2 text-xs">{row.item}</td>
                    <td className="py-2 text-right font-mono text-xs text-text-muted">{row.prev}</td>
                    <td className="py-2 text-right font-mono text-xs">{row.curr}</td>
                    <td className={`py-2 text-right font-mono text-xs font-semibold ${changeColor(row.change)}`}>{row.change}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Balance Sheet */}
        {rd.balanceSheet && rd.balanceSheet.items.length > 0 && (
          <div className="mb-4">
            <div className="text-[10px] text-text-muted font-bold uppercase tracking-wider mb-2">財政状態</div>
            <table className="w-full text-sm">
              <thead>
                <tr className="text-[10px] text-text-muted border-b border-border">
                  <th className="text-left py-2">項目</th>
                  <th className="text-right py-2">前期末</th>
                  <th className="text-right py-2">当期末</th>
                  <th className="text-right py-2">変化</th>
                </tr>
              </thead>
              <tbody>
                {rd.balanceSheet.items.map((row, i) => (
                  <tr key={i} className="border-b border-border-light">
                    <td className="py-2 text-xs">{row.item}</td>
                    <td className="py-2 text-right font-mono text-xs text-text-muted">{row.prev}</td>
                    <td className="py-2 text-right font-mono text-xs">{row.curr}</td>
                    <td className={`py-2 text-right font-mono text-xs font-semibold ${changeColor(row.change)}`}>{row.change}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Right — Chat */}
      <div className="w-full lg:w-96 flex flex-col bg-surface border-t lg:border-t-0">
        <div className="px-4 py-3 border-b border-border">
          <span className="text-xs font-bold text-text-primary">💬 AIアナリストに質問</span>
          <p className="text-[10px] text-text-muted mt-0.5">{report.name}の財務データを基に回答します</p>
        </div>

        {/* Messages */}
        <div className="flex-1 overflow-y-auto px-4 py-3 space-y-3">
          {chatMessages.length === 0 && (
            <div className="text-center py-8">
              <p className="text-xs text-text-muted mb-3">質問の例:</p>
              <div className="space-y-2">
                {[
                  "自己資本比率の推移はどうですか？",
                  "リスク要因を詳しく教えて",
                  "前年同期比で一番変わった点は？",
                ].map((q) => (
                  <button
                    key={q}
                    onClick={() => { setChatInput(q); }}
                    className="block w-full text-left text-xs text-accent bg-accent-light px-3 py-2 rounded-lg hover:bg-accent/10"
                  >
                    {q}
                  </button>
                ))}
              </div>
            </div>
          )}

          {chatMessages.map((msg, i) => (
            <div key={i} className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}>
              <div
                className={`max-w-[85%] px-3 py-2 rounded-xl text-sm leading-relaxed ${
                  msg.role === "user"
                    ? "bg-accent text-white rounded-br-sm"
                    : "bg-bg border border-border rounded-bl-sm"
                }`}
              >
                {msg.role === "assistant" ? (
                  <div className="prose-sm" dangerouslySetInnerHTML={{ __html: renderMarkdown(msg.content || (streaming ? "..." : "")) }} />
                ) : (
                  <p className="whitespace-pre-wrap">{msg.content}</p>
                )}
              </div>
            </div>
          ))}
          <div ref={chatEndRef} />
        </div>

        {/* Input */}
        <div className="px-4 py-3 border-t border-border">
          <div className="flex gap-2">
            <input
              type="text"
              value={chatInput}
              onChange={(e) => setChatInput(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && !e.shiftKey && sendChat()}
              placeholder="質問を入力..."
              disabled={streaming}
              className="flex-1 px-3 py-2 text-sm bg-bg border border-border rounded-lg focus:outline-none focus:border-accent disabled:opacity-50"
            />
            <button
              onClick={sendChat}
              disabled={streaming || !chatInput.trim()}
              className="px-4 py-2 bg-accent text-white text-sm font-medium rounded-lg hover:bg-accent/90 disabled:opacity-50"
            >
              送信
            </button>
          </div>
        </div>
      </div>
    </main>
  );
}
