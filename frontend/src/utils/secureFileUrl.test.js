import test from 'node:test';
import assert from 'node:assert/strict';
import { toAuthContentUrl } from './secureFileUrl.js';

test('opening a signed upload keeps the expiry and signature', () => {
  const url = '/api/files/signed/tenants/1/profile/2_certificate.pdf?exp=123&sig=abc';
  assert.equal(toAuthContentUrl(url), url);
  assert.equal(toAuthContentUrl('https://example.org' + url + '#page=1'), url);
});

test('profile uploads use authenticated content URLs', () => {
  const url = '/api/files/content/tenants/1/profile/2_school%20certificate.pdf';
  assert.equal(toAuthContentUrl('tenants/1/profile/2_school certificate.pdf'), url);
  assert.equal(toAuthContentUrl('/static/uploads/tenants/1/profile/2_school certificate.pdf'), url);
  assert.equal(toAuthContentUrl(url), url);
});
