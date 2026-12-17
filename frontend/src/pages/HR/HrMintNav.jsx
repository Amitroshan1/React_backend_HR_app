import { createElement, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { CalendarDays, House, LayoutGrid, Link2, Mail, MessageSquareText, Settings } from 'lucide-react';
import { getAccessToken, hasSignedInHint } from '../../utils/authSession';

export function HrMintNav({
  current = 'overview',
  counts = {},
  error,
  pinned = [],
  recent = [],
  onOverview,
  onInbox,
  onAttendance,
  onModules,
  onOpenModule,
}) {
  const navigate = useNavigate();
  const [showPinned, setShowPinned] = useState(true);
  const [showRecent, setShowRecent] = useState(true);
  const [queryNewCount, setQueryNewCount] = useState(0);

  useEffect(() => {
    let pending;
    const load = async () => {
      const token = getAccessToken();
      if (!token && !hasSignedInHint()) return;
      if (typeof document !== 'undefined' && document.visibilityState !== 'visible') return;
      pending?.abort();
      const controller = new AbortController();
      pending = controller;
      const headers = token ? { Authorization: `Bearer ${token}` } : {};
      try {
        const [unreadRes, newRes] = await Promise.all([
          fetch('/api/notifications/unread-count', {
            method: 'GET',
            credentials: 'include',
            headers,
            signal: controller.signal,
          }),
          fetch('/api/query/queries?status=new&page=1', {
            method: 'GET',
            credentials: 'include',
            headers,
            cache: 'no-store',
            signal: controller.signal,
          }),
        ]);
        if (controller.signal.aborted) return;

        let unread = 0;
        if (unreadRes.ok) {
          const unreadData = await unreadRes.json().catch(() => null);
          if (unreadData?.success) {
            unread = Number(unreadData.query_new_count ?? unreadData.query_unread_count ?? 0);
          }
        }

        let fresh = 0;
        if (newRes.ok) {
          const newData = await newRes.json().catch(() => null);
          if (newData?.success) {
            fresh = Number(newData.pagination?.total ?? newData.queries?.length ?? 0);
          }
        }

        // Badge = New-status queries only; unread is fallback when inbox request fails.
        setQueryNewCount(newRes.ok ? fresh : unread);
      } catch (err) {
        if (!controller.signal.aborted) {
          /* ignore transient badge failures */
        }
      }
    };
    load();
    const timer = window.setInterval(load, 30000);
    const refresh = () => load();
    window.addEventListener('queryNotificationsUpdated', refresh);
    window.addEventListener('notificationsUpdated', refresh);
    document.addEventListener('visibilitychange', refresh);
    return () => {
      pending?.abort();
      window.clearInterval(timer);
      window.removeEventListener('queryNotificationsUpdated', refresh);
      window.removeEventListener('notificationsUpdated', refresh);
      document.removeEventListener('visibilitychange', refresh);
    };
  }, []);

  const badges = {
    'Probation Reviews': counts.inbox_probation,
    'Employee Letters': counts.pending_employee_letter_count,
    'Offboarding Dashboard': counts.separations_attention,
    'Request History': counts.request_history_new,
  };
  const group = (label, items) => items.length > 0 && (
    <div className="hm-group">
      <strong>{label}</strong>
      {items.map(({ title, label: text, icon: Icon }) => (
        <button key={title} type="button" onClick={() => onOpenModule?.(title)}>
          {createElement(Icon)}{text}{!error && badges[title] > 0 && <b>{badges[title]}</b>}
        </button>
      ))}
    </div>
  );
  return (
    <nav aria-label="HR navigation" className="hm-nav">
      <div className="hm-logo"><Link2 />SaffoPeople</div>
      <button type="button" aria-current={current === 'overview' ? 'page' : undefined} onClick={onOverview}>
        <House />Overview
      </button>
      <button type="button" aria-current={current === 'inbox' ? 'page' : undefined} onClick={onInbox}>
        <Mail />HR Inbox {!error && counts.inbox_total > 0 && <b>{counts.inbox_total}</b>}
      </button>
      <button type="button" onClick={onAttendance}><CalendarDays />Attendance</button>
      <button type="button" aria-current={current === 'modules' ? 'page' : undefined} onClick={onModules}>
        <LayoutGrid />All HR modules
      </button>
      <button
        type="button"
        aria-current={current === 'query' ? 'page' : undefined}
        aria-label={queryNewCount > 0 ? `Query, ${queryNewCount} new` : 'Query'}
        title="New queries awaiting your department's first response"
        onClick={() => navigate('/queries/inbox?from=notification')}
      >
        <MessageSquareText />Query
        {queryNewCount > 0 ? <b>{queryNewCount > 99 ? '99+' : queryNewCount}</b> : null}
      </button>
      {showPinned && group('Pinned', pinned)}
      {showRecent && group('Recent', recent)}
      <details>
        <summary><Settings />Display settings</summary>
        <label>
          <input type="checkbox" checked={showPinned} onChange={() => setShowPinned(!showPinned)} /> Show pinned
        </label>
        <label>
          <input type="checkbox" checked={showRecent} onChange={() => setShowRecent(!showRecent)} /> Show recent
        </label>
      </details>
    </nav>
  );
}
