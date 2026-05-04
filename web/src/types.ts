export type MarketData = {
  indices: { name: string; value: string; change: string; positive: boolean }[];
  updated_at: string;
  stale: boolean;
};

export type SignalLevel = "very_positive" | "positive" | "neutral" | "negative" | "very_negative" | "not_reported";

export type Earning = {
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
  sparkline?: number[];
};

export type StockReaction = {
  latestClose: string;
  latestDate: string;
  dayChange: string;
  dayPositive: boolean;
  monthChange: string;
  monthPositive: boolean;
};

export type ReportData = {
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
    periods?: string[];  // fiscal-year labels for Prior4..Current, e.g. ["21/3","22/3","23/3","24/3","25/3"]
    totalAssets?: { period: string; value: number; label: string }[];
    netAssets?: { period: string; value: number; label: string }[];
    equityRatio?: { period: string; value: number; label: string }[];
    roe?: { period: string; value: number; label: string }[];
    eps?: { period: string; value: number; label: string }[];
    bps?: { period: string; value: number; label: string }[];
    dps?: { period: string; value: number; label: string }[];
    per?: { period: string; value: number; label: string }[];
    cashAndEquivalents?: { period: string; value: number; label: string }[];
    dividendPolicy?: string;
  } | null;
  finHistory: {
    period: string; revenue: number | null; operatingProfit: number | null;
    ordinaryProfit: number | null; pretaxProfit: number | null; netIncome: number | null;
    opMargin: number | null; niMargin: number | null;
    eps: number | null; bps: number | null; dps: number | null;
    totalAssets: number | null; equity: number | null; equityRatio: number | null;
    operatingCF: number | null; investingCF: number | null; financingCF: number | null;
    fcf: number | null;
  }[];
};

export type ChatMessage = {
  role: "user" | "assistant";
  content: string;
  outOfContext?: boolean;
  blocks?: ChatBlock[];
  id?: string;
  createdAt?: string;
};

export type ChatCitation = {
  id: number;
  source_type: string;
  title: string;
  url: string;
  pdf_url?: string | null;
  date?: string | null;
};

export type ChatWidgetKind =
  | "news_list"
  | "disclosure_list"
  | "peer_table"
  | "earnings_schedule"
  | "sparkline"
  | "pl_table";

export type ChatBlock =
  | { type: "status"; text: string }
  | { type: "text"; text: string }
  | { type: "context_note"; text: string }
  | { type: "error"; text: string }
  | { type: "suggestions"; items: string[] }
  | { type: "tool_call"; id: string; tool: string; args?: Record<string, unknown> }
  | { type: "tool_result"; id: string; summary: string; row_count?: number; ms?: number }
  | { type: "citation" } & ChatCitation
  | { type: "widget"; kind: ChatWidgetKind; data: Record<string, unknown> };

export type ChatThread = {
  id: string;
  user_id: string | null;
  anon_session: string | null;
  code: string;
  title: string | null;
  created_at: string;
  updated_at: string;
  last_message_at: string | null;
  archived_at: string | null;
};

export type ChatQuotaSnapshot = {
  tier: "anon" | "free" | "trial" | "pro";
  limit: number | null;
  window: string;
  used: number | null;
  tool_iterations_max: number;
};

export type WatchlistItem = {
  code: string; name: string; sector: string; signal: string;
  metrics: { name: string; value: string; change: string }[];
};

export type IRDisclosure = {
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
  aiSummary?: string;
  loadingSummary?: boolean;
};

export type ResearchReport = {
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

export type HeatmapEntry = {
  code: string; name: string; signal: string; signalScore: number | null;
  filingDate: string | null; metrics: { name: string; value: string; change: string }[];
};

export type CalendarEntry = {
  code: string; name: string; sector: string; date: string;
  fiscalYear: string; fiscalPeriod: string; confirmed: boolean;
};
