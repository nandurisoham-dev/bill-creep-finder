export default function AgentActionsAndLogs({
  actions = [],
  outbox = [],
  audit = [],
  callApi,
  onRefresh,
  onNotify,
}) {
  async function handleOverride(actionId, mode) {
    if (typeof callApi !== "function") {
      onNotify?.("API client unavailable");
      return;
    }
    try {
      await callApi(`/agent/override/${actionId}`, {
        method: "POST",
        body: { mode, note: "Updated from Bill Creep Finder UI" },
      });
      onNotify?.(`Finding #${actionId} (${mode}) updated`);
      await onRefresh?.();
    } catch (err) {
      onNotify?.(err.message);
    }
  }

  return (
    <>
      <section className="panel-card glass-surface">
        <div className="panel-head">
          <div>
            <h2>Agent Reasoning Trace &amp; Actions</h2>
            <p className="panel-sub">Observe → Diff → Radar → Act execution log</p>
          </div>
          <span className="count-tag">{actions.length}</span>
        </div>

        {actions.length === 0 ? (
          <p className="empty-hint">No autonomous actions recorded yet.</p>
        ) : (
          <div className="sub-list">
            {actions.map((item) => (
              <div key={item.id} className="sub-card">
                <div className="sub-card__top">
                  <div>
                    <div className="sub-title-group">
                      <h3>
                        #{item.id} · {item.service_name || `Bill #${item.subscription_id}`}
                      </h3>
                      <span className="meta-pill">{item.action_type}</span>
                      <span className="meta-pill meta-pill--muted">{item.execution_status}</span>
                    </div>
                    <p className="sub-tip">{item.reason}</p>
                  </div>
                  <div className="sub-price-col">
                    <div className="sub-price">₹{item.estimated_savings}</div>
                    <small>hike / yr</small>
                  </div>
                </div>

                {Array.isArray(item.reasoning_trace) && item.reasoning_trace.length > 0 && (
                  <div className="trace-box">
                    <strong>Agent Trace:</strong>
                    <ul>
                      {item.reasoning_trace.map((step, idx) => (
                        <li key={idx}>{step}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {item.draft_message && (
                  <div className="evidence-box">
                    <strong>Dispute Draft:</strong> {item.draft_message}
                  </div>
                )}

                {item.execution_status !== "Resolved" && item.execution_status !== "Dismissed" && (
                  <div className="sub-card__actions">
                    <button
                      type="button"
                      className="btn-secondary"
                      onClick={() => handleOverride(item.id, "resolve")}
                    >
                      Mark Resolved
                    </button>
                    <button
                      type="button"
                      className="btn-ghost"
                      onClick={() => handleOverride(item.id, "pause")}
                    >
                      Dismiss &amp; Pause Agent
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="panel-card glass-surface">
        <div className="panel-head">
          <div>
            <h2>Dispute Outbox &amp; Privacy Audit</h2>
            <p className="panel-sub">Prepared outreach &amp; raw-text disposal log</p>
          </div>
        </div>

        <div className="sub-list">
          {outbox.length === 0 && audit.length === 0 ? (
            <p className="empty-hint">No draft emails or audit events yet.</p>
          ) : (
            <>
              {outbox.slice(0, 5).map((msg) => (
                <div key={`out-${msg.id}`} className="sub-card">
                  <strong>
                    [{msg.status}] {msg.subject}
                  </strong>
                  <p className="sub-tip">Recipient: {msg.recipient || "billing support"}</p>
                </div>
              ))}

              {audit.slice(0, 8).map((log) => (
                <div key={`aud-${log.id}`} className="sub-card">
                  <strong>{log.event_type}</strong>
                  <p className="sub-tip">{log.detail}</p>
                </div>
              ))}
            </>
          )}
        </div>
      </section>
    </>
  );
}
