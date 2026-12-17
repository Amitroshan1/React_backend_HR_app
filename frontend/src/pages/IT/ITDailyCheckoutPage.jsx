import {LoanCases} from "./LoanCases";
import { OfficerSignature, ReturnInspection } from "./LoanControls";
import { usePagedList } from "../../hooks/usePagedList";
import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "react-toastify";
import {
  approveDayUseRequestAPI,

  downloadDayUseDocumentAPI,
  fetchLoanPageAPI,
  rejectDayUseRequestAPI,
  toastITApiFailure,
} from "./Data";
import { formatDateTimeDDMMYYYY } from "../../utils/dateFormat";
import { dayUseItRemark, dayUseItemsLabel, dayUseTimeline } from "./dayUseDisplay";
import { useNotificationRequest } from "../Notifications/useNotificationRequest";
import "./DailyAssets.css";

const STATUS_LABEL = {
  requested: "Requested",
  approved: "Approved",
  assigned: "Assigned",
  return_requested: "Return requested",
  overdue: "Overdue",
  rejected: "Rejected",
  cancelled: "Cancelled",
  returned: "Returned",
  closed_loss: "Closed after loss review",
};

const FILTERS = [
  { value: "", label: "All" },
  { value: "extensions", label: "Extensions" },
  { value: "incidents", label: "Incidents" },
  { value: "requested", label: "Requested" },
  { value: "approved", label: "Approved" },
  { value: "assigned", label: "Assigned" },
  { value: "return_requested", label: "Return requested" },
  { value: "overdue", label: "Overdue" },
  { value: "returned", label: "Returned" },
  { value: "rejected", label: "Rejected" },
  { value: "cancelled", label: "Cancelled" },
];

function statusClass(status) {
  const key = String(status || "").toLowerCase();
  if (key === "approved" || key === "assigned") return `da-pill da-pill--${key}`;
  if (key === "overdue" || key === "rejected") return "da-pill da-pill--alert";
  if (key === "return_requested") return "da-pill da-pill--warn";
  if (key === "returned" || key === "cancelled") return "da-pill da-pill--muted";
  return "da-pill";
}

function requestItemsLabel(row) {
  return dayUseItemsLabel(row);
}

function TimelineCell({ row }) {
  const t = dayUseTimeline(row);
  return (
    <div className="da-history-times da-history-times--compact">
      <span>
        <em>Requested</em> {formatDateTimeDDMMYYYY(t.requestedAt) || "—"}
      </span>
      <span>
        <em>Assigned</em> {formatDateTimeDDMMYYYY(t.assignedAt) || "—"}
      </span>
      <span>
        <em>Return accepted</em> {formatDateTimeDDMMYYYY(t.returnedAt) || "—"}
      </span>
    </div>
  );
}

