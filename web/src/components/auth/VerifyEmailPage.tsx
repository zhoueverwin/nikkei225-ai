import { useEffect, useState } from "react";
import { apiClient, ApiError } from "../../utils";
import { useAuth } from "../../context/AuthContext";

export function VerifyEmailPage({ token, onHome }: { token: string; onHome: () => void }) {
  const { refresh } = useAuth();
  const [state, setState] = useState<"pending" | "ok" | "already" | "error">("pending");

  useEffect(() => {
    apiClient<{ ok: true; already_verified?: boolean }>(
      `/api/auth/verify?token=${encodeURIComponent(token)}`,
    )
      .then((r) => {
        setState(r.already_verified ? "already" : "ok");
        refresh();
      })
      .catch((e) => {
        if (e instanceof ApiError) setState("error");
        else setState("error");
      });
  }, [token, refresh]);

  return (
    <div className="max-w-md mx-auto px-4 py-16 text-center">
      {state === "pending" && <p className="text-sm text-text-muted">確認中...</p>}
      {(state === "ok" || state === "already") && (
        <>
          <div className="text-4xl mb-4">✓</div>
          <h1 className="text-xl font-serif mb-2">
            {state === "already" ? "認証済みです" : "メールアドレスを確認しました"}
          </h1>
          <button
            onClick={onHome}
            className="mt-4 px-5 py-2.5 bg-accent text-white text-sm rounded-sm hover:bg-accent/90"
          >
            ホームへ戻る
          </button>
        </>
      )}
      {state === "error" && (
        <>
          <div className="text-4xl mb-4">⚠️</div>
          <h1 className="text-xl font-serif mb-2">リンクが無効または期限切れです</h1>
          <p className="text-sm text-text-muted mb-6">
            新しい確認メールをリクエストしてください。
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
