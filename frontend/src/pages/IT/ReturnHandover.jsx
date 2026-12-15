import { useEffect, useRef, useState } from "react";
import {
  awaitReplacementStockAPI, completeReturnRequestAPI,
  getITApiErrorMessage, replacementCandidatesAPI,
} from "./Data";

export default function ReturnHandover({ row, onClose, onSaved }) {
  const dialog = useRef(null);
  const exchange = row.requestType === "replacement";
  const [query, setQuery] = useState("");
  const [results, setResults] = useState(null);
  const [revision, setRevision] = useState(0);
  const [selection, setSelection] = useState("");
  const [received, setReceived] = useState(false);
  const [issued, setIssued] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const selected = results?.units.find((unit) => String(unit.id) === selection);

  useEffect(() => {
    const el = dialog.current;
    el.showModal();
    return () => el.close();
  }, []);

  useEffect(() => {
    if (!exchange) return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const response = await replacementCandidatesAPI(row.id, query, controller.signal);
        if (!controller.signal.aborted) setResults(response);
      } catch (err) {
        if (!controller.signal.aborted) {
          setResults({ units: [], failed: true });
          setError(getITApiErrorMessage(err, "Could not load available devices."));
        }
      }
    }, 220);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [exchange, query, row.id, revision]);

  function refresh(value) {
    setResults(null);
    setSelection("");
    setIssued(false);
    setQuery(value);
    setRevision((v) => v + 1);
  }

  async function save(event, waiting = false) {
    event.preventDefault();
    if (busy) return;
    const values = new FormData(dialog.current.querySelector("form"));
    setBusy(true);
    setError("");
    try {
      if (waiting) {
        await awaitReplacementStockAPI(row.id);
      } else {
        await completeReturnRequestAPI(row.id, {
          condition_grade: values.get("grade"),
          return_destination: values.get("destination"),
          receipt_confirmed: received,
          replacement_unit_id: selected?.id,
          handover_confirmed: issued,
          remark: values.get("remark"),
        });
      }
      onSaved(waiting ? "Marked as awaiting stock." : exchange ? "Replacement assigned." : "Return completed.");
    } catch (err) {
      setError(getITApiErrorMessage(err, "Could not save the handover."));
      if (exchange && err.status === 409) refresh(query);
      setBusy(false);
    }
  }

  return (
    <dialog className="rr-handover" ref={dialog} aria-labelledby="rr-handover-title"
      onCancel={(e) => { e.preventDefault(); if (!busy) onClose(); }}>
      <form onSubmit={save}>
        <small>{row.requestCode}</small>
        <h2 id="rr-handover-title">{exchange ? "Exchange device" : "Receive asset"}</h2>
        <p><strong>{row.requesterName}</strong> · {row.requesterEmpId}</p>
        <p>{row.reason}</p>
        <fieldset disabled={busy}>
          {exchange && <>
            <label>Find a replacement
              <input type="search" placeholder="Asset ID, model or serial number" value={query}
                onChange={(e) => { setError(""); refresh(e.target.value); }} />
            </label>
            <label>Available devices
              <select required value={selection} onChange={(e) => { setSelection(e.target.value); setIssued(false); }}>
                <option value="">{!results ? "Searching…" : results.failed ? "Search failed" :
                  results.units.length ? "Select a device" : "No matching devices"}</option>
                {results?.units.map((device) => <option key={device.id} value={device.id}>{device.label}</option>)}
              </select>
            </label>
            {results?.more && <small>Showing 50 devices. Refine your search to see other matches.</small>}
            {results?.failed && <button type="button" onClick={() => refresh(query)}>Retry search</button>}
          </>}
          <div className="rr-review">
            <div><small>Returning</small>{row.originalLabel || row.assetName} {row.inventoryItemId ? " × " + row.quantity : ""}</div>
            {exchange && <div><small>Issuing</small>{selected?.label || "Select a replacement above"}</div>}
          </div>
          <label>Condition on receipt
            <select required name="grade" defaultValue="">
              <option value="">Select grade</option>
              {["A", "B", "C", "D", "Fail"].map((grade) => <option key={grade}>{grade}</option>)}
            </select>
          </label>
          <label>Route returned asset to
            <select required name="destination" defaultValue="">
              <option value="">Select destination</option>
              <option value="available">Available stock</option>
              {row.assetUnitId && <option value="repair">In repair</option>}
              {row.assetUnitId && <option value="not-working">Not working</option>}
              <option value="removed_from_it">Removed from IT</option>
            </select>
          </label>
          <label>Internal notes (optional)<textarea name="remark" rows={2} maxLength={400} /></label>
          <label className="rr-confirm"><input type="checkbox" required checked={received}
            onChange={(e) => setReceived(e.target.checked)} />I received the original asset.</label>
          {exchange && <label className="rr-confirm"><input type="checkbox" required disabled={!selected} checked={issued}
            onChange={(e) => setIssued(e.target.checked)} />I handed the selected replacement to {row.requesterName}.</label>}
        </fieldset>
        {error && <p role="alert">{error}</p>}
        <footer>
          <button type="button" onClick={onClose} disabled={busy}>Cancel</button>
          {exchange && row.status === "approved" && (
            <button type="button" onClick={(e) => save(e, true)} disabled={busy || received || issued}>Await stock</button>
          )}
          <button className="rr-save" type="submit" disabled={busy || !received || (exchange && (!selected || !issued))}>
            {busy ? "Saving…" : exchange ? "Complete exchange" : "Complete return"}
          </button>
        </footer>
      </form>
    </dialog>
  );
}
