import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowLeft, CalendarDays, ChevronRight, FileText, Inbox, Settings, X } from "lucide-react";
import { useRefreshOnNavigate } from "../../hooks/useRefreshOnNavigate";
import { formatDateTime as formatDateTimeDDMMYYYY } from "../../utils/dateFormat";
import {
    defaultFinancialYear,
    financialYearOptions,
    mergeFinancialYears,
} from "../../utils/financialYear";
import {
    authHeaders,
    parseApiResponse,
    reviewActionLabel,
    statusBadgeClass,
} from "./taxDeclarationReviewUtils";
import { notifyError } from "../../utils/notify";
import { TdsSettingsPanel } from "./TdsSettingsPanel";
import { TaxDeclarationReviewDetail } from "./TaxDeclarationReviewDetail";
import "./TaxDeclaration.css";

const filterGroups = [
    ["Review queues", [
        ["finance_open", "Finance queue", "Accounts has verified these declarations or proofs. Finance can approve them or return them to Accounts with a remark."],
        ["accounts_open", "Accounts queue", "Accounts checks submissions and resolves returns from Finance before sending them for approval."],
    ]],
    ["Corrections", [
        ["returned_to_accounts", "Returned to Accounts", "Finance requested changes to the declaration or final proof. Accounts must respond."],
        ["returned_to_employee", "Returned to employee", "Accounts asked the employee to correct a declaration or final proof and resubmit it."],
    ]],
    ["Approvals", [
        ["approved", "All approved declarations", "Includes provisional approvals and declarations with approved final proofs."],
        ["reconciliation", "Final proof outstanding", "The declaration is approved, but final proof is missing or still awaiting approval."],
        ["final_proof_approved", "Final proof approved", "Final proofs are approved. Where available, choose Amend to unlock a declaration for the employee."],
    ]],
    ["Tracking", [
        ["all", "All declarations", "All existing declaration records for the selected financial year."],
        ["draft", "Declaration drafts", "Employees have started or reopened these declarations and have yet to submit them."],
        ["missing", "CTC on file, no declaration", "These employees have a CTC record but no declaration or draft for the selected year."],
        ["conflicts", "Duplicate declarations", "Review records for the same employee and financial year before running payroll."],
    ]],
];
const descriptions = Object.fromEntries(filterGroups.flatMap(([, options]) =>
    options.map(([value, , description]) => [value, description])));

function reviewLoadError(status, year, httpStatus) {
    if (httpStatus === 401) return "Your session has expired. Sign in again to view tax declarations.";
    if (httpStatus === 403) return "You don’t have access to this report. Contact your administrator.";
    const report = status === "missing" ? "the list of employees without declarations"
        : status === "conflicts" ? "the duplicate declaration report" : "tax declarations";
    return `We couldn’t load ${report} for ${year}. Try again. If this continues, share the financial year and selected filter with IT.`;
}