export default function ITDailyCheckoutPage({ inventory = false }) {
  const root = inventory ? "/it/inventory" : "/it";
  const navigate = useNavigate();
  const { requestId, clearRequest } = useNotificationRequest();
  const [status, setStatus] = useState("");
  const [busyId, setBusyId] = useState(null);
  const list = usePagedList({
    fetchList: fetchLoanPageAPI, select: body => body.requests || [],
    filters: requestId ? { request_id: requestId } : { status }, append: true, perPage: 10,
  });
  const { rows, loading, reload: loadInbox } = list;

  return (
    <div className="da-page">
      <div className="da-container">
        <header className="da-topbar">
          <button type="button" className="da-back" onClick={() => navigate(root)}>
            ← Back
          </button>
          <div className="da-title-block">
            <p className="da-kicker">{inventory ? "Inventory" : "IT"} · Asset Management</p>
            <h1 className="da-title">Loan assets</h1>
          </div>
          <p className="da-total">
            {loading ? (
              "Loading…"
            ) : (
              <>
                <strong>{list.total}</strong> request{list.total === 1 ? "" : "s"}
              </>
            )}
          </p>
          <button type="button" className="da-btn da-btn--primary" onClick={() => navigate(root + "/daily-checkout/pool")}>Manage loan pool</button>
        </header>

        <p className="da-sub">
          Approve requests, then assign an inventory unit and record accessory comments on the assign page.
        </p>

        <OfficerSignature />
        <div className="da-toolbar">
          <button type="button" className="da-btn da-btn--ghost" disabled={loading} onClick={() => loadInbox()}>Refresh</button>
          <div className="da-filters">
            {requestId ? <button type="button" onClick={() => { setStatus(""); clearRequest(); }}>Show all requests</button> : FILTERS.map((f) => (
              <button
                key={f.value || "all"}
                type="button"
                className={status === f.value ? "active" : ""}
                onClick={() => setStatus(f.value)}
              >
                {f.label}
              </button>
            ))}
          </div>
        </div>

        {loading ? (
          <p className="da-muted da-loading">Loading…</p>
        ) : (
              <div className="da-table-wrap it-m-scroll--cards">
            <table className="da-table">
              <thead>
                <tr>
                  <th>Code</th>
                  <th>Employee</th>
                  <th>Items</th>
                  <th>Status</th>
                  <th>Timeline</th>
                  <th>Notes</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {rows.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="da-empty it-m-empty">
                      No requests in this filter.
                    </td>
                  </tr>
                ) : (
                  rows.map((r) => {
                    const remark = dayUseItRemark(r);
                    return (
                    <tr key={r.id}>
                      <td data-label="Code">
                        <span className="da-code">{r.request_code}</span>
                      </td>
                      <td data-label="Employee">
                        <div className="da-cell-stack">
                          <strong>{r.requester_name}</strong>
                          <span>{r.requester_emp_id}</span>
                        </div>
                      </td>
                      <td data-label="Items">
                        <span className="da-items-cell" title={requestItemsLabel(r)}>
                          {requestItemsLabel(r)}
                        </span>
                      </td>
                      <td data-label="Status">
                        <span className={statusClass(r.status)}>{STATUS_LABEL[r.status] || r.status}</span>
                        {r.overdue_notified_at && r.status === "return_requested" && <strong className="loan-detail">Overdue until received</strong>}
                        {r.assignment?.devices?.map(unit=><span key={unit.asset_unit_id} className="loan-detail">
                          {unit.unit_code || unit.asset_name} · {r.assignment.fulfillment?.inspections?.[unit.asset_unit_id]?.condition || (r.status==="returned" ? "Returned" : "On loan")}
                        </span>)}
                      </td>
                      <td data-label="Timeline">
                        <TimelineCell row={r} />
                      </td>
                          <td data-label="Notes">
                            <div className="da-notes-cell">
                              <span title={r.requested_notes || ""}>
                                {r.requested_notes?.trim() ? r.requested_notes : "—"}
                              </span>
                              {["requested","approved"].includes(r.status) && Date.parse(r.expected_return_at) <= Date.now() && <strong>Expired · reject and request a new date</strong>}
                              {r.expected_return_at ? (
                                <span className="da-muted da-due-line">
                                  Due {formatDateTimeDDMMYYYY(r.expected_return_at)}
                                </span>
                              ) : null}
                              {remark.text ? (
                                <span
                                  className="da-due-line"
                                  style={
                                    String(r.status || "").toLowerCase() === "rejected"
                                      ? { color: "#b91c1c" }
                                      : undefined
                                  }
                                >
                                  {remark.label}: {remark.text}
                                </span>
                              ) : null}
                            </div>
                          </td>
                      <td className="da-actions" data-label="Action">
                        <LoanCases row={r} staff inventory={inventory} reload={loadInbox}/>
                        {r.status === "requested" && (
                          <>
                            <button
                              type="button"
                              className="da-btn da-btn--primary"
                              disabled={busyId === r.id}
                              onClick={async () => {
                                setBusyId(r.id);
                                try {
                                  await approveDayUseRequestAPI(r.id);
                                  toast.success("Approved");
                                  await loadInbox();
                                } catch (err) {
                                  toastITApiFailure(err);
                                } finally {
                                  setBusyId(null);
                                }
                              }}
                            >
                              Approve
                            </button>
                          </>
                        )}
                        {["requested","approved"].includes(r.status) && (
                          <>
                            <button
                              type="button"
                              className="da-btn da-btn--danger"
                              disabled={busyId === r.id}
                              onClick={async () => {
                                const reason = window.prompt("Rejection reason");
                                if (!reason) return;
                                setBusyId(r.id);
                                try {
                                  await rejectDayUseRequestAPI(r.id, reason);
                                  toast.success("Rejected");
                                  await loadInbox();
                                } catch (err) {
                                  toastITApiFailure(err);
                                } finally {
                                  setBusyId(null);
                                }
                              }}
                            >
                              Reject
                            </button>
                          </>
                        )}
                        {r.status === "approved" && (
                          <button
                            type="button"
                            className="da-btn da-btn--primary"
                            disabled={busyId === r.id}
                            onClick={() => navigate(`${root}/daily-checkout/assign/${r.id}`)}
                          >
                            Assign unit
                          </button>
                        )}
                        {["assigned", "overdue", "return_requested"].includes(r.status) && (
                          <>
                            {!r.documents?.acceptance && <span className="loan-detail">Awaiting borrower acknowledgement</span>}
                            <ReturnInspection row={r} reload={loadInbox} />
                          </>
                        )}
                        {r.documents?.acceptance && (
                          <button
                            type="button"
                            className="da-btn da-btn--ghost"
                            onClick={() =>
                              downloadDayUseDocumentAPI(r.id, "acceptance").catch((err) =>
                                toastITApiFailure(err),
                              )
                            }
                          >
                            Acceptance PDF
                          </button>
                        )}
                        {r.documents?.return_ack && (
                          <button
                            type="button"
                            className="da-btn da-btn--ghost"
                            onClick={() =>
                              downloadDayUseDocumentAPI(r.id, "return_ack").catch((err) =>
                                toastITApiFailure(err),
                              )
                            }
                          >
                            Return PDF
                          </button>
                        )}
                      </td>
                    </tr>
                    );
                  })
                )}
              </tbody>
            </table>
              </div>
        )}
        {list.error && <p role="alert">{list.error.message}</p>}
        {(list.page < list.pages || list.error) && (
          <button type="button" className="da-btn da-btn--ghost" disabled={loading}
            onClick={() => list.error ? list.retry() : list.setPage(list.page + 1)}>
            {loading ? "Loading…" : list.error ? "Retry" : "Load 10 more"}
          </button>
        )}
      </div>
    </div>
  );
}
