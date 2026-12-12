import { useState } from "react";

export default function AuthPanel({ callApi, onLogin }) {
  const [isRegister, setIsRegister] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [msg, setMsg] = useState("");
  const [isError, setIsError] = useState(false);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(e) {
    e.preventDefault();
    setMsg("");
    setIsError(false);

    if (typeof callApi !== "function") {
      setIsError(true);
      setMsg("API client unavailable");
      return;
    }

    setBusy(true);
    const cleanUser = username.trim().toLowerCase();

    try {
      if (isRegister) {
        await callApi("/auth/register", {
          method: "POST",
          body: { user_name: cleanUser, password },
          useAuth: false,
        });
        setIsRegister(false);
        setMsg("Account created. Sign in now.");
      } else {
        const tokens = await callApi("/auth/login", {
          method: "POST",
          body: { username: cleanUser, password },
          useAuth: false,
        });
        onLogin?.(cleanUser, tokens);
      }
    } catch (err) {
      setIsError(true);
      setMsg(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-stage">
      <div className="auth-card glass-surface">
        <div className="auth-badge">
          <span className="live-dot" />
          BILL CREEP FINDER AGENT · INDIA
        </div>
        <h1 className="auth-headline">Autonomous bill-change investigation.</h1>
        <p className="auth-subtext">
          Monitors selected billing emails after a one-time setup, compares new invoices against earlier ones, checks our opt-in Price-Change Radar, and acts within your guardrails.
        </p>

        <div className="auth-switcher">
          <button
            type="button"
            className={!isRegister ? "active" : ""}
            onClick={() => {
              setIsRegister(false);
              setMsg("");
              setIsError(false);
            }}
          >
            Sign In
          </button>
          <button
            type="button"
            className={isRegister ? "active" : ""}
            onClick={() => {
              setIsRegister(true);
              setMsg("");
              setIsError(false);
            }}
          >
            Register
          </button>
        </div>

        <form onSubmit={handleSubmit} className="form-stack">
          <label className="field-group">
            <span>Username</span>
            <input
              type="text"
              required
              autoComplete="username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
            />
          </label>

          <label className="field-group">
            <span>Password</span>
            <input
              type="password"
              required
              autoComplete={isRegister ? "new-password" : "current-password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>

          {msg && (
            <div className={`feedback-banner ${isError ? "feedback-banner--err" : "feedback-banner--ok"}`}>
              {msg}
            </div>
          )}

          <button type="submit" className="btn-primary btn-full" disabled={busy}>
            {busy ? "Please wait..." : isRegister ? "Create Account" : "Sign In"}
          </button>
        </form>
      </div>
    </div>
  );
}
