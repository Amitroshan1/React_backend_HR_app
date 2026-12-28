import { useEffect, useRef, useState } from "react";
import { useBlocker, useNavigate } from "react-router-dom";
import { ArrowLeft, Boxes, CheckCircle2, ChevronLeft, ChevronRight, Clock3, LockKeyhole, Plus, Search, X } from "lucide-react";
import { toast } from "react-toastify";
import { fetchDayUsePoolUnitsAPI, fetchLoanPool, getITApiErrorMessage, saveLoanPool } from "./Data";
import { INVENTORY_SEARCH_PLACEHOLDER, matchesInventorySearch } from "./inventorySearch";
import "./LoanPoolPage.css";

const states = ["Available", "On loan", "Unavailable"];
const pageSize = 10;

function Pager({ page, change, more, children }) {
  return <div className="lp-row lp-pager">
    <span>{children}</span>
    <button aria-label="Previous page" disabled={page === 1} onClick={() => change(page - 1)}><ChevronLeft /></button>
    {page}
    <button aria-label="Next page" disabled={!more} onClick={() => change(page + 1)}><ChevronRight /></button>
  </div>;
}

function SearchBox({ label, value, change }) {
  return <label className="lp-search"><Search />
    <input type="search" aria-label={label} placeholder={label} value={value} onChange={e => change(e.target.value)} />
  </label>;
}

function AddDrawer({ pending, close, stage }) {
  const dialog = useRef(null);
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [result, setResult] = useState(null);
  const [selected, setSelected] = useState({});
  const [retry, setRetry] = useState(0);
  const term = query.trim();
  const count = Object.keys(selected).length;

  useEffect(() => {
    const node = dialog.current;
    node.showModal();
    node.querySelector("input").focus();
    return () => node.close();
  }, []);

  useEffect(() => {
    if (term.length < 2) return;
    let active = true;
    const timer = setTimeout(async () => {
      try {
        const data = await fetchDayUsePoolUnitsAPI({ q: term, page, candidates: 1 });
        if (active) setResult(data);
      } catch (err) {
        if (active) setResult({ error: getITApiErrorMessage(err) });
      }
    }, 300);
    return () => { active = false; clearTimeout(timer); };
  }, [term, page, retry]);

  function toggle(unit) {
    const next = { ...selected };
    if (next[unit.id]) delete next[unit.id];
    else next[unit.id] = unit;
    setSelected(next);
  }

  return <dialog className="lp-drawer" ref={dialog} onCancel={close} aria-label="Add assets">
    <div className="lp-row"><h2>Add assets</h2><button aria-label="Close" onClick={close}><X /></button></div>
    <p>Search available hardware outside the pool. Selections carry over between searches.</p>
    <SearchBox label="Brand, project, code, serial or IMEI" value={query} change={value => {
      if (term !== value.trim() || page !== 1) setResult(null);
      setQuery(value);
      setPage(1);
    }} />
    <div className="lp-results">
      {term.length < 2 ? <div className="lp-empty"><Search />Enter at least two characters to search.</div>
        : !result ? <p role="status">Searching…</p>
        : result.error ? <p role="alert">{result.error} <button onClick={() => { setResult(null); setRetry(retry + 1); }}>Retry</button></p>
        : <>
          {!result.units.length && <p>No eligible assets found.</p>}
          {result.units.map(unit => <label className="lp-choice" key={unit.id}>
            <input type="checkbox" disabled={!!pending[unit.id]} checked={!!(selected[unit.id] || pending[unit.id])} onChange={() => toggle(unit)} />
            <span><strong>{unit.brand || unit.assetName || "Device"}</strong>
              <small>{[unit.projectCode, unit.projectRefCode, unit.unitCode || "#" + unit.id, unit.imei1, pending[unit.id] && "Pending addition"].filter(Boolean).join(" · ")}</small>
            </span>
          </label>)}
          {(page > 1 || result.has_more) && <Pager page={page} more={result.has_more} change={n => { setResult(null); setPage(n); }}>Search results</Pager>}
        </>}
    </div>
    <div className="lp-row lp-bottom">
      <strong>{count} selected</strong><button onClick={close}>Cancel</button>
      <button className="lp-primary" disabled={!count} onClick={() => stage(selected)}>Add to pool</button>
    </div>
  </dialog>;
}

