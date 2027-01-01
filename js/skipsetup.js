// Setup Assistant panes that can be skipped through CloudConfigurationDetails.
// Keys and order match the list used by Andrew's earlier supervision tool.

export const SKIP_SETUP_PANES = Object.freeze([
  { key: 'Android', label: 'Move from Android', hint: 'The screen that offers to move data from an Android phone.' },
  { key: 'Appearance', label: 'Appearance', hint: 'The light or dark appearance choice.' },
  { key: 'AppleID', label: 'Apple Account sign-in', hint: 'The screen that asks you to sign in with an Apple Account.' },
  { key: 'AppStore', label: 'App Store', hint: 'The App Store sign-in and download screen.' },
  { key: 'Biometric', label: 'Face ID or Touch ID', hint: 'The screen that sets up Face ID or Touch ID.' },
  { key: 'Diagnostics', label: 'Diagnostics and usage', hint: 'The screen that asks to share diagnostics with Apple.' },
  { key: 'DisplayTone', label: 'True Tone display', hint: 'The True Tone display screen.' },
  { key: 'FileVault', label: 'FileVault', hint: 'The Mac disk encryption screen. It has no effect on iPhone.' },
  { key: 'HomeButtonSensitivity', label: 'Home button sensitivity', hint: 'The Home button sensitivity choice on older iPhones.' },
  { key: 'iCloudDiagnostics', label: 'iCloud analytics', hint: 'The iCloud analytics sharing screen.' },
  { key: 'CloudStorage', label: 'iCloud storage', hint: 'The iCloud storage upgrade screen.' },
  { key: 'iMessageAndFaceTime', label: 'Messages and FaceTime', hint: 'The Messages and FaceTime sign-in screen.' },
  { key: 'Location', label: 'Location Services', hint: 'The screen that asks to turn on Location Services.' },
  { key: 'OnBoarding', label: 'Onboarding', hint: 'The short feature tour screens.' },
  { key: 'Passcode', label: 'Passcode', hint: 'The screen that asks for a device passcode.' },
  { key: 'Payment', label: 'Payment and Wallet', hint: 'The screen that asks to add a payment card to Wallet.' },
  { key: 'Privacy', label: 'Privacy', hint: 'The Privacy choices screen.' },
  { key: 'Registration', label: 'Device registration', hint: 'The device registration screen.' },
  { key: 'Restore', label: 'Restore from backup', hint: 'The screen that offers to restore from a backup or transfer data.' },
  { key: 'RestoreCompleted', label: 'Restore completed', hint: 'The Restore Completed screen. Keep this unchecked only if you need to see it.' },
  { key: 'UpdateCompleted', label: 'Update completed', hint: 'The software update completed screen.' },
  { key: 'ScreenTime', label: 'Screen Time', hint: 'The Screen Time setup screen.' },
  { key: 'ScreenSaver', label: 'Screen Saver', hint: 'The screen saver screen. It has no effect on iPhone.' },
  { key: 'SIMSetup', label: 'SIM setup', hint: 'The screen that sets up the mobile plan.' },
  { key: 'SoftwareUpdate', label: 'Software Update', hint: 'The software update screen.' },
  { key: 'TapToSetup', label: 'Tap to set up', hint: 'The screen that offers quick setup by tapping another device.' },
  { key: 'TOS', label: 'Terms and Conditions', hint: 'The terms and conditions screen.' },
  { key: 'WatchMigration', label: 'Move from Apple Watch', hint: 'The screen that offers to move data from an Apple Watch.' },
  { key: 'Zoom', label: 'Display Zoom', hint: 'The Display Zoom screen.' },
  { key: 'Welcome', label: 'Welcome', hint: 'The first Hello or Welcome screen.' },
]);

export const SKIP_SETUP_KEYS = Object.freeze(SKIP_SETUP_PANES.map((pane) => pane.key));

/**
 * Check the selected keys and return them in the canonical order.
 * Unknown keys and duplicates are rejected so a bad form never makes a plist.
 */
export function normalizeSkipSetup(selected) {
  if (!Array.isArray(selected)) {
    throw new Error('SkipSetup must be a list of setup pane names.');
  }
  const seen = new Set();
  for (const key of selected) {
    if (typeof key !== 'string' || !SKIP_SETUP_KEYS.includes(key)) {
      throw new Error(`Unknown setup pane: ${JSON.stringify(key)}.`);
    }
    if (seen.has(key)) {
      throw new Error(`Setup pane listed twice: ${key}.`);
    }
    seen.add(key);
  }
  return SKIP_SETUP_KEYS.filter((key) => seen.has(key));
}
