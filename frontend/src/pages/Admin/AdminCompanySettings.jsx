import "../IT/LoanControls.css";
import { createElement, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowLeft, ArrowRight, CalendarDays, CalendarRange, Clock3, FileText, Info, Mail, Search, ShieldCheck, Wallet } from 'lucide-react';
import { useUser } from '../../components/layout/UserContext';
import { getAccessToken } from '../../utils/authSession';
import { isCompanyAdmin, isPlatformSuperAdmin, userFromAccessToken } from '../../utils/planFeatures';
import { mailboxFieldsForPlan } from './mailboxPlan';
import './AdminMailboxes.css';

const SETTINGS_PATH = '/admin/mailboxes';
const CARDS = [
  { title: 'Asset loan policy', description: 'Set loan duration, extension limits and incident evidence.', to: '/admin/loan-policy', icon: ShieldCheck, color: 'teal', companyAdminOnly: true },
  { title: 'Department Mail', description: 'Set the email addresses that receive department notifications.', to: `${SETTINGS_PATH}/department-mail`, icon: Mail, color: 'teal' },
  { title: 'Notice Period', description: 'Set resignation notice days for employees in each circle.', to: `${SETTINGS_PATH}/notice-period`, icon: CalendarDays, color: 'amber' },
  { title: 'Module Access', description: 'Grant or revoke employee access to company modules.', to: '/admin/module-access', icon: ShieldCheck, color: 'blue', companyAdminOnly: true },
  { title: 'Document Branding', description: 'Customize the logo, watermark, and signature on company PDFs.', to: '/admin/document-branding', icon: FileText, color: 'violet', companyAdminOnly: true },
  { title: 'Work Schedule', description: 'Set Saturday schedules, working hours and paid days off.', to: `${SETTINGS_PATH}/work-schedule`, icon: CalendarRange, color: 'teal', companyAdminOnly: true },
  { title: 'Approval settings', description: 'Choose whether HR waits for Admin before applying a change.', to: '/admin/approval-settings', icon: ShieldCheck, color: 'blue' },
];

async function requestSetting(endpoint, options = {}) {
  const token = getAccessToken();
  const response = await fetch(endpoint, {
    ...options,
    headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...options.headers },
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok || !result.success) {
    const fallback = endpoint === '/api/admin/work-schedule' && response.status === 404
      ? 'The server does not have the Work Schedule endpoint. Check that the backend deployment is up to date.'
      : `The server could not complete the request (HTTP ${response.status}).`;
    throw new Error(result.message || fallback);
  }
  return result;
}

function useCompanySetting(endpoint) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [saving, setSaving] = useState(false);
  const [loadAttempt, setLoadAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    requestSetting(endpoint, { signal: controller.signal }).then((result) => {
      if (!controller.signal.aborted) setData(result);
    }).catch((err) => {
      if (!controller.signal.aborted) setError(err.message);
    });
    return () => controller.abort();
  }, [endpoint, loadAttempt]);

  const retry = () => {
    setError('');
    setLoadAttempt((attempt) => attempt + 1);
  };

  const save = async (changes, confirmation) => {
    if (!data || saving) return false;
    setSaving(true);
    setError('');
    setMessage('');
    try {
      const result = await requestSetting(endpoint, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(changes),
      });
      setData(result);
      setMessage(confirmation);
      return true;
    } catch (err) {
      setError(err.message);
      return false;
    } finally {
      setSaving(false);
    }
  };

  return { data, error, message, saving, save, retry };
}

function SettingsPage({ title, description, back = true, children }) {
  return (
    <main className="mbox-page">
      <div className="mbox-shell">
        {back && <Link className="mbox-back" to={SETTINGS_PATH}><ArrowLeft size={16} aria-hidden /> Company policy</Link>}
        <header className="mbox-hero">
          <h1>{title}</h1>
          {description && <p>{description}</p>}
        </header>
        {children}
      </div>
    </main>
  );
}

function SettingFeedback({ data, error, message, retry }) {
  return (
    <>
      {error && <p className="mbox-alert mbox-alert--error" role="alert">{error}</p>}
      {message && <p className="mbox-alert mbox-alert--ok" role="status">{message}</p>}
      {!data && (error
        ? <button type="button" className="mbox-btn" onClick={retry}>Retry</button>
        : <p className="mbox-loading" role="status">Loading…</p>)}
    </>
  );
}

