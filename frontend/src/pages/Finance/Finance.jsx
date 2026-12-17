import {LoanReviews} from "../IT/LoanCases";
import { OpeningBalances } from "./OpeningBalances";
import { ReportHeader, ReportEmpty, ReportPages } from "./FinanceReport";
import { SettlementQueue } from "./SettlementQueue";
import { PurchaseView } from "./PurchaseView";
import { useCallback, useEffect, useState } from "react";
import {
  ArrowLeft,
  Download,
  Search,
  ArrowRight,
  RefreshCw,
  X,
  ArrowUpRight,
  BadgeIndianRupee,
  CalendarCheck,
  BookOpen,
  FileSpreadsheet,
  Receipt,
  Scale,
  ScrollText,
  ShieldCheck,
  ShoppingCart,
} from "lucide-react";
import { FinanceClaims } from "./FinanceClaims";
import { FinanceCtcPolicy } from "./FinanceCtcPolicy";
import { useRefreshOnNavigate } from "../../hooks/useRefreshOnNavigate";
import { TaxDeclarationReview } from "../TaxDeclaration/TaxDeclarationReview";
import { TaxDeclarationReviewDetail } from "../TaxDeclaration/TaxDeclarationReviewDetail";
import { hasFeature } from "../../utils/planFeatures";
import "./Finance.css";
import { getAccessToken } from "../../utils/authSession";

const API = "/api/finance";

