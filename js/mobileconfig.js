// Builds the configuration profiles (.mobileconfig, XML plist):
//  - enrollment profile for Wi-Fi mode (MDM payload pointing at the Mac helper)
//  - enrollment profile for NanoMDM mode (SCEP payload + MDM payload pointing at NanoMDM)
//  - restrictions profile for both modes

import { randomUuid } from './bytes.js';
import { buildXmlPlistString } from './plist.js';
import { validateEnrollmentUrl } from './validation.js';
import { validateTunnelUrl } from './nanomdm.js';
import { buildRestrictionPayloads, normalizeRestrictions } from './restrictions.js';
import { DEFAULT_ORGANIZATION_NAME } from './cloudconfig.js';

const UUID_RE = /^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}$/;
const TOPIC_RE = /^[A-Za-z0-9][A-Za-z0-9.-]*$/;
const NANOMDM_TOPIC_RE = /^com\.apple\.mgmt\.[A-Za-z0-9.-]+$/;

function makeUuid(uuidFn) {
  const fn = uuidFn ?? randomUuid;
  const value = fn();
  if (typeof value !== 'string' || !UUID_RE.test(value)) {
    throw new Error('Could not make a valid profile identifier (UUID).');
  }
  return value;
}

function orgName(organizationName) {
  const name = typeof organizationName === 'string' ? organizationName.trim() : '';
  return name || DEFAULT_ORGANIZATION_NAME;
}

/**
 * Build the MDM enrollment profile for Wi-Fi mode.
 *
 * The MDM ServerURL and CheckInURL point at the Mac helper that served this
 * profile. NanoMDM mode builds its own enrollment profile (SCEP + MDM
 * payload) with buildNanoMdmEnrollmentProfile, so it is rejected here.
 */
export function buildEnrollmentProfile({
  mode = 'wifi',
  enrollmentUrl,
  organizationName = DEFAULT_ORGANIZATION_NAME,
  topic,
  uuidFn,
} = {}) {
  if (mode !== 'wifi') {
    throw new Error(
      'NanoMDM mode uses the NanoMDM enrollment profile (SCEP and MDM payloads). ' +
      'Build it with buildNanoMdmEnrollmentProfile instead.'
    );
  }
  const urlCheck = validateEnrollmentUrl(enrollmentUrl, 'wifi');
  if (!urlCheck.ok) throw new Error(urlCheck.error);
  const enrollment = new URL(urlCheck.url);
  const base = enrollment.origin;
  const name = orgName(organizationName);

  let topicValue;
  if (topic === undefined || topic === null) {
    topicValue = `com.apple.mgmt.External.${makeUuid(uuidFn).toLowerCase()}`;
  } else {
    topicValue = String(topic).trim();
    if (!TOPIC_RE.test(topicValue) || topicValue.length > 200) {
      throw new Error('The push topic is not valid. Use letters, numbers, dots and hyphens only.');
    }
  }

  const topUuid = makeUuid(uuidFn);
  const mdmUuid = makeUuid(uuidFn);
  const topId = `com.familios.enrollment.${topUuid.toLowerCase()}`;

  const mdmPayload = {
    PayloadType: 'com.apple.mdm',
    PayloadVersion: 1,
    PayloadIdentifier: `${topId}.mdm`,
    PayloadUUID: mdmUuid,
    PayloadDisplayName: 'FamiliOS MDM',
    PayloadDescription:
      `FamiliOS MDM payload for ${name}. The Mac helper on your Wi-Fi network answers the check-in. ` +
      'There is no Apple push certificate in Wi-Fi mode.',
    ServerURL: `${base}/mdm/server`,
    CheckInURL: `${base}/mdm/checkin`,
    Topic: topicValue,
    ServerCapabilities: ['com.apple.mdm.per-user-connections'],
    SignMessage: false,
    CheckOutWhenRemoved: true,
  };

  return {
    PayloadContent: [mdmPayload],
    PayloadDescription:
      `FamiliOS enrollment profile for ${name}. The enrollment profile URL is served by the Mac helper ` +
      'on the local Wi-Fi network.',
    PayloadDisplayName: `FamiliOS Enrollment (${name})`,
    PayloadIdentifier: topId,
    PayloadOrganization: name,
    PayloadRemovalDisallowed: true,
    PayloadType: 'Configuration',
    PayloadUUID: topUuid,
    PayloadVersion: 1,
  };
}

/**
 * Build the MDM enrollment profile for NanoMDM mode.
 *
 * It contains two payloads:
 *  - com.apple.security.scep: gets the iPhone's enrollment certificate from
 *    the SCEP server that runs with NanoMDM, at https://<tunnel>/scep.
 *  - com.apple.mdm: points the iPhone at NanoMDM at https://<tunnel>/mdm,
 *    with the push topic from the Apple push certificate, or the local
 *    placeholder topic when there is no push certificate.
 * SignMessage is true so NanoMDM can read the device certificate from the
 * Mdm-Signature header.
 */
