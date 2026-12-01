import React, { useState, useCallback, useRef } from 'react';
import { ArrowLeft, Search } from 'lucide-react';
import { useRefreshOnNavigate } from '../../hooks/useRefreshOnNavigate';
import './UpdateSignUp.css';
import { getAccessToken } from "../../utils/authSession";
import { notifyWarning } from "../../utils/notify";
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
  const hasSearchedRef = useRef(Boolean(persistedSearch?.employees?.length));
  const [filters, setFilters] = useState(() => ({
    emp_type: persistedSearch?.filters?.emp_type ?? empTypeOptions[0] ?? EMP_TYPE_OPTIONS[0],
    circle: persistedSearch?.filters?.circle ?? circleOptions[0] ?? CIRCLE_OPTIONS[0],
  }));
  const [employees, setEmployees] = useState(() => persistedSearch?.employees ?? []);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState('');
  const [emptyMessage, setEmptyMessage] = useState(() => persistedSearch?.emptyMessage || '');
  const [hasSearched, setHasSearched] = useState(() => (
    Boolean(persistedSearch?.emptyMessage)
    || Array.isArray(persistedSearch?.employees)
  ));
  const [detailLoadingEmail, setDetailLoadingEmail] = useState(null); // email of row being loaded
  const [detailError, setDetailError] = useState('');

  const getAuthHeaders = useCallback(() => {
    const token = getAccessToken();
    return token ? { Authorization: `Bearer ${token}` } : {};
  }, []);

  const noEmployeeMessage = (empType, circle, apiMessage) => {
    const fromApi = typeof apiMessage === "string" ? apiMessage.trim() : "";
    if (fromApi) return fromApi;
    return `No employee exists for ${empType} in ${circle}. Select a different department or circle and search again.`;
  };

  const handleSearch = useCallback(async () => {
    if (!filters.emp_type || !filters.circle) {
      setSearchError("Select both department and circle to search.");
      return;
    }
    setSearchError("");
    setEmptyMessage("");
    setSearchLoading(true);
    try {
      const params = new URLSearchParams({
        emp_type: filters.emp_type,
        circle: filters.circle,
      });
      const res = await fetchWithTimeout(`${API_BASE}/employee/search?${params}`, {
        headers: getAuthHeaders(),
      }, 15000);
      const data = await res.json().catch(() => ({}));
      const list = Array.isArray(data.employees) ? data.employees : [];
      setEmployees(list);
      setHasSearched(true);
      hasSearchedRef.current = true;

      if (list.length > 0) {
        if (onPersistSearch) {
          onPersistSearch({
            filters: { emp_type: filters.emp_type, circle: filters.circle },
            employees: list,
            emptyMessage: "",
          });
        }
        return;
      }

      const emptyMsg = noEmployeeMessage(filters.emp_type, filters.circle, data.message);
      if (res.status === 401 || res.status === 403) {
        setSearchError(data.message || "Please log in again to search employees.");
      } else if (res.status >= 500) {
        setSearchError(data.message || "Search failed. Please try again.");
      } else {
        setEmptyMessage(emptyMsg);
        notifyWarning(emptyMsg);
      }
      if (onPersistSearch) {
        onPersistSearch({
          filters: { emp_type: filters.emp_type, circle: filters.circle },
          employees: [],
          emptyMessage: emptyMsg,
        });
      }
    } catch (err) {
      setEmployees([]);
      setHasSearched(true);
      hasSearchedRef.current = true;
      setSearchError(err?.message || "Network error. Please try again.");
    } finally {
      setSearchLoading(false);
    }
  }, [filters.emp_type, filters.circle, getAuthHeaders, onPersistSearch]);

  useRefreshOnNavigate(() => {
    if (hasSearchedRef.current || (persistedSearch?.employees?.length ?? 0) > 0) {
      handleSearch();
    }
  }, [listRefreshKey]);

  React.useEffect(() => {
    setFilters((prev) => ({
      emp_type: prev.emp_type || empTypeOptions[0] || '',
      circle: prev.circle || circleOptions[0] || '',
    }));
  }, [empTypeOptions, circleOptions]);

  React.useEffect(() => {
    if (!filters.emp_type || !filters.circle) return undefined;
    const timer = window.setTimeout(() => {
      handleSearch();
    }, 250);
    return () => window.clearTimeout(timer);
  }, [filters.emp_type, filters.circle, handleSearch]);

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

  // --- SEARCH VIEW ---
  return (
    <div className="update-signup-page">
      <div className="content-container">
        <button type="button" className="btn-back-nav" onClick={onBack}>
          <ArrowLeft size={18} /> Back to Updates
        </button>

        <div className="search-filter-card">
          <div className="search-card-header">
            <h3>Search Employee</h3>
            <p>Select filters to find employees</p>
          </div>
          <div className="filter-row">
            <div className="filter-group">
              <label>Department</label>
              <select
                value={filters.emp_type}
                onChange={(e) => setFilters((f) => ({ ...f, emp_type: e.target.value }))}
              >
                {empTypeOptions.map((t) => (
                  <option key={t} value={t}>{t}</option>
                ))}
              </select>
            </div>
            <div className="filter-group">
              <label>Circle</label>
              <select
                value={filters.circle}
                onChange={(e) => setFilters((f) => ({ ...f, circle: e.target.value }))}
              >
                {circleOptions.map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
            </div>
            <button
              type="button"
              className="btn-search-blue"
              onClick={handleSearch}
              disabled={searchLoading}
            >
              <Search size={18} /> {searchLoading ? 'Searching...' : 'Search'}
            </button>
          </div>
        </div>

        {(searchError || detailError) && (
          <div className="update-signup-banner update-signup-banner--error" role="alert">
            {searchError || detailError}
          </div>
        )}

        {hasSearched && employees.length === 0 && !searchLoading && !searchError && (
          <div className="update-signup-banner update-signup-banner--empty" role="status">
            {emptyMessage
              || `No employee exists for ${filters.emp_type} in ${filters.circle}. Select a different department or circle and search again.`}
          </div>
        )}

        {employees.length > 0 && (
          <div className="results-card">
            <div className="results-header">
              <h3>Search Results</h3>
              <p>{filters.emp_type} employees in {filters.circle}</p>
            </div>
            <div className="table-wrapper">
              <table className="custom-table">
                <thead>
                  <tr>
                    <th>Employee ID</th>
                    <th>First Name</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {employees.map((emp) => (
                    <tr key={emp.email}>
                      <td>{emp.emp_id || '-'}</td>
                      <td className="wrap-long">{emp.first_name || '-'}</td>
                      <td>
                        <button
                          type="button"
                          className="btn-view-details"
                          onClick={() => handleViewDetails(emp)}
                          disabled={detailLoadingEmail !== null}
                        >
                          {detailLoadingEmail === emp.email ? 'Opening...' : 'View Details'}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {hasSearched && employees.length === 0 && !searchLoading && (
          <div className="results-card results-card--empty" role="status">
            <div className="results-header">
              <h3>Search Results</h3>
              <p>{filters.emp_type} employees in {filters.circle}</p>
            </div>
            <p className="results-empty-copy">
              {emptyMessage
                || `No employee exists for ${filters.emp_type} in ${filters.circle}. Select a different department or circle and search again.`}
            </p>
          </div>
        )}

        {!hasSearched && employees.length === 0 && !searchLoading && searchError === '' && (
          <div className="search-hint">
            <p>Select department and circle, then click Search to see results.</p>
          </div>
        )}
      </div>
    </div>
  );
};
