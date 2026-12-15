import { useManagerPage } from "../useManagerPage";
import { LoadMore } from "../ManagerLoadMore";
import { useEffect, useRef, useState, useCallback } from "react";
import { fetchDepartmentNocRequests, uploadNocDepartmentRequest } from "../api";
import { useRefreshOnNavigate } from "../../../hooks/useRefreshOnNavigate";
import { useVisibilityInterval } from "../../../hooks/useVisibilityInterval";
import "./Requests/RequestCard.css";
import "../../IT/ReturnRequests.css";
import { formatDate } from "../../../utils/dateFormat";
import { getAccessToken } from "../../../utils/authSession";

const NOC_ACCEPT = ".pdf,.doc,.docx,.png,.jpg,.jpeg";

const formatShort = (iso) => formatDate(iso);

/** Newest NOC lines first: requested_at desc, then id desc. */
function sortNocRequestsNewestFirst(rows) {
  if (!Array.isArray(rows)) return [];
  const ts = (row) => {
    if (!row?.requested_at) return 0;
    const n = new Date(row.requested_at).getTime();
    return Number.isFinite(n) ? n : 0;
  };
  return [...rows].sort((a, b) => {
    const d = ts(b) - ts(a);
    if (d !== 0) return d;
    return (b?.id || 0) - (a?.id || 0);
  });
}

/** All department NOC lines for one resignation (shown in table Status column). */
const NOC_TABLE_DEPT_LINES = [
  { key: "MANAGER", label: "Reporting Manager NOC clearance" },
  { key: "HR", label: "Human Resource NOC clearance" },
  { key: "ACCOUNTS", label: "Accounts NOC clearance" },
  { key: "IT", label: "IT NOC clearance" },
  { key: "INVENTORY", label: "Inventory NOC clearance" },
];

function nocDeptStatusPillClass(statusText) {
  const s = (statusText || "").trim();
  if (!s || s === "Not requested") return "status-pill status-not-requested";
  return `status-pill status-${s.toLowerCase().replace(/\s+/g, "-")}`;
}

function isResignationApproved(req) {
  return (req.resignation_status || "").trim().toLowerCase() === "approved";
}

function isDepartmentNocUploaded(req) {
  return (req.status || "").trim().toLowerCase() === "uploaded";
}

/** When requireApproval is true (HR panel), download only if resignation is approved and this line is uploaded. */
function canDownloadDepartmentNoc(req, requireApproval) {
  if (!isDepartmentNocUploaded(req)) return false;
  if (!requireApproval) return true;
  return isResignationApproved(req);
}

function isPreviewableImage(file) {
  if (!file) return false;
  if (file.type?.startsWith("image/")) return true;
  return /\.(jpe?g|png|gif|webp)$/i.test(file.name || "");
}

function isPreviewablePdf(file) {
  if (!file) return false;
  if (file.type === "application/pdf") return true;
  return /\.pdf$/i.test(file.name || "");
}

function NocPreviewModal({ preview, onClose }) {
  if (!preview) return null;

  const { file, url, title } = preview;
  const showImage = isPreviewableImage(file);
  const showPdf = isPreviewablePdf(file);

  return (
    <div className="noc-preview-backdrop" onClick={onClose} role="presentation">
      <div
        className="noc-preview-modal"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-labelledby="noc-preview-title"
      >
        <div className="noc-preview-modal__header">
          <span id="noc-preview-title" className="noc-preview-modal__title">
            {title}
          </span>
          <button type="button" className="noc-preview-modal__close" onClick={onClose} aria-label="Close preview">
            ✕
          </button>
        </div>
        <div className="noc-preview-modal__body">
          {showImage && (
            <img src={url} alt={file.name} className="noc-preview-modal__image" />
          )}
          {showPdf && (
            <iframe src={url} title={file.name} className="noc-preview-modal__iframe" />
          )}
          {!showImage && !showPdf && (
            <div className="noc-preview-modal__unsupported">
              <p>
                <strong>{file.name}</strong>
              </p>
              <p>Word documents cannot be previewed in the browser. Please open the file on your computer to verify it before uploading.</p>
            </div>
          )}
        </div>
        <div className="noc-preview-modal__footer">
          <button type="button" className="btn-noc-preview-close" onClick={onClose}>
            Close
          </button>
        </div>
      </div>
    </div>
  );
}

/**
 * Choose file → preview → confirm upload (no auto-upload on file pick).
 */