function DeadlineDialog({ apiBase, financialYear, onClose }) {
    const dialog = useRef(null);
    const [stage, setStage] = useState("declaration");
    const [info, setInfo] = useState(null);
    const [date, setDate] = useState("");
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState("");
    const [message, setMessage] = useState("");
    const proof = stage === "proof";
    const endpoint = apiBase + "/tax-declaration/deadline";

    useEffect(() => {
        dialog.current.showModal();
    }, []);

    const load = useCallback(async () => {
        setInfo(null);
        setError("");
        setMessage("");
        try {
            const params = new URLSearchParams({ financial_year: financialYear, stage });
            const res = await fetch(endpoint + "?" + params, { headers: authHeaders() });
            const { ok, data } = await parseApiResponse(res);
            if (!ok || !data.success || !data.submission_deadline) {
                throw new Error(data.message || "Could not load the deadline.");
            }
            setInfo(data.submission_deadline);
            setDate(data.submission_deadline.deadline || "");
        } catch (err) {
            setError(err.message || "Could not load the deadline.");
        }
    }, [endpoint, financialYear, stage]);

    useEffect(() => { load(); }, [load]);

    const save = async (clear) => {
        if (!clear && !date) return;
        setSaving(true);
        setError("");
        setMessage("");
        try {
            const res = await fetch(endpoint, {
                method: "PUT",
                headers: { "Content-Type": "application/json", ...authHeaders() },
                body: JSON.stringify({
                    financial_year: financialYear, stage,
                    ...(clear ? { clear: true } : { deadline_date: date }),
                }),
            });
            const { ok, data } = await parseApiResponse(res);
            if (!ok || !data.success || !data.submission_deadline) {
                throw new Error(data.message || "Could not update the deadline.");
            }
            setInfo(data.submission_deadline);
            setDate(data.submission_deadline.deadline || "");
            setMessage(data.message || "Deadline updated.");
        } catch (err) {
            setError(err.message || "Could not update the deadline.");
        } finally {
            setSaving(false);
        }
    };

    return (
        <dialog className="tdr-dialog" ref={dialog} aria-labelledby="tdr-title"
            onClose={onClose} onCancel={e => { if (saving) e.preventDefault(); }}>
            <div className="tdr-line">
                <div>
                    <h2 id="tdr-title">Submission deadlines</h2>
                    <p>Financial year {financialYear}</p>
                </div>
                <button type="button" className="tdr-btn" aria-label="Close deadlines" disabled={saving}
                    onClick={() => dialog.current.close()}><X size={18} /></button>
            </div>
            <div className="tdr-stages" role="group" aria-label="Deadline type">
                {["declaration", "proof"].map(key => (
                    <button type="button" key={key} aria-pressed={stage === key}
                        disabled={saving || (!info && !error)}
                        onClick={() => { if (stage !== key) { setInfo(null); setStage(key); } }}>
                        {key === "proof" ? "Final proof" : "Initial declaration"}
                    </button>
                ))}
            </div>
            <p>{proof ? "Choose the last day employees can upload supporting documents. Remove the deadline to allow uploads at any time."
                : "Choose the last day employees can submit their declarations. Reset to use the company TDS deadline."}</p>
            {error && <div role="alert" className="tdr-alert">{error}
                {!info && <button type="button" className="tdr-btn" onClick={load}>Retry</button>}
            </div>}
            {!info && !error && <p role="status">Loading deadline…</p>}
            {info && <>
                <div className="tdr-current tdr-line">
                    <div><small>{info.is_extended ? "Custom deadline" : proof ? "Current deadline" : "Company default"}</small>
                        <strong>{info.deadline_display}</strong></div>
                    <span className={info.is_open ? "is-open" : ""}>{info.is_open ? "Open" : "Closed"}</span>
                </div>
                <label>Allow submissions until
                    <input type="date" value={date} disabled={saving}
                        onChange={e => { setDate(e.target.value); setMessage(""); setError(""); }} />
                </label>
                {message && <p role="status">{message}</p>}
                <div className="tdr-line">
                    <button type="button" className="tdr-btn" onClick={() => save(true)}
                        disabled={saving || !info.is_extended}>{proof ? "Remove deadline" : "Reset to default"}</button>
                    <button type="button" className="tdr-btn primary" onClick={() => save(false)}
                        disabled={saving || !date || date === info.deadline}>{saving ? "Saving…" : "Save deadline"}</button>
                </div>
            </>}
        </dialog>
    );
}

