import test from 'node:test';
import assert from 'node:assert/strict';
import {
  DEFAULT_ORGANIZATION_NAME,
  buildCloudConfiguration,
  buildCloudConfigurationPlistString,
} from '../js/cloudconfig.js';
import { SKIP_SETUP_KEYS } from '../js/skipsetup.js';
import { parseXmlPlist } from '../js/plist.js';
import { buildAllFiles } from '../js/build.js';

const NANOMDM_URL = 'https://random.trycloudflare.com/enroll/enrollment.mobileconfig';
const NANOMDM_TUNNEL = 'https://random.trycloudflare.com';
const WIFI_URL = 'http://192.168.1.20:8787/enroll/enrollment.mobileconfig';
const TOPIC = 'com.apple.mgmt.External.e3b8ceac-1f18-2c8e-8a63-dd17d99435d9';

test('CloudConfigurationDetails has the requested keys and values', () => {
  const config = buildCloudConfiguration({
    mode: 'nanomdm',
    enrollmentUrl: NANOMDM_URL,
    organizationName: 'Andrew',
    organizationEmail: 'andrew@example.com',
    organizationPhone: '+1 555 0100',
    organizationAddress: '1 Example Street',
    organizationMagic: '11111111-2222-4333-8444-555555555555',
    skipSetup: ['Welcome', 'Android'],
  });
  assert.deepEqual(Object.keys(config), [
    'IsSupervised', 'AllowPairing', 'ConfigurationSource', 'IsMandatory', 'IsMultiUser',
    'IsMDMUnremovable', 'OrganizationName', 'OrganizationEmail', 'OrganizationPhone',
    'OrganizationAddress', 'OrganizationMagic', 'ConfigurationURL', 'SkipSetup',
  ]);
  assert.equal(config.IsSupervised, true);
  assert.equal(config.AllowPairing, true);
  assert.equal(config.ConfigurationSource, 2);
  assert.equal(config.IsMandatory, true);
  assert.equal(config.IsMultiUser, false);
  assert.equal(config.IsMDMUnremovable, true);
  assert.equal(config.OrganizationName, 'Andrew');
  assert.equal(config.OrganizationEmail, 'andrew@example.com');
  assert.equal(config.OrganizationPhone, '+1 555 0100');
  assert.equal(config.OrganizationAddress, '1 Example Street');
  assert.equal(config.OrganizationMagic, '11111111-2222-4333-8444-555555555555');
  assert.equal(config.ConfigurationURL, NANOMDM_URL);
  assert.deepEqual(config.SkipSetup, ['Android', 'Welcome']);
});

test('defaults: name, empty contact fields, all 30 panes, random GUID', () => {
  const config = buildCloudConfiguration({ mode: 'nanomdm', enrollmentUrl: NANOMDM_URL });
  assert.equal(config.OrganizationName, DEFAULT_ORGANIZATION_NAME);
  assert.equal(config.OrganizationEmail, '');
  assert.equal(config.OrganizationPhone, '');
  assert.equal(config.OrganizationAddress, '');
  assert.deepEqual(config.SkipSetup, [...SKIP_SETUP_KEYS]);
  assert.match(config.OrganizationMagic, /^[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}$/);
  const other = buildCloudConfiguration({ mode: 'nanomdm', enrollmentUrl: NANOMDM_URL });
  assert.notEqual(config.OrganizationMagic, other.OrganizationMagic);
});

test('no extra keys are added', () => {
  const config = buildCloudConfiguration({ mode: 'nanomdm', enrollmentUrl: NANOMDM_URL });
  for (const key of [
    'CloudConfigurationUIComplete', 'ConfigurationWasApplied', 'IsCloudConfigurationMandatory',
    'SupervisorHostCertificates', 'PostSetupProfileWasInstalled', 'IsCloudConfigurationApplied',
    'CloudConfigurationWasApplied',
  ]) {
    assert.equal(key in config, false, `${key} must not be present`);
  }
});

test('URL rules depend on the mode', () => {
  const nanomdm = buildCloudConfiguration({ mode: 'nanomdm', enrollmentUrl: NANOMDM_URL });
  assert.equal(nanomdm.ConfigurationURL, NANOMDM_URL);
  assert.throws(() => buildCloudConfiguration({ mode: 'nanomdm', enrollmentUrl: WIFI_URL }), /https/);
  assert.throws(() => buildCloudConfiguration({ mode: 'nanomdm', enrollmentUrl: '' }), /tunnel address/);

  const wifi = buildCloudConfiguration({ mode: 'wifi', enrollmentUrl: WIFI_URL });
  assert.equal(wifi.ConfigurationURL, WIFI_URL);
  assert.throws(() => buildCloudConfiguration({ mode: 'wifi', enrollmentUrl: 'ftp://192.168.1.20/x' }), /http/);
  assert.throws(() => buildCloudConfiguration({ mode: 'wifi', enrollmentUrl: 'not a url' }), /not a valid URL/);
});

