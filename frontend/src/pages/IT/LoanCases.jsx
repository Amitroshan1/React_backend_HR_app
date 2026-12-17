import {useEffect, useState} from "react";
import {Check, ChevronDown, ChevronLeft, ChevronRight, ClipboardCheck, Download, Inbox, Laptop, RefreshCw, Search, Undo2} from "lucide-react";
import {notifySuccess} from "../../utils/notify";
import {getAccessToken} from "../../utils/authSession";
import {formatDateTimeDDMMYYYY as time} from "../../utils/dateFormat";
import "./LoanControls.css";
import "../Finance/FinanceReview.css";

const base="/api/it/daily-checkout";
const reviews="/api/finance/loan-reviews";
const kinds={extension:"Extension",lost:"Lost device",stolen:"Stolen device",damage:"Damage",fault:"Not working",dispute:"Handover dispute"};
const pending=["pending","investigating","finance"];

async function api(url, body, file) {
  const form=body instanceof FormData;
  const res=await fetch(url,{method:body?"POST":"GET",headers:{
    Authorization:"Bearer "+getAccessToken(),...(body&&!form?{"Content-Type":"application/json"}:{})},
    body:body?(form?body:JSON.stringify(body)):undefined});
  if(file && res.ok) {
    const link=document.createElement("a");
    link.href=URL.createObjectURL(await res.blob());
    link.download=file;
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),5000);
    return;
  }
  const data=await res.json();
  if(!res.ok||!data.success)throw Error(data.message||"Could not update loan.");
  return data;
}

