import { useEffect, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { getAccessToken } from '../../utils/authSession';
import './WorkspaceTrialNotice.css';

export default function WorkspaceTrialNotice({ tenantId }) {
  const { pathname } = useLocation();
  const [workspace, setWorkspace] = useState(null);

  useEffect(() => {
    if (!tenantId || Number(tenantId) === 1) return undefined;
    const controller = new AbortController();
    let pending = false;
    let refreshTimer;

    async function refresh() {
      if (pending) return;
      pending = true;
      window.clearTimeout(refreshTimer);
      const token = getAccessToken();
      try {
        const response = await fetch('/api/auth/workspace-subscription', {
          credentials: 'include',
          headers: token ? { Authorization: 'Bearer ' + token } : {},
          signal: controller.signal,
        });
        if (!response.ok) return;
        const { subscription } = await response.json();
        if (controller.signal.aborted) return;
        setWorkspace({ tenantId, terms: subscription });
        if (subscription && !subscription.read_only) {
          const remaining = Date.parse(subscription.trial_ends_at) - Date.now();
          refreshTimer = window.setTimeout(refresh, Math.min(Math.max(remaining + 1000, 30000), 2147483647));
        }
      } catch {
        // A failed refresh leaves the last available status visible.
      } finally {
        pending = false;
      }
    }

    refresh();
    window.addEventListener('focus', refresh);
    return () => {
      controller.abort();
      window.clearTimeout(refreshTimer);
      window.removeEventListener('focus', refresh);
    };
  }, [tenantId, pathname]);

  const trial = workspace?.tenantId === tenantId ? workspace?.terms : null;
  if (!trial) return null;
  const date = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })
    .format(new Date(trial.trial_ends_at));

  return (
    <p className="workspace-trial-notice" role="status">
      {trial.read_only ? 'Your trial has ended. The workspace is read-only.' : 'Trial ends ' + date + '.'}
    </p>
  );
}
