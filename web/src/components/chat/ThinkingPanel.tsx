import { useEffect, useRef, useState } from "react";
import type { ChatBlock } from "../../types";

/**
 * A rolling "思考プロセス" panel for an assistant message.
 *
 * While the assistant is mid-stream (isActive=true), it auto-expands and
 * scrolls to the latest event. Once streaming completes, it collapses to a
 * single-line summary. User can click to toggle at any time.
 *
 * Keeps the main chat flow clean: the final prose + inline citation chips
 * stay visible; the intermediate tool traffic + citation registrations live
 * here, out of the way but inspectable.
 */

const TOOL_LABELS: Record<string, { icon: string; label: string }> = {
  fetch_news: { icon: "🔍", label: "ニュース" },
  fetch_disclosures: { icon: "📄", label: "適時開示" },
  fetch_peer_comparison: { icon: "⚖", label: "同業比較" },
  fetch_earnings_calendar: { icon: "📅", label: "決算予定" },
  fetch_stock_price_history: { icon: "📈", label: "株価履歴" },
  fetch_financial_history: { icon: "💹", label: "財務履歴" },
  fetch_edinet_filing: { icon: "📘", label: "有報" },
};

type Timeline = Array<
  | { kind: "status"; text: string }
  | { kind: "tool"; id: string; tool: string; args?: Record<string, unknown>; result?: { summary: string; row_count?: number; ms?: number } }
  | { kind: "citation"; id: number; title: string; source_type: string }
  | { kind: "error"; text: string }
>;

function blocksToTimeline(blocks: ChatBlock[]): Timeline {
  const events: Timeline = [];
  const toolIdx: Record<string, number> = {};
  for (const b of blocks) {
    switch (b.type) {
      case "status":
        // Replace previous status (only latest matters visually).
        {
          const last = events[events.length - 1];
          if (last?.kind === "status") events[events.length - 1] = { kind: "status", text: b.text };
          else events.push({ kind: "status", text: b.text });
        }
        break;
      case "tool_call":
        toolIdx[b.id] = events.length;
        events.push({ kind: "tool", id: b.id, tool: b.tool, args: b.args });
        break;
      case "tool_result": {
        const idx = toolIdx[b.id];
        if (idx != null) {
          const ev = events[idx];
          if (ev.kind === "tool") {
            events[idx] = {
              ...ev,
              result: { summary: b.summary, row_count: b.row_count, ms: b.ms },
            };
          }
        }
        break;
      }
      case "citation":
        events.push({
          kind: "citation",
          id: b.id,
          title: b.title,
          source_type: b.source_type,
        });
        break;
      case "error":
        events.push({ kind: "error", text: b.text });
        break;
    }
  }
  return events;
}

export default function ThinkingPanel({
  blocks,
  isActive,
}: {
  blocks: ChatBlock[];
  isActive: boolean;
}) {
  const events = blocksToTimeline(blocks);
  const toolCount = events.filter(e => e.kind === "tool").length;
  const citationCount = events.filter(e => e.kind === "citation").length;
  const currentStatus = (() => {
    for (let i = events.length - 1; i >= 0; i--) if (events[i].kind === "status") return (events[i] as { text: string }).text;
    return null;
  })();

  // Auto-expanded while streaming; the user can override either way thereafter.
  const [userOverride, setUserOverride] = useState<boolean | null>(null);
  const expanded = userOverride ?? isActive;

  const logRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (expanded && logRef.current) {
      logRef.current.scrollTop = logRef.current.scrollHeight;
    }
  }, [events.length, expanded]);

  if (!events.length && !isActive) return null;

  return (
    <div className="my-2 border border-border bg-[#FAFAF8]">
      <button
        type="button"
        onClick={() => setUserOverride(!expanded)}
        className="w-full flex items-center justify-between px-2 py-1.5 text-[10px] font-mono text-text-muted hover:bg-bg transition-colors"
        aria-expanded={expanded}
      >
        <div className="flex items-center gap-2">
          {isActive ? (
            <span className="relative flex h-1.5 w-1.5">
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-accent opacity-60" />
              <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-accent" />
            </span>
          ) : (
            <span className="text-text-muted">🧠</span>
          )}
          <span className="uppercase tracking-wider">
            {isActive && currentStatus ? currentStatus : "思考プロセス"}
          </span>
          {!isActive && toolCount + citationCount > 0 && (
            <span className="text-text-secondary">
              · {toolCount}ツール · {citationCount}出典
            </span>
          )}
        </div>
        <span className="text-text-muted">{expanded ? "▾" : "▸"}</span>
      </button>

      {expanded && (
        <div
          ref={logRef}
          className="max-h-56 overflow-y-auto border-t border-border-light px-2 py-1.5 space-y-1 text-[10px] font-mono"
        >
          {events.length === 0 && (
            <div className="text-text-muted italic">待機中…</div>
          )}
          {events.map((ev, i) => <TimelineRow key={i} ev={ev} />)}
        </div>
      )}
    </div>
  );
}

function TimelineRow({ ev }: { ev: Timeline[number] }) {
  if (ev.kind === "status") {
    return <div className="text-text-muted">• {ev.text}</div>;
  }
  if (ev.kind === "error") {
    return <div className="text-[#CC2222]">⚠ {ev.text}</div>;
  }
  if (ev.kind === "citation") {
    return (
      <div className="text-text-secondary flex gap-1.5">
        <span className="text-text-muted">[{ev.id}]</span>
        <span className="uppercase text-[9px] text-text-muted">{ev.source_type}</span>
        <span className="truncate">{ev.title}</span>
      </div>
    );
  }
  // Tool call (pending or resolved)
  const meta = TOOL_LABELS[ev.tool] || { icon: "🛠", label: ev.tool };
  const done = !!ev.result;
  const ms = ev.result?.ms;
  const rows = ev.result?.row_count;
  const argStr = ev.args && Object.keys(ev.args).length
    ? " " + Object.entries(ev.args).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(" ")
    : "";
  return (
    <div className="leading-snug">
      <div className="flex items-baseline gap-1.5">
        {!done ? (
          <span className="relative flex h-1.5 w-1.5 self-center">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-accent opacity-60" />
            <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-accent" />
          </span>
        ) : (
          <span>{meta.icon}</span>
        )}
        <span className="text-text-primary">{meta.label}</span>
        <span className="text-text-muted">{argStr}</span>
        {done && (
          <span className="text-text-muted ml-auto flex-shrink-0">
            {typeof ms === "number" && ms > 0 ? `${(ms / 1000).toFixed(2)}s` : ""}
            {typeof rows === "number" && rows > 0 ? ` · ${rows}件` : ""}
          </span>
        )}
      </div>
      {done && ev.result?.summary && (
        <div className="ml-4 text-text-secondary whitespace-pre-wrap opacity-80 line-clamp-2">
          {ev.result.summary}
        </div>
      )}
    </div>
  );
}
