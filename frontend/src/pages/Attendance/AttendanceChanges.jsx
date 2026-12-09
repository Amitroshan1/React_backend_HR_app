import { useManagerPage } from "../Manager/useManagerPage";
import { LoadMore } from "../Manager/ManagerLoadMore";
import { addManagerPageParams, managerPageResult } from "../Manager/api";
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { formatDateDDMMYYYY } from "../../utils/dateFormat";
import { changeRequest, formatPunch, SESSION_API_UPDATE_REQUIRED } from "./attendanceChangeApi";
import "./AttendanceChanges.css";

const LEAVE_TYPES = ["Casual Leave", "Privilege Leave", "Half Day Leave"];

function statusTone(status) {
  const key = String(status || "").toLowerCase();
  if (key === "approved" || key === "needs hr") return "ok";
  if (key === "rejected" || key === "returned" || key === "outdated") return "bad";
  if (key === "withdrawn") return "muted";
  if (key === "l1 approved") return "info";
  return "wait";
}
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
      {error && <p className="attendance-change-alert attendance-change-alert--error" role="alert">{error}</p>}
      <div className="attendance-change-actions">
        <button className="attendance-change-btn attendance-change-btn--primary" type="submit" disabled={busy}>Send request</button>
        <button className="attendance-change-btn attendance-change-btn--ghost" type="button" disabled={busy} onClick={onClose}>Close</button>
      </div>
    </form>
  );
}

export function ChangeRequestDialog({ source, onClose, onSubmitted }) {
  const leave = source.kind !== "wfh";
  const from = String(source.from || "").slice(0, 10);
  const to = String(source.to || "").slice(0, 10);
  const [start, setStart] = useState(from);
  const [end, setEnd] = useState(to);
  const [leaveType, setLeaveType] = useState("Casual Leave");
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const choices = start === end ? LEAVE_TYPES : LEAVE_TYPES.filter((option) => option !== "Half Day Leave");

  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await changeRequest("/mine", "POST", {
        kind: source.kind, source_id: source.id, day: start, end_day: end,
        leave_type: leave ? "Cancel leave" : (choices.includes(leaveType) ? leaveType : choices[0]),
        reason,
      });
      onSubmitted(result.request);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return createPortal(
    <div className="attendance-change-modal" role="presentation" onMouseDown={(event) => {
      if (event.target === event.currentTarget && !busy) onClose();
    }}>
      <form className="attendance-change-form" role="dialog" aria-modal="true" aria-labelledby="change-request-title" onSubmit={submit}>
        <h3 id="change-request-title">{leave ? "Cancel leave" : "Convert work from home to leave"}</h3>
        <label>Starting date
          <input type="date" required min={from} max={end} value={start}
            onChange={(event) => setStart(event.target.value)} />
        </label>
        <label>Up to date
          <input type="date" required min={start} max={to} value={end}
            onChange={(event) => setEnd(event.target.value)} />
        </label>
        {leave ? (
          <p className="attendance-change-outcome">Requested outcome: Cancel leave</p>
        ) : (
          <label>Leave type
            <select value={choices.includes(leaveType) ? leaveType : choices[0]} onChange={(event) => setLeaveType(event.target.value)}>
              {choices.map((option) => <option key={option}>{option}</option>)}
            </select>
          </label>
        )}
        <label>Reason
          <textarea required minLength={20} maxLength={255} value={reason}
            placeholder="Explain the change in at least 20 characters."
            onChange={(event) => setReason(event.target.value)} />
        </label>
        {error && <p className="attendance-change-alert attendance-change-alert--error" role="alert">{error}</p>}
        <div className="attendance-change-actions">
          <button className="attendance-change-btn attendance-change-btn--primary" type="submit" disabled={busy}>
            {busy ? "Sending…" : "Submit request"}
          </button>
          <button className="attendance-change-btn attendance-change-btn--ghost" type="button" disabled={busy} onClick={onClose}>Close</button>
        </div>
      </form>
    </div>,
    document.body,
  );
}

