import { useEffect, useRef, useState } from "react";

export default function AuthPanel({ callApi, onLogin }) {
  const [isRegister, setIsRegister] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [msg, setMsg] = useState("");
  const [isError, setIsError] = useState(false);
  const [busy, setBusy] = useState(false);
  const googleButtonRef = useRef(null);
  const googleHandlersRef = useRef({ callApi, onLogin });
  const googleClientId = import.meta.env.VITE_GOOGLE_CLIENT_ID?.trim();

  useEffect(() => {
    googleHandlersRef.current = { callApi, onLogin };
  }, [callApi, onLogin]);

  useEffect(() => {
    if (!googleClientId) return undefined;

    let disposed = false;
    let timerId;
    let attempts = 0;

    const renderGoogleButton = () => {
      const identity = window.google?.accounts?.id;
      if (!identity || !googleButtonRef.current) {
        attempts += 1;
        if (!disposed && attempts < 100) timerId = window.setTimeout(renderGoogleButton, 100);
        return;
      }

      identity.initialize({
        client_id: googleClientId,
        auto_select: false,
        callback: async (response) => {
          if (!response?.credential) {
            setIsError(true);
            setMsg("Google sign-in did not return a credential.");
            return;
          }

          setBusy(true);
          setMsg("");
          setIsError(false);
          try {
            const { callApi: send, onLogin: completeLogin } = googleHandlersRef.current;
            const session = await send("/auth/google", {
              method: "POST",
              body: { credential: response.credential },
              useAuth: false,
            });
            completeLogin?.(session.email || session.user_name, session);
          } catch (err) {
            setIsError(true);
            setMsg(err.message);
          } finally {
            setBusy(false);
          }
        },
      });

      identity.renderButton(googleButtonRef.current, {
        theme: "outline",
        size: "large",
        text: "continue_with",
        shape: "rectangular",
        width: 320,
      });
    };

    renderGoogleButton();
    return () => {
      disposed = true;
      if (timerId) window.clearTimeout(timerId);
    };
  }, [googleClientId]);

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
    const cleanEmail = email.trim().toLowerCase();

    try {
      if (isRegister) {
        await callApi("/auth/register", {
          method: "POST",
          body: { email: cleanEmail, password },
          useAuth: false,
        });
        setIsRegister(false);
        setMsg("Account created. Sign in with your email now.");
      } else {
        const tokens = await callApi("/auth/login", {
          method: "POST",
          body: { email: cleanEmail, password },
          useAuth: false,
        });
        onLogin?.(tokens.email || cleanEmail, tokens);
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
          Sign in with your email or Google to automatically view your recurring subscriptions, detect price hikes, and review dispute drafts.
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
            <span>Email Address</span>
            <input
              type="email"
              required
              autoComplete="email"
              placeholder="you@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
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

        {googleClientId && (
          <div className="google-signin-area">
            <div className="google-signin-divider"><span>or</span></div>
            <div className="google-signin-button" ref={googleButtonRef} />
          </div>
        )}
      </div>
    </div>
  );
}