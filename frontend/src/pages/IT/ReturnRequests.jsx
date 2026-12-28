import { useEffect, useMemo, useRef, useState } from "react";
import { useRefreshOnNavigate } from "../../hooks/useRefreshOnNavigate";
import { usePagedList } from "../../hooks/usePagedList";
import Pager from "../../components/Pager";
import { useNavigate } from "react-router-dom";
import { toast } from "react-toastify";
import {
  approveReturnRequestAPI,
  toastITApiFailure,
  fetchReturnRequestsPageAPI,
  rejectReturnRequestAPI,
  replacementCandidatesAPI,
} from "./Data";
import { openImageInNewTab } from "../../utils/openImageInNewTab";
import "./ReturnRequests.css";
import ReturnHandover from "./ReturnHandover";
import { formatDateTimeDDMMYYYY } from "../../utils/dateFormat";
import { useTransitionRemark } from "./itam/TransitionRemarkModal";
import { remarkPayload } from "./itam/transitionUi";

const STATUS_OPTIONS = ["all", "pending", "approved", "awaiting_stock", "rejected", "completed"];

const PER_PAGE = 10;

const formatReturnDest = (dest) =>
  ({ available: "Available", repair: "In repair", "not-working": "Not working", removed_from_it: "Removed from IT" })[dest];

const selectRequests = (body) => (Array.isArray(body?.requests) ? body.requests : []);

const requestMatchesSearch = (r, needle) =>
  [r.requestCode, r.requesterName, r.requesterEmpId, r.requesterEmail, r.assetName, r.originalLabel, r.replacementLabel, r.requestType, r.reason]
    .some((v) => String(v || "").toLowerCase().includes(needle));

