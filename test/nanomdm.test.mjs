import test from 'node:test';
import assert from 'node:assert/strict';
import {
  APNS_PORTAL_URL,
  NANOMDM_STEPS,
  NO_PUSH_TOPIC_NOTE,
  validateTunnelUrl,
  validatePushTopic,
  enrollmentUrlFromTunnel,
  scepUrlFromTunnel,
} from '../js/nanomdm.js';

test('steps name the Apple push certificate portal, the free account rule, the https tunnel and the USB supervision step', () => {
  assert.equal(APNS_PORTAL_URL, 'https://identity.apple.com/pushcert/');
  assert.ok(NANOMDM_STEPS.length >= 4);
  const all = NANOMDM_STEPS.join(' ');
  assert.match(all, /identity\.apple\.com\/pushcert/);
  assert.match(all, /free Apple ID/);
  assert.match(all, /No paid Apple Developer account is needed/);
  assert.match(all, /https address/i);
  assert.match(all, /free tunnel/i);
  assert.match(all, /Supervise iPhone by USB/i);
  assert.match(all, /one USB step; no separate tool is needed/i);
  assert.match(all, /small backup with the CloudConfigurationDetails\.plist from the current Step 6 build/i);
  assert.match(all, /restores it without system files/i);
  assert.match(all, /SetCloudConfiguration with IsSupervised true and ConfigurationURL/i);
  assert.match(all, /GetCloudConfiguration back/i);
  assert.match(all, /Send supervision setting only \(phone is in setup\)/);
  assert.match(all, /restore error but the iPhone is now in the setup screens/i);
  assert.match(all, /CloudConfigurationDetails/);
  assert.match(all, /Mac must be on and online/i);
});

test('steps say that the push certificate is optional and explain the local placeholder topic', () => {
  const all = NANOMDM_STEPS.join(' ');
  assert.match(all, /skip this step/i);
  assert.match(all, /local placeholder push topic/i);
  assert.match(all, /every few hours/i);
  assert.match(all, /Instant push \(lock in seconds, and so on\) is off/i);
});

test('the no-push note states plainly that check-in still works and instant push is off', () => {
  assert.match(NO_PUSH_TOPIC_NOTE, /no Apple push certificate/i);
  assert.match(NO_PUSH_TOPIC_NOTE, /still enrolls and checks in with NanoMDM by itself every few hours/i);
  assert.match(NO_PUSH_TOPIC_NOTE, /waiting commands and profiles at that check-in/i);
  assert.match(NO_PUSH_TOPIC_NOTE, /Instant push is off/);
  assert.match(NO_PUSH_TOPIC_NOTE, /Locking the phone in seconds/i);
});

test('the last step adds the remote dashboard on a second free tunnel with the exact commands', () => {
  const step = NANOMDM_STEPS[NANOMDM_STEPS.length - 1];
  assert.match(step, /cloudflared tunnel --url http:\/\/127\.0\.0\.1:8787/);
  assert.match(step, /tailscale serve --bg http:\/\/127\.0\.0\.1:8787/);
  assert.match(step, /tailscale funnel --bg http:\/\/127\.0\.0\.1:8787/);
  assert.match(step, /macOS on port 19100|port 19100/);
  assert.match(step, /PIN/);
  assert.match(step, /Mac must stay on and online/);
  assert.match(step, /managed iPhone only needs internet/);
});

test('no third-party MDM services are named in the NanoMDM steps', () => {
  const all = NANOMDM_STEPS.join(' ').toLowerCase();
  for (const name of ['manageengine', 'jamf', 'mosyle', 'miradore']) {
    assert.equal(all.includes(name), false, name);
  }
});

test('tunnel address must be https with a host name and no credentials', () => {
  assert.deepEqual(validateTunnelUrl('  https://random.trycloudflare.com/some/path  '), {
    ok: true,
    url: 'https://random.trycloudflare.com',
  });
  assert.deepEqual(validateTunnelUrl('https://andrews-mac.tailnet.ts.net'), {
    ok: true,
    url: 'https://andrews-mac.tailnet.ts.net',
  });
  assert.match(validateTunnelUrl('').error, /https/);
  assert.match(validateTunnelUrl('http://random.trycloudflare.com').error, /https/);
  assert.match(validateTunnelUrl('not a url').error, /valid URL/);
  assert.match(validateTunnelUrl('https://user:pass@x.example').error, /password/);
  assert.match(validateTunnelUrl('ftp://x.example').error, /https/);
});

test('push topic check accepts Apple MDM topics and rejects empty or bad text', () => {
  assert.equal(validatePushTopic('com.apple.mgmt.External.e3b8ceac-1f18-2c8e-8a63-dd17d99435d9').ok, true);
  assert.match(validatePushTopic('').error, /push topic/i);
  assert.match(validatePushTopic('').error, /local placeholder topic/i);
  assert.match(validatePushTopic('com.example.other').error, /not valid/);
  assert.match(validatePushTopic('com.apple.mgmt.External.bad topic').error, /not valid/);
});

test('enrollment and SCEP URLs are built from the tunnel origin', () => {
  assert.equal(
    enrollmentUrlFromTunnel('https://random.trycloudflare.com/'),
    'https://random.trycloudflare.com/enroll/enrollment.mobileconfig',
  );
  assert.equal(scepUrlFromTunnel('https://random.trycloudflare.com'), 'https://random.trycloudflare.com/scep');
  assert.throws(() => enrollmentUrlFromTunnel('http://x.example'), /https/);
});
