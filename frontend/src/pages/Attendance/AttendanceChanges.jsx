import { useManagerPage } from "../Manager/useManagerPage";
import { LoadMore } from "../Manager/ManagerLoadMore";
import { addManagerPageParams, managerPageResult } from "../Manager/api";
import { useCallback, useEffect, useRef, useState } from "react";
import { changeRequest, formatPunch } from "./attendanceChangeApi";
import "./AttendanceChanges.css";

const LEAVE_TYPES = ["Casual Leave", "Privilege Leave", "Half Day Leave"];
export function ChangeRequestForm({ source, onClose, onSubmitted }) {
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", dateStyle: "short" }).format(new Date());
  const [day, setDay] = useState(source.day || (today >= source.from && today <= source.to ? today : source.from));
  const dateInput = useRef(null);
  useEffect(() => { dateInput.current?.focus(); }, []);
  const options = source.kind === "wfh" ? LEAVE_TYPES : [
    "Cancel leave",
    ...LEAVE_TYPES,
    ...(source.status === "Approved" ? ["Keep leave"] : []),
  ];
  const [leaveType, setLeaveType] = useState(options.includes(source.leave_type) ? source.leave_type : options[0]);
  const [reason, setReason] = useState(source.reason || "");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await changeRequest(source.changeId ? "/mine/" + source.changeId : "/mine",
        source.changeId ? "PATCH" : "POST", {
          kind: source.kind, source_id: source.id, day, leave_type: leaveType, reason,
          revision: source.revision,
        });
      onSubmitted(result.request);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="attendance-change-form" onSubmit={submit}>
      <h3>{source.kind === "wfh" ? "Convert WFH to leave" : "Request a leave change"}</h3>
      <label>Date
        <input ref={dateInput} type="date" required min={source.from} max={source.to} value={day}
          readOnly={source.date_fixed}
          onChange={(event) => setDay(event.target.value)} />
      </label>
      <label>Requested outcome
        <select value={leaveType} onChange={(event) => setLeaveType(event.target.value)}>
          {options.map((option) => <option key={option}>{option}</option>)}
        </select>
      </label>
      <label>Reason
        <textarea value={reason} required minLength={20} maxLength={255}
          onChange={(event) => setReason(event.target.value)} />
      </label>
      {error && <p role="alert">{error}</p>}
      <div className="attendance-change-actions">
        <button type="submit" disabled={busy}>Send to assigned manager</button>
        <button type="button" disabled={busy} onClick={onClose}>Close</button>
      </div>
    </form>
  );
}

function PunchTimes({ times, setTimes }) {
  return (
    <>
      <label>Actual punch in (IST)
        <input type="datetime-local" required value={times.punch_in}
          onChange={(event) => setTimes({ ...times, punch_in: event.target.value })} />
      </label>
      <label>Actual punch out (IST)
        <input type="datetime-local" required value={times.punch_out}
          onChange={(event) => setTimes({ ...times, punch_out: event.target.value })} />
      </label>
    </>
  );
}

