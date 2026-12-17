import { useCallback, useEffect, useRef, useState } from "react";
import { Check, ChevronDown, ChevronLeft, ChevronRight, ClipboardCheck, Inbox, Paperclip, RefreshCw, Search, ShoppingCart, X } from "lucide-react";
import { useRefreshOnNavigate } from "../../hooks/useRefreshOnNavigate";
import { getAccessToken } from "../../utils/authSession";
import { formatDateDDMMYYYY as formatDate } from "../../utils/dateFormat";
import { notifySuccess } from "../../utils/notify";
import "./FinanceReview.css";

const api = "/api/inventory-purchase";
const money = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
const queues = [
  ["pending_finance", "Finance review"],
  ["pending_manager", "With manager"],
  ["", "All requests"],
];
const statuses = {
  pending_finance: "Waiting on Finance", pending_manager: "Waiting on manager",
  finance_approved: "Budget approved", received: "Received",
  manager_rejected: "Manager rejected", finance_rejected: "Finance rejected",
};

async function request(path, decision) {
  const token = getAccessToken();
  const response = await fetch(api + path, {
    method: decision ? "POST" : "GET",
    headers: { ...(token && { Authorization: "Bearer " + token }), ...(decision && { "Content-Type": "application/json" }) },
    body: decision ? JSON.stringify(decision) : undefined,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || !data.success) throw new Error(data.message || "Could not reach the purchase service. Please try again.");
  return data;
}

function PurchaseRow({ row, busy, decide }) {
  const [remarks, setRemarks] = useState("");
  const [error, setError] = useState("");
  const canDecide = row.status === "pending_finance" && row.can_decide;
  const submit = async action => {
    setError("");
    try {
      await decide(row, action, remarks.trim());
    } catch (err) {
      setError(err.message);
    }
  };

  return <article className="prq-row">
    <div className="prq-line">
      <div className="prq-tags">
        <strong>{row.request_no}</strong>
        <span>{row.source_label}</span>
        <span className={row.status}>{statuses[row.status] || row.status_label}</span>
      </div>
      <small>Requested {formatDate(row.created_at)}</small>
    </div>
    <div className="prq-line prq-summary">
      <div>
        <h3>{row.title}</h3>
        <p>{[row.requested_by_name, row.item_name || row.category, "Qty " + [row.quantity, row.unit].filter(Boolean).join(" ")].filter(Boolean).join(" · ")}</p>
      </div>
      <div className="prq-cost"><small>Estimated cost</small>
        <strong>{row.estimated_amount == null ? "Not provided" : money.format(row.estimated_amount)}</strong>
      </div>
    </div>
    <details>
      <summary><ChevronDown size={16} />{canDecide ? "Review request" : "View details"}
        {!!row.attachments?.length && <span><Paperclip size={14} /> {row.attachments.length}</span>}
      </summary>
      <div className="prq-detail">
        <dl>
          <div><dt>Needed by</dt><dd>{row.needed_by ? formatDate(row.needed_by) : "Not specified"}</dd></div>
          <div><dt>Suggested vendor</dt><dd>{row.vendor_hint || "Not specified"}</dd></div>
          <div><dt>Category</dt><dd>{row.category || "Not specified"}</dd></div>
        </dl>
        <strong>Business need</strong>
        <p>{row.justification}</p>
        {row.attachments?.map((file, i) => file.url && <a key={i} href={file.url} target="_blank" rel="noreferrer">
          <Paperclip size={14} />{file.name || "Attachment"}</a>)}
        {row.manager_acted_at && <p><b>Manager · {row.manager_name} · {formatDate(row.manager_acted_at)}</b> {row.manager_remarks}</p>}
        {row.finance_acted_at && <p><b>Finance · {row.finance_name} · {formatDate(row.finance_acted_at)}</b> {row.finance_remarks}</p>}
        {row.received_at && <p><b>Received · {formatDate(row.received_at)}</b> {row.receive_notes}</p>}
        {row.status === "pending_finance" && !canDecide && <p>Another Finance reviewer must decide this request.</p>}
        {canDecide && <div className="prq-decision">
          <label>Finance remarks <small>Required for rejection</small>
            <textarea rows={2} disabled={busy} value={remarks} placeholder="Add a note for the requester"
              onChange={e => setRemarks(e.target.value)} />
          </label>
          {error && <p role="alert">{error}</p>}
          <div className="prq-buttons">
            <button type="button" className="decline" disabled={busy || !remarks.trim()} onClick={() => submit("reject")}><X size={16}/>Reject</button>
            <button type="button" className="approve" disabled={busy} onClick={() => submit("approve")}><Check size={16}/>Approve budget</button>
          </div>
        </div>}
      </div>
    </details>
  </article>;
}

export function PurchaseView() {
  const [queue, setQueue] = useState("pending_finance");
  const [status, setStatus] = useState("");
  const [source, setSource] = useState("");
  const [input, setInput] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const sequence = useRef(0);
  const top = useRef(null);
  const filtered = !!(source || input || status);

  useEffect(() => {
    if (input.trim() === search) return;
    const timer = setTimeout(() => { setSearch(input.trim()); setPage(1); }, 300);
    return () => clearTimeout(timer);
  }, [input, search]);

  const load = useCallback(async () => {
    const id = ++sequence.current;
    setLoading(true);
    setError("");
    try {
      const params = new URLSearchParams({ inbox: "finance", page, status: queue || status, source, q: search });
      const result = await request("?" + params);
      if (id !== sequence.current) return;
      if (page > 1 && !result.requests.length) {
        setPage(Math.max(1, Math.ceil(result.total / result.page_size)));
        return;
      }
      setData(result);
    } catch (err) {
      if (id !== sequence.current) return;
      setData(null);
      setError(err.message);
    } finally {
      if (id === sequence.current) setLoading(false);
    }
  }, [queue, status, source, search, page]);

  useRefreshOnNavigate(load, [queue, status, source, search, page]);

  const decide = async (row, action, remarks) => {
    setBusy(true);
    try {
      await request("/" + row.id + "/finance-action", { action, remarks });
      notifySuccess(row.request_no + (action === "approve" ? " budget approved." : " rejected."));
      await load();
    } finally {
      setBusy(false);
    }
  };

  const changeQueue = key => { setQueue(key); setStatus(""); setPage(1); };
  const clear = () => { setInput(""); setSearch(""); setSource(""); setStatus(""); setPage(1); };
  const turn = next => { setPage(next); top.current?.scrollIntoView({ block: "start" }); };
  const counts = data?.counts || {};
  const total = Object.values(counts).reduce((sum, count) => sum + count, 0);

  return <section className="prq" ref={top}>
    <header className="prq-line">
      <div className="prq-title">
        <span><ShoppingCart size={23} /></span>
        <div><h2>Purchase requests</h2><p>Review budgets for IT and Inventory purchases after manager approval.</p></div>
      </div>
      <button type="button" disabled={busy || loading} onClick={load}><RefreshCw size={16}/>Refresh</button>
    </header>
    <div className="prq-tabs" role="group" aria-label="Purchase queue">
      {queues.map(([key, label]) => <button key={key} type="button" disabled={busy} aria-pressed={queue === key}
        onClick={() => changeQueue(key)}>{label}<span>{loading || error ? "–" : key ? counts[key] || 0 : total}</span></button>)}
    </div>
    <div className="prq-filters">
      <label>Search requests
        <span><Search size={17}/><input type="search" placeholder="No., item, requester or vendor"
          disabled={busy} value={input} onChange={e => setInput(e.target.value)} /></span>
      </label>
      <label>Source
        <select disabled={busy} value={source} onChange={e => { setSource(e.target.value); setPage(1); }}>
          <option value="">All sources</option><option value="it">IT</option><option value="inventory">Inventory</option>
        </select>
      </label>
      {!queue && <label>Status
        <select disabled={busy} value={status} onChange={e => { setStatus(e.target.value); setPage(1); }}>
          <option value="">All statuses</option>
          {Object.entries(statuses).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
      </label>}
      <button type="button" disabled={!filtered || busy} onClick={clear}>Clear filters</button>
    </div>
    {loading ? <p role="status">Loading requests…</p> : error ?
      <div className="prq-line" role="alert">{error}<button type="button" onClick={load}>Retry</button></div>
      : !data?.requests.length ? <div className="prq-empty" role="status">
        {queue === "pending_finance" && !filtered ? <ClipboardCheck size={30}/> : <Inbox size={30}/>}
        <h3>{filtered ? "No matching requests" : queue === "pending_finance" ? "No budgets awaiting review"
          : queue ? "No requests waiting on managers" : "No purchase requests yet"}</h3>
        <p>{filtered ? "Try another search or clear your filters." : queue === "pending_finance" ?
          "Requests appear here once a manager approves the purchase." : "New requests from IT and Inventory will appear here."}</p>
        {filtered ? <button type="button" onClick={clear}>Show unfiltered results</button> :
          queue && <button type="button" onClick={() => changeQueue("")}>View all requests<ChevronRight size={16}/></button>}
      </div> : <>
        <div className="prq-line prq-info"><strong>{data.total} {data.total === 1 ? "request" : "requests"}</strong>
          {queue === "pending_manager" && <small>View only until a manager approves.</small>}</div>
        {data.requests.map(row => <PurchaseRow key={row.id} row={row} busy={busy} decide={decide} />)}
        {(page > 1 || data.has_more) && <nav className="prq-line" aria-label="Purchase pages">
          <button type="button" disabled={busy || page === 1} onClick={() => turn(page - 1)}><ChevronLeft size={16}/>Previous</button>
          Page {page} of {Math.ceil(data.total / data.page_size)}
          <button type="button" disabled={busy || !data.has_more} onClick={() => turn(page + 1)}>Next<ChevronRight size={16}/></button>
        </nav>}
      </>}
  </section>;
}