function correctionRows(punch, proposed) {
  const recorded = punch?.sessions || [];
  const rows = proposed?.sessions || (recorded.length ? recorded : [{ id: null, ...punch }]);
  return rows.map((row, index) => {
    const punchOut = index === rows.length - 1 ? proposed?.punch_out || row.punch_out : row.punch_out;
    return {
      ...row,
      punch_in: index === 0 ? proposed?.punch_in || row.punch_in : row.punch_in,
      punch_out: punchOut,
      punchOutDate: punchOut?.slice(0, 10),
    };
  });
}

const timePart = value => value?.split("T")[1]?.slice(0, 12) || "";
const epoch = value => Date.parse(value + "+05:30");

function sessionProblem(sessions) {
  for (const [index, row] of sessions.entries()) {
    if (row.punch_in && row.punch_out && epoch(row.punch_out) <= epoch(row.punch_in)) {
      return `Session ${index + 1} punch-out must be after punch-in.`;
    }
    if (index && row.punch_in && sessions[index - 1].punch_out &&
        epoch(row.punch_in) <= epoch(sessions[index - 1].punch_out)) {
      return `Session ${index + 1} must start after session ${index} ends.`;
    }
    if ([row.punch_in, row.punch_out].some(value => value && epoch(value) > Date.now())) {
      return `Session ${index + 1} cannot include a future punch time.`;
    }
  }
  return "";
}

function PunchTimes({ sessions, setSessions, day }) {
  const update = (index, fields) => setSessions(sessions.map((row, i) => i === index ? { ...row, ...fields } : row));
  const duration = (row) => Math.max(0, Math.floor((epoch(row.punch_out) - epoch(row.punch_in)) / 1000)) || 0;
  const hours = seconds => `${Math.floor(seconds / 3600)}h ${String(Math.floor(seconds % 3600 / 60)).padStart(2, "0")}m`;
  return (
    <div className="acr-session-editor">
      {sessions.map((row, index) => {
        const outDate = row.punchOutDate || day;
        const overnight = outDate !== day;
        return (
          <fieldset className="acr-session" key={row.id ?? "missing"}>
            <legend>Session {index + 1}</legend>
            <div className="acr-time-fields">
              <label>Punch in (IST)
                <input type="time" step="any" required value={timePart(row.punch_in)}
                  min={index ? timePart(sessions[index - 1].punch_out) || undefined : undefined}
                  onChange={event => update(index, { punch_in: event.target.value ? `${day}T${event.target.value}` : "" })} />
              </label>
              <label>Punch out (IST){overnight && ` · ${formatDateDDMMYYYY(outDate)}`}
                <input type="time" step="any" required value={timePart(row.punch_out)}
                  min={overnight ? undefined : timePart(row.punch_in) || undefined}
                  onChange={event => update(index, { punch_out: event.target.value ? `${outDate}T${event.target.value}` : "" })} />
              </label>
            </div>
            <small>Working time {hours(duration(row))}</small>
          </fieldset>
        );
      })}
      <strong>Total working time {hours(sessions.reduce((total, row) => total + duration(row), 0))}</strong>
      {sessionProblem(sessions) && <p className="attendance-change-alert--error" role="alert">{sessionProblem(sessions)}</p>}
    </div>
  );
}

const sessionPayload = sessions => sessions.map(({ id, punch_in, punch_out }) => ({ id, punch_in, punch_out }));

export function PunchSessionSummary({ punch }) {
  if (!punch?.sessions?.length) return <p>{formatPunch(punch?.punch_in)} to {formatPunch(punch?.punch_out)}</p>;
  return <>
    <ol className="acr-session-summary">{punch.sessions.map((row, index) => (
      <li key={row.id ?? index}>{formatPunch(row.punch_in)} to {formatPunch(row.punch_out)}</li>
    ))}</ol>
    {punch.work_hours && <p>Total working time {punch.work_hours}</p>}
  </>;
}

