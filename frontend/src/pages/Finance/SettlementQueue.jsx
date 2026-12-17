import { createElement, useState, useCallback, useEffect, useRef } from "react";
import { PaymentConfirmation } from "./PaymentConfirmation";
import { useRefreshOnNavigate } from "../../hooks/useRefreshOnNavigate";
import { getAccessToken } from "../../utils/authSession";
import { Banknote, CalendarDays, ChevronDown, ChevronLeft, ChevronRight, ClipboardList, Download, History, Inbox, RefreshCw, Search, Wallet } from "lucide-react";
import { formatDateDDMMYYYY as formatDate } from "../../utils/dateFormat";
import { financialYearOptions } from "../../utils/financialYear";
import "./Finance.css";
import "./SettlementQueue.css";

function authHeaders() {
  const token = getAccessToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function readJson(response) {
  const data = await response.json().catch(() => ({}));
  if (!response.ok || !data.success) {
    throw new Error(data.message || "Request failed");
  }
  return data;
}

function inr(value) {
  const amount = Number(value || 0);
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(amount);
}

const queues = [
  ["pending", "Pending payment", Banknote, "Record completed payments or close zero balances after Accounts finalizes the settlement."],
  ["drafts", "Awaiting Accounts", ClipboardList, "Accounts is preparing these settlements. Amounts may change before finalization."],
  ["recovery", "Recovery pending", Wallet, "Deductions exceed earnings. Resolve the outstanding amount with Accounts before closing."],
  ["history", "Payment history", History, "Review paid settlements and closed zero balances."],
];

function Breakdown({ row }) {
  const { earnings = {}, deductions = {} } = row.snapshot || {};
  const groups = [
    ["Earnings", earnings.total, [
      ["Pending salary", earnings.pending_salary], ["Leave encashment", earnings.leave_encashment?.total_encashment],
      ["Gratuity", earnings.gratuity?.gratuity_amount], ["Other earnings", earnings.other_earnings],
    ]],
    ["Deductions", deductions.total, [
      ["Loan recovery", deductions.loan_recovery], ["Notice recovery", deductions.notice_recovery],
      ["Other deductions", deductions.other_deductions],
    ]],
  ];
  return <details className="fnf-details">
    <summary><ChevronDown size={16} />Settlement breakdown</summary>
    <div className="fnf-split">
      {groups.map(([title, total, entries]) => <dl key={title}>
        <div><dt>{title}</dt><dd>{total == null ? "Unavailable" : inr(total)}</dd></div>
        {entries.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{inr(value)}</dd></div>)}
      </dl>)}
    </div>
    {row.note && <p>{row.note}</p>}
  </details>;
}

