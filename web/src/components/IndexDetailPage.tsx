import { useEffect, useState } from "react";
import { API } from "../utils";
import CandlestickChart from "./CandlestickChart";
import IndexLineChart from "./IndexLineChart";
import SectorTreemap from "./SectorTreemap";
import MarketIntelligence from "./MarketIntelligence";

type Bar = { date: string; open: number; high: number; low: number; close: number; volume: number };

type IndexDetail = {
  symbol: string;
  name: string;
  label: string;
  period: string;
  latest: Bar;
  prev_close: number;
  change: number;
  change_pct: number;
  positive: boolean;
  stats: {
    period_high: number;
    period_low: number;
    volume_total: number;
    ma200: number | null;
    ma_deviation_pct: number | null;
    ytd_pct: number | null;
    bar_count: number;
  };
  bars: Bar[];
  updated_at: string;
};

type Mover = { code: string; name: string; sector: string; close: number; pct_change: number };
type SectorSentiment = { sector: string; bullish: number; neutral: number; bearish: number; unreported: number };
type InsightData = {
  symbol: string;
  movers: { gainers: Mover[]; losers: Mover[] };
  sector_sentiment: SectorSentiment[];
  upcoming_earnings: number;
};

const PERIODS: { key: string; label: string }[] = [
  { key: "5d",  label: "5日" },
  { key: "1mo", label: "1ヶ月" },
  { key: "3mo", label: "3ヶ月" },
  { key: "6mo", label: "6ヶ月" },
  { key: "1y",  label: "1年" },
  { key: "5y",  label: "5年" },
  { key: "10y", label: "10年" },
  { key: "max", label: "全期間" },
];

// Candlesticks look cramped once bars exceed this count → switch to line chart
const LINE_CHART_THRESHOLD = 150;

function fmtNum(v: number, dec = 2): string {
  if (v == null) return "-";
  return v.toLocaleString("ja-JP", { maximumFractionDigits: dec, minimumFractionDigits: dec });
}
function fmtInt(v: number): string { return v.toLocaleString("ja-JP"); }
function fmtPct(v: number | null | undefined, dec = 2): string {
  if (v == null) return "-";
  const s = v > 0 ? "+" : "";
  return `${s}${v.toFixed(dec)}%`;
}
function pctColor(v: number | null | undefined): string {
  if (v == null) return "";
  return v > 0 ? "text-positive" : v < 0 ? "text-negative" : "text-text-muted";
}

function StatCell({ label, value, className = "" }: { label: string; value: string; className?: string }) {
  return (
    <div className="px-3 py-2 border-b border-border-light last:border-b-0">
      <div className="text-[9px] text-text-muted uppercase tracking-wider">{label}</div>
      <div className={`font-mono text-[13px] font-semibold leading-none mt-1 ${className}`}>{value}</div>
    </div>
  );
}

function SectorHeatRow({ s }: { s: SectorSentiment }) {
  const total = s.bullish + s.neutral + s.bearish + s.unreported;
  if (total === 0) return null;
  const pct = (n: number) => (n / total) * 100;
  return (
    <div className="flex items-center gap-2 py-1 text-[10px]">
      <span className="flex-1 min-w-0 truncate font-medium text-text-secondary">{s.sector}</span>
      <div className="flex w-[140px] h-3 overflow-hidden rounded-sm">
        {s.bullish > 0 && <div style={{ width: `${pct(s.bullish)}%`, background: "#CC2222" }} title={`強気 ${s.bullish}社`} />}
        {s.neutral > 0 && <div style={{ width: `${pct(s.neutral)}%`, background: "#E5E5E3" }} title={`中立 ${s.neutral}社`} />}
        {s.bearish > 0 && <div style={{ width: `${pct(s.bearish)}%`, background: "#1A55C8" }} title={`弱気 ${s.bearish}社`} />}
        {s.unreported > 0 && <div style={{ width: `${pct(s.unreported)}%`, background: "#F5F5F3" }} title={`未発表 ${s.unreported}社`} />}
      </div>
      <span className="w-[50px] text-right font-mono text-[9px] text-text-muted">
        <span className="text-[#CC2222]">{s.bullish}</span>/<span className="text-[#1A55C8]">{s.bearish}</span>
      </span>
    </div>
  );
}

