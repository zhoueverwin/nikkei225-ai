import { useState } from "react";
import type { ChatCitation } from "../../types";

/**
 * Superscript pill rendered inline in the assistant message. Hovering shows
 * the source title + date; clicking opens the source URL (PDF or article) in
 * a new tab.
 */
export default function CitationChip({ cite }: { cite: ChatCitation }) {
  const [hover, setHover] = useState(false);
  const href = cite.pdf_url || cite.url;

  const onClick = (e: React.MouseEvent) => {
    if (!href) { e.preventDefault(); return; }
  };

  return (
    <span
      className="relative inline-flex align-super"
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
    >
      <a
        href={href || "#"}
        onClick={onClick}
        target={href ? "_blank" : undefined}
        rel="noopener"
        className={
          "inline-flex h-4 min-w-[16px] justify-center items-center px-1 text-[10px] font-mono " +
          "bg-[#F5F5F3] hover:bg-accent-light border border-border text-text-secondary " +
          "transition-colors"
        }
        aria-label={`出典 ${cite.id}: ${cite.title}`}
      >
        {cite.id}
      </a>
      {hover && (
        <span
          role="tooltip"
          className={
            "absolute bottom-full left-0 mb-1 w-64 max-w-[280px] px-2 py-1.5 " +
            "bg-white border border-border shadow-[0_4px_16px_rgba(0,0,0,0.08)] " +
            "text-[11px] text-text-primary leading-snug z-10"
          }
        >
          <div className="flex items-center gap-1 mb-0.5 text-[9px] font-mono uppercase tracking-wider text-text-muted">
            <span>{cite.source_type}</span>
            {cite.date && <span>• {cite.date.slice(0, 10)}</span>}
          </div>
          <div className="line-clamp-3">{cite.title}</div>
        </span>
      )}
    </span>
  );
}
