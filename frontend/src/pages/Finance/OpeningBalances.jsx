import { useEffect, useState } from "react";
import { FileSpreadsheet, RefreshCw } from "lucide-react";
import { ReportHeader, ReportEmpty, ReportPages } from "./FinanceReport";
import { getAccessToken } from "../../utils/authSession";
import "./Finance.css";

const columns = {gross:"Taxable gross", pf:"Employee PF", pt:"Professional tax", tds:"TDS deducted"};
const currency = new Intl.NumberFormat("en-IN", {style:"currency", currency:"INR"});
const headers = () => ({Authorization:"Bearer " + getAccessToken(), "Content-Type":"application/json"});

async function request(url, options) {
  const response = await fetch(url, {headers:headers(), ...options});
  const result = await response.json();
  if (!response.ok || !result.success) throw new Error(result.message || "Unable to load balances.");
  return result;
}

export function OpeningBalances({finance=false}) {
  const url = finance ? "/api/finance/payroll/openings" : "/api/accounts/payroll/openings";
  const [page,setPage] = useState(1);
  const [refresh,setRefresh] = useState(0);
  const [data,setData] = useState(null);
  const [busy,setBusy] = useState(false);
  const [feedback,setFeedback] = useState(null);
  useEffect(() => {
    let active = true;
    setData(null);
    request(url+"?page="+page).then(result => {
      if (!active) return;
      if (!result.items.length && page > 1) setPage(page-1);
      else setData(result);
    }).catch(err => { if (active) setFeedback({error:true,text:err.message}); });
    return () => { active=false; };
  }, [url,page,refresh]);
  async function submit(event, row) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = Object.fromEntries(new FormData(form));
    if (row) {
      Object.assign(values, {action:event.nativeEvent.submitter.value, id:row.id, review_version:row.review_version});
      if (values.action === "reject" && !values.reason.trim()) {
        setFeedback({error:true,text:"Enter a reason to reject this entry."});
        return;
      }
    }
    setBusy(true);
    setFeedback(null);
    try {
      await request(url,{method:"POST",body:JSON.stringify(values)});
      form.reset();
      setFeedback({text:row ? "Decision saved." : "Submitted for Finance review."});
      setRefresh(n => n+1);
    } catch(err) { setFeedback({error:true,text:err.message}); }
    finally { setBusy(false); }
  }
  function reload() {
    setFeedback(null);
    setRefresh(n => n + 1);
  }
  return <section className={finance ? "prq fin-report" : "finx-panel"}>
    {finance ? <ReportHeader icon={<FileSpreadsheet />} title="Opening payroll balances" action={
      <button disabled={busy} onClick={reload}><RefreshCw size={16} /> Refresh</button>
    }>
      Review paid months for this employer only. Approved entries count toward annual tax and cannot generate another payslip. Use tax declarations for previous employers.
    </ReportHeader> : <>
      <h2>Opening payroll balances</h2>
      <p>Record previously paid months for this employer only. Use tax declarations for previous employers. Approved entries count toward annual tax and cannot generate another payslip.</p>
    </>}
    {!finance && <form className="fin-review" onSubmit={event=>submit(event)}>
      <div className="fin-opening">
        <label>Employee ID<input name="emp_id" required /></label>
        <label>Paid month<input type="month" name="period" required /></label>
        {Object.entries(columns).map(([key,label])=><label key={key}>{label} (₹)<input type="number" name={key} min="0" step="0.01" required /></label>)}
        <label>Payroll register reference<input name="reason" maxLength={500} required /></label>
      </div>
      <button type="submit" disabled={busy} className="finx-btn finx-btn--ok">Submit for review</button>
    </form>}
    {feedback && <p role="status" className={feedback.error?"finx-error":""}>{feedback.text}</p>}
    {!finance && <div className="fin-decision"><button className="finx-btn" onClick={reload}>Refresh</button>
      <button className="finx-btn" disabled={page===1 || busy} onClick={()=>setPage(page-1)}>Previous</button>
      Page {page}<button className="finx-btn" disabled={!data?.has_more || busy} onClick={()=>setPage(page+1)}>Next</button>
    </div>}
    {finance && !data && !feedback?.error && <p role="status">Loading balances…</p>}
    {data && !data.items.length && (finance
      ? <ReportEmpty icon={<FileSpreadsheet />}>No balances awaiting review.</ReportEmpty>
      : <p>No entries recorded.</p>)}
    {data?.items.map(row=><article className="fin-review" key={row.id}>
      <h3>{row.employee} · {row.emp_id} · {row.period}</h3>
      <p>{row.status} · Submitted by #{row.submitted_by} · {row.reason}</p>
      <div className="fin-metrics">{Object.entries(columns).map(([key,label])=><span key={key}>{label}<strong>{currency.format(row[key])}</strong></span>)}</div>
      {finance && <form className="fin-decision" onSubmit={event=>submit(event,row)}>
        <input name="reason" maxLength={500} aria-label="Review reason" placeholder="Required for rejection" />
        <button type="submit" className="decline" disabled={busy} value="reject">Reject</button>
        <button type="submit" className="approve" disabled={busy} value="approve">Approve balance</button>
      </form>}
    </article>)}
    {finance && data && <ReportPages page={page} setPage={setPage} hasMore={data.has_more} busy={busy} />}
  </section>;
}
