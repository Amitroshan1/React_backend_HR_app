import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowLeft, Search, ShieldCheck } from 'lucide-react';
import { getAccessToken } from '../../utils/authSession';
import { formatDateTime } from '../../utils/dateFormat';
import './AdminModuleAccess.css';

const API = '/api/admin/module-access';
const MODES = { default: 'Use role default', view: 'Grant view access', manage: 'Grant manage access', blocked: 'Block access' };
const EFFECTIVE = { role: 'Role access', view: 'View access', manage: 'Manage access', blocked: 'No access', unavailable: 'Plan unavailable' };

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

export default function AdminModuleAccess() {
  const [search, setSearch] = useState('');
  const [list, setList] = useState({ employees: [], has_more: false });
  const [listing, setListing] = useState(true);
  const [listError, setListError] = useState('');
  const [selected, setSelected] = useState(null);
  const [record, setRecord] = useState(null);
  const [draft, setDraft] = useState({});
  const [refresh, setRefresh] = useState(0);
  const [review, setReview] = useState(false);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      setListing(true);
      setListError('');
      readAccess(`${API}?q=${encodeURIComponent(search.trim())}`, { signal: controller.signal })
        .then(setList)
        .catch((err) => { if (!controller.signal.aborted) setListError(err.message); })
        .finally(() => { if (!controller.signal.aborted) setListing(false); });
    }, 180);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [search]);

  useEffect(() => {
    if (!selected) return undefined;
    const controller = new AbortController();
    readAccess(`${API}/${selected}`, { signal: controller.signal })
      .then((data) => { setRecord(data); setDraft({}); })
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
      const data = await readAccess(`${API}/${selected}`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ version: record.version, changes: Object.fromEntries(changes) }),
      });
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
        <Link to="/admin/mailboxes"><ArrowLeft size={16} /> Company settings</Link>
        <h1><ShieldCheck size={27} /> Module access</h1>
        <p>Grant or block multiple modules for an employee in one save.</p>
      </header>
      <div className="module-access-layout">
        <aside className="module-access-card module-access-people" aria-label="Choose an employee">
          <h2>Employees</h2>
          <label className="module-access-search">
            <Search size={16} aria-hidden="true" />
            <input type="search" aria-label="Search employees" placeholder="Name, employee ID or email" value={search} onChange={(event) => setSearch(event.target.value)} />
          </label>
          {listing && <p role="status">Finding employees…</p>}
          {listError && <p role="alert">{listError}</p>}
          {!listing && !listError && !list.employees.length && <p>No matching employees.</p>}
          <div className="module-access-people__results">
            {list.employees.map((employee) => (
              <button key={employee.id} type="button" aria-pressed={selected === employee.id} disabled={saving} onClick={() => chooseEmployee(employee.id)}>
                <strong>{employee.name}</strong>
                <small>{[employee.emp_id, employee.department].filter(Boolean).join(' · ')}</small>
              </button>
            ))}
          </div>
          {list.has_more && <p>Search by name or ID to find more employees.</p>}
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
      </div>
    </main>
  );
}
