import { createElement, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowLeft, ArrowRight, Ban, BookOpen, CalendarClock, ChevronRight, Eye, History, ListChecks, Search, ShieldCheck, SlidersHorizontal, UserRound, Users } from 'lucide-react';
import { getAccessToken } from '../../utils/authSession';
import { formatDateTime } from '../../utils/dateFormat';
import './AdminModuleAccess.css';

const API = '/api/admin/module-access';
const MODES = { default: 'Use role default', view: 'Grant view access', manage: 'Grant manage access', blocked: 'Block access' };
const EFFECTIVE = { role: 'Role access', view: 'View access', manage: 'Manage access', blocked: 'No access', unavailable: 'Plan unavailable' };
const ASSIGNED_MODES = { view: 'View access', manage: 'Manage access', blocked: 'Blocked' };

async function readAccess(url, options = {}) {
  const token = getAccessToken();
  const response = await fetch(url, { ...options, headers: {
    ...(token ? { Authorization: `Bearer ${token}` } : {}), ...options.headers,
  } });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || !data.success) throw new Error(data.message || 'Could not load module access.');
  return data;
}

function selectionLabel(selection) {
  if (!selection) return MODES.default;
  return MODES[selection.mode] + (selection.expires_on ? ` until ${selection.expires_on}` : '');
}

function saveAccess(employeeId, version, changes) {
  return readAccess(`${API}/${employeeId}`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ version, changes }),
  });
}

const accessGuide = [
  ['default', UserRound, 'Role default', 'Follow the permissions set by the employee’s role.'],
  ['view', Eye, 'View', 'Read information without making changes.'],
  ['manage', SlidersHorizontal, 'Manage', 'View and update records within the module.'],
  ['blocked', Ban, 'Block', 'Deny access even if the role normally allows it.'],
];

function EmployeeBadge({ employee }) {
  const initials = employee.name.trim().split(/\s+/).slice(0, 2).map(word => word[0]).join('').toUpperCase();
  return <span className="ma-avatar" aria-hidden="true">{initials || <UserRound size={18} />}</span>;
}

function AccessGuide() {
  return (
    <div className="ma-guide">
      <h2><BookOpen aria-hidden />Access levels</h2>
      <p>Choose a setting for each module after selecting an employee.</p>
      <dl>
        {accessGuide.map(([mode, icon, title, description]) => (
          <div key={mode} className={`ma-level ma-level--${mode}`}>
            <dt>{createElement(icon, { size: 18, 'aria-hidden': true })}{title}</dt>
            <dd>{description}</dd>
          </div>
        ))}
      </dl>
      <p className="ma-note"><CalendarClock size={18} aria-hidden />You can set an expiry date for any custom setting. Access returns to the role default after that date.</p>
    </div>
  );
}

function AccessReview({ record, changes, saving, onBack, onSave, error }) {
  const dialog = useRef(null);
  useEffect(() => {
    dialog.current.showModal();
  }, []);
  return (
    <dialog className="ma-review" ref={dialog} aria-labelledby="ma-review-title"
      onCancel={event => { event.preventDefault(); if (!saving) onBack(); }}>
      <h2 id="ma-review-title"><ShieldCheck aria-hidden />Review access changes</h2>
      <p>{[record.employee.name, record.employee.emp_id, record.employee.department].filter(Boolean).join(' · ')}</p>
      <div className="ma-review-lines">
        {changes.map(([key, value]) => (
          <div key={key}>
            <h3>{record.modules[key].label}</h3>
            <div>{selectionLabel(record.modules[key])} <ArrowRight size={15} aria-label="changes to" /> <strong>{selectionLabel(value)}</strong></div>
            {key === 'admin' && value.mode === 'manage' && <p className="ma-warning">This gives company Admin permissions across all modules available on your plan.</p>}
          </div>
        ))}
      </div>
      <p>Expiry dates apply through the end of the selected day in IST.</p>
      {error && <div className="module-access-alert" role="alert">{error}</div>}
      <div className="module-access-actions">
        <button type="button" disabled={saving} onClick={onBack}>Back to editing</button>
        <button type="button" className="module-access-primary" disabled={saving} onClick={onSave}>{saving ? 'Saving…' : 'Save access'}</button>
      </div>
    </dialog>
  );
}

