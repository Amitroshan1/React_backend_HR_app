import React, { useState, useCallback, useRef } from 'react';
import { ArrowLeft, ArrowRight, Search, SearchX, Users } from 'lucide-react';
import { useLocation } from 'react-router-dom';
import './UpdateSignUp.css';
import { getAccessToken } from "../../utils/authSession";
import { fetchWithTimeout } from "../../utils/networkStatus";

const API_BASE = '/api/HumanResource';

const EMP_TYPE_OPTIONS = ['Software Developer', 'Human Resource', 'Accounts', 'Admin'];
const CIRCLE_OPTIONS = ['NHQ', 'Delhi', 'Mumbai', 'Bangalore', 'Hyderabad'];

export const UpdateSignUp = ({
  onBack,
  onOpenSignupForEmployee,
  empTypeOptions = EMP_TYPE_OPTIONS,
  circleOptions = CIRCLE_OPTIONS,
  persistedSearch = null,
  onPersistSearch,
  listRefreshKey = 0,
}) => {
  const { pathname, search } = useLocation();
  const activeSearch = useRef(null);
  const timer = useRef(null);
  const [filters, setFilters] = useState(() => ({
    emp_type: persistedSearch?.filters?.emp_type ?? empTypeOptions[0] ?? '',
    circle: persistedSearch?.filters?.circle ?? circleOptions[0] ?? '',
  }));
  const [employees, setEmployees] = useState(() => persistedSearch?.employees ?? []);
  const [searchLoading, setSearchLoading] = useState(true);
  const [searchError, setSearchError] = useState('');
  const [detailLoadingEmail, setDetailLoadingEmail] = useState(null); // email of row being loaded
  const [detailError, setDetailError] = useState('');

  const getAuthHeaders = useCallback(() => {
    const token = getAccessToken();
    return token ? { Authorization: `Bearer ${token}` } : {};
  }, []);

  const handleSearch = useCallback(async () => {
    window.clearTimeout(timer.current);
    activeSearch.current?.abort();
    const controller = new AbortController();
    activeSearch.current = controller;
    setDetailError('');
    setSearchError('');
    setSearchLoading(true);
    try {
      const params = new URLSearchParams({ emp_type: filters.emp_type, circle: filters.circle });
      const res = await fetchWithTimeout(API_BASE + '/employee/search?' + params, {
        headers: getAuthHeaders(),
        signal: controller.signal,
      }, 15000);
      const data = await res.json();
      if (controller.signal.aborted) return;
      if (!res.ok || data.success === false || !Array.isArray(data.employees)) {
        setSearchError(data.message || 'Search failed. Please try again.');
        return;
      }
      setEmployees(data.employees);
      onPersistSearch?.({ filters: { emp_type: filters.emp_type, circle: filters.circle }, employees: data.employees });
    } catch (err) {
      if (!controller.signal.aborted) {
        setSearchError(err instanceof SyntaxError ? 'Search failed. Please try again.' : err?.message || 'Network error. Please try again.');
      }
    } finally {
      if (!controller.signal.aborted) setSearchLoading(false);
    }
  }, [filters.emp_type, filters.circle, getAuthHeaders, onPersistSearch]);

  React.useEffect(() => {
    if (!empTypeOptions.length || !circleOptions.length) return;
    setFilters((prev) => ({
      emp_type: empTypeOptions.includes(prev.emp_type) ? prev.emp_type : empTypeOptions[0] || '',
      circle: circleOptions.includes(prev.circle) ? prev.circle : circleOptions[0] || '',
    }));
  }, [empTypeOptions, circleOptions]);

  React.useEffect(() => {
    if (!filters.emp_type || !filters.circle) return undefined;
    const timeout = window.setTimeout(handleSearch, 250);
    timer.current = timeout;
    return () => {
      window.clearTimeout(timeout);
      activeSearch.current?.abort();
    };
  }, [filters.emp_type, filters.circle, handleSearch, pathname, search, listRefreshKey]);

  function changeFilter(key, value) {
    if (filters[key] === value) return;
    setSearchLoading(true);
    setSearchError('');
    setDetailError('');
    setFilters(prev => ({ ...prev, [key]: value }));
  }

  const handleViewDetails = useCallback(async (emp) => {
    setDetailError('');
    setDetailLoadingEmail(emp.email);
    try {
      const res = await fetch(`${API_BASE}/employee/by-email/${encodeURIComponent(emp.email)}`, {
        headers: getAuthHeaders(),
      });
      const data = await res.json();
      if (!res.ok) {
        setDetailError(data.message || 'Failed to load employee');
        setDetailLoadingEmail(null);
        return;
      }
      const e = data.employee;
      if (onOpenSignupForEmployee) {
        onOpenSignupForEmployee({
          notice_period_days: e.notice_period_days,
          user_name: e.user_name || '',
          first_name: e.first_name || '',
          email: e.email || '',
          emp_id: e.emp_id || '',
          mobile: e.mobile || '',
          doj: e.doj || '',
          circle: e.circle || '',
          emp_type: e.emp_type || '',
          designation: e.designation || '',
          employment_status: e.employment_status || 'probation',
          probation_start_date: e.probation_start_date || '',
          probation_end_date: e.probation_end_date || '',
          probation_duration_months: e.probation_duration_months != null ? e.probation_duration_months : 6,
        });
      }
    } catch {
      setDetailError('Network error. Please try again.');
    } finally {
      setDetailLoadingEmail(null);
    }
  }, [getAuthHeaders, onOpenSignupForEmployee]);

  const ready = Boolean(filters.emp_type && filters.circle);
  return (
    <div className="update-signup-page">
      <div className="us-shell">
        <button type="button" className="us-back" onClick={onBack}>
          <ArrowLeft size={17} /> Back to Updates
        </button>
        <section className="us-card" aria-labelledby="us-heading">
          <div className="us-heading">
            <span className="us-icon"><Users size={23} /></span>
            <div>
              <h2 id="us-heading">Find an employee</h2>
              <p>Choose a department and circle to view or update employee details.</p>
            </div>
          </div>
          <div className="us-filters">
            <label>Department
              <select value={filters.emp_type} onChange={e => changeFilter('emp_type', e.target.value)}>
                {empTypeOptions.map(t => <option key={t}>{t}</option>)}
              </select>
            </label>
            <label>Circle
              <select value={filters.circle} onChange={e => changeFilter('circle', e.target.value)}>
                {circleOptions.map(c => <option key={c}>{c}</option>)}
              </select>
            </label>
            <button type="button" className="us-search" onClick={handleSearch} disabled={!ready || searchLoading}>
              <Search size={18} /> {searchLoading && ready ? 'Searching…' : 'Search'}
            </button>
          </div>
          <div className="us-results">
            {!ready ? <p className="us-state">Select a department and circle.</p>
              : searchLoading ? <p className="us-state" role="status">Finding employees…</p>
              : searchError ? <p className="us-error" role="alert">{searchError}</p>
              : employees.length === 0 ? (
                <div className="us-state" role="status">
                  <span className="us-icon"><SearchX size={25} /></span>
                  <strong>No employees found</strong>
                  <p>Try a different department or circle.</p>
                </div>
              ) : (
                <>
                  <h3 role="status">{employees.length} {employees.length === 1 ? 'employee' : 'employees'} found</h3>
                  {detailError && <p className="us-error" role="alert">{detailError}</p>}
                  <table aria-label="Matching employees">
                    <thead><tr><th>Employee ID</th><th>First name</th><th>Action</th></tr></thead>
                    <tbody>
                      {employees.map(emp => (
                        <tr key={emp.email}>
                          <td>{emp.emp_id || '—'}</td>
                          <td>{emp.first_name || '—'}</td>
                          <td>
                            <button type="button" className="us-view" onClick={() => handleViewDetails(emp)}
                              disabled={detailLoadingEmail !== null}>
                              {detailLoadingEmail === emp.email ? 'Opening…' : 'View details'} <ArrowRight size={15} />
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </>
              )}
          </div>
        </section>
      </div>
    </div>
  );
};
