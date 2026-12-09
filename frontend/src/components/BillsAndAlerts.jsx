import { useState } from "react";

export default function BillsAndAlerts({
  selectedSub,
  onClearSelectedSub,
  monthlyHistory,
  callApi,
  onRefresh,
  onNotify,
}) {
  const [month, setMonth] = useState(() => new Date().toISOString().slice(0, 7));
  const [label, setLabel] = useState("Base Plan");
  const [amount, setAmount] = useState("");
  const [savingBill, setSavingBill] = useState(false);

  const [phone, setPhone] = useState("");
  const [enabled, setEnabled] = useState(false);
  const [email, setEmail] = useState("");
  const [emailEnabled, setEmailEnabled] = useState(false);
  const [minHike, setMinHike] = useState(50);
  const [preview, setPreview] = useState("");
  const [savingAlert, setSavingAlert] = useState(false);

  const maxSpend = Math.max(1, ...monthlyHistory.map((m) => Number(m.total_spend || 0)));

  async function handleLogBill(e) {
    e.preventDefault();
    if (!selectedSub) return;
    setSavingBill(true);
    try {
      await callApi(`/subscriptions/${selectedSub.id}/bills`, {
        method: "POST",
        body: {
          billing_month: month,
          items: [{ label: label.trim() || "Charge", amount: Number(amount) }],
        },
      });
      setAmount("");
      onClearSelectedSub();
      onNotify(`Bill logged for ${selectedSub.name}`);
      await onRefresh();
    } catch (err) {
      onNotify(err.message);
    } finally {
      setSavingBill(false);
    }
  }

  async function handleSaveAlert(e) {
    e.preventDefault();
    setSavingAlert(true);
    try {
      const res = await callApi("/alerts/sms", {
        method: "PATCH",
        body: {
          phone,
          enabled,
          email,
          email_enabled: emailEnabled,
          min_hike_amount: Number(minHike || 0),
        },
      });
      setPreview(res.preview || "");
      onNotify("Alerts updated");
    } catch (err) {
      onNotify(err.message);
    } finally {
      setSavingAlert(false);
    }
  }

  return (
    <>
      {selectedSub && (
        <section className="panel-card glass-surface">
          <div className="panel-head">
            <div>
              <h2>Log Bill — {selectedSub.name}</h2>
              <p className="panel-sub">Record monthly charge to check for hikes</p>
            </div>
            <button type="button" className="btn-ghost" onClick={onClearSelectedSub}>
              ✕
            </button>
          </div>

          <form onSubmit={handleLogBill} className="form-stack">
            <label className="field-group">
              <span>Billing Month</span>
              <input
                type="month"
                required
                value={month}
                onChange={(e) => setMonth(e.target.value)}
              />
            </label>
            <div className="grid-2">
              <label className="field-group">
                <span>Item Label</span>
                <input
                  type="text"
                  value={label}
                  onChange={(e) => setLabel(e.target.value)}
                />
              </label>
              <label className="field-group">
                <span>Amount (₹)</span>
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  required
                  value={amount}
                  onChange={(e) => setAmount(e.target.value)}
                />
              </label>
            </div>
            <button type="submit" className="btn-primary btn-full" disabled={savingBill}>
              {savingBill ? "Saving..." : "Save Bill"}
            </button>
          </form>
        </section>
      )}

      <section className="panel-card glass-surface">
        <div className="panel-head">
          <div>
            <h2>Monthly Spend</h2>
            <p className="panel-sub">Total bills per billing month</p>
          </div>
        </div>

        {monthlyHistory.length === 0 ? (
          <p className="empty-hint">No bills logged yet.</p>
        ) : (
          <div className="trend-list">
            {monthlyHistory.map((row) => {
              const pct = Math.max(8, Math.round((Number(row.total_spend || 0) / maxSpend) * 100));
              return (
                <div key={row.month} className="trend-item">
                  <span className="trend-label">{row.month}</span>
                  <div className="trend-track">
                    <div className="trend-fill" style={{ width: `${pct}%` }} />
                  </div>
                  <span className="trend-value">₹{row.total_spend}</span>
                </div>
              );
            })}
          </div>
        )}
      </section>

      <section className="panel-card glass-surface">
        <div className="panel-head">
          <div>
            <h2>Hike Alerts</h2>
            <p className="panel-sub">Notify on price jumps above threshold</p>
          </div>
        </div>

        <form onSubmit={handleSaveAlert} className="form-stack">
          <label className="field-group">
            <span>Min Hike Trigger (₹)</span>
            <input
              type="number"
              min="0"
              value={minHike}
              onChange={(e) => setMinHike(e.target.value)}
            />
          </label>

          <div className="alert-channel">
            <label className="field-group flex-1">
              <span>Email</span>
              <input
                type="email"
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </label>
            <label className="switch-box">
              <input
                type="checkbox"
                checked={emailEnabled}
                onChange={(e) => setEmailEnabled(e.target.checked)}
              />
              <span>On</span>
            </label>
          </div>

          <div className="alert-channel">
            <label className="field-group flex-1">
              <span>Phone</span>
              <input
                type="tel"
                placeholder="+919876543210"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
              />
            </label>
            <label className="switch-box">
              <input
                type="checkbox"
                checked={enabled}
                onChange={(e) => setEnabled(e.target.checked)}
              />
              <span>SMS</span>
            </label>
          </div>

          {preview && <div className="alert-preview">{preview}</div>}

          <button type="submit" className="btn-secondary btn-full" disabled={savingAlert}>
            {savingAlert ? "Saving..." : "Save Alerts"}
          </button>
        </form>
      </section>
    </>
  );
}