import { useCallback, useRef, useState } from "react";
import { ArrowLeft, RefreshCw, Download } from "lucide-react";
import { useRefreshOnNavigate } from "../../hooks/useRefreshOnNavigate";
import { formatDate } from "../../utils/dateFormat";
import "./HRProbationReviews.css";
import "./HrUpdatesShared.css";
import { getAccessToken } from "../../utils/authSession";

const API_BASE = "/api/HumanResource";

const STATUS_FILTERS = [
  { value: "all", label: "All", countKey: null },
  { value: "awaiting_hr", label: "Awaiting HR decision", countKey: "awaiting_hr", hot: true },
  { value: "pending_admin", label: "Pending Admin", countKey: "pending_admin" },
  { value: "pending_manager", label: "Pending manager", countKey: "pending_manager" },
  { value: "overdue", label: "Overdue", countKey: "overdue", hot: true },
  { value: "closed", label: "Closed", countKey: null },
];

const SUMMARY_KEYS = STATUS_FILTERS.flatMap(({ countKey }) => countKey ? [countKey] : []);

const RECOMMENDATION_LABELS = {
  confirm: "Recommend confirmation",
  extend: "Recommend extension",
  not_recommend: "Do not recommend",
};

function authHeaders() {
  const token = getAccessToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function parseApiJson(response) {
  const text = await response.text();
  const trimmed = text.trim();
  if (!trimmed) {
    return {};
  }
  if (trimmed.startsWith("<")) {
    const hint =
      response.status === 404
        ? "API not found (404). Restart the backend so probation routes are loaded."
        : `Server returned a web page instead of JSON (${response.status}). Check login and backend logs.`;
    throw new Error(hint);
  }
  try {
    return JSON.parse(trimmed);
  } catch {
    throw new Error(`Invalid response from server (${response.status}). Expected JSON.`);
  }
}

function defaultExtendDate(probationEndDate) {
  if (!probationEndDate) return "";
  try {
    const date = new Date(`${probationEndDate}T00:00:00Z`);
    if (Number.isNaN(date.getTime())) return "";
    const day = date.getUTCDate();
    date.setUTCMonth(date.getUTCMonth() + 3, 1);
    const lastDay = new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + 1, 0)).getUTCDate();
    date.setUTCDate(Math.min(day, lastDay));
    return date.toISOString().slice(0, 10);
  } catch {
    return "";
  }
}

function dayAfter(isoDate) {
  if (!isoDate) return undefined;
  try {
    const d = new Date(`${isoDate}T00:00:00Z`);
    if (Number.isNaN(d.getTime())) return undefined;
    d.setUTCDate(d.getUTCDate() + 1);
    return d.toISOString().slice(0, 10);
  } catch {
    return undefined;
  }
}

