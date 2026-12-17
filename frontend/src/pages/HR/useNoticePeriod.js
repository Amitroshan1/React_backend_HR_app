import { useEffect, useMemo, useState } from 'react';
import { getAccessToken } from '../../utils/authSession';
import { fetchWithTimeout } from '../../utils/networkStatus';

export function useNoticePeriod({ enabled, circle, saved, choice, allowNoCircle = false }) {
  const [result, setResult] = useState(null);
  const [retry, setRetry] = useState(0);
  const key = enabled && (circle || allowNoCircle) ? circle || '' : null;
  const request = useMemo(() => ({ key, retry }), [key, retry]);
  useEffect(() => {
    if (request.key === null) return;
    const controller = new AbortController();
    const token = getAccessToken();
    fetchWithTimeout('/api/HumanResource/notice-policy?circle=' + encodeURIComponent(request.key), {
      headers: token ? { Authorization: 'Bearer ' + token } : {},
      signal: controller.signal,
    }).then(async response => {
      const data = await response.json();
      if (!response.ok || !Number.isInteger(data.days) || data.days < 1 || data.days > 365) throw new Error();
      if (!controller.signal.aborted) setResult({ request, days: data.days, source: data.source });
    }).catch(() => {
      if (!controller.signal.aborted) setResult({ request, error: true });
    });
    return () => controller.abort();
  }, [request]);

  const policy = result?.request === request ? result : null;
  const custom = choice != null && choice !== 'policy';
  const retained = choice == null && saved != null;
  const value = custom ? choice : retained ? saved : policy?.days;
  const days = Number(value);
  return {
    value, days, custom, retained, saved, policy, circle, allowNoCircle,
    source: custom ? 'custom' : retained ? 'saved' : policy?.source,
    valid: Number.isInteger(days) && days >= 1 && days <= 365 && (retained || (custom && key !== null) || !!policy?.days),
    reload: () => setRetry(n => n + 1),
  };
}
