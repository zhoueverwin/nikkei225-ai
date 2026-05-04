import type { ChatBlock, ChatMessage } from "./types";

export const API = "";

// --- API client -----------------------------------------------------------
// Global hooks set by AuthContext on mount.
type AuthHooks = {
  onUnauthorized: () => void;
  onPaymentRequired: (detail: unknown) => void;
  onQuotaExceeded: (detail: unknown) => void;
};
let _authHooks: AuthHooks | null = null;
export function setApiAuthHooks(h: AuthHooks) { _authHooks = h; }

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, detail: unknown, message?: string) {
    super(message || `API ${status}`);
    this.status = status;
    this.detail = detail;
  }
}

export async function apiClient<T = unknown>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers || {});
  headers.set("X-Requested-With", "fetch");
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(`${API}${path}`, {
    ...init,
    headers,
    credentials: "include",
  });
  let body: unknown = null;
  const text = await res.text();
  if (text) {
    try { body = JSON.parse(text); } catch { body = text; }
  }
  if (!res.ok) {
    const detail = (body && typeof body === "object" && "detail" in body)
      ? (body as { detail: unknown }).detail
      : body;
    if (res.status === 401) _authHooks?.onUnauthorized();
    else if (res.status === 402) _authHooks?.onPaymentRequired(detail);
    else if (res.status === 429) _authHooks?.onQuotaExceeded(detail);
    throw new ApiError(res.status, detail);
  }
  return body as T;
}

export const SIGNAL: Record<string, { dot: string; label: string; labelClass: string }> = {
  very_positive: { dot: "bg-positive", label: "強気", labelClass: "text-positive" },
  positive: { dot: "bg-positive/60", label: "やや強気", labelClass: "text-positive" },
  neutral: { dot: "bg-neutral", label: "中立", labelClass: "text-neutral" },
  negative: { dot: "bg-negative/60", label: "やや弱気", labelClass: "text-negative" },
  very_negative: { dot: "bg-negative", label: "弱気", labelClass: "text-negative" },
  not_reported: { dot: "bg-border", label: "未発表", labelClass: "text-text-muted" },
};

export const HEATMAP_COLORS: Record<string, string> = {
  very_positive: "bg-[#CC2222] text-white",
  positive:      "bg-[#FDEAEA] text-[#CC2222]",
  neutral:       "bg-[#F5F5F3] text-[#777777]",
  negative:      "bg-[#E8EEF8] text-[#1A55C8]",
  very_negative: "bg-[#1A55C8] text-white",
  not_reported:  "bg-[#EEEEEA] text-[#8A8A8A]",
};

export const TYPE_LABEL: Record<string, string> = {
  company: "個別銘柄",
  industry: "業界研究",
  macro: "マクロ・テーマ",
  theme: "投資テーマ",
};

export function changeColor(change: string) {
  if (change?.startsWith("+")) return "text-positive";
  if (change?.startsWith("-")) return "text-negative";
  return "text-text-secondary";
}

export function formatOku(value: string): string {
  const num = parseFloat(value.replace(/,/g, "").replace(/[^0-9.-]/g, ""));
  if (isNaN(num)) return value;
  if (Math.abs(num) >= 1000000) return `${(num / 1000000).toFixed(2)}兆円`;
  if (Math.abs(num) >= 100) return `${Math.round(num / 100).toLocaleString()}億円`;
  return value;
}

export function isRecent(filingDate: string): boolean {
  const filed = new Date(filingDate).getTime();
  return Date.now() - filed < 2 * 60 * 60 * 1000;
}

export function createSSEParser(onEvent: (data: string) => void, onDone: () => void) {
  let buffer = "";
  return {
    feed(chunk: string) {
      buffer += chunk;
      const lines = buffer.split("\n");
      buffer = lines.pop() || "";
      for (const line of lines) {
        const trimmed = line.trim();
        if (trimmed === "data: [DONE]") { onDone(); return; }
        if (trimmed.startsWith("data: ")) onEvent(trimmed.slice(6));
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

/**
 * Parse a single SSE data payload into a typed ChatBlock (or null if unparseable).
 * The server emits legacy `{text: "..."}` frames too — we coerce those into
 * a `text` block so the UI path is uniform.
 */
export function parseChatBlock(raw: string): ChatBlock | null {
  try {
    const obj = JSON.parse(raw);
    if (!obj || typeof obj !== "object") return null;
    if (typeof obj.type === "string") {
      return obj as ChatBlock;
    }
    // Legacy: { text: "..." }
    if (typeof obj.text === "string") {
      return { type: "text", text: obj.text } as ChatBlock;
    }
    return null;
  } catch {
    return null;
  }
}

/**
 * Collapse a block list into a single display string for markdown rendering.
 * Citations are appended as superscript markers inline where they appear.
 * Tool calls / widgets / suggestions are rendered separately by React components.
 */
export function blocksToText(blocks: ChatBlock[]): string {
  let out = "";
  for (const b of blocks) {
    if (b.type === "text") out += b.text;
  }
  return out;
}

export function collectCitations(blocks: ChatBlock[]) {
  return blocks.filter((b): b is Extract<ChatBlock, { type: "citation" }> => b.type === "citation");
}

export function collectToolCalls(blocks: ChatBlock[]) {
  // Pair each tool_call with its matching tool_result (by id) so a single
  // <ToolCallIndicator> can render both states.
  type Pair = {
    id: string;
    tool: string;
    args?: Record<string, unknown>;
    result?: { summary: string; row_count?: number; ms?: number };
  };
  const map = new Map<string, Pair>();
  const order: string[] = [];
  for (const b of blocks) {
    if (b.type === "tool_call") {
      if (!map.has(b.id)) order.push(b.id);
      map.set(b.id, { id: b.id, tool: b.tool, args: b.args });
    } else if (b.type === "tool_result") {
      const p = map.get(b.id) || { id: b.id, tool: "unknown" };
      p.result = { summary: b.summary, row_count: b.row_count, ms: b.ms };
      map.set(b.id, p);
      if (!order.includes(b.id)) order.push(b.id);
    }
  }
  return order.map(id => map.get(id)!).filter(Boolean);
}

export function collectWidgets(blocks: ChatBlock[]) {
  return blocks.filter((b): b is Extract<ChatBlock, { type: "widget" }> => b.type === "widget");
}

export function collectSuggestions(blocks: ChatBlock[]) {
  for (let i = blocks.length - 1; i >= 0; i--) {
    const b = blocks[i];
    if (b.type === "suggestions") return b.items;
  }
  return [];
}

const CHAT_STORAGE_PREFIX = "n225_chat_";
const MAX_CHAT_MESSAGES = 50;

export function loadChat(code: string): ChatMessage[] {
  try {
    const raw = sessionStorage.getItem(CHAT_STORAGE_PREFIX + code);
    return raw ? JSON.parse(raw) : [];
  } catch { return []; }
}

export function saveChat(code: string, messages: ChatMessage[]) {
  const trimmed = messages.slice(-MAX_CHAT_MESSAGES);
  try { sessionStorage.setItem(CHAT_STORAGE_PREFIX + code, JSON.stringify(trimmed)); } catch {}
}
