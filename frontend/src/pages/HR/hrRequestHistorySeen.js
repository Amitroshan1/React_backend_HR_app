export const HR_REQUEST_HISTORY_SEEN_KEY = 'hr_request_history_seen_at';

export function markRequestHistorySeen() {
  try {
    localStorage.setItem(HR_REQUEST_HISTORY_SEEN_KEY, new Date().toISOString());
  } catch {
    /* ignore */
  }
}

export function getRequestHistorySeenAt() {
  try {
    return localStorage.getItem(HR_REQUEST_HISTORY_SEEN_KEY) || '';
  } catch {
    return '';
  }
}