function authHeaders() {
  const token = getAccessToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function readJson(response) {
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.success === false) {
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

export function Finance() {
  const [view, setView] = useState(() => new URLSearchParams(window.location.search).has("loanReview") ? "loanReviews" : "home");
  const [summary, setSummary] = useState(null);
  const [error, setError] = useState("");
  const [taxId, setTaxId] = useState(null);

  const loadSummary = useCallback(async () => {
    try {
      const data = await readJson(await fetch(`${API}/summary`, { headers: authHeaders() }));
      setSummary(data.data || {});
      setError("");
    } catch (err) {
      setError(err.message || "Could not load finance summary");
    }
  }, []);

  useRefreshOnNavigate(loadSummary, [view]);

  const open = (next) => {
    setError("");
    setView(next);
  };

  return (
    <div className="finx">
      {view !== "home" && view !== "tax" && view !== "taxDetail" ? (
        <button type="button" className="finx-back" onClick={() => open("home")}>
          <ArrowLeft size={16} />
          Back to Finance
        </button>
      ) : null}
      {error ? <p className="finx-error">{error}</p> : null}
      {view === "home" ? <FinanceHome summary={summary} onOpen={open} /> : null}
      {view === "payroll" ? <PayrollView /> : null}
      {view === "tax" ? (
        <TaxDeclarationReview
          apiBase="/api/accounts"
          queue="finance"
          showCompanySettings={false}
          onBack={() => open("home")}
          onOpenDetail={(id) => {
            setTaxId(id);
            setView("taxDetail");
          }}
        />
      ) : null}
      {view === "taxDetail" && taxId ? (
        <TaxDeclarationReviewDetail
          apiBase="/api/accounts"
          declId={taxId}
          onBack={() => open("tax")}
        />
      ) : null}
      {view === "expenses" || view === "claims" ? <FinanceClaims /> : null}
      {view === "loanReviews" && <LoanReviews />}
      {view === "openings" && <OpeningBalances finance />}
      {view === "reconcile" && <Reconciliation />}
      {view === "history" && <FinanceHistory />}
      {view === "fnf" ? <SettlementQueue /> : null}
      {view === "client" ? <ClientView /> : null}
      {view === "purchase" ? <PurchaseView /> : null}
      {view === "ctc" ? <CtcApprovalsView /> : null}
      {view === "payrollBatches" ? <PayrollBatchQueue /> : null}
      {view === "ctcPolicy" ? <FinanceCtcPolicy /> : null}
    </div>
  );
}

function FinanceHome({ summary, onOpen }) {
  const s = summary || {};
  const generated = Number(s.payslips_generated || 0);
  const pending = Number(s.payslips_pending || 0);
  const staff = generated + pending;
  const slipPct = staff > 0 ? Math.round((generated / staff) * 100) : 0;
  const period = summary ? `${s.month || ""} ${s.year || ""}`.trim() : "";

  const modules = [
    {
      key: "ctc",
      title: "CTC approval queue",
      text: "Accounts drafts waiting to publish",
      count: s.ctc_pending ?? "—",
      icon: <ShieldCheck size={20} />,
    },
    {
      key: "payrollBatches",
      title: "Payroll approvals",
      text: "Batches waiting on Finance",
      count: s.payroll_batch_pending ?? "—",
      icon: <FileSpreadsheet size={20} />,
    },
    {
      key: "payroll",
      title: "Payroll control",
      text: "Late leave payments this month",
      count: Number(s.extra_payments || 0),
      icon: <BadgeIndianRupee size={20} />,
    },
    {
      key: "tax",
      title: "Tax queue",
      text: "Verified declarations waiting on Finance",
      count: s.tax_pending ?? "—",
      icon: <Receipt size={20} />,
    },
    {
      key: "claims",
      title: "Claims",
      text: "Manager review and outstanding payouts",
      count: Number(s.claims_open || 0),
      icon: <ScrollText size={20} />,
    },
    {
      key: "fnf",
      title: "Full and final",
      text: "Open exit settlements",
      count: Number(s.fnf_open || 0),
      icon: <Scale size={20} />,
    },
    {
      key: "purchase",
      title: "Purchase requests",
      text: Number(s.purchase_waiting_manager || 0)
        ? `${Number(s.purchase_waiting_manager)} still with manager`
        : "Budget approvals after manager confirm",
      count: s.purchase_pending ?? "—",
      icon: <ShoppingCart size={20} />,
    },
    {
      key: "loanReviews", title: "Asset loan reviews", text: "Review write-offs and recovery proposals", count: null, icon: <FileSpreadsheet size={20} />,
    },
    {
      key: "openings", title: "Opening balances", text: "Review historical salary and TDS", count: null, icon: <FileSpreadsheet size={20} />,
    },
    {
      key: "reconcile", title: "TDS reconciliation", text: "Payroll, deductions and remaining tax", count: null, icon: <Receipt size={20} />,
    },
    {
      key: "history", title: "Decision & payment history", text: "Track reviews and payment references", count: null, icon: <ScrollText size={20} />,
    },
    {
      key: "client",
      title: "Client sheet",
      text: "Download the client attendance workbook",
      count: null,
      icon: <FileSpreadsheet size={20} />,
    },
  ];

  return (
    <>
      <header className="finx-head">
        <div>
          <p className="finx-kicker">Finance</p>
          <h1>{period || "This month"}</h1>
        </div>
        <button type="button" className="finx-policy-btn" onClick={() => onOpen("ctcPolicy")}>
          <BookOpen size={16} />
          CTC Policy
        </button>
      </header>

      <button type="button" className="finx-hero" onClick={() => onOpen("payroll")}>
        <div className="finx-hero-main">
          <span>Payroll this month</span>
          <strong>{summary ? inr(s.gross) : "—"}</strong>
          <em>{summary ? `Net ${inr(s.net)}` : "Gross on file"}</em>
        </div>
        <div className="finx-hero-side">
          <div className="finx-progress-label">
            <span>Payslips generated</span>
            <strong>{summary ? `${generated} of ${staff}` : "—"}</strong>
          </div>
          <div className="finx-progress" aria-hidden="true">
            <span style={{ width: `${slipPct}%` }} />
          </div>
          <span className="finx-hero-link">
            Open payroll
            <ArrowUpRight size={16} />
          </span>
        </div>
      </button>

      <div className="finx-modules">
        {modules.map((item) => (
          <button key={item.key + item.title} type="button" className="finx-module" onClick={() => onOpen(item.key)}>
            <span className="finx-module-icon">{item.icon}</span>
            <span className="finx-module-copy">
              <strong>{item.title}</strong>
              <span>{item.text}</span>
            </span>
            {item.count != null ? (
              <strong className={`finx-module-count${item.count === 0 ? " is-zero" : ""}`}>
                {item.count}
              </strong>
            ) : (
              <ArrowUpRight size={16} />
            )}
          </button>
        ))}
      </div>
    </>
  );
}

function CtcApprovalsView() {
  const [review, setReview] = useState(null);
  const [loading, setLoading] = useState(true);
  const [items, setItems] = useState([]);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState(null);
  const [reason, setReason] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await readJson(await fetch(`${API}/ctc-approvals`, { headers: authHeaders() }));
      setItems(data.items || []);
      setError("");
    } catch (err) {
      setError(err.message || "Could not load CTC queue");
    } finally {
      setLoading(false);
    }
  }, []);

  useRefreshOnNavigate(load);

  const decide = async (id, action) => {
    try {
      setBusyId(id);
      setError("");
      await readJson(
        await fetch(`${API}/ctc-approvals/${id}/decide`, {
          method: "POST",
          headers: { ...authHeaders(), "Content-Type": "application/json" },
          body: JSON.stringify({ action, reason, review_version: review.review_version }),
        })
      );
      setReview(null);
      setReason("");
      await load();
    } catch (err) {
      setError(err.message || "Decision failed");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="finx-panel ctc-queue">
      <div className="ctc-heading">
        <span className="ctc-icon"><ShieldCheck size={23} aria-hidden="true" /></span>
        <h2>CTC approval queue</h2>
        <button type="button" className="finx-btn ctc-refresh" disabled={loading || busyId !== null}
          onClick={() => { setReview(null); setReason(""); load(); }}>
          <RefreshCw size={16} aria-hidden="true" /> {loading ? "Refreshing…" : "Refresh queue"}
        </button>
      </div>
      <p className="ctc-hint">Approval updates payroll, the CTC annexure PDF and TDS. Rejection keeps the last approved structure.</p>
      {error && <p className="finx-error" role="alert">{error}</p>}
      {review && <section className="fin-review" id="ctc-review" aria-label="Review CTC">
        <div className="ctc-heading">
          <h3>{review.employee_name || review.pack_id} · {review.emp_id || "Company policy"}</h3>
          <button type="button" className="finx-btn ctc-close" aria-label="Close review" disabled={busyId !== null}
            onClick={() => { setReview(null); setReason(""); setError(""); }}><X size={17} /></button>
        </div>
        <p>Effective {review.effective_from || "on approval"} · Submitted by #{review.submitted_by_admin_id}</p>
        <p>{review.note || "No revision note"}</p>
        <div className="fin-metrics">
          {review.kind === "employee_ctc" ? <>
            <span>Previous annual CTC<strong>{review.old_annual_ctc == null ? "First revision" : inr(review.old_annual_ctc)}</strong></span>
            <span>Proposed annual CTC<strong>{inr(review.new_annual_ctc)}</strong></span>
            <span>Change<strong>{review.increment_pct == null ? "—" : Number(review.increment_pct).toFixed(2) + "%"}</strong></span>
            {[["basic_salary","Basic"],["hra","HRA"],["gross_salary","Gross"],["net_salary","Net before TDS"]].map(([key,label]) =>
              <span key={key}>{label} / month<strong>{review.payload[key] == null ? "—" : inr(review.payload[key])}</strong></span>)}
          </> : <span>Employees queued for recalculation<strong>{review.recalc_count}</strong></span>}
        </div>
        <Decision busy={busyId !== null} reason={reason} setReason={setReason} onDecision={action => decide(review.id, action)} />
      </section>}
      <table className="finx-table" aria-label="CTC requests" aria-busy={loading}>
        <thead>
          <tr>
            <th>Subject</th>
            <th>Request type</th>
            <th>Status</th>
            <th>Current CTC</th>
            <th>Proposed CTC</th>
            <th>Action</th>
          </tr>
        </thead>
        <tbody>
          {items.length === 0 ? (
            <tr><td className="ctc-empty" colSpan={6} role="status">{loading ? "Loading requests…" : error ? "Queue unavailable" : "No CTC requests awaiting review."}</td></tr>
          ) : items.map((row) => (
            <tr key={row.id} className={review?.id === row.id ? "ctc-selected" : ""}>
              <td className="ctc-subject">
                {row.kind === "statutory_adopt"
                  ? `Adopt ${row.pack_id || "pack"}${row.recalc_count ? ` + ${row.recalc_count} recalc` : ""}`
                  : `${row.employee_name || "Employee"} ${row.emp_id ? `(${row.emp_id})` : ""}`}
              </td>
              <td data-label="Request type">{row.kind === "statutory_adopt" ? "Statutory update" : row.kind === "employee_ctc" ? "Employee CTC" : String(row.kind || "").replaceAll("_", " ")}</td>
              <td data-label="Status"><span className="ctc-status">{row.status === "pending_finance" ? "Pending Finance" : String(row.status || "").replaceAll("_", " ")}</span></td>
              <td data-label="Current CTC">{row.old_annual_ctc != null ? inr(row.old_annual_ctc) : "—"}</td>
              <td data-label="Proposed CTC">{row.new_annual_ctc != null ? inr(row.new_annual_ctc) : "—"}</td>
              <td>
                {row.status === "pending_finance" ? (
                  <button type="button" className="finx-btn ctc-open" disabled={loading || busyId !== null}
                    aria-expanded={review?.id === row.id} aria-controls={review ? "ctc-review" : undefined}
                    onClick={() => {
                      if (review?.id !== row.id) { setReview(row); setReason(""); setError(""); }
                      requestAnimationFrame(() => document.getElementById("ctc-review")?.scrollIntoView({ block: "nearest" }));
                    }}>
                    Review <ArrowRight size={16} aria-hidden="true" />
                  </button>
                ) : (
                  <span>Waiting on {String(row.status || "").replaceAll("_", " ")}</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function PayrollBatchQueue() {
  const [acknowledged,setAcknowledged] = useState(false);
  const [loading, setLoading] = useState(true);
  const [items, setItems] = useState([]);
  const [detail, setDetail] = useState(null);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState(null);
  const [reason, setReason] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await readJson(await fetch(`${API}/payroll-batches`, { headers: authHeaders() }));
      setItems(data.items || []);
      setError("");
    } catch (err) {
      setError(err.message || "Could not load payroll queue");
    } finally {
      setLoading(false);
    }
  }, []);

  useRefreshOnNavigate(load);

  const openDetail = async (id) => {
    setDetail(null);
    setAcknowledged(false);
    setBusyId(id);
    try {
      const data = await readJson(await fetch(`${API}/payroll-batches/${id}`, { headers: authHeaders() }));
      setDetail(data);
      setError("");
      setReason("");
    } catch (err) {
      setError(err.message || "Could not load batch");
    } finally {
      setBusyId(null);
    }
  };

  const decide = async (id, action) => {
    try {
      setBusyId(id);
      setError("");
      await readJson(
        await fetch(`${API}/payroll-batches/${id}/decide`, {
          method: "POST",
          headers: { ...authHeaders(), "Content-Type": "application/json" },
          body: JSON.stringify({ action, reason, acknowledge_overrides:acknowledged, review_version: detail.review_version }),
        })
      );
      setReason("");
      setDetail(null);
      await load();
    } catch (err) {
      setError(err.message || "Decision failed");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="prq fin-report payroll-queue">
      <ReportHeader icon={<FileSpreadsheet />} title="Payroll approval queue" action={
        <button type="button" disabled={loading || busyId !== null} onClick={() => {setDetail(null); setReason(""); load();}}>
          <RefreshCw size={16} /> Refresh queue
        </button>
      }>
        Review payroll batches by circle and department. Email notifications omit employee names and amounts.
      </ReportHeader>
      {error && <p role="alert">{error}</p>}
      {loading ? <p role="status">Loading payroll batches…</p> : items.length === 0 ? (
        !error && <ReportEmpty icon={<FileSpreadsheet />}>No payroll batches waiting.</ReportEmpty>
      ) : (
      <div className="fin-scroll">
      <table className="finx-table payroll-batches report-cards">
        <thead>
          <tr>
            <th>Circle</th>
            <th>Department</th>
            <th>Month</th>
            <th>Employees</th>
            <th>Action</th>
          </tr>
        </thead>
        <tbody>
          {items.map((row) => (
            <tr key={row.id} className={detail?.batch?.id === row.id ? "batch-selected" : ""}>
              <td data-label="Circle"><strong>{row.circle}</strong></td>
              <td data-label="Department">{row.emp_type}</td>
              <td data-label="Month">{row.month} {row.year}</td>
              <td data-label="Employees">{row.member_count}</td>
              <td>
                <button type="button" disabled={busyId !== null} onClick={() => openDetail(row.id)}>
                  {busyId === row.id && !detail ? "Loading…" : "Review"} <ArrowRight size={16} />
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      )}
      {detail?.batch && <section className="fin-review">
        <h3>{detail.batch.circle} · {detail.batch.emp_type} · {detail.batch.month} {detail.batch.year}</h3>
        <div className="fin-metrics">
          {[["total_gross_final","Gross"],["tds_final","TDS"],["net_salary_final","Net payable"]].map(([key,label]) =>
            <span key={key}>{label}<strong>{inr(detail.members.reduce((sum,row) => sum + Number(row[key] || 0),0))}</strong></span>)}
          <span>Employees with flags<strong>{detail.members.filter(row => flags(row).length).length}</strong></span>
        </div>
        <div className="fin-scroll"><table className="finx-table"><thead><tr>
          {["Employee","Days","Gross","PF","ESI","PT","TDS","Net","Review"].map(title => <th key={title}>{title}</th>)}
        </tr></thead><tbody>
          {detail.members.map(row => <tr key={row.id}>
            <td>{row.name} · {row.empId}</td><td>{row.actual_working_days}</td>
            {["total_gross_final","epf_final","esic_final","ptax_final","tds_final","net_salary_final"].map(key => <td key={key}>{inr(row[key])}</td>)}
            <td>{flags(row).join(", ") || "—"}</td>
          </tr>)}
        </tbody></table></div>
        {detail.members.some(row => row.exceptions?.length) && <div className="fin-override">
          <strong>Manual deductions require independent review</strong>
          {detail.members.map(row => row.exceptions?.map(change => <span key={row.id + change.field}>
            {row.empId} · {change.field} {inr(change.computed)} → {inr(change.final)} · Difference {inr(change.final-change.computed)} · {change.reason}
          </span>))}
          <label><input type="checkbox" checked={acknowledged} onChange={event=>setAcknowledged(event.target.checked)} /> I verified each override against its supporting records.</label>
        </div>}
        <Decision busy={busyId !== null} manual={detail.members.some(row => row.exceptions?.length)} acknowledged={acknowledged} reason={reason} setReason={setReason} onDecision={action => decide(detail.batch.id, action)} />
      </section>}
    </div>
  );
}

function flags(row) {
  const warnings = ["epf","esic","ptax","tds","lwf"].filter(name =>
    row[name+"_final"] != null && Math.abs(Number(row[name+"_final"]) - Number(row[name+"_computed"] || 0)) > .005
  ).map(name => name.toUpperCase() + " override");
  if (Number(row.net_salary_final) <= 0) warnings.push("Check net pay");
  if (Number(row.actual_working_days) <= 0) warnings.push("Check payable days");
  return warnings;
}

function Decision({busy, reason, setReason, onDecision, manual=false, acknowledged=false}) {
  return <div className="fin-decision">
    <input aria-label="Decision reason" maxLength={500} placeholder={manual ? "Enter review reason or evidence reference" : "Reason required for rejection"} value={reason} onChange={event => setReason(event.target.value)} />
    <button type="button" className="finx-btn finx-btn--no decline" disabled={busy || !reason.trim()} onClick={() => onDecision("reject")}>Reject</button>
    <button type="button" className="finx-btn finx-btn--ok approve" disabled={busy || (manual && (!acknowledged || !reason.trim()))} onClick={() => onDecision("approve")}>Approve reviewed amounts</button>
  </div>;
}

function Reconciliation() {
  const [period,setPeriod] = useState(() => new Intl.DateTimeFormat("sv-SE", {timeZone:"Asia/Kolkata"}).format(new Date()).slice(0,7));
  const [page,setPage] = useState(1);
  const [data,setData] = useState(null);
  const [error,setError] = useState("");
  useEffect(() => {
    let active = true;
    setData(null);
    setError("");
    if (!period) return;
    fetch(API+"/payroll/reconciliation?"+new URLSearchParams({month:period,page}), {headers:authHeaders()})
      .then(readJson).then(value => { if (active) setData(value); })
      .catch(err => { if (active) setError(err.message); });
    return () => { active = false; };
  },[period,page]);
  const columns = {payroll_tds:"Payroll TDS",computed:"Calculated",taxable_income:"Taxable income",deductions:"Exemptions & deductions",
    annual_tax:"Annual tax",ytd_tds:"Credited TDS",previous_tds:"Earlier employer",remaining_tax:"Remaining",excess_withheld:"Excess"};
  return <section className="prq fin-report">
    <ReportHeader icon={<Receipt />} title="TDS reconciliation" action={
      <label>Payroll month<input type="month" value={period} onChange={e => {setPeriod(e.target.value);setPage(1);}} /></label>
    }>
      Payroll TDS and calculated TDS are saved monthly amounts. Annual figures use the latest approved inputs and all credited payroll for that tax year.
    </ReportHeader>
    {!period && <p>Select a payroll month to see the reconciliation.</p>}
    {error && <p role="alert">{error}</p>}
    {period && !error && !data && <p>Calculating…</p>}
    {data && <>{data.items.length ? <div className="fin-scroll"><table className="finx-table report-tds"><thead><tr><th>Employee</th><th>Basis / proof</th>
      {Object.values(columns).map(name => <th key={name}>{name}</th>)}</tr></thead>
      <tbody>{data.items.map(row => <tr key={row.id}><td><strong>{row.employee}</strong> · {row.emp_id}
        <div className="prq-tags">
          <span className={row.credited ? "received" : "pending_manager"}>{row.credited ? "Credited" : "Unpaid"}</span>
          {Math.abs(Number(row.payroll_tds)-Number(row.computed)) > .005 && <span>Override</span>}
        </div></td>
        <td>{row.warning || [row.basis,row.proof].filter(Boolean).join(" / ")}</td>
        {Object.keys(columns).map(key => <td key={key}>{row[key] == null ? "—" : inr(row[key])}</td>)}</tr>)}</tbody>
    </table></div>
    : <ReportEmpty icon={<Receipt />}>No saved payroll for this month.</ReportEmpty>}
    <ReportPages page={page} setPage={setPage} hasMore={data.has_more} /></>}
  </section>;
}

function FinanceHistory() {
  const [page,setPage] = useState(1);
  const [result,setResult] = useState(null);
  const [error,setError] = useState("");
  const [kind,setKind] = useState("");
  const [ref,setRef] = useState("");
  useEffect(() => {
    let active = true;
    setResult(null);
    setError("");
    const query = new URLSearchParams({page,kind,reference:ref});
    fetch(API+"/history?"+query, {headers:authHeaders()}).then(readJson)
      .then(data => { if (active) setResult(data); })
      .catch(err => { if (active) setError(err.message); });
    return () => { active = false; };
  }, [page,kind,ref]);
  return <section className="prq fin-report">
    <ReportHeader icon={<ScrollText />} title="Decision & payment history">
      Filter decisions by record type or search for an exact payment reference.
    </ReportHeader>
    <form className="prq-filters" onSubmit={event => { event.preventDefault(); setRef(event.currentTarget.elements.reference.value.trim()); setPage(1); }}>
      <label>Record type
      <select aria-label="Record type" value={kind} onChange={e => {setKind(e.target.value); setPage(1);}}>
        <option value="">All records</option><option value="opening">Opening balances</option><option value="ctc">CTC</option><option value="payroll">Payroll</option><option value="settlement">Settlements</option><option value="claim">Claims</option><option value="purchase">Purchases</option>
      </select></label>
      <label>Payment reference
        <input name="reference" type="search" placeholder="Exact payment reference" />
      </label>
      <button className="approve"><Search size={16} /> Search</button>
    </form>
    {error && <p role="alert">{error}</p>}
    {!result && !error && <p>Loading history…</p>}
    {result && <>{result.items.length ? <div className="fin-scroll"><table className="finx-table"><thead><tr>
      {["Recorded","Record","Decision","User ID","Payment date","Reference","Reason"].map(x => <th key={x}>{x}</th>)}
    </tr></thead><tbody>{result.items.map((row,i) => <tr key={i}>
      <td>{new Date(row.created_at).toLocaleString("en-IN")}</td><td>{row.kind} #{row.record_id}</td><td>{row.action}</td><td>{row.actor_id}</td>
      <td>{row.payment_date || "—"}</td><td>{row.reference || "—"}</td><td>{row.reason || "—"}</td>
    </tr>)}</tbody></table></div>
    : <ReportEmpty icon={<ScrollText />}>No matching records.</ReportEmpty>}
    <ReportPages page={page} setPage={setPage} hasMore={result.has_more} /></>}
  </section>;
}

function PayrollView() {
  const [loading, setLoading] = useState(true);
  const [rows, setRows] = useState([]);
  const [extras, setExtras] = useState([]);
  const [label, setLabel] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const payroll = await readJson(await fetch(`${API}/payroll`, { headers: authHeaders() }));
      const extra = await readJson(await fetch(`${API}/extra-payments`, { headers: authHeaders() }));
      setRows(payroll.departments || []);
      setExtras(extra.items || []);
      setLabel(`${payroll.month || ""} ${payroll.year || ""}`.trim());
      setError("");
    } catch (err) {
      setError(err.message || "Could not load payroll");
    } finally {
      setLoading(false);
    }
  }, []);

  useRefreshOnNavigate(load);

  return (
    <section className="prq fin-report payroll-cost">
      <ReportHeader icon={<BadgeIndianRupee />} title={`Payroll cost ${label}`.trim()} action={
        <button type="button" onClick={load} disabled={loading}>
          <RefreshCw size={16} /> Refresh
        </button>
      }>
        Review employee counts, gross pay and net pay by department.
      </ReportHeader>
      {loading ? <p role="status">Loading payroll costs…</p> : error ? <p role="alert">{error}</p> : (
        <>
          {rows.length ? (
            <div className="fin-scroll">
              <table className="finx-table report-cards cost-departments">
                <thead>
                  <tr>
                    <th>Department</th>
                    <th>Employees on payroll</th>
                    <th>Gross</th>
                    <th>Net</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={row.department}>
                      <td data-label="Department">{row.department}</td>
                      <td data-label="Employees on payroll">{row.employees}</td>
                      <td data-label="Gross">{inr(row.gross)}</td>
                      <td data-label="Net">{inr(row.net)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <ReportEmpty icon={<BadgeIndianRupee />}>No payroll rows for this month yet.</ReportEmpty>}

          <h3 className="cost-subtitle">Extra approval payment</h3>
          {extras.length ? (
            <div className="fin-scroll">
              <table className="finx-table report-cards cost-approvals">
                <thead>
                  <tr>
                    <th>Employee</th>
                    <th>Dates</th>
                    <th>Days</th>
                    <th>Approved on</th>
                  </tr>
                </thead>
                <tbody>
                  {extras.map((row) => (
                    <tr key={row.id}>
                      <td data-label="Employee">{row.employee_name} {row.emp_id ? `(${row.emp_id})` : ""}</td>
                      <td data-label="Dates">{row.start_date} to {row.end_date}</td>
                      <td data-label="Days">{row.days}</td>
                      <td data-label="Approved on">{row.approved_on}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <ReportEmpty icon={<CalendarCheck />}>No late leave approvals this month.</ReportEmpty>}
        </>
      )}
    </section>
  );
}

function ExpenseView() {
  const [payout, setPayout] = useState("to_pay");
  const [claims, setClaims] = useState([]);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState(null);

  const load = useCallback(async () => {
    try {
      const data = await readJson(await fetch(`${API}/expense-claims?payout=${payout}`, { headers: authHeaders() }));
      setClaims(data.claims || []);
      setError("");
    } catch (err) {
      setError(err.message || "Could not load claims");
    }
  }, [payout]);

  useRefreshOnNavigate(load, [payout]);

  const act = async (id, action) => {
    try {
      setBusyId(id);
      await readJson(await fetch(`${API}/expense-claims/${id}/payout`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHeaders() },
        body: JSON.stringify({ action }),
      }));
      await load();
    } catch (err) {
      setError(err.message || "Could not update this claim");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="finx-panel">
      <h2>Reimbursements</h2>
      <div className="finx-filters">
        {[
          ["to_pay", "To pay"],
          ["hold", "On hold"],
          ["paid", "Paid"],
        ].map(([key, label]) => (
          <button key={key} type="button" className={payout === key ? "active" : ""} onClick={() => setPayout(key)}>
            {label}
          </button>
        ))}
      </div>
      {error ? <p className="finx-error">{error}</p> : null}
      {claims.length === 0 ? <p>No claims in this list.</p> : null}
      <ul className="finx-list">
        {claims.map((claim) => (
          <li key={claim.id}>
            <div>
              <strong>{claim.employee_name}</strong>
              <span>{claim.emp_id} · {claim.project_name}</span>
              <span>{claim.travel_from_date} to {claim.travel_to_date} · {claim.line_count} lines</span>
            </div>
            <div className="finx-list-side">
              <strong>{inr(claim.total_amount)}</strong>
              {payout !== "paid" ? (
                <div className="finx-actions">
                  <button type="button" disabled={busyId === claim.id} onClick={() => act(claim.id, "paid")}>Mark paid</button>
                  {payout !== "hold" ? (
                    <button type="button" className="secondary" disabled={busyId === claim.id} onClick={() => act(claim.id, "hold")}>Hold</button>
                  ) : null}
                </div>
              ) : null}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

function ClientView() {
  const [departments, setDepartments] = useState([]);
  const [circles, setCircles] = useState([]);
  const [dept, setDept] = useState("");
  const [circle, setCircle] = useState("");
  const [month, setMonth] = useState(() => {
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await readJson(await fetch(`${API}/client-options`, { headers: authHeaders() }));
      const deptList = Array.isArray(data.departments) && data.departments.length && typeof data.departments[0] === "string"
        ? data.departments
        : (data.departments || []).map((item) => item.department).filter(Boolean);
      const circleList = Array.isArray(data.circles)
        ? data.circles
        : (data.departments || []).flatMap((item) => item.circles || []);
      setDepartments([...new Set(deptList)]);
      setCircles([...new Set(circleList)]);
      setError("");
    } catch (err) {
      setError(err.message || "Could not load departments");
    }
  }, []);

  useRefreshOnNavigate(load);

  const download = async () => {
    if (!hasFeature("account_for_client")) {
      setError("The client attendance sheet is not included in this plan.");
      return;
    }
    if (!dept || !circle || !month) {
      setError("Choose a department, circle, and month.");
      return;
    }
    try {
      setBusy(true);
      setError("");
      const params = new URLSearchParams({ emp_type: dept, circle, month });
      const response = await fetch(`/api/accounts/download-excel-client?${params}`, { headers: authHeaders() });
      const contentType = response.headers.get("content-type") || "";
      if (!response.ok || contentType.includes("application/json")) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.message || "Could not download the sheet");
      }
      const blob = await response.blob();
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `Client_Attendance_${circle}_${dept}_${month}.xlsx`;
      link.click();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setError(err.message || "Could not download the sheet");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="prq fin-report">
      <ReportHeader icon={<FileSpreadsheet />} title="Client attendance sheet">
        This is the same sheet Accounts and HR download. Days that were not fully approved stay unpaid.
      </ReportHeader>
      {error && <p role="alert">{error}</p>}
      <div className="prq-filters">
        <label>
          Circle
          <select value={circle} onChange={(e) => setCircle(e.target.value)}>
            <option value="">Select circle</option>
            {circles.map((name) => (
              <option key={name} value={name}>{name}</option>
            ))}
          </select>
        </label>
        <label>
          Department
          <select value={dept} onChange={(e) => setDept(e.target.value)}>
            <option value="">Select department</option>
            {departments.map((name) => (
              <option key={name} value={name}>{name}</option>
            ))}
          </select>
        </label>
        <label>
          Month
          <input type="month" value={month} onChange={(e) => setMonth(e.target.value)} />
        </label>
        <button className="approve" type="button" disabled={busy} onClick={download}><Download size={16} />{busy ? "Downloading…" : "Download"}</button>
      </div>
    </div>
  );
}