test('bad organization fields, bad GUID and bad panes are rejected', () => {
  assert.throws(() => buildCloudConfiguration({ mode: 'nanomdm', enrollmentUrl: NANOMDM_URL, organizationName: '   ' }), /organization name/i);
  assert.throws(() => buildCloudConfiguration({ mode: 'nanomdm', enrollmentUrl: NANOMDM_URL, organizationEmail: 'nope' }), /email/i);
  assert.throws(() => buildCloudConfiguration({ mode: 'nanomdm', enrollmentUrl: NANOMDM_URL, organizationMagic: 'not-a-guid' }), /GUID/);
  assert.throws(() => buildCloudConfiguration({ mode: 'nanomdm', enrollmentUrl: NANOMDM_URL, skipSetup: ['Bogus'] }), /Unknown setup pane/);
});

test('the plist text parses back to the same dictionary', () => {
  const xml = buildCloudConfigurationPlistString({
    mode: 'wifi',
    enrollmentUrl: WIFI_URL,
    organizationName: 'Andrew',
    skipSetup: ['Welcome'],
  });
  assert.match(xml, /^<\?xml version="1\.0" encoding="UTF-8"\?>/);
  const parsed = parseXmlPlist(xml);
  assert.equal(parsed.IsSupervised, true);
  assert.equal(parsed.IsMDMUnremovable, true);
  assert.equal(parsed.ConfigurationSource, 2);
  assert.equal(parsed.ConfigurationURL, WIFI_URL);
  assert.deepEqual(parsed.SkipSetup, ['Welcome']);
});

test('buildAllFiles builds matching files for both modes', () => {
  const base = {
    enrollmentUrl: NANOMDM_URL,
    organizationName: 'Andrew',
    organizationEmail: '',
    organizationPhone: '',
    organizationAddress: '',
    skipSetup: ['Android', 'Welcome'],
    restrictions: ['blockSafari'],
  };
  const nanomdm = buildAllFiles({
    ...base,
    mode: 'nanomdm',
    tunnelUrl: NANOMDM_TUNNEL,
    topic: TOPIC,
    scepChallenge: 'abc123',
  });
  assert.equal(nanomdm.warnings.length, 0);
  assert.ok(nanomdm.restrictionsMobileconfig.includes('allowSafari'));
  assert.equal(parseXmlPlist(nanomdm.cloudConfigurationPlist).ConfigurationURL, NANOMDM_URL);
  assert.equal(parseXmlPlist(nanomdm.cloudConfigurationPlist).OrganizationMagic, nanomdm.cloudConfiguration.OrganizationMagic);
  const nanoProfile = parseXmlPlist(nanomdm.enrollmentMobileconfig);
  const nanoScep = nanoProfile.PayloadContent.find((p) => p.PayloadType === 'com.apple.security.scep');
  const nanoMdm = nanoProfile.PayloadContent.find((p) => p.PayloadType === 'com.apple.mdm');
  assert.equal(nanoScep.PayloadContent.URL, `${NANOMDM_TUNNEL}/scep`);
  assert.equal(nanoScep.PayloadContent.Challenge, 'abc123');
  assert.equal(nanoMdm.ServerURL, `${NANOMDM_TUNNEL}/mdm`);
  assert.equal(nanoMdm.Topic, TOPIC);
  assert.equal(nanoMdm.IdentityCertificateUUID, nanoScep.PayloadUUID);
  assert.equal(nanoMdm.SignMessage, true);
  assert.throws(
    () => buildAllFiles({ ...base, mode: 'nanomdm', tunnelUrl: NANOMDM_TUNNEL, topic: '', scepChallenge: 'abc123' }),
    /push topic/i,
  );

  const wifi = buildAllFiles({ ...base, mode: 'wifi', enrollmentUrl: WIFI_URL, restrictions: [] });
  assert.equal(wifi.restrictionsMobileconfig, null);
  assert.ok(wifi.enrollmentMobileconfig.includes('com.apple.mdm'));
  const profile = parseXmlPlist(wifi.enrollmentMobileconfig);
  assert.equal(profile.PayloadContent[0].ServerURL, 'http://192.168.1.20:8787/mdm/server');
  assert.equal(parseXmlPlist(wifi.cloudConfigurationPlist).ConfigurationURL, WIFI_URL);
});
