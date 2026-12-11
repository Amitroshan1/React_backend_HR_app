import { useEffect, useState } from 'react';
import { CalendarClock, Save } from 'lucide-react';
import { CURRENCIES, PLAN_NAMES, requestCatalog } from './subscriptionCatalog';
import './AdminCustomers.css';
import './AdminSubscriptionCatalog.css';

export default function AdminSubscriptionCatalog() {
  const [catalog, setCatalog] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState(false);

  async function load(signal) {
    setLoading(true);
    setError('');
    setSaved(false);
    try {
      setCatalog(await requestCatalog({ signal }));
    } catch (err) {
      if (!signal?.aborted) setError(err.message);
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, []);

  function updatePlan(plan, change) {
    setSaved(false);
    setCatalog((current) => ({
      ...current,
      plans: { ...current.plans, [plan]: { ...current.plans[plan], ...change } },
    }));
  }

  async function submit(event) {
    event.preventDefault();
    setSaving(true);
    setError('');
    setSaved(false);
    try {
      const settings = {
        ...catalog,
        setup_days: Number(catalog.setup_days),
        trial_days: Number(catalog.trial_days),
        trial_seats: Number(catalog.trial_seats),
        plans: Object.fromEntries(Object.entries(catalog.plans).map(([plan, values]) => [
          plan, { ...values, paid_seats: Number(values.paid_seats) },
        ])),
      };
      setCatalog(await requestCatalog({ method: 'PUT', body: JSON.stringify(settings) }));
      setSaved(true);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="cust-page">
      <div className="cust-shell">
        <header className="cust-hero">
          <div className="cust-hero__main">
            <h1>Plans &amp; Pricing</h1>
            <p>Set the monthly rates, employee allowances, and onboarding deadlines for new customers.</p>
          </div>
        </header>
        {loading && <p role="status">Loading subscription settings…</p>}
        {error && <p role="alert" className="cust-error">{error}</p>}
        {saved && <p className="subscription-feedback" role="status">Subscription settings saved.</p>}
        {!loading && !catalog && <button className="cust-btn cust-btn--ghost" onClick={() => load()}>Retry</button>}
        {!loading && catalog && (
          <form className="subscription-catalog" onSubmit={submit}>
            <fieldset className="subscription-editor" disabled={saving}>
              <legend className="subscription-section-title">Monthly plans</legend>
              <div className="subscription-plan-grid">
                {Object.entries(PLAN_NAMES).map(([plan, name]) => {
                  const values = catalog.plans[plan];
                  return (
                    <section className="subscription-card" key={plan} aria-labelledby={plan + '-heading'}>
                      <header>
                        <h3 id={plan + '-heading'}>{name}</h3>
                        <p>{plan === 'enterprise' ? 'Leave a rate blank to use a customer quote.' : 'A fixed monthly rate by billing currency.'}</p>
                      </header>
                      <div className="subscription-inputs">
                        {CURRENCIES.map((currency) => (
                          <label className="cust-field" key={currency}>
                            {currency} per month
                            <input
                              inputMode={currency === 'UGX' ? 'numeric' : 'decimal'}
                              value={values.prices[currency] ?? ''}
                              required={plan !== 'enterprise'}
                              pattern={currency === 'UGX' ? '[0-9]{1,12}' : '[0-9]{1,12}(\\.[0-9]{1,2})?'}
                              placeholder={plan === 'enterprise' ? 'Custom quote' : 'Enter amount'}
                              onChange={(event) => updatePlan(plan, { prices: { ...values.prices, [currency]: event.target.value } })}
                            />
                          </label>
                        ))}
                        <label className="cust-field subscription-employee-field">
                          Paid employee allowance
                          <input type="number" min="1" max="100000" required value={values.paid_seats}
                            onChange={(event) => updatePlan(plan, { paid_seats: event.target.value })} />
                        </label>
                      </div>
                    </section>
                  );
                })}
              </div>
            </fieldset>
            <fieldset className="subscription-card subscription-policy" disabled={saving}>
              <legend className="subscription-section-title">Provisioning &amp; trial</legend>
              <div className="subscription-policy-note">
                <CalendarClock size={18} aria-hidden="true" />
                <p>Trials begin when the workspace opens. The initial setup Admin has a separate seat.</p>
              </div>
              <div className="subscription-policy-grid">
                {[
                  ['setup_days', 'Provisioning days', 365],
                  ['trial_days', 'Trial days', 365],
                  ['trial_seats', 'Trial employee allowance', 100000],
                ].map(([key, label, max]) => (
                  <label className="cust-field" key={key}>
                    {label}
                    <input type="number" min="1" max={max} required value={catalog[key]} onChange={(event) => {
                      setSaved(false);
                      setCatalog((current) => ({ ...current, [key]: event.target.value }));
                    }} />
                  </label>
                ))}
              </div>
            </fieldset>
            <footer className="subscription-footer">
              <p>Customers keep their agreed terms until a plan change.</p>
              <div>
                <button type="button" className="cust-btn cust-btn--ghost" onClick={() => load()} disabled={saving}>Reload</button>
                <button type="submit" className="cust-btn cust-btn--primary" disabled={saving}>
                  <Save size={16} aria-hidden="true" /> {saving ? 'Saving…' : catalog.version ? 'Save settings' : 'Publish prices'}
                </button>
              </div>
            </footer>
          </form>
        )}
      </div>
    </div>
  );
}
