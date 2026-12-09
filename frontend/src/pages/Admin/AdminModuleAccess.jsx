import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowLeft, Search, ShieldCheck } from 'lucide-react';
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
        <h2>Assigned access</h2>
        <p>Review saved grants and blocks. Restoring a role default removes that module’s custom setting.</p>
      </div>
      {error && <div className="module-access-alert" role="alert">{error} <button type="button" onClick={() => loadAssignments(null)}>Reload assignments</button></div>}
      {message && <p className="module-access-success" role="status">{message}</p>}
      {!assignments.length && !loading && !error && nextCursor === null && <p>No saved module assignments.</p>}
      {assignments.map(({ employee, version, modules }) => (
        <article className="module-access-assignment" key={employee.id}>
          <header>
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
                    <small>{ASSIGNED_MODES[module.mode]}{module.expired ? ` · Expired ${module.expires_on}` : module.expires_on ? ` · Until ${module.expires_on}` : ''}</small>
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
        <h1><ShieldCheck size={27} /> Module access</h1>
        <p>Grant or block multiple modules for an employee in one save.</p>
      </header>
      <nav className="module-access-tabs" aria-label="Module access views">
        <button type="button" aria-pressed={tab === 'search'} disabled={saving} onClick={() => setTab('search')}>Find employee</button>
        <button type="button" aria-pressed={tab === 'assigned'} disabled={saving} onClick={() => setTab('assigned')}>Assigned access</button>
      </nav>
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
          <h2>Employees</h2>
          <label className="module-access-search">
            <Search size={16} aria-hidden="true" />
            <input type="search" aria-label="Search employees" placeholder="Name, employee ID or email" maxLength={100}
              value={search} onChange={(event) => {
                const value = event.target.value;
                setSearch(value);
                if (value.trim() !== term) setResult(null);
              }} />
          </label>
          {term.length < 2 && <p>Enter at least 2 characters to search.</p>}
          {listing && <p role="status">Finding employees…</p>}
          {list?.error && <p role="alert">{list.error}</p>}
          {list && !list.error && !list.employees.length && <p>No matching employees.</p>}
          <div className="module-access-people__results">
            {list?.employees.map((employee) => (
              <button key={employee.id} type="button" aria-pressed={selected === employee.id} disabled={saving} onClick={() => chooseEmployee(employee.id)}>
                <strong>{employee.name}</strong>
                <small>{[employee.emp_id, employee.department].filter(Boolean).join(' · ')}</small>
                <small>{employee.email}</small>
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
          {!record && !error && <p className="module-access-empty">{selected ? 'Loading employee access…' : 'Select an employee to review their access.'}</p>}
          {record && (
            <>
              <div className="module-access-editor__heading">
                <h2>{record.employee.name}</h2>
                <p>{[record.employee.emp_id, record.employee.department, record.employee.email].filter(Boolean).join(' · ')}</p>
              </div>
              {record.protected ? <p>Company Admin permissions are managed separately.</p> : (
                <>
                  <p className="module-access-help">Grants apply company-wide. Manage access allows routine work. Approval, payroll and sensitive-data rules still apply.</p>
                  <p className="module-access-help">Admin view access includes the dashboard, leave applications and resignations.</p>
                  <div className="module-access-rows">
                    {Object.entries(record.modules).map(([key, module]) => {
                      const selection = draft[key] || module;
                      const disabled = saving || review;
                      return (
                        <div className="module-access-row" key={key}>
                          <div>
                            <h3>{module.label}</h3>
                            <span className={`module-access-status module-access-status--${module.effective}`}>{EFFECTIVE[module.effective]}</span>
                            {module.mode !== 'default' && <small>Saved · {selectionLabel(module)}</small>}
                          </div>
                          <label>
                            <span>Access setting</span>
                            <select aria-label={`${module.label} access setting`} value={selection.mode} disabled={disabled} onChange={(event) => change(key, { mode: event.target.value, expires_on: null })}>
                              {Object.entries(MODES).map(([mode, text]) => <option key={mode} value={mode} disabled={!module.available && ['view', 'manage'].includes(mode)}>{text}</option>)}
                            </select>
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
                  {review && (
                    <div className="module-access-review">
                      <h3>Review access changes</h3>
                      <ul>{changes.map(([key, value]) => <li key={key}><strong>{record.modules[key].label}</strong> {selectionLabel(record.modules[key])} → {selectionLabel(value)}</li>)}</ul>
                    </div>
                  )}
                  <div className="module-access-actions">
                    {!!changes.length && <button type="button" disabled={saving} onClick={() => review ? setReview(false) : setDraft({})}>{review ? 'Back to editing' : 'Discard changes'}</button>}
                    {review
                      ? <button type="button" className="module-access-primary" disabled={saving} onClick={save}>{saving ? 'Saving…' : 'Save access'}</button>
                      : <button type="button" className="module-access-primary" disabled={!changes.length} onClick={() => setReview(true)}>Review {changes.length || ''} {changes.length === 1 ? 'change' : 'changes'}</button>}
                  </div>
                </>
              )}
              {!!record.history?.length && (
                <details className="module-access-history">
                  <summary>Recent access changes</summary>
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
