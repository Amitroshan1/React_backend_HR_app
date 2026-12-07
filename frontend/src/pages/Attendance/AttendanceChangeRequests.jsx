import { useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { ArrowLeft, CalendarClock, ChevronDown } from "lucide-react";
import { useManagerPage } from "../Manager/useManagerPage";
import { ChangeRequestForm, PunchCorrectionForm } from "./AttendanceChanges";
import { changeRequest, formatPunch } from "./attendanceChangeApi";
import { formatDateDDMMYYYY } from "../../utils/dateFormat";
import "./AttendanceChangeRequests.css";

const KIND_LABEL = {
  correction: "Punch correction",
  leave: "Leave change",
  wfh: "Convert work from home to leave",
};

function RequestDetails({ item }) {
  const correction = item.kind === "correction";
  return (
    <div className="acr-details">
      <div className="acr-compare">
        <div>
          <strong>Original record</strong>
          <p>{correction
            ? formatPunch(item.original?.punch_in) + " to " + formatPunch(item.original?.punch_out)
            : (item.original?.leave_type || "Work from home") + " (" + (item.original?.status || "—") + ")"}</p>
        </div>
        <div>
          <strong>Requested change</strong>
          <p>{correction
            ? formatPunch(item.proposed_times?.punch_in) + " to " + formatPunch(item.proposed_times?.punch_out)
            : item.leave_type}</p>
        </div>
      </div>
      <p><strong>Reason</strong> {item.reason}</p>
      {item.support_query_id && <p>HR query #{item.support_query_id}{item.support_status ? " (" + item.support_status + ")" : ""}</p>}
      {item.history?.length > 0 && (
        <ul className="acr-decisions" aria-label="Review history">
          {item.history.map((step, index) => (
            <li key={index}>{[step.name, step.status, step.note].filter(Boolean).join(" · ")}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

function RequestHistory() {
  const page = useManagerPage("employee-attendance-history", async ({ before }) => {
    const query = before === null ? "" : "?" + new URLSearchParams({ before });
    const result = await changeRequest("/mine/history" + query);
    return { items: result.requests, next_cursor: result.next_cursor };
  });
  const [editing, setEditing] = useState(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [actionError, setActionError] = useState("");

  async function withdraw(item) {
    setBusy(true);
    setActionError("");
    try {
      await changeRequest("/mine/" + item.id + "/withdraw", "POST");
      setNotice("Request withdrawn.");
      await page.reload();
    } catch (error) {
      setActionError(error.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="acr-card" aria-labelledby="acr-history-heading">
      <h2 id="acr-history-heading">Request history</h2>
      <p className="acr-muted">Newest requests first. Expand a request to see its details and review notes.</p>
      {notice && <p className="acr-notice" role="status">{notice}</p>}
      {actionError && <p className="acr-error" role="alert">{actionError}</p>}
      {page.loading && <p role="status">Loading requests…</p>}
      {!page.loading && !page.error && !page.requests.length && <p className="acr-muted">No attendance change requests yet.</p>}
      <div className="acr-history">
        {page.requests.map(item => (
          <details className="acr-row" key={item.id}>
            <summary>
              <span className="acr-kind"><strong>{KIND_LABEL[item.kind]}</strong><span>{formatDateDDMMYYYY(item.day)}</span></span>
              <span className="acr-reviewer">{item.approver || (item.support_query_id ? "HR review" : "—")}</span>
              <span className="acr-status" data-status={item.status}>{item.status}</span>
              <ChevronDown size={16} aria-hidden="true" />
            </summary>
            <RequestDetails item={item} />
            {item.status === "Pending" && (
              <div className="acr-actions">
                {item.kind !== "correction" && <button type="button" disabled={busy} onClick={() => setEditing(item.id)}>Amend</button>}
                {item.can_withdraw && <button type="button" disabled={busy} onClick={() => withdraw(item)}>Withdraw</button>}
              </div>
            )}
            {editing === item.id && (
              <ChangeRequestForm
                source={{ ...item, id: item.source_id, changeId: item.id, from: item.original.start_date,
                  to: item.original.end_date, status: item.original.status }}
                onClose={() => setEditing(null)}
                onSubmitted={async () => {
                  setEditing(null);
                  setNotice("Request amended.");
                  await page.reload();
                }}
              />
            )}
          </details>
        ))}
      </div>
      {page.error && <p className="acr-error" role="alert">{page.error}</p>}
      {page.cursor !== null && (
        <button className="acr-more" type="button" disabled={page.loadingMore} onClick={page.loadMore}>
          {page.loadingMore ? "Loading…" : page.error ? "Retry loading more" : "Load 5 more"}
        </button>
      )}
      {page.error && page.cursor === null && (
        <button type="button" onClick={() => page.reload()}>Retry</button>
      )}
    </section>
  );
}

export default function AttendanceChangeRequests() {
  const { search } = useLocation();
  const [historyOpen, setHistoryOpen] = useState(false);
  const [notice, setNotice] = useState("");
  const [formKey, setFormKey] = useState(0);

  return (
    <main className="acr-page">
      <Link className="acr-back" to={"/attendance" + search}><ArrowLeft size={17} aria-hidden="true" /> Back to Attendance</Link>
      <header className="acr-header">
        <span className="acr-icon"><CalendarClock size={24} aria-hidden="true" /></span>
        <div><h1>Attendance Change Request</h1><p>Correct a missed or incorrect punch and follow your request through review.</p></div>
      </header>
      <nav className="acr-nav" aria-label="Attendance request views">
        <button type="button" aria-pressed={!historyOpen} onClick={() => setHistoryOpen(false)}>New request</button>
        <button type="button" aria-pressed={historyOpen} onClick={() => setHistoryOpen(true)}>Request history</button>
      </nav>
      {notice && <p className="acr-notice" role="status">{notice}</p>}
      {historyOpen ? <RequestHistory /> : (
        <section className="acr-card" aria-labelledby="acr-form-heading">
          <h2 id="acr-form-heading">Request a punch correction</h2>
          <PunchCorrectionForm key={formKey} onSubmitted={item => {
            setNotice(item.approver ? "Request sent to " + item.approver + ". Status is " + item.status + "."
              : "Request saved. HR has been asked to resolve the manager assignment.");
            setFormKey(value => value + 1);
          }} />
          <p className="acr-related">To change an existing request, open it in <Link to="/leaves">Leave</Link> or <Link to="/wfh">Work From Home</Link>.</p>
        </section>
      )}
    </main>
  );
}
