import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft, LogOut, Archive } from 'lucide-react';
import SeparationRequests from './SeparationRequests';
import { archiveReturnState } from './Archive/archiveReturn';
import { getAccessToken } from '../../utils/authSession';
import './offboarding-ui.css';

const HR_API_BASE = '/api/HumanResource';

function authHeaders() {
  const token = getAccessToken();
  const headers = token ? { Authorization: `Bearer ${token}` } : {};
  return headers;
}

const OffboardingDashboard = ({
  onBack,
  onOpenExitEmployee,
  onOpenSeparationDetail,
}) => {
  const navigate = useNavigate();
  const [alerts, setAlerts] = useState([]);
  const [overdueCount, setOverdueCount] = useState(0);
  const [alertError, setAlertError] = useState('');

  const loadAlerts = useCallback(async () => {
    try {
      const res = await fetch(`${HR_API_BASE}/offboarding/dashboard`, { headers: authHeaders() });
      const json = await res.json().catch(() => ({}));
      if (!res.ok || !json.success) {
        setAlertError(json.message || 'Could not load overdue exit clearances.');
        return;
      }
      setAlerts(json.sla?.noc_overdue || []);
      setOverdueCount(json.summary?.noc_sla_overdue_count || 0);
      setAlertError('');
    } catch {
      setAlertError('Could not load overdue exit clearances.');
    }
  }, []);

  useEffect(() => { void loadAlerts(); }, [loadAlerts]);

  return (
    <section className="obx">
      <header className="obx-head">
        <div>
          <button type="button" className="obx-back" onClick={onBack}>
            <ArrowLeft size={16} />
            Back
          </button>
          <h1>Offboarding</h1>
          <p>Review resignations, exit clearances, and submit ready exits to Admin.</p>
        </div>
        <div className="obx-actions">
          <button type="button" className="obx-btn" onClick={() => navigate('/archive-employees', { state: archiveReturnState('offboarding') })}>
            <Archive size={16} />
            Archive
          </button>
          {typeof onOpenExitEmployee === 'function' ? (
            <button type="button" className="obx-btn obx-btn--primary" onClick={onOpenExitEmployee}>
              <LogOut size={16} />
              Exit employee
            </button>
          ) : null}
        </div>
      </header>

      {(alerts.length > 0 || overdueCount > 0 || alertError) && (
        <section className="obx-sla" aria-label="Overdue exit clearances">
          <div className="obx-sla__head">
            <h2>Overdue exit clearances</h2>
            <span>{overdueCount} overdue</span>
          </div>
          {alertError ? <p className="obx-alert" role="alert">{alertError}</p> : null}
          {alerts.length === 0 ? (
            <p className="obx-sla__empty">No overdue exit clearances.</p>
          ) : (
            <ul className="obx-sla__list">
              {alerts.map((row) => (
                <li key={row.noc_id}>
                  <strong>{row.employee_name}</strong>
                  <span>{row.department_key} · {row.days_pending} days pending</span>
                  <button
                    type="button"
                    onClick={() => onOpenSeparationDetail?.(row.resignation_id)}
                    disabled={!row.resignation_id}
                  >
                    View clearance
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      <SeparationRequests
        embedded
        overdueClearances={alerts}
        onRefresh={loadAlerts}
        onOpenDetail={(id) => onOpenSeparationDetail?.(id)}
      />
    </section>
  );
};

export default OffboardingDashboard;
