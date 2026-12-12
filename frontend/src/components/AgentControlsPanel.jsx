import { useEffect, useState } from "react";

export default function AgentControlsPanel({ settings, callApi, onRefresh, onNotify }) {
  const [form, setForm] = useState({
    autonomy_mode: "auto_draft",
    radar_opt_in: true,
    auto_draft_disputes: true,
    hike_min_pct: 1,
    refund_hike_pct: 15,
    selected_senders: "",
    protected_categories: "",
    contact_email: "",
  });
  const [savingSettings, setSavingSettings] = useState(false);

  useEffect(() => {
    if (!settings) return;
    setForm({
      autonomy_mode: settings.autonomy_mode || "auto_draft",
      radar_opt_in: Boolean(settings.radar_opt_in),
      auto_draft_disputes: Boolean(settings.auto_draft_disputes),
      hike_min_pct: settings.hike_min_pct ?? 1,
      refund_hike_pct: settings.refund_hike_pct ?? 15,
      selected_senders: Array.isArray(settings.selected_senders)
        ? settings.selected_senders.join(", ")
        : "",
      protected_categories: Array.isArray(settings.protected_categories)
        ? settings.protected_categories.join(", ")
        : "",
      contact_email: settings.contact_email || "",
    });
  }, [settings]);

  async function handleSaveSettings(e) {
    e.preventDefault();
    if (typeof callApi !== "function") {
      onNotify?.("API client unavailable");
      return;
    }
    setSavingSettings(true);
    try {
      await callApi("/agent/settings", {
        method: "PUT",
        body: {
          autonomy_mode: form.autonomy_mode,
          radar_opt_in: form.radar_opt_in,
          auto_draft_disputes: form.auto_draft_disputes,
          hike_min_pct: Number(form.hike_min_pct),
          refund_hike_pct: Number(form.refund_hike_pct),
          selected_senders: form.selected_senders
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean),
          protected_categories: form.protected_categories
            .split(",")
            .map((c) => c.trim())
            .filter(Boolean),
          contact_email: form.contact_email.trim() || null,
        },
      });
      onNotify?.("Agent autonomy & Radar preferences saved");
      await onRefresh?.();
    } catch (err) {
      onNotify?.(err.message);
    } finally {
      setSavingSettings(false);
    }
  }

  return (
    <section className="panel-card glass-surface">
      <div className="panel-head">
        <div>
          <h2>Agent Autonomy &amp; Radar Policy</h2>
          <p className="panel-sub">Bounded execution rules &amp; opt-in cohort Radar</p>
        </div>
      </div>

      <form onSubmit={handleSaveSettings} className="form-stack">
        <label className="field-group">
          <span>Agent Execution Mode</span>
          <select
            className="status-select"
            value={form.autonomy_mode}
            onChange={(e) => setForm({ ...form, autonomy_mode: e.target.value })}
          >
            <option value="observe_only">Observe Only (Flag hikes, no outreach)</option>
            <option value="auto_draft">Auto-Draft Disputes (Prepare Outbox inquiries)</option>
            <option value="auto_escalate_isolated">Auto-Escalate Isolated Hikes (SMTP if configured)</option>
          </select>
        </label>

        <div className="grid-2">
          <label className="switch-box">
            <input
              type="checkbox"
              checked={form.radar_opt_in}
              onChange={(e) => setForm({ ...form, radar_opt_in: e.target.checked })}
            />
            <span>Opt-In Price-Change Radar</span>
          </label>

          <label className="switch-box">
            <input
              type="checkbox"
              checked={form.auto_draft_disputes}
              onChange={(e) => setForm({ ...form, auto_draft_disputes: e.target.checked })}
            />
            <span>Prepare Dispute Drafts</span>
          </label>
        </div>

        <div className="grid-2">
          <label className="field-group">
            <span>Min Hike % to Flag</span>
            <input
              type="number"
              min="0"
              step="0.5"
              value={form.hike_min_pct}
              onChange={(e) => setForm({ ...form, hike_min_pct: e.target.value })}
            />
          </label>

          <label className="field-group">
            <span>Major Hike Threshold %</span>
            <input
              type="number"
              min="0"
              step="0.5"
              value={form.refund_hike_pct}
              onChange={(e) => setForm({ ...form, refund_hike_pct: e.target.value })}
            />
          </label>
        </div>

        <label className="field-group">
          <span>Selected Billing Email Senders / Domains (optional allowlist)</span>
          <input
            type="text"
            placeholder="billing@netflix.com, receipts@spotify.com, google.com"
            value={form.selected_senders}
            onChange={(e) => setForm({ ...form, selected_senders: e.target.value })}
          />
        </label>

        <label className="field-group">
          <span>Protected Categories (comma-separated)</span>
          <input
            type="text"
            placeholder="broadband, utilities, insurance"
            value={form.protected_categories}
            onChange={(e) => setForm({ ...form, protected_categories: e.target.value })}
          />
        </label>

        <label className="field-group">
          <span>Your Reply-To Email</span>
          <input
            type="email"
            placeholder="you@example.com"
            value={form.contact_email}
            onChange={(e) => setForm({ ...form, contact_email: e.target.value })}
          />
        </label>

        <button type="submit" className="btn-secondary btn-full" disabled={savingSettings}>
          {savingSettings ? "Saving..." : "Save Agent Policy"}
        </button>
      </form>
    </section>
  );
}
