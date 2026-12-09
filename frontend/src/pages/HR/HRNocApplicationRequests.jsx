import { useCallback, useMemo, useState } from 'react';
import { ArrowLeft, Download, Eye, RefreshCw, Upload } from 'lucide-react';
import { useRefreshOnNavigate } from '../../hooks/useRefreshOnNavigate';
import { formatDateDDMMYYYY } from '../../utils/dateFormat';
import './offboarding-ui.css';
import './HRNocApplicationRequests.css';
import { getAccessToken } from "../../utils/authSession";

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

function requestStatus(request) {
  return WORKFLOW_LABELS[request.workflow_status] || (request.hr_document ? 'Document uploaded' : 'Pending HR');
}

function statusCategory(request) {
  return request.workflow_status || 'pending_hr';
}

function statusClass(status) {
  const normalized = String(status || '').toLowerCase();
  if (normalized.includes('approved') || normalized.includes('uploaded') || normalized.includes('responded')) return 'obx-pill--ok';
  if (normalized.includes('rejected')) return 'obx-pill--bad';
  return 'obx-pill--warn';
}

const TYPE_FILTERS = [
  ['all', 'All types'],
  ['banking_bonafide', 'Banking'],
  ['travel_bonafide', 'Visa'],
  ['other', 'Other'],
];