export function TaxDeclarationReview({ apiBase = "/api/accounts", onBack, onOpenDetail, showCompanySettings = true, queue = "accounts" }) {
    const [financialYear, setFinancialYear] = useState(defaultFinancialYear);
    const [statusFilter, setStatusFilter] = useState(queue === "finance" ? "finance_open" : "accounts_open");
    const [declarations, setDeclarations] = useState([]);
    const [loading, setLoading] = useState(true);
    const [fyOptions, setFyOptions] = useState(() => financialYearOptions());
    const [conflicts, setConflicts] = useState(0);
    const [page, setPage] = useState(1);
    const [hasMore, setHasMore] = useState(false);
    const [pageCount, setPageCount] = useState(null);
    const resultsStart = useRef(null);
    const changePage = next => {
        setPage(next);
        resultsStart.current?.scrollIntoView({ block: "start" });
    };
    const [openDeclId, setOpenDeclId] = useState(null);
    const [showDeadlines, setShowDeadlines] = useState(false);
    const [showSettings, setShowSettings] = useState(null);
    const [listError, setListError] = useState("");
    const requestId = useRef(0);
    const defaultQueue = queue === "finance" ? "finance_open" : "accounts_open";
    const filterBy = value => { setStatusFilter(value); setPage(1); };

    const loadFinancialYears = useCallback(async () => {
        try {
            const res = await fetch(`${apiBase}/tax-declaration/financial-years`, {
                headers: authHeaders(),
            });
            const { ok, data } = await parseApiResponse(res);
            if (ok && data.success && Array.isArray(data.financial_years) && data.financial_years.length) {
                setFyOptions(data.financial_years);
            } else {
                setFyOptions(financialYearOptions());
            }
        } catch {
            setFyOptions(financialYearOptions());
        }
    }, [apiBase]);

    useRefreshOnNavigate(loadFinancialYears);

    const loadList = useCallback(async () => {
        const id = ++requestId.current;
        setLoading(true);
        setListError("");
        let httpStatus;
        try {
            const params = new URLSearchParams({
                page, status: statusFilter,
                financial_year: financialYear,
            });
            const res = await fetch(`${apiBase}/tax-declarations?${params}`, {
                headers: authHeaders(),
            });
            httpStatus = res.status;
            const { ok, data } = await parseApiResponse(res);
            if (!ok || !data.success || !Array.isArray(data.declarations)) throw new Error("Invalid declaration list");
            if (id !== requestId.current) return;
            setConflicts(data.conflict_count || 0);
            setHasMore(Boolean(data.has_more));
            setPageCount(data.page_size ? Math.ceil(data.total / data.page_size) : null);
            setDeclarations(data.declarations || []);
            const yearsFromRows = (data.declarations || [])
                .map((row) => row.financial_year)
                .filter(Boolean);
            if (yearsFromRows.length) {
                setFyOptions((prev) => mergeFinancialYears(prev, yearsFromRows));
            }
        } catch {
            if (id !== requestId.current) return;
            setConflicts(0);
            setHasMore(false);
            setListError(reviewLoadError(statusFilter, financialYear, httpStatus));
            setDeclarations([]);
        } finally {
            if (id === requestId.current) setLoading(false);
        }
    }, [apiBase, financialYear, statusFilter, page]);

    useRefreshOnNavigate(loadList, [financialYear, statusFilter, page]);

    const handleOpenDetail = (declId) => {
        const id = Number(declId);
        if (!Number.isFinite(id) || id <= 0) {
            notifyError("Unable to open this declaration.");
            return;
        }
        // Parent (Accounts / Finance) owns the detail view. Do not also mount
        // a nested detail here — that bounced testers back to the list.
        if (typeof onOpenDetail === "function") {
            onOpenDetail(id);
            return;
        }
        setOpenDeclId(id);
    };

    if (openDeclId) {
        return (
            <TaxDeclarationReviewDetail
                apiBase={apiBase}
                declId={openDeclId}
                onBack={() => { setOpenDeclId(null); loadList(); }}
            />
        );
    }

    return (
        <div className="tax-decl-page tax-decl-review tdr">
            {onBack && (
                <button type="button" className="tax-decl-back" onClick={onBack}>
                    <ArrowLeft size={18} aria-hidden />
                    Back to Dashboard
                </button>
            )}

            <div className="tdr-card">
                <div className="tdr-head tdr-line">
                    <div className="tdr-title">
                        <span><FileText size={24} aria-hidden /></span>
                        <div>
                            <h1>Tax declaration review</h1>
                            <p>{queue === "finance" ? "Review verified declarations and final proofs for payroll and TDS."
                                : "Check employee declarations and proofs before sending them to Finance."}</p>
                        </div>
                    </div>
                    <div className="tdr-tools">
                        {showCompanySettings && <button type="button" className="tdr-btn" aria-expanded={Boolean(showSettings)}
                            onClick={() => setShowSettings(!showSettings)}><Settings size={16} /> Company TDS settings</button>}
                        <button type="button" className="tdr-btn primary" aria-haspopup="dialog"
                            onClick={() => setShowDeadlines(true)}><CalendarDays size={17} /> Submission deadlines</button>
                    </div>
                </div>
                {showDeadlines && <DeadlineDialog apiBase={apiBase} financialYear={financialYear}
                    onClose={() => setShowDeadlines(false)} />}
                {showCompanySettings && showSettings !== null && (
                    <div hidden={!showSettings}><TdsSettingsPanel apiBase={apiBase} /></div>
                )}
                {!loading && conflicts > 0 && <div className="tdr-alert" role="alert">
                    Duplicate declarations block payroll for {conflicts} {conflicts === 1 ? "employee" : "employees"} this year.
                    <button type="button" className="tdr-btn" onClick={() => filterBy("conflicts")}>Review duplicates</button>
                </div>}
                <div className="tdr-filters">
                    <label>
                        Financial year
                        <select
                            value={financialYear}
                            onChange={(e) => { setFinancialYear(e.target.value); setPage(1); }}
                        >
                            {fyOptions.map((fy) => (
                                <option key={fy} value={fy}>{fy}</option>
                            ))}
                        </select>
                    </label>
                    <label>
                        Status
                        <select
                            value={statusFilter}
                            aria-describedby="tax-filter-help"
                            onChange={e => filterBy(e.target.value)}
                        >
                            {filterGroups.map(([group, options]) => (
                                <optgroup key={group} label={group}>
                                    {options.map(([value, label]) => (
                                        <option key={value} value={value}>{label}</option>
                                    ))}
                                </optgroup>
                            ))}
                        </select>
                    </label>
                    <div className="tdr-tools">
                        {statusFilter !== defaultQueue && <button type="button" className="tdr-btn" onClick={() => filterBy(defaultQueue)}>Back to my queue</button>}
                        {statusFilter !== "final_proof_approved" && <button type="button" className="tdr-btn"
                            onClick={() => filterBy("final_proof_approved")}>Find approved proofs <ChevronRight size={16} /></button>}
                    </div>
                </div>
                <p ref={resultsStart} className="tdr-hint" id="tax-filter-help">{descriptions[statusFilter]}</p>
                {loading ? <div className="tdr-empty" role="status">Loading declarations…</div>
                : listError ? <div className="tdr-alert" role="alert">{listError}
                    <button type="button" className="tdr-btn" onClick={loadList}>Retry</button>
                </div> : !declarations.length ? (
                    <div className="tdr-empty" role="status">
                        <Inbox size={30} aria-hidden />
                        <strong>{statusFilter === "conflicts" ? "No duplicate declarations found"
                            : statusFilter === "missing" ? "No missing declarations found"
                            : statusFilter === defaultQueue ? "Your queue is clear" : "No matching records"}</strong>
                        <p>{statusFilter === "missing" ? "This check includes employees with CTC on file. Drafts count as declarations."
                            : statusFilter === "conflicts" ? `No employee has multiple declarations for ${financialYear}.`
                            : "Try another financial year or status."}</p>
                        {statusFilter !== "all" && <button type="button" className="tdr-btn" onClick={() => filterBy("all")}>View all declarations</button>}
                    </div>
                ) : (
                    <div className="tax-decl-review-table-wrap">
                        <table className="tax-decl-review-table">
                            <thead>
                                <tr>
                                    <th>Employee</th>
                                    <th>Department</th>
                                    <th>Regime</th>
                                    <th>Status</th>
                                    <th>Final proof</th>
                                    <th>Submitted</th>
                                    <th>Action</th>
                                </tr>
                            </thead>
                            <tbody>
                                {declarations.map((row) => {
                                    const emp = row.employee || {};
                                    const actionLabel = reviewActionLabel(row);
                                    return (
                                        <tr key={row.id ?? row.admin_id}>
                                            <td data-label="Employee"><div><strong>{emp.employee_name || "—"}</strong>
                                                <small>{emp.employee_id || "—"}</small></div></td>
                                            <td data-label="Department">{emp.department || "—"}</td>
                                            <td data-label="Regime">{(row.tax_regime || "—").replace(/_/g, " ")}</td>
                                            <td data-label="Status">
                                                <div><span className={statusBadgeClass(row.status)}>{row.status?.replaceAll("_", " ")}</span>
                                                <small>{row.payroll_basis?.replaceAll("_", " ")}</small></div>
                                            </td>
                                            <td data-label="Final proof">
                                                {row.final_proof_status === "returned" ? "Returned to Accounts"
                                                    : row.final_proof_status === "rejected" ? "Returned to employee"
                                                    : row.final_proof_status?.replaceAll("_", " ") || "—"}
                                            </td>
                                            <td data-label="Submitted">
                                                {row.submitted_at
                                                    ? formatDateTimeDDMMYYYY(row.submitted_at)
                                                    : "—"}
                                            </td>
                                            <td data-label="Action">
                                                {row.status === "missing" ? "Awaiting employee" : <button
                                                    type="button"
                                                    className="tdr-btn action"
                                                    onClick={() => handleOpenDetail(row.id ?? row.declaration_id)}
                                                >
                                                    {actionLabel} <ChevronRight size={15} />
                                                </button>}
                                            </td>
                                        </tr>
                                    );
                                })}
                            </tbody>
                        </table>
                    </div>
                )}
                {!listError && (page > 1 || hasMore) && <nav className="tdr-line" aria-label="Declaration pages">
                    <button type="button" className="tdr-btn" disabled={loading || page === 1} onClick={() => changePage(page - 1)}>Previous</button>
                    <span aria-live="polite">Page {page}{pageCount >= page ? ` of ${pageCount}` : ""}</span>
                    <button type="button" className="tdr-btn" disabled={loading || !hasMore} onClick={() => changePage(page + 1)}>Next</button>
                </nav>}
            </div>
        </div>
    );
}

export default TaxDeclarationReview;
