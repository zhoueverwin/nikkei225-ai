import { useEffect, useState } from "react";
import { API } from "../utils";

type MarketIndex = {
  symbol: string;
  name: string;
  label: string;
  value: string;
  change: string;
  change_pct: string;
  positive: boolean;
  sparkline: number[];
};

type MarketData = {
  indices: MarketIndex[];
  updated_at: string;
  stale: boolean;
};

// Compact inline candlestick-ish line chart (closes only — cheaper to render
// than full OHLC, matches 四季報 style for tiny cards)
function MiniChart({ values, positive }: { values: number[]; positive: boolean }) {
  if (!values || values.length < 2) return null;
  const max = Math.max(...values);
  const min = Math.min(...values);
  const range = max - min || 1;
  const w = 100;
  const h = 40;
  const step = w / (values.length - 1);
  const points = values.map((v, i) => {
    const x = i * step;
    const y = h - ((v - min) / range) * h;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(" ");
  const fillPath = `M0,${h} L${points.replace(/ /g, " L")} L${w},${h} Z`;
  const color = positive ? "#CC2222" : "#1A55C8";
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-full">
      <path d={fillPath} fill={color} opacity="0.08" />
      <polyline points={points} fill="none" stroke={color} strokeWidth="1.5" />
    </svg>
  );
}

function IndexCard({ idx, onClick }: { idx: MarketIndex; onClick: () => void }) {
  const colorClass = idx.positive ? "text-positive" : "text-negative";
  return (
    <button
      onClick={onClick}
      className="flex-1 min-w-[160px] bg-surface border border-border-light rounded px-3 py-2 flex items-center gap-3 hover:border-[#1A1A1A] hover:shadow-sm transition-all text-left"
    >
      <div className="flex-1 min-w-0">
        <div className="text-[10px] text-text-muted font-medium truncate">{idx.name}</div>
        <div className="font-mono text-[15px] font-bold leading-tight mt-0.5 truncate">{idx.value}</div>
        <div className={`font-mono text-[10px] ${colorClass} leading-tight mt-0.5 truncate`}>
          {idx.change} ({idx.change_pct})
        </div>
      </div>
      <div className="flex-shrink-0 w-[80px] h-[40px]">
        <MiniChart values={idx.sparkline} positive={idx.positive} />
      </div>
    </button>
  );
}

export default function MarketOverview({ onOpenIndex }: { onOpenIndex: (symbol: string) => void }) {
  const [data, setData] = useState<MarketData | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    fetch(`${API}/api/market`)
      .then(r => r.ok ? r.json() : null)
      .catch(() => null)
      .then(d => {
        if (cancelled) return;
        setData(d);
        setLoading(false);
      });
    return () => { cancelled = true; };
  }, []);

  if (loading) {
    return (
      <div className="flex gap-2 px-4 py-2 overflow-x-auto">
        {[1, 2, 3, 4].map(i => (
          <div key={i} className="flex-1 min-w-[160px] h-[60px] bg-surface border border-border-light rounded animate-pulse" />
        ))}
      </div>
    );
  }

  if (!data?.indices?.length) return null;

  return (
    <div className="px-4 py-2 bg-bg">
      <div className="flex gap-2 overflow-x-auto scrollbar-hide">
        {data.indices.map(idx => (
          <IndexCard key={idx.symbol} idx={idx} onClick={() => onOpenIndex(idx.symbol)} />
        ))}
      </div>
      <div className="flex items-center justify-end mt-1 gap-2 text-[9px] text-text-muted">
        <span>更新 {data.updated_at}</span>
        {data.stale && <span className="text-amber-600 bg-amber-50 px-1.5 py-0.5 font-medium rounded">遅延</span>}
      </div>
    </div>
  );
}
