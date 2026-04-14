import { useAppStore } from "../stores/app-store";
import { WATCHLIST, EARNINGS_FLASH } from "../lib/mock-data";

const SIGNAL_DOT = {
  positive: "bg-positive",
  negative: "bg-negative",
  neutral: "bg-neutral",
};

export function Sidebar() {
  const { sidebarCollapsed, toggleSidebar, addTab } = useAppStore();

  if (sidebarCollapsed) {
    return (
      <div className="w-12 bg-surface border-r border-border flex flex-col items-center py-3 gap-4">
        <button onClick={toggleSidebar} className="text-text-muted hover:text-text-primary text-lg" title="Expand">☰</button>
        <div className="w-6 h-px bg-border" />
        {WATCHLIST.map((s) => (
          <button
            key={s.code}
            onClick={() => addTab({ code: s.code, name: s.name, signal: s.signal, type: "stock" })}
            className="w-8 h-8 rounded-lg bg-surface-elevated hover:bg-surface-hover flex items-center justify-center text-[10px] font-mono text-text-secondary"
            title={`${s.code} ${s.name}`}
          >
            {s.code.slice(-2)}
          </button>
        ))}
      </div>
    );
  }

  return (
    <div className="w-56 bg-surface border-r border-border flex flex-col overflow-hidden">
      {/* Header */}
      <div className="px-3 py-3 flex items-center justify-between border-b border-border">
        <span className="text-xs font-bold text-text-primary tracking-wider">WATCHLIST</span>
        <button onClick={toggleSidebar} className="text-text-muted hover:text-text-primary text-sm">◀</button>
      </div>

      {/* Watchlist */}
      <div className="flex-1 overflow-y-auto">
        <div className="px-1 py-1">
          {WATCHLIST.map((stock) => (
            <button
              key={stock.code}
              onClick={() => addTab({ code: stock.code, name: stock.name, signal: stock.signal, type: "stock" })}
              className="w-full flex items-center gap-2 px-2.5 py-2 rounded-lg hover:bg-surface-hover transition-colors text-left group"
            >
              <div className={`w-2 h-2 rounded-full ${SIGNAL_DOT[stock.signal]} shrink-0`} />
              <div className="flex-1 min-w-0">
                <div className="flex items-baseline gap-1.5">
                  <span className="text-xs font-mono text-text-muted">{stock.code}</span>
                  <span className="text-xs font-medium text-text-primary truncate">{stock.name}</span>
                </div>
                <div className="flex items-baseline gap-2 mt-0.5">
                  <span className="text-[11px] font-mono text-text-secondary">{stock.price}</span>
                  <span className={`text-[11px] font-mono font-semibold ${stock.change.startsWith("+") ? "text-positive" : stock.change.startsWith("-") ? "text-negative" : "text-text-secondary"}`}>
                    {stock.change}
                  </span>
                </div>
              </div>
            </button>
          ))}
        </div>

        {/* Earnings Flash */}
        <div className="px-3 py-2 border-t border-border">
          <span className="text-xs font-bold text-text-primary tracking-wider">EARNINGS FLASH</span>
        </div>
        <div className="px-1 py-1">
          {EARNINGS_FLASH.map((e) => (
            <button
              key={e.code}
              onClick={() => addTab({ code: e.code, name: e.name, signal: e.signal, type: "stock" })}
              className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg hover:bg-surface-hover transition-colors text-left"
            >
              <span className="text-[10px] font-mono text-text-muted w-9 shrink-0">{e.time}</span>
              <div className={`w-1.5 h-1.5 rounded-full ${SIGNAL_DOT[e.signal]} shrink-0`} />
              <span className="text-[11px] text-text-secondary truncate flex-1">{e.code} {e.name}</span>
              <span className={`text-[10px] font-mono font-semibold ${e.netIncomeChange.startsWith("+") ? "text-positive" : "text-negative"}`}>
                {e.netIncomeChange}
              </span>
            </button>
          ))}
        </div>
      </div>

      {/* Settings */}
      <div className="px-3 py-2 border-t border-border">
        <button className="w-full flex items-center gap-2 px-2 py-1.5 rounded-lg hover:bg-surface-hover text-text-muted text-xs">
          <span>⚙</span> Settings
        </button>
      </div>
    </div>
  );
}