function PunchCorrectionSummary({ item }) {
  const requested = item.proposed_times;
  const formatTime = (value) => {
    if (!value) return "Missing";
    const formatted = formatPunch(value);
    return value.slice(0, 10) === item.day ? formatted.slice(11) : formatted;
  };
  const showSessions = requested.sessions?.length > 1 || item.sessions?.length > 1;

  return (
    <div className="attendance-change-punch-summary">
      <p className="attendance-change-meta">
        <span><strong>Recorded</strong> {formatTime(item.punch_in)} to {formatTime(item.punch_out)}
          {item.work_hours && <small> ({item.work_hours})</small>}</span>
        <span><strong>Requested</strong> {formatTime(requested.punch_in)} to {formatTime(requested.punch_out)}
          {requested.work_hours && <small> ({requested.work_hours})</small>} IST</span>
      </p>
      {showSessions && (
        <details>
          <summary>Session details</summary>
          <div className="attendance-change-punch-details">
            <div><strong>Recorded sessions (IST)</strong><PunchSessionSummary punch={item} /></div>
            <div><strong>Requested sessions (IST)</strong><PunchSessionSummary punch={requested} /></div>
          </div>
        </details>
      )}
    </div>
  );
}

export function PunchCorrectionForm({ onSubmitted, onClose, workspace = false }) {
  const [day, setDay] = useState("");
  const [preview, setPreview] = useState(null);
  useEffect(() => {
    if (!day) return;
    let cancelled = false;
    changeRequest("/mine/punch-preview?" + new URLSearchParams({ day }))
      .then(result => {
        if (cancelled) return;
        if (!Array.isArray(result.punch?.sessions)) {
          setPreview({ day, error: SESSION_API_UPDATE_REQUIRED });
          return;
        }
        setPreview({ day, punch: result.punch });
        setSessions(correctionRows(result.punch));
      })
      .catch(() => {
        if (!cancelled) setPreview({ day, error: "Recorded punches could not be loaded. Reload the page and try again." });
      });
    return () => { cancelled = true; };
  }, [day]);
  const [sessions, setSessions] = useState([]);
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <form className={`attendance-change-form${workspace ? " acr-correction-form" : ""}`} onSubmit={async (event) => {
      event.preventDefault();
      if (busy || !sessions.length || sessionProblem(sessions)) return;
      setBusy(true);
      setError("");
      try {
        const result = await changeRequest("/mine/punch-correction", "POST", {
          sessions: sessionPayload(sessions), day, reason,
        });
        await onSubmitted(result.request);
      } catch (failure) {
        setError(failure.message);
      } finally {
        setBusy(false);
      }
    }}>
      <label className="acr-date">Affected date
        <input type="date" required value={day}
          onChange={event => {
            setDay(event.target.value);
            setSessions([]);
            setError("");
          }} />
      </label>
      {(workspace || day) && <div className="acr-recorded" role="status">
        <strong>Recorded punches <small>IST</small></strong>
        {!day ? <p>Select a date to see the times already on record.</p>
          : preview?.day !== day ? <p>Checking recorded punches…</p>
          : preview.error ? <p role="alert">{preview.error}</p>
          : <dl>
            <div><dt>Punch in</dt><dd>{preview.punch?.punch_in ? formatPunch(preview.punch.punch_in) : "Missing"}</dd></div>
            <div><dt>Punch out</dt><dd>{preview.punch?.punch_out ? formatPunch(preview.punch.punch_out) : "Missing"}</dd></div>
          </dl>}
      </div>}
      {sessions.length > 0 && <div className="acr-session-fields">
        <PunchTimes sessions={sessions} setSessions={setSessions} day={day} />
      </div>}
      <label className="acr-reason">Reason
        <textarea placeholder="Explain what happened" required minLength={20} maxLength={255} value={reason}
          onChange={(event) => setReason(event.target.value)} />
        <span className="acr-reason-help">At least 20 characters <span aria-hidden="true">{reason.length}/255</span></span>
      </label>
      {error && <p className="attendance-change-alert attendance-change-alert--error" role="alert">{error}</p>}
      <div className="attendance-change-actions">
        <button className="attendance-change-btn attendance-change-btn--primary" type="submit" disabled={busy || !sessions.length || Boolean(sessionProblem(sessions))}>{busy ? "Sending…" : "Send request"}</button>
        {onClose && <button className="attendance-change-btn attendance-change-btn--ghost" type="button" disabled={busy} onClick={onClose}>Close</button>}
      </div>
    </form>
  );
}