function NocPendingUpload({
  req,
  pendingFile,
  onSelectFile,
  onClearFile,
  onPreview,
  onConfirmUpload,
  uploading,
  compact = false,
}) {
  const inputId = `noc-file-${req.id}`;

  const handleFileChange = (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (file) onSelectFile(req.id, file);
  };

  if (!pendingFile) {
    return (
      <div className={`noc-pending-upload${compact ? " noc-pending-upload--compact" : ""}`}>
        <label className="noc-upload-label" htmlFor={inputId}>
          <input
            id={inputId}
            type="file"
            accept={NOC_ACCEPT}
            disabled={uploading}
            onChange={handleFileChange}
          />
          <span className="btn-upload-noc btn-upload-noc--choose">
            {compact ? "Choose file" : "Choose NOC file"}
          </span>
        </label>
      </div>
    );
  }

  return (
    <div className={`noc-pending-upload noc-pending-upload--selected${compact ? " noc-pending-upload--compact" : ""}`}>
      <p className="noc-pending-filename" title={pendingFile.name}>
        {pendingFile.name}
      </p>
      <div className="noc-pending-actions">
        <button
          type="button"
          className="btn-noc-preview"
          onClick={() => onPreview(req, pendingFile)}
          disabled={uploading}
        >
          Preview
        </button>
        <button
          type="button"
          className="btn-noc-confirm"
          onClick={() => onConfirmUpload(req)}
          disabled={uploading}
        >
          {uploading ? "Uploading…" : "Confirm upload"}
        </button>
        <button
          type="button"
          className="btn-noc-remove"
          onClick={() => onClearFile(req.id)}
          disabled={uploading}
          title="Remove selected file"
        >
          Remove
        </button>
      </div>
      {!compact && (
        <p className="noc-pending-hint">Preview the file to verify it is correct for {req.employee_name || "this employee"}, then confirm upload.</p>
      )}
    </div>
  );
}

/**
 * Department-scoped NOC queue (HR / Accounts / Reporting Manager / IT).
 * Pass apiBase: /api/HumanResource | /api/accounts | /api/manager | /api/it
 * variant: "cards" (default) | "table" — IT uses table with Sr.no, Name, Circle, emp_type, Status, Action.
 */
