import { createElement, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowLeft, ArrowRight, CalendarDays, FileText, Mail, ShieldCheck } from 'lucide-react';
import { useUser } from '../../components/layout/UserContext';
import { getAccessToken } from '../../utils/authSession';
import { isCompanyAdmin, isPlatformSuperAdmin, userFromAccessToken } from '../../utils/planFeatures';
import { mailboxFieldsForPlan } from './mailboxPlan';
import './AdminMailboxes.css';

const SETTINGS_PATH = '/admin/mailboxes';
const CARDS = [
  { title: 'Department Mail', description: 'Set the email addresses that receive department notifications.', to: `${SETTINGS_PATH}/department-mail`, icon: Mail, color: 'teal' },
  { title: 'Notice Period', description: 'Set resignation notice days for employees in each circle.', to: `${SETTINGS_PATH}/notice-period`, icon: CalendarDays, color: 'amber' },
  { title: 'Module Access', description: 'Grant or revoke employee access to company modules.', to: '/admin/module-access', icon: ShieldCheck, color: 'blue', companyAdminOnly: true },
  { title: 'Document Branding', description: 'Customize the logo, watermark, and signature on company PDFs.', to: '/admin/document-branding', icon: FileText, color: 'violet', companyAdminOnly: true },
];

async function requestSetting(endpoint, options = {}) {
  const token = getAccessToken();
  const response = await fetch(endpoint, {
    ...options,
    headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...options.headers },
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok || !result.success) throw new Error(result.message || 'Could not complete the request.');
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
        {back && <Link className="mbox-back" to={SETTINGS_PATH}><ArrowLeft size={16} aria-hidden /> Company settings</Link>}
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
    <SettingsPage title="Company Settings" back={false}>
      <nav className="company-settings-grid" aria-label="Company settings">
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
  const [days, setDays] = useState('90');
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
              <p>Employees without a circle rule use the company default of <strong>{data.notice.default_days} days</strong>.</p>
            </div>
            <form className="mbox-notice-add" onSubmit={apply}>
              <label>Circle
                <select value={circle} required disabled={saving} onChange={(event) => {
                  const selected = event.target.value;
                  setCircle(selected);
                  setDays(String(rules[selected] ?? 90));
                }}>
                  <option value="">Select a circle</option>
                  {circles.map((name) => <option key={name} value={name}>{name}</option>)}
                </select>
              </label>
              <label>Notice days
                <input type="number" min="1" max="365" step="1" required value={days} disabled={saving}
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
