import { useState } from "react";
import { REPORT_9984, STOCK_PRICES } from "../lib/mock-data";
import { CandlestickChart } from "./CandlestickChart";

const SIGNAL_CONFIG = {
  positive: { icon: "🟢", label: "Positive", bg: "bg-positive/15 text-positive border-positive/30" },
  negative: { icon: "🔴", label: "Negative", bg: "bg-negative/15 text-negative border-negative/30" },
  neutral: { icon: "🟡", label: "Neutral", bg: "bg-neutral/15 text-neutral border-neutral/30" },
};

const TAG_COLORS: Record<string, string> = {
  positive: "bg-positive/15 text-positive",
  negative: "bg-negative/15 text-negative",
  caution: "bg-neutral/15 text-neutral",
  info: "bg-info/15 text-info",
};

const DATA_TABS = ["概要", "P&L", "セグメント", "財政状態", "テクニカル", "リスク"] as const;
type DataTab = typeof DATA_TABS[number];

export function StockView({ code, name }: { code: string; name: string }) {
  const [activeTab, setActiveTab] = useState<DataTab>("概要");
  const report = REPORT_9984; // Will be dynamic

  const signal = SIGNAL_CONFIG[report.signal];

  return (
    <div className="flex-1 flex flex-col overflow-hidden">
      {/* Top Section: Chart + Metrics */}
      <div className="flex border-b border-border" style={{ height: "45%" }}>
        {/* Chart Area */}
        <CandlestickChart
          code={code}
          name={name}
          data={STOCK_PRICES[code] || []}
        />

        {/* Key Metrics */}
        <div className="flex-[2] p-4 flex flex-col">
          {/* Signal Badge */}
          <div className={`inline-flex items-center gap-2 self-start px-3 py-1.5 rounded-lg border text-sm font-bold mb-4 ${signal.bg}`}>
            <span>{signal.icon}</span> {signal.label}
          </div>

          {/* Metrics Grid */}
          <div className="grid grid-cols-2 gap-x-6 gap-y-3 flex-1">
            {report.metrics.map((m) => (
              <div key={m.name}>
                <div className="text-[10px] text-text-muted uppercase tracking-wider">{m.name}</div>
                <div className="text-base font-bold font-mono text-text-primary">{m.value}</div>
                <div className={`text-xs font-mono font-semibold ${m.change.startsWith("+") ? "text-positive" : m.change.startsWith("-") ? "text-negative" : "text-text-secondary"}`}>
                  {m.change}
                </div>
              </div>
            ))}
            <div>
              <div className="text-[10px] text-text-muted uppercase tracking-wider">EPS</div>
              <div className="text-base font-bold font-mono text-text-primary">2,042円</div>
              <div className="text-xs font-mono font-semibold text-positive">+199.9%</div>
            </div>
            <div>
              <div className="text-[10px] text-text-muted uppercase tracking-wider">自己資本比率</div>
              <div className="text-base font-bold font-mono text-text-primary">29.1%</div>
              <div className="text-xs font-mono font-semibold text-positive">+3.4pt</div>
            </div>
          </div>

          {/* Scores (Pro+) */}
          {report.scores && (
            <div className="grid grid-cols-4 gap-2 pt-3 border-t border-border-light mt-auto">
              {Object.entries(report.scores).map(([key, val]) => {
                const labels: Record<string, string> = { performance: "業績", financial: "財務", growth: "成長", risk: "リスク" };
                return (
                  <div key={key} className="text-center">
                    <div className="text-[9px] text-text-muted">{labels[key]}</div>
                    <div className="text-lg font-extrabold text-pro">{val}</div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {/* Bottom Section: Tabbed Data Panels */}
      <div className="flex-1 flex flex-col overflow-hidden">
        {/* Tab Headers */}
        <div className="flex border-b border-border bg-surface px-2">
          {DATA_TABS.map((tab) => (
            <button
              key={tab}
              onClick={() => setActiveTab(tab)}
              className={`px-4 py-2 text-xs font-medium transition-colors relative ${
                activeTab === tab
                  ? "text-accent"
                  : "text-text-muted hover:text-text-secondary"
              }`}
            >
              {tab}
              {activeTab === tab && (
                <div className="absolute bottom-0 left-2 right-2 h-0.5 bg-accent rounded-full" />
              )}
            </button>
          ))}
        </div>

        {/* Tab Content */}
        <div className="flex-1 overflow-y-auto p-4">
          {activeTab === "概要" && <OverviewTab report={report} />}
          {activeTab === "P&L" && <PLTab report={report} />}
          {activeTab === "セグメント" && <SegmentsTab report={report} />}
          {activeTab === "財政状態" && <BalanceSheetTab report={report} />}
          {activeTab === "テクニカル" && <TechnicalsTab report={report} />}
          {activeTab === "リスク" && <RiskTab report={report} />}
        </div>
      </div>
    </div>
  );
}

/* ---------- Tab Content Components ---------- */

function OverviewTab({ report }: { report: typeof REPORT_9984 }) {
  return (
    <div className="space-y-4 max-w-3xl">
      {/* Summary */}
      <div className="bg-surface-elevated rounded-xl p-4 border border-border">
        <p className="text-sm text-text-secondary leading-relaxed">{report.summary}</p>
      </div>

      {/* 5-Point Analysis */}
      <div className="space-y-3">
        {report.fivePointAnalysis.map((pt, i) => (
          <div key={i} className="bg-surface-elevated rounded-xl p-4 border border-border flex gap-3">
            <div className="shrink-0 w-7 h-7 rounded-full bg-accent/20 text-accent text-xs font-bold flex items-center justify-center mt-0.5">
              {i + 1}
            </div>
            <div className="flex-1">
              <div className="flex items-center gap-2 mb-1.5">
                <span className="text-sm font-bold text-text-primary">{pt.title}</span>
                <span className={`text-[10px] font-bold px-2 py-0.5 rounded ${TAG_COLORS[pt.tagColor] || TAG_COLORS.info}`}>
                  {pt.tag}
                </span>
              </div>
              <p className="text-xs text-text-secondary leading-relaxed">{pt.body}</p>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function PLTab({ report }: { report: typeof REPORT_9984 }) {
  return (
    <div className="max-w-2xl">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-[10px] text-text-muted border-b border-border uppercase tracking-wider">
            <th className="text-left py-2.5">項目</th>
            <th className="text-right py-2.5">前年同期</th>
            <th className="text-right py-2.5">当期</th>
            <th className="text-right py-2.5">変化率</th>
          </tr>
        </thead>
        <tbody>
          {report.plTable.map((row, i) => (
            <tr key={i} className={`border-b border-border-light ${row.highlight ? "bg-surface-elevated" : ""}`}>
              <td className={`py-2.5 text-xs ${row.highlight ? "font-bold text-text-primary" : "text-text-secondary"}`}>{row.item}</td>
              <td className="py-2.5 text-right font-mono text-xs text-text-muted">{row.prev}</td>
              <td className="py-2.5 text-right font-mono text-xs text-text-primary">{row.curr}</td>
              <td className={`py-2.5 text-right font-mono text-xs font-semibold ${row.change.startsWith("+") ? "text-positive" : row.change.startsWith("-") ? "text-negative" : "text-text-secondary"}`}>
                {row.change}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SegmentsTab({ report }: { report: typeof REPORT_9984 }) {
  return (
    <div className="max-w-2xl space-y-3">
      {report.segments.map((s, i) => (
        <div key={i} className="bg-surface-elevated rounded-xl p-4 border border-border flex items-center justify-between">
          <div>
            <div className="text-sm font-bold text-text-primary">{s.name}</div>
            <div className="text-xs text-text-muted mt-0.5">{s.detail}</div>
          </div>
          <div className={`text-sm font-bold font-mono shrink-0 ml-4 ${
            s.result.includes("増") || s.result.startsWith("+") ? "text-positive" :
            s.result.includes("減") || s.result.startsWith("-") ? "text-negative" : "text-text-primary"
          }`}>
            {s.result}
          </div>
        </div>
      ))}
    </div>
  );
}

function BalanceSheetTab({ report }: { report: typeof REPORT_9984 }) {
  return (
    <div className="max-w-2xl">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-[10px] text-text-muted border-b border-border uppercase tracking-wider">
            <th className="text-left py-2.5">項目</th>
            <th className="text-right py-2.5">前期末</th>
            <th className="text-right py-2.5">当期末</th>
            <th className="text-right py-2.5">変化</th>
          </tr>
        </thead>
        <tbody>
          {report.balanceSheet.items.map((row, i) => (
            <tr key={i} className="border-b border-border-light">
              <td className="py-2.5 text-xs text-text-secondary">{row.item}</td>
              <td className="py-2.5 text-right font-mono text-xs text-text-muted">{row.prev}</td>
              <td className="py-2.5 text-right font-mono text-xs text-text-primary">{row.curr}</td>
              <td className={`py-2.5 text-right font-mono text-xs font-semibold ${row.change.startsWith("+") ? "text-positive" : row.change.startsWith("-") ? "text-negative" : "text-text-secondary"}`}>
                {row.change}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function TechnicalsTab({ report }: { report: typeof REPORT_9984 }) {
  const t = report.technicals;
  const items = [
    { label: "直近終値", value: t.latestClose },
    { label: "25日MA", value: t.ma25 },
    { label: "75日MA", value: t.ma75 },
    { label: "RSI (14)", value: t.rsi },
    { label: "MACD", value: t.macd },
  ];
  return (
    <div className="max-w-md">
      <div className="grid grid-cols-3 gap-4">
        {items.map((item) => (
          <div key={item.label} className="bg-surface-elevated rounded-xl p-4 border border-border">
            <div className="text-[10px] text-text-muted uppercase tracking-wider">{item.label}</div>
            <div className="text-lg font-bold font-mono text-text-primary mt-1">{item.value}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

function RiskTab({ report }: { report: typeof REPORT_9984 }) {
  const levelConfig = {
    high: { label: "高リスク", color: "text-positive border-positive/30" },
    medium: { label: "中リスク", color: "text-neutral border-neutral/30" },
    low: { label: "低リスク", color: "text-info border-info/30" },
  };

  return (
    <div className="max-w-3xl grid md:grid-cols-2 gap-3">
      {report.riskMatrix.map((r, i) => {
        const config = levelConfig[r.level as keyof typeof levelConfig];
        return (
          <div key={i} className={`bg-surface-elevated rounded-xl p-4 border ${config.color}`}>
            <div className={`text-[10px] font-bold uppercase tracking-wider mb-1 ${config.color.split(" ")[0]}`}>
              {config.label}
            </div>
            <div className="text-sm font-bold text-text-primary">{r.title}</div>
            <div className="text-xs text-text-secondary mt-1 leading-relaxed">{r.desc}</div>
          </div>
        );
      })}
    </div>
  );
}