function CaseCard({item,staff,finance,reload,inventory,highlighted}) {
  const [action,setAction]=useState("");
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const extension=item.kind==="extension";
  const loss=["lost","stolen"].includes(item.kind);
  const url=(finance?reviews:base+"/cases")+"/"+item.id;
  const actions=finance?{authorize:loss?"Authorize write-off":"Approve recovery",decline:"Return for investigation"}:
    !staff?(extension?{}:{respond:"Add response"}):
    extension && inventory?{}:extension?{approve:"Approve extension",reject:"Reject extension"}:
    item.status==="finance"?{}:{investigate:"Record investigation",resolve:"Resolve without recovery",
      ...(item.status==="investigating"?{propose:loss?"Propose write-off":"Propose recovery"}:{})};
  async function decide(event) {
    event.preventDefault();
    const fields=Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true);setError("");
    try{
      await api(url,{...fields,action,version:item.version});
      if(finance)notifySuccess(action==="decline"?"Case returned for investigation.":loss?"Write-off authorized.":"Recovery proposal approved.");
      setAction("");await reload();
    }catch(err){setError(err.message);}finally{setBusy(false);}
  }
  const download=(type,file)=>api(url+"/"+type,null,file).catch(err=>setError(err.message));
  if(finance) return <article className="prq-row">
    <div className="prq-line">
      <div className="prq-tags">
        <strong>{item.code}</strong>
        <span className={loss?"loan-loss":"loan-recovery"}>{loss?"Write-off":"Recovery"}</span>
        <span>{kinds[item.kind] || item.kind}</span>
      </div>
      <small>Reported {time(item.created_at)}</small>
    </div>
    <div className="prq-line prq-summary">
      <div>
        <h3>{item.employee || "Employee"}</h3>
        <p>{[item.emp_id, "Case #"+item.id, item.unit_id && "Unit #"+item.unit_id].filter(Boolean).join(" · ")}</p>
      </div>
      <div className="prq-cost">
        <small>Assessed amount</small>
        <strong>{item.recovery==null?"Not provided":Number(item.recovery).toLocaleString("en-IN",{style:"currency",currency:"INR"})}</strong>
      </div>
    </div>
    <details open={highlighted}>
      <summary><ChevronDown size={16}/>Review case {item.evidence && <span>Photo attached</span>}</summary>
      <div className="prq-detail">
        <strong>Incident report</strong><p>{item.reason}</p>
        {item.evidence ? <button type="button" onClick={()=>download("evidence","incident-"+item.id+".jpg")}><Download size={16}/>Download photo</button> :
          <small>No photo attached</small>}
        <ol className="loan-steps">
          {item.history?.slice(1).map((entry,index)=><li key={index}>
            <strong>{entry.status==="finance"?"Submitted to Finance":entry.status==="investigating"?"Investigation":entry.status.replaceAll("_"," ")}</strong>
            <small>{time(entry.at)}</small><p>{entry.reason}</p>
          </li>)}
        </ol>
        {!item.can_decide ? <p>An independent Finance reviewer must decide this case.</p> :
          !action ? <div className="prq-buttons">
            <button type="button" onClick={()=>setAction("decline")}><Undo2 size={16}/>{actions.decline}</button>
            <button type="button" className="approve" onClick={()=>setAction("authorize")}><Check size={16}/>{actions.authorize}</button>
          </div> :
          <form className="prq-decision" onSubmit={decide}>
            <h3>{actions[action]}</h3>
            {action==="authorize" && loss && <label className="loan-confirm"><input required type="checkbox" name="accessories_confirmed" value="yes"/>
              I confirm all accessories are accounted for. This decision retires the unit.</label>}
            <label>Reason or supporting reference <small>4–600 characters</small>
              <textarea name="reason" rows={3} required minLength={4} maxLength={600} disabled={busy}/>
            </label>
            <div className="prq-buttons">
              <button type="button" disabled={busy} onClick={()=>{setAction("");setError("");}}>Cancel</button>
              <button type="submit" className="approve" disabled={busy}>{busy?"Saving…":"Confirm decision"}</button>
            </div>
          </form>}
        {error && <p role="alert">{error}</p>}
      </div>
    </details>
  </article>;
  return <article className="lc-card">
    <strong>{kinds[item.kind]} #{item.id} · {item.status.replaceAll("_"," ")}</strong>
    {item.unit_id && <p>Unit #{item.unit_id}</p>}
    {extension && <p>{time(item.prior_due)} → {time(item.requested_due)}</p>}
    <p>{item.reason}</p>
    {item.recovery!=null && <p>Proposed amount ₹{item.recovery} · No automatic deduction</p>}
    {item.history?.slice(1).map((entry,index)=><p key={index}>{time(entry.at)} · {entry.status.replaceAll("_"," ")} · {entry.reason}</p>)}
    {item.evidence && <button type="button" onClick={()=>download("evidence","incident-"+item.id+".jpg")}>Photo</button>}
    {extension && item.status==="approved" && <button type="button" onClick={()=>download("confirmation","extension-"+item.id+".pdf")}>Extension PDF</button>}
    {pending.includes(item.status) && !action && Object.entries(actions).map(([key,label])=>
      <button type="button" key={key} onClick={()=>setAction(key)}>{label}</button>)}
    {action && <form onSubmit={decide}>
      <strong>{actions[action]}</strong>
      {action==="propose" && <label>Assessed recovery (₹)<input name="amount" type="number" min="0" max="999999999" step="0.01" required/></label>}
      <label>Reason or supporting reference<textarea name="reason" minLength={4} maxLength={600} required/></label>
      <button type="button" disabled={busy} onClick={()=>setAction("")}>Cancel</button>
      <button type="submit" disabled={busy}>Confirm decision</button>
    </form>}
    {error && <p role="alert">{error}</p>}
  </article>;
}

