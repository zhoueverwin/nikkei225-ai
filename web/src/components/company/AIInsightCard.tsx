import { SIGNAL } from "../../utils";

type Props = {
  summary?: string;
  signal?: string;
  riskFlags?: string[];
  onOpenAI?: () => void;
};

export default function AIInsightCard({ summary, signal, riskFlags, onOpenAI }: Props) {
  const sig = signal ? SIGNAL[signal as keyof typeof SIGNAL] : null;
  if (!summary && (!riskFlags || riskFlags.length === 0)) return null;

  return (
    <div className="bg-accent-light border-l-2 border-accent rounded-r p-3 mb-4">
      <div className="flex items-center justify-between mb-2">
        <div className="flex items-center gap-2">
          <span className="text-[9px] text-accent font-semibold uppercase tracking-wider">AI分析</span>
          {sig && (
            <span className={`text-[10px] font-medium ${sig.labelClass}`}>
              {sig.label}
            </span>
          )}
        </div>
        {onOpenAI && (
          <button
            onClick={onOpenAI}
            className="text-[10px] text-accent hover:underline font-medium"
          >
            AIに質問 →
          </button>
        )}
      </div>

      {summary && (
        <p className="text-[11.5px] text-text-primary leading-relaxed mb-2">
          {summary}
        </p>
      )}

      {riskFlags && riskFlags.length > 0 && (
        <div className="flex flex-wrap gap-1.5 mt-2">
          {riskFlags.map((flag, i) => (
            <span
              key={i}
              className="inline-flex items-center gap-1 px-2 py-0.5 bg-amber-50 border border-amber-200 rounded text-[10px] text-amber-900"
            >
              <span className="text-amber-500">!</span>
              {flag}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
