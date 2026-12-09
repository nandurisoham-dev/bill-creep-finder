import { useState } from "react";

const EMPTY = {
  name: "",
  category: "Subscription",
  payment_method: "UPI AutoPay",
  promo_price: "",
  standard_price: "",
  promo_days: "",
  started_on: "",
  promo_ends_on: "",
};

export default function SubscriptionSection({
  subscriptions,
  callApi,
  onRefresh,
  onSelectForBill,
  onNotify,
}) {
  const [form, setForm] = useState(EMPTY);
  const [moreOpen, setMoreOpen] = useState(false);
  const [saving, setSaving] = useState(false);

  async function handleAdd(e) {
    e.preventDefault();
    if (!form.name.trim()) return;
    setSaving(true);

    try {
      await callApi("/subscriptions", {
        method: "POST",
        body: {
          name: form.name.trim(),
          category: form.category.trim() || "Subscription",
          payment_method: form.payment_method.trim() || "UPI AutoPay",
          promo_price: form.promo_price === "" ? null : Number(form.promo_price),
          standard_price: form.standard_price === "" ? null : Number(form.standard_price),
          promo_days: form.promo_days === "" ? null : Number(form.promo_days),
          started_on: form.started_on || null,
          promo_ends_on: form.promo_ends_on || null,
        },
      });
      setForm(EMPTY);
      onNotify("Subscription added");
      await onRefresh();
    } catch (err) {
      onNotify(err.message);
    } finally {
      setSaving(false);
    }
  }

  async function handleAction(id, action) {
    try {
      await callApi(`/subscriptions/${id}/action`, {
        method: "PATCH",
        body: { action },
      });
      onNotify(`Marked ${action}`);
      await onRefresh();
    } catch (err) {
      onNotify(err.message);
    }
  }

  async function handleDelete(id, name) {
    try {
      await callApi(`/subscriptions/${id}`, { method: "DELETE" });
      onNotify(`Deleted ${name}`);
      await onRefresh();
    } catch (err) {
      onNotify(err.message);
    }
  }

  return (
    <>
      <section className="panel-card glass-surface">
        <div className="panel-head">
          <div>
            <h2>Add Subscription</h2>
            <p className="panel-sub">Only name is required; dates are optional</p>
          </div>
        </div>

        <form onSubmit={handleAdd} className="form-stack">
          <label className="field-group">
            <span>Name *</span>
            <input
              type="text"
              required
              placeholder="Netflix"
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
            />
          </label>

          <div className="grid-2">
            <label className="field-group">
              <span>Category</span>
              <input
                type="text"
                value={form.category}
                onChange={(e) => setForm({ ...form, category: e.target.value })}
              />
            </label>
            <label className="field-group">
              <span>Payment Method</span>
              <input
                type="text"
                value={form.payment_method}
                onChange={(e) => setForm({ ...form, payment_method: e.target.value })}
              />
            </label>
          </div>

          <div className="grid-2">
            <label className="field-group">
              <span>Promo Price (₹)</span>
              <input
                type="number"
                min="0"
                step="0.01"
                placeholder="Optional"
                value={form.promo_price}
                onChange={(e) => setForm({ ...form, promo_price: e.target.value })}
              />
            </label>
            <label className="field-group">
              <span>Standard Price (₹)</span>
              <input
                type="number"
                min="0"
                step="0.01"
                placeholder="Optional"
                value={form.standard_price}
                onChange={(e) => setForm({ ...form, standard_price: e.target.value })}
              />
            </label>
          </div>

          <button
            type="button"
            className="link-toggle"
            onClick={() => setMoreOpen((v) => !v)}
          >
            {moreOpen ? "− Hide dates / promo days" : "+ Dates / promo days (optional)"}
          </button>

          {moreOpen && (
            <div className="optional-panel">
              <label className="field-group">
                <span>Promo Days</span>
                <input
                  type="number"
                  min="0"
                  placeholder="30"
                  value={form.promo_days}
                  onChange={(e) => setForm({ ...form, promo_days: e.target.value })}
                />
              </label>
              <div className="grid-2">
                <label className="field-group">
                  <span>Started On</span>
                  <input
                    type="date"
                    value={form.started_on}
                    onChange={(e) => setForm({ ...form, started_on: e.target.value })}
                  />
                </label>
                <label className="field-group">
                  <span>Promo Ends On</span>
                  <input
                    type="date"
                    value={form.promo_ends_on}
                    onChange={(e) => setForm({ ...form, promo_ends_on: e.target.value })}
                  />
                </label>
              </div>
            </div>
          )}

          <button type="submit" className="btn-primary btn-full" disabled={saving}>
            {saving ? "Saving..." : "Add Subscription"}
          </button>
        </form>
      </section>

      <section className="panel-card glass-surface">
        <div className="panel-head">
          <div>
            <h2>Your Subscriptions</h2>
            <p className="panel-sub">Update status, delete, or log a bill</p>
          </div>
          <span className="count-tag">{subscriptions.length}</span>
        </div>

        {subscriptions.length === 0 ? (
          <div className="empty-state">
            <p>No subscriptions yet</p>
            <span>Add one above to start tracking.</span>
          </div>
        ) : (
          <div className="sub-list">
            {subscriptions.map((sub) => (
              <div
                key={sub.id}
                className={`sub-card ${sub.status === "Cancelled" ? "sub-card--cancelled" : ""}`}
              >
                <div className="sub-card__top">
                  <div>
                    <div className="sub-title-group">
                      <h3>{sub.name}</h3>
                      <span className="meta-pill">{sub.category}</span>
                      <span className="meta-pill meta-pill--muted">{sub.payment_method}</span>
                    </div>
                    <p className="sub-tip">{sub.suggestion}</p>
                  </div>
                  <div className="sub-price-col">
                    <div className="sub-price">
                      ₹{sub.latest_bill}
                      <small>/mo</small>
                    </div>
                    {sub.monthly_delta !== 0 && (
                      <span
                        className={`delta-badge ${
                          sub.monthly_delta > 0 ? "delta-badge--up" : "delta-badge--down"
                        }`}
                      >
                        {sub.monthly_delta > 0 ? "+" : ""}₹{sub.monthly_delta} ({sub.pct_hike}%)
                      </span>
                    )}
                  </div>
                </div>

                <div className="sub-card__stats">
                  <span>
                    Score: <strong>{sub.creep_score}/100</strong>
                  </span>
                  <span>
                    Annual Leak: <strong>₹{sub.annualized_leak}</strong>
                  </span>
                  {sub.promo_days_left !== null && (
                    <span className="promo-tag">{sub.promo_days_left}d left</span>
                  )}
                </div>

                <div className="sub-card__actions">
                  <button
                    type="button"
                    className="btn-secondary"
                    onClick={() => onSelectForBill(sub)}
                  >
                    + Log Bill
                  </button>

                  <select
                    className="status-select"
                    value={sub.status}
                    onChange={(e) => handleAction(sub.id, e.target.value)}
                  >
                    <option value="Active">Active</option>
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
            ))}
          </div>
        )}
      </section>
    </>
  );
}