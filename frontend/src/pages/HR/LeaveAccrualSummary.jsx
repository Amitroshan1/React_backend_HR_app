import React, { useCallback, useState } from 'react';
import { useRefreshOnNavigate } from '../../hooks/useRefreshOnNavigate';
import { ArrowLeft, RefreshCw, CalendarClock } from 'lucide-react';
import './LeaveAccrualSummary.css';
import { getAccessToken } from "../../utils/authSession";

const API_BASE = '/api/HumanResource';

const emptyRun = {
  events_total: 0,
  admins_affected: 0,
  pl_credits: 0,
  cl_credits: 0,
  pl_bonuses: 0,
  year_resets: 0,
  skips: 0,
  errors: 0,
};

export const LeaveAccrualSummary = ({ onBack }) => {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [data, setData] = useState({
    latest_run_date: null,
    latest_run: emptyRun,
    recent_runs: [],
    exceptions: [],
  });

  const getAuthHeaders = useCallback(() => {
    const token = getAccessToken();
    return token ? { Authorization: `Bearer ${token}` } : {};
  }, []);

  const fetchSummary = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await fetch(`${API_BASE}/leave-accrual/summary?limit=10`, {
        headers: getAuthHeaders(),
      });
      const json = await res.json().catch(() => ({}));
      if (!res.ok || !json.success) {
        setError(json.message || 'Failed to load leave accrual summary');
        return;
      }
      setData({
        latest_run_date: json.latest_run_date || null,
        latest_run: json.latest_run || emptyRun,
        recent_runs: json.recent_runs || [],
        exceptions: json.exceptions || [],
      });
    } catch {
      setError('Network error. Please try again.');
    } finally {
      setLoading(false);
    }
  }, [getAuthHeaders]);

  useRefreshOnNavigate(() => {
    fetchSummary();
  });

  const latest = data.latest_run || {};

  return (
    <div className="leave-accrual-page hr-main-container">
      <button type="button" className="btn-back-updates" onClick={onBack}>
        <ArrowLeft size={16} /> Back to Updates
      </button>

      <div className="leave-accrual-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
          <h2 style={{ margin: 0, display: 'flex', alignItems: 'center', gap: '8px' }}>
            <CalendarClock size={22} /> Leave Accrual Monitor
          </h2>
          <button
            type="button"
            className="leave-accrual-refresh-btn"
            onClick={fetchSummary}
            disabled={loading}
          >
            <RefreshCw size={16} /> {loading ? 'Refreshing...' : 'Refresh'}
          </button>
        </div>

        {error && (
          <div style={{ marginTop: '12px', padding: '12px', borderRadius: '8px', background: '#fef2f2', color: '#b91c1c' }}>
            {error}
          </div>
        )}

        <div style={{ marginTop: '16px', display: 'grid', gridTemplateColumns: 'repeat(4, minmax(120px, 1fr))', gap: '10px' }}>
          <div style={{ padding: '10px', background: '#f8fafc', borderRadius: '8px' }}>
            <div style={{ fontSize: '12px', color: '#64748b' }}>Latest Run</div>
            <div style={{ fontWeight: 600 }}>{data.latest_run_date || '-'}</div>
          </div>
          <div style={{ padding: '10px', background: '#f8fafc', borderRadius: '8px' }}>
            <div style={{ fontSize: '12px', color: '#64748b' }}>PL / CL / Bonus</div>
            <div style={{ fontWeight: 600 }}>
              {latest.pl_credits ?? 0} / {latest.cl_credits ?? 0} / {latest.pl_bonuses ?? 0}
            </div>
          </div>
          <div style={{ padding: '10px', background: '#f8fafc', borderRadius: '8px' }}>
            <div style={{ fontSize: '12px', color: '#64748b' }}>Year resets</div>
            <div style={{ fontWeight: 600 }}>{latest.year_resets ?? 0}</div>
          </div>
          <div style={{ padding: '10px', background: '#fef2f2', borderRadius: '8px' }}>
            <div style={{ fontSize: '12px', color: '#64748b' }}>Not credited / errors</div>
            <div style={{ fontWeight: 600 }}>{latest.skips ?? 0} / {latest.errors ?? 0}</div>
          </div>
        </div>

        <div style={{ marginTop: '18px' }}>
          <h3 style={{ marginTop: 0 }}>Recent Runs</h3>
          {loading ? (
            <p style={{ color: '#64748b' }}>Loading...</p>
          ) : data.recent_runs.length === 0 ? (
            <p style={{ color: '#64748b' }}>No accrual runs found yet.</p>
          ) : (
            <div style={{ overflowX: 'auto' }}>
              <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                <thead>
                  <tr style={{ textAlign: 'left', borderBottom: '1px solid #e2e8f0' }}>
                    <th style={{ padding: '8px' }}>Run Date</th>
                    <th style={{ padding: '8px' }}>Admins</th>
                    <th style={{ padding: '8px' }}>PL</th>
                    <th style={{ padding: '8px' }}>CL</th>
                    <th style={{ padding: '8px' }}>Bonus</th>
                    <th style={{ padding: '8px' }}>Resets</th>
                    <th style={{ padding: '8px' }}>Not credited</th>
                    <th style={{ padding: '8px' }}>Errors</th>
                  </tr>
                </thead>
                <tbody>
                  {data.recent_runs.map((row) => (
                    <tr key={row.run_date} style={{ borderBottom: '1px solid #f1f5f9' }}>
                      <td style={{ padding: '8px' }}>{row.run_date}</td>
                      <td style={{ padding: '8px' }}>{row.admins_affected ?? 0}</td>
                      <td style={{ padding: '8px' }}>{row.pl_credits ?? 0}</td>
                      <td style={{ padding: '8px' }}>{row.cl_credits ?? 0}</td>
                      <td style={{ padding: '8px' }}>{row.pl_bonuses ?? 0}</td>
                      <td style={{ padding: '8px' }}>{row.year_resets ?? 0}</td>
                      <td style={{ padding: '8px' }}>{row.skips ?? 0}</td>
                      <td style={{ padding: '8px' }}>{row.errors ?? 0}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div style={{ marginTop: '22px' }}>
          <h3 style={{ marginTop: 0 }}>Why leave was not credited</h3>
          <p style={{ color: '#64748b', fontSize: '13px', marginTop: 0 }}>
            Each employee is either credited or given a reason (probation, not yet eligible, zero this month, or job error).
          </p>
          {(data.exceptions || []).length === 0 ? (
            <p style={{ color: '#64748b' }}>No skip or error rows yet.</p>
          ) : (
            <div style={{ overflowX: 'auto' }}>
              <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                <thead>
                  <tr style={{ textAlign: 'left', borderBottom: '1px solid #e2e8f0' }}>
                    <th style={{ padding: '8px' }}>Date</th>
                    <th style={{ padding: '8px' }}>Employee</th>
                    <th style={{ padding: '8px' }}>Code</th>
                    <th style={{ padding: '8px' }}>Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {data.exceptions.map((row) => (
                    <tr key={`${row.admin_id}-${row.event_key}-${row.run_date}`} style={{ borderBottom: '1px solid #f1f5f9' }}>
                      <td style={{ padding: '8px' }}>{row.run_date}</td>
                      <td style={{ padding: '8px' }}>{row.name} ({row.emp_id || row.admin_id})</td>
                      <td style={{ padding: '8px' }}>{row.reason_code || row.status}</td>
                      <td style={{ padding: '8px' }}>{row.reason_text || row.event_key}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