export default function ReturnRequests() {
  const navigate = useNavigate();
  const { requestRemark } = useTransitionRemark();
  const [status, setStatus] = useState("all");
  const pagedEnabled = true;
  const filters = useMemo(() => (status === "all" ? {} : { status }), [status]);
  const list = usePagedList({
    fetchList: fetchReturnRequestsPageAPI,
    select: selectRequests,
    filters,
    perPage: PER_PAGE,
    enabled: pagedEnabled,
    matchesSearch: requestMatchesSearch,
  });
  const { rows, loading, error, reload } = list;

  useEffect(() => {
    if (error) toastITApiFailure(error, "Could not load return requests.");
  }, [error]);

  // The list loads itself on mount; later navigations to this route refresh it.
  const mountedRef = useRef(false);
  useRefreshOnNavigate(() => {
    if (mountedRef.current) reload();
    mountedRef.current = true;
  });

  const [checking, setChecking] = useState(null);
  const refresh = () => {
    reload();
    window.dispatchEvent(new Event("it-summary-refresh"));
  };

  const onApprove = async (row) => {
    const id = row.id;
    let subtitle = "The current assignment stays active until handover.";
    let stockNote = "";
    if (row.requestType === "replacement") {
      setChecking(id);
      try {
        const stock = await replacementCandidatesAPI(id, "", undefined, { perPage: 1 });
        const count = stock.pagination?.total ?? stock.units?.length ?? 0;
        stockNote = count
          ? `${count} compatible ${count === 1 ? "device is" : "devices are"} available.`
          : "No compatible device is in stock right now.";
        subtitle = `${stockNote} ${subtitle}`;
      } catch (err) {
        if (err?.data?.code === "stale_assignment") {
          toastITApiFailure(err, "This asset is no longer assigned to the employee.");
          return;
        }
      } finally {
        setChecking(null);
      }
    }
    const remarkResult = await requestRemark("APPROVE_RETURN", {
      title: "Approve request",
      subtitle,
    });
    if (remarkResult === null) return;
    try {
      await approveReturnRequestAPI(id, remarkPayload(remarkResult));
      toast.success(remarkResult.skipped && stockNote ? `Request approved. ${stockNote}` : "Request approved.");
      refresh();
    } catch (err) {
      toastITApiFailure(err, "Could not approve request.");
    }
  };

  const onReject = async (id) => {
    const remarkResult = await requestRemark("REJECT_RETURN", {
      title: "Reject request",
      subtitle: "Provide rejection reason",
    });
    if (remarkResult === null) return;
    const reason = (remarkResult.skipped ? "" : remarkResult.remark) || "";
    if (!remarkResult.skipped && !reason.trim()) {
      toast.error("Rejection reason is required.");
      return;
    }
    const finalReason = reason.trim() || window.prompt("Enter rejection reason:");
    if (finalReason == null || !String(finalReason).trim()) {
      toast.error("Rejection reason is required.");
      return;
    }
    try {
      await rejectReturnRequestAPI(id, String(finalReason).trim());
      toast.success("Request rejected.");
      refresh();
    } catch (err) {
      toastITApiFailure(err, "Could not reject request.");
    }
  };

  const [handover, setHandover] = useState(null);

  return (
    <div className="rr-page">
      {handover && <ReturnHandover row={handover} onClose={() => setHandover(null)}
        onSaved={(message) => { setHandover(null); toast.success(message); refresh(); }} />}
      <div className="rr-topbar">
        <button className="rr-back-btn" onClick={() => navigate("/it")}>← Back to IT Management</button>
        <h1>Returns and replacements</h1>
      </div>

      <div className="rr-filters">
        {STATUS_OPTIONS.map((s) => (
          <button
            key={s}
            className={`rr-chip ${status === s ? "active" : ""}`}
            onClick={() => setStatus(s)}
          >
            {s === "all" ? "All" : s[0].toUpperCase() + s.slice(1).replace("_", " ")}
          </button>
        ))}
        {pagedEnabled && (
          <input
            type="search"
            className="rr-search"
            value={list.searchInput}
            onChange={(e) => list.setSearchInput(e.target.value)}
            placeholder="Search code, employee, asset or reason…"
            aria-label="Search return requests"
          />
        )}
      </div>

      <div className="rr-table-wrap it-m-scroll--cards">
        {loading && rows.length === 0 ? (
          <div className="rr-loading">Loading…</div>
        ) : (
          <table className="rr-table">
            <thead>
              <tr>
                <th>Code</th>
                <th>Employee</th>
                <th>Asset</th>
                <th>Qty</th>
                <th>Request</th>
                <th>Reason</th>
                <th>Files</th>
                <th>Status</th>
                <th>Requested</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 ? (
                <tr><td colSpan={10} className="rr-empty">No return requests found.</td></tr>
              ) : (
                rows.map((r) => {
                  const photos = Array.isArray(r.photos) ? r.photos : [];
                  const qty = Math.max(1, Number(r.quantity) || 1);
                  return (
                  <tr key={r.id}>
                    <td className="rr-code" data-label="Code">{r.requestCode}</td>
                    <td data-label="Employee">
                      <div>{r.requesterName || "—"}</div>
                      <small>{r.requesterEmpId || r.requesterEmail || "—"}</small>
                    </td>
                    <td data-label="Asset">
                      <div>{r.originalLabel || r.assetName || "—"}</div>
                      <small>{r.category || "—"}</small>
                    </td>
                    <td data-label="Qty">{r.inventoryItemId || qty > 1 ? qty : "—"}</td>
                    <td className="rr-kind" data-label="Request">
                      <strong>{r.requestType === "replacement" ? "Replacement" : "Return"}</strong>
                      {r.status === "completed" && <div>{formatReturnDest(r.returnDestination)}</div>}
                      {r.replacementLabel && <div>Issued {r.replacementLabel}</div>}
                      {r.mailWarning && <div className="rr-mail-warning">{r.mailWarning}</div>}
                    </td>
                    <td className="rr-reason" data-label="Reason">
                      {r.reason || "—"}
                      {r.rejectionReason && <div>Decision: {r.rejectionReason}</div>}
                    </td>
                    <td data-label="Files">
                      {photos.length > 0 ? photos.map((photo, index) => (
                        <button key={index} type="button" className="rr-files-btn"
                          onClick={() => openImageInNewTab(photo)} title="Open attachment in new tab">
                          File {index + 1}
                        </button>
                      )) : "—"}
                    </td>
                    <td data-label="Status"><span className={`rr-status ${r.status}`}>{r.status.replace("_", " ")}</span></td>
                    <td data-label="Requested">{formatDateTimeDDMMYYYY(r.createdAt)}</td>
                    <td data-label="Action">
                      {r.status === "pending" && (
                        <div className="rr-actions">
                          <button onClick={() => onApprove(r)} className="approve" disabled={checking !== null}>
                            {checking === r.id ? "Checking…" : "Approve"}
                          </button>
                          <button onClick={() => onReject(r.id)} className="reject">Reject</button>
                        </div>
                      )}
                      {["approved", "awaiting_stock"].includes(r.status) && (
                        <div className="rr-actions">
                          <button onClick={() => setHandover(r)} className="complete">
                            {r.requestType === "replacement" ? "Assign replacement" : "Receive asset"}
                          </button>
                          <button onClick={() => onReject(r.id)} className="reject">Reject</button>
                        </div>
                      )}
                      {(r.status === "rejected" || r.status === "completed") && <span>—</span>}
                    </td>
                  </tr>
                  );
                })
              )}
            </tbody>
          </table>
        )}
        {pagedEnabled && (
          <Pager
            page={list.page}
            pages={list.pages}
            total={list.total}
            perPage={list.perPage}
            onPage={list.setPage}
            loading={loading}
            noun="requests"
          />
        )}
      </div>

    </div>
  );
}
