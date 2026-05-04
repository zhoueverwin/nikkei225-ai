import { useState, useEffect, useRef } from "react";
import type { ReportData } from "../../types";
import { changeColor } from "../../utils";
import AgentReport from "../AgentReport";
import EdinetSection from "../EdinetSection";
import BalanceSheetVisual from "../BalanceSheetVisual";
import CashFlowDiagnostic from "../CashFlowDiagnostic";
import { PerformanceDashboard, FinancialPositionDashboard } from "../FinancialDashboard";
import QuickStatStrip from "./QuickStatStrip";
import PerformanceSnapshot from "./PerformanceSnapshot";
import AIInsightCard from "./AIInsightCard";
import SectionHeader from "./SectionHeader";
import BusinessOverview from "./BusinessOverview";

type Props = {
  report: ReportData;
  onOpenAI: () => void;
};

type Anchor = { id: string; label: string };

export default function CompanyOverview({ report, onOpenAI }: Props) {
  const rd = report.report;
  const hist = report.finHistory || [];
  const latest = hist.length ? hist[hist.length - 1] : null;
  const hasCF = hist.some(h => h.operatingCF != null);

  // Anchor nav — "事業" is first since "what does this company do" is the framing question
  const anchors: Anchor[] = [
    { id: "business", label: "事業" },
    ...(hist.length > 0 ? [{ id: "snapshot", label: "業績" }] : []),
    ...(rd.plTable && rd.plTable.length > 0 ? [{ id: "pl", label: "損益" }] : []),
    ...(hist.length > 0 ? [{ id: "trends", label: "推移" }] : []),
    ...(latest ? [{ id: "health", label: "財務体質" }] : []),
    ...((hist.length > 0 || report.edinet) ? [{ id: "metrics", label: "財務指標" }] : []),
    ...(report.edinet ? [{ id: "info", label: "企業情報" }] : []),
  ];

  const [activeAnchor, setActiveAnchor] = useState<string>(anchors[0]?.id || "");
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onScroll = () => {
      for (let i = anchors.length - 1; i >= 0; i--) {
        const el = document.getElementById(anchors[i].id);
        if (el && el.getBoundingClientRect().top < 140) {
          setActiveAnchor(anchors[i].id);
          return;
        }
      }
      if (anchors[0]) setActiveAnchor(anchors[0].id);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, [anchors.length]);

  const jumpTo = (id: string) => {
    const el = document.getElementById(id);
    if (el) {
      const top = el.getBoundingClientRect().top + window.scrollY - 100;
      window.scrollTo({ top, behavior: "smooth" });
    }
  };

  return (
    <div ref={containerRef}>
      {/* Quick stat strip */}
      <QuickStatStrip report={report} />

      {/* AI insight card */}
      <AIInsightCard
        summary={rd.summary}
        signal={rd.signal}
        riskFlags={rd.riskFlags}
        onOpenAI={onOpenAI}
      />

      {/* Premium AI reports */}
      <AgentReport code={report.code} name={report.name} />

      {/* Anchor nav — sticky, jumps to section */}
      {anchors.length > 1 && (
        <div className="sticky top-0 z-10 -mx-4 px-4 py-1.5 bg-bg/95 backdrop-blur border-b border-border-light flex gap-1 overflow-x-auto scrollbar-hide my-2">
          {anchors.map(a => (
            <button
              key={a.id}
              onClick={() => jumpTo(a.id)}
              className={`px-2.5 py-1 text-[10px] whitespace-nowrap rounded transition-colors ${
                activeAnchor === a.id
                  ? "bg-[#1A1A1A] text-white font-semibold"
                  : "text-text-muted hover:bg-surface-hover"
              }`}
            >
              {a.label}
            </button>
          ))}
        </div>
      )}

      {/* Business overview — what the company does + 5yr revenue/profit trend */}
      <section id="business" className="scroll-mt-24">
        <SectionHeader title="事業概要" subtitle="事業内容 + 5年推移（売上・利益）" />
        <BusinessOverview code={report.code} />
      </section>

      {/* Performance snapshot */}
      {hist.length > 0 && (
        <section id="snapshot" className="scroll-mt-24">
          <SectionHeader title="業績スナップショット" subtitle="最新期のキーメトリクス + トレンド" />
          <PerformanceSnapshot finHistory={hist} stockReaction={report.stockReaction} />
        </section>
      )}

      {/* P&L table */}
      {rd.plTable && rd.plTable.length > 0 && (
        <section id="pl" className="scroll-mt-24">
          <SectionHeader title="損益計算書" subtitle="前年同期との比較" />
          <div className="bg-surface border border-border-light rounded overflow-hidden">
            <table className="table-shikiho w-full">
              <thead>
                <tr><th>項目</th><th>前年同期</th><th>当期</th><th>変化率</th></tr>
              </thead>
              <tbody>
                {rd.plTable.map((row, i) => (
                  <tr key={i} className={row.highlight ? "bg-[#FAFAF8] font-semibold" : ""}>
                    <td className="font-sans">{row.item}</td>
                    <td className="text-text-muted">{row.prev}</td>
                    <td>{row.curr}</td>
                    <td className={changeColor(row.change)}>{row.change}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Performance charts */}
      {hist.length > 0 && (
        <section id="trends" className="scroll-mt-24">
          <SectionHeader title="業績推移" subtitle="売上・利益・EPS・配当の年次チャート" />
          <PerformanceDashboard finHistory={hist} />
        </section>
      )}

      {/* Financial health */}
      {latest && (
        <section id="health" className="scroll-mt-24">
          <SectionHeader title="財務体質" subtitle="バランスシート構成 & キャッシュフロー診断" />
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <BalanceSheetVisual
              totalAssets={latest.totalAssets}
              equity={latest.equity}
              equityRatio={latest.equityRatio}
            />
            {hasCF && (
              <CashFlowDiagnostic
                operatingCF={latest.operatingCF}
                investingCF={latest.investingCF}
                financingCF={latest.financingCF}
                fcf={latest.fcf}
                period={latest.period}
              />
            )}
          </div>
        </section>
      )}

      {/* Financial metric dashboard */}
      {(hist.length > 0 || report.edinet) && (
        <section id="metrics" className="scroll-mt-24">
          <SectionHeader title="財務指標" subtitle="CF・自己資本比率・ROE・総資産等の年次推移" />
          <FinancialPositionDashboard finHistory={hist} edinet={report.edinet} />
        </section>
      )}

      {/* Company info */}
      {report.edinet && (
        <section id="info" className="scroll-mt-24">
          <SectionHeader title="企業情報" subtitle="有価証券報告書による定性情報" />
          <EdinetSection data={report.edinet} />
        </section>
      )}
    </div>
  );
}
