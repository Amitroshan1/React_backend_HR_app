import HrModuleHeader from './HrModuleHeader';
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { LogOut, Archive } from 'lucide-react';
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

  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    async function loadAlerts() {
      try {
        const res = await fetch(`${HR_API_BASE}/offboarding/dashboard`, { headers: authHeaders(), signal: controller.signal });
        const json = await res.json().catch(() => ({}));
        if (controller.signal.aborted) return;
        if (!res.ok || !json.success) {
          setAlertError(json.message || 'Could not load overdue exit clearances.');
          return;
        }
        setAlerts(json.sla?.noc_overdue || []);
        setOverdueCount(json.summary?.noc_sla_overdue_count || 0);
        setAlertError('');
      } catch {
        if (controller.signal.aborted) return;
        setAlertError('Could not load overdue exit clearances.');
      }
    }
    void loadAlerts();
    return () => controller.abort();
  }, [refresh]);

  return (
    <section className="obx hr-work">
      <HrModuleHeader
        group="exit"
        title="Offboarding"
        onBack={onBack}
        backLabel="Back"
        showCategory={false}
        description="Track resignations and clearances, then submit completed exits to Admin."
      >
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
      </HrModuleHeader>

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
        onRefresh={() => setRefresh(value => value + 1)}
        onOpenDetail={(id) => onOpenSeparationDetail?.(id)}
      />
    </section>
  );
};

export default OffboardingDashboard;