export function PunchCorrectionForm({ onSubmitted, onClose }) {
  const [day, setDay] = useState("");
  const [preview, setPreview] = useState(null);
  useEffect(() => {
    if (!day) return;
    let cancelled = false;
    changeRequest("/mine/punch-preview?" + new URLSearchParams({ day }))
      .then(result => { if (!cancelled) setPreview({ day, punch: result.punch }); })
      .catch(() => { if (!cancelled) setPreview({ day, error: true }); });
    return () => { cancelled = true; };
  }, [day]);
  const [times, setTimes] = useState({ punch_in: "", punch_out: "" });
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <form className="attendance-change-form" onSubmit={async (event) => {
      event.preventDefault();
      if (busy) return;
      setBusy(true);
      setError("");
      try {
        const result = await changeRequest("/mine/punch-correction", "POST", {
          ...times, day, reason,
        });
        await onSubmitted(result.request);
      } catch (failure) {
        setError(failure.message);
      } finally {
        setBusy(false);
      }
    }}>
      <label>Affected date
        <input type="date" required value={day}
          onChange={event => {
            setDay(event.target.value);
            setTimes({ punch_in: "", punch_out: "" });
          }} />
      </label>
      {day && <div className="acr-recorded" role="status">
        {preview?.day !== day ? "Checking recorded punches…" : preview.error ? "Recorded punches could not be loaded." : (
          <>Recorded punches (IST) <strong>{formatPunch(preview.punch.punch_in)} to {formatPunch(preview.punch.punch_out)}</strong></>
        )}
      </div>}
      <div className="acr-time-fields"><PunchTimes times={times} setTimes={setTimes} /></div>
      <label>Reason
        <textarea placeholder="Explain what happened in at least 20 characters." required minLength={20} maxLength={255} value={reason}
          onChange={(event) => setReason(event.target.value)} />
      </label>
      {error && <p role="alert">{error}</p>}
      <div className="attendance-change-actions">
        <button type="submit" disabled={busy}>{busy ? "Sending…" : "Send request"}</button>
        {onClose && <button type="button" disabled={busy} onClick={onClose}>Close</button>}
      </div>
    </form>
  );
}

function Decision({ item, decide, busy }) {
  const [action, setAction] = useState(item.requires_outcome ? "amend" : "approve");
  const [day, setDay] = useState(item.day);
  const [leaveType, setLeaveType] = useState(item.requires_outcome ? "" : item.leave_type);
  const [note, setNote] = useState("");
  const [times, setTimes] = useState(item.proposed_times || {});
  const options = item.kind === "wfh" ? LEAVE_TYPES : [
    ...LEAVE_TYPES, "Cancel leave", ...(item.original.status === "Approved" ? ["Keep leave"] : []),
  ];

  return (
    <form className="attendance-change-form" onSubmit={(event) => {
      event.preventDefault();
      if (!busy) decide(item, { action, day, note, leave_type: leaveType, revision: item.revision, ...times });
    }}>
      <label>Decision
        <select value={action} onChange={(event) => setAction(event.target.value)}>
          {!item.requires_outcome && <option value="approve">Approve as requested</option>}
          {item.can_amend && <option value="amend">Amend and approve</option>}
          <option value="return">Return for changes</option>
          <option value="reject">Reject</option>
        </select>
      </label>
      {action === "amend" && item.kind === "correction" && <PunchTimes times={times} setTimes={setTimes} />}
      {action === "amend" && item.kind !== "correction" && <>
        <label>Date
          <input type="date" value={day} min={item.original.start_date} max={item.original.end_date}
            required readOnly={item.date_fixed}
            onChange={(event) => setDay(event.target.value)} />
        </label>
        <label>Approved outcome
          <select required value={leaveType} onChange={(event) => setLeaveType(event.target.value)}>
            {item.requires_outcome && <option value="" disabled>Choose an outcome</option>}
            {options.map((option) => <option key={option}>{option}</option>)}
          </select>
        </label>
      </>}
      {action !== "approve" && <label>Decision reason
        <textarea value={note} maxLength={255} required onChange={(event) => setNote(event.target.value)} />
      </label>}
      <button type="submit" disabled={busy}>Submit decision</button>
    </form>
  );
}

