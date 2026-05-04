import { useEffect, useState } from "react";
import { useAuth, type Subscription } from "../../context/AuthContext";
import { apiClient } from "../../utils";

export function BillingSuccess({ onHome }: { onHome: () => void }) {
  const { refresh } = useAuth();
  const [status, setStatus] = useState<"waiting" | "ready" | "timeout">("waiting");
  const [sub, setSub] = useState<Subscription | null>(null);

  useEffect(() => {
    let cancelled = false;
    let attempts = 0;
    const maxAttempts = 10;
    const poll = async () => {
      attempts++;
      try {
        const s = await apiClient<Subscription>("/api/billing/me");
        if (s && s.status) {
          if (cancelled) return;
          setSub(s);
          setStatus("ready");
          refresh();
          return;
        }
      } catch {}
      if (cancelled) return;
      if (attempts >= maxAttempts) setStatus("timeout");
      else setTimeout(poll, 1500);
    };
    poll();
    return () => { cancelled = true; };
  }, [refresh]);

  return (
    <div className="max-w-md mx-auto px-4 py-16 text-center">
      {status === "waiting" && (
        <>
          <div className="text-4xl mb-4">⏳</div>
          <h1 className="text-xl font-serif mb-2">決済を処理しています...</h1>
          <p className="text-sm text-text-muted">
            しばらくお待ちください。サブスクリプションを反映しています。
          </p>
        </>
      )}
      {status === "ready" && (
        <>
          <div className="text-4xl mb-4">✓</div>
          <h1 className="text-xl font-serif mb-2">ご加入ありがとうございます</h1>
          <p className="text-sm text-text-secondary mb-1">
            {sub?.status === "trialing" ? "7日間の無料トライアルが開始しました。" : "サブスクリプションが有効になりました。"}
          </p>
          <p className="text-xs text-text-muted mb-6">
            すべての機能をご利用いただけます。
          </p>
          <button
            onClick={onHome}
            className="px-5 py-2.5 bg-accent text-white text-sm rounded-sm hover:bg-accent/90"
          >
            ホームへ戻る
          </button>
        </>
      )}
      {status === "timeout" && (
        <>
          <div className="text-4xl mb-4">⚠️</div>
          <h1 className="text-xl font-serif mb-2">反映まで少しお時間がかかっています</h1>
          <p className="text-sm text-text-muted mb-6">
            決済は完了しています。マイページで状況をご確認ください。
          </p>
          <button
            onClick={onHome}
            className="px-5 py-2.5 bg-accent text-white text-sm rounded-sm hover:bg-accent/90"
          >
            ホームへ戻る
          </button>
        </>
      )}
    </div>
  );
}
