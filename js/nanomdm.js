// NanoMDM mode: the steps Andrew does in plain text, the Apple Push
// Certificates Portal link, and checks for the tunnel address and push topic.
// FamiliOS never creates accounts and never stores an Apple ID or a password.

export const APNS_PORTAL_URL = 'https://identity.apple.com/pushcert/';
export const NANOMDM_PROJECT_URL = 'https://github.com/micromdm/nanomdm';
export const CLOUDFLARE_TUNNEL_DOCS_URL = 'https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/do-more-with-tunnels/trycloudflare/';
export const TAILSCALE_SERVE_DOCS_URL = 'https://tailscale.com/kb/1242/tailscale-serve';
export const PROXY_PORT = 19100;
export const DASHBOARD_PORT = 8787;

/** Plain note shown in NanoMDM mode when there is no Apple push certificate. */
export const NO_PUSH_TOPIC_NOTE =
  'There is no Apple push certificate. The phone still enrolls and checks in with NanoMDM by itself every few hours. ' +
  'It runs waiting commands and profiles at that check-in. Instant push is off. ' +
  'Locking the phone in seconds and other actions that need instant push do not work.';

/** The steps in NanoMDM mode, in order. Plain words, one idea per step. */
export const NANOMDM_STEPS = Object.freeze([
  'Run NanoMDM on this Mac. Select Install NanoMDM programs, then select Start NanoMDM. The Mac helper downloads two free, open-source programs from GitHub: NanoMDM (the MDM server) and the SCEP server from the same project (it gives your iPhone its enrollment certificate). Keep NanoMDM started while you use this page.',
  'Make the Apple push certificate, or skip this step. Without a push certificate, NanoMDM makes a local placeholder push topic and saves it in its state. The phone still enrolls and checks in with NanoMDM by itself every few hours and runs waiting commands and profiles at that check-in. Instant push (lock in seconds, and so on) is off. To get a push certificate later: select Make a new key and certificate request (CSR). The helper uses openssl to make a private key and a CSR file. Open identity.apple.com/pushcert in your browser and sign in with your free Apple ID. No paid Apple Developer account is needed. Choose Create a Certificate, upload the CSR file, then download the certificate file. Give the certificate file and the private key file to NanoMDM on this page: pick the files or type their paths. You can also make the CSR and key yourself with openssl or MicroMDM\'s mdmcert tools, then give those files here.',
  'Give this Mac a real https address with a free tunnel. iOS only trusts https for the enrollment profile, so the iPhone cannot use a plain local address. Use Cloudflare Tunnel or Tailscale HTTPS, then type the tunnel address on this page. The tunnel forwards to the helper\'s local tunnel port.',
  'Connect the iPhone to this Mac by USB once to supervise it. This is one USB step; no separate tool is needed. In Step 7, turn off Find My and make a full backup, check the box, then select Supervise iPhone by USB. The Mac helper checks the iPhone, pairs it if needed, makes the small backup with the CloudConfigurationDetails.plist from the current Step 6 build, restores it without system files, then sends SetCloudConfiguration with IsSupervised true and ConfigurationURL pointing to the NanoMDM enrollment profile, and reads GetCloudConfiguration back. If idevicebackup2 prints a restore error but the iPhone is now in the setup screens, the helper continues with SetCloudConfiguration. If the iPhone is already on the setup screen, select Send supervision setting only (phone is in setup): it skips the backup and the restore and only sends SetCloudConfiguration. After that the iPhone enrolls and shows up in the phone list.',
  'Manage the enrolled iPhone from the phone list. You can ask the iPhone for its information, list its profiles and install the restrictions profile. The Mac must be on and online: NanoMDM runs on this Mac, and the iPhone must reach the tunnel address to get commands and profiles. Tell the iPhone to check in, or wait for it to connect.',
  'Manage from your other phone. On the Mac, set a PIN in Settings on the Mac. Start a second free https tunnel that points to port 8787: run cloudflared tunnel --url http://127.0.0.1:8787, or run tailscale serve --bg http://127.0.0.1:8787 (or tailscale funnel --bg http://127.0.0.1:8787 for the internet). Do not use the NanoMDM tunnel on port 19100 for this. Open the tunnel https address in Safari on your manager phone and enter the PIN. The phone shows the phone list, phone info, the profile list, Install restrictions profile and the enroll steps. The Mac must stay on and online. The managed iPhone only needs internet.',
]);

/** Check the tunnel address: https only, no user name or password. Returns the origin. */
export function validateTunnelUrl(input) {
  if (typeof input !== 'string' || input.trim() === '') {
    return { ok: false, error: 'Enter the tunnel address first. It starts with https://.' };
  }
  let parsed;
  try {
    parsed = new URL(input.trim());
  } catch {
    return { ok: false, error: 'The tunnel address is not a valid URL.' };
  }
  if (parsed.protocol !== 'https:') {
    return { ok: false, error: 'The tunnel address must start with https://' };
  }
  if (!parsed.hostname) {
    return { ok: false, error: 'The tunnel address has no host name.' };
  }
  if (parsed.username || parsed.password) {
    return { ok: false, error: 'Do not put a user name or password in the tunnel address.' };
  }
  return { ok: true, url: parsed.origin };
}

/** Check the push topic from the Apple push certificate, for example com.apple.mgmt.External.<uuid>. */
export function validatePushTopic(input) {
  const text = typeof input === 'string' ? input.trim() : '';
  if (!text) return { ok: false, error: 'NanoMDM has no push topic yet. Start NanoMDM so it makes a local placeholder topic, or give NanoMDM the Apple push certificate first.' };
  if (!/^com\.apple\.mgmt\.[A-Za-z0-9.-]+$/.test(text) || text.length > 200) {
    return { ok: false, error: 'The push topic is not valid. Give NanoMDM the Apple push certificate again.' };
  }
  return { ok: true, topic: text };
}

/** The enrollment profile URL that becomes ConfigurationURL in NanoMDM mode. */
export function enrollmentUrlFromTunnel(tunnelUrl) {
  const check = validateTunnelUrl(tunnelUrl);
  if (!check.ok) throw new Error(check.error);
  return `${check.url}/enroll/enrollment.mobileconfig`;
}

/** The SCEP server URL inside the enrollment profile. */
export function scepUrlFromTunnel(tunnelUrl) {
  const check = validateTunnelUrl(tunnelUrl);
  if (!check.ok) throw new Error(check.error);
  return `${check.url}/scep`;
}
