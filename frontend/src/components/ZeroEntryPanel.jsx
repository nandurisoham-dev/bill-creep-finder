import { useState } from "react";

export default function ZeroEntryPanel({ channels, statusInfo, callApi, onRefresh, onNotify }) {
  const [scanningEmail, setScanningEmail] = useState(false);

  async function handleCopyAlias() {
    if (!channels?.forwarding_alias) return;
    try {
      await navigator.clipboard.writeText(channels.forwarding_alias);
      onNotify?.("Billing email forwarding alias copied");
    } catch {
      onNotify?.(channels.forwarding_alias);
    }
  }

  async function handleScanEmail() {
    if (typeof callApi !== "function") {
      onNotify?.("API client unavailable");
      return;
    }
    setScanningEmail(true);
    try {
      const res = await callApi("/agent/scan-email", { method: "POST" });
      onNotify?.(
        `Inbox scan complete: matched ${res.matched_messages ?? 0}, added ${res.ingested_count ?? 0}`
      );
      await onRefresh?.();
    } catch (err) {
      onNotify?.(err.message);
    } finally {
      setScanningEmail(false);
    }
  }

  const dataset = channels?.price_history_dataset || statusInfo?.price_history_dataset;

  return (
    <section className="panel-card glass-surface">
      <div className="panel-head">
        <div>
          <h2>One-Time Setup &amp; Email Sources</h2>
          <p className="panel-sub">Passive agent ingestion—no manual bill entry required</p>
        </div>
        <span className="count-tag">{statusInfo?.events_ingested ?? 0} invoices</span>
      </div>

      {channels?.forwarding_alias && (
        <div className="sub-card">
          <div className="sub-card__top">
            <div>
              <strong>Selected Billing Email Forwarding Alias</strong>
              <p className="sub-tip">{channels.forwarding_alias}</p>
            </div>
            <button type="button" className="btn-ghost" onClick={handleCopyAlias}>
              Copy
            </button>
          </div>
          <p className="sub-tip">
            Forward receipts from selected billers here once. Each new invoice is diffed against your prior invoice and raw email text is discarded immediately.
          </p>
        </div>
      )}

      <div className="sub-list">
        <div className="sub-card">
          <div className="sub-card__top">
            <strong>v1 Source: Selected Billing Emails</strong>
            <span className="meta-pill">Active</span>
          </div>
          <p className="sub-tip">
            Scan your configured mailbox for subscription and billing emails or use your forwarding alias.
          </p>
          <div className="sub-card__actions">
            <button
              type="button"
              className="btn-secondary"
              disabled={scanningEmail}
              onClick={handleScanEmail}
            >
              {scanningEmail ? "Scanning Inbox..." : "Scan Email for Subscriptions"}
            </button>
          </div>
        </div>

        <div className="sub-card">
          <div className="sub-card__top">
            <strong>Historical Price-Change Catalog</strong>
            <span className={`meta-pill ${dataset?.loaded ? "" : "meta-pill--muted"}`}>
              {dataset?.loaded ? `${dataset.services_count} Services · ${dataset.records_count} Records` : "Standby"}
            </span>
          </div>
          <p className="sub-tip">
            Cross-references detected hikes against documented subscription price revisions to distinguish widespread tariff changes from isolated increases.
          </p>
        </div>

        <div className="sub-card">
          <div className="sub-card__top">
            <strong>UPI AutoPay &amp; Payment-App Connectors</strong>
            <span className="meta-pill meta-pill--muted">Planned · Pending Access</span>
          </div>
          <p className="sub-tip">
            Direct UPI mandate and payment-app sync will activate once confirmed integration access is available.
          </p>
        </div>

        {Array.isArray(channels?.privacy_guarantees) && channels.privacy_guarantees.length > 0 && (
          <div className="sub-card">
            <strong>Privacy &amp; Data Boundaries</strong>
            <ul className="field-group">
              {channels.privacy_guarantees.map((item, idx) => (
                <li key={idx}>{item}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </section>
  );
}