const STATUS_FILTERS = [
  ['all', 'All'],
  ['pending', 'Pending HR'],
  ['pending_admin', 'Pending Admin'],
  ['approved', 'Approved'],
  ['rejected', 'Rejected'],
  ['responded', 'Responded'],
];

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

  const loadHistory = useCallback(async (status = historyFilter) => {
    setHistoryLoading(true);
    try {
      const response = await fetch(
        `${HR_API_BASE}/noc-applications/history?status=${encodeURIComponent(status)}`,
        { headers: authHeaders() }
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
      setRequests((data.requests || []).filter((item) => item.request_type !== "exit_no_dues"));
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
      const response = await fetch(`${HR_API_BASE}/noc-applications/${selectedRequest.id}/upload`, { method: 'POST', headers: authHeaders(), body: formData });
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
      setSelectedRequest((current) => current?.id === selectedRequest.id ? {
        ...current,
        status: 'Pending Admin',
        workflow_status: data.workflow_status,
        hr_remarks: data.hr_remarks,
        can_submit_to_admin: false,
      } : current);
      setRemarks(data.hr_remarks || '');
      setNotice(data.message || 'Sent to Admin for approval.');
      await load();
    } catch (err) {
      setError(err.message || 'Unable to submit to Admin.');
    } finally {
      setSubmittingAdmin(false);
    }
  };

  const visibleRequests = useMemo(() => requests.filter((request) => {
    if (typeFilter !== 'all' && request.request_type !== typeFilter) return false;
    if (filter === 'all') return true;
    const cat = statusCategory(request);
    if (filter === 'pending') return cat === 'pending' || cat === 'pending_hr';
    if (filter === 'responded') return cat === 'approved' || cat === 'rejected' || cat === 'responded';
    return cat === filter;
  }), [requests, filter, typeFilter]);

  if (selectedRequest) {
    const responseLocked = ['pending_admin', 'approved'].includes(selectedRequest.workflow_status);
    return (
      <main className="obx hr-noc-layout">
        <header className="obx-head">
          <div>
            <button type="button" className="obx-back" disabled={submittingAdmin || uploading || loading} onClick={() => { setSelectedRequest(null); setError(''); setNotice(''); }}>
              <ArrowLeft size={16} /> Back to employee letters
            </button>
            <h1>Employee letter details</h1>
            <p>Review the request and prepare the HR response.</p>
          </div>
          <div className="obx-actions">
            <button type="button" className="obx-btn" disabled={submittingAdmin || uploading || loading} onClick={() => load({ preserveRemarks: true })}><RefreshCw size={16} /> Refresh</button>
          </div>
        </header>
        {error ? <p className="obx-alert" role="alert">{error}</p> : null}
        {notice ? <p className="obx-alert obx-alert--ok" role="status">{notice}</p> : null}

        <section className="obx-panel">
          <div className="obx-panel-head">
            <h2>{selectedRequest.employee_name || 'Employee'} · {selectedRequest.request_label}</h2>
            <span className={`obx-pill ${statusClass(requestStatus(selectedRequest))}`}>{requestStatus(selectedRequest)}</span>
          </div>
          <div className="obx-sep-detail-grid">
            <div className="obx-sep-field"><span>Employee ID</span><strong>{selectedRequest.employee_id || '—'}</strong></div>
            <div className="obx-sep-field"><span>Email</span><strong>{selectedRequest.email || '—'}</strong></div>
            <div className="obx-sep-field"><span>Circle</span><strong>{selectedRequest.circle || '—'}</strong></div>
            <div className="obx-sep-field"><span>Submitted</span><strong>{formatDateDDMMYYYY(selectedRequest.created_at, '—')}</strong></div>
            {selectedRequest.other_reason ? <div className="obx-sep-field obx-sep-field--full"><span>Reason</span><strong>{selectedRequest.other_reason}</strong></div> : null}
            <div className="obx-sep-field obx-sep-field--full"><span>Request details</span><strong className="obx-sep-reason">{selectedRequest.details || '—'}</strong></div>
          </div>
        </section>

          <section className="obx-panel">
            <div className="obx-panel-head"><h2>HR response document</h2></div>
            {selectedRequest.hr_document ? (
              <div className="obx-row-actions">
                <span>{selectedRequest.hr_document.filename}</span>
                <button type="button" className="obx-link" onClick={() => downloadFile(`${HR_API_BASE}/noc-applications/${selectedRequest.id}/download`, selectedRequest.hr_document.filename)}><Download size={14} /> View / download</button>
              </div>
            ) : <p className="obx-muted">No letter has been uploaded yet.</p>}
            {responseLocked ? (
              <p className="obx-muted">Document locked while with Admin / approved.</p>
            ) : (
              <label className="obx-link obx-upload-label"><Upload size={14} />{uploading ? 'Uploading…' : 'Upload letter'}<input type="file" accept=".pdf,.doc,.docx,.png,.jpg,.jpeg" hidden disabled={uploading || submittingAdmin} onChange={(event) => { uploadFile(event.target.files?.[0]); event.target.value = ''; }} /></label>
            )}
          </section>

          <section className="obx-panel">
            <div className="obx-panel-head"><h2>Submit to Admin</h2></div>
            {selectedRequest.workflow_status === 'pending_admin' ? (
              <p className="obx-alert obx-alert--ok" role="status">Waiting for Admin approval. The employee can view the response after approval.</p>
            ) : selectedRequest.workflow_status === 'approved' ? (
              <p className="obx-alert obx-alert--ok" role="status">Admin approved. The response is available to the employee.</p>
            ) : selectedRequest.workflow_status === 'rejected' ? (
              <p className="obx-alert" role="alert">Admin rejected this submission. Update the document/remarks and submit again. See History for the decision.</p>
            ) : !selectedRequest.hr_document ? (
              <p className="obx-muted">Upload the letter first, then submit to Admin.</p>
            ) : null}
            <label className="obx-sep-remarks">
              HR remarks (optional)
              <textarea rows={4} maxLength={2000} value={remarks} onChange={(event) => setRemarks(event.target.value)} placeholder="Add an update or instructions for the employee." aria-describedby="hr-noc-remarks-help" disabled={responseLocked || submittingAdmin} />
            </label>
            <p id="hr-noc-remarks-help" className="obx-muted">Remarks become visible to the employee after Admin approval.</p>
            {!responseLocked && <div className="obx-actions" style={{ marginTop: 12 }}>
              <button
                type="button"
                className="obx-btn obx-btn--primary"
                disabled={submittingAdmin || uploading || !selectedRequest.can_submit_to_admin}
                onClick={submitToAdmin}
              >
                {submittingAdmin ? 'Submitting…' : 'Submit to Admin for approval'}
              </button>
            </div>}
          </section>
      </main>
    );
  }

  const summary = {
    all: requests.length,
    pending: requests.filter((r) => ['pending', 'pending_hr'].includes(statusCategory(r))).length,
    pending_admin: requests.filter((r) => statusCategory(r) === 'pending_admin').length,
    approved: requests.filter((r) => statusCategory(r) === 'approved').length,
    rejected: requests.filter((r) => statusCategory(r) === 'rejected').length,
    responded: requests.filter((r) => ['approved', 'rejected', 'responded'].includes(statusCategory(r))).length,
  };

  return (
    <main className="obx hr-noc-layout">
      <header className="obx-head">
        <div><button type="button" className="obx-back" onClick={onBack}><ArrowLeft size={16} /> Back to HR</button><h1>Employee letters</h1><p>Prepare letters and track Admin approval.</p></div>
        <div className="obx-actions"><button type="button" className="obx-btn" onClick={() => { load(); if (tab === 'history') loadHistory(); }} disabled={loading}><RefreshCw size={16} /> Refresh</button></div>
      </header>

      <div className="obx-tabs" role="tablist" aria-label="NOC sections">
        <button type="button" role="tab" aria-selected={tab === 'requests'} className={tab === 'requests' ? 'is-active' : ''} onClick={() => setTab('requests')}>Requests</button>
        <button type="button" role="tab" aria-selected={tab === 'history'} className={tab === 'history' ? 'is-active' : ''} onClick={() => { setTab('history'); loadHistory(historyFilter); }}>History</button>
      </div>

      {tab === 'history' ? (
        <>
          <div className="obx-sep-filters" role="tablist" aria-label="letter history filters">
            {[['all', 'All'], ['pending', 'Pending'], ['approved', 'Approved'], ['rejected', 'Rejected']].map(([key, label]) => (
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
          {error ? <p className="obx-alert" role="alert">{error}</p> : null}
          {historyLoading ? <p className="obx-loading">Loading history…</p> : (
            <div className="obx-table-wrap hr-noc-layout__table-wrap">
              <table className="obx-table hr-noc-layout__table hr-noc-layout__table--history">
                <thead><tr><th scope="col">Employee</th><th scope="col">Request</th><th scope="col">File</th><th scope="col">Admin decision</th><th scope="col">Decided</th><th scope="col">Actions</th></tr></thead>
                <tbody>{history.length ? history.map((item) => (
                  <tr key={item.id}>
                    <td data-label="Employee"><strong>{item.employee_name || 'Employee'}</strong><span className="obx-sub">{[item.employee_id, item.email].filter(Boolean).join(' · ') || '—'}</span></td>
                    <td data-label="Request">{item.noc_request_label}</td>
                    <td data-label="File">{item.hr_document_filename || '—'}</td>
                    <td data-label="Admin decision"><span className={`obx-pill ${statusClass(item.status)}`}>{item.status}</span>{item.decision_note ? <span className="obx-sub">{item.decision_note}</span> : null}</td>
                    <td data-label="Decided">{item.decided_by_name || '—'}{item.decided_at ? <span className="obx-sub">{formatDateDDMMYYYY(item.decided_at, '—')}</span> : null}</td>
                    <td data-label="Actions">{item.hr_download_url ? <button type="button" className="obx-link" onClick={() => downloadFile(item.hr_download_url, item.hr_document_filename)}><Download size={14} /> View file</button> : '—'}</td>
                  </tr>
                )) : <tr><td colSpan="6" className="obx-empty">No letter history for this filter.</td></tr>}</tbody>
              </table>
            </div>
          )}
        </>
      ) : (
      <>
      <div className="obx-sep-filters" role="tablist" aria-label="letter request status filters">
        {STATUS_FILTERS.map(([key, label]) => (
          <button key={key} type="button" className={filter === key ? 'is-active' : ''} onClick={() => setFilter(key)}>{label}{typeof summary[key] === 'number' && summary[key] > 0 ? <em>{summary[key]}</em> : null}</button>
        ))}
      </div>
      <div className="obx-sep-filters" role="tablist" aria-label="letter request type filters">
        {TYPE_FILTERS.map(([key, label]) => (
          <button key={key} type="button" className={typeFilter === key ? 'is-active' : ''} onClick={() => setTypeFilter(key)}>{label}</button>
        ))}
      </div>
      {error ? <p className="obx-alert" role="alert">{error}</p> : null}
      {loading ? <p className="obx-loading">Loading employee letters…</p> : (
        <div className="obx-table-wrap hr-noc-layout__table-wrap">
          <table className="obx-table hr-noc-layout__table hr-noc-layout__table--requests">
            <thead><tr><th scope="col">Employee</th><th scope="col">Request</th><th scope="col">Submitted</th><th scope="col">Letter</th><th scope="col">Status</th><th scope="col">Actions</th></tr></thead>
            <tbody>{visibleRequests.length ? visibleRequests.map((request) => {
              const status = requestStatus(request);
              return <tr key={request.id}>
                <td data-label="Employee"><strong>{request.employee_name || 'Employee'}</strong><span className="obx-sub">{[request.employee_id, request.email].filter(Boolean).join(' · ') || '—'}</span></td>
                <td data-label="Request">{request.request_label}{request.other_reason ? <span className="obx-sub">{request.other_reason}</span> : null}</td>
                <td data-label="Submitted">{formatDateDDMMYYYY(request.created_at, '—')}</td>
                <td data-label="Letter">{request.hr_document ? 'Uploaded' : '—'}</td>
                <td data-label="Status"><span className={`obx-pill ${statusClass(status)}`}>{status}</span></td>
                <td data-label="Actions"><button type="button" className="obx-btn obx-btn--primary" onClick={() => openDetails(request)}><Eye size={14} /> View details</button></td>
              </tr>;
            }) : <tr><td colSpan="6" className="obx-empty">No employee letters for this filter.</td></tr>}</tbody>
          </table>
        </div>
      )}
      </>
      )}
    </main>
  );
}
