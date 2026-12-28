import { useEffect, useRef, useState } from "react";
import {
  awaitReplacementStockAPI, completeReturnRequestAPI,
  getITApiErrorMessage, rejectReturnRequestAPI, replacementCandidatesAPI,
} from "./Data";
import { INVENTORY_SEARCH_PLACEHOLDER } from "./inventorySearch";
import { getAssetCodeField, unitProjectName, usesLegacyMakeAsProject } from "./inventoryCategories";

const PER_PAGE = 10;

const isStale = (err) => err?.data?.code === "stale_assignment";

const deviceTitle = (device) => {
  const parts = [device.brand, device.assetName].map((v) => String(v || "").trim()).filter(Boolean);
  return [...new Set(parts)].join(" · ") || device.label;
};

const deviceDetails = (device) => {
  const project = unitProjectName(device);
  const legacyProject = !device.projectCode && usesLegacyMakeAsProject(device.hwType);
  const code = device.model || device.unitCode;
  const unitId = device.unitCode && device.unitCode !== code && device.unitCode !== device.serialNumber
    ? device.unitCode : "";
  return [
    [getAssetCodeField(device.hwType).label, code],
    ["Unit ID", unitId],
    ["Serial", device.serialNumber],
    ["Model", legacyProject ? "" : device.make],
    ["Project name", project],
    ["Project code", device.projectRefCode],
    ["IMEI", [device.imei1, device.imei2].filter(Boolean).join(" / ")],
    ["Asset tag", device.assetTag],
    ["Device type", device.deviceType],
    ["Location", device.location],
  ].filter(([, value]) => String(value || "").trim());
};

