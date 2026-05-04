import { useState } from "react";

type Pair = {
  id: string;
  tool: string;
  args?: Record<string, unknown>;
  result?: { summary: string; row_count?: number; ms?: number };
};

const TOOL_LABELS: Record<string, { icon: string; label: string }> = {
  fetch_news: { icon: "🔍", label: "ニュース検索" },
  fetch_disclosures: { icon: "📄", label: "適時開示検索" },
  fetch_peer_comparison: { icon: "⚖", label: "同業比較" },
  fetch_earnings_calendar: { icon: "📅", label: "決算予定" },
  fetch_stock_price_history: { icon: "📈", label: "株価履歴" },
  fetch_financial_history: { icon: "💹", label: "財務履歴" },
  fetch_edinet_filing: { icon: "📘", label: "有報" },
};

/**
 * Inline chip shown mid-stream while a tool is being called, then collapses
 * to a clickable accordion on completion. Pending state pulses; settled state
 * shows elapsed ms + row count.
 */
export default function ToolCallIndicator({ pair }: { pair: Pair }) {
  const [open, setOpen] = useState(false);
  const meta = TOOL_LABELS[pair.tool] || { icon: "🛠", label: pair.tool };
  const done = !!pair.result;

  const ms = pair.result?.ms;
  const rows = pair.result?.row_count;

  return (
    <div className="my-1.5">
      <button
        type="button"
        onClick={() => setOpen(o => !o)}
        disabled={!done}
        className={
          "inline-flex items-center gap-1.5 h-6 px-2 text-[10px] font-mono border border-border bg-white " +
          (done ? "hover:bg-bg cursor-pointer" : "cursor-default")
        }
        aria-expanded={open}
      >
        {!done && (
          <span className="relative flex h-1.5 w-1.5">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-accent opacity-60" />
            <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-accent" />
          </span>
        )}
        <span aria-hidden>{meta.icon}</span>
        <span className="tracking-tight text-text-secondary">{meta.label}</span>
        {done && (
          <span className="text-text-muted">
            {typeof ms === "number" && ms > 0 ? ` • ${(ms / 1000).toFixed(1)}s` : ""}
            {typeof rows === "number" && rows > 0 ? ` • ${rows}件` : ""}
          </span>
        )}
      </button>

      {open && pair.result && (
        <div className="ml-2 mt-1 border-l border-border-light pl-2 py-1 text-[11px] text-text-secondary leading-relaxed font-mono whitespace-pre-wrap">
          {pair.result.summary || "(no summary)"}
        </div>
      )}
    </div>
  );
}
