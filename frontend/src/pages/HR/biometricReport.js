import { getAccessToken } from '../../utils/authSession';

export const api = '/api/hr/biometric';
export const headers = () => ({ Authorization: 'Bearer ' + getAccessToken() });
export const today = () => new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Kolkata' }).format(new Date());
export const defaults = () => ({ mode: 'month', month: today().slice(0, 7), date: today(), emp_id: '' });
export const scanTime = value => value?.slice(11, 19) || '—';

export function reportParams(filters) {
  const params = new URLSearchParams();
  params.set(filters.mode, filters[filters.mode]);
  if (filters.emp_id.trim()) params.set('emp_id', filters.emp_id.trim());
  return params;
}

export async function biometricRequest(path, options = {}) {
  const res = await fetch(api + path, {
    ...options,
    headers: { ...headers(), ...(options.body ? { 'Content-Type': 'application/json' } : {}) },
  });
  const data = await res.json().catch(() => null);
  if (!res.ok || !data?.success) {
    throw new Error(data?.message || 'The biometric service is unavailable. Please retry.');
  }
  return data;
}
