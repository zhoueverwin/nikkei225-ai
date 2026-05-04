export type TabKey = "feed" | "disclosures" | "research" | "heatmap" | "calendar" | "watchlist";

const TABS: { key: TabKey; label: string }[] = [
  { key: "feed", label: "決算速報" },
  { key: "disclosures", label: "適時開示" },
  { key: "research", label: "AI研究レポート" },
  { key: "heatmap", label: "ヒートマップ" },
  { key: "calendar", label: "カレンダー" },
  { key: "watchlist", label: "ウォッチリスト" },
];

export default function NavTabs({
  view,
  onNavigate,
  watchlistCount,
}: {
  view: string;
  onNavigate: (tab: TabKey) => void;
  watchlistCount: number;
}) {
  return (
    <nav className="bg-white border-b border-border flex items-center px-4 text-[12px] overflow-x-auto scrollbar-hide">
      {TABS.map(tab => (
        <button
          key={tab.key}
          onClick={() => onNavigate(tab.key)}
          className={`px-4 py-2.5 font-medium border-b-2 whitespace-nowrap transition-colors ${
            view === tab.key
              ? "border-[#1A1A1A] text-text-primary"
              : "border-transparent text-text-muted hover:text-text-secondary"
          }`}
        >
          {tab.key === "watchlist" ? `${tab.label}(${watchlistCount})` : tab.label}
        </button>
      ))}
    </nav>
  );
}