export function LoanCases({row,staff=false,inventory=false,reload,policy={},history=false}) {
  const [mode,setMode]=useState("");
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const details=row.assignment?.fulfillment || {};
  const devices=(details.devices?.length?details.devices:[row.assignment].filter(Boolean))
    .filter(device=>!details.inspections?.[device.asset_unit_id]);
  const active=["assigned","overdue","return_requested"].includes(row.status);
  const items=row.cases || [];
  const extend=!staff && policy.extensions!==false && row.status==="assigned" && row.documents?.acceptance &&
    Date.parse(row.expected_return_at)>Date.now() && !items.some(item=>pending.includes(item.status));
  if(!items.length && (!active || history))return null;
  async function submit(event) {
    event.preventDefault();
    const form=new FormData(event.currentTarget);
    if(mode==="extension"){
      form.set("due",new Date(form.get("due")).toISOString());
      form.set("kind","extension");
    }
    setBusy(true);setError("");
    try{
      await api(base+"/requests/"+row.id+"/cases",form);
      setMode("");await reload();
    }catch(err){setError(err.message);}finally{setBusy(false);}
  }
  return <div className="lc">
    {active && !history && !mode && <>
      {extend && <button type="button" onClick={()=>setMode("extension")}>Request extension</button>}
      {!!devices.length && <button type="button" onClick={()=>setMode("incident")}>Report issue</button>}
    </>}
    {mode && <dialog className="loan-receive" ref={node=>{if(node&&!node.open)node.showModal();}}
      onCancel={e=>{if(busy)e.preventDefault();else setMode("");}}>
      <form onSubmit={submit}>
        <h3>{mode==="extension"?"Request extension":"Report issue"} · {row.request_code}</h3>
        {mode==="extension"?<>
          <p>Current deadline {time(row.expected_return_at)}. Allow up to {policy.extension_days} extra days per approval, {policy.max_extensions} extensions in total.</p>
          <label>New deadline<input type="datetime-local" name="due" required/></label>
        </>:<>
          <label>Device<select name="unit_id" required>{devices.map(d=><option key={d.asset_unit_id} value={d.asset_unit_id}>{d.unit_code} · {d.asset_name}</option>)}</select></label>
          <label>Issue<select name="kind" defaultValue="" required><option value="">Select an issue</option>
            {Object.entries(kinds).slice(1).map(([key,title])=><option key={key} value={key}>{title}</option>)}</select></label>
          <label>Photo (PNG or JPEG, up to 2 MB)<input type="file" name="evidence" accept="image/png,image/jpeg" required={policy.evidence_required}/></label>
        </>}
        <label>{mode==="extension"?"Reason":"What happened, when and where?"}<textarea name="reason" minLength={4} maxLength={600} required/></label>
        {error && <p role="alert">{error}</p>}
        <button type="button" disabled={busy} onClick={()=>{setMode("");setError("");}}>Cancel</button>
        <button type="submit" disabled={busy}>Submit for review</button>
      </form>
    </dialog>}
    {items.map(item=><CaseCard key={item.id+"-"+item.version} item={item} staff={staff} inventory={inventory} reload={reload}/>)}
  </div>;
}

const groups = [["all","All proposals"],["writeoff","Write-offs"],["recovery","Recoveries"]];

