import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowLeft, RefreshCw, X } from "lucide-react";
import { PunchSessionSummary } from "../Attendance/AttendanceChanges";
import { changeRequest } from "../Attendance/attendanceChangeApi";
import { formatDateTimeIST } from "../../utils/dateFormat";
import "./HrAttendanceChanges.css";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const EMPTY_SUMMARY = { all: 0, open: 0, approved: 0, rejected: 0 };

const KIND = {
  wfh: "Convert WFH to leave",
  leave: "Leave change",
  correction: "Punch correction",
};

const FILTERS = [
  { id: "all", label: "All" },
  { id: "open", label: "In review" },
  { id: "approved", label: "Approved" },
  { id: "rejected", label: "Rejected" },
];

function statusKey(status) {
  return String(status || "").toLowerCase();
}

function statusClass(status) {
  const key = statusKey(status);
  if (key === "approved") return "hr-change-pill hr-change-pill--ok";
  if (key === "rejected" || key === "outdated") return "hr-change-pill hr-change-pill--bad";
  if (key === "l1 approved" || key === "needs hr") return "hr-change-pill hr-change-pill--info";
  if (key === "withdrawn" || key === "returned") return "hr-change-pill hr-change-pill--muted";
  return "hr-change-pill";
}

function dates(item) {
  if (item.end_day && item.end_day !== item.day) return `${item.day} to ${item.end_day}`;
  return item.day;
}

function decision(item) {
  const history = Array.isArray(item.history) ? item.history : [];
  const last = [...history].reverse().find((entry) =>
    entry && (["Approved", "Rejected"].includes(item.status) ? entry.status === item.status : entry.note || entry.action)
  );
  if (!last) return "";
  const who = last.name || "Reviewer not recorded";
  const reviewer = last.actor_role ? `${who} (${last.actor_role})` : who;
  if (["Approved", "Rejected"].includes(item.status)) {
    return `${item.status} by ${reviewer}${last.at ? ` · ${formatDateTimeIST(last.at)} IST` : ""}${last.note ? ` · ${last.note}` : ""}`;
  }
  return `${reviewer} · ${last.action || "updated"}${last.note ? `: ${last.note}` : ""}`;
}

