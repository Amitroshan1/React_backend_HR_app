import { rememberHrPanelView } from '../../../hooks/usePersistedView';

/** Where Archive was opened from, so Admin-dashboard Back can return there. */
export function archiveReturnState(origin) {
  return { archiveReturn: origin };
}

export function readArchiveReturn(location) {
  const value = location?.state?.archiveReturn;
  if (value === 'offboarding' || value === 'hr-exit' || value === 'exit-route') return value;
  return null;
}

export function labelForArchiveReturn(origin) {
  if (origin === 'hr-exit' || origin === 'exit-route') return 'Back to Exit';
  return 'Back to Offboarding';
}

/** Admin-dashboard return into the HR exit card. Does not clear the admin visit. */
export function returnToHrExitCard(navigate, origin) {
  if (origin === 'exit-route') {
    navigate('/exit-employees');
    return;
  }
  const view = origin === 'hr-exit' ? 'exit_employee' : 'offboarding_dashboard';
  rememberHrPanelView(view);
  navigate(`/hr?view=${view}`);
}
