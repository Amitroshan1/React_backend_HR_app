import { PaymentConfirmation } from "./PaymentConfirmation";
import { useCallback, useEffect, useState, useRef } from "react";
import {
  Building2,
  CalendarDays,
  Check,
  ChevronDown,
  Clock3,
  FileSpreadsheet,
  Inbox,
  IndianRupee,
  MapPin,
  Paperclip,
  Receipt,
  RotateCcw,
  Search,
  X,
} from "lucide-react";
import { useRefreshOnNavigate } from "../../hooks/useRefreshOnNavigate";
import { formatDate } from "../../utils/dateFormat";
import { getAccessToken } from "../../utils/authSession";

const API = "/api/accounts";

function authHeaders() {
  const token = getAccessToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

function statusClass(status) {
  const value = String(status || "").toLowerCase();
  if (value === "approved") return "is-approved";
  if (value === "rejected") return "is-rejected";
  if (value.includes("partial")) return "is-partial";
  return "is-pending";
}

function inr(value) {
  return `₹${Number(value || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
}

function linesFullyApproved(claim) {
  const lines = claim.line_items || [];
  return lines.length > 0 && lines.every((item) => String(item.status || "").toLowerCase() === "approved");
}

function payoutLabel(status) {
  const value = String(status || "to_pay").toLowerCase();
  if (value === "paid") return "Paid";
  if (value === "hold") return "On hold";
  return "To pay";
}

function initials(name) {
  const parts = String(name || "").replace(/[^a-zA-Z\s]/g, " ").trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return "E";
  return (parts[0][0] + (parts[1]?.[0] || "")).toUpperCase();
}

export function FinanceClaims() {
  const [page, setPage] = useState(1);
  const [more, setMore] = useState(false);
  const sequence = useRef(0);
  const setFilters = value => { setPage(1); updateFilters(value); };
  const [filters, updateFilters] = useState({ circle: "All", emp_type: "All", month_year: "", q: "" });
  const [options, setOptions] = useState({ circles: [], emp_types: [] });
  const [claims, setClaims] = useState([]);
  const [openId, setOpenId] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState(null);
  const [excelId, setExcelId] = useState(null);
  const [opening, setOpening] = useState(null);
  const [bill, setBill] = useState(null);
  const dialog = useRef(null);

  useEffect(() => {
    if (!bill) return;
    const url = URL.createObjectURL(bill.blob);
    const modal = dialog.current;
    modal.querySelector("a").href = url;
    modal.querySelector("iframe, img").src = url;
    modal.showModal();
    return () => URL.revokeObjectURL(url);
  }, [bill]);

  const load = useCallback(async () => {
    const current = ++sequence.current;
    try {
      setLoading(true);
      const params = new URLSearchParams({page});
      if (filters.circle && filters.circle !== "All") params.set("circle", filters.circle);
      if (filters.emp_type && filters.emp_type !== "All") params.set("emp_type", filters.emp_type);
      if (filters.month_year) params.set("month_year", filters.month_year);
      if (filters.q.trim()) params.set("q", filters.q.trim());
      const response = await fetch(`${API}/expense-claims?${params}`, { headers: authHeaders() });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || data.success === false) {
        throw new Error(data.message || "Could not load claims");
      }
      if (sequence.current !== current) return;
      setMore(Boolean(data.has_more));
      setClaims(data.claims || []);
      setOptions(data.filter_options || { circles: [], emp_types: [] });
      setError("");
    } catch (err) {
      if (sequence.current !== current) return;
      setClaims([]);
      setError(err.message || "Could not load claims");
    } finally {
      if (sequence.current === current) setLoading(false);
    }
  }, [filters,page]);

  useRefreshOnNavigate(load, [page,filters.circle, filters.emp_type, filters.month_year, filters.q]);

  const payout = async (claimId, action, fields) => {
    try {
      setBusyId(`payout-${claimId}`);
      const response = await fetch(`/api/finance/expense-claims/${claimId}/payout`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHeaders() },
        body: JSON.stringify({ action, ...fields }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || data.success === false) {
        throw new Error(data.message || "Could not update payout");
      }
      setClaims((prev) => prev.map((claim) => (
        claim.id === claimId ? { ...claim, payout_status: action } : claim
      )));
      setError("");
      return true;
    } catch (err) {
      setError(err.message || "Could not update payout");
    } finally {
      setBusyId(null);
    }
  };

  const downloadExcel = async (claim) => {
    try {
      setExcelId(claim.id);
      const response = await fetch(`${API}/expense-claims/${claim.id}/excel`, { headers: authHeaders() });
      const contentType = response.headers.get("content-type") || "";
      if (!response.ok || contentType.includes("application/json")) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.message || "Could not download this claim");
      }
      const blob = await response.blob();
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `Expense_Claim_${claim.emp_id || claim.id}.xlsx`;
      link.click();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setError(err.message || "Could not download this claim");
    } finally {
      setExcelId(null);
    }
  };

  const viewBill = async (filePath) => {
    setError("");
    setOpening(filePath);
    try {
      const parts = filePath.replaceAll("\\", "/").split("/").filter(Boolean);
      const name = parts.at(-1);
      const response = await fetch(API + "/file/" + parts.map(encodeURIComponent).join("/"), { headers: authHeaders() });
      if (!response.ok) {
        const messages = {
          401: "Your session has expired. Sign in again to view this bill.",
          403: "You don’t have permission to view this bill.",
          404: "This bill is unavailable. Ask the claimant to provide another copy.",
        };
        setError(messages[response.status] || "Could not open this bill. Please try again.");
        return;
      }
      const blob = await response.blob();
      if (!blob.size || /^(text\/html|application\/json)/i.test(blob.type)) {
        setError("The server did not return a bill. Refresh the page and try again.");
        return;
      }
      if (/^(application\/pdf|image\/(png|jpeg|gif|webp|bmp))$/i.test(blob.type)) {
        setBill({ blob, name });
        return;
      }
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = name;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    } catch {
      setError("Could not open this bill. Check your connection and try again.");
    } finally {
      setOpening(null);
    }
  };

  const pendingCount = claims.filter((claim) => statusClass(claim.status) !== "is-approved" && statusClass(claim.status) !== "is-rejected").length;
  const totalAmount = claims.reduce((sum, claim) => sum + Number(claim.total_amount || 0), 0);
  const hasFilters = filters.circle !== "All" || filters.emp_type !== "All" || filters.month_year || filters.q.trim();

  return (
    <div className="fc">
      {bill && (
        <dialog ref={dialog} className="fc-bill" aria-label="Bill preview" onClose={() => setBill(null)}>
          <header>
            <strong title={bill.name}>{bill.name}</strong>
            <a className="fc-btn" download={bill.name}>Download</a>
            <button type="button" className="fc-link" aria-label="Close preview" onClick={() => dialog.current.close()}>
              <X size={18} />
            </button>
          </header>
          {bill.blob.type === "application/pdf" ? <iframe title="Bill PDF" /> : <img alt="Claim bill" />}
        </dialog>
      )}
      <header className="fc-head">
        <div>
          <h2>Claims</h2>
          <p>Managers approve claims. Accounts verifies receipts before Finance records payment.</p>
        </div>
        <div className="fc-stats">
          <div className="fc-stat"><span>Page</span><strong>{page}</strong></div>
          <div className="fc-stat">
            <span><Receipt size={15} /> Claims</span>
            <strong>{claims.length}</strong>
          </div>
          <div className="fc-stat is-warn">
            <span><Clock3 size={15} /> Waiting</span>
            <strong>{pendingCount}</strong>
          </div>
          <div className="fc-stat is-brand">
            <span><IndianRupee size={15} /> Page total</span>
            <strong>{inr(totalAmount)}</strong>
          </div>
        </div>
      </header>

      <div className="fc-filters">
        <label className="fc-field">
          <span>Circle</span>
          <select value={filters.circle} onChange={(e) => setFilters((prev) => ({ ...prev, circle: e.target.value }))}>
            <option value="All">All circles</option>
            {(options.circles || []).map((name) => <option key={name} value={name}>{name}</option>)}
          </select>
        </label>
        <label className="fc-field">
          <span>Department</span>
          <select value={filters.emp_type} onChange={(e) => setFilters((prev) => ({ ...prev, emp_type: e.target.value }))}>
            <option value="All">All departments</option>
            {(options.emp_types || []).map((name) => <option key={name} value={name}>{name}</option>)}
          </select>
        </label>
        <label className="fc-field">
          <span>Month</span>
          <input type="month" value={filters.month_year} onChange={(e) => setFilters((prev) => ({ ...prev, month_year: e.target.value }))} />
        </label>
        <label className="fc-field fc-search">
          <span>Search</span>
          <div className="fc-search-box">
            <Search size={16} />
            <input value={filters.q} placeholder="Name, ID or project" onChange={(e) => setFilters((prev) => ({ ...prev, q: e.target.value }))} />
          </div>
        </label>
        <button
          type="button"
          className="fc-clear"
          disabled={!hasFilters}
          onClick={() => setFilters({ circle: "All", emp_type: "All", month_year: "", q: "" })}
        >
          <RotateCcw size={15} /> Clear
        </button>
      </div>

      {(page > 1 || more) && <div className="fin-decision">
        <button type="button" className="fc-btn" disabled={loading || page===1} onClick={() => setPage(page-1)}>Previous</button>
        <button type="button" className="fc-btn" disabled={loading || !more} onClick={() => setPage(page+1)}>Next</button>
      </div>}
      {error ? <p className="fc-error">{error}</p> : null}

      {loading ? (
        <div className="fc-list">
          {[0, 1, 2].map((key) => <div key={key} className="fc-skeleton" />)}
        </div>
      ) : null}

      {!loading && claims.length === 0 ? (
        <div className="fc-empty">
          <Inbox size={34} />
          <strong>No expense claims found</strong>
          <span>{hasFilters ? "Try clearing the filters." : "New claims will appear here."}</span>
        </div>
      ) : null}

      {!loading && claims.length > 0 ? (
        <ul className="fc-list">
          {claims.map((claim) => {
            const open = openId === claim.id;
            const lines = claim.line_items || [];
            const canPay = linesFullyApproved(claim);
            const payoutStatus = String(claim.payout_status || "to_pay").toLowerCase();
            return (
              <li key={claim.id} className={`fc-card${open ? " is-open" : ""}`}>
                <div className="fc-row">
                  <button
                    type="button"
                    className="fc-main"
                    aria-expanded={open}
                    onClick={() => setOpenId(open ? null : claim.id)}
                  >
                    <span className="fc-avatar">{initials(claim.employee_name)}</span>
                    <span className="fc-info">
                      <span className="fc-name">
                        {claim.employee_name || "Employee"}
                        <em>{claim.emp_id}</em>
                      </span>
                      <span className="fc-meta">
                        <span><MapPin size={13} /> {claim.circle || "—"}</span>
                        <span><Building2 size={13} /> {claim.emp_type || "—"}</span>
                        <span><CalendarDays size={13} /> {formatDate(claim.travel_from_date)} – {formatDate(claim.travel_to_date)}</span>
                      </span>
                      {claim.project_name ? <span className="fc-project">{claim.project_name}</span> : null}
                    </span>
                  </button>
                  <div className="fc-side">
                    <div className="fc-amount">
                      <strong>{inr(claim.total_amount)}</strong>
                      <span className={`fc-badge ${statusClass(claim.status)}`}>{claim.status}</span>
                      {canPay ? (
                        <span className={`fc-badge ${payoutStatus === "paid" ? "is-approved" : payoutStatus === "hold" ? "is-partial" : "is-pending"}`}>
                          {payoutLabel(payoutStatus)}
                        </span>
                      ) : null}
                    </div>
                    {canPay && !claim.own_claim && payoutStatus !== "paid" && (
                      !claim.all_lines_visible ? <span>Clear date filters to see all lines</span> :
                      !claim.accounts_verified ? <span>Awaiting Accounts verification</span> :
                      <div className="fc-decide">
                        <PaymentConfirmation label="Record payment" earliest={lines.map(line=>line.date).sort().at(-1)} busy={busyId !== null}
                          description={claim.employee_name + " · " + lines[0].currency + " " + claim.total_amount}
                          onConfirm={fields => payout(claim.id, "paid", fields)} />
                        {payoutStatus !== "hold" && <PaymentConfirmation label="Hold" reasonOnly busy={busyId !== null}
                          onConfirm={fields => payout(claim.id, "hold", fields)} />}
                      </div>
                    )}
                    <button type="button" className="fc-btn" disabled={excelId === claim.id} onClick={() => downloadExcel(claim)}>
                      <FileSpreadsheet size={15} />
                      {excelId === claim.id ? "Downloading…" : "Excel"}
                    </button>
                    <button
                      type="button"
                      className="fc-chevron"
                      aria-label={open ? "Hide items" : "Show items"}
                      onClick={() => setOpenId(open ? null : claim.id)}
                    >
                      <ChevronDown size={18} />
                    </button>
                  </div>
                </div>

                {open ? (
                  <div className="fc-items">
                    {lines.length === 0 ? <p className="fc-items-empty">No line items on this claim.</p> : (
                      <table>
                        <thead>
                          <tr>
                            <th>Date</th>
                            <th>Purpose</th>
                            <th className="is-num">Amount</th>
                            <th>Status</th>
                            <th>Bill</th>
                            <th className="is-end">Action</th>
                          </tr>
                        </thead>
                        <tbody>
                          {lines.map((item) => (
                            <tr key={item.id}>
                              <td className="is-date">{formatDate(item.date)}</td>
                              <td>
                                {item.purpose || "—"}
                                {item.status === "Rejected" && item.rejection_reason ? <div className="fc-reason">Reason: {item.rejection_reason}</div> : null}
                              </td>
                              <td className="is-num">{item.currency && item.currency !== "INR" ? `${item.currency} ${Number(item.amount || 0).toLocaleString("en-IN")}` : inr(item.amount)}</td>
                              <td><span className={`fc-badge ${statusClass(item.status)}`}>{item.status || "Pending"}</span></td>
                              <td>
                                {item.file_path ? (
                                  <button type="button" className="fc-link" disabled={!!opening} onClick={() => viewBill(item.file_path)}>
                                    <Paperclip size={14} /> {opening === item.file_path ? "Opening…" : "View"}
                                  </button>
                                ) : <span className="fc-dash">—</span>}
                              </td>
                              <td className="is-end">
                                {item.status === "Pending" ? "Awaiting manager" : "—"}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : null}

    </div>
  );
}
