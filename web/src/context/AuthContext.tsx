import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { apiClient, setApiAuthHooks } from "../utils";

export type User = {
  id: string;
  email: string;
  name: string | null;
  tier: "free" | "trial" | "pro";
  role: "user" | "admin" | "disputed";
  email_verified: boolean;
  auth_provider: "password" | "google";
};

export type Subscription = {
  status: string | null;
  price_id: string | null;
  current_period_end: string | null;
  trial_end: string | null;
  cancel_at_period_end: boolean;
};

type LoginModalMode = "login" | "signup";

type AuthContextShape = {
  user: User | null;
  isLoading: boolean;
  refresh: () => Promise<void>;
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (email: string, password: string, name?: string) => Promise<void>;
  signOut: () => Promise<void>;
  openLoginModal: (mode?: LoginModalMode) => void;
  closeLoginModal: () => void;
  loginModal: { open: boolean; mode: LoginModalMode };
  openPaywallModal: (detail?: unknown) => void;
  closePaywallModal: () => void;
  paywallModal: { open: boolean; detail: unknown };
};

const AuthContext = createContext<AuthContextShape | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [isLoading, setLoading] = useState(true);
  const [loginModal, setLoginModal] = useState<{ open: boolean; mode: LoginModalMode }>({
    open: false, mode: "login",
  });
  const [paywallModal, setPaywallModal] = useState<{ open: boolean; detail: unknown }>({
    open: false, detail: null,
  });

  const refresh = useCallback(async () => {
    try {
      const u = await apiClient<User | null>("/api/auth/me");
      setUser(u);
    } catch {
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  const signIn = useCallback(async (email: string, password: string) => {
    await apiClient("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    await refresh();
  }, [refresh]);

  const signUp = useCallback(async (email: string, password: string, name?: string) => {
    await apiClient("/api/auth/signup", {
      method: "POST",
      body: JSON.stringify({ email, password, name }),
    });
    await refresh();
  }, [refresh]);

  const signOut = useCallback(async () => {
    try { await apiClient("/api/auth/logout", { method: "POST" }); } catch {}
    setUser(null);
  }, []);

  const openLoginModal = useCallback((mode: LoginModalMode = "login") => {
    setLoginModal({ open: true, mode });
  }, []);
  const closeLoginModal = useCallback(() => setLoginModal((s) => ({ ...s, open: false })), []);

  const openPaywallModal = useCallback((detail?: unknown) => {
    setPaywallModal({ open: true, detail: detail ?? null });
  }, []);
  const closePaywallModal = useCallback(() => setPaywallModal({ open: false, detail: null }), []);

  useEffect(() => { refresh(); }, [refresh]);

  // Wire apiClient global 401/402/429 handlers.
  useEffect(() => {
    setApiAuthHooks({
      onUnauthorized: () => {
        setUser(null);
        setLoginModal({ open: true, mode: "login" });
      },
      onPaymentRequired: (detail) => openPaywallModal(detail),
      onQuotaExceeded: (detail) => {
        // Surface as toast via window event; feed-level components can listen.
        window.dispatchEvent(new CustomEvent("n225:quota", { detail }));
      },
    });
  }, [openPaywallModal]);

  const value = useMemo<AuthContextShape>(() => ({
    user,
    isLoading,
    refresh,
    signIn,
    signUp,
    signOut,
    openLoginModal,
    closeLoginModal,
    loginModal,
    openPaywallModal,
    closePaywallModal,
    paywallModal,
  }), [
    user, isLoading, refresh, signIn, signUp, signOut,
    openLoginModal, closeLoginModal, loginModal,
    openPaywallModal, closePaywallModal, paywallModal,
  ]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextShape {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
