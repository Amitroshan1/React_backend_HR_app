import HrModuleHeader from './HrModuleHeader';
import { useState } from 'react';
import './HrAdminRequest.css';
import { getAccessToken } from "../../utils/authSession";

const HR_API_BASE = '/api/HumanResource';

export default function HrAdminRequest({ onBack }) {
  const [subject, setSubject] = useState('');
  const [details, setDetails] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const token = getAccessToken();
      const res = await fetch(`${HR_API_BASE}/admin-requests`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({ subject, details }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) {
        setError(data.message || 'Could not send this request.');
        return;
      }
      setSubject('');
      setDetails('');
      setNotice(data.message || 'Request sent to Admin.');
    } catch {
      setError('Network error while sending the request.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="hr-admin-request hr-work">
      <HrModuleHeader group="people" title="Request to Admin" onBack={onBack}
        description="Submit a written request for approval. Track the decision in Request history." />
      {error ? <p className="hr-admin-request__banner hr-admin-request__banner--error" role="alert">{error}</p> : null}
      {notice ? <p className="hr-admin-request__banner hr-admin-request__banner--ok" role="status">{notice}</p> : null}
      <form className="hr-admin-request__card" onSubmit={submit}>
        <div className="hr-admin-request__field">
          <div className="hr-admin-request__label-row">
            <label htmlFor="admin-request-subject">Subject</label>
            <span className="hr-admin-request__count">{subject.length}/150</span>
          </div>
          <input
            id="admin-request-subject"
            value={subject}
            onChange={(event) => setSubject(event.target.value)}
            maxLength={150}
            placeholder="Add a new department"
            required
          />
        </div>
        <div className="hr-admin-request__field">
          <div className="hr-admin-request__label-row">
            <label htmlFor="admin-request-details">Details</label>
            <span className="hr-admin-request__count">{details.length}/4000</span>
          </div>
          <textarea
            id="admin-request-details"
            value={details}
            onChange={(event) => setDetails(event.target.value)}
            maxLength={4000}
            placeholder="Explain what you need Admin to do."
            required
          />
        </div>
        <div className="hr-admin-request__actions">
          <p className="hr-admin-request__hint">This only sends a request. It does not change employees or departments.</p>
          <button type="submit" className="hr-admin-request__submit" disabled={busy}>
            {busy ? 'Sending…' : 'Send to Admin'}
          </button>
        </div>
      </form>
    </div>
  );
}
