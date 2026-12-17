import React, { useState, useEffect } from 'react';
import { useUser } from '../../components/layout/UserContext';
import { Toast } from '../Wfh/ui/Toast';
import { Link } from 'react-router-dom';
import { ArrowLeft, CalendarCheck, CalendarDays, Clock3, Send, CheckCircle2 } from 'lucide-react';
import './Separation.css';
import { useRefreshOnNavigate } from '../../hooks/useRefreshOnNavigate';
import { formatDate } from '../../utils/dateFormat';
import { getAccessToken } from "../../utils/authSession";

const API_BASE_URL = '/api/leave';
const SUBMIT_ENABLE_CHARS = 10;


function todayIsoIST() {
  return new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' });
}

function addDaysIso(isoDate, days) {
  const n = Number(days);
  if (!isoDate || !Number.isFinite(n)) return isoDate;
  const [y, m, d] = isoDate.split('-').map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + n));
  return dt.toISOString().slice(0, 10);
}

const EMPTY_NOTICE = {
  notice_active: false,
  notice_period_days: null,
  notice_start_date: null,
  notice_end_date: null,
  days_left: 0,
  can_revoke: false,
};

function Button({ children, variant = 'primary', className = '', ...props }) {
  return (
    <button
      type="button"
      className={['btn', variant, className].filter(Boolean).join(' ')}
      {...props}
    >
      {children}
    </button>
  );
}

