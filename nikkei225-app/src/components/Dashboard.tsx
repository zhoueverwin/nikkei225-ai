import { useAppStore } from "../stores/app-store";
import { MARKET_INDICES, EARNINGS_FLASH, WATCHLIST } from "../lib/mock-data";

export function Dashboard() {
  const { addTab } = useAppStore();

  return (
    <div className="flex-1 overflow-y-auto p-6 space-y-6">
      {/* Market Overview */}
      <div>
        <h2 className="text-xs font-bold text-text-muted tracking-widest mb-3">MARKET OVERVIEW</h2>
        <div className="grid grid-cols-3 gap-3">
          {MARKET_INDICES.map((idx) => (
            <div key={idx.name} className="bg-surface-elevated rounded-xl p-4 border border-border">
              <div className="text-xs text-text-muted">{idx.name}</div>
              <div className="text-2xl font-bold font-mono text-text-primary mt-1">{idx.value}</div>
              <div className={`text-sm font-mono font-semibold mt-1 ${idx.positive ? "text-positive" : "text-negative"}`}>
                {idx.change} {idx.positive ? "▲" : "▼"}
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Earnings Flash */}
      <div>
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-xs font-bold text-text-muted tracking-widest">TODAY'S EARNINGS</h2>
          <button className="text-xs text-accent hover:underline">View All →</button>
        </div>
        <div className="bg-surface-elevated rounded-xl border border-border overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-[10px] text-text-muted border-b border-border uppercase tracking-wider">
                <th className="text-left py-2.5 px-4">Time</th>
                <th className="text-left py-2.5 px-4">Company</th>
                <th className="text-center py-2.5 px-4">Signal</th>
                <th className="text-right py-2.5 px-4">最終利益</th>
                <th className="text-right py-2.5 px-4">進捗率</th>
              </tr>
            </thead>
            <tbody>
              {EARNINGS_FLASH.map((e) => (
                <tr
                  key={e.code}
                  onClick={() => addTab({ code: e.code, name: e.name, signal: e.signal, type: "stock" })}
                  className="border-b border-border-light hover:bg-surface-hover cursor-pointer transition-colors"
                >
                  <td className="py-2.5 px-4 font-mono text-text-muted text-xs">{e.time}</td>
                  <td className="py-2.5 px-4">
                    <span className="font-mono text-text-muted text-xs mr-2">{e.code}</span>
                    <span className="text-text-primary text-xs font-medium">{e.name}</span>
                  </td>
                  <td className="py-2.5 px-4 text-center">
                    <span className={`inline-block w-2 h-2 rounded-full ${e.signal === "positive" ? "bg-positive" : e.signal === "negative" ? "bg-negative" : "bg-neutral"}`} />
                  </td>
                  <td className={`py-2.5 px-4 text-right font-mono text-xs font-semibold ${e.netIncomeChange.startsWith("+") ? "text-positive" : "text-negative"}`}>
                    {e.netIncomeChange}
                  </td>
                  <td className="py-2.5 px-4 text-right">
                    {e.progressRate ? (
                      <div className="flex items-center justify-end gap-2">
                        <div className="w-16 h-1.5 bg-border rounded-full overflow-hidden">
                          <div
                            className={`h-full rounded-full ${e.progressRate >= 50 ? "bg-positive" : e.progressRate >= 40 ? "bg-neutral" : "bg-negative"}`}
                            style={{ width: `${Math.min(e.progressRate, 100)}%` }}
                          />
                        </div>
                        <span className="text-xs font-mono text-text-secondary">{e.progressLabel}</span>
                      </div>
                    ) : (
                      <span className="text-xs text-text-muted">N/A</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Watchlist Summary */}
      <div>
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-xs font-bold text-text-muted tracking-widest">WATCHLIST</h2>
          <button className="text-xs text-accent hover:underline">Analyze All →</button>
        </div>
        <div className="bg-surface-elevated rounded-xl border border-border overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-[10px] text-text-muted border-b border-border uppercase tracking-wider">
                <th className="text-left py-2.5 px-4">Code</th>
                <th className="text-left py-2.5 px-4">Name</th>
                <th className="text-right py-2.5 px-4">Price</th>
                <th className="text-right py-2.5 px-4">Change</th>
                <th className="text-center py-2.5 px-4">Signal</th>
              </tr>
            </thead>
            <tbody>
              {WATCHLIST.map((s) => (
                <tr
                  key={s.code}
                  onClick={() => addTab({ code: s.code, name: s.name, signal: s.signal, type: "stock" })}
                  className="border-b border-border-light hover:bg-surface-hover cursor-pointer transition-colors"
                >
                  <td className="py-2.5 px-4 font-mono text-text-muted text-xs">{s.code}</td>
                  <td className="py-2.5 px-4 text-text-primary text-xs font-medium">{s.name}</td>
                  <td className="py-2.5 px-4 text-right font-mono text-text-primary text-xs">{s.price}</td>
                  <td className={`py-2.5 px-4 text-right font-mono text-xs font-semibold ${s.change.startsWith("+") ? "text-positive" : s.change.startsWith("-") ? "text-negative" : "text-text-secondary"}`}>
                    {s.change}
                  </td>
                  <td className="py-2.5 px-4 text-center">
                    <span className={`inline-block w-2 h-2 rounded-full ${s.signal === "positive" ? "bg-positive" : s.signal === "negative" ? "bg-negative" : "bg-neutral"}`} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
