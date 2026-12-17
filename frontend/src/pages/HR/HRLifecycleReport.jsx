import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle, ArrowRight, CalendarDays, ChevronLeft, RefreshCw, Search,
  TrendingDown, UserPlus, Users,
} from 'lucide-react';
import { getAccessToken } from '../../utils/authSession';
import './HrDashboard.css';
import './HRLifecycleReport.css';

const FILTERS = [30, 60, 90, 180];
const API_BASE = '/api/HumanResource';

function authHeaders() {
  return { Authorization: `Bearer ${getAccessToken() || ''}` };
}

async function readJson(response) {
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.success === false) {
    throw new Error(data.message || `Request failed (HTTP ${response.status}).`);
  }
  return data;
}

function inDateWindow(value, days) {
  if (!value) return false;
  const end = new Date();
  end.setHours(0, 0, 0, 0);
  const start = new Date(end);
  start.setDate(start.getDate() - days);
  const date = String(value).slice(0, 10);
  const toIso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  return date >= toIso(start) && date <= toIso(end);
}

async function loadFromExistingAdminRoutes(kind, days) {
  if (kind === 'exits') {
    const response = await fetch(`${API_BASE}/employee-archive`, { headers: authHeaders() });
    const data = await readJson(response);
    return (data.employees || [])
      .map((employee) => ({ ...employee, event_date: employee.exit_date }))
      .filter((employee) => inDateWindow(employee.event_date, days));
  }

  const response = await fetch(`${API_BASE}/employees/active`, { headers: authHeaders() });
  const data = await readJson(response);
  const activeEmployees = data.employees || [];
  const detailedEmployees = await Promise.all(activeEmployees.map(async (employee) => {
    if (employee.doj) return { ...employee, event_date: employee.doj };
    if (!employee.email) return employee;
    try {
      const detailResponse = await fetch(
        `${API_BASE}/employee/by-email/${encodeURIComponent(employee.email)}`,
        { headers: authHeaders() },
      );
      const detailData = await readJson(detailResponse);
      const profile = detailData.employee || {};
      return {
        ...employee,
        ...profile,
        id: employee.id,
        name: profile.first_name || employee.name,
        event_date: profile.doj,
      };
    } catch {
      return employee;
    }
  }));
  return detailedEmployees.filter((employee) => inDateWindow(employee.event_date || employee.doj, days));
}

function displayDate(value) {
  if (!value) return '—';
  const [year, month, day] = String(value).slice(0, 10).split('-');
  return year && month && day ? `${day}/${month}/${year}` : value;
}

function Avatar({ name }) {
  const words = (name || '?').trim().split(/\s+/);
  return <span className="hm-avatar" aria-hidden="true">{words[0][0]}{words.length > 1 && words.at(-1)[0]}</span>;
}

