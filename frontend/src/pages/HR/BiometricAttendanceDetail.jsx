import React, { useEffect, useRef, useState } from 'react';
import { ArrowDownToLine, ArrowUpFromLine, Clock, X } from 'lucide-react';
import { formatDate } from '../../utils/dateFormat';
import { biometricRequest, scanTime } from './biometricReport';

export function BioDrawer({ title, onClose, children, busy = false }) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return <dialog className="bio-drawer" ref={ref} aria-label={title}
    onCancel={e => { e.preventDefault(); if (!busy) onClose(); }}
    onClick={e => {
      if (!busy && e.target === ref.current && e.clientX < e.target.getBoundingClientRect().left) onClose();
    }}>
    <div className="bio-line bio-drawer-top">
      <h2>{title}</h2>
      <button aria-label="Close" disabled={busy} onClick={onClose}><X size={18} /></button>
    </div>
    {children}
  </dialog>;
}

export function AttendanceBadge({ row }) {
  const status = row.attendance_status || (row.punch_session_id ? 'applied_to_punch'
    : row.mapped ? 'not_applied_to_punch' : 'unmapped');
  const labels = { applied_to_punch: 'Applied to punch', not_applied_to_punch: 'Not applied to punch', unmapped: 'Unmapped' };
  return <span className={'bio-pill ' + status} title={row.attendance_label}>{labels[status] || row.attendance_label}</span>;
}

export function BiometricAttendanceDetail({ row, onClose }) {
  const [scans, setScans] = useState(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const route = row.mapped ? '/employee/' + row.admin_id : '/unmapped/' + encodeURIComponent(row.device_user_id);
    biometricRequest(route + '/day/' + row.date, { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setScans(data.scans); })
      .catch(err => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [row, attempt]);

  return <BioDrawer title="Scan history" onClose={onClose}>
    <div className="bio-identity">
      <div className="bio-line"><h3>{row.employee_name || 'Unmapped device user'}</h3><AttendanceBadge row={row} /></div>
      <p>{[row.emp_id || row.device_user_id, row.emp_type, row.circle, formatDate(row.date)].filter(Boolean).join(' · ')}</p>
    </div>
    <div className="bio-times">
      <div><small><ArrowDownToLine size={15} />First scan</small><strong>{scanTime(row.first_scan)}</strong></div>
      <div><small><ArrowUpFromLine size={15} />Last scan</small><strong>{scanTime(row.last_scan)}</strong></div>
      <div><small><Clock size={15} />Punch out</small><strong>{scanTime(row.punch_out)}</strong></div>
    </div>
    <h3>Device scans {scans && '(' + scans.length + ')'}</h3>
    {error ? <div className="bio-message" role="alert">{error}
      <button onClick={() => { setError(''); setAttempt(n => n + 1); }}>Retry</button></div>
      : !scans ? <p role="status">Loading scans…</p>
      : !scans.length ? <p>No scans recorded for this day.</p>
      : <ol className="bio-timeline">{scans.map((scan, i) => (
        <li key={scan.id}>
          <div className="bio-line">
            <strong>{scanTime(scan.punch_time)}</strong>
            <AttendanceBadge row={scan} />
          </div>
          {(i === 0 || i === scans.length - 1) && <small className="bio-marker">
            {scans.length === 1 ? 'Only scan' : i === 0 ? 'First scan' : 'Last scan'}
          </small>}
          <dl>
            <div><dt>Device</dt><dd>{scan.device_serial_number || '—'}</dd></div>
            <div><dt>User ID</dt><dd>{scan.device_user_id}</dd></div>
            <div><dt>Verification</dt><dd>{scan.verification_mode ?? '—'}</dd></div>
            <div><dt>Scan status</dt><dd>{scan.status ?? '—'}</dd></div>
          </dl>
        </li>
      ))}</ol>}
  </BioDrawer>;
}
