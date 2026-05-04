type MarketIndex = { name: string; value: string; change: string; positive: boolean };
type MarketData = { indices: MarketIndex[]; updated_at: string; stale: boolean } | null;

export default function MarketBar({ data, loading }: { data: MarketData; loading: boolean }) {
  if (loading) {
    return (
      <div className="flex items-center gap-6 px-4 py-1 bg-[#F5F5F3] border-b border-border-light">
        {[1, 2, 3].map(i => (
          <div key={i} className="flex gap-2 items-center">
            <div className="w-10 h-3 bg-[#EEEEEA] rounded-sm animate-pulse" />
            <div className="w-14 h-4 bg-[#EEEEEA] rounded-sm animate-pulse" />
          </div>
        ))}
      </div>
    );
  }

  if (!data || !data.indices) return null;

  return (
    <div className="flex items-center gap-6 px-4 py-1 bg-[#F5F5F3] border-b border-border-light overflow-x-auto text-[11px]" role="complementary" aria-label="市場概況">
      {data.indices.map(idx => (
        <div key={idx.name} className="flex items-center gap-1.5 whitespace-nowrap">
          <span className="text-text-muted font-medium">{idx.name}</span>
          <span className="font-mono font-medium">{idx.value}</span>
          <span className={`font-mono font-medium ${idx.positive ? "text-positive" : "text-negative"}`}>
            {idx.change}
          </span>
        </div>
      ))}
      <span className="text-text-muted ml-auto whitespace-nowrap text-[10px]">更新 {data.updated_at}</span>
      {data.stale && (
        <span className="text-[10px] text-amber-600 bg-amber-50 px-1.5 py-0.5 font-medium">遅延データ</span>
      )}
    </div>
  );
}
