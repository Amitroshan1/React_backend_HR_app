const PREFIX = 'hr-overview-v2:';

export function readOverviewCache(userKey) {
  if (!userKey) return null;
  try {
    const raw = sessionStorage.getItem(PREFIX + userKey);
    if (!raw) return null;
    const data = JSON.parse(raw);
    if (!data || typeof data !== 'object' || !data.counts) return null;
    return data;
  } catch {
    return null;
  }
}

export function writeOverviewCache(userKey, payload) {
  if (!userKey || !payload?.counts) return;
  try {
    sessionStorage.setItem(PREFIX + userKey, JSON.stringify({
      counts: payload.counts,
      savedAt: Date.now(),
    }));
  } catch {
    /* ignore quota / private mode */
  }
}