export default function ReturnHandover({ row, onClose, onSaved }) {
  const dialog = useRef(null);
  const exchange = row.requestType === "replacement";
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [results, setResults] = useState(null);
  const [revision, setRevision] = useState(0);
  const [selected, setSelected] = useState(null);
  const [received, setReceived] = useState(false);
  const [issued, setIssued] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [searchError, setSearchError] = useState("");
  const [stale, setStale] = useState("");

  useEffect(() => {
    const el = dialog.current;
    el.showModal();
    el.querySelector("input[type=search]")?.focus();
    return () => el.close();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const response = await replacementCandidatesAPI(row.id, query.trim(), controller.signal,
          { page, perPage: PER_PAGE });
        if (controller.signal.aborted) return;
        setResults({ units: response.units || [], pagination: response.pagination });
        setSearchError("");
        setStale("");
      } catch (err) {
        if (controller.signal.aborted) return;
        const message = getITApiErrorMessage(err, "Could not load available devices.");
        setResults({ units: [], failed: true });
        if (isStale(err)) {
          setStale(message);
          setSearchError("");
        } else if (exchange) {
          setSearchError(message);
        }
      }
    }, exchange && query ? 250 : 0);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [exchange, query, page, row.id, revision]);

  function reload(nextQuery = query, nextPage = 1) {
    setResults(null);
    setSearchError("");
    setQuery(nextQuery);
    setPage(nextPage);
    setRevision((v) => v + 1);
  }

  function choose(device) {
    if (selected?.id === device.id) return;
    setSelected(device);
    setIssued(false);
    setError("");
  }

  async function run(action, message) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await action();
      onSaved(message);
    } catch (err) {
      const text = getITApiErrorMessage(err, "Could not save the handover.");
      if (isStale(err)) {
        setStale(text);
      } else {
        setError(text);
        if (exchange && err.status === 409) {
          setSelected(null);
          setIssued(false);
          reload(query, page);
        }
      }
      setBusy(false);
    }
  }

  function save(event) {
    event.preventDefault();
    if (stale || !received || (exchange && (!selected || !issued))) return;
    const values = new FormData(event.currentTarget);
    run(() => completeReturnRequestAPI(row.id, {
      condition_grade: values.get("grade"),
      return_destination: values.get("destination"),
      receipt_confirmed: received,
      replacement_unit_id: selected?.id,
      handover_confirmed: issued,
      remark: values.get("remark"),
    }), exchange ? "Replacement assigned." : "Return completed.");
  }

  const pagination = results?.pagination;
  const total = pagination?.total ?? results?.units.length ?? 0;
  const currentPage = pagination?.page ?? page;
  const pages = pagination?.pages ?? 1;

  return (
    <dialog className={`rr-handover${exchange ? " rr-handover--wide" : ""}`} ref={dialog}
      aria-labelledby="rr-handover-title"
      onCancel={(e) => { e.preventDefault(); if (!busy) onClose(); }}>
      <form onSubmit={save}>
        <header className="rr-handover-head">
          <div>
            <small>{row.requestCode}</small>
            <h2 id="rr-handover-title">{exchange ? "Exchange device" : "Receive asset"}</h2>
            <p><strong>{row.requesterName}</strong> · {row.requesterEmpId}</p>
          </div>
          <button type="button" className="rr-handover-close" onClick={onClose} disabled={busy} aria-label="Close">×</button>
        </header>

        <div className="rr-handover-body">
          <p className="rr-handover-reason">{row.reason}</p>
          {stale ? (
            <div className="rr-handover-alert" role="alert">
              <strong>Assignment no longer active</strong>
              <span>{stale}</span>
            </div>
          ) : (
            <fieldset disabled={busy}>
              {exchange && (
                <section className="rr-picker" aria-label="Find a replacement">
                  <label>Find a replacement
                    <input type="search" placeholder={INVENTORY_SEARCH_PLACEHOLDER} value={query}
                      onChange={(e) => reload(e.target.value)}
                      onKeyDown={(e) => { if (e.key === "Enter") e.preventDefault(); }} />
                  </label>
                  {searchError ? (
                    <div className="rr-handover-alert" role="alert">
                      <span>{searchError}</span>
                      <button type="button" onClick={() => reload(query, page)}>Retry search</button>
                    </div>
                  ) : !results ? (
                    <div className="rr-picker-state" role="status">Searching available devices…</div>
                  ) : results.units.length === 0 ? (
                    <div className="rr-picker-state" role="status">
                      {query.trim()
                        ? "No available devices match this search."
                        : "No compatible devices are available in stock."}
                    </div>
                  ) : (
                    <>
                      <small className="rr-picker-count" role="status">
                        {total} available {total === 1 ? "device" : "devices"}
                      </small>
                      <div className="rr-picker-list" role="radiogroup" aria-label="Available devices">
                        {results.units.map((device) => {
                          const active = selected?.id === device.id;
                          return (
                            <label key={device.id} className={`rr-device${active ? " is-selected" : ""}`}>
                              <input type="radio" name="replacement" value={device.id} checked={active}
                                onChange={() => choose(device)} />
                              <span className="rr-device-body">
                                <strong>{deviceTitle(device)}</strong>
                                <span className="rr-device-meta">
                                  {deviceDetails(device).map(([label, value]) => (
                                    <span key={label}><em>{label}</em> {value}</span>
                                  ))}
                                </span>
                              </span>
                            </label>
                          );
                        })}
                      </div>
                      {pages > 1 && (
                        <div className="rr-picker-pager">
                          <button type="button" disabled={currentPage <= 1}
                            onClick={() => reload(query, currentPage - 1)}>Previous</button>
                          <span>Page {currentPage} of {pages}</span>
                          <button type="button" disabled={currentPage >= pages}
                            onClick={() => reload(query, currentPage + 1)}>Next</button>
                        </div>
                      )}
                    </>
                  )}
                </section>
              )}
              <div className="rr-review">
                <div><small>Returning</small>{row.originalLabel || row.assetName} {row.inventoryItemId ? " × " + row.quantity : ""}</div>
                {exchange && <div><small>Issuing</small>{selected?.label || "Select a replacement above"}</div>}
              </div>
              <div className="rr-handover-pair">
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
              </div>
              <label>Internal notes (optional)<textarea name="remark" rows={2} maxLength={400} /></label>
            </fieldset>
          )}
        </div>

        <footer>
          {error && <p className="rr-handover-alert" role="alert">{error}</p>}
          {!stale && (
            <div className="rr-handover-confirms">
              <label className="rr-confirm"><input type="checkbox" required disabled={busy} checked={received}
                onChange={(e) => setReceived(e.target.checked)} />I received the original asset.</label>
              {exchange && <label className="rr-confirm"><input type="checkbox" required disabled={busy || !selected} checked={issued}
                onChange={(e) => setIssued(e.target.checked)} />I handed the selected replacement to {row.requesterName}.</label>}
            </div>
          )}
          <button type="button" onClick={onClose} disabled={busy}>Cancel</button>
          {stale ? (
            <button type="button" className="rr-save" disabled={busy}
              onClick={() => run(() => rejectReturnRequestAPI(row.id,
                "Closed because the asset is no longer assigned to the employee."), "Request closed.")}>
              {busy ? "Closing…" : "Close request"}
            </button>
          ) : (
            <>
              {exchange && row.status === "approved" && (
                <button type="button" disabled={busy || received || issued}
                  onClick={() => run(() => awaitReplacementStockAPI(row.id), "Marked as awaiting stock.")}>
                  Await stock
                </button>
              )}
              <button className="rr-save" type="submit" disabled={busy || !received || (exchange && (!selected || !issued))}>
                {busy ? "Saving…" : exchange ? "Complete exchange" : "Complete return"}
              </button>
            </>
          )}
        </footer>
      </form>
    </dialog>
  );
}
