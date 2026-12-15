import React, { useEffect, useState } from "react";
import { toast } from "react-toastify";
import { completeDayUseReturnAPI, fetchDayUsePoolUnitsAPI, loanMeta, setDayUsePoolAPI,
  toastITApiFailure, uploadDayUseSignatureAPI } from "./Data";
import "./LoanControls.css";

export function OfficerSignature() {
  const [ready,setReady] = useState(null);
  const [busy,setBusy] = useState(false);
  useEffect(() => {
    loanMeta().then(data => setReady(!data.needs_signature)).catch(toastITApiFailure);
  }, []);
  async function upload(event) {
    const file = event.target.files[0];
    if (!file) return;
    event.target.value = "";
    setBusy(true);
    try {
      await uploadDayUseSignatureAPI(file);
      setReady(true);
      toast.success("Signature saved");
    } catch (err) { toastITApiFailure(err); }
    finally { setBusy(false); }
  }
  return <label className="loan-sign">
    {busy ? "Uploading…" : ready ? "Replace my signature" : "Upload my signature to issue or receive devices"}
    <input type="file" disabled={busy} accept="image/png,image/jpeg" onChange={upload}/>
  </label>;
}

export function LoanPool() {
  const [open,setOpen] = useState(false);
  const [q,setQuery] = useState("");
  const [page,setPage] = useState(1);
  const [data,setData] = useState(null);
  const [busy,setBusy] = useState(false);
  const [refresh,setRefresh] = useState(0);
  useEffect(() => {
    if (!open) return;
    let active = true;
    setData(null);
    const timer = setTimeout(() => fetchDayUsePoolUnitsAPI({q,page}).then(result => {
      if (active) setData(result);
    }).catch(err => { if (active) { toastITApiFailure(err); setData({error:true,units:[]}); } }), 200);
    return () => { active=false; clearTimeout(timer); };
  }, [q,page,open,refresh]);
  async function toggle(unit) {
    setBusy(true);
    try {
      await setDayUsePoolAPI(unit.id,!unit.isDailyPool);
      setRefresh(n=>n+1);
    } catch (err) { toastITApiFailure(err); }
    finally { setBusy(false); }
  }
  return <details className="loan-pool" onToggle={e=>setOpen(e.currentTarget.open)}>
    <summary>Manage loan pool</summary>
    <p>Only available devices enabled here can be issued on loan.</p>
    <input type="search" placeholder="Name, type, asset code or serial" aria-label="Find devices" value={q}
      onChange={e=>{setQuery(e.target.value);setPage(1);}} />
    {!data ? <p>Loading…</p> : data.error ? <button onClick={()=>setRefresh(n=>n+1)}>Retry</button> :
      !data.units.length && <p>No available devices found.</p>}
    {data?.units.map(unit=><label key={unit.id}>
      <input type="checkbox" checked={unit.isDailyPool} disabled={busy} onChange={()=>toggle(unit)} />
      {unit.assetName} · {unit.hwType} · {unit.unitCode || unit.serialNumber || "#"+unit.id}
    </label>)}
    <button disabled={page===1 || busy} onClick={()=>setPage(page-1)}>Previous</button> Page {page} <button disabled={!data?.has_more || busy} onClick={()=>setPage(page+1)}>Next</button>
  </details>;
}

export function ReturnInspection({row, reload}) {
  const [open,setOpen] = useState(false);
  const [busy,setBusy] = useState(false);
  const details = row.assignment?.fulfillment || {};
  const devices = details.devices?.length ? details.devices : [row.assignment].filter(Boolean);
  const outstanding = devices.filter(unit=>!details.inspections?.[unit.asset_unit_id]);
  async function receive(event) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const inspections = {};
    for (const unit of outstanding) {
      const condition = values.get(String(unit.asset_unit_id));
      if (condition) inspections[unit.asset_unit_id] = condition;
    }
    if (!Object.keys(inspections).length) return toast.error("Select at least one received device.");
    setBusy(true);
    try {
      const result = await completeDayUseReturnAPI(row.id, { inspections, remarks:values.get("remarks"),
        accessoriesReceived:values.has("accessories") });
      toast.success(result.message);
      setOpen(false);
      await reload();
    } catch (err) { toastITApiFailure(err); }
    finally { setBusy(false); }
  }
  return <>
    <button type="button" className="da-btn da-btn--primary" onClick={()=>setOpen(true)}>
      {row.status === "return_requested" ? "Receive" : "Walk-up return"}
    </button>
    {open && <dialog className="loan-receive" ref={node=>{if(node && !node.open)node.showModal();}}
        onCancel={e=>{if(busy)e.preventDefault();else setOpen(false);}}>
      <form onSubmit={receive}>
        <h3>Inspect return · {row.request_code}</h3>
        <p>{row.requester_name} · {row.requester_emp_id}</p>
        {outstanding.map(unit=><label key={unit.asset_unit_id}>{unit.asset_name} · {unit.unit_code || unit.serial}
          <select name={unit.asset_unit_id} defaultValue="">
            <option value="">Still with borrower</option>
            <option value="ok">Received in good condition</option>
            <option value="damaged">Damaged — send for repair</option>
            <option value="not_working">Not working</option>
          </select>
        </label>)}
        {!!details.accessories?.length && <label><input type="checkbox" name="accessories" /> All accessories received · {details.accessories.map(a=>a.description+" × "+a.quantity).join(", ")}</label>}
        <label>Inspection notes<textarea required name="remarks" maxLength={500}/></label>
        <p>Confirm only devices physically received. Your signature will be recorded.</p>
        <button type="button" disabled={busy} onClick={()=>setOpen(false)}>Cancel</button>
        <button type="submit" disabled={busy}>Confirm receipt</button>
      </form>
    </dialog>}
  </>;
}
