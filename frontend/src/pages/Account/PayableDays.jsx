import { useEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { getAccessToken } from '../../utils/authSession';
import { formatDate } from '../../utils/dateFormat';
import { hasMonthlyHours, workTime } from './payableDaysUtils';
import './PayableDays.css';

export default function PayableDays({ employee, url, close }) {
  const modal = useRef(null);
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const dialog = modal.current;
    const controller = new AbortController();
    dialog.showModal();
    async function read() {
      try {
        const response = await fetch(url, {
          credentials: 'include', signal: controller.signal, cache: 'no-store',
          headers: { Authorization: `Bearer ${getAccessToken()}` },
        });
        const result = await response.json();
        if (!response.ok || !result.success) throw new Error(result.message || 'Unable to load attendance.');
        if (!hasMonthlyHours(result.totals) || !result.rules || !Array.isArray(result.days)) {
          throw new Error('The Accounts server did not return an attendance breakdown. Check the backend version and refresh.');
        }
        if (!controller.signal.aborted) setData(result);
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure.message);
      }
    }
    read();
    return () => { controller.abort(); dialog.close(); };
  }, [url]);

  const t = data?.totals;
  const rules = data?.rules;
  return (
    <dialog className="pay-detail" ref={modal} aria-labelledby="pay-detail-title" onCancel={close}>
      <div className="pay-detail-heading">
        <div><small>{employee.empId} · Live attendance</small><h2 id="pay-detail-title">{employee.name}</h2></div>
        <button type="button" aria-label="Close breakdown" onClick={close}><X size={20} /></button>
      </div>
      {error ? <p role="alert">{error}</p> : !data ? <p role="status">Loading attendance…</p> : (
        <>
          <p>Through {formatDate(data.as_of)} · <strong>{t.payable} payable days</strong>
            {employee.savedDays != null && <> · Saved payroll ({employee.payrollStatus}) <strong>{employee.savedDays} days</strong></>}
          </p>
          <dl className="pay-figures">
            {Object.entries({ Scheduled: t.scheduled, 'Work / WFH': t.worked, 'Paid leave': t.leave,
              'Weekly offs': t.weekly_off, 'Holiday credit': t.holiday, 'Loss of pay': t.lop,
              'Weekend deductions': t.sandwich, Provisional: t.provisional }).map(([label, value]) =>
              <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
          </dl>
          <p>Worked <strong>{workTime(t.seconds)}</strong> · Monthly target <strong>{workTime(t.month_target_seconds)}</strong>
            {' '}({t.month_scheduled_days} scheduled days × {rules.target_hours}h).</p>
          <p>Scheduled hours worked to date <strong>{workTime(t.scheduled_seconds)}</strong> of {workTime(t.target_seconds)}.
            {' '}Additional hours on days off {workTime(t.seconds - t.scheduled_seconds)}.</p>
          <p>Full day ≥ {rules.full_hours}h · Half day ≥ {rules.half_hours}h · Target {rules.target_hours}h.
            {' '}Weekend deductions {rules.sandwich ? (rules.sandwich_paid_leave ? 'include paid leave' : 'exclude paid leave') : 'disabled'}.</p>
          <small>Loss of pay includes weekend deductions. Provisional time is excluded until attendance is settled.</small>
          {data.days.length ? <div className="pay-dates">
            <table>
              <thead><tr><th>Date</th><th>Attendance</th><th>Hours</th><th>Payable</th><th>LOP</th></tr></thead>
              <tbody>{data.days.map(row => (
                <tr key={row.date}>
                  <td>{formatDate(row.date)}</td>
                  <td>{row.status}{row.pending && row.status !== 'Pending punch out' && ' · Open punch'}
                    {row.provisional > 0 && ' · Provisional'}</td>
                  <td data-label="Hours">{row.seconds ? workTime(row.seconds) : '—'}</td>
                  <td data-label="Payable">{row.payable}</td><td data-label="LOP" className={row.lop ? 'pay-loss' : ''}>{row.lop}</td>
                </tr>
              ))}</tbody>
            </table>
          </div> : <p>No elapsed employment dates in this period.</p>}
        </>
      )}
    </dialog>
  );
}
