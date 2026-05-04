import { useEffect, useState } from "react";
import { useAuth, type Subscription } from "../../context/AuthContext";
import { apiClient, ApiError } from "../../utils";

export function AccountPage({ onBack }: { onBack: () => void }) {
  const { user, signOut } = useAuth();
  const [sub, setSub] = useState<Subscription | null>(null);
  const [loading, setLoading] = useState(true);
  const [portalBusy, setPortalBusy] = useState(false);
  const [portalErr, setPortalErr] = useState<string | null>(null);

  useEffect(() => {
    if (!user) { setLoading(false); return; }
    apiClient<Subscription>("/api/billing/me")
      .then((s) => setSub(s))
      .catch(() => setSub(null))
      .finally(() => setLoading(false));
  }, [user]);

  if (!user) {
    return (
      <div className="max-w-3xl mx-auto px-4 py-16 text-center">
        <p className="text-text-secondary mb-4">ログインが必要です</p>
        <button onClick={onBack} className="px-4 py-2 bg-accent text-white text-sm rounded-sm">戻る</button>
      </div>
    );
  }

  const openPortal = async () => {
    setPortalBusy(true); setPortalErr(null);
    try {
      const res = await apiClient<{ url: string }>("/api/billing/portal", { method: "POST" });
      window.location.assign(res.url);
    } catch (e) {
      if (e instanceof ApiError) {
        const code = (e.detail as { code?: string } | null)?.code;
        if (code === "no_customer") setPortalErr("まだサブスクリプションがありません。");
        else if (code === "stripe_not_configured") setPortalErr("決済機能は準備中です。");
        else setPortalErr("ポータルを開けませんでした。");
      } else setPortalErr("ポータルを開けませんでした。");
      setPortalBusy(false);
    }
  };

  const statusLabel = (s: string | null | undefined) => {
    switch (s) {
      case "trialing": return "トライアル期間中";
      case "active": return "有効";
      case "past_due": return "お支払い確認中";
      case "canceled": return "解約済み";
      case null:
      case undefined: return "未契約";
      default: return s;
    }
  };

  const fmt = (s: string | null | undefined) => {
    if (!s) return "—";
    const d = new Date(s);
    return d.toLocaleDateString("ja-JP", { year: "numeric", month: "long", day: "numeric" });
  };

  return (
    <div className="max-w-3xl mx-auto px-4 py-8">
      <button onClick={onBack} className="text-xs text-text-muted hover:text-text-primary mb-4">
        ← 戻る
      </button>

      <h1 className="text-2xl font-serif mb-1">マイページ</h1>
      <p className="text-xs text-text-muted mb-8">{user.email}</p>

      <section className="bg-surface border border-border rounded-sm p-6 mb-6">
        <h2 className="text-sm font-medium text-text-secondary mb-4">アカウント情報</h2>
        <dl className="grid grid-cols-2 gap-y-3 text-sm">
          <dt className="text-text-muted">お名前</dt>
          <dd>{user.name || "—"}</dd>
          <dt className="text-text-muted">メールアドレス</dt>
          <dd>
            {user.email}
            {user.email_verified ? (
              <span className="ml-2 text-[10px] text-positive">✓ 認証済み</span>
            ) : (
              <span className="ml-2 text-[10px] text-text-muted">未認証</span>
            )}
          </dd>
          <dt className="text-text-muted">ログイン方法</dt>
          <dd>{user.auth_provider === "google" ? "Google" : "メール / パスワード"}</dd>
          <dt className="text-text-muted">プラン</dt>
          <dd>
            {user.tier === "pro" ? "Pro" : user.tier === "trial" ? "トライアル" : "無料プラン"}
          </dd>
        </dl>
      </section>

      <section className="bg-surface border border-border rounded-sm p-6 mb-6">
        <h2 className="text-sm font-medium text-text-secondary mb-4">サブスクリプション</h2>
        {loading ? (
          <p className="text-xs text-text-muted">読み込み中...</p>
        ) : sub && sub.status ? (
          <div className="space-y-3">
            <dl className="grid grid-cols-2 gap-y-3 text-sm">
              <dt className="text-text-muted">ステータス</dt>
              <dd>{statusLabel(sub.status)}</dd>
              <dt className="text-text-muted">次回更新日</dt>
              <dd>{fmt(sub.current_period_end)}</dd>
              {sub.trial_end && (
                <>
                  <dt className="text-text-muted">トライアル終了日</dt>
                  <dd>{fmt(sub.trial_end)}</dd>
                </>
              )}
              {sub.cancel_at_period_end && (
                <>
                  <dt className="text-text-muted">解約予定</dt>
                  <dd className="text-negative">次回更新日に解約されます</dd>
                </>
              )}
            </dl>
            <div className="pt-2">
              <button
                onClick={openPortal}
                disabled={portalBusy}
                className="px-4 py-2 bg-text-primary text-surface text-xs rounded-sm hover:opacity-90 disabled:opacity-50"
              >
                {portalBusy ? "読み込み中..." : "プランを管理する"}
              </button>
              {portalErr && <p className="text-xs text-negative mt-2">{portalErr}</p>}
            </div>
          </div>
        ) : (
          <div>
            <p className="text-sm text-text-secondary mb-3">
              まだサブスクリプションにご加入いただいていません。
            </p>
            <p className="text-xs text-text-muted leading-relaxed">
              プレミアムプランに加入すると、Deep Research レポートの生成、Rapid Rating 無制限、プレミアムレポート全文閲覧などがご利用いただけます。
            </p>
          </div>
        )}
      </section>

      <section className="bg-surface border border-border rounded-sm p-6">
        <h2 className="text-sm font-medium text-text-secondary mb-4">その他</h2>
        <button
          onClick={() => signOut().then(onBack)}
          className="px-4 py-2 text-xs border border-border rounded-sm hover:bg-bg"
        >
          ログアウト
        </button>
      </section>
    </div>
  );
}