export function AdminCompanySettings() {
  const { userData } = useUser();
  const viewer = { ...userFromAccessToken(getAccessToken()), ...userData?.user };
  const companyAdmin = isCompanyAdmin(viewer) || isPlatformSuperAdmin(viewer);

  return (
    <SettingsPage title="Company policy" back={false}>
      <nav className="company-settings-grid" aria-label="Company policy">
        {CARDS.filter((card) => !card.companyAdminOnly || companyAdmin).map(({ title, description, to, icon, color }) => (
          <Link className={`company-settings-card company-settings-card--${color}`} to={to} key={to}>
            <span className="company-settings-card__icon">{createElement(icon, { size: 22, 'aria-hidden': true })}</span>
            <div className="company-settings-card__copy">
              <h2>{title}</h2>
              <p>{description}</p>
            </div>
            <ArrowRight className="company-settings-card__arrow" size={19} aria-hidden />
          </Link>
        ))}
      </nav>
    </SettingsPage>
  );
}

export function AdminDepartmentMail() {
  const setting = useCompanySetting('/api/admin/mailboxes');
  const [edits, setEdits] = useState({});
  const { data, save, saving } = setting;
  const fields = data ? mailboxFieldsForPlan(data.plan).filter(({ key }) => !data.allowed || data.allowed.includes(key)) : [];

  const submit = async (event) => {
    event.preventDefault();
    if (await save(edits, 'Department mail saved.')) setEdits({});
  };

  return (
    <SettingsPage title="Department Mail" description="Choose where your company’s department notifications are sent.">
      <form className="mbox-panel" onSubmit={submit}>
        <SettingFeedback {...setting} />
        {data && (
          <>
            <div className="mbox-panel__head">
              <h2>{data.company || 'Department inboxes'}</h2>
              <p>{data.uses_env_fallback
                ? 'A blank address uses the configured default for that mailbox.'
                : 'Only departments on this plan are shown. A blank address disables routing to that mailbox.'}</p>
            </div>
            <div className="mbox-grid">
              {fields.map(({ key, label, hint, placeholder, accent }) => (
                <label key={key} className={`mbox-field mbox-field--${accent}`}>
                  <span className="mbox-field__label">{label}</span>
                  <span className="mbox-field__hint">{hint}</span>
                  <input type="email" value={edits[key] ?? data.mailboxes?.[key] ?? ''} placeholder={placeholder}
                    disabled={saving} onChange={(event) => setEdits((current) => ({ ...current, [key]: event.target.value }))} />
                </label>
              ))}
            </div>
            <div className="mbox-actions">
              <button type="submit" className="mbox-btn mbox-btn--primary" disabled={saving || !Object.keys(edits).length}>
                {saving ? 'Saving…' : 'Save department mail'}
              </button>
            </div>
          </>
        )}
      </form>
    </SettingsPage>
  );
}

