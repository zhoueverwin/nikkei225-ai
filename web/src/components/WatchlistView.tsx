import type { WatchlistItem } from "../types";
import { SIGNAL, changeColor } from "../utils";

export default function WatchlistView({ items: rawItems, onSelect, onRemove }: {
  items: WatchlistItem[];
  onSelect: (code: string) => void;
  onRemove: (code: string) => void;
}) {
  const items = Array.isArray(rawItems) ? rawItems : [];

  return (
    <main className="max-w-3xl mx-auto px-4 py-4">
      <div className="section-rule">
        <h1 className="text-[15px] font-bold font-display">ウォッチリスト</h1>
      </div>

      {items.length === 0 ? (
        <div className="text-center py-16">
          <p className="text-[13px] text-text-secondary">ウォッチリストは空です</p>
          <p className="text-[11px] text-text-muted mt-1">決算速報から銘柄を追加してください</p>
        </div>
      ) : (
        <div>
          {items.map(w => {
            const sig = SIGNAL[w.signal] || SIGNAL.neutral;
            return (
              <div key={w.code} className="flex items-center gap-2 py-2.5 border-b border-border-light">
                <div className={`w-2 h-2 rounded-full ${sig.dot}`} />
                <button onClick={() => onSelect(w.code)} className="flex-1 text-left">
                  <div className="flex items-center gap-1.5">
                    <span className="font-mono text-[10px] text-text-muted">{w.code}</span>
                    <span className="text-xs font-medium">{w.name}</span>
                    <span className="text-[10px] text-text-muted">{w.sector}</span>
                  </div>
                  {w.metrics.length > 0 && (
                    <div className="flex gap-4 mt-1">
                      {w.metrics.slice(0, 3).map(m => (
                        <span key={m.name} className="text-[10px] text-text-muted">
                          {m.name}: <span className={`font-mono ${changeColor(m.change)}`}>{m.change}</span>
                        </span>
                      ))}
                    </div>
                  )}
                </button>
                <button onClick={() => onRemove(w.code)} className="text-text-muted hover:text-negative text-sm px-2 py-1" title="削除">
                  ✕
                </button>
              </div>
            );
          })}
        </div>
      )}
    </main>
  );
}
