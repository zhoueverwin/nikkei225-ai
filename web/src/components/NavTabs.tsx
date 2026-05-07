export type TabKey = "feed" | "disclosures" | "research" | "heatmap" | "calendar" | "watchlist";

const TABS: { key: TabKey | "n225"; label: string; index?: string }[] = [
  { key: "feed",        label: "決算速報" },
  { key: "n225",        label: "日経225", index: "^N225" },
  { key: "disclosures", label: "適時開示" },
  { key: "research",    label: "AI研究レポート" },
  { key: "heatmap",     label: "ヒートマップ" },
  { key: "calendar",    label: "カレンダー" },
  { key: "watchlist",   label: "ウォッチリスト" },
];

export default function NavTabs({
  view,
  onNavigate,
  onSelectIndex,
  watchlistCount,
  selectedIndex,
}: {
  view: string;
  onNavigate: (tab: TabKey) => void;
  onSelectIndex: (symbol: string) => void;
  watchlistCount: number;
  selectedIndex?: string | null;
}) {
  return (
    <nav className="bg-white border-b border-border flex items-center px-4 text-[12px] overflow-x-auto scrollbar-hide">
      {TABS.map(tab => {
        const isActive = tab.index
          ? selectedIndex === tab.index
          : view === tab.key;
        return (
          <button
            key={tab.key}
            onClick={() => tab.index ? onSelectIndex(tab.index) : onNavigate(tab.key as TabKey)}
            className={`px-4 py-2.5 font-medium border-b-2 whitespace-nowrap transition-colors ${
              isActive
                ? "border-[#1A1A1A] text-text-primary"
                : "border-transparent text-text-muted hover:text-text-secondary"
            }`}
          >
            {tab.key === "watchlist" ? `${tab.label}(${watchlistCount})` : tab.label}
          </button>
        );
      })}
    </nav>
  );
}
