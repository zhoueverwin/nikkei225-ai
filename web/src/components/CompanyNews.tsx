import { useEffect, useState } from "react";

type NewsItem = {
  title: string;
  link: string;
  source: string;
  publishedAt: string;
  snippet: string;
  sourceType?: "google" | "yahoo_finance" | "jp_business" | "cached";
};

const SOURCE_TYPE_BADGE: Record<string, { label: string; color: string }> = {
  yahoo_finance: { label: "Yahoo!ファイナンス", color: "bg-purple-50 text-purple-700" },
  jp_business: { label: "JPビジネス", color: "bg-blue-50 text-blue-700" },
  google: { label: "ニュース", color: "bg-gray-50 text-gray-600" },
};

type Props = { code: string };

function formatDate(pubDate: string): string {
  if (!pubDate) return "";
  try {
    const d = new Date(pubDate);
    if (isNaN(d.getTime())) return pubDate;

    const now = new Date();
    const diffMs = now.getTime() - d.getTime();
    const diffHours = diffMs / (1000 * 60 * 60);
    const diffDays = diffHours / 24;

    if (diffHours < 1) return "1時間以内";
    if (diffHours < 24) return `${Math.floor(diffHours)}時間前`;
    if (diffDays < 7) return `${Math.floor(diffDays)}日前`;
    return `${d.getMonth() + 1}/${d.getDate()}`;
  } catch {
    return pubDate;
  }
}

export default function CompanyNews({ code }: Props) {
  const [items, setItems] = useState<NewsItem[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    fetch(`/api/news/${code}?limit=10`)
      .then(r => r.json())
      .then(d => {
        setItems(Array.isArray(d) ? d : []);
        setLoading(false);
      })
      .catch(() => {
        setItems([]);
        setLoading(false);
      });
  }, [code]);

  return (
    <div className="bg-bg border border-border-light rounded-lg overflow-hidden mb-3">
      <div className="px-3 py-2 bg-surface border-b border-border-light flex items-center justify-between">
        <span className="text-[10px] text-accent font-medium uppercase tracking-wider">最新ニュース</span>
        <span className="text-[9px] text-text-muted">出典: Google News + Yahoo!ファイナンス + JPビジネス</span>
      </div>

      {loading ? (
        <div className="p-3 space-y-2">
          {[1, 2, 3].map(i => (
            <div key={i} className="space-y-1">
              <div className="h-3 bg-border-light rounded animate-pulse w-3/4" />
              <div className="h-2 bg-border-light rounded animate-pulse w-1/3" />
            </div>
          ))}
        </div>
      ) : items.length === 0 ? (
        <div className="p-4 text-center text-[11px] text-text-muted">
          関連ニュースが見つかりませんでした
        </div>
      ) : (
        <ul className="divide-y divide-border-light">
          {items.map((item, i) => (
            <li key={i}>
              <a
                href={item.link}
                target="_blank"
                rel="noopener noreferrer"
                className="block px-3 py-2 hover:bg-surface transition-colors duration-100 focus-visible:ring-2 focus-visible:ring-accent"
              >
                <div className="flex items-start gap-2">
                  <span className="text-[10px] text-text-muted flex-shrink-0 mt-0.5 font-mono w-12">
                    {formatDate(item.publishedAt)}
                  </span>
                  <div className="flex-1 min-w-0">
                    <h4 className="text-[12px] font-medium text-text-primary leading-snug line-clamp-2 hover:text-accent">
                      {item.title}
                    </h4>
                    {item.snippet && (
                      <p className="text-[10px] text-text-muted leading-snug line-clamp-1 mt-0.5">
                        {item.snippet}
                      </p>
                    )}
                    <div className="flex items-center gap-1.5 mt-1 flex-wrap">
                      {item.sourceType && SOURCE_TYPE_BADGE[item.sourceType] && (
                        <span className={`text-[8px] px-1 py-0.5 rounded font-medium ${SOURCE_TYPE_BADGE[item.sourceType].color}`}>
                          {SOURCE_TYPE_BADGE[item.sourceType].label}
                        </span>
                      )}
                      <span className="text-[9px] text-text-muted">{item.source}</span>
                      <span className="text-[9px] text-accent ml-auto">外部リンク →</span>
                    </div>
                  </div>
                </div>
              </a>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
