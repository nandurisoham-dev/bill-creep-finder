import { useState } from "react";

export default function AuthPanel({ callApi, onLogin }) {
  const [isRegister, setIsRegister] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);

  async function handleSubmit(e) {
    e.preventDefault();
    setMsg("");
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
        setMsg("Registered. Now sign in.");
      } else {
        const tokens = await callApi("/auth/login", {
          method: "POST",
          body: { username: cleanUser, password },
          useAuth: false,
        });
        onLogin(cleanUser, tokens);
      }
    } catch (err) {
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
          BILL CREEP FINDER
        </div>
        <h1 className="auth-headline">Catch hidden bill hikes early.</h1>
        <p className="auth-subtext">
          Track recurring bills, promo end dates, and sudden price jumps.
        </p>

        <div className="auth-switcher">
          <button
            type="button"
            className={!isRegister ? "active" : ""}
            onClick={() => {
              setIsRegister(false);
              setMsg("");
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
              placeholder="hemanth"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
            />
          </label>

          <label className="field-group">
            <span>Password</span>
            <input
              type="password"
              required
              placeholder="••••••••"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>

          {msg && <div className="feedback-banner feedback-banner--ok">{msg}</div>}

          <button type="submit" className="btn-primary btn-full" disabled={busy}>
            {busy ? "Please wait..." : isRegister ? "Create Account" : "Sign In"}
          </button>
        </form>
      </div>
    </div>
  );
}