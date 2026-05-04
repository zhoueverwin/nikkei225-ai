import { useState, useEffect } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { ResearchReport } from "../types";
import { API, TYPE_LABEL } from "../utils";
import { useAuth } from "../context/AuthContext";
import { FIEADisclaimer } from "./compliance/FIEADisclaimer";

export default function ResearchReportView({ reportId, onBack }: {
  reportId: string;
  onBack: () => void;
  onUnlocked?: () => void;
}) {
  const { user, openLoginModal, openPaywallModal } = useAuth();
  const [report, setReport] = useState<ResearchReport | null>(null);

  useEffect(() => {
    fetch(`${API}/api/premium/${reportId}`, { credentials: "include" })
      .then(r => r.json())
      .then(setReport)
      .catch(() => setReport(null));
  }, [reportId]);

  function subscribe() {
    if (!user) openLoginModal("signup");
    else openPaywallModal();
  }

  if (!report) {
    return (
      <main className="max-w-3xl mx-auto px-4 py-8 text-center">
        <p className="text-[13px] text-text-muted">読み込み中...</p>
      </main>
    );
  }

  return (
    <main className="max-w-3xl mx-auto px-4 py-4">
      <button onClick={onBack} className="text-[11px] text-accent hover:underline mb-3">
        ← AI研究レポート一覧に戻る
      </button>

      <div className="mb-4 pb-4 border-b-2 border-[#1A1A1A]">
        <div className="flex items-center gap-2 mb-2">
          <span className="text-[10px] text-accent bg-accent-light px-2 py-0.5 font-medium">
            {TYPE_LABEL[report.type] || report.type}
          </span>
          {report.code && <span className="font-mono text-[11px] text-text-muted">{report.code}</span>}
          {report.companyName && <span className="text-[11px] text-text-secondary">{report.companyName}</span>}
        </div>
        <h1 className="text-base font-bold font-display leading-snug">{report.title}</h1>
        <div className="flex items-center gap-3 text-[11px] text-text-muted mt-3">
          <span>{report.author}</span>
          <span className="font-mono">{report.publishedAt.slice(0, 10)}</span>
          {report.tags.map(t => (
            <span key={t} className="bg-surface px-1.5 py-0.5">#{t}</span>
          ))}
        </div>
      </div>

      {report.unlocked && report.content ? (
        <>
          <article className="prose-sm max-w-none">
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              components={{
                h1: ({ children }) => <h1 className="text-base font-bold mt-4 mb-2">{children}</h1>,
                h2: ({ children }) => <h2 className="text-sm font-semibold mt-4 mb-2 text-accent">{children}</h2>,
                h3: ({ children }) => <h3 className="text-xs font-semibold mt-3 mb-1">{children}</h3>,
                p: ({ children }) => <p className="text-[13px] text-text-secondary leading-relaxed mb-3">{children}</p>,
                li: ({ children }) => <li className="text-[13px] text-text-secondary leading-relaxed mb-1">{children}</li>,
                strong: ({ children }) => <strong className="font-semibold text-text-primary">{children}</strong>,
                table: ({ children }) => <table className="table-shikiho w-full my-3">{children}</table>,
                td: ({ children }) => <td>{children}</td>,
                th: ({ children }) => <th>{children}</th>,
                hr: () => <hr className="my-4 border-border-light" />,
              }}
            >
              {report.content}
            </ReactMarkdown>
          </article>
          <FIEADisclaimer />
        </>
      ) : (
        <>
          {report.preview && (
            <div className="mb-6">
              <p className="text-[13px] text-text-secondary leading-relaxed">{report.preview}</p>
              <div className="h-12 bg-gradient-to-b from-transparent to-bg -mt-12 relative pointer-events-none" />
            </div>
          )}

          <div className="border-2 border-border p-6 text-center">
            <h3 className="text-sm font-semibold mb-1">続きを読むにはサブスクリプションにご加入ください</h3>
            <p className="text-[11px] text-text-muted mb-4 leading-relaxed">
              AI分析による詳細レポート全文（章立て・データ表・結論を含む）。プレミアムプランで全レポートを無制限に閲覧できます。
            </p>
            <button
              onClick={subscribe}
              className="px-6 py-2.5 bg-accent text-white text-sm font-medium hover:bg-accent/90"
            >
              プレミアムプランに登録する
            </button>
            <p className="text-[10px] text-text-muted mt-3">¥1,980/月 税込・7日間無料トライアル</p>
          </div>
          <FIEADisclaimer />
        </>
      )}
    </main>
  );
}
