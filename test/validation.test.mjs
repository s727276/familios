import test from 'node:test';
import assert from 'node:assert/strict';
import { validateEnrollmentUrl, validateOrganization, isValidGuid } from '../js/validation.js';

test('nanomdm mode accepts only https URLs', () => {
  assert.deepEqual(validateEnrollmentUrl('  https://random.trycloudflare.com/enroll/enrollment.mobileconfig  ', 'nanomdm'), {
    ok: true,
    url: 'https://random.trycloudflare.com/enroll/enrollment.mobileconfig',
  });
  assert.deepEqual(validateEnrollmentUrl('https://mdm.example.com', 'nanomdm'), {
    ok: true,
    url: 'https://mdm.example.com/',
  });
  for (const bad of ['http://mdm.example.com/enroll', 'ftp://mdm.example.com', 'mdm.example.com', 'javascript:alert(1)']) {
    assert.equal(validateEnrollmentUrl(bad, 'nanomdm').ok, false, bad);
  }
  assert.match(validateEnrollmentUrl('http://mdm.example.com', 'nanomdm').error, /https/);
});

test('wifi mode accepts http and https LAN URLs', () => {
  assert.deepEqual(validateEnrollmentUrl('http://192.168.1.20:8787/enroll/enrollment.mobileconfig', 'wifi'), {
    ok: true,
    url: 'http://192.168.1.20:8787/enroll/enrollment.mobileconfig',
  });
  assert.equal(validateEnrollmentUrl('https://192.168.1.20:8787/enroll/enrollment.mobileconfig', 'wifi').ok, true);
  assert.equal(validateEnrollmentUrl('ftp://192.168.1.20/x', 'wifi').ok, false);
});

test('empty input, credentials, bad URLs and bad modes are rejected', () => {
  assert.match(validateEnrollmentUrl('', 'nanomdm').error, /tunnel address/);
  assert.match(validateEnrollmentUrl('   ', 'wifi').error, /enrollment URL/);
  assert.match(validateEnrollmentUrl('https://user:pass@mdm.example.com', 'nanomdm').error, /password/);
  assert.match(validateEnrollmentUrl('https://', 'nanomdm').error, /not a valid URL/);
  assert.match(validateEnrollmentUrl('https://mdm.example.com', 'bogus').error, /NanoMDM mode/);
  assert.equal(validateEnrollmentUrl('https://x.example', 'anywhere').ok, false);
});

test('organization checks: name required, email optional but must look like an email', () => {
  assert.deepEqual(validateOrganization({ organizationName: 'Andrew', organizationEmail: '' }), { ok: true, errors: {} });
  assert.deepEqual(validateOrganization({ organizationName: 'Andrew', organizationEmail: 'andrew@example.com' }), { ok: true, errors: {} });
  const missing = validateOrganization({ organizationName: '  ', organizationEmail: '' });
  assert.equal(missing.ok, false);
  assert.ok(missing.errors.organizationName);
  const badEmail = validateOrganization({ organizationName: 'Andrew', organizationEmail: 'nope' });
  assert.equal(badEmail.ok, false);
  assert.ok(badEmail.errors.organizationEmail);
});

test('GUID check', () => {
  assert.equal(isValidGuid('11111111-2222-4333-8444-555555555555'), true);
  assert.equal(isValidGuid('not-a-guid'), false);
  assert.equal(isValidGuid(''), false);
  assert.equal(isValidGuid(null), false);
});
