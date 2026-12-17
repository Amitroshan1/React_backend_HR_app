import { CalendarDays, Pencil } from 'lucide-react';
import './NoticePeriod.css';

export function NoticePeriod({ notice, onChange, locked, savedLabel = 'Current agreement' }) {
  const { value, custom, retained, saved, circle, policy } = notice;
  const label = policy?.source === 'circle' ? circle + ' policy' : 'Company default';
  return (
    <div className="hr-notice">
      <div className="hr-notice-line">
        <span><CalendarDays size={17} /> Notice period</span>
        {custom ? (
          <label><input type="number" aria-label="Notice period in days" min="1" max="365" step="1"
            required value={value} onChange={e => onChange(e.target.value)} /> days</label>
        ) : <strong>{value ? value + ' days' : '—'}</strong>}
        {policy?.days && !locked && !custom &&
          <button type="button" onClick={() => onChange(String(value))}><Pencil size={13} /> Customize</button>}
      </div>
      {custom && !locked && <div className="hr-notice-options">
        {[15, 30, 60, 90].map(n => <button type="button" key={n} aria-pressed={Number(value) === n}
          onClick={() => onChange(String(n))}>{n} days</button>)}
      </div>}
      <div className="hr-notice-line">
        {retained && <small>{savedLabel}</small>}
        {custom && <small>Custom · 1–365 whole days</small>}
        {policy?.error ? <>
          <small role="status">Policy unavailable.</small>
          {!locked && !custom && (
            <button type="button" onClick={() => onChange(String(value ?? ''))}>
              <Pencil size={13} /> Enter manually
            </button>
          )}
          <button type="button" onClick={notice.reload}>Retry</button>
        </>
          : policy?.days ? <>
            <small>{label} · {policy.days} days</small>
            {!locked && (custom || retained) && <button type="button" onClick={() => onChange('policy')}>Use policy</button>}
          </> : <small>{circle || notice.allowNoCircle ? 'Loading policy…' : 'Select a circle to see the policy.'}</small>}
        {saved != null && !retained && <button type="button" onClick={() => onChange(null)}>Restore {saved} days</button>}
      </div>
    </div>
  );
}
