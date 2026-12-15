import React, {useEffect, useState} from "react";
import {getAccessToken} from "../../utils/authSession";
import {formatDateTimeDDMMYYYY as time} from "../../utils/dateFormat";
import "./LoanControls.css";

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

function CaseCard({item,staff,finance,reload,inventory}) {
  const [action,setAction]=useState("");
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const extension=item.kind==="extension";
  const loss=["lost","stolen"].includes(item.kind);
  const url=(finance?reviews:base+"/cases")+"/"+item.id;
  const actions=finance?{authorize:loss?"Authorize write-off":"Approve proposal",decline:"Return for investigation"}:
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
      setAction("");await reload();
    }catch(err){setError(err.message);}finally{setBusy(false);}
  }
  const download=(type,file)=>api(url+"/"+type,null,file).catch(err=>setError(err.message));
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
      {action==="authorize" && loss && <label><input required type="checkbox" name="accessories_confirmed" value="yes"/> I confirm that any accessories are accounted for and this unit will be retired.</label>}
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

export function LoanReviews(){
  const [selected,setSelected]=useState(()=>Number(new URLSearchParams(window.location.search).get("loanReview")) || null);
  const [page,setPage]=useState(1);
  const [revision,setRevision]=useState(0);
  const [data,setData]=useState(null);
  const [error,setError]=useState("");
  const reload=()=>setRevision(n=>n+1);
  useEffect(()=>{
    let active=true;
    setData(null);setError("");
    api(reviews+"?page="+page+(selected?"&case="+selected:"")).then(next=>{
      if(!active)return;
      if(!next.items.length && page>1)setPage(page-1);else setData(next);
    }).catch(err=>{if(active)setError(err.message);});
    return ()=>{active=false;};
  },[page,revision,selected]);
  return <section className="finx-panel lc">
    <h2>Asset loan reviews</h2>
    <p>Review the evidence and assessed amount. Decisions do not change payroll or settlement amounts.</p>
    {selected && <button onClick={()=>setSelected(null)}>Show all proposals</button>}
    <button onClick={reload}>Refresh</button>
    <button disabled={page===1} onClick={()=>setPage(page-1)}>Previous</button>
    Page {page} <button disabled={!data?.has_more} onClick={()=>setPage(page+1)}>Next</button>
    {error && <p role="alert">{error}</p>}
    {data && !data.items.length && <p>No outstanding proposals.</p>}
    {data?.items.map(item=><div key={item.id}><h3>{item.code} · {item.employee} · {item.emp_id}</h3>
      <CaseCard item={item} finance reload={reload}/></div>)}
  </section>;
}
