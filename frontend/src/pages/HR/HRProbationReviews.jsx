import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle, ArrowRight, CheckCircle2, ChevronLeft, Clock3, Download,
  RefreshCw, Search, ShieldCheck, UserRound,
} from 'lucide-react';
import { useRefreshOnNavigate } from '../../hooks/useRefreshOnNavigate';
import { formatDate } from '../../utils/dateFormat';
import { getAccessToken } from '../../utils/authSession';
import './HrDashboard.css';
import './HRProbationReviews.css';

const API_BASE = '/api/HumanResource';

const STATUS_FILTERS = [
  { value: 'all', label: 'All', countKey: null },
  { value: 'awaiting_hr', label: 'Awaiting HR', countKey: 'awaiting_hr', hot: true },
  { value: 'pending_admin', label: 'Pending Admin', countKey: 'pending_admin' },
  { value: 'pending_manager', label: 'Pending manager', countKey: 'pending_manager' },
  { value: 'overdue', label: 'Overdue', countKey: 'overdue', hot: true },
  { value: 'closed', label: 'Closed', countKey: null },
];

const SUMMARY_KEYS = STATUS_FILTERS.flatMap(({ countKey }) => (countKey ? [countKey] : []));

const RECOMMENDATION_LABELS = {
  confirm: 'Recommend confirmation',
  extend: 'Recommend extension',
  not_recommend: 'Do not recommend',
};

const GROUP_META = {
  awaiting_hr: { label: 'Awaiting HR decision', icon: ShieldCheck, tone: 'blue' },
  pending_admin: { label: 'Pending Admin', icon: Clock3, tone: 'amber' },
  overdue: { label: 'Overdue', icon: AlertTriangle, tone: 'red' },
  pending_manager: { label: 'Pending manager', icon: UserRound, tone: 'purple' },
  closed: { label: 'Closed', icon: CheckCircle2, tone: 'teal' },
};

const GROUP_ORDER = ['awaiting_hr', 'pending_admin', 'overdue', 'pending_manager', 'closed'];

function authHeaders() {
  const token = getAccessToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function parseApiJson(response) {
  const text = await response.text();
  const trimmed = text.trim();
  if (!trimmed) return {};
  if (trimmed.startsWith('<')) {
    const hint = response.status === 404
      ? 'API not found (404). Restart the backend so probation routes are loaded.'
      : `Server returned a web page instead of JSON (${response.status}). Check login and backend logs.`;
    throw new Error(hint);
  }
  try {
    return JSON.parse(trimmed);
  } catch {
    throw new Error(`Invalid response from server (${response.status}). Expected JSON.`);
  }
}

function defaultExtendDate(probationEndDate) {
  if (!probationEndDate) return '';
  try {
    const date = new Date(`${probationEndDate}T00:00:00Z`);
    if (Number.isNaN(date.getTime())) return '';
    const day = date.getUTCDate();
    date.setUTCMonth(date.getUTCMonth() + 3, 1);
    const lastDay = new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + 1, 0)).getUTCDate();
    date.setUTCDate(Math.min(day, lastDay));
    return date.toISOString().slice(0, 10);
  } catch {
    return '';
  }
}

function dayAfter(isoDate) {
  if (!isoDate) return undefined;
  try {
    const d = new Date(`${isoDate}T00:00:00Z`);
    if (Number.isNaN(d.getTime())) return undefined;
    d.setUTCDate(d.getUTCDate() + 1);
    return d.toISOString().slice(0, 10);
  } catch {
    return undefined;
  }
}

function Avatar({ name }) {
  const words = (name || '?').trim().split(/\s+/);
  return <span className="hm-avatar" aria-hidden="true">{words[0][0]}{words.length > 1 && words.at(-1)[0]}</span>;
}

function reviewGroup(review) {
  if (review.awaiting_hr_decision) return 'awaiting_hr';
  if (review.pending_admin_approval) return 'pending_admin';
  if (review.overdue) return 'overdue';
  if (review.status === 'hr_closed' || review.hr_decision) return 'closed';
  return 'pending_manager';
}