export function SettlementQueue({ accounts = false }) {
  const [page, setPage] = useState(1);
  const [more, setMore] = useState(false);
  const [queue, setQueue] = useState(accounts ? "drafts" : "pending");
  const [text, setText] = useState("");
  const [search, setSearch] = useState("");
  const [year, setYear] = useState("");
  const [rows, setRows] = useState([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState(null);
  const [pdfId, setPdfId] = useState(null);
  const requestId = useRef(0);
  const start = useRef(null);
  const base = accounts ? "/api/accounts/payroll/fnf-settlements" : "/api/finance/fnf";
  const [, title, , hint] = queues.find(([key]) => key === queue);

  useEffect(() => {
    if (text.trim() === search) return;
    const timer = setTimeout(() => { setSearch(text.trim()); setPage(1); }, 300);
    return () => clearTimeout(timer);
  }, [text, search]);

  const load = useCallback(async () => {
    const id = ++requestId.current;
    setLoading(true);
    setError("");
    try {
      const params = new URLSearchParams({ page, queue });
      if (search) params.set("q", search);
      if (year) params.set("financial_year", year);
      const data = await readJson(await fetch(base + "?" + params, { headers: authHeaders() }));
      if (id !== requestId.current) return;
      if (page > 1 && !data.settlements.length) {
        setPage(page - 1);
        return;
      }
      setMore(data.has_more);
      setRows(data.settlements);
    } catch (err) {
      if (id !== requestId.current) return;
      setRows([]);
      setMore(false);
      setError(err.message || "Could not load settlements. Please refresh.");
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  }, [base, page, queue, search, year]);

  useRefreshOnNavigate(load, [base, page, queue, search, year]);

  const save = async (id, fields) => {
    try {
      setBusyId(id);
      setError("");
      const result = await readJson(await fetch(base + "/" + id + (accounts ? "" : "/paid"), {
        method: accounts ? "PATCH" : "POST", headers: { ...authHeaders(), "Content-Type": "application/json" },
        body: JSON.stringify(fields),
      }));
      await load();
      if (result.warning) setError(result.warning);
      return true;
    } catch (err) {
      setError(err.message || "Could not update the settlement.");
      return false;
    } finally {
      setBusyId(null);
    }
  };

  const download = async id => {
    setPdfId(id);
    setError("");
    try {
      const res = await fetch(base + "/" + id + "/pdf", { headers: authHeaders() });
      if (!res.ok || !res.headers.get("content-type")?.includes("application/pdf")) {
        throw new Error(res.status === 403 ? "You don’t have access to download this PDF." : "Could not download the settlement PDF. Please try again.");
      }
      const link = document.createElement("a");
      link.href = URL.createObjectURL(await res.blob());
      link.download = "fnf-settlement-" + id + ".pdf";
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 30000);
    } catch (err) {
      setError(err.message);
    } finally {
      setPdfId(null);
    }
  };

  const changePage = next => {
    setPage(next);
    start.current?.scrollIntoView({ block: "start" });
  };
  const filtered = Boolean(search || year);
  const busy = busyId !== null;

  return (
    <section className="fnf" ref={start}>
      <header className="fnf-heading">
        <div><h2>{accounts ? "Settlement drafts" : "Full and final settlements"}</h2>
          <p>{accounts ? "Check exit amounts and finalize drafts for Finance." : "Track employee exit payments, recoveries and settlement records."}</p>
        </div>
        <button type="button" className="fnf-btn" disabled={loading || busy} onClick={load}><RefreshCw size={16} /> Refresh</button>
      </header>
      {!accounts && <>
        <div className="fnf-tabs" role="group" aria-label="Settlement status">
          {queues.map(([key, label, Icon]) => <button type="button" key={key} aria-pressed={queue === key}
            disabled={busy} onClick={() => { setQueue(key); setPage(1); }}>{createElement(Icon, { size: 17 })}{label}</button>)}
        </div>
        <div className="fnf-filters">
          <label>Employee
            <span><Search size={17} /><input type="search" placeholder="Search by name or employee ID" value={text}
              disabled={busy} onChange={e => setText(e.target.value)} /></span>
          </label>
          <label>Financial year of exit
            <select value={year} disabled={busy} onChange={e => { setYear(e.target.value); setPage(1); }}>
              <option value="">All financial years</option>
              {financialYearOptions().map(fy => <option key={fy}>{fy}</option>)}
            </select>
          </label>
          <button type="button" className="fnf-btn" disabled={busy || (!filtered && !text)}
            onClick={() => { setText(""); setSearch(""); setYear(""); setPage(1); }}>Clear filters</button>
        </div>
        <p className="fnf-hint">{hint}</p>
      </>}
      {error && <div role="alert" className="fnf-alert">{error}</div>}
      {loading ? <p role="status">Loading settlements…</p> : !rows.length && !error ?
        <div className="fnf-empty" role="status"><Inbox size={32} /><strong>{filtered ? "No matching settlements" : "No records in " + title}</strong>
          <p>{filtered ? "Change the employee or financial year to see more results." : queue === "pending" ? "Finalized settlements will appear here when ready for payment." : "There are no settlements in this queue."}</p></div> : null}
      {!loading && rows.map(row => {
        const recovery = row.recovery > 0;
        const closed = queue === "history";
        const zero = Number(row.net_payable) === 0;
        const status = closed ? (row.payment?.action === "closed_zero" ? "Closed · zero balance" : row.status)
          : row.status === "draft" ? "Draft" : recovery ? "Recovery pending" : zero ? "Zero balance" : "Ready for payment";
        return <article className="fnf-row" key={row.id}>
          <div className="fnf-main">
            <div className="fnf-person">
              <div><h3>{row.employee_name || "Employee"}</h3><span className={"fnf-badge " + queue}>{status}</span></div>
              <p>{row.emp_id} <CalendarDays size={14} /> Last working day {formatDate(row.last_working_day)}</p>
            </div>
            <div className="fnf-net"><small>{recovery ? "To recover" : closed ? "Settled amount" : "Net payable"}</small>
              <strong>{inr(recovery ? row.recovery : row.net_payable)}</strong></div>
          </div>
          {closed && <p className="fnf-reference">{row.payment?.action === "closed_zero" ? "No transfer required" :
            row.payment?.reference ? "Payment reference · " + row.payment.reference : "No payment reference on file"}
            {row.payment?.date && " · " + formatDate(row.payment.date)}</p>}
          <div className="fnf-actions">
            <button type="button" className="fnf-btn" disabled={pdfId !== null} onClick={() => download(row.id)}>
              <Download size={15} />{pdfId === row.id ? "Downloading…" : "Download PDF"}</button>
            {!accounts && row.status === "finalized" && !recovery &&
              <PaymentConfirmation label={zero ? "Close zero balance" : "Record settlement payment"} reasonOnly={zero}
                earliest={row.last_working_day} busy={busy} description={row.employee_name + " · " + inr(row.net_payable)}
                onConfirm={fields => save(row.id, fields)} />}
            {accounts && row.status === "draft" && <button type="button" className="fnf-btn primary" disabled={busy} onClick={() => {
              if (window.confirm("Finalize " + row.employee_name + " for " + inr(row.net_payable) + " and send to Finance?")) save(row.id, { status: "finalized" });
            }}>Finalize for Finance</button>}
          </div>
          <Breakdown row={row} />
        </article>;
      })}
      {!loading && (page > 1 || more) && <nav aria-label="Settlement pages">
        <button type="button" className="fnf-btn" disabled={busy || page === 1} onClick={() => changePage(page - 1)}><ChevronLeft size={16} />Previous</button>
        <span>Page {page}</span>
        <button type="button" className="fnf-btn" disabled={busy || !more} onClick={() => changePage(page + 1)}>Next<ChevronRight size={16} /></button>
      </nav>}
    </section>
  );
}
