import { useState } from "react";
import { createPortal } from "react-dom";
import { useAuth } from "../../context/AuthContext";
import { apiClient, ApiError } from "../../utils";

type DetailShape = {
  code?: string;
  message?: string;
  required_tier?: string;
  current_tier?: string;
  kind?: string;
};

export function PaywallModal() {
  const { paywallModal, closePaywallModal, user, openLoginModal } = useAuth();
  const [plan, setPlan] = useState<"monthly" | "yearly">("monthly");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!paywallModal.open) return null;
  const detail = paywallModal.detail as DetailShape | null;

  const onSubscribe = async () => {
    if (!user) { closePaywallModal(); openLoginModal("signup"); return; }
    setBusy(true); setErr(null);
    try {
      const res = await apiClient<{ url: string }>("/api/billing/checkout", {
        method: "POST",
        body: JSON.stringify({ plan }),
      });
      window.location.assign(res.url);
    } catch (e) {
      if (e instanceof ApiError) {
        const code = (e.detail as { code?: string } | null)?.code;
        if (code === "stripe_not_configured") {
          setErr("決済機能はまもなくご利用いただけます。もうしばらくお待ちください。");
        } else {
          setErr("決済処理を開始できませんでした。時間をおいて再度お試しください。");
        }
      } else {
        setErr("決済処理を開始できませんでした。時間をおいて再度お試しください。");
      }
      setBusy(false);
    }
  };

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40" onClick={closePaywallModal}>
      <div
        className="w-full max-w-md bg-surface border-2 border-text-primary rounded-sm shadow-xl p-8 mx-4"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between mb-5">
          <h2 className="text-2xl font-serif">プレミアムプラン</h2>
          <button
            type="button"
            onClick={closePaywallModal}
            className="text-text-muted hover:text-text-primary text-2xl leading-none px-2"
            aria-label="閉じる"
          >
            ×
          </button>
        </div>

        <p className="text-sm text-text-secondary mb-5 leading-relaxed">
          {detail?.message || "このコンテンツの閲覧にはサブスクリプションが必要です。"}
        </p>

        <div className="space-y-2 mb-5">
          <button
            type="button"
            onClick={() => setPlan("monthly")}
            className={`w-full text-left px-4 py-3 border-2 rounded-sm transition ${plan === "monthly" ? "border-accent bg-accent-light" : "border-border hover:border-text-muted"}`}
          >
            <div className="flex items-baseline justify-between">
              <div className="font-medium">月額プラン</div>
              <div className="font-serif text-lg"><span className="text-xs">¥</span>1,980<span className="text-xs text-text-muted">/月</span></div>
            </div>
            <div className="text-[11px] text-text-muted mt-0.5">初回7日間無料</div>
          </button>
          <button
            type="button"
            onClick={() => setPlan("yearly")}
            className={`w-full text-left px-4 py-3 border-2 rounded-sm transition ${plan === "yearly" ? "border-accent bg-accent-light" : "border-border hover:border-text-muted"}`}
          >
            <div className="flex items-baseline justify-between">
              <div className="font-medium">年額プラン <span className="text-[10px] text-positive font-normal">2ヶ月分お得</span></div>
              <div className="font-serif text-lg"><span className="text-xs">¥</span>19,800<span className="text-xs text-text-muted">/年</span></div>
            </div>
            <div className="text-[11px] text-text-muted mt-0.5">初回7日間無料</div>
          </button>
        </div>

        <ul className="text-xs text-text-secondary space-y-1.5 mb-5">
          <li>✓ Rapid Rating 無制限</li>
          <li>✓ Deep Research 月10回</li>
          <li>✓ プレミアムレポート全文閲覧</li>
          <li>✓ ウォッチリスト最大50銘柄</li>
        </ul>

        {err && (
          <div className="text-sm text-negative bg-negative/5 border border-negative/20 px-3 py-2 rounded-sm mb-4">
            {err}
          </div>
        )}

        <button
          type="button"
          onClick={onSubscribe}
          disabled={busy}
          className="w-full bg-accent text-white py-2.5 rounded-sm font-medium hover:bg-accent/90 disabled:opacity-50"
        >
          {busy ? "処理中..." : user ? "7日間無料で始める" : "登録して始める"}
        </button>

        <p className="mt-4 text-[10px] text-text-muted leading-relaxed">
          ※ 価格は税込（内税）です。初回7日間は無料、以降は自動的に有料プランに更新されます。いつでもキャンセル可能です。
          本サービスは情報提供を目的としたものであり、投資助言業ではありません。
        </p>
      </div>
    </div>,
    document.body,
  );
}
