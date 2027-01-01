import test from 'node:test';
import assert from 'node:assert/strict';
import {
  buildEnrollmentProfile,
  buildNanoMdmEnrollmentProfile,
  buildRestrictionsProfile,
  serializeMobileconfig,
} from '../js/mobileconfig.js';
import { parseXmlPlist } from '../js/plist.js';

const UUID_RE = /^[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}$/;
const WIFI_URL = 'http://192.168.1.20:8787/enroll/enrollment.mobileconfig';
const TUNNEL = 'https://random-name.trycloudflare.com';
const TOPIC = 'com.apple.mgmt.External.e3b8ceac-1f18-2c8e-8a63-dd17d99435d9';

function uuidMaker() {
  let n = 0;
  return () => `00000000-0000-4000-8000-${String(++n).padStart(12, '0')}`;
}

test('Wi-Fi enrollment profile is a valid Configuration profile with a com.apple.mdm payload', () => {
  const profile = buildEnrollmentProfile({
    mode: 'wifi',
    enrollmentUrl: WIFI_URL,
    organizationName: 'Andrew',
    uuidFn: uuidMaker(),
  });
  assert.equal(profile.PayloadType, 'Configuration');
  assert.equal(profile.PayloadVersion, 1);
  assert.equal(profile.PayloadRemovalDisallowed, true);
  assert.equal(profile.PayloadOrganization, 'Andrew');
  assert.equal(profile.PayloadDisplayName, 'FamiliOS Enrollment (Andrew)');
  assert.match(profile.PayloadUUID, UUID_RE);
  assert.match(profile.PayloadIdentifier, /^com\.familios\.enrollment\.[0-9a-f-]+$/);

  assert.equal(profile.PayloadContent.length, 1);
  const mdm = profile.PayloadContent[0];
  assert.equal(mdm.PayloadType, 'com.apple.mdm');
  assert.equal(mdm.PayloadVersion, 1);
  assert.equal(mdm.PayloadIdentifier, `${profile.PayloadIdentifier}.mdm`);
  assert.match(mdm.PayloadUUID, UUID_RE);
  assert.equal(mdm.ServerURL, 'http://192.168.1.20:8787/mdm/server');
  assert.equal(mdm.CheckInURL, 'http://192.168.1.20:8787/mdm/checkin');
  assert.match(mdm.Topic, /^com\.apple\.mgmt\.External\.[0-9a-f-]+$/);
  assert.deepEqual(mdm.ServerCapabilities, ['com.apple.mdm.per-user-connections']);
  assert.equal(mdm.SignMessage, false);
  assert.equal(mdm.CheckOutWhenRemoved, true);
  assert.notEqual(mdm.PayloadUUID, profile.PayloadUUID);

  // https variant keeps the same server paths on its own origin.
  const httpsProfile = buildEnrollmentProfile({
    mode: 'wifi',
    enrollmentUrl: 'https://192.168.1.20:8787/enroll/enrollment.mobileconfig',
    uuidFn: uuidMaker(),
  });
  assert.equal(httpsProfile.PayloadContent[0].ServerURL, 'https://192.168.1.20:8787/mdm/server');
  assert.equal(httpsProfile.PayloadContent[0].CheckInURL, 'https://192.168.1.20:8787/mdm/checkin');
});

test('enrollment profile XML round-trips and has the plist header and DOCTYPE', () => {
  const profile = buildEnrollmentProfile({ mode: 'wifi', enrollmentUrl: WIFI_URL, uuidFn: uuidMaker() });
  const xml = serializeMobileconfig(profile);
  assert.match(xml, /^<\?xml version="1\.0" encoding="UTF-8"\?>\n<!DOCTYPE plist PUBLIC "-\/\/Apple\/\/DTD PLIST 1\.0\/\/EN" "http:\/\/www\.apple\.com\/DTDs\/PropertyList-1\.0\.dtd">/);
  assert.match(xml, /<key>PayloadType<\/key>\s*<string>com\.apple\.mdm<\/string>/);
  assert.deepEqual(parseXmlPlist(xml), profile);
});

test('Wi-Fi builder rejects other modes', () => {
  assert.throws(
    () => buildEnrollmentProfile({ mode: 'nanomdm', enrollmentUrl: WIFI_URL }),
    /NanoMDM/,
  );
});

