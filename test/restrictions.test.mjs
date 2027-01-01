import test from 'node:test';
import assert from 'node:assert/strict';
import {
  RESTRICTIONS,
  RESTRICTION_IDS,
  normalizeRestrictions,
  buildRestrictionPayloads,
} from '../js/restrictions.js';
import { buildRestrictionsProfile, serializeMobileconfig } from '../js/mobileconfig.js';
import { parseXmlPlist } from '../js/plist.js';

const UUID = /^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}$/;

function uuidMaker() {
  let n = 0;
  return () => `00000000-0000-4000-8000-${String(++n).padStart(12, '0')}`;
}

test('restriction choices have unique ids and plain labels', () => {
  assert.equal(new Set(RESTRICTION_IDS).size, RESTRICTION_IDS.length);
  assert.ok(RESTRICTIONS.length >= 8);
  for (const r of RESTRICTIONS) {
    assert.ok(r.label.length > 3, `${r.id} needs a label`);
    assert.ok(r.hint.length > 10, `${r.id} needs a hint`);
    if (r.type === 'applicationaccess') assert.match(r.key, /^allow[A-Z]/);
  }
});

test('no restriction selected gives no payloads', () => {
  assert.deepEqual(buildRestrictionPayloads([]), []);
  assert.deepEqual(buildRestrictionPayloads(), []);
});

test('application restrictions become allow... false keys in one payload', () => {
  const payloads = buildRestrictionPayloads(['blockCamera', 'blockSafari'], { uuidFn: uuidMaker() });
  assert.equal(payloads.length, 1);
  const p = payloads[0];
  assert.equal(p.PayloadType, 'com.apple.applicationaccess');
  assert.equal(p.allowSafari, false);
  assert.equal(p.allowCamera, false);
  assert.equal('allowAppRemoval' in p, false);
  assert.equal(p.PayloadVersion, 1);
  assert.match(p.PayloadUUID, UUID);
  assert.match(p.PayloadIdentifier, /^com\.familios\.restrictions\.applicationaccess\.[0-9A-Fa-f-]+$/);
  assert.equal(p.PayloadOrganization, "Andrew's iPhone");
});

test('each application restriction maps to its Apple key set to false', () => {
  const expected = {
    blockSafari: 'allowSafari',
    blockCamera: 'allowCamera',
    blockFaceTime: 'allowVideoConferencing',
    blockAppInstall: 'allowAppInstallation',
    blockAppRemoval: 'allowAppRemoval',
    blockInAppPurchases: 'allowInAppPurchases',
    blockSiri: 'allowAssistant',
    blockErase: 'allowEraseContentAndSettings',
  };
  for (const [id, key] of Object.entries(expected)) {
    const [payload] = buildRestrictionPayloads([id], { uuidFn: uuidMaker() });
    assert.equal(payload[key], false, `${id} -> ${key}`);
  }
});

test('adult website filter uses the current BuiltIn AutoFilter payload', () => {
  const payloads = buildRestrictionPayloads(['limitAdultContent'], { uuidFn: uuidMaker() });
  assert.equal(payloads.length, 1);
  const p = payloads[0];
  assert.equal(p.PayloadType, 'com.apple.webcontent-filter');
  assert.equal(p.FilterType, 'BuiltIn');
  assert.equal(p.AutoFilterEnabled, true);
  assert.equal(p.FilterBrowsers, true);
  assert.equal(p.FilterSockets, true);
  assert.equal('FilterType' in p && p.FilterType === 'AutoFilter', false);
});

test('all restrictions produce two payloads', () => {
  const payloads = buildRestrictionPayloads([...RESTRICTION_IDS], { uuidFn: uuidMaker() });
  assert.deepEqual(payloads.map((p) => p.PayloadType), ['com.apple.applicationaccess', 'com.apple.webcontent-filter']);
});

test('normalizeRestrictions rejects unknown, duplicate and non-list input', () => {
  assert.throws(() => normalizeRestrictions(['nope']), /Unknown restriction/);
  assert.throws(() => normalizeRestrictions(['blockSafari', 'blockSafari']), /twice/);
  assert.throws(() => normalizeRestrictions('blockSafari'), /list/);
  assert.deepEqual(normalizeRestrictions(['blockSiri', 'blockSafari']), ['blockSafari', 'blockSiri']);
});

test('restrictions profile is a valid Configuration profile and round-trips', () => {
  const profile = buildRestrictionsProfile({
    restrictions: ['blockSafari', 'limitAdultContent'],
    organizationName: 'Andrew',
    uuidFn: uuidMaker(),
  });
  assert.equal(profile.PayloadType, 'Configuration');
  assert.equal(profile.PayloadVersion, 1);
  assert.equal(profile.PayloadRemovalDisallowed, true);
  assert.equal(profile.PayloadOrganization, 'Andrew');
  assert.match(profile.PayloadUUID, UUID);
  assert.match(profile.PayloadIdentifier, /^com\.familios\.restrictions\.[0-9a-f-]+$/);
  assert.equal(profile.PayloadContent.length, 2);
  for (const payload of profile.PayloadContent) {
    assert.ok(payload.PayloadIdentifier.startsWith(`${profile.PayloadIdentifier}.`), 'child identifier must use the profile prefix');
    assert.match(payload.PayloadUUID, UUID);
  }
  const xml = serializeMobileconfig(profile);
  assert.match(xml, /^<\?xml version="1\.0" encoding="UTF-8"\?>/);
  assert.match(xml, /<!DOCTYPE plist/);
  assert.deepEqual(parseXmlPlist(xml), profile);
});

test('building the restrictions profile with nothing selected is refused', () => {
  assert.throws(() => buildRestrictionsProfile({ restrictions: [] }), /at least one restriction/);
  assert.throws(() => buildRestrictionsProfile({}), /at least one restriction/);
});