export function buildNanoMdmEnrollmentProfile({
  tunnelUrl,
  topic,
  scepChallenge,
  organizationName = DEFAULT_ORGANIZATION_NAME,
  uuidFn,
} = {}) {
  const urlCheck = validateTunnelUrl(tunnelUrl);
  if (!urlCheck.ok) throw new Error(urlCheck.error);
  const base = urlCheck.url;
  const name = orgName(organizationName);

  const topicValue = typeof topic === 'string' ? topic.trim() : '';
  if (!NANOMDM_TOPIC_RE.test(topicValue) || topicValue.length > 200) {
    throw new Error(
      'NanoMDM has no valid push topic yet. Start NanoMDM so it makes a local placeholder topic, or give NanoMDM the Apple push certificate first (Step 3, step 2).'
    );
  }
  const challenge = typeof scepChallenge === 'string' ? scepChallenge.trim() : '';
  if (!challenge || /\s/.test(challenge) || challenge.length > 200) {
    throw new Error('The SCEP challenge is missing or not valid. Select Start NanoMDM first, then select Build files again.');
  }

  const topUuid = makeUuid(uuidFn);
  const scepUuid = makeUuid(uuidFn);
  const mdmUuid = makeUuid(uuidFn);
  const topId = `com.familios.enrollment.${topUuid.toLowerCase()}`;

  const scepPayload = {
    PayloadType: 'com.apple.security.scep',
    PayloadVersion: 1,
    PayloadIdentifier: `${topId}.scep`,
    PayloadUUID: scepUuid,
    PayloadDisplayName: `FamiliOS SCEP (${name})`,
    PayloadDescription:
      `Gets the enrollment certificate from the SCEP server that runs with NanoMDM for ${name}.`,
    PayloadContent: {
      'Key Type': 'RSA',
      Challenge: challenge,
      'Key Usage': 5,
      Keysize: 2048,
      URL: `${base}/scep`,
    },
  };

  const mdmPayload = {
    PayloadType: 'com.apple.mdm',
    PayloadVersion: 1,
    PayloadIdentifier: `${topId}.mdm`,
    PayloadUUID: mdmUuid,
    PayloadDisplayName: 'NanoMDM',
    PayloadDescription:
      `NanoMDM enrollment for ${name}. The Mac helper on this Mac runs NanoMDM behind the https tunnel.`,
    AccessRights: 8191,
    CheckOutWhenRemoved: true,
    IdentityCertificateUUID: scepUuid,
    ServerURL: `${base}/mdm`,
    Topic: topicValue,
    ServerCapabilities: ['com.apple.mdm.per-user-connections'],
    SignMessage: true,
  };

  return {
    PayloadContent: [scepPayload, mdmPayload],
    PayloadDescription:
      `FamiliOS NanoMDM enrollment profile for ${name}. It points to NanoMDM through the https tunnel.`,
    PayloadDisplayName: `FamiliOS Enrollment (${name})`,
    PayloadIdentifier: topId,
    PayloadOrganization: name,
    PayloadRemovalDisallowed: true,
    PayloadType: 'Configuration',
    PayloadUUID: topUuid,
    PayloadVersion: 1,
  };
}

/**
 * Build the restrictions profile from the selected restriction ids.
 * Throws when nothing is selected (callers should only build it when needed).
 */
export function buildRestrictionsProfile({ restrictions = [], organizationName = DEFAULT_ORGANIZATION_NAME, uuidFn } = {}) {
  const ids = normalizeRestrictions(restrictions);
  if (ids.length === 0) {
    throw new Error('Choose at least one restriction before building the restrictions profile.');
  }
  const name = orgName(organizationName);
  const payloads = buildRestrictionPayloads(ids, { uuidFn: () => makeUuid(uuidFn), organizationName: name });
  const topUuid = makeUuid(uuidFn);
  const topId = `com.familios.restrictions.${topUuid.toLowerCase()}`;
  const prefix = `${topId}.`;
  for (const payload of payloads) payload.PayloadIdentifier = `${prefix}${payload.PayloadType.split('.').pop()}`;

  return {
    PayloadContent: payloads,
    PayloadDescription: `FamiliOS restrictions profile for ${name}.`,
    PayloadDisplayName: `FamiliOS Restrictions (${name})`,
    PayloadIdentifier: topId,
    PayloadOrganization: name,
    PayloadRemovalDisallowed: true,
    PayloadType: 'Configuration',
    PayloadUUID: topUuid,
    PayloadVersion: 1,
  };
}

/** Turn a profile dictionary into the XML text of a .mobileconfig file. */
export function serializeMobileconfig(profile) {
  return buildXmlPlistString(profile);
}