export const HRProbationReviews = ({ onBack }) => {
  const [result, setResult] = useState(null);
  const [loadError, setLoadError] = useState('');
  const [reloadVersion, setReloadVersion] = useState(0);
  const latestRequest = useRef(0);
  const [statusFilter, setStatusFilter] = useState('awaiting_hr');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [activeId, setActiveId] = useState(null);
  const [decision, setDecision] = useState('confirmed');
  const [extendedUntil, setExtendedUntil] = useState('');
  const [notes, setNotes] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [closingId, setClosingId] = useState(null);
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
    const requestId = ++latestRequest.current;
    setLoading(true);
    setLoadError('');
    try {
      const params = new URLSearchParams({ status: statusFilter });
      const res = await fetch(`${API_BASE}/probation-reviews?${params.toString()}`, {
        headers: authHeaders(),
      });
      const data = await parseApiJson(res);
      if (!res.ok || !data.success) {
        throw new Error(data.message || 'Failed to load probation reviews');
      }
      if (
        !Array.isArray(data.reviews)
        || SUMMARY_KEYS.some((key) => !Number.isInteger(data.summary?.[key]) || data.summary[key] < 0)
      ) {
        throw new Error('The probation reviews API returned incomplete counts.');
      }
      if (requestId === latestRequest.current) {
        setResult({ filter: statusFilter, reviews: data.reviews, summary: data.summary });
      }
    } catch (err) {
      if (requestId === latestRequest.current) {
        setLoadError(err.message || 'Failed to load probation reviews');
        setResult(null);
      }
    } finally {
      if (requestId === latestRequest.current) setLoading(false);
    }
  }, [statusFilter]);

  useRefreshOnNavigate(load, [statusFilter, reloadVersion]);

  const openDecision = (review) => {
    setActiveId(review.id);
    const rec = review.manager_recommendation;
    if (rec === 'extend') setDecision('extended');
    else if (rec === 'not_recommend') setDecision('failed');
    else setDecision('confirmed');
    setExtendedUntil(defaultExtendDate(review.probation_end_date));
    setNotes('');
    setSuccess('');
    setError('');
  };

  const closeDecision = () => {
    setActiveId(null);
    setNotes('');
    setExtendedUntil('');
  };

  const handleSubmitDecision = async () => {
    if (!activeId) return;
    if (decision === 'extended' && !extendedUntil) {
      setError('Select an extension end date.');
      return;
    }
    setSubmitting(true);
    setError('');
    setSuccess('');
    try {
      const payload = {
        probation_review_id: activeId,
        decision,
        notes,
      };
      if (decision === 'extended') {
        payload.extended_until = extendedUntil;
      }
      const res = await fetch(`${API_BASE}/probation-decision`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...authHeaders(),
        },
        body: JSON.stringify(payload),
      });
      const data = await parseApiJson(res);
      if (!res.ok || !data.success) {
        throw new Error(data.message || 'Failed to submit for Admin approval');
      }
      setSuccess(
        data.message
          || (data.pending_approval ? 'Sent to Admin for approval.' : 'Decision applied.'),
      );
      closeDecision();
      setReloadVersion((version) => version + 1);
    } catch (err) {
      setError(err.message || 'Failed to submit decision');
    } finally {
      setSubmitting(false);
    }
  };

  const closeOverdue = async (review) => {
    const confirmed = window.confirm(
      `Close the overdue probation review for ${review.employee_name}? It will leave the overdue list. Employment status will not change.`,
    );
    if (!confirmed) return;
    setClosingId(review.id);
    setError('');
    setSuccess('');
    try {
      const res = await fetch(`${API_BASE}/probation-reviews/${review.id}/close`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...authHeaders(),
        },
        body: '{}',
      });
      const data = await parseApiJson(res);
      if (!res.ok || !data.success) {
        throw new Error(data.message || 'Could not close this overdue probation review.');
      }
      setSuccess(data.message || 'Overdue probation review closed.');
      setReloadVersion((version) => version + 1);
    } catch (err) {
      setError(err.message || 'Could not close this overdue probation review.');
    } finally {
      setClosingId(null);
    }
  };

  const downloadConfirmationLetter = async (adminId) => {
    try {
      const res = await fetch(`${API_BASE}/employees/${adminId}/confirmation-letter/pdf`, {
        headers: authHeaders(),
      });
      if (!res.ok) {
        const data = await parseApiJson(res);
        throw new Error(data.message || 'Download failed');
      }
      const contentType = res.headers.get('content-type') || '';
      if (!contentType.toLowerCase().startsWith('application/pdf')) {
        throw new Error('The server did not return a confirmation letter PDF.');
      }
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `confirmation-letter-${adminId}.pdf`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setError(err.message || 'Failed to download confirmation letter');
    }
  };

  const summary = result?.summary;
  const reviews = result?.filter === statusFilter ? result.reviews : [];
  const waitingForReviews = loading || (!loadError && result?.filter !== statusFilter);
  const awaitingHr = summary?.awaiting_hr ?? 0;
  const pendingAdmin = summary?.pending_admin ?? 0;
  const pendingManager = summary?.pending_manager ?? 0;
  const overdue = summary?.overdue ?? 0;

  const visibleReviews = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return reviews;
    return reviews.filter((r) => [
      r.employee_name,
      r.employee_email,
      r.emp_id,
      r.status,
      r.hr_decision,
      r.manager_recommendation,
      r.feedback,
      RECOMMENDATION_LABELS[r.manager_recommendation],
    ].join(' ').toLowerCase().includes(q));
  }, [reviews, search]);

  const groupedReviews = useMemo(() => {
    const buckets = Object.fromEntries(GROUP_ORDER.map((id) => [id, []]));
    visibleReviews.forEach((review) => {
      const key = reviewGroup(review);
      (buckets[key] || buckets.pending_manager).push(review);
    });
    return GROUP_ORDER
      .map((id) => ({ id, ...GROUP_META[id], items: buckets[id] }))
      .filter((group) => group.items.length > 0);
  }, [visibleReviews]);

  return (
    <div className="hr-mint hr-mint--probation hr-mint--full">
      <header className="hm-hero hm-probation-hero">
        <div>
          <button type="button" className="hm-crumb" onClick={onBack}>
            <ChevronLeft size={18} aria-hidden /> Hire & onboard
          </button>
          <h2>Probation reviews</h2>
          <span>Review manager feedback and send your decision to Admin for approval. Press / to search.</span>
        </div>
        <label className="hm-probation-search">
          <Search size={17} aria-hidden />
          <input
            ref={searchRef}
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Employee, email, ID, recommendation…"
            aria-label="Search probation reviews"
          />
        </label>
      </header>

      <section className="hm-panel hm-probation-attention" aria-label="Needs attention">
        <div className="hm-row">
          <div>
            <h2>Needs attention</h2>
            <small>Employees receive an email only after Admin approves On role or Extend.</small>
          </div>
          <button type="button" onClick={load} disabled={loading}>
            <RefreshCw size={16} /> Refresh
          </button>
        </div>
        <div className="hm-probation-chips">
          <button
            type="button"
            className={statusFilter === 'awaiting_hr' ? 'is-active' : ''}
            onClick={() => setStatusFilter('awaiting_hr')}
          >
            <ShieldCheck size={16} /> Awaiting HR <b>{awaitingHr}</b>
          </button>
          <button
            type="button"
            className={statusFilter === 'pending_admin' ? 'is-active' : ''}
            onClick={() => setStatusFilter('pending_admin')}
          >
            <Clock3 size={16} /> Pending Admin <b>{pendingAdmin}</b>
          </button>
          <button
            type="button"
            className={statusFilter === 'pending_manager' ? 'is-active' : ''}
            onClick={() => setStatusFilter('pending_manager')}
          >
            <UserRound size={16} /> Pending manager <b>{pendingManager}</b>
          </button>
          <button
            type="button"
            className={statusFilter === 'overdue' ? 'is-active' : ''}
            onClick={() => setStatusFilter('overdue')}
          >
            <AlertTriangle size={16} /> Overdue <b>{overdue}</b>
          </button>
        </div>
      </section>

      <div className="hm-probation-filters" role="tablist" aria-label="Probation status filters">
        {STATUS_FILTERS.map((f) => {
          const count = f.countKey ? summary?.[f.countKey] : null;
          return (
            <button
              key={f.value}
              type="button"
              className={statusFilter === f.value ? 'is-active' : ''}
              aria-pressed={statusFilter === f.value}
              onClick={() => setStatusFilter(f.value)}
            >
              {f.label}
              {count != null && count > 0 ? <em className={f.hot ? 'is-hot' : ''}>{count}</em> : null}
            </button>
          );
        })}
      </div>

      {loadError ? <p className="hm-probation-alert" role="alert">{loadError}</p> : null}
      {error ? <p className="hm-probation-alert" role="alert">{error}</p> : null}
      {success ? <p className="hm-probation-alert hm-probation-alert--ok" role="status">{success}</p> : null}

      {waitingForReviews ? (
        <section className="hm-panel">
          <p className="hm-probation-empty-inline" role="status">Loading…</p>
        </section>
      ) : loadError ? null : groupedReviews.length === 0 ? (
        <section className="hm-panel hm-probation-empty">
          <ShieldCheck size={28} />
          <div>
            <b>No probation reviews found for this filter</b>
            <small>Try another status or clear search.</small>
          </div>
          <button type="button" className="hm-primary" onClick={() => { setStatusFilter('all'); setSearch(''); }}>
            Clear filters
          </button>
        </section>
      ) : (
        groupedReviews.map((group) => {
          const GroupIcon = group.icon;
          return (
            <section key={group.id} className="hm-panel" aria-labelledby={`probation-group-${group.id}`}>
              <div className="hm-row">
                <div className="hm-probation-group-head">
                  <span className={`hm-icon hm-${group.tone}`}><GroupIcon /></span>
                  <div>
                    <h2 id={`probation-group-${group.id}`}>{group.label}</h2>
                    <small>{group.items.length} review{group.items.length === 1 ? '' : 's'}</small>
                  </div>
                </div>
              </div>
              <div className="hm-table hm-probation-table">
                {group.items.map((r) => {
                  const open = activeId === r.id;
                  return (
                    <article
                      key={r.id}
                      className={[
                        'hm-probation-card',
                        r.awaiting_hr_decision ? 'is-awaiting' : '',
                        r.overdue ? 'is-overdue' : '',
                        open ? 'is-open' : '',
                      ].filter(Boolean).join(' ')}
                    >
                      <div className="hm-probation-card__top">
                        <div className="hm-probation-identity">
                          <Avatar name={r.employee_name} />
                          <div>
                            <b>{r.employee_name}</b>
                            <small>{[r.emp_id, r.employee_email].filter(Boolean).join(' · ') || '—'}</small>
                          </div>
                        </div>
                        <div className="hm-probation-pills">
                          {r.awaiting_hr_decision ? <span className="hm-probation-pill hm-probation-pill--new">Manager feedback</span> : null}
                          {r.pending_admin_approval ? <span className="hm-probation-pill hm-probation-pill--admin">Pending Admin</span> : null}
                          {r.overdue ? <span className="hm-probation-pill hm-probation-pill--overdue">Overdue</span> : null}
                        </div>
                      </div>

                      <div className="hm-probation-facts">
                        <div><span>DOJ</span><b>{formatDate(r.doj)}</b></div>
                        <div><span>Probation end</span><b>{formatDate(r.probation_end_date)}</b></div>
                        <div><span>Status</span><b>{r.status === 'hr_closed' ? 'Closed by HR' : (r.status || '—')}</b></div>
                        <div>
                          <span>Manager</span>
                          <b>
                            {r.rating || '—'}
                            {r.manager_recommendation
                              ? ` · ${RECOMMENDATION_LABELS[r.manager_recommendation] || r.manager_recommendation}`
                              : ''}
                          </b>
                        </div>
                      </div>

                      {r.feedback ? (
                        <p className="hm-probation-feedback">
                          <span>Manager feedback</span>
                          {r.feedback}
                        </p>
                      ) : null}

                      {r.hr_decision ? (
                        <p className="hm-probation-meta">
                          Final decision: {r.hr_decision}
                          {r.extended_until ? ` · Extended until ${formatDate(r.extended_until)}` : ''}
                        </p>
                      ) : null}

                      {r.status === 'hr_closed' && !r.hr_decision ? (
                        <p className="hm-probation-meta">
                          Closed from the overdue list. Employment status was not changed.
                        </p>
                      ) : null}

                      {r.pending_admin_approval ? (
                        <p className="hm-probation-pending">
                          Sent to Admin for approval. If rejected, check Request history and submit again.
                        </p>
                      ) : null}

                      {r.hr_decision === 'confirmed' ? (
                        <button
                          type="button"
                          className="hm-probation-secondary"
                          onClick={() => downloadConfirmationLetter(r.admin_id)}
                        >
                          <Download size={14} /> Confirmation letter
                        </button>
                      ) : null}

                      {r.awaiting_hr_decision && open ? (
                        <div className="hm-probation-form">
                          <label>
                            Decision
                            <select value={decision} onChange={(e) => setDecision(e.target.value)}>
                              <option value="confirmed">On role</option>
                              <option value="extended">Extend</option>
                              <option value="failed">Reject</option>
                            </select>
                          </label>
                          {decision === 'extended' ? (
                            <label>
                              Extend until
                              <input
                                type="date"
                                value={extendedUntil}
                                min={dayAfter(r.probation_end_date)}
                                onChange={(e) => setExtendedUntil(e.target.value)}
                                required
                              />
                            </label>
                          ) : null}
                          <label>
                            Notes
                            <textarea
                              value={notes}
                              onChange={(e) => setNotes(e.target.value)}
                              rows={3}
                              placeholder={
                                decision === 'failed'
                                  ? 'Reason for reject (shared with Admin / exit record)'
                                  : 'Optional HR notes for Admin and employee mail'
                              }
                            />
                          </label>
                          <div className="hm-probation-actions">
                            <button type="button" onClick={closeDecision} disabled={submitting}>Cancel</button>
                            <button type="button" className="hm-primary" onClick={handleSubmitDecision} disabled={submitting}>
                              {submitting ? 'Submitting…' : 'Send to Admin for approval'}
                              <ArrowRight size={15} />
                            </button>
                          </div>
                        </div>
                      ) : r.awaiting_hr_decision ? (
                        <button type="button" className="hm-primary hm-probation-decide" onClick={() => openDecision(r)}>
                          Record decision <ArrowRight size={15} />
                        </button>
                      ) : r.overdue ? (
                        <button
                          type="button"
                          className="hm-probation-close"
                          onClick={() => closeOverdue(r)}
                          disabled={closingId === r.id}
                        >
                          {closingId === r.id ? 'Closing…' : 'Close overdue'}
                        </button>
                      ) : null}
                    </article>
                  );
                })}
              </div>
            </section>
          );
        })
      )}
    </div>
  );
};