function Decision({ item, decide, busy }) {
  const [action, setAction] = useState(item.requires_outcome ? "amend" : "approve");
  const [day, setDay] = useState(item.day);
  const [leaveType, setLeaveType] = useState(item.requires_outcome ? "" : item.leave_type);
  const [note, setNote] = useState("");
  const [sessions, setSessions] = useState(() => correctionRows(item, item.proposed_times));
  const options = item.kind === "wfh" ? LEAVE_TYPES : [
    ...LEAVE_TYPES, "Cancel leave", ...(item.original.status === "Approved" ? ["Keep leave"] : []),
  ];

  return (
    <form className={`attendance-change-form attendance-change-decision${action === "approve" ? " attendance-change-decision--compact" : ""}`} onSubmit={(event) => {
      event.preventDefault();
      const correctionAmendment = action === "amend" && item.kind === "correction";
      if (busy || (correctionAmendment && sessionProblem(sessions))) return;
      decide(item, { action, day, note, leave_type: leaveType, revision: item.revision,
        ...(correctionAmendment ? { sessions: sessionPayload(sessions) } : {}),
      });
    }}>
      <label>Decision
        <select value={action} onChange={(event) => setAction(event.target.value)}>
          {!item.requires_outcome && <option value="approve">Approve as requested</option>}
          {item.can_amend && <option value="amend">Amend and approve</option>}
          <option value="return">Return for changes</option>
          <option value="reject">Reject</option>
        </select>
      </label>
      {action === "amend" && item.kind === "correction" && <PunchTimes sessions={sessions} setSessions={setSessions} day={item.day} />}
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
      <button className="attendance-change-btn attendance-change-btn--primary" type="submit" disabled={busy}>Submit decision</button>
    </form>
  );
}