function AssignedAccess({ onEdit, onRestore, saving, setSaving }) {
  const [assignments, setAssignments] = useState([]);
  const [cursor, setCursor] = useState(null);
  const [nextCursor, setNextCursor] = useState(null);
  const [reload, setReload] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [pending, setPending] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    const path = cursor === null ? '/assigned' : `/assigned?after_id=${cursor}`;
    readAccess(API + path, { signal: controller.signal }).then((data) => {
      if (controller.signal.aborted) return;
      setAssignments((current) => cursor === null ? data.assignments : [...current, ...data.assignments]);
      setNextCursor(data.next_after_id);
    }).catch((err) => {
      if (!controller.signal.aborted) setError(err.message);
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [cursor, reload]);

  const loadAssignments = (afterId) => {
    setLoading(true);
    setError('');
    setPending(null);
    setCursor(afterId);
    setReload((current) => current + 1);
  };

  const restore = async () => {
    if (!pending || saving || loading) return;
    const { employee, version, key, label } = pending;
    setSaving(true);
    setError('');
    setMessage('');
    try {
      const updated = await saveAccess(employee.id, version, { [key]: { mode: 'default' } });
      const modules = Object.fromEntries(Object.entries(updated.modules).filter(([, module]) => module.mode !== 'default'));
      setAssignments((current) => current
        .map((item) => item.employee.id === employee.id ? { employee: updated.employee, version: updated.version, modules } : item)
        .filter((item) => Object.keys(item.modules).length));
      setMessage(`${label} for ${employee.name} now uses the role default.`);
      setPending(null);
      onRestore(updated, version, key);
    } catch (err) {
      setError(err.message);
      setPending(null);
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="module-access-card module-access-assigned" aria-label="Assigned access">
      <div className="module-access-editor__heading">
        <h2><ListChecks aria-hidden />Assigned access</h2>
        <p>Review saved grants and blocks. Restoring a role default removes that module’s custom setting.</p>
      </div>
      {error && <div className="module-access-alert" role="alert">{error} <button type="button" onClick={() => loadAssignments(null)}>Reload assignments</button></div>}
      {message && <p className="module-access-success" role="status">{message}</p>}
      {!assignments.length && !loading && !error && nextCursor === null && <p>No saved module assignments.</p>}
      {assignments.map(({ employee, version, modules }) => (
        <article className="module-access-assignment" key={employee.id}>
          <header>
            <EmployeeBadge employee={employee} />
            <div>
              <h3>{employee.name}</h3>
              <small>{[employee.emp_id, employee.department, employee.email].filter(Boolean).join(' · ')}</small>
            </div>
            <button type="button" disabled={saving} onClick={() => onEdit(employee.id)}>Edit access</button>
          </header>
          <ul>
            {Object.entries(modules).map(([key, module]) => {
              const confirming = pending?.employee.id === employee.id && pending.key === key;
              return (
                <li key={key}>
                  <div>
                    <strong>{module.label}</strong>
                    <small><span className={`module-access-status module-access-status--${module.expired ? "expired" : module.mode}`}>{ASSIGNED_MODES[module.mode]}</span>{module.expired ? ` · Expired ${module.expires_on}` : module.expires_on ? ` · Until ${module.expires_on}` : ''}</small>
                    {!module.available && <small>Unavailable on the current plan</small>}
                  </div>
                  {confirming ? (
                    <div className="module-access-assignment__confirm">
                      <button type="button" disabled={saving} onClick={() => setPending(null)}>Cancel</button>
                      <button type="button" className="module-access-primary" disabled={saving} onClick={restore}>{saving ? 'Restoring…' : 'Confirm restore'}</button>
                    </div>
                  ) : (
                    <button type="button" disabled={saving || loading || Boolean(error)}
                      aria-label={`Restore ${module.label} role default for ${employee.name}`}
                      onClick={() => { setMessage(''); setPending({ employee, version, key, label: module.label }); }}>
                      Restore role default
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        </article>
      ))}
      {loading && <p role="status">Loading assigned access…</p>}
      {nextCursor !== null && !error && (
        <div className="module-access-actions">
          <button type="button" disabled={loading || saving} onClick={() => loadAssignments(nextCursor)}>Load more</button>
        </div>
      )}
    </section>
  );
}

export default function AdminModuleAccess() {
  const [tab, setTab] = useState('search');
  const [search, setSearch] = useState('');
  const [result, setResult] = useState(null);
  const [selected, setSelected] = useState(null);
  const [record, setRecord] = useState(null);
  const [draft, setDraft] = useState({});
  const [refresh, setRefresh] = useState(0);
  const [review, setReview] = useState(false);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const term = search.trim();
  const list = term.length >= 2 && result?.term === term ? result : null;
  const listing = term.length >= 2 && !list;

  useEffect(() => {
    if (tab !== 'search' || term.length < 2) return undefined;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      readAccess(`${API}?q=${encodeURIComponent(term)}`, { signal: controller.signal })
        .then((data) => { if (!controller.signal.aborted) setResult({ ...data, term }); })
        .catch((err) => { if (!controller.signal.aborted) setResult({ term, error: err.message, employees: [] }); });
    }, 180);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [tab, term]);

  useEffect(() => {
    if (!selected) return undefined;
    const controller = new AbortController();
    readAccess(`${API}/${selected}`, { signal: controller.signal })
      .then((data) => { if (!controller.signal.aborted) { setRecord(data); setDraft({}); } })
      .catch((err) => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [selected, refresh]);

  const chooseEmployee = (id) => {
    if (id === selected || saving) return;
    setSelected(id);
    setRecord(null);
    setDraft({});
    setReview(false);
    setMessage('');
    setError('');
  };

  const changes = Object.entries(draft).filter(([key, value]) => {
    const previous = record?.modules[key];
    return previous && (value.mode !== previous.mode || (value.expires_on || null) !== previous.expires_on);
  });

  const change = (key, selection) => {
    setDraft((current) => ({ ...current, [key]: selection }));
    setReview(false);
    setMessage('');
    setError('');
  };

  const save = async () => {
    if (!record || !changes.length || saving) return;
    setSaving(true);
    setError('');
    try {
      const data = await saveAccess(selected, record.version, Object.fromEntries(changes));
      setRecord(data);
      setDraft({});
      setReview(false);
      setMessage(`Saved access for ${data.employee.name}.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <main className="module-access-page">
      <header className="module-access-page__header">
        <Link to="/admin/mailboxes"><ArrowLeft size={16} /> Company policy</Link>
        <div className="ma-heading">
          <div>
            <h1>Module access</h1>
            <p>Choose which modules an employee can view or manage.</p>
          </div>
          <nav className="module-access-tabs" aria-label="Module access views">
            <button type="button" aria-pressed={tab === 'search'} disabled={saving} onClick={() => setTab('search')}><Search size={16} aria-hidden />Find employee</button>
            <button type="button" aria-pressed={tab === 'assigned'} disabled={saving} onClick={() => setTab('assigned')}><ListChecks size={17} aria-hidden />Assigned access</button>
          </nav>
        </div>
      </header>
      {tab === 'assigned' ? <AssignedAccess saving={saving} setSaving={setSaving} onRestore={(updated, previousVersion, key) => {
        if (updated.employee.id === selected && record?.version === previousVersion) {
          setRecord(updated);
          setDraft((current) => {
            const next = { ...current };
            delete next[key];
            return next;
          });
          setReview(false);
          setMessage('');
          setError('');
        }
      }} onEdit={(id) => {
        chooseEmployee(id);
        setTab('search');
      }} /> : <div className="module-access-layout">
        <aside className="module-access-card module-access-people" aria-label="Choose an employee">
          <h2><Users aria-hidden />Employees</h2>
          <label className="module-access-search">
            <Search size={16} aria-hidden="true" />
            <input type="search" aria-label="Search employees" aria-describedby="ma-search-hint" placeholder="Name, employee ID or email" maxLength={100}
              value={search} onChange={(event) => {
                const value = event.target.value;
                setSearch(value);
                if (value.trim() !== term) setResult(null);
              }} />
          </label>
          <p id="ma-search-hint">Enter at least 2 characters to search.</p>
          {!term && !selected && (
            <div className="ma-start">
              <div className="ma-illustration" aria-hidden="true">
                <span><UserRound size={26} /><i /><i /></span>
                <Search size={38} />
              </div>
              <h3>Find an employee</h3>
              <p>Select a search result to see current permissions and make changes.</p>
            </div>
          )}
          {list && !list.error && list.employees.length > 0 && <p role="status">{list.employees.length}{list.has_more ? '+' : ''} {list.employees.length === 1 ? 'match' : 'matches'}</p>}
          {listing && <p role="status">Finding employees…</p>}
          {list?.error && <p role="alert">{list.error}</p>}
          {list && !list.error && !list.employees.length && <p>No matching employees.</p>}
          <div className="module-access-people__results">
            {list?.employees.map((employee) => (
              <button key={employee.id} type="button" aria-pressed={selected === employee.id} disabled={saving} onClick={() => chooseEmployee(employee.id)}>
                <EmployeeBadge employee={employee} />
                <strong>{employee.name}</strong>
                <small>{[employee.emp_id, employee.department].filter(Boolean).join(' · ')}</small>
                <small>{employee.email}</small>
                <ChevronRight size={16} aria-hidden />
              </button>
            ))}
          </div>
          {list?.has_more && <p>Refine your search to see more specific matches.</p>}
        </aside>

        <section aria-label="Employee module settings" className="module-access-card module-access-editor">
          {error && <div role="alert" className="module-access-alert">{error} <button type="button" disabled={saving} onClick={() => {
            setError(''); setRecord(null); setDraft({}); setReview(false); setRefresh((value) => value + 1);
          }}>Reload access</button></div>}
          {message && <p role="status" className="module-access-success">{message}</p>}
          {!record && !error && (selected ? <p role="status">Loading employee access…</p> : <AccessGuide />)}
          {record && (
            <>
              <div className="module-access-editor__heading ma-person">
                <EmployeeBadge employee={record.employee} />
                <div>
                <h2>{record.employee.name}</h2>
                <p>{[record.employee.emp_id, record.employee.department, record.employee.email].filter(Boolean).join(' · ')}</p>
                </div>
              </div>
              {record.protected ? <p>Company Admin permissions are managed separately.</p> : (
                <>
                  <p className="ma-note"><ShieldCheck size={18} aria-hidden />Grants apply company-wide. Approval, payroll and sensitive data restrictions still apply.</p>
                  <div className="module-access-rows">
                    {Object.entries(record.modules).map(([key, module]) => {
                      const selection = draft[key] || module;
                      const disabled = saving || review;
                      return (
                        <div className="module-access-row" key={key} data-changed={changes.some(([id]) => id === key)}>
                          <div>
                            <h3>{module.label}</h3>
                            <span className={`module-access-status module-access-status--${module.effective}`}>{EFFECTIVE[module.effective]}</span>
                            {module.mode !== 'default' && <small>{module.expired ? "Expired" : "Saved"} · {selectionLabel(module)}</small>}
                          </div>
                          <label>
                            <span>Access setting</span>
                            <select aria-label={`${module.label} access setting`} value={selection.mode} disabled={disabled} onChange={(event) => change(key, { mode: event.target.value, expires_on: null })}>
                              {Object.entries(MODES).map(([mode, text]) => <option key={mode} value={mode} disabled={!module.available && ['view', 'manage'].includes(mode)}>{text}</option>)}
                            </select>
                            {key === 'admin' && selection.mode === 'view' && <small>Includes the Admin dashboard, leave applications and resignations.</small>}
                            {key === 'admin' && selection.mode === 'manage' && (
                              <small>Grants company Admin permissions across the company’s available modules.</small>
                            )}
                          </label>
                          {selection.mode !== 'default' && (
                            <label>
                              <span>Expires end of day (IST)</span>
                              <input aria-label={`${module.label} access expiry`} type="date" disabled={disabled} value={selection.expires_on || ''} onChange={(event) => change(key, { mode: selection.mode, expires_on: event.target.value || null })} />
                            </label>
                          )}
                        </div>
                      );
                    })}
                  </div>
                  {review && <AccessReview record={record} changes={changes} error={error} saving={saving}
                    onBack={() => setReview(false)} onSave={save} />}
                  <div className="module-access-actions">
                    {!!changes.length && <button type="button" disabled={saving} onClick={() => setDraft({})}>Discard changes</button>}
                    <button type="button" className="module-access-primary" disabled={!changes.length || saving}
                      onClick={() => { setError(''); setReview(true); }}>
                      Review {changes.length || ''} {changes.length === 1 ? 'change' : 'changes'} <ArrowRight size={16} aria-hidden />
                    </button>
                  </div>
                </>
              )}
              {!!record.history?.length && (
                <details className="module-access-history">
                  <summary><History size={16} aria-hidden /> Recent access changes</summary>
                  {record.history.map((event) => (
                    <div key={event.id}>
                      <strong>{event.actor}</strong> <time dateTime={event.at}>{formatDateTime(event.at)}</time>
                      <ul>{Object.entries(event.changes).map(([key, value]) => <li key={key}>{record.modules[key]?.label} · {selectionLabel(value.from)} → {selectionLabel(value.to)}</li>)}</ul>
                    </div>
                  ))}
                </details>
              )}
            </>
          )}
        </section>
      </div>}
    </main>
  );
}
