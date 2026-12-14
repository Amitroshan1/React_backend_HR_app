import React, { useEffect, useState } from 'react';
import { Link, useBlocker } from 'react-router-dom';
import { ArrowLeft, ShieldCheck } from 'lucide-react';
import { getAccessToken } from '../../utils/authSession';
import { hasFeature } from '../../utils/planFeatures';
import './PayrollSettings.css';

const sections = ['Salary structure', 'Statutory settings', 'Approvals', 'Government updates'];

async function request(path = '', method = 'GET', body, signal) {
  const response = await fetch('/api/accounts/ctc-policy' + path, {
    method, signal, cache: 'no-store',
    headers: { Authorization: 'Bearer ' + getAccessToken(), 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const result = await response.json();
  if (!response.ok || !result.success) throw new Error(result.message || 'Unable to load payroll settings.');
  return result;
}

export default function PayrollSettings() {
  const [tab, setTab] = useState(0);
  const [saved, setSaved] = useState(null);
  const [changes, setChanges] = useState({});
  const [busy, setBusy] = useState(false);
  const [impact, setImpact] = useState(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [retry, setRetry] = useState(0);
  const [confirmation, setConfirmation] = useState(null);
  const allowed = hasFeature('account_ctc_breakup');
  const dirty = Object.keys(changes).length > 0;
  const blocker = useBlocker(dirty || busy);
  useEffect(() => {
    if (blocker.state !== 'blocked') return;
    if (!busy && window.confirm('Discard unsaved company settings?')) blocker.proceed();
    else blocker.reset();
  }, [blocker, busy]);
  useEffect(() => {
    if (!dirty && !busy) return;
    const warn = event => { event.preventDefault(); event.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty, busy]);

  useEffect(() => {
    if (!allowed) return;
    const controller = new AbortController();
    setError('');
    request('', 'GET', undefined, controller.signal).then(result => {
      if (!controller.signal.aborted) setSaved(result.policy);
    }).catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [allowed, retry]);

  useEffect(() => {
    if (tab !== 3 || !saved) return;
    const controller = new AbortController();
    setImpact(null);
    request('/recalc-candidates?summary=1', 'GET', undefined, controller.signal).then(result => {
      if (!controller.signal.aborted) setImpact(result.count);
    }).catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [tab, saved]);

  const policy = { ...saved, ...changes };
  const pack = saved?.statutory?.active_pack;
  function update(key, value) {
    const next = { ...changes, [key]: value };
    if (String(saved[key]) === String(value)) delete next[key];
    setChanges(next);
    setNotice('');
    setError('');
    setConfirmation(null);
  }
  function number(key, label, min = 0, max) {
    return <label>{label}<input type="number" required min={min} max={max} step="0.01"
      value={policy[key] ?? ''} onChange={e => update(key, e.target.value)} /></label>;
  }
  function toggle(key, label, hint) {
    return <label className="ps-check"><input type="checkbox" checked={Boolean(policy[key])}
      onChange={e => update(key, e.target.checked)} /><span>{label}<small>{hint}</small></span></label>;
  }
  async function commit(action) {
    if (busy) return;
    setBusy(true);
    setNotice('');
    setError('');
    try {
      const result = action === 'save'
        ? await request('', 'PUT', changes)
        : await request('/adopt-pack', 'POST', { pack_id: pack.id, include_recalc: action === 'recalculate' });
      setSaved(result.policy);
      setChanges({});
      setNotice(result.message || 'Company settings saved.');
    } catch (e) {
      setError(e.message);
    } finally {
      setConfirmation(null);
      setBusy(false);
    }
  }

  return <section className="pay-settings">
    <Link to="/account"><ArrowLeft size={16} /> Back to Accounts</Link>
    <h1>Payroll settings</h1>
    <p>These defaults apply across your company. Individual salary revisions are managed in the employee roster.</p>
    {!allowed && <p role="alert">Payroll settings are unavailable on this plan.</p>}
    {error && <p role="alert">{error} <button type="button" onClick={() => { setError(''); setRetry(n => n + 1); }}>Retry loading</button></p>}
    {notice && <p role="status">{notice}</p>}
    {allowed && !saved && !error && <p role="status">Loading company settings…</p>}
    {allowed && saved && <form onSubmit={e => { e.preventDefault(); if (dirty && tab !== 3) setConfirmation('save'); }}>
      <nav aria-label="Payroll settings">{sections.map((label, i) =>
        <button key={label} type="button" aria-pressed={tab === i} disabled={busy}
          onClick={() => { setTab(i); setConfirmation(null); setError(''); setNotice(''); }}>{label}</button>)}</nav>
      <fieldset disabled={busy}>
        {tab === 0 && <div className="ps-grid">
          <label>Default professional tax state<select value={policy.default_ptax_state} onChange={e => update('default_ptax_state', e.target.value)}>
            {policy.ptax_states.map(s => <option key={s.code} value={s.code}>{s.name}</option>)}</select></label>
          {number('default_hra_pct', 'Default HRA (%)', policy.hra_min_pct, policy.hra_max_pct)}
          {number('conveyance_cap_monthly', 'Monthly conveyance cap (₹)')}
          <label>Medical allowance period<select value={policy.medical_cap_is_annual ? 'annual' : 'monthly'}
            onChange={e => update('medical_cap_is_annual', e.target.value === 'annual')}>
            <option value="monthly">Monthly</option><option value="annual">Annual</option></select></label>
          {number('medical_cap_monthly', policy.medical_cap_is_annual ? 'Annual medical cap (₹)' : 'Monthly medical cap (₹)')}
        </div>}
        {tab === 1 && <>
          <label>PF calculation method<select value={policy.pf_unrestricted ? 'full' : 'cap'}
            onChange={e => update('pf_unrestricted', e.target.value === 'full')}>
            <option value="cap">Use statutory wage ceiling</option><option value="full">Full Basic + DA</option></select></label>
          {toggle('esi_once_covered_default', 'Continue ESI for covered employees', 'Review eligibility for the contribution period when wages change.')}
        </>}
        {tab === 2 && <>
          {toggle('require_finance_approve_ctc', 'Require Finance approval', 'When off, salary changes can publish immediately.')}
          {policy.require_finance_approve_ctc && <>
            {toggle('require_hr_prepare', 'Require HR review', 'Route eligible Accounts submissions to HR first.')}
            {toggle('allow_self_approve_if_dual_role', 'Allow dual-role self-approval', 'Users with both roles can publish their own submissions.')}
            {number('require_admin_if_increment_pct_over', 'Admin review for increments at or above (%)')}
            <small>Enter 0 to disable the additional review.</small>
          </>}
        </>}
        {tab === 3 && <>
          <h2><ShieldCheck size={20} /> {pack?.label || 'Rules unavailable'}</h2>
          <p>{pack?.source}</p>
          <p>{impact == null ? (error ? 'Impact unavailable' : 'Checking affected employees…') :
            impact + (impact === 1 ? ' employee is' : ' employees are') + ' eligible for recalculation.'}</p>
          {dirty && <p>Save or discard your other changes before updating rules.</p>}
          <div className="ps-actions">
            <button type="button" disabled={!pack || dirty || impact == null} onClick={() => setConfirmation('adopt')}>Review rule update</button>
            <button type="button" disabled={!pack || dirty || !impact} onClick={() => setConfirmation('recalculate')}>Review update and recalculation</button>
          </div>
        </>}
      </fieldset>
      {confirmation ? <div className="ps-confirm" role="group" aria-label="Confirm company changes">
        <strong>{confirmation === 'save' ? 'Save company-wide changes?' : confirmation === 'recalculate'
          ? 'Update rules and queue salary recalculation for ' + impact + ' employees?' : 'Update rules without recalculating salaries?'}</strong>
        <p>{confirmation === 'save' ? 'Existing salary records will remain unchanged.' : 'Your company approval policy determines whether this publishes immediately.'}</p>
        <div className="ps-actions"><button type="button" disabled={busy} onClick={() => setConfirmation(null)}>Cancel</button>
          <button type="button" className="ps-main" disabled={busy} onClick={() => commit(confirmation)}>{busy ? 'Saving…' : 'Confirm changes'}</button></div>
      </div> : tab !== 3 && <div className="ps-actions">
        <button type="button" disabled={!dirty || busy} onClick={() => { setChanges({}); setError(''); }}>Discard changes</button>
        <button type="submit" disabled={!dirty || busy} className="ps-main">Save changes</button>
      </div>}
    </form>}
  </section>;
}
