import React, { useCallback, useMemo, useState } from 'react';
import {
  AlertCircle, ArrowRight, CalendarDays, CheckCircle2, FileText, LogOut, RefreshCw, Search,
  ShieldCheck, TrendingDown, Wallet,
} from 'lucide-react';
import { useRefreshOnNavigate } from '../../hooks/useRefreshOnNavigate';
import { formatDateDDMMYYYY } from '../../utils/dateFormat';
import { getAccessToken } from '../../utils/authSession';
import { HrMintNav } from './HrMintNav';
import './HrDashboard.css';
import './HRInbox.css';

const HR_API_BASE = '/api/HumanResource';

const FILTERS = [
  { key: 'probation', summary: 'probation', label: 'Probation', hint: 'Awaiting HR decision', icon: ShieldCheck, color: 'blue' },
  { key: 'noc', summary: 'noc_pending', label: 'Exit clearances', hint: 'HR NOC pending', icon: LogOut, color: 'red' },
  { key: 'noc_application', summary: 'noc_applications', label: 'Employee letters', hint: 'Letters to prepare', icon: FileText, color: 'purple' },
  { key: 'exit', summary: 'exit_pipeline', label: 'Separations', hint: 'Active exits', icon: TrendingDown, color: 'amber' },
  { key: 'leave', summary: 'leave_pending', label: 'Leave / WFH', hint: 'Pending requests', icon: CalendarDays, color: 'teal' },
  { key: 'salary_revision', summary: 'salary_revision', label: 'Salary revision', hint: 'Compensation queue', icon: Wallet, color: 'pink' },
];

const TYPE_LABELS = {
  probation: 'Probation',
  noc: 'Exit clearance',
  noc_application: 'Employee letter',
  exit: 'Separation',
  leave: 'Leave / WFH',
  salary_revision: 'Salary revision',
};

function Avatar({ name }) {
  const words = (name || '?').trim().split(/\s+/);
  return <span className="hm-avatar" aria-hidden="true">{words[0][0]}{words.length > 1 && words.at(-1)[0]}</span>;
}

function Bone({ className = '' }) {
  return <span className={`hm-bone ${className}`.trim()} aria-hidden="true" />;
}