export const DepartmentNocPanel = ({
  apiBase = "/api/manager",
  statusFilter = "All",
  onRequestUpdated,
  refreshIntervalMs,
  variant = "cards",
  /** If true (HR), show download only when resignation is approved; manager / accounts / IT use uploaded-only. */
  requireResignationApprovedToDownload = false,
  /** If true (IT), Status shows only this department's own clearance: Approved once uploaded, else Pending. */
  ownOnly = false,
  /** If true (Accounts), Status is only reporting-manager; Action is upload or view this department's file. */
  managerStatusOnly = false,
}) => {
  const paginated = apiBase === "/api/manager";
  const page = useManagerPage(statusFilter, options => fetchDepartmentNocRequests(apiBase, statusFilter, options), paginated);
  const [legacyRequests, setRequests] = useState([]);
  const [legacyLoading, setLoading] = useState(false);
  const [legacyError, setError] = useState("");
  const requests = paginated ? page.requests : legacyRequests;
  const loading = paginated ? page.loading : legacyLoading;
  const error = legacyError || (paginated ? page.error : "");
  const [uploadingId, setUploadingId] = useState(null);
  const [pendingFiles, setPendingFiles] = useState({});
  const [preview, setPreview] = useState(null);
  const latestRequest = useRef(0);

  const loadRequests = useCallback(async ({ quiet = false } = {}) => {
    const requestId = ++latestRequest.current;
    if (!quiet) {
      setLoading(true);
      setError("");
    }
    try {
      const rows = await fetchDepartmentNocRequests(apiBase, statusFilter);
      if (requestId === latestRequest.current) {
        setRequests(sortNocRequestsNewestFirst(rows));
        setError("");
      }
    } catch (e) {
      if (requestId === latestRequest.current) {
        setError(e.message || "Unable to load NOC requests");
        if (!quiet) setRequests([]);
      }
    } finally {
      if (requestId === latestRequest.current) setLoading(false);
    }
  }, [apiBase, statusFilter]);

  useRefreshOnNavigate(() => { if (!paginated) loadRequests(); }, [apiBase, statusFilter]);
  useVisibilityInterval(() => { if (!paginated) loadRequests({ quiet: true }); }, refreshIntervalMs);

  useEffect(() => {
    return () => {
      if (preview?.url) URL.revokeObjectURL(preview.url);
    };
  }, [preview]);

  const clearPendingFile = useCallback((reqId) => {
    setPendingFiles((prev) => {
      if (!prev[reqId]) return prev;
      const next = { ...prev };
      delete next[reqId];
      return next;
    });
  }, []);

  const handleSelectFile = useCallback((reqId, file) => {
    setPendingFiles((prev) => ({ ...prev, [reqId]: file }));
    setError("");
  }, []);

  const closePreview = useCallback(() => {
    setPreview((current) => {
      if (current?.url) URL.revokeObjectURL(current.url);
      return null;
    });
  }, []);

  const openPreview = useCallback((req, file) => {
    setPreview((current) => {
      if (current?.url) URL.revokeObjectURL(current.url);
      return {
        file,
        url: URL.createObjectURL(file),
        title: `${req.employee_name || "Employee"} — ${file.name}`,
      };
    });
  }, []);

  const handleUpload = async (req) => {
    const file = pendingFiles[req?.id];
    if (!file || !req?.id) return;
    try {
      setUploadingId(req.id);
      setError("");
      await uploadNocDepartmentRequest(req.id, file, apiBase);
      clearPendingFile(req.id);
      if (onRequestUpdated) await onRequestUpdated();
      if (paginated) await page.reload();
      else await loadRequests();
    } catch (e) {
      setError(e.message || "Upload failed");
    } finally {
      setUploadingId(null);
    }
  };

  const handleDownload = async (req) => {
    const token = getAccessToken();
    if (!token || !req?.id) return;
    try {
      const res = await fetch(`${apiBase}/noc-requests/${req.id}/download`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.message || "Download failed");
      }
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = req.filename || `noc-${req.id}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (e) {
      setError(e.message || "Could not download file");
    }
  };

  if (loading) {
    return variant === "table" || variant === "accounts" ? (
      <div className={variant === "accounts" ? "acc-noc-state" : "rr-table-wrap"}>
        <p className={variant === "accounts" ? "acc-noc-state__text" : "rr-loading"}>Loading NOC requests…</p>
      </div>
    ) : (
      <p>Loading NOC requests...</p>
    );
  }

  if (error && !requests.length) {
    return variant === "table" || variant === "accounts" ? (
      <div className={variant === "accounts" ? "acc-noc-state" : "rr-table-wrap"}>
        <p className={variant === "accounts" ? "acc-noc-state__text" : "rr-empty"}>{error}</p>
      </div>
    ) : (
      <p>{error}</p>
    );
  }

  if (!requests.length) {
    return variant === "table" || variant === "accounts" ? (
      <div className={variant === "accounts" ? "acc-noc-state" : "rr-table-wrap"}>
        <p className={variant === "accounts" ? "acc-noc-state__text" : "rr-empty"}>No NOC requests found.</p>
      </div>
    ) : (
      <p>No NOC requests found.</p>
    );
  }

  const previewModal = <NocPreviewModal preview={preview} onClose={closePreview} />;

  const renderAccountsAction = (req) => {
    const pending = (req.status || "").toLowerCase() === "pending";
    const canDl = canDownloadDepartmentNoc(req, requireResignationApprovedToDownload);
    const uploadedAwaitingApproval =
      requireResignationApprovedToDownload &&
      isDepartmentNocUploaded(req) &&
      !isResignationApproved(req);
    if (pending) {
      return (
        <NocPendingUpload
          req={req}
          pendingFile={pendingFiles[req.id]}
          onSelectFile={handleSelectFile}
          onClearFile={clearPendingFile}
          onPreview={openPreview}
          onConfirmUpload={handleUpload}
          uploading={uploadingId === req.id}
          compact
        />
      );
    }
    if (canDl) {
      return (
        <button type="button" className="acc-noc-view" onClick={() => handleDownload(req)}>
          View file
        </button>
      );
    }
    if (uploadedAwaitingApproval) {
      return <span className="acc-noc-hint">On file — view after manager approval</span>;
    }
    return <span className="acc-noc-hint">No file</span>;
  };

  if (variant === "accounts") {
    return (
      <>
        {previewModal}
        {error ? <p className="manager-noc-inline-error">{error}</p> : null}
        <div className="acc-noc-list">
          <div className="acc-noc-list__head" aria-hidden="true">
            <span>Employee</span>
            <span>Reporting manager</span>
            <span>Accounts file</span>
          </div>
          {requests.map((req) => {
            const manager = (req.resignation_status || "Pending").trim();
            const managerKey = manager.toLowerCase().replace(/\s+/g, "-");
            return (
              <article key={req.id} className={`acc-noc-row acc-noc-row--${managerKey}`}>
                <div className="acc-noc-person">
                  <span className="acc-noc-avatar" aria-hidden="true">
                    {(req.employee_name || "?").trim().charAt(0).toUpperCase()}
                  </span>
                  <div>
                    <h3>{req.employee_name || "Employee"}</h3>
                    <p>
                      {[req.circle, req.emp_type, req.emp_id].filter(Boolean).join(" · ") || "—"}
                    </p>
                    <p className="acc-noc-dates">
                      Requested {formatShort(req.requested_at)}
                      {req.noc_date ? ` · NOC ${formatShort(req.noc_date)}` : ""}
                    </p>
                  </div>
                </div>
                <div className="acc-noc-manager">
                  <span className="acc-noc-kicker">Reporting manager</span>
                  <span className={`acc-noc-pill acc-noc-pill--${managerKey}`}>{manager}</span>
                </div>
                <div className="acc-noc-file">{renderAccountsAction(req)}</div>
              </article>
            );
          })}
        </div>
      </>
    );
  }

  if (variant === "table") {
    return (
      <>
        {previewModal}
        {error ? <p className="manager-noc-inline-error">{error}</p> : null}
        <div className="rr-table-wrap">
          <table className="rr-table department-noc-table">
            <thead>
              <tr>
                <th>Sr. No.</th>
                <th>Name</th>
                <th>Circle</th>
                <th>emp_type</th>
                <th>Status</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {requests.map((req, idx) => {
                const pending = (req.status || "").toLowerCase() === "pending";
                const canDl = canDownloadDepartmentNoc(req, requireResignationApprovedToDownload);
                const uploadedAwaitingApproval =
                  requireResignationApprovedToDownload &&
                  isDepartmentNocUploaded(req) &&
                  !isResignationApproved(req);
                return (
                  <tr key={req.id}>
                    <td>{idx + 1}</td>
                    <td>{req.employee_name || "—"}</td>
                    <td>{req.circle || "—"}</td>
                    <td>{req.emp_type || "—"}</td>
                    <td>
                      {managerStatusOnly ? (
                        <div className="noc-table-status-stack">
                          <div>
                            <span className="noc-table-status-label">Reporting manager</span>
                            <span
                              className={`status-pill status-${(req.resignation_status || "pending").toLowerCase()}`}
                            >
                              {req.resignation_status || "Pending"}
                            </span>
                          </div>
                        </div>
                      ) : ownOnly ? (
                        <div className="noc-table-status-stack">
                          <div>
                            <span className="noc-table-status-label">Manager</span>
                            <span
                              className={`status-pill status-${(req.resignation_status || "pending").toLowerCase()}`}
                            >
                              {req.resignation_status || "Pending"}
                            </span>
                          </div>
                          <div>
                            <span className="noc-table-status-label">
                              {req.department_label || req.department_key || "Department"}
                              {req.outstanding_loans?.map(l=><small key={l.id}> · Blocked by {l.code} {l.incidents.join(", ")}</small>)}
                            </span>
                            {(() => {
                              const uploaded = isDepartmentNocUploaded(req);
                              const display = uploaded ? "Approved" : (req.status || "Pending");
                              return (
                                <span className={`status-pill status-${display.toLowerCase().replace(/\s+/g, "-")}`}>
                                  {display}
                                </span>
                              );
                            })()}
                          </div>
                        </div>
                      ) : (
                      <div className="noc-table-status-stack">
                        <div>
                          <span className="noc-table-status-label">Resignation (reporting manager)</span>
                          <span
                            className={`status-pill status-${(req.resignation_status || "pending").toLowerCase()}`}
                          >
                            {req.resignation_status || "—"}
                          </span>
                        </div>
                        {NOC_TABLE_DEPT_LINES.map(({ key, label }) => {
                          const raw = req.noc_status_by_department?.[key];
                          const display = raw ?? "Not requested";
                          return (
                            <div key={key}>
                              <span className="noc-table-status-label">{label}</span>
                              <span className={nocDeptStatusPillClass(display)}>{display}</span>
                            </div>
                          );
                        })}
                      </div>
                      )}
                      <span className="noc-table-meta" title="Requested date">
                        {formatShort(req.requested_at)}
                        {req.noc_date ? ` · NOC ${formatShort(req.noc_date)}` : ""}
                      </span>
                    </td>
                    <td>
                      <div className="noc-table-action-cell">
                        {req.can_manage_document === false ? (
                          <span className="noc-download-gated-hint">IT clearance team</span>
                        ) : pending ? (
                          <NocPendingUpload
                            req={req}
                            pendingFile={pendingFiles[req.id]}
                            onSelectFile={handleSelectFile}
                            onClearFile={clearPendingFile}
                            onPreview={openPreview}
                            onConfirmUpload={handleUpload}
                            uploading={uploadingId === req.id}
                            compact
                          />
                        ) : canDl ? (
                          <button
                            type="button"
                            className="btn-link-download"
                            onClick={() => handleDownload(req)}
                          >
                            {managerStatusOnly ? "View file" : "Download"}
                          </button>
                        ) : uploadedAwaitingApproval ? (
                          <span className="noc-download-gated-hint" title="Reporting manager must approve the resignation first.">
                            NOC on file — download after resignation is approved
                          </span>
                        ) : (
                          <span className="noc-download-gated-hint">—</span>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </>
    );
  }

  return (
    <>
      {paginated && <LoadMore page={page} showError={false} />}
      {previewModal}
      {error ? <p className="manager-noc-inline-error">{error}</p> : null}
      {requests.map((req) => {
        const pending = (req.status || "").toLowerCase() === "pending";
        const canDl = canDownloadDepartmentNoc(req, requireResignationApprovedToDownload);
        const uploadedAwaitingApproval =
          requireResignationApprovedToDownload &&
          isDepartmentNocUploaded(req) &&
          !isResignationApproved(req);
        return (
          <div key={req.id} className="request-card noc-request-card">
            <div className="card-top-row">
              <div className="type-container">
                <span className="request-id-badge badge-noc">NOC Request</span>
                <span className={`status-pill status-${(req.status || "pending").toLowerCase()}`}>
                  {req.status || "Pending"}
                </span>
              </div>
            </div>
            <div className="request-content">
              <h4>{req.employee_name || "Employee"}</h4>
              <p className="noc-dept-line">
                <strong>{req.department_label || req.department_key}</strong>
                {req.outstanding_loans?.map(l=><p key={l.id}>Resolve {l.code} before clearance.</p>)}
              </p>
              <ul className="noc-detail-list">
                <li>
                  <span className="noc-label">Emp ID:</span> {req.emp_id || "—"}
                </li>
                <li>
                  <span className="noc-label">Email:</span> {req.employee_email || "—"}
                </li>
                <li>
                  <span className="noc-label">Circle:</span> {req.circle || "—"}
                </li>
                <li>
                  <span className="noc-label">NOC date (requested):</span> {formatShort(req.noc_date)}
                </li>
                <li>
                  <span className="noc-label">Requested at:</span> {formatShort(req.requested_at)}
                </li>
                <li>
                  <span className="noc-label">Resignation date:</span> {formatShort(req.resignation_date)}
                </li>
                <li className="noc-resignation-status-row">
                  <span className="noc-label">Resignation (reporting manager):</span>{" "}
                  {req.resignation_status ? (
                    <span
                      className={`status-pill status-${(req.resignation_status || "pending").toLowerCase()}`}
                    >
                      {req.resignation_status}
                    </span>
                  ) : (
                    "—"
                  )}
                </li>
              </ul>
              <p className="request-reason">
                <span className="noc-label">Reason:</span> {req.resignation_reason || "—"}
              </p>
            </div>
            {pending ? (
              <div className="noc-upload-row">
                <NocPendingUpload
                  req={req}
                  pendingFile={pendingFiles[req.id]}
                  onSelectFile={handleSelectFile}
                  onClearFile={clearPendingFile}
                  onPreview={openPreview}
                  onConfirmUpload={handleUpload}
                  uploading={uploadingId === req.id}
                />
              </div>
            ) : canDl ? (
              <div className="noc-uploaded-row">
                <button type="button" className="btn-link-download" onClick={() => handleDownload(req)}>
                  Download {req.filename || "NOC file"}
                </button>
              </div>
            ) : uploadedAwaitingApproval ? (
              <p className="noc-download-gated-hint" title="Reporting manager must approve the resignation first.">
                NOC on file — download after resignation is approved.
              </p>
            ) : null}
          </div>
        );
      })}
    </>
  );
};
