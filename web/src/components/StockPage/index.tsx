import { useState, useEffect, useCallback } from "react";
import type { ReportData, ChatMessage, IRDisclosure } from "../../types";
import { API, SIGNAL, createSSEParser } from "../../utils";
import CandlestickChart from "../CandlestickChart";
import CompanyNews from "../CompanyNews";
import CompanyOverview from "../company/CompanyOverview";
import MessageList from "../chat/MessageList";
import MessageInput from "../chat/MessageInput";

const STOCK_TABS = [
  { key: "overview", label: "企業" },
  { key: "price", label: "株価" },
  { key: "disclosure", label: "適時開示" },
  { key: "news", label: "ニュース" },
  { key: "ai", label: "AI分析" },
] as const;

type StockTabKey = typeof STOCK_TABS[number]["key"];

export default function StockPage({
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
  const [stockTab, setStockTab] = useState<StockTabKey>("overview");
  const [disclosures, setDisclosures] = useState<IRDisclosure[]>([]);
  const [disclosuresLoaded, setDisclosuresLoaded] = useState(false);
  const rd = report.report;
  const sig = SIGNAL[(rd.signal as keyof typeof SIGNAL) || "neutral"];

  // Fetch company disclosures when tab is activated
  useEffect(() => {
    if (stockTab === "disclosure" && !disclosuresLoaded) {
      setDisclosuresLoaded(true);
      fetch(`${API}/api/disclosures?code=${report.code}&limit=20`)
        .then(r => r.json())
        .then(d => setDisclosures(Array.isArray(d) ? d : []))
        .catch(() => {});
    }
  }, [stockTab, report.code, disclosuresLoaded]);

  const generateFullReport = useCallback(async () => {
    if (streaming) return;
    const userMsg: ChatMessage = { role: "user", content: "総合レポートを生成（決算データ+株価+最新ニュース）" };
    setChatMessages(prev => [...prev, userMsg]);
    setStreaming(true);

    try {
      const res = await fetch(`${API}/api/report/${report.code}/full`, { method: "POST" });
      if (!res.ok) {
        setChatMessages(prev => [...prev, { role: "assistant", content: "レポート生成に失敗しました。" }]);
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
            setChatMessages(prev => [...prev.slice(0, -1), { role: "assistant", content: text }]);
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
  }, [streaming, report.code, setChatMessages, setStreaming]);

  const latestPrice = report.prices?.length ? report.prices[report.prices.length - 1] : null;

  return (
    <div>
      {/* Stock header */}
      <div className="px-4 py-3 bg-white border-b border-border">
        <button onClick={onBack} className="text-[11px] text-accent hover:underline mb-2">← 一覧に戻る</button>
        <div className="flex items-center gap-3">
          <div>
            <div className="flex items-baseline gap-2">
              <span className="font-mono text-[13px] text-text-muted">{report.code}</span>
              <h1 ref={companyHeaderRef} tabIndex={-1} className="text-[18px] font-bold outline-none">{report.name}</h1>
              <span className="text-[11px] text-text-muted">{report.sector}</span>
            </div>
            {latestPrice && (
              <div className="flex items-baseline gap-2 mt-1">
                <span className="text-[22px] font-bold font-mono">¥{latestPrice.close.toLocaleString()}</span>
                {report.stockReaction && (
                  <span className={`text-[14px] font-mono font-medium ${report.stockReaction.dayPositive ? "text-positive" : "text-negative"}`}>
                    {report.stockReaction.dayChange}
                  </span>
                )}
              </div>
            )}
          </div>
          <div className="ml-auto flex items-center gap-2">
            <span className={`text-[10px] font-medium ${sig.labelClass}`}>{sig.label}</span>
            <button onClick={onToggleWatch} className="text-[12px] px-3 py-1 border border-border hover:bg-surface-hover">
              {isWatched ? "★ ウォッチ中" : "☆ ウォッチ追加"}
            </button>
          </div>
        </div>
      </div>

      {/* Tab navigation */}
      <div className="bg-[#FAFAF8] border-b border-border flex px-4 text-[12px] overflow-x-auto scrollbar-hide">
        {STOCK_TABS.map(tab => (
          <button
            key={tab.key}
            onClick={() => setStockTab(tab.key)}
            className={`px-3 py-2 border-b-2 whitespace-nowrap ${
              stockTab === tab.key
                ? "border-[#1A1A1A] text-text-primary font-semibold"
                : "border-transparent text-text-muted hover:text-text-secondary font-medium"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* Tab content */}
      <div className="max-w-4xl mx-auto px-4 py-4">

        {/* ── 企業 (unified: 概要 + 業績 + 財務) ── */}
        {stockTab === "overview" && (
          <CompanyOverview report={report} onOpenAI={() => setStockTab("ai")} />
        )}

        {/* ── 株価 ── */}
        {stockTab === "price" && (
          <div>
            {report.prices && report.prices.length > 5 && (
              <CandlestickChart prices={report.prices} height={300} showVolume={true} />
            )}
            {report.stockReaction && (
              <div className="mt-4 flex gap-4">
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
            )}
          </div>
        )}


        {/* ── 適時開示 ── */}
        {stockTab === "disclosure" && (
          <div>
            <div className="section-rule">
              <span className="text-[11px] font-semibold">適時開示 — {report.name}</span>
            </div>
            {!disclosuresLoaded ? (
              <p className="text-[13px] text-text-muted py-8 text-center">読み込み中...</p>
            ) : disclosures.length === 0 ? (
              <p className="text-[13px] text-text-muted py-8 text-center">開示情報はありません</p>
            ) : (
              <div>
                {disclosures.map(d => (
                  <div key={d.id} className="py-2 border-b border-border-light">
                    <div className="flex items-center gap-1.5 mb-0.5">
                      <span className="text-[10px] text-text-muted font-mono">{d.date}</span>
                      <span className="text-[9px] text-accent bg-accent-light px-1 py-0.5 font-medium">{d.typeLabel}</span>
                      {d.subtypeLabel && (
                        <span className={`text-[9px] px-1 py-0.5 font-semibold ${
                          d.direction === "positive" ? "bg-red-50 text-positive" :
                          d.direction === "negative" ? "bg-blue-50 text-negative" :
                          "bg-gray-50 text-text-secondary"
                        }`}>
                          {d.subtypeLabel}
                        </span>
                      )}
                    </div>
                    <p className="text-[11px] text-text-secondary leading-snug">{d.title}</p>
                    {d.pdfUrl && (
                      <a href={d.pdfUrl} target="_blank" rel="noopener" className="text-[10px] text-accent hover:underline">PDF</a>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* ── ニュース ── */}
        {stockTab === "news" && <CompanyNews code={report.code} />}

        {/* ── AI分析 ── */}
        {stockTab === "ai" && (
          <div className="flex flex-col" style={{ height: "calc(100vh - 220px)" }}>
            <div className="py-2 border-b border-border-light flex items-baseline justify-between">
              <div>
                <span className="text-xs font-semibold">AIアナリストに質問</span>
                <p className="text-[10px] text-text-muted mt-0.5">
                  {report.name}の決算・開示・ニュース・株価を横断して回答します
                </p>
              </div>
              <span className="text-[9px] font-mono uppercase tracking-wider text-text-muted">
                tool-use enabled
              </span>
            </div>

            <div className="flex-1 overflow-y-auto py-2" role="log" aria-live="polite">
              {chatMessages.length === 0 && (
                <div className="py-6">
                  <p className="text-xs text-text-secondary mb-2">
                    {report.name}について、業績・ニュース・開示・同業比較まで何でも聞いてください。
                  </p>
                  <p className="text-[10px] text-text-muted mb-3">質問の例:</p>
                  <div className="space-y-1.5">
                    {[
                      "直近1週間のニュースをまとめてください",
                      "最新の業績予想修正・自社株買いは？",
                      "同業他社と比べて収益性はどうですか？",
                    ].map(q => (
                      <button
                        key={q}
                        onClick={() => sendChat(q)}
                        className="w-full text-left text-[11px] text-accent bg-accent-light px-3 py-2 hover:bg-[#DDE8F4]"
                      >
                        {q}
                      </button>
                    ))}
                    <button
                      onClick={generateFullReport}
                      className="w-full text-left text-[11px] text-white bg-accent px-3 py-2.5 hover:bg-accent/90 font-medium"
                    >
                      総合レポートを生成（決算+株価+ニュース）
                    </button>
                  </div>
                </div>
              )}

              {chatMessages.length > 0 && (
                <MessageList messages={chatMessages} streaming={streaming} />
              )}
              <div ref={chatEndRef} />
            </div>

            <MessageInput
              value={chatInput}
              onChange={setChatInput}
              onSend={() => sendChat()}
              disabled={streaming}
            />
          </div>
        )}
      </div>
    </div>
  );
}
