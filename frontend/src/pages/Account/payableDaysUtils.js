export function workTime(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return '—';
  const minutes = Math.floor(seconds / 60);
  return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, '0')}m`;
}

export function hasMonthlyHours(totals) {
  return Number.isFinite(totals?.seconds) && Number.isFinite(totals?.month_target_seconds);
}

export function rosterUrl(base, department, circle, period, employeeId) {
  const [year, month] = period.split('-');
  const params = new URLSearchParams({ emp_type: department, circle, month, year });
  if (employeeId) params.set('breakdown', employeeId);
  return `${base}/employees-by-type-circle?${params}`;
}
