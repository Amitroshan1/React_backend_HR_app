import { useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { ArrowLeft, ArrowUpRight, CalendarClock, ChevronDown, History, PencilLine } from "lucide-react";
import { useManagerPage } from "../Manager/useManagerPage";
import { ChangeRequestForm, PunchCorrectionForm, PunchSessionSummary } from "./AttendanceChanges";
import { changeRequest } from "./attendanceChangeApi";
import { formatDateDDMMYYYY, formatDateTimeIST } from "../../utils/dateFormat";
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
          {correction ? <PunchSessionSummary punch={item.original} />
            : <p>{item.original?.leave_type || "Work from home"} ({item.original?.status || "—"})</p>}
        </div>
        <div>
          <strong>Requested change</strong>
          {correction ? <PunchSessionSummary punch={item.proposed_times} /> : <p>{item.leave_type}</p>}
        </div>
      </div>
      <p><strong>Reason</strong> {item.reason}</p>
      {item.support_query_id && <p>HR query #{item.support_query_id}{item.support_status ? " (" + item.support_status + ")" : ""}</p>}
      {item.history?.length > 0 && (
        <ul className="acr-decisions" aria-label="Review history">
          {item.history.map((step, index) => (
            <li key={index}>{[step.name, step.actor_role, step.status, step.at && formatDateTimeIST(step.at), step.note].filter(Boolean).join(" · ")}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

function periodFromSearch(search) {
  const params = new URLSearchParams(search);
  const now = new Date();
  const month = Number(params.get("month"));
  const year = Number(params.get("year"));
  return {
    month: Number.isInteger(month) && month >= 1 && month <= 12 ? month : now.getMonth() + 1,
    year: Number.isInteger(year) && year >= 2000 && year <= 2100 ? year : now.getFullYear(),
  };
}

function RequestHistory() {
  const { search } = useLocation();
  const initial = periodFromSearch(search);
  const [month, setMonth] = useState(initial.month);
  const [year, setYear] = useState(initial.year);
  const years = [new Date().getFullYear() - 1, new Date().getFullYear(), new Date().getFullYear() + 1];
  if (!years.includes(year)) years.push(year);
  const period = `${MONTHS[month - 1]} ${year}`;
  const page = useManagerPage(`${month}:${year}`, async ({ before }) => {
    const params = new URLSearchParams({
      month: String(month),
      year: String(year),
      limit: before === null ? "5" : "10",
    });
    if (before !== null) params.set("before", String(before));
    const result = await changeRequest("/mine/history?" + params);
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
      <div className="acr-history-header">
        <h2 id="acr-history-heading">Request history</h2>
        <div className="acr-period">
        <label>Month
          <select value={month} onChange={(event) => setMonth(Number(event.target.value))}>
            {MONTHS.map((name, index) => <option key={name} value={index + 1}>{name}</option>)}
          </select>
        </label>
        <label>Year
          <select value={year} onChange={(event) => setYear(Number(event.target.value))}>
            {years.map((value) => <option key={value} value={value}>{value}</option>)}
          </select>
        </label>
        </div>
      </div>
      {notice && <p className="acr-notice" role="status">{notice}</p>}
      {actionError && <p className="acr-error" role="alert">{actionError}</p>}
      {page.loading && <p role="status">Loading requests…</p>}
      {!page.loading && !page.error && !page.requests.length && (
        <div className="acr-empty"><History size={22} aria-hidden="true" /><p>No requests for {period}.</p></div>
      )}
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
          {page.loadingMore ? "Loading…" : page.error ? "Retry loading more" : "Load 10 more"}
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
      <header className="acr-header">
        <Link className="acr-back" to={"/attendance" + search}><ArrowLeft size={16} aria-hidden="true" /> Back to Attendance</Link>
        <div className="acr-title">
          <span className="acr-icon"><CalendarClock size={26} aria-hidden="true" /></span>
          <div><h1>Attendance Change Request</h1><p>Correct a missed or incorrect punch and track its review.</p></div>
        </div>
      </header>
      <nav className="acr-nav" aria-label="Attendance request views">
        <button type="button" aria-pressed={!historyOpen} onClick={() => setHistoryOpen(false)}><PencilLine size={17} aria-hidden="true" /> New request</button>
        <button type="button" aria-pressed={historyOpen} onClick={() => setHistoryOpen(true)}><History size={17} aria-hidden="true" /> Request history</button>
      </nav>
      {notice && <p className="acr-notice" role="status">{notice}</p>}
      {historyOpen ? <RequestHistory /> : (
        <section className="acr-card" aria-labelledby="acr-form-heading">
          <h2 id="acr-form-heading">Request a punch correction</h2>
          <PunchCorrectionForm key={formKey} workspace onSubmitted={item => {
            setNotice(item.approver ? "Request sent to " + item.approver + ". Status is " + item.status + "."
              : "Request saved. HR has been asked to resolve the manager assignment.");
            setFormKey(value => value + 1);
          }} />
          <div className="acr-related">
            <span>Changing an existing request?</span>
            <Link to="/leaves">Leave <ArrowUpRight size={14} aria-hidden="true" /></Link>
            <Link to="/wfh">Work From Home <ArrowUpRight size={14} aria-hidden="true" /></Link>
          </div>
        </section>
      )}
    </main>
  );
}
