import React, { useEffect, useState } from 'react';
import { ArrowRight, ClipboardCheck, Download, FileCheck, RefreshCw, UserRoundCheck } from 'lucide-react';
import { getAccessToken } from '../../utils/authSession';
import { formatDateDDMMYYYY as date } from '../../utils/dateFormat';
import { fetchAndOpenAuthenticatedFile } from '../../utils/openBlobFile';
import SeparationDetail from './SeparationDetail';
import './EmployeeOffboarding.css';

const api = '/api/HumanResource';

function label(value, fallback = 'Not recorded') {
  if (!value || value === 'none') return fallback;
  return value.replaceAll('_', ' ').replace(/^./, c => c.toUpperCase());
}

function stage(data) {
  const record = data.separation;
  if (data.is_exited) return ['Exited', 'The employee exit has been recorded. Review the final settlement below.'];
  if (data.pending_exit) return ['Awaiting Admin', 'The exit request is with Admin for a decision.'];
  if (!record) return ['No separation on file', 'There is no resignation or exit request for this employee.'];
  switch (record.bucket) {
    case 'revoked': return ['Resignation revoked', 'This request is closed. The dates and clearances below belong to the revoked request.'];
    case 'manager_rejected': return ['Resignation rejected', 'The manager rejected this request. No further clearance is due for this case.'];
    case 'pending_manager': return ['Awaiting manager', 'The reporting manager needs to review the resignation.'];
    case 'noc_pending': {
      const pending = record.noc_items.filter(row => !row.cleared).map(row => row.department_label);
      return ['Clearance pending', pending.length ? 'Waiting for ' + pending.join(', ') + '.' : 'Review the exit NOC application. No department clearances are recorded yet.'];
    }
    case 'ready_for_admin':
      if (record.outstanding_loans?.length) return ['Loan clearance pending', record.submit_blocked_reason];
      return ['HR review', 'Review the exit checks and HR remarks before submitting the exit.'];
    default: return [label(record.manager_status), 'Review the latest separation record below.'];
  }
}

function NocList({ record, historical = false }) {
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState('');
  const rows = record.noc_items;
  const cleared = rows.filter(row => row.cleared).length;
  const application = record.noc_application;

  async function download(row) {
    setBusy(row.id);
    setError('');
    try {
      await fetchAndOpenAuthenticatedFile(
        `${api}/separations/${record.resignation_id}/noc/${row.id}/download`,
        { fileName: row.filename || 'NOC', preferDownload: true }
      );
    } catch (err) {
      setError(err.message || 'Could not download the clearance file.');
    } finally {
      setBusy(null);
    }
  }

  return <div className="eo-nocs">
    <div className="eo-row">
      <h3><FileCheck size={19} />Department NOCs</h3>
      {rows.length > 0 && <span className="eo-progress">
        <progress aria-label="NOCs cleared" value={cleared} max={rows.length} />
        {cleared} of {rows.length} cleared
      </span>}
    </div>
    {application && <p>Exit NOC application · {label(application.status)} · {date(application.created_at)}</p>}
    {!rows.length ? <p>{application ? 'No department requests recorded.' : 'No exit NOCs requested for this separation.'}</p> :
      <table>
        <thead><tr><th>Department</th><th>Status</th><th>Requested</th><th>Updated</th><th>Document</th></tr></thead>
        <tbody>{rows.map(row => {
          const overdue = !historical && row.is_overdue;
          const tone = row.cleared ? 'ok' : overdue || row.status === 'Rejected' ? 'alert' : 'wait';
          return <tr key={row.id}>
            <th scope="row">{row.department_label}</th>
            <td><span className={`eo-pill eo-${tone}`}>{label(row.status)}{overdue && ' · Overdue'}</span></td>
            <td data-label="Requested">{date(row.requested_at)}</td>
            <td data-label="Updated">{date(row.uploaded_at)}</td>
            <td>{row.can_download
              ? <button type="button" className="eo-download" disabled={busy !== null}
                  aria-label={`Download ${row.department_label} NOC`} onClick={() => download(row)}>
                  <Download size={15} />{busy === row.id ? 'Downloading…' : 'Download'}
                </button>
              : <span className="eo-muted">No file</span>}</td>
          </tr>;
        })}</tbody>
      </table>}
    {error && <p className="e360-error" role="alert">{error}</p>}
  </div>;
}

function Facts({ items }) {
  return <dl>{items.map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value ?? '—'}</dd></div>)}</dl>;
}

