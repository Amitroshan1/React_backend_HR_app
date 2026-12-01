import React, { useState, useCallback, useEffect, useRef } from 'react';
import { ArrowLeft, Search, UserPlus, Users, MapPin, Building2 } from 'lucide-react';
import './UpdateManager.css';
import { usePersistedView } from '../../hooks/usePersistedView';
import { useRefreshOnNavigate } from '../../hooks/useRefreshOnNavigate';
import { getAccessToken } from "../../utils/authSession";

const UPDATE_MANAGER_VIEWS = ['landing', 'search', 'assign', 'details'];

const API_BASE = '/api/query';
const MASTER_OPTIONS_API = '/api/auth/master-options';

const FALLBACK_CIRCLES = ['NHQ', 'Delhi', 'Mumbai', 'Bangalore', 'Hyderabad'];
const FALLBACK_EMP_TYPES = ['Software Developer', 'Human Resource', 'Accounts', 'Admin'];

const LEVELS = [
  { key: 'l1', title: 'L1 manager', hint: 'First approver. Optional.' },
  { key: 'l2', title: 'L2 manager', hint: 'Second approver.' },
  { key: 'l3', title: 'L3 lead', hint: 'Escalation lead.' },
];

function PageShell({ onBack, backLabel, kicker, title, subtitle, wide, children }) {
  return (
    <div className="um-shell">
      <div className={`um-page${wide ? ' um-page--wide' : ''}`}>
        <button type="button" className="um-back" onClick={onBack}>
          <ArrowLeft size={16} /> {backLabel}
        </button>
        <header className="um-head">
          <p className="um-kicker">{kicker || 'HR · Updates'}</p>
          <h1>{title}</h1>
          {subtitle ? <p className="um-sub">{subtitle}</p> : null}
        </header>
        {children}
      </div>
    </div>
  );
}

