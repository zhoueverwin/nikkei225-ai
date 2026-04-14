import { useAppStore, Tab } from "../stores/app-store";

const SIGNAL_DOT = {
  positive: "bg-positive",
  negative: "bg-negative",
  neutral: "bg-neutral",
};

export function TabBar() {
  const { tabs, activeTabId, setActiveTab, removeTab } = useAppStore();

  return (
    <div className="h-9 bg-surface border-b border-border flex items-end overflow-x-auto">
      {tabs.map((tab) => (
        <TabItem
          key={tab.id}
          tab={tab}
          isActive={tab.id === activeTabId}
          onActivate={() => setActiveTab(tab.id)}
          onClose={() => removeTab(tab.id)}
        />
      ))}
      <div className="flex-1" />
    </div>
  );
}

function TabItem({
  tab,
  isActive,
  onActivate,
  onClose,
}: {
  tab: Tab;
  isActive: boolean;
  onActivate: () => void;
  onClose: () => void;
}) {
  const isDashboard = tab.type === "dashboard";

  return (
    <button
      onClick={onActivate}
      className={`group relative flex items-center gap-1.5 px-3 h-full text-xs transition-colors border-r border-border-light shrink-0 ${
        isActive
          ? "bg-bg text-text-primary border-b-2 border-b-accent"
          : "bg-surface text-text-muted hover:text-text-secondary hover:bg-surface-elevated"
      }`}
    >
      {tab.signal && (
        <div className={`w-1.5 h-1.5 rounded-full ${SIGNAL_DOT[tab.signal]}`} />
      )}
      {isDashboard && <span className="text-[10px]">◉</span>}
      <span className="font-mono text-[10px] text-text-muted">{tab.code}</span>
      <span className="font-medium max-w-24 truncate">{tab.name}</span>
      {!isDashboard && (
        <span
          onClick={(e) => { e.stopPropagation(); onClose(); }}
          className="ml-1 text-text-muted hover:text-text-primary opacity-0 group-hover:opacity-100 transition-opacity"
        >
          ×
        </span>
      )}
    </button>
  );
}
