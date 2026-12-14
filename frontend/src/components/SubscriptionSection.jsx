export default function SubscriptionSection({ subscriptions = [], callApi, onRefresh, onNotify }) {
  async function handleStatusChange(id, action) {
    if (typeof callApi !== "function") {
      onNotify?.("API client unavailable");
      return;
    }
    try {
      await callApi(`/subscriptions/${id}/action`, {
        method: "PATCH",
        body: { action },
      });
      onNotify?.(`Status set to ${action}`);
      await onRefresh?.();
    } catch (err) {
      onNotify?.(err.message);
    }
  }

  async function handleTogglePause(sub) {
    if (typeof callApi !== "function") {
      onNotify?.("API client unavailable");
      return;
    }
    try {
      await callApi(`/subscriptions/${sub.id}/agent`, {
        method: "PATCH",
        body: { agent_paused: !sub.agent_paused },
      });
      onNotify?.(sub.agent_paused ? `Agent resumed for ${sub.name}` : `Agent paused for ${sub.name}`);
      await onRefresh?.();
    } catch (err) {
      onNotify?.(err.message);
    }
  }

  async function handleDelete(id, name) {
    if (typeof callApi !== "function") {
      onNotify?.("API client unavailable");
      return;
    }
    try {
      await callApi(`/subscriptions/${id}`, { method: "DELETE" });
      onNotify?.(`Removed ${name}`);
      await onRefresh?.();
    } catch (err) {
      onNotify?.(err.message);
    }
  }

  return (
    <section className="panel-card glass-surface">
      <div className="panel-head">
        <div>
          <h2>Bill-Change Investigator</h2>
          <p className="panel-sub">Invoice-to-invoice comparison, evidence &amp; Price-Change Radar</p>
        </div>
        <span className="count-tag">{subscriptions.length}</span>
      </div>

      {subscriptions.length === 0 ? (
        <div className="empty-state">
          <p>No billing emails compared yet</p>
          <span>Forward a billing email to your alias or click Simulate Incoming Bills to preview an autonomous investigation.</span>
        </div>
      ) : (
        <div className="sub-list">
          {subscriptions.map((sub) => {
            const isCohort = sub.radar?.scope === "Cohort-Wide Hike";
            const isIsolated = sub.radar?.scope === "Isolated Hike";
            const bench = sub.radar?.historical_benchmark;

            return (
              <div key={sub.id} className="sub-card">
                <div className="sub-card__top">
                  <div>
                    <div className="sub-title-group">
                      <h3>{sub.name}</h3>
                      <span className="meta-pill">{sub.category}</span>
                      <span className="meta-pill meta-pill--muted">{sub.change_type}</span>
                      {sub.radar?.scope && (
                        <span
                          className={`meta-pill ${
                            isCohort ? "meta-pill--cohort" : isIsolated ? "meta-pill--isolated" : "meta-pill--muted"
                          }`}
                        >
                          {sub.radar.scope}
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="sub-price-col">
                    <div className="sub-price">
                      ₹{sub.current_amount}
                      <small>/{sub.billing_cycle}</small>
                    </div>
                    {sub.previous_amount !== null && (
                      <div className="sub-tip">Was ₹{sub.previous_amount}</div>
                    )}
                    {sub.hike_delta > 0 && (
                      <span className="delta-badge delta-badge--up">
                        +₹{sub.hike_delta} (+{sub.pct_hike}%)
                      </span>
                    )}
                  </div>
                </div>

                {sub.change_evidence && (
                  <div className="evidence-box">
                    <strong>Evidence:</strong> {sub.change_evidence}
                  </div>
                )}

                {sub.radar?.summary && (
                  <p className="sub-tip">
                    <strong>Radar:</strong> {sub.radar.summary}
                  </p>
                )}

                {bench && (
                  <div className="benchmark-box">
                    <strong>Historical Dataset Evidence:</strong> {bench.plan} rose{" "}
                    {bench.previous_price} → {bench.current_price} {bench.currency}/{bench.per} (+{bench.pct_increase}%, effective {bench.effective_from}).
                    {bench.evidence_url && (
                      <a
                        className="benchmark-link"
                        href={bench.evidence_url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        Archive Source
                      </a>
                    )}
                  </div>
                )}

                <div className="sub-card__stats">
                  <span>
                    Yearly Cost of Hike: <strong>₹{sub.annual_hike_cost}</strong>
                  </span>
                  <span>
                    Annualized Bill: <strong>₹{sub.annualized_spend}</strong>
                  </span>
                  <span>
                    Status: <strong>{sub.status}</strong>
                  </span>
                </div>

                <div className="sub-card__actions">
                  <button
                    type="button"
                    className="btn-secondary"
                    onClick={() => handleTogglePause(sub)}
                  >
                    {sub.agent_paused ? "Resume Agent" : "Pause Agent"}
                  </button>

                  <select
                    className="status-select"
                    value={
                      ["Active", "Hike_Detected", "Downgraded", "Cancelled"].includes(sub.status)
                        ? sub.status
                        : "Active"
                    }
                    onChange={(e) => handleStatusChange(sub.id, e.target.value)}
                  >
                    <option value="Active">Active</option>
                    <option value="Hike_Detected">Hike_Detected</option>
                    <option value="Downgraded">Downgraded</option>
                    <option value="Cancelled">Cancelled</option>
                  </select>

                  <button
                    type="button"
                    className="btn-danger"
                    onClick={() => handleDelete(sub.id, sub.name)}
                  >
                    Delete
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
