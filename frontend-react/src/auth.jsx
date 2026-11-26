import { createContext, useContext, useEffect, useState } from "react";
import * as api from "./api.js";

// Mirrors the dashboard.py auth pattern: an upstream SSO/reverse-proxy sets a
// signed JWT cookie before this app is ever reached. There is no login page
// here — the backend (/me) decodes the cookie and returns {email, role}.
// A handful of retries covers the brief window right after redirect where
// the cookie may not have propagated to this request yet; after that we
// send the user to the login page, same as dashboard.py's redirect-on-expiry.
const LOGIN_REDIRECT = import.meta.env.VITE_LOGIN_REDIRECT || "https://chatbot.sharadaindustries.com";
const MAX_RETRIES = 5;
const RETRY_DELAY_MS = 1000;

const AuthContext = createContext(null);

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [status, setStatus] = useState("loading"); // loading | ok | redirecting

  useEffect(() => {
    let cancelled = false;

    async function check() {
      for (let attempt = 0; attempt <= MAX_RETRIES; attempt++) {
        try {
          const me = await api.getMe();
          if (cancelled) return;
          setUser(me);
          setStatus("ok");
          return;
        } catch {
          if (cancelled) return;
          if (attempt < MAX_RETRIES) {
            await sleep(RETRY_DELAY_MS);
          }
        }
      }
      if (cancelled) return;
      setStatus("redirecting");
      window.location.href = LOGIN_REDIRECT;
    }

    check();
    return () => {
      cancelled = true;
    };
  }, []);

  const value = {
    user,
    isEditor: user?.role === "editor",
    status,
  };

  if (status !== "ok") {
    return (
      <div className="auth-gate">
        <p>{status === "redirecting" ? "Redirecting to login…" : "Authenticating…"}</p>
      </div>
    );
  }

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