export function LoanReviews() {
  const [selected, setSelected] = useState(() => Number(new URLSearchParams(window.location.search).get("loanReview")) || null);
  const [page, setPage] = useState(1);
  const [revision, setRevision] = useState(0);
  const [group, setGroup] = useState("all");
  const [photo, setPhoto] = useState("");
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [result, setResult] = useState(null);
  const reload = () => setRevision(n => n + 1);
  const params = new URLSearchParams({ page, group, photo, q: search });
  if (selected) params.set("case", selected);
  const url = reviews + "?" + params;
  const current = result?.url === url && result.revision === revision ? result : null;
  const data = current?.data;
  const filtered = Boolean(query || photo || search);

  useEffect(() => {
    if (query.trim() === search) return;
    const timer = setTimeout(() => { setSearch(query.trim()); setPage(1); }, 300);
    return () => clearTimeout(timer);
  }, [query, search]);

  useEffect(() => {
    let active = true;
    api(url).then(next => {
      if (!active) return;
      if (!next.items.length && page > 1) setPage(Math.max(1, Math.ceil(next.total / next.page_size)));
      else setResult({ url, revision, data: next });
    }).catch(() => {
      if (active) setResult({ url, revision, error: true });
    });
    return () => { active = false; };
  }, [url, page, revision]);

  const clear = () => { setQuery(""); setSearch(""); setPhoto(""); setPage(1); };
  const changeGroup = key => { setGroup(key); setPage(1); };
  const turn = next => {
    setPage(next);
    document.getElementById("loan-review-title")?.scrollIntoView({block:"start"});
  };
  return <section className="prq loan-review">
    <header className="prq-line">
      <div className="prq-title">
        <span><Laptop size={24}/></span>
        <div><h2 id="loan-review-title">Asset loan reviews</h2>
          <p>Review proposed write-offs and recoveries. Decisions do not change payroll or final settlements.</p>
        </div>
      </div>
      <button type="button" disabled={!current} onClick={reload}><RefreshCw size={16}/>Refresh</button>
    </header>
    {selected ? <div className="prq-line">
      <strong>Case #{selected}</strong>
      <button type="button" onClick={() => setSelected(null)}><ChevronLeft size={16}/>Show all proposals</button>
    </div> : <>
      <div className="prq-tabs" role="group" aria-label="Proposal type">
        {groups.map(([key, label]) => <button key={key} type="button" aria-pressed={key === group}
          onClick={() => changeGroup(key)}>{label}<span>{data?.counts?.[key] ?? "–"}</span></button>)}
      </div>
      <div className="prq-filters">
        <label>Search proposals
          <span><Search size={17}/><input type="search" value={query} onChange={e => setQuery(e.target.value)}
            placeholder="Employee, loan, case or unit ID"/></span>
        </label>
        <label>Incident photo
          <select value={photo} onChange={e => { setPhoto(e.target.value); setPage(1); }}>
            <option value="">Any photo status</option>
            <option value="yes">Photo attached</option>
            <option value="no">No photo attached</option>
          </select>
        </label>
        <button type="button" disabled={!filtered} onClick={clear}>Clear filters</button>
      </div>
    </>}
    {!current ? <p role="status">Loading proposals…</p> : current.error ?
      <div role="alert" className="prq-line">Could not load loan reviews. Please try again.<button type="button" onClick={reload}>Retry</button></div>
      : !data.items.length ? <div className="prq-empty" role="status">
        {filtered || selected ? <Inbox/> : <ClipboardCheck/>}
        <h3>{selected ? "Case no longer in this queue" : filtered ? "No matching proposals" :
          group === "writeoff" ? "No write-offs awaiting review" : group === "recovery" ? "No recoveries awaiting review" : "No proposals awaiting review"}</h3>
        <p>{selected ? "This case may already have been reviewed." : filtered ? "Try another search or clear the photo filter." :
          group === "writeoff" ? "Lost or stolen devices appear here when IT proposes retirement." :
          group === "recovery" ? "Recovery proposals for damage, faults or disputes will appear here." :
          "Cases appear here when IT or Inventory submits an assessment for Finance."}</p>
        {filtered ? <button type="button" onClick={clear}>Show unfiltered results</button> :
          group !== "all" && <button type="button" onClick={() => changeGroup("all")}>View all proposals<ChevronRight size={16}/></button>}
      </div> : <>
        <div className="prq-line"><strong>{data.total} {data.total === 1 ? "proposal" : "proposals"}</strong>
          <small>Oldest cases first</small></div>
        {data.items.map(item => <CaseCard key={item.id+"-"+item.version} item={item} finance reload={reload} highlighted={!!selected}/>)}
        {(page > 1 || data.has_more) && <nav className="prq-line" aria-label="Loan review pages">
          <button type="button" disabled={page === 1} onClick={() => turn(page - 1)}><ChevronLeft size={16}/>Previous</button>
          Page {page} of {Math.ceil(data.total / data.page_size)}
          <button type="button" disabled={!data.has_more} onClick={() => turn(page + 1)}>Next<ChevronRight size={16}/></button>
        </nav>}
      </>}
  </section>;
}