export function AdminNoticePeriod() {
  const setting = useCompanySetting('/api/admin/notice-settings');
  const [circle, setCircle] = useState('');
  const [days, setDays] = useState('');
  const [newDefault, setNewDefault] = useState(null);
  const { data, save, saving } = setting;
  const rules = data?.notice?.by_circle || {};
  const circles = [...new Set([...(data?.circles || []), ...Object.keys(rules), 'NHQ'])];

  const apply = async (event) => {
    event.preventDefault();
    const count = Number(days);
    if (!circle || !Number.isInteger(count) || count < 1 || count > 365) return;
    if (await save({ by_circle: { ...rules, [circle]: count } }, `Notice period for ${circle} set to ${count} days.`)) {
      setCircle('');
    }
  };

  const remove = async (name) => {
    const next = { ...rules };
    delete next[name];
    if (await save({ by_circle: next }, `${name} now uses the default notice period.`) && circle === name) setCircle('');
  };

  return (
    <SettingsPage title="Notice Period" description="Set the resignation notice period for employees in a circle.">
      <section className="mbox-panel" aria-label="Circle notice periods">
        <SettingFeedback {...setting} />
        {data && (
          <>
            <div className="mbox-panel__head">
              <h2>Circle notice periods</h2>
              <p>New hires use the circle rule or the company default. Changes here preserve existing employee agreements.</p>
            </div>
            <form className="mbox-notice-add" onSubmit={async event => {
              event.preventDefault();
              if (await save({ default_days: Number(newDefault) }, 'New hire default updated.')) setNewDefault(null);
            }}>
              <label>Company default (days)
                <input type="number" min="1" max="365" required step="1" disabled={saving}
                  value={newDefault ?? data.notice.default_days} onChange={e => setNewDefault(e.target.value)} />
              </label>
              <button type="submit" className="mbox-btn mbox-btn--primary"
                disabled={saving || !newDefault || Number(newDefault) === data.notice.default_days}>Save default</button>
            </form>
            <form className="mbox-notice-add" onSubmit={apply}>
              <label>Circle
                <select value={circle} required disabled={saving} onChange={(event) => {
                  const selected = event.target.value;
                  setCircle(selected);
                  setDays(String(rules[selected] ?? data.notice.default_days));
                }}>
                  <option value="">Select a circle</option>
                  {circles.map((name) => <option key={name} value={name}>{name}</option>)}
                </select>
              </label>
              <label>Notice days
                <input type="number" min="1" max="365" step="1" required value={circle ? days : data.notice.default_days} disabled={saving || !circle}
                  onChange={(event) => setDays(event.target.value)} />
              </label>
              <button type="submit" className="mbox-btn mbox-btn--primary" disabled={saving || !circle}>
                {saving ? 'Saving…' : 'Apply to circle'}
              </button>
            </form>
            {Object.keys(rules).length ? (
              <ul className="mbox-notice-list">
                {Object.entries(rules).map(([name, count]) => {
                  const employees = data.circle_counts?.[name] ?? data.circle_counts?.[name.toLowerCase()] ?? 0;
                  return (
                    <li key={name}>
                      <div><strong>{name}</strong><span>{count} days · {employees} {employees === 1 ? 'employee' : 'employees'}</span></div>
                      <button type="button" onClick={() => remove(name)} disabled={saving} aria-label={`Remove ${name} notice rule`}>Remove</button>
                    </li>
                  );
                })}
              </ul>
            ) : <p className="mbox-loading">No circle rules have been set.</p>}
          </>
        )}
      </section>
    </SettingsPage>
  );
}

const WORK_SCHEDULE_API = '/api/admin/work-schedule';
const hourLabels = { target_hours: 'Daily target', full_hours: 'Full-day minimum', half_hours: 'Half-day minimum' };
const payLabels = {
  paid_weekly_off: 'Pay weekly days off',
  paid_holiday: 'Pay public holidays',
  sandwich: 'Deduct days off for continuous absence',
  sandwich_paid_leave: 'Count paid leave as absence',
};
const monthLabel = value => value && new Date(value.slice(0, 7) + '-01T00:00:00').toLocaleDateString('en', { month: 'long', year: 'numeric' });
const saturdayLabel = working => working ? 'Working' : 'Weekly off';

