import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, refreshSession, registerSessionListener, setAccessToken } from "./api";
import type { Session } from "./types";

interface AuthState {
  session: Session | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  switchTenant: (tenantId: string) => Promise<void>;
  can: (perm: string) => boolean;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);
  const qc = useQueryClient();

  const apply = useCallback((s: Session | null) => {
    setAccessToken(s?.access_token ?? null);
    setSession(s);
  }, []);

  useEffect(() => {
    registerSessionListener(apply);
    refreshSession().then((s) => {
      apply(s);
      setLoading(false);
    });
  }, [apply]);

  // proactive refresh shortly before the access token expires
  useEffect(() => {
    if (!session) return;
    const ms = Math.max(30_000, (session.expires_in - 60) * 1000);
    const t = setTimeout(() => refreshSession(), ms);
    return () => clearTimeout(t);
  }, [session]);

  const value = useMemo<AuthState>(
    () => ({
      session,
      loading,
      login: async (email, password) => {
        const s = await api<Session>("/auth/login", { body: { email, password } });
        apply(s);
        qc.clear();
      },
      logout: async () => {
        try {
          await api("/auth/logout", { method: "POST" });
        } finally {
          apply(null);
          qc.clear();
        }
      },
      switchTenant: async (tenantId) => {
        const s = await api<Session>("/auth/switch-tenant", { body: { tenant_id: tenantId } });
        apply(s);
        qc.clear();
      },
      can: (perm) => !!session?.permissions.includes(perm),
    }),
    [session, loading, apply, qc],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}
