import { useState } from "react";
import { apiClient, ApiError } from "../../utils";

export function ResetPasswordPage({ token, onHome }: { token: string; onHome: () => void }) {
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr(null);
    if (password !== confirm) { setErr("パスワードが一致しません"); return; }
    if (password.length < 8) { setErr("パスワードは8文字以上で入力してください"); return; }
    setBusy(true);
    try {
      await apiClient("/api/auth/reset", {
        method: "POST",
        body: JSON.stringify({ token, password }),
      });
      setDone(true);
    } catch (e) {
      if (e instanceof ApiError) {
        const code = (e.detail as { code?: string } | null)?.code;
        if (code === "invalid_or_expired_token") setErr("リンクが無効または期限切れです");
        else if (code === "token_already_used") setErr("このリンクは既に使用されています");
        else setErr("パスワード更新に失敗しました");
      } else setErr("パスワード更新に失敗しました");
      setBusy(false);
    }
  };

  if (done) {
    return (
      <div className="max-w-md mx-auto px-4 py-16 text-center">
        <div className="text-4xl mb-4">✓</div>
        <h1 className="text-xl font-serif mb-2">パスワードを更新しました</h1>
        <p className="text-sm text-text-muted mb-6">新しいパスワードでログインしてください。</p>
        <button
          onClick={onHome}
          className="px-5 py-2.5 bg-accent text-white text-sm rounded-sm hover:bg-accent/90"
        >
          ホームへ戻る
        </button>
      </div>
    );
  }

  return (
    <div className="max-w-md mx-auto px-4 py-16">
      <h1 className="text-xl font-serif mb-6 text-center">パスワード再設定</h1>
      <form onSubmit={onSubmit} className="space-y-4">
        <div>
          <label className="block text-xs text-text-muted mb-1">新しいパスワード（8文字以上）</label>
          <input
            type="password"
            required minLength={8}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="w-full px-3 py-2 border border-border rounded-sm bg-bg text-text-primary focus:outline-none focus:border-accent"
          />
        </div>
        <div>
          <label className="block text-xs text-text-muted mb-1">確認のためもう一度</label>
          <input
            type="password"
            required minLength={8}
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            className="w-full px-3 py-2 border border-border rounded-sm bg-bg text-text-primary focus:outline-none focus:border-accent"
          />
        </div>
        {err && (
          <div className="text-sm text-negative bg-negative/5 border border-negative/20 px-3 py-2 rounded-sm">
            {err}
          </div>
        )}
        <button
          type="submit"
          disabled={busy}
          className="w-full bg-accent text-white py-2.5 rounded-sm font-medium hover:bg-accent/90 disabled:opacity-50"
        >
          {busy ? "処理中..." : "パスワードを更新"}
        </button>
      </form>
    </div>
  );
}