function WorkScheduleForm({ schedule, saving, save, saveError }) {
  const [month, setMonth] = useState(schedule.effective_month);
  const [rules, setRules] = useState(schedule.rules);
  const [departments, setDepartments] = useState(() => Object.fromEntries(
    schedule.departments.map(department => [department.key, department.working]),
  ));
  const [search, setSearch] = useState('');
  const [preview, setPreview] = useState(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState('');
  const dialog = useRef(null);
  const changes = { effective_month: month, departments, rules, version: schedule.version };
  const working = Object.values(departments).filter(Boolean).length;
  const visible = schedule.departments.filter(d => d.name.toLowerCase().includes(search.trim().toLowerCase()));
  const locked = checking || saving || Boolean(preview);
  const unpaid = !rules.paid_weekly_off || !rules.paid_holiday;

  useEffect(() => {
    if (preview) dialog.current.showModal();
  }, [preview]);

  async function review(event) {
    event.preventDefault();
    if (locked) return;
    setChecking(true);
    setError('');
    try {
      const result = await requestSetting(WORK_SCHEDULE_API, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...changes, preview: true }),
      });
      setPreview(result.preview);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setChecking(false);
    }
  }

  return (
    <form className="ws-form" onSubmit={review}>
      <header className="ws-heading">
        <div>
          <h1>Work schedule</h1>
          <p>Set working hours, paid days off and Saturday schedules.</p>
        </div>
        <label className="ws-month">
          <span>Effective payroll month</span>
          <input type="month" min={schedule.effective_month} max="9998-12" required value={month}
            disabled={locked} onChange={event => setMonth(event.target.value)} />
        </label>
      </header>
      {schedule.scheduled_on && <p className="ws-note"><CalendarDays size={17} aria-hidden /> A saved schedule starts in {monthLabel(schedule.scheduled_on)}.</p>}

      <div className="ws-grid">
        <section className="ws-card">
          <h2><Clock3 aria-hidden />Working hours</h2>
          <p>These hours apply to all departments.</p>
          <div className="ws-hours">
            {Object.entries(hourLabels).map(([key, label]) => (
              <label key={key}>
                <span>{label}</span>
                <span className="ws-number">
                  <input type="number" min="0.25" max="24" step="0.25" required value={rules[key]} disabled={locked}
                    onChange={e => setRules({ ...rules, [key]: e.target.value === '' ? '' : Number(e.target.value) })} />
                  <span>hrs</span>
                </span>
                {schedule.current_rules && <small>Current {schedule.current_rules[key]} h</small>}
              </label>
            ))}
          </div>
          <div className="ws-note"><Info size={16} aria-hidden />
            <span>Approved work from home counts as a full day. Hours below the half-day minimum earn no attendance credit.</span>
          </div>
        </section>

        <section className="ws-card ws-pay">
          <h2><Wallet aria-hidden />Pay and deductions</h2>
          {Object.entries(payLabels).map(([key, label]) => {
            const dependent = key === 'sandwich_paid_leave';
            const inactive = dependent && !rules.sandwich;
            return (
              <label key={key} className={`ws-toggle ${dependent ? 'ws-dependent' : ''}`}>
                <span>{label}
                  {key === 'sandwich' && <small>Applies when absence runs from Friday through Monday. A qualifying half day, approved WFH or public holiday breaks the absence.</small>}
                  {inactive && <small>Enable the deduction above to use this option.</small>}
                </span>
                <input type="checkbox" role="switch" checked={rules[key]} disabled={locked || inactive}
                  onChange={e => setRules({ ...rules, [key]: e.target.checked })} />
              </label>
            );
          })}
          <p className="ws-footnote">Payroll deductions are separate from HR leave balances.</p>
        </section>

        <section className="ws-card ws-saturday">
          <h2><CalendarRange aria-hidden />Saturday schedule</h2>
          <p>Choose by department. Sundays are always off.</p>
          <div className="ws-totals" aria-live="polite">
            <span><b>{working}</b> Working</span>
            <span><b>{schedule.departments.length - working}</b> Weekly off</span>
          </div>
          <label className="ws-search">
            <Search size={17} aria-hidden />
            <input type="search" placeholder="Search departments" aria-label="Search departments"
              value={search} onChange={e => setSearch(e.target.value)} />
          </label>
          <div className="ws-list" role="region" aria-label="Departments" tabIndex={0}>
            {visible.map(({ key, name, current }) => (
              <div className="ws-row" key={key}>
                <div>{name}<small>Current · {saturdayLabel(current)}</small></div>
                <div className="ws-choice" role="group" aria-label={name + ' Saturday schedule'}>
                  {[true, false].map(value => (
                    <button key={String(value)} type="button" disabled={locked} aria-pressed={departments[key] === value}
                      onClick={() => setDepartments(previous => ({ ...previous, [key]: value }))}>
                      {saturdayLabel(value)}
                    </button>
                  ))}
                </div>
              </div>
            ))}
            {!visible.length && <p role="status">{schedule.departments.length ? 'No matching departments.' : 'Add a department before setting a schedule.'}</p>}
          </div>
        </section>
      </div>
      {error && <p className="mbox-alert mbox-alert--error" role="alert">{error}</p>}
      <footer className="ws-actions">
        <span><CalendarDays size={18} aria-hidden />{month ? 'Applies from ' + monthLabel(month) : 'Choose a payroll month'}</span>
        <button className="ws-primary" type="submit" disabled={locked || !schedule.departments.length}>
          {checking ? 'Checking…' : 'Review schedule'} <ArrowRight size={17} aria-hidden />
        </button>
      </footer>

      <dialog className="ws-review" ref={dialog} aria-labelledby="ws-review-title"
        onCancel={event => { if (saving) event.preventDefault(); }} onClose={() => setPreview(null)}>
        {preview && <>
          <h2 id="ws-review-title">Review schedule</h2>
          <p>Effective from {monthLabel(month)} · {preview.saturdays} Saturdays</p>
          <div className="ws-summary">
            {unpaid && <p className="ws-warning" role="alert">Unpaid days off reduce payable days and gross salary for all departments.</p>}
            {preview.rule_changes?.map(key => (
              <div key={key}>{hourLabels[key] || payLabels[key]}<strong>{typeof rules[key] === 'boolean' ? (rules[key] ? 'Yes' : 'No') : rules[key] + ' h'}</strong></div>
            ))}
            <h3>Saturday changes ({preview.changed.length})</h3>
            {!preview.changed.length && <p>No department changes.</p>}
            {schedule.departments.filter(d => preview.changed.includes(d.name)).map(d => (
              <div key={d.key}>{d.name}<strong>{saturdayLabel(departments[d.key])}</strong></div>
            ))}
            {preview.approved_leave_count > 0 && (
              <section className="ws-warning" role="status">
                <p>Ask HR to review approved leave covering affected Saturdays ({preview.approved_leave_count}). Saved leave balances are unchanged.</p>
                <ul>{(preview.approved_leave || []).map(leave => (
                  <li key={leave.id}>Request #{leave.id} · {leave.emp_id || 'Employee'} · {leave.start} to {leave.end}</li>
                ))}</ul>
                {preview.approved_leave?.length < preview.approved_leave_count && <p>Showing the first ten affected requests.</p>}
              </section>
            )}
            <p>Weekly days off will be {rules.paid_weekly_off ? 'paid' : 'unpaid'} from {monthLabel(month)}.</p>
          </div>
          {saveError && <p role="alert" className="mbox-alert mbox-alert--error">{saveError}</p>}
          <div className="ws-buttons">
            <button type="button" disabled={saving} onClick={() => dialog.current.close()}>Back to editing</button>
            <button type="button" className="ws-primary" disabled={saving}
              onClick={() => save(changes, 'Work schedule saved.')}>{saving ? 'Saving…' : 'Save schedule'}</button>
          </div>
        </>}
      </dialog>
    </form>
  );
}