export const UpdateManager = ({ onBack, circleOptions: propCircleOptions, empTypeOptions: propEmpTypeOptions }) => {
  const [circleOptions, setCircleOptions] = useState(propCircleOptions || FALLBACK_CIRCLES);
  const [empTypeOptions, setEmpTypeOptions] = useState(propEmpTypeOptions || FALLBACK_EMP_TYPES);
  const [view, setView] = usePersistedView({
    storageKey: 'update_manager_view',
    defaultView: 'landing',
    validViews: UPDATE_MANAGER_VIEWS,
    syncUrl: false,
  });
  const [filters, setFilters] = useState({
    circle: (propCircleOptions && propCircleOptions[0]) || FALLBACK_CIRCLES[0],
    emp_type: (propEmpTypeOptions && propEmpTypeOptions[0]) || FALLBACK_EMP_TYPES[0],
    identifier: ''
  });
  const [employees, setEmployees] = useState([]);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState('');
  const [selectedEmployee, setSelectedEmployee] = useState(null);
  const [form, setForm] = useState({
    circle_name: '',
    user_type: '',
    user_email: '',
    l1_admin_id: null,
    l2_admin_id: null,
    l3_admin_id: null,
  });
  const [levelLabels, setLevelLabels] = useState({ l1: '', l2: '', l3: '' });
  const [pickerOpenFor, setPickerOpenFor] = useState(null);
  const [pickerSearchTerm, setPickerSearchTerm] = useState('');
  const [pickerResults, setPickerResults] = useState([]);
  const [pickerLoading, setPickerLoading] = useState(false);
  const pickerContainerRef = React.useRef(null);
  const [contactLoading, setContactLoading] = useState(false);
  const [contactError, setContactError] = useState('');
  const [submitLoading, setSubmitLoading] = useState(false);
  const [submitError, setSubmitError] = useState('');
  const [submitSuccess, setSubmitSuccess] = useState(false);
  const hasSearchedRef = useRef(false);

  const getAuthHeaders = useCallback(() => {
    const token = getAccessToken();
    return token ? { Authorization: `Bearer ${token}` } : {};
  }, []);

  useEffect(() => {
    if (propCircleOptions?.length) {
      setCircleOptions(propCircleOptions);
      return;
    }
    if (!propCircleOptions) {
      fetch(MASTER_OPTIONS_API, { headers: getAuthHeaders() })
        .then((res) => res.json().catch(() => ({})))
        .then((data) => { if (data.success && data.circles?.length) setCircleOptions(data.circles); });
    }
  }, [propCircleOptions, getAuthHeaders]);
  useEffect(() => {
    if (propEmpTypeOptions?.length) {
      setEmpTypeOptions(propEmpTypeOptions);
      return;
    }
    if (!propEmpTypeOptions) {
      fetch(MASTER_OPTIONS_API, { headers: getAuthHeaders() })
        .then((res) => res.json().catch(() => ({})))
        .then((data) => { if (data.success && data.departments?.length) setEmpTypeOptions(data.departments); });
    }
  }, [propEmpTypeOptions, getAuthHeaders]);
  useEffect(() => {
    setFilters((prev) => ({
      ...prev,
      circle: prev.circle ?? circleOptions[0] ?? '',
      emp_type: prev.emp_type ?? empTypeOptions[0] ?? '',
    }));
  }, [circleOptions, empTypeOptions]);

  const fetchPickerResults = useCallback(async (q) => {
    if (!(q && q.trim())) {
      setPickerResults([]);
      return;
    }
    setPickerLoading(true);
    try {
      const params = new URLSearchParams({ q: q.trim() });
      const res = await fetch(`${API_BASE}/api/managers/employees?${params}`, { headers: getAuthHeaders() });
      const data = await res.json();
      setPickerResults(res.ok && data.employees ? data.employees : []);
    } catch {
      setPickerResults([]);
    } finally {
      setPickerLoading(false);
    }
  }, [getAuthHeaders]);

  useEffect(() => {
    if (!pickerOpenFor || view !== 'details') return;
    const t = setTimeout(() => fetchPickerResults(pickerSearchTerm), 300);
    return () => clearTimeout(t);
  }, [pickerOpenFor, pickerSearchTerm, view, fetchPickerResults]);

  useEffect(() => {
    const handleClickOutside = (e) => {
      if (pickerContainerRef.current && !pickerContainerRef.current.contains(e.target)) {
        setPickerOpenFor(null);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  const openPicker = (level) => {
    setPickerOpenFor(level);
    setPickerSearchTerm('');
    setPickerResults([]);
  };

  const selectPickerEmployee = (level, emp) => {
    setForm((f) => ({ ...f, [`${level}_admin_id`]: emp.id }));
    const label = emp.email ? `${emp.name || emp.email} (${emp.email})` : (emp.name || '');
    setLevelLabels((prev) => ({ ...prev, [level]: label }));
    setPickerOpenFor(null);
    setPickerSearchTerm('');
    setPickerResults([]);
    setSubmitError('');
  };

  const clearPickerSelection = (level) => {
    setForm((f) => ({ ...f, [`${level}_admin_id`]: null }));
    setLevelLabels((prev) => ({ ...prev, [level]: '' }));
    if (pickerOpenFor === level) {
      setPickerSearchTerm('');
      setPickerResults([]);
    }
    setSubmitError('');
  };

  const displayValue = (level) => levelLabels[level] || '';

  const handleAssignManager = useCallback(async () => {
    if (!filters.circle || !filters.emp_type) {
      setContactError('Please select both Circle and Employee Type.');
      return;
    }
    setContactError('');
    setSubmitSuccess(false);
    setContactLoading(true);
    setSelectedEmployee(null);
    setForm((prev) => ({
      ...prev,
      circle_name: filters.circle,
      user_type: filters.emp_type,
      user_email: '',
    }));
    try {
      const params = new URLSearchParams({
        circle: filters.circle,
        emp_type: filters.emp_type,
      });
      const res = await fetch(`${API_BASE}/api/managers/contact?${params}`, { headers: getAuthHeaders() });
      const data = await res.json();
      if (!res.ok) {
        setContactError(data.message || 'Failed to load manager contact');
        setContactLoading(false);
        return;
      }
      const d = data.data;
      const l1 = d?.l1;
      const l2 = d?.l2;
      const l3 = d?.l3;
      const labelFor = (row) =>
        row?.email ? `${row.name || row.email} (${row.email})` : (row?.name || '');
      setForm((prev) => ({
        ...prev,
        circle_name: filters.circle,
        user_type: filters.emp_type,
        user_email: '',
        l1_admin_id: d?.l1_admin_id ?? l1?.id ?? null,
        l2_admin_id: d?.l2_admin_id ?? l2?.id ?? null,
        l3_admin_id: d?.l3_admin_id ?? l3?.id ?? null,
      }));
      setLevelLabels({
        l1: labelFor(l1),
        l2: labelFor(l2),
        l3: labelFor(l3),
      });
      setView('details');
    } catch {
      setContactError('Network error. Please try again.');
    } finally {
      setContactLoading(false);
    }
  }, [filters.circle, filters.emp_type, getAuthHeaders]);

  const handleSearch = useCallback(async () => {
    const hasIdentifier = (filters.identifier || '').trim();
    const hasCircleAndType = filters.circle && filters.emp_type;
    if (!hasIdentifier && !hasCircleAndType) {
      setSearchError('Enter Employee Email/ID or select both Circle and Employee Type.');
      return;
    }
    setSearchError('');
    setSearchLoading(true);
    try {
      const params = new URLSearchParams();
      if (filters.circle) params.set('circle', filters.circle);
      if (filters.emp_type) params.set('emp_type', filters.emp_type);
      if (filters.identifier?.trim()) params.set('identifier', filters.identifier.trim());
      const res = await fetch(`${API_BASE}/api/managers/search?${params}`, { headers: getAuthHeaders() });
      const data = await res.json();
      if (!res.ok) {
        setSearchError(data.message || 'Search failed');
        setEmployees([]);
        return;
      }
      setEmployees(data.employees || []);
      hasSearchedRef.current = true;
    } catch {
      setSearchError('Network error. Please try again.');
      setEmployees([]);
    } finally {
      setSearchLoading(false);
    }
  }, [filters.circle, filters.emp_type, filters.identifier, getAuthHeaders]);

  useRefreshOnNavigate(() => {
    if (view === 'search' && (hasSearchedRef.current || employees.length > 0)) {
      handleSearch();
    }
  }, [view]);

  const handleEditManager = useCallback(async (emp) => {
    setSelectedEmployee(emp);
    setContactError('');
    setSubmitSuccess(false);
    setContactLoading(true);
    setForm((prev) => ({
      ...prev,
      circle_name: emp.circle || filters.circle,
      user_type: emp.emp_type || filters.emp_type,
      user_email: emp.email || '',
    }));
    try {
      const params = new URLSearchParams({
        circle: emp.circle || filters.circle,
        emp_type: emp.emp_type || filters.emp_type,
      });
      if (emp.email) params.set('user_email', emp.email);
      const res = await fetch(`${API_BASE}/api/managers/contact?${params}`, { headers: getAuthHeaders() });
      const data = await res.json();
      if (!res.ok) {
        setContactError(data.message || 'Failed to load manager contact');
        setContactLoading(false);
        return;
      }
      const d = data.data;
      const l1 = d?.l1;
      const l2 = d?.l2;
      const l3 = d?.l3;
      const labelFor = (row) =>
        row?.email ? `${row.name || row.email} (${row.email})` : (row?.name || '');
      setForm((prev) => ({
        ...prev,
        circle_name: emp.circle || filters.circle,
        user_type: emp.emp_type || filters.emp_type,
        user_email: emp.email || '',
        l1_admin_id: d?.l1_admin_id ?? l1?.id ?? null,
        l2_admin_id: d?.l2_admin_id ?? l2?.id ?? null,
        l3_admin_id: d?.l3_admin_id ?? l3?.id ?? null,
      }));
      setLevelLabels({
        l1: labelFor(l1),
        l2: labelFor(l2),
        l3: labelFor(l3),
      });
      setView('details');
    } catch {
      setContactError('Network error. Please try again.');
    } finally {
      setContactLoading(false);
    }
  }, [filters.circle, filters.emp_type, getAuthHeaders]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSubmitError('');
    setSubmitSuccess(false);
    setSubmitLoading(true);
    try {
      const res = await fetch(`${API_BASE}/api/managers/contact`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
        body: JSON.stringify({
          circle_name: form.circle_name,
          user_type: form.user_type,
          user_email: form.user_email || null,
          l1_admin_id: form.l1_admin_id || null,
          l2_admin_id: form.l2_admin_id || null,
          l3_admin_id: form.l3_admin_id || null,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setSubmitError(data.message || 'Failed to save');
        return;
      }
      setSubmitSuccess(true);
    } catch {
      setSubmitError('Network error. Please try again.');
    } finally {
      setSubmitLoading(false);
    }
  };

  const handleBackFromDetails = () => {
    const returnToSearch = Boolean(selectedEmployee);
    setSelectedEmployee(null);
    setContactError('');
    setSubmitError('');
    setSubmitSuccess(false);
    setView(returnToSearch ? 'search' : 'assign');
  };

  const renderLevelPicker = (level) => {
    const meta = LEVELS.find((item) => item.key === level);
    const selected = Boolean(form[`${level}_admin_id`]);
    const open = pickerOpenFor === level;
    return (
      <article key={level} className={`um-level${selected ? ' is-set' : ''}`}>
        <header className="um-level__head">
          <span className="um-level__badge">{level.toUpperCase()}</span>
          <div>
            <h3>{meta.title}</h3>
            <p>{meta.hint}</p>
          </div>
          {selected ? (
            <button type="button" className="um-clear" onClick={() => clearPickerSelection(level)}>
              Clear
            </button>
          ) : null}
        </header>
        <div className="um-typeahead">
          <input
            type="text"
            placeholder="Search by name, email or employee ID"
            value={open ? pickerSearchTerm : displayValue(level)}
            onFocus={() => openPicker(level)}
            onChange={(e) => open && setPickerSearchTerm(e.target.value)}
            autoComplete="off"
          />
          {open ? (
            <div className="um-typeahead__list">
              {pickerLoading ? <div className="um-typeahead__empty">Searching…</div> : null}
              {!pickerLoading && !pickerSearchTerm.trim() ? (
                <div className="um-typeahead__empty">Type at least one character. Up to 50 matches.</div>
              ) : null}
              {!pickerLoading && pickerSearchTerm.trim() && pickerResults.length === 0 ? (
                <div className="um-typeahead__empty">No matches. Try different text.</div>
              ) : null}
              {!pickerLoading && pickerResults.map((person) => (
                <button
                  key={person.id}
                  type="button"
                  className="um-typeahead__item"
                  onClick={() => selectPickerEmployee(level, person)}
                >
                  <strong>{person.name || person.email}</strong>
                  <span>{person.email}{person.emp_id ? ` · ${person.emp_id}` : ''}</span>
                </button>
              ))}
            </div>
          ) : null}
        </div>
      </article>
    );
  };

  if (view === 'details') {
    return (
      <PageShell
        onBack={handleBackFromDetails}
        backLabel={selectedEmployee ? 'Back to search' : 'Back to assign'}
        kicker={selectedEmployee ? 'One employee' : 'Circle + department'}
        title={selectedEmployee
          ? selectedEmployee.name || selectedEmployee.email || 'Manager contact'
          : 'Manager contact'}
        subtitle={selectedEmployee
          ? 'Set L1, L2 and L3 for this employee. This overrides the default for their circle and department.'
          : 'Set default L1, L2 and L3 for everyone in this circle and department.'}
      >
        <div className="um-card">
          <dl className="um-meta">
            <div>
              <dt>Circle</dt>
              <dd><MapPin size={14} /> {form.circle_name || '—'}</dd>
            </div>
            <div>
              <dt>Department</dt>
              <dd><Building2 size={14} /> {form.user_type || '—'}</dd>
            </div>
            {form.user_email ? (
              <div>
                <dt>Employee</dt>
                <dd>{form.user_email}</dd>
              </div>
            ) : (
              <div>
                <dt>Applies to</dt>
                <dd>All employees in this combo</dd>
              </div>
            )}
          </dl>

          {contactLoading ? <p className="um-status">Loading current managers…</p> : null}
          {contactError ? <p className="um-alert um-alert--error">{contactError}</p> : null}
          {submitSuccess ? <p className="um-alert um-alert--ok">Manager contact saved successfully.</p> : null}
          {submitError ? <p className="um-alert um-alert--error">{submitError}</p> : null}

          {!contactLoading ? (
            <form className="um-form" onSubmit={handleSubmit}>
              <div className="um-levels" ref={pickerContainerRef}>
                {LEVELS.map((item) => renderLevelPicker(item.key))}
              </div>
              <div className="um-actions">
                <button type="submit" className="um-primary" disabled={submitLoading}>
                  {submitLoading ? 'Saving…' : 'Save managers'}
                </button>
              </div>
            </form>
          ) : null}
        </div>
      </PageShell>
    );
  }

  if (view === 'landing') {
    return (
      <PageShell
        onBack={onBack}
        backLabel="Back to Updates"
        title="Update Manager"
        subtitle="Assign the approval chain for a whole circle and department, or for one employee."
      >
        <div className="um-choice">
          <button
            type="button"
            className="um-choice__card"
            onClick={() => {
              setView('assign');
              setContactError('');
              setSubmitError('');
              setSearchError('');
              if (!filters.circle && circleOptions[0]) setFilters((f) => ({ ...f, circle: circleOptions[0] }));
              if (!filters.emp_type && empTypeOptions[0]) setFilters((f) => ({ ...f, emp_type: empTypeOptions[0] }));
            }}
          >
            <span className="um-choice__icon um-choice__icon--assign"><UserPlus size={22} /></span>
            <span className="um-choice__tag">Group default</span>
            <h2>Assign by circle and department</h2>
            <p>Set L1, L2 and L3 once. Everyone in that circle and employee type uses these managers unless a person has their own row.</p>
          </button>
          <button
            type="button"
            className="um-choice__card"
            onClick={() => {
              setView('search');
              setContactError('');
              setSubmitError('');
              setSearchError('');
            }}
          >
            <span className="um-choice__icon um-choice__icon--search"><Users size={22} /></span>
            <span className="um-choice__tag">One person</span>
            <h2>Search an employee</h2>
            <p>Find someone by email, ID, circle or department, then set managers only for that person.</p>
          </button>
        </div>
      </PageShell>
    );
  }

  if (view === 'assign') {
    return (
      <PageShell
        onBack={() => setView('landing')}
        backLabel="Back"
        title="Assign by circle and department"
        subtitle="These managers become the default for every employee in the selected combo."
      >
        <div className="um-card">
          <div className="um-filters">
            <label>
              <span>Circle</span>
              <select value={filters.circle} onChange={(e) => setFilters((f) => ({ ...f, circle: e.target.value }))}>
                {circleOptions.map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
            </label>
            <label>
              <span>Employee type</span>
              <select value={filters.emp_type} onChange={(e) => setFilters((f) => ({ ...f, emp_type: e.target.value }))}>
                {empTypeOptions.map((t) => (
                  <option key={t} value={t}>{t}</option>
                ))}
              </select>
            </label>
          </div>
          <p className="um-preview">
            Next step: L1 / L2 / L3 for <strong>{filters.circle || '—'}</strong> · <strong>{filters.emp_type || '—'}</strong>
          </p>
          <div className="um-actions">
            <button
              type="button"
              className="um-primary"
              onClick={handleAssignManager}
              disabled={contactLoading}
            >
              <UserPlus size={18} /> {contactLoading ? 'Loading…' : 'Continue to managers'}
            </button>
          </div>
          {contactError ? <p className="um-alert um-alert--error">{contactError}</p> : null}
        </div>
      </PageShell>
    );
  }

  return (
    <PageShell
      wide
      onBack={() => setView('landing')}
      backLabel="Back"
      title="Search employees"
      subtitle="Use circle and department, or email / employee ID, then open that person’s managers."
    >
      <div className="um-card">
        <div className="um-filters um-filters--three">
          <label>
            <span>Circle</span>
            <select value={filters.circle} onChange={(e) => setFilters((f) => ({ ...f, circle: e.target.value }))}>
              <option value="">Any</option>
              {circleOptions.map((c) => (
                <option key={c} value={c}>{c}</option>
              ))}
            </select>
          </label>
          <label>
            <span>Employee type</span>
            <select value={filters.emp_type} onChange={(e) => setFilters((f) => ({ ...f, emp_type: e.target.value }))}>
              <option value="">Any</option>
              {empTypeOptions.map((t) => (
                <option key={t} value={t}>{t}</option>
              ))}
            </select>
          </label>
          <label>
            <span>Email or employee ID</span>
            <input
              type="text"
              placeholder="Optional if circle and type are set"
              value={filters.identifier}
              onChange={(e) => setFilters((f) => ({ ...f, identifier: e.target.value }))}
            />
          </label>
        </div>
        <div className="um-actions">
          <button type="button" className="um-primary" onClick={handleSearch} disabled={searchLoading}>
            <Search size={18} /> {searchLoading ? 'Searching…' : 'Search'}
          </button>
        </div>
        {searchError ? <p className="um-alert um-alert--error">{searchError}</p> : null}
      </div>

      {employees.length > 0 ? (
        <div className="um-table-wrap">
          <div className="um-table-head">
            <h2>Results</h2>
            <span>{employees.length} employee{employees.length === 1 ? '' : 's'}</span>
          </div>
          <table className="um-table">
            <thead>
              <tr>
                <th>Employee</th>
                <th>Email</th>
                <th>ID</th>
                <th>Circle</th>
                <th>Department</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {employees.map((emp) => (
                <tr key={emp.id}>
                  <td className="wrap-long"><strong>{emp.name || '—'}</strong></td>
                  <td className="wrap-long">{emp.email || '—'}</td>
                  <td>{emp.emp_id || '—'}</td>
                  <td>{emp.circle || '—'}</td>
                  <td>{emp.emp_type || '—'}</td>
                  <td>
                    <button
                      type="button"
                      className="um-row-btn"
                      onClick={() => handleEditManager(emp)}
                      disabled={contactLoading}
                    >
                      Edit managers
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </PageShell>
  );
};
