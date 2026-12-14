import { useCallback, useEffect, useState } from "react";
import "./App.css";
import AuthPanel from "./components/AuthPanel";
import ZeroEntryPanel from "./components/ZeroEntryPanel";
import SubscriptionSection from "./components/SubscriptionSection";
import AgentControlsPanel from "./components/AgentControlsPanel";
import AgentActionsAndLogs from "./components/AgentActionsAndLogs";

const API_URL = (import.meta.env.VITE_API_URL || "http://localhost:8001").replace(/\/$/, "");

const EMPTY_OVERVIEW = {
  top_creep_score: 0,
  total_monthly_spend: 0,
  total_annualized_leak: 0,
  agent: {
    actions_by_status: {},
    annualized_savings_secured: 0,
  },
  subscriptions: [],
};

export default function App() {
  const [tokens, setTokens] = useState(null);
  const [user, setUser] = useState("");
  const [overview, setOverview] = useState(EMPTY_OVERVIEW);
  const [statusInfo, setStatusInfo] = useState(null);
  const [channels, setChannels] = useState(null);
  const [actions, setActions] = useState([]);
  const [outbox, setOutbox] = useState([]);
  const [audit, setAudit] = useState([]);
  const [busyAgent, setBusyAgent] = useState(false);
  const [toast, setToast] = useState("");

  function notify(msg) {
    setToast(msg);
  }

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(""), 3500);
    return () => clearTimeout(t);
  }, [toast]);

  const logout = useCallback(() => {
    setTokens(null);
    setUser("");
    setOverview(EMPTY_OVERVIEW);
    setStatusInfo(null);
    setChannels(null);
    setActions([]);
    setOutbox([]);
    setAudit([]);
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
        const detail = Array.isArray(data?.detail)
          ? data.detail.map((d) => d.msg).join(", ")
          : data?.detail;
        throw new Error(detail || `Error ${res.status}`);
      }
      return data;
    },
    [tokens, logout]
  );

  const refreshAll = useCallback(
    async (tokenOverride) => {
      try {
        const [ov, st, ch, acts, box, aud] = await Promise.all([
          callApi("/subscriptions/overview", { tokenOverride }),
          callApi("/agent/status", { tokenOverride }),
          callApi("/agent/ingestion-channels", { tokenOverride }),
          callApi("/agent/actions", { tokenOverride }),
          callApi("/agent/outbox?limit=30", { tokenOverride }),
          callApi("/agent/audit?limit=40", { tokenOverride }),
        ]);
        setOverview(ov);
        setStatusInfo(st);
        setChannels(ch);
        setActions(acts);
        setOutbox(box);
        setAudit(aud);
      } catch (err) {
        notify(err.message);
      }
    },
    [callApi]
  );

  async function handleLogin(username, newTokens) {
    setUser(username);
    setTokens(newTokens);
    await refreshAll(newTokens);
  }

  async function handleRunAgent(endpoint, label) {
    setBusyAgent(true);
    try {
      await callApi(endpoint, { method: "POST" });
      notify(`${label} completed`);
      await refreshAll();
    } catch (err) {
      notify(err.message);
    } finally {
      setBusyAgent(false);
    }
  }

  async function handleRunAgent(endpoint, label) {
    setBusyAgent(true);
    try {
      await callApi(endpoint, { method: "POST" });
      notify(`${label} completed`);
      await refreshAll();
    } catch (err) {
      notify(err.message);
    } finally {
      setBusyAgent(false);
    }
  }

  const datasetInfo = statusInfo?.price_history_dataset || channels?.price_history_dataset;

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
                <h1 className="header-title">Bill Creep Finder Agent</h1>
                <p className="header-subtitle">
                  Autonomous India Bill-Change Investigator · Mode:{" "}
                  <strong>{statusInfo?.settings?.autonomy_mode || "auto_draft"}</strong> · Radar:{" "}
                  {statusInfo?.settings?.radar_opt_in ? "Opted In" : "Off"}
                </p>
              </div>
            </div>
            <div className="header-actions">
              <span className="user-badge">@{user}</span>
              <button
                type="button"
                className="btn-secondary"
                disabled={busyAgent}
                onClick={() => handleRunAgent("/agent/simulate-cycle", "Autonomous invoice investigation")}
              >
                {busyAgent ? "Agent Running..." : "Simulate Incoming Bills"}
              </button>
              <button
                type="button"
                className="btn-ghost"
                disabled={busyAgent}
                onClick={() => handleRunAgent("/agent/tick", "Autonomous agent tick")}
              >
                Run Agent Loop
              </button>
              <button type="button" className="btn-ghost" onClick={() => refreshAll()}>
                Refresh
              </button>
              <button type="button" className="btn-ghost btn-ghost--danger" onClick={logout}>
                Sign Out
              </button>
            </div>
          </header>

          <section className="kpi-grid">
            <div className="kpi-card glass-surface">
              <div className="kpi-label">Monthly Recurring Total</div>
              <div className="kpi-value">₹{overview.total_monthly_spend}</div>
              <div className="kpi-caption">Tracked from selected billing emails</div>
            </div>

            <div className="kpi-card kpi-card--leak glass-surface">
              <div className="kpi-label">Yearly Cost of Hikes</div>
              <div className="kpi-value tone-warn">₹{overview.total_annualized_leak}</div>
              <div className="kpi-caption">Annualized impact of detected price increases</div>
            </div>

            <div className="kpi-card glass-surface">
              <div className="kpi-label">Price-Change Radar</div>
              <div className="kpi-value">{statusInfo?.radar_cohort_signals ?? 0}</div>
              <div className="kpi-caption">
                Cohort signals · Worker ticks: {statusInfo?.worker?.ticks ?? 0}
              </div>
            </div>
          </section>

          <main className="workspace-grid">
            <div className="side-column">
              <ZeroEntryPanel
                channels={channels}
                statusInfo={statusInfo}
                onNotify={notify}
              />
              <SubscriptionSection
                subscriptions={overview.subscriptions}
                callApi={callApi}
                onRefresh={() => refreshAll()}
                onNotify={notify}
              />
            </div>

            <aside className="side-column">
              <AgentControlsPanel
                settings={statusInfo?.settings}
                callApi={callApi}
                onRefresh={() => refreshAll()}
                onNotify={notify}
              />
              <AgentActionsAndLogs
                actions={actions}
                outbox={outbox}
                audit={audit}
                callApi={callApi}
                onRefresh={() => refreshAll()}
                onNotify={notify}
              />
            </aside>
          </main>
        </div>
      )}
    </div>
  );
}
