import { useEffect, useState } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import { FiArrowLeft, FiCalendar, FiClock } from "react-icons/fi";
import { getAccessToken } from "../../utils/authSession";
import { formatDate, formatDateTimeIST } from "../../utils/dateFormat";
import "./EmployeeRequestDetails.css";

const dateRange = (start, end) =>
  start === end ? formatDate(start) : `${formatDate(start)} – ${formatDate(end)}`;

function DecisionHistory({ entries, empty }) {
  if (!entries.length) return <p className="request-detail-muted">{empty}</p>;
  return (
    <ol className="request-detail-timeline">
      {entries.map((entry, index) => (
        <li key={index}>
          <strong>{entry.status || entry.action}{entry.step && ` · ${entry.step}`}</strong>
          <span>{entry.name || "Reviewer not recorded"}{entry.actor_role && ` (${entry.actor_role})`} · {formatDateTimeIST(entry.at, "Date not recorded")}</span>
          {entry.day && <span>Affected date {dateRange(entry.day, entry.end_day || entry.day)}</span>}
          {entry.previous?.start_date && entry.start_date && (
            <span>Dates: {dateRange(entry.previous.start_date, entry.previous.end_date)} → {dateRange(entry.start_date, entry.end_date)}</span>
          )}
          {entry.leave_type && <span>Outcome: {entry.leave_type}</span>}
          {entry.note && <p>{entry.note}</p>}
        </li>
      ))}
    </ol>
  );
}

export function EmployeeRequestDetails({ kind }) {
  const { requestId } = useParams();
  const { search } = useLocation();
  const [retry, setRetry] = useState(0);
  const [result, setResult] = useState(null);
  const heading = kind === "leave" ? "Leave request details" : "Work from home request details";
  const path = kind === "leave" ? `/leaves${search}` : "/wfh";
  const endpoint = `/api/leave/request-details/${kind}/${encodeURIComponent(requestId)}`;

  useEffect(() => {
    const controller = new AbortController();
    const token = getAccessToken();
    fetch(endpoint, {
      signal: controller.signal,
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    }).then(async (response) => {
      if (!response.ok) throw new Error(response.status === 404 ? "Request not found." : "Could not load request details.");
      const body = await response.json();
      if (!controller.signal.aborted) setResult({ endpoint, retry, request: body.request });
    }).catch((error) => {
      if (!controller.signal.aborted) setResult({ endpoint, retry, error: error.message });
    });
    return () => controller.abort();
  }, [endpoint, retry]);

  const current = result?.endpoint === endpoint && result.retry === retry ? result : null;
  const request = current?.request;
  const approval = request?.decisions.findLast((entry) => entry.status === "Approved" && entry.action === "approve");
  const approvedAt = approval?.at || request?.approved_at;

  return (
    <main className="request-detail-page">
      <Link className="request-detail-back" to={path}><FiArrowLeft aria-hidden="true" /> {kind === "leave" ? "Leave requests" : "Work from home requests"}</Link>
      <header className="request-detail-header">
        <div className="request-detail-icon"><FiCalendar aria-hidden="true" /></div>
        <div><h1>{heading}</h1>{request && <p>{request.type} · #{request.id}</p>}</div>
        {request && <Status value={request.status} />}
      </header>
      {!current && <p role="status">Loading request details…</p>}
      {current?.error && <p role="alert">{current.error} <button className="request-details-link" type="button" onClick={() => setRetry(value => value + 1)}>Retry</button></p>}
      {request && (
        <>
          <section className="request-detail-card">
            <h2>Request summary</h2>
            <dl className="request-detail-facts">
              <div><dt>Requested dates</dt><dd>{dateRange(request.start_date, request.end_date)}</dd></div>
              <div><dt>Submitted</dt><dd>{formatDateTimeIST(request.created_at)}</dd></div>
              {kind === "leave" && <div><dt>Paid / unpaid days</dt><dd>{request.paid_days ?? "—"} / {request.unpaid_days ?? "—"}</dd></div>}
              {(approvedAt || request.status === "Approved") && <>
                <div><dt>Last approved on</dt><dd>{formatDateTimeIST(approvedAt, "Date not recorded")}</dd></div>
                <div><dt>Approved by</dt><dd>{approval?.name || "Reviewer not recorded"}</dd></div>
              </>}
            </dl>
            <h3>Reason</h3><p className="request-detail-text">{request.reason || "No reason provided."}</p>
          </section>
          <section className="request-detail-card">
            <h2><FiClock aria-hidden="true" /> Approval history</h2>
            <DecisionHistory entries={request.decisions} empty={request.status === "Pending" ? "Awaiting a decision." : "No approval history was recorded."} />
          </section>
          <section className="request-detail-card">
            <h2>Attendance changes</h2>
            {!request.changes.length && <p className="request-detail-muted">No attendance changes were requested for this request.</p>}
            {request.changes.map(change => (
              <article className="request-detail-change" key={change.id}>
                <header><h3>{dateRange(change.start_date, change.end_date)}</h3><Status value={change.status} /></header>
                <dl className="request-detail-facts">
                  <div><dt>From</dt><dd>{change.original_type}{change.original_status && ` · ${change.original_status}`}</dd></div>
                  <div><dt>{change.status === "Approved" ? "Approved outcome" : "Requested outcome"}</dt><dd>{change.outcome}</dd></div>
                  <div><dt>Submitted</dt><dd>{formatDateTimeIST(change.created_at)}</dd></div>
                </dl>
                {change.reason && <><h4>Reason for change</h4><p className="request-detail-text">{change.reason}</p></>}
                <DecisionHistory entries={change.decisions} empty="No decisions recorded for this change." />
              </article>
            ))}
          </section>
        </>
      )}
    </main>
  );
}

function Status({ value }) {
  return <span className="request-detail-status" data-status={value}>{value}</span>;
}