export const HRProbationReviews = ({ onBack }) => {
  const [result, setResult] = useState(null);
  const [loadError, setLoadError] = useState("");
  const [reloadVersion, setReloadVersion] = useState(0);
  const latestRequest = useRef(0);
  const [statusFilter, setStatusFilter] = useState("awaiting_hr");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [activeId, setActiveId] = useState(null);
  const [decision, setDecision] = useState("confirmed");
  const [extendedUntil, setExtendedUntil] = useState("");
  const [notes, setNotes] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [closingId, setClosingId] = useState(null);

  const load = useCallback(async () => {
    const requestId = ++latestRequest.current;
    setLoading(true);
    setLoadError("");
    try {
      const params = new URLSearchParams({ status: statusFilter });
      const res = await fetch(`${API_BASE}/probation-reviews?${params.toString()}`, {
        headers: authHeaders(),
      });
      const data = await parseApiJson(res);
      if (!res.ok || !data.success) {
        throw new Error(data.message || "Failed to load probation reviews");
      }
      if (
        !Array.isArray(data.reviews)
        || SUMMARY_KEYS.some((key) => !Number.isInteger(data.summary?.[key]) || data.summary[key] < 0)
      ) {
        throw new Error("The probation reviews API returned incomplete counts.");
      }
      if (requestId === latestRequest.current) {
        setResult({ filter: statusFilter, reviews: data.reviews, summary: data.summary });
      }
    } catch (err) {
      if (requestId === latestRequest.current) {
        setLoadError(err.message || "Failed to load probation reviews");
        setResult(null);
      }
    } finally {
      if (requestId === latestRequest.current) setLoading(false);
    }
  }, [statusFilter]);

  useRefreshOnNavigate(load, [statusFilter, reloadVersion]);

  const openDecision = (review) => {
    setActiveId(review.id);
    const rec = review.manager_recommendation;
    if (rec === "extend") setDecision("extended");
    else if (rec === "not_recommend") setDecision("failed");
    else setDecision("confirmed");
    setExtendedUntil(defaultExtendDate(review.probation_end_date));
    setNotes("");
    setSuccess("");
    setError("");
  };

  const closeDecision = () => {
    setActiveId(null);
    setNotes("");
    setExtendedUntil("");
  };

  const handleSubmitDecision = async () => {
    if (!activeId) return;
    if (decision === "extended" && !extendedUntil) {
      setError("Select an extension end date.");
      return;
    }
    setSubmitting(true);
    setError("");
    setSuccess("");
    try {
      const payload = {
        probation_review_id: activeId,
        decision,
        notes,
      };
      if (decision === "extended") {
        payload.extended_until = extendedUntil;
      }
      const res = await fetch(`${API_BASE}/probation-decision`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...authHeaders(),
        },
        body: JSON.stringify(payload),
      });
      const data = await parseApiJson(res);
      if (!res.ok || !data.success) {
        throw new Error(data.message || "Failed to submit for Admin approval");
      }
      setSuccess(
        data.message ||
          (data.pending_approval
            ? "Sent to Admin for approval."
            : "Decision applied.")
      );
      closeDecision();
      setReloadVersion((version) => version + 1);
    } catch (err) {
      setError(err.message || "Failed to submit decision");
    } finally {
      setSubmitting(false);
    }
  };

  const closeOverdue = async (review) => {
    const confirmed = window.confirm(
      `Close the overdue probation review for ${review.employee_name}? It will leave the overdue list. Employment status will not change.`
    );
    if (!confirmed) return;
    setClosingId(review.id);
    setError("");
    setSuccess("");
    try {
      const res = await fetch(`${API_BASE}/probation-reviews/${review.id}/close`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...authHeaders(),
        },
        body: "{}",
      });
      const data = await parseApiJson(res);
      if (!res.ok || !data.success) {
        throw new Error(data.message || "Could not close this overdue probation review.");
      }
      setSuccess(data.message || "Overdue probation review closed.");
      setReloadVersion((version) => version + 1);
    } catch (err) {
      setError(err.message || "Could not close this overdue probation review.");
    } finally {
      setClosingId(null);
    }
  };

  const downloadConfirmationLetter = async (adminId) => {
    try {
      const res = await fetch(`${API_BASE}/employees/${adminId}/confirmation-letter/pdf`, {
        headers: authHeaders(),
      });
      if (!res.ok) {
        const data = await parseApiJson(res);
        throw new Error(data.message || "Download failed");
      }
      const contentType = res.headers.get("content-type") || "";
      if (!contentType.toLowerCase().startsWith("application/pdf")) {
        throw new Error("The server did not return a confirmation letter PDF.");
      }
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `confirmation-letter-${adminId}.pdf`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setError(err.message || "Failed to download confirmation letter");
    }
  };

  const summary = result?.summary;
  const reviews = result?.filter === statusFilter ? result.reviews : [];
  const waitingForReviews = loading || (!loadError && result?.filter !== statusFilter);
  const awaitingHr = summary?.awaiting_hr;
  const pendingAdmin = summary?.pending_admin;
  const pendingManager = summary?.pending_manager;
  const overdue = summary?.overdue;

  return (
    <div className="hr-probation-wrapper">
      <button type="button" className="btn-back-updates" onClick={onBack}>
        <ArrowLeft size={16} /> Back to Updates
      </button>

      <div className="hr-probation-card">
        <div className="hr-probation-header">
          <div>
            <h3>Probation Reviews</h3>
            <p>
              Review manager feedback, then choose On role, Extend, or Reject.
              Each choice is sent to Admin for approval. The employee is emailed
              only after Admin approves On role or Extend.
            </p>
          </div>
          <button type="button" className="hr-probation-refresh" onClick={load} disabled={loading}>
            <RefreshCw size={16} /> Refresh
          </button>
        </div>

        {awaitingHr > 0 && (
          <div className="hr-probation-alert" role="status">
            <span className="hr-probation-alert__icon">{awaitingHr}</span>
            <div>
              <strong>
                {awaitingHr === 1
                  ? "1 manager review needs your decision"
                  : `${awaitingHr} manager reviews need your decision`}
              </strong>
              <span>
                Open Awaiting HR decision, choose On role / Extend / Reject, then send to Admin for approval.
              </span>
            </div>
          </div>
        )}

        <div className="hr-probation-summary">
          <div className={`hr-probation-summary__chip${awaitingHr > 0 ? " is-hot" : ""}`}>
            <span className="hr-probation-summary__label">Awaiting HR</span>
            <span className="hr-probation-summary__value">{awaitingHr ?? "—"}</span>
          </div>
          <div className={`hr-probation-summary__chip${pendingAdmin > 0 ? " is-warn" : ""}`}>
            <span className="hr-probation-summary__label">Pending Admin</span>
            <span className="hr-probation-summary__value">{pendingAdmin ?? "—"}</span>
          </div>
          <div className="hr-probation-summary__chip">
            <span className="hr-probation-summary__label">Pending manager</span>
            <span className="hr-probation-summary__value">{pendingManager ?? "—"}</span>
          </div>
          <div className={`hr-probation-summary__chip${overdue > 0 ? " is-danger" : ""}`}>
            <span className="hr-probation-summary__label">Overdue</span>
            <span className="hr-probation-summary__value">{overdue ?? "—"}</span>
          </div>
        </div>

        <div className="hr-probation-filters">
          {STATUS_FILTERS.map((f) => {
            const count = f.countKey ? summary?.[f.countKey] : null;
            return (
              <button
                key={f.value}
                type="button"
                className={statusFilter === f.value ? "active" : ""}
                aria-pressed={statusFilter === f.value}
                onClick={() => setStatusFilter(f.value)}
              >
                {f.label}
                {count != null && count > 0 ? (
                  <span className={`hr-probation-filter-count${f.hot ? " is-hot" : ""}`}>
                    {count}
                  </span>
                ) : null}
              </button>
            );
          })}
        </div>

        {loadError && <p className="hr-probation-error" role="alert">{loadError}</p>}
        {error && <p className="hr-probation-error" role="alert">{error}</p>}
        {success && <p className="hr-probation-success">{success}</p>}

        {waitingForReviews ? (
          <p className="hr-probation-loading">Loading…</p>
        ) : loadError ? null : reviews.length === 0 ? (
          <p className="hr-probation-empty">No probation reviews found for this filter.</p>
        ) : (
          <div className="hr-probation-list">
            {reviews.map((r) => {
              const itemClass = [
                "hr-probation-item",
                r.awaiting_hr_decision ? "awaiting-hr" : "",
                r.overdue ? "overdue" : "",
              ]
                .filter(Boolean)
                .join(" ");
              return (
                <div key={r.id} className={itemClass}>
                  <div className="hr-probation-item-head">
                    <strong>{r.employee_name}</strong>
                    <span>{r.employee_email}</span>
                    <div className="hr-probation-item-badges">
                      {r.awaiting_hr_decision ? (
                        <span className="hr-probation-pill hr-probation-pill--new">
                          Manager feedback
                        </span>
                      ) : null}
                      {r.pending_admin_approval ? (
                        <span className="hr-probation-pill hr-probation-pill--admin">
                          Pending Admin
                        </span>
                      ) : null}
                      {r.overdue ? (
                        <span className="hr-probation-pill hr-probation-pill--overdue">
                          Overdue
                        </span>
                      ) : null}
                    </div>
                  </div>
                  <div className="hr-probation-meta">
                    DOJ: {formatDate(r.doj)} · Probation end: {formatDate(r.probation_end_date)}
                    {r.emp_id ? ` · ID: ${r.emp_id}` : ""}
                  </div>
                  <div className="hr-probation-meta">
                    Status: {r.status === "hr_closed" ? "Closed by HR" : (r.status || "—")}
                  </div>
                  {r.rating && (
                    <div className="hr-probation-meta">
                      Manager rating: {r.rating}
                      {r.manager_recommendation
                        ? ` · ${RECOMMENDATION_LABELS[r.manager_recommendation] || r.manager_recommendation}`
                        : ""}
                    </div>
                  )}
                  {r.feedback && (
                    <p className="hr-probation-feedback">
                      <span className="hr-probation-feedback__label">Manager feedback</span>
                      {r.feedback}
                    </p>
                  )}
                  {r.hr_decision && (
                    <div className="hr-probation-meta">
                      Final decision: {r.hr_decision}
                      {r.extended_until ? ` · Extended until ${formatDate(r.extended_until)}` : ""}
                    </div>
                  )}
                  {r.status === "hr_closed" && !r.hr_decision ? (
                    <div className="hr-probation-meta">
                      Closed from the overdue list. Employment status was not changed.
                    </div>
                  ) : null}
                  {r.hr_decision === "confirmed" && (
                    <button
                      type="button"
                      className="hr-probation-letter-btn"
                      onClick={() => downloadConfirmationLetter(r.admin_id)}
                    >
                      <Download size={14} /> Confirmation letter
                    </button>
                  )}

                  {r.pending_admin_approval ? (
                    <p className="hr-probation-pending-admin">
                      Sent to Admin for approval. If rejected, check Request history and submit again.
                    </p>
                  ) : null}

                  {r.awaiting_hr_decision && activeId === r.id ? (
                    <div className="hr-probation-decision-form">
                      <label>
                        Decision
                        <select value={decision} onChange={(e) => setDecision(e.target.value)}>
                          <option value="confirmed">On role</option>
                          <option value="extended">Extend</option>
                          <option value="failed">Reject</option>
                        </select>
                      </label>
                      {decision === "extended" && (
                        <label>
                          Extend until
                          <input
                            type="date"
                            value={extendedUntil}
                            min={dayAfter(r.probation_end_date)}
                            onChange={(e) => setExtendedUntil(e.target.value)}
                            required
                          />
                        </label>
                      )}
                      <label>
                        Notes
                        <textarea
                          value={notes}
                          onChange={(e) => setNotes(e.target.value)}
                          rows={3}
                          placeholder={
                            decision === "failed"
                              ? "Reason for reject (shared with Admin / exit record)"
                              : "Optional HR notes for Admin and employee mail"
                          }
                        />
                      </label>
                      <div className="hr-probation-actions">
                        <button type="button" onClick={closeDecision} disabled={submitting}>Cancel</button>
                        <button type="button" onClick={handleSubmitDecision} disabled={submitting}>
                          {submitting ? "Submitting…" : "Send to Admin for approval"}
                        </button>
                      </div>
                    </div>
                  ) : r.awaiting_hr_decision ? (
                    <button type="button" className="hr-probation-decide-btn" onClick={() => openDecision(r)}>
                      Record decision
                    </button>
                  ) : r.overdue ? (
                    <button
                      type="button"
                      className="hr-probation-close-btn"
                      onClick={() => closeOverdue(r)}
                      disabled={closingId === r.id}
                    >
                      {closingId === r.id ? "Closing…" : "Close overdue"}
                    </button>
                  ) : null}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};