function RequestDetails({ item, deciding, error, onReview, onClose }) {
  const dialog = useRef(null);
  const [rejection, setRejection] = useState(false);
  const [reason, setReason] = useState("");
  const inReview = ["Pending", "L1 Approved", "Needs HR"].includes(item.status);
  const blocked = item.company_decision_block || item.company_approval_block ||
    (inReview && !("can_company_reject" in item) ? "The attendance API needs an update before HR can act." : "");
  const blockedId = blocked ? "hr-attendance-decision-block" : undefined;
  const correction = item.kind === "correction";
  const original = item.original || {};

  useEffect(() => {
    const element = dialog.current;
    if (!element.open) element.showModal();
  }, []);

  return (
    <dialog ref={dialog} className="hr-change-dialog" aria-labelledby="hr-attendance-details-title"
      onClose={onClose} onCancel={(event) => { if (deciding) event.preventDefault(); }}>
      <header className="hr-change-dialog-head">
        <div>
          <h3 id="hr-attendance-details-title">{KIND[item.kind] || item.kind}</h3>
          <p>{item.employee} · {dates(item)}</p>
        </div>
        <span className={statusClass(item.status)}>{item.status}</span>
        <button type="button" className="hr-change-close" aria-label="Close request details"
          disabled={Boolean(deciding)} onClick={() => dialog.current.close()}><X size={20} aria-hidden /></button>
      </header>

      <div className="hr-change-dialog-body">
        <div className="hr-change-comparison">
          <section>
            <h4>Original record</h4>
            {correction ? (original.punch_in || original.punch_out || original.sessions?.length ?
              <PunchSessionSummary punch={original} /> : <p>No punches recorded.</p>) : (
              <>
                <p>{original.leave_type || (item.kind === "wfh" ? "Work from home" : "Leave")}{original.status && ` · ${original.status}`}</p>
                {original.start_date && <p>{dates({ day: original.start_date, end_day: original.end_date })}</p>}
                {original.reason && <p>{original.reason}</p>}
              </>
            )}
          </section>
          <section>
            <h4>Requested change{correction ? " (IST)" : ""}</h4>
            {correction && item.proposed_times ? <PunchSessionSummary punch={item.proposed_times} /> : <p>{item.leave_type}</p>}
          </section>
        </div>
        <section className="hr-change-detail-section">
          <h4>Reason for request</h4>
          <p>{item.reason || "No reason recorded."}</p>
        </section>
        <section className="hr-change-detail-section">
          <h4>Review history</h4>
          {item.history?.length ? (
            <ol className="hr-change-history">
              {item.history.map((entry, index) => (
                <li key={index}>
                  <strong>{entry.status || entry.action || "Updated"}</strong>
                  <p>{entry.name || "Reviewer not recorded"}{entry.actor_role && ` (${entry.actor_role})`}
                    {entry.at && ` · ${formatDateTimeIST(entry.at)} IST`}</p>
                  {entry.note && <p>{entry.note}</p>}
                </li>
              ))}
            </ol>
          ) : <p>No decisions recorded yet.</p>}
          {item.support_query_id && <p>HR support query #{item.support_query_id}{item.support_status && ` · ${item.support_status}`}</p>}
        </section>
        {error && <p className="hr-change-alert" role="alert">{error}</p>}
        {blocked && <p className="hr-change-note" id={blockedId}>{blocked}</p>}
      </div>

      {inReview && (
        <form className="hr-change-dialog-footer" onSubmit={(event) => {
          event.preventDefault();
          if (rejection && reason.trim()) onReview("reject", reason.trim());
        }}>
          {rejection && item.can_company_reject && (
            <label className="hr-change-rejection">Reason for rejection
              <textarea required maxLength={255} value={reason} disabled={Boolean(deciding)}
                onChange={(event) => setReason(event.target.value)} />
            </label>
          )}
          <div className="hr-change-actions">
            {rejection ? (
              <>
                <button type="button" className="hr-change-refresh" disabled={Boolean(deciding)}
                  onClick={() => setRejection(false)}>Cancel</button>
                <button type="submit" className="hr-change-reject" disabled={Boolean(deciding) || !item.can_company_reject || !reason.trim()}>
                  {deciding === "reject" ? "Rejecting…" : "Confirm rejection"}
                </button>
              </>
            ) : (
              <>
                <button type="button" className="hr-change-reject" aria-describedby={item.company_approval_block ? undefined : blockedId}
                  disabled={Boolean(deciding) || !item.can_company_reject} onClick={() => setRejection(true)}>Reject</button>
                <button type="button" className="hr-change-approve" aria-describedby={blockedId}
                  disabled={Boolean(deciding) || !item.can_company_approve} onClick={() => onReview("approve")}>
                  {deciding === "approve" ? "Approving…" : "Approve"}
                </button>
              </>
            )}
          </div>
        </form>
      )}
    </dialog>
  );
}

export function HrAttendanceChanges({ onBack }) {
  const now = new Date();
  const [month, setMonth] = useState(now.getMonth() + 1);
  const [year, setYear] = useState(now.getFullYear());
  const [rows, setRows] = useState([]);
  const [summary, setSummary] = useState(EMPTY_SUMMARY);
  const [cursor, setCursor] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [deciding, setDeciding] = useState(null);
  const [selected, setSelected] = useState(null);
  const [decisionError, setDecisionError] = useState("");
  const approvalInFlight = useRef(false);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [filter, setFilter] = useState("all");
  const requestId = useRef(0);
  const busy = useRef(false);
  const years = [now.getFullYear() - 1, now.getFullYear(), now.getFullYear() + 1];
  const period = `${MONTHS[month - 1]} ${year}`;

  const load = useCallback(async (before = null) => {
    if (before !== null && busy.current) return;
    busy.current = true;
    const id = ++requestId.current;
    if (before === null) {
      setLoading(true);
      setLoadingMore(false);
      setRows([]);
      setCursor(null);
      setSummary(EMPTY_SUMMARY);
    } else {
      setLoadingMore(true);
    }
    setError("");
    try {
      const params = new URLSearchParams({
        month: String(month),
        year: String(year),
        status: filter,
        limit: before === null ? "5" : "10",
      });
      if (before !== null) params.set("before", String(before));
      const result = await changeRequest("/company?" + params);
      if (requestId.current !== id) return;
      const next = result.requests || [];
      setRows((previous) => before === null ? next : [...previous, ...next]);
      setCursor(result.next_cursor ?? null);
      if (before === null) setSummary(result.summary || EMPTY_SUMMARY);
    } catch (failure) {
      if (requestId.current === id) setError(failure.message);
    } finally {
      if (requestId.current === id) {
        busy.current = false;
        setLoading(false);
        setLoadingMore(false);
      }
    }
  }, [month, year, filter]);

  useEffect(() => {
    void load(null);
    return () => { requestId.current += 1; };
  }, [load]);

  async function review(item, action, note) {
    if (approvalInFlight.current || busy.current) return;
    approvalInFlight.current = true;
    setDeciding(action);
    setDecisionError("");
    setNotice("");
    try {
      const { request: updated } = await changeRequest(`/company/${item.id}/${action}`, "POST", {
        revision: item.revision,
        ...(action === "reject" ? { note } : {}),
      });
      setSelected(updated);
      await load(null);
      setNotice(`${item.employee}'s request is now ${updated.status.toLowerCase()}. ${decision(updated)}`);
    } catch (failure) {
      setDecisionError(failure.message);
    } finally {
      approvalInFlight.current = false;
      setDeciding(null);
    }
  }

  const emptyMessage = summary.all
    ? `No ${filter === "open" ? "in-review" : filter} requests in ${period}.`
    : `No change was applied in ${period}. Nothing was requested for this month.`;

  return (
    <div className="hr-change-page">
      <button className="btn-back-updates" type="button" onClick={onBack}>
        <ArrowLeft size={16} aria-hidden /> Back to Updates
      </button>
      <section className="hr-change-card" aria-label="Attendance change requests">
        <header className="hr-change-card__head">
          <div>
            <h3>Attendance change requests</h3>
            <p>Approve or reject eligible requests. The decision records the reviewer and time.</p>
          </div>
          <button className="hr-change-refresh" type="button" onClick={() => load(null)} disabled={loading || loadingMore || deciding !== null}>
            <RefreshCw size={16} aria-hidden /> {loading ? "Loading…" : "Refresh"}
          </button>
        </header>

        <div className="hr-change-period">
          <label>Month
            <select disabled={deciding !== null} value={month} onChange={(event) => {
              const next = Number(event.target.value);
              if (next === month) return;
              setCursor(null);
              setMonth(next);
            }}>
              {MONTHS.map((name, index) => <option key={name} value={index + 1}>{name}</option>)}
            </select>
          </label>
          <label>Year
            <select disabled={deciding !== null} value={year} onChange={(event) => {
              const next = Number(event.target.value);
              if (next === year) return;
              setCursor(null);
              setYear(next);
            }}>
              {years.map((value) => <option key={value} value={value}>{value}</option>)}
            </select>
          </label>
        </div>

        <div className="hr-change-summary">
          <div className={`hr-change-chip${summary.open ? " is-hot" : ""}`}>
            <span>In review</span>
            <strong>{summary.open}</strong>
          </div>
          <div className="hr-change-chip is-ok">
            <span>Approved</span>
            <strong>{summary.approved}</strong>
          </div>
          <div className={`hr-change-chip${summary.rejected ? " is-bad" : ""}`}>
            <span>Rejected</span>
            <strong>{summary.rejected}</strong>
          </div>
          <div className="hr-change-chip">
            <span>Total</span>
            <strong>{summary.all}</strong>
          </div>
        </div>

        <div className="hr-change-filters" role="tablist" aria-label="Filter requests">
          {FILTERS.map((item) => (
            <button
              key={item.id}
              type="button"
              className={filter === item.id ? "active" : ""}
              aria-pressed={filter === item.id}
              disabled={deciding !== null}
              onClick={() => {
                if (item.id === filter) return;
                setCursor(null);
                setFilter(item.id);
              }}
            >
              {item.label}
              <span>{summary[item.id]}</span>
            </button>
          ))}
        </div>

        {error && <p className="hr-change-alert" role="alert">{error}</p>}
        {notice && <p className="hr-change-notice" role="status">{notice}</p>}
        {loading && !rows.length ? <p className="hr-change-empty">Loading {period}…</p> : null}
        {!loading && !error && !rows.length ? <p className="hr-change-empty">{emptyMessage}</p> : null}

        {rows.length > 0 && (
          <ul className="hr-change-list">
            {rows.map((item) => (
              <li key={item.id} className="hr-change-item">
                <div>
                  <strong>{item.employee}</strong>
                  <p className="hr-change-meta">{dates(item)} · {KIND[item.kind] || item.kind}</p>
                </div>
                <div className="hr-change-actions">
                  <span className={statusClass(item.status)}>{item.status}</span>
                  <button type="button" className="hr-change-refresh" aria-haspopup="dialog" disabled={loadingMore}
                    onClick={() => { setDecisionError(""); setSelected(item); }}>View details</button>
                </div>
              </li>
            ))}
          </ul>
        )}
        {cursor !== null && (
          <button className="hr-change-more" type="button" onClick={() => load(cursor)} disabled={loadingMore || deciding !== null}>
            {loadingMore ? "Loading…" : "Load 10 more"}
          </button>
        )}
      </section>
      {selected && <RequestDetails key={selected.id} item={selected} deciding={deciding}
        error={decisionError} onClose={() => setSelected(null)}
        onReview={(action, note) => review(selected, action, note)} />}
    </div>
  );
}
