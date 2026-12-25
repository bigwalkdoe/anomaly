"use client";

import React, { createContext, useContext, useState, useEffect, ReactNode } from "react";
import { apiJson } from "@/lib/api";

interface AuthTokens {
  access_token: string;
  refresh_token: string;
  token_type: string;
}

interface LoginResult {
  ok: boolean;
  mfaRequired?: boolean;
  error?: string;
}

interface AuthContextType {
  token: string | null;
  login: (email: string, password: string) => Promise<LoginResult>;
  logout: () => void;
  isAuthenticated: boolean;
  isLoading: boolean;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  useEffect(() => {
    fetch(`${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"}/api/auth/me`, { credentials: "include", cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (data) setToken("cookie");
        setIsLoading(false);
      })
      .catch(() => setIsLoading(false));
  }, []);

  const login = async (email: string, password: string): Promise<LoginResult> => {
    try {
      const data = await apiJson<AuthTokens & { mfa_required?: boolean; access_token?: string | null; refresh_token?: string | null }>(
        "/api/auth/login",
        {
          method: "POST",
          body: JSON.stringify({ email, password }),
        }
      );
      if (data.mfa_required) {
        return { ok: false, mfaRequired: true, error: "Multi-factor authentication is required for this account." };
      }
      if (!data.mfa_required) {
        setToken("cookie");
        return { ok: true };
      }
      return { ok: false, error: "Login response did not include an access token." };
    } catch (err) {
      console.error("Login failed:", err);
      return { ok: false, error: err instanceof Error ? err.message : "Login failed." };
    }
  };

  const logout = () => {
    fetch("/api/auth/logout", { method: "POST", credentials: "include", cache: "no-store" }).catch(() => {});
    setToken(null);
  };

  return (
    <AuthContext.Provider
      value={{ token, login, logout, isAuthenticated: !!token, isLoading }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export const useAuth = () => {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
};