test('NanoMDM enrollment profile has SCEP and MDM payloads that point at the tunnel', () => {
  const profile = buildNanoMdmEnrollmentProfile({
    tunnelUrl: `${TUNNEL}/`,
    topic: TOPIC,
    scepChallenge: 'abc123',
    organizationName: 'Andrew',
    uuidFn: uuidMaker(),
  });
  assert.equal(profile.PayloadType, 'Configuration');
  assert.equal(profile.PayloadVersion, 1);
  assert.equal(profile.PayloadRemovalDisallowed, true);
  assert.equal(profile.PayloadOrganization, 'Andrew');
  assert.equal(profile.PayloadDisplayName, 'FamiliOS Enrollment (Andrew)');
  assert.match(profile.PayloadUUID, UUID_RE);
  assert.match(profile.PayloadIdentifier, /^com\.familios\.enrollment\.[0-9a-f-]+$/);
  assert.equal(profile.PayloadContent.length, 2);

  const scep = profile.PayloadContent[0];
  assert.equal(scep.PayloadType, 'com.apple.security.scep');
  assert.equal(scep.PayloadIdentifier, `${profile.PayloadIdentifier}.scep`);
  assert.match(scep.PayloadUUID, UUID_RE);
  assert.equal(scep.PayloadContent['Key Type'], 'RSA');
  assert.equal(scep.PayloadContent.Challenge, 'abc123');
  assert.equal(scep.PayloadContent['Key Usage'], 5);
  assert.equal(scep.PayloadContent.Keysize, 2048);
  assert.equal(scep.PayloadContent.URL, `${TUNNEL}/scep`);

  const mdm = profile.PayloadContent[1];
  assert.equal(mdm.PayloadType, 'com.apple.mdm');
  assert.equal(mdm.PayloadIdentifier, `${profile.PayloadIdentifier}.mdm`);
  assert.match(mdm.PayloadUUID, UUID_RE);
  assert.equal(mdm.ServerURL, `${TUNNEL}/mdm`);
  assert.equal(mdm.Topic, TOPIC);
  assert.equal(mdm.IdentityCertificateUUID, scep.PayloadUUID);
  assert.equal(mdm.SignMessage, true);
  assert.equal(mdm.CheckOutWhenRemoved, true);
  assert.equal(mdm.AccessRights, 8191);
  assert.deepEqual(mdm.ServerCapabilities, ['com.apple.mdm.per-user-connections']);
  assert.equal('CheckInURL' in mdm, false);

  const xml = serializeMobileconfig(profile);
  assert.deepEqual(parseXmlPlist(xml), profile);
});

test('NanoMDM enrollment profile rejects bad tunnels, topics and challenges', () => {
  const good = { tunnelUrl: TUNNEL, topic: TOPIC, scepChallenge: 'abc123', uuidFn: uuidMaker() };
  assert.throws(() => buildNanoMdmEnrollmentProfile({ ...good, tunnelUrl: '' }), /https/);
  assert.throws(() => buildNanoMdmEnrollmentProfile({ ...good, tunnelUrl: 'http://x.example' }), /https/);
  assert.throws(() => buildNanoMdmEnrollmentProfile({ ...good, tunnelUrl: 'https://user:pass@x.example' }), /password/);
  assert.throws(() => buildNanoMdmEnrollmentProfile({ ...good, topic: '' }), /push topic/i);
  assert.throws(() => buildNanoMdmEnrollmentProfile({ ...good, topic: '' }), /local placeholder topic/i);
  assert.throws(() => buildNanoMdmEnrollmentProfile({ ...good, topic: 'com.example.bad' }), /push topic/i);
  const localTopic = 'com.apple.mgmt.External.7f0d1e3a-2b4c-4d5e-8f90-123456789abc';
  const local = buildNanoMdmEnrollmentProfile({ ...good, topic: localTopic, uuidFn: uuidMaker() });
  assert.equal(local.PayloadContent[1].Topic, localTopic);
  assert.throws(() => buildNanoMdmEnrollmentProfile({ ...good, scepChallenge: '' }), /SCEP challenge/);
  assert.throws(() => buildNanoMdmEnrollmentProfile({ ...good, scepChallenge: 'has space' }), /SCEP challenge/);
  const blankOrg = buildNanoMdmEnrollmentProfile({ ...good, organizationName: '   ' });
  assert.equal(blankOrg.PayloadOrganization, "Andrew's iPhone");
});

test('enrollment profile rejects bad URLs, blank organization and bad topics', () => {
  assert.throws(() => buildEnrollmentProfile({ mode: 'wifi', enrollmentUrl: '' }), /enrollment URL/);
  assert.throws(() => buildEnrollmentProfile({ mode: 'wifi', enrollmentUrl: 'ftp://x/y' }), /http/);
  assert.throws(() => buildEnrollmentProfile({ mode: 'wifi', enrollmentUrl: WIFI_URL, topic: 'bad topic!' }), /push topic/);
  const blankOrg = buildEnrollmentProfile({ mode: 'wifi', enrollmentUrl: WIFI_URL, organizationName: '   ', uuidFn: uuidMaker() });
  assert.equal(blankOrg.PayloadOrganization, "Andrew's iPhone");
  const customTopic = buildEnrollmentProfile({
    mode: 'wifi', enrollmentUrl: WIFI_URL, topic: 'com.apple.mgmt.External.abc-123', uuidFn: uuidMaker(),
  });
  assert.equal(customTopic.PayloadContent[0].Topic, 'com.apple.mgmt.External.abc-123');
});

test('restrictions profile contains each selected restriction once and rejects an empty list', () => {
  const profile = buildRestrictionsProfile({ restrictions: ['blockCamera'], uuidFn: uuidMaker() });
  assert.equal(profile.PayloadContent.length, 1);
  assert.equal(profile.PayloadContent[0].allowCamera, false);
  assert.throws(() => buildRestrictionsProfile({ restrictions: [] }), /at least one/);
});