export default function HRLifecycleReport({ kind = 'new_hires', onBack, onOpenOffboarding }) {
  const isExitReport = kind === 'exits';
  const [days, setDays] = useState(30);
  const [employees, setEmployees] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [search, setSearch] = useState('');
  const searchRef = useRef(null);

  useEffect(() => {
    const onKey = (event) => {
      if (event.key !== '/' || event.defaultPrevented) return;
      const tag = (event.target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || event.target.isContentEditable) return;
      event.preventDefault();
      searchRef.current?.focus();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const response = await fetch(
        `${API_BASE}/dashboard/lifecycle?kind=${kind}&days=${days}`,
        { headers: authHeaders() },
      );
      if (response.status === 404) {
        setEmployees(await loadFromExistingAdminRoutes(kind, days));
      } else {
        const data = await readJson(response);
        setEmployees(data.employees || []);
      }
    } catch (err) {
      setEmployees([]);
      setError(err.message || 'Unable to load employee details.');
    } finally {
      setLoading(false);
    }
  }, [days, kind]);

  useEffect(() => {
    load();
  }, [load]);

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return employees;
    return employees.filter((employee) => [
      employee.name,
      employee.user_name,
      employee.emp_id,
      employee.email,
      employee.mobile,
      employee.emp_type,
      employee.circle,
      employee.employment_status,
      employee.exit_type,
      employee.exit_reason,
    ].join(' ').toLowerCase().includes(q));
  }, [employees, search]);

  const eventLabel = isExitReport ? 'Exit date' : 'Onboarded on';
  const ReportIcon = isExitReport ? TrendingDown : UserPlus;

  return (
    <div className={`hr-mint hr-mint--lifecycle hr-mint--full${isExitReport ? ' is-exit' : ' is-hire'}`}>
      <header className="hm-hero hm-lifecycle-hero">
        <div>
          <button type="button" className="hm-crumb" onClick={onBack}>
            <ChevronLeft size={18} aria-hidden /> Workforce overview
          </button>
          <h2>{isExitReport ? 'Employee exits' : 'New hires'}</h2>
          <span>
            {isExitReport
              ? 'Employees whose exit date falls within the selected period. Press / to search.'
              : 'Employees whose onboarding date falls within the selected period. Press / to search.'}
          </span>
        </div>
        <label className="hm-lifecycle-search">
          <Search size={17} aria-hidden />
          <input
            ref={searchRef}
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Name, ID, email, circle…"
            aria-label={isExitReport ? 'Search exited employees' : 'Search new hires'}
          />
        </label>
      </header>

      <section className="hm-panel hm-lifecycle-attention" aria-label="Reporting period">
        <div className="hm-row">
          <div>
            <h2>Reporting period</h2>
            <small>Last {days} days · {loading ? '…' : `${employees.length} record${employees.length === 1 ? '' : 's'}`}</small>
          </div>
          <div className="hm-lifecycle-actions">
            {isExitReport && onOpenOffboarding ? (
              <button type="button" className="hm-lifecycle-offboard" onClick={onOpenOffboarding}>
                Go to Offboarding <ArrowRight size={15} />
              </button>
            ) : null}
            <button type="button" onClick={load} disabled={loading}>
              <RefreshCw size={16} /> Refresh
            </button>
          </div>
        </div>
        <div className="hm-lifecycle-chips" role="tablist" aria-label="Period filters">
          {FILTERS.map((value) => (
            <button
              key={value}
              type="button"
              className={days === value ? 'is-active' : ''}
              aria-pressed={days === value}
              onClick={() => setDays(value)}
            >
              <CalendarDays size={15} /> Last {value} days
            </button>
          ))}
        </div>
      </section>

      <section className="hm-panel" aria-live="polite">
        <div className="hm-row">
          <div className="hm-lifecycle-group-head">
            <span className={`hm-icon ${isExitReport ? 'hm-red' : 'hm-blue'}`}><Users /></span>
            <div>
              <h2>{isExitReport ? 'Exited employees' : 'Employees onboarded'}</h2>
              <small>Employee records for the selected period</small>
            </div>
          </div>
          {!loading && !error ? (
            <span className="hm-lifecycle-count">{visible.length} {visible.length === 1 ? 'employee' : 'employees'}</span>
          ) : null}
        </div>

        {loading ? (
          <div className="hm-lifecycle-empty">
            <RefreshCw size={22} className="hm-lifecycle-spin" />
            <div>
              <b>Loading employee details</b>
              <small>Fetching records for the last {days} days…</small>
            </div>
          </div>
        ) : error ? (
          <div className="hm-lifecycle-empty hm-lifecycle-empty--error" role="alert">
            <AlertCircle size={24} />
            <div>
              <b>Couldn’t load employee details</b>
              <small>{error}</small>
            </div>
          </div>
        ) : visible.length === 0 ? (
          <div className="hm-lifecycle-empty">
            <ReportIcon size={24} />
            <div>
              <b>No {isExitReport ? 'exits' : 'new hires'} in this period</b>
              <small>
                {search.trim()
                  ? 'No records match this search.'
                  : `There are no employee records for the last ${days} days.`}
              </small>
            </div>
            {search.trim() ? (
              <button type="button" className="hm-primary" onClick={() => setSearch('')}>Clear search</button>
            ) : null}
          </div>
        ) : (
          <div className="hm-table hm-lifecycle-table">
            {visible.map((employee) => (
              <article key={employee.id} className="hm-person hm-lifecycle-row">
                <div>
                  <Avatar name={employee.name} />
                  <div>
                    <b>{employee.name || '—'}</b>
                    <small>{[employee.emp_id, employee.email].filter(Boolean).join(' · ') || employee.user_name || '—'}</small>
                  </div>
                </div>
                <div>
                  <b>{employee.emp_type || '—'}</b>
                  <small>{employee.circle || '—'}</small>
                </div>
                <div>
                  <b>{employee.employment_status || '—'}</b>
                  <small>{employee.mobile || '—'}</small>
                </div>
                <div>
                  <b>{displayDate(employee.event_date)}</b>
                  <small>{eventLabel}</small>
                </div>
                {isExitReport ? (
                  <div>
                    <b>{employee.exit_type || '—'}</b>
                    <small>{employee.exit_reason || 'No reason noted'}</small>
                  </div>
                ) : (
                  <div>
                    <b>{displayDate(employee.probation_end_date)}</b>
                    <small>Probation end</small>
                  </div>
                )}
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