export default function EmployeeOffboarding({ employee }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [managing, setManaging] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const res = await fetch(`${api}/employees/${employee.id}/offboarding`, {
          headers: { Authorization: 'Bearer ' + getAccessToken(), Accept: 'application/json' },
          signal: controller.signal,
        });
        if (!res.headers.get('content-type')?.includes('application/json')) {
          throw new Error(res.status === 404
            ? 'Offboarding is unavailable. Check that the HR server is up to date, then retry.'
            : 'The HR server returned an unexpected response. Please retry.');
        }
        const body = await res.json().catch(() => null);
        if (!res.ok || !body?.success) throw new Error(body?.message || 'Could not load offboarding.');
        if (!controller.signal.aborted) setData(body);
      } catch (err) {
        if (!controller.signal.aborted) setError(err.message || 'Could not load offboarding.');
      }
    }
    load();
    return () => controller.abort();
  }, [employee.id, attempt]);

  function refresh() {
    setManaging(false);
    setData(null);
    setError('');
    setAttempt(n => n + 1);
  }

  if (error) return <div className="eo"><section role="alert">{error} <button onClick={refresh}>Retry</button></section></div>;
  if (!data) return <p className="e360-loading" role="status">Loading offboarding…</p>;
  const record = data.separation;
  if (managing) return <SeparationDetail resignationId={record.resignation_id} onBack={refresh} />;
  const [title, next] = stage(data);
  const closed = data.is_exited || ['revoked', 'manager_rejected'].includes(record?.bucket);
  const balance = data.leave_balance;
  const notice = record?.notice;
  return <div className="eo">
    <section>
      <div className="eo-row">
        <div><h2>{title}</h2><p>{next}</p></div>
        <div className="eo-buttons">
          <button type="button" aria-label="Refresh offboarding" title="Refresh" onClick={refresh}><RefreshCw size={16} /></button>
          {record && !closed && <button type="button" className="eo-primary" onClick={() => setManaging(true)}>
            Manage separation <ArrowRight size={16} />
          </button>}
        </div>
      </div>
      {record && <Facts items={[
        ['Resignation date', date(record.resignation_date)],
        ['Notice period', notice.notice_period_days + ' days'],
        [closed && !data.is_exited ? 'Original notice end' : 'Notice end', date(notice.notice_end_date)],
        ['Manager decision', record.bucket === 'revoked' ? 'Request revoked' : label(record.manager_status)],
        ['Admin approval', label(record.admin_approval_status)],
      ]} />}
      {(data.is_exited || data.pending_exit) && <Facts items={[
        ['Exit type', data.exit_type], [data.is_exited ? 'Exit date' : 'Proposed exit', date(data.exit_date)],
        [data.is_exited ? 'Last working day' : 'Proposed last working day', date(data.last_working_day)],
      ]} />}
      {(record?.reason || record?.hr_remarks) && <details>
        <summary>Resignation reason and HR remarks</summary>
        <p><b>Reason</b> {record.reason || 'Not recorded'}</p>
        <p><b>HR remarks</b> {record.hr_remarks || 'Not recorded'}</p>
      </details>}
    </section>
    {record && <section><NocList record={record} historical={closed} /></section>}
    <div className="eo-checks">
      <section>
        <h3><ClipboardCheck size={19} />Outstanding items</h3>
        <Facts items={[
          ['HR assets due', data.assets_pending], ['IT assignments', data.it_assignments], ['Pending leave', data.leave_pending], ['Pending WFH', data.wfh_pending],
        ]} />
        {record?.outstanding_loans?.map(loan => <p key={loan.id}>Loan {loan.code} · {label(loan.status)} · {loan.units.length} devices</p>)}
        <h4>Current leave balance (days)</h4>
        <Facts items={[
          ['Privilege', balance?.privilege_leave_balance], ['Casual', balance?.casual_leave_balance], ['Comp off', balance?.compensatory_leave_balance],
        ]} />
      </section>
      <section>
        <h3><UserRoundCheck size={19} />Exit interview and settlement</h3>
        <Facts items={[
          ['Employee feedback', data.feedback_submitted ? 'Submitted' : 'Not submitted'],
          ['HR interview', data.interview_completed ? 'Completed' : 'Not completed'],
          ['Interview date', date(data.interview_date)],
        ]} />
        <h4>Full and final settlement</h4>
        <p>{label(data.fnf_status, 'Not started')}</p>
      </section>
    </div>
    {data.previous.length > 0 && <section>
      <h3>Earlier resignations</h3>
      {data.previous.map(item => <details key={item.resignation_id}>
        <summary>{date(item.resignation_date)} · {label(item.manager_status)}</summary>
        {item.reason && <p>{item.reason}</p>}
        <NocList record={item} historical />
      </details>)}
    </section>}
  </div>;
}