export const HRInbox = ({
  onBack, onNavigate, onOpenModule, counts = {}, pinned = [], recent = [], onSummary,
}) => {
  const [items, setItems] = useState([]);
  const [summary, setSummary] = useState({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [filter, setFilter] = useState('all');
  const [term, setTerm] = useState('');
  const [highOnly, setHighOnly] = useState(false);

  const fetchInbox = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const token = getAccessToken();
      const res = await fetch(`${HR_API_BASE}/inbox`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      const data = await res.json();
      if (res.ok && data.success) {
        setItems(data.items || []);
        setSummary(data.summary || {});
        onSummary?.(data.summary || {});
      } else {
        setError(data.message || 'Failed to load inbox');
        setItems([]);
      }
    } catch {
      setError('Network error. Please try again.');
      setItems([]);
    } finally {
      setLoading(false);
    }
  }, [onSummary]);

  useRefreshOnNavigate(fetchInbox);

  const filtered = useMemo(() => {
    const q = term.trim().toLowerCase();
    return items.filter((item) => {
      if (filter !== 'all' && item.type !== filter) return false;
      if (highOnly && item.priority !== 'high') return false;
      if (!q) return true;
      return [item.employee_name, item.emp_id, item.title, item.subtitle, TYPE_LABELS[item.type]]
        .join(' ').toLowerCase().includes(q);
    });
  }, [items, filter, term, highOnly]);

  const openItem = (item) => {
    if (!onNavigate || !item.deep_link_view) return;
    // Prefer API deep_link_view so salary/compensation and 360 links stay aligned.
    if (item.deep_link_view === 'employee_360' && item.admin_id) {
      const tab = item.deep_link_employee_tab === 'payroll'
        ? 'accounts'
        : (item.deep_link_employee_tab || 'profile');
      onNavigate('employee_360', {
        employee: {
          id: item.admin_id,
          name: item.employee_name || 'Employee',
          emp_id: item.emp_id || '',
          email: item.employee_email || '',
          circle: item.circle || '',
          type: item.emp_type || '',
        },
        tab,
      });
      return;
    }
    if (item.deep_link_view === 'separation_detail' && item.resignation_id) {
      onNavigate('separation_detail', { resignationId: item.resignation_id });
      return;
    }
    onNavigate(item.deep_link_view, item.deep_link_filters ? { leaveContext: item.deep_link_filters } : undefined);
  };

  const open360 = (item) => {
    if (!item.admin_id || !onNavigate) return;
    const tab = item.deep_link_employee_tab === 'payroll'
      ? 'accounts'
      : (item.deep_link_employee_tab || 'profile');
    onNavigate('employee_360', {
      employee: {
        id: item.admin_id,
        name: item.employee_name || 'Employee',
        emp_id: item.emp_id || '',
        email: item.employee_email || '',
        circle: item.circle || '',
        type: item.emp_type || '',
      },
      tab,
    });
  };

  const badgeCounts = {
    ...counts,
    inbox_total: summary.total ?? counts.inbox_total,
    inbox_probation: summary.probation ?? counts.inbox_probation,
  };

  return (
    <div className="hr-mint hr-mint--inbox">
      <HrMintNav
        current="inbox"
        counts={badgeCounts}
        pinned={pinned}
        recent={recent}
        onOverview={onBack}
        onInbox={fetchInbox}
        onAttendance={() => onOpenModule?.('Biometric Attendance')}
        onModules={() => onNavigate?.('updates')}
        onOpenModule={onOpenModule}
      />

      <header className="hm-hero hm-inbox-hero">
        <div>
          <h2>HR Inbox</h2>
          <span>Work that still needs an HR decision. Open a row to finish it in the matching module.</span>
        </div>
        <div className="hm-inbox-hero__meta">
          <strong>{summary.total ?? 0}</strong>
          <small>Open items</small>
          <button type="button" className="hm-primary" onClick={fetchInbox} disabled={loading}>
            <RefreshCw size={16} /> {loading ? 'Refreshing…' : 'Refresh'}
          </button>
        </div>
      </header>

      <section className="hm-panel hm-stats hm-inbox-stats" aria-label="Inbox categories">
        {FILTERS.map(({ key, summary: summaryKey, label, hint, icon: Icon, color }) => {
          const value = summary[summaryKey] ?? 0;
          return (
            <button
              key={key}
              type="button"
              aria-pressed={filter === key}
              onClick={() => setFilter((current) => (current === key ? 'all' : key))}
            >
              <span className={'hm-icon hm-' + color}>{React.createElement(Icon)}</span>
              <div>{label}<strong>{loading ? '—' : value}</strong><small>{hint}</small></div>
            </button>
          );
        })}
      </section>

      <section className="hm-panel hm-directory" aria-label="Pending HR work">
        <div className="hm-row">
          <h2>{filter === 'all' ? 'All pending work' : TYPE_LABELS[filter]}</h2>
          <label className="hm-inbox-high">
            <input type="checkbox" checked={highOnly} onChange={() => setHighOnly((v) => !v)} />
            Overdue / high priority
          </label>
        </div>
        <form className="hm-inbox-search" onSubmit={(e) => e.preventDefault()}>
          <label>
            <Search size={16} />
            <input
              type="search"
              value={term}
              onChange={(e) => setTerm(e.target.value)}
              placeholder="Search name, ID, or type"
              aria-label="Search inbox"
            />
          </label>
        </form>
        <div className="hm-table" aria-busy={loading}>
          <div className="hm-head hm-inbox-head"><b>Employee</b><b>Type</b><b>Due</b></div>
          {loading ? (
            <div className="hm-skel-rows" aria-hidden="true">
              {[0, 1, 2, 3].map((key) => (
                <div key={key} className="hm-person hm-person--skel hm-inbox-row">
                  <div>
                    <Bone className="hm-bone--avatar" />
                    <div>
                      <Bone className="hm-bone--name" />
                      <Bone className="hm-bone--meta" />
                    </div>
                  </div>
                  <Bone className="hm-bone--cell" />
                  <Bone className="hm-bone--cell" />
                </div>
              ))}
            </div>
          ) : null}
          {error ? (
            <p className="hm-inbox-msg"><AlertCircle size={18} /> {error} <button type="button" onClick={fetchInbox}>Retry</button></p>
          ) : null}
          {!loading && !error && filtered.length === 0 ? (
            <div className="hm-inbox-empty">
              <CheckCircle2 size={28} />
              <div>
                <b>All caught up</b>
                <small>
                  {filter === 'all'
                    ? 'No pending HR actions right now.'
                    : 'Nothing in this category. Choose another tile or clear the search.'}
                </small>
              </div>
            </div>
          ) : null}
          {!loading && filtered.map((item) => (
            <div
              key={item.id}
              className={`hm-person hm-inbox-row${item.priority === 'high' ? ' is-high' : ''}`}
            >
              <div>
                <Avatar name={item.employee_name} />
                <div>
                  <b>{item.employee_name || 'Employee'}</b>
                  <small>{[item.emp_id, item.subtitle].filter(Boolean).join(' · ')}</small>
                </div>
              </div>
              <span>{TYPE_LABELS[item.type] || item.type}</span>
              <span>{formatDateDDMMYYYY(item.due_at, '—')}</span>
              <div>
                <button type="button" onClick={() => openItem(item)}>
                  Open <ArrowRight size={15} />
                </button>
                {item.admin_id ? (
                  <button type="button" onClick={() => open360(item)}>360°</button>
                ) : null}
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
};

export default HRInbox;
