// Mock data for the dashboard — will be replaced by SQLite queries via Tauri IPC
import prices9984 from "./prices_9984.json";
import prices8058 from "./prices_8058.json";

export const STOCK_PRICES: Record<string, typeof prices9984> = {
  "9984": prices9984,
  "8058": prices8058,
};

export const WATCHLIST = [
  { code: "9984", name: "SBG", signal: "positive" as const, change: "+190.9%", price: "5,470" },
  { code: "8058", name: "三菱商事", signal: "negative" as const, change: "-42.4%", price: "2,580" },
  { code: "7203", name: "トヨタ", signal: "neutral" as const, change: "+3.2%", price: "2,890" },
  { code: "6758", name: "ソニーG", signal: "positive" as const, change: "+12.5%", price: "3,200" },
  { code: "8306", name: "三菱UFJ", signal: "positive" as const, change: "+8.7%", price: "1,850" },
];

export const MARKET_INDICES = [
  { name: "日経225", value: "38,450", change: "+0.8%", positive: true },
  { name: "TOPIX", value: "2,680", change: "+0.5%", positive: true },
  { name: "USD/JPY", value: "149.23", change: "-0.3%", positive: false },
];

export const EARNINGS_FLASH = [
  { time: "15:00", code: "9984", name: "SBG", signal: "positive" as const, netIncomeChange: "+190.9%", progressRate: null as number | null, progressLabel: "N/A" },
  { time: "15:30", code: "8058", name: "三菱商事", signal: "negative" as const, netIncomeChange: "-42.4%", progressRate: 37.5, progressLabel: "37.5%" },
  { time: "16:00", code: "7203", name: "トヨタ", signal: "neutral" as const, netIncomeChange: "+3.2%", progressRate: 49.1, progressLabel: "49.1%" },
  { time: "16:15", code: "6758", name: "ソニーG", signal: "positive" as const, netIncomeChange: "+18.4%", progressRate: 55.2, progressLabel: "55.2%" },
];

export const REPORT_9984 = {
  title: "2026年3月期 Q2 決算短信 詳細分析",
  signal: "positive" as const,
  summary: "OpenAI投資の公正価値上昇を主因に過去最大級の中間利益を達成。本業も堅調だが、利益の約75%が未実現評価益である点は要注意。",
  metrics: [
    { name: "売上高", value: "3.74兆円", change: "+7.7%" },
    { name: "税引前利益", value: "3.69兆円", change: "+152.3%" },
    { name: "最終利益", value: "2.92兆円", change: "+190.9%" },
  ],
  scores: { performance: "A+", financial: "B", growth: "A", risk: "C+" },
  fivePointAnalysis: [
    { title: "業績はどうだったか？", tag: "好調", tagColor: "positive", body: "売上高3兆7,368億円（前年同期比+7.7%）、最終利益2兆9,241億円（同+190.9%）と大幅増益。半期として過去最大級の利益水準。" },
    { title: "予想に対する進捗は？", tag: "通期予想非開示", tagColor: "info", body: "同社は投資事業の性質上、通期業績予想を開示していない。上半期だけで約2.9兆円の最終利益を計上。" },
    { title: "何が変わったか？", tag: "OpenAI効果", tagColor: "positive", body: "最大の変動要因はOpenAIへの投資利益2.2兆円。SVF1もCoupang・DiDi等の株価上昇で1.4兆円の利益。" },
    { title: "業績予想の修正は？", tag: "予想非開示", tagColor: "info", body: "通期業績予想は引き続き非開示。配当は中間22円を維持。1:4の株式分割を発表。" },
    { title: "注意すべきリスクは？", tag: "要注意", tagColor: "caution", body: "利益の大部分はOpenAI等の未実現評価益。Ampere買収（65億ドル）・ABBロボティクス買収（53.75億ドル）など大型投資が控える。" },
  ],
  plTable: [
    { item: "売上高", prev: "34,699億", curr: "37,368億", change: "+7.7%" },
    { item: "投資損益合計", prev: "26,510億", curr: "39,267億", change: "+48.1%" },
    { item: "税引前利益", prev: "14,611億", curr: "36,864億", change: "+152.3%", highlight: true },
    { item: "最終利益", prev: "10,053億", curr: "29,241億", change: "+190.9%", highlight: true },
    { item: "EPS", prev: "680.70円", curr: "2,041.50円", change: "+199.9%" },
  ],
  segments: [
    { name: "持株会社投資事業", result: "+3,640億円", detail: "NVIDIA, OpenAIフォワード" },
    { name: "SVF事業", result: "+3兆4,155億円", detail: "Coupang/DiDi上昇" },
    { name: "ソフトバンク事業", result: "増収", detail: "コンシューマ堅調" },
    { name: "アーム事業", result: "売上+23%", detail: "AI需要追い風" },
  ],
  riskMatrix: [
    { level: "high", title: "OpenAI集中リスク", desc: "投資利益の約56%がOpenAI関連。バリュエーション下落時のインパクト大。" },
    { level: "high", title: "未実現評価益の変動性", desc: "利益の大部分がFVTPLベース。1四半期で数兆円規模のスイングが起こり得る。" },
    { level: "medium", title: "財務レバレッジの拡大", desc: "Ampere・ABBロボティクス・OpenAI追加出資で計約340億USD超の資金需要。" },
    { level: "medium", title: "規制・地政学リスク", desc: "ABBはEU・中国・米国の規制承認が未了。" },
    { level: "low", title: "本業の安定性", desc: "ソフトバンク事業は安定的CF源。アーム+23%成長。" },
  ],
  technicals: {
    latestClose: "5,470円", ma25: "5,383円", ma75: "4,806円", rsi: "29.0", macd: "-388",
  },
  balanceSheet: {
    items: [
      { item: "総資産", prev: "450,138億", curr: "491,610億", change: "+9.2%" },
      { item: "親会社帰属持分", prev: "115,615億", curr: "142,892億", change: "+23.6%" },
      { item: "自己資本比率", prev: "25.7%", curr: "29.1%", change: "+3.4pt" },
    ],
  },
};
