import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { ChatMessage } from "../../types";
import { collectCitations, collectWidgets } from "../../utils";
import CitationChip from "./CitationChip";
import CitationFootnotes from "./CitationFootnotes";
import InlineWidget from "./InlineWidget";
import ThinkingPanel from "./ThinkingPanel";

/**
 * Render the entire conversation. Each assistant message is a stack of
 * ordered blocks: status → tool chips (with inline results) → widgets → prose
 * with in-text citation chips → citation footnotes. We order deterministically
 * instead of interleaving, because the web UI benefits from visual groupings
 * (chips together, prose together) over strict temporal order.
 */
export default function MessageList({
  messages,
  streaming,
}: {
  messages: ChatMessage[];
  streaming: boolean;
}) {
  return (
    <div className="space-y-2">
      {messages.map((m, i) => (
        <MessageBubble
          key={m.id || i}
          message={m}
          isLastAssistant={
            streaming &&
            m.role === "assistant" &&
            i === messages.length - 1
          }
        />
      ))}
    </div>
  );
}

function MessageBubble({
  message,
  isLastAssistant,
}: {
  message: ChatMessage;
  isLastAssistant: boolean;
}) {
  if (message.role === "user") {
    return (
      <div className="flex justify-end my-2">
        <div className={
          "bg-[#F5F5F3] px-3 py-2 text-[13px] max-w-[85%] " +
          (message.outOfContext ? "opacity-50" : "")
        }>
          <p className="whitespace-pre-wrap">{message.content}</p>
        </div>
      </div>
    );
  }

  const blocks = message.blocks || [];
  const widgets = collectWidgets(blocks);
  const cites = collectCitations(blocks);
  const errorBlock = blocks.find(b => b.type === "error") as { text: string } | undefined;
  // Anything that belongs in the rolling process panel (tool traffic, citations,
  // status updates). The panel itself decides when it has enough to render.
  const hasProcessTraffic = blocks.some(
    b => b.type === "tool_call" || b.type === "tool_result"
      || b.type === "citation" || b.type === "status"
  );

  const prose = message.content || "";
  const hasAnyContent = prose || hasProcessTraffic || widgets.length > 0 || errorBlock;

  return (
    <div
      className={
        "border-l-2 border-[#1A1A1A] pl-3 py-1 my-2 " +
        (message.outOfContext ? "opacity-50" : "")
      }
      title={message.outOfContext ? "AIはこのメッセージを参照できません" : undefined}
    >
      {(hasProcessTraffic || isLastAssistant) && (
        <ThinkingPanel blocks={blocks} isActive={isLastAssistant} />
      )}

      {errorBlock && (
        <div className="my-2 px-2 py-1.5 bg-[#FDEAEA] border border-[#CC2222] text-[11px] text-[#CC2222] font-mono">
          ⚠ {errorBlock.text}
        </div>
      )}

      {prose && (
        <div className="prose-sm relative">
          <ReactMarkdown
            remarkPlugins={[remarkGfm]}
            components={{
              table: ({ children }) => <table className="table-shikiho w-full my-2">{children}</table>,
              td: ({ children }) => <td>{children}</td>,
              th: ({ children }) => <th>{children}</th>,
              strong: ({ children }) => <strong className="font-semibold text-text-primary">{children}</strong>,
              h3: ({ children }) => <h3 className="font-semibold text-text-primary mt-2 mb-1 text-xs">{children}</h3>,
              p: ({ children }) => <p>{renderWithCitations(children, cites)}</p>,
              li: ({ children }) => <li>{renderWithCitations(children, cites)}</li>,
            }}
          >
            {prose}
          </ReactMarkdown>
        </div>
      )}

      {widgets.length > 0 && (
        <div>
          {widgets.map((w, i) => (
            <InlineWidget key={i} kind={w.kind} data={w.data} />
          ))}
        </div>
      )}

      {!hasAnyContent && isLastAssistant && <TypingIndicator />}

      <CitationFootnotes cites={cites} />
    </div>
  );
}

function TypingIndicator() {
  return (
    <div className="flex gap-1 py-1">
      <span className="w-1.5 h-1.5 bg-text-muted rounded-full animate-bounce" style={{ animationDelay: "0ms" }} />
      <span className="w-1.5 h-1.5 bg-text-muted rounded-full animate-bounce" style={{ animationDelay: "150ms" }} />
      <span className="w-1.5 h-1.5 bg-text-muted rounded-full animate-bounce" style={{ animationDelay: "300ms" }} />
    </div>
  );
}

/**
 * Replace inline citation markers like `[¹]`, `[1]`, `[1][2]`, or `[¹²]` in a
 * markdown node's children with <CitationChip> components. Only processes
 * string children; nested AST elements are passed through unchanged.
 */
function renderWithCitations(
  children: React.ReactNode,
  cites: ReturnType<typeof collectCitations>,
) {
  if (!cites.length) return children;
  const citeMap = new Map(cites.map(c => [c.id, c]));
  const arr = Array.isArray(children) ? children : [children];
  const out: React.ReactNode[] = [];
  arr.forEach((node, idx) => {
    if (typeof node === "string") {
      out.push(...splitStringWithCitations(node, citeMap, idx));
    } else {
      out.push(node);
    }
  });
  return out;
}

/** Map superscript digits to ASCII for parsing `[¹²]`. */
const SUP_MAP: Record<string, string> = {
  "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4",
  "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
};

function splitStringWithCitations(
  s: string,
  citeMap: Map<number, ReturnType<typeof collectCitations>[number]>,
  keyBase: number,
): React.ReactNode[] {
  const out: React.ReactNode[] = [];
  // Matches [1], [12], [¹], [¹²], [¹][²], etc. — any bracketed digits (ASCII or sup).
  const re = /\[((?:[0-9¹²³⁴⁵⁶⁷⁸⁹⁰]+))\]/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let chipIdx = 0;
  while ((m = re.exec(s)) !== null) {
    if (m.index > last) out.push(s.slice(last, m.index));
    const raw = m[1];
    const ascii = [...raw].map(ch => SUP_MAP[ch] ?? ch).join("");
    const idNum = parseInt(ascii, 10);
    const cite = citeMap.get(idNum);
    if (cite) {
      out.push(<CitationChip key={`${keyBase}-${chipIdx++}`} cite={cite} />);
    } else {
      out.push(m[0]);
    }
    last = m.index + m[0].length;
  }
  if (last < s.length) out.push(s.slice(last));
  return out;
}
