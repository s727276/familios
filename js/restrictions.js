// Basic parental-control restrictions. Each choice turns into Apple
// configuration profile payload keys. No iOS 26-only keys are used.

import { randomUuid } from './bytes.js';
import { DEFAULT_ORGANIZATION_NAME } from './cloudconfig.js';

export const RESTRICTIONS = Object.freeze([
  {
    id: 'blockSafari',
    label: 'Block Safari',
    hint: 'Removes Safari and stops web browsing in Safari.',
    type: 'applicationaccess',
    key: 'allowSafari',
  },
  {
    id: 'blockCamera',
    label: 'Block the camera',
    hint: 'Disables the camera and removes the Camera icon.',
    type: 'applicationaccess',
    key: 'allowCamera',
  },
  {
    id: 'blockFaceTime',
    label: 'Block FaceTime',
    hint: 'Hides FaceTime and stops video calls.',
    type: 'applicationaccess',
    key: 'allowVideoConferencing',
  },
  {
    id: 'blockAppInstall',
    label: 'Block installing and updating apps',
    hint: 'Disables the App Store and stops new apps from being installed.',
    type: 'applicationaccess',
    key: 'allowAppInstallation',
  },
  {
    id: 'blockAppRemoval',
    label: 'Block deleting apps',
    hint: 'Stops apps from being removed from the iPhone.',
    type: 'applicationaccess',
    key: 'allowAppRemoval',
  },
  {
    id: 'blockInAppPurchases',
    label: 'Block in-app purchases',
    hint: 'Stops purchases inside apps. Some newer iOS versions may ignore this key.',
    type: 'applicationaccess',
    key: 'allowInAppPurchases',
  },
  {
    id: 'blockSiri',
    label: 'Block Siri',
    hint: 'Turns Siri off.',
    type: 'applicationaccess',
    key: 'allowAssistant',
  },
  {
    id: 'blockErase',
    label: 'Block Erase All Content and Settings',
    hint: 'Stops the phone from being erased from Settings.',
    type: 'applicationaccess',
    key: 'allowEraseContentAndSettings',
  },
  {
    id: 'limitAdultContent',
    label: 'Limit adult websites',
    hint: 'Turns on the built-in automatic adult website filter in Safari and apps.',
    type: 'webcontent',
  },
]);

export const RESTRICTION_IDS = Object.freeze(RESTRICTIONS.map((r) => r.id));

/** Check selected ids and return them in the canonical order. */
export function normalizeRestrictions(selected = []) {
  if (!Array.isArray(selected)) {
    throw new Error('Restrictions must be a list of restriction names.');
  }
  const seen = new Set();
  for (const id of selected) {
    if (typeof id !== 'string' || !RESTRICTION_IDS.includes(id)) {
      throw new Error(`Unknown restriction: ${JSON.stringify(id)}.`);
    }
    if (seen.has(id)) throw new Error(`Restriction listed twice: ${id}.`);
    seen.add(id);
  }
  return RESTRICTION_IDS.filter((id) => seen.has(id));
}

/**
 * Build the payload dictionaries for the selected restrictions.
 * Returns an empty array when nothing is selected.
 */
export function buildRestrictionPayloads(selected = [], { uuidFn = randomUuid, organizationName = DEFAULT_ORGANIZATION_NAME } = {}) {
  const ids = normalizeRestrictions(selected);
  const name = (typeof organizationName === 'string' && organizationName.trim()) || DEFAULT_ORGANIZATION_NAME;
  const payloads = [];

  const appRestrictions = RESTRICTIONS.filter((r) => r.type === 'applicationaccess' && ids.includes(r.id));
  if (appRestrictions.length > 0) {
    const values = {};
    for (const restriction of appRestrictions) values[restriction.key] = false;
    payloads.push({
      PayloadType: 'com.apple.applicationaccess',
      PayloadVersion: 1,
      PayloadIdentifier: `com.familios.restrictions.applicationaccess.${uuidFn()}`,
      PayloadUUID: uuidFn(),
      PayloadDisplayName: 'FamiliOS Restrictions',
      PayloadDescription: `Basic restrictions for ${name}, set with FamiliOS.`,
      PayloadOrganization: name,
      ...values,
    });
  }

  if (ids.includes('limitAdultContent')) {
    // Current Apple schema: FilterType BuiltIn with automatic filtering on.
    payloads.push({
      PayloadType: 'com.apple.webcontent-filter',
      PayloadVersion: 1,
      PayloadIdentifier: `com.familios.restrictions.webcontent.${uuidFn()}`,
      PayloadUUID: uuidFn(),
      PayloadDisplayName: 'FamiliOS Adult Website Filter',
      PayloadDescription: `Limits adult websites for ${name}, set with FamiliOS.`,
      PayloadOrganization: name,
      FilterType: 'BuiltIn',
      AutoFilterEnabled: true,
      FilterBrowsers: true,
      FilterSockets: true,
    });
  }

  return payloads;
}
