import test from 'node:test';
import assert from 'node:assert/strict';
import { SKIP_SETUP_PANES, SKIP_SETUP_KEYS, normalizeSkipSetup } from '../js/skipsetup.js';

test('SkipSetup has the same 30 keys, in the same order, as the earlier tool', () => {
  assert.deepEqual([...SKIP_SETUP_KEYS], [
    'Android', 'Appearance', 'AppleID', 'AppStore', 'Biometric', 'Diagnostics',
    'DisplayTone', 'FileVault', 'HomeButtonSensitivity', 'iCloudDiagnostics',
    'CloudStorage', 'iMessageAndFaceTime', 'Location', 'OnBoarding', 'Passcode',
    'Payment', 'Privacy', 'Registration', 'Restore', 'RestoreCompleted',
    'UpdateCompleted', 'ScreenTime', 'ScreenSaver', 'SIMSetup', 'SoftwareUpdate',
    'TapToSetup', 'TOS', 'WatchMigration', 'Zoom', 'Welcome',
  ]);
  assert.equal(SKIP_SETUP_PANES.length, 30);
});

test('every setup pane has a plain label and a hint', () => {
  for (const pane of SKIP_SETUP_PANES) {
    assert.ok(pane.label.length > 2, `${pane.key} needs a label`);
    assert.ok(pane.hint.length > 10, `${pane.key} needs a hint`);
    assert.deepEqual(Object.keys(pane), ['key', 'label', 'hint']);
  }
  assert.equal(new Set(SKIP_SETUP_PANES.map((p) => p.label)).size, 30);
});

test('normalizeSkipSetup keeps the selected keys in canonical order', () => {
  assert.deepEqual(normalizeSkipSetup(['Welcome', 'Android']), ['Android', 'Welcome']);
  assert.deepEqual(normalizeSkipSetup([]), []);
});

test('normalizeSkipSetup rejects unknown keys, duplicates and non-lists', () => {
  assert.throws(() => normalizeSkipSetup(['NotAPane']), /Unknown setup pane/);
  assert.throws(() => normalizeSkipSetup(['Welcome', 'Welcome']), /twice/);
  assert.throws(() => normalizeSkipSetup('Welcome'), /list/);
});
