// One place that turns the dashboard form into the output files.

import { buildCloudConfiguration } from './cloudconfig.js';
import { buildXmlPlistString } from './plist.js';
import {
  buildEnrollmentProfile,
  buildNanoMdmEnrollmentProfile,
  buildRestrictionsProfile,
  serializeMobileconfig,
} from './mobileconfig.js';
import { normalizeRestrictions } from './restrictions.js';

/**
 * Build CloudConfigurationDetails and, when possible, the profiles.
 *
 * @param {object} input
 * @param {'wifi'|'nanomdm'} input.mode
 * @param {string} input.enrollmentUrl
 * @param {string} input.organizationName
 * @param {string} [input.organizationEmail]
 * @param {string} [input.organizationPhone]
 * @param {string} [input.organizationAddress]
 * @param {string} [input.organizationMagic]
 * @param {string[]} input.skipSetup
 * @param {string[]} [input.restrictions]
 * @param {string} [input.tunnelUrl]        NanoMDM mode: https tunnel address
 * @param {string} [input.topic]            NanoMDM mode: push topic from the push certificate, or the local placeholder topic without one
 * @param {string} [input.scepChallenge]    NanoMDM mode: SCEP challenge from the helper
 * @returns {{cloudConfigurationPlist: string, enrollmentMobileconfig: string|null, restrictionsMobileconfig: string|null, cloudConfiguration: object, restrictionIds: string[], warnings: string[]}}
 */
export function buildAllFiles(input) {
  const warnings = [];
  const restrictions = normalizeRestrictions(input.restrictions ?? []);
  const cloudConfiguration = buildCloudConfiguration({
    enrollmentUrl: input.enrollmentUrl,
    mode: input.mode,
    organizationName: input.organizationName,
    organizationEmail: input.organizationEmail ?? '',
    organizationPhone: input.organizationPhone ?? '',
    organizationAddress: input.organizationAddress ?? '',
    organizationMagic: input.organizationMagic,
    skipSetup: input.skipSetup,
  });
  const cloudConfigurationPlist = buildXmlPlistString(cloudConfiguration);

  let enrollmentMobileconfig = null;
  if (input.mode === 'wifi') {
    enrollmentMobileconfig = serializeMobileconfig(buildEnrollmentProfile({
      mode: 'wifi',
      enrollmentUrl: input.enrollmentUrl,
      organizationName: input.organizationName,
    }));
  } else if (input.mode === 'nanomdm') {
    const tunnelUrl = input.tunnelUrl || new URL(input.enrollmentUrl).origin;
    enrollmentMobileconfig = serializeMobileconfig(buildNanoMdmEnrollmentProfile({
      tunnelUrl,
      topic: input.topic,
      scepChallenge: input.scepChallenge,
      organizationName: input.organizationName,
    }));
  }

  let restrictionsMobileconfig = null;
  if (restrictions.length > 0) {
    restrictionsMobileconfig = serializeMobileconfig(buildRestrictionsProfile({
      restrictions,
      organizationName: input.organizationName,
    }));
  }

  return {
    cloudConfiguration,
    cloudConfigurationPlist,
    enrollmentMobileconfig,
    restrictionsMobileconfig,
    restrictionIds: restrictions,
    warnings,
  };
}

/** Suggested file names for downloads and for the helper. */
export const FILE_NAMES = Object.freeze({
  cloudConfiguration: 'CloudConfigurationDetails.plist',
  enrollment: 'familios-enrollment.mobileconfig',
  restrictions: 'familios-restrictions.mobileconfig',
});