export function AdminWorkSchedule() {
  const setting = useCompanySetting(WORK_SCHEDULE_API);
  return (
    <main className="mbox-page ws-page">
      <Link className="mbox-back" to={SETTINGS_PATH}><ArrowLeft size={16} aria-hidden /> Company policy</Link>
      <SettingFeedback {...setting} />
      {setting.data && <WorkScheduleForm key={setting.data.version} schedule={setting.data}
        saving={setting.saving} save={setting.save} saveError={setting.error} />}
    </main>
  );
}

export function AdminLoanPolicy() {
  const setting=useCompanySetting("/api/admin/loan-policy");
  const rules=setting.data?.settings;
  const limits=[
    ["max_days","Maximum loan days",1,30],
    ["max_open","Open requests per employee (0 for unlimited)",0,100],
    ["extension_days","Maximum days per extension",1,30],
    ["max_extensions","Extensions per loan",1,10],
  ];
  const switches=[["extensions","Allow IT to review extensions"],["purpose_required","Require a business purpose"],["evidence_required","Require a photo with each incident"]];
  function save(event){
    event.preventDefault();
    const data=new FormData(event.currentTarget);
    const values={};
    for(const [key] of limits)values[key]=Number(data.get(key));
    for(const [key] of switches)values[key]=data.has(key);
    setting.save(values,"Loan settings saved.");
  }
  return <SettingsPage title="Asset loan policy" description="IT reviews requests directly. Changes apply to new requests and future extension decisions.">
    <SettingFeedback {...setting}/>
    {rules && <form className="loan-policy" onSubmit={save} key={JSON.stringify(rules)}>
      {limits.map(([key,label,min,max])=><label key={key}>{label}
        <input name={key} type="number" min={min} max={max} required defaultValue={rules[key]}/></label>)}
      {switches.map(([key,label])=><label key={key}><input type="checkbox" name={key} defaultChecked={rules[key]}/> {label}</label>)}
      <button className="mbox-btn" disabled={setting.saving}>Save policy</button>
    </form>}
  </SettingsPage>;
}
