import { useCallback, useEffect, useState } from "react";
import "./App.css";
import AuthPanel from "./components/AuthPanel";
import SubscriptionSection from "./components/SubscriptionSection";
import BillsAndAlerts from "./components/BillsAndAlerts";

const API_URL = (import.meta.env.VITE_API_URL || "http://localhost:8001").replace(/\/$/, "");

const EMPTY_DASH = {
  top_creep_score: 0,
  total_monthly_spend: 0,
  total_annualized_leak: 0,
  subscriptions: [],
  monthly_history: [],
  suggestions: [],
};

export default function App() {
  const [tokens, setTokens] = useState(null);
  const [user, setUser] = useState("");
  const [dash, setDash] = useState(EMPTY_DASH);
  const [selectedSub, setSelectedSub] = useState(null);
  const [toast, setToast] = useState("");

  function notify(text) {
    setToast(text);
  }

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(""), 3500);
    return () => clearTimeout(t);
  }, [toast]);

  const logout = useCallback(() => {
    setTokens(null);
    setUser("");
    setDash(EMPTY_DASH);
    setSelectedSub(null);
  }, []);

  const callApi = useCallback(
    async (path, { method = "GET", body, useAuth = true, tokenOverride } = {}) => {
      const send = async (access) => {
        const headers = { "Content-Type": "application/json" };
        if (useAuth && access) headers.Authorization = `Bearer ${access}`;
        return fetch(`${API_URL}${path}`, {
          method,
          headers,
          body: body !== undefined ? JSON.stringify(body) : undefined,
        });
      };

      const active = tokenOverride || tokens;
      let res = await send(active?.access_token);

      if (res.status === 401 && useAuth && active?.refresh_token) {
        const rRes = await fetch(`${API_URL}/auth/refresh`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ refresh_token: active.refresh_token }),
        });
        if (rRes.ok) {
          const next = await rRes.json();
          setTokens(next);
          res = await send(next.access_token);
        } else {
          logout();
          throw new Error("Session expired. Sign in again.");
        }
      }

      const data = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(data?.detail || `Error ${res.status}`);
      }
      return data;
    },
    [tokens, logout]
  );

  const refreshDash = useCallback(
    async (tokenOverride) => {
      try {
        const data = await callApi("/dashboard", { tokenOverride });
        setDash(data);
      } catch (err) {
        notify(err.message);
      }
    },
    [callApi]
  );

  async function handleLogin(username, newTokens) {
    setUser(username);
    setTokens(newTokens);
    await refreshDash(newTokens);
  }

  return (
    <div className="app-root">
      <div className="orb-field" aria-hidden="true">
        <div className="orb orb--cyan" />
        <div className="orb orb--indigo" />
        <div className="orb orb--violet" />
      </div>

      {toast && (
        <div className="toast-pop toast-pop--ok" role="status">
          {toast}
        </div>
      )}

      {!tokens ? (
        <AuthPanel callApi={callApi} onLogin={handleLogin} />
      ) : (
        <div className="dashboard-wrap">
          <header className="app-header glass-surface">
            <div className="brand-group">
              <div className="brand-monogram">BC</div>
              <div>
                <h1 className="header-title">Bill Creep Finder</h1>
                <p className="header-subtitle">Subscription &amp; bill hike tracker</p>
              </div>
            </div>
            <div className="header-actions">
              <span className="user-badge">@{user}</span>
              <button type="button" className="btn-ghost" onClick={() => refreshDash()}>
                Refresh
              </button>
              <button type="button" className="btn-ghost btn-ghost--danger" onClick={logout}>
                Sign Out
              </button>
            </div>
          </header>

          <section className="kpi-grid">
            <div className="kpi-card glass-surface">
              <div className="kpi-label">Monthly Spend</div>
              <div className="kpi-value">₹{dash.total_monthly_spend}</div>
              <div className="kpi-caption">Active subscriptions</div>
            </div>

            <div className="kpi-card kpi-card--leak glass-surface">
              <div className="kpi-label">Annualized Leak</div>
              <div className="kpi-value tone-warn">₹{dash.total_annualized_leak}</div>
              <div className="kpi-caption">Projected 12-month creep</div>
            </div>

            <div className="kpi-card glass-surface">
              <div className="kpi-label">Top Creep Score</div>
              <div className="kpi-value">
                {dash.top_creep_score}
                <small>/100</small>
              </div>
              <div className="meter-track">
                <div
                  className="meter-fill tone-warn"
                  style={{ width: `${Math.min(100, dash.top_creep_score)}%` }}
                />
              </div>
            </div>
          </section>

          {dash.suggestions.length > 0 && (
            <section className="signals-box glass-surface">
              <div className="panel-head">
                <h2>Suggestions</h2>
              </div>
              <div className="signals-list">
                {dash.suggestions.map((s, i) => (
                  <div key={i} className="signal-chip">
                    <span className="signal-beacon" />
                    <span>{s}</span>
                  </div>
                ))}
              </div>
            </section>
          )}

          <main className="workspace-grid">
            <div className="side-column">
              <SubscriptionSection
                subscriptions={dash.subscriptions}
                callApi={callApi}
                onRefresh={() => refreshDash()}
                onSelectForBill={(sub) => setSelectedSub(sub)}
                onNotify={notify}
              />
            </div>

            <aside className="side-column">
              <BillsAndAlerts
                selectedSub={selectedSub}
                onClearSelectedSub={() => setSelectedSub(null)}
                monthlyHistory={dash.monthly_history}
                callApi={callApi}
                onRefresh={() => refreshDash()}
                onNotify={notify}
              />
            </aside>
          </main>
        </div>
      )}
    </div>
  );
}