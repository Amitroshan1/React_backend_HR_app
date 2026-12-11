import { getAccessToken } from '../../utils/authSession';

export const CURRENCIES = ['INR', 'USD', 'UGX'];
export const PLAN_NAMES = { basic: 'Basic', essential: 'Essential', enterprise: 'Enterprise' };

export function currencyForCountry(country) {
  return { india: 'INR', in: 'INR', uganda: 'UGX', ug: 'UGX' }[country.trim().toLowerCase()] || 'USD';
}

export function monthlyPrice(amount, currency) {
  if (amount == null || amount === '') return 'Custom quote';
  const formatted = new Intl.NumberFormat(undefined, {
    style: 'currency',
    currency,
    currencyDisplay: 'code',
  }).format(Number(amount));
  return formatted + ' / month';
}

export function subscriptionDate(value) {
  return value ? new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })
    .format(new Date(value)) : '';
}

export function subscriptionStatus(customer) {
  const state = customer.subscription?.state;
  if (customer.status === 'provisioning' && state === 'setup_overdue') return ['setup_overdue', 'Setup overdue'];
  if (customer.status === 'active') {
    if (state === 'trial_expired') return ['trial_expired', 'Trial expired'];
    if (state === 'trial') return ['trial', 'Trial'];
    if (state === 'paid') return ['active', 'Paid'];
  }
  return [customer.status, customer.status_label || customer.status];
}

export function acceptsWorkspaceChanges(customer) {
  return customer.status === 'active' && customer.subscription?.state !== 'trial_expired';
}

export async function requestCatalog(options = {}) {
  const token = getAccessToken();
  const response = await fetch('/api/admin/subscription-catalog', {
    ...options,
    headers: { 'Content-Type': 'application/json', ...(token && { Authorization: 'Bearer ' + token }) },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || !data.success) throw new Error(data.message || 'Could not load subscription settings.');
  return data.catalog;
}
