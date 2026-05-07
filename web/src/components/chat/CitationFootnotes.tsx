import type { ChatCitation } from "../../types";
import Collapsible from "./Collapsible";

/**
 * Numbered source list — collapsed by default. Inline [N] chips in the
 * prose remain clickable; this panel is the catalogue of all sources.
 */
export default function CitationFootnotes({ cites }: { cites: ChatCitation[] }) {
  if (!cites.length) return null;
  const unique = dedupeById(cites);
  return (
    <Collapsible
      containerClass="mt-2 border-t border-border-light pt-1"
      buttonClass="px-1.5 py-1 -mx-1.5 text-[10px] font-mono text-text-muted hover:text-text-primary hover:bg-[#FAFAF8] rounded transition-colors"
      bodyClass="mt-1.5"
      header={
        <>
          <span className="uppercase tracking-wider">出典</span>
          <span>({unique.length})</span>
        </>
      }
    >
      <ol className="space-y-0.5 text-[11px]">
        {unique.map((c) => {
          const href = c.pdf_url || c.url;
          return (
            <li key={c.id} className="flex gap-1.5">
              <span className="font-mono text-text-muted w-5 flex-shrink-0 text-right">
                [{c.id}]
              </span>
              <span className="flex-1 leading-snug">
                <span className="text-[9px] font-mono uppercase text-text-muted mr-1">
                  {c.source_type}
                </span>
                {c.date && (
                  <span className="text-text-muted mr-1">
                    {c.date.slice(0, 10)}
                  </span>
                )}
                {href ? (
                  <a
                    href={href}
                    target="_blank"
                    rel="noopener"
                    className="text-accent hover:underline"
                  >
                    {c.title || href}
                  </a>
                ) : (
                  <span className="text-text-secondary">{c.title}</span>
                )}
              </span>
            </li>
          );
        })}
      </ol>
    </Collapsible>
  );
}

function dedupeById(cites: ChatCitation[]): ChatCitation[] {
  const seen = new Set<number>();
  const out: ChatCitation[] = [];
  for (const c of cites) {
    if (seen.has(c.id)) continue;
    seen.add(c.id);
    out.push(c);
  }
  return out.sort((a, b) => a.id - b.id);
}