function DownloadExperienceLetterButton({ apiBase }) {
  const [downloading, setDownloading] = useState(false);
  const handleDownload = async () => {
    const token = getAccessToken();
    if (!token) return;
    setDownloading(true);
    try {
      const res = await fetch(`${apiBase}/experience-letter`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error('Download failed');
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download =
        res.headers.get('Content-Disposition')?.split('filename=')?.[1]?.replace(/"/g, '') ||
        'experience-letter.pdf';
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (e) {
      console.error(e);
      alert('Could not download experience letter. Please try again.');
    } finally {
      setDownloading(false);
    }
  };
  return (
    <button type="button" className="btn-download-noc" onClick={handleDownload} disabled={downloading}>
      {downloading ? 'Downloading...' : 'Download experience letter'}
    </button>
  );
}

function DownloadRelievingLetterButton({ apiBase }) {
  const [downloading, setDownloading] = useState(false);
  const handleDownload = async () => {
    const token = getAccessToken();
    if (!token) return;
    setDownloading(true);
    try {
      const res = await fetch(`${apiBase}/relieving-letter`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error('Download failed');
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download =
        res.headers.get('Content-Disposition')?.split('filename=')?.[1]?.replace(/"/g, '') ||
        'relieving-letter.pdf';
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (e) {
      console.error(e);
      alert('Could not download relieving letter. Please try again.');
    } finally {
      setDownloading(false);
    }
  };
  return (
    <button type="button" className="btn-download-noc" onClick={handleDownload} disabled={downloading}>
      {downloading ? 'Downloading...' : 'Download relieving letter'}
    </button>
  );
}

export const Separation = () => {
  const { userData } = useUser();
  const [step, setStep] = useState('policy');
  const [resignation, setResignation] = useState(null);
  const [notice, setNotice] = useState(EMPTY_NOTICE);
  const [revoking, setRevoking] = useState(false);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [toast, setToast] = useState({ show: false, message: '', type: 'success' });
  const [history, setHistory] = useState([]);
  const [employeeOffboarding, setEmployeeOffboarding] = useState(null);

  const user = userData?.user || {};
  const userName = user?.name || user?.first_name || 'User';
  const userEmail = user?.email || '';
  const userDoj = user?.doj
    ? formatDate(user.doj)
    : user?.date_of_joining
      ? formatDate(user.date_of_joining)
      : 'N/A';

  const fetchResignationStatus = async (updateStep = true) => {
    if (updateStep) setLoading(true);
    const token = getAccessToken();
    if (!token) {
      if (updateStep) setLoading(false);
      return;
    }

    try {
      const res = await fetch(`${API_BASE_URL}/seperation`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      const text = await res.text();
      let json = {};
      try {
        json = text ? JSON.parse(text) : {};
      } catch {
        throw new Error('The server could not complete this request. Please try again.');
      }

      if (!res.ok) {
        throw new Error(json.message || 'Failed to fetch resignation status');
      }

      setHistory(Array.isArray(json.history) ? json.history : []);

      if (json.success && json.resignation) {
        setResignation(json.resignation);
        setNotice(json.notice || EMPTY_NOTICE);
        setEmployeeOffboarding(json.employee_offboarding || null);

        if (updateStep) {
          const alreadySubmitted = Boolean(json.already_submitted);
          if (alreadySubmitted) {
            setStep('success');
          } else {
            setStep('resignation');
          }
        }
      } else {
        setResignation(null);
        setNotice(json.notice || EMPTY_NOTICE);
        setEmployeeOffboarding(json.employee_offboarding || null);
        if (updateStep) setStep('resignation');
      }
    } catch (err) {
      if (updateStep) setStep('resignation');
      console.error('Error fetching resignation status:', err);
    } finally {
      if (updateStep) setLoading(false);
    }
  };

  useRefreshOnNavigate(() => {
    fetchResignationStatus();
  });

  useEffect(() => {
    const onRevoked = () => {
      fetchResignationStatus(false).then(() => setStep('resignation'));
    };
    window.addEventListener('resignation-revoked', onRevoked);
    return () => window.removeEventListener('resignation-revoked', onRevoked);
  }, []);

  // Submit only the separation request. Department NOC is handled downstream.
  const handleApplySeparation = async (data) => {
    if (submitting) return;
    if (!data?.reason?.trim()) {
      setToast({
        show: true,
        message: 'Please enter a reason for resignation.',
        type: 'error',
      });
      setStep('resignation');
      return;
    }

    const token = getAccessToken();
    if (!token) {
      setToast({ show: true, message: 'Please login again', type: 'error' });
      return;
    }

    setSubmitting(true);
    setToast({ show: false, message: '', type: 'success' });
    try {
      const res = await fetch(`${API_BASE_URL}/seperation`, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          resignation_date: data.resignationDate,
          expected_notice_days: notice.notice_period_days,
          reason: data.reason.trim(),
        }),
      });
      const json = await res.json().catch(() => ({}));
      if (!res.ok || !json.success) {
        if (res.status === 409 && json.notice) setNotice(json.notice);
        throw new Error(json.message || 'Failed to submit separation');
      }
      setToast({
        show: true,
        message: json.message || 'Separation submitted successfully.',
        type: 'success',
      });
      if (json.notice) setNotice(json.notice);
      setResignation({ resignation_date: data.resignationDate, reason: data.reason.trim(), status: 'Pending' });
      await fetchResignationStatus(false);
      setStep('success');
    } catch (err) {
      setToast({
        show: true,
        message: err.message || 'Failed to submit separation',
        type: 'error',
      });
      console.error('Error finalizing separation:', err);
    } finally {
      setSubmitting(false);
    }
  };

  const handleRevokeResignation = async () => {
    if (revoking) return;
    const token = getAccessToken();
    if (!token) {
      setToast({ show: true, message: 'Please login again', type: 'error' });
      return;
    }
    const ok = window.confirm('Are you sure you want to revoke your resignation?');
    if (!ok) return;

    setRevoking(true);
    setToast({ show: false, message: '', type: 'success' });
    try {
      const res = await fetch(`${API_BASE_URL}/seperation/revoke`, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: '{}',
      });
      const text = await res.text();
      let json = {};
      try {
        json = text ? JSON.parse(text) : {};
      } catch {
        throw new Error(
          res.ok
            ? 'Resignation may have been revoked, but the server returned an empty response. Please refresh.'
            : 'The server could not complete this request. Please try again.'
        );
      }
      if (!res.ok || !json.success) {
        throw new Error(json.message || json.msg || json.error || 'Failed to revoke resignation');
      }
      setToast({
        show: true,
        message: json.message || 'Resignation revoked successfully',
        type: 'success',
      });
      if (json.notice) {
        setNotice(json.notice);
      }
      window.dispatchEvent(new CustomEvent('resignation-revoked', { detail: json }));
      await fetchResignationStatus(false);
      setStep('resignation');
    } catch (err) {
      setToast({
        show: true,
        message: err.message || 'Failed to revoke resignation',
        type: 'error',
      });
      console.error('Error revoking resignation:', err);
    } finally {
      setRevoking(false);
    }
  };

  return (
    <div className="separation-page-wrapper">
      {toast.show && (
        <Toast
          message={toast.message}
          type={toast.type}
          onClose={() => setToast({ ...toast, show: false })}
          hideIcon
          hideClose
        />
      )}

      <div className="separation-card-container">
        <Link className="separation-back" to="/dashboard">
          <ArrowLeft size={17} aria-hidden="true" /> Back to dashboard
        </Link>
        {loading ? <div className="separation-loading" role="status">Loading…</div> : <>
        {step === 'policy' && (
          <div className="card slide-in warning">
            <h2>Resignation Policy</h2>
            <p>Please review the company exit policy carefully before initiating your resignation.</p>
            <Button onClick={() => setStep('resignation')}>I Understand</Button>
          </div>
        )}

        {step === 'resignation' && !notice?.notice_period_days && <div className="resign-panel" role="alert">
          Could not load your notice period. <button className="resign-button" onClick={() => fetchResignationStatus()}>Retry</button>
        </div>}
        {step === 'resignation' && notice?.notice_period_days && (
          <>
            <ResignationFormCard
              userName={userName}
              userEmail={userEmail}
              userDoj={userDoj}
              noticePeriodDays={notice?.notice_period_days}
              onSubmit={handleApplySeparation}
              submitting={submitting}
            />
            {history.length > 0 && (
              <div className="card slide-in history-card">
                <h3>Previous Resignation Requests</h3>
                <table className="history-table">
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Status</th>
                      <th>Reason</th>
                      <th>Submitted On</th>
                    </tr>
                  </thead>
                  <tbody>
                    {history.map((item) => (
                      <tr key={item.id}>
                        <td>{item.resignation_date ? formatDate(item.resignation_date) : '-'}</td>
                        <td>{item.status}</td>
                        <td>{item.reason}</td>
                        <td>{item.created_at ? formatDate(item.created_at) : '-'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}

        {step === 'success' && (
          <div className="resign-panel">
            <h1><CheckCircle2 size={25} /> Resignation submitted</h1>
            {resignation && <>
              <p className="resign-description">Request status · {resignation.status || 'Pending'}</p>
              <NoticeSummary start={resignation.resignation_date} days={notice.notice_period_days}
                end={notice.notice_end_date} finalDate={employeeOffboarding?.is_exited && employeeOffboarding.exit_date} />
              {notice.notice_active && <p className="resign-description">{notice.days_left} {notice.days_left === 1 ? 'day' : 'days'} remaining</p>}
              <h3>Reason for resignation</h3>
              <p className="resign-reason">{resignation.reason}</p>
            </>}
            {notice?.notice_active && notice?.can_revoke && (
              <div className="revoke-section">
                <Button variant="danger" onClick={handleRevokeResignation} disabled={revoking}>
                  {revoking ? 'Revoking...' : 'Revoke Resignation'}
                </Button>
              </div>
            )}
            {employeeOffboarding?.is_exited && (
              <div className="noc-download-section exit-status-section">
                <h4>Exit status</h4>
                <div className="detail-row">
                  <span className="label">Exit type:</span>
                  <span className="value">{employeeOffboarding.exit_type || '—'}</span>
                </div>
                <div className="detail-row">
                  <span className="label">Last working day:</span>
                  <span className="value">{formatDate(employeeOffboarding.exit_date)}</span>
                </div>
                {employeeOffboarding.login_until && (
                  <div className="detail-row">
                    <span className="label">System access until:</span>
                    <span className="value">{formatDate(employeeOffboarding.login_until)}</span>
                  </div>
                )}
                <div className="detail-row">
                  <span className="label">F&amp;F status:</span>
                  <span className="value">{employeeOffboarding.fnf_status || 'none'}</span>
                </div>
                {employeeOffboarding.can_download_relieving_letter && (
                  <DownloadRelievingLetterButton apiBase={API_BASE_URL} />
                )}
                {employeeOffboarding.can_download_experience_letter && (
                  <DownloadExperienceLetterButton apiBase={API_BASE_URL} />
                )}
              </div>
            )}
          </div>
        )}
        </>}
      </div>
    </div>
  );
};

const dateLabel = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC',
});

function NoticeSummary({ start, days, end, finalDate }) {
  const lastDay = finalDate || end;
  return (
    <dl className="resign-dates" aria-label="Resignation dates">
      <div>
        <dt><CalendarDays /> Submission date</dt>
        <dd><time dateTime={start}>{dateLabel.format(new Date(start))}</time></dd>
      </div>
      <div>
        <dt><Clock3 /> Notice period</dt>
        <dd>{days} {days === 1 ? 'day' : 'days'}</dd>
      </div>
      <div>
        <dt><CalendarCheck /> Last working day</dt>
        <dd>{lastDay ? <time dateTime={lastDay}>{dateLabel.format(new Date(lastDay))}</time> : 'Pending'}</dd>
      </div>
    </dl>
  );
}

function ResignationFormCard({ userName, userEmail, userDoj, noticePeriodDays, onSubmit, submitting }) {
  const [reason, setReason] = useState('');
  const [applyDate, setApplyDate] = useState(todayIsoIST);
  const lastWorkingDay = addDaysIso(applyDate, noticePeriodDays);
  const count = reason.trim().length;
  const initials = userName.trim().split(/\s+/).slice(0, 2).map(word => word[0]).join('').toUpperCase();

  useEffect(() => {
    const refresh = () => setApplyDate(todayIsoIST());
    const timer = window.setInterval(refresh, 30000);
    window.addEventListener('focus', refresh);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('focus', refresh);
    };
  }, []);

  return (
    <section className="resign-panel" aria-labelledby="resign-title">
      <h1 id="resign-title">Submit resignation</h1>
      <p className="resign-description">Review your notice period and last working day before submitting your request.</p>
      <div className="resign-profile">
        <span className="resign-avatar" aria-hidden="true">{initials}</span>
        <div><strong>{userName}</strong><span>{userEmail}</span></div>
        <span className="resign-joined">Joined {userDoj}</span>
      </div>
      <NoticeSummary start={applyDate} days={noticePeriodDays} end={lastWorkingDay} />
      <p className="resign-caption">Your last working day is calculated from today using your agreed notice period in calendar days.</p>
      <label htmlFor="resign-reason">Reason for resignation <span aria-hidden="true">*</span></label>
      <textarea id="resign-reason" rows={5} required disabled={submitting} aria-describedby="resign-help"
        placeholder="Share your reason for leaving…" value={reason} onChange={event => setReason(event.target.value)} />
      <div id="resign-help" className="resign-help">
        <span>Minimum {SUBMIT_ENABLE_CHARS} characters</span>
        <span>{count} {count === 1 ? 'character' : 'characters'}</span>
      </div>
      <footer className="resign-footer">
        <p>Submitting this request formally notifies your manager and HR of your resignation.</p>
        <button type="button" className="resign-button" disabled={count < SUBMIT_ENABLE_CHARS || submitting}
          onClick={() => onSubmit({ resignationDate: applyDate, reason })}>
          <Send size={16} /> {submitting ? 'Submitting…' : 'Submit resignation'}
        </button>
      </footer>
    </section>
  );
}
