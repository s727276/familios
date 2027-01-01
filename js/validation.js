// Input checks for the enrollment URL and organization details.

export const MODES = Object.freeze(['wifi', 'nanomdm']);

/**
 * Validate the enrollment profile URL that becomes ConfigurationURL.
 * In "nanomdm" mode the URL goes through the https tunnel and must be https.
 * In "wifi" mode the URL is served by the Mac helper on the local network,
 * so http is allowed there (Apple normally wants https; see README).
 *
 * @param {string} input
 * @param {'wifi'|'nanomdm'} mode
 * @returns {{ok: true, url: string} | {ok: false, error: string}}
 */
export function validateEnrollmentUrl(input, mode = 'nanomdm') {
  if (!MODES.includes(mode)) {
    return { ok: false, error: 'Choose Wi-Fi mode or NanoMDM mode first.' };
  }
  if (typeof input !== 'string' || input.trim() === '') {
    return {
      ok: false,
      error: mode === 'wifi'
        ? 'Enter the enrollment URL. Start the Mac helper to fill it in for you.'
        : 'Enter the tunnel address first. The enrollment URL is made from it.',
    };
  }
  let parsed;
  try {
    parsed = new URL(input.trim());
  } catch {
    return { ok: false, error: 'The enrollment URL is not a valid URL.' };
  }
  if (mode === 'nanomdm' && parsed.protocol !== 'https:') {
    return { ok: false, error: 'The enrollment URL for NanoMDM mode must start with https://' };
  }
  if (mode === 'wifi' && parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    return { ok: false, error: 'The enrollment URL must start with http:// or https://' };
  }
  if (!parsed.hostname) {
    return { ok: false, error: 'The enrollment URL has no host name.' };
  }
  if (parsed.username || parsed.password) {
    return { ok: false, error: 'Do not put a user name or password in the enrollment URL.' };
  }
  return { ok: true, url: parsed.href };
}

/** Organization name is required. Email, phone and address are optional. */
export function validateOrganization({ organizationName, organizationEmail = '' } = {}) {
  const errors = {};
  const name = typeof organizationName === 'string' ? organizationName.trim() : '';
  if (!name) errors.organizationName = 'Enter an organization name. It is the name shown on the iPhone.';
  const email = typeof organizationEmail === 'string' ? organizationEmail.trim() : '';
  if (email !== '' && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
    errors.organizationEmail = 'The organization email address is not valid. Leave it empty if you do not want an email shown.';
  }
  return { ok: Object.keys(errors).length === 0, errors };
}

/** Check a GUID used as OrganizationMagic. */
export function isValidGuid(value) {
  return typeof value === 'string' &&
    /^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}$/.test(value.trim());
}