export default function IndexDetailPage({ symbol, onBack, onSelectStock, onSelectTab }: {
  symbol: string;
  onBack: () => void;
  onSelectStock: (code: string) => void;
  onSelectTab: (tab: "heatmap" | "calendar") => void;
}) {
  const [period, setPeriod] = useState("3mo");
  const [data, setData] = useState<IndexDetail | null>(null);
  const [insights, setInsights] = useState<InsightData | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    fetch(`${API}/api/index/${encodeURIComponent(symbol)}?period=${period}`)
      .then(r => r.ok ? r.json() : null)
      .catch(() => null)
      .then(d => {
        if (cancelled) return;
        setData(d);
        setLoading(false);
      });
    return () => { cancelled = true; };
  }, [symbol, period]);

  useEffect(() => {
    let cancelled = false;
    fetch(`${API}/api/index/${encodeURIComponent(symbol)}/insights`)
      .then(r => r.ok ? r.json() : null)
      .catch(() => null)
      .then(d => {
        if (cancelled) return;
        setInsights(d);
      });
    return () => { cancelled = true; };
  }, [symbol]);

  if (loading && !data) {
    return <main className="max-w-6xl mx-auto px-4 py-6 text-[12px] text-text-muted">読み込み中...</main>;
  }

  if (!data) {
    return (
      <main className="max-w-6xl mx-auto px-4 py-6 text-center">
        <p className="text-[13px] text-text-muted">指数データの取得に失敗しました</p>
        <button onClick={onBack} className="mt-4 text-[11px] text-accent hover:underline">← 戻る</button>
      </main>
    );
  }

  const isN225 = symbol === "^N225";

  return (
    <main className="max-w-6xl mx-auto px-4 py-4">
      {/* Back nav */}
      <button onClick={onBack} className="text-[11px] text-accent hover:underline mb-3">← ホームに戻る</button>

      {/* Hero — name + price + change */}
      <div className="mb-4">
        <div className="flex items-baseline gap-3 flex-wrap">
          <h1 className="text-[22px] font-bold font-display">{data.name}</h1>
          <span className="text-[11px] text-text-muted font-mono">{data.symbol}</span>
        </div>
        <div className="flex items-baseline gap-3 mt-1.5 flex-wrap">
          <span className="font-mono text-[28px] font-bold leading-none">{fmtNum(data.latest.close, 2)}</span>
          <span className={`font-mono text-[15px] font-semibold ${data.positive ? "text-positive" : "text-negative"}`}>
            {data.change > 0 ? "+" : ""}{fmtNum(data.change, 2)} ({data.change_pct > 0 ? "+" : ""}{data.change_pct.toFixed(2)}%)
          </span>
          <span className="text-[10px] text-text-muted ml-auto">{data.updated_at}</span>
        </div>
      </div>

      {/* Stats + chart — side by side on desktop */}
      <div className="grid grid-cols-1 md:grid-cols-[240px_1fr] gap-4 mb-4">
        {/* Left: stats */}
        <div className="bg-surface border border-border-light rounded overflow-hidden">
          <StatCell label="本日始値" value={fmtNum(data.latest.open, 2)} />
          <StatCell label="本日高値" value={fmtNum(data.latest.high, 2)} />
          <StatCell label="本日安値" value={fmtNum(data.latest.low, 2)} />
          <StatCell label={`${PERIODS.find(p => p.key === period)?.label || period} 高値`} value={fmtNum(data.stats.period_high, 2)} />
          <StatCell label={`${PERIODS.find(p => p.key === period)?.label || period} 安値`} value={fmtNum(data.stats.period_low, 2)} />
          {data.stats.ma200 != null && (
            <StatCell label="200日移動平均" value={fmtNum(data.stats.ma200, 2)} />
          )}
          {data.stats.ma_deviation_pct != null && (
            <StatCell
              label="200日MA 乖離率"
              value={fmtPct(data.stats.ma_deviation_pct)}
              className={pctColor(data.stats.ma_deviation_pct)}
            />
          )}
          {data.stats.ytd_pct != null && (
            <StatCell
              label="年初来 上昇率"
              value={fmtPct(data.stats.ytd_pct)}
              className={pctColor(data.stats.ytd_pct)}
            />
          )}
          <StatCell label="出来高 (期間合計)" value={fmtInt(data.stats.volume_total)} />
        </div>

        {/* Right: chart + timeframe tabs */}
        <div className="bg-surface border border-border-light rounded p-3">
          <div className="flex gap-1 mb-3 flex-wrap">
            {PERIODS.map(p => (
              <button
                key={p.key}
                onClick={() => setPeriod(p.key)}
                className={`text-[11px] px-2.5 py-1 rounded transition-colors ${
                  period === p.key
                    ? "bg-[#1A1A1A] text-white font-semibold"
                    : "bg-bg border border-border-light text-text-secondary hover:bg-surface-hover"
                }`}
              >
                {p.label}
              </button>
            ))}
          </div>
          {data.bars.length > LINE_CHART_THRESHOLD ? (
            <IndexLineChart
              bars={data.bars}
              height={320}
              showVolume={true}
              positive={data.positive}
            />
          ) : (
            <CandlestickChart prices={data.bars} height={320} showVolume={true} hideTimeframe />
          )}
        </div>
      </div>

      {/* AI insights — unique value vs 四季報 */}
      {isN225 && insights && (
        <div className="mb-4">
          <div className="flex items-center gap-2 mb-3 border-b-2 border-[#1A1A1A] pb-1.5">
            <span className="text-[13px]">🧠</span>
            <h2 className="text-[13px] font-semibold">AIマーケット・インサイト</h2>
            <span className="text-[9px] text-text-muted">日経225構成銘柄の集約分析</span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            {/* Top gainers */}
            <div className="bg-surface border border-border-light rounded p-3">
              <div className="flex items-center gap-1.5 mb-2">
                <span className="w-1.5 h-1.5 rounded-full bg-[#CC2222]" />
                <h3 className="text-[11px] font-semibold">本日の値上がり上位</h3>
              </div>
              <div className="space-y-1">
                {insights.movers.gainers.map(m => (
                  <button
                    key={m.code}
                    onClick={() => onSelectStock(m.code)}
                    className="w-full text-left flex items-center gap-2 py-1 hover:bg-surface-hover rounded px-1 transition-colors"
                  >
                    <span className="font-mono text-[9px] text-text-muted flex-shrink-0">{m.code}</span>
                    <span className="text-[11px] font-medium truncate flex-1">{m.name}</span>
                    <span className="font-mono text-[11px] font-semibold text-positive flex-shrink-0">
                      {m.pct_change > 0 ? "+" : ""}{m.pct_change.toFixed(2)}%
                    </span>
                  </button>
                ))}
                {insights.movers.gainers.length === 0 && (
                  <p className="text-[10px] text-text-muted italic py-2">データなし</p>
                )}
              </div>
            </div>

            {/* Top losers */}
            <div className="bg-surface border border-border-light rounded p-3">
              <div className="flex items-center gap-1.5 mb-2">
                <span className="w-1.5 h-1.5 rounded-full bg-[#1A55C8]" />
                <h3 className="text-[11px] font-semibold">本日の値下がり上位</h3>
              </div>
              <div className="space-y-1">
                {insights.movers.losers.map(m => (
                  <button
                    key={m.code}
                    onClick={() => onSelectStock(m.code)}
                    className="w-full text-left flex items-center gap-2 py-1 hover:bg-surface-hover rounded px-1 transition-colors"
                  >
                    <span className="font-mono text-[9px] text-text-muted flex-shrink-0">{m.code}</span>
                    <span className="text-[11px] font-medium truncate flex-1">{m.name}</span>
                    <span className="font-mono text-[11px] font-semibold text-negative flex-shrink-0">
                      {m.pct_change.toFixed(2)}%
                    </span>
                  </button>
                ))}
                {insights.movers.losers.length === 0 && (
                  <p className="text-[10px] text-text-muted italic py-2">データなし</p>
                )}
              </div>
            </div>

            {/* Upcoming earnings + link out */}
            <div className="bg-surface border border-border-light rounded p-3">
              <div className="flex items-center gap-1.5 mb-2">
                <span className="text-[10px]">📅</span>
                <h3 className="text-[11px] font-semibold">今週の決算予定</h3>
              </div>
              <div className="py-3 text-center">
                <div className="font-mono text-[32px] font-bold text-[#CC2222] leading-none">
                  {insights.upcoming_earnings}
                </div>
                <div className="text-[10px] text-text-muted mt-1">社が本日〜7日以内に発表予定</div>
              </div>
              <button
                onClick={() => onSelectTab("calendar")}
                className="w-full text-[10px] text-accent hover:underline text-center mt-1"
              >
                カレンダーで詳細を見る →
              </button>
            </div>
          </div>

          {/* Sector sentiment */}
          {insights.sector_sentiment.length > 0 && (
            <div className="bg-surface border border-border-light rounded p-3 mt-3">
              <div className="flex items-center gap-1.5 mb-3">
                <span className="text-[10px]">🎯</span>
                <h3 className="text-[11px] font-semibold">セクター別センチメント分布</h3>
                <span className="text-[9px] text-text-muted">直近の決算シグナル集計</span>
                <button
                  onClick={() => onSelectTab("heatmap")}
                  className="ml-auto text-[10px] text-accent hover:underline"
                >
                  ヒートマップへ →
                </button>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-x-6">
                {insights.sector_sentiment.slice(0, 20).map(s => (
                  <SectorHeatRow key={s.sector} s={s} />
                ))}
              </div>
              <div className="flex gap-3 mt-2 text-[9px] text-text-muted">
                <span className="flex items-center gap-1"><span className="w-2 h-2 bg-[#CC2222]" />強気</span>
                <span className="flex items-center gap-1"><span className="w-2 h-2 bg-[#E5E5E3]" />中立</span>
                <span className="flex items-center gap-1"><span className="w-2 h-2 bg-[#1A55C8]" />弱気</span>
                <span className="flex items-center gap-1"><span className="w-2 h-2 bg-[#F5F5F3] border border-border-light" />未発表</span>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Market intelligence — breadth, foreign flows, US correlation (Nikkei only) */}
      {isN225 && <MarketIntelligence />}

      {/* Cap-weighted sector treemap — Nikkei 225 only */}
      {isN225 && (
        <div className="mt-4">
          <div className="flex items-center gap-2 mb-3 border-b-2 border-[#1A1A1A] pb-1.5">
            <span className="text-[13px]">🗺️</span>
            <h2 className="text-[13px] font-semibold">セクター・ヒートマップ</h2>
            <span className="text-[9px] text-text-muted">225銘柄の騰落を時価総額比で俯瞰</span>
          </div>
          <SectorTreemap onSelect={onSelectStock} />
        </div>
      )}

      <p className="text-[9px] text-text-muted mt-6">
        ※ 指数データはYahoo Finance由来。AIインサイトは日経225構成銘柄の直近株価・決算シグナル・発表予定の集約です。投資助言ではありません。
      </p>
    </main>
  );
}
