// Builds CloudConfigurationDetails for the supervised iPhone.
// Keys are the ones Andrew already uses, plus OrganizationMagic and the
// enrollment profile URL as ConfigurationURL.

import { randomUuid } from './bytes.js';
import { buildXmlPlistString } from './plist.js';
import { isValidGuid, validateEnrollmentUrl, validateOrganization } from './validation.js';
import { normalizeSkipSetup, SKIP_SETUP_KEYS } from './skipsetup.js';

export const DEFAULT_ORGANIZATION_NAME = "Andrew's iPhone";

/**
 * Build the CloudConfigurationDetails dictionary.
 *
 * @param {object} options
 * @param {string} options.enrollmentUrl  link to the enrollment profile (.mobileconfig)
 * @param {'wifi'|'nanomdm'} [options.mode]
 * @param {string} [options.organizationName]
 * @param {string} [options.organizationEmail]
 * @param {string} [options.organizationPhone]
 * @param {string} [options.organizationAddress]
 * @param {string} [options.organizationMagic] GUID; random when omitted
 * @param {string[]} [options.skipSetup] pane keys to skip; defaults to all
 */
export function buildCloudConfiguration({
  enrollmentUrl,
  mode = 'nanomdm',
  organizationName = DEFAULT_ORGANIZATION_NAME,
  organizationEmail = '',
  organizationPhone = '',
  organizationAddress = '',
  organizationMagic,
  skipSetup,
} = {}) {
  const urlCheck = validateEnrollmentUrl(enrollmentUrl, mode);
  if (!urlCheck.ok) throw new Error(urlCheck.error);

  const orgCheck = validateOrganization({ organizationName, organizationEmail });
  if (!orgCheck.ok) throw new Error(Object.values(orgCheck.errors)[0]);

  const name = organizationName.trim();
  const email = typeof organizationEmail === 'string' ? organizationEmail.trim() : '';
  const phone = typeof organizationPhone === 'string' ? organizationPhone.trim() : '';
  const address = typeof organizationAddress === 'string' ? organizationAddress.trim() : '';

  let magic;
  if (typeof organizationMagic === 'string' && organizationMagic.trim() !== '') {
    if (!isValidGuid(organizationMagic)) {
      throw new Error('Organization magic is not a valid GUID. Leave it empty to make a new one.');
    }
    magic = organizationMagic.trim();
  } else {
    magic = randomUuid();
  }

  const selectedPanes = skipSetup === undefined
    ? [...SKIP_SETUP_KEYS]
    : normalizeSkipSetup(skipSetup);

  return {
    IsSupervised: true,
    AllowPairing: true,
    ConfigurationSource: 2,
    IsMandatory: true,
    IsMultiUser: false,
    IsMDMUnremovable: true,
    OrganizationName: name,
    OrganizationEmail: email,
    OrganizationPhone: phone,
    OrganizationAddress: address,
    OrganizationMagic: magic,
    ConfigurationURL: urlCheck.url,
    SkipSetup: selectedPanes,
  };
}

/** XML plist bytes for CloudConfigurationDetails.plist. */
export function buildCloudConfigurationPlist(options) {
  return new TextEncoder().encode(buildCloudConfigurationPlistString(options));
}

/** XML plist text for CloudConfigurationDetails.plist. */
export function buildCloudConfigurationPlistString(options) {
  return buildXmlPlistString(buildCloudConfiguration(options));
}
