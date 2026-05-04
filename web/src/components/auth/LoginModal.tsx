import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { useAuth } from "../../context/AuthContext";
import { ApiError } from "../../utils";

export function LoginModal() {
  const { loginModal, closeLoginModal, signIn, signUp } = useAuth();
  const [mode, setMode] = useState<"login" | "signup">(loginModal.mode);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => setMode(loginModal.mode), [loginModal.mode, loginModal.open]);
  useEffect(() => {
    if (!loginModal.open) { setErr(null); setBusy(false); setPassword(""); }
  }, [loginModal.open]);

  if (!loginModal.open) return null;

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr(null);
    setBusy(true);
    try {
      if (mode === "signup") await signUp(email.trim(), password, name.trim() || undefined);
      else await signIn(email.trim(), password);
      closeLoginModal();
    } catch (e) {
      if (e instanceof ApiError) {
        const code = (e.detail as { code?: string } | null)?.code;
        if (code === "invalid_credentials") setErr("メールアドレスまたはパスワードが正しくありません");
        else if (code === "email_taken") setErr("このメールアドレスは既に登録されています");
        else if (code === "invalid_email") setErr("メールアドレスの形式が正しくありません");
        else setErr("エラーが発生しました。時間をおいて再度お試しください。");
      } else {
        setErr("エラーが発生しました。時間をおいて再度お試しください。");
      }
    } finally {
      setBusy(false);
    }
  };

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40" onClick={closeLoginModal}>
      <div
        className="w-full max-w-md bg-surface border-2 border-text-primary rounded-sm shadow-xl p-8 mx-4"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between mb-6">
          <h2 className="text-2xl font-serif">
            {mode === "signup" ? "アカウント作成" : "ログイン"}
          </h2>
          <button
            type="button"
            onClick={closeLoginModal}
            className="text-text-muted hover:text-text-primary text-2xl leading-none px-2"
            aria-label="閉じる"
          >
            ×
          </button>
        </div>

        <div className="flex gap-1 mb-6 text-sm">
          <button
            type="button"
            onClick={() => setMode("login")}
            className={`px-3 py-1.5 rounded-sm ${mode === "login" ? "bg-text-primary text-surface" : "bg-bg text-text-secondary"}`}
          >ログイン</button>
          <button
            type="button"
            onClick={() => setMode("signup")}
            className={`px-3 py-1.5 rounded-sm ${mode === "signup" ? "bg-text-primary text-surface" : "bg-bg text-text-secondary"}`}
          >新規登録</button>
        </div>

        <form onSubmit={onSubmit} className="space-y-4">
          {mode === "signup" && (
            <div>
              <label className="block text-xs text-text-muted mb-1">お名前（任意）</label>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full px-3 py-2 border border-border rounded-sm bg-bg text-text-primary focus:outline-none focus:border-accent"
                maxLength={100}
              />
            </div>
          )}
          <div>
            <label className="block text-xs text-text-muted mb-1">メールアドレス</label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="w-full px-3 py-2 border border-border rounded-sm bg-bg text-text-primary focus:outline-none focus:border-accent"
              autoComplete={mode === "signup" ? "email" : "username"}
            />
          </div>
          <div>
            <label className="block text-xs text-text-muted mb-1">
              パスワード {mode === "signup" && <span className="text-text-muted">（8文字以上）</span>}
            </label>
            <input
              type="password"
              required
              minLength={mode === "signup" ? 8 : 1}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full px-3 py-2 border border-border rounded-sm bg-bg text-text-primary focus:outline-none focus:border-accent"
              autoComplete={mode === "signup" ? "new-password" : "current-password"}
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
            {busy ? "処理中..." : (mode === "signup" ? "登録してはじめる" : "ログイン")}
          </button>

          {mode === "login" && (
            <div className="text-center text-xs text-text-muted pt-2">
              <button
                type="button"
                className="hover:text-text-primary underline"
                onClick={() => { /* TODO: /auth/forgot flow */ alert("パスワード再設定は準備中です"); }}
              >
                パスワードをお忘れですか？
              </button>
            </div>
          )}
        </form>

        <div className="mt-6 pt-5 border-t border-border text-[11px] text-text-muted leading-relaxed">
          ご登録いただくと、<a className="underline" href="/terms" target="_blank">利用規約</a>および
          <a className="underline" href="/privacy" target="_blank">プライバシーポリシー</a>に同意いただいたものとみなします。
        </div>
      </div>
    </div>,
    document.body,
  );
}
