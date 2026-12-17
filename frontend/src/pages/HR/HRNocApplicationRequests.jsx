import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowRight, Building2, CheckCircle2, ChevronLeft, Clock3, Download, Eye, FileText,
  Globe2, RefreshCw, Search, Upload, XCircle,
} from 'lucide-react';
import { useRefreshOnNavigate } from '../../hooks/useRefreshOnNavigate';
import { formatDateDDMMYYYY } from '../../utils/dateFormat';
import { getAccessToken } from '../../utils/authSession';
import './HrDashboard.css';
import './HRNocApplicationRequests.css';

const HR_API_BASE = '/api/HumanResource';

function authHeaders() {
  const token = getAccessToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

const WORKFLOW_LABELS = {
  pending_hr: 'Pending HR',
  pending_admin: 'Pending Admin',
  approved: 'Admin approved',
  rejected: 'Admin rejected',
};

const TYPE_META = {
  banking_bonafide: { label: 'Banking', icon: Building2, tone: 'blue' },
  travel_bonafide: { label: 'Visa', icon: Globe2, tone: 'amber' },
  other: { label: 'Other', icon: FileText, tone: 'purple' },
};

const TYPE_ORDER = ['banking_bonafide', 'travel_bonafide', 'other'];

const STATUS_FILTERS = [
  { key: 'all', label: 'All' },
  { key: 'pending', label: 'Pending HR' },
  { key: 'pending_admin', label: 'Pending Admin' },
  { key: 'approved', label: 'Approved' },
  { key: 'rejected', label: 'Rejected' },
  { key: 'responded', label: 'Responded' },
];

const HISTORY_FILTERS = [
  { key: 'all', label: 'All' },
  { key: 'pending', label: 'Pending' },
  { key: 'approved', label: 'Approved' },
  { key: 'rejected', label: 'Rejected' },
];

function requestStatus(request) {
  return WORKFLOW_LABELS[request.workflow_status] || (request.hr_document ? 'Document uploaded' : 'Pending HR');
}

function statusCategory(request) {
  return request.workflow_status || 'pending_hr';
}

function statusTone(status) {
  const normalized = String(status || '').toLowerCase();
  if (normalized.includes('approved') || normalized.includes('uploaded') || normalized.includes('responded')) return 'ok';
  if (normalized.includes('rejected')) return 'bad';
  if (normalized.includes('admin')) return 'wait';
  return 'warn';
}

function Avatar({ name }) {
  const words = (name || '?').trim().split(/\s+/);
  return <span className="hm-avatar" aria-hidden="true">{words[0][0]}{words.length > 1 && words.at(-1)[0]}</span>;
}

function typeInfo(requestType) {
  return TYPE_META[requestType] || TYPE_META.other;
}

export default function HRNocApplicationRequests({ onBack }) {
  const [requests, setRequests] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [selectedRequest, setSelectedRequest] = useState(null);
  const [remarks, setRemarks] = useState('');
  const [notice, setNotice] = useState('');
  const [uploading, setUploading] = useState(false);
  const [filter, setFilter] = useState('all');
  const [typeFilter, setTypeFilter] = useState('all');
  const [tab, setTab] = useState('requests');
  const [history, setHistory] = useState([]);
  const [historyFilter, setHistoryFilter] = useState('all');
  const [historyLoading, setHistoryLoading] = useState(false);
  const [submittingAdmin, setSubmittingAdmin] = useState(false);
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

  const loadHistory = useCallback(async (status = historyFilter) => {
    setHistoryLoading(true);
    try {
      const response = await fetch(
        `${HR_API_BASE}/noc-applications/history?status=${encodeURIComponent(status)}`,
        { headers: authHeaders() },
      );
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.success) throw new Error(data.message || 'Unable to load letter history.');
      setHistory(data.history || []);
    } catch (err) {
      setError(err.message || 'Unable to load letter history.');
      setHistory([]);
    } finally {
      setHistoryLoading(false);
    }
  }, [historyFilter]);

  const load = useCallback(async ({ preserveRemarks = false } = {}) => {
    setLoading(true);
    setError('');
    try {
      const response = await fetch(`${HR_API_BASE}/noc-applications?scope=letters`, { headers: authHeaders() });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.success) throw new Error(data.message || 'Unable to load employee letters.');
      setRequests((data.requests || []).filter((item) => item.request_type !== 'exit_no_dues'));
      if (selectedRequest) {
        const latest = (data.requests || []).find((item) => String(item.id) === String(selectedRequest.id));
        if (latest) {
          setSelectedRequest(latest);
          if (!preserveRemarks || ['pending_admin', 'approved'].includes(latest.workflow_status)) {
            setRemarks(latest.hr_remarks || '');
          }
        }
      }
    } catch (err) {
      setError(err.message || 'Unable to load employee letters.');
      setRequests([]);
    } finally {
      setLoading(false);
    }
  }, [selectedRequest]);

  useRefreshOnNavigate(load, []);

  const openDetails = (request) => {
    setSelectedRequest(request);
    setRemarks(request.hr_remarks || '');
    setNotice('');
    setError('');
  };

  const uploadFile = async (file) => {
    if (!file || !selectedRequest || uploading) return;
    setUploading(true);
    setError('');
    setNotice('');
    try {
      const formData = new FormData();
      formData.append('file', file);
      const response = await fetch(`${HR_API_BASE}/noc-applications/${selectedRequest.id}/upload`, {
        method: 'POST',
        headers: authHeaders(),
        body: formData,
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.success) throw new Error(data.message || 'Unable to upload the letter.');
      setNotice('Letter uploaded. Submit the response for Admin approval when it is ready.');
      await load({ preserveRemarks: true });
    } catch (err) {
      setError(err.message || 'Unable to upload the letter.');
    } finally {
      setUploading(false);
    }
  };

  const downloadFile = async (url, filename) => {
    if (!url) return;
    setError('');
    try {
      const response = await fetch(url, { headers: authHeaders() });
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.message || 'Unable to download the letter.');
      }
      const objectUrl = URL.createObjectURL(await response.blob());
      const anchor = document.createElement('a');
      anchor.href = objectUrl;
      anchor.download = filename || 'noc-document';
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
    } catch (err) {
      setError(err.message || 'Unable to download the letter.');
    }
  };

  const submitToAdmin = async () => {
    if (!selectedRequest?.can_submit_to_admin || submittingAdmin || uploading) return;
    setSubmittingAdmin(true);
    setError('');
    setNotice('');
    try {
      const response = await fetch(`${HR_API_BASE}/noc-applications/${selectedRequest.id}/submit-admin`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify({ remarks }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.success) throw new Error(data.message || 'Unable to submit to Admin.');
      setSelectedRequest((current) => (current?.id === selectedRequest.id ? {
        ...current,
        status: 'Pending Admin',
        workflow_status: data.workflow_status,
        hr_remarks: data.hr_remarks,
        can_submit_to_admin: false,
      } : current));
      setRemarks(data.hr_remarks || '');
      setNotice(data.message || 'Sent to Admin for approval.');
      await load();
    } catch (err) {
      setError(err.message || 'Unable to submit to Admin.');
    } finally {
      setSubmittingAdmin(false);
    }
  };

  const summary = useMemo(() => ({
    all: requests.length,
    pending: requests.filter((r) => ['pending', 'pending_hr'].includes(statusCategory(r))).length,
    pending_admin: requests.filter((r) => statusCategory(r) === 'pending_admin').length,
    approved: requests.filter((r) => statusCategory(r) === 'approved').length,
    rejected: requests.filter((r) => statusCategory(r) === 'rejected').length,
    responded: requests.filter((r) => ['approved', 'rejected', 'responded'].includes(statusCategory(r))).length,
  }), [requests]);

  const visibleRequests = useMemo(() => {
    const q = search.trim().toLowerCase();
    return requests.filter((request) => {
      if (typeFilter !== 'all' && request.request_type !== typeFilter) return false;
      if (filter !== 'all') {
        const cat = statusCategory(request);
        if (filter === 'pending') {
          if (!(cat === 'pending' || cat === 'pending_hr')) return false;
        } else if (filter === 'responded') {
          if (!['approved', 'rejected', 'responded'].includes(cat)) return false;
        } else if (cat !== filter) {
          return false;
        }
      }
      if (!q) return true;
      return [
        request.employee_name,
        request.employee_id,
        request.email,
        request.request_label,
        request.other_reason,
        request.details,
        typeInfo(request.request_type).label,
      ].join(' ').toLowerCase().includes(q);
    });
  }, [requests, filter, typeFilter, search]);

  const groupedRequests = useMemo(() => {
    const groups = TYPE_ORDER.map((id) => ({
      id,
      ...typeInfo(id),
      items: visibleRequests.filter((r) => (r.request_type || 'other') === id
        || (!(r.request_type in TYPE_META) && id === 'other')),
    })).filter((group) => group.items.length > 0);

    if (typeFilter !== 'all') {
      return groups.filter((group) => group.id === typeFilter);
    }
    return groups;
  }, [visibleRequests, typeFilter]);

  const visibleHistory = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return history;
    return history.filter((item) => [
      item.employee_name,
      item.employee_id,
      item.email,
      item.noc_request_label,
      item.status,
      item.decision_note,
      item.hr_document_filename,
    ].join(' ').toLowerCase().includes(q));
  }, [history, search]);

  if (selectedRequest) {
    const responseLocked = ['pending_admin', 'approved'].includes(selectedRequest.workflow_status);
    const meta = typeInfo(selectedRequest.request_type);
    const TypeIcon = meta.icon;
    const status = requestStatus(selectedRequest);
    return (
      <div className="hr-mint hr-mint--letters hr-mint--full">
        <header className="hm-hero hm-letters-hero">
          <div>
            <button
              type="button"
              className="hm-crumb"
              disabled={submittingAdmin || uploading || loading}
              onClick={() => { setSelectedRequest(null); setError(''); setNotice(''); }}
            >
              <ChevronLeft size={18} aria-hidden /> Employee letters
            </button>
            <h2>{selectedRequest.employee_name || 'Employee'}</h2>
            <span>{selectedRequest.request_label} · Prepare the response and send it for Admin approval.</span>
          </div>
          <div className="hm-letters-hero__meta">
            <span className={`hm-letters-status hm-letters-status--${statusTone(status)}`}>{status}</span>
            <button
              type="button"
              disabled={submittingAdmin || uploading || loading}
              onClick={() => load({ preserveRemarks: true })}
            >
              <RefreshCw size={16} /> Refresh
            </button>
          </div>
        </header>

        {error ? <p className="hm-letters-alert" role="alert">{error}</p> : null}
        {notice ? <p className="hm-letters-alert hm-letters-alert--ok" role="status">{notice}</p> : null}

        <section className="hm-panel">
          <div className="hm-row">
            <div className="hm-letters-identity">
              <Avatar name={selectedRequest.employee_name} />
              <div>
                <h2>{selectedRequest.employee_name || 'Employee'}</h2>
                <small>{[selectedRequest.employee_id, selectedRequest.email].filter(Boolean).join(' · ') || '—'}</small>
              </div>
            </div>
            <span className={`hm-icon hm-${meta.tone}`}><TypeIcon /></span>
          </div>
          <div className="hm-letters-facts">
            <div><span>Circle</span><b>{selectedRequest.circle || '—'}</b></div>
            <div><span>Submitted</span><b>{formatDateDDMMYYYY(selectedRequest.created_at, '—')}</b></div>
            <div><span>Type</span><b>{meta.label}</b></div>
            <div><span>Letter</span><b>{selectedRequest.hr_document ? 'Uploaded' : 'Not uploaded'}</b></div>
          </div>
          {selectedRequest.other_reason ? (
            <p className="hm-letters-note"><span>Reason</span>{selectedRequest.other_reason}</p>
          ) : null}
          <p className="hm-letters-note"><span>Request details</span>{selectedRequest.details || '—'}</p>
        </section>

        <div className="hm-letters-detail-grid">
          <section className="hm-panel">
            <h2>HR response document</h2>
            {selectedRequest.hr_document ? (
              <div className="hm-letters-file">
                <FileText size={18} />
                <div>
                  <b>{selectedRequest.hr_document.filename}</b>
                  <small>Ready for Admin review once submitted</small>
                </div>
                <button
                  type="button"
                  onClick={() => downloadFile(
                    `${HR_API_BASE}/noc-applications/${selectedRequest.id}/download`,
                    selectedRequest.hr_document.filename,
                  )}
                >
                  <Download size={14} /> View
                </button>
              </div>
            ) : (
              <p className="hm-letters-empty-inline">No letter uploaded yet.</p>
            )}
            {responseLocked ? (
              <p className="hm-letters-empty-inline">Document locked while with Admin / approved.</p>
            ) : (
              <label className="hm-letters-upload">
                <Upload size={15} />
                {uploading ? 'Uploading…' : 'Upload letter'}
                <input
                  type="file"
                  accept=".pdf,.doc,.docx,.png,.jpg,.jpeg"
                  hidden
                  disabled={uploading || submittingAdmin}
                  onChange={(event) => {
                    uploadFile(event.target.files?.[0]);
                    event.target.value = '';
                  }}
                />
              </label>
            )}
          </section>

          <section className="hm-panel">
            <h2>Submit to Admin</h2>
            {selectedRequest.workflow_status === 'pending_admin' ? (
              <p className="hm-letters-alert hm-letters-alert--ok" role="status">
                Waiting for Admin approval. The employee can view the response after approval.
              </p>
            ) : selectedRequest.workflow_status === 'approved' ? (
              <p className="hm-letters-alert hm-letters-alert--ok" role="status">
                Admin approved. The response is available to the employee.
              </p>
            ) : selectedRequest.workflow_status === 'rejected' ? (
              <p className="hm-letters-alert" role="alert">
                Admin rejected this submission. Update the document/remarks and submit again. See History for the decision.
              </p>
            ) : !selectedRequest.hr_document ? (
              <p className="hm-letters-empty-inline">Upload the letter first, then submit to Admin.</p>
            ) : null}
            <label className="hm-letters-remarks">
              HR remarks (optional)
              <textarea
                rows={4}
                maxLength={2000}
                value={remarks}
                onChange={(event) => setRemarks(event.target.value)}
                placeholder="Add an update or instructions for the employee."
                aria-describedby="hr-noc-remarks-help"
                disabled={responseLocked || submittingAdmin}
              />
            </label>
            <small id="hr-noc-remarks-help">Remarks become visible to the employee after Admin approval.</small>
            {!responseLocked ? (
              <button
                type="button"
                className="hm-primary hm-letters-submit"
                disabled={submittingAdmin || uploading || !selectedRequest.can_submit_to_admin}
                onClick={submitToAdmin}
              >
                {submittingAdmin ? 'Submitting…' : 'Submit to Admin for approval'}
                <ArrowRight size={16} />
              </button>
            ) : null}
          </section>
        </div>
      </div>
    );
  }

  return (
    <div className="hr-mint hr-mint--letters hr-mint--full">
      <header className="hm-hero hm-letters-hero">
        <div>
          <button type="button" className="hm-crumb" onClick={onBack}>
            <ChevronLeft size={18} aria-hidden /> Back
          </button>
          <h2>Employee letters</h2>
          <span>Prepare response documents and track Admin approval. Press / to search.</span>
        </div>
        <label className="hm-letters-search">
          <Search size={17} aria-hidden />
          <input
            ref={searchRef}
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Employee, letter type, reason…"
            aria-label="Search employee letters"
          />
        </label>
      </header>

      <section className="hm-panel hm-letters-attention" aria-label="Needs attention">
        <div className="hm-row">
          <h2>Needs attention</h2>
          <button
            type="button"
            onClick={() => { load(); if (tab === 'history') loadHistory(); }}
            disabled={loading || historyLoading}
          >
            <RefreshCw size={16} /> Refresh
          </button>
        </div>
        <div className="hm-letters-chips">
          <button
            type="button"
            className={filter === 'pending' && tab === 'requests' ? 'is-active' : ''}
            onClick={() => { setTab('requests'); setFilter('pending'); }}
          >
            <Clock3 size={16} /> Pending HR <b>{summary.pending}</b>
          </button>
          <button
            type="button"
            className={filter === 'pending_admin' && tab === 'requests' ? 'is-active' : ''}
            onClick={() => { setTab('requests'); setFilter('pending_admin'); }}
          >
            <Eye size={16} /> With Admin <b>{summary.pending_admin}</b>
          </button>
          <button
            type="button"
            className={filter === 'approved' && tab === 'requests' ? 'is-active' : ''}
            onClick={() => { setTab('requests'); setFilter('approved'); }}
          >
            <CheckCircle2 size={16} /> Approved <b>{summary.approved}</b>
          </button>
          <button
            type="button"
            className={filter === 'rejected' && tab === 'requests' ? 'is-active' : ''}
            onClick={() => { setTab('requests'); setFilter('rejected'); }}
          >
            <XCircle size={16} /> Rejected <b>{summary.rejected}</b>
          </button>
        </div>
      </section>

      <div className="hm-letters-toolbar">
        <div className="hm-letters-tabs" role="tablist" aria-label="Letter sections">
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'requests'}
            className={tab === 'requests' ? 'is-active' : ''}
            onClick={() => setTab('requests')}
          >
            Requests
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'history'}
            className={tab === 'history' ? 'is-active' : ''}
            onClick={() => { setTab('history'); loadHistory(historyFilter); }}
          >
            History
          </button>
        </div>
        {tab === 'requests' ? (
          <div className="hm-letters-filters" role="tablist" aria-label="Letter type filters">
            <button type="button" className={typeFilter === 'all' ? 'is-active' : ''} onClick={() => setTypeFilter('all')}>
              All types
            </button>
            {TYPE_ORDER.map((key) => {
              const meta = typeInfo(key);
              return (
                <button
                  key={key}
                  type="button"
                  className={typeFilter === key ? 'is-active' : ''}
                  onClick={() => setTypeFilter(key)}
                >
                  <meta.icon size={14} /> {meta.label}
                </button>
              );
            })}
          </div>
        ) : (
          <div className="hm-letters-filters" role="tablist" aria-label="Letter history filters">
            {HISTORY_FILTERS.map(({ key, label }) => (
              <button
                key={key}
                type="button"
                className={historyFilter === key ? 'is-active' : ''}
                onClick={() => { setHistoryFilter(key); loadHistory(key); }}
              >
                {label}
              </button>
            ))}
          </div>
        )}
      </div>

      {tab === 'requests' ? (
        <div className="hm-letters-status-row" role="tablist" aria-label="Letter request status filters">
          {STATUS_FILTERS.map(({ key, label }) => (
            <button
              key={key}
              type="button"
              className={filter === key ? 'is-active' : ''}
              onClick={() => setFilter(key)}
            >
              {label}
              {typeof summary[key] === 'number' && summary[key] > 0 ? <em>{summary[key]}</em> : null}
            </button>
          ))}
        </div>
      ) : null}

      {error ? <p className="hm-letters-alert" role="alert">{error}</p> : null}

      {tab === 'history' ? (
        <section className="hm-panel">
          <div className="hm-row">
            <h2>Decision history</h2>
            <small>{visibleHistory.length} record{visibleHistory.length === 1 ? '' : 's'}</small>
          </div>
          {historyLoading ? (
            <p className="hm-letters-empty-inline" role="status">Loading history…</p>
          ) : visibleHistory.length === 0 ? (
            <div className="hm-letters-empty">
              <FileText size={28} />
              <div>
                <b>No letter history for this filter</b>
                <small>Try another decision status or clear search.</small>
              </div>
            </div>
          ) : (
            <div className="hm-table hm-letters-table">
              {visibleHistory.map((item) => (
                <div key={item.id} className="hm-person hm-letters-row">
                  <div>
                    <Avatar name={item.employee_name} />
                    <div>
                      <b>{item.employee_name || 'Employee'}</b>
                      <small>{[item.employee_id, item.email].filter(Boolean).join(' · ') || '—'}</small>
                    </div>
                  </div>
                  <div>
                    <b>{item.noc_request_label}</b>
                    <small>{item.hr_document_filename || 'No file'}</small>
                  </div>
                  <div>
                    <span className={`hm-letters-status hm-letters-status--${statusTone(item.status)}`}>{item.status}</span>
                    {item.decision_note ? <small>{item.decision_note}</small> : null}
                  </div>
                  <div>
                    <b>{item.decided_by_name || '—'}</b>
                    <small>{formatDateDDMMYYYY(item.decided_at, '—')}</small>
                  </div>
                  {item.hr_download_url ? (
                    <button type="button" onClick={() => downloadFile(item.hr_download_url, item.hr_document_filename)}>
                      <Download size={14} /> File
                    </button>
                  ) : <span />}
                </div>
              ))}
            </div>
          )}
        </section>
      ) : loading ? (
        <section className="hm-panel">
          <p className="hm-letters-empty-inline" role="status">Loading employee letters…</p>
        </section>
      ) : groupedRequests.length === 0 ? (
        <section className="hm-panel hm-letters-empty">
          <FileText size={28} />
          <div>
            <b>No employee letters for this filter</b>
            <small>Try another status, type, or search term.</small>
          </div>
          <button type="button" className="hm-primary" onClick={() => { setFilter('all'); setTypeFilter('all'); setSearch(''); }}>
            Clear filters
          </button>
        </section>
      ) : (
        groupedRequests.map((group) => {
          const TypeIcon = group.icon;
          return (
            <section key={group.id} className="hm-panel" aria-labelledby={`letter-group-${group.id}`}>
              <div className="hm-row">
                <div className="hm-letters-group-head">
                  <span className={`hm-icon hm-${group.tone}`}><TypeIcon /></span>
                  <div>
                    <h2 id={`letter-group-${group.id}`}>{group.label}</h2>
                    <small>{group.items.length} request{group.items.length === 1 ? '' : 's'}</small>
                  </div>
                </div>
              </div>
              <div className="hm-table hm-letters-table">
                {group.items.map((request) => {
                  const status = requestStatus(request);
                  return (
                    <button
                      key={request.id}
                      type="button"
                      className="hm-person hm-letters-row"
                      onClick={() => openDetails(request)}
                    >
                      <div>
                        <Avatar name={request.employee_name} />
                        <div>
                          <b>{request.employee_name || 'Employee'}</b>
                          <small>{[request.employee_id, request.email].filter(Boolean).join(' · ') || '—'}</small>
                        </div>
                      </div>
                      <div>
                        <b>{request.request_label}</b>
                        <small>{request.other_reason || formatDateDDMMYYYY(request.created_at, '—')}</small>
                      </div>
                      <div>
                        <b>{request.hr_document ? 'Uploaded' : 'No letter'}</b>
                        <small>{formatDateDDMMYYYY(request.created_at, '—')}</small>
                      </div>
                      <span className={`hm-letters-status hm-letters-status--${statusTone(status)}`}>{status}</span>
                      <span className="hm-letters-go">Open <ArrowRight size={15} /></span>
                    </button>
                  );
                })}
              </div>
            </section>
          );
        })
      )}
    </div>
  );
}