export function AttendanceChanges({ manager = false, statusFilter = "Pending", kind, source, onClose, onUpdated, updateSignal }) {
  const [employeeItems, setItems] = useState([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [employeeLoading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState(null);
  const [editing, setEditing] = useState(null);
  const [correcting, setCorrecting] = useState(false);

  const page = useManagerPage(updateSignal, async options => {
    const params = new URLSearchParams({ status: statusFilter });
    addManagerPageParams(params, options);
    const result = await changeRequest(`/manager?${params}`);
    return managerPageResult(result, "requests", options);
  }, manager);
  const items = manager ? page.requests : employeeItems;
  const loading = manager ? page.loading : employeeLoading;
  const displayError = error || (manager ? page.error : "");

  const loadEmployee = useCallback(async () => {
    try {
      const result = await changeRequest(kind === "leave" || kind === "wfh" ? `/mine?kind=${kind}` : "/mine");
      setItems(result.requests);
      setError("");
    } catch (failure) {
      setError(failure.message);
    } finally {
      setLoading(false);
    }
  }, [kind]);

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

  const formOpen = Boolean(source || editing || correcting);
  if (!manager && !formOpen && (loading || (!error && visible.length === 0))) {
    return null;
  }

  return (
    <section className="attendance-change-panel" aria-label="Attendance changes">
      {kind === "correction" && !correcting && (
        <button className="attendance-change-btn attendance-change-btn--primary" type="button" onClick={() => setCorrecting(true)}>
          Request punch correction
        </button>
      )}
      {correcting && <PunchCorrectionForm onClose={() => setCorrecting(false)} onSubmitted={submitted} />}
      {notice && <p className="attendance-change-alert attendance-change-alert--ok" role="status">{notice}</p>}
      {displayError && (
        <p className="attendance-change-alert attendance-change-alert--error" role="alert">
          {displayError}{" "}
          <button className="attendance-change-btn attendance-change-btn--ghost" type="button" onClick={() => load()}>Refresh</button>
        </p>
      )}
      {(source || editing) && <ChangeRequestForm key={(source || editing).id} source={source || editing}
        onClose={() => { setEditing(null); onClose?.(); }} onSubmitted={submitted} />}
      {loading ? <p className="attendance-change-empty">Loading requests…</p> : !visible.length && !displayError && !formOpen && (
        <p className="attendance-change-empty">{manager ? "No requests match this filter." : "No requests to review."}</p>
      )}
      {visible.map((item) => (
        <article className={`attendance-change-card${manager ? " attendance-change-card--review" : ""}`} key={item.id}>
          <header className="attendance-change-card__head">
            <h3>{manager ? item.employee + " · " : ""}{item.end_day && item.end_day !== item.day ? item.day + " to " + item.end_day : item.day} · {{ wfh: "Convert WFH to leave", leave: "Leave change", correction: "Punch correction" }[item.kind]}</h3>
            <span className={`attendance-change-status attendance-change-status--${statusTone(item.status)}`}>{item.status}</span>
          </header>
          {manager && item.kind === "correction" ? (
            item.approver && <p className="attendance-change-meta">Assigned to {item.approver}</p>
          ) : (
            <p className="attendance-change-meta">{item.leave_type}{item.approver && " · Assigned to " + item.approver}</p>
          )}
          <p>{item.reason}</p>
          {item.support_query_id && <p className="attendance-change-meta">HR query #{item.support_query_id}{item.support_status && " · " + item.support_status}</p>}
          {manager && item.kind === "correction" && item.proposed_times && <PunchCorrectionSummary item={item} />}
          {!manager && item.proposed_times && <div><strong>Requested sessions (IST)</strong>
            <PunchSessionSummary punch={item.proposed_times} />
          </div>}
          {manager && (item.kind !== "correction" || !item.proposed_times) && <p className="attendance-change-meta">
            {item.kind !== "correction" && (
              <>Original {item.original.leave_type || "WFH"} ({item.original.status}), {item.original.start_date} to {item.original.end_date}.{" "}</>
            )}
            Punch in {formatPunch(item.punch_in)}. Punch out {formatPunch(item.punch_out)}.
            {item.work_hours && " Recorded time " + item.work_hours + "."}
          </p>}
          {item.history.map((entry, index) => (
            <p className="attendance-change-meta" key={index}>{entry.name}{entry.actor_role && ` (${entry.actor_role})`} · {entry.status} · {entry.leave_type}{entry.note && " · " + entry.note}</p>
          ))}
          {manager && item.can_act && <Decision key={item.revision} item={item} decide={act} busy={busyId !== null} />}
          {!manager && item.status === "Pending" && <div className="attendance-change-actions">
            {item.kind !== "correction" && <button className="attendance-change-btn attendance-change-btn--ghost" type="button" disabled={busyId !== null} onClick={() => setEditing({
              ...item, id: item.source_id, changeId: item.id, from: item.original.start_date,
              to: item.original.end_date, status: item.original.status,
            })}>Amend</button>}
            {item.can_withdraw && <button className="attendance-change-btn attendance-change-btn--ghost" type="button" disabled={busyId !== null}
              onClick={() => act(item)}>Withdraw</button>}
          </div>}
        </article>
      ))}
      {manager && <LoadMore page={page} />}
    </section>
  );
}

