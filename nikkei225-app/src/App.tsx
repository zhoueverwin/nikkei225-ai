import { useAppStore } from "./stores/app-store";
import { Sidebar } from "./components/Sidebar";
import { TabBar } from "./components/TabBar";
import { Dashboard } from "./components/Dashboard";
import { StockView } from "./components/StockView";
import { StatusBar } from "./components/StatusBar";
import "./App.css";

function App() {
  const { tabs, activeTabId } = useAppStore();
  const activeTab = tabs.find((t) => t.id === activeTabId);

  return (
    <div className="h-screen w-screen bg-bg text-text-primary flex flex-col overflow-hidden font-sans">
      {/* Title Bar */}
      <div className="h-10 bg-surface border-b border-border flex items-center px-4 shrink-0" data-tauri-drag-region>
        <div className="flex items-center gap-2">
          <span className="text-accent text-sm font-bold">◉</span>
          <span className="text-xs font-bold text-text-primary tracking-wide">Nikkei225 AI</span>
        </div>
        <div className="flex-1 flex justify-center">
          <button className="flex items-center gap-2 px-4 py-1 bg-surface-elevated rounded-lg border border-border text-xs text-text-muted hover:text-text-secondary hover:border-border transition-colors">
            <span className="text-text-muted">⌘K</span>
            <span>Search stocks...</span>
          </button>
        </div>
        <div className="flex items-center gap-1">
          <div className="w-3 h-3 rounded-full bg-positive/50" />
          <div className="w-3 h-3 rounded-full bg-neutral/50" />
          <div className="w-3 h-3 rounded-full bg-negative/50" />
        </div>
      </div>

      {/* Main Area */}
      <div className="flex-1 flex overflow-hidden">
        {/* Sidebar */}
        <Sidebar />

        {/* Content */}
        <div className="flex-1 flex flex-col overflow-hidden">
          {/* Tab Bar */}
          <TabBar />

          {/* Active View */}
          <div className="flex-1 overflow-hidden flex flex-col">
            {activeTab?.type === "dashboard" && <Dashboard />}
            {activeTab?.type === "stock" && (
              <StockView code={activeTab.code} name={activeTab.name} />
            )}
            {!activeTab && <Dashboard />}
          </div>
        </div>
      </div>

      {/* Status Bar */}
      <StatusBar />
    </div>
  );
}

export default App;