export default function LoanPoolPage({ inventory = false }) {
  const navigate = useNavigate();
  const [members, setMembers] = useState(null);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const [adds, setAdds] = useState({});
  const [removes, setRemoves] = useState([]);
  const [drawer, setDrawer] = useState(false);
  const [saving, setSaving] = useState(false);
  const [query, setQuery] = useState("");
  const [type, setType] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const added = Object.values(adds);
  const dirty = !!(added.length || removes.length);
  const blocker = useBlocker(dirty);

  useEffect(() => {
    if (blocker.state === "blocked") {
      if (!saving && window.confirm("Discard unsaved loan pool changes?")) blocker.proceed();
      else blocker.reset();
    }
  }, [blocker, saving]);

  useEffect(() => {
    if (!dirty) return;
    const warn = event => { event.preventDefault(); event.returnValue = true; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  useEffect(() => {
    let active = true;
    fetchLoanPool().then(data => { if (active) setMembers(data.units); })
      .catch(err => { if (active) setError(getITApiErrorMessage(err)); });
    return () => { active = false; };
  }, [revision]);

  function clearFilters() {
    setQuery(""); setType(""); setStatus(""); setPage(1);
  }
  function refresh() {
    setAdds({}); setRemoves([]); setMembers(null); setError("");
    clearFilters();
    setRevision(n => n + 1);
  }
  async function save() {
    setSaving(true);
    try {
      await saveLoanPool({ add: added.map(u => u.id), remove: removes });
      refresh();
      toast.success("Loan pool saved");
    } catch (err) {
      setError(getITApiErrorMessage(err));
    } finally { setSaving(false); }
  }
  function change(unit) {
    setError("");
    if (adds[unit.id]) {
      const next = { ...adds };
      delete next[unit.id];
      setAdds(next);
      if (type && !units.some(u => u.id !== unit.id && u.hwType === type)) setType("");
    } else {
      setRemoves(removes.includes(unit.id) ? removes.filter(id => id !== unit.id) : [...removes, unit.id]);
    }
  }

  const units = [...added.map(u => ({ ...u, state: "Available" })), ...(members || [])];
  const projected = units.filter(u => !removes.includes(u.id));
  const types = [...new Set(units.map(u => u.hwType).filter(Boolean))].sort();
  const rows = units.filter(u => (!type || type === u.hwType) && (!status || status === u.state)
    && (matchesInventorySearch(u, query) || ("#" + u.id).includes(query.trim())));
  const current = Math.min(page, Math.ceil(rows.length / pageSize) || 1);
  const start = (current - 1) * pageSize;
  const metrics = [
    ["Pool assets", projected.length, <Boxes />],
    ["Available", projected.filter(u => u.state === "Available").length, <CheckCircle2 />],
    ["On loan", projected.filter(u => u.state === "On loan").length, <Clock3 />],
  ];

  return <section className="lp-page">
    <button className="lp-back" onClick={() => navigate(inventory ? "/it/inventory/daily-checkout" : "/it/daily-checkout")}><ArrowLeft /> Loan assets</button>
    <div className="lp-row lp-heading">
      <div><h1>Manage loan pool</h1><p>Choose which devices can be issued on loan. Removing a device keeps it in inventory.</p></div>
      <button className="lp-primary" disabled={!members || saving} onClick={() => setDrawer(true)}><Plus /> Add assets</button>
    </div>
    {!members ? error ? <p role="alert">{error} <button onClick={refresh}>Retry</button></p> : <p role="status">Loading loan pool…</p> : <>
      <div className="lp-metrics">
        {metrics.map(([label, value, icon]) => <div key={label}>{icon}<span>{label}<strong>{value}</strong></span></div>)}
      </div>
      <div className="lp-panel">
        <div className="lp-row lp-filters">
          <SearchBox label={INVENTORY_SEARCH_PLACEHOLDER} value={query} change={v => { setQuery(v); setPage(1); }} />
          <select aria-label="Asset type" value={type} onChange={e => { setType(e.target.value); setPage(1); }}>
            <option value="">All types</option>{types.map(t => <option key={t}>{t}</option>)}
          </select>
          <select aria-label="Availability" value={status} onChange={e => { setStatus(e.target.value); setPage(1); }}>
            <option value="">All statuses</option>{states.map(t => <option key={t}>{t}</option>)}
          </select>
        </div>
        {!rows.length ? <div className="lp-empty"><Boxes />{units.length ? <>No matching devices<button onClick={clearFilters}>Clear filters</button></> : "Your pool is empty. Add assets to get started."}</div>
        : <div className="lp-scroll"><table aria-label="Loan pool assets">
          <thead><tr><th>Asset</th><th>Asset code</th><th>Serial number</th><th>Status</th><th>Action</th></tr></thead>
          <tbody>{rows.slice(start, start + pageSize).map(u => {
            const removing = removes.includes(u.id);
            const pending = adds[u.id] || removing;
            return <tr key={u.id} className={removing ? "lp-minus" : pending ? "lp-plus" : ""}>
              <td><strong>{u.assetName || "Device #" + u.id}</strong><small>{u.hwType}</small></td>
              <td>{u.unitCode || "#" + u.id}</td><td>{u.serialNumber || "—"}</td>
              <td><span className="lp-status" data-state={u.state}>{removing ? "To remove" : pending ? "To add" : u.state}</span></td>
              <td>{u.state === "Available" ? <button disabled={saving} onClick={() => change(u)}>{pending ? "Undo" : "Remove"}</button>
                : <span className="lp-lock" title="Only available assets can be removed"><LockKeyhole /> Locked</span>}</td>
            </tr>;
          })}</tbody>
        </table></div>}
        {!!rows.length && <Pager page={current} change={setPage} more={start + pageSize < rows.length}>{start + 1}–{Math.min(start + pageSize, rows.length)} of {rows.length} assets</Pager>}
      </div>
      {dirty && <div className="lp-row lp-save">
        {error && <span role="alert">{error}</span>}
        <strong aria-live="polite">{added.length} to add · {removes.length} to remove</strong>
        <button disabled={saving} onClick={refresh}>Discard</button>
        <button className="lp-primary" disabled={saving} onClick={save}>{saving ? "Saving…" : "Save changes"}</button>
      </div>}
      {drawer && <AddDrawer pending={adds} close={() => setDrawer(false)} stage={selection => {
        setError(""); setAdds({ ...selection, ...adds }); clearFilters(); setDrawer(false);
      }} />}
    </>}
  </section>;
}