export function AttendanceChanges({ manager = false, kind, source, onClose, onUpdated, updateSignal }) {
  const [employeeItems, setItems] = useState([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [employeeLoading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState(null);
  const [editing, setEditing] = useState(null);
  const [correcting, setCorrecting] = useState(false);

  const page = useManagerPage(updateSignal, async options => {
    const params = new URLSearchParams();
    addManagerPageParams(params, options);
    const result = await changeRequest(`/manager?${params}`);
    return managerPageResult(result, "requests", options);
  }, manager);
  const items = manager ? page.requests : employeeItems;
  const loading = manager ? page.loading : employeeLoading;

  const loadEmployee = useCallback(async () => {
    try {
      const result = await changeRequest("/mine");
      setItems(result.requests);
      setError("");
    } catch (failure) {
      setError(failure.message);
    } finally {
      setLoading(false);
    }
  }, []);

  const load = manager ? page.reload : loadEmployee;

  useEffect(() => { if (!manager) void loadEmployee(); }, [loadEmployee, manager, updateSignal]);
  useEffect(() => {
    if (manager) return;
    const refresh = () => { void loadEmployee(); };
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, [loadEmployee, manager]);

  async function act(item, data) {
    setBusyId(item.id);
    setError("");
    try {
      const result = manager
        ? await changeRequest("/manager/" + item.id, "POST", data)
        : await changeRequest("/mine/" + item.id + "/withdraw", "POST");
      setNotice(result.request ? "Decision saved · " + result.request.status : "Request withdrawn.");
      await load();
      onUpdated?.();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusyId(null);
    }
  }

  async function submitted(item) {
    setEditing(null);
    setCorrecting(false);
    onClose?.();
    setNotice(item.approver ? "Sent to " + item.approver + "." : "Saved. HR has been asked to resolve the manager assignment.");
    await load();
    onUpdated?.();
  }

  const visible = items.filter((item) => (
    !kind || item.kind === kind || (kind === "leave" && item.kind === "wfh")
  ));

  return (
    <section className="attendance-change-panel" aria-label="Attendance changes">
      <h2>{manager ? "Attendance change approvals" : "Attendance change requests"}</h2>
      {kind === "correction" && !correcting && <button type="button" onClick={() => setCorrecting(true)}>
        Request punch correction
      </button>}
      {correcting && <PunchCorrectionForm onClose={() => setCorrecting(false)} onSubmitted={submitted} />}
      {notice && <p role="status">{notice}</p>}
      {error && <p role="alert">{error} <button type="button" onClick={() => load()}>Refresh</button></p>}
      {(source || editing) && <ChangeRequestForm key={(source || editing).id} source={source || editing}
        onClose={() => { setEditing(null); onClose?.(); }} onSubmitted={submitted} />}
      {loading ? <p>Loading requests…</p> : !visible.length && !error && <p>No attendance change requests.</p>}
      {visible.map((item) => (
        <article className="attendance-change-card" key={item.id}>
          <h3>{manager ? item.employee + " · " : ""}{item.day} · {{ wfh: "Convert WFH to leave", leave: "Leave change", correction: "Punch correction" }[item.kind]}</h3>
          <p><strong>{item.status}</strong> · {item.leave_type}
            {item.approver && " · Assigned to " + item.approver}</p>
          <p>{item.reason}</p>
          {item.support_query_id && <p>HR query #{item.support_query_id}{item.support_status && " · " + item.support_status}</p>}
          {item.proposed_times && <p>
            Requested times (IST) {formatPunch(item.proposed_times.punch_in)} to {formatPunch(item.proposed_times.punch_out)}.
          </p>}
          {manager && <p>
            {item.kind !== "correction" && (
              <>Original {item.original.leave_type || "WFH"} ({item.original.status}), {item.original.start_date} to {item.original.end_date}.{" "}</>
            )}
            Punch in {formatPunch(item.punch_in)}. Punch out {formatPunch(item.punch_out)}.
            {item.work_hours && " Recorded time " + item.work_hours + "."}
          </p>}
          {item.history.map((entry, index) => (
            <p key={index}>{entry.name} · {entry.status} · {entry.leave_type}{entry.note && " · " + entry.note}</p>
          ))}
          {manager && item.can_act && <Decision key={item.revision} item={item} decide={act} busy={busyId !== null} />}
          {!manager && item.status === "Pending" && <div className="attendance-change-actions">
            {item.kind !== "correction" && <button type="button" disabled={busyId !== null} onClick={() => setEditing({
              ...item, id: item.source_id, changeId: item.id, from: item.original.start_date,
              to: item.original.end_date, status: item.original.status,
            })}>Amend</button>}
            {item.can_withdraw && <button type="button" disabled={busyId !== null}
              onClick={() => act(item)}>Withdraw</button>}
          </div>}
        </article>
      ))}
      {manager && <LoadMore page={page} />}
    </section>
  );
}